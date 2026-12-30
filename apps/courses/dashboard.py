"""Role-aware overview using existing course, assignment and submission records."""
from datetime import timedelta

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.services import get_display_name, get_role
from apps.assignments.models import Assignment, AssignmentRecipient, AssignmentStatus, LatePolicy
from apps.submissions.models import Submission
from apps.submissions.services import assignment_submission_counts, latest_valid_submission_versions
from apps.grading.models import Appeal, Grade
from apps.grading.services import active_makeups, grading_submission_versions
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
        published_ids.update(Grade.objects.filter(
            recipient__student=user, recipient__assignment__in=assignments, status="published",
        ).values_list("recipient__assignment_id", flat=True))
        makeups = active_makeups().filter(
            Q(recipient__student=user) | Q(version__submission__student=user)
        ).annotate(work_id=Coalesce("recipient__assignment_id", "version__submission__assignment_id"))
        active_resubmissions = resubmission_decisions().filter(
            version__submission__student=user, resubmit_deadline__gte=timezone.now(),
            version__version_no=F("version__submission__latest_version_no"),
            version__submission__assignment__in=assignments,
        )
        resubmit_ids = set(active_resubmissions.values_list("version__submission__assignment_id", flat=True))
        resubmit_ids.update(makeups.filter(work_id__in=assignments).values_list("work_id", flat=True))
        makeup_due = makeups.filter(work_id=OuterRef("pk")).values("makeup_until")[:1]
        latest_resubmission_deadline = active_resubmissions.filter(
            version__submission__assignment_id=OuterRef("pk"),
        ).order_by("-resubmit_deadline").values("resubmit_deadline")[:1]
        pending = (assignments.filter(pk__in=resubmit_ids) | pending).annotate(
            action_deadline=Coalesce(Subquery(makeup_due), Subquery(latest_resubmission_deadline), F("deadline")),
        )
    return {"is_teacher": teacher, "overview_courses": courses, "overview_assignments": assignments,
            "overview_submissions": submissions, "pending_assignments": pending, "user": user,
            "submitted_ids": submitted_ids, "published_ids": published_ids, "resubmit_ids": resubmit_ids,
            "display_name": get_display_name(user)}


TEACHER_GRADING_LABELS = {"pending-grades": "待批改", "graded": "已批改"}


TEACHER_STATUS_TONES = {"published": "blue", "pending-grades": "amber", "graded": "muted", "draft": "amber"}


def with_teacher_grading_state(assignments):
    latest_versions = grading_submission_versions().filter(submission__assignment_id=OuterRef("pk"))
    incomplete = latest_versions.filter(
        ~Q(grade__status=Grade.Status.PUBLISHED) | Q(requires_resubmission=True),
    )
    submitted = Submission.objects.filter(
        assignment_id=OuterRef("assignment_id"), student_id=OuterRef("student_id"), latest_version_no__isnull=False,
    )
    missing = AssignmentRecipient.objects.filter(
        assignment_id=OuterRef("pk"), status="required",
    ).filter(~Exists(submitted))
    pending_missing = missing.filter(~Q(missing_grade__status="published") |
                                     Q(missing_grade__makeup_until__gte=timezone.now()))
    completed = ((Exists(latest_versions) | Exists(missing)) & ~Exists(incomplete) &
                 ~Exists(pending_missing) & ~Exists(latest_versions.filter(grade__makeup_until__gte=timezone.now())))
    previous_release = Grade.objects.filter(
        version__submission__assignment_id=OuterRef("pk"),
        version__version_no__lt=F("version__submission__latest_version_no"), status=Grade.Status.PUBLISHED,
    )
    grading_statuses = (AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED)
    return assignments.annotate(grading_state=Case(
        When(completed, status__in=grading_statuses, then=Value("graded")),
        When(
            Q(deadline__lte=timezone.now()) | Exists(previous_release),
            status__in=grading_statuses, then=Value("pending-grades"),
        ),
        default=F("status"),
    ))


