import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.assignments.models import Assignment
from apps.courses.models import Course
from apps.submissions.models import Submission, SubmissionVersion
from config.api import BusinessError, ConflictError, PermissionError

from .engine import extract_text, similarities, tokenize
from .services import create_task, run_task


class EngineTests(SimpleTestCase):
    def test_identical(self):
        self.assertAlmostEqual(similarities(["数据库事务保证一致性", "数据库事务保证一致性"])[0, 1], 1)

    def test_different(self):
        self.assertEqual(similarities(["苹果 香蕉", "数据库 编程"])[0, 1], 0)

    def test_stopwords(self):
        self.assertEqual(tokenize("的 和 是"), [])

    def test_txt(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_text("测试文本", encoding="utf-8")
            self.assertEqual(extract_text(p), "测试文本")
            p.write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                extract_text(p)

    def test_unsupported(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.zip"
            p.touch()
            with self.assertRaises(ValueError):
                extract_text(p)


class WorkflowTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher")
        self.student = User.objects.create_user("student")
        self.course = Course.objects.create(code="C", name="课程", teacher=self.teacher, semester="1")
        self.assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="作业",
            deadline=timezone.now() + timedelta(days=1),
            status="published",
        )
        for user in [self.student, User.objects.create_user("student2")]:
            sub = Submission.objects.create(assignment=self.assignment, student=user, latest_version_no=1)
            SubmissionVersion.objects.create(
                submission=sub,
                version_no=1,
                original_name="a.txt",
                file_path="a.txt",
                file_size=12,
                sha256="a" * 64,
                submitted_at=timezone.now(),
            )

    def test_permission(self):
        with self.assertRaises(PermissionError):
            create_task(self.student, self.assignment, 0.8)

    def test_snapshot(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        self.assertEqual(task.items.count(), 2)

    @patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt")
    @patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性")
    def test_complete_and_no_rerun(self, *args):
        task = run_task(self.teacher, create_task(self.teacher, self.assignment, 0.8))
        self.assertEqual(task.status, "completed")
        self.assertAlmostEqual(task.results.get().score, 1)
        with self.assertRaises(ConflictError):
            run_task(self.teacher, task)

    def test_missing_file_fails(self):
        task = run_task(self.teacher, create_task(self.teacher, self.assignment, 0.8))
        self.assertEqual(task.status, "failed")
        self.assertEqual(task.results.count(), 0)

    def test_too_few(self):
        SubmissionVersion.objects.all().delete()
        with self.assertRaises(BusinessError):
            create_task(self.teacher, self.assignment, 0.8)

    def test_api_threshold(self):
        self.client.force_login(self.teacher)
        response = self.client.post(f"/api/v1/assignments/{self.assignment.pk}/plagiarism-tasks/", {"threshold": 2})
        self.assertEqual(response.status_code, 400)

    def test_api_unauthorized(self):
        response = self.client.get(f"/api/v1/assignments/{self.assignment.pk}/plagiarism-tasks/")
        self.assertEqual(response.status_code, 401)
