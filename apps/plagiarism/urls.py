import math

from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from rest_framework import serializers
from rest_framework.views import APIView

from apps.assignments.services import get_assignment_or_404
from apps.courses.services import ensure_course_teacher
from config.api import success_response

from .codecompare import (
    code_report,
    create_code_task,
    get_code_task_or_404,
    run_code_task,
)
from .grouping import similarity_groups
from .models import CodeCompareTask, PlagiarismTask, ReviewDecision, TaskItem, WebCompareTask
from .services import create_task, get_similarity_result, result_fragments, run_task
from .webcompare import create_web_task, get_web_task_or_404, run_web_task, web_report


class Options(serializers.Serializer):
    threshold = serializers.FloatField(min_value=0, max_value=1, default=0.8)
    include_history = serializers.BooleanField(default=False)
    history_range = serializers.ChoiceField(choices=PlagiarismTask.HistoryRange.choices, allow_blank=True, default="")

    def validate_threshold(self, value):
        if not math.isfinite(value):
            raise serializers.ValidationError("阈值必须是有限数值")
        return value


def report(task):
    def describe(item):
        v = item.version
        user = v.submission.student
        course = v.submission.assignment.course
        return dict(
            version_id=v.pk,
            version_no=v.version_no,
            student=user.username,
            name=getattr(getattr(user, "profile", None), "display_name", "") or user.username,
            filename=v.original_name,
            status=item.status,
            error=item.error,
            scope=item.scope,
            semester=course.semester,
            course=course.code,
            assignment=v.submission.assignment.title,
        )

    permitted_items = task.items.filter(
        version__submission__assignment__course__teacher_id=task.assignment.course.teacher_id,
    )
    items = list(permitted_items.select_related("version__submission__student__profile", "version__submission__assignment__course"))
    lookup = {i.pk: describe(i) for i in items}
    all_results = list(task.results.filter(left__in=permitted_items, right__in=permitted_items)
                       .select_related("left", "right").prefetch_related("decisions").order_by("-score", "id"))
    suspicious_results = [result for result in all_results if result.score >= task.threshold]
    current_results = [r for r in all_results if TaskItem.Scope.HISTORY not in (r.left.scope, r.right.scope)]
    history_suspicious = [r for r in suspicious_results if TaskItem.Scope.HISTORY in (r.left.scope, r.right.scope)]
    confirmed_versions = set(ReviewDecision.objects.filter(
        version_id__in=permitted_items.values("version_id"), status=ReviewDecision.Status.CONFIRMED,
    ).values_list("version_id", flat=True))

    def pair(result):
        return dict(
            id=result.pk,
            comparison_url=reverse("plagiarism-comparison", args=[result.pk]),
            left_version_id=result.left.version_id,
            right_version_id=result.right.version_id,
            left=lookup[result.left_id],
            right=lookup[result.right_id],
            score=result.score,
            flagged=True,
            history=TaskItem.Scope.HISTORY in (result.left.scope, result.right.scope),
        )

    current_items = [i for i in items if i.scope == TaskItem.Scope.CURRENT]
    history_items = [i for i in items if i.scope == TaskItem.Scope.HISTORY]
    checked_pairs = len(all_results)
    if task.history_range and task.status == "completed":
        checked_pairs = len(current_results) + (
            sum(item.status == "success" for item in current_items) *
            sum(item.status == "success" for item in history_items)
        )
    skipped_items = [i for i in items if i.status == "skipped"]
    return dict(
        id=task.pk,
        status=task.status,
        threshold=task.threshold,
        error=task.error,
        include_history=task.include_history,
        history_range=task.history_range,
        items=list(lookup.values()),
        current_count=len(current_items),
        history_count=len(history_items),
        skipped_count=len(skipped_items),
        comparable_count=sum(1 for i in current_items if i.status != "skipped"),
        checked_pairs=checked_pairs,
        suspicious_count=sum(1 for r in current_results if r.score >= task.threshold),
        history_suspicious_count=len(history_suspicious),
        groups=similarity_groups(current_results, lookup, task.threshold, confirmed_versions),
        results=[pair(r) for r in current_results if r.score >= task.threshold],
        history_results=[pair(r) for r in history_suspicious],
    )


class Collection(APIView):
    def get(self, request, assignment_id):
        assignment = get_assignment_or_404(assignment_id)
        ensure_course_teacher(request.user, assignment.course)
        return success_response(
            [
                dict(id=t.pk, status=t.status)
                for t in PlagiarismTask.objects.filter(assignment=assignment).order_by("-id")[:20]
            ],
            request=request,
        )

    def post(self, request, assignment_id):
        options = Options(data=request.data)
        options.is_valid(raise_exception=True)
        task = create_task(
            request.user,
            get_assignment_or_404(assignment_id),
            options.validated_data["threshold"],
            include_history=options.validated_data["include_history"],
            history_range=options.validated_data["history_range"],
        )
        return success_response(report(task), 201, request)


