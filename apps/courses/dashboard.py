"""Role-aware overview using existing course, assignment and submission records."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import F
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.services import get_display_name, get_role
from apps.assignments.models import Assignment, AssignmentRecipient, RecipientStatus
from apps.submissions.models import Submission
from apps.grading.models import Grade
from apps.plagiarism.models import ReviewDecision

from .models import CourseMember, MemberRole, MemberStatus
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
    published_ids, resubmit_ids = set(), set()
    if not teacher:
        published_ids = set(Grade.objects.filter(
            version__submission__student=user, status="published", version__version_no=F("version__submission__latest_version_no"),
            version__submission__assignment__in=assignments,
        ).values_list("version__submission__assignment_id", flat=True))
        resubmit_ids = set(ReviewDecision.objects.filter(
            version__submission__student=user, status="confirmed", treatment="resubmit",
            resubmit_deadline__gte=timezone.now(), version__version_no=F("version__submission__latest_version_no"),
            version__submission__assignment__in=assignments,
        ).values_list("version__submission__assignment_id", flat=True))
        pending = assignments.filter(pk__in=resubmit_ids) | pending
    return {"is_teacher": teacher, "overview_courses": courses, "overview_assignments": assignments,
            "overview_submissions": submissions, "pending_assignments": pending,
            "submitted_ids": submitted_ids, "published_ids": published_ids, "resubmit_ids": resubmit_ids,
            "display_name": get_display_name(user)}


def decorate_assignments(items, data):
    for item in items:
        if data["is_teacher"]:
            item.overview_status = item.get_status_display()
            item.overview_tone = "green" if item.status == "published" else "muted"
        elif item.pk in data["resubmit_ids"]:
            item.overview_status, item.overview_tone = "需要重新提交", "amber"
        elif item.pk in data["published_ids"]:
            item.overview_status, item.overview_tone = "成绩已发布", "green"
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
        if data["is_teacher"]:
            context.update(self._teacher_context(data))
        else:
            context.update(self._student_context(data))
        return context

    @staticmethod
    def _student_context(data):
        pending = data["pending_assignments"].select_related("course").order_by("deadline")
        recent_submissions = list(
            data["overview_submissions"]
            .select_related("assignment", "assignment__course")
            .order_by("-latest_submitted_at")[:6]
        )
        return {
            "pending_count": pending.count(),
            "student_pending_assignments": decorate_assignments(list(pending[:8]), data),
            "student_recent_submissions": recent_submissions,
        }

    @staticmethod
    def _teacher_context(data):
        summaries = []
        for course in data["overview_courses"]:
            course_assignments = list(Assignment.objects.filter(
                course=course,
                status__in=["published", "closed"],
            ).order_by("deadline", "id"))
            student_count = CourseMember.objects.filter(
                course=course,
                member_role=MemberRole.STUDENT,
                status=MemberStatus.ACTIVE,
            ).count()

            assignment_summaries = []
            for assignment in course_assignments:
                required_count = AssignmentRecipient.objects.filter(
                    assignment=assignment,
                    status=RecipientStatus.REQUIRED,
                ).count()
                received_count = Submission.objects.filter(
                    assignment=assignment,
                    latest_version_no__isnull=False,
                ).count()
                completion_rate = min(round(received_count * 100 / required_count), 100) if required_count else 0
                assignment_summaries.append({
                    "assignment": assignment,
                    "required_count": required_count,
                    "received_count": received_count,
                    "completion_rate": completion_rate,
                })

            summaries.append({
                "course": course,
                "student_count": student_count,
                "assignment_count": len(assignment_summaries),
                "assignments": assignment_summaries,
            })

        recent_submissions = list(
            data["overview_submissions"]
            .select_related("assignment", "assignment__course", "student", "student__profile")
            .order_by("-latest_submitted_at")[:8]
        )
        for submission in recent_submissions:
            submission.student_name = get_display_name(submission.student)
        return {
            "teacher_course_summaries": summaries,
            "teacher_recent_submissions": recent_submissions,
        }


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
