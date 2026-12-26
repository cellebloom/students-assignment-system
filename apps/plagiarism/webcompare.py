"""Web-comparison service: search long sentences of one submission on the web.

Results are *snippet-level* evidence only: a search engine returns a short
snippet, which we score by token overlap with the sentence. It is a warning
signal for the teacher, never proof of copying.
"""
from __future__ import annotations

from django.db import transaction

from apps.assignments.models import AssignmentStatus
from apps.courses.services import ensure_course_teacher
from apps.submissions.models import SubmissionVersion
from apps.submissions.services import absolute_file_path
from config.api import BusinessError, ConflictError, NotFoundError

from .engine import extract_text
from .models import WebCompareHit, WebCompareTask
from .websearch import (
    WebSearchError,
    query_sentences,
    search,
    token_containment,
)

MAX_HITS_PER_SENTENCE = 3


def ensure_version_authority(actor, version: SubmissionVersion) -> None:
    ensure_course_teacher(actor, version.submission.assignment.course)


def ensure_version_text(version: SubmissionVersion) -> str:
    text = version.extracted_text
    if not text:
        try:
            text = extract_text(absolute_file_path(version))
        except Exception as exc:  # noqa: BLE001 - surfaced as a business error
            raise BusinessError(f"无法解析该提交的文本：{exc}") from exc
        SubmissionVersion.objects.filter(pk=version.pk).update(extracted_text=text, parse_status="success")
    return text


@transaction.atomic
def create_web_task(actor, version: SubmissionVersion, threshold: float):
    ensure_version_authority(actor, version)
    assignment = version.submission.assignment
    if assignment.status == AssignmentStatus.DRAFT:
        raise BusinessError("草稿作业不能做网上比对")
    if not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise BusinessError("阈值必须是0到1之间的数值")
    return WebCompareTask.objects.create(
        assignment=assignment, version=version, created_by=actor, threshold=threshold,
    )


def run_web_task(actor, task: WebCompareTask):
    ensure_course_teacher(actor, task.assignment.course)
    if not WebCompareTask.objects.filter(pk=task.pk, status=WebCompareTask.Status.PENDING).update(
        status=WebCompareTask.Status.RUNNING
    ):
        raise ConflictError("该网上比对任务已执行或正在执行，请新建任务重试")
    return _run(task)


def _run(task: WebCompareTask) -> WebCompareTask:
    try:
        text = ensure_version_text(task.version)
        sentences = query_sentences(text)
        if not sentences:
            raise WebSearchError("该提交中没有足够长的句子可供网上检索")
        hits_created = 0
        for sentence in sentences:
            results = search(sentence)
            best = []
            for item in results:
                score = token_containment(sentence, item["title"] + " " + item["snippet"])
                if score > 0:
                    best.append((score, item))
            best.sort(key=lambda pair: pair[0], reverse=True)
            for score, item in best[:MAX_HITS_PER_SENTENCE]:
                WebCompareHit.objects.create(
                    task=task, sentence=sentence, query=sentence[:255],
                    title=item["title"][:300], url=item["url"][:500], snippet=item["snippet"],
                    score=score, flagged=score >= task.threshold,
                )
                hits_created += 1
        task.status = WebCompareTask.Status.COMPLETED
        task.checked_sentences = len(sentences)
        task.summary = f"检索 {len(sentences)} 个句子，返回 {hits_created} 条相似结果"
        task.error = ""
    except WebSearchError as exc:
        task.status = WebCompareTask.Status.FAILED
        task.error = str(exc)[:255]
    except Exception:  # noqa: BLE001 - recorded on the task, never silent
        task.status = WebCompareTask.Status.FAILED
        task.error = "网上比对执行失败，请稍后重试"
    task.save()
    return task


def get_web_task_or_404(task_id: int, actor) -> WebCompareTask:
    task = WebCompareTask.objects.filter(pk=task_id).first()
    if task is None:
        raise NotFoundError("网上比对任务不存在")
    ensure_course_teacher(actor, task.assignment.course)
    return task


def web_report(task: WebCompareTask) -> dict:
    hits = list(task.hits.order_by("-score", "id"))
    return {
        "id": task.pk,
        "assignment_id": task.assignment_id,
        "version_id": task.version_id,
        "status": task.status,
        "threshold": task.threshold,
        "error": task.error,
        "checked_sentences": task.checked_sentences,
        "summary": task.summary,
        "hit_count": len(hits),
        "flagged_count": sum(1 for hit in hits if hit.flagged),
        "hits": [
            {
                "id": hit.pk, "sentence": hit.sentence, "title": hit.title, "url": hit.url,
                "snippet": hit.snippet, "score": hit.score, "flagged": hit.flagged,
            }
            for hit in hits
        ],
    }
