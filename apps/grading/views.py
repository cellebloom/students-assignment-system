from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.services import get_display_name
from apps.assignments.services import get_assignment_or_404
from config.api import BusinessError, NotFoundError, PermissionError

from .forms import AppealForm, GradeForm, ReplyForm
from .models import Grade
from .services import change_collection, missing_recipient, save_missing
from django.contrib import messages
from django.urls import reverse
from django import forms
from .services import change_grade, own_grades, resolve_appeal, save_grade, submit_appeal, teacher_version


def page_error(exc):
    if isinstance(exc, PermissionError):
        raise PermissionDenied(str(exc)) from exc
    if isinstance(exc, NotFoundError):
        raise Http404(str(exc)) from exc
    return str(exc)


@login_required(login_url="/login/")
@require_http_methods(["GET", "POST"])
def grade_page(request, version_id=None, recipient_id=None):
    try:
        if recipient_id:
            version = None
            owner = missing_recipient(request.user, recipient_id)
            grade = Grade.objects.filter(recipient=owner).first()
        else:
            version = teacher_version(request.user, version_id)
            owner = version.submission
            grade = Grade.objects.filter(version=version).first()
    except BusinessError as exc:
        return render(request, "grading/error.html", {"error": page_error(exc)}, status=400)
    form = GradeForm(initial={"score": grade.score, "comment": grade.comment} if grade else {})
    error = ""
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "save":
                form = GradeForm(request.POST)
                if form.is_valid():
                    save = save_missing if recipient_id else save_grade
                    save(request.user, recipient_id or version_id, **form.cleaned_data, request=request)
                    return redirect(request.path)
            elif action in ("publish", "withdraw") and grade:
                change_grade(request.user, grade.pk, action, request=request)
                return redirect(request.path)
            elif action == "resolve" and grade:
                reply_form = ReplyForm(request.POST)
                if reply_form.is_valid():
                    resolve_appeal(request.user, grade.pk, int(request.POST.get("appeal_id", "")), **reply_form.cleaned_data, request=request)
                    return redirect(request.path)
                error = "请填写有效的处理回复（最多2000字）"
            else:
                error = "请先保存成绩草稿"
        except BusinessError as exc:
            error = page_error(exc)
        except (TypeError, ValueError):
            error = "申诉编号无效"
    return render(request, "grading/grade.html", {
        "version": version, "grade": grade, "form": form, "error": error,
        "assignment": owner.assignment,
        "student_name": get_display_name(owner.student), "reply_form": ReplyForm(),
    })


@login_required(login_url="/login/")
@require_http_methods(["GET", "POST"])
def my_grade_page(request, assignment_id):
    try:
        assignment = get_assignment_or_404(assignment_id)
        grades = own_grades(request.user, assignment)
    except BusinessError as exc:
        return render(request, "grading/error.html", {"error": page_error(exc)}, status=400)
    error = ""
    if request.method == "POST":
        form = AppealForm(request.POST)
        if form.is_valid():
            try:
                grade = grades.filter(pk=int(request.POST.get("grade_id", ""))).first()
            except (TypeError, ValueError):
                raise Http404("成绩不存在")
            if grade is None:
                raise Http404("成绩不存在")
            try:
                submit_appeal(request.user, grade.pk, **form.cleaned_data, request=request)
                return redirect("my-grade-page", assignment_id=assignment_id)
            except BusinessError as exc:
                error = page_error(exc)
        else:
            error = "请填写有效的申诉理由（最多2000字）"
    return render(request, "grading/my_grades.html", {
        "assignment": assignment, "grades": grades, "appeal_form": AppealForm(), "error": error,
    })


@login_required(login_url="/login/")
@require_http_methods(["POST"])
def collection_page(request, assignment_id):
    action = request.POST.get("action")
    try:
        if request.POST.get("confirmed") != "yes":
            raise BusinessError("请先确认操作")
        due = forms.DateTimeField().clean(request.POST.get("due")) if action == "reopen" else None
        count = change_collection(request.user, assignment_id, action, due, request)
        messages.success(request, "已重新开放提交" if action == "reopen" else f"已关闭提交，新增 {count} 份零分草稿")
    except forms.ValidationError:
        messages.error(request, "请选择有效的截止时间")
    except BusinessError as exc:
        messages.error(request, page_error(exc))
    return redirect(reverse("assignment-detail", args=[assignment_id]) + "?tab=submissions")
