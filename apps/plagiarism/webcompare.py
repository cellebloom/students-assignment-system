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
    normalize_url,
    query_sentences,
    safe_result_url,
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


def validate_task_version(version: SubmissionVersion) -> None:
    """P2: a web-comparison task may only target the student's current valid version."""
    if not version.is_valid:
        raise BusinessError("无效的提交版本不能进行网上比对")
    latest_no = version.submission.latest_version_no
    if latest_no is None or version.version_no != latest_no:
        raise BusinessError("只能对该学生当前最新的有效提交版本进行网上比对")


@transaction.atomic
def create_web_task(actor, version: SubmissionVersion, threshold: float):
    ensure_version_authority(actor, version)
    assignment = version.submission.assignment
    if assignment.status == AssignmentStatus.DRAFT:
        raise BusinessError("草稿作业不能做网上比对")
    if not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise BusinessError("阈值必须是0到1之间的数值")
    validate_task_version(version)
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


def _collect_hits(task: WebCompareTask, sentences: list[str]):
    """Search every sentence and build hit rows in memory; no DB write happens here."""
    rows = []
    skipped_urls = 0
    for sentence in sentences:
        results = search(sentence) or []
        best = []
        for item in results:
            url = safe_result_url(item.get("url"))
            if url is None:
                skipped_urls += 1
                continue
            title = str(item.get("title") or "")
            snippet = str(item.get("snippet") or "")
            score = token_containment(sentence, title + " " + snippet)
            if score > 0:
                best.append((score, title, snippet, url))
        best.sort(key=lambda row: row[0], reverse=True)
        for score, title, snippet, url in best[:MAX_HITS_PER_SENTENCE]:
            rows.append({
                "task": task,
                "sentence": sentence,
                "query": sentence[:255],
                "title": title[:300],
                "url": url[:500],
                "snippet": snippet,
                "score": score,
                "flagged": score >= task.threshold,
            })
    return rows, skipped_urls


def _run(task: WebCompareTask) -> WebCompareTask:
    try:
        version = SubmissionVersion.objects.select_related(
            "submission__assignment__course", "submission__student",
        ).get(pk=task.version_id)
        if not version.is_valid or version.version_no != version.submission.latest_version_no:
            raise WebSearchError("提交版本已失效或不是最新有效版本，请重新创建网上比对任务")
        text = ensure_version_text(version)
        sentences = query_sentences(text)
        if not sentences:
            raise WebSearchError("该提交中没有足够长的句子可供网上检索")
        rows, skipped_urls = _collect_hits(task, sentences)
        # Light task row: only the outcome is persisted once all searches finish.
        task.status = WebCompareTask.Status.COMPLETED
        task.checked_sentences = len(sentences)
        task.summary = f"检索 {len(sentences)} 个句子，返回 {len(rows)} 条相似结果"
        if skipped_urls:
            task.summary += f"，跳过 {skipped_urls} 条无效链接"
        task.error = ""
        with transaction.atomic():
            WebCompareHit.objects.bulk_create([WebCompareHit(**row) for row in rows])
            task.save()
    except WebSearchError as exc:
        WebCompareHit.objects.filter(task=task).delete()
        task.status = WebCompareTask.Status.FAILED
        task.error = str(exc)[:255]
        task.save(update_fields=["status", "error"])
    except Exception:  # noqa: BLE001 - recorded on the task, never silent
        WebCompareHit.objects.filter(task=task).delete()
        task.status = WebCompareTask.Status.FAILED
        task.error = "网上比对执行失败，请稍后重试"
        task.save(update_fields=["status", "error"])
    return task


def get_web_task_or_404(task_id: int, actor) -> WebCompareTask:
    task = WebCompareTask.objects.filter(pk=task_id).first()
    if task is None:
        raise NotFoundError("网上比对任务不存在")
    ensure_course_teacher(actor, task.assignment.course)
    return task


def _serialize_hit(hit) -> dict:
    return {
        "id": hit.pk, "sentence": hit.sentence, "title": hit.title, "url": hit.url,
        "snippet": hit.snippet, "score": hit.score, "flagged": hit.flagged,
    }


def _group_sources(hits: list) -> list[dict]:
    """Merge hits that point at the same normalized URL into one source entry."""
    grouped = {}
    order = []
    for hit in hits:
        key = normalize_url(hit.url) if safe_result_url(hit.url) else hit.url
        if key not in grouped:
            grouped[key] = {
                "url": hit.url, "title": hit.title, "snippet": hit.snippet,
                "matches": [], "max_score": 0.0, "average_score": 0.0, "flagged": False,
            }
            order.append(key)
        group = grouped[key]
        group["matches"].append({
            "id": hit.pk, "sentence": hit.sentence, "score": hit.score,
            "flagged": hit.flagged, "title": hit.title, "snippet": hit.snippet, "url": hit.url,
        })
        group["max_score"] = max(group["max_score"], hit.score)
        group["flagged"] = group["flagged"] or hit.flagged

    sources = []
    for key in order:
        group = grouped[key]
        matches = group["matches"]
        group["sentence_count"] = len({m["sentence"] for m in matches})
        group["average_score"] = sum(m["score"] for m in matches) / len(matches) if matches else 0.0
        # Keep the highest-scoring match's title/snippet visible at source level.
        top = max(matches, key=lambda m: m["score"])
        group["title"] = top["title"]
        group["snippet"] = top["snippet"]
        group["url"] = top["url"]
        sources.append(group)
    sources.sort(key=lambda s: (s["max_score"], s["average_score"]), reverse=True)
    return sources


def web_report(task: WebCompareTask) -> dict:
    hits = list(task.hits.order_by("-score", "id"))
    if task.status == WebCompareTask.Status.FAILED:
        # A failed task must never expose leftover/partial results.
        hits = []
    sources = _group_sources(hits)
    scores = [hit.score for hit in hits]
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
        "source_count": len(sources),
        "matched_sentence_count": len({hit.sentence for hit in hits}),
        "max_score": max(scores) if scores else 0.0,
        "average_score": (sum(scores) / len(scores)) if scores else 0.0,
        "flagged_count": sum(1 for hit in hits if hit.flagged),
        "hits": [_serialize_hit(hit) for hit in hits],
        "sources": sources,
    }
