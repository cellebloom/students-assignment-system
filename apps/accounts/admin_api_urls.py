"""Admin account endpoints (FR02, 05 §2)."""
from django.urls import path

from .admin_api_views import UserCollectionView, UserDetailView

urlpatterns = [
    path("users/", UserCollectionView.as_view(), name="api-user-list"),
    path("users/<int:user_id>/", UserDetailView.as_view(), name="api-user-detail"),
]
