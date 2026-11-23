from django.contrib import admin

from .models import Submission, SubmissionVersion


class SubmissionVersionInline(admin.TabularInline):
    model = SubmissionVersion
    extra = 0
    readonly_fields = ("version_no", "sha256", "submitted_at", "file_size", "original_name")
    can_delete = False


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("assignment", "student", "status", "latest_version_no", "latest_submitted_at")
    list_filter = ("status",)
    search_fields = ("student__username", "assignment__title")
    inlines = [SubmissionVersionInline]


@admin.register(SubmissionVersion)
class SubmissionVersionAdmin(admin.ModelAdmin):
    list_display = ("submission", "version_no", "original_name", "is_valid", "is_late", "parse_status", "submitted_at")
    list_filter = ("is_valid", "is_late", "parse_status")
    readonly_fields = ("sha256",)
