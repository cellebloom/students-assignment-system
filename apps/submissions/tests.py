"""Teacher review uses the same protected version history and downloads as students."""
import tempfile
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient, RecipientStatus
from apps.courses.models import Course, CourseMember
from apps.courses.semesters import current_semester

from .services import submit_version


class TeacherSubmissionReviewTests(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.teacher = User.objects.create_user("teacher")
        self.other_teacher = User.objects.create_user("other_teacher")
        self.student = User.objects.create_user("student")
        self.other_student = User.objects.create_user("student2")
        UserProfile.objects.create(user=self.student, display_name="测试学生")
        UserProfile.objects.create(user=self.other_teacher, role="teacher")
        self.course = Course.objects.create(code="REVIEW", name="课程", semester="1", teacher=self.teacher)
        for student in (self.student, self.other_student):
            CourseMember.objects.create(course=self.course, user=student)
        self.assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="待查看作业",
            deadline=timezone.now() + timedelta(days=1),
            status="published",
            allowed_extensions=["txt"],
        )
        AssignmentRecipient.objects.create(assignment=self.assignment, student=self.student)
        AssignmentRecipient.objects.create(assignment=self.assignment, student=self.other_student)
        self.first = self.upload(self.student, "初稿.txt", b"first draft")
        self.latest = self.upload(self.student, "最终作业.txt", b"final homework")
        self.url = f"/api/v1/assignments/{self.assignment.pk}/submissions/"

    def upload(self, student, filename, content):
        return submit_version(
            user=student,
            assignment=self.assignment,
            uploaded_file=SimpleUploadedFile(filename, content, content_type="text/plain"),
        )

    def test_upload_fills_missing_recipient_and_counts_match_dashboard(self):
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.course.semester = current_semester()
        self.course.save(update_fields=["semester"])
        AssignmentRecipient.objects.filter(assignment=self.assignment).delete()
        self.upload(self.student, "补交记录.txt", b"work from a late enrollment")
        self.assertEqual(
            AssignmentRecipient.objects.get(assignment=self.assignment, student=self.student).status,
            RecipientStatus.REQUIRED,
        )
        self.client.force_login(self.teacher)
        stats = self.client.get(f"/api/v1/assignments/{self.assignment.pk}/submission-stats/").json()["data"]
        self.assertEqual(stats["recipient_count"], 1)
        self.assertEqual(stats["required_submitted_count"], 1)
        self.assertEqual(stats["submission_rate"], 1.0)
        home = self.client.get("/home/")
        entry = home.context["teacher_course_summaries"][0]["assignments"][0]
        self.assertEqual((entry["required_count"], entry["received_count"]), (1, 1))

    def test_teacher_lists_latest_work_with_student_identity(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["student_id"], self.student.pk)
        self.assertEqual(item["student_username"], "student")
        self.assertEqual(item["student_name"], "测试学生")
        self.assertEqual(item["latest_version"]["version_id"], self.latest.pk)
        self.assertEqual(item["latest_version"]["original_name"], "最终作业.txt")
        self.assertEqual(item["status"], "submitted")
        self.assertNotIn("file_path", item["latest_version"])

    def test_roster_includes_required_unsubmitted_students_after_all_submissions(self):
        exempt = User.objects.create_user("exempt_student")
        CourseMember.objects.create(course=self.course, user=exempt)
        AssignmentRecipient.objects.create(assignment=self.assignment, student=exempt, status=RecipientStatus.EXEMPT)
        self.client.force_login(self.teacher)
        params = {"include_unsubmitted": "true", "page_size": 1}
        first_page = self.client.get(self.url, params).json()["data"]
        self.assertEqual(first_page["total"], 2)
        self.assertEqual(first_page["items"][0]["student_id"], self.student.pk)
        second_page = self.client.get(self.url, {**params, "page": 2}).json()["data"]
        row = second_page["items"][0]
        self.assertEqual(row["student_id"], self.other_student.pk)
        self.assertEqual(row["status"], "not_submitted")
        self.assertIsNone(row["submission_id"])
        self.assertIsNone(row["latest_version"])
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url, params).status_code, 403)

    def test_teacher_can_read_history_and_download_both_versions(self):
        self.client.force_login(self.teacher)
        response = self.client.get(f"/api/v1/submissions/{self.latest.submission_id}/versions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["version_id"] for item in response.json()["data"]["items"]],
                         [self.latest.pk, self.first.pk])
        for version, content in [(self.first, b"first draft"), (self.latest, b"final homework")]:
            with self.subTest(version=version.version_no):
                download = self.client.get(f"/api/v1/versions/{version.pk}/download/")
                self.assertEqual(download.status_code, 200)
                self.assertEqual(b"".join(download.streaming_content), content)
                self.assertIn("attachment;", download["Content-Disposition"])

    def test_students_and_other_teachers_cannot_list_or_read_another_students_work(self):
        for actor in (self.other_student, self.other_teacher):
            self.client.force_login(actor)
            for url in (
                self.url,
                f"/api/v1/submissions/{self.latest.submission_id}/versions/",
                f"/api/v1/versions/{self.latest.pk}/download/",
            ):
                with self.subTest(actor=actor.username, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_anonymous_cannot_list_submissions(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_student_still_has_own_history_and_can_upload(self):
        self.client.force_login(self.student)
        response = self.client.get(f"/api/v1/submissions/{self.latest.submission_id}/versions/")
        self.assertEqual(response.status_code, 200)
        upload = self.client.post(self.url, {"file": SimpleUploadedFile("again.txt", b"new", "text/plain")})
        self.assertEqual(upload.status_code, 201)
        self.assertEqual(upload.json()["data"]["version_no"], 3)

    def test_teacher_list_and_history_pagination(self):
        self.upload(self.other_student, "other.txt", b"another student")
        self.client.force_login(self.teacher)
        page = self.client.get(self.url, {"page_size": 1, "page": 2}).json()["data"]
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["items"][0]["student_id"], self.other_student.pk)
        history = self.client.get(f"/api/v1/submissions/{self.latest.submission_id}/versions/",
                                  {"page_size": 1, "page": 2}).json()["data"]
        self.assertEqual(history["items"][0]["version_id"], self.first.pk)

    def test_other_assignments_work_is_excluded(self):
        other = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="其他作业", deadline=self.assignment.deadline,
            status="published", allowed_extensions=["txt"],
        )
        submit_version(user=self.other_student, assignment=other,
                       uploaded_file=SimpleUploadedFile("other.txt", b"private", "text/plain"))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).json()["data"]["total"], 1)
        empty = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="空作业", deadline=self.assignment.deadline,
        )
        self.assertEqual(self.client.get(f"/api/v1/assignments/{empty.pk}/submissions/").json()["data"]["items"], [])

    def test_removed_member_work_remains_visible_to_teacher(self):
        CourseMember.objects.filter(course=self.course, user=self.student).update(status="removed")
        self.client.force_login(self.teacher)
        data = self.client.get(self.url).json()["data"]
        self.assertEqual(data["items"][0]["student_id"], self.student.pk)

    def test_page_offers_teacher_review_and_student_upload_label(self):
        self.client.force_login(self.teacher)
        response = self.client.get(f"/assignments/{self.assignment.pk}/?tab=submissions")
        self.assertContains(response, "学生提交名单")
        self.assertContains(response, 'id="submission-rows"')
        self.assertNotContains(response, 'id="upload-form"')
        self.client.force_login(self.student)
        response = self.client.get(f"/assignments/{self.assignment.pk}/?tab=submit")
        self.assertContains(response, "上传作业")
        self.assertNotContains(response, "上传新版本")
        self.assertNotContains(response, 'id="submission-rows"')
