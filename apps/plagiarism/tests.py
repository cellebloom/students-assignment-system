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

from .engine import extract_text, fragment_excerpt, matching_fragments, similarities, tokenize
from .models import SimilarityResult
from .services import create_task, run_task
from .urls import report


class EngineTests(SimpleTestCase):
    def test_identical(self):
        self.assertAlmostEqual(similarities(["数据库事务保证一致性", "数据库事务保证一致性"])[0, 1], 1)

    def test_different(self):
        self.assertEqual(similarities(["苹果 香蕉", "数据库 编程"])[0, 1], 0)

    def test_stopwords(self):
        self.assertEqual(tokenize("的 和 是"), [])

    def test_matching_fragments_preserve_highlight_text(self):
        left = "开头说明。数据库事务能够保证数据一致性和可靠性。结尾。"
        right = "另一份答案认为：数据库事务能够保证数据一致性和可靠性。补充内容。"
        fragments = matching_fragments(left, right)
        self.assertTrue(fragments)
        first = fragments[0]
        left_excerpt = fragment_excerpt(left, first["left_start"], first["left_end"])
        right_excerpt = fragment_excerpt(right, first["right_start"], first["right_end"])
        self.assertIn("数据库事务", left_excerpt["match"])
        self.assertEqual(left_excerpt["match"], right_excerpt["match"])

    def test_identical_documents_highlight_the_entire_text(self):
        text = "  标题。\n数据库事务保证一致性。\n"
        self.assertEqual(matching_fragments(text, text), [{
            "left_start": 0, "left_end": len(text), "right_start": 0, "right_end": len(text),
        }])
        self.assertEqual(matching_fragments("答案A", "答案A")[0]["left_end"], 3)

    def test_different_text_has_no_matching_fragments(self):
        self.assertEqual(matching_fragments("苹果香蕉水果分析", "数据库事务编程实现"), [])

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

    def test_report_only_returns_pairs_above_threshold(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        left, right = list(task.items.order_by("id"))
        SimilarityResult.objects.create(task=task, left=left, right=right, score=0.79)
        data = report(task)
        self.assertEqual(data["checked_pairs"], 1)
        self.assertEqual(data["suspicious_count"], 0)
        self.assertEqual(data["results"], [])

    def test_teacher_can_view_highlight_ready_fragments(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        left, right = list(task.items.select_related("version").order_by("id"))
        shared = "数据库事务能够保证数据一致性和可靠性"
        left.version.extracted_text = "甲同学开头。" + shared + "。甲同学结尾。"
        left.version.save(update_fields=["extracted_text"])
        right.version.extracted_text = "乙同学开头。" + shared + "。乙同学结尾。"
        right.version.save(update_fields=["extracted_text"])
        result = SimilarityResult.objects.create(task=task, left=left, right=right, score=0.95)

        self.client.force_login(self.teacher)
        response = self.client.get(f"/api/v1/plagiarism-results/{result.pk}/fragments/")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()["data"]
        self.assertEqual(data["id"], result.pk)
        self.assertTrue(data["fragments"])
        self.assertIn("数据库事务", data["fragments"][0]["left"]["match"])

        compare_url = f"/plagiarism-results/{result.pk}/compare/"
        page = self.client.get(compare_url)
        for side in ("left", "right"):
            match = data["fragments"][0][side]["match"]
            self.assertContains(page, f'<mark class="similarity-mark">{match}</mark>')
        self.assertEqual(
            ["".join(text for text, _ in doc["segments"]) for doc in page.context["documents"]],
            [left.version.extracted_text, right.version.extracted_text],
        )

        self.client.force_login(self.student)
        self.assertEqual(self.client.get(compare_url).status_code, 403)
        self.assertEqual(
            self.client.get(f"/api/v1/plagiarism-results/{result.pk}/fragments/").status_code,
            403,
        )


    def test_groups_keep_indirect_low_scores_and_disjoint_pairs(self):
        for index in range(3, 7):
            user = User.objects.create_user(f"student{index}")
            submission = Submission.objects.create(
                assignment=self.assignment, student=user, latest_version_no=1,
            )
            SubmissionVersion.objects.create(
                submission=submission, version_no=1, original_name="a.txt",
                file_path="a.txt", file_size=10, sha256="a" * 64, submitted_at=timezone.now(),
            )
        task = create_task(self.teacher, self.assignment, 0.8)
        items = list(task.items.order_by("id"))
        scores = {(0, 1): 0.95, (1, 2): 0.92, (0, 2): 0.3, (3, 4): 1.0}
        for left in range(len(items)):
            for right in range(left + 1, len(items)):
                SimilarityResult.objects.create(
                    task=task, left=items[left], right=items[right], score=scores.get((left, right), 0.1),
                )
        data = report(task)
        self.assertEqual(data["checked_pairs"], 15)
        self.assertEqual(data["suspicious_count"], 3)
        first, second = data["groups"]
        self.assertEqual(len(first["members"]), 3)
        self.assertFalse(first["all_pairs_flagged"])
        self.assertEqual(first["flagged_count"], 2)
        self.assertEqual(first["matrix"][0][2]["score"], 0.3)
        self.assertIsNone(first["matrix"][0][2]["comparison_url"])
        self.assertEqual(first["matrix"][0][1]["score"], 0.95)
        self.assertTrue(first["matrix"][0][1]["comparison_url"])
        self.assertEqual(len(second["members"]), 2)
        self.assertTrue(second["all_pairs_flagged"])

    def test_independent_page_history_and_assignment_boundary(self):
        old = create_task(self.teacher, self.assignment, 0.8)
        latest = create_task(self.teacher, self.assignment, 0.9)
        path = f"/assignments/{self.assignment.pk}/plagiarism/"
        self.client.force_login(self.teacher)
        page = self.client.get(path)
        self.assertContains(page, "历史查重记录")
        self.assertEqual(page.context["selected"], latest)
        self.assertEqual(self.client.get(path, {"task": old.pk}).context["selected"], old)
        self.assertContains(self.client.get(f"/assignments/{self.assignment.pk}/"), "进入查重")
        self.assertNotContains(self.client.get(f"/assignments/{self.assignment.pk}/"), 'id="run-check"')
        other = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="另一份作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        self.assertEqual(self.client.get(f"/assignments/{other.pk}/plagiarism/", {"task": old.pk}).status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/plagiarism-tasks/{old.pk}/").status_code, 403)
