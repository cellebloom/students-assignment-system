"""Stage 2: local code similarity task lifecycle.

Separate pipeline from text plagiarism and web comparison. Evidence produced
here is exclusively Local Code Similarity (shared-code indicator between
submissions of this system); it never creates grades, punishments or
plagiarism findings — teachers review manually.

Reuses the established execution-ownership pattern (_claim_task /
StaleWorkerConflict / token-guarded final transaction) so an obsolete worker
can never overwrite a newer execution's results.
"""

import logging
import time
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.assignments.models import AssignmentStatus
from apps.courses.services import ensure_course_teacher
from apps.submissions.models import SubmissionVersion
from apps.submissions.services import absolute_file_path
from config.api import BusinessError, ConflictError, NotFoundError

from . import codeengine, codecompare_algo
from .models import CodeCompareItem, CodeCompareTask, CodeSimilarityResult
from .services import StaleWorkerConflict, _claim_task

logger = logging.getLogger(__name__)

MAX_SUBMISSIONS = 100
SAME_STUDENT_ERROR = "same_student：同一学生的提交不参与互相比较"
UNSUPPORTED_LANGUAGE_ERROR = "unsupported_language：不支持的代码语言"
PARSE_ERROR_PREFIX = "parse_error"


def _extension_of(version: SubmissionVersion) -> str:
    from pathlib import Path
    return Path(version.original_name).suffix.lower().lstrip(".")


def _language_of(version: SubmissionVersion):
    return codeengine.LANGUAGE_BY_SUFFIX.get(_extension_of(version))


def create_code_task(actor, assignment, threshold=0.5):
    """Create a code comparison task snapshotting eligible programming submissions."""
    ensure_course_teacher(actor, assignment.course)
    if assignment.status == AssignmentStatus.DRAFT:
        raise BusinessError("草稿作业不能进行代码查重")
    if not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise BusinessError("阈值必须是0到1之间的数值")
    versions = list(
        SubmissionVersion.objects.filter(
            submission__assignment=assignment, is_valid=True,
            version_no=F("submission__latest_version_no"),
        ).order_by("id")
    )
    if not 2 <= len(versions) <= MAX_SUBMISSIONS:
        raise BusinessError(f"每次代码查重需要2至{MAX_SUBMISSIONS}名学生的最新有效提交")

    task = CodeCompareTask.objects.create(
        assignment=assignment, created_by=actor, threshold=threshold,
    )
    items = []
    for version in versions:
        language = _language_of(version)
        if language is None:
            items.append(CodeCompareItem(
                task=task, version=version, status="skipped",
                error=UNSUPPORTED_LANGUAGE_ERROR, language="",
            ))
        else:
            items.append(CodeCompareItem(task=task, version=version, language=language))
    CodeCompareItem.objects.bulk_create(items)
    eligible = sum(1 for item in items if item.status == "pending")
    if eligible < 2:
        CodeCompareItem.objects.filter(task=task, status="pending").update(
            status="skipped",
            error="insufficient_eligible_submissions：可比较的编程提交不足2份，任务未能执行",
        )
        task.status = CodeCompareTask.Status.FAILED
        task.error = (
            "可进行代码比较的提交不足2份：不支持的文件类型（仅支持 "
            "PY/JS/JAVA/C/C++）不参与代码查重。请查看排除明细。"
        )
        task.save(update_fields=["status", "error"])
    return task


def _tokenize_item(item) -> tuple[list, list]:
    """Tokenize the stored file for one item; returns (tokens, values)."""
    source = codeengine.read_source(absolute_file_path(item.version))
    tokens = codeengine.tokenize_code(source, item.language)
    if not codeengine.comparable_tokens(tokens):
        raise codeengine.CodeTokenError("未提取到可比较的代码词法单元")
    return tokens, codeengine.comparable_values(tokens)


