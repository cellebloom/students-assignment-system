"""Server-rendered assignment page (T15)."""
from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.views.generic import TemplateView

from apps.accounts.models import UserRole
from apps.accounts.services import get_role
from apps.grading.models import Appeal
from apps.grading.services import own_grades
from apps.plagiarism.models import ReviewAppeal
from apps.plagiarism.review import own_decisions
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
        context["assignment"] = assignment
        context["course"] = assignment.course
        context["is_teacher"] = is_course_teacher(self.request.user, assignment.course)
        if context["is_teacher"]:
            context["can_submit"] = False
            context["submit_block_reason"] = None
        else:
            context["submit_block_reason"] = submission_block_reason(self.request.user, assignment)
            context["can_submit"] = context["submit_block_reason"] is None
        context["accept_extensions"] = ",".join("." + ext for ext in assignment.extensions)
        context["my_submission"] = None if context["is_teacher"] else get_my_submission(self.request.user, assignment)
        role = get_role(self.request.user)
        context["can_view_grades"] = role == UserRole.STUDENT and not context["is_teacher"]
        if context["can_view_grades"]:
            context["published_grades"] = own_grades(self.request.user, assignment)
            context["my_reviews"] = own_decisions(self.request.user, assignment)
        if role == UserRole.TEACHER and assignment.course.teacher_id == self.request.user.pk:
            context["can_manage_grades"] = True
            context["pending_review_appeals"] = ReviewAppeal.objects.filter(
                decision__version__submission__assignment=assignment, resolved_at__isnull=True,
            ).select_related("decision__version__submission__student")
            context["pending_appeals"] = Appeal.objects.filter(
                grade__version__submission__assignment=assignment, resolved_at__isnull=True,
            ).select_related("grade__version__submission__student")
        return context
