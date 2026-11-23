from django.contrib import admin

from .models import Course, CourseMember


class CourseMemberInline(admin.TabularInline):
    model = CourseMember
    extra = 0


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "semester", "teacher", "status", "created_at")
    list_filter = ("status", "semester")
    search_fields = ("code", "name")
    inlines = [CourseMemberInline]