class Detail(APIView):
    def get(self, request, task_id):
        task = get_object_or_404(PlagiarismTask, pk=task_id)
        ensure_course_teacher(request.user, task.assignment.course)
        return success_response(report(task), request=request)


class Run(APIView):
    def post(self, request, task_id):
        task = get_object_or_404(PlagiarismTask, pk=task_id)
        return success_response(report(run_task(request.user, task)), request=request)


class ResultFragments(APIView):
    def get(self, request, result_id):
        result = get_similarity_result(result_id)
        left_user = result.left.version.submission.student
        right_user = result.right.version.submission.student
        return success_response(
            {
                "id": result.pk,
                "score": result.score,
                "left": {
                    "name": getattr(getattr(left_user, "profile", None), "display_name", "") or left_user.username,
                    "filename": result.left.version.original_name,
                },
                "right": {
                    "name": getattr(getattr(right_user, "profile", None), "display_name", "") or right_user.username,
                    "filename": result.right.version.original_name,
                },
                "fragments": result_fragments(request.user, result),
            },
            request=request,
        )


class WebCompareCollection(APIView):
    def get(self, request, assignment_id):
        assignment = get_assignment_or_404(assignment_id)
        ensure_course_teacher(request.user, assignment.course)
        return success_response(
            [web_report(task) for task in WebCompareTask.objects.filter(assignment=assignment).order_by("-id")[:20]],
            request=request,
        )

    def post(self, request, assignment_id):
        from apps.submissions.models import SubmissionVersion
        from config.api import BusinessError

        assignment = get_assignment_or_404(assignment_id)
        ensure_course_teacher(request.user, assignment.course)
        options = Options(data=request.data)
        options.is_valid(raise_exception=True)
        version_id = request.data.get("version_id")
        if not version_id:
            raise BusinessError("请指定要检索的提交版本")
        try:
            version_pk = int(version_id)
        except (TypeError, ValueError):
            raise BusinessError("提交版本编号无效")
        version = SubmissionVersion.objects.filter(pk=version_pk, submission__assignment=assignment).first()
        if version is None:
            raise BusinessError("该提交不存在或不属于当前作业")
        task = create_web_task(request.user, version, options.validated_data["threshold"])
        return success_response(web_report(task), 201, request)


class WebCompareDetail(APIView):
    def get(self, request, task_id):
        task = get_web_task_or_404(task_id, request.user)
        return success_response(web_report(task), request=request)


class WebCompareRun(APIView):
    def post(self, request, task_id):
        task = get_web_task_or_404(task_id, request.user)
        return success_response(web_report(run_web_task(request.user, task)), request=request)


class CodeCompareOptions(serializers.Serializer):
    threshold = serializers.FloatField(min_value=0, max_value=1, default=0.5)

    def validate_threshold(self, value):
        if not math.isfinite(value):
            raise serializers.ValidationError("阈值必须是有限数值")
        return value


class CodeCompareCollection(APIView):
    def get(self, request, assignment_id):
        assignment = get_assignment_or_404(assignment_id)
        ensure_course_teacher(request.user, assignment.course)
        return success_response(
            [
                dict(id=t.pk, status=t.status)
                for t in CodeCompareTask.objects.filter(assignment=assignment).order_by("-id")[:20]
            ],
            request=request,
        )

    def post(self, request, assignment_id):
        options = CodeCompareOptions(data=request.data)
        options.is_valid(raise_exception=True)
        task = create_code_task(
            request.user,
            get_assignment_or_404(assignment_id),
            options.validated_data["threshold"],
        )
        return success_response(code_report(task), 201, request)


class CodeCompareDetail(APIView):
    def get(self, request, task_id):
        task = get_code_task_or_404(task_id, request.user)
        return success_response(code_report(task), request=request)


class CodeCompareRun(APIView):
    def post(self, request, task_id):
        task = get_code_task_or_404(task_id, request.user)
        return success_response(code_report(run_code_task(request.user, task)), request=request)


urlpatterns = [
    path("assignments/<int:assignment_id>/plagiarism-tasks/", Collection.as_view()),
    path("plagiarism-tasks/<int:task_id>/", Detail.as_view()),
    path("plagiarism-tasks/<int:task_id>/run/", Run.as_view()),
    path("plagiarism-tasks/<int:task_id>/results/", Detail.as_view()),
    path("plagiarism-results/<int:result_id>/fragments/", ResultFragments.as_view()),
    path("assignments/<int:assignment_id>/web-compare/", WebCompareCollection.as_view()),
    path("web-compare/<int:task_id>/", WebCompareDetail.as_view()),
    path("web-compare/<int:task_id>/run/", WebCompareRun.as_view()),
    path("assignments/<int:assignment_id>/code-compare/", CodeCompareCollection.as_view()),
    path("code-compare/<int:task_id>/", CodeCompareDetail.as_view()),
    path("code-compare/<int:task_id>/run/", CodeCompareRun.as_view()),
]
