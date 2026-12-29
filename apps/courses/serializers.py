"""Serializers for the course and membership endpoints (FR03)."""
from __future__ import annotations

from rest_framework import serializers

from .models import JoinPolicy, MemberRole
from .semesters import is_valid_semester


def validate_semester(value: str) -> str:
    if not is_valid_semester(value):
        raise serializers.ValidationError("学期须为四位年份加春或秋，例如 2035秋。")
    return value


class CourseCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(
        regex=r"^[A-Za-z0-9_-]{2,30}$",
        max_length=30,
        error_messages={"invalid": "课程代码只能包含字母、数字、下划线和短横线"},
    )
    name = serializers.CharField(max_length=120, trim_whitespace=True)
    semester = serializers.CharField(max_length=30, trim_whitespace=True, validators=[validate_semester])
    join_policy = serializers.ChoiceField(choices=JoinPolicy.choices, default=JoinPolicy.APPROVAL)


class MemberCreateSerializer(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1, required=False)
    username = serializers.CharField(max_length=150, required=False, allow_blank=False, trim_whitespace=True)
    member_role = serializers.ChoiceField(choices=MemberRole.choices, default=MemberRole.STUDENT)

    def validate(self, attrs):
        if attrs.get("user_id") is None and not attrs.get("username"):
            raise serializers.ValidationError("必须提供 user_id 或 username")
        if attrs.get("user_id") is not None and attrs.get("username"):
            raise serializers.ValidationError("user_id 与 username 只能提供一个")
        return attrs
