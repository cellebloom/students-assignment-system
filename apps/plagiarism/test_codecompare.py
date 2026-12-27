"""Stage 2: code comparison task lifecycle, API and page tests."""
import tempfile
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient
from apps.courses.models import Course, CourseMember
from config.api import BusinessError

from .codecompare import create_code_task, run_code_task
from .models import CodeCompareItem, CodeCompareTask, CodeSimilarityResult


class CodeTaskTestBase(TestCase):
    """Shared fixtures: teacher, two students, published assignment."""

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()
        self.addCleanup(self.override.disable)

        self.teacher = User.objects.create_user("code_teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.student = User.objects.create_user("code_student")
        UserProfile.objects.create(user=self.student, role="student")
        self.student2 = User.objects.create_user("code_student2")
        UserProfile.objects.create(user=self.student2, role="student")
        self.student3 = User.objects.create_user("code_student3")
        UserProfile.objects.create(user=self.student3, role="student")
        self.course = Course.objects.create(code="CC-1", name="编程课程", semester="2026秋", teacher=self.teacher)
        for user in (self.student, self.student2, self.student3):
            CourseMember.objects.create(course=self.course, user=user)
        self.assignment = self.make_assignment()
        self.url = f"/api/v1/assignments/{self.assignment.pk}/code-compare/"

    def make_assignment(self):
        assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="编程作业",
            deadline=timezone.now() + timedelta(days=2),
            status="published",
            allowed_extensions=["py"],
            max_file_size_mb=1,
        )
        for user in (self.student, self.student2, self.student3):
            AssignmentRecipient.objects.create(assignment=assignment, student=user)
        return assignment

    def store_file(self, version, content):
        """Write the version's source file into the test media root."""
        from pathlib import Path
        from django.conf import settings
        path = Path(settings.MEDIA_ROOT) / version.file_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def upload(self, user, filename, content):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.submissions.services import submit_version
        self.store_hash = content  # noqa: F841 - clarity only
        version = submit_version(
            user=user,
            assignment=self.assignment,
            uploaded_file=SimpleUploadedFile(filename, content, content_type="text/plain"),
        )
        return version

    def login_teacher(self):
        self.client.force_login(self.teacher)


class CreateTaskTests(CodeTaskTestBase):
    def test_mixed_extensions_skips_unsupported(self):
        """Mixed py/txt submissions: txt skipped as unsupported language."""
        student4 = User.objects.create_user("code_student4")
        UserProfile.objects.create(user=student4, role="student")
        CourseMember.objects.create(course=self.course, user=student4)
        AssignmentRecipient.objects.create(assignment=self.assignment, student=student4)
        text_assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="混合作业",
            deadline=timezone.now() + timedelta(days=2),
            status="published",
            allowed_extensions=["py", "txt"],
            max_file_size_mb=1,
        )
        for user in (self.student, self.student2, self.student3):
            AssignmentRecipient.objects.get_or_create(assignment=text_assignment, student=user)
        from apps.submissions.services import submit_version
        from django.core.files.uploadedfile import SimpleUploadedFile

        def up(user, filename, content, assignment=None):
            return submit_version(
                user=user,
                assignment=assignment or text_assignment,
                uploaded_file=SimpleUploadedFile(filename, content, content_type="text/plain"),
            )

        up(self.student, "a.txt", b"plain text answer")
        up(self.student2, "b.py", b"print(1)\n")
        up(student4, "c.txt", b"another text answer")
        task = create_code_task(self.teacher, text_assignment, 0.5)
        items = {item.version.original_name: item for item in task.items.all()}
        self.assertEqual(items["a.txt"].status, "skipped")
        self.assertTrue(items["a.txt"].error.startswith("unsupported_language"))
        # b.py is pending at creation time; the whole task goes directly failed
        # (single eligible submission) and every item becomes terminal skipped.
        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        self.assertFalse(task.items.filter(status="pending").exists())
        self.assertEqual(items["b.py"].language, "python")

    def test_too_few_submissions_rejected(self):
        from apps.submissions.models import SubmissionVersion
        SubmissionVersion.objects.all().delete()
        with self.assertRaises(BusinessError):
            create_code_task(self.teacher, self.assignment, 0.5)

    def test_permission_student_rejected(self):
        self.upload(self.student, "a.py", b"print(1)\n")
        self.upload(self.student2, "b.py", b"print(2)\n")
        self.client.force_login(self.student)
        response = self.client.post(self.url, {"threshold": 0.5}, content_type="application/json")
        self.assertEqual(response.status_code, 403, response.content)

    def test_anonymous_rejected(self):
        self.upload(self.student, "a.py", b"print(1)\n")
        self.upload(self.student2, "b.py", b"print(2)\n")
        response = self.client.post(self.url, {"threshold": 0.5}, content_type="application/json")
        self.assertEqual(response.status_code, 401, response.content)


