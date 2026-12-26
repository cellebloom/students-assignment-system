"""HTML page routes for the audit app (NFR08)."""
from django.urls import path

from .views import AuditLogPageView

urlpatterns = [
    path("audit-logs/", AuditLogPageView.as_view(), name="audit-logs"),
]
