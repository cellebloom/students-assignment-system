"""operation_log table (04 §4.13) with DBR08 redaction rules."""
from __future__ import annotations

from django.conf import settings
from django.db import models


class OperationLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="operation_logs",
        verbose_name="操作者",
    )
    action = models.CharField("动作代码", max_length=50, db_index=True)
    target_type = models.CharField("对象类型", max_length=50)
    target_id = models.CharField("对象标识", max_length=64)
    detail = models.JSONField("变更摘要", null=True, blank=True)
    ip_address = models.GenericIPAddressField("来源IP", null=True, blank=True)
    created_at = models.DateTimeField("操作时间", auto_now_add=True, db_index=True)

    class Meta:
        db_table = "operation_log"
        verbose_name = "操作日志"
        verbose_name_plural = "操作日志"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="idx_oplog_user_time"),
            models.Index(fields=["action", "created_at"], name="idx_oplog_action_time"),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.target_type}#{self.target_id}"
