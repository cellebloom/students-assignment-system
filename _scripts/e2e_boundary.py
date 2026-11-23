
"""Supplementary cross-course boundary proof (course the student is NOT enrolled in)."""
import http.cookiejar, json, os, sys, urllib.error, urllib.request

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else " :: " + str(detail)[:500]))


class Session:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def csrf(self):
        for c in self.jar:
            if c.name == "csrftoken":
                return c.value
        return ""

    def call(self, method, path, body=None):
        headers = {"Referer": BASE + "/", "X-CSRFToken": self.csrf()}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=30) as r:
                raw = r.read().decode("utf-8", "replace")
                try:
                    return r.status, json.loads(raw)
                except Exception:
                    return r.status, {"_html_len": len(raw)}
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode())
            except Exception:
                return e.code, {}


teacher, student = Session(), Session()
teacher.call("GET", "/login/"); student.call("GET", "/login/")
teacher.call("POST", "/api/v1/auth/login/", {"username": "teacher01", "password": "Teacher#2026"})
student.call("POST", "/api/v1/auth/login/", {"username": "student01", "password": "Student#2026"})

import uuid
PRIVATE_CODE = "PRIVATE-" + uuid.uuid4().hex[:6].upper()
status, body = teacher.call("POST", "/api/v1/courses/",
                            {"code": PRIVATE_CODE, "name": "学生未选课程", "semester": "2026秋"})
private_id = body["data"]["id"]
print("teacher created private course id=%d -> HTTP %d" % (private_id, status))

print("\n--- student01 (NOT enrolled) -> GET /api/v1/courses/%d/ ---" % private_id)
status, body = student.call("GET", "/api/v1/courses/%d/" % private_id)
print("HTTP %d\n%s" % (status, json.dumps(body, ensure_ascii=False, indent=2)))
check("SEC non-member course read blocked (403/404)", status in (403, 404), (status, body))

print("\n--- student01 -> GET /api/v1/courses/%d/members/ ---" % private_id)
status, body = student.call("GET", "/api/v1/courses/%d/members/" % private_id)
print("HTTP %d, code=%s" % (status, body.get("error", {}).get("code")))
check("SEC non-member member-list blocked (403/404)", status in (403, 404), (status, body))

print("\n--- student01 -> GET /api/v1/courses/%d/assignments/ ---" % private_id)
status, body = student.call("GET", "/api/v1/courses/%d/assignments/" % private_id)
print("HTTP %d, code=%s" % (status, body.get("error", {}).get("code")))
check("SEC non-member assignment-list blocked (403/404)", status in (403, 404), (status, body))

print("\n--- student01 -> POST /api/v1/courses/%d/members/ (self-enrol attempt) ---" % private_id)
status, body = student.call("POST", "/api/v1/courses/%d/members/" % private_id, {"user_id": 2, "member_role": "student"})
print("HTTP %d, code=%s" % (status, body.get("error", {}).get("code")))
check("SEC student cannot self-enrol (403)", status == 403, (status, body))

print("\n--- student01 course list must NOT contain the private course ---")
status, body = student.call("GET", "/api/v1/courses/")
codes = [c["code"] for c in body["data"]["items"]]
print("visible courses: %s" % codes)
check("SEC private course hidden from list", PRIVATE_CODE not in codes, codes)

failed = [n for n, ok in RESULTS if not ok]
print("\nBOUNDARY RESULT: %d checks, %d passed, %d failed" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
sys.exit(1 if failed else 0)
