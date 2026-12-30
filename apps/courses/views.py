"""Server-rendered course pages; data is fetched by jQuery from /api/v1 (AI-04)."""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect
from django.views.generic import TemplateView

from apps.accounts.models import UserRole
from apps.assignments.copying import copy_assignments, copy_options
from apps.accounts.services import get_display_name, get_role
from config.api import BusinessError, NotFoundError, PermissionError

from .models import Course, CourseJoinRequest, CourseMember, CourseStatus, MemberRole, MemberStatus
from .semesters import MAX_SEMESTER_YEAR, MIN_SEMESTER_YEAR, current_semester, semester_options, semester_order
from .services import (
    delete_course, ensure_course_access, get_course_or_404, is_course_teacher, leave_course, list_courses_for,
    preferred_course_offerings, related_courses, request_to_join, review_join_request,
)


class CourseListPageView(LoginRequiredMixin, TemplateView):
    template_name = "courses/course_list.html"
    login_url = "/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        courses = list_courses_for(self.request.user).select_related("teacher", "teacher__profile")
        current = current_semester()
        if get_role(self.request.user) == UserRole.TEACHER:
            courses = preferred_course_offerings(courses, current)
        for course in courses:
            course.teacher_name = get_display_name(course.teacher)
        context["courses"] = courses
        context["can_join_course"] = get_role(self.request.user) == UserRole.STUDENT
        # FR03: only teachers create courses (admins manage accounts, not teaching).
        context["can_create_course"] = get_role(self.request.user) == UserRole.TEACHER
        context["semester_years"] = list(dict.fromkeys(semester[:4] for semester in semester_options()))
        context["min_semester_year"] = MIN_SEMESTER_YEAR
        context["max_semester_year"] = MAX_SEMESTER_YEAR
        context["default_year"] = current[:4]
        context["default_season"] = current[4:]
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
        role = get_role(self.request.user)
        context["can_delete_course"] = role == UserRole.TEACHER and course.teacher_id == self.request.user.pk
        context["can_leave_course"] = role == UserRole.STUDENT and CourseMember.objects.filter(
            course=course, user=self.request.user, member_role=MemberRole.STUDENT, status=MemberStatus.ACTIVE,
        ).exists()
        context["show_course_members"] = context["is_teacher"] and self.request.GET.get("tab") == "members"
        if course.teacher_id == self.request.user.pk:
            context["can_review_join_requests"] = True
            requests = course.join_requests.filter(
                status=CourseJoinRequest.Status.PENDING,
            ).select_related("student__profile").order_by("created_at", "pk")
            context["pending_join_requests"] = Paginator(requests, 20).get_page(
                self.request.GET.get("application_page"),
            )
        if context["can_delete_course"] and course.status == CourseStatus.ACTIVE:
            context["can_copy_assignments"] = True
            context["copy_options"] = copy_options(course)
        if context["is_teacher"]:
            context["course_offerings"] = sorted(
                [course, *related_courses(course)], key=lambda item: semester_order(item.semester) or 0, reverse=True,
            )
        return context


    def post(self, request, course_id):
        if request.POST.get("action") == "copy-assignments":
            values = request.POST.getlist("source")
            if any(not value.isascii() or not value.isdecimal() or len(value) > 18 for value in values):
                return HttpResponseBadRequest("来源作业编号无效")
            try:
                drafts = copy_assignments(request.user, course_id, [int(value) for value in values])
            except PermissionError as exc:
                raise PermissionDenied from exc
            except BusinessError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(request, f"已复制 {len(drafts)} 份草稿，请分别设置截止时间后发布。")
            return redirect("course-detail", course_id=course_id)
        application_id = request.POST.get("application_id", "")
        decision = request.POST.get("decision")
        if not application_id.isascii() or not application_id.isdecimal() or len(application_id) > 18:
            return HttpResponseBadRequest("申请编号无效")
        if decision not in {"approve", "reject"}:
            return HttpResponseBadRequest("审批操作无效")
        try:
            review_join_request(actor=request.user, course_id=course_id, application_id=int(application_id),
                                approve=decision == "approve")
        except PermissionError as exc:
            raise PermissionDenied from exc
        except BusinessError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, "已通过加入申请" if decision == "approve" else "已拒绝加入申请")
        response = redirect("course-detail", course_id=course_id)
        response["Location"] += "?tab=members"
        return response


