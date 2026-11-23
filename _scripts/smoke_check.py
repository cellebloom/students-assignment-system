
"""Week 7 delivery verification harness (NOT the T17 test suite, which is Week 8).

Runs the FR01-FR07 happy paths and the negative paths that the interface
baseline freezes, against a throwaway SQLite database in a temporary directory.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = tempfile.mkdtemp(prefix="week7-smoke-")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TMP, "smoke.sqlite3")
os.environ["MEDIA_ROOT"] = os.path.join(TMP, "media")
os.environ["DEBUG"] = "True"

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

call_command("migrate", verbosity=0, interactive=False)
call_command("seed_week7", verbosity=0)

from django.contrib.auth import get_user_model  # noqa: E402

from apps.assignments.models import Assignment, AssignmentRecipient  # noqa: E402
from apps.submissions.models import SubmissionVersion  # noqa: E402

User = get_user_model()
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    print(("PASS " if condition else "FAIL ") + name + ((" :: " + str(detail)) if detail and not condition else ""))


def api(client, method, path, payload=None, form=None):
    if form is not None:
        response = getattr(client, method)(path, form)
    elif payload is not None:
        response = getattr(client, method)(path, data=json.dumps(payload), content_type="application/json")
    else:
        response = getattr(client, method)(path)
    try:
        body = response.json()
    except Exception:
        body = {}
    return response.status_code, body


teacher = Client()
student = Client()
student2 = Client()

# --- FR01 authentication -------------------------------------------------
status, body = api(teacher, "post", "/api/v1/auth/login/", {"username": "teacher01", "password": "wrong-pass"})
check("FR01 wrong password -> 401 INVALID_CREDENTIALS",
      status == 401 and body.get("error", {}).get("code") == "INVALID_CREDENTIALS", (status, body))

status, body = api(teacher, "post", "/api/v1/auth/login/", {"username": "teacher01", "password": "Teacher#2026"})
check("FR01 login returns envelope with role", status == 200 and body.get("success") and body["data"]["role"] == "teacher", (status, body))

status, body = api(student, "post", "/api/v1/auth/login/", {"username": "student01", "password": "Student#2026"})
check("FR01 student login", status == 200 and body["data"]["role"] == "student", (status, body))
status, body = api(student2, "post", "/api/v1/auth/login/", {"username": "student02", "password": "Student#2026"})
check("FR01 second student login", status == 200, (status, body))

status, body = api(teacher, "get", "/api/v1/auth/me/")
check("FR01 me returns display_name and role", status == 200 and body["data"]["role"] == "teacher", (status, body))

# --- FR02 admin account management --------------------------------------
status, body = api(teacher, "get", "/api/v1/users/")
check("FR02 teacher cannot list accounts -> 403", status == 403 and body["error"]["code"] == "NO_PERMISSION", (status, body))

admin = User.objects.create_superuser(username="root01", password="Root#20260", email="root@example.com")
from apps.accounts.services import ensure_profile  # noqa: E402
from apps.accounts.models import UserRole  # noqa: E402

ensure_profile(admin, role=UserRole.ADMIN, display_name="系统管理员")
admin_client = Client()
status, body = api(admin_client, "post", "/api/v1/auth/login/", {"username": "root01", "password": "Root#20260"})
check("FR02 admin login", status == 200 and body["data"]["role"] == "admin", (status, body))

status, body = api(admin_client, "post", "/api/v1/users/",
                   {"username": "teacher02", "password": "Teacher#2026", "role": "teacher", "display_name": "王老师"})
check("FR02 admin creates account -> 201", status == 201 and body["data"]["role"] == "teacher", (status, body))

status, body = api(admin_client, "post", "/api/v1/users/",
                   {"username": "teacher02", "password": "Teacher#2026", "role": "teacher"})
check("FR02 duplicate username rejected", status == 400, (status, body))

status, body = api(admin_client, "get", "/api/v1/users/")
check("FR02 admin lists accounts with pagination",
      status == 200 and body["data"]["total"] >= 4 and "items" in body["data"], (status, body))

new_teacher = User.objects.get(username="teacher02")
status, body = api(admin_client, "patch", "/api/v1/users/%d/" % new_teacher.pk, {"is_active": False})
check("FR02 admin disables an account", status == 200 and body["data"]["is_active"] is False, (status, body))
status, body = api(admin_client, "patch", "/api/v1/users/%d/" % new_teacher.pk, {"is_active": True})
check("FR02 admin re-enables an account", status == 200 and body["data"]["is_active"] is True, (status, body))

# --- FR03 courses and members -------------------------------------------
status, body = api(teacher, "get", "/api/v1/courses/")
course_id = body["data"]["items"][0]["id"] if status == 200 and body["data"]["items"] else None
check("FR03 teacher sees own course", status == 200 and course_id is not None, (status, body))

status, body = api(student, "get", "/api/v1/courses/")
check("FR03 student sees enrolled course", status == 200 and len(body["data"]["items"]) == 1, (status, body))

status, body = api(teacher, "post", "/api/v1/courses/", {"code": "CS-2026-02", "name": "数据库原理", "semester": "2026秋"})
check("FR03 teacher creates course -> 201", status == 201, (status, body))

status, body = api(student, "post", "/api/v1/courses/", {"code": "CS-2026-03", "name": "X", "semester": "2026秋"})
check("FR03 student cannot create course -> 403", status == 403, (status, body))

status, body = api(admin_client, "post", "/api/v1/courses/", {"code": "CS-2026-04", "name": "Y", "semester": "2026秋"})
check("FR03 admin cannot create course -> 403", status == 403, (status, body))

status, body = api(teacher, "get", "/api/v1/courses/%d/members/" % course_id)
check("FR03 teacher lists members", status == 200 and body["data"]["total"] == 2, (status, body))

status, body = api(student, "get", "/api/v1/courses/%d/members/" % course_id)
check("FR03 student (member) can read member list", status == 200, (status, body))

outsider = User.objects.create_user(username="outsider01", password="Outsider#2026")
ensure_profile(outsider, role=UserRole.STUDENT, display_name="旁观者")
outsider_client = Client()
api(outsider_client, "post", "/api/v1/auth/login/", {"username": "outsider01", "password": "Outsider#2026"})
status, body = api(outsider_client, "get", "/api/v1/courses/%d/" % course_id)
check("FR03 non-member cannot read course -> 403/404", status in (403, 404), (status, body))

status, body = api(teacher, "post", "/api/v1/courses/%d/members/" % course_id, {"user_id": outsider.pk, "member_role": "student"})
check("FR03 teacher adds member", status == 201 and body["data"]["status"] == "active", (status, body))
status, body = api(teacher, "post", "/api/v1/courses/%d/members/" % course_id, {"user_id": outsider.pk, "member_role": "student"})
check("FR03 duplicate member -> 409 DUPLICATE_MEMBER", status == 409 and body["error"]["code"] == "DUPLICATE_MEMBER", (status, body))
status, body = api(teacher, "delete", "/api/v1/courses/%d/members/%d/" % (course_id, outsider.pk))
check("FR03 remove member keeps history (status=removed)", status == 200 and body["data"]["status"] == "removed", (status, body))

# --- FR04 assignment publish --------------------------------------------
deadline = "2027-01-15T12:00:00+08:00"
status, body = api(teacher, "post", "/api/v1/courses/%d/assignments/" % course_id,
                   {"title": "第一次作业", "description": "完成需求分析", "deadline": deadline,
                    "allowed_extensions": ["pdf", "docx"], "max_file_size_mb": 5})
assignment_id = body["data"]["id"] if status == 201 else None
check("FR04 teacher creates draft -> 201", status == 201 and body["data"]["status"] == "draft", (status, body))

status, body = api(teacher, "post", "/api/v1/courses/%d/assignments/" % course_id,
                   {"title": "过期作业", "deadline": "2020-01-01T00:00:00+08:00"})
check("FR04 past deadline rejected -> INVALID_DEADLINE",
      status == 400 and body["error"]["code"] == "INVALID_DEADLINE", (status, body))

status, body = api(student, "get", "/api/v1/courses/%d/assignments/" % course_id)
check("FR04 student does not see drafts", status == 200 and body["data"]["total"] == 0, (status, body))

status, body = api(student, "post", "/api/v1/assignments/%d/publish/" % assignment_id, {"confirm": True})
check("FR04 student cannot publish -> 403", status == 403, (status, body))

status, body = api(teacher, "post", "/api/v1/assignments/%d/publish/" % assignment_id, {"confirm": True})
check("FR04 publish creates recipient snapshot",
      status == 200 and body["data"]["recipient_count"] == 2 and body["data"]["status"] == "published", (status, body))
check("FR04 snapshot rows persisted",
      AssignmentRecipient.objects.filter(assignment_id=assignment_id).count() == 2)

status, body = api(teacher, "post", "/api/v1/assignments/%d/publish/" % assignment_id, {"confirm": True})
check("FR04 republish rejected -> INVALID_ASSIGNMENT_STATE",
      status == 400 and body["error"]["code"] == "INVALID_ASSIGNMENT_STATE", (status, body))

status, body = api(student, "get", "/api/v1/courses/%d/assignments/" % course_id)
check("FR04 student sees published assignment", status == 200 and body["data"]["total"] == 1, (status, body))

# --- FR05 upload a new version ------------------------------------------
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

upload = SimpleUploadedFile("report.pdf", b"%PDF-1.4 week7 smoke content", content_type="application/pdf")
status, body = api(student, "post", "/api/v1/assignments/%d/submissions/" % assignment_id, form={"file": upload})
check("FR05 student uploads version 1 -> 201",
      status == 201 and body["data"]["version_no"] == 1 and body["data"]["is_late"] is False, (status, body))
first_version_id = body["data"]["version_id"] if status == 201 else None

upload2 = SimpleUploadedFile("report_v2.pdf", b"%PDF-1.4 second revision", content_type="application/pdf")
status, body = api(student, "post", "/api/v1/assignments/%d/submissions/" % assignment_id, form={"file": upload2})
check("FR05 second upload increments to version 2", status == 201 and body["data"]["version_no"] == 2, (status, body))

bad = SimpleUploadedFile("malware.exe", b"MZbinary", content_type="application/octet-stream")
status, body = api(student, "post", "/api/v1/assignments/%d/submissions/" % assignment_id, form={"file": bad})
check("FR05 disallowed extension -> FILE_TYPE_NOT_ALLOWED",
      status == 400 and body["error"]["code"] == "FILE_TYPE_NOT_ALLOWED", (status, body))

big = SimpleUploadedFile("huge.pdf", b"0" * (6 * 1024 * 1024), content_type="application/pdf")
status, body = api(student, "post", "/api/v1/assignments/%d/submissions/" % assignment_id, form={"file": big})
check("FR05 oversize file -> FILE_TOO_LARGE", status == 413 and body["error"]["code"] == "FILE_TOO_LARGE", (status, body))

status, body = api(teacher, "post", "/api/v1/assignments/%d/submissions/" % assignment_id,
                   form={"file": SimpleUploadedFile("t.pdf", b"%PDF", content_type="application/pdf")})
check("FR05 teacher cannot submit -> 403", status == 403, (status, body))

status, body = api(outsider_client, "post", "/api/v1/assignments/%d/submissions/" % assignment_id,
                   form={"file": SimpleUploadedFile("o.pdf", b"%PDF", content_type="application/pdf")})
check("FR05 removed member cannot submit", status in (403, 400), (status, body))

check("FR05 no valid version created by failed uploads",
      SubmissionVersion.objects.filter(submission__assignment_id=assignment_id, is_valid=True).count() == 2)

status, body = api(student, "get", "/api/v1/assignments/%d/submissions/me/" % assignment_id)
check("FR05 my submission shows latest version",
      status == 200 and body["data"]["latest_version_no"] == 2 and body["data"]["status"] == "submitted", (status, body))

# --- FR06 history and download ------------------------------------------
submission_id = body["data"]["submission_id"]
status, body = api(student, "get", "/api/v1/submissions/%d/versions/" % submission_id)
check("FR06 owner lists versions", status == 200 and body["data"]["total"] == 2, (status, body))

status, body = api(teacher, "get", "/api/v1/submissions/%d/versions/" % submission_id)
check("FR06 course teacher lists versions", status == 200 and body["data"]["total"] == 2, (status, body))

status, body = api(student2, "get", "/api/v1/submissions/%d/versions/" % submission_id)
check("FR06 other student blocked -> 403", status == 403, (status, body))

download = student.get("/api/v1/versions/%d/download/" % first_version_id)
check("FR06 owner download returns attachment",
      download.status_code == 200 and "attachment" in download.get("Content-Disposition", ""), download.status_code)
check("FR06 download sets nosniff", download.get("X-Content-Type-Options") == "nosniff", download.headers)

blocked = student2.get("/api/v1/versions/%d/download/" % first_version_id)
check("FR06 cross-student download blocked", blocked.status_code == 403, blocked.status_code)

teacher_download = teacher.get("/api/v1/versions/%d/download/" % first_version_id)
check("FR06 teacher download allowed", teacher_download.status_code == 200, teacher_download.status_code)

# --- FR07 statistics -----------------------------------------------------
status, body = api(teacher, "get", "/api/v1/assignments/%d/submission-stats/" % assignment_id)
check("FR07 teacher reads stats",
      status == 200 and body["data"]["recipient_count"] == 2 and body["data"]["submitted_count"] == 1
      and body["data"]["not_submitted_count"] == 1 and body["data"]["version_count"] == 2, (status, body))

status, body = api(student, "get", "/api/v1/assignments/%d/submission-stats/" % assignment_id)
check("FR07 student blocked from stats -> 403", status == 403, (status, body))

# --- cross-cutting contract checks --------------------------------------
status, body = api(Client(), "get", "/api/v1/courses/")
check("CTRL anonymous request -> 401 envelope", status == 401 and body.get("success") is False, (status, body))
check("CTRL request_id present", bool(body.get("request_id")), body)

status, body = api(teacher, "get", "/api/v1/courses/999999/")
check("CTRL unknown course -> 404 NOT_FOUND", status == 404 and body["error"]["code"] == "NOT_FOUND", (status, body))

status, body = api(teacher, "get", "/api/v1/courses/?page_size=999")
check("CTRL page_size capped at 100", status == 200 and body["data"]["page_size"] == 100, (status, body))

from apps.audit.models import OperationLog  # noqa: E402

actions = set(OperationLog.objects.values_list("action", flat=True))
check("AUDIT operation log written", {"assignment.publish", "submission.create_version", "member.add"} <= actions, sorted(actions))
check("AUDIT no sensitive keys stored",
      not any(k in json.dumps([log for log in OperationLog.objects.values_list("detail", flat=True)])
              for k in ("password", "session_key", "extracted_text")))

failed = [name for name, ok, _ in RESULTS if not ok]
print("\n%d checks, %d passed, %d failed" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
if failed:
    print("FAILED:", failed)
sys.exit(1 if failed else 0)
