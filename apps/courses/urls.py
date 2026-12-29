"""HTML page routes for courses (Django Template layer)."""
from django.urls import path

from .views import CourseDetailPageView, CourseJoinPageView, CourseListPageView
from .dashboard import AssignmentListPageView, DashboardView, StudentAppealListView, TeachingTaskListView

urlpatterns = [
    path("home/", DashboardView.as_view(), name="dashboard"),
    path("home/tasks/<slug:kind>/", TeachingTaskListView.as_view(), name="teaching-tasks"),
    path("appeals/<slug:kind>/", StudentAppealListView.as_view(), name="my-appeals"),
    path("assignments/", AssignmentListPageView.as_view(), name="assignment-list"),
    path("courses/", CourseListPageView.as_view(), name="course-list"),
    path("courses/join/", CourseJoinPageView.as_view(), name="course-join"),
    path("courses/<int:course_id>/", CourseDetailPageView.as_view(), name="course-detail"),
]
