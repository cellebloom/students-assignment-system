"""Submission endpoints (FR05-FR07, 05 §2, §4.3, §7)."""
from __future__ import annotations

from urllib.parse import quote

from django.http import FileResponse
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.views import APIView

from apps.accounts.services import get_role
from apps.assignments.services import get_assignment_or_404
from apps.courses.services import ensure_course_access, ensure_course_teacher
from config.api import StandardPagination, success_response

from .services import (
    absolute_file_path,
    content_type_for,
    ensure_version_access,
    get_my_submission,
    get_submission_or_404,
    get_version_or_404,
    list_submissions,
    list_versions,
    serialize_submission,
    serialize_teacher_submission,
    serialize_unsubmitted_recipient,
    serialize_version,
    submission_stats,
    submit_version,
    unsubmitted_recipients,
)


class AssignmentSubmissionUploadView(APIView):
    """Teacher submission list (GET) and student immutable version upload (POST)."""

    parser_classes = [MultiPartParser, FormParser]

    def get(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        queryset = list_submissions(request.user, assignment)
        paginator = StandardPagination()
        if request.query_params.get("include_unsubmitted") == "true":
            unsubmitted = unsubmitted_recipients(assignment)
            submitted_count = queryset.count()
            positions = paginator.paginate_queryset(range(submitted_count + unsubmitted.count()), request, view=self)
            rows = []
            if positions:
                start, end = positions[0], positions[-1] + 1
                if start < submitted_count:
                    rows.extend(serialize_teacher_submission(item) for item in queryset[start:min(end, submitted_count)])
                if end > submitted_count:
                    rows.extend(
                        serialize_unsubmitted_recipient(item)
                        for item in unsubmitted[max(0, start - submitted_count):end - submitted_count]
                    )
        else:
            page = paginator.paginate_queryset(queryset, request, view=self)
            rows = [serialize_teacher_submission(item) for item in page]
        if get_role(request.user) != "teacher" or assignment.course.teacher_id != request.user.pk:
            for row in rows:
                for field in ("grade_status", "grade_score", "review_status", "pending_appeal",
                              "resubmission_status", "resubmit_deadline", "resubmitted_from", "makeup", "recipient_id", "can_grade"):
                    row.pop(field, None)
        return paginator.get_paginated_response(rows)

    def post(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        uploaded = request.FILES.get("file")
        version = submit_version(user=request.user, assignment=assignment, uploaded_file=uploaded, request=request)
        return success_response(
            {
                "submission_id": version.submission_id,
                "version_id": version.pk,
                "version_no": version.version_no,
                "submitted_at": version.submitted_at.isoformat(),
                "is_late": version.is_late,
                "parse_status": version.parse_status,
            },
            201,
            request,
        )


class MySubmissionView(APIView):
    """GET /api/v1/assignments/{id}/submissions/me/ — the caller's own submission body."""

    def get(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        ensure_course_access(request.user, assignment.course)
        submission = get_my_submission(request.user, assignment)
        data = serialize_submission(submission)
        if data and submission.latest_version_no is not None:
            from apps.grading.models import Grade
            from apps.plagiarism.review import resubmit_deadline
            grade = Grade.objects.filter(version__submission=submission, version__version_no=submission.latest_version_no).first()
            data["grade_status"] = "published" if grade and grade.status == Grade.Status.PUBLISHED else "awaiting"
            data["needs_resubmission"] = bool(resubmit_deadline(request.user, assignment))
        return success_response(data, request=request)


class SubmissionVersionCollectionView(APIView):
    """GET /api/v1/submissions/{id}/versions/ — owner or course teacher only."""

    def get(self, request, submission_id: int):
        submission = get_submission_or_404(submission_id)
        queryset = list_versions(request.user, submission)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([serialize_version(version) for version in page])


class VersionDownloadView(APIView):
    """GET /api/v1/versions/{id}/download/ — authenticated streamed download (05 §7)."""

    def get(self, request, version_id: int):
        version = get_version_or_404(version_id)
        ensure_version_access(request.user, version)
        path = absolute_file_path(version)
        response = FileResponse(open(path, "rb"), content_type=content_type_for(version))
        response["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(version.original_name)
        response["X-Content-Type-Options"] = "nosniff"
        return response


class AssignmentSubmissionStatsView(APIView):
    """GET /api/v1/assignments/{id}/submission-stats/ — course teacher only (FR07)."""

    def get(self, request, assignment_id: int):
        assignment = get_assignment_or_404(assignment_id)
        ensure_course_teacher(request.user, assignment.course)
        return success_response(submission_stats(assignment), request=request)