def _compare_pair(left_pack, right_pack):
    fp_left = codecompare_algo.build_fingerprints(
        left_pack["item"].version_id, left_pack["item"].language, left_pack["values"])
    fp_right = codecompare_algo.build_fingerprints(
        right_pack["item"].version_id, right_pack["item"].language, right_pack["values"])
    containment, jaccard, shared = codecompare_algo.similarity(fp_left, fp_right)
    fragments = []
    if shared:
        fragments = codecompare_algo.matched_fragments(
            left_pack["tokens"], right_pack["tokens"], fp_left, fp_right, shared)
    return containment, jaccard, fp_left, fp_right, fragments, shared


def run_code_task(actor, task: CodeCompareTask):
    """Execute a code comparison task under the execution-ownership protocol."""
    ensure_course_teacher(actor, task.assignment.course)
    token = _claim_task(CodeCompareTask, task.pk)
    return _run(task, token)


def _run(task: CodeCompareTask, token: str):
    started = time.monotonic()
    packs = []           # tokenized eligible items
    item_errors = []     # (item_id, status, error) for skipped/failed rows
    try:
        for item in task.items.select_related("version__submission__student").all():
            if item.status == "skipped":
                continue  # immutable terminal state
            try:
                tokens, values = _tokenize_item(item)
                packs.append({
                    "item": item, "tokens": tokens, "values": values,
                    "student_id": item.version.submission.student_id,
                    "sha": item.version.sha256,
                    "language": item.language,
                })
            except codeengine.CodeTokenError as exc:
                item_errors.append((item.pk, "failed", f"parse_error：{exc}"))
            except FileNotFoundError:
                item_errors.append((item.pk, "failed", "parse_error：提交文件已丢失"))
            except NotFoundError as exc:
                item_errors.append((item.pk, "failed", f"parse_error：{exc}"))
            except OSError as exc:
                logger.warning("Code file read failed for item=%s: %s", item.pk, exc)
                item_errors.append((item.pk, "failed", "parse_error：文件读取失败"))

        results = []
        for i in range(len(packs)):
            for j in range(i + 1, len(packs)):
                left_pack, right_pack = packs[i], packs[j]
                if left_pack["language"] != right_pack["language"]:
                    continue  # never compare different languages
                if left_pack["student_id"] == right_pack["student_id"]:
                    continue  # never compare the same student's submissions
                if left_pack["sha"] == right_pack["sha"]:
                    containment, jaccard = 1.0, 1.0
                    fp_left = fp_right = None
                    shared = set()
                    fragments = [{
                        "left_start_line": 1, "left_end_line": 1,
                        "right_start_line": 1, "right_end_line": 1,
                        "token_count": len(left_pack["tokens"]),
                        "left_preview": "文件内容完全相同（SHA-256 一致）",
                        "right_preview": "",
                    }]
                else:
                    containment, jaccard, fp_left, fp_right, fragments, shared = _compare_pair(left_pack, right_pack)
                if containment >= task.threshold or jaccard >= task.threshold:
                    results.append({
                        "left": left_pack["item"].version,
                        "right": right_pack["item"].version,
                        "score": containment,
                        "jaccard": jaccard,
                        "fragments": fragments,
                        "shared": len(shared),
                        "left_count": fp_left and len(fp_left.fingerprints) or 0,
                        "right_count": fp_right and len(fp_right.fingerprints) or 0,
                    })

        with transaction.atomic():
            guarded = CodeCompareTask.objects.select_for_update().get(pk=task.pk)
            if guarded.execution_token != token or guarded.status != CodeCompareTask.Status.RUNNING:
                raise StaleWorkerConflict()
            for item_pk, status, error in item_errors:
                CodeCompareItem.objects.filter(pk=item_pk).update(status=status, error=error)
            CodeSimilarityResult.objects.bulk_create([
                CodeSimilarityResult(
                    task=task, left=row["left"], right=row["right"], score=row["score"],
                    jaccard=row["jaccard"], fragments=row["fragments"],
                    shared_fingerprints=row["shared"],
                    left_fingerprints=row["left_count"],
                    right_fingerprints=row["right_count"],
                ) for row in results
            ])
            elapsed = time.monotonic() - started
            guarded.status = CodeCompareTask.Status.COMPLETED
            guarded.summary = (
                f"比较 {len(packs)} 份编程提交（{len(packs) * (len(packs) - 1) // 2} 对），"
                f"{len(results)} 对达到阈值 {task.threshold:.2f}；"
                f"{len(item_errors)} 份解析失败。耗时 {elapsed:.1f}s。"
                "结果仅为代码相似度指标，不构成抄袭认定。"
            )
            guarded.completed_at = timezone.now()
            guarded.save()
            task.status = guarded.status
    except StaleWorkerConflict:
        logger.warning("Obsolete worker aborted for code task %s; results discarded.", task.pk)
        raise ConflictError("任务已被重新接管，本次执行结果已丢弃")
    except Exception:
        logger.exception("Code comparison task failed: %s", task.pk)
        try:
            with transaction.atomic():
                guarded = CodeCompareTask.objects.select_for_update().get(pk=task.pk)
                if guarded.execution_token != token or guarded.status != CodeCompareTask.Status.RUNNING:
                    raise StaleWorkerConflict()
                for item_pk, status, error in item_errors:
                    CodeCompareItem.objects.filter(pk=item_pk).update(status=status, error=error)
                guarded.status = CodeCompareTask.Status.FAILED
                guarded.error = "代码比较执行失败，请检查服务日志后新建任务重试"
                guarded.save()
        except StaleWorkerConflict:
            logger.warning("Obsolete worker aborted code task %s failure path.", task.pk)
            raise ConflictError("任务已被重新接管，本次执行结果已丢弃")
    return task


