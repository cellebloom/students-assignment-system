from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.assignments.services import ensure_assignment_access
from apps.audit.services import log_operation
from apps.plagiarism.review import resubmission_decisions
from apps.submissions.services import get_version_or_404, latest_valid_submission_versions
from config.api import BusinessError, ConflictError, NotFoundError, PermissionError

from .models import Appeal, Grade
from apps.assignments.models import Assignment, AssignmentRecipient
from apps.courses.models import Course
from apps.submissions.services import unsubmitted_recipients


def teacher_assignment(actor, pk):
    from apps.assignments.services import get_assignment_or_404
    assignment = get_assignment_or_404(pk)
    if get_role(actor) != UserRole.TEACHER or assignment.course.teacher_id != actor.pk:
        raise PermissionError("仅本课程教师可以操作")
    ensure_assignment_access(actor, assignment)
    Course.objects.select_for_update().get(pk=assignment.course_id)
    return Assignment.objects.select_for_update().get(pk=pk)


def missing_recipient(actor, pk, lock=False):
    try:
        recipient = AssignmentRecipient.objects.select_related("assignment__course", "student").get(pk=pk)
    except AssignmentRecipient.DoesNotExist:
        raise NotFoundError("应交学生不存在")
    assignment = recipient.assignment
    if lock:
        assignment = teacher_assignment(actor, assignment.pk)
    if get_role(actor) != UserRole.TEACHER or assignment.course.teacher_id != actor.pk:
        raise PermissionError("仅本课程教师可以评分")
    ensure_assignment_access(actor, assignment)
    if assignment.status not in ("published", "closed") or not assignment.deadline:
        raise ConflictError("作业尚未发布")
    if assignment.deadline > timezone.now() and (lock or not Grade.objects.filter(recipient=recipient).exists()):
        raise ConflictError("作业截止后才可为未提交学生评分")
    if not unsubmitted_recipients(assignment).filter(pk=pk).exists():
        raise ConflictError("名单已变化，请刷新提交名单")
    return recipient


@transaction.atomic
def save_missing(actor, pk, score, comment, request=None):
    recipient = missing_recipient(actor, pk, lock=True)
    if Grade.objects.filter(recipient=recipient).filter(
        Q(status="published") | Q(makeup_until__gte=timezone.now())
    ).exists():
        raise ConflictError("成绩已发布或正在等待补交")
    grade, _ = Grade.objects.update_or_create(recipient=recipient, defaults={
        "score": score, "comment": comment, "graded_by": actor, "status": "draft", "published_at": None,
    })
    log_operation(actor, action="grade.save", target_type="grade", target_id=grade.pk, request=request)
    return grade


@transaction.atomic
def change_collection(actor, pk, action, due=None, request=None):
    assignment = teacher_assignment(actor, pk)
    now = timezone.now()
    if action == "reopen":
        if assignment.status != "closed" or not due or due <= now:
            raise BusinessError("请为已关闭的作业设置未来的截止时间")
        assignment.status = "published"
        assignment.deadline = due
        assignment.save(update_fields=["status", "deadline", "updated_at"])
        log_operation(actor, action="assignment.reopen", target_type="assignment", target_id=pk,
                      detail={"deadline": due.isoformat()}, request=request)
        return 0
    if action != "close-zero" or assignment.status not in ("published", "closed") or assignment.deadline > now:
        raise ConflictError("仅截止后的作业可以关闭并记零分")
    missing = list(unsubmitted_recipients(assignment).filter(missing_grade__isnull=True))
    assignment.status = "closed"
    assignment.save(update_fields=["status", "updated_at"])
    Grade.objects.bulk_create([Grade(recipient=r, score=0, graded_by=actor, comment="未提交作业") for r in missing])
    log_operation(actor, action="assignment.close_zero", target_type="assignment", target_id=pk,
                  detail={"title": assignment.title, "count": len(missing), "recipient_ids": [r.pk for r in missing]}, request=request)
    return len(missing)


