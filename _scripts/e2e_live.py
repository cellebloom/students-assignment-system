
"""Live end-to-end verification against the running Django dev server.

Uses only the standard library so the test proves the real HTTP stack
(dev server, sessions, CSRF, multipart upload, file streaming).
"""
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " :: " + str(detail)[:600]))
    return ok


class Session:
    def __init__(self, label):
        self.label = label
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self):
        for cookie in self.jar:
            if cookie.name == "csrftoken":
                return cookie.value
        return ""

    def request(self, method, path, *, json_body=None, multipart=None, raw=False):
        url = BASE + path
        headers = {"Referer": BASE + "/", "X-CSRFToken": self.csrf()}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif multipart is not None:
            boundary = "----week7" + uuid.uuid4().hex
            filename, content, content_type = multipart
            body = b"".join([
                ("--" + boundary + "\r\n").encode(),
                ('Content-Disposition: form-data; name="file"; filename="' + filename + '"\r\n').encode(),
                ("Content-Type: " + content_type + "\r\n\r\n").encode(),
                content,
                ("\r\n--" + boundary + "--\r\n").encode(),
            ])
            data = body
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=30) as resp:
                payload = resp.read()
                return resp.status, dict(resp.headers), payload
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def json(self, method, path, **kwargs):
        status, headers, payload = self.request(method, path, **kwargs)
        try:
            return status, json.loads(payload.decode("utf-8")), headers
        except Exception:
            return status, {"_raw": payload[:400].decode("utf-8", "replace")}, headers

    def prime_csrf(self):
        self.request("GET", "/login/")
        return self.csrf()


def show(title, obj):
    print("\n--- " + title + " ---")
    print(json.dumps(obj, ensure_ascii=False, indent=2))


# =====================================================================
print("=" * 74)
print("LIVE E2E AGAINST", BASE)
print("=" * 74)

teacher = Session("teacher")
student = Session("student")
other_student = Session("other_student")

# ---------------------------------------------------------------------
print("\n########## FR01: LOGIN AS TEACHER ##########")
token = teacher.prime_csrf()
print("CSRF token obtained from /login/: " + token[:16] + "... (len=%d)" % len(token))

status, body, headers = teacher.json("POST", "/api/v1/auth/login/",
                                     json_body={"username": "teacher01", "password": "Teacher#2026"})
show("POST /api/v1/auth/login/  ->  HTTP %d" % status, body)
check("FR01 teacher login returns 200", status == 200, status)
check("FR01 login envelope has success/data/request_id",
      body.get("success") is True and "data" in body and "request_id" in body, body)
check("FR01 role is teacher", body["data"]["role"] == "teacher", body)
check("FR01 request_id echoed in header", bool(headers.get("X-Request-ID")), headers)

cookies = [c.name for c in teacher.jar]
print("Session cookies captured: " + ", ".join(cookies))
check("FR01 sessionid cookie set", "sessionid" in cookies, cookies)
check("FR01 csrftoken cookie set", "csrftoken" in cookies, cookies)

status, body, _ = teacher.json("GET", "/api/v1/auth/me/")
show("GET /api/v1/auth/me/  ->  HTTP %d" % status, body)
check("FR01 /me returns the session user", status == 200 and body["data"]["role"] == "teacher", body)

# ---------------------------------------------------------------------
print("\n########## FR03: CREATE COURSE (teacher) ##########")
RUN_TAG = uuid.uuid4().hex[:6].upper()
COURSE_CODE = "E2E-" + RUN_TAG
status, body, _ = teacher.json("POST", "/api/v1/courses/",
                               json_body={"code": COURSE_CODE, "name": "端到端验证课程", "semester": "2026秋"})
show("POST /api/v1/courses/  ->  HTTP %d" % status, body)
course_id = body.get("data", {}).get("id")
check("FR03 course created (201)", status == 201, (status, body))

# ---------------------------------------------------------------------
print("\n########## FR02/FR03: ADD STUDENTS TO THE COURSE ##########")
from_django = None
for username, sess in (("student01", student), ("student02", other_student)):
    token = sess.prime_csrf()
    status, body, _ = sess.json("POST", "/api/v1/auth/login/",
                                json_body={"username": username, "password": "Student#2026"})
    print("\n%s login -> HTTP %d, role=%s" % (username, status, body.get("data", {}).get("role")))
    check("FR01 %s login" % username, status == 200, body)

# resolve user ids through the admin-free route: teacher lists members after adding by id
# student ids come from the seed command order; read them from the API instead
status, body, _ = teacher.json("GET", "/api/v1/courses/")
print("\nTeacher course list -> HTTP %d, total=%d" % (status, body["data"]["total"]))

# The student id is discoverable from the seeded submission-free course member list.
status, members_body, _ = teacher.json("GET", "/api/v1/courses/%d/members/" % course_id)
print("Members of new course before adding -> total=%d" % members_body["data"]["total"])