class RunTaskTests(CodeTaskTestBase):
    def setUp(self):
        super().setUp()
        self.py_a = self.upload(self.student, "a.py",
                                b"def compute(a, b):\n    total = a + b\n    return total\n")
        self.py_b = self.upload(self.student2, "b.py",
                                b"def compute(a, b):\n    total = a + b\n    return total\n")
        self.py_c = self.upload(self.student3, "c.py",
                                b"class Stack:\n    def push(self, item):\n        self.data.append(item)\n")

    def test_identical_code_fully_flagged(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        task = run_code_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        results = task.results.all()
        self.assertEqual(results.count(), 1)
        row = results.get()
        self.assertEqual(row.score, 1.0)
        self.assertEqual(row.evidence_level, "local_code_similarity")
        self.assertTrue(row.fragments)

    def test_different_code_below_threshold_not_listed(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        task = run_code_task(self.teacher, task)
        self.assertFalse(
            task.results.filter(score=1.0).exclude(left=self.py_a, right=self.py_b).exists()
        )

    def test_parse_failure_does_not_kill_task(self):
        # Corrupt one stored file so its tokenization fails mid-run.
        self.store_file(self.py_c, b"\x00\x01\x02\x03")
        task = create_code_task(self.teacher, self.assignment, 0.5)
        task = run_code_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        failed_item = task.items.get(version=self.py_c)
        self.assertEqual(failed_item.status, "failed")
        self.assertTrue(failed_item.error.startswith("parse_error"))
        # Other pair still compared.
        self.assertTrue(task.results.exists())

    def test_missing_file_marks_item_failed(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        from pathlib import Path
        from django.conf import settings
        Path(settings.MEDIA_ROOT) .joinpath(self.py_a.file_path).unlink()
        task = run_code_task(self.teacher, task)
        failed = task.items.get(version=self.py_a)
        self.assertEqual(failed.status, "failed")

    def test_execution_token_and_stale_worker_protection(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        CodeCompareTask.objects.filter(pk=task.pk).update(
            status="running", execution_token="token-A", started_at=timezone.now()
        )
        # Recent running claim -> ConflictError.
        with self.assertRaises(Exception):
            run_code_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "running")
        self.assertEqual(task.execution_token, "token-A")

    def test_stale_running_task_reclaimed(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        CodeCompareTask.objects.filter(pk=task.pk).update(
            status="running", execution_token="token-A",
            started_at=timezone.now() - timedelta(minutes=31),
        )
        task = run_code_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertNotEqual(task.execution_token, "token-A")

    def test_no_same_student_comparison(self):
        """A single student cannot be compared against themselves."""
        task = create_code_task(self.teacher, self.assignment, 0.5)
        task = run_code_task(self.teacher, task)
        for row in task.results.all():
            self.assertNotEqual(row.left.submission.student_id, row.right.submission.student_id)

    def test_report_shape_and_evidence_note(self):
        from apps.plagiarism.codecompare import code_report
        task = create_code_task(self.teacher, self.assignment, 0.5)
        run_code_task(self.teacher, task)
        data = code_report(task)
        self.assertIn("evidence_note", data)
        self.assertIn("不是自动抄袭认定", data["evidence_note"])
        self.assertEqual(data["algorithm"], "token-gram-winnowing-v1")
        for row in data["results"]:
            self.assertEqual(row["evidence_level"], "local_code_similarity")

    def test_page_teacher_only(self):
        self.client.force_login(self.student)
        response = self.client.get(f"/assignments/{self.assignment.pk}/code-compare/")
        self.assertEqual(response.status_code, 403)

    def test_page_renders_for_teacher(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        self.login_teacher()
        response = self.client.get(f"/assignments/{self.assignment.pk}/code-compare/")
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f"/assignments/{self.assignment.pk}/code-compare/?task={task.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "代码查重")

    def test_detail_api_teacher_only_and_shape(self):
        task = create_code_task(self.teacher, self.assignment, 0.5)
        run_code_task(self.teacher, task)
        self.login_teacher()
        response = self.client.get(f"/api/v1/code-compare/{task.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertIn("skipped_count", data)
        self.assertIn("eligible_count", data)
        self.assertIn("evidence_note", data)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(f"/api/v1/code-compare/{task.pk}/").status_code, 403)

    def test_assignment_isolation(self):
        other = self.make_assignment()
        task = create_code_task(self.teacher, self.assignment, 0.5)
        run_code_task(self.teacher, task)
        other_assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="其他作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        # A task from another assignment is not visible through this one.
        AssignmentRecipient.objects.get_or_create(
            assignment=other_assignment, student=self.student)
        self.client.force_login(self.teacher)
        response = self.client.get(
            f"/api/v1/assignments/{other_assignment.pk}/code-compare/{task.pk}/".replace(
                f"/assignments/{other_assignment.pk}/code-compare/{task.pk}/",
                f"/api/v1/code-compare/{task.pk}/",
            )
        )
        # detail is not scoped by assignment id; verify via list API instead
        response = self.client.get(f"/api/v1/assignments/{other_assignment.pk}/code-compare/")
        ids = [row["id"] for row in response.json()["data"]]
        self.assertNotIn(task.pk, ids)