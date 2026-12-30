"""Teacher decisions are scoped to the specific student and submitted version."""
from django.db import models, transaction
from django.utils import timezone
from django.utils.formats import date_format

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.assignments.services import ensure_assignment_access
from apps.audit.services import log_operation
from apps.grading.models import Grade
from apps.submissions.models import Submission, SubmissionVersion
from config.api import BusinessError, ConflictError, PermissionError

from .models import ReviewAppeal, ReviewDecision, SimilarityResult


# Keep the legacy model label for previously saved decisions.
ACTIVE_TREATMENT_CHOICES = (
    (ReviewDecision.Treatment.RESUBMIT, ReviewDecision.Treatment.RESUBMIT.label),
    (ReviewDecision.Treatment.DEDUCT, ReviewDecision.Treatment.DEDUCT.label),
    (ReviewDecision.Treatment.ZERO, ReviewDecision.Treatment.ZERO.label),
)

def ensure_reviewer(actor, assignment):
    if get_role(actor) != UserRole.TEACHER or assignment.course.teacher_id != actor.pk:
        raise PermissionError("仅本课程教师可以处理抄袭复核")


def ensure_review(actor, result):
    ensure_reviewer(actor, result.task.assignment)
    if result.task.status != "completed" or result.score < result.task.threshold:
        raise BusinessError("只能复核已完成任务中的高相似配对")


def apply_zero_grade(actor, decision, request, *, automatic=False):
    """Store a reversible zero score as a draft linked to this review."""
    grade = Grade.objects.select_for_update().filter(version_id=decision.version_id).first()
    if grade and grade.automatic_zero and grade.automatic_zero["decision_id"] == decision.pk:
        return
    if grade and grade.status == Grade.Status.PUBLISHED and grade.score != 0:
        raise ConflictError("请先在评分页撤回已发布的成绩，再录入零分")
    if grade and grade.status == Grade.Status.PUBLISHED:
        return
    previous = None
    if grade:
        previous = {
            "score": str(grade.score), "comment": grade.comment,
            "graded_by_id": grade.graded_by_id, "status": grade.status,
        }
    grade, _ = Grade.objects.update_or_create(version_id=decision.version_id, defaults={
        "graded_by": actor, "score": 0,
        "comment": "全文相同，按作业设置自动记零分。" if automatic else "查重人工复核后按零分处理。",
        "status": Grade.Status.DRAFT, "published_at": None,
        "automatic_zero": {"decision_id": decision.pk, "previous": previous},
    })
    log_operation(actor, action="grade.review_zero", target_type="grade", target_id=grade.pk,
                  detail={"decision_id": decision.pk}, request=request)


def undo_zero_grade(actor, decision, request):
    grade = Grade.objects.select_for_update().filter(version_id=decision.version_id).first()
    if not grade or not grade.automatic_zero or grade.automatic_zero["decision_id"] != decision.pk:
        return
    previous = grade.automatic_zero["previous"]
    grade_id = grade.pk
    if previous:
        grade.score = previous["score"]
        grade.comment = previous["comment"]
        grade.graded_by_id = previous["graded_by_id"]
        grade.status = previous["status"]
    elif grade.status == Grade.Status.DRAFT and not grade.appeals.exists():
        grade.delete()
        grade = None
    else:
        grade.status = Grade.Status.WITHDRAWN
    if grade:
        grade.published_at = None
        grade.automatic_zero = None
        grade.save()
    log_operation(actor, action="grade.undo_review_zero", target_type="grade", target_id=grade_id,
                  detail={"decision_id": decision.pk}, request=request)


