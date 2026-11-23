"""用真实 HTTP 上传全部样本，验证 MANIFEST 的预期是否成立。

需要服务已启动：.venv\\Scripts\\python.exe manage.py runserver 127.0.0.1:8080

做法：为本次验证单独建一门课程 + 一个作业（允许 pdf/docx/txt/md，5MB），
student01 逐个上传，记录状态码与版本号。结束后打印清理提示，不自动删数据。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8080")
ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "qa" / "test_files"


class Session:
    def __init__(self, label: str) -> None:
        self.label = label
        self.cookies: dict[str, str] = {}
        self.csrf = ""
        self.opener = urllib.request.build_opener()

    def _cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def request(self, method: str, path: str, *, json_body=None, multipart=None):
        url = BASE + path
        headers = {"Cookie": self._cookie_header()}
        data = None
        # 非安全方法必须带 CSRF 头，否则 DRF 的 SessionAuthentication 会返回 403。
        # 注意：这个头不能只在有 body 时才加 —— 无 body 的 POST（如 run/）同样要校验。
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            headers["X-CSRFToken"] = self.csrf
            headers["Referer"] = url
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif multipart is not None:
            data, content_type = multipart
            headers["Content-Type"] = content_type

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=60) as resp:
                raw = resp.read()
                status = resp.status
                for item in resp.headers.get_all("Set-Cookie") or []:
                    pair = item.split(";", 1)[0]
                    if "=" in pair:
                        k, v = pair.split("=", 1)
                        self.cookies[k.strip()] = v.strip()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = exc.code
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = raw.decode("utf-8", "replace")
        return status, body

    def refresh_csrf(self, path="/courses/") -> None:
        status, html = self.request("GET", path)
        if status == 200 and isinstance(html, str):
            marker = 'name="csrf-token" content="'
            if marker in html:
                self.csrf = html.split(marker, 1)[1].split('"', 1)[0]

    def login(self, username: str, password: str) -> None:
        # 登录本身受 CSRF 保护：先取一个匿名可访问页面的 token
        self.refresh_csrf("/login/")
        status, body = self.request("POST", "/api/v1/auth/login/", json_body={"username": username, "password": password})
        if status != 200:
            raise SystemExit(f"登录失败 {self.label}: {status} {body}")
        # 登录后 session 变了，token 会轮换，必须重取
        self.refresh_csrf()


def build_multipart(field_name: str, filename: str, content: bytes, extra: dict[str, str] | None = None):
    # 必须按扩展名给正确的 MIME：pdf 只接受 application/pdf，
    # docx 只接受 openxml/zip，发 octet-stream 会被 validate_mime 拒绝。
    import mimetypes

    guessed = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    boundary = "----dsh" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in (extra or {}).items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {guessed}\r\n\r\n"
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def main() -> int:
    suffix = uuid.uuid4().hex[:6].upper()
    teacher = Session("teacher")
    teacher.login("teacher01", "Teacher#2026")
    student = Session("student")
    student.login("student01", "Student#2026")

    # ---- 建课程 ----
    status, body = teacher.request(
        "POST",
        "/api/v1/courses/",
        json_body={"code": f"TF-{suffix}", "name": "测试文件验证课程", "semester": "2026秋"},
    )
    if status != 201:
        print(f"建课失败: {status} {body}")
        return 1
    course_id = body["data"]["id"]
    print(f"课程 TF-{suffix} id={course_id}")

    # ---- 加成员 ----
    status, body = student.request("GET", "/api/v1/auth/me/")
    # /api/v1/auth/me/ 的字段名是 user_id（apps/accounts/api_views.py:43），不是 id
    student_id = body["data"]["user_id"]

    peer = Session("student02")
    peer.login("student02", "Student#2026")
    status, body = peer.request("GET", "/api/v1/auth/me/")
    peer_id = body["data"]["user_id"]

    for uid, who in ((student_id, "student01"), (peer_id, "student02")):
        status, body = teacher.request(
            "POST",
            f"/api/v1/courses/{course_id}/members/",
            json_body={"user_id": uid, "member_role": "student"},
        )
        print(f"加成员 {who}: {status}")

    # ---- 建作业：允许 pdf/docx/txt/md，5MB ----
    status, body = teacher.request(
        "POST",
        f"/api/v1/courses/{course_id}/assignments/",
        json_body={
            "title": "样本上传验证",
            "description": "用于验证测试样本",
            "deadline": "2027-12-31T23:59:00+08:00",
            "allowed_extensions": ["pdf", "docx", "txt", "md"],
            "max_file_size_mb": 5,
            "allow_resubmit": True,
        },
    )
    if status != 201:
        print(f"建作业失败: {status} {body}")
        return 1
    assignment_id = body["data"]["id"]
    status, body = teacher.request(
        "POST", f"/api/v1/assignments/{assignment_id}/publish/", json_body={"confirm": True}
    )
    print(f"作业 id={assignment_id} 发布: {status}")

    # ---- 逐个上传 ----
    results = []
    for path in sorted(SAMPLES.iterdir()):
        if path.name == "MANIFEST.md":
            continue
        data, content_type = build_multipart("file", path.name, path.read_bytes())
        status, body = student.request(
            "POST", f"/api/v1/assignments/{assignment_id}/submissions/", multipart=(data, content_type)
        )
        if status == 201:
            # 上传接口返回 version_no（api_views.py:51），不是 latest_version_no
            info = f"201 v{body['data']['version_no']}"
        elif isinstance(body, dict):
            err = body.get("error") or {}
            info = f"{status} {err.get('code', '')}"
        else:
            info = f"{status} 非JSON"
        results.append((path.name, info))
        print(f"  {path.name:<40} {info}")

    # ---- 查重 ----
    # 查重任务按「学生」建 item，需要 2—100 名不同学生。
    # student01 已把全部样本传完；再让 student02 传 3 份可解析的，才能建任务。
    for name in ("01_normal_utf8.txt", "04_normal.pdf", "05_normal.docx"):
        data, content_type = build_multipart("file", name, (SAMPLES / name).read_bytes())
        status, body = peer.request(
            "POST", f"/api/v1/assignments/{assignment_id}/submissions/", multipart=(data, content_type)
        )
        print(f"  student02 上传 {name:<28} {status}")

    status, body = teacher.request(
        "POST", f"/api/v1/assignments/{assignment_id}/plagiarism-tasks/", json_body={"threshold": 0.5}
    )
    if status != 201:
        print(f"\n查重建任务失败: {status} {body}")
        print(f"\n本次数据：课程 TF-{suffix} (id={course_id})，作业 id={assignment_id}")
        return 0
    task_id = body["data"]["id"]
    if task_id:
        status, body = teacher.request("POST", f"/api/v1/plagiarism-tasks/{task_id}/run/")
        print(f"\n查重任务 {task_id}: {status} status={body.get('data', {}).get('status')}")
        items = body.get("data", {}).get("items", [])
        ok = sum(1 for i in items if i.get("status") == "success")
        bad = sum(1 for i in items if i.get("status") == "failed")
        print(f"  解析成功 {ok} 份，失败 {bad} 份，共 {len(items)} 份")
        for i in items:
            if i.get("status") == "failed":
                print(f"    失败: {i.get('filename')}")

    print(f"\n本次数据：课程 TF-{suffix} (id={course_id})，作业 id={assignment_id}，查重任务 id={task_id}")

    # ------------------------------------------------------------------
    # 损坏文件专项：查重只取「每个学生的最新版本」，所以要让损坏文件成为
    # 某个学生的最新版，必须单独建作业，避免被后续正常文件覆盖。
    # ------------------------------------------------------------------
    print("\n" + "=" * 62)
    print("损坏文件专项：逐个作为最新版参与查重，验证解析失败")
    print("=" * 62)

    broken_files = sorted(p.name for p in SAMPLES.iterdir() if p.name.startswith(("11_", "12_", "13_", "14_", "15_", "16_", "17_", "18_", "19_")))
    for broken in broken_files:
        status, body = teacher.request(
            "POST",
            f"/api/v1/courses/{course_id}/assignments/",
            json_body={
                "title": f"损坏样本 {broken}",
                "description": "",
                "deadline": "2027-12-31T23:59:00+08:00",
                "allowed_extensions": ["pdf", "docx", "txt", "md"],
                "max_file_size_mb": 5,
                "allow_resubmit": True,
            },
        )
        if status != 201:
            print(f"  建作业失败 {broken}: {status}")
            continue
        bid = body["data"]["id"]
        teacher.request("POST", f"/api/v1/assignments/{bid}/publish/", json_body={"confirm": True})

        # student01 传损坏文件（成为其最新版），student02 传正常文件
        data, ct = build_multipart("file", broken, (SAMPLES / broken).read_bytes())
        s1, _ = student.request("POST", f"/api/v1/assignments/{bid}/submissions/", multipart=(data, ct))
        data, ct = build_multipart("file", "01_normal_utf8.txt", (SAMPLES / "01_normal_utf8.txt").read_bytes())
        s2, _ = peer.request("POST", f"/api/v1/assignments/{bid}/submissions/", multipart=(data, ct))

        s, body = teacher.request(
            "POST", f"/api/v1/assignments/{bid}/plagiarism-tasks/", json_body={"threshold": 0.5}
        )
        if s != 201:
            print(f"  {broken:<38} 建任务 {s} {str(body.get('error', {}).get('message'))[:40]}")
            continue
        tid = body["data"]["id"]
        s, body = teacher.request("POST", f"/api/v1/plagiarism-tasks/{tid}/run/")
        task = body.get("data", {})
        items = task.get("items", [])
        failed = [i for i in items if i.get("status") == "failed"]
        # 只有 1 份能解析 → 任务整体 failed，这是预期
        verdict = "任务失败(仅1份可解析)" if task.get("status") == "failed" else task.get("status")
        err = (task.get("error") or "")[:28]
        print(f"  {broken:<38} 上传 {s1}/{s2}  解析失败{len(failed)}份  {verdict} {err}")

    print(f"\n本次数据：课程 TF-{suffix} (id={course_id})，作业 id={assignment_id}，查重任务 id={task_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
