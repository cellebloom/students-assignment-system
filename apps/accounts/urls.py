"""HTML page routes for the accounts app (Django Template layer)."""
from django.urls import path

from .views import AdminAccountsPageView, AdminDashboardView, LoginPageView, LogoutPageView, ProfileDisplayNameView, ProfilePageView

from .management_pages import AccountEdit, AccountImport, CourseManagement, SemesterManagement

urlpatterns = [
    path("management/courses/", CourseManagement.as_view(), name="manage-courses"),
    path("management/semester/", SemesterManagement.as_view(), name="manage-semester"),
    path("accounts/import/", AccountImport.as_view(), name="account-import"),
    path("accounts/<int:pk>/edit/", AccountEdit.as_view(), name="account-edit"),
    path("login/", LoginPageView.as_view(), name="login"),
    path("profile/", ProfilePageView.as_view(), name="profile"),
    path("profile/display-name/", ProfileDisplayNameView.as_view(), name="profile-display-name"),
    path("logout/", LogoutPageView.as_view(), name="logout"),
    path("management/", AdminDashboardView.as_view(), name="admin-dashboard"),
    path("accounts/", AdminAccountsPageView.as_view(), name="admin-accounts"),
]
