from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache

from apps.accounts.services import get_display_name
from apps.assignments.models import Assignment
from apps.courses.services import ensure_course_teacher
from apps.submissions.models import SubmissionVersion
from config.api import BusinessError, PermissionError

from .engine import EXTRACTABLE_EXTENSIONS, matching_fragments
from .models import PlagiarismTask
from .services import comparison_texts, get_similarity_result


@login_required(login_url="login")
@never_cache
def plagiarism_page(request, assignment_id):
    assignment = get_object_or_404(Assignment.objects.select_related("course"), pk=assignment_id)
    try:
        ensure_course_teacher(request.user, assignment.course)
    except PermissionError as exc:
        raise PermissionDenied from exc

    tasks = PlagiarismTask.objects.filter(assignment=assignment).order_by("-id")
    history = list(tasks[:20])
    task_id = request.GET.get("task")
    if task_id:
        if not task_id.isascii() or not task_id.isdigit() or len(task_id) > 18:
            raise Http404("查重任务不存在")
        selected = get_object_or_404(tasks, pk=int(task_id))
        if selected not in history:
            history.append(selected)
    else:
        selected = history[0] if history else None

    submitted_count = SubmissionVersion.objects.filter(
        submission__assignment=assignment, is_valid=True,
        version_no=F("submission__latest_version_no"),
    ).count()
    latest_versions = SubmissionVersion.objects.filter(
        submission__assignment=assignment, is_valid=True,
        version_no=F("submission__latest_version_no"),
    ).select_related("submission__student__profile")
    comparable_count = sum(
        1 for v in latest_versions
        if Path(v.original_name).suffix.lower().lstrip(".") in EXTRACTABLE_EXTENSIONS
    )
    return render(request, "plagiarism/index.html", {
        "assignment": assignment,
        "history": history,
        "selected": selected,
        "submitted_count": submitted_count,
        "comparable_count": comparable_count,
    })


def _highlighted_segments(text, ranges):
    position = 0
    for start, end in sorted(ranges):
        yield text[position:start], False
        yield text[start:end], True
        position = end
    yield text[position:], False


@login_required(login_url="login")
@never_cache
def comparison_page(request, result_id):
    result = get_similarity_result(result_id)
    try:
        left_text, right_text = comparison_texts(request.user, result)
    except PermissionError as exc:
        raise PermissionDenied from exc
    except BusinessError as exc:
        return render(request, "plagiarism/comparison.html", {
            "assignment": result.task.assignment,
            "task_id": result.task_id,
            "message": str(exc),
        }, status=400)

    matches = matching_fragments(left_text, right_text)
    documents = []
    for side, item, text in (("left", result.left, left_text), ("right", result.right, right_text)):
        ranges = [(match[f"{side}_start"], match[f"{side}_end"]) for match in matches]
        submission = item.version.submission
        documents.append({
            "name": get_display_name(submission.student),
            "username": submission.student.get_username(),
            "semester": submission.assignment.course.semester,
            "assignment": submission.assignment.title,
            "filename": item.version.original_name,
            "version": item.version.version_no,
            "segments": list(_highlighted_segments(text, ranges)),
        })

    return render(request, "plagiarism/comparison.html", {
        "assignment": result.task.assignment,
        "task_id": result.task_id,
        "result_id": result.pk,
        "score_percent": result.score * 100,
        "documents": documents,
        "has_matches": bool(matches),
    })


@login_required(login_url="login")
@never_cache
def web_compare_page(request, assignment_id):
    """Web comparison page: pick a submission, search its sentences online."""
    assignment = get_object_or_404(Assignment.objects.select_related("course"), pk=assignment_id)
    try:
        ensure_course_teacher(request.user, assignment.course)
    except PermissionError as exc:
        raise PermissionDenied from exc

    from .models import WebCompareTask

    versions = list(
        SubmissionVersion.objects.filter(
            submission__assignment=assignment, is_valid=True,
            version_no=F("submission__latest_version_no"),
        )
        .select_related("submission__student__profile")
        .order_by("submission__student__username", "id")
    )
    supported_versions = [
        v for v in versions
        if Path(v.original_name).suffix.lower().lstrip(".") in EXTRACTABLE_EXTENSIONS
    ]
    excluded_versions = [v for v in versions if v not in supported_versions]
    history = list(WebCompareTask.objects.filter(assignment=assignment).order_by("-id")[:20])
    task_id = request.GET.get("task")
    selected = None
    if task_id:
        if not task_id.isascii() or not task_id.isdigit() or len(task_id) > 18:
            raise Http404("网上比对任务不存在")
        selected = get_object_or_404(WebCompareTask.objects.filter(assignment=assignment), pk=int(task_id))

    students = []
    for version in supported_versions:
        profile = getattr(version.submission.student, "profile", None)
        name = (profile.display_name if profile and profile.display_name else version.submission.student.username)
        students.append({
            "version_id": version.pk,
            "name": name,
            "username": version.submission.student.username,
            "filename": version.original_name,
        })
    excluded_students = []
    for version in excluded_versions:
        profile = getattr(version.submission.student, "profile", None)
        name = (profile.display_name if profile and profile.display_name else version.submission.student.username)
        excluded_students.append({
            "version_id": version.pk,
            "name": name,
            "username": version.submission.student.username,
            "filename": version.original_name,
        })
    return render(request, "plagiarism/web_compare.html", {
        "assignment": assignment,
        "students": students,
        "excluded_students": excluded_students,
        "history": history,
        "selected": selected,
    })


@login_required(login_url="login")
@never_cache
def code_compare_page(request, assignment_id):
    """Teacher page for local code similarity comparison."""
    assignment = get_object_or_404(Assignment.objects.select_related("course"), pk=assignment_id)
    try:
        ensure_course_teacher(request.user, assignment.course)
    except PermissionError as exc:
        raise PermissionDenied from exc

    from .models import CodeCompareTask

    history = list(CodeCompareTask.objects.filter(assignment=assignment).order_by("-id")[:20])
    task_id = request.GET.get("task")
    selected = None
    if task_id:
        if not task_id.isascii() or not task_id.isdigit() or len(task_id) > 18:
            raise Http404("代码查重任务不存在")
        selected = get_object_or_404(CodeCompareTask.objects.filter(assignment=assignment), pk=int(task_id))
    return render(request, "plagiarism/code_compare.html", {
        "assignment": assignment,
        "history": history,
        "selected": selected,
    })
