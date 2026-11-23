import logging
import math

from django.db import transaction
from django.db.models import F

from apps.courses.services import ensure_course_teacher
from apps.submissions.models import SubmissionVersion
from apps.submissions.services import absolute_file_path
from config.api import BusinessError, ConflictError

from .engine import extract_text, similarities, tokenize
from .models import PlagiarismTask, SimilarityResult, TaskItem

logger = logging.getLogger(__name__)


@transaction.atomic
def create_task(actor, assignment, threshold):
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
    task = PlagiarismTask.objects.create(assignment=assignment, created_by=actor, threshold=threshold)
    TaskItem.objects.bulk_create([TaskItem(task=task, version=v) for v in versions])
    return task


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
        if len(valid) < 2:
            raise ValueError("成功解析的学生提交不足2份")
        scores = similarities(texts)
        with transaction.atomic():
            SimilarityResult.objects.bulk_create(
                [
                    SimilarityResult(
                        task=task, left=valid[i], right=valid[j], score=float(max(0, min(1, scores[i, j])))
                    )
                    for i in range(len(valid))
                    for j in range(i + 1, len(valid))
                ]
            )
            task.status = "completed"
            task.save(update_fields=["status"])
    except Exception:
        logger.exception("Plagiarism task failed: %s", task.pk)
        task.status = "failed"
        task.error = "成功解析的学生提交不足2份" if len(valid) < 2 else "计算失败，请检查服务日志后新建任务重试"
        task.save(update_fields=["status", "error"])
    return task
