"""Serializers for the assignment endpoints (FR04)."""
from __future__ import annotations

from rest_framework import serializers

from .models import ExactMatchTreatment, LatePolicy


class AssignmentCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, trim_whitespace=True)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    attachment = serializers.FileField(required=False, max_length=255)
    deadline = serializers.DateTimeField()
    allow_resubmit = serializers.BooleanField(required=False, default=True)
    exact_match_treatment = serializers.ChoiceField(choices=ExactMatchTreatment.choices, required=False, allow_blank=True)
    late_policy = serializers.ChoiceField(choices=LatePolicy.choices, required=False, default=LatePolicy.MARK_LATE)
    allowed_extensions = serializers.ListField(
        child=serializers.CharField(max_length=10), required=False, allow_empty=False
    )
    max_file_size_mb = serializers.IntegerField(min_value=1, max_value=100, required=False, default=10)


class AssignmentUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, trim_whitespace=True, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    attachment = serializers.FileField(required=False, max_length=255)
    deadline = serializers.DateTimeField(required=False)
    allow_resubmit = serializers.BooleanField(required=False)
    exact_match_treatment = serializers.ChoiceField(choices=ExactMatchTreatment.choices, required=False, allow_blank=True)
    late_policy = serializers.ChoiceField(choices=LatePolicy.choices, required=False)
    allowed_extensions = serializers.ListField(
        child=serializers.CharField(max_length=10), required=False, allow_empty=False
    )
    max_file_size_mb = serializers.IntegerField(min_value=1, max_value=100, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("至少需要提供一个可修改字段")
        return attrs


class PublishSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()
    deadline = serializers.DateTimeField(required=False)
    exact_match_treatment = serializers.ChoiceField(choices=ExactMatchTreatment.choices, required=False, allow_blank=True)

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError("发布操作需要 confirm=true 确认")
        return value
