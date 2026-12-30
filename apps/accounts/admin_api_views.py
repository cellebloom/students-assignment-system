"""Admin-only account management endpoints (FR02)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework.views import APIView

from config.api import StandardPagination, success_response

from .permissions import IsAdminRole
from .serializers import UserCreateSerializer, UserUpdateSerializer
from .services import create_user_account, serialize_user, update_user_account

User = get_user_model()


class UserCollectionView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        queryset = User.objects.select_related("profile").order_by("id")
        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(Q(username__icontains=search) | Q(profile__display_name__icontains=search) | Q(profile__college__icontains=search))
        role = (request.query_params.get("role") or "").strip()
        if role:
            if role == "admin":
                queryset = queryset.filter(Q(is_superuser=True) | Q(profile__role=role))
            elif role == "student":
                queryset = queryset.filter(Q(profile__role=role) | Q(profile__isnull=True), is_superuser=False)
            else:
                queryset = queryset.filter(profile__role=role, is_superuser=False)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        items = [serialize_user(user) for user in page]
        return paginator.get_paginated_response(items)

    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = create_user_account(actor=request.user, **serializer.validated_data)
        return success_response(serialize_user(user), 201, request)


class UserDetailView(APIView):
    permission_classes = [IsAdminRole]

    def patch(self, request, user_id: int):
        serializer = UserUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = update_user_account(
            actor=request.user,
            user_id=user_id,
            role=serializer.validated_data.get("role"),
            is_active=serializer.validated_data.get("is_active"),
        )
        return success_response(serialize_user(user), request=request)
