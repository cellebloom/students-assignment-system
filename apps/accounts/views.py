"""Server-rendered views for authentication (ARCH §8, 05 §6)."""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.contrib.auth import logout
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.views import PasswordChangeView
from django.shortcuts import redirect
from django.urls import reverse_lazy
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


class ProfilePasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"

    def clean_new_password1(self):
        password = self.cleaned_data["new_password1"]
        # Keep passwords within the length accepted by the login API.
        if len(password) > 128:
            raise ValidationError("新密码不能超过 128 个字符。")
        return password


class ProfilePageView(PasswordChangeView):
    template_name = "accounts/profile.html"
    form_class = ProfilePasswordChangeForm
    success_url = reverse_lazy("profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "密码已修改。")
        return response


class LogoutPageView(View):
    """Plain logout for the navigation bar; the JSON API stays the canonical path."""

    def post(self, request):
        logout(request)
        return redirect("login")

    def get(self, request):
        return redirect("course-list")
