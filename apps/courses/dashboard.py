"""Role-aware overview using existing course, assignment and submission records."""
from datetime import timedelta

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.services import get_display_name, get_role
from apps.assignments.models import Assignment, LatePolicy
from apps.submissions.models import Submission
from apps.submissions.services import assignment_submission_counts
from apps.grading.models import Appeal, Grade
from apps.plagiarism.models import ReviewAppeal
from apps.plagiarism.review import resubmission_decisions

from .models import CourseMember, MemberRole, MemberStatus
from .semesters import current_semester, semester_order
from .services import list_courses_for, preferred_course_offerings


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
        active_resubmissions = resubmission_decisions().filter(
            version__submission__student=user, resubmit_deadline__gte=timezone.now(),
            version__version_no=F("version__submission__latest_version_no"),
            version__submission__assignment__in=assignments,
        )
        resubmit_ids = set(active_resubmissions.values_list("version__submission__assignment_id", flat=True))
        latest_resubmission_deadline = active_resubmissions.filter(
            version__submission__assignment_id=OuterRef("pk"),
        ).order_by("-resubmit_deadline").values("resubmit_deadline")[:1]
        pending = (assignments.filter(pk__in=resubmit_ids) | pending).annotate(
            action_deadline=Coalesce(Subquery(latest_resubmission_deadline), F("deadline")),
        )
    return {"is_teacher": teacher, "overview_courses": courses, "overview_assignments": assignments,
            "overview_submissions": submissions, "pending_assignments": pending, "user": user,
            "submitted_ids": submitted_ids, "published_ids": published_ids, "resubmit_ids": resubmit_ids,
            "display_name": get_display_name(user)}


