"""Course API routes (FR03)."""
from django.urls import path

from .api_views import (
    CourseCollectionView,
    CourseDetailView,
    CourseMemberCollectionView,
    CourseMemberDetailView,
)

urlpatterns = [
    path("courses/", CourseCollectionView.as_view(), name="api-course-list"),
    path("courses/<int:course_id>/", CourseDetailView.as_view(), name="api-course-detail"),
    path("courses/<int:course_id>/members/", CourseMemberCollectionView.as_view(), name="api-course-members"),
    path(
        "courses/<int:course_id>/members/<int:user_id>/",
        CourseMemberDetailView.as_view(),
        name="api-course-member-detail",
    ),
]
