"""API v1 routing table (05 §2 接口总表, Week 7 slice only)."""
from django.urls import include, path

urlpatterns = [
    path("", include("apps.plagiarism.urls")),
    path("auth/", include("apps.accounts.api_urls")),
    path("", include("apps.accounts.admin_api_urls")),
    path("", include("apps.courses.api_urls")),
    path("", include("apps.assignments.api_urls")),
    path("", include("apps.submissions.api_urls")),
    path("", include("apps.grading.api_urls")),
]
