"""Course and membership services (FR03) with the ownership checks of AI-11."""
from __future__ import annotations

from django.db import transaction

from apps.accounts.models import UserRole
from apps.accounts.services import get_display_name, get_role
from apps.audit.services import log_operation
from config.api import BusinessError, ConflictError, ErrorCode, NotFoundError, PermissionError

from .models import Course, CourseMember, MemberRole, MemberStatus


def list_courses_for(user):
    """Return the courses the user may see: own courses for teachers, memberships for students."""
    role = get_role(user)
    if role == UserRole.ADMIN:
        return Course.objects.all()
    if role == UserRole.TEACHER:
        return Course.objects.filter(teacher=user)
    member_course_ids = CourseMember.objects.filter(user=user, status=MemberStatus.ACTIVE).values_list(
        "course_id", flat=True
    )
    return Course.objects.filter(pk__in=member_course_ids)


def get_course_or_404(course_id: int) -> Course:
    try:
        return Course.objects.select_related("teacher").get(pk=course_id)
    except Course.DoesNotExist as exc:
        raise NotFoundError("课程不存在或对当前用户不可见") from exc


def is_course_teacher(user, course: Course) -> bool:
    return course.teacher_id == user.pk or get_role(user) == UserRole.ADMIN


def related_courses(course: Course):
    """Other semesters of the same course (same name or same code).

    The same course is taught again in a later semester. Those rows are
    separate Course records so historical submissions stay untouched, and a
    cross-year plagiarism check can find them.
    """
    from django.db.models import Q

    return Course.objects.filter(Q(name=course.name) | Q(code=course.code)).exclude(pk=course.pk).order_by("semester", "id")


def is_course_member(user, course: Course) -> bool:
    if is_course_teacher(user, course):
        return True
    return CourseMember.objects.filter(course=course, user=user, status=MemberStatus.ACTIVE).exists()


def ensure_course_access(user, course: Course) -> None:
    """Object ownership check shared by every course-scoped endpoint."""
    if not is_course_member(user, course):
        raise PermissionError("没有访问该课程的权限")


def ensure_course_teacher(user, course: Course) -> None:
    if not is_course_teacher(user, course):
        raise PermissionError("仅课程教师可以执行该操作")


def create_course(*, actor, code: str, name: str, semester: str) -> Course:
    """Create a course owned by `actor` (FR03 step 1: 创建者自动成为课程教师).

    Only teachers create courses; admins manage accounts instead of teaching
    (SRS role matrix), so `teacher` is never taken from the request payload.

    Uniqueness is per (code, semester): the same course is offered again in a
    later year/semester and must not collide with its historical records.
    """
    if get_role(actor) != UserRole.TEACHER:
        raise PermissionError("仅教师可以创建课程")
    if Course.objects.filter(code=code, semester=semester).exists():
        raise BusinessError("该学期已存在相同课程代码", ErrorCode.VALIDATION_ERROR, fields={"code": ["同一学期内课程代码必须唯一"]})
    with transaction.atomic():
        course = Course.objects.create(code=code, name=name, semester=semester, teacher=actor)
        log_operation(actor, action="course.create", target_type="course", target_id=course.pk, detail={"code": code})
    return course


def list_members(course: Course):
    return CourseMember.objects.filter(course=course).select_related("user", "user__profile").order_by("id")


def add_member(*, actor, course: Course, user, member_role: str) -> CourseMember:
    ensure_course_teacher(actor, course)
    if member_role not in MemberRole.values:
        raise BusinessError("成员角色非法", ErrorCode.INVALID_ROLE, fields={"member_role": ["可选值为 student/assistant"]})
    if get_role(user) == UserRole.TEACHER:
        raise BusinessError("课程教师不需要加入成员名单", ErrorCode.INVALID_ROLE)

    existing = CourseMember.objects.filter(course=course, user=user).first()
    if existing is not None:
        if existing.status == MemberStatus.ACTIVE:
            raise ConflictError("该用户已经是课程成员", ErrorCode.DUPLICATE_MEMBER)
        existing.status = MemberStatus.ACTIVE
        existing.member_role = member_role
        existing.save(update_fields=["status", "member_role"])
        log_operation(
            actor, action="member.restore", target_type="course_member", target_id=existing.pk, detail={"role": member_role}
        )
        return existing

    with transaction.atomic():
        member = CourseMember.objects.create(course=course, user=user, member_role=member_role)
        log_operation(
            actor, action="member.add", target_type="course_member", target_id=member.pk, detail={"role": member_role}
        )
    return member


def remove_member(*, actor, course: Course, user_id: int) -> CourseMember:
    """Soft removal: history stays intact (04 §5, API §2)."""
    ensure_course_teacher(actor, course)
    try:
        member = CourseMember.objects.get(course=course, user_id=user_id)
    except CourseMember.DoesNotExist as exc:
        raise NotFoundError("课程成员不存在") from exc
    if member.status == MemberStatus.REMOVED:
        raise ConflictError("该成员已被移出", ErrorCode.DUPLICATE_MEMBER)
    member.status = MemberStatus.REMOVED
    member.save(update_fields=["status"])
    log_operation(actor, action="member.remove", target_type="course_member", target_id=member.pk)
    return member


def active_students(course: Course):
    """Active student members, used to build the recipient snapshot on publish."""
    return CourseMember.objects.filter(
        course=course, status=MemberStatus.ACTIVE, member_role=MemberRole.STUDENT
    ).select_related("user")


def serialize_course(course: Course) -> dict:
    return {
        "id": course.pk,
        "code": course.code,
        "name": course.name,
        "semester": course.semester,
        "status": course.status,
        "teacher_id": course.teacher_id,
        "teacher_name": get_display_name(course.teacher),
        "created_at": course.created_at.isoformat() if course.created_at else None,
    }


def serialize_member(member: CourseMember) -> dict:
    profile = getattr(member.user, "profile", None)
    return {
        "id": member.pk,
        "user_id": member.user_id,
        "username": member.user.get_username(),
        "display_name": (profile.display_name if profile and profile.display_name else member.user.get_username()),
        "member_role": member.member_role,
        "status": member.status,
        "joined_at": member.joined_at.isoformat() if member.joined_at else None,
    }
