
"""Page-render verification for the Django Template layer (T13/T14/T15)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = tempfile.mkdtemp(prefix="week7-pages-")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TMP, "pages.sqlite3")
os.environ["MEDIA_ROOT"] = os.path.join(TMP, "media")
os.environ["DEBUG"] = "True"

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402

call_command("migrate", verbosity=0, interactive=False)
call_command("seed_week7", verbosity=0)

from apps.assignments.models import Assignment  # noqa: E402
from apps.assignments.services import publish_assignment  # noqa: E402
from apps.courses.models import Course  # noqa: E402
from django.utils import timezone  # noqa: E402
from datetime import timedelta  # noqa: E402

course = Course.objects.get(code="CS-2026-01")
assignment = Assignment.objects.create(
    course=course,
    title="第7周页面验证作业",
    description="用于验证模板渲染",
    deadline=timezone.now() + timedelta(days=7),
    created_by=course.teacher,
)

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " :: " + str(detail)[:400]))


anon = Client()
response = anon.get("/login/")
check("PAGE /login/ renders", response.status_code == 200, response.status_code)
html = response.content.decode("utf-8")
check("PAGE login page has csrf meta", 'name="csrf-token"' in html)
check("PAGE login page loads vendored jquery", "vendor/jquery.min.js" in html)

response = anon.get("/courses/")
check("PAGE anonymous /courses/ redirects to login", response.status_code == 302 and "/login/" in response["Location"], response.get("Location"))

student = Client()
student.post("/api/v1/auth/login/", {"username": "student01", "password": "Student#2026"}, content_type="application/json")
response = student.get("/courses/")
check("PAGE student course list renders", response.status_code == 200, response.status_code)
body = response.content.decode("utf-8")
check("PAGE course list shows seeded course", "CS-2026-01" in body)
check("PAGE student has no create-course entry", "btn-new-course" not in body and "course-modal" not in body)

response = student.get("/courses/%d/" % course.pk)
body = response.content.decode("utf-8")
check("PAGE course detail renders", response.status_code == 200, response.status_code)
check("PAGE course detail hides teacher actions", "btn-new-assignment" not in body)

response = student.get("/assignments/%d/" % assignment.pk)
check("PAGE student cannot read draft assignment", response.status_code in (403, 404), response.status_code)
response = student.get("/api/v1/assignments/%d/" % assignment.pk)
check("API student cannot read draft assignment", response.status_code in (403, 404), response.status_code)
publish_assignment(actor=course.teacher, assignment=assignment)

response = student.get("/assignments/%d/" % assignment.pk)
body = response.content.decode("utf-8")
check("PAGE assignment detail renders for student", response.status_code == 200, response.status_code)
check("PAGE assignment page has upload form", 'id="upload-form"' in body)
check("PAGE student upload uses clear label", ">上传作业</button>" in body and "上传新版本" not in body)
check("PAGE assignment page has version table", 'id="version-rows"' in body)

teacher = Client()
teacher.post("/api/v1/auth/login/", {"username": "teacher01", "password": "Teacher#2026"}, content_type="application/json")
response = teacher.get("/courses/")
body = response.content.decode("utf-8")
check("PAGE teacher course list renders", response.status_code == 200, response.status_code)
check("PAGE teacher sees create-course entry", 'id="btn-new-course"' in body and 'id="course-modal"' in body)
check("PAGE course list loads course_list.js", "js/course_list.js" in body)
check(
    "PAGE semester is a select of year+season",
    'id="new-course-semester"' in body
    and '<select class="form-select" id="new-course-semester"' in body
    and '<option value="2026秋"' in body
    and '<option value="2027春"' in body
    and '<option value="2027秋"' in body,
)

response = teacher.get("/courses/%d/" % course.pk)
body = response.content.decode("utf-8")
check("PAGE teacher sees new-assignment button", "btn-new-assignment" in body)
check("PAGE teacher can attach assignment file", 'id="new-attachment"' in body)

response = teacher.get("/assignments/%d/" % assignment.pk)
body = response.content.decode("utf-8")
check("PAGE teacher assignment page shows stats", 'id="stats-body"' in body)
check("PAGE teacher assignment page shows student submissions", 'id="submission-rows"' in body)
check("PAGE teacher assignment page hides upload form", 'id="upload-form"' not in body)

static_checks = {
    "static/vendor/bootstrap.min.css": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "vendor", "bootstrap.min.css"),
    "static/vendor/bootstrap.bundle.min.js": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "vendor", "bootstrap.bundle.min.js"),
    "static/vendor/jquery.min.js": os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "vendor", "jquery.min.js"),
}
for label, path in static_checks.items():
    check("ASSET %s present" % label, os.path.exists(path) and os.path.getsize(path) > 1000)

failed = [name for name, ok, _ in results if not ok]
print("\n%d page checks, %d passed, %d failed" % (len(results), len(results) - len(failed), len(failed)))
if failed:
    print("FAILED:", failed)
sys.exit(1 if failed else 0)