@transaction.atomic
def decide(actor, result, version_id, action, reason, treatment="", deadline=None, request=None, *, automatic=False):
    ensure_review(actor, result)
    result = SimilarityResult.objects.select_for_update().get(pk=result.pk)
    pair_versions = {item.version_id: item for item in (result.left, result.right)}
    if version_id not in pair_versions:
        raise BusinessError("提交版本不属于该配对")
    # A cross-year pair may only judge the current-semester submission; the
    # previous year's work is historical evidence, not a student of this term.
    if pair_versions[version_id].scope == "history":
        raise BusinessError("往年提交为历史证据，只能复核本次作业的提交")
    if automatic:
        submission = Submission.objects.select_for_update().get(pk=pair_versions[version_id].version.submission_id)
    version = SubmissionVersion.objects.select_for_update().get(pk=version_id)
    if automatic and (
        not version.is_valid or version.version_no != submission.latest_version_no
        or ReviewDecision.objects.filter(version=version).exists()
        or Grade.objects.filter(version=version, status=Grade.Status.PUBLISHED).exists()
    ):
        return None
    decision = ReviewDecision.objects.filter(result=result, version_id=version_id).first()
    if action == "apply_zero":
        if not decision or decision.status != ReviewDecision.Status.CONFIRMED or decision.treatment != ReviewDecision.Treatment.ZERO:
            raise ConflictError("当前没有可补录零分的认定")
        if not version.is_valid:
            raise BusinessError("无效的提交版本不能评分")
        apply_zero_grade(actor, decision, request)
        return decision
    if action == "withdraw":
        if not decision or decision.status == ReviewDecision.Status.WITHDRAWN:
            raise ConflictError("当前没有可撤销的认定")
        previous = decision.status
        undo_zero_grade(actor, decision, request)
        decision.status = ReviewDecision.Status.WITHDRAWN
        decision.save(update_fields=["status", "updated_at"])
    else:
        if action not in ("confirmed", "dismissed") or not reason or len(reason) > 2000:
            raise BusinessError("请填写复核理由（最多2000字）")
        if decision and decision.status != ReviewDecision.Status.WITHDRAWN:
            raise ConflictError("请先撤销原复核结果，再重新认定")
        if ReviewDecision.objects.filter(version_id=version_id, status=ReviewDecision.Status.CONFIRMED).exclude(result=result).exists():
            raise ConflictError("这份提交已有抄袭认定，请打开原认定记录处理")
        if action == "confirmed":
            if treatment == ReviewDecision.Treatment.ZERO and not version.is_valid:
                raise BusinessError("无效的提交版本不能评分")
            if treatment not in dict(ACTIVE_TREATMENT_CHOICES):
                raise BusinessError("请选择处理方式")
            if treatment == "resubmit" and (deadline is None or deadline <= timezone.now()):
                raise BusinessError("重交截止时间必须晚于当前时间")
        else:
            treatment = ""
        if treatment != "resubmit":
            deadline = None
        previous = decision.status if decision else "pending"
        decision, _ = ReviewDecision.objects.update_or_create(result=result, version_id=version_id, defaults={
            "reviewer": actor, "status": action, "reason": reason, "treatment": treatment,
            "resubmit_deadline": deadline,
        })
        if action == "confirmed" and treatment == ReviewDecision.Treatment.ZERO:
            apply_zero_grade(actor, decision, request, automatic=automatic)
    log_operation(actor, action="plagiarism.review", target_type="review_decision", target_id=decision.pk,
                  detail={"previous": previous, "status": decision.status, "reason": reason,
                          "treatment": decision.treatment, "automatic": automatic}, request=request)
    return decision


def own_decisions(actor, assignment):
    ensure_assignment_access(actor, assignment)
    if get_role(actor) != UserRole.STUDENT:
        raise PermissionError("仅学生可查看本人的复核结果")
    return ReviewDecision.objects.filter(
        version__submission__assignment=assignment, version__submission__student=actor,
    ).select_related("version__submission").prefetch_related("appeals").order_by("-updated_at")


@transaction.atomic
def appeal_decision(actor, decision, reason, request=None):
    decision = ReviewDecision.objects.select_for_update().select_related("version__submission__assignment__course").get(pk=decision.pk)
    ensure_assignment_access(actor, decision.version.submission.assignment)
    if get_role(actor) != UserRole.STUDENT or decision.version.submission.student_id != actor.pk:
        raise PermissionError("仅本人可申诉")
    if decision.status != ReviewDecision.Status.CONFIRMED:
        raise ConflictError("仅已认定抄袭的记录可以申诉")
    if not reason or len(reason) > 2000:
        raise BusinessError("请填写有效申诉理由")
    if decision.appeals.filter(resolved_at__isnull=True).exists():
        raise ConflictError("已有待处理的申诉")
    if decision.appeals.filter(reason=reason).exists():
        raise ConflictError("请说明新增理由或证据，已有申诉内容已保存")
    appeal = ReviewAppeal.objects.create(decision=decision, reason=reason)
    log_operation(actor, action="plagiarism.appeal", target_type="review_appeal", target_id=appeal.pk, request=request)
    return appeal


