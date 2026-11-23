"""Assignment API routes (FR04)."""
from django.urls import path

from .api_views import (
    AssignmentAttachmentDownloadView,
    AssignmentCloseView,
    AssignmentDetailView,
    AssignmentPublishView,
    CourseAssignmentCollectionView,
)

urlpatterns = [
    path(
        "courses/<int:course_id>/assignments/",
        CourseAssignmentCollectionView.as_view(),
        name="api-course-assignments",
    ),
    path("assignments/<int:assignment_id>/", AssignmentDetailView.as_view(), name="api-assignment-detail"),
    path(
        "assignments/<int:assignment_id>/attachment/download/",
        AssignmentAttachmentDownloadView.as_view(),
        name="api-assignment-attachment-download",
    ),
    path("assignments/<int:assignment_id>/publish/", AssignmentPublishView.as_view(), name="api-assignment-publish"),
    path("assignments/<int:assignment_id>/close/", AssignmentCloseView.as_view(), name="api-assignment-close"),
]
