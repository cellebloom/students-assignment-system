"""Build an isolated local browser fixture without changing the user's database."""
from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "qa" / "assignment_workflow"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.dev"
os.environ["DATABASE_URL"] = "sqlite:///" + str(OUT / "browser.sqlite3")
os.environ["MEDIA_ROOT"] = str(OUT / "media")

import django  # noqa: E402

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.utils import timezone  # noqa: E402

from apps.assignments.models import Assignment  # noqa: E402
from apps.assignments.services import publish_assignment  # noqa: E402
from apps.courses.models import Course  # noqa: E402
from apps.submissions.models import SubmissionVersion  # noqa: E402
from apps.submissions.services import submit_version  # noqa: E402

call_command("migrate", verbosity=0, interactive=False)
call_command("seed_week7", verbosity=0)

teacher = get_user_model().objects.get(username="teacher01")
student = get_user_model().objects.get(username="student01")
course = Course.objects.get(code="CS-2026-01")
title = "作业功能验收（文字与附件）"
requirements = "请阅读附件中的题目，完成数据库事务分析，上传 TXT、PDF 或 DOCX 文件。\n请说明事务的一致性与隔离性。"
(OUT / "assignment_requirements.txt").write_text(requirements, encoding="utf-8")
(OUT / "student_answer.txt").write_text("数据库事务保证一致性，隔离级别控制并发读写。", encoding="utf-8")

assignment = Assignment.objects.filter(course=course, title=title).first()
if assignment is None:
    client = Client()
    client.force_login(teacher)
    response = client.post(
        f"/api/v1/courses/{course.pk}/assignments/",
        {
            "title": title,
            "description": "请完成附件中的题目。\n允许重新提交，教师可以查看全部提交历史。",
            "deadline": (timezone.now() + timedelta(days=7)).isoformat(),
            "allow_resubmit": "true",
            "allowed_extensions": ["txt", "pdf", "docx"],
            "attachment": SimpleUploadedFile("作业题目.txt", requirements.encode(), content_type="text/plain"),
        },
    )
    if response.status_code != 201:
        raise RuntimeError(f"Fixture creation failed: {response.status_code} {response.content!r}")
    assignment = Assignment.objects.get(pk=response.json()["data"]["id"])
    publish_assignment(actor=teacher, assignment=assignment)

for version_no in (1, 2):
    if not SubmissionVersion.objects.filter(
        submission__assignment=assignment, submission__student=student, version_no=version_no
    ).exists():
        submit_version(
            user=student,
            assignment=assignment,
            uploaded_file=SimpleUploadedFile(
                f"张三作业_v{version_no}.txt",
                f"数据库事务保证一致性。第{version_no}次提交，增加对隔离性的分析。".encode(),
                content_type="text/plain",
            ),
        )

manifest = {
    "database_url": os.environ["DATABASE_URL"],
    "media_root": os.environ["MEDIA_ROOT"],
    "course_url": f"http://127.0.0.1:8765/courses/{course.pk}/",
    "assignment_url": f"http://127.0.0.1:8765/assignments/{assignment.pk}/",
    "teacher": "teacher01 / Teacher#2026",
    "student": "student01 / Student#2026",
    "attachment_sample": str(OUT / "assignment_requirements.txt"),
    "submission_sample": str(OUT / "student_answer.txt"),
}
(OUT / "browser_fixture.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(manifest, ensure_ascii=True, indent=2))
