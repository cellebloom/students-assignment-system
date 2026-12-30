from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.audit.models import OperationLog
from apps.courses.models import Course, CourseMember
from apps.courses.semesters import current_semester

from .services import ensure_profile

User = get_user_model()


class ManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username="manager")
        self.teacher = User.objects.create_user("teacher-m")
        ensure_profile(self.teacher, role="teacher", display_name="王老师")
        self.client.force_login(self.admin)

    def test_boundary(self):
        for name in ("admin-dashboard", "manage-courses", "account-import", "manage-semester", "admin-accounts"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.client.force_login(self.teacher)
        for name in ("manage-courses", "account-import", "manage-semester"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
            self.assertEqual(self.client.post(reverse(name)).status_code, 403)

    def test_restore_conflict_and_members(self):
        url = reverse("manage-courses")
        data = dict(name="实践课", teacher=self.teacher, code="SE11", semester=current_semester())
        course = Course.objects.create(**data, status="deleted")
        member = User.objects.create_user("student-m")
        CourseMember.objects.create(course=course, user=member)
        post = {"action": "restore", "course": course.pk}
        other = Course.objects.create(**data)
        self.assertContains(self.client.post(url, post, follow=True), "无法恢复")
        course.refresh_from_db()
        self.assertEqual(course.status, "deleted")
        other.status = "deleted"
        other.save()
        self.assertEqual(self.client.post(url, post).status_code, 302)
        self.assertContains(self.client.get(url, {"members": course.pk, "q": "王老师"}), "student-m")
        self.assertTrue(OperationLog.objects.filter(action="course.restore").exists())
        for action, state in (("archive", "archived"), ("reopen", "active")):
            self.client.post(url, {"action": action, "course": course.pk})
            course.refresh_from_db()
            self.assertEqual(course.status, state)

    def test_semester(self):
        url = reverse("manage-semester")
        original = current_semester()
        self.client.post(url, {"mode": "manual", "year": "2041", "season": "秋"})
        self.assertEqual(current_semester(), "2041秋")
        self.client.post(url, {"mode": "manual", "year": "123", "season": "秋"})
        self.assertEqual(current_semester(), "2041秋")
        self.client.post(url, {"mode": "auto"})
        self.assertEqual(current_semester(), original)

    def test_workbook_and_edit(self):
        url = reverse("account-import")
        template = self.client.get(url, {"template": 1}).content
        book = load_workbook(BytesIO(template))
        book.active.append(["00123", "林同学", "学生", "理学院"])
        book.active.append(["T09", "陈老师", "教师", "文学院"])

        def upload():
            buffer = BytesIO()
            book.save(buffer)
            return self.client.post(url, {"password": "Demo-Test-9123",
                                          "file": SimpleUploadedFile("users.xlsx", buffer.getvalue())})

        book.active.append(["T09", "重复", "教师", "文学院"])
        self.assertContains(upload(), "账号重复")
        self.assertFalse(User.objects.filter(username="00123").exists())
        book.active.delete_rows(4)
        self.assertEqual(upload().status_code, 302)
        account = User.objects.get(username="00123")
        self.assertEqual(account.profile.college, "理学院")
        self.assertEqual(User.objects.get(username="T09").profile.role, "teacher")
        edit = reverse("account-edit", args=[account.pk])
        self.assertContains(self.client.get(edit), "林同学")
        self.client.post(edit, {"display_name": "林一", "password": "NewPass1234"})
        account.refresh_from_db()
        self.assertEqual(account.profile.display_name, "林一")
        self.assertTrue(account.check_password("NewPass1234"))
        self.assertContains(self.client.get(reverse("admin-dashboard")), "重置密码")