def decorate_assignments(items, data):
    now = timezone.now()
    for item in items:
        if data["is_teacher"]:
            item.overview_key = item.grading_state
            item.overview_status = TEACHER_GRADING_LABELS.get(item.overview_key, item.availability_label)
            item.overview_tone = TEACHER_STATUS_TONES.get(item.overview_key, "muted")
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
                item.overview_status, item.overview_key, item.overview_tone = "已关闭", "overdue", "muted"
            else:
                item.overview_status, item.overview_key, item.overview_tone = "已截止", "late", "red"
        else:
            item.overview_status, item.overview_key, item.overview_tone = "待提交", "pending", "green"
    return items


STATUS_OPTIONS_TEACHER = [
    ("", "全部状态"),
    ("draft", "草稿"),
    ("published", "已发布"),
    *TEACHER_GRADING_LABELS.items(),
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
    ("overdue", "已关闭 · 未提交"),
    ("closed", "已关闭"),
]

TEACHING_TASK_LABELS = {
    "pending-grades": "待批改",
    "grade-appeals": "待处理成绩申诉",
    "review-appeals": "待处理查重申诉",
    "followup-submissions": "收到的重交作业",
}


APPEAL_VERSION_PATHS = {
    "grade-appeals": "grade__version",
    "review-appeals": "decision__version",
}


def teaching_task_queries(assignments):
    previous_resubmission = resubmission_decisions().filter(
        version__submission_id=OuterRef("submission_id"), version__version_no__lt=OuterRef("version_no"),
    )
    followups = latest_valid_submission_versions().filter(submission__assignment__in=assignments).annotate(
        after_deadline=Case(
            When(submitted_at__gt=F("submission__assignment__deadline"), then=Value(True)),
            default=Value(False),
        ),
        requested_resubmission=Exists(previous_resubmission),
    ).filter(Q(after_deadline=True) | Q(version_no__gt=1))
    return {
        "pending-grades": with_teacher_grading_state(assignments).filter(grading_state="pending-grades"),
        "followup-submissions": followups,
        "grade-appeals": Appeal.objects.filter(
            Q(grade__version__submission__assignment__in=assignments) |
            Q(grade__recipient__assignment__in=assignments), resolved_at__isnull=True,
        ),
        "review-appeals": ReviewAppeal.objects.filter(
            decision__version__submission__assignment__in=assignments, resolved_at__isnull=True,
        ),
    }


