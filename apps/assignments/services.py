"""Assignment services: drafts, publication and the initial recipient roster."""
from __future__ import annotations

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.audit.services import log_operation
from apps.courses.models import Course, CourseStatus
from apps.courses.services import active_students, ensure_course_access, ensure_course_teacher, is_course_teacher
from config.api import BusinessError, ConflictError, ErrorCode, NotFoundError

from .attachments import delete_attachment, store_attachment, validate_attachment
from .models import (
    DEFAULT_ALLOWED_EXTENSIONS,
    Assignment,
    AssignmentRecipient,
    AssignmentStatus,
    LatePolicy,
    RecipientStatus,
)


def get_assignment_or_404(assignment_id: int) -> Assignment:
    try:
        return Assignment.objects.select_related("course", "created_by").exclude(course__status=CourseStatus.DELETED).get(pk=assignment_id)
    except Assignment.DoesNotExist as exc:
        raise NotFoundError("作业不存在或对当前用户不可见") from exc


def ensure_assignment_access(user, assignment: Assignment) -> None:
    ensure_course_access(user, assignment.course)
    if not is_course_teacher(user, assignment.course) and assignment.status not in {
        AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED,
    }:
        raise NotFoundError("作业不存在或对当前用户不可见")


def list_assignments_for(user, course: Course):
    """Teachers see every state; students only see published and closed assignments."""
    ensure_course_access(user, course)
    queryset = Assignment.objects.filter(course=course).select_related("created_by")
    if not is_course_teacher(user, course):
        queryset = queryset.filter(status__in=[AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED])
    return queryset.order_by("-created_at")


def normalize_extensions(values) -> list[str]:
    if values is None:
        return list(DEFAULT_ALLOWED_EXTENSIONS)
    if not isinstance(values, list) or not values:
        raise BusinessError(
            "允许的文件扩展名不能为空", ErrorCode.VALIDATION_ERROR, fields={"allowed_extensions": ["至少提供一个扩展名"]}
        )
    normalized = []
    for item in values:
        text = str(item).strip().lower().lstrip(".")
        if not text.isalnum() or len(text) > 10:
            raise BusinessError(
                "文件扩展名格式非法", ErrorCode.FILE_TYPE_NOT_ALLOWED, fields={"allowed_extensions": [str(item)]}
            )
        if text not in normalized:
            normalized.append(text)
    return normalized


def validate_deadline(deadline) -> None:
    if deadline is None:
        raise BusinessError("截止时间必填", ErrorCode.INVALID_DEADLINE, fields={"deadline": ["不能为空"]})
    if deadline <= timezone.now():
        raise BusinessError("截止时间必须晚于当前时间", ErrorCode.INVALID_DEADLINE, fields={"deadline": ["必须晚于当前时间"]})


def create_assignment(*, actor, course: Course, payload: dict) -> Assignment:
    ensure_course_teacher(actor, course)
    deadline = payload.get("deadline")
    validate_deadline(deadline)
    max_size = int(payload.get("max_file_size_mb") or 10)
    if max_size < 1 or max_size > 100:
        raise BusinessError("单文件上限必须在1至100MB之间", ErrorCode.VALIDATION_ERROR, fields={"max_file_size_mb": ["范围1-100"]})

    upload = payload.get("attachment")
    if upload is not None:
        validate_attachment(upload)
    assignment = Assignment(
        course=course,
        title=payload["title"],
        description=payload.get("description", ""),
        deadline=deadline,
        allow_resubmit=bool(payload.get("allow_resubmit", True)),
        exact_match_treatment=payload.get("exact_match_treatment", ""),
        late_policy=payload.get("late_policy") or LatePolicy.MARK_LATE,
        allowed_extensions=normalize_extensions(payload.get("allowed_extensions")),
        max_file_size_mb=max_size,
        status=AssignmentStatus.DRAFT,
        created_by=actor,
    )
    try:
        with transaction.atomic():
            if upload is not None:
                store_attachment(assignment, upload)
            assignment.save()
            log_operation(
                actor,
                action="assignment.create",
                target_type="assignment",
                target_id=assignment.pk,
                detail={"course_id": course.pk, "title": assignment.title},
            )
    except Exception:
        if assignment.attachment:
            delete_attachment(assignment.attachment.storage, assignment.attachment.name)
        raise
    return assignment


def update_assignment(*, actor, assignment: Assignment, payload: dict) -> Assignment:
    ensure_course_teacher(actor, assignment.course)
    old_attachment = assignment.attachment.name
    try:
        with transaction.atomic():
            assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
            old_attachment = assignment.attachment.name
            if assignment.status != AssignmentStatus.DRAFT:
                raise BusinessError("只有草稿状态的作业可以修改", ErrorCode.INVALID_ASSIGNMENT_STATE)
            upload = payload.get("attachment")
            if upload is not None:
                validate_attachment(upload)
            return _update_assignment(actor=actor, assignment=assignment, payload=payload)
    except Exception:
        if assignment.attachment.name and assignment.attachment.name != old_attachment:
            delete_attachment(assignment.attachment.storage, assignment.attachment.name)
        raise


