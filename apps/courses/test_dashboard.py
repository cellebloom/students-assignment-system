from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment
from apps.submissions.models import Submission

from .models import Course, CourseMember


class DashboardTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("dashboard_teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher", display_name="测试教师")
        self.student = User.objects.create_user("dashboard_student")
        self.other = User.objects.create_user("dashboard_other")
        self.course = Course.objects.create(code="DASH", name="可见课程", semester="2026", teacher=self.teacher)
        CourseMember.objects.create(course=self.course, user=self.student)
        self.published = Assignment.objects.create(course=self.course, created_by=self.teacher, title="已发布题目",
            status="published", deadline=timezone.now() + timedelta(days=1))
        self.draft = Assignment.objects.create(course=self.course, created_by=self.teacher, title="秘密草稿题目",
            deadline=timezone.now() + timedelta(days=1))

    def test_login_required(self):
        for url in ("/home/", "/assignments/"):
            self.assertRedirects(self.client.get(url), "/login/?next=" + url)

    def test_student_only_sees_published_course_work(self):
        self.client.force_login(self.student)
        for url in ("/home/", "/assignments/"):
            response = self.client.get(url)
            self.assertContains(response, "已发布题目")
            self.assertNotContains(response, "秘密草稿题目")
        self.client.force_login(self.other)
        for url in ("/home/", "/assignments/"):
            self.assertNotContains(self.client.get(url), "已发布题目")

    def test_teacher_sees_drafts_and_search_filters_titles(self):
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get("/home/"), "秘密草稿题目")
        response = self.client.get("/assignments/", {"q": "秘密"})
        self.assertContains(response, "秘密草稿题目")
        self.assertNotContains(response, "已发布题目")

    def test_student_statistics_use_own_submissions(self):
        Submission.objects.create(assignment=self.published, student=self.other, latest_version_no=1, status="submitted")
        self.client.force_login(self.student)
        data = self.client.get("/home/").context
        self.assertEqual(data["metrics"][1][1], 1)
        self.assertEqual(data["metrics"][2][1], 0)
        Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        data = self.client.get("/home/").context
        self.assertEqual(data["metrics"][1][1], 0)
        self.assertEqual(data["metrics"][2][1], 1)
