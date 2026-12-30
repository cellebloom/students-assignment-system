from datetime import timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient
from apps.courses.dashboard import with_teacher_grading_state
from apps.courses.models import Course, CourseMember
from apps.courses.semesters import current_semester
from apps.submissions.services import submission_block_reason, submit_version
from config.api import BusinessError
from .models import Appeal, Grade
from .services import change_collection, grading_progress, publish_assignment, save_missing, submit_appeal


class MissingTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("instructor")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        course = Course.objects.create(code="M", name="课程", semester=current_semester(), teacher=self.teacher)
        self.work = Assignment.objects.create(course=course, created_by=self.teacher, title="未交评分测试",
            status="published", late_policy="allow", deadline=timezone.now() - timedelta(days=1))
        self.members = []
        for name in ["first", "second"]:
            user = User.objects.create_user(name)
            CourseMember.objects.create(course=course, user=user)
            self.members.append(AssignmentRecipient.objects.create(assignment=self.work, student=user))
        self.client.force_login(self.teacher)
        self.url = reverse("assignment-collection", args=[self.work.pk])

    def test_close_and_appeal(self):
        first, second = self.members
        self.assertContains(self.client.get(f"/assignments/{self.work.pk}/?tab=submissions"), "关闭提交并将未交作业记零分")
        self.assertEqual(self.client.post(reverse("missing-grade", args=[first.pk]), {
            "action": "save", "score": "83", "comment": "线下"}).status_code, 302)
        self.client.post(self.url, {"action": "close-zero", "confirmed": "yes"})
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, "closed")
        self.assertEqual(Grade.objects.get(recipient=first).score, 83)
        grade = Grade.objects.get(recipient=second)
        self.assertEqual((grade.status, grade.score), ("draft", 0))
        self.assertEqual(change_collection(self.teacher, self.work.pk, "close-zero"), 0)
        rows = self.client.get(f"/api/v1/assignments/{self.work.pk}/submissions/?include_unsubmitted=true").json()["data"]["items"]
        self.assertTrue(all(row["can_grade"] and not row["submission_id"] for row in rows))
        self.assertEqual({row["grade_score"] for row in rows}, {"83.00", "0.00"})
        self.assertEqual(grading_progress(self.teacher, self.work)["submitted"], 0)
        self.assertEqual(publish_assignment(self.teacher, self.work), 2)
        self.assertTrue(grading_progress(self.teacher, self.work)["all_published"])
        self.assertEqual(with_teacher_grading_state(Assignment.objects.all()).get().grading_state, "graded")
        appeal = submit_appeal(second.student, grade.pk, "请允许补交")
        self.assertContains(self.client.get("/home/tasks/grade-appeals/"), grade.grading_url)
        self.assertContains(self.client.get(f"/assignments/{self.work.pk}/?tab=appeals"), grade.grading_url)
        due = timezone.localtime() + timedelta(days=1)
        self.assertEqual(self.client.post(grade.grading_url, {"action": "resolve", "decision": "makeup",
            "due": due.strftime("%Y-%m-%dT%H:%M"), "reply": "同意", "appeal_id": appeal.pk}).status_code, 302)
        self.assertTrue(submission_block_reason(first.student, self.work))
        self.assertIsNone(submission_block_reason(second.student, self.work))
        self.assertEqual(with_teacher_grading_state(Assignment.objects.all()).get().grading_state, "pending-grades")
        self.client.force_login(second.student)
        self.assertEqual(self.client.get("/assignments/").context["assignment_pending_count"], 1)
        self.assertContains(self.client.get("/home/"), self.work.title)
        self.assertContains(self.client.get(f"/assignments/{self.work.pk}/?tab=results"), "未提交")
        self.assertContains(self.client.get(f"/assignments/{self.work.pk}/grades/"), "已允许补交")
        self.assertContains(self.client.get(f"/assignments/{self.work.pk}/?tab=submit"), "补交截止")
        with TemporaryDirectory() as tmp, self.settings(MEDIA_ROOT=tmp):
            submit_version(user=second.student, assignment=self.work, uploaded_file=SimpleUploadedFile("a.txt", b"hello"))
        self.assertTrue(submission_block_reason(second.student, self.work))
        self.assertEqual(grading_progress(self.teacher, self.work)["ungraded"], 1)
        self.assertEqual(Grade.objects.get(pk=grade.pk).status, "withdrawn")

    def test_adjustment_and_expired_makeup(self):
        change_collection(self.teacher, self.work.pk, "close-zero")
        publish_assignment(self.teacher, self.work)
        grade = Grade.objects.get(recipient=self.members[0])
        appeal = submit_appeal(self.members[0].student, grade.pk, "提交了纸质版")
        self.client.post(grade.grading_url, {"action": "resolve", "decision": "adjust",
            "new_score": "92", "reply": "核实通过", "appeal_id": appeal.pk})
        grade.refresh_from_db()
        self.assertEqual(grade.score, 92)
        grade.makeup_until = timezone.now() - timedelta(minutes=5)
        grade.save()
        self.work.refresh_from_db()
        self.assertTrue(submission_block_reason(self.members[0].student, self.work))
        self.assertTrue(grading_progress(self.teacher, self.work)["all_published"])

    def test_guards_and_reopen(self):
        first, second = self.members
        self.client.post(self.url, {"action": "close-zero"})
        self.assertFalse(Grade.objects.exists())
        with self.assertRaises(BusinessError):
            change_collection(first.student, self.work.pk, "close-zero")
        change_collection(self.teacher, self.work.pk, "close-zero")
        change_collection(self.teacher, self.work.pk, "reopen", timezone.now() + timedelta(days=2))
        self.work.refresh_from_db()
        self.assertIsNone(submission_block_reason(first.student, self.work))
        with self.assertRaises(BusinessError):
            save_missing(self.teacher, first.pk, 0, "")
        with self.assertRaises(BusinessError):
            change_collection(self.teacher, self.work.pk, "close-zero")
