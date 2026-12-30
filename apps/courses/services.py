"""Course and membership services (FR03) with the ownership checks of AI-11."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.accounts.services import get_display_name, get_role
from apps.audit.services import log_operation
from config.api import BusinessError, ConflictError, ErrorCode, NotFoundError, PermissionError

from .models import Course, CourseJoinRequest, CourseMember, CourseStatus, JoinPolicy, MemberRole, MemberStatus
from .semesters import semester_order


def list_courses_for(user):
    """Return the courses the user may see: own courses for teachers, memberships for students."""
    role = get_role(user)
    courses = Course.objects.exclude(status=CourseStatus.DELETED)
    if role == UserRole.ADMIN:
        return courses
    if role == UserRole.TEACHER:
        return courses.filter(teacher=user)
    member_course_ids = CourseMember.objects.filter(user=user, status=MemberStatus.ACTIVE).values_list(
        "course_id", flat=True
    )
    return courses.filter(pk__in=member_course_ids)


def preferred_course_offerings(courses, current_semester):
    """Show one entry per course, with this term ahead of other offerings."""
    current = semester_order(current_semester)

    def priority(course):
        term = semester_order(course.semester)
        if term is None:
            return (0, 0)
        if term == current:
            return (3, term)
        if term < current:
            return (2, term)
        return (1, -term)

    selected = {}
    for course in sorted(courses, key=priority, reverse=True):
        selected.setdefault((course.teacher_id, course.code), course)
    return list(selected.values())


def get_course_or_404(course_id: int) -> Course:
    try:
        return Course.objects.exclude(status=CourseStatus.DELETED).select_related("teacher").get(pk=course_id)
    except Course.DoesNotExist as exc:
        raise NotFoundError("课程不存在或对当前用户不可见") from exc


def is_course_teacher(user, course: Course) -> bool:
    return course.status != CourseStatus.DELETED and (course.teacher_id == user.pk or get_role(user) == UserRole.ADMIN)


def related_courses(course: Course):
    """Find offerings of the same course code owned by the same teacher."""
    return Course.objects.filter(code=course.code, teacher_id=course.teacher_id).exclude(
        Q(pk=course.pk) | Q(status=CourseStatus.DELETED),
    )


def is_course_member(user, course: Course) -> bool:
    if is_course_teacher(user, course):
        return True
    return CourseMember.objects.filter(course=course, user=user, status=MemberStatus.ACTIVE).exists()


def ensure_course_access(user, course: Course) -> None:
    """Object ownership check shared by every course-scoped endpoint."""
    if course.status == CourseStatus.DELETED or not is_course_member(user, course):
        raise PermissionError("没有访问该课程的权限")


def ensure_course_teacher(user, course: Course) -> None:
    if course.status == CourseStatus.DELETED or not is_course_teacher(user, course):
        raise PermissionError("仅课程教师可以执行该操作")


def create_course(*, actor, code: str, name: str, semester: str, join_policy: str = JoinPolicy.APPROVAL) -> Course:
    """Create a course owned by `actor` (FR03 step 1: 创建者自动成为课程教师).

    Only teachers create courses; admins manage accounts instead of teaching
    (SRS role matrix), so `teacher` is never taken from the request payload.

    Uniqueness is per (code, semester): the same course is offered again in a
    later year/semester and must not collide with its historical records.
    """
    if get_role(actor) != UserRole.TEACHER:
        raise PermissionError("仅教师可以创建课程")
    code = code.upper()
    if Course.objects.filter(code=code, semester=semester).exclude(status=CourseStatus.DELETED).exists():
        raise BusinessError("该学期已存在相同课程代码", ErrorCode.VALIDATION_ERROR, fields={"code": ["同一学期内课程代码必须唯一"]})
    with transaction.atomic():
        course = Course.objects.create(code=code, name=name, semester=semester, teacher=actor, join_policy=join_policy)
        log_operation(
            actor, action="course.create", target_type="course", target_id=course.pk,
            detail={"code": course.code, "name": course.name, "semester": course.semester},
        )
    return course


def list_members(course: Course):
    return CourseMember.objects.filter(course=course).select_related("user", "user__profile").order_by("id")


@transaction.atomic
def add_member(*, actor, course: Course, user, member_role: str) -> CourseMember:
    ensure_course_teacher(actor, course)
    if member_role not in MemberRole.values:
        raise BusinessError("成员角色非法", ErrorCode.INVALID_ROLE, fields={"member_role": ["可选值为 student/assistant"]})
    if get_role(user) == UserRole.TEACHER:
        raise BusinessError("课程教师不需要加入成员名单", ErrorCode.INVALID_ROLE)

    course = Course.objects.select_for_update().get(pk=course.pk)
    ensure_course_teacher(actor, course)
    member = _activate_member(actor, course, user, member_role)
    CourseJoinRequest.objects.filter(course=course, student=user, status=CourseJoinRequest.Status.PENDING).update(
        status=CourseJoinRequest.Status.APPROVED,
    )
    return member


def _activate_member(actor, course, user, member_role):
    member = CourseMember.objects.filter(course=course, user=user).first()
    if member is None:
        member = CourseMember.objects.create(course=course, user=user, member_role=member_role)
        action = "member.add"
    else:
        if member.status == MemberStatus.ACTIVE:
            raise ConflictError("该用户已经是课程成员", ErrorCode.DUPLICATE_MEMBER)
        member.status = MemberStatus.ACTIVE
        member.member_role = member_role
        member.save(update_fields=["status", "member_role"])
        action = "member.restore"
    if member_role == MemberRole.STUDENT:
        _add_open_assignment_recipients(course, user.pk)
    log_operation(actor, action=action, target_type="course_member", target_id=member.pk, detail={"role": member_role})
    return member


def _open_assignment_ids(course):
    from apps.assignments.models import Assignment, AssignmentStatus, LatePolicy

    return Assignment.objects.filter(course=course, status=AssignmentStatus.PUBLISHED).filter(
        Q(deadline__gte=timezone.now()) | Q(late_policy__in=[LatePolicy.ALLOW, LatePolicy.MARK_LATE]),
    ).values_list("pk", flat=True)


def _add_open_assignment_recipients(course, student_id):
    from apps.assignments.models import AssignmentRecipient

    AssignmentRecipient.objects.bulk_create(
        [AssignmentRecipient(assignment_id=assignment_id, student_id=student_id)
         for assignment_id in _open_assignment_ids(course)],
        ignore_conflicts=True,
    )


@transaction.atomic
def request_to_join(*, actor, course_id):
    if get_role(actor) != UserRole.STUDENT:
        raise PermissionError("仅学生可以申请加入课程")
    course = Course.objects.select_for_update().filter(pk=course_id, status=CourseStatus.ACTIVE).first()
    if course is None:
        raise NotFoundError("该课程当前无法加入")
    membership = CourseMember.objects.filter(course=course, user=actor).first()
    if membership and membership.status == MemberStatus.ACTIVE:
        return "已加入课程"
    if membership and membership.status == MemberStatus.REMOVED:
        raise BusinessError("你已被移出该课程，请联系课程教师")
    pending = CourseJoinRequest.objects.filter(course=course, student=actor).first()
    rejoining = membership and membership.status == MemberStatus.LEFT
    if pending and not (rejoining and pending.status == CourseJoinRequest.Status.APPROVED):
        return pending.get_status_display()
    if course.join_policy == JoinPolicy.DIRECT:
        _activate_member(actor, course, actor, MemberRole.STUDENT)
        return "已加入课程"
    if pending:
        application = pending
        application.status = CourseJoinRequest.Status.PENDING
        application.created_at = timezone.now()
        application.save(update_fields=["status", "created_at"])
    else:
        application = CourseJoinRequest.objects.create(course=course, student=actor)
    log_operation(actor, action="course.join_request", target_type="course_join_request", target_id=application.pk)
    return "已提交加入申请"


@transaction.atomic
def review_join_request(*, actor, course_id, application_id, approve):
    course = Course.objects.select_for_update().filter(pk=course_id, teacher=actor).first()
    if course is None or get_role(actor) != UserRole.TEACHER:
        raise PermissionError("仅课程教师可以审批加入申请")
    application = course.join_requests.select_related("student").filter(pk=application_id).first()
    if application is None:
        raise NotFoundError("加入申请不存在")
    if application.status != CourseJoinRequest.Status.PENDING:
        raise ConflictError("该申请已处理")
    if approve:
        if course.status != CourseStatus.ACTIVE:
            raise BusinessError("已归档课程不能加入")
        _activate_member(actor, course, application.student, MemberRole.STUDENT)
    application.status = CourseJoinRequest.Status.APPROVED if approve else CourseJoinRequest.Status.REJECTED
    application.save(update_fields=["status"])
    log_operation(
        actor, action="course.join_review", target_type="course_join_request", target_id=application.pk,
        detail={"status": application.status},
    )


@transaction.atomic
def remove_member(*, actor, course: Course, user_id: int) -> CourseMember:
    """Soft removal: history stays intact (04 §5, API §2)."""
    ensure_course_teacher(actor, course)
    course = Course.objects.select_for_update().get(pk=course.pk)
    ensure_course_teacher(actor, course)
    try:
        member = CourseMember.objects.get(course=course, user_id=user_id)
    except CourseMember.DoesNotExist as exc:
        raise NotFoundError("课程成员不存在") from exc
    if member.status != MemberStatus.ACTIVE:
        raise ConflictError("该成员已被移出", ErrorCode.DUPLICATE_MEMBER)
    member.status = MemberStatus.REMOVED
    member.save(update_fields=["status"])
    log_operation(actor, action="member.remove", target_type="course_member", target_id=member.pk)
    return member


@transaction.atomic
def delete_course(*, actor, course_id):
    course = Course.objects.select_for_update().filter(pk=course_id, teacher=actor).exclude(
        status=CourseStatus.DELETED,
    ).first()
    if course is None or get_role(actor) != UserRole.TEACHER:
        raise PermissionError("仅负责教师可以删除课程")
    course.status = CourseStatus.DELETED
    course.save(update_fields=["status"])
    log_operation(actor, action="course.delete", target_type="course", target_id=course.pk)


@transaction.atomic
def leave_course(*, actor, course_id):
    course = Course.objects.select_for_update().filter(pk=course_id).exclude(status=CourseStatus.DELETED).first()
    if course is None or get_role(actor) != UserRole.STUDENT:
        raise PermissionError("仅本课程学生可以退课")
    member = CourseMember.objects.filter(
        course=course, user=actor, member_role=MemberRole.STUDENT, status=MemberStatus.ACTIVE,
    ).first()
    if member is None:
        raise PermissionError("仅本课程学生可以退课")
    from apps.assignments.models import AssignmentRecipient, RecipientStatus
    from apps.submissions.models import Submission

    member.status = MemberStatus.LEFT
    member.save(update_fields=["status"])
    submitted = Submission.objects.filter(
        student=actor, assignment_id=OuterRef("assignment_id"), latest_version_no__isnull=False,
    )
    AssignmentRecipient.objects.filter(
        assignment_id__in=_open_assignment_ids(course), student=actor, status=RecipientStatus.REQUIRED,
    ).filter(~Exists(submitted)).delete()
    log_operation(actor, action="member.leave", target_type="course_member", target_id=member.pk)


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