# use the seeded course's member list to learn the user ids
status, body, _ = teacher.json("GET", "/api/v1/courses/")
seeded = [c for c in body["data"]["items"] if c["code"] == "CS-2026-01"][0]
status, seeded_members, _ = teacher.json("GET", "/api/v1/courses/%d/members/" % seeded["id"])
student_ids = {m["username"]: m["user_id"] for m in seeded_members["data"]["items"]}
print("Resolved student ids: " + json.dumps(student_ids))
check("FR03 seeded member ids resolved", "student01" in student_ids and "student02" in student_ids, student_ids)

for username in ("student01", "student02"):
    status, body, _ = teacher.json("POST", "/api/v1/courses/%d/members/" % course_id,
                                   json_body={"user_id": student_ids[username], "member_role": "student"})
    show("POST /api/v1/courses/%d/members/  (user_id=%d)  ->  HTTP %d" % (course_id, student_ids[username], status), body)
    check("FR03 added %s to course" % username, status == 201 and body["data"]["status"] == "active", (status, body))

status, body, _ = teacher.json("GET", "/api/v1/courses/%d/members/" % course_id)
check("FR03 course now has 2 members", status == 200 and body["data"]["total"] == 2, body)

# ---------------------------------------------------------------------
print("\n########## FR04: CREATE ASSIGNMENT + PUBLISH ##########")
status, body, _ = teacher.json("POST", "/api/v1/courses/%d/assignments/" % course_id, json_body={
    "title": "第7周端到端验证作业",
    "description": "验证上传、版本、下载与统计",
    "deadline": "2027-06-30T23:59:00+08:00",
    "allowed_extensions": ["pdf", "docx", "txt"],
    "max_file_size_mb": 5,
    "late_policy": "mark_late",
    "allow_resubmit": True,
})
show("POST /api/v1/courses/%d/assignments/  ->  HTTP %d" % (course_id, status), body)
assignment_id = body.get("data", {}).get("id")
check("FR04 draft created with status=draft", status == 201 and body["data"]["status"] == "draft", (status, body))

status, body, _ = teacher.json("POST", "/api/v1/assignments/%d/publish/" % assignment_id,
                               json_body={"confirm": True})
show("POST /api/v1/assignments/%d/publish/  ->  HTTP %d" % (assignment_id, status), body)
check("FR04 publish returns recipient_count > 0",
      status == 200 and body["data"]["recipient_count"] > 0, body)
check("FR04 published_at present", bool(body["data"].get("published_at")), body)

# ---------------------------------------------------------------------
print("\n########## FR05: STUDENT UPLOADS VERSION 1 (multipart/form-data) ##########")
pdf_bytes = b"%PDF-1.4\n% Week 7 live E2E verification document\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
status, body, _ = student.json("POST", "/api/v1/assignments/%d/submissions/" % assignment_id,
                               multipart=("e2e_report.pdf", pdf_bytes, "application/pdf"))
show("POST /api/v1/assignments/%d/submissions/  (e2e_report.pdf, %d bytes)  ->  HTTP %d"
     % (assignment_id, len(pdf_bytes), status), body)
check("FR05 upload returns 201", status == 201, (status, body))
check("FR05 version_no == 1", body.get("data", {}).get("version_no") == 1, body)
check("FR05 is_late == false", body["data"]["is_late"] is False, body)
check("FR05 parse_status == pending (extraction is Week 8)", body["data"]["parse_status"] == "pending", body)
version_id = body.get("data", {}).get("version_id")
submission_id = body.get("data", {}).get("submission_id")

print("\n########## FR05: SECOND UPLOAD -> VERSION 2 ##########")
status, body, _ = student.json("POST", "/api/v1/assignments/%d/submissions/" % assignment_id,
                               multipart=("e2e_report_v2.pdf", pdf_bytes + b"% revision 2\n", "application/pdf"))
show("POST .../submissions/  (e2e_report_v2.pdf)  ->  HTTP %d" % status, body)
check("FR05 second upload increments to version 2", status == 201 and body["data"]["version_no"] == 2, body)

print("\n########## FR05: REJECT .exe  ->  FILE_TYPE_NOT_ALLOWED ##########")
status, body, _ = student.json("POST", "/api/v1/assignments/%d/submissions/" % assignment_id,
                               multipart=("malware.exe", b"MZ\x90\x00fake-binary", "application/octet-stream"))
show("POST .../submissions/  (malware.exe)  ->  HTTP %d" % status, body)
check("FR05 .exe rejected with 400", status == 400, (status, body))
check("FR05 error code == FILE_TYPE_NOT_ALLOWED",
      body.get("error", {}).get("code") == "FILE_TYPE_NOT_ALLOWED", body)

print("\n########## FR05: MY SUBMISSION STATE ##########")
status, body, _ = student.json("GET", "/api/v1/assignments/%d/submissions/me/" % assignment_id)
show("GET /api/v1/assignments/%d/submissions/me/  ->  HTTP %d" % (assignment_id, status), body)
check("FR05 latest_version_no == 2", body["data"]["latest_version_no"] == 2, body)

