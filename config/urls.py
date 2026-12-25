"""Root URL configuration (05 §1: API under /api/v1/)."""
from django.contrib import admin
from django.urls import include, path

from apps.plagiarism.views import comparison_page, plagiarism_page
from apps.plagiarism.review_views import review_page, my_reviews_page

urlpatterns = [
    path("admin/", admin.site.urls),
    path("assignments/<int:assignment_id>/plagiarism/", plagiarism_page, name="plagiarism-page"),
    path("plagiarism-results/<int:result_id>/compare/", comparison_page, name="plagiarism-comparison"),
    path("plagiarism-results/<int:result_id>/review/", review_page, name="plagiarism-review"),
    path("assignments/<int:assignment_id>/my-reviews/", my_reviews_page, name="my-plagiarism-reviews"),
    path("api/v1/", include("config.api_urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.courses.urls")),
    path("", include("apps.assignments.urls")),
    path("", include("apps.submissions.urls")),
    path("", include("apps.grading.urls")),
]
