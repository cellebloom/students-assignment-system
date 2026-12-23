from django.urls import path

from .api_views import GradeView, PublishView, WithdrawView, MyGradeView

urlpatterns = [
    path("versions/<int:version_id>/grade/", GradeView.as_view()),
    path("grades/<int:grade_id>/publish/", PublishView.as_view()),
    path("grades/<int:grade_id>/withdraw/", WithdrawView.as_view()),
    path("assignments/<int:assignment_id>/grade/me/", MyGradeView.as_view()),
]
