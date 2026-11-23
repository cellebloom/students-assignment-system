"""Account services: role resolution and admin account management (FR01, FR02)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.audit.services import log_operation
from config.api import BusinessError, ErrorCode, NotFoundError

from .models import UserProfile, UserRole

User = get_user_model()

ASSIGNABLE_ROLES = {choice for choice in UserRole.values}


def get_role(user) -> str:
    """Return the business role for a user, defaulting to student."""
    if not user or not user.is_authenticated:
        return ""
    if user.is_superuser:
        return UserRole.ADMIN
    profile = getattr(user, "profile", None)
    if profile is not None:
        return profile.role
    return UserRole.STUDENT


def get_display_name(user) -> str:
    profile = getattr(user, "profile", None)
    if profile is not None and profile.display_name:
        return profile.display_name
    return user.get_full_name() or user.get_username()


def ensure_profile(user, role: str | None = None, display_name: str = "") -> UserProfile:
    """Create the profile row when missing; used by seeds and admin endpoints."""
    profile, created = UserProfile.objects.get_or_create(
        user=user,
        defaults={"role": role or UserRole.STUDENT, "display_name": display_name},
    )
    if not created and role and profile.role != role:
        profile.role = role
        profile.save(update_fields=["role", "updated_at"])
    return profile


def is_admin(user) -> bool:
    return get_role(user) == UserRole.ADMIN


def create_user_account(*, actor, username: str, password: str, role: str, display_name: str = "") -> User:
    """Admin-only account creation (FR02)."""
    if role not in ASSIGNABLE_ROLES:
        raise BusinessError("角色取值非法", ErrorCode.INVALID_ROLE, fields={"role": ["可选值为 admin/teacher/assistant/student"]})
    if User.objects.filter(username=username).exists():
        raise BusinessError("登录账号已存在", ErrorCode.VALIDATION_ERROR, fields={"username": ["该账号已被占用"]})

    with transaction.atomic():
        user = User.objects.create_user(username=username, password=password, is_active=True)
        ensure_profile(user, role=role, display_name=display_name or username)
        log_operation(
            actor,
            action="user.create",
            target_type="auth_user",
            target_id=str(user.pk),
            detail={"role": role},
        )
    return user


def update_user_account(*, actor, user_id: int, role: str | None, is_active: bool | None) -> User:
    """Admin-only role or activation change (FR02). Deactivation never deletes history (04 §5)."""
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist as exc:
        raise NotFoundError("账号不存在") from exc

    if role is not None and role not in ASSIGNABLE_ROLES:
        raise BusinessError("角色取值非法", ErrorCode.INVALID_ROLE, fields={"role": ["可选值为 admin/teacher/assistant/student"]})

    if user.pk == actor.pk and is_active is False:
        raise BusinessError("不能停用当前登录的管理员账号", ErrorCode.INVALID_ROLE)

    with transaction.atomic():
        changed: dict[str, object] = {}
        if role is not None:
            profile = ensure_profile(user)
            if profile.role != role:
                profile.role = role
                profile.save(update_fields=["role", "updated_at"])
                changed["role"] = role
        if is_active is not None and user.is_active != is_active:
            user.is_active = is_active
            user.save(update_fields=["is_active"])
            changed["is_active"] = is_active
        if changed:
            log_operation(actor, action="user.update", target_type="auth_user", target_id=str(user.pk), detail=changed)
    return user


def serialize_user(user) -> dict:
    return {
        "id": user.pk,
        "username": user.get_username(),
        "display_name": get_display_name(user),
        "role": get_role(user),
        "is_active": user.is_active,
        "date_joined": user.date_joined.isoformat() if user.date_joined else None,
    }
