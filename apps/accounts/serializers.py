"""Serializers for the Week 7 authentication and account endpoints."""
from __future__ import annotations

from rest_framework import serializers

from .models import UserRole


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(max_length=128, write_only=True, min_length=8)
    role = serializers.ChoiceField(choices=UserRole.choices)
    display_name = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=UserRole.choices, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("至少需要提供一个可修改字段")
        return attrs
