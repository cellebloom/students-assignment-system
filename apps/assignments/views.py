"""Server-rendered assignment page (T15)."""
from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.views.generic import TemplateView

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.audit.models import OperationLog
from apps.grading.models import Appeal
from apps.grading.services import own_grades
from apps.plagiarism.models import ReviewAppeal
from apps.plagiarism.review import own_decisions, resubmit_deadline
from apps.courses.services import is_course_teacher
from apps.submissions.services import get_my_submission, submission_block_reason
from config.api import NotFoundError, PermissionError

from .services import ensure_assignment_access, get_assignment_or_404


class AssignmentDetailPageView(LoginRequiredMixin, TemplateView):
    template_name = "assignments/assignment_detail.html"
    login_url = "/login/"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            assignment = get_assignment_or_404(self.kwargs["assignment_id"])
            ensure_assignment_access(self.request.user, assignment)
        except NotFoundError as exc:
            raise Http404(str(exc)) from exc
        except PermissionError as exc:
            raise PermissionDenied(str(exc)) from exc
        is_teacher = is_course_teacher(self.request.user, assignment.course)
        tabs = ("view", "submissions", "statistics", "appeals") if is_teacher else ("view", "submit", "results", "history")
        active_tab = self.request.GET.get("tab", "view")
        if active_tab not in tabs:
            active_tab = "view"
        role = get_role(self.request.user)
        can_view_grades = role == UserRole.STUDENT and not is_teacher
        can_manage_grades = role == UserRole.TEACHER and assignment.course.teacher_id == self.request.user.pk
        context.update(
            assignment=assignment, course=assignment.course, is_teacher=is_teacher, active_tab=active_tab,
            can_view_grades=can_view_grades, can_manage_grades=can_manage_grades,
        )
        if active_tab == "view":
            events = OperationLog.objects.filter(target_type="assignment", target_id=str(assignment.pk))
            context["opened_at"] = events.filter(action="assignment.publish").values_list("created_at", flat=True).first()
            context["assignment_availability"] = assignment.availability_label
            if can_view_grades:
                if assignment.availability_status == "closed" and resubmit_deadline(self.request.user, assignment):
                    context["assignment_availability"] = "已截止"
                context["published_grade"] = own_grades(self.request.user, assignment).first()
        elif active_tab == "submit":
            user = self.request.user
            submission = get_my_submission(user, assignment)
            context["latest_submission_version"] = submission.latest_version if submission else None
            context["resubmit_due_at"] = resubmit_deadline(user, assignment)
            context["submit_block_reason"] = submission_block_reason(user, assignment)
            context["can_submit"] = context["submit_block_reason"] is None
            context["accept_extensions"] = ",".join("." + ext for ext in assignment.extensions)
        elif active_tab == "results" and can_view_grades:
            context["published_grades"] = own_grades(self.request.user, assignment)
            context["my_reviews"] = own_decisions(self.request.user, assignment)
        elif active_tab == "submissions" and can_manage_grades:
            from django.utils import timezone
            context["can_close_zero"] = assignment.status in ("closed", "published") and assignment.deadline <= timezone.now()
        elif active_tab == "appeals" and can_manage_grades:
            from django.db.models import Q
            context["pending_review_appeals"] = ReviewAppeal.objects.filter(
                decision__version__submission__assignment=assignment, resolved_at__isnull=True,
            ).select_related("decision__version__submission__student__profile")
            context["pending_appeals"] = Appeal.objects.filter(
                Q(grade__version__submission__assignment=assignment) | Q(grade__recipient__assignment=assignment), resolved_at__isnull=True,
            ).select_related("grade__version__submission__student__profile")
        return context
