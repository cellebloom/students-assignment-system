"""Validation and private storage for files supplied by a course teacher."""
import logging
from pathlib import Path

from config.api import BusinessError, ErrorCode

logger = logging.getLogger(__name__)
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024
ATTACHMENT_TYPES = {
    "pdf": {"application/pdf"},
    "doc": {"application/msword"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/zip"},
    "txt": {"text/plain"},
    "md": {"text/markdown", "text/plain"},
    "zip": {"application/zip", "application/x-zip-compressed"},
    "png": {"image/png"},
    "jpg": {"image/jpeg"},
    "jpeg": {"image/jpeg"},
    "ppt": {"application/vnd.ms-powerpoint"},
    "pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation", "application/zip"},
    "xls": {"application/vnd.ms-excel"},
    "xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/zip"},
}


def validate_attachment(upload):
    name = str(getattr(upload, "name", "")).replace("\\", "/").rsplit("/", 1)[-1]
    if not name or len(name) > 255 or any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise BusinessError("作业附件文件名无效", fields={"attachment": ["请使用不超过255字的有效文件名"]})
    extension = Path(name).suffix.lower().lstrip(".")
    if extension not in ATTACHMENT_TYPES:
        raise BusinessError(
            "不支持的作业附件格式", ErrorCode.FILE_TYPE_NOT_ALLOWED,
            fields={"attachment": ["支持 " + "、".join(ATTACHMENT_TYPES)]},
        )
    size = getattr(upload, "size", None)
    if not size or size < 0:
        raise BusinessError("作业附件不能为空文件", ErrorCode.UPLOAD_INCOMPLETE, fields={"attachment": ["文件为空"]})
    if size > MAX_ATTACHMENT_SIZE:
        raise BusinessError("作业附件不能超过10MB", ErrorCode.FILE_TOO_LARGE, 413, {"attachment": ["上限10MB"]})
    content_type = (getattr(upload, "content_type", None) or "application/octet-stream").split(";")[0].strip().lower()
    if content_type not in ATTACHMENT_TYPES[extension] | {"application/octet-stream"}:
        raise BusinessError(
            "作业附件内容类型与扩展名不匹配", ErrorCode.FILE_TYPE_NOT_ALLOWED,
            fields={"attachment": ["请检查文件格式"]},
        )
    return name


def delete_attachment(storage, name):
    """Best-effort cleanup after replacement or a failed database transaction."""
    if name:
        try:
            storage.delete(name)
        except OSError:
            logger.warning("Could not remove assignment attachment %s", name)


def store_attachment(assignment, upload):
    original_name = validate_attachment(upload)
    old_name = assignment.attachment.name
    try:
        assignment.attachment.save(original_name, upload, save=False)
        if assignment.attachment.size != upload.size:
            delete_attachment(assignment.attachment.storage, assignment.attachment.name)
            raise BusinessError("作业附件上传未完成", ErrorCode.UPLOAD_INCOMPLETE)
    except OSError as exc:
        if assignment.attachment.name != old_name:
            delete_attachment(assignment.attachment.storage, assignment.attachment.name)
        raise BusinessError("作业附件保存失败，请重试", ErrorCode.UPLOAD_INCOMPLETE) from exc
    assignment.attachment_name = original_name
    assignment.attachment_size = upload.size
