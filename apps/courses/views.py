"""Server-rendered course pages; data is fetched by jQuery from /api/v1 (AI-04)."""
from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from apps.accounts.models import UserRole
from apps.accounts.services import get_display_name, get_role
from config.api import NotFoundError, PermissionError

from .semesters import current_semester, semester_options, semester_order
from .services import ensure_course_access, get_course_or_404, is_course_teacher, list_courses_for, related_courses


class CourseListPageView(LoginRequiredMixin, TemplateView):
    template_name = "courses/course_list.html"
    login_url = "/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        courses = list_courses_for(self.request.user).select_related("teacher", "teacher__profile")
        for course in courses:
            course.teacher_name = get_display_name(course.teacher)
        if get_role(self.request.user) == UserRole.TEACHER:
            offerings = {}
            current = current_semester()
            ordered = sorted(
                courses, key=lambda item: (item.semester == current, semester_order(item.semester) or 0), reverse=True,
            )
            for course in ordered:
                offerings.setdefault(course.code, course)
            courses = list(offerings.values())
        context["courses"] = courses
        # FR03: only teachers create courses (admins manage accounts, not teaching).
        context["can_create_course"] = get_role(self.request.user) == UserRole.TEACHER
        context["semester_options"] = semester_options()
        context["default_semester"] = current_semester()
        return context


class CourseDetailPageView(LoginRequiredMixin, TemplateView):
    template_name = "courses/course_detail.html"
    login_url = "/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            course = get_course_or_404(self.kwargs["course_id"])
        except NotFoundError as exc:
            # 页面层不返回 JSON 信封，统一转成 404（与 assignments 页面一致）。
            raise Http404(str(exc)) from exc
        # 页面本身也做对象级校验：未选课的用户不能靠猜 ID 看到课程名与代码。
        try:
            ensure_course_access(self.request.user, course)
        except PermissionError as exc:
            raise Http404(str(exc)) from exc
        context["course"] = course
        context["is_teacher"] = is_course_teacher(self.request.user, course)
        if context["is_teacher"]:
            context["course_offerings"] = sorted(
                [course, *related_courses(course)], key=lambda item: semester_order(item.semester) or 0, reverse=True,
            )
        return context
