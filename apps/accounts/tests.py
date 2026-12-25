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
