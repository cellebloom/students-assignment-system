"""Reuse a previous offering's requirements without carrying over student data."""
from django.core.files import File
from django.db import transaction

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.audit.models import OperationLog
from apps.audit.services import log_operation
from apps.courses.models import Course, CourseStatus
from apps.courses.semesters import semester_order
from apps.courses.services import related_courses
from config.api import BusinessError, PermissionError

from .attachments import delete_attachment, store_attachment
from .models import Assignment, AssignmentStatus


def previous_assignments(course):
    term = semester_order(course.semester)
    if term is None:
        return Assignment.objects.none()
    ids = [item.pk for item in related_courses(course)
           if (order := semester_order(item.semester)) is not None and order < term]
    return Assignment.objects.filter(
        course_id__in=ids, status__in=[AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED],
    ).select_related("course").order_by("-created_at", "-pk")


def copy_options(course):
    copied = set(course.assignments.exclude(original_assignment=None).values_list("original_assignment_id", flat=True))
    options = list(previous_assignments(course))
    events = OperationLog.objects.filter(
        target_type="assignment", action="assignment.publish", target_id__in=[str(item.pk) for item in options],
    ).order_by("created_at").values_list("target_id", "created_at")
    published = dict(events)
    for item in options:
        item.published_at = published.get(str(item.pk))
        item.family_id = item.original_assignment_id or item.pk
        item.already_copied = item.family_id in copied
    return sorted(options, key=lambda item: (
        semester_order(item.course.semester), item.published_at or item.created_at, item.pk,
    ), reverse=True)


def copy_assignments(actor, course_id, selected):
    if get_role(actor) != UserRole.TEACHER:
        raise PermissionError("仅任课教师可以复制作业")
    if not selected or len(selected) > 50:
        raise BusinessError("每次请选择 1 至 50 份作业")
    files = []
    drafts = []
    try:
        with transaction.atomic():
            course = Course.objects.select_for_update().filter(
                pk=course_id, teacher=actor, status=CourseStatus.ACTIVE,
            ).first()
            if not course:
                raise PermissionError("只能复制到本人进行中的课程")
            sources = list(previous_assignments(course).select_for_update().filter(pk__in=selected))
            if len(sources) != len(selected):
                raise BusinessError("部分来源作业不可用，请重新选择")
            roots = {source.original_assignment_id or source.pk for source in sources}
            if len(roots) != len(sources) or course.assignments.filter(original_assignment_id__in=roots).exists():
                raise BusinessError("同一来源的作业在本学期只能复制一次，请检查已有草稿或选择其他作业")
            for source in sources:
                draft = Assignment(
                    course=course, created_by=actor, original_assignment_id=source.original_assignment_id or source.pk,
                    title=source.title, description=source.description, deadline=None,
                    allow_resubmit=source.allow_resubmit, exact_match_treatment=source.exact_match_treatment,
                    late_policy=source.late_policy, allowed_extensions=source.allowed_extensions,
                    max_file_size_mb=source.max_file_size_mb,
                )
                if source.attachment:
                    try:
                        with source.attachment.open("rb") as stream:
                            upload = File(stream, name=source.attachment_name)
                            if source.attachment_size and upload.size != source.attachment_size:
                                raise BusinessError(f"《{source.title}》附件大小异常，本批未复制")
                            store_attachment(draft, upload)
                    except OSError as exc:
                        raise BusinessError(f"《{source.title}》附件无法读取，本批未复制") from exc
                    files.append((draft.attachment.storage, draft.attachment.name))
                draft.save()
                drafts.append(draft)
                log_operation(actor, action="assignment.copy", target_type="assignment", target_id=draft.pk,
                              detail={"title": draft.title, "source_id": source.pk,
                                      "semester": source.course.semester, "course_id": course.pk})
    except Exception:
        for storage, name in files:
            delete_attachment(storage, name)
        raise
    return drafts
