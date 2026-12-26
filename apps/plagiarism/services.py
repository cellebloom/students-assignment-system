import logging
import math
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.assignments.models import EXACT_MATCH_RESUBMISSION_DAYS, ExactMatchTreatment
from apps.courses.services import ensure_course_teacher
from apps.submissions.models import SubmissionVersion
from apps.submissions.services import absolute_file_path
from config.api import BusinessError, ConflictError

from .engine import extract_text, fragment_excerpt, matching_fragments, similarities, tokenize
from .models import PlagiarismTask, SimilarityResult, TaskItem
from .review import decide

logger = logging.getLogger(__name__)


@transaction.atomic
def create_task(actor, assignment, threshold, include_history=False):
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
    if not 2 <= len(versions) <= 100:
        raise BusinessError("每次查重需要2至100名学生的最新有效提交")
    task = PlagiarismTask.objects.create(
        assignment=assignment, created_by=actor, threshold=threshold, include_history=bool(include_history),
    )
    TaskItem.objects.bulk_create([TaskItem(task=task, version=v) for v in versions])
    if include_history:
        history_versions = historical_versions(assignment)
        TaskItem.objects.bulk_create(
            [TaskItem(task=task, version=v, scope=TaskItem.Scope.HISTORY) for v in history_versions]
        )
    return task


def historical_versions(assignment):
    """Latest valid versions from other semesters of the same course.

    Same course = same course name or same course code (a course is re-offered
    in a new semester as a separate Course row). Only versions that are the
    student's latest valid submission for an assignment published in another
    semester are used. Overlapping students (e.g. repeaters) are skipped so a
    self-comparison never happens.
    """
    from apps.courses.services import related_courses

    related = list(related_courses(assignment.course))
    if not related:
        return []
    current_students = set(
        SubmissionVersion.objects.filter(
            submission__assignment=assignment, is_valid=True, version_no=F("submission__latest_version_no")
        ).values_list("submission__student_id", flat=True)
    )
    candidates = (
        SubmissionVersion.objects.filter(
            submission__assignment__course__in=related,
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
    return versions[:100]


def run_task(actor, task):
    ensure_course_teacher(actor, task.assignment.course)
    if not PlagiarismTask.objects.filter(pk=task.pk, status="pending").update(status="running"):
        raise ConflictError("任务已执行或正在执行，请新建任务重试")
    valid, texts = [], []
    try:
        for item in task.items.select_related("version"):
            try:
                text = extract_text(absolute_file_path(item.version))
                if not tokenize(text):
                    raise ValueError("没有可比较的有效词语")
                item.status = "success"
                SubmissionVersion.objects.filter(pk=item.version_id).update(extracted_text=text, parse_status="success")
                valid.append(item)
                texts.append(text)
            except Exception:
                logger.warning("Text extraction failed for task=%s item=%s", task.pk, item.pk)
                item.status = "failed"
                item.error = "解析失败：请检查格式、编码、文件完整性及查重限制"
                SubmissionVersion.objects.filter(pk=item.version_id).update(parse_status="failed", extracted_text=None)
            item.save(update_fields=["status", "error"])
        current = [i for i, item in enumerate(valid) if item.scope == TaskItem.Scope.CURRENT]
        history = [i for i, item in enumerate(valid) if item.scope == TaskItem.Scope.HISTORY]
        if len(current) < 2:
            raise ValueError("成功解析的学生提交不足2份")
        scores = similarities(texts) if texts else None
        results, exact_pairs = [], []
        for i in current:
            for j in range(i + 1, len(valid)):
                left_item, right_item = valid[i], valid[j]
                identical = texts[i] == texts[j]
                score = 1.0 if identical else float(max(0, min(1, scores[i, j])))
                result = SimilarityResult(task=task, left=left_item, right=right_item, score=score)
                results.append(result)
                # Automatic exact-match policy applies to current-vs-current only:
                # a match against a previous year is evidence for the teacher,
                # not an automatic penalty in this semester.
                if identical and right_item.scope == TaskItem.Scope.CURRENT:
                    exact_pairs.append(result)
        with transaction.atomic():
            SimilarityResult.objects.bulk_create(results)
            task.status = "completed"
            task.save(update_fields=["status"])
            if exact_pairs:
                apply_exact_match_policy(actor, task.assignment, exact_pairs)
    except Exception:
        logger.exception("Plagiarism task failed: %s", task.pk)
        task.status = "failed"
        task.error = "成功解析的学生提交不足2份" if len(valid) < 2 else "计算失败，请检查服务日志后新建任务重试"
        task.save(update_fields=["status", "error"])
    return task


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
