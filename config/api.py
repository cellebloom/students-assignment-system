"""Shared REST conventions: response envelope, pagination and error handling.

Implements 05_接口设计文档 §1 (通用约定), §3 (统一响应结构) and the HTTP status
table. Every DRF response produced by this project passes through the
`envelope_response` helper so the contract stays identical across modules.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf_exceptions
from rest_framework import pagination, status
from rest_framework.response import Response

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"


class ErrorCode:
    """Business error codes frozen by the interface baseline (05 §4)."""

    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    NO_PERMISSION = "NO_PERMISSION"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_ROLE = "INVALID_ROLE"
    DUPLICATE_MEMBER = "DUPLICATE_MEMBER"
    MEMBER_NOT_FOUND = "MEMBER_NOT_FOUND"
    INVALID_COURSE_STATE = "INVALID_COURSE_STATE"
    INVALID_ASSIGNMENT_STATE = "INVALID_ASSIGNMENT_STATE"
    INVALID_DEADLINE = "INVALID_DEADLINE"
    ASSIGNMENT_CLOSED = "ASSIGNMENT_CLOSED"
    FILE_TYPE_NOT_ALLOWED = "FILE_TYPE_NOT_ALLOWED"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UPLOAD_INCOMPLETE = "UPLOAD_INCOMPLETE"
    RESUBMIT_NOT_ALLOWED = "RESUBMIT_NOT_ALLOWED"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    NOT_ENROLLED = "NOT_ENROLLED"
    SERVER_ERROR = "SERVER_ERROR"


class BusinessError(Exception):
    """Domain level error carrying an HTTP status and a stable error code."""

    default_status = status.HTTP_400_BAD_REQUEST
    default_code = ErrorCode.VALIDATION_ERROR

    def __init__(
        self,
        message: str,
        code: str | None = None,
        http_status: int | None = None,
        fields: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.http_status = http_status or self.default_status
        self.fields = fields or {}


class NotFoundError(BusinessError):
    default_status = status.HTTP_404_NOT_FOUND
    default_code = ErrorCode.NOT_FOUND


class PermissionError(BusinessError):  # noqa: A001 - mirrors the domain concept
    default_status = status.HTTP_403_FORBIDDEN
    default_code = ErrorCode.NO_PERMISSION


class ConflictError(BusinessError):
    default_status = status.HTTP_409_CONFLICT
    default_code = ErrorCode.VERSION_CONFLICT


def get_request_id(request) -> str:
    request_id = getattr(request, "request_id", None)
    if not request_id:
        request_id = uuid.uuid4().hex
        request.request_id = request_id
    return request_id


class RequestIDMiddleware:
    """Attach a traceable request id to every request (05 §3)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.META.get("HTTP_X_REQUEST_ID", "")
        request.request_id = incoming[:64] if incoming else uuid.uuid4().hex
        response = self.get_response(request)
        response[REQUEST_ID_HEADER] = request.request_id
        return response


def success_response(data: Any = None, http_status: int = status.HTTP_200_OK, request=None) -> Response:
    payload = {
        "success": True,
        "data": {} if data is None else data,
        "request_id": get_request_id(request) if request is not None else uuid.uuid4().hex,
    }
    return Response(payload, status=http_status)


def error_response(
    code: str,
    message: str,
    http_status: int = status.HTTP_400_BAD_REQUEST,
    fields: dict[str, Any] | None = None,
    request=None,
) -> Response:
    payload = {
        "success": False,
        "error": {"code": code, "message": message, "fields": fields or {}},
        "request_id": get_request_id(request) if request is not None else uuid.uuid4().hex,
    }
    return Response(payload, status=http_status)


class StandardPagination(pagination.PageNumberPagination):
    """page / page_size pagination, default 20, maximum 100 (05 §1)."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data):
        return Response(
            {
                "success": True,
                "data": {
                    "items": data,
                    "page": self.page.number,
                    "page_size": self.get_page_size(self.request),
                    "total": self.page.paginator.count,
                },
                "request_id": get_request_id(self.request),
            }
        )


def _flatten_errors(detail) -> dict[str, Any]:
    if isinstance(detail, dict):
        return {key: _flatten_errors(value) for key, value in detail.items()}
    if isinstance(detail, list):
        return {"non_field_errors": [str(item) for item in detail]}
    return {"non_field_errors": [str(detail)]}


def api_exception_handler(exc, context):
    """Convert every exception into the frozen error envelope (05 §3.2)."""
    request = context.get("request")

    if isinstance(exc, BusinessError):
        return error_response(exc.code, exc.message, exc.http_status, exc.fields, request)

    if isinstance(exc, (Http404, DjangoPermissionDenied)):
        exc = drf_exceptions.NotFound() if isinstance(exc, Http404) else drf_exceptions.PermissionDenied()

    if isinstance(exc, drf_exceptions.ValidationError):
        return error_response(
            ErrorCode.VALIDATION_ERROR,
            "请求参数校验失败",
            status.HTTP_400_BAD_REQUEST,
            _flatten_errors(exc.detail),
            request,
        )

    if isinstance(exc, drf_exceptions.NotAuthenticated):
        return error_response("UNAUTHENTICATED", "登录状态已失效，请重新登录", status.HTTP_401_UNAUTHORIZED, {}, request)

    if isinstance(exc, drf_exceptions.AuthenticationFailed):
        return error_response("INVALID_CREDENTIALS", "账号或密码不正确", status.HTTP_401_UNAUTHORIZED, {}, request)

    if isinstance(exc, drf_exceptions.PermissionDenied):
        return error_response(ErrorCode.NO_PERMISSION, "没有访问该资源的权限", status.HTTP_403_FORBIDDEN, {}, request)

    if isinstance(exc, drf_exceptions.NotFound):
        return error_response(ErrorCode.NOT_FOUND, "资源不存在或对当前用户不可见", status.HTTP_404_NOT_FOUND, {}, request)

    if isinstance(exc, drf_exceptions.MethodNotAllowed):
        return error_response("METHOD_NOT_ALLOWED", "请求方法不被允许", status.HTTP_405_METHOD_NOT_ALLOWED, {}, request)

    if isinstance(exc, drf_exceptions.APIException):
        return error_response(
            "BAD_REQUEST", str(exc.detail), exc.status_code or status.HTTP_400_BAD_REQUEST, {}, request
        )

    logger.exception("Unhandled server error: %s", exc)
    return error_response(ErrorCode.SERVER_ERROR, "服务器处理请求时发生错误", status.HTTP_500_INTERNAL_SERVER_ERROR, {}, request)
