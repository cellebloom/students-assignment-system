"""Operation log writer.

DBR08: never persist passwords, session keys or full assignment text.
"""
from __future__ import annotations

import logging
from typing import Any

from .models import OperationLog

logger = logging.getLogger(__name__)

FORBIDDEN_KEYS = {
    "password",
    "password1",
    "password2",
    "session_key",
    "sessionid",
    "csrftoken",
    "csrfmiddlewaretoken",
    "extracted_text",
    "content",
    "body",
}
MAX_VALUE_LENGTH = 200


def _sanitize(detail: Any) -> Any:
    if isinstance(detail, dict):
        cleaned = {}
        for key, value in detail.items():
            if str(key).lower() in FORBIDDEN_KEYS:
                continue
            cleaned[str(key)] = _sanitize(value)
        return cleaned
    if isinstance(detail, (list, tuple)):
        return [_sanitize(item) for item in detail]
    if isinstance(detail, str) and len(detail) > MAX_VALUE_LENGTH:
        return detail[:MAX_VALUE_LENGTH] + "..."
    return detail


def client_ip(request) -> str | None:
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45] or None
    return (request.META.get("REMOTE_ADDR") or "")[:45] or None


def log_operation(
    user,
    *,
    action: str,
    target_type: str,
    target_id: str | int,
    detail: dict | None = None,
    request=None,
) -> OperationLog | None:
    """Write one audit row; failures never break the business transaction."""
    try:
        return OperationLog.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            action=action[:50],
            target_type=target_type[:50],
            target_id=str(target_id)[:64],
            detail=_sanitize(detail or {}),
            ip_address=client_ip(request),
        )
    except Exception:  # pragma: no cover - defensive guard
        logger.exception("Failed to write operation log for %s", action)
        return None
