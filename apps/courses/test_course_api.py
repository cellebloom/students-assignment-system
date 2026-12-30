"""FR03 课程与成员管理：接口、权限、边界与审计的补充测试。

分工说明：``tests.py`` 覆盖「教师建课」主链路；本文件补齐此前未覆盖的分支——
课程列表/详情接口、成员增删、对象级越权、软删除恢复、分页与审计日志。
"""
from __future__ import annotations

import datetime

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import UserProfile, UserRole
from apps.assignments.models import Assignment, AssignmentRecipient, LatePolicy, RecipientStatus
from apps.audit.models import OperationLog

from .models import Course, CourseJoinRequest, CourseMember, CourseStatus, JoinPolicy, MemberRole, MemberStatus
from .semesters import current_semester, semester_options
from .services import add_member

User = get_user_model()


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BaseCourseTestCase(TestCase):
    """共用账号与课程夹具：一名教师、一名学生、一名管理员、一门课程。

    ``MD5PasswordHasher`` 只用于测试：PBKDF2 每次建号约 0.3 秒，五个账号会让
    每个用例多花一秒多，与本文件要验证的权限/边界逻辑无关。
    """

    def setUp(self):
        self.client = APIClient()

        self.teacher = User.objects.create_user("t_owner", password="x")
        UserProfile.objects.create(user=self.teacher, role=UserRole.TEACHER, display_name="任课教师")

        self.other_teacher = User.objects.create_user("t_other", password="x")
        UserProfile.objects.create(user=self.other_teacher, role=UserRole.TEACHER, display_name="其他教师")

        self.student = User.objects.create_user("s_member", password="x")
        UserProfile.objects.create(user=self.student, role=UserRole.STUDENT, display_name="在册学生")

        self.outsider = User.objects.create_user("s_outsider", password="x")
        UserProfile.objects.create(user=self.outsider, role=UserRole.STUDENT, display_name="未选课学生")

        self.admin = User.objects.create_user("a_admin", password="x")
        UserProfile.objects.create(user=self.admin, role=UserRole.ADMIN, display_name="系统管理员")

        self.course = Course.objects.create(
            code="CS-2026-01", name="软件工程实践", semester="2026秋", teacher=self.teacher
        )
        CourseMember.objects.create(course=self.course, user=self.student, member_role=MemberRole.STUDENT)


class CourseListApiTests(BaseCourseTestCase):
    """GET /api/v1/courses/：不同角色看到不同范围（FR03 + 角色矩阵）。"""

    url = "/api/v1/courses/"

    def test_teacher_sees_only_own_courses(self):
        Course.objects.create(code="OTHER-1", name="别人的课", semester="2026秋", teacher=self.other_teacher)
        self.client.force_authenticate(self.teacher)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        codes = [item["code"] for item in response.json()["data"]["items"]]
        self.assertEqual(codes, ["CS-2026-01"])

    def test_student_sees_joined_courses_only(self):
        Course.objects.create(code="NOT-JOINED", name="没选的课", semester="2026秋", teacher=self.other_teacher)
        self.client.force_authenticate(self.student)
        codes = [item["code"] for item in self.client.get(self.url).json()["data"]["items"]]
        self.assertEqual(codes, ["CS-2026-01"])

    def test_outsider_sees_nothing(self):
        self.client.force_authenticate(self.outsider)
        data = self.client.get(self.url).json()["data"]
        self.assertEqual(data["items"], [])
        self.assertEqual(data["total"], 0)

    def test_admin_sees_every_course(self):
        Course.objects.create(code="OTHER-1", name="别人的课", semester="2026秋", teacher=self.other_teacher)
        self.client.force_authenticate(self.admin)
        codes = [item["code"] for item in self.client.get(self.url).json()["data"]["items"]]
        self.assertEqual(sorted(codes), ["CS-2026-01", "OTHER-1"])

    def test_removed_member_loses_visibility(self):
        member = CourseMember.objects.get(course=self.course, user=self.student)
        member.status = MemberStatus.REMOVED
        member.save(update_fields=["status"])
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get(self.url).json()["data"]["items"], [])

    def test_anonymous_is_rejected(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_pagination_envelope_fields(self):
        for index in range(3):
            Course.objects.create(
                code="PAGE-%d" % index, name="分页课", semester="2026秋", teacher=self.teacher
            )
        self.client.force_authenticate(self.teacher)
        data = self.client.get(self.url, {"page": 1, "page_size": 2}).json()["data"]
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["total"], 4)
        self.assertEqual(data["page"], 1)
        self.assertEqual(data["page_size"], 2)

    def test_serialized_course_has_no_sensitive_fields(self):
        self.client.force_authenticate(self.teacher)
        item = self.client.get(self.url).json()["data"]["items"][0]
        self.assertEqual(
            set(item),
            {"id", "code", "name", "semester", "status", "teacher_id", "teacher_name", "created_at"},
        )


