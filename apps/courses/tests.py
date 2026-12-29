"""Course creation coverage (FR03 step 1: 教师创建课程，创建者自动成为课程教师)."""
import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile, UserRole
from apps.audit.models import OperationLog

from .models import Course
from .semesters import current_semester, semester_options

User = get_user_model()


class CourseCreateTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.url = "/api/v1/courses/"

        self.teacher = User.objects.create_user("course_teacher")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER, display_name="建课教师")
        self.student = User.objects.create_user("course_student")
        UserProfile.objects.create(user=self.student, role=UserRole.STUDENT)
        self.admin = User.objects.create_user("course_admin")
        UserProfile.objects.create(user=self.admin, role=UserRole.ADMIN)

    def payload(self, **extra):
        return {"code": "CS-2026-02", "name": "数据库原理", "semester": "2026秋", **extra}

    def test_teacher_creates_course_and_owns_it(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        course = Course.objects.get(pk=data["id"])
        self.assertEqual(course.teacher_id, self.teacher.pk)
        self.assertEqual(course.code, "CS-2026-02")
        self.assertEqual(data["teacher_id"], self.teacher.pk)
        self.assertEqual(data["teacher_name"], "建课教师")
        self.assertEqual(course.status, "active")

    def test_creation_is_audited(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(), format="json")
        course_id = response.json()["data"]["id"]
        log = OperationLog.objects.get(action="course.create", target_id=str(course_id))
        self.assertEqual(log.user_id, self.teacher.pk)
        self.assertEqual(log.detail, {"code": "CS-2026-02"})

    def test_student_cannot_create_course(self):
        self.client.force_authenticate(self.student)
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "NO_PERMISSION")
        self.assertFalse(Course.objects.filter(code="CS-2026-02").exists())

    def test_admin_cannot_create_course(self):
        """Admins manage accounts, not teaching (SRS role matrix)."""
        self.client.force_authenticate(self.admin)
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "NO_PERMISSION")
        self.assertFalse(Course.objects.exists())

    def test_anonymous_cannot_create_course(self):
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 401, response.content)

    def test_duplicate_code_in_same_semester_is_rejected(self):
        Course.objects.create(code="CS-2026-02", name="已有课程", semester="2026秋", teacher=self.teacher)
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(name="另一门课"), format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("code", response.json()["error"]["fields"])
        self.assertEqual(Course.objects.filter(code="CS-2026-02").count(), 1)

    def test_same_code_in_another_semester_is_allowed(self):
        """同一门课在不同年份/学期重新开设（新学年）必须可以创建。"""
        Course.objects.create(code="CS-2026-02", name="数据库原理", semester="2025秋", teacher=self.teacher)
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Course.objects.filter(code="CS-2026-02").count(), 2)
        self.assertEqual(
            set(Course.objects.filter(code="CS-2026-02").values_list("semester", flat=True)),
            {"2025秋", "2026秋"},
        )

    def test_invalid_code_format_is_rejected(self):
        self.client.force_authenticate(self.teacher)
        for bad in ("A", "课程代码", "CS 2026", "x" * 31):
            with self.subTest(code=bad):
                response = self.client.post(self.url, self.payload(code=bad), format="json")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["error"]["code"], "VALIDATION_ERROR")
        self.assertFalse(Course.objects.exists())

    def test_blank_name_and_semester_are_rejected(self):
        self.client.force_authenticate(self.teacher)
        for field in ("name", "semester"):
            with self.subTest(field=field):
                response = self.client.post(self.url, self.payload(**{field: ""}), format="json")
                self.assertEqual(response.status_code, 400, response.content)

    def test_semester_must_come_from_the_option_list(self):
        self.client.force_authenticate(self.teacher)
        for bad in ("2026", "2026夏", "26秋", "2026年秋季"):
            with self.subTest(semester=bad):
                response = self.client.post(self.url, self.payload(semester=bad), format="json")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("semester", response.json()["error"]["fields"])
        self.assertFalse(Course.objects.exists())

    def test_semester_options_are_year_plus_season(self):
        options = semester_options()
        self.assertEqual(options[:2], ["%d春" % (timezone.localdate().year - 1), "%d秋" % (timezone.localdate().year - 1)])
        for option in options:
            self.assertRegex(option, r"^\d{4}[春秋]$")
        self.assertIn("2026秋", options)
        self.assertIn("2027春", options)
        self.assertIn("2027秋", options)

    def test_current_semester_picks_season_by_month(self):
        self.assertEqual(current_semester(datetime.date(2026, 6, 30)), "2026春")
        self.assertEqual(current_semester(datetime.date(2026, 7, 1)), "2026秋")
        self.assertEqual(current_semester(datetime.date(2026, 11, 18)), "2026秋")


class CourseListPageTests(TestCase):
    """The create entry point is teacher-only in the rendered page (FR03)."""

    def setUp(self):
        self.teacher = User.objects.create_user("page_teacher")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER)
        self.student = User.objects.create_user("page_student")
        UserProfile.objects.create(user=self.student, role=UserRole.STUDENT)
        self.admin = User.objects.create_user("page_admin")
        UserProfile.objects.create(user=self.admin, role=UserRole.ADMIN)

    def test_teacher_sees_create_entry(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn('id="btn-new-course"', body)
        self.assertIn('id="course-modal"', body)
        self.assertIn("新建课程", body)
        self.assertIn("js/course_list.js", body)

    def test_semester_wheels_offer_years_and_seasons_and_default_to_current(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn('id="semester-year" role="listbox"', body)
        self.assertIn('id="semester-season" role="listbox"', body)
        for semester in semester_options():
            self.assertIn(f'data-value="{semester[:4]}"', body)
        for season in ("春", "秋"):
            self.assertIn(f'data-value="{season}"', body)
        for current_value in (current_semester()[:4], current_semester()[4:]):
            self.assertIn(f'data-value="{current_value}" aria-selected="true"', body)

    def test_student_has_no_semester_select(self):
        self.client.force_login(self.student)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertNotIn('id="new-course-semester"', body)

    def test_student_has_no_create_entry(self):
        self.client.force_login(self.student)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertNotIn('id="btn-new-course"', body)
        self.assertNotIn('id="course-modal"', body)
        self.assertNotIn("js/course_list.js", body)

    def test_admin_has_no_create_entry(self):
        self.client.force_login(self.admin)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertNotIn('id="btn-new-course"', body)
        self.assertNotIn('id="course-modal"', body)

    def test_empty_course_list_shows_create_button(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn("暂无课程", body)
        self.assertIn('id="btn-new-course"', body)
        self.assertNotIn("后台创建课程", body)
