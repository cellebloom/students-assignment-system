import logging
import math
import uuid
from datetime import timedelta

from pathlib import Path

from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.assignments.models import EXACT_MATCH_RESUBMISSION_DAYS, ExactMatchTreatment
from apps.courses.semesters import semester_order
from apps.courses.services import ensure_course_teacher, related_courses
from apps.submissions.models import SubmissionVersion
from apps.submissions.services import absolute_file_path
from config.api import BusinessError, ConflictError

from .engine import EXTRACTABLE_EXTENSIONS, extract_text, fragment_excerpt, matching_fragments, similarities, tokenize
from .models import PlagiarismTask, SimilarityResult, TaskItem
from .review import decide

logger = logging.getLogger(__name__)

# A running claim older than this may be taken over by a new execution. The
# threshold only controls how soon a stale claim is retried; correctness is
# guaranteed by the execution_token check, never by elapsed time.
STALE_RUNNING_MINUTES = 30

UNSUPPORTED_TYPE_ERROR = "unsupported_type：代码/暂不支持文本解析的文件类型，不参与文本查重"
INSUFFICIENT_COMPARABLE_ERROR = "insufficient_comparable_submissions：可比较提交不足2份，本次任务未能执行，该提交未参与文本比较"


def _extension_of(version: SubmissionVersion) -> str:
    return Path(version.original_name).suffix.lower().lstrip(".")


class StaleWorkerConflict(Exception):
    """An obsolete worker tried to finalize a task now owned by a newer claim."""


def _claim_stale_task(model, task_pk):
    """Atomically take over a running claim that started before the cutoff.

    Returns True when this request became the owner (the task is now pending
    again, ready for the normal claim step). Legacy rows without started_at
    (created before migration 0005) are also reclaimable.
    """
    cutoff = timezone.now() - timedelta(minutes=STALE_RUNNING_MINUTES)
    stale = model.objects.filter(pk=task_pk).filter(
        Q(status="running") & (Q(started_at__isnull=True) | Q(started_at__lt=cutoff)),
    )
    return bool(stale.update(status=_pending_value(model)))


def _claim_task(model, task_pk):
    """Atomically claim a task for execution.

    Returns the execution token when this request becomes the owner; raises
    ConflictError otherwise. A stale running claim (crashed worker) is first
    reset to pending inside the same atomic conditional update path, so a
    genuinely interrupted task becomes runnable again.
    """
    token = uuid.uuid4().hex
    claimed = model.objects.filter(pk=task_pk, status=_pending_value(model)).update(
        status=_running_value(model), execution_token=token, started_at=timezone.now(),
    )
    if claimed:
        return token
    if _claim_stale_task(model, task_pk):
        claimed = model.objects.filter(pk=task_pk, status=_pending_value(model)).update(
            status=_running_value(model), execution_token=token, started_at=timezone.now(),
        )
        if claimed:
            logger.warning("Reclaimed stale running task %s with a new execution token.", task_pk)
            return token
    raise ConflictError("任务已执行或正在执行，请新建任务重试")


def _pending_value(model):
    return model.Status.PENDING if hasattr(model, "Status") else "pending"


def _running_value(model):
    return model.Status.RUNNING if hasattr(model, "Status") else "running"