def decorate_assignments(items, data):
    now = timezone.now()
    for item in items:
        if data["is_teacher"]:
            item.overview_status = item.get_status_display()
            item.overview_key = item.status
            item.overview_tone = "muted"
        elif item.pk in data["resubmit_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "需要重新提交", "resubmit", "red"
        elif item.pk in data["published_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "成绩已发布", "graded", "muted"
        elif item.pk in data["submitted_ids"]:
            item.overview_status, item.overview_key, item.overview_tone = "已提交", "submitted", "muted"
        elif item.status == "closed":
            item.overview_status, item.overview_key, item.overview_tone = "已关闭", "closed", "muted"
        elif item.deadline < now:
            if item.late_policy == LatePolicy.REJECT:
                item.overview_status, item.overview_key, item.overview_tone = "已截止 · 未提交", "overdue", "muted"
            else:
                item.overview_status, item.overview_key, item.overview_tone = "已截止", "late", "red"
        else:
            item.overview_status, item.overview_key, item.overview_tone = "待提交", "pending", "green"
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
    ("todo", "待完成作业"),
    ("submitted", "已提交"),
    ("graded", "成绩已发布"),
    ("resubmit", "需要重新提交"),
    ("late", "截止后可提交"),
    ("overdue", "已截止 · 未提交"),
    ("closed", "已关闭"),
]

TEACHING_TASK_LABELS = {
    "draft-grades": "成绩草稿",
    "grade-appeals": "待处理成绩申诉",
    "review-appeals": "待处理查重申诉",
}


def teaching_task_queries(assignments):
    return {
        "draft-grades": Grade.objects.filter(
            version__submission__assignment__in=assignments, status=Grade.Status.DRAFT,
        ),
        "grade-appeals": Appeal.objects.filter(
            grade__version__submission__assignment__in=assignments, resolved_at__isnull=True,
        ),
        "review-appeals": ReviewAppeal.objects.filter(
            decision__version__submission__assignment__in=assignments, resolved_at__isnull=True,
        ),
    }


class DashboardView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "courses/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        semester = current_semester() if get_role(user) == "student" else None
        data = overview_data(user, semester=semester)
        context.update(data)
        if data["is_teacher"]:
            context.update(self._teacher_context(data))
        else:
            context.update(self._student_context(data))
        return context

    @staticmethod
    def _student_context(data):
        now = timezone.now()
        pending = data["pending_assignments"].filter(action_deadline__gte=now).order_by("action_deadline", "pk")
        upcoming = pending.filter(action_deadline__lte=now + timedelta(days=7))
        recent_submissions = list(
            data["overview_submissions"]
            .select_related("assignment", "assignment__course")
            .order_by("-latest_submitted_at")[:6]
        )
        grade_count = len(data["published_ids"] - data["resubmit_ids"])
        awaiting_grade_count = len(data["submitted_ids"] - data["published_ids"] - data["resubmit_ids"])
        return {
            "pending_count": pending.count(),
            "student_pending_assignments": decorate_assignments(list(pending[:8]), data),
            "student_upcoming_assignments": decorate_assignments(list(upcoming), data),
            "student_recent_submissions": recent_submissions,
            "student_published_grade_count": grade_count,
            "student_awaiting_grade_count": awaiting_grade_count,
        }

    @staticmethod
    def _teacher_context(data):
        task_counts = {kind: items.count() for kind, items in teaching_task_queries(data["overview_assignments"]).items()}
        summaries = []
        for course in preferred_course_offerings(data["overview_courses"], current_semester()):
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
                counts = assignment_submission_counts(assignment)
                assignment_summaries.append({
                    "assignment": assignment,
                    "required_count": counts["recipient_count"],
                    "received_count": counts["required_submitted_count"],
                    "completion_rate": round(counts["submission_rate"] * 100),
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
            "teacher_pending_appeal_count": task_counts["grade-appeals"],
            "teacher_pending_review_appeal_count": task_counts["review-appeals"],
            "teacher_pending_grade_count": task_counts["draft-grades"],
            "teacher_task_cards": [
                {"kind": kind, "label": label, "count": task_counts[kind]}
                for kind, label in TEACHING_TASK_LABELS.items()
            ],
        }


class TeachingTaskListView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "courses/teaching_tasks.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        if get_role(user) != "teacher":
            raise PermissionDenied
        kind = self.kwargs["kind"]
        if kind not in TEACHING_TASK_LABELS:
            raise Http404

        tasks = teaching_task_queries(Assignment.objects.filter(course__teacher=user))[kind]
        version_path = {
            "draft-grades": "version",
            "grade-appeals": "grade__version",
            "review-appeals": "decision__version",
        }[kind]
        tasks = tasks.select_related(
            f"{version_path}__submission__assignment__course", f"{version_path}__submission__student__profile",
        ).order_by("-pk")
        page = Paginator(tasks, 20).get_page(self.request.GET.get("page"))
        rows = []
        for item in page:
            if kind == "review-appeals":
                version = item.decision.version
                detail_url = reverse("plagiarism-review", args=[item.decision.result_id])
            else:
                version = item.version if kind == "draft-grades" else item.grade.version
                detail_url = reverse("grade-page", args=[version.pk])
            rows.append({
                "assignment": version.submission.assignment,
                "student_name": get_display_name(version.submission.student),
                "version_no": version.version_no,
                "detail_url": detail_url,
                "detail_label": "查看评分" if kind == "draft-grades" else "处理申诉",
            })
        context.update(task_title=TEACHING_TASK_LABELS[kind], task_rows=rows, task_page=page)
        return context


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
        options = STATUS_OPTIONS_TEACHER if data["is_teacher"] else STATUS_OPTIONS_STUDENT
        status = self.request.GET.get("status", "").strip()
        if status not in {key for key, _ in options}:
            status = ""
        if status == "todo":
            open_work = data["pending_assignments"].filter(action_deadline__gte=timezone.now())
            queryset = queryset.filter(pk__in=open_work.values("pk"))
        items = decorate_assignments(list(queryset), data)
        if status and status != "todo":
            items = [item for item in items if item.overview_key == status]
        page = Paginator(items, 20).get_page(self.request.GET.get("page"))
        if not data["is_teacher"]:
            context["assignment_pending_count"] = data["pending_assignments"].filter(
                Q(deadline__gte=timezone.now()) | ~Q(late_policy=LatePolicy.REJECT) | Q(pk__in=data["resubmit_ids"]),
            ).count()
        context.update({
            "assignment_page": page,
            "current_semester": semester,
            "search_query": query,
            "status_filter": status,
            "status_options": options,
        })
        return context
