"""HTML page routes for the accounts app (Django Template layer)."""
from django.urls import path

from .views import AdminAccountsPageView, AdminDashboardView, LoginPageView, LogoutPageView, ProfileDisplayNameView, ProfilePageView

urlpatterns = [
    path("login/", LoginPageView.as_view(), name="login"),
    path("profile/", ProfilePageView.as_view(), name="profile"),
    path("profile/display-name/", ProfileDisplayNameView.as_view(), name="profile-display-name"),
    path("logout/", LogoutPageView.as_view(), name="logout"),
    path("management/", AdminDashboardView.as_view(), name="admin-dashboard"),
    path("accounts/", AdminAccountsPageView.as_view(), name="admin-accounts"),
]
