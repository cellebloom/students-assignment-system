"""HTML page routes for the accounts app (Django Template layer)."""
from django.urls import path

from .views import LoginPageView, LogoutPageView, ProfilePageView

urlpatterns = [
    path("login/", LoginPageView.as_view(), name="login"),
    path("profile/", ProfilePageView.as_view(), name="profile"),
    path("logout/", LogoutPageView.as_view(), name="logout"),
]
