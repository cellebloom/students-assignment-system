from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient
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
        home = self.client.get("/home/")
        self.assertContains(home, "各课程作业提交概览")
        self.assertContains(home, "可见课程")
        response = self.client.get("/assignments/", {"q": "秘密"})
        self.assertContains(response, "秘密草稿题目")
        self.assertNotContains(response, "已发布题目")

    def test_student_dashboard_lists_pending_work_and_hides_member_copy(self):
        Submission.objects.create(assignment=self.published, student=self.other, latest_version_no=1, status="submitted")
        self.client.force_login(self.student)
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertContains(response, "<h3>我的课程</h3>", html=True)
        self.assertNotContains(response, "查看课程与成员")
        Submission.objects.create(assignment=self.published, student=self.student, latest_version_no=1, status="submitted")
        response = self.client.get("/home/")
        self.assertEqual(response.context["pending_count"], 0)
        self.assertContains(response, "最近提交记录")

    def test_teacher_submission_counts_are_separated_by_course(self):
        AssignmentRecipient.objects.create(assignment=self.published, student=self.student)
        Submission.objects.create(
            assignment=self.published,
            student=self.student,
            latest_version_no=1,
            status="submitted",
        )
        second_assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="第二份课程作业",
            status="published",
            deadline=timezone.now() + timedelta(days=2),
        )
        AssignmentRecipient.objects.create(assignment=second_assignment, student=self.student)
        self.client.force_login(self.teacher)
        response = self.client.get("/home/")
        summaries = response.context["teacher_course_summaries"]
        self.assertEqual(len(summaries), 1)
        self.assertEqual(len(summaries[0]["assignments"]), 2)
        first, second = summaries[0]["assignments"]
        self.assertEqual(first["assignment"], self.published)
        self.assertEqual(first["received_count"], 1)
        self.assertEqual(first["required_count"], 1)
        self.assertEqual(first["completion_rate"], 100)
        self.assertEqual(second["assignment"], second_assignment)
        self.assertEqual(second["received_count"], 0)
        self.assertEqual(second["required_count"], 1)
        self.assertContains(response, "已发布题目")
        self.assertContains(response, "第二份课程作业")
        self.assertContains(response, "查看提交名单")
