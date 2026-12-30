"""Assignment endpoints (FR04, 05 §2)."""
from __future__ import annotations

from django.http import FileResponse
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.views import APIView

from apps.courses.services import ensure_course_teacher, get_course_or_404
from config.api import NotFoundError, StandardPagination, success_response

from .serializers import AssignmentCreateSerializer, AssignmentUpdateSerializer, PublishSerializer
from .services import (
    close_assignment,
    create_assignment,
    ensure_assignment_access,
    get_assignment_or_404,
    list_assignments_for,
    publish_assignment,
    serialize_assignment,
    update_assignment,
)


class CourseAssignmentCollectionView(APIView):
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request, course_id: int):
        course = get_course_or_404(course_id)
        queryset = list_assignments_for(request.user, course)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([serialize_assignment(item, include_requirements=False) for item in page])

    def post(self, request, course_id: int):
        course = get_course_or_404(course_id)
        ensure_course_teacher(request.user, course)
        serializer = AssignmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        assignment = create_assignment(actor=request.user, course=course, payload=serializer.validated_data)
        return success_response(serialize_assignment(assignment), 201, request)


class AssignmentDetailView(APIView):
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        ensure_assignment_access(request.user, assignment)
        return success_response(serialize_assignment(assignment), request=request)

    def patch(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        serializer = AssignmentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = update_assignment(actor=request.user, assignment=assignment, payload=serializer.validated_data)
        return success_response(serialize_assignment(updated), request=request)


class AssignmentPublishView(APIView):
    def post(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        serializer = PublishSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = publish_assignment(
            actor=request.user, assignment=assignment,
            deadline=serializer.validated_data.get("deadline"),
            exact_match_treatment=serializer.validated_data.get("exact_match_treatment"),
        )
        return success_response(result, request=request)


class AssignmentCloseView(APIView):
    def post(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        closed = close_assignment(actor=request.user, assignment=assignment)
        return success_response(serialize_assignment(closed), request=request)


class AssignmentAttachmentDownloadView(APIView):
    """Private teacher-provided requirements; drafts are visible only to teachers."""

    def get(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        ensure_assignment_access(request.user, assignment)
        if not assignment.attachment:
            raise NotFoundError("该作业没有附件")
        try:
            stream = assignment.attachment.open("rb")
        except FileNotFoundError as exc:
            raise NotFoundError("作业附件已丢失，请联系课程教师") from exc
        response = FileResponse(
            stream, as_attachment=True, filename=assignment.attachment_name,
            content_type="application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response