def _update_assignment(*, actor, assignment: Assignment, payload: dict) -> Assignment:
    changed = {}
    with transaction.atomic():
        if "title" in payload:
            assignment.title = payload["title"]
            changed["title"] = payload["title"]
        if "description" in payload:
            assignment.description = payload["description"]
            changed["description"] = "updated"
        if "deadline" in payload:
            validate_deadline(payload["deadline"])
            assignment.deadline = payload["deadline"]
            changed["deadline"] = payload["deadline"].isoformat()
        if "allow_resubmit" in payload:
            assignment.allow_resubmit = bool(payload["allow_resubmit"])
            changed["allow_resubmit"] = assignment.allow_resubmit
        if "exact_match_treatment" in payload:
            assignment.exact_match_treatment = payload["exact_match_treatment"]
            changed["exact_match_treatment"] = assignment.exact_match_treatment
        if "late_policy" in payload:
            policy = payload["late_policy"]
            if policy not in LatePolicy.values:
                raise BusinessError("迟交规则非法", ErrorCode.VALIDATION_ERROR, fields={"late_policy": ["可选值为 reject/mark_late/allow"]})
            assignment.late_policy = policy
            changed["late_policy"] = policy
        if "allowed_extensions" in payload:
            assignment.allowed_extensions = normalize_extensions(payload["allowed_extensions"])
            changed["allowed_extensions"] = assignment.allowed_extensions
        if "max_file_size_mb" in payload:
            size = int(payload["max_file_size_mb"])
            if size < 1 or size > 100:
                raise BusinessError(
                    "单文件上限必须在1至100MB之间", ErrorCode.VALIDATION_ERROR, fields={"max_file_size_mb": ["范围1-100"]}
                )
            assignment.max_file_size_mb = size
            changed["max_file_size_mb"] = size
        if "attachment" in payload:
            old_name = assignment.attachment.name
            storage = assignment.attachment.storage
            store_attachment(assignment, payload["attachment"])
            changed["attachment"] = assignment.attachment_name
            transaction.on_commit(lambda: delete_attachment(storage, old_name))
        assignment.save()
        if changed:
            log_operation(actor, action="assignment.update", target_type="assignment", target_id=assignment.pk, detail=changed)
    return assignment


def publish_assignment(*, actor, assignment: Assignment, exact_match_treatment: str | None = None,
                       deadline=None) -> dict:
    """Publish a draft and record the initial recipient roster (05 §4.2, AI-08)."""
    ensure_course_teacher(actor, assignment.course)

    with transaction.atomic():
        # Course enrollment uses the same lock so it cannot miss a concurrent publication.
        course = Course.objects.select_for_update().get(pk=assignment.course_id)
        ensure_course_teacher(actor, course)
        assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
        if assignment.status != AssignmentStatus.DRAFT:
            raise BusinessError(
                "只有草稿状态的作业可以发布", ErrorCode.INVALID_ASSIGNMENT_STATE, fields={"status": [assignment.status]}
            )
        if deadline is not None:
            assignment.deadline = deadline
        if assignment.deadline is None:
            raise BusinessError("请先设置截止时间再发布", ErrorCode.INVALID_DEADLINE)
        if assignment.deadline <= timezone.now():
            raise BusinessError("截止时间已过，无法发布", ErrorCode.INVALID_DEADLINE, fields={"deadline": ["必须晚于发布时间"]})
        student_ids = [member.user_id for member in active_students(assignment.course)]
        AssignmentRecipient.objects.bulk_create(
            [
                AssignmentRecipient(assignment=assignment, student_id=student_id, status=RecipientStatus.REQUIRED)
                for student_id in student_ids
            ],
            ignore_conflicts=True,
        )
        assignment.status = AssignmentStatus.PUBLISHED
        if exact_match_treatment is not None:
            assignment.exact_match_treatment = exact_match_treatment
        assignment.save(update_fields=["status", "deadline", "exact_match_treatment", "updated_at"])
        log_operation(
            actor,
            action="assignment.publish",
            target_type="assignment",
            target_id=assignment.pk,
            detail={"recipient_count": len(student_ids), "exact_match_treatment": assignment.exact_match_treatment},
        )
    return {
        "assignment_id": assignment.pk,
        "status": assignment.status,
        "recipient_count": len(student_ids),
        "published_at": timezone.now().isoformat(),
    }


@transaction.atomic
def close_assignment(*, actor, assignment: Assignment) -> Assignment:
    ensure_course_teacher(actor, assignment.course)
    course = Course.objects.select_for_update().get(pk=assignment.course_id)
    ensure_course_teacher(actor, course)
    assignment = Assignment.objects.select_for_update().get(pk=assignment.pk)
    if assignment.status != AssignmentStatus.PUBLISHED:
        raise ConflictError("只有已发布作业可以关闭", ErrorCode.INVALID_ASSIGNMENT_STATE)
    assignment.status = AssignmentStatus.CLOSED
    assignment.save(update_fields=["status", "updated_at"])
    log_operation(actor, action="assignment.close", target_type="assignment", target_id=assignment.pk)
    return assignment


def recipient_count(assignment: Assignment) -> int:
    return AssignmentRecipient.objects.filter(assignment=assignment).count()


def serialize_assignment(assignment: Assignment, *, include_requirements: bool = True) -> dict:
    data = {
        "id": assignment.pk,
        "course_id": assignment.course_id,
        "course_name": assignment.course.name,
        "title": assignment.title,
        "deadline": assignment.deadline.isoformat() if assignment.deadline else None,
        "status": assignment.status,
        "allow_resubmit": assignment.allow_resubmit,
        "exact_match_treatment": assignment.exact_match_treatment,
        "late_policy": assignment.late_policy,
        "availability_label": assignment.availability_label,
        "allowed_extensions": assignment.extensions,
        "max_file_size_mb": assignment.max_file_size_mb,
        "created_by_id": assignment.created_by_id,
        "created_at": assignment.created_at.isoformat() if assignment.created_at else None,
        "updated_at": assignment.updated_at.isoformat() if assignment.updated_at else None,
    }
    if include_requirements:
        data["description"] = assignment.description
        data["attachment"] = {
            "name": assignment.attachment_name,
            "size": assignment.attachment_size,
            "download_url": reverse("api-assignment-attachment-download", args=[assignment.pk]),
        } if assignment.attachment else None
    return data
