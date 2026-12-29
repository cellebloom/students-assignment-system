from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment
from apps.courses.models import Course, CourseMember
from apps.submissions.models import Submission, SubmissionVersion

from .models import Appeal, Grade


class GradingWorkflowTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.other_teacher = User.objects.create_user("other_teacher")
        UserProfile.objects.create(user=self.other_teacher, role="teacher")
        self.student = User.objects.create_user("student")
        self.other = User.objects.create_user("other")
        course = Course.objects.create(code="GR", name="课程", semester="2026秋", teacher=self.teacher)
        for student in (self.student, self.other):
            CourseMember.objects.create(course=course, user=student)
        self.assignment = Assignment.objects.create(
            course=course, created_by=self.teacher, title="评分作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        sub = Submission.objects.create(assignment=self.assignment, student=self.student, latest_version_no=2)
        self.version = SubmissionVersion.objects.create(
            submission=sub, version_no=1, original_name="first.txt", file_path="first.txt",
            file_size=1, sha256="a" * 64, submitted_at=timezone.now(),
        )
        self.latest = SubmissionVersion.objects.create(
            submission=sub, version_no=2, original_name="second.txt", file_path="second.txt",
            file_size=1, sha256="b" * 64, submitted_at=timezone.now(),
        )
        self.grade_url = reverse("grade-page", args=[self.version.pk])
        self.my_url = reverse("my-grade-page", args=[self.assignment.pk])
        self.assignment_url = reverse("assignment-detail", args=[self.assignment.pk])
        self.api_url = f"/api/v1/versions/{self.version.pk}/grade/"

    def test_version_grade_and_appeal_workflow(self):
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.grade_url), "first.txt")
        self.assertEqual(self.client.post(self.grade_url, {
            "action": "save", "score": "88.50", "comment": "结构清晰",
        }).status_code, 302)
        grade = Grade.objects.get(version=self.version)
        self.assertEqual(grade.status, Grade.Status.DRAFT)
        self.assertFalse(Grade.objects.filter(version=self.latest).exists())

        self.client.force_login(self.student)
        overview = self.client.get(self.assignment_url)
        self.assertContains(overview, "<dd>未发布</dd>", html=True)
        self.assertNotContains(overview, "88.50")
        self.assertContains(self.client.get(self.assignment_url, {"tab": "results"}), "成绩尚未发布")
        self.assertNotContains(self.client.get(self.my_url), "结构清晰")
        self.assertEqual(self.client.get(self.grade_url).status_code, 403)
        self.assertEqual(self.client.get(self.api_url).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.grade_url, {"action": "publish"}).status_code, 302)

        self.client.force_login(self.student)
        self.assertContains(self.client.get(self.assignment_url), "88.50")
        self.assertContains(self.client.get(self.my_url), "结构清晰")
        self.assertEqual(self.client.post(self.my_url, {
            "grade_id": grade.pk, "reason": "请复核第二题",
        }).status_code, 302)
        self.client.post(self.my_url, {"grade_id": grade.pk, "reason": "重复请求"})
        self.assertEqual(Appeal.objects.count(), 1)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(self.my_url), "结构清晰")
        self.assertEqual(self.client.post(self.my_url, {"grade_id": grade.pk, "reason": "越权"}).status_code, 404)

        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.assignment_url, {"tab": "appeals"}), "待处理成绩申诉")
        appeal = Appeal.objects.get()
        self.assertEqual(self.client.post(self.grade_url, {
            "action": "resolve", "appeal_id": appeal.pk, "reply": "已复核",
        }).status_code, 302)
        self.client.force_login(self.student)
        self.assertContains(self.client.get(self.my_url), "已复核")
        self.assertContains(self.client.get(self.assignment_url, {"tab": "results"}), "已复核")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.grade_url, {"action": "withdraw"}).status_code, 302)
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(self.my_url), "88.50")
        self.assertNotContains(self.client.get(self.assignment_url), "结构清晰")

    def test_invalid_score_version_and_other_teacher(self):
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.get(self.grade_url).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.put(self.api_url, {"score": 101}, content_type="application/json").status_code, 400)
        self.version.is_valid = False
        self.version.save(update_fields=["is_valid"])
        self.assertEqual(self.client.put(self.api_url, {"score": 90}, content_type="application/json").status_code, 400)
        self.assertEqual(Grade.objects.count(), 0)
