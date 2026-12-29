from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment
from apps.courses.models import Course, CourseMember
from apps.grading.models import Grade
from apps.grading.services import publish_assignment, save_grade
from apps.plagiarism.models import ReviewAppeal, ReviewDecision, SimilarityResult
from apps.plagiarism.review import decide
from apps.plagiarism.services import create_task, run_task
from apps.submissions.models import Submission, SubmissionVersion


class ReviewBatchWorkflowTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.students = [User.objects.create_user(f"student{i}") for i in range(3)]
        course = Course.objects.create(code="GR2", name="课程", semester="2026秋", teacher=self.teacher)
        self.assignment = Assignment.objects.create(course=course, created_by=self.teacher, title="作业",
            deadline=timezone.now()+timedelta(days=1), status="published", allowed_extensions=["txt"])
        self.versions = []
        for student in self.students:
            CourseMember.objects.create(course=course, user=student)
            sub = Submission.objects.create(assignment=self.assignment, student=student, latest_version_no=1)
            self.versions.append(SubmissionVersion.objects.create(submission=sub, version_no=1,
                original_name="a.txt", file_path="a.txt", file_size=1, sha256="a"*64, submitted_at=timezone.now()))
        self.task = create_task(self.teacher, self.assignment, 0.8)
        self.task.status = "completed"
        self.task.save()
        items = list(self.task.items.order_by("id"))
        self.result = SimilarityResult.objects.create(task=self.task, left=items[0], right=items[1], score=0.95)
        self.list_url = f"/api/v1/assignments/{self.assignment.pk}/submissions/"
        self.batch_url = f"/api/v1/assignments/{self.assignment.pk}/grades/publish/"

    def test_review_student_specific_cancel_and_appeal(self):
        self.client.force_login(self.teacher)
        url = reverse("plagiarism-review", args=[self.result.pk])
        self.assertContains(self.client.get(url), "判为抄袭")
        response = self.client.post(url, {"version_id": self.versions[0].pk, "action": "confirmed",
            "reason": "片段相同", "treatment": "zero"})
        self.assertEqual(response.status_code, 302)
        decision = ReviewDecision.objects.get()
        grade = Grade.objects.get(version=self.versions[0])
        self.assertEqual(grade.score, 0)
        self.assertEqual(grade.status, Grade.Status.DRAFT)
        items = list(self.task.items.order_by("id"))
        related = SimilarityResult.objects.create(task=self.task, left=items[0], right=items[2], score=0.97)
        other_pair = reverse("plagiarism-review", args=[related.pk])
        self.assertContains(self.client.get(other_pair), "打开原认定记录")
        data = self.client.get(f"/api/v1/plagiarism-tasks/{self.task.pk}/").json()["data"]
        self.assertEqual(data["groups"][0]["matrix"][0][2]["review_states"], ["confirmed", "pending"])
        rows = self.client.get(self.list_url).json()["data"]["items"]
        status = {r["student_id"]: r["review_status"] for r in rows}
        self.assertEqual(status[self.students[0].pk], "confirmed")
        self.assertEqual(status[self.students[1].pk], "pending")
        self.assertEqual(status[self.students[2].pk], "pending")
        self.client.force_login(self.students[0])
        own = reverse("my-plagiarism-reviews", args=[self.assignment.pk])
        self.assertContains(self.client.get(own), "片段相同")
        self.assertEqual(self.client.post(own, {"decision_id": decision.pk, "reason": "申请复核"}).status_code, 302)
        self.client.force_login(self.students[1])
        self.assertNotContains(self.client.get(own), "片段相同")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(url, {"version_id": self.versions[0].pk, "action": "withdraw"}).status_code, 302)
        decision.refresh_from_db()
        self.assertEqual(decision.status, "withdrawn")
        self.assertFalse(Grade.objects.filter(pk=grade.pk).exists())
        self.assertNotContains(self.client.get(other_pair), "打开原认定记录")
        rows = self.client.get(self.list_url).json()["data"]["items"]
        self.assertNotEqual(next(r for r in rows if r["student_id"] == self.students[0].pk)["review_status"], "confirmed")

    def test_batch_latest_grades_and_sort(self):
        save_grade(self.teacher, self.versions[2].pk, 89, "ok")
        self.client.force_login(self.teacher)
        rows = self.client.get(self.list_url).json()["data"]["items"]
        self.assertEqual(rows[-1]["student_id"], self.students[2].pk)
        self.assertEqual(rows[-1]["grade_status"], "draft")
        self.client.force_login(self.students[2])
        self.assertEqual(self.client.post(self.batch_url).status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/assignments/{self.assignment.pk}/grade/me/").json()["data"], [])
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.batch_url).json()["data"]["count"], 1)
        self.assertEqual(Grade.objects.get().status, "published")
        self.assertEqual(self.client.post(self.batch_url).json()["data"]["count"], 0)
        self.assertFalse(self.client.get(self.batch_url).json()["data"]["all_published"])
        save_grade(self.teacher, self.versions[0].pk, 85, "")
        save_grade(self.teacher, self.versions[1].pk, 86, "")
        self.assertEqual(self.client.post(self.batch_url).json()["data"]["count"], 2)
        self.assertTrue(self.client.get(self.batch_url).json()["data"]["all_published"])

    def test_received_followups_distinguish_late_and_requested_resubmissions(self):
        deadline = timezone.now() - timedelta(hours=1)
        self.assignment.deadline = deadline
        self.assignment.late_policy = "allow"
        self.assignment.save(update_fields=["deadline", "late_policy"])
        SubmissionVersion.objects.filter(pk__in=[self.versions[0].pk, self.versions[2].pk]).update(
            submitted_at=deadline - timedelta(hours=1),
        )
        decide(self.teacher, self.result, self.versions[0].pk, "confirmed", "要求重交", "resubmit",
               timezone.now() + timedelta(days=1))
        resubmitted = SubmissionVersion.objects.create(
            submission=self.versions[0].submission, version_no=2, original_name="v2.txt",
            file_path="v2.txt", file_size=1, sha256="b" * 64, submitted_at=deadline - timedelta(minutes=10),
        )
        Submission.objects.filter(pk=resubmitted.submission_id).update(latest_version_no=2)
        self.client.force_login(self.teacher)
        queue_url = reverse("teaching-tasks", args=["followup-submissions"])
        home = self.client.get("/home/")
        card = next(card for card in home.context["teacher_task_cards"] if card["kind"] == "followup-submissions")
        result = self.client.get(queue_url)
        rows = list(result.context["task_page"])
        self.assertEqual(card["count"], 2)
        self.assertEqual(
            {row.pk: (row.after_deadline, row.requested_resubmission) for row in rows},
            {self.versions[1].pk: (True, False), resubmitted.pk: (False, True)},
        )
        self.assertContains(result, "截止后提交")
        self.assertContains(result, "按要求重交")
        SubmissionVersion.objects.filter(pk=resubmitted.pk).update(submitted_at=timezone.now())
        rows = {row.pk: row for row in self.client.get(queue_url).context["task_page"]}
        self.assertTrue(rows[resubmitted.pk].after_deadline and rows[resubmitted.pk].requested_resubmission)
        self.client.force_login(self.students[0])
        self.assertEqual(self.client.get(queue_url).status_code, 403)

    @patch("apps.plagiarism.services.absolute_file_path", return_value=None)
    def test_exact_match_auto_zero_requires_equal_text_and_is_reversible(self, _path):
        self.assignment.exact_match_treatment = "zero"
        self.assignment.save(update_fields=["exact_match_treatment"])
        texts = ["同一份完整作业内容", "同一份完整作业内容", "同一份完整作业内容。"]
        for _ in range(2):
            task = create_task(self.teacher, self.assignment, 1.0)
            with patch("apps.plagiarism.services.extract_text", side_effect=texts):
                self.assertEqual(run_task(self.teacher, task).status, "completed")
        self.assertEqual(Grade.objects.filter(score=0, status=Grade.Status.DRAFT).count(), 2)
        self.assertEqual(ReviewDecision.objects.count(), 2)
        self.assertFalse(ReviewDecision.objects.filter(version=self.versions[2]).exists())
        decision = ReviewDecision.objects.get(version=self.versions[0])
        decide(self.teacher, decision.result, decision.version_id, "withdraw", "")
        task = create_task(self.teacher, self.assignment, 1.0)
        with patch("apps.plagiarism.services.extract_text", side_effect=texts):
            self.assertEqual(run_task(self.teacher, task).status, "completed")
        self.assertFalse(Grade.objects.filter(version=self.versions[0]).exists())

    @patch("apps.plagiarism.services.absolute_file_path", return_value=None)
    def test_exact_match_resubmission_waiting_and_overdue(self, _path):
        self.assignment.exact_match_treatment = "resubmit"
        self.assignment.save(update_fields=["exact_match_treatment"])
        save_grade(self.teacher, self.versions[0].pk, 80, "")
        task = create_task(self.teacher, self.assignment, 0.8)
        with patch("apps.plagiarism.services.extract_text", return_value="完全一样的内容"):
            self.assertEqual(run_task(self.teacher, task).status, "completed")
        self.assertEqual(ReviewDecision.objects.filter(treatment="resubmit").count(), 3)
        ReviewDecision.objects.filter(version=self.versions[0]).update(
            resubmit_deadline=timezone.now() - timedelta(minutes=1),
        )
        self.client.force_login(self.teacher)
        rows = self.client.get(self.list_url).json()["data"]["items"]
        states = {row["student_id"]: row["resubmission_status"] for row in rows}
        self.assertEqual(states[self.students[0].pk], "overdue")
        self.assertEqual(states[self.students[1].pk], "waiting")
        totals = self.client.get(self.batch_url).json()["data"]
        self.assertEqual((totals["awaiting_resubmission"], totals["resubmission_overdue"], totals["ungraded"]), (2, 1, 0))
        self.assertEqual(publish_assignment(self.teacher, self.assignment), 0)

    def test_special_resubmit_with_closed_assignment(self):
        self.assignment.status = "closed"
        self.assignment.allow_resubmit = False
        self.assignment.deadline = timezone.now() - timedelta(days=1)
        self.assignment.save()
        decide(self.teacher, self.result, self.versions[0].pk, "confirmed", "重交", "resubmit", timezone.now()+timedelta(days=1))
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            self.client.force_login(self.students[1])
            response = self.client.post(self.list_url, {"file": SimpleUploadedFile("test.txt", b"new", content_type="text/plain")})
            self.assertEqual(response.status_code, 400)
            self.client.force_login(self.students[0])
            response = self.client.post(self.list_url, {"file": SimpleUploadedFile("test.txt", b"new", content_type="text/plain")})
            self.assertEqual(response.status_code, 201)
            response = self.client.post(self.list_url, {"file": SimpleUploadedFile("test.txt", b"new", content_type="text/plain")})
            self.assertEqual(response.status_code, 400)
        self.client.force_login(self.teacher)
        rows = self.client.get(self.list_url).json()["data"]["items"]
        row = next(row for row in rows if row["student_id"] == self.students[0].pk)
        self.assertEqual((row["resubmission_status"], row["latest_version_no"], row["resubmitted_from"]), ("received", 2, 1))

    def test_zero_can_be_published_and_withdrawal_restores_previous_draft(self):
        original = save_grade(self.teacher, self.versions[0].pk, 86, "原评语")
        decide(self.teacher, self.result, self.versions[0].pk, "confirmed", "复核后记零分", "zero")
        original.refresh_from_db()
        self.assertEqual(original.score, 0)
        self.assertEqual(publish_assignment(self.teacher, self.assignment), 1)
        decide(self.teacher, self.result, self.versions[0].pk, "withdraw", "撤销认定")
        original.refresh_from_db()
        self.assertEqual(original.score, 86)
        self.assertEqual(original.status, Grade.Status.DRAFT)
        self.assertEqual(original.comment, "原评语")
        self.assertIsNone(original.published_at)

    def test_plagiarism_appeal_can_extend_deadline_and_revoke_decision(self):
        initial = timezone.now() + timedelta(days=1)
        decision = decide(self.teacher, self.result, self.versions[0].pk, "confirmed",
                          "重交", "resubmit", initial)
        student_url = reverse("my-plagiarism-reviews", args=[self.assignment.pk])
        teacher_url = reverse("plagiarism-review", args=[self.result.pk])
        self.client.force_login(self.students[0])
        self.assertEqual(self.client.post(student_url, {
            "decision_id": decision.pk, "reason": "请求延长重交时间",
        }).status_code, 302)
        page = self.client.get(student_url)
        self.assertContains(page, "待教师处理")
        self.assertNotContains(page, 'name="decision_id"')
        appeal = ReviewAppeal.objects.get(decision=decision)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(teacher_url), "发布申诉结论")
        extended = timezone.localtime(initial + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
        self.assertEqual(self.client.post(teacher_url, {
            "action": "reply", "appeal_id": appeal.pk, "outcome": "adjust", "treatment": "resubmit",
            "deadline": extended, "reply": "批准延期，请按新期限提交。",
        }).status_code, 302)
        decision.refresh_from_db()
        self.assertGreater(decision.resubmit_deadline, initial)
        self.client.force_login(self.students[0])
        page = self.client.get(student_url)
        self.assertContains(page, "调整处理方式")
        self.assertContains(page, "批准延期")
        self.assertContains(page, "补充申诉材料")
        self.assertEqual(self.client.post(student_url, {
            "decision_id": decision.pk, "reason": "有新的写作记录",
        }).status_code, 302)
        followup = ReviewAppeal.objects.filter(decision=decision, resolved_at__isnull=True).get()
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(teacher_url, {
            "action": "reply", "appeal_id": followup.pk, "outcome": "revoke", "reply": "根据创作记录撤销认定。",
        }).status_code, 302)
        decision.refresh_from_db()
        self.assertEqual(decision.status, "withdrawn")
        self.client.force_login(self.students[0])
        self.assertContains(self.client.get(student_url), "撤销认定")
        self.assertNotContains(self.client.get(student_url), 'name="decision_id"')