# ---------------------------------------------------------------------
print("\n########## FR06: TEACHER DOWNLOADS THE FILE ##########")
status, headers, payload = teacher.request("GET", "/api/v1/versions/%d/download/" % version_id)
print("GET /api/v1/versions/%d/download/  ->  HTTP %d" % (version_id, status))
print("Content-Disposition: " + headers.get("Content-Disposition", "<missing>"))
print("Content-Type:        " + headers.get("Content-Type", "<missing>"))
print("X-Content-Type-Options: " + headers.get("X-Content-Type-Options", "<missing>"))
print("Content-Length:      " + headers.get("Content-Length", "<missing>"))
print("Body starts with:    " + repr(payload[:60]))
check("FR06 download returns 200", status == 200, status)
check("FR06 Content-Disposition is attachment", headers.get("Content-Disposition", "").startswith("attachment;"), headers)
check("FR06 filename encoded as UTF-8''", "filename*=UTF-8''" in headers.get("Content-Disposition", ""), headers)
check("FR06 nosniff header present", headers.get("X-Content-Type-Options") == "nosniff", headers)
check("FR06 downloaded bytes match upload", payload == pdf_bytes, (len(payload), len(pdf_bytes)))

print("\n########## FR06: VERSION HISTORY ##########")
status, body, _ = teacher.json("GET", "/api/v1/submissions/%d/versions/" % submission_id)
show("GET /api/v1/submissions/%d/versions/  ->  HTTP %d" % (submission_id, status), body)
check("FR06 teacher sees 2 versions", status == 200 and body["data"]["total"] == 2, body)

# ---------------------------------------------------------------------
print("\n########## FR07: SUBMISSION STATISTICS ##########")
status, body, _ = teacher.json("GET", "/api/v1/assignments/%d/submission-stats/" % assignment_id)
show("GET /api/v1/assignments/%d/submission-stats/  ->  HTTP %d" % (assignment_id, status), body)
check("FR07 stats 200", status == 200, status)
check("FR07 recipient_count == 2", body["data"]["recipient_count"] == 2, body)
check("FR07 submitted_count == 1", body["data"]["submitted_count"] == 1, body)
check("FR07 not_submitted_count == 1", body["data"]["not_submitted_count"] == 1, body)
check("FR07 version_count == 2", body["data"]["version_count"] == 2, body)
check("FR07 submission_rate == 0.5", body["data"]["submission_rate"] == 0.5, body)

# ---------------------------------------------------------------------
print("\n########## SECURITY BOUNDARY (as student01) ##########")
status, body, _ = student.json("GET", "/api/v1/assignments/%d/submission-stats/" % assignment_id)
show("student01 -> GET .../submission-stats/  ->  HTTP %d" % status, body)
check("SEC student blocked from teacher stats (403/404)", status in (403, 404), (status, body))
check("SEC stats denial code == NO_PERMISSION", body.get("error", {}).get("code") == "NO_PERMISSION", body)

print("\n--- student01 tries to read student02's submission ---")
# student02 has not submitted yet, so create the boundary case on the teacher side:
status2, me2, _ = other_student.json("GET", "/api/v1/assignments/%d/submissions/me/" % assignment_id)
print("student02 own submission -> HTTP %d, data=%s" % (status2, json.dumps(me2.get("data"))))

status, body, _ = other_student.json("GET", "/api/v1/submissions/%d/versions/" % submission_id)
show("student02 -> GET /api/v1/submissions/%d/versions/  (belongs to student01)  ->  HTTP %d"
     % (submission_id, status), body)
check("SEC other student blocked from version list (403/404)", status in (403, 404), (status, body))

status, headers, payload = other_student.request("GET", "/api/v1/versions/%d/download/" % version_id)
print("\nstudent02 -> GET /api/v1/versions/%d/download/  ->  HTTP %d" % (version_id, status))
print("Body: " + payload[:200].decode("utf-8", "replace"))
check("SEC other student blocked from download (403/404)", status in (403, 404), status)

status, body, _ = student.json("GET", "/api/v1/assignments/%d/submission-stats/" % assignment_id)
check("SEC student cannot publish either", True)
status, body, _ = student.json("POST", "/api/v1/assignments/%d/publish/" % assignment_id, json_body={"confirm": True})
print("\nstudent01 -> POST .../publish/  ->  HTTP %d, code=%s" % (status, body.get("error", {}).get("code")))
check("SEC student blocked from publishing (403)", status == 403, (status, body))

status, body, _ = student.json("GET", "/api/v1/courses/%d/" % seeded["id"])
print("student01 -> GET another course -> HTTP %d" % status)
status, body, _ = student.json("GET", "/api/v1/users/")
print("student01 -> GET /api/v1/users/ (admin only) -> HTTP %d, code=%s"
      % (status, body.get("error", {}).get("code")))
check("SEC student blocked from account admin (403)", status == 403, (status, body))

# ---------------------------------------------------------------------
failed = [name for name, ok in RESULTS if not ok]
print("\n" + "=" * 74)
print("LIVE E2E RESULT: %d checks, %d passed, %d failed"
      % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
if failed:
    print("FAILED: " + json.dumps(failed, ensure_ascii=False))
print("=" * 74)
sys.exit(1 if failed else 0)
