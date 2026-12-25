import math

from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from rest_framework import serializers
from rest_framework.views import APIView

from apps.assignments.services import get_assignment_or_404
from apps.courses.services import ensure_course_teacher
from config.api import success_response

from .grouping import similarity_groups
from .models import PlagiarismTask, ReviewDecision
from .services import create_task, get_similarity_result, result_fragments, run_task


class Options(serializers.Serializer):
    threshold = serializers.FloatField(min_value=0, max_value=1, default=0.8)

    def validate_threshold(self, value):
        if not math.isfinite(value):
            raise serializers.ValidationError("阈值必须是有限数值")
        return value


def report(task):
    def describe(item):
        v = item.version
        user = v.submission.student
        return dict(
            version_id=v.pk,
            version_no=v.version_no,
            student=user.username,
            name=getattr(getattr(user, "profile", None), "display_name", "") or user.username,
            filename=v.original_name,
            status=item.status,
            error=item.error,
        )

    items = list(task.items.select_related("version__submission__student__profile"))
    lookup = {i.pk: describe(i) for i in items}
    all_results = list(task.results.select_related("left", "right").prefetch_related("decisions").order_by("-score", "id"))
    suspicious_results = [result for result in all_results if result.score >= task.threshold]
    confirmed_versions = set(ReviewDecision.objects.filter(
        version_id__in=[item.version_id for item in items], status=ReviewDecision.Status.CONFIRMED,
    ).values_list("version_id", flat=True))
    return dict(
        id=task.pk,
        status=task.status,
        threshold=task.threshold,
        error=task.error,
        items=list(lookup.values()),
        checked_pairs=len(all_results),
        suspicious_count=len(suspicious_results),
        groups=similarity_groups(all_results, lookup, task.threshold, confirmed_versions),
        results=[
            dict(
                id=r.pk,
                comparison_url=reverse("plagiarism-comparison", args=[r.pk]),
                left_version_id=r.left.version_id,
                right_version_id=r.right.version_id,
                left=lookup[r.left_id],
                right=lookup[r.right_id],
                score=r.score,
                flagged=True,
            )
            for r in suspicious_results
        ],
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
        task = create_task(request.user, get_assignment_or_404(assignment_id), options.validated_data["threshold"])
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


urlpatterns = [
    path("assignments/<int:assignment_id>/plagiarism-tasks/", Collection.as_view()),
    path("plagiarism-tasks/<int:task_id>/", Detail.as_view()),
    path("plagiarism-tasks/<int:task_id>/run/", Run.as_view()),
    path("plagiarism-tasks/<int:task_id>/results/", Detail.as_view()),
    path("plagiarism-results/<int:result_id>/fragments/", ResultFragments.as_view()),
]
