from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class ProfilePasswordTests(TestCase):
    def setUp(self):
        self.student = get_user_model().objects.create_user(
            username="profile_student", password="Original!4827",
        )
        self.url = reverse("profile")
        self.data = {
            "old_password": "Original!4827",
            "new_password1": "Replacement!9638",
            "new_password2": "Replacement!9638",
        }

    def test_profile_requires_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, reverse("login") + "?next=" + self.url)

    def test_student_can_change_password_and_stay_signed_in(self):
        self.client.force_login(self.student)
        response = self.client.post(self.url, self.data, follow=True)
        self.assertContains(response, "密码已修改。")
        self.assertEqual(response.wsgi_request.user, self.student)
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password(self.data["new_password1"]))
        self.assertFalse(self.student.check_password(self.data["old_password"]))

    def test_wrong_current_password_keeps_original_password(self):
        self.client.force_login(self.student)
        response = self.client.post(self.url, {**self.data, "old_password": "Wrong!235"})
        self.assertIn("old_password", response.context["form"].errors)
        self.student.refresh_from_db()
        self.assertTrue(self.student.check_password(self.data["old_password"]))


class ProfileDisplayNameTests(TestCase):
    def setUp(self):
        from apps.accounts.models import UserProfile
        self.student = get_user_model().objects.create_user(username="name_student", password="Name#2026")
        UserProfile.objects.create(user=self.student, role="student", display_name="旧名字")
        self.url = reverse("profile-display-name")

    def test_change_display_name(self):
        self.client.force_login(self.student)
        response = self.client.post(self.url, {"display_name": "新名字"})
        self.assertEqual(response.status_code, 302)
        self.student.profile.refresh_from_db()
        self.assertEqual(self.student.profile.display_name, "新名字")
        page = self.client.get(reverse("profile"), follow=True)
        self.assertContains(page, "显示名称已更新。")

    def test_blank_name_rejected(self):
        self.client.force_login(self.student)
        self.client.post(self.url, {"display_name": "   "})
        self.student.profile.refresh_from_db()
        self.assertEqual(self.student.profile.display_name, "旧名字")

    def test_requires_login_and_only_affects_self(self):
        other = get_user_model().objects.create_user(username="name_other", password="Name#2026")
        from apps.accounts.models import UserProfile
        UserProfile.objects.create(user=other, role="student", display_name="别人")
        self.assertRedirects(self.client.post(self.url, {"display_name": "x"}), reverse("login") + "?next=" + self.url)
        self.client.force_login(self.student)
        self.client.post(self.url, {"display_name": "新名字"})
        other.profile.refresh_from_db()
        self.assertEqual(other.profile.display_name, "别人")
