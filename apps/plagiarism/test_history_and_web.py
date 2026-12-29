"""Cross-year (#same course, different semester) plagiarism and web comparison."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment
from apps.courses.models import Course
from apps.grading.models import Grade
from apps.plagiarism.models import (
    PlagiarismTask,
    ReviewDecision,
    TaskItem,
    WebCompareHit,
    WebCompareTask,
)
from config.api import ConflictError
from apps.plagiarism.services import create_task, historical_versions, run_task
from apps.plagiarism.webcompare import create_web_task, run_web_task
from apps.submissions.models import Submission, SubmissionVersion


class CrossYearPlagiarismTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.student = User.objects.create_user("student")
        self.other = User.objects.create_user("other")
        self.old_student = User.objects.create_user("old_student")
        self.this_year = Course.objects.create(
            code="SE-101", name="软件工程实践", semester="2026秋", teacher=self.teacher,
        )
        self.last_year = Course.objects.create(
            code="SE-101", name="软件工程实践", semester="2025秋", teacher=self.teacher,
        )
        self.assignment = Assignment.objects.create(
            course=self.this_year, created_by=self.teacher, title="作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        self.old_assignment = Assignment.objects.create(
            course=self.last_year, created_by=self.teacher, title="作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        self.current_versions = []
        for student, text in [(self.student, "数据库事务具有原子性一致性隔离性和持久性，事务把多条操作视为一个整体，发生错误时回滚，成功时提交。"),
                              (self.other, "完全不同的内容，讲的是计算机网络的分层模型与协议栈，和数据库事务无关。")]:
            submission = Submission.objects.create(
                assignment=self.assignment, student=student, latest_version_no=1,
            )
            self.current_versions.append(SubmissionVersion.objects.create(
                submission=submission, version_no=1, original_name="a.txt", file_path="a.txt",
                file_size=1, sha256="a" * 64, submitted_at=timezone.now(),
                extracted_text=text,
            ))
        old_submission = Submission.objects.create(
            assignment=self.old_assignment, student=self.old_student, latest_version_no=1,
        )
        self.old_version = SubmissionVersion.objects.create(
            submission=old_submission, version_no=1, original_name="old.txt", file_path="old.txt",
            file_size=1, sha256="b" * 64, submitted_at=timezone.now(),
            extracted_text="数据库事务具有原子性一致性隔离性和持久性，事务把多条操作视为一个整体，发生错误时回滚，成功时提交。",
        )

    def _run(self, include_history):
        task = create_task(self.teacher, self.assignment, 0.8, include_history=include_history)
        texts = [v.extracted_text for v in self.current_versions] + [self.old_version.extracted_text]
        with patch("apps.plagiarism.services.absolute_file_path", return_value="x"), \
             patch("apps.plagiarism.services.extract_text", side_effect=texts):
            run_task(self.teacher, task)
        task.refresh_from_db()
        return task

    def test_same_course_can_exist_in_two_semesters(self):
        self.assertEqual(self.this_year.code, self.last_year.code)
        self.assertEqual(Course.objects.filter(name="软件工程实践").count(), 2)

    def test_history_only_included_when_requested(self):
        task = self._run(include_history=False)
        self.assertEqual(task.items.filter(scope=TaskItem.Scope.HISTORY).count(), 0)
        self.assertEqual(task.results.count(), 1)

    def test_no_history_items_when_no_related_course(self):
        # Renaming the previous semester's course removes the "same course" link.
        self.last_year.name = "另一门课"
        self.last_year.code = "OTHER-9"
        self.last_year.save(update_fields=["name", "code"])
        self.assertEqual(historical_versions(self.assignment), [])

    def test_recent_history_uses_course_code_title_and_semester(self):
        self.last_year.semester = "2021秋"
        self.last_year.save(update_fields=["semester"])
        self.assertEqual(historical_versions(self.assignment, "recent"), [])
        self.assertEqual([v.pk for v in historical_versions(self.assignment, "all")], [self.old_version.pk])
        self.old_assignment.title = "另一道作业"
        self.old_assignment.save(update_fields=["title"])
        self.assertEqual(historical_versions(self.assignment, "all"), [])

    def test_teacher_sees_one_course_card_and_can_switch_semester(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("course-list"))
        self.assertContains(response, "软件工程实践", count=1)
        detail = self.client.get(reverse("course-detail", args=[self.this_year.pk]))
        self.assertContains(detail, reverse("course-detail", args=[self.last_year.pk]))

    def test_history_versions_discovered(self):
        versions = historical_versions(self.assignment)
        self.assertEqual([v.pk for v in versions], [self.old_version.pk])

    def test_cross_year_comparison_and_separation(self):
        task = self._run(include_history=True)
        self.assertTrue(task.include_history)
        self.assertEqual(task.items.filter(scope=TaskItem.Scope.HISTORY).count(), 1)
        # The report counts all three comparisons and stores only flagged historical pairs.
        self.assertEqual(task.results.count(), 2)
        self.assertTrue(task.results.filter(left__scope=TaskItem.Scope.CURRENT, right__scope=TaskItem.Scope.CURRENT).exists())
        self.assertEqual(task.results.filter(left__scope=TaskItem.Scope.HISTORY, right__scope=TaskItem.Scope.HISTORY).count(), 0)

        from apps.plagiarism.urls import report
        data = report(task)
        self.assertEqual(data["current_count"], 2)
        self.assertEqual(data["history_count"], 1)
        self.assertEqual(data["checked_pairs"], 3)
        self.assertTrue(data["include_history"])
        # No current-current pair reaches the threshold; exactly one
        # current-history pair does (the other student is unrelated).
        self.assertEqual(len(data["results"]), 0)
        self.assertEqual(len(data["history_results"]), 1)
        self.assertEqual(data["suspicious_count"], 0)
        self.assertEqual(data["history_suspicious_count"], 1)
        self.assertTrue(all(hit["history"] for hit in data["history_results"]))
        self.assertIn("semester", data["history_results"][0]["right"])
        self.assertEqual(data["history_results"][0]["right"]["semester"], "2025秋")

    def test_history_exact_match_does_not_auto_zero(self):
        self.assignment.exact_match_treatment = "zero"
        self.assignment.save(update_fields=["exact_match_treatment"])
        self._run(include_history=True)
        self.assertEqual(ReviewDecision.objects.count(), 0)
        self.assertEqual(Grade.objects.count(), 0)

    def test_cannot_review_history_side(self):
        task = self._run(include_history=True)
        from apps.plagiarism.review import decide

        result = task.results.filter(right__scope=TaskItem.Scope.HISTORY).first()
        with self.assertRaises(Exception):
            decide(self.teacher, result, self.old_version.pk, "confirmed", "x", "zero")
        self.assertEqual(ReviewDecision.objects.count(), 0)

    def test_review_page_marks_history_side_and_hides_forms(self):
        task = self._run(include_history=True)
        result = task.results.filter(right__scope=TaskItem.Scope.HISTORY).first()
        self.client.force_login(self.teacher)
        page = self.client.get(reverse("plagiarism-review", args=[result.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "往年提交")
        self.assertContains(page, "只作为历史证据")
        participants = page.context["participants"]
        self.assertEqual([p["is_history"] for p in participants], [False, True])

    def test_api_include_history_flag(self):
        self.client.force_login(self.teacher)
        url = f"/api/v1/assignments/{self.assignment.pk}/plagiarism-tasks/"
        response = self.client.post(url, {"threshold": 0.8, "include_history": True}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.json()["data"]["include_history"])
        task = PlagiarismTask.objects.latest("id")
        self.assertEqual(task.history_range, "all")
        self.assertEqual(task.items.filter(scope=TaskItem.Scope.HISTORY).count(), 1)
        self.old_assignment.title = "不同题目"
        self.old_assignment.save(update_fields=["title"])
        response = self.client.post(url, {"threshold": 0.8, "include_history": True}, format="json")
        self.assertEqual(response.json()["data"]["history_count"], 0)
        response = self.client.post(url, {"threshold": 0.8}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(response.json()["data"]["include_history"])


class WebCompareTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("web_teacher")
        self.student = User.objects.create_user("web_student")
        self.course = Course.objects.create(code="WEB-1", name="课程", semester="2026秋", teacher=self.teacher)
        self.assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        submission = Submission.objects.create(assignment=self.assignment, student=self.student, latest_version_no=1)
        self.version = SubmissionVersion.objects.create(
            submission=submission, version_no=1, original_name="a.txt", file_path="a.txt",
            file_size=1, sha256="c" * 64, submitted_at=timezone.now(),
            extracted_text="数据库事务具有原子性一致性隔离性和持久性。事务把多条操作视为一个整体，发生错误时回滚，成功时提交。"
                           "这里还有一句用来凑满六句的关于计算机网络协议的描述文字。",
        )

    def test_requires_course_teacher(self):
        student = User.objects.create_user("other_web_student")
        with self.assertRaises(Exception):
            create_web_task(student, self.version, 0.8)

    def test_web_search_hits_and_report(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        self.assertEqual(task.status, "pending")
        hits = [{"title": "数据库事务讲解", "url": "https://example.com/a",
                 "snippet": "数据库事务具有原子性一致性隔离性和持久性，事务把多条操作视为一个整体"}]
        with patch("apps.plagiarism.webcompare.search", return_value=hits):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertGreater(task.checked_sentences, 0)
        self.assertGreater(WebCompareHit.objects.count(), 0)
        hit = WebCompareHit.objects.first()
        self.assertGreater(hit.score, 0.4)
        self.assertTrue(hit.flagged)

        from apps.plagiarism.webcompare import web_report
        data = web_report(task)
        self.assertEqual(data["hit_count"], WebCompareHit.objects.count())
        self.assertEqual(data["flagged_count"], WebCompareHit.objects.filter(flagged=True).count())
        self.assertTrue(data["hits"][0]["url"].startswith("https://"))

    def test_web_search_failure_is_visible(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", side_effect=Exception("boom")):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        self.assertTrue(task.error)

    def test_web_task_api(self):
        self.client.force_login(self.teacher)
        url = f"/api/v1/assignments/{self.assignment.pk}/web-compare/"
        response = self.client.post(url, {"version_id": self.version.pk, "threshold": 0.5}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        task_id = response.json()["data"]["id"]
        hits = [{"title": "数据库事务", "url": "https://example.com", "snippet": "数据库事务具有原子性一致性"}]
        with patch("apps.plagiarism.webcompare.search", return_value=hits):
            response = self.client.post(f"/api/v1/web-compare/{task_id}/run/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["status"], "completed")
        page = self.client.get(reverse("web-compare-page", args=[self.assignment.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["students"][0]["version_id"], self.version.pk)

    def test_web_page_teacher_only(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("web-compare-page", args=[self.assignment.pk])).status_code, 403)

    # ---- P2: task / submission version validation ----
    def test_rejects_invalid_version(self):
        self.version.is_valid = False
        self.version.save(update_fields=["is_valid"])
        with self.assertRaises(Exception):
            create_web_task(self.teacher, self.version, 0.5)
        self.assertEqual(WebCompareTask.objects.count(), 0)

    def test_rejects_stale_version(self):
        newer = SubmissionVersion.objects.create(
            submission=self.version.submission, version_no=2, original_name="b.txt", file_path="b.txt",
            file_size=1, sha256="d" * 64, submitted_at=timezone.now(), extracted_text="新版本内容",
        )
        self.version.submission.latest_version_no = 2
        self.version.submission.save(update_fields=["latest_version_no"])
        with self.assertRaises(Exception):
            create_web_task(self.teacher, self.version, 0.5)
        # The current latest valid version is accepted.
        task = create_web_task(self.teacher, newer, 0.5)
        self.assertEqual(task.version_id, newer.pk)

    def test_rejects_version_from_another_assignment(self):
        other_assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="另一个作业",
            deadline=timezone.now() + timedelta(days=1), status="published",
        )
        other_sub = Submission.objects.create(assignment=other_assignment, student=self.student, latest_version_no=1)
        other_version = SubmissionVersion.objects.create(
            submission=other_sub, version_no=1, original_name="o.txt", file_path="o.txt",
            file_size=1, sha256="e" * 64, submitted_at=timezone.now(),
        )
        self.client.force_login(self.teacher)
        url = f"/api/v1/assignments/{self.assignment.pk}/web-compare/"
        response = self.client.post(url, {"version_id": other_version.pk, "threshold": 0.5}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(WebCompareTask.objects.count(), 0)

    def test_rejects_draft_assignment(self):
        self.assignment.status = "draft"
        self.assignment.save(update_fields=["status"])
        with self.assertRaises(Exception):
            create_web_task(self.teacher, self.version, 0.5)

    # ---- P3: URL safety ----
    def test_unsafe_urls_are_skipped_without_failing_task(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        hits = [
            {"title": "恶意链接", "url": "javascript:alert(1)", "snippet": "数据库事务具有原子性一致性和持久性"},
            {"title": "数据链接", "url": "data:text/html,x", "snippet": "数据库事务具有原子性一致性和持久性"},
            {"title": "空链接", "url": "", "snippet": "数据库事务具有原子性一致性和持久性"},
            {"title": "正常来源", "url": "https://example.com/a", "snippet": "数据库事务具有原子性一致性隔离性和持久性"},
        ]
        with patch("apps.plagiarism.webcompare.search", return_value=hits):
            task = run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertIn("跳过", task.summary)
        urls = list(WebCompareHit.objects.values_list("url", flat=True))
        self.assertTrue(urls)
        self.assertTrue(all(url.startswith("https://") for url in urls))

    # ---- P4: failed task leaves no partial results ----
    def test_failure_mid_run_leaves_no_hits(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        calls = {"n": 0}
        good = [{"title": "数据库事务", "url": "https://example.com/a", "snippet": "数据库事务具有原子性一致性和持久性"}]

        def flaky(sentence):
            calls["n"] += 1
            if calls["n"] >= 2:
                raise RuntimeError("network down")
            return good

        with patch("apps.plagiarism.webcompare.search", side_effect=flaky):
            task = run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        self.assertTrue(task.error)
        self.assertEqual(WebCompareHit.objects.filter(task=task).count(), 0)

    def test_failure_does_not_touch_other_tasks_hits(self):
        first = create_web_task(self.teacher, self.version, 0.5)
        good = [{"title": "数据库事务", "url": "https://example.com/a", "snippet": "数据库事务具有原子性一致性和持久性"}]
        with patch("apps.plagiarism.webcompare.search", return_value=good):
            run_web_task(self.teacher, first)
        count_first = WebCompareHit.objects.filter(task=first).count()
        second = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", side_effect=RuntimeError("down")):
            run_web_task(self.teacher, second)
        self.assertEqual(WebCompareHit.objects.filter(task=first).count(), count_first)
        self.assertEqual(WebCompareHit.objects.filter(task=second).count(), 0)

    # ---- P5/P6: aggregation and statistics ----
    def test_same_url_hits_merge_into_one_source(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        hits = [
            {"title": "来源一", "url": "https://example.com/a", "snippet": "数据库事务具有原子性一致性隔离性和持久性"},
            {"title": "来源一", "url": "https://example.com/a/", "snippet": "事务把多条操作视为一个整体，发生错误时回滚"},
            {"title": "另一来源", "url": "https://example.org/b", "snippet": "数据库事务具有原子性一致性隔离性和持久性"},
        ]
        with patch("apps.plagiarism.webcompare.search", return_value=hits):
            task = run_web_task(self.teacher, task)
        from apps.plagiarism.webcompare import web_report
        data = web_report(task)
        self.assertEqual(data["hit_count"], WebCompareHit.objects.filter(task=task).count())
        self.assertEqual(data["source_count"], 2)
        self.assertLess(data["source_count"], data["hit_count"])
        self.assertEqual(len(data["sources"]), 2)
        merged = next(s for s in data["sources"] if "example.com/a" in s["url"])
        self.assertGreaterEqual(len(merged["matches"]), 2)
        self.assertTrue(all("sentence" in m and "score" in m for m in merged["matches"]))
        # Every original title/snippet/url is preserved in the hit records.
        self.assertEqual(
            set(WebCompareHit.objects.filter(task=task).values_list("url", flat=True)),
            {"https://example.com/a", "https://example.com/a/", "https://example.org/b"},
        )

    def test_report_statistics_fields(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        hits = [{"title": "数据库事务", "url": "https://example.com/a",
                 "snippet": "数据库事务具有原子性一致性隔离性和持久性"}]
        with patch("apps.plagiarism.webcompare.search", return_value=hits):
            task = run_web_task(self.teacher, task)
        from apps.plagiarism.webcompare import web_report
        data = web_report(task)
        self.assertEqual(data["checked_sentences"], task.checked_sentences)
        self.assertEqual(data["hit_count"], sum(1 for _ in data["hits"]))
        self.assertEqual(data["source_count"], len(data["sources"]))
        self.assertEqual(data["matched_sentence_count"], len({h["sentence"] for h in data["hits"]}))
        self.assertGreater(data["max_score"], 0)
        self.assertGreater(data["average_score"], 0)
        self.assertLessEqual(data["average_score"], data["max_score"])
        self.assertGreaterEqual(data["max_score"], data["average_score"])

    def test_empty_report_statistics_are_zero(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", return_value=[]):
            run_web_task(self.teacher, task)
        from apps.plagiarism.webcompare import web_report
        data = web_report(task)
        self.assertEqual(data["hit_count"], 0)
        self.assertEqual(data["source_count"], 0)
        self.assertEqual(data["matched_sentence_count"], 0)
        self.assertEqual(data["max_score"], 0.0)
        self.assertEqual(data["average_score"], 0.0)

    def test_failed_task_report_has_no_hits(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", side_effect=Exception("boom")):
            run_web_task(self.teacher, task)
        from apps.plagiarism.webcompare import web_report
        data = web_report(task)
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["hit_count"], 0)
        self.assertEqual(data["hits"], [])
        self.assertEqual(data["sources"], [])

    # ---- P-A: execution ownership ----
    def _stale_running_web_task(self, minutes_ago=31):
        task = create_web_task(self.teacher, self.version, 0.5)
        WebCompareTask.objects.filter(pk=task.pk).update(
            status="running", execution_token="token-A",
            started_at=timezone.now() - timedelta(minutes=minutes_ago),
        )
        task.refresh_from_db()
        return task

    def test_web_claim_sets_token_and_started_at(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", return_value=[]):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertNotEqual(task.execution_token, "")
        self.assertIsNotNone(task.started_at)

    def test_web_stale_running_task_is_reclaimed(self):
        task = self._stale_running_web_task()
        with patch("apps.plagiarism.webcompare.search", return_value=[]):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertNotEqual(task.execution_token, "token-A")

    def test_web_recent_running_task_is_not_reclaimed(self):
        task = self._stale_running_web_task(minutes_ago=1)
        with self.assertRaises(ConflictError):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "running")
        self.assertEqual(task.execution_token, "token-A")

    def test_web_legacy_running_task_without_started_at_is_reclaimed(self):
        task = create_web_task(self.teacher, self.version, 0.5)
        WebCompareTask.objects.filter(pk=task.pk).update(status="running", execution_token="token-A")
        with patch("apps.plagiarism.webcompare.search", return_value=[]):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")

    def test_web_obsolete_worker_cannot_commit(self):
        task = self._stale_running_web_task(minutes_ago=31)

        def search_side_effect(_sentence):
            WebCompareTask.objects.filter(pk=task.pk).update(
                execution_token="token-B", started_at=timezone.now(),
            )
            return []

        with patch("apps.plagiarism.webcompare.search", side_effect=search_side_effect), \
             self.assertRaises(ConflictError):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.execution_token, "token-B")
        self.assertEqual(task.status, "running")
        self.assertEqual(WebCompareHit.objects.filter(task=task).count(), 0)
        self.assertEqual(task.checked_sentences, 0)

    def test_web_obsolete_worker_failure_path_is_inert(self):
        task = self._stale_running_web_task(minutes_ago=31)
        summary_before = task.summary

        def search_side_effect(_sentence):
            WebCompareTask.objects.filter(pk=task.pk).update(
                execution_token="token-B", started_at=timezone.now(),
            )
            raise RuntimeError("boom during obsolete run")

        with patch("apps.plagiarism.webcompare.search", side_effect=search_side_effect), \
             self.assertRaises(ConflictError):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.execution_token, "token-B")
        self.assertEqual(task.status, "running")
        self.assertEqual(task.summary, summary_before)
        self.assertEqual(WebCompareHit.objects.filter(task=task).count(), 0)

    def test_web_failure_path_still_caches_extraction(self):
        self.version.extracted_text = ""
        self.version.save(update_fields=["extracted_text"])
        task = create_web_task(self.teacher, self.version, 0.5)
        with patch("apps.plagiarism.webcompare.search", side_effect=RuntimeError("down")), \
             patch("apps.plagiarism.webcompare.absolute_file_path", return_value="a.txt"), \
             patch("apps.plagiarism.webcompare.extract_text", return_value="解析出的文本内容"):
            run_web_task(self.teacher, task)
        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        self.version.refresh_from_db()
        self.assertEqual(self.version.extracted_text, "解析出的文本内容")
        self.assertEqual(self.version.parse_status, "success")
