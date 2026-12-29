from itertools import islice

from django.db import migrations
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone


def backfill_recipients(apps, schema_editor):
    database = schema_editor.connection.alias
    recipients = apps.get_model("assignments", "AssignmentRecipient").objects.using(database)
    submissions = apps.get_model("submissions", "Submission").objects.using(database)
    assignments = apps.get_model("assignments", "Assignment").objects.using(database)
    members = apps.get_model("courses", "CourseMember").objects.using(database)

    existing = recipients.filter(assignment_id=OuterRef("assignment_id"), student_id=OuterRef("student_id"))
    missing_submissions = submissions.filter(latest_version_no__isnull=False).filter(~Exists(existing))
    submitted_pairs = missing_submissions.values_list("assignment_id", "student_id").iterator()
    while batch := list(islice(submitted_pairs, 500)):
        recipients.bulk_create(
            [recipients.model(assignment_id=assignment_id, student_id=student_id) for assignment_id, student_id in batch],
            ignore_conflicts=True,
        )

    open_assignments = assignments.filter(status="published").filter(
        Q(deadline__gte=timezone.now()) | Q(late_policy__in=["allow", "mark_late"]),
    )
    for assignment_id, course_id in open_assignments.values_list("pk", "course_id").iterator():
        enrolled = members.filter(course_id=course_id, status="active", member_role="student")
        recorded = recipients.filter(assignment_id=assignment_id).values("student_id")
        student_ids = enrolled.exclude(user_id__in=recorded).values_list("user_id", flat=True).iterator()
        while batch := list(islice(student_ids, 500)):
            recipients.bulk_create(
                [recipients.model(assignment_id=assignment_id, student_id=student_id) for student_id in batch],
                ignore_conflicts=True,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("assignments", "0003_assignment_exact_match_treatment"),
        ("courses", "0005_course_join"),
        ("submissions", "0001_initial"),
    ]

    operations = [migrations.RunPython(backfill_recipients, migrations.RunPython.noop)]