class CourseDetailApiTests(BaseCourseTestCase):
    """GET /api/v1/courses/<id>/：对象级越权必须返回 403/404，不能泄露课程内容。"""

    def test_owner_can_read(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.get("/api/v1/courses/%d/" % self.course.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["code"], "CS-2026-01")

    def test_member_can_read(self):
        self.client.force_authenticate(self.student)
        self.assertEqual(self.client.get("/api/v1/courses/%d/" % self.course.pk).status_code, 200)

    def test_other_teacher_is_forbidden(self):
        self.client.force_authenticate(self.other_teacher)
        response = self.client.get("/api/v1/courses/%d/" % self.course.pk)
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "NO_PERMISSION")

    def test_outsider_is_forbidden(self):
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get("/api/v1/courses/%d/" % self.course.pk).status_code, 403)

    def test_missing_course_is_404(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.get("/api/v1/courses/999999/")
        self.assertEqual(response.status_code, 404, response.content)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")


class CourseMemberApiTests(BaseCourseTestCase):
    """成员管理：添加、重复、恢复、移除与越权（FR03 步骤 2—3）。"""

    def members_url(self, course=None):
        return "/api/v1/courses/%d/members/" % (course or self.course).pk

    def test_teacher_adds_student(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"user_id": self.outsider.pk, "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["username"], "s_outsider")
        self.assertTrue(
            CourseMember.objects.filter(
                course=self.course, user=self.outsider, status=MemberStatus.ACTIVE
            ).exists()
        )

    def test_teacher_adds_student_by_username(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"username": "s_outsider", "member_role": "assistant"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()["data"]
        self.assertEqual(data["user_id"], self.outsider.pk)
        self.assertEqual(data["member_role"], "assistant")
        self.assertNotIn("password", data)
        self.assertNotIn("email", data)

    def test_adding_unknown_username_is_404(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"username": "no_such_account", "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 404, response.content)
        self.assertEqual(CourseMember.objects.filter(course=self.course).count(), 1)

    def test_removed_member_is_restored_by_username_without_duplicate(self):
        self.client.force_authenticate(self.teacher)
        self.client.delete(self.members_url() + "%d/" % self.student.pk)
        before = CourseMember.objects.filter(course=self.course, user=self.student).count()
        response = self.client.post(
            self.members_url(), {"username": "s_member", "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(CourseMember.objects.filter(course=self.course, user=self.student).count(), before)
        member = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertEqual(member.status, MemberStatus.ACTIVE)
        self.assertTrue(OperationLog.objects.filter(action="member.restore").exists())

    def test_member_payload_requires_user_id_or_username(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.members_url(), {"member_role": "student"}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("non_field_errors", response.json()["error"]["fields"])

    def test_adding_same_member_twice_conflicts(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"user_id": self.student.pk, "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["error"]["code"], "DUPLICATE_MEMBER")
        self.assertEqual(CourseMember.objects.filter(course=self.course).count(), 1)

    def test_removed_member_can_be_restored(self):
        self.client.force_authenticate(self.teacher)
        self.client.delete(self.members_url() + "%d/" % self.student.pk)
        self.assertEqual(
            CourseMember.objects.get(course=self.course, user=self.student).status, MemberStatus.REMOVED
        )
        response = self.client.post(
            self.members_url(), {"user_id": self.student.pk, "member_role": "assistant"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        member = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertEqual(member.status, MemberStatus.ACTIVE)
        self.assertEqual(member.member_role, MemberRole.ASSISTANT)
        self.assertTrue(OperationLog.objects.filter(action="member.restore").exists())

    def test_removal_is_soft_delete(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.delete(self.members_url() + "%d/" % self.student.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["data"]["status"], "removed")
        member = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertEqual(member.status, MemberStatus.REMOVED)
        self.assertTrue(OperationLog.objects.filter(action="member.remove").exists())

    def test_removing_twice_conflicts(self):
        self.client.force_authenticate(self.teacher)
        self.client.delete(self.members_url() + "%d/" % self.student.pk)
        response = self.client.delete(self.members_url() + "%d/" % self.student.pk)
        self.assertEqual(response.status_code, 409, response.content)

    def test_removing_unknown_member_is_404(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.delete(self.members_url() + "%d/" % self.outsider.pk)
        self.assertEqual(response.status_code, 404, response.content)

    def test_adding_unknown_user_is_404(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"user_id": 999999, "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 404, response.content)

    def test_invalid_member_role_is_400(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            self.members_url(), {"user_id": self.outsider.pk, "member_role": "teacher"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("member_role", response.json()["error"]["fields"])

    def test_teacher_cannot_be_registered_as_member(self):
        """服务层拦截：课程教师本人不需要出现在成员名单（SRS 异常分支）。"""
        with self.assertRaises(Exception) as caught:
            add_member(actor=self.teacher, course=self.course, user=self.teacher, member_role=MemberRole.STUDENT)
        self.assertEqual(getattr(caught.exception, "code", None), "INVALID_ROLE")

    def test_student_cannot_add_members(self):
        self.client.force_authenticate(self.student)
        response = self.client.post(
            self.members_url(), {"user_id": self.outsider.pk, "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)

    def test_other_teacher_cannot_add_members(self):
        self.client.force_authenticate(self.other_teacher)
        response = self.client.post(
            self.members_url(), {"user_id": self.outsider.pk, "member_role": "student"}, format="json"
        )
        self.assertEqual(response.status_code, 403, response.content)

    def test_student_cannot_remove_members(self):
        self.client.force_authenticate(self.student)
        response = self.client.delete(self.members_url() + "%d/" % self.student.pk)
        self.assertEqual(response.status_code, 403, response.content)

    def test_student_cannot_view_course_member_list(self):
        self.client.force_login(self.student)
        response = self.client.get(self.members_url())
        self.assertEqual(response.status_code, 403, response.content)
        course_page = self.client.get(f"/courses/{self.course.pk}/")
        self.assertEqual(course_page.status_code, 200)
        self.assertNotContains(course_page, 'id="tab-members"')
        self.assertNotContains(course_page, 'data-bs-target="#tab-members"')

    def test_outsider_cannot_list_members(self):
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(self.members_url()).status_code, 403)


class CourseCodeBoundaryTests(BaseCourseTestCase):
    """课程代码边界：长度、字符集、大小写与首尾空格（FR03 异常分支）。"""

    url = "/api/v1/courses/"

    def payload(self, **extra):
        return {"code": "CS-2026-09", "name": "边界测试课程", "semester": "2026秋", **extra}

    def test_length_boundaries(self):
        self.client.force_authenticate(self.teacher)
        for code, expected in (("a" * 30, 201), ("a" * 31, 400), ("a", 400), ("ab", 201)):
            with self.subTest(length=len(code), expected=expected):
                response = self.client.post(self.url, self.payload(code=code), format="json")
                self.assertEqual(response.status_code, expected, response.content)

    def test_allowed_characters(self):
        self.client.force_authenticate(self.teacher)
        for index, code in enumerate(("AB-12", "ab_12", "123456", "A_b-9", "___", "9CS")):
            with self.subTest(code=code):
                response = self.client.post(
                    self.url, self.payload(code=code, name="字符集%d" % index), format="json"
                )
                self.assertEqual(response.status_code, 201, response.content)

    def test_rejected_characters(self):
        self.client.force_authenticate(self.teacher)
        for code in ("CS 2026", "课程代码", "CS.2026", "CS/2026", "CS－2026", "CS#1", "  "):
            with self.subTest(code=code):
                response = self.client.post(self.url, self.payload(code=code), format="json")
                self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(Course.objects.filter(code="CS-2026-09").exists())

    def test_surrounding_spaces_are_trimmed(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(code="  CS-2026-09  "), format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Course.objects.get(pk=response.json()["data"]["id"]).code, "CS-2026-09")

    def test_name_length_boundary(self):
        self.client.force_authenticate(self.teacher)
        for name, expected in (("课" * 120, 201), ("课" * 121, 400)):
            with self.subTest(length=len(name), expected=expected):
                response = self.client.post(
                    self.url, self.payload(code="NM-%d" % len(name), name=name), format="json"
                )
                self.assertEqual(response.status_code, expected, response.content)

    def test_missing_fields_are_reported_per_field(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(set(response.json()["error"]["fields"]), {"code", "name", "semester"})

    def test_course_code_case_variants_are_duplicate_in_the_same_semester(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(code="cs-2026-01"), format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Course.objects.filter(code__iexact="cs-2026-01").count(), 1)

    def test_lowercase_code_can_be_reused_in_a_different_semester(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(self.url, self.payload(code="cs-2026-01", semester="2026春"), format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["data"]["code"], "CS-2026-01")


class SemesterRuleTests(BaseCourseTestCase):
    """学期取值规则：下拉选项、默认值与非法值拦截。"""

    url = "/api/v1/courses/"

    def payload(self, **extra):
        return {"code": "SEM-01", "name": "学期规则", "semester": "2026秋", **extra}

    def test_all_options_are_accepted(self):
        self.client.force_authenticate(self.teacher)
        for index, semester in enumerate(semester_options()):
            with self.subTest(semester=semester):
                response = self.client.post(
                    self.url, self.payload(code="SEM-%02d" % index, semester=semester), format="json"
                )
                self.assertEqual(response.status_code, 201, response.content)

    def test_semesters_outside_initial_picker_window_are_accepted(self):
        self.client.force_authenticate(self.teacher)
        for semester in ("1990春", "2090秋"):
            with self.subTest(semester=semester):
                response = self.client.post(self.url, self.payload(semester=semester), format="json")
                self.assertEqual(response.status_code, 201, response.content)
                self.assertEqual(response.json()["data"]["semester"], semester)

    def test_rejected_semesters(self):
        self.client.force_authenticate(self.teacher)
        for semester in ("2026", "2026夏", "2026冬", "26秋", "2026年秋季", "2026 秋", "秋2026", "0000春", "10000秋"):
            with self.subTest(semester=semester):
                response = self.client.post(self.url, self.payload(semester=semester), format="json")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("semester", response.json()["error"]["fields"])
        self.assertFalse(Course.objects.filter(code="SEM-01").exists())

    def test_window_covers_previous_and_next_two_years(self):
        year = timezone.localdate().year
        options = semester_options()
        self.assertEqual(len(options), 8)
        self.assertEqual(options[0], "%d春" % (year - 1))
        self.assertEqual(options[-1], "%d秋" % (year + 2))

    def test_custom_window_is_supported(self):
        options = semester_options(anchor_year=2030, back=0, forward=1)
        self.assertEqual(options, ["2030春", "2030秋", "2031春", "2031秋"])

    def test_current_semester_boundary_months(self):
        cases = {
            datetime.date(2026, 1, 1): "2026春",
            datetime.date(2026, 6, 30): "2026春",
            datetime.date(2026, 7, 1): "2026秋",
            datetime.date(2026, 12, 31): "2026秋",
        }
        for day, expected in cases.items():
            with self.subTest(day=day):
                self.assertEqual(current_semester(day), expected)

    def test_default_semester_is_offered_in_the_list(self):
        self.assertIn(current_semester(), semester_options())


class CourseAuditTests(BaseCourseTestCase):
    """审计：建课与成员变更都要留痕（DBR08）。"""

    def test_member_add_and_remove_are_logged(self):
        self.client.force_authenticate(self.teacher)
        self.client.post(
            "/api/v1/courses/%d/members/" % self.course.pk,
            {"user_id": self.outsider.pk, "member_role": "student"},
            format="json",
        )
        self.client.delete("/api/v1/courses/%d/members/%d/" % (self.course.pk, self.outsider.pk))
        actions = list(OperationLog.objects.values_list("action", flat=True))
        self.assertIn("member.add", actions)
        self.assertIn("member.remove", actions)

    def test_audit_records_actor_and_target(self):
        self.client.force_authenticate(self.teacher)
        response = self.client.post(
            "/api/v1/courses/",
            {"code": "AUDIT-1", "name": "审计课程", "semester": "2026秋"},
            format="json",
        )
        course_id = response.json()["data"]["id"]
        log = OperationLog.objects.get(action="course.create", target_id=str(course_id))
        self.assertEqual(log.user_id, self.teacher.pk)
        self.assertEqual(log.target_type, "course")
        self.assertEqual(log.detail, {"code": "AUDIT-1", "name": "审计课程", "semester": "2026秋"})

    def test_rejected_creation_writes_no_log(self):
        self.client.force_authenticate(self.teacher)
        self.client.post(
            "/api/v1/courses/",
            {"code": "BAD CODE", "name": "非法", "semester": "2026秋"},
            format="json",
        )
        self.assertFalse(OperationLog.objects.filter(action="course.create").exists())


class CoursePageRenderTests(BaseCourseTestCase):
    """页面层：课程列表与详情的渲染、登录要求与角色差异。"""

    def test_pages_require_login(self):
        for url in ("/courses/", "/courses/%d/" % self.course.pk):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), "/login/?next=" + url)

    def test_list_page_shows_course_card(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn("CS-2026-01", body)
        self.assertIn("软件工程实践", body)
        self.assertIn("2026秋", body)

    def test_detail_page_shows_code_and_semester(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/%d/" % self.course.pk).content.decode("utf-8")
        self.assertIn("CS-2026-01", body)
        self.assertIn("2026秋", body)

    def test_detail_page_marks_owner_as_teacher(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/%d/" % self.course.pk).content.decode("utf-8")
        self.assertIn("btn-new-assignment", body)

    def test_detail_page_hides_teacher_controls_from_student(self):
        self.client.force_login(self.student)
        body = self.client.get("/courses/%d/" % self.course.pk).content.decode("utf-8")
        self.assertNotIn("btn-new-assignment", body)

    def test_outsider_detail_page_is_not_found(self):
        self.client.force_login(self.outsider)
        response = self.client.get("/courses/%d/" % self.course.pk)
        self.assertEqual(response.status_code, 404)

    def test_empty_list_page_for_outsider(self):
        self.client.force_login(self.outsider)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn("暂无课程", body)

    def test_course_code_help_mentions_semester_uniqueness(self):
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/").content.decode("utf-8")
        self.assertIn("同一学期内唯一", body)
        self.assertNotIn("全校唯一", body)

    def test_member_form_uses_username_and_removed_rows_offer_restore(self):
        from pathlib import Path
        from django.conf import settings
        self.client.force_login(self.teacher)
        body = self.client.get("/courses/%d/" % self.course.pk).content.decode("utf-8")
        self.assertIn('id="member-username"', body)
        self.assertNotIn('id="member-user-id"', body)
        script = (Path(settings.BASE_DIR) / "static" / "js" / "course_detail.js").read_text(encoding="utf-8")
        self.assertIn("btn-restore-member", script)
        self.assertIn("confirm(", script)



class CourseJoinPageTests(BaseCourseTestCase):
    url = "/courses/join/"

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.course.semester = current_semester()
        self.course.save(update_fields=["semester"])
        self.course_url = f"/courses/{self.course.pk}/"

    def test_search_defaults_to_current_semester_and_accepts_course_code(self):
        Course.objects.create(
            code=self.course.code, name="过去的课程", semester="2020秋", teacher=self.teacher,
        )
        self.client.force_login(self.outsider)
        self.assertContains(self.client.get("/courses/"), self.url)
        response = self.client.get(self.url, {"q": self.course.code.lower()})
        self.assertContains(response, self.course.name)
        self.assertNotContains(response, "过去的课程")
        self.assertContains(self.client.get(self.url, {"q": "过去", "semester": "2020秋"}), "过去的课程")

    def test_direct_join_is_idempotent_and_removed_member_cannot_bypass_removal(self):
        self.course.join_policy = JoinPolicy.DIRECT
        self.course.save(update_fields=["join_policy"])
        self.client.force_login(self.outsider)
        for _ in range(2):
            self.assertContains(self.client.post(self.url, {"course_id": self.course.pk}, follow=True), "已加入课程")
        membership = CourseMember.objects.get(course=self.course, user=self.outsider)
        self.assertEqual(self.client.get(self.course_url).status_code, 200)
        membership.status = MemberStatus.REMOVED
        membership.save(update_fields=["status"])
        self.assertContains(self.client.post(self.url, {"course_id": self.course.pk}, follow=True), "已被移出")
        self.assertEqual(self.client.get(self.course_url).status_code, 404)

    def test_late_join_adds_only_assignments_still_accepting_submissions(self):
        now = timezone.now()
        assignments = {
            name: Assignment.objects.create(
                course=self.course, created_by=self.teacher, title=name, status=status,
                deadline=now + datetime.timedelta(days=days), late_policy=policy,
            )
            for name, status, days, policy in [
                ("open", "published", 2, LatePolicy.REJECT),
                ("late", "published", -2, LatePolicy.MARK_LATE),
                ("past", "published", -2, LatePolicy.REJECT),
                ("closed", "closed", 2, LatePolicy.ALLOW),
                ("draft", "draft", 2, LatePolicy.ALLOW),
            ]
        }
        AssignmentRecipient.objects.create(
            assignment=assignments["late"], student=self.outsider, status=RecipientStatus.EXEMPT,
        )
        self.course.join_policy = JoinPolicy.DIRECT
        self.course.save(update_fields=["join_policy"])
        self.client.force_login(self.outsider)
        self.client.post(self.url, {"course_id": self.course.pk})
        self.assertEqual(
            dict(AssignmentRecipient.objects.filter(student=self.outsider).values_list("assignment__title", "status")),
            {"open": RecipientStatus.REQUIRED, "late": RecipientStatus.EXEMPT},
        )

    def test_join_request_requires_own_teacher_approval(self):
        assignment = Assignment.objects.create(
            course=self.course, created_by=self.teacher, title="先发布的作业", status="published",
            deadline=timezone.now() + datetime.timedelta(days=1),
        )
        self.client.force_login(self.outsider)
        self.assertContains(self.client.post(self.url, {"course_id": self.course.pk}, follow=True), "待教师审批")
        self.assertEqual(self.client.get(self.course_url).status_code, 404)
        self.assertFalse(AssignmentRecipient.objects.filter(assignment=assignment, student=self.outsider).exists())
        application = CourseJoinRequest.objects.get(course=self.course, student=self.outsider)
        approval = {"application_id": application.pk, "decision": "approve"}
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(self.course_url, approval).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.course_url + "?tab=members"), "未选课学生")
        self.assertContains(self.client.post(self.course_url, approval, follow=True), "已通过加入申请")
        self.assertTrue(AssignmentRecipient.objects.filter(assignment=assignment, student=self.outsider).exists())
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.course_url).status_code, 200)

    def test_teacher_can_reject_request(self):
        self.client.force_login(self.outsider)
        self.client.post(self.url, {"course_id": self.course.pk})
        application = CourseJoinRequest.objects.get(course=self.course, student=self.outsider)
        self.client.force_login(self.teacher)
        self.client.post(self.course_url, {"application_id": application.pk, "decision": "reject"})
        self.client.force_login(self.outsider)
        self.assertContains(self.client.get(self.url), "未通过")
        self.assertEqual(self.client.get(self.course_url).status_code, 404)


class CourseLifecyclePageTests(BaseCourseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.course_url = f"/courses/{self.course.pk}/"
        self.assignment = Assignment.objects.create(
            course=self.course, title="作业记录", created_by=self.teacher, status="published",
            deadline=timezone.now() + datetime.timedelta(days=1),
        )
        AssignmentRecipient.objects.create(assignment=self.assignment, student=self.student)

    def test_delete_requires_owner_confirmation_and_preserves_assignment(self):
        url = self.course_url + "delete/"
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(url, {"confirmed": "yes"}).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(url), 'name="confirmed"')
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.course.refresh_from_db()
        self.assertEqual(self.course.status, CourseStatus.ACTIVE)
        self.assertRedirects(self.client.post(url, {"confirmed": "yes"}), "/courses/")
        self.course.refresh_from_db()
        self.assertEqual(self.course.status, CourseStatus.DELETED)
        self.assertEqual(self.client.get(self.course_url).status_code, 404)
        self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())
        self.assertNotContains(self.client.get("/courses/"), self.course.name)
        Course.objects.create(code=self.course.code, name=self.course.name, semester=self.course.semester,
                              teacher=self.teacher)

    def test_leave_requires_confirmation_and_rejoins_open_assignments(self):
        url = self.course_url + "leave/"
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.post(url, {"confirmed": "yes"}).status_code, 403)
        self.client.force_login(self.student)
        self.assertContains(self.client.get(url), 'name="confirmed"')
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.assertEqual(self.client.get(self.course_url).status_code, 200)
        self.assertRedirects(self.client.post(url, {"confirmed": "yes"}), "/courses/")
        self.assertEqual(self.client.get(self.course_url).status_code, 404)
        membership = CourseMember.objects.get(course=self.course, user=self.student)
        self.assertEqual(membership.status, MemberStatus.LEFT)
        self.assertFalse(AssignmentRecipient.objects.filter(assignment=self.assignment, student=self.student).exists())
        self.course.join_policy = JoinPolicy.DIRECT
        self.course.save(update_fields=["join_policy"])
        self.client.post("/courses/join/", {"course_id": self.course.pk})
        self.assertEqual(self.client.get(self.course_url).status_code, 200)
        self.assertTrue(AssignmentRecipient.objects.filter(assignment=self.assignment, student=self.student).exists())
