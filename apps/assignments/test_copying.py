from datetime import timedelta
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import ensure_profile
from apps.courses.models import Course, CourseMember
from apps.plagiarism.services import historical_versions
from apps.submissions.models import Submission, SubmissionVersion
from config.api import BusinessError

from .copying import copy_assignments
from .models import Assignment
from .services import publish_assignment, update_assignment


class CopyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        media = self.settings(MEDIA_ROOT=tmp.name)
        media.enable()
        self.addCleanup(media.disable)
        self.teacher = get_user_model().objects.create_user("teacher")
        ensure_profile(self.teacher, "teacher")
        self.student = get_user_model().objects.create_user("student")
        self.client.force_login(self.teacher)
        self.old, self.new, self.future = [
            Course.objects.create(teacher=self.teacher, code="CS", name="编程", semester=str(year) + "秋")
            for year in (2025, 2026, 2027)
        ]
        CourseMember.objects.create(course=self.new, user=self.student)
        self.url = reverse("course-detail", args=[self.new.pk])
        self.deadline = timezone.now() + timedelta(days=5)
        self.source = Assignment.objects.create(
            course=self.old, created_by=self.teacher, title="旧题", description="内容", status="closed",
            attachment_name="题目.txt", attachment_size=3, attachment=ContentFile(b"abc", name="test.txt"),
            allowed_extensions=["txt"], max_file_size_mb=5, exact_match_treatment="zero",
            allow_resubmit=False, late_policy="reject", deadline=self.deadline,
        )
        self.second = Assignment.objects.create(course=self.old, created_by=self.teacher, title="第二题",
                                                status="published", deadline=self.deadline)

    def test_copy_groups_by_offering_then_latest_publication(self):
        from apps.audit.models import OperationLog

        older = Course.objects.create(teacher=self.teacher, code="CS", name="编程", semester="2021秋")
        same_title = Assignment.objects.create(
            course=older, created_by=self.teacher, title=self.source.title, status="closed", deadline=self.deadline,
        )
        now = timezone.now()
        for item, days in [(self.source, 1), (self.second, 2), (same_title, 0)]:
            event = OperationLog.objects.create(
                action="assignment.publish", target_type="assignment", target_id=str(item.pk),
            )
            OperationLog.objects.filter(pk=event.pk).update(created_at=now - timedelta(days=days))
        page = self.client.get(self.url)
        self.assertEqual(page.context["copy_options"], [self.source, self.second, same_title])
        self.assertContains(page, '<option value="2025秋" selected>')
        self.assertContains(page, '<tbody data-term="2025秋">')
        self.assertContains(page, '<tbody data-term="2021秋" hidden>')
        self.assertContains(page, "2025秋 · 2 份作业")
        self.assertContains(page, timezone.localtime(now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M"))

    def test_copy_publish_and_renamed_history(self):
        sub = Submission.objects.create(assignment=self.source, student=self.student, latest_version_no=1)
        version = SubmissionVersion.objects.create(submission=sub, version_no=1, original_name="v.txt",
            file_path="v.txt", file_size=3, sha256="a"*64, submitted_at=timezone.now())
        page = self.client.get(self.url)
        self.assertContains(page, "复制往年作业")
        self.assertContains(page, "题目.txt")
        response = self.client.post(self.url, {"action": "copy-assignments", "source": [self.source.pk, self.second.pk]}, follow=True)
        self.assertContains(response, "已复制 2 份草稿")
        draft = self.new.assignments.get(original_assignment=self.source)
        self.assertEqual(draft.status, "draft")
        self.assertIsNone(draft.deadline)
        self.assertEqual(draft.recipients.count(), 0)
        self.assertFalse(Submission.objects.filter(assignment=draft).exists())
        for field in ("title", "description", "attachment_name", "attachment_size", "allowed_extensions",
                      "max_file_size_mb", "exact_match_treatment", "allow_resubmit", "late_policy"):
            self.assertEqual(getattr(draft, field), getattr(self.source, field))
        self.assertNotEqual(draft.attachment.name, self.source.attachment.name)
        with draft.attachment.open() as stream:
            self.assertEqual(stream.read(), b"abc")
        self.assertContains(self.client.get(reverse("assignment-detail", args=[draft.pk])), "待设置")
        with self.assertRaises(BusinessError):
            publish_assignment(actor=self.teacher, assignment=draft)
        with self.assertRaises(BusinessError):
            copy_assignments(self.teacher, self.new.pk, [self.source.pk])
        draft = update_assignment(actor=self.teacher, assignment=draft, payload={"title": "新题", "deadline": self.deadline})
        publish_assignment(actor=self.teacher, assignment=draft)
        self.assertEqual(draft.recipients.count(), 1)
        self.assertEqual(historical_versions(draft), [version])
        later = copy_assignments(self.teacher, self.future.pk, [draft.pk])[0]
        self.assertEqual(historical_versions(later), [version])

    def test_publish_copy_directly_with_deadline(self):
        draft = copy_assignments(self.teacher, self.new.pk, [self.source.pk])[0]
        url = reverse("api-assignment-publish", args=[draft.pk])
        detail = reverse("assignment-detail", args=[draft.pk])
        self.assertContains(self.client.get(detail), 'class="btn btn-sm btn-primary btn-publish"')
        for page in (detail, self.url):
            self.assertContains(self.client.get(page), 'id="publish-deadline"')
        expired = (timezone.now() - timedelta(days=1)).isoformat()
        self.assertEqual(self.client.post(url, {"confirm": True, "deadline": expired}).status_code, 400)
        draft.refresh_from_db()
        self.assertIsNone(draft.deadline)
        self.assertFalse(draft.recipients.exists())
        deadline = timezone.localtime(self.deadline).replace(second=0, microsecond=0)
        self.assertEqual(self.client.post(url, {"confirm": True, "deadline": deadline.isoformat()}).status_code, 200)
        draft.refresh_from_db()
        self.assertEqual(draft.status, "published")
        self.assertEqual(draft.deadline, deadline)
        self.assertEqual(draft.exact_match_treatment, "zero")
        self.assertEqual(draft.recipients.get().student, self.student)
        self.client.force_login(self.student)
        self.assertContains(self.client.get(detail), draft.title)

    def test_permissions_and_other_offerings(self):
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(self.url), "复制往年作业")
        self.assertEqual(self.client.post(self.url, {"action": "copy-assignments", "source": self.source.pk}).status_code, 403)
        other = Course.objects.create(teacher=self.teacher, name="其他", code="OTHER", semester="2024秋")
        for course in (other, self.future, self.new):
            item = Assignment.objects.create(course=course, created_by=self.teacher, title="无效来源",
                                             status="published", deadline=self.deadline)
            with self.assertRaises(BusinessError):
                copy_assignments(self.teacher, self.new.pk, [self.source.pk, item.pk])
        self.assertFalse(self.new.assignments.filter(status="draft").exists())

    def test_failed_batch_removes_copied_files(self):
        self.source.attachment.storage.delete(self.source.attachment.name)
        self.second.attachment.save("ok.txt", ContentFile(b"abc"))
        self.second.attachment_name = "ok.txt"
        self.second.save()
        with self.assertRaises(BusinessError):
            copy_assignments(self.teacher, self.new.pk, [self.source.pk, self.second.pk])
        self.assertFalse(self.new.assignments.exists())
        from pathlib import Path
        from django.conf import settings
        self.assertFalse(list((Path(settings.MEDIA_ROOT) / "assignments" / str(self.new.pk)).glob("*")))
