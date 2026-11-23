from django.contrib import admin

from .models import Assignment, AssignmentRecipient


class AssignmentRecipientInline(admin.TabularInline):
    model = AssignmentRecipient
    extra = 0
    readonly_fields = ("assigned_at",)


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "status", "deadline", "late_policy", "created_by")
    list_filter = ("status", "late_policy", "course")
    search_fields = ("title",)
    readonly_fields = ("attachment", "attachment_name", "attachment_size")
    inlines = [AssignmentRecipientInline]