def code_report(task: CodeCompareTask) -> dict:
    """Teacher-facing report; evidence level is explicitly local similarity."""
    items = list(task.items.select_related("version__submission__student__profile",
                                           "version__submission__assignment__course"))
    item_rows = []
    for item in items:
        v = item.version
        user = v.submission.student
        item_rows.append({
            "version_id": v.pk,
            "version_no": v.version_no,
            "student": user.username,
            "name": getattr(getattr(user, "profile", None), "display_name", "") or user.username,
            "filename": v.original_name,
            "language": item.language,
            "status": item.status,
            "error": item.error,
        })
    results = list(task.results.select_related("left__submission__student__profile",
                                               "right__submission__student__profile"))
    result_rows = []
    for row in results:
        def describe(version):
            user = version.submission.student
            return {
                "version_id": version.pk,
                "version_no": version.version_no,
                "student": user.username,
                "name": getattr(getattr(user, "profile", None), "display_name", "") or user.username,
                "filename": version.original_name,
            }
        result_rows.append({
            "id": row.pk,
            "left": describe(row.left),
            "right": describe(row.right),
            "score": row.score,
            "jaccard": row.jaccard,
            "evidence_level": row.evidence_level,
            "fragments": row.fragments,
            "flagged": row.score >= task.threshold,
        })
    result_rows.sort(key=lambda r: r["score"], reverse=True)
    return {
        "id": task.pk,
        "status": task.status,
        "threshold": task.threshold,
        "algorithm": task.algorithm,
        "error": task.error,
        "summary": task.summary,
        "items": item_rows,
        "eligible_count": sum(1 for r in item_rows if r["status"] == "pending"),
        "skipped_count": sum(1 for r in item_rows if r["status"] == "skipped"),
        "failed_count": sum(1 for r in item_rows if r["status"] == "failed"),
        "results": result_rows,
        "result_count": len(result_rows),
        "evidence_note": (
            "代码相似度结果仅是教师复核的指标，不是自动抄袭认定。"
            "相似代码可能来自模板、常见解法或独立开发。"
        ),
    }


def get_code_task_or_404(task_id: int, actor) -> CodeCompareTask:
    from django.shortcuts import get_object_or_404
    from config.api import NotFoundError

    task = CodeCompareTask.objects.filter(pk=task_id).first()
    if task is None:
        raise NotFoundError("代码查重任务不存在")
    ensure_course_teacher(actor, task.assignment.course)
    return task
