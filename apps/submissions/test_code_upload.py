"""Stage 1 checkpoint 1 + checkpoint 2: programming source upload validation.

Covers upload extension/MIME validation (Checkpoint 1) and streaming code
content validation hardening (Checkpoint 2). Code normalization, similarity
analysis, online search and ZIP support are out of scope.
"""
import io
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile, TemporaryUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.assignments.models import Assignment, AssignmentRecipient
from apps.courses.models import Course, CourseMember
from config.api import BusinessError

from .models import SubmissionVersion
from .services import submit_version, validate_code_content


class CodeUploadValidationTests(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()
        self.addCleanup(self.override.disable)

        self.teacher = User.objects.create_user("code_teacher")
        UserProfile.objects.create(user=self.teacher, role="teacher")
        self.student = User.objects.create_user("code_student")
        UserProfile.objects.create(user=self.student, role="student")
        self.other_student = User.objects.create_user("code_other")
        UserProfile.objects.create(user=self.other_student, role="student")
        self.course = Course.objects.create(code="CODE-1", name="编程课程", semester="2026秋", teacher=self.teacher)
        CourseMember.objects.create(course=self.course, user=self.student)
        self.assignment = self.make_assignment(["py", "js", "java", "c", "cpp"])
        self.url = f"/api/v1/assignments/{self.assignment.pk}/submissions/"

    def make_assignment(self, extensions):
        assignment = Assignment.objects.create(
            course=self.course,
            created_by=self.teacher,
            title="编程作业",
            deadline=timezone.now() + timedelta(days=2),
            status="published",
            allowed_extensions=list(extensions),
            max_file_size_mb=1,
        )
        AssignmentRecipient.objects.create(assignment=assignment, student=self.student)
        return assignment

    def upload(self, filename, content, content_type="text/plain", assignment=None):
        assignment = assignment or self.assignment
        self.client.force_login(self.student)
        return self.client.post(
            f"/api/v1/assignments/{assignment.pk}/submissions/",
            {"file": SimpleUploadedFile(filename, content, content_type=content_type)},
        )

    def test_supported_code_extensions_upload(self):
        cases = [
            ("main.py", b"print('hello')\n", "text/x-python"),
            ("app.js", b"console.log('hi');\n", "application/javascript"),
            ("Main.java", b"public class Main {}\n", "text/x-java-source"),
            ("main.c", b"int main(void) { return 0; }\n", "text/x-c"),
            ("main.cpp", b"int main() { return 0; }\n", "text/x-c++"),
        ]
        for filename, content, content_type in cases:
            with self.subTest(filename=filename):
                response = self.upload(filename, content, content_type)
                self.assertEqual(response.status_code, 201, response.content)
                data = response.json()["data"]
                version = SubmissionVersion.objects.get(pk=data["version_id"])
                self.assertEqual(version.original_name, filename)
                self.assertEqual(version.file_size, len(content))
                stored = (self.media.name + "/" + version.file_path)
                with open(stored, "rb") as handle:
                    self.assertEqual(handle.read(), content)

    def test_code_extension_not_allowed_by_assignment_is_rejected(self):
        restricted = self.make_assignment(["py"])
        response = self.upload("app.js", b"console.log(1);\n", "application/javascript", restricted)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_default_assignment_does_not_accept_code(self):
        default_assignment = self.make_assignment([])
        # Simulate an assignment that never configured allowed_extensions.
        Assignment.objects.filter(pk=default_assignment.pk).update(allowed_extensions=[])
        default_assignment.refresh_from_db()
        self.assertEqual(
            default_assignment.extensions,
            ["pdf", "doc", "docx", "txt", "md", "zip"],
        )
        response = self.upload("main.py", b"print(1)\n", "text/plain", default_assignment)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_header_files_only_when_explicitly_allowed(self):
        response = self.upload("main.h", b"int add(int a, int b);\n", "text/x-c")
        self.assertEqual(response.status_code, 400, response.content)
        with_headers = self.make_assignment(["c", "h", "hpp"])
        response = self.upload("main.h", b"int add(int a, int b);\n", "text/x-c", with_headers)
        self.assertEqual(response.status_code, 201, response.content)
        response = self.upload("lib.hpp", b"int add(int a, int b);\n", "text/x-c++", with_headers)
        self.assertEqual(response.status_code, 201, response.content)

    def test_incompatible_mime_is_rejected(self):
        for content_type in ("application/x-msdownload", "application/pdf", "application/x-executable"):
            with self.subTest(content_type=content_type):
                response = self.upload("main.py", b"print(1)\n", content_type)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_octet_stream_is_compatible_for_code(self):
        response = self.upload("main.py", b"print(1)\n", "application/octet-stream")
        self.assertEqual(response.status_code, 201, response.content)

    def test_common_code_mime_types_are_accepted(self):
        cases = [
            ("main.py", "text/x-python"),
            ("app.js", "text/javascript"),
            ("Main.java", "application/x-java-source"),
            ("main.c", "text/x-csrc"),
            ("main.cpp", "text/x-c++src"),
        ]
        for filename, content_type in cases:
            with self.subTest(filename=filename):
                response = self.upload(filename, b"code\n", content_type)
                self.assertEqual(response.status_code, 201, response.content)

    def test_binary_content_disguised_as_code_is_rejected(self):
        response = self.upload("main.py", b"print(1)\x00\x02\x03", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_non_utf8_code_is_rejected(self):
        response = self.upload("main.py", b"\xff\xfe\xff", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_empty_code_is_rejected(self):
        response = self.upload("main.py", b"   \n", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "UPLOAD_INCOMPLETE")

    def test_code_file_size_limit_still_applies(self):
        oversized = b"a" * (1024 * 1024 + 1)
        response = self.upload("main.py", oversized, "text/plain")
        self.assertEqual(response.status_code, 413, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TOO_LARGE")

    def test_permissions_still_apply(self):
        # Other student is not enrolled in the course -> 403.
        self.client.force_login(self.other_student)
        response = self.client.post(
            self.url, {"file": SimpleUploadedFile("main.py", b"print(1)\n", "text/plain")}
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()["error"]["code"], "NO_PERMISSION")
        # Enrolled course member who is not a student recipient -> NOT_ENROLLED.
        CourseMember.objects.create(course=self.course, user=self.other_student, member_role="assistant")
        response = self.client.post(
            self.url, {"file": SimpleUploadedFile("main.py", b"print(1)\n", "text/plain")}
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "NOT_ENROLLED")
        # Teacher cannot submit.
        self.client.force_login(self.teacher)
        response = self.client.post(
            self.url, {"file": SimpleUploadedFile("main.py", b"print(1)\n", "text/plain")}
        )
        self.assertEqual(response.status_code, 403, response.content)
        # Anonymous cannot submit.
        self.client.logout()
        response = self.client.post(
            self.url, {"file": SimpleUploadedFile("main.py", b"print(1)\n", "text/plain")}
        )
        self.assertEqual(response.status_code, 401, response.content)

    def test_document_upload_regression(self):
        doc_assignment = self.make_assignment(["txt", "md", "pdf", "docx"])
        for filename, content, content_type in [
            ("answer.txt", b"plain text", "text/plain"),
            ("notes.md", b"# title", "text/markdown"),
        ]:
            with self.subTest(filename=filename):
                response = self.upload(filename, content, content_type, doc_assignment)
                self.assertEqual(response.status_code, 201, response.content)
        # Original document MIME rules unchanged: .txt with pdf MIME still rejected.
        response = self.upload("answer.txt", b"plain text", "application/pdf", doc_assignment)
        self.assertEqual(response.status_code, 400, response.content)

    def test_original_files_and_versions_are_preserved(self):
        first = self.upload("main.py", b"print(1)\n", "text/plain")
        self.assertEqual(first.status_code, 201, first.content)
        second = self.upload("main.py", b"print(2)\n", "text/plain")
        self.assertEqual(second.status_code, 201, second.content)
        first_version = SubmissionVersion.objects.get(pk=first.json()["data"]["version_id"])
        second_version = SubmissionVersion.objects.get(pk=second.json()["data"]["version_id"])
        self.assertEqual(first_version.version_no, 1)
        self.assertEqual(second_version.version_no, 2)
        with open(self.media.name + "/" + first_version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), b"print(1)\n")
        with open(self.media.name + "/" + second_version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), b"print(2)\n")

    def test_uploaded_code_is_never_executed(self):
        marker = tempfile.NamedTemporaryFile(delete=False)
        marker_path = marker.name
        marker.close()
        import os
        os.unlink(marker_path)
        payload = f"open({marker_path!r}, 'w').write('executed')\n".encode()
        response = self.upload("main.py", payload, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(os.path.exists(marker_path))

    # ---- Checkpoint 2: content validation hardening ----

    def test_valid_utf8_with_tabs_and_line_breaks_is_accepted(self):
        content = "def f():\n\treturn 1\r\n\f\n".encode("utf-8")
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_valid_utf8_bom_source_is_accepted(self):
        content = "\ufeffprint('你好')\n".encode("utf-8")
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_invalid_utf8_split_across_chunk_boundary_is_rejected(self):
        # CHUNK_SIZE is 64 KiB; the invalid byte sequence is split across the boundary.
        chunk = 64 * 1024
        content = b"a" * (chunk - 1) + b"\xc3\xa9"
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        # Now put a truncated multi-byte sequence exactly at the boundary.
        bad = b"a" * (chunk - 1) + b"\xc3" + b"b" * 10
        response = self.upload("main.py", bad, "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_binary_without_nul_is_rejected(self):
        for payload in (b"\x01\x02\x03", b"print(1)\x08", b"x\x0b\x0e\x1f", b"ok\x7f"):
            with self.subTest(payload=payload):
                response = self.upload("main.py", payload, "text/plain")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_normal_source_code_is_not_rejected(self):
        cases = [
            ("main.py", "# 中文注释\nimport os\nprint('ok')\n\tif True:\n\t\tpass\n".encode("utf-8")),
            ("app.js", "// comment\nconst x = `tpl ${1}`;\nfunction f() { return x; }\n".encode("utf-8")),
            ("Main.java", "/* block */\npublic class Main {\n  public static void main(String[] a) {}\n}\n".encode("utf-8")),
            ("main.c", "#include <stdio.h>\nint main(void) { printf(\"hi\\n\"); return 0; }\n".encode("utf-8")),
            ("main.cpp", "template <typename T>\nT add(T a, T b) { return a + b; }\n".encode("utf-8")),
        ]
        for filename, content in cases:
            with self.subTest(filename=filename):
                response = self.upload(filename, content, "text/plain")
                self.assertEqual(response.status_code, 201, response.content)
                version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
                with open(self.media.name + "/" + version.file_path, "rb") as handle:
                    self.assertEqual(handle.read(), content)

    def test_uploaded_content_is_byte_identical_after_validation(self):
        content = "\ufeff# coding: utf-8\r\nprint('中文')\n\tpass\n".encode("utf-8")
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        self.assertEqual(version.file_size, len(content))
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_temporary_upload_file_validation(self):
        content = "print('from temp file')\n".encode("utf-8")
        temp = TemporaryUploadedFile("main.py", "text/plain", len(content), "utf-8")
        try:
            temp.write(content)
            temp.seek(0)
            self.assertIsInstance(temp, TemporaryUploadedFile)
            seen = {}
            original = validate_code_content

            def spy(extension, uploaded_file):
                seen["type"] = type(uploaded_file)
                seen["is_temp"] = isinstance(uploaded_file, TemporaryUploadedFile)
                seen["chunks"] = [len(chunk) for chunk in uploaded_file.chunks(64 * 1024)]
                uploaded_file.seek(0)
                return original(extension, uploaded_file)

            with patch("apps.submissions.services.validate_code_content", side_effect=spy):
                version = submit_version(
                    user=self.student, assignment=self.assignment, uploaded_file=temp
                )
            self.assertIs(seen["type"], TemporaryUploadedFile)
            self.assertTrue(seen["is_temp"])
            self.assertEqual(seen["chunks"], [len(content)])
            self.assertEqual(version.original_name, "main.py")
            with open(self.media.name + "/" + version.file_path, "rb") as handle:
                self.assertEqual(handle.read(), content)
        finally:
            temp.close()

    def test_validation_failure_leaves_no_stored_file_or_version(self):
        from pathlib import Path
        before_versions = SubmissionVersion.objects.count()
        before_files = sorted(
            str(p) for p in Path(self.media.name).rglob("*") if p.is_file()
        )
        response = self.upload("main.py", b"\x01\x02\x03", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(SubmissionVersion.objects.count(), before_versions)
        after_files = sorted(
            str(p) for p in Path(self.media.name).rglob("*") if p.is_file()
        )
        self.assertEqual(before_files, after_files)

    def test_document_types_unchanged_by_code_content_validation(self):
        # Non-code extensions must not be passed through the code content check:
        # e.g. a .txt with a NUL byte is still accepted (document behaviour unchanged).
        doc_assignment = self.make_assignment(["txt", "md", "pdf", "doc", "docx", "zip"])
        response = self.upload("notes.txt", b"hello\x00world", "text/plain", doc_assignment)
        self.assertEqual(response.status_code, 201, response.content)

    # ---- Checkpoint 2.1: coverage completion ----

    def test_bom_split_across_chunk_boundary_is_accepted(self):
        # A BOM is only valid at the very start of the file, so split it by
        # shrinking the chunk size: EF BB | BF + body spans two chunks.
        content = b"\xef\xbb\xbfprint(1)\n"
        with patch("apps.submissions.services.CHUNK_SIZE", 2):
            response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_three_byte_char_split_at_chunk_boundary_is_accepted(self):
        chunk = 64 * 1024
        # U+FEFF (EF BB BF) starts at the last byte of chunk 1 and continues in chunk 2.
        content = b"a" * (chunk - 1) + b"\xef" + b"\xbb\xbfprint(1)\n"
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_chinese_character_split_across_chunk_boundary_is_accepted(self):
        chunk = 64 * 1024
        # "中" is E4 B8 AD; E4 B8 are in chunk 1, AD starts chunk 2.
        content = b"a" * (chunk - 2) + "中".encode("utf-8") + b"\n"
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_emoji_four_byte_split_across_chunk_boundary_is_accepted(self):
        chunk = 64 * 1024
        emoji = "\U0001F600".encode("utf-8")  # F0 9F 98 80
        content = b"a" * (chunk - 3) + emoji + b"\n"
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_incomplete_utf8_at_eof_is_rejected_without_side_effects(self):
        before_versions = SubmissionVersion.objects.count()
        before_files = sorted(str(p) for p in Path(self.media.name).rglob("*") if p.is_file())
        response = self.upload("main.py", b"print(1)\n\xc3", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")
        self.assertEqual(SubmissionVersion.objects.count(), before_versions)
        after_files = sorted(str(p) for p in Path(self.media.name).rglob("*") if p.is_file())
        self.assertEqual(before_files, after_files)

    def test_incomplete_three_byte_utf8_at_eof_is_rejected(self):
        response = self.upload("main.py", b"print(1)\n\xe4\xb8", "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "FILE_TYPE_NOT_ALLOWED")

    def test_whitespace_only_over_one_chunk_is_rejected_without_side_effects(self):
        chunk = 64 * 1024
        content = b" " * (chunk + 100)
        before_versions = SubmissionVersion.objects.count()
        before_files = sorted(str(p) for p in Path(self.media.name).rglob("*") if p.is_file())
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["error"]["code"], "UPLOAD_INCOMPLETE")
        self.assertEqual(SubmissionVersion.objects.count(), before_versions)
        after_files = sorted(str(p) for p in Path(self.media.name).rglob("*") if p.is_file())
        self.assertEqual(before_files, after_files)

    def test_validate_code_content_restores_pointer_after_success(self):
        upload = SimpleUploadedFile("main.py", b"print(1)\n", "text/plain")
        upload.seek(5)
        validate_code_content("py", upload)
        self.assertEqual(upload.tell(), 0)

    def test_validate_code_content_restores_pointer_after_failure(self):
        cases = [
            ("bad encoding", b"\xff\xfe"),
            ("control char", b"\x01\x02"),
            ("whitespace", b"   \n"),
        ]
        for label, content in cases:
            with self.subTest(label=label):
                upload = SimpleUploadedFile("main.py", content, "text/plain")
                upload.seek(2)
                with self.assertRaises(BusinessError):
                    validate_code_content("py", upload)
                self.assertEqual(upload.tell(), 0)

    def test_validate_code_content_restores_pointer_for_temporary_file(self):
        content = b"print(1)\n"
        temp = TemporaryUploadedFile("main.py", "text/plain", len(content), "utf-8")
        try:
            temp.write(content)
            temp.seek(0)
            validate_code_content("py", temp)
            self.assertEqual(temp.tell(), 0)
            bad = TemporaryUploadedFile("main.py", "text/plain", 3, "utf-8")
            try:
                bad.write(b"\x01\x02\x03")
                bad.seek(1)
                with self.assertRaises(BusinessError):
                    validate_code_content("py", bad)
                self.assertEqual(bad.tell(), 0)
            finally:
                bad.close()
        finally:
            temp.close()

    def test_non_ascii_identifier_is_accepted(self):
        content = "def 你好(世界):\n    return 世界\n".encode("utf-8")
        response = self.upload("main.py", content, "text/plain")
        self.assertEqual(response.status_code, 201, response.content)
        version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
        with open(self.media.name + "/" + version.file_path, "rb") as handle:
            self.assertEqual(handle.read(), content)

    def test_pdf_zip_docx_document_regression(self):
        doc_assignment = self.make_assignment(["txt", "md", "pdf", "doc", "docx", "zip"])
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "hello")
        cases = [
            ("answer.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n", "application/pdf"),
            ("answer.zip", buffer.getvalue(), "application/zip"),
        ]
        for filename, content, content_type in cases:
            with self.subTest(filename=filename):
                response = self.upload(filename, content, content_type, doc_assignment)
                self.assertEqual(response.status_code, 201, response.content)
                version = SubmissionVersion.objects.get(pk=response.json()["data"]["version_id"])
                with open(self.media.name + "/" + version.file_path, "rb") as handle:
                    self.assertEqual(handle.read(), content)
        # Minimal .doc with the legacy Word MIME type still uses the existing whitelist.
        response = self.upload("answer.doc", b"\xd0\xcf\x11\xe0legacy-doc-bytes", "application/msword", doc_assignment)
        self.assertEqual(response.status_code, 201, response.content)
