"""Authentication API routes (FR01)."""
from django.urls import path

from .api_views import LoginView, LogoutView, MeView

urlpatterns = [
    path("login/", LoginView.as_view(), name="api-login"),
    path("logout/", LogoutView.as_view(), name="api-logout"),
    path("me/", MeView.as_view(), name="api-me"),
]
