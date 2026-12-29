"""Assignment requirements, private download and multipart regression coverage."""
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile, UserRole
from apps.courses.models import Course, CourseMember, MemberStatus
from apps.submissions.models import Submission, SubmissionVersion
from config.api import BusinessError

from .attachments import MAX_ATTACHMENT_SIZE, validate_attachment
from .models import Assignment, AssignmentRecipient, AssignmentStatus, LatePolicy
from .services import create_assignment, update_assignment


class AssignmentRequirementsTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name)
        override = override_settings(MEDIA_ROOT=folder.name)
        override.enable()
        self.addCleanup(override.disable)
        self.client = APIClient()
        users = get_user_model()
        self.teacher = users.objects.create_user("requirements_teacher")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER)
        self.student = users.objects.create_user("requirements_student")
        self.outsider = users.objects.create_user("requirements_outsider")
        self.other_teacher = users.objects.create_user("other_teacher")
        UserProfile.objects.create(user=self.other_teacher, role=UserRole.TEACHER)
        self.course = Course.objects.create(code="REQ-1", name="课程", semester="2026", teacher=self.teacher)
        self.member = CourseMember.objects.create(course=self.course, user=self.student)
        self.collection = f"/api/v1/courses/{self.course.pk}/assignments/"
        self.client.force_authenticate(self.teacher)

    def payload(self, **extra):
        return {
            "title": "文字或文件作业",
            "deadline": (timezone.now() + timedelta(days=3)).isoformat(),
            **extra,
        }

    def upload(self, name="作业要求.txt", data=b"Homework requirements", content_type="text/plain"):
        return SimpleUploadedFile(name, data, content_type=content_type)

    def create_with_attachment(self, **extra):
        response = self.client.post(
            self.collection, self.payload(attachment=self.upload(), **extra), format="multipart"
        )
        self.assertEqual(response.status_code, 201, response.content)
        return Assignment.objects.get(pk=response.json()["data"]["id"]), response.json()["data"]

    def test_json_text_only_and_legacy_blank_description(self):
        for description in ["完成第1题\n提交解题过程", ""]:
            response = self.client.post(self.collection, self.payload(description=description), format="json")
            self.assertEqual(response.status_code, 201, response.content)
            self.assertEqual(response.json()["data"]["description"], description)
            self.assertIsNone(response.json()["data"]["attachment"])

    def test_publish_saves_exact_match_policy_and_rejects_invalid_treatment(self):
        assignment, data = self.create_with_attachment()
        self.assertEqual(data["exact_match_treatment"], "")
        url = f"/api/v1/assignments/{assignment.pk}/publish/"
        self.assertEqual(self.client.post(url, {"confirm": True, "exact_match_treatment": "deduct"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(url, {"confirm": True, "exact_match_treatment": "resubmit"}, format="json").status_code, 200)
        assignment.refresh_from_db()
        self.assertEqual(assignment.exact_match_treatment, "resubmit")

    def test_file_only_and_combined_requirements_publish_and_download(self):
        for description in ["", "请阅读附件要求"]:
            self.client.force_authenticate(self.teacher)
            assignment, data = self.create_with_attachment(description=description)
            self.assertEqual(data["description"], description)
            self.assertEqual(data["attachment"]["name"], "作业要求.txt")
            self.assertEqual(data["attachment"]["size"], len(b"Homework requirements"))
            self.assertNotIn("作业要求", assignment.attachment.name)
            self.assertTrue(assignment.attachment.storage.exists(assignment.attachment.name))
            endpoint = f"/api/v1/assignments/{assignment.pk}/"
            self.assertEqual(self.client.post(endpoint + "publish/", {"confirm": True}, format="json").status_code, 200)
            self.client.force_authenticate(self.student)
            self.assertEqual(self.client.get(endpoint).status_code, 200)
            response = self.client.get(data["attachment"]["download_url"])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), b"Homework requirements")
            self.assertIn("attachment;", response["Content-Disposition"])
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_multipart_extension_list_and_false_boolean(self):
        assignment, _ = self.create_with_attachment(allowed_extensions=["txt", "pdf"], allow_resubmit="false")
        self.assertEqual(assignment.extensions, ["txt", "pdf"])
        self.assertFalse(assignment.allow_resubmit)

    def test_draft_detail_page_and_attachment_hidden_from_students(self):
        assignment, data = self.create_with_attachment()
        detail = f"/api/v1/assignments/{assignment.pk}/"
        attachment_url = data["attachment"]["download_url"]
        response = self.client.get(attachment_url)
        self.assertEqual(response.status_code, 200)
        # Consume the stream so its FileResponse handle is released; the test
        # client's streaming wrapper closes it with close_old_connections
        # disconnected, unlike a bare response.close() (which would tear down
        # the connection inside TestCase's atomic block on PostgreSQL).
        b"".join(response.streaming_content)
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(attachment_url).status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(f"/assignments/{assignment.pk}/").status_code, 404)

    def test_attachment_permissions_after_publication_and_close(self):
        assignment, data = self.create_with_attachment()
        assignment.status = AssignmentStatus.PUBLISHED
        assignment.save()
        url = data["attachment"]["download_url"]
        for user in [self.outsider, self.other_teacher]:
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(url).status_code, [401, 403])
        self.member.status = MemberStatus.REMOVED
        self.member.save()
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.member.status = MemberStatus.ACTIVE
        self.member.save()
        assignment.status = AssignmentStatus.CLOSED
        assignment.save()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        b"".join(response.streaming_content)

    def test_invalid_uploads_leave_no_assignment_or_file(self):
        uploads = [
            self.upload("payload.html", b"<script></script>", "text/html"),
            self.upload("mismatch.pdf", b"text", "text/plain"),
            self.upload(data=b""),
        ]
        for upload in uploads:
            response = self.client.post(self.collection, self.payload(attachment=upload), format="multipart")
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(list(self.media.rglob("*")), [])
        too_large = self.upload()
        too_large.size = MAX_ATTACHMENT_SIZE + 1
        with self.assertRaises(BusinessError) as error:
            validate_attachment(too_large)
        self.assertEqual(error.exception.http_status, 413)

    def test_student_and_other_teacher_cannot_create(self):
        for user in [self.student, self.other_teacher]:
            self.client.force_authenticate(user)
            response = self.client.post(self.collection, self.payload(attachment=self.upload()), format="multipart")
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Assignment.objects.exists())
        self.assertEqual(list(self.media.rglob("*")), [])

    def test_missing_attachment_returns_404(self):
        assignment, data = self.create_with_attachment()
        assignment.attachment.storage.delete(assignment.attachment.name)
        self.assertEqual(self.client.get(data["attachment"]["download_url"]).status_code, 404)

    def test_replacement_preserves_old_file_until_commit(self):
        assignment, _ = self.create_with_attachment()
        old_path = self.media / assignment.attachment.name
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                f"/api/v1/assignments/{assignment.pk}/",
                {"attachment": self.upload("new.txt", b"new requirements")}, format="multipart",
            )
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(old_path.exists())
        self.assertFalse(old_path.exists())
        assignment.refresh_from_db()
        self.assertEqual(assignment.attachment_name, "new.txt")
        with assignment.attachment.open("rb") as stream:
            self.assertEqual(stream.read(), b"new requirements")

    def test_database_failure_cleans_new_attachment(self):
        with patch("apps.assignments.services.log_operation", side_effect=RuntimeError("database failure")):
            with self.assertRaises(RuntimeError):
                create_assignment(actor=self.teacher, course=self.course, payload={
                    "title": "rollback", "deadline": timezone.now() + timedelta(days=1), "attachment": self.upload(),
                })
        self.assertFalse(Assignment.objects.exists())
        self.assertFalse(any(path.is_file() for path in self.media.rglob("*")))

    def test_replacement_failure_preserves_original(self):
        assignment, _ = self.create_with_attachment()
        old_name = assignment.attachment.name
        with patch("apps.assignments.services.log_operation", side_effect=RuntimeError("database failure")):
            with self.assertRaises(RuntimeError):
                update_assignment(actor=self.teacher, assignment=assignment, payload={"attachment": self.upload("new.txt")})
        assignment.refresh_from_db()
        self.assertEqual(assignment.attachment.name, old_name)
        self.assertTrue((self.media / old_name).exists())
        self.assertEqual(len([path for path in self.media.rglob("*") if path.is_file()]), 1)

    def test_storage_failure_does_not_delete_existing_attachment(self):
        assignment, _ = self.create_with_attachment()
        old_name = assignment.attachment.name
        with patch.object(assignment.attachment.storage, "save", side_effect=OSError("disk unavailable")):
            with self.assertRaises(BusinessError):
                update_assignment(actor=self.teacher, assignment=assignment, payload={"attachment": self.upload("new.txt")})
        assignment.refresh_from_db()
        self.assertEqual(assignment.attachment.name, old_name)
        self.assertTrue((self.media / old_name).exists())

    def test_other_teacher_cannot_replace_attachment(self):
        assignment, _ = self.create_with_attachment()
        old_name = assignment.attachment.name
        self.client.force_authenticate(self.other_teacher)
        response = self.client.patch(
            f"/api/v1/assignments/{assignment.pk}/", {"attachment": self.upload("new.txt")}, format="multipart"
        )
        self.assertEqual(response.status_code, 403)
        assignment.refresh_from_db()
        self.assertEqual(assignment.attachment.name, old_name)
        self.assertEqual(len([path for path in self.media.rglob("*") if path.is_file()]), 1)


