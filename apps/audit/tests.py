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
