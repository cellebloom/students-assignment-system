"""Role-aware overview using existing course, assignment and submission records."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db.models import F
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.services import get_display_name, get_role
from apps.assignments.models import Assignment, AssignmentRecipient, RecipientStatus
from apps.submissions.models import Submission
from apps.grading.models import Appeal, Grade
from apps.plagiarism.models import ReviewAppeal, ReviewDecision

from .models import CourseMember, MemberRole, MemberStatus
from .semesters import current_semester, semester_order
from .services import list_courses_for


def overview_data(user, semester=None):
    teacher = get_role(user) in {"teacher", "admin"}
    courses = list_courses_for(user).select_related("teacher", "teacher__profile")
    if semester is not None:
        term = semester_order(semester)
        stored_values = courses.order_by().values_list("semester", flat=True).distinct()
        courses = courses.filter(semester__in=[value for value in stored_values if semester_order(value) == term])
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
            "overview_submissions": submissions, "pending_assignments": pending, "user": user,
            "submitted_ids": submitted_ids, "published_ids": published_ids, "resubmit_ids": resubmit_ids,
            "display_name": get_display_name(user)}


def decorate_assignments(items, data):
    for item in items:
        if data["is_teacher"]:
            item.overview_status = item.get_status_display()
            item.overview_key = item.status
            item.overview_tone = "green" if item.status == "published" else "muted"
        elif item.pk in data["resubmit_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "需要重新提交", "resubmit", "amber"
        elif item.pk in data["published_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "成绩已发布", "graded", "green"
        elif item.pk in data["submitted_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "已提交", "submitted", "green"
        elif item.status == "closed":
            item.overview_status, item.overview_key, item.overview_tone = "已关闭", "closed", "muted"
        elif item.deadline < timezone.now():
            item.overview_status, item.overview_key, item.overview_tone = "已截止 · 未提交", "overdue", "amber"
        else:
            item.overview_status, item.overview_key, item.overview_tone = "待提交", "pending", "blue"
    return items


STATUS_OPTIONS_TEACHER = [
    ("", "全部状态"),
    ("draft", "草稿"),
    ("published", "已发布"),
    ("closed", "已关闭"),
]
STATUS_OPTIONS_STUDENT = [
    ("", "全部状态"),
    ("pending", "待提交"),
    ("submitted", "已提交"),
    ("graded", "成绩已发布"),
    ("resubmit", "需要重新提交"),
    ("overdue", "已截止 · 未提交"),
    ("closed", "已关闭"),
]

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
        grade_count = len(data["published_ids"])
        awaiting_grade_count = len(data["submitted_ids"] - data["published_ids"] - data["resubmit_ids"])
        return {
            "pending_count": pending.count(),
            "student_pending_assignments": decorate_assignments(list(pending[:8]), data),
            "student_recent_submissions": recent_submissions,
            "student_published_grade_count": grade_count,
            "student_awaiting_grade_count": awaiting_grade_count,
        }

    @staticmethod
    def _teacher_context(data):
        pending_appeal_count = Appeal.objects.filter(
            grade__version__submission__assignment__in=data["overview_assignments"], resolved_at__isnull=True,
        ).count()
        pending_review_appeal_count = ReviewAppeal.objects.filter(
            decision__version__submission__assignment__in=data["overview_assignments"], resolved_at__isnull=True,
        ).count()
        pending_grade_count = Grade.objects.filter(
            version__submission__assignment__in=data["overview_assignments"], status=Grade.Status.DRAFT,
        ).count()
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
            "teacher_pending_appeal_count": pending_appeal_count,
            "teacher_pending_review_appeal_count": pending_review_appeal_count,
            "teacher_pending_grade_count": pending_grade_count,
        }


class AssignmentListPageView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "assignments/assignment_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        semester = current_semester()
        data = overview_data(self.request.user, semester=semester)
        context.update(data)
        queryset = data["overview_assignments"].order_by("-created_at", "-id")
        query = self.request.GET.get("q", "").strip()[:200]
        if query:
            queryset = queryset.filter(title__icontains=query)
        items = list(queryset)
        decorate_assignments(items, data)
        options = STATUS_OPTIONS_TEACHER if data["is_teacher"] else STATUS_OPTIONS_STUDENT
        status = self.request.GET.get("status", "").strip()
        if status not in {key for key, _ in options}:
            status = ""
        if status:
            items = [item for item in items if item.overview_key == status]
        page = Paginator(items, 20).get_page(self.request.GET.get("page"))
        context.update({
            "assignment_page": page,
            "current_semester": semester,
            "search_query": query,
            "status_filter": status,
            "status_options": options,
        })
        return context
