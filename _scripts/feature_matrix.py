"""全功能走查：按业务流程逐项验证真实 HTTP 行为。

与已有脚本的分工：
- ``smoke_check.py``    —— Django 测试客户端，覆盖第7周接口契约
- ``e2e_live.py``       —— 真实 HTTP，覆盖上传→查重→报告主链路
- ``e2e_boundary.py``   —— 真实 HTTP，覆盖越权与边界
- 本脚本              —— 真实 HTTP，按「角色 × 功能」矩阵逐项点名验证

前置条件（脚本会自行满足，不修改业务代码）：
1. 种子数据只有 teacher01/student01/student02，**没有 admin 账号**。
   ``/api/v1/users/`` 是管理员专属（``IsAdminRole``），教师查不到账号列表，
   因此加成员时必须直接用数据库里的 user_id。脚本先用 Django ORM 读取
   ID 写入临时 JSON（只读，不写业务数据），再驱动真实 HTTP。
2. 发布作业要求 ``confirm=true``（``apps/assignments/serializers.py:41-45``）。
3. 查重 ``Run`` 视图内部已调用 ``ensure_course_teacher``，学生请求得 403。

用法：``$env:E2E_BASE = "http://127.0.0.1:8080"; python _scripts/feature_matrix.py``
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
RESULTS: list[tuple[str, bool]] = []


def check(name: str, ok, detail="") -> bool:
    RESULTS.append((name, bool(ok)))
    mark = "PASS" if ok else "FAIL"
    print("%s %s%s" % (mark, name, "" if ok else " :: " + str(detail)[:500]))
    return bool(ok)


def section(title: str) -> None:
    print("\n" + "=" * 74)
    print(title)
    print("=" * 74)


def load_user_ids() -> dict[str, int]:
    """用 Django ORM 只读查询账号 ID。

    这不是绕过接口测业务逻辑，而是补齐「教师无权列出账号」这一真实约束下
    的测试前置数据。被测的成员添加接口本身仍然走真实 HTTP。
    """
    script = (
        "import json;"
        "from django.contrib.auth import get_user_model;"
        "U=get_user_model();"
        "print(json.dumps({u.username: u.pk for u in U.objects.all()}))"
    )
    out = subprocess.run(
        [sys.executable, "manage.py", "shell", "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    for line in reversed(out.stdout.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            return json.loads(line)
    raise RuntimeError("无法读取账号 ID：%s / %s" % (out.stdout[-400:], out.stderr[-400:]))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止自动跟随 302。

    ``urllib`` 默认会跟随重定向，导致「未登录访问 /courses/ 应 302」被
    悄悄变成「登录页 200」，测不出真实跳转。
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Session:
    """一个独立的浏览器会话：自带 cookie jar，用于模拟不同角色。"""

    def __init__(self, label: str, follow_redirects: bool = True) -> None:
        self.label = label
        self.jar = http.cookiejar.CookieJar()
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)]
        if not follow_redirects:
            handlers.append(_NoRedirect())
        self.opener = urllib.request.build_opener(*handlers)

    def csrf(self) -> str:
        for cookie in self.jar:
            if cookie.name == "csrftoken":
                return cookie.value
        return ""

    def request(self, method, path, *, json_body=None, multipart=None, raw=False):
        url = BASE + path
        headers = {"Referer": BASE + "/", "X-CSRFToken": self.csrf()}
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        elif multipart is not None:
            boundary = "----matrix" + uuid.uuid4().hex
            body = io.BytesIO()
            for field, value in multipart.get("fields", {}).items():
                body.write(("--%s\r\n" % boundary).encode())
                body.write(('Content-Disposition: form-data; name="%s"\r\n\r\n' % field).encode())
                body.write(str(value).encode("utf-8") + b"\r\n")
            filename, content = multipart["file"]
            body.write(("--%s\r\n" % boundary).encode())
            body.write(
                ('Content-Disposition: form-data; name="file"; filename="%s"\r\n' % filename).encode("utf-8")
            )
            body.write(b"Content-Type: application/octet-stream\r\n\r\n")
            body.write(content + b"\r\n")
            body.write(("--%s--\r\n" % boundary).encode())
            data = body.getvalue()
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request) as response:
                payload = response.read()
                if raw:
                    return response.status, payload, dict(response.headers)
                return response.status, json.loads(payload.decode("utf-8")), dict(response.headers)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            if raw:
                return exc.code, payload, dict(exc.headers)
            try:
                return exc.code, json.loads(payload.decode("utf-8")), dict(exc.headers)
            except json.JSONDecodeError:
                return exc.code, {}, dict(exc.headers)

    def login(self, username: str, password: str):
        self.request("GET", "/login/", raw=True)
        status, body, _ = self.request(
            "POST", "/api/v1/auth/login/", json_body={"username": username, "password": password}
        )
        return status, body

    def page(self, path: str):
        status, payload, headers = self.request("GET", path, raw=True)
        return status, payload.decode("utf-8", errors="replace"), headers


def main() -> int:
    suffix = uuid.uuid4().hex[:6].upper()
    ids = load_user_ids()

    # ---------------------------------------------------------------- 账号
    section("1. 认证与账号（FR01）")
    teacher = Session("teacher")
    status, body = teacher.login("teacher01", "Teacher#2026")
    check("LOGIN teacher01 -> 200", status == 200, status)
    check("LOGIN returns role=teacher", body.get("data", {}).get("role") == "teacher", body)

    student = Session("student")
    status, body = student.login("student01", "Student#2026")
    check("LOGIN student01 -> 200", status == 200, status)
    check("LOGIN returns role=student", body.get("data", {}).get("role") == "student", body)

    status, body = student.login("student01", "wrong-password")
    check("LOGIN wrong password -> 400/401", status in (400, 401), status)

    anonymous = Session("anon", follow_redirects=False)
    status, body, _ = anonymous.request("GET", "/api/v1/auth/me/")
    check("AUTH anonymous /me/ -> 401", status == 401, status)
    status, body, _ = teacher.request("GET", "/api/v1/auth/me/")
    check("AUTH teacher /me/ -> 200", status == 200, status)

    status, body, _ = teacher.request("GET", "/api/v1/users/")
    check("AUTH teacher cannot list accounts -> 403", status == 403, status)
    status, body, _ = student.request("GET", "/api/v1/users/")
    check("AUTH student cannot list accounts -> 403", status == 403, status)

    # ---------------------------------------------------------------- 页面
    section("2. 页面可访问性")
    for path in ("/login/", "/home/", "/courses/", "/assignments/"):
        status, html, _ = teacher.page(path)
        check("PAGE teacher GET %-14s -> 200" % path, status == 200, status)
    status, html, _ = anonymous.page("/courses/")
    check("PAGE anonymous /courses/ -> 302", status in (301, 302), status)
    status, html, _ = teacher.page("/courses/")
    check("PAGE course list has create button", 'id="btn-new-course"' in html)
    check("PAGE course list has semester select", 'id="new-course-semester"' in html and "<select" in html)
    check("PAGE semester select has 2027春", 'value="2027春"' in html)
    check("PAGE semester select has 2027秋", 'value="2027秋"' in html)
    status, html, _ = student.page("/courses/")
    check("PAGE student has no create button", 'id="btn-new-course"' not in html)

    # ---------------------------------------------------------------- 建课
    section("3. 课程创建（FR03）")
    course_code = "MTX-%s" % suffix
    status, body, _ = teacher.request(
        "POST", "/api/v1/courses/", json_body={"code": course_code, "name": "走查课程", "semester": "2026秋"}
    )
    check("COURSE teacher create -> 201", status == 201, body)
    course_id = body.get("data", {}).get("id")
    check("COURSE creator becomes owner", body.get("data", {}).get("teacher_name") == "李老师", body)

    status, body, _ = teacher.request(
        "POST", "/api/v1/courses/", json_body={"code": course_code, "name": "重复", "semester": "2026秋"}
    )
    check("COURSE duplicate code -> 400", status == 400, status)
    status, body, _ = teacher.request(
        "POST", "/api/v1/courses/", json_body={"code": "BAD CODE", "name": "非法", "semester": "2026秋"}
    )
    check("COURSE invalid code -> 400", status == 400, status)
    status, body, _ = teacher.request(
        "POST", "/api/v1/courses/", json_body={"code": "SEMX-" + suffix, "name": "非法学期", "semester": "2026夏"}
    )
    check("COURSE invalid semester -> 400", status == 400, status)
    status, body, _ = student.request(
        "POST", "/api/v1/courses/", json_body={"code": "STU-" + suffix, "name": "学生建课", "semester": "2026秋"}
    )
    check("COURSE student create -> 403", status == 403, status)

    status, body, _ = teacher.request("GET", "/api/v1/courses/")
    check("COURSE list -> 200", status == 200, status)
    codes = [item["code"] for item in body.get("data", {}).get("items", [])]
    check("COURSE list contains new course", course_code in codes, codes)
    status, body, _ = teacher.request("GET", "/api/v1/courses/%d/" % course_id)
    check("COURSE detail -> 200", status == 200, status)
    check("COURSE detail code matches", body.get("data", {}).get("code") == course_code, body)

    # ---------------------------------------------------------------- 成员
    section("4. 课程成员管理（FR03）")
    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/members/" % course_id,
        json_body={"user_id": ids["student01"], "member_role": "student"},
    )
    check("MEMBER add student01 -> 201", status == 201, body)
    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/members/" % course_id,
        json_body={"user_id": ids["student02"], "member_role": "student"},
    )
    check("MEMBER add student02 -> 201", status == 201, body)

    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/members/" % course_id,
        json_body={"user_id": ids["student01"], "member_role": "student"},
    )
    check("MEMBER duplicate -> 409", status == 409, status)
    check("MEMBER duplicate error code", body.get("error", {}).get("code") == "DUPLICATE_MEMBER", body)

    status, body, _ = teacher.request("GET", "/api/v1/courses/%d/members/" % course_id)
    check("MEMBER list -> 200", status == 200, status)
    check("MEMBER list has 2 members", body.get("data", {}).get("total") == 2, body)

    status, body, _ = student.request("GET", "/api/v1/courses/%d/members/" % course_id)
    check("MEMBER student cannot view members -> 403", status == 403, status)

    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/members/" % course_id,
        json_body={"user_id": 999999, "member_role": "student"},
    )
    check("MEMBER unknown user -> 404", status == 404, status)

    # ---------------------------------------------------------------- 作业
    section("5. 作业发布（FR04）")
    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/assignments/" % course_id,
        json_body={
            "title": "走查作业",
            "description": "走查用作业说明",
            "deadline": "2027-06-30T23:59:00+08:00",
            "allowed_extensions": ["txt", "md", "pdf", "docx"],
            "max_size_mb": 10,
            "late_policy": "mark_late",
            "allow_resubmit": True,
        },
    )
    check("ASSIGN teacher create draft -> 201", status == 201, body)
    assignment_id = body.get("data", {}).get("id")
    check("ASSIGN draft status", body.get("data", {}).get("status") == "draft", body)

    status, body, _ = student.request("GET", "/api/v1/courses/%d/assignments/" % course_id)
    student_titles = [a["title"] for a in body.get("data", {}).get("items", [])]
    check("ASSIGN student cannot see draft", "走查作业" not in student_titles, student_titles)

    status, body, _ = teacher.request("POST", "/api/v1/assignments/%d/publish/" % assignment_id)
    check("ASSIGN publish without confirm -> 400", status == 400, status)
    status, body, _ = teacher.request(
        "POST", "/api/v1/assignments/%d/publish/" % assignment_id, json_body={"confirm": True}
    )
    check("ASSIGN publish with confirm -> 200", status == 200, body)
    check("ASSIGN published status", body.get("data", {}).get("status") == "published", body)

    status, body, _ = student.request("GET", "/api/v1/courses/%d/assignments/" % course_id)
    student_titles = [a["title"] for a in body.get("data", {}).get("items", [])]
    check("ASSIGN student sees published", "走查作业" in student_titles, student_titles)

    status, body, _ = student.request(
        "POST", "/api/v1/assignments/%d/publish/" % assignment_id, json_body={"confirm": True}
    )
    check("ASSIGN student cannot publish -> 403", status == 403, status)

    status, body, _ = teacher.request("POST", "/api/v1/assignments/%d/close/" % assignment_id)
    check("ASSIGN close -> 200/400", status in (200, 400), status)

    # 关闭后重新开一门，供后续上传测试
    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/%d/assignments/" % course_id,
        json_body={
            "title": "走查作业2",
            "description": "上传测试",
            "deadline": "2027-06-30T23:59:00+08:00",
            "allowed_extensions": ["txt", "md", "pdf", "docx"],
            "max_size_mb": 10,
            "late_policy": "mark_late",
            "allow_resubmit": True,
        },
    )
    upload_assignment_id = body.get("data", {}).get("id")
    teacher.request(
        "POST", "/api/v1/assignments/%d/publish/" % upload_assignment_id, json_body={"confirm": True}
    )
    check("ASSIGN second assignment published", upload_assignment_id is not None, upload_assignment_id)

    # ---------------------------------------------------------------- 上传
    section("6. 作业提交与多版本（FR05）")
    text_v1 = "第一版内容：软件工程实践报告。学生作业查重系统测试文本。".encode("utf-8")
    status, body, _ = student.request(
        "POST",
        "/api/v1/assignments/%d/submissions/" % upload_assignment_id,
        multipart={"file": ("v1.txt", text_v1), "fields": {}},
    )
    check("UPLOAD student v1 -> 201", status == 201, body)
    check("UPLOAD v1 version_no=1", body.get("data", {}).get("version_no") == 1, body)

    text_v2 = "第二版内容：软件工程实践报告修订版，增加了需求分析与测试章节。".encode("utf-8")
    status, body, _ = student.request(
        "POST",
        "/api/v1/assignments/%d/submissions/" % upload_assignment_id,
        multipart={"file": ("v2.txt", text_v2), "fields": {}},
    )
    check("UPLOAD student v2 -> 201", status == 201, body)
    check("UPLOAD v2 version_no=2", body.get("data", {}).get("version_no") == 2, body)

    status, body, _ = student.request(
        "POST",
        "/api/v1/assignments/%d/submissions/" % upload_assignment_id,
        multipart={"file": ("bad.exe", b"MZ\x90\x00binary"), "fields": {}},
    )
    check("UPLOAD disallowed extension -> 400", status == 400, status)

    status, body, _ = student.request(
        "GET", "/api/v1/assignments/%d/submissions/me/" % upload_assignment_id
    )
    check("UPLOAD my submission -> 200", status == 200, status)
    check("UPLOAD latest version is 2", body.get("data", {}).get("latest_version_no") == 2, body)
    # 字段名是 submission_id（apps/submissions/services.py serialize_submission），不是 id。
    submission_id = body.get("data", {}).get("submission_id")

    status, body, _ = student.request("GET", "/api/v1/submissions/%d/versions/" % submission_id)
    check("UPLOAD version history -> 200", status == 200, status)
    versions = body.get("data", {}).get("items", [])
    check("UPLOAD history has 2 versions", len(versions) == 2, body)

    # ---------------------------------------------------------------- 下载
    section("7. 文件下载（FR05）")
    # 版本对象字段名是 version_id（serialize_version），不是 id。
    version_id = versions[0].get("version_id") if versions else None
    status, payload, headers = student.request("GET", "/api/v1/versions/%d/download/" % version_id, raw=True)
    check("DOWNLOAD student own file -> 200", status == 200, status)
    check("DOWNLOAD returns file bytes", len(payload) > 0, len(payload))
    status, payload, _ = teacher.request("GET", "/api/v1/versions/%d/download/" % version_id, raw=True)
    check("DOWNLOAD teacher can read -> 200", status == 200, status)

    # ---------------------------------------------------------------- 统计
    section("8. 提交统计（FR06）")
    status, body, _ = teacher.request(
        "GET", "/api/v1/assignments/%d/submission-stats/" % upload_assignment_id
    )
    check("STATS teacher -> 200", status == 200, status)
    # 字段名是 submitted_count（apps/submissions/services.py），不是 submitted。
    stats = body.get("data", {})
    check("STATS counts submitted", stats.get("submitted_count", 0) >= 1, stats)
    check("STATS recipient count is 2", stats.get("recipient_count") == 2, stats)
    status, body, _ = student.request(
        "GET", "/api/v1/assignments/%d/submission-stats/" % upload_assignment_id
    )
    check("STATS student -> 403", status == 403, status)

    # ---------------------------------------------------------------- 查重
    section("9. 查重任务与报告（FR07）")
    # 查重需要 2—100 份可解析提交，先让 student02 也交一份，才能建任务。
    other = Session("student02")
    other.login("student02", "Student#2026")
    status, body, _ = other.request(
        "POST",
        "/api/v1/assignments/%d/submissions/" % upload_assignment_id,
        multipart={"file": ("peer.txt", "同学二的作业：软件工程实践报告，内容与同学一相近。".encode("utf-8")), "fields": {}},
    )
    check("PLAG peer submission -> 201", status == 201, body)

    status, body, _ = teacher.request(
        "POST",
        "/api/v1/assignments/%d/plagiarism-tasks/" % upload_assignment_id,
        json_body={"threshold": 0.8},
    )
    check("PLAG teacher create task -> 201", status == 201, body)
    task_id = body.get("data", {}).get("id")

    status, body, _ = teacher.request("POST", "/api/v1/plagiarism-tasks/%d/run/" % task_id)
    check("PLAG run task -> 200", status == 200, status)
    task_status = body.get("data", {}).get("status")
    # 成功终态是 completed（apps/plagiarism/models.py TaskStatus），不是 succeeded。
    check("PLAG run succeeds with 2 submissions", task_status == "completed", body)
    results = body.get("data", {}).get("results", [])
    check("PLAG produced at least one comparison", len(results) >= 1, body)
    if results:
        score = results[0].get("score")
        check("PLAG score in 0..1", isinstance(score, (int, float)) and 0 <= score <= 1, score)
        check("PLAG flagged matches threshold", results[0].get("flagged") == (score >= 0.8), results[0])

    status, body, _ = teacher.request("GET", "/api/v1/plagiarism-tasks/%d/" % task_id)
    check("PLAG task detail -> 200", status == 200, status)
    status, body, _ = teacher.request("GET", "/api/v1/plagiarism-tasks/%d/results/" % task_id)
    check("PLAG results -> 200", status == 200, status)

    status, body, _ = student.request("GET", "/api/v1/plagiarism-tasks/%d/results/" % task_id)
    check("PLAG student cannot read results -> 403", status == 403, status)

    status, body, _ = student.request(
        "POST",
        "/api/v1/assignments/%d/plagiarism-tasks/" % upload_assignment_id,
        json_body={"threshold": 0.8},
    )
    check("PLAG student cannot create task -> 403", status == 403, status)

    # ---------------------------------------------------------------- 页面
    section("10. 详情页渲染")
    status, html, _ = teacher.page("/courses/%d/" % course_id)
    check("PAGE course detail -> 200", status == 200, status)
    check("PAGE detail shows teacher controls", "btn-new-assignment" in html)
    check("PAGE detail shows code", course_code in html)
    status, html, _ = student.page("/courses/%d/" % course_id)
    check("PAGE detail student view -> 200", status == 200, status)
    check("PAGE detail hides teacher controls", "btn-new-assignment" not in html)
    status, html, _ = teacher.page("/assignments/%d/" % upload_assignment_id)
    check("PAGE assignment detail -> 200", status == 200, status)
    status, html, _ = teacher.page("/courses/999999/")
    check("PAGE missing course -> 404", status == 404, status)

    # ---------------------------------------------------------------- 越权
    section("11. 对象级越权")
    # student01/student02 都已是走查课程成员，另建一门空课程做「非成员」验证。
    status, body, _ = teacher.request(
        "POST",
        "/api/v1/courses/",
        json_body={"code": "PRIV-" + suffix, "name": "空课程", "semester": "2026秋"},
    )
    private_course_id = body.get("data", {}).get("id")
    check("SEC private course created", status == 201, body)

    status, body, _ = student.request("GET", "/api/v1/courses/%d/" % private_course_id)
    check("SEC non-member course detail -> 403", status == 403, status)
    status, html, _ = student.page("/courses/%d/" % private_course_id)
    check("SEC non-member course page -> 404", status == 404, status)
    check("SEC page leaks no course name", "空课程" not in html)

    status, body, _ = student.request("GET", "/api/v1/courses/")
    visible = [item["code"] for item in body.get("data", {}).get("items", [])]
    check("SEC private course hidden from list", ("PRIV-" + suffix) not in visible, visible)

    # ---------------------------------------------------------------- 登出
    section("12. 登出")
    status, body, _ = teacher.request("POST", "/api/v1/auth/logout/")
    check("LOGOUT -> 200", status == 200, status)
    status, body, _ = teacher.request("GET", "/api/v1/auth/me/")
    check("LOGOUT session invalidated -> 401/403", status in (401, 403), status)

    # ---------------------------------------------------------------- 汇总
    passed = sum(1 for _, ok in RESULTS if ok)
    failed = len(RESULTS) - passed
    print("\n" + "=" * 74)
    print("FEATURE MATRIX RESULT: %d checks, %d passed, %d failed" % (len(RESULTS), passed, failed))
    print("=" * 74)
    if failed:
        print("\n失败项：")
        for name, ok in RESULTS:
            if not ok:
                print("  - " + name)
    print(
        "\n本次产生的数据（供清理参考）：课程 %s (id=%s)，作业 id=%s/%s，查重任务 id=%s"
        % (course_code, course_id, assignment_id, upload_assignment_id, task_id)
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