def run_task(actor, task):
    ensure_course_teacher(actor, task.assignment.course)
    token = _claim_task(PlagiarismTask, task.pk)
    valid, texts = [], []
    # In-memory buffers: nothing derived is written until the token-guarded
    # final transaction, so an obsolete worker can never touch the database.
    item_updates = []
    version_updates = []
    try:
        for item in task.items.filter(
            version__submission__assignment__course__teacher_id=task.assignment.course.teacher_id,
        ).select_related("version").order_by("pk"):
            if item.status == "skipped":
                # Immutable terminal state: never parsed, never re-written,
                # never touches the version's parse cache.
                continue
            try:
                text = extract_text(absolute_file_path(item.version))
                if not tokenize(text):
                    raise ValueError("没有可比较的有效词语")
                item.status = "success"
                version_updates.append({"pk": item.version_id, "extracted_text": text, "parse_status": "success"})
                valid.append(item)
                texts.append(text)
            except Exception:
                logger.warning("Text extraction failed for task=%s item=%s", task.pk, item.pk)
                item.status = "failed"
                item.error = "解析失败：请检查格式、编码、文件完整性及查重限制"
                version_updates.append({"pk": item.version_id, "extracted_text": None, "parse_status": "failed"})
            item_updates.append({"pk": item.pk, "status": item.status, "error": item.error})
        current = [i for i, item in enumerate(valid) if item.scope == TaskItem.Scope.CURRENT]
        history = [i for i, item in enumerate(valid) if item.scope == TaskItem.Scope.HISTORY]
        if not current or (len(current) < 2 and not (task.history_range and history)):
            raise ValueError("成功解析的可比较提交不足2份")
        scores = similarities(texts, current)
        results, exact_pairs = [], []
        for row, i in enumerate(current):
            for j in current[row + 1:] + history:
                left_item, right_item = valid[i], valid[j]
                identical = texts[i] == texts[j]
                score = 1.0 if identical else float(max(0, min(1, scores[row, j])))
                if task.history_range and right_item.scope == TaskItem.Scope.HISTORY and score < task.threshold:
                    continue
                result = SimilarityResult(task=task, left=left_item, right=right_item, score=score)
                results.append(result)
                # Automatic exact-match policy applies to current-vs-current only:
                # a match against a previous year is evidence for the teacher,
                # not an automatic penalty in this semester.
                if identical and right_item.scope == TaskItem.Scope.CURRENT:
                    exact_pairs.append(result)
        with transaction.atomic():
            guarded = PlagiarismTask.objects.select_for_update().get(pk=task.pk)
            if guarded.execution_token != token or guarded.status != "running":
                raise StaleWorkerConflict()
            _flush_version_updates(version_updates)
            for row in item_updates:
                TaskItem.objects.filter(pk=row["pk"]).update(status=row["status"], error=row["error"])
            SimilarityResult.objects.bulk_create(results)
            task.status = "completed"
            task.save(update_fields=["status"])
            if exact_pairs:
                apply_exact_match_policy(actor, task.assignment, exact_pairs)
    except StaleWorkerConflict:
        logger.warning("Obsolete worker aborted for task %s; results discarded.", task.pk)
        raise ConflictError("任务已被重新接管，本次执行结果已丢弃")
    except Exception:
        logger.exception("Plagiarism task failed: %s", task.pk)
        try:
            with transaction.atomic():
                guarded = PlagiarismTask.objects.select_for_update().get(pk=task.pk)
                if guarded.execution_token != token or guarded.status != "running":
                    raise StaleWorkerConflict()
                _flush_version_updates(version_updates)
                for row in item_updates:
                    TaskItem.objects.filter(pk=row["pk"]).update(status=row["status"], error=row["error"])
                task.status = "failed"
                task.error = "成功解析的可比较提交不足2份" if len(valid) < 2 else "计算失败，请检查服务日志后新建任务重试"
                task.save(update_fields=["status", "error"])
        except StaleWorkerConflict:
            logger.warning("Obsolete worker aborted for task %s; failure state discarded.", task.pk)
            raise ConflictError("任务已被重新接管，本次执行结果已丢弃")
    return task


def _flush_version_updates(version_updates):
    """Persist buffered parse results (cache + status) for this execution."""
    for row in version_updates:
        SubmissionVersion.objects.filter(pk=row["pk"]).update(
            extracted_text=row["extracted_text"], parse_status=row["parse_status"],
        )


@transaction.atomic
def create_task(actor, assignment, threshold, include_history=False, history_range=""):
    ensure_course_teacher(actor, assignment.course)
    if not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise BusinessError("阈值必须是0到1之间的有限数值")
    if assignment.status == "draft":
        raise BusinessError("草稿作业不能查重")
    versions = list(
        SubmissionVersion.objects.filter(
            submission__assignment=assignment, is_valid=True, version_no=F("submission__latest_version_no")
        ).order_by("id")
    )
    if history_range and history_range not in PlagiarismTask.HistoryRange.values:
        raise BusinessError("历史查重范围无效")
    # Accept the old API flag, but apply the same rules as the current menu.
    if include_history and not history_range:
        history_range = PlagiarismTask.HistoryRange.ALL
    include_history = bool(history_range)
    history_versions = historical_versions(assignment, history_range) if include_history else []
    if not versions or len(versions) > 100 or (len(versions) < 2 and not (history_range and history_versions)):
        raise BusinessError("查重需要至少两份可比较的提交，本次作业最多支持100份")
    supported = [v for v in versions if _extension_of(v) in EXTRACTABLE_EXTENSIONS]
    unsupported = [v for v in versions if _extension_of(v) not in EXTRACTABLE_EXTENSIONS]
    task = PlagiarismTask.objects.create(
        assignment=assignment, created_by=actor, threshold=threshold, include_history=include_history, history_range=history_range,
    )
    TaskItem.objects.bulk_create([TaskItem(task=task, version=v) for v in supported])
    TaskItem.objects.bulk_create(
        [TaskItem(task=task, version=v, status="skipped", error=UNSUPPORTED_TYPE_ERROR) for v in unsupported]
    )
    if history_versions:
        history_supported = [v for v in history_versions if _extension_of(v) in EXTRACTABLE_EXTENSIONS]
        history_unsupported = [v for v in history_versions if _extension_of(v) not in EXTRACTABLE_EXTENSIONS]
        TaskItem.objects.bulk_create(
            [TaskItem(task=task, version=v, scope=TaskItem.Scope.HISTORY) for v in history_supported]
        )
        TaskItem.objects.bulk_create(
            [
                TaskItem(task=task, version=v, scope=TaskItem.Scope.HISTORY,
                         status="skipped", error=UNSUPPORTED_TYPE_ERROR)
                for v in history_unsupported
            ]
        )
    if len(supported) < 2 and not (history_range and any(
        i.status == "pending" for i in task.items.all()
    )):
        # Directly-failed task: nothing may remain pending. Both CURRENT and
        # HISTORY supported items are recorded as skipped with an explicit
        # reason, alongside the unsupported_type skips.
        TaskItem.objects.filter(task=task, status="pending").update(
            status="skipped", error=INSUFFICIENT_COMPARABLE_ERROR,
        )
        task.status = "failed"
        task.error = (
            "可进行文本比较的提交不足2份：代码或不支持的文件类型（仅支持 TXT/MD/DOCX/PDF）"
            "不参与文本查重。"
            f"本次共 {len(unsupported)} 份不支持类型的提交未参与比较，请查看排除明细。"
        )
        task.save(update_fields=["status", "error"])
    return task


