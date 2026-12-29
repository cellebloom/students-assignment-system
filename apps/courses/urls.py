"""HTML page routes for courses (Django Template layer)."""
from django.urls import path

from .views import CourseDetailPageView, CourseJoinPageView, CourseListPageView, CourseMembershipConfirmView
from .dashboard import AssignmentListPageView, DashboardView, StudentAppealListView, TeachingTaskListView

urlpatterns = [
    path("home/", DashboardView.as_view(), name="dashboard"),
    path("home/tasks/<slug:kind>/", TeachingTaskListView.as_view(), name="teaching-tasks"),
    path("appeals/", StudentAppealListView.as_view(), name="my-appeals"),
    path("appeals/<slug:kind>/", StudentAppealListView.as_view()),
    path("assignments/", AssignmentListPageView.as_view(), name="assignment-list"),
    path("courses/", CourseListPageView.as_view(), name="course-list"),
    path("courses/join/", CourseJoinPageView.as_view(), name="course-join"),
    path("courses/<int:course_id>/delete/", CourseMembershipConfirmView.as_view(action="delete"), name="course-delete"),
    path("courses/<int:course_id>/leave/", CourseMembershipConfirmView.as_view(action="leave"), name="course-leave"),
    path("courses/<int:course_id>/", CourseDetailPageView.as_view(), name="course-detail"),
]