class AssignmentDetailPageActionsTests(TestCase):
    """Batch 1: draft edit / close UI and student upload state (FR04, FR05)."""

    def setUp(self):
        self.client = APIClient()
        users = get_user_model()
        self.teacher = users.objects.create_user("detail_teacher")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER, display_name="任课教师")
        self.student = users.objects.create_user("detail_student")
        UserProfile.objects.create(user=self.student, role=UserRole.STUDENT, display_name="学生")
        self.course = Course.objects.create(code="DETAIL-1", name="详情页课程", semester="2026秋", teacher=self.teacher)
        CourseMember.objects.create(course=self.course, user=self.student)

    def create(self, status=AssignmentStatus.DRAFT, deadline_days=3, **extra):
        assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="草稿作业",
            deadline=timezone.now() + timedelta(days=deadline_days), status=status,
            allowed_extensions=["txt", "pdf"], max_file_size_mb=5, **extra,
        )
        AssignmentRecipient.objects.create(assignment=assignment, student=self.student)
        return assignment

    def page(self, assignment, tab="view"):
        return self.client.get(f"/assignments/{assignment.pk}/", {"tab": tab})

    def test_teacher_sees_edit_button_only_for_draft(self):
        draft = self.create()
        self.client.force_login(self.teacher)
        self.assertContains(self.page(draft), 'id="btn-edit-assignment"')
        self.assertNotContains(self.page(draft), 'id="btn-close-assignment"')
        published = self.create(status=AssignmentStatus.PUBLISHED)
        self.assertNotContains(self.page(published), 'id="btn-edit-assignment"')
        self.assertContains(self.page(published), 'id="btn-close-assignment"')
        closed = self.create(status=AssignmentStatus.CLOSED)
        page = self.page(closed)
        self.assertNotContains(page, 'id="btn-edit-assignment"')
        self.assertNotContains(page, 'id="btn-close-assignment"')

    def test_student_never_sees_teacher_action_buttons(self):
        for status in (AssignmentStatus.DRAFT, AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED):
            assignment = self.create(status=status)
            self.client.force_login(self.student)
            page = self.page(assignment)
            if status == AssignmentStatus.DRAFT:
                self.assertEqual(page.status_code, 404)
                continue
            self.assertNotContains(page, 'id="btn-edit-assignment"')
            self.assertNotContains(page, 'id="btn-close-assignment"')

    def test_draft_patch_round_trip_and_published_unchanged_by_ui(self):
        draft = self.create()
        self.client.force_login(self.teacher)
        new_deadline = timezone.now() + timedelta(days=9)
        response = self.client.patch(
            f"/api/v1/assignments/{draft.pk}/",
            {"title": "改后的标题", "deadline": new_deadline.isoformat(), "late_policy": "reject",
             "allowed_extensions": ["txt"], "max_file_size_mb": 7, "allow_resubmit": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        draft.refresh_from_db()
        self.assertEqual(draft.title, "改后的标题")
        self.assertEqual(draft.late_policy, "reject")
        self.assertEqual(draft.extensions, ["txt"])
        self.assertEqual(draft.max_file_size_mb, 7)
        self.assertFalse(draft.allow_resubmit)
        self.assertEqual(draft.status, AssignmentStatus.DRAFT)

    def test_patch_rejects_non_draft_assignments(self):
        self.client.force_login(self.teacher)
        for status in (AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED, AssignmentStatus.ARCHIVED):
            with self.subTest(status=status):
                assignment = self.create(status=status)
                original_title = assignment.title
                response = self.client.patch(
                    f"/api/v1/assignments/{assignment.pk}/", {"title": "修改后的作业"}, format="json",
                )
                self.assertEqual(response.status_code, 400, response.content)
                assignment.refresh_from_db()
                self.assertEqual(assignment.title, original_title)

    def test_close_published_assignment_api(self):
        published = self.create(status=AssignmentStatus.PUBLISHED)
        self.client.force_login(self.teacher)
        response = self.client.post(f"/api/v1/assignments/{published.pk}/close/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["status"], "closed")
        published.refresh_from_db()
        self.assertEqual(published.status, AssignmentStatus.CLOSED)

    def test_student_cannot_close_assignment(self):
        published = self.create(status=AssignmentStatus.PUBLISHED)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(f"/api/v1/assignments/{published.pk}/close/", {}).status_code, 403)

    def test_student_upload_enabled_before_deadline_and_shows_types(self):
        published = self.create(status=AssignmentStatus.PUBLISHED, deadline_days=2)
        self.client.force_login(self.student)
        page = self.page(published, "submit")
        self.assertContains(page, 'id="upload-form"')
        self.assertContains(page, 'accept=".txt,.pdf"')
        self.assertNotContains(page, 'id="upload-blocked-reason"')
        self.assertIn('type="submit" id="btn-upload">', page.content.decode("utf-8"))

    def test_student_upload_disabled_after_deadline_with_reject_policy(self):
        published = self.create(status=AssignmentStatus.PUBLISHED, deadline_days=-1, late_policy=LatePolicy.REJECT)
        self.client.force_login(self.student)
        page = self.page(published, "submit")
        self.assertContains(page, 'id="upload-blocked-reason"')
        self.assertContains(page, "作业已截止，不能提交。")
        self.assertNotContains(page, 'id="upload-form"')

    def test_overview_distinguishes_closed_and_open_late_work(self):
        self.client.force_login(self.student)
        for policy, label in ((LatePolicy.REJECT, "已关闭"), (LatePolicy.MARK_LATE, "已截止")):
            with self.subTest(policy=policy):
                assignment = self.create(status=AssignmentStatus.PUBLISHED, deadline_days=-1, late_policy=policy)
                self.assertContains(self.page(assignment), f"<div><dt>状态</dt><dd>{label}</dd></div>", html=True)

    def test_student_upload_enabled_after_deadline_with_mark_late(self):
        published = self.create(status=AssignmentStatus.PUBLISHED, deadline_days=-1, late_policy=LatePolicy.MARK_LATE)
        self.client.force_login(self.student)
        page = self.page(published, "submit")
        self.assertNotContains(page, 'id="upload-blocked-reason"')
        self.assertIn('type="submit" id="btn-upload">', page.content.decode("utf-8"))

    def test_student_upload_disabled_when_closed(self):
        closed = self.create(status=AssignmentStatus.CLOSED)
        self.client.force_login(self.student)
        page = self.page(closed, "submit")
        self.assertContains(page, "作业已关闭，不再接收提交")
        self.assertNotContains(page, 'id="upload-form"')

    def test_student_upload_disabled_when_resubmit_not_allowed_and_already_submitted(self):
        published = self.create(status=AssignmentStatus.PUBLISHED, allow_resubmit=False)
        submission = Submission.objects.create(assignment=published, student=self.student, latest_version_no=1, status="submitted")
        SubmissionVersion.objects.create(submission=submission, version_no=1, original_name="a.txt", file_path="a.txt",
                                         file_size=1, sha256="a" * 64, submitted_at=timezone.now())
        self.client.force_login(self.student)
        page = self.page(published, "submit")
        self.assertContains(page, "该作业不允许重交")
        self.assertContains(page, "已提交")
        self.assertContains(page, "a.txt")
        self.assertNotContains(page, 'id="upload-form"')
        published.allow_resubmit = True
        published.save(update_fields=["allow_resubmit"])
        page = self.page(published, "submit")
        self.assertContains(page, "a.txt")
        self.assertContains(page, 'id="upload-form"')

    def test_teacher_page_shows_no_upload_form(self):
        published = self.create(status=AssignmentStatus.PUBLISHED)
        self.client.force_login(self.teacher)
        page = self.page(published)
        self.assertNotContains(page, 'id="upload-form"')
