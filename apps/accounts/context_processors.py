"""Template context helper: business role for navigation rendering (FR01, FR02)."""
from __future__ import annotations

from .models import UserRole
from .services import get_role


def role_context(request):
    role = get_role(getattr(request, "user", None))
    return {
        "nav_role": role,
        "is_admin": role == UserRole.ADMIN,
    }
