from rest_framework import serializers
from rest_framework.views import APIView

from apps.assignments.services import get_assignment_or_404
from config.api import success_response

from .models import Grade
from .services import change_grade, grading_progress, own_grades, publish_assignment, save_grade, teacher_version


class GradeInput(serializers.Serializer):
    score = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100)
    comment = serializers.CharField(max_length=4000, allow_blank=True, required=False, default="")


def serialize_grade(grade):
    if grade is None:
        return {}
    return {"id": grade.pk, "version_id": grade.version_id, "version_no": grade.version.version_no if grade.version_id else None,
            "score": str(grade.score), "comment": grade.comment, "status": grade.status,
            "published_at": grade.published_at.isoformat() if grade.published_at else None}


class GradeView(APIView):
    def get(self, request, version_id):
        version = teacher_version(request.user, version_id)
        return success_response(serialize_grade(Grade.objects.filter(version=version).first()), request=request)

    def put(self, request, version_id):
        teacher_version(request.user, version_id)
        data = GradeInput(data=request.data)
        data.is_valid(raise_exception=True)
        grade = save_grade(request.user, version_id, **data.validated_data, request=request)
        return success_response(serialize_grade(grade), request=request)


class PublishView(APIView):
    def post(self, request, grade_id):
        grade = change_grade(request.user, grade_id, "publish", request=request)
        return success_response(serialize_grade(grade), request=request)


class WithdrawView(APIView):
    def post(self, request, grade_id):
        grade = change_grade(request.user, grade_id, "withdraw", request=request)
        return success_response(serialize_grade(grade), request=request)


class MyGradeView(APIView):
    def get(self, request, assignment_id):
        grades = own_grades(request.user, get_assignment_or_404(assignment_id))
        return success_response([serialize_grade(grade) for grade in grades], request=request)


class BatchPublishView(APIView):
    def get(self, request, assignment_id):
        return success_response(grading_progress(request.user, get_assignment_or_404(assignment_id)), request=request)

    def post(self, request, assignment_id):
        assignment = get_assignment_or_404(assignment_id)
        count = publish_assignment(request.user, assignment, request=request)
        return success_response({"count": count, **grading_progress(request.user, assignment)}, request=request)
