"""DRF permission classes enforcing the role matrix (05 §5, AI-11)."""
from __future__ import annotations

from rest_framework.permissions import BasePermission

from .models import UserRole
from .services import get_role


class IsAdminRole(BasePermission):
    message = "仅管理员可以执行该操作"

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated and get_role(request.user) == UserRole.ADMIN)


class IsTeacherRole(BasePermission):
    message = "仅教师可以执行该操作"

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated and get_role(request.user) == UserRole.TEACHER)


class IsTeacherOrAdmin(BasePermission):
    message = "仅教师或管理员可以执行该操作"

    def has_permission(self, request, view) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        return get_role(request.user) in {UserRole.TEACHER, UserRole.ADMIN}
