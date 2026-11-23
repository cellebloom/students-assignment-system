"""HTML page routes for courses (Django Template layer)."""
from django.urls import path

from .views import CourseDetailPageView, CourseListPageView
from .dashboard import DashboardView, AssignmentListPageView

urlpatterns = [
    path("home/", DashboardView.as_view(), name="dashboard"),
    path("assignments/", AssignmentListPageView.as_view(), name="assignment-list"),
    path("courses/", CourseListPageView.as_view(), name="course-list"),
    path("courses/<int:course_id>/", CourseDetailPageView.as_view(), name="course-detail"),
]
