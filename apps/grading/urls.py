from django.urls import path

from .views import collection_page, grade_page, my_grade_page

urlpatterns = [
    path("recipients/<int:recipient_id>/grade/", grade_page, name="missing-grade"),
    path("assignments/<int:assignment_id>/collection/", collection_page, name="assignment-collection"),
    path("versions/<int:version_id>/grade/", grade_page, name="grade-page"),
    path("assignments/<int:assignment_id>/grades/", my_grade_page, name="my-grade-page"),
]
