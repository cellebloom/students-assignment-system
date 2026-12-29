from django.db import transaction
from django.db.models import Exists, F, OuterRef
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.assignments.services import ensure_assignment_access
from apps.audit.services import log_operation
from apps.plagiarism.review import resubmission_decisions
from apps.submissions.services import get_version_or_404, latest_valid_submission_versions
from config.api import BusinessError, ConflictError, NotFoundError, PermissionError

from .models import Appeal, Grade


def teacher_version(actor, version_id):
    version = get_version_or_404(version_id)
    if get_role(actor) != UserRole.TEACHER or version.submission.assignment.course.teacher_id != actor.pk:
        raise PermissionError("仅本课程教师可以批改")
    ensure_assignment_access(actor, version.submission.assignment)
    if not version.is_valid:
        raise BusinessError("无效的提交版本不能评分")
    return version


def own_grades(actor, assignment):
    ensure_assignment_access(actor, assignment)
    if get_role(actor) != UserRole.STUDENT:
        raise PermissionError("仅学生可以查询本人成绩")
    return Grade.objects.filter(
        version__submission__assignment=assignment,
        version__submission__student=actor,
        status=Grade.Status.PUBLISHED,
    ).select_related("version").prefetch_related("appeals").order_by("-version__version_no")


def get_grade(grade_id):
    try:
        return Grade.objects.select_related("version__submission__assignment__course").get(pk=grade_id)
    except Grade.DoesNotExist as exc:
        raise NotFoundError("成绩不存在") from exc


@transaction.atomic
def save_grade(actor, version_id, score, comment, request=None):
    version = teacher_version(actor, version_id)
    version = type(version).objects.select_for_update().get(pk=version.pk)
    if not version.is_valid:
        raise BusinessError("无效的提交版本不能评分")
    if resubmission_decisions().filter(version=version).exists():
        raise ConflictError("该版本已被要求重交，请在收到新版本后批改")
    grade = Grade.objects.filter(version=version).first()
    if grade and grade.status == Grade.Status.PUBLISHED:
        raise ConflictError("请先撤回已发布成绩，再修改")
    grade, _ = Grade.objects.update_or_create(
        version=version,
        defaults={"score": score, "comment": comment, "graded_by": actor,
                  "status": Grade.Status.DRAFT, "published_at": None, "automatic_zero": None},
    )
    log_operation(actor, action="grade.save", target_type="grade", target_id=grade.pk, request=request)
    return grade


@transaction.atomic
def change_grade(actor, grade_id, action, request=None):
    grade = get_grade(grade_id)
    version = teacher_version(actor, grade.version_id)
    type(version).objects.select_for_update().get(pk=version.pk)
    grade = Grade.objects.select_for_update().get(pk=grade.pk)
    if action == "publish":
        if resubmission_decisions().filter(version=version).exists():
            raise ConflictError("该版本已被要求重交，无法发布这份成绩")
        if grade.status != Grade.Status.DRAFT:
            raise ConflictError("只有草稿成绩可以发布")
        grade.status = Grade.Status.PUBLISHED
        grade.published_at = timezone.now()
    elif action == "withdraw":
        if grade.status != Grade.Status.PUBLISHED:
            raise ConflictError("只有已发布成绩可以撤回")
        grade.status = Grade.Status.WITHDRAWN
        grade.published_at = None
    else:
        raise BusinessError("非法操作")
    grade.save()
    log_operation(actor, action=f"grade.{action}", target_type="grade", target_id=grade.pk, request=request)
    return grade


@transaction.atomic
def submit_appeal(actor, grade_id, reason, request=None):
    grade = get_grade(grade_id)
    assignment = grade.version.submission.assignment
    ensure_assignment_access(actor, assignment)
    if get_role(actor) != UserRole.STUDENT or grade.version.submission.student_id != actor.pk:
        raise PermissionError("仅本人可以申诉")
    grade = Grade.objects.select_for_update().get(pk=grade.pk)
    if grade.status != Grade.Status.PUBLISHED:
        raise ConflictError("仅已发布的成绩可以申诉")
    if grade.appeals.filter(resolved_at__isnull=True).exists():
        raise ConflictError("已有待处理申诉")
    appeal = Appeal.objects.create(grade=grade, reason=reason, original_score=grade.score)
    log_operation(actor, action="appeal.create", target_type="appeal", target_id=appeal.pk, request=request)
    return appeal


@transaction.atomic
def resolve_appeal(actor, grade_id, appeal_id, reply, request=None):
    grade = get_grade(grade_id)
    teacher_version(actor, grade.version_id)
    try:
        appeal = Appeal.objects.select_for_update().get(pk=appeal_id, grade=grade)
    except Appeal.DoesNotExist as exc:
        raise NotFoundError("申诉不存在") from exc
    if appeal.resolved_at:
        raise ConflictError("申诉已处理")
    appeal.reply = reply
    appeal.resolved_at = timezone.now()
    appeal.save(update_fields=["reply", "resolved_at"])
    log_operation(actor, action="appeal.resolve", target_type="appeal", target_id=appeal.pk, request=request)
    return appeal


def grading_submission_versions():
    decisions = resubmission_decisions().filter(version_id=OuterRef("pk"))
    return latest_valid_submission_versions().annotate(requires_resubmission=Exists(decisions))


def gradable_latest_versions(assignment):
    versions = grading_submission_versions().filter(
        submission__assignment=assignment, requires_resubmission=False,
    )
    return Grade.objects.filter(version_id__in=versions.values("pk"))


def grading_progress(actor, assignment):
    if get_role(actor) != UserRole.TEACHER or assignment.course.teacher_id != actor.pk:
        raise PermissionError("仅本课程教师可发布成绩")
    versions = grading_submission_versions().filter(submission__assignment=assignment)
    submitted = versions.count()
    resubmissions = versions.filter(requires_resubmission=True)
    decisions = resubmission_decisions().filter(version_id=OuterRef("pk"))
    now = timezone.now()
    overdue = resubmissions.filter(
        Exists(decisions.filter(resubmit_deadline__lt=now)),
        ~Exists(decisions.filter(resubmit_deadline__gte=now)),
    ).count()
    resubmission_count = resubmissions.count()
    grades = gradable_latest_versions(assignment)
    drafts = grades.filter(status=Grade.Status.DRAFT).count()
    published = grades.filter(status=Grade.Status.PUBLISHED).count()
    from apps.assignments.models import AssignmentRecipient
    required = AssignmentRecipient.objects.filter(assignment=assignment, status="required").count()
    return {
        "required": required,
        "submitted": submitted,
        "drafts": drafts,
        "published": published,
        "ungraded": max(submitted - resubmission_count - drafts - published, 0),
        "awaiting_resubmission": resubmission_count - overdue,
        "resubmission_overdue": overdue,
        "all_published": submitted > 0 and published == submitted,
    }


@transaction.atomic
def publish_assignment(actor, assignment, request=None):
    grading_progress(actor, assignment)
    from apps.submissions.models import Submission
    list(Submission.objects.select_for_update().filter(assignment=assignment).order_by("pk").values_list("pk", flat=True))
    drafts = list(gradable_latest_versions(assignment).select_for_update().filter(status=Grade.Status.DRAFT))
    now = timezone.now()
    for grade in drafts:
        grade.status = Grade.Status.PUBLISHED
        grade.published_at = now
        grade.updated_at = now
        grade.save(update_fields=["status", "published_at", "updated_at"])
        log_operation(actor, action="grade.publish", target_type="grade", target_id=grade.pk, request=request)
    return len(drafts)
