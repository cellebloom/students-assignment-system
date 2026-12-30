"""Audit log page tests (NFR08): admin-only, read-only search."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile, UserRole

from .models import OperationLog

User = get_user_model()


class AuditLogPageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("log_admin", password="Admin#2026")
        UserProfile.objects.create(user=self.admin, role=UserRole.ADMIN, display_name="管理员")
        self.teacher = User.objects.create_user("log_teacher", password="Teach#2026")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER, display_name="教师")
        self.url = reverse("audit-logs")
        self.log = OperationLog.objects.create(
            user=self.teacher, action="course.create", target_type="course", target_id="7",
            detail={"code": "AUDIT-DEMO"},
        )

    def test_course_creation_snapshot_and_legacy_lookup(self):
        from apps.courses.models import Course
        from apps.courses.services import create_course

        self.client.force_login(self.admin)
        course = create_course(actor=self.teacher, code="CS100", name="Computer Science", semester="2026秋")
        Course.objects.filter(pk=course.pk).update(name="新名称", status="deleted")
        legacy = Course.objects.create( teacher=self.teacher, code="AUDIT-DEMO", name="旧课程", semester="2025春")
        self.log.target_id = str(legacy.pk)
        self.log.save(update_fields=["target_id"])
        for url in (self.url, reverse("admin-dashboard")):
            response = self.client.get(url)
            for value in ("Computer Science", "CS100 · 2026秋", legacy.name, "AUDIT-DEMO · 2025春"):
                self.assertContains(response, value)
            self.assertNotContains(response, "新名称")
        for query in ("computer", "cs100", "旧课程"):
            self.assertEqual(self.client.get(self.url, {"q": query}).context["log_page"].paginator.count, 1)

    def test_page_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("login") + "?next=" + self.url)

    def test_admin_sees_log_page(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "AUDIT-DEMO")
        self.assertContains(response, "创建课程")
        self.assertContains(response, "log_teacher")

    def test_non_admin_forbidden(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_role_filter_and_search(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url, {"action": "course.create"})
        self.assertContains(response, "AUDIT-DEMO")
        response = self.client.get(self.url, {"action": "member.add"})
        self.assertNotContains(response, "AUDIT-DEMO")
        response = self.client.get(self.url, {"q": "AUDIT-DEMO"})
        self.assertContains(response, "AUDIT-DEMO")
        response = self.client.get(self.url, {"q": "no-such-thing"})
        self.assertNotContains(response, "AUDIT-DEMO")
        self.assertContains(response, "暂无符合条件日志")

    def test_date_range_filter(self):
        self.client.force_login(self.admin)
        today = timezone.localdate()
        response = self.client.get(self.url, {"date_from": str(today), "date_to": str(today)})
        self.assertContains(response, "AUDIT-DEMO")
        response = self.client.get(self.url, {"date_from": str(today + timedelta(days=1))})
        self.assertNotContains(response, "AUDIT-DEMO")

    def test_page_parameters_escaped_and_detail_rendered(self):
        OperationLog.objects.create(
            user=None, action="member.add", target_type="course_member", target_id="1",
            detail={"role": "<script>alert(1)</script>"},
        )
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;")
