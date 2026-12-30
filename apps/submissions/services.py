"""Submission services (FR05-FR07).

The service layer owns every business rule so views and API views only adapt
input/output (AI-04, R03). Upload failures never produce a valid version and
never count as a submission (AI-12, R07).
"""
from __future__ import annotations

import codecs
import hashlib
import logging
import mimetypes
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, Exists, F, IntegerField, Max, OuterRef, Prefetch, Q, Subquery, Value, When
from django.utils import timezone

from apps.accounts.services import get_display_name
from apps.assignments.models import Assignment, AssignmentRecipient, AssignmentStatus, LatePolicy, RecipientStatus
from apps.audit.services import log_operation
from apps.courses.models import Course, CourseMember, MemberStatus
from apps.courses.services import ensure_course_access, ensure_course_teacher, is_course_teacher
from config.api import BusinessError, ConflictError, ErrorCode, NotFoundError, PermissionError

from .models import ParseStatus, Submission, SubmissionStatus, SubmissionVersion

logger = logging.getLogger(__name__)

ALLOWED_MIME_TYPES = {
    "pdf": {"application/pdf"},
    "doc": {"application/msword", "application/octet-stream"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/zip"},
    "txt": {"text/plain", "application/octet-stream"},
    "md": {"text/markdown", "text/plain", "application/octet-stream"},
    "zip": {"application/zip", "application/x-zip-compressed", "application/octet-stream"},
    # Programming source files (Stage 1). Headers are accepted only when the
    # assignment explicitly allows them; DEFAULT_ALLOWED_EXTENSIONS is unchanged.
    "py": {
        "text/plain", "application/octet-stream",
        "text/x-python", "text/x-python-script", "application/x-python-code", "application/x-python",
    },
    "js": {
        "text/plain", "application/octet-stream",
        "text/javascript", "application/javascript", "application/x-javascript",
        "text/ecmascript", "application/ecmascript",
    },
    "java": {
        "text/plain", "application/octet-stream",
        "text/x-java-source", "text/x-java", "application/x-java-source",
    },
    "c": {
        "text/plain", "application/octet-stream",
        "text/x-c", "text/x-csrc", "text/x-chdr", "application/x-c",
    },
    "cpp": {
        "text/plain", "application/octet-stream",
        "text/x-c++", "text/x-c++src", "text/x-c++hdr", "application/x-c++",
        "text/x-cpp", "text/x-cpp-src",
    },
    "h": {
        "text/plain", "application/octet-stream",
        "text/x-c", "text/x-chdr", "text/x-csrc", "text/x-c++hdr", "text/x-c++",
    },
    "hpp": {
        "text/plain", "application/octet-stream",
        "text/x-c++", "text/x-c++hdr", "text/x-c++src", "text/x-cpp",
    },
}
CODE_EXTENSIONS = frozenset({"py", "js", "java", "c", "cpp", "h", "hpp"})
# Disallowed control characters in source files (C0 minus \t \n \r \f, plus DEL).
# NUL (U+0000) is rejected by the same rule; tabs/newlines/CR/FF are legitimate.
DISALLOWED_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
CHUNK_SIZE = 64 * 1024
MAX_ORIGINAL_NAME = 255


@dataclass
class StoredUpload:
    relative_path: str
    size: int
    sha256: str
    extension: str


def get_my_submission(user, assignment: Assignment):
    return Submission.objects.filter(assignment=assignment, student=user).first()


def latest_valid_submission_versions():
    return SubmissionVersion.objects.filter(is_valid=True, version_no=F("submission__latest_version_no"))


def list_submissions(user, assignment: Assignment):
    """List submitted work for its course teacher, including former course members."""
    ensure_course_teacher(user, assignment.course)
    from apps.grading.models import Appeal, Grade
    from apps.plagiarism.models import PlagiarismTask, ReviewAppeal, ReviewDecision, SimilarityResult

    from apps.plagiarism.review import resubmission_decisions

    resubmissions = resubmission_decisions().filter(version__submission_id=OuterRef("pk"))
    awaiting_resubmission = resubmissions.filter(version__version_no=OuterRef("latest_version_no"))
    earlier_resubmission = resubmissions.filter(
        version__version_no__lt=OuterRef("latest_version_no")
    ).order_by("-version__version_no")
    grade = Grade.objects.filter(version__submission_id=OuterRef("pk"), version__version_no=OuterRef("latest_version_no"))
    decisions = ReviewDecision.objects.filter(version__submission_id=OuterRef("pk"), version__version_no=OuterRef("latest_version_no"))
    high_pairs = SimilarityResult.objects.filter(
        task=PlagiarismTask.objects.filter(assignment=assignment, status="completed").order_by("-id").values("pk")[:1],
        score__gte=F("task__threshold"),
    ).exclude(left__scope="history").exclude(right__scope="history").annotate(
        left_reviewed=Exists(ReviewDecision.objects.filter(result_id=OuterRef("pk"), version_id=OuterRef("left__version_id"), status__in=["confirmed", "dismissed"])),
        right_reviewed=Exists(ReviewDecision.objects.filter(result_id=OuterRef("pk"), version_id=OuterRef("right__version_id"), status__in=["confirmed", "dismissed"])),
    ).filter(
        Q(left__version__submission_id=OuterRef("pk"), left__version__version_no=OuterRef("latest_version_no"), left_reviewed=False) |
        Q(right__version__submission_id=OuterRef("pk"), right__version__version_no=OuterRef("latest_version_no"), right_reviewed=False)
    )
    return (
        Submission.objects.filter(assignment=assignment, latest_version_no__isnull=False)
        .select_related("student", "student__profile")
        .prefetch_related(
            Prefetch(
                "versions",
                queryset=SubmissionVersion.objects.filter(version_no=F("submission__latest_version_no")),
                to_attr="listed_latest_versions",
            )
        )
        .annotate(
            requires_resubmission=Exists(awaiting_resubmission),
            resubmit_due_at=Subquery(awaiting_resubmission.values("resubmit_deadline")[:1]),
            resubmitted_from=Subquery(earlier_resubmission.values("version__version_no")[:1]),
            grade_status=Subquery(grade.values("status")[:1]),
            grade_score=Subquery(grade.values("score")[:1]),
            makeup_due=Subquery(grade.filter(makeup_until__gte=timezone.now()).values("makeup_until")[:1]),
            confirmed_review=Exists(decisions.filter(status="confirmed")),
            dismissed_review=Exists(decisions.filter(status="dismissed")),
            flagged_review=Exists(high_pairs),
            pending_grade_appeal=Exists(Appeal.objects.filter(grade__version__submission_id=OuterRef("pk"), resolved_at__isnull=True)),
            pending_review_appeal=Exists(ReviewAppeal.objects.filter(decision__version__submission_id=OuterRef("pk"), resolved_at__isnull=True)),
        ).annotate(
            grading_order=Case(
                When(Q(pending_grade_appeal=True) | Q(pending_review_appeal=True) | Q(flagged_review=True), then=Value(0)),
                When(requires_resubmission=True, then=Value(2)),
                When(grade_status="draft", then=Value(3)),
                When(grade_status="published", then=Value(4)),
                default=Value(1), output_field=IntegerField(),
            )
        ).order_by("grading_order", "student__username", "pk")
    )


def unsubmitted_recipients(assignment: Assignment):
    submitted = Submission.objects.filter(
        assignment=assignment, student_id=OuterRef("student_id"), latest_version_no__isnull=False,
    )
    return AssignmentRecipient.objects.filter(
        assignment=assignment, status=RecipientStatus.REQUIRED,
    ).filter(~Exists(submitted)).select_related("student__profile", "missing_grade", "assignment").order_by("student__username", "pk")


def get_submission_or_404(submission_id: int) -> Submission:
    try:
        return Submission.objects.select_related("assignment", "assignment__course", "student").get(pk=submission_id)
    except Submission.DoesNotExist as exc:
        raise NotFoundError("提交记录不存在或对当前用户不可见") from exc


def get_version_or_404(version_id: int) -> SubmissionVersion:
    try:
        return SubmissionVersion.objects.select_related(
            "submission", "submission__assignment", "submission__assignment__course", "submission__student"
        ).get(pk=version_id)
    except SubmissionVersion.DoesNotExist as exc:
        raise NotFoundError("提交版本不存在或对当前用户不可见") from exc


def is_owner_or_teacher(user, submission: Submission) -> bool:
    if submission.student_id == user.pk:
        return True
    return is_course_teacher(user, submission.assignment.course)


def ensure_version_access(user, version: SubmissionVersion) -> None:
    """Download/history authorisation: owner or course teacher only (ARCH §8, R08)."""
    if not is_owner_or_teacher(user, version.submission):
        raise PermissionError("没有访问该提交版本的权限")


def is_recipient(user, assignment: Assignment) -> bool:
    if AssignmentRecipient.objects.filter(assignment=assignment, student=user).exists():
        return True
    return CourseMember.objects.filter(
        course=assignment.course, user=user, status=MemberStatus.ACTIVE, member_role="student"
    ).exists()


def ensure_can_submit(user, assignment: Assignment) -> None:
    ensure_course_access(user, assignment.course)
    if is_course_teacher(user, assignment.course):
        raise PermissionError("教师账号不能提交作业")
    from apps.plagiarism.review import resubmit_deadline
    if assignment.status != AssignmentStatus.PUBLISHED and (assignment.status != AssignmentStatus.CLOSED or not resubmit_deadline(user, assignment)):
        raise BusinessError("作业当前状态不允许提交", ErrorCode.ASSIGNMENT_CLOSED, fields={"status": [assignment.status]})
    if not is_recipient(user, assignment):
        raise BusinessError("当前账号不在该作业的应交名单内", ErrorCode.NOT_ENROLLED)


def submission_block_reason(user, assignment: Assignment) -> str | None:
    """Return why `user` cannot upload to `assignment` now, or None when allowed.

    Display-only helper for FR05 step 1: it mirrors the checks enforced by
    ``ensure_can_submit`` and ``submit_version``; the backend remains the only
    enforcement point and no rule is changed here.
    """
    from apps.plagiarism.review import resubmit_deadline

    if is_course_teacher(user, assignment.course):
        return "教师账号不能提交作业"
    special_deadline = resubmit_deadline(user, assignment)
    if assignment.status != AssignmentStatus.PUBLISHED:
        if assignment.status == AssignmentStatus.CLOSED and special_deadline:
            pass
        elif assignment.status == AssignmentStatus.CLOSED:
            return "作业已关闭，不再接收提交"
        else:
            return "作业当前状态不允许提交"
    if not is_recipient(user, assignment):
        return "当前账号不在该作业的应交名单内"
    _, late_allowed = determine_lateness(assignment)
    if not late_allowed and not special_deadline:
        return "作业已截止，不能提交。"
    if not assignment.allow_resubmit and not special_deadline:
        submission = get_my_submission(user, assignment)
        if submission and submission.latest_version_no is not None:
            return "该作业不允许重交"
    return None


def validate_extension(assignment: Assignment, filename: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    if not suffix:
        raise BusinessError("文件缺少扩展名", ErrorCode.FILE_TYPE_NOT_ALLOWED, fields={"file": ["缺少扩展名"]})
    if suffix not in assignment.extensions:
        raise BusinessError(
            "文件类型不在允许范围内",
            ErrorCode.FILE_TYPE_NOT_ALLOWED,
            fields={"file": [f"允许的扩展名：{', '.join(assignment.extensions)}"]},
        )
    return suffix


def validate_mime(extension: str, content_type: str | None) -> None:
    """Server-side MIME check; browsers often send generic types, so keep a whitelist."""
    allowed = ALLOWED_MIME_TYPES.get(extension)
    if not allowed:
        raise BusinessError("不支持的文件类型", ErrorCode.FILE_TYPE_NOT_ALLOWED, fields={"file": [extension]})
    if content_type and content_type.split(";")[0].strip().lower() not in allowed:
        raise BusinessError(
            "文件内容类型与扩展名不匹配",
            ErrorCode.FILE_TYPE_NOT_ALLOWED,
            fields={"file": [f"检测到 {content_type}"]},
        )


def validate_size(assignment: Assignment, uploaded_file) -> None:
    limit_mb = min(assignment.max_file_size_mb or settings.MAX_UPLOAD_MB, settings.MAX_UPLOAD_MB)
    limit_bytes = limit_mb * 1024 * 1024
    if uploaded_file.size is None or uploaded_file.size <= 0:
        raise BusinessError("上传文件为空", ErrorCode.UPLOAD_INCOMPLETE, fields={"file": ["文件为空"]})
    if uploaded_file.size > limit_bytes:
        raise BusinessError(
            "文件超过大小限制",
            ErrorCode.FILE_TOO_LARGE,
            413,
            fields={"file": [f"上限 {limit_mb}MB"]},
        )


def validate_code_content(extension: str, uploaded_file) -> None:
    """Content check for source files (Stage 1, Checkpoint 2).

    The browser-provided MIME type alone is not trustworthy, so source files
    are streamed in chunks and validated as UTF-8 text (BOM allowed):
      * NUL and disallowed control characters are rejected
        (U+0000-U+0008, U+000B, U+000E-U+001F, U+007F); tab, LF, CR and FF stay valid.
      * invalid UTF-8 is rejected (incremental decoder handles multi-byte
        sequences and a BOM split across chunk boundaries).
      * whitespace-only content is rejected as empty.
    The file pointer is restored to 0 before returning (also on failure), so
    store_upload() can read the exact original bytes. Only code extensions are
    checked; existing document types keep their previous behaviour unchanged.
    """
    if extension not in CODE_EXTENSIONS:
        return
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    has_content = False
    try:
        uploaded_file.seek(0)
        for chunk in uploaded_file.chunks(CHUNK_SIZE):
            if not chunk:
                continue
            try:
                text = decoder.decode(chunk)
            except UnicodeDecodeError as exc:
                raise BusinessError(
                    "源代码文件必须使用 UTF-8 编码", ErrorCode.FILE_TYPE_NOT_ALLOWED,
                    fields={"file": ["编码不是 UTF-8"]},
                ) from exc
            if DISALLOWED_CONTROL_CHARS.search(text):
                raise BusinessError(
                    "源代码文件包含二进制或非法控制字符", ErrorCode.FILE_TYPE_NOT_ALLOWED,
                    fields={"file": ["不是有效的文本源代码"]},
                )
            if not has_content and text.strip():
                has_content = True
        try:
            tail = decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            raise BusinessError(
                "源代码文件必须使用 UTF-8 编码", ErrorCode.FILE_TYPE_NOT_ALLOWED,
                fields={"file": ["编码不是 UTF-8"]},
            ) from exc
        if tail:
            if DISALLOWED_CONTROL_CHARS.search(tail):
                raise BusinessError(
                    "源代码文件包含二进制或非法控制字符", ErrorCode.FILE_TYPE_NOT_ALLOWED,
                    fields={"file": ["不是有效的文本源代码"]},
                )
            if not has_content and tail.strip():
                has_content = True
    except (OSError, AttributeError, ValueError) as exc:
        raise BusinessError(
            "无法读取上传文件", ErrorCode.UPLOAD_INCOMPLETE, fields={"file": ["读取失败"]}
        ) from exc
    finally:
        try:
            uploaded_file.seek(0)
        except (OSError, AttributeError, ValueError):
            pass
    if not has_content:
        raise BusinessError(
            "源代码文件不能为空", ErrorCode.UPLOAD_INCOMPLETE, fields={"file": ["文件为空"]}
        )


def storage_directory(assignment: Assignment, student_id: int) -> Path:
    today = timezone.localdate()
    return (
        Path(settings.MEDIA_ROOT)
        / "submissions"
        / str(assignment.course_id)
        / str(assignment.pk)
        / str(student_id)
        / today.strftime("%Y/%m")
    )


def store_upload(uploaded_file, assignment: Assignment, student_id: int, extension: str) -> StoredUpload:
    """Stream the upload to disk, hashing while writing (no full-file memory load)."""
    directory = storage_directory(assignment, student_id)
    directory.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}.{extension}"
    absolute_path = directory / safe_name
    digest = hashlib.sha256()
    size = 0

    try:
        with open(absolute_path, "wb") as target:
            for chunk in uploaded_file.chunks(CHUNK_SIZE):
                if not chunk:
                    continue
                digest.update(chunk)
                size += len(chunk)
                target.write(chunk)
    except OSError as exc:
        logger.exception("Failed to persist upload for assignment %s", assignment.pk)
        if absolute_path.exists():
            absolute_path.unlink(missing_ok=True)
        raise BusinessError("文件保存失败，请重试", ErrorCode.UPLOAD_INCOMPLETE, 400, {"file": ["写入失败"]}) from exc

    if size != uploaded_file.size:
        absolute_path.unlink(missing_ok=True)
        raise BusinessError("上传未完成，文件大小不一致", ErrorCode.UPLOAD_INCOMPLETE, fields={"file": ["大小不一致"]})

    relative = absolute_path.relative_to(Path(settings.MEDIA_ROOT)).as_posix()
    return StoredUpload(relative_path=relative, size=size, sha256=digest.hexdigest(), extension=extension)


def sanitize_original_name(name: str) -> str:
    """Keep the original name only for display; strip any path component."""
    base = os.path.basename(name or "upload")
    base = base.replace("\\", "_").replace("/", "_")
    return base[:MAX_ORIGINAL_NAME] or "upload"


def determine_lateness(assignment: Assignment) -> tuple[bool, bool]:
    """Return (is_late, allowed). Reject policy blocks late uploads (04 §4.4)."""
    now = timezone.now()
    if now <= assignment.deadline:
        return False, True
    if assignment.late_policy == LatePolicy.REJECT:
        return True, False
    if assignment.late_policy == LatePolicy.ALLOW:
        return False, True
    return True, True


def submit_version(*, user, assignment: Assignment, uploaded_file, request=None) -> SubmissionVersion:
    """Create a new immutable version (05 §4.3). Never overwrites history."""
    ensure_can_submit(user, assignment)
    if uploaded_file is None:
        raise BusinessError("未接收到上传文件", ErrorCode.UPLOAD_INCOMPLETE, fields={"file": ["必填"]})

    original_name = sanitize_original_name(getattr(uploaded_file, "name", ""))
    extension = validate_extension(assignment, original_name)
    validate_mime(extension, getattr(uploaded_file, "content_type", None))
    validate_size(assignment, uploaded_file)
    validate_code_content(extension, uploaded_file)

    from apps.plagiarism.review import resubmit_deadline

    is_late, late_allowed = determine_lateness(assignment)
    if not late_allowed and not resubmit_deadline(user, assignment):
        raise BusinessError("作业已截止，当前规则不允许补交", ErrorCode.ASSIGNMENT_CLOSED, fields={"deadline": ["已截止"]})

    stored = store_upload(uploaded_file, assignment, user.pk, extension)
    submitted_at = timezone.now()

    try:
        with transaction.atomic():
            Course.objects.select_for_update().get(pk=assignment.course_id)
            assignment = Assignment.objects.select_related("course").get(pk=assignment.pk)
            ensure_can_submit(user, assignment)
            submission, _ = Submission.objects.select_for_update().get_or_create(
                assignment=assignment, student=user
            )
            special_deadline = resubmit_deadline(user, assignment)
            is_late, late_allowed = determine_lateness(assignment)
            if (not late_allowed or assignment.status != AssignmentStatus.PUBLISHED) and not special_deadline:
                raise BusinessError("作业已截止或关闭，当前规则不允许提交", ErrorCode.ASSIGNMENT_CLOSED)
            if not assignment.allow_resubmit and submission.latest_version_no is not None and not special_deadline:
                raise BusinessError("该作业不允许重交", ErrorCode.RESUBMIT_NOT_ALLOWED)
            if special_deadline:
                is_late = False

            recipient, _ = AssignmentRecipient.objects.get_or_create(assignment=assignment, student=user)
            from apps.grading.models import Appeal, Grade
            old_grade = Grade.objects.select_for_update().filter(recipient=recipient).first()
            if old_grade:
                old_grade.status = "withdrawn"
                old_grade.published_at = old_grade.makeup_until = None
                old_grade.save(update_fields=["status", "published_at", "makeup_until", "updated_at"])
                Appeal.objects.filter(grade=old_grade, resolved_at__isnull=True).update(
                    resolved_at=timezone.now(), reply="已收到提交，原未提交成绩已撤回，等待重新评分。",
                )
            last_no = submission.versions.aggregate(Max("version_no"))["version_no__max"] or 0
            version_no = last_no + 1
            version = SubmissionVersion.objects.create(
                submission=submission,
                version_no=version_no,
                original_name=original_name,
                file_path=stored.relative_path,
                file_size=stored.size,
                sha256=stored.sha256,
                parse_status=ParseStatus.PENDING,
                is_valid=True,
                is_late=is_late,
                submitted_at=submitted_at,
            )
            submission.status = SubmissionStatus.LATE if is_late else SubmissionStatus.SUBMITTED
            submission.latest_version_no = version_no
            submission.first_submitted_at = submission.first_submitted_at or submitted_at
            submission.latest_submitted_at = submitted_at
            submission.save(
                update_fields=["status", "latest_version_no", "first_submitted_at", "latest_submitted_at"]
            )
            log_operation(
                user,
                action="submission.create_version",
                target_type="submission_version",
                target_id=version.pk,
                detail={"assignment_id": assignment.pk, "version_no": version_no, "is_late": is_late},
                request=request,
            )
    except BusinessError:
        remove_stored_file(stored.relative_path)
        raise
    except IntegrityError as exc:
        remove_stored_file(stored.relative_path)
        logger.warning("Concurrent version creation for submission: %s", exc)
        raise ConflictError("版本号冲突，请重试", ErrorCode.VERSION_CONFLICT) from exc
    except Exception:
        remove_stored_file(stored.relative_path)
        raise

    return version


def remove_stored_file(relative_path: str) -> None:
    try:
        absolute = Path(settings.MEDIA_ROOT) / relative_path
        if absolute.exists():
            absolute.unlink()
    except OSError:  # pragma: no cover - best effort cleanup
        logger.warning("Could not remove orphaned upload %s", relative_path)


def list_versions(user, submission: Submission):
    if not is_owner_or_teacher(user, submission):
        raise PermissionError("没有访问该提交版本的权限")
    return submission.versions.order_by("-version_no")


def absolute_file_path(version: SubmissionVersion) -> Path:
    path = Path(settings.MEDIA_ROOT) / version.file_path
    if not path.exists():
        raise NotFoundError("文件已丢失，请联系教师重新上传")
    return path


def content_type_for(version: SubmissionVersion) -> str:
    guessed, _ = mimetypes.guess_type(version.original_name)
    return guessed or "application/octet-stream"


def assignment_submission_counts(assignment: Assignment) -> dict:
    recipients = AssignmentRecipient.objects.filter(assignment=assignment, status=RecipientStatus.REQUIRED)
    submissions = Submission.objects.filter(assignment=assignment, latest_version_no__isnull=False)
    counts = submissions.aggregate(
        submitted_count=Count("pk"),
        required_submitted_count=Count("pk", filter=Q(student_id__in=recipients.values("student_id"))),
        late_count=Count("pk", filter=Q(status=SubmissionStatus.LATE)),
    )
    required = recipients.count()
    required_submitted = counts["required_submitted_count"]
    counts.update(
        recipient_count=required,
        not_submitted_count=max(required - required_submitted, 0),
        submission_rate=round(required_submitted / required, 4) if required else 0.0,
    )
    return counts


def submission_stats(assignment: Assignment) -> dict:
    """FR07: submission statistics for the course teacher."""
    return {
        "assignment_id": assignment.pk,
        **assignment_submission_counts(assignment),
        "version_count": SubmissionVersion.objects.filter(submission__assignment=assignment).count(),
    }


def serialize_version(version: SubmissionVersion) -> dict:
    return {
        "version_id": version.pk,
        "submission_id": version.submission_id,
        "version_no": version.version_no,
        "original_name": version.original_name,
        "file_size": version.file_size,
        "sha256": version.sha256,
        "parse_status": version.parse_status,
        "is_valid": version.is_valid,
        "is_late": version.is_late,
        "submitted_at": version.submitted_at.isoformat() if version.submitted_at else None,
    }


def serialize_submission(submission: Submission | None) -> dict | None:
    if submission is None:
        return None
    if hasattr(submission, "listed_latest_versions"):
        latest = next(iter(submission.listed_latest_versions), None)
    else:
        latest = submission.latest_version
    return {
        "submission_id": submission.pk,
        "assignment_id": submission.assignment_id,
        "student_id": submission.student_id,
        "status": submission.status,
        "latest_version_no": submission.latest_version_no,
        "first_submitted_at": submission.first_submitted_at.isoformat() if submission.first_submitted_at else None,
        "latest_submitted_at": submission.latest_submitted_at.isoformat() if submission.latest_submitted_at else None,
        "latest_version": serialize_version(latest) if latest else None,
    }


def serialize_unsubmitted_recipient(recipient: AssignmentRecipient) -> dict:
    return {
        "submission_id": None,
        "recipient_id": recipient.pk,
        "can_grade": bool(recipient.assignment.deadline and recipient.assignment.deadline <= timezone.now()),
        "grade_status": getattr(getattr(recipient, "missing_grade", None), "status", None),
        "grade_score": str(recipient.missing_grade.score) if hasattr(recipient, "missing_grade") else None,
        "makeup": bool(hasattr(recipient, "missing_grade") and recipient.missing_grade.makeup_until
                       and recipient.missing_grade.makeup_until >= timezone.now()),
        "assignment_id": recipient.assignment_id,
        "student_id": recipient.student_id,
        "student_username": recipient.student.get_username(),
        "student_name": get_display_name(recipient.student),
        "status": SubmissionStatus.NOT_SUBMITTED,
        "latest_version_no": None,
        "first_submitted_at": None,
        "latest_submitted_at": None,
        "latest_version": None,
    }


def serialize_teacher_submission(submission: Submission) -> dict:
    data = serialize_submission(submission)
    data["student_username"] = submission.student.get_username()
    data["student_name"] = get_display_name(submission.student)
    data["grade_status"] = getattr(submission, "grade_status", None)
    data["grade_score"] = str(submission.grade_score) if getattr(submission, "grade_score", None) is not None else None
    data["review_status"] = (
        "confirmed" if getattr(submission, "confirmed_review", False)
        else "pending" if getattr(submission, "flagged_review", False)
        else "dismissed" if getattr(submission, "dismissed_review", False) else ""
    )
    makeup = getattr(submission, "makeup_due", None)
    data["makeup"] = bool(makeup)
    deadline = makeup or getattr(submission, "resubmit_due_at", None)
    data["resubmit_deadline"] = deadline.isoformat() if deadline else None
    data["resubmitted_from"] = getattr(submission, "resubmitted_from", None)
    data["resubmission_status"] = ""
    if getattr(submission, "requires_resubmission", False):
        data["resubmission_status"] = "overdue" if deadline and deadline < timezone.now() else "waiting"
    elif data["resubmitted_from"] is not None:
        data["resubmission_status"] = "received"
    data["pending_appeal"] = bool(getattr(submission, "pending_grade_appeal", False) or getattr(submission, "pending_review_appeal", False))
    return data
