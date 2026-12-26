from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.services import get_display_name
from apps.assignments.models import Assignment
from apps.grading.models import Grade
from config.api import BusinessError, PermissionError

from .models import ReviewAppeal, ReviewDecision
from .review import ACTIVE_TREATMENT_CHOICES, appeal_decision, decide, ensure_review, own_decisions, reply_appeal
from .services import get_similarity_result


class DecisionForm(forms.Form):
    reason = forms.CharField(max_length=2000, required=False, strip=True)
    treatment = forms.ChoiceField(choices=ACTIVE_TREATMENT_CHOICES, required=False)
    deadline = forms.DateTimeField(required=False)


class AppealReplyForm(forms.Form):
    outcome = forms.ChoiceField(choices=ReviewAppeal.Outcome.choices)
    reply = forms.CharField(max_length=2000)
    treatment = forms.ChoiceField(choices=ACTIVE_TREATMENT_CHOICES, required=False)
    deadline = forms.DateTimeField(required=False)


def error_message(exc):
    if isinstance(exc, PermissionError):
        raise PermissionDenied(str(exc)) from exc
    return str(exc)


@login_required(login_url="login")
@never_cache
@require_http_methods(["GET", "POST"])
def review_page(request, result_id):
    result = get_similarity_result(result_id)
    try:
        ensure_review(request.user, result)
    except BusinessError as exc:
        return render(request, "grading/error.html", {"error": error_message(exc)}, status=400)
    error = ""
    if request.method == "POST":
        try:
            action = request.POST.get("action")
            if action == "reply":
                appeal = get_object_or_404(ReviewAppeal, pk=request.POST.get("appeal_id"), decision__result=result)
                form = AppealReplyForm(request.POST)
                if not form.is_valid():
                    raise BusinessError("请检查申诉结论、回复及截止时间")
                reply_appeal(request.user, appeal, request=request, **form.cleaned_data)
            else:
                form = DecisionForm(request.POST)
                if not form.is_valid():
                    raise BusinessError("请检查处理方式、理由及截止时间")
                decide(request.user, result, int(request.POST.get("version_id", "")), action, request=request, **form.cleaned_data)
            return redirect("plagiarism-review", result_id=result.pk)
        except BusinessError as exc:
            error = error_message(exc)
        except (TypeError, ValueError):
            error = "处理对象无效"
    decisions = {d.version_id: d for d in result.decisions.prefetch_related("appeals")}
    version_ids = [result.left.version_id, result.right.version_id]
    confirmed = {}
    for decision in ReviewDecision.objects.filter(
        version_id__in=version_ids, status=ReviewDecision.Status.CONFIRMED,
    ).order_by("-updated_at", "-pk"):
        confirmed.setdefault(decision.version_id, decision)
    zero_versions = set(Grade.objects.filter(version_id__in=version_ids, score=0).values_list("version_id", flat=True))
    participants = []
    for item in (result.left, result.right):
        decision = decisions.get(item.version_id)
        if not decision or decision.status != ReviewDecision.Status.CONFIRMED:
            decision = confirmed.get(item.version_id, decision)
        participants.append({
            "version": item.version, "name": get_display_name(item.version.submission.student),
            "decision": decision,
            "has_zero_grade": item.version_id in zero_versions,
            "is_history": item.scope == item.Scope.HISTORY,
            "semester": item.version.submission.assignment.course.semester,
        })
    return render(request, "plagiarism/review.html", {"result": result, "assignment": result.task.assignment,
                  "participants": participants, "treatments": ACTIVE_TREATMENT_CHOICES,
                  "outcomes": ReviewAppeal.Outcome.choices, "error": error})


@login_required(login_url="login")
@never_cache
@require_http_methods(["GET", "POST"])
def my_reviews_page(request, assignment_id):
    assignment = get_object_or_404(Assignment.objects.select_related("course"), pk=assignment_id)
    try:
        decisions = own_decisions(request.user, assignment)
    except BusinessError as exc:
        return render(request, "grading/error.html", {"error": error_message(exc)}, status=400)
    error = ""
    if request.method == "POST":
        try:
            decision = get_object_or_404(decisions, pk=request.POST.get("decision_id"))
            appeal_decision(request.user, decision, request.POST.get("reason", "").strip(), request)
            return redirect("my-plagiarism-reviews", assignment_id=assignment.pk)
        except BusinessError as exc:
            error = error_message(exc)
        except (TypeError, ValueError):
            error = "复核记录无效"
    return render(request, "plagiarism/my_reviews.html", {"assignment": assignment, "decisions": decisions, "error": error, "now": timezone.now()})
