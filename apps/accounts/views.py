"""Server-rendered views for authentication (ARCH §8, 05 §6)."""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.views import View
from django.views.generic import TemplateView


class LoginPageView(TemplateView):
    template_name = "accounts/login.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if settings.DEBUG:
            from .management.commands.seed_week7 import DEMO_USERS

            context["demo_accounts"] = [
                {"username": username, "password": password,
                 "label": f"{'教师' if role == 'teacher' else '学生'} · {name}"}
                for username, role, name, password in DEMO_USERS
            ]
        return context

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("dashboard")
        return super().get(request, *args, **kwargs)


class LogoutPageView(View):
    """Plain logout for the navigation bar; the JSON API stays the canonical path."""

    def post(self, request):
        logout(request)
        return redirect("login")

    def get(self, request):
        return redirect("course-list")