class CourseMembershipConfirmView(LoginRequiredMixin, TemplateView):
    template_name = "courses/course_action_confirm.html"
    login_url = "/login/"
    action = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        try:
            course = get_course_or_404(self.kwargs["course_id"])
        except NotFoundError as exc:
            raise Http404 from exc
        if self.action == "delete":
            allowed = get_role(user) == UserRole.TEACHER and course.teacher_id == user.pk
        else:
            allowed = get_role(user) == UserRole.STUDENT and CourseMember.objects.filter(
                course=course, user=user, member_role=MemberRole.STUDENT, status=MemberStatus.ACTIVE,
            ).exists()
        if not allowed:
            raise PermissionDenied
        context.update(course=course, deleting=self.action == "delete")
        return context

    def post(self, request, course_id):
        self.get_context_data()
        if request.POST.get("confirmed") != "yes":
            return HttpResponseBadRequest("请先勾选确认")
        try:
            if self.action == "delete":
                delete_course(actor=request.user, course_id=course_id)
            else:
                leave_course(actor=request.user, course_id=course_id)
        except PermissionError as exc:
            raise PermissionDenied from exc
        messages.success(request, "课程已删除。" if self.action == "delete" else "已退出课程。")
        return redirect("course-list")


class CourseJoinPageView(LoginRequiredMixin, TemplateView):
    template_name = "courses/course_join.html"
    login_url = "/login/"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and get_role(request.user) != UserRole.STUDENT:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        current = current_semester()
        active_courses = Course.objects.filter(status=CourseStatus.ACTIVE)
        stored_terms = set(active_courses.order_by().values_list("semester", flat=True).distinct())
        terms = sorted(stored_terms | {current}, key=lambda term: (semester_order(term) or 0, term), reverse=True)
        selected = self.request.GET.get("semester", current)
        if selected not in terms:
            selected = current
        selected_order = semester_order(selected)
        matching_terms = [term for term in terms if term == selected or (
            selected_order is not None and semester_order(term) == selected_order
        )]
        query = self.request.GET.get("q", "").strip()[:120]
        courses = active_courses.filter(semester__in=matching_terms).select_related("teacher__profile").order_by("name", "pk")
        if query:
            courses = courses.filter(Q(code__icontains=query) | Q(name__icontains=query))
        page = Paginator(courses, 20).get_page(self.request.GET.get("page"))
        course_ids = [course.pk for course in page.object_list]
        memberships = dict(CourseMember.objects.filter(user=user, course_id__in=course_ids).values_list("course_id", "status"))
        applications = {
            item.course_id: item
            for item in CourseJoinRequest.objects.filter(student=user, course_id__in=course_ids)
        }
        for course in page.object_list:
            course.teacher_name = get_display_name(course.teacher)
            course.membership = memberships.get(course.pk)
            course.application = applications.get(course.pk)
        context.update(course_page=page, semesters=terms, selected_semester=selected, search_query=query)
        return context

    def post(self, request):
        course_id = request.POST.get("course_id", "")
        if not course_id.isascii() or not course_id.isdecimal() or len(course_id) > 18:
            return HttpResponseBadRequest("课程编号无效")
        try:
            message = request_to_join(actor=request.user, course_id=int(course_id))
        except PermissionError as exc:
            raise PermissionDenied from exc
        except BusinessError as exc:
            messages.error(request, exc.message)
        else:
            messages.success(request, message)
        response = redirect("course-join")
        if request.GET:
            response["Location"] += "?" + request.GET.urlencode()
        return response
