"""Repeatable development seed for Week 7 (CM §6: initialise roles and required data).

Refuses to run when DEBUG is off so it can never touch a production database.
"""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import UserRole
from apps.accounts.services import ensure_profile
from apps.courses.models import Course, CourseMember, MemberRole
from apps.courses.services import add_member

User = get_user_model()

DEMO_USERS = [
    ("teacher01", UserRole.TEACHER, "李老师", "Teacher#2026"),
    ("student01", UserRole.STUDENT, "张三", "Student#2026"),
    ("student02", UserRole.STUDENT, "李四", "Student#2026"),
]


class Command(BaseCommand):
    help = "Create the Week 7 development accounts, one course and its members."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_week7 only runs with DEBUG enabled (development environment).")

        created = []
        users = {}
        for username, role, display_name, password in DEMO_USERS:
            user, was_created = User.objects.get_or_create(username=username, defaults={"is_active": True})
            if was_created:
                user.set_password(password)
                user.save(update_fields=["password"])
                created.append(username)
            ensure_profile(user, role=role, display_name=display_name)
            users[username] = user

        teacher = users["teacher01"]
        course, course_created = Course.objects.get_or_create(
            code="CS-2026-01",
            defaults={"name": "软件工程实践", "semester": "2026秋", "teacher": teacher},
        )
        if course_created:
            created.append(f"course:{course.code}")

        for username in ("student01", "student02"):
            member_exists = CourseMember.objects.filter(course=course, user=users[username]).exists()
            if not member_exists:
                add_member(actor=teacher, course=course, user=users[username], member_role=MemberRole.STUDENT)
                created.append(f"member:{username}")

        self.stdout.write(self.style.SUCCESS("Week 7 seed finished."))
        self.stdout.write("created: " + (", ".join(created) if created else "nothing new"))
        self.stdout.write("accounts: teacher01 / student01 / student02 (passwords in the command source)")
