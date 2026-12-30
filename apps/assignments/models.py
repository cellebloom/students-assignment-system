"""assignment and assignment_recipient tables (04 §4.4, §4.5)."""
from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.courses.models import Course


class AssignmentStatus(models.TextChoices):
    DRAFT = "draft", "草稿"
    PUBLISHED = "published", "已发布"
    CLOSED = "closed", "已关闭"
    ARCHIVED = "archived", "已归档"


class LatePolicy(models.TextChoices):
    REJECT = "reject", "截止后拒绝"
    MARK_LATE = "mark_late", "允许但标记迟交"
    ALLOW = "allow", "允许提交"


class ExactMatchTreatment(models.TextChoices):
    ZERO = "zero", "作业记零分"
    RESUBMIT = "resubmit", "要求重新提交"


EXACT_MATCH_RESUBMISSION_DAYS = 7


class RecipientStatus(models.TextChoices):
    REQUIRED = "required", "应交"
    EXEMPT = "exempt", "免交"


DEFAULT_ALLOWED_EXTENSIONS = ["pdf", "doc", "docx", "txt", "md", "zip"]


def assignment_attachment_path(instance, filename):
    """Never use the supplied filename as a storage path."""
    suffix = Path(filename).suffix.lower()
    return f"assignments/{instance.course_id}/{uuid.uuid4().hex}{suffix}"


class Assignment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="assignments", verbose_name="所属课程")
    title = models.CharField("标题", max_length=200)
    description = models.TextField("作业要求", blank=True, default="")
    attachment = models.FileField("作业附件", upload_to=assignment_attachment_path, blank=True, default="", max_length=255)
    attachment_name = models.CharField("附件原文件名", max_length=255, blank=True, default="")
    attachment_size = models.PositiveIntegerField("附件大小（字节）", default=0)
    deadline = models.DateTimeField("截止时间", db_index=True, null=True, blank=True)
    original_assignment = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="copies",
        verbose_name="最初来源作业",
    )
    allow_resubmit = models.BooleanField("是否允许重交", default=True)
    exact_match_treatment = models.CharField(
        "全文相同自动处理", max_length=12, choices=ExactMatchTreatment.choices, blank=True, default=""
    )
    late_policy = models.CharField(
        "迟交规则", max_length=20, choices=LatePolicy.choices, default=LatePolicy.MARK_LATE
    )
    allowed_extensions = models.JSONField("允许扩展名", default=list)
    max_file_size_mb = models.IntegerField("单文件上限(MB)", default=10)
    status = models.CharField(
        "状态", max_length=20, choices=AssignmentStatus.choices, default=AssignmentStatus.DRAFT, db_index=True
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_assignments",
        verbose_name="创建教师",
    )
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        db_table = "assignment"
        verbose_name = "作业"
        verbose_name_plural = "作业"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(check=models.Q(status="draft") | models.Q(deadline__isnull=False),
                                   name="assignment_deadline_after_draft"),
            models.UniqueConstraint(fields=["course", "original_assignment"], name="assignment_one_copy_per_course"),
        ]
        indexes = [
            models.Index(fields=["course", "status"], name="idx_assignment_course_status"),
            models.Index(fields=["deadline"], name="idx_assignment_deadline"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.course_id})"

    @property
    def availability_status(self):
        if self.status == AssignmentStatus.PUBLISHED and self.deadline < timezone.now():
            return AssignmentStatus.CLOSED if self.late_policy == LatePolicy.REJECT else "late"
        return self.status

    @property
    def availability_label(self):
        status = self.availability_status
        return "已截止" if status == "late" else AssignmentStatus(status).label

    @property
    def extensions(self) -> list[str]:
        return list(self.allowed_extensions or DEFAULT_ALLOWED_EXTENSIONS)


class AssignmentRecipient(models.Model):
    assignment = models.ForeignKey(
        Assignment, on_delete=models.CASCADE, related_name="recipients", verbose_name="作业"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assignment_recipients",
        verbose_name="应交学生",
    )
    assigned_at = models.DateTimeField("纳入应交时间", auto_now_add=True)
    status = models.CharField(
        "状态", max_length=20, choices=RecipientStatus.choices, default=RecipientStatus.REQUIRED
    )

    class Meta:
        db_table = "assignment_recipient"
        verbose_name = "应交名单快照"
        verbose_name_plural = "应交名单快照"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["assignment", "student"], name="uk_assignment_recipient"),
        ]

    def __str__(self) -> str:
        return f"{self.assignment_id}:{self.student_id}"
