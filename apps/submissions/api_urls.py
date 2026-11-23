"""Submission API routes (FR05-FR07)."""
from django.urls import path

from .api_views import (
    AssignmentSubmissionStatsView,
    AssignmentSubmissionUploadView,
    MySubmissionView,
    SubmissionVersionCollectionView,
    VersionDownloadView,
)

urlpatterns = [
    path(
        "assignments/<int:assignment_id>/submissions/",
        AssignmentSubmissionUploadView.as_view(),
        name="api-assignment-submission-upload",
    ),
    path(
        "assignments/<int:assignment_id>/submissions/me/",
        MySubmissionView.as_view(),
        name="api-assignment-submission-me",
    ),
    path(
        "assignments/<int:assignment_id>/submission-stats/",
        AssignmentSubmissionStatsView.as_view(),
        name="api-assignment-submission-stats",
    ),
    path(
        "submissions/<int:submission_id>/versions/",
        SubmissionVersionCollectionView.as_view(),
        name="api-submission-versions",
    ),
    path("versions/<int:version_id>/download/", VersionDownloadView.as_view(), name="api-version-download"),
]
