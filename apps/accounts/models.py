"""Role model for the accounts app.

The account table itself is the Django built-in auth_user (04 §1, §4.1); this
app only adds the business role that the permission matrix (05 §5) relies on.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models


class UserRole(models.TextChoices):
    ADMIN = "admin", "管理员"
    TEACHER = "teacher", "教师"
    ASSISTANT = "assistant", "助教"
    STUDENT = "student", "学生"


class UserProfile(models.Model):
    """One-to-one business profile attached to auth_user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
        verbose_name="用户",
    )
    role = models.CharField(
        "角色",
        max_length=20,
        choices=UserRole.choices,
        default=UserRole.STUDENT,
        db_index=True,
    )
    display_name = models.CharField("显示名称", max_length=60, blank=True, default="")
    college = models.CharField("学院", max_length=100, blank=True, default="")
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        db_table = "user_profile"
        verbose_name = "用户档案"
        verbose_name_plural = "用户档案"

    def __str__(self) -> str:
        return f"{self.display_name or self.user.get_username()} ({self.role})"

    @property
    def name(self) -> str:
        return self.display_name or self.user.get_username()
