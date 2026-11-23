"""Checkpoint 3: real file extraction and HTTP workflow regression."""

import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from docx import Document
from pypdf import PdfWriter

from apps.assignments.models import AssignmentRecipient
from apps.courses.models import CourseMember
from apps.plagiarism import tests as legacy_tests
from apps.plagiarism.engine import extract_text
from apps.plagiarism.services import create_task
from apps.submissions.models import SubmissionVersion
from config.api import BusinessError


class FormatTests(SimpleTestCase):
    def test_docx_paragraph_and_table(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "example.docx"
            doc = Document()
            doc.add_paragraph("数据库事务")
            doc.add_table(rows=1, cols=1).cell(0, 0).text = "一致性"
            doc.save(path)
            text = extract_text(path)
            self.assertIn("数据库事务", text)
            self.assertIn("一致性", text)

    def test_blank_pdf_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=100, height=100)
            with path.open("wb") as stream:
                writer.write(stream)
            with self.assertRaises(ValueError):
                extract_text(path)

    def test_corrupted_docx_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.docx"
            path.write_bytes(b"not a document")
            with self.assertRaises(Exception):
                extract_text(path)

    def test_encoding_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.txt"
            path.write_bytes(b"\xff\xfe\xff")
            with self.assertRaises(UnicodeError):
                extract_text(path)


class HttpWorkflowTests(TestCase):
    setUp = legacy_tests.WorkflowTests.setUp

    def test_real_upload_to_report(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder):
            self.assignment.allowed_extensions = ["txt"]
            self.assignment.save()
            students = [v.submission.student for v in SubmissionVersion.objects.select_related("submission__student")]
            for user in students:
                CourseMember.objects.create(course=self.course, user=user)
                AssignmentRecipient.objects.create(assignment=self.assignment, student=user)
                self.client.force_login(user)
                response = self.client.post(
                    f"/api/v1/assignments/{self.assignment.pk}/submissions/",
                    {
                        "file": SimpleUploadedFile(
                            "answer.txt", "数据库事务保证数据一致性".encode(), content_type="text/plain"
                        )
                    },
                )
                self.assertEqual(response.status_code, 201, response.content)
            self.client.force_login(self.teacher)
            endpoint = f"/api/v1/assignments/{self.assignment.pk}/plagiarism-tasks/"
            response = self.client.post(endpoint, {"threshold": 0.8})
            self.assertEqual(response.status_code, 201, response.content)
            task_id = response.json()["data"]["id"]
            detail = f"/api/v1/plagiarism-tasks/{task_id}/"
            response = self.client.post(detail + "run/")
            self.assertEqual(response.status_code, 200)
            report = response.json()["data"]
            self.assertEqual(report["status"], "completed", report)
            self.assertEqual(len(report["results"]), 1)
            self.assertAlmostEqual(report["results"][0]["score"], 1)
            self.assertTrue(report["results"][0]["left"]["student"])
            self.assertEqual(self.client.post(detail).status_code, 405)
            self.assertEqual(self.client.post(detail + "results/").status_code, 405)
            self.assertEqual(self.client.get(detail + "run/").status_code, 405)
            self.assertEqual(self.client.get(detail + "results/").status_code, 200)
            self.assertEqual(self.client.get(endpoint).status_code, 200)
            self.client.force_login(self.student)
            self.assertEqual(self.client.get(detail).status_code, 403)
            self.assertEqual(self.client.post(detail + "run/").status_code, 403)

    def test_nonfinite_threshold(self):
        self.client.force_login(self.teacher)
        for value in ["nan", "inf", "-inf"]:
            response = self.client.post(
                f"/api/v1/assignments/{self.assignment.pk}/plagiarism-tasks/", {"threshold": value}
            )
            self.assertEqual(response.status_code, 400)
        with self.assertRaises(BusinessError):
            create_task(self.teacher, self.assignment, float("nan"))

    def test_snapshot_excludes_later_versions(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        old = SubmissionVersion.objects.first()
        sub = old.submission
        sub.latest_version_no = 2
        sub.save()
        new = SubmissionVersion.objects.create(
            submission=sub,
            version_no=2,
            file_path="new.txt",
            original_name="new.txt",
            file_size=10,
            sha256="b" * 64,
            submitted_at=timezone.now(),
        )
        self.assertFalse(task.items.filter(version=new).exists())
        self.assertTrue(task.items.filter(version=old).exists())
