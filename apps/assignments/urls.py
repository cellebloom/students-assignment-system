"""HTML page routes for assignments."""
from django.urls import path

from .views import AssignmentDetailPageView

urlpatterns = [
    path("assignments/<int:assignment_id>/", AssignmentDetailPageView.as_view(), name="assignment-detail"),
]
