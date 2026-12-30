"""course and course_member tables (04 §4.2, §4.3)."""
from __future__ import annotations

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Upper


class CourseStatus(models.TextChoices):
    ACTIVE = "active", "进行中"
    ARCHIVED = "archived", "已归档"
    DELETED = "deleted", "已删除"


class JoinPolicy(models.TextChoices):
    APPROVAL = "approval", "教师审批"
    DIRECT = "direct", "直接加入"


class MemberRole(models.TextChoices):
    STUDENT = "student", "学生"
    ASSISTANT = "assistant", "助教"


class MemberStatus(models.TextChoices):
    ACTIVE = "active", "已加入"
    REMOVED = "removed", "已移出"
    LEFT = "left", "已退课"


class Course(models.Model):
    code = models.CharField(
        "课程代码", max_length=30,
        validators=[RegexValidator(r"\A[A-Z0-9_-]{2,30}\Z", "课程代码须为 2—30 位大写字母、数字、短横线或下划线。")],
    )
    name = models.CharField("课程名称", max_length=120)
    semester = models.CharField("学期", max_length=30)
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="taught_courses",
        verbose_name="负责教师",
    )
    status = models.CharField(
        "状态", max_length=20, choices=CourseStatus.choices, default=CourseStatus.ACTIVE, db_index=True
    )
    join_policy = models.CharField("学生加入方式", max_length=12, choices=JoinPolicy.choices, default=JoinPolicy.APPROVAL)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        db_table = "course"
        verbose_name = "课程"
        verbose_name_plural = "课程"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["teacher", "status"], name="idx_course_teacher_status"),
            models.Index(fields=["name"], name="idx_course_name"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["code", "semester"], condition=~models.Q(status="deleted"), name="uk_course_code_semester"),
            models.CheckConstraint(check=models.Q(code=Upper("code")), name="ck_course_code_uppercase"),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class CourseMember(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="members", verbose_name="课程")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="course_memberships",
        verbose_name="成员",
    )
    member_role = models.CharField("成员角色", max_length=20, choices=MemberRole.choices, default=MemberRole.STUDENT)
    status = models.CharField(
        "状态", max_length=20, choices=MemberStatus.choices, default=MemberStatus.ACTIVE, db_index=True
    )
    joined_at = models.DateTimeField("加入时间", auto_now_add=True)

    class Meta:
        db_table = "course_member"
        verbose_name = "课程成员"
        verbose_name_plural = "课程成员"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["course", "user"], name="uk_course_member"),
        ]
        indexes = [models.Index(fields=["course", "status"], name="idx_member_course_status")]

    def __str__(self) -> str:
        return f"{self.course_id}:{self.user_id}"



class CourseJoinRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "待教师审批"
        APPROVED = "approved", "已通过"
        REJECTED = "rejected", "未通过"

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="join_requests", verbose_name="课程")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="学生")
    status = models.CharField("申请状态", max_length=12, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField("申请时间", auto_now_add=True)

    class Meta:
        db_table = "course_join_request"
        verbose_name = "加入课程申请"
        verbose_name_plural = "加入课程申请"
        constraints = [models.UniqueConstraint(fields=["course", "student"], name="uk_course_join_request")]


class SemesterSetting(models.Model):
    semester = models.CharField("手动指定学期", max_length=5, blank=True, default="")
