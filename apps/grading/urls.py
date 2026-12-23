from django.urls import path

from .views import grade_page, my_grade_page

urlpatterns = [
    path("versions/<int:version_id>/grade/", grade_page, name="grade-page"),
    path("assignments/<int:assignment_id>/grades/", my_grade_page, name="my-grade-page"),
]
