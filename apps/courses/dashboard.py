"""Role-aware overview using existing course, assignment and submission records."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.services import get_display_name, get_role
from apps.assignments.models import Assignment
from apps.plagiarism.models import PlagiarismTask
from apps.submissions.models import Submission

from .services import list_courses_for


def overview_data(user):
    teacher = get_role(user) in {"teacher", "admin"}
    courses = list_courses_for(user).select_related("teacher", "teacher__profile")
    assignments = Assignment.objects.filter(course__in=courses).select_related("course")
    if not teacher:
        assignments = assignments.filter(status__in=["published", "closed"])
    submissions = Submission.objects.filter(assignment__in=assignments, latest_version_no__isnull=False)
    if not teacher:
        submissions = submissions.filter(student=user)
    submitted_ids = set(submissions.values_list("assignment_id", flat=True))
    pending = assignments.filter(status="published").exclude(pk__in=submitted_ids)
    if teacher:
        metrics = [("我的课程", courses.count(), "门课程"),
                   ("已发布作业", assignments.filter(status="published").count(), "份进行中"),
                   ("收到的提交", submissions.count(), "份学生作业"),
                   ("已完成查重", PlagiarismTask.objects.filter(assignment__in=assignments, status="completed").count(), "次检测")]
    else:
        metrics = [("我的课程", courses.count(), "门课程"), ("待提交作业", pending.count(), "份待完成"),
                   ("已提交作业", submissions.count(), "份已提交"),
                   ("即将截止", pending.filter(deadline__gte=timezone.now(), deadline__lte=timezone.now() + timezone.timedelta(days=7)).count(), "份 · 未来 7 天")]
    return {"is_teacher": teacher, "overview_courses": courses, "overview_assignments": assignments,
            "submitted_ids": submitted_ids, "metrics": metrics, "display_name": get_display_name(user)}


def decorate_assignments(items, data):
    for item in items:
        if data["is_teacher"]:
            item.overview_status = item.get_status_display()
            item.overview_tone = "green" if item.status == "published" else "muted"
        elif item.pk in data["submitted_ids"]:
            item.overview_status, item.overview_tone = "已提交", "green"
        elif item.status == "closed":
            item.overview_status, item.overview_tone = "已关闭", "muted"
        elif item.deadline < timezone.now():
            item.overview_status, item.overview_tone = "已截止 · 未提交", "amber"
        else:
            item.overview_status, item.overview_tone = "待提交", "blue"
    return items


class DashboardView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "courses/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        data = overview_data(self.request.user)
        context.update(data)
        courses = list(data["overview_courses"][:3])
        for course in courses:
            course.teacher_name = get_display_name(course.teacher)
        context["recent_courses"] = courses
        context["recent_assignments"] = decorate_assignments(list(data["overview_assignments"].order_by("-created_at")[:6]), data)
        context["updates"] = data["overview_assignments"].filter(status="published").order_by("-updated_at")[:4]
        return context


class AssignmentListPageView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "assignments/assignment_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        data = overview_data(self.request.user)
        context.update(data)
        queryset = data["overview_assignments"].order_by("-created_at")
        query = self.request.GET.get("q", "").strip()[:200]
        if query:
            queryset = queryset.filter(title__icontains=query)
        page = Paginator(queryset, 20).get_page(self.request.GET.get("page"))
        decorate_assignments(page.object_list, data)
        context.update({"assignment_page": page, "search_query": query})
        return context
