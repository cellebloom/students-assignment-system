"""submission and submission_version tables (04 §4.6, §4.7).

DBR02: one submission row per (assignment, student).
DBR03: version_no is unique and increasing per submission.
AI-07: the latest version is referenced by number, never by a circular FK.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.assignments.models import Assignment


class SubmissionStatus(models.TextChoices):
    NOT_SUBMITTED = "not_submitted", "未提交"
    SUBMITTED = "submitted", "已提交"
    LATE = "late", "迟交"


class ParseStatus(models.TextChoices):
    PENDING = "pending", "待解析"
    SUCCESS = "success", "解析成功"
    FAILED = "failed", "解析失败"


class Submission(models.Model):
    assignment = models.ForeignKey(
        Assignment, on_delete=models.PROTECT, related_name="submissions", verbose_name="作业"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submissions",
        verbose_name="学生",
    )
    status = models.CharField(
        "状态",
        max_length=20,
        choices=SubmissionStatus.choices,
        default=SubmissionStatus.NOT_SUBMITTED,
        db_index=True,
    )
    latest_version_no = models.IntegerField("最新有效版本号", null=True, blank=True)
    first_submitted_at = models.DateTimeField("首次提交时间", null=True, blank=True)
    latest_submitted_at = models.DateTimeField("最近提交时间", null=True, blank=True)

    class Meta:
        db_table = "submission"
        verbose_name = "提交主体"
        verbose_name_plural = "提交主体"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["assignment", "student"], name="uk_submission_assignment_student"),
        ]
        indexes = [
            models.Index(fields=["assignment", "status"], name="idx_submission_assign_status"),
            models.Index(fields=["student"], name="idx_submission_student"),
        ]

    def __str__(self) -> str:
        return f"{self.assignment_id}:{self.student_id}"

    @property
    def latest_version(self):
        if self.latest_version_no is None:
            return None
        return self.versions.filter(version_no=self.latest_version_no).first()


class SubmissionVersion(models.Model):
    submission = models.ForeignKey(
        Submission, on_delete=models.PROTECT, related_name="versions", verbose_name="提交主体"
    )
    version_no = models.IntegerField("版本号")
    original_name = models.CharField("原文件名", max_length=255)
    file_path = models.CharField("受控存储路径", max_length=500)
    file_size = models.BigIntegerField("字节数")
    sha256 = models.CharField("文件摘要", max_length=64, db_index=True)
    extracted_text = models.TextField("解析文本", null=True, blank=True)
    parse_status = models.CharField(
        "解析状态", max_length=20, choices=ParseStatus.choices, default=ParseStatus.PENDING, db_index=True
    )
    is_valid = models.BooleanField("是否有效版本", default=True)
    is_late = models.BooleanField("是否迟交", default=False)
    submitted_at = models.DateTimeField("提交时间", db_index=True)

    class Meta:
        db_table = "submission_version"
        verbose_name = "提交版本"
        verbose_name_plural = "提交版本"
        ordering = ["-version_no"]
        constraints = [
            models.UniqueConstraint(fields=["submission", "version_no"], name="uk_submission_version_no"),
        ]
        indexes = [
            models.Index(fields=["submission", "version_no"], name="idx_version_submission_no"),
            models.Index(fields=["submitted_at"], name="idx_version_submitted_at"),
        ]

    def __str__(self) -> str:
        return f"{self.submission_id}#v{self.version_no}"
