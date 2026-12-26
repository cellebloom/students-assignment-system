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
from .models import PlagiarismTask, SimilarityResult, TaskItem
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


class ExecutionOwnershipTests(TestCase):
    """Phase 2.1 (P-A): lease-based execution ownership for plagiarism tasks.

    Invariant under test: an obsolete worker (one whose token was replaced by a
    newer claim) must never write task state, results, or derived data.
    """

    def setUp(self):
        self.teacher = User.objects.create_user("lease_teacher")
        self.student = User.objects.create_user("lease_student")
        self.course = Course.objects.create(code="LEASE", name="课程", teacher=self.teacher, semester="1")
        self.assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        for user in [self.student, User.objects.create_user("lease_student2")]:
            sub = Submission.objects.create(assignment=self.assignment, student=user, latest_version_no=1)
            SubmissionVersion.objects.create(
                submission=sub, version_no=1, original_name="a.txt", file_path="a.txt",
                file_size=12, sha256="a" * 64, submitted_at=timezone.now(),
            )

    def _stale_running_task(self, minutes_ago=31):
        task = create_task(self.teacher, self.assignment, 0.8)
        PlagiarismTask.objects.filter(pk=task.pk).update(
            status="running", execution_token="token-A",
            started_at=timezone.now() - timedelta(minutes=minutes_ago),
        )
        task.refresh_from_db()
        return task

    def test_claim_sets_execution_token_and_started_at(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性"):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertNotEqual(task.execution_token, "")
        self.assertIsNotNone(task.started_at)

    def test_stale_running_task_is_reclaimed_and_completed(self):
        task = self._stale_running_task()
        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性"):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertNotEqual(task.execution_token, "token-A")

    def test_recent_running_task_is_not_reclaimed(self):
        task = self._stale_running_task(minutes_ago=1)
        with self.assertRaises(ConflictError):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "running")
        self.assertEqual(task.execution_token, "token-A")

    def test_legacy_running_task_without_started_at_is_reclaimed(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        PlagiarismTask.objects.filter(pk=task.pk).update(status="running", execution_token="token-A")
        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性"):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")

    def test_completed_task_never_reclaimed(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性"):
            run_task(self.teacher, task)
        token = task.refresh_from_db() or task.execution_token
        with self.assertRaises(ConflictError):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertEqual(task.execution_token, token)

    def test_obsolete_worker_cannot_commit_or_write_derived_data(self):
        """Core invariant: after takeover, the old worker must not write anything."""
        task = self._stale_running_task(minutes_ago=31)
        item_ids = list(task.items.values_list("pk", flat=True))
        version_ids = list(SubmissionVersion.objects.values_list("pk", flat=True))

        def usurp_then_return_old_token(task_pk, new_token):
            # Worker B claims the task (simulating takeover) mid-execution.
            PlagiarismTask.objects.filter(pk=task_pk).update(
                execution_token=new_token, started_at=timezone.now(),
            )

        def extract_side_effect(path):
            # Simulate worker A still running while B takes over with a new token.
            usurp_then_return_old_token(task.pk, "token-B")
            return "数据库事务保证一致性"

        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", side_effect=extract_side_effect), \
             self.assertRaises(ConflictError):
            # The obsolete worker aborts with 409 semantics once it reaches the
            # token-guarded commit; nothing it computed may touch the database.
            run_task(self.teacher, task)

        task.refresh_from_db()
        # The takeover owner's token survives; A's commit was refused.
        self.assertEqual(task.execution_token, "token-B")
        self.assertEqual(task.status, "running")
        self.assertEqual(SimilarityResult.objects.filter(task=task).count(), 0)
        for item in TaskItem.objects.filter(pk__in=item_ids):
            self.assertEqual(item.status, "pending")
        for version in SubmissionVersion.objects.filter(pk__in=version_ids):
            self.assertIsNone(version.extracted_text)
            self.assertEqual(version.parse_status, "pending")

    def test_obsolete_worker_failure_path_is_inert(self):
        task = self._stale_running_task(minutes_ago=31)
        error_before = task.error

        def extract_side_effect(path):
            # First item parses fine; takeover happens before the second item,
            # whose extraction then fails — driving worker A into its failure path.
            if not extract_side_effect.called:
                extract_side_effect.called = True
                return "数据库事务保证一致性"
            PlagiarismTask.objects.filter(pk=task.pk).update(
                execution_token="token-B", started_at=timezone.now(),
            )
            raise ValueError("boom during obsolete run")

        extract_side_effect.called = False

        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", side_effect=extract_side_effect), \
             self.assertRaises(ConflictError):
            run_task(self.teacher, task)

        task.refresh_from_db()
        self.assertEqual(task.execution_token, "token-B")
        self.assertEqual(task.status, "running")
        self.assertEqual(task.error, error_before)
        self.assertEqual(TaskItem.objects.filter(task=task, status="failed").count(), 0)

    def test_failure_path_still_caches_successful_extractions(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        texts = iter(["数据库事务保证一致性", None])

        def extract_side_effect(_path):
            value = next(texts)
            if value is None:
                raise ValueError("second file broken")
            return value

        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", side_effect=extract_side_effect):
            run_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        cached = SubmissionVersion.objects.filter(extracted_text="数据库事务保证一致性")
        self.assertEqual(cached.count(), 1)
        self.assertEqual(cached.get().parse_status, "success")
        self.assertEqual(
            SubmissionVersion.objects.filter(parse_status="failed").count(), 1,
        )

    def test_recovery_does_not_touch_other_tasks(self):
        stuck = self._stale_running_task()
        other = create_task(self.teacher, self.assignment, 0.9)
        PlagiarismTask.objects.filter(pk=other.pk).update(status="completed")
        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", return_value="数据库事务保证一致性"):
            run_task(self.teacher, stuck)
        other.refresh_from_db()
        self.assertEqual(other.status, "completed")
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, "completed")

    def test_failure_cleanup_db_error_rolls_back_together(self):
        task = create_task(self.teacher, self.assignment, 0.8)
        calls = {"n": 0}

        def extract_side_effect(_path):
            calls["n"] += 1
            if calls["n"] == 1:
                return "数据库事务保证一致性"
            raise ValueError("second file broken")

        real_save = PlagiarismTask.save

        def failing_save(self_obj, *args, **kwargs):
            # Simulate the database failing exactly when the failure state is
            # being persisted; everything else in the transaction must roll back.
            if self_obj.status == "failed":
                raise RuntimeError("database down")
            return real_save(self_obj, *args, **kwargs)

        with patch("apps.plagiarism.services.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.services.extract_text", side_effect=extract_side_effect), \
             patch.object(PlagiarismTask, "save", failing_save):
            with self.assertRaises(RuntimeError):
                run_task(self.teacher, task)
        task.refresh_from_db()
        # The atomic failure transaction rolled back: still running, no partial writes.
        self.assertEqual(task.status, "running")
        self.assertEqual(TaskItem.objects.filter(task=task, status="failed").count(), 0)

    def test_stale_worker_conflict_returns_409_and_task_not_failed(self):
        task = self._stale_running_task(minutes_ago=1)
        self.client.force_login(self.teacher)
        response = self.client.post(f"/api/v1/plagiarism-tasks/{task.pk}/run/")
        self.assertEqual(response.status_code, 409, response.content)
        task.refresh_from_db()
        self.assertEqual(task.status, "running")
        self.assertNotEqual(task.error, "计算失败，请检查服务日志后新建任务重试")