def historical_versions(assignment, history_range=PlagiarismTask.HistoryRange.ALL):
    """Select earlier offerings of this course and skip self-comparisons."""
    current_term = semester_order(assignment.course.semester)
    if current_term is None:
        return []
    selected_courses = []
    for course in related_courses(assignment.course):
        term = semester_order(course.semester)
        if term is None or term >= current_term:
            continue
        if history_range == PlagiarismTask.HistoryRange.RECENT and term < current_term - 6:
            continue
        selected_courses.append(course.pk)
    if not selected_courses:
        return []
    current_students = set(
        SubmissionVersion.objects.filter(
            submission__assignment=assignment, is_valid=True, version_no=F("submission__latest_version_no")
        ).values_list("submission__student_id", flat=True)
    )
    root_id = assignment.original_assignment_id or assignment.pk
    match = Q(submission__assignment_id=root_id) | Q(submission__assignment__original_assignment_id=root_id)
    # Older, manually created offerings have only the original title as a link.
    if assignment.original_assignment_id:
        match |= Q(submission__assignment__title__iexact=assignment.original_assignment.title,
                   submission__assignment__original_assignment__isnull=True)
    else:
        match |= Q(submission__assignment__title__iexact=assignment.title)
    candidates = (
        SubmissionVersion.objects.filter(
            match,
            submission__assignment__course_id__in=selected_courses,
            submission__assignment__status__in=["published", "closed"],
            is_valid=True,
            version_no=F("submission__latest_version_no"),
        )
        .exclude(submission__student_id__in=current_students)
        .select_related("submission__assignment__course", "submission__student")
        .order_by("submission__assignment__course__semester", "submission__assignment__course_id", "id")
    )
    seen = set()
    versions = []
    for version in candidates:
        key = (version.submission.student_id, version.sha256)
        if key in seen:
            continue
        seen.add(key)
        versions.append(version)
    return versions


def apply_exact_match_policy(actor, assignment, exact_pairs):
    treatment = assignment.exact_match_treatment
    if treatment not in ExactMatchTreatment.values or assignment.course.teacher_id != actor.pk or get_role(actor) != UserRole.TEACHER:
        return
    deadline = None
    if treatment == ExactMatchTreatment.RESUBMIT:
        deadline = timezone.now() + timedelta(days=EXACT_MATCH_RESUBMISSION_DAYS)
    first_match = {}
    for result in exact_pairs:
        for item in (result.left, result.right):
            first_match.setdefault(item.version.submission_id, (item.version_id, result))
    # Use the same submission lock order as batch grade publication.
    for submission_id in sorted(first_match):
        version_id, result = first_match[submission_id]
        decide(
            actor, result, version_id, "confirmed",
            "系统查重发现提取的全文与另一份提交完全相同，按本作业设置自动认定。",
            treatment, deadline=deadline, automatic=True,
        )


def get_similarity_result(result_id):
    return get_object_or_404(
        SimilarityResult.objects.select_related(
            "task__assignment__course",
            "left__version__submission__student__profile",
            "right__version__submission__student__profile",
        ),
        pk=result_id,
    )


def comparison_texts(actor, result):
    ensure_course_teacher(actor, result.task.assignment.course)
    for item in (result.left, result.right):
        if item.scope == TaskItem.Scope.HISTORY:
            ensure_course_teacher(actor, item.version.submission.assignment.course)
    if result.score < result.task.threshold:
        raise BusinessError("该配对未达到提醒阈值")

    left_text = result.left.version.extracted_text or ""
    right_text = result.right.version.extracted_text or ""
    if not left_text or not right_text:
        raise BusinessError("查重文本不存在，请重新执行查重")

    return left_text, right_text


def result_fragments(actor, result):
    """Return only meaningful matched excerpts for a flagged result pair."""
    left_text, right_text = comparison_texts(actor, result)
    return [
        {
            "left": fragment_excerpt(left_text, item["left_start"], item["left_end"]),
            "right": fragment_excerpt(right_text, item["right_start"], item["right_end"]),
        }
        for item in matching_fragments(left_text, right_text)
    ]