class DashboardView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "courses/dashboard.html"

    def get(self, request, *args, **kwargs):
        if get_role(request.user) == "admin":
            return redirect("admin-dashboard")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        semester = current_semester() if get_role(user) == "student" else None
        data = overview_data(user, semester=semester)
        context.update(data)
        if data["is_teacher"]:
            context.update(self._teacher_context(data))
        else:
            context.update(self._student_context(data, self.request.GET))
        return context

    @staticmethod
    def _student_context(data, params):
        now = timezone.now()
        pending = data["pending_assignments"].filter(action_deadline__gte=now).order_by("action_deadline", "pk")
        upcoming = pending.filter(action_deadline__lte=now + timedelta(days=7))
        pending_page = Paginator(pending, 5).get_page(params.get("pending_page"))
        upcoming_page = Paginator(upcoming, 5).get_page(params.get("upcoming_page"))
        recent_submissions = list(
            data["overview_submissions"]
            .select_related("assignment", "assignment__course")
            .order_by("-latest_submitted_at")[:6]
        )
        grade_count = len(data["published_ids"] - data["resubmit_ids"])
        unsubmitted = pending.exclude(pk__in=data["resubmit_ids"] | data["published_ids"])
        return {
            "pending_count": pending_page.paginator.count,
            "pending_page": pending_page,
            "upcoming_page": upcoming_page,
            "student_pending_assignments": decorate_assignments(list(pending_page), data),
            "student_upcoming_assignments": decorate_assignments(list(upcoming_page), data),
            "student_recent_submissions": recent_submissions,
            "student_published_grade_count": grade_count,
            "student_unsubmitted_count": unsubmitted.count(),
            "student_resubmit_count": len(data["resubmit_ids"]),
        }

    @staticmethod
    def _teacher_context(data):
        task_counts = {kind: items.count() for kind, items in teaching_task_queries(data["overview_assignments"]).items()}
        summaries = []
        for course in preferred_course_offerings(data["overview_courses"], current_semester()):
            open_assignments = with_teacher_grading_state(Assignment.objects.filter(
                course=course, status__in=[AssignmentStatus.PUBLISHED, AssignmentStatus.CLOSED],
            )).exclude(grading_state="graded").order_by("deadline", "id")
            course_assignments = decorate_assignments(list(open_assignments), data)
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
                })

            summaries.append({
                "course": course,
                "student_count": student_count,
                "assignment_count": len(assignment_summaries),
                "assignments": assignment_summaries,
            })

        # Keep the existing course order within each priority group.
        def course_priority(summary):
            if any(row["assignment"].overview_key == "pending-grades" for row in summary["assignments"]):
                return 0
            return 1 if summary["assignments"] else 2

        summaries.sort(key=course_priority)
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
            "teacher_pending_grade_count": task_counts["pending-grades"],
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

        tasks = teaching_task_queries(Assignment.objects.filter(course__in=list_courses_for(user)))[kind]
        if kind == "pending-grades":
            page = Paginator(tasks.select_related("course").order_by("deadline", "pk"), 20).get_page(
                self.request.GET.get("page"),
            )
            context.update(task_title=TEACHING_TASK_LABELS[kind], task_page=page, show_assignment_queue=True)
            return context

        if kind == "followup-submissions":
            page = Paginator(tasks.select_related(
                "submission__assignment__course", "submission__student__profile",
            ).order_by("-submitted_at", "-pk"), 20).get_page(self.request.GET.get("page"))
            context.update(task_title=TEACHING_TASK_LABELS[kind], task_page=page, show_followup_queue=True)
            return context

        version_path = APPEAL_VERSION_PATHS[kind]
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
                version = item.grade.version
                detail_url = item.grade.grading_url
            owner = version.submission if version else item.grade.recipient
            rows.append({
                "assignment": owner.assignment,
                "student_name": get_display_name(owner.student),
                "version_no": version.version_no if version else None,
                "detail_url": detail_url,
                "detail_label": "处理申诉",
            })
        context.update(
            task_title="申诉处理", task_rows=rows, task_page=page,
            appeal_kind=kind, appeal_route="teaching-tasks",
        )
        return context


class StudentAppealListView(LoginRequiredMixin, TemplateView):
    login_url = "/login/"
    template_name = "courses/student_appeals.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        if get_role(user) != "student":
            raise PermissionDenied
        courses = list_courses_for(user)
        rows = []
        for kind, version_path in APPEAL_VERSION_PATHS.items():
            assignment_path = f"{version_path}__submission__assignment"
            is_review = kind == "review-appeals"
            model = ReviewAppeal if is_review else Appeal
            condition = Q(**{
                f"{version_path}__submission__student": user,
                f"{assignment_path}__course__in": courses,
            })
            if not is_review:
                condition |= Q(grade__recipient__student=user, grade__recipient__assignment__course__in=courses)
            appeals = model.objects.filter(condition).select_related(f"{assignment_path}__course")
            for appeal in appeals:
                version = appeal.decision.version if is_review else appeal.grade.version
                rows.append({
                    "appeal": appeal,
                    "version": version,
                    "assignment": version.submission.assignment if version else appeal.grade.recipient.assignment,
                    "is_review": is_review,
                    "record_key": f"{kind}-{appeal.pk}",
                    "type_label": "查重申诉" if is_review else "成绩申诉",
                })
        rows.sort(key=lambda row: (row["appeal"].created_at, row["record_key"]), reverse=True)
        page = Paginator(rows, 20).get_page(self.request.GET.get("page"))
        record = self.request.GET.get("record")
        selected = next((row for row in page if row["record_key"] == record), None)
        context.update(appeal_page=page, appeal_rows=page.object_list, selected_appeal=selected)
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
        if not data["is_teacher"]:
            open_work = data["pending_assignments"].filter(action_deadline__gte=timezone.now())
            context["assignment_pending_count"] = open_work.count()
        if status == "todo":
            queryset = queryset.filter(pk__in=open_work.values("pk"))
        if data["is_teacher"]:
            queryset = with_teacher_grading_state(queryset)
        items = decorate_assignments(list(queryset), data)
        if status and status != "todo":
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
