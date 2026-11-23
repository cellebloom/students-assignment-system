"""Root URL configuration (05 §1: API under /api/v1/)."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("config.api_urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.courses.urls")),
    path("", include("apps.assignments.urls")),
    path("", include("apps.submissions.urls")),
]