def active_makeups():
    from apps.submissions.models import Submission
    submitted = Submission.objects.filter(assignment_id=OuterRef("recipient__assignment_id"),
                                          student_id=OuterRef("recipient__student_id"), latest_version_no__isnull=False)
    return Grade.objects.filter(makeup_until__gte=timezone.now()).filter(
        Q(recipient__status="required") & ~Exists(submitted) |
        Q(version__version_no=F("version__submission__latest_version_no"))
    )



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
        Q(version__submission__assignment=assignment, version__submission__student=actor) |
        Q(recipient__assignment=assignment, recipient__student=actor),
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
    version = None
    if grade.recipient_id:
        missing_recipient(actor, grade.recipient_id, lock=True)
    else:
        version = teacher_version(actor, grade.version_id)
        type(version).objects.select_for_update().get(pk=version.pk)
    grade = Grade.objects.select_for_update().get(pk=grade.pk)
    if grade.makeup_until and grade.makeup_until >= timezone.now():
        raise ConflictError("正在等待补交")
    if action == "publish":
        if version and resubmission_decisions().filter(version=version).exists():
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
    assignment = grade.owner.assignment
    ensure_assignment_access(actor, assignment)
    if get_role(actor) != UserRole.STUDENT or grade.owner.student_id != actor.pk:
        raise PermissionError("仅本人可以申诉")
    grade = Grade.objects.select_for_update().get(pk=grade.pk)
    if grade.status != Grade.Status.PUBLISHED:
        raise ConflictError("仅已发布的成绩可以申诉")
    if grade.makeup_until and grade.makeup_until >= timezone.now():
        raise ConflictError("已允许补交，请在期限内提交作业")
    if grade.appeals.filter(resolved_at__isnull=True).exists():
        raise ConflictError("已有待处理申诉")
    appeal = Appeal.objects.create(grade=grade, reason=reason, original_score=grade.score)
    log_operation(actor, action="appeal.create", target_type="appeal", target_id=appeal.pk, request=request)
    return appeal


@transaction.atomic
def resolve_appeal(actor, grade_id, appeal_id, reply, request=None, decision="keep", new_score=None, due=None):
    grade = get_grade(grade_id)
    teacher_assignment(actor, grade.owner.assignment_id)
    if grade.recipient_id:
        missing_recipient(actor, grade.recipient_id)
    else:
        teacher_version(actor, grade.version_id)
    grade = Grade.objects.select_for_update().get(pk=grade.pk)
    try:
        appeal = Appeal.objects.select_for_update().get(pk=appeal_id, grade=grade)
    except Appeal.DoesNotExist as exc:
        raise NotFoundError("申诉不存在") from exc
    if appeal.resolved_at:
        raise ConflictError("申诉已处理")
    if decision == "adjust":
        if new_score is None or not 0 <= new_score <= 100 or grade.status != "published":
            raise BusinessError("请为已发布成绩填写 0 至 100 的分数")
        grade.score = new_score
        grade.save(update_fields=["score", "updated_at"])
        reply = f"成绩调整为 {new_score} 分。{reply}"
    elif decision == "makeup":
        if not due or due <= timezone.now() or grade.status != "published":
            raise BusinessError("请为已发布成绩设置未来的补交截止时间")
        if grade.version_id and grade.version.version_no != grade.version.submission.latest_version_no:
            raise ConflictError("仅最新版本可以申请补交")
        grade.makeup_until = due
        grade.save(update_fields=["makeup_until", "updated_at"])
        reply = f"已允许补交，截止时间 {timezone.localtime(due):%Y-%m-%d %H:%M}。{reply}"
    appeal.reply = reply
    appeal.resolved_at = timezone.now()
    appeal.save(update_fields=["reply", "resolved_at"])
    log_operation(actor, action="appeal.resolve", target_type="appeal", target_id=appeal.pk, detail={"decision": decision or "keep", "grade_id": grade.pk}, request=request)
    return appeal


def grading_submission_versions():
    decisions = resubmission_decisions().filter(version_id=OuterRef("pk"))
    return latest_valid_submission_versions().annotate(requires_resubmission=Exists(decisions))


def gradable_latest_versions(assignment):
    versions = grading_submission_versions().filter(
        submission__assignment=assignment, requires_resubmission=False,
    )
    eligible = Q(version_id__in=versions.values("pk"))
    if assignment.deadline and assignment.deadline <= timezone.now():
        eligible |= Q(recipient_id__in=unsubmitted_recipients(assignment).values("pk"))
    return Grade.objects.filter(eligible).exclude(makeup_until__gte=timezone.now())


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
    missing = unsubmitted_recipients(assignment)
    required = missing.count() + submitted
    waiting = active_makeups().filter(Q(recipient__assignment=assignment) | Q(version__submission__assignment=assignment)).count()
    due = assignment.deadline and assignment.deadline <= now
    return {
        "required": required,
        "submitted": submitted,
        "drafts": drafts,
        "published": published,
        "ungraded": max((required if due else submitted) - resubmission_count - drafts - published - waiting, 0),
        "missing": required - submitted,
        "zero_candidates": missing.filter(missing_grade__isnull=True).count(),
        "makeup": waiting,
        "awaiting_resubmission": resubmission_count - overdue,
        "resubmission_overdue": overdue,
        "all_published": required > 0 and published == required,
    }


@transaction.atomic
def publish_assignment(actor, assignment, request=None):
    assignment = teacher_assignment(actor, assignment.pk)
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