@transaction.atomic
def reply_appeal(actor, appeal, *, reply, outcome, treatment="", deadline=None, request=None):
    decision = appeal.decision
    ensure_reviewer(actor, decision.version.submission.assignment)
    SubmissionVersion.objects.select_for_update().get(pk=decision.version_id)
    decision = ReviewDecision.objects.select_for_update().get(pk=decision.pk)
    appeal = ReviewAppeal.objects.select_for_update().get(pk=appeal.pk)
    if appeal.resolved_at:
        raise ConflictError("该申诉已处理")
    if outcome not in ReviewAppeal.Outcome.values or not reply or len(reply) > 2000:
        raise BusinessError("请选择处理结果并填写说明（最多2000字）")
    if decision.status != ReviewDecision.Status.CONFIRMED and outcome != ReviewAppeal.Outcome.REVOKE:
        raise ConflictError("该认定已撤销，请以撤销认定结案")

    if outcome == ReviewAppeal.Outcome.REVOKE:
        undo_zero_grade(actor, decision, request)
        decision.status = ReviewDecision.Status.WITHDRAWN
        decision.save(update_fields=["status", "updated_at"])
    elif outcome == ReviewAppeal.Outcome.ADJUST:
        if treatment not in dict(ACTIVE_TREATMENT_CHOICES):
            raise BusinessError("请选择调整后的处理方式")
        if treatment == ReviewDecision.Treatment.RESUBMIT and (not deadline or deadline <= timezone.now()):
            raise BusinessError("请填写晚于当前时间的重交截止时间")
        if treatment == ReviewDecision.Treatment.ZERO and not decision.version.is_valid:
            raise BusinessError("无效版本不能评分")
        if decision.treatment == ReviewDecision.Treatment.ZERO and treatment != ReviewDecision.Treatment.ZERO:
            undo_zero_grade(actor, decision, request)
        decision.treatment = treatment
        decision.resubmit_deadline = deadline if treatment == ReviewDecision.Treatment.RESUBMIT else None
        decision.save(update_fields=["treatment", "resubmit_deadline", "updated_at"])
        if treatment == ReviewDecision.Treatment.ZERO:
            apply_zero_grade(actor, decision, request)

    appeal.reply = reply
    appeal.outcome = outcome
    appeal.outcome_detail = ""
    if decision.status == ReviewDecision.Status.CONFIRMED:
        appeal.outcome_detail = decision.get_treatment_display()
        if decision.resubmit_deadline:
            local_deadline = timezone.localtime(decision.resubmit_deadline)
            appeal.outcome_detail += " · 重交截止 " + date_format(local_deadline, "Y-m-d H:i") + "（北京时间）"
    appeal.resolved_at = timezone.now()
    appeal.save(update_fields=["reply", "outcome", "outcome_detail", "resolved_at"])
    log_operation(actor, action="plagiarism.appeal_reply", target_type="review_appeal", target_id=appeal.pk,
                  detail={"outcome": outcome, "treatment": decision.treatment}, request=request)


def resubmission_decisions():
    return ReviewDecision.objects.filter(
        status=ReviewDecision.Status.CONFIRMED, treatment=ReviewDecision.Treatment.RESUBMIT,
    )


def resubmit_deadline(user, assignment):
    from apps.grading.services import active_makeups
    makeup = active_makeups().filter(
        models.Q(recipient__student=user, recipient__assignment=assignment) |
        models.Q(version__submission__student=user, version__submission__assignment=assignment)
    ).values_list("makeup_until", flat=True).first()
    return makeup or (resubmission_decisions().filter(
        version__submission__student=user, version__submission__assignment=assignment,
        version__version_no=models.F("version__submission__latest_version_no"),
        resubmit_deadline__gte=timezone.now(),
    ).order_by("-resubmit_deadline").values_list("resubmit_deadline", flat=True).first())
