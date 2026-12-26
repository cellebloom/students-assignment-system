"""Admin account management page tests (FR02)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile, UserRole
from apps.audit.models import OperationLog

User = get_user_model()


class AdminAccountsPageTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("acct_admin", password="Admin#2026", is_active=True)
        UserProfile.objects.create(user=self.admin, role=UserRole.ADMIN, display_name="管理员")
        self.teacher = User.objects.create_user("acct_teacher", password="Teach#2026", is_active=True)
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER, display_name="教师")
        self.student = User.objects.create_user("acct_student", password="Stud#2026", is_active=True)
        UserProfile.objects.create(user=self.student, role=UserRole.STUDENT, display_name="学生")
        self.url = reverse("admin-accounts")
        self.api = "/api/v1/users/"

    # ---- page access ----
    def test_page_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("login") + "?next=" + self.url)

    def test_admin_sees_page(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="account-rows"')
        self.assertContains(response, 'id="btn-new-account"')
        self.assertContains(response, "js/admin_accounts.js")

    def test_non_admin_gets_403(self):
        for actor in (self.teacher, self.student):
            self.client.force_login(actor)
            response = self.client.get(self.url)
            self.assertEqual(response.status_code, 403)

    def test_nav_link_only_for_admin(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/courses/"), "账号管理")
        for actor in (self.teacher, self.student):
            self.client.force_login(actor)
            body = self.client.get("/courses/").content.decode("utf-8")
            self.assertNotIn('href="%s"' % self.url, body)

    # ---- API: list/filter ----
    def test_api_list_and_filters(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        data = client.get(self.api).json()["data"]
        self.assertEqual(data["total"], 3)
        self.assertEqual({item["username"] for item in data["items"]},
                         {"acct_admin", "acct_teacher", "acct_student"})
        filtered = client.get(self.api, {"search": "teacher"}).json()["data"]
        self.assertEqual([item["username"] for item in filtered["items"]], ["acct_teacher"])
        by_role = client.get(self.api, {"role": "student"}).json()["data"]
        self.assertEqual([item["username"] for item in by_role["items"]], ["acct_student"])
        self.assertNotIn("password", data["items"][0])

    def test_non_admin_cannot_use_account_api(self):
        for actor in (self.teacher, self.student):
            client = APIClient()
            client.force_authenticate(actor)
            self.assertEqual(client.get(self.api).status_code, 403)
            self.assertEqual(client.post(self.api, {"username": "x", "password": "12345678", "role": "student"}, format="json").status_code, 403)

    # ---- API: create ----
    def test_create_account(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(self.api, {
            "username": "acct_new", "password": "New#2026abc", "role": "assistant", "display_name": "新助教"
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        created = User.objects.get(username="acct_new")
        self.assertEqual(created.profile.role, "assistant")
        self.assertEqual(created.profile.display_name, "新助教")
        self.assertTrue(created.check_password("New#2026abc"))
        self.assertTrue(OperationLog.objects.filter(action="user.create", target_id=str(created.pk)).exists())

    def test_duplicate_username_rejected(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(self.api, {
            "username": "acct_student", "password": "New#2026abc", "role": "student"
        }, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("该账号已被占用", str(response.json()))

    def test_invalid_role_rejected(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(self.api, {
            "username": "acct_bad", "password": "New#2026abc", "role": "superuser"
        }, format="json")
        self.assertEqual(response.status_code, 400, response.content)

    # ---- API: role change / disable ----
    def test_change_role_and_disable(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(f"{self.api}{self.student.pk}/", {"role": "teacher"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.student.refresh_from_db()
        self.assertEqual(self.student.profile.role, "teacher")
        response = client.patch(f"{self.api}{self.student.pk}/", {"is_active": False}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)

    def test_admin_cannot_disable_self(self):
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(f"{self.api}{self.admin.pk}/", {"is_active": False}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_disabled_account_cannot_login(self):
        self.student.is_active = False
        self.student.save(update_fields=["is_active"])
        response = self.client.post("/api/v1/auth/login/", {"username": "acct_student", "password": "Stud#2026"})
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "ACCOUNT_DISABLED")
