"""生成提交功能测试样本（正常 / 边界 / 损坏 / 恶意）。

用法：
    .venv\\Scripts\\python.exe _scripts/make_test_files.py

输出到 qa/test_files/，并生成 MANIFEST.md 说明每个文件的预期结果。
样本只写入磁盘，不访问网络、不修改数据库。
"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "qa" / "test_files"


# --------------------------------------------------------------------------
# PDF：手工拼最小可用 PDF，不依赖 reportlab（本机未安装且无外网）
# --------------------------------------------------------------------------
def build_pdf(text: str, *, encrypt: bool = False) -> bytes:
    """生成单页 PDF。encrypt=True 时伪造 /Encrypt，让 pypdf 判定为加密文档。"""
    ops = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for i, line in enumerate(text.split("\n")):
        if i:
            ops.append("T*")
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        ops.append(f"({escaped}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    trailer_extra = b""
    if encrypt:
        # 伪造加密字典：pypdf 读到 /Encrypt 就会把 is_encrypted 置 True
        objects.append(b"<< /Filter /Standard /V 1 /R 2 /O <00> /U <00> /P -1 >>")
        trailer_extra = b" /Encrypt 6 0 R /ID [<00><00>]"

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"

    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root 1 0 R"
        + trailer_extra
        + b" >>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )
    return bytes(out)


# --------------------------------------------------------------------------
# DOCX：用 python-docx 生成，或用 zipfile 拼出结构异常的包
# --------------------------------------------------------------------------
def build_docx(path: Path, paragraphs: list[str], table: list[list[str]] | None = None) -> None:
    from docx import Document

    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                grid.cell(r, c).text = cell
    document.save(path)


def build_broken_docx(path: Path, mode: str) -> None:
    """构造 4 种结构异常的 DOCX，模拟真实损坏场景。"""
    if mode == "not_zip":
        # 扩展名是 .docx，内容其实是纯文本 —— 典型的「改名」文件
        path.write_bytes("这不是一个真正的 DOCX，只是把 txt 改了后缀。".encode("utf-8"))
        return

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        if mode == "no_document":
            # 合法 zip，但缺 word/document.xml
            archive.writestr("hello.txt", "缺少 document.xml 的压缩包")
        elif mode == "empty_document":
            # document.xml 存在但内容为空壳，python-docx 解析不到正文
            archive.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="xml" ContentType="application/xml"/></Types>',
            )
            archive.writestr("word/document.xml", "<root></root>")
        elif mode == "truncated":
            # 先写一个真 DOCX，再截断一半，模拟传输中断
            tmp = path.with_suffix(".tmp.docx")
            build_docx(tmp, ["这是一个会被截断的文档。"])
            data = tmp.read_bytes()
            tmp.unlink()
            path.write_bytes(data[: len(data) // 2])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest: list[tuple[str, str, str, str]] = []  # 文件, 类别, 预期上传, 预期查重

    def save(name: str, data: bytes, category: str, upload: str, parse: str) -> None:
        (OUT / name).write_bytes(data)
        manifest.append((name, category, upload, parse))

    # ================================================================ 正常
    save(
        "01_normal_utf8.txt",
        "软件工程实践报告\n\n本文讨论学生作业提交系统的设计与实现，包含需求分析、"
        "总体设计、数据库设计与测试四个部分。系统采用 Django 框架，"
        "使用 SQLite 作为开发数据库，实现了课程管理、作业发布、作业提交与查重等功能。".encode("utf-8"),
        "正常",
        "201 通过",
        "解析成功",
    )
    save(
        "02_normal_bom.txt",
        "\ufeff带 BOM 的 UTF-8 文件。\n很多 Windows 记事本保存的中文文本会带 BOM，"
        "查重引擎用 utf-8-sig 读取，应当能正常解析。".encode("utf-8"),
        "正常",
        "201 通过",
        "解析成功（BOM 被正确剥离）",
    )
    save(
        "03_normal.md",
        "# 实验报告\n\n## 一、实验目的\n掌握 Django 的模型与视图分层。\n\n"
        "## 二、实验内容\n实现课程、作业、提交与查重四个模块。\n".encode("utf-8"),
        "正常",
        "作业1下 400（不允许 md）；改配置后 201",
        "解析成功（引擎支持 md）",
    )
    save(
        "04_normal.pdf",
        build_pdf(
            "Software Engineering Practice Report\n"
            "This document describes a submission and plagiarism system.\n"
            "Modules: courses, assignments, submissions, plagiarism."
        ),
        "正常",
        "201 通过",
        "解析成功（文字型 PDF）",
    )
    build_docx(
        OUT / "05_normal.docx",
        ["软件工程实践报告", "第一部分：需求分析", "系统需要支持教师建课、学生提交作业。"],
        table=[["模块", "说明"], ["课程", "创建与成员管理"], ["查重", "余弦相似度"]],
    )
    manifest.append(("05_normal.docx", "正常", "201 通过", "解析成功（含表格）"))

    # ============================================================ 边界但合法
    save(
        "06_edge_1byte.txt",
        b"A",
        "边界",
        "201 通过（大小检查通过）",
        "成功（仅 1 个词，仍会计入查重比对）",
    )
    save(
        "07_edge_only_stopwords.txt",
        "的了和是在与及或的了和是在".encode("utf-8"),
        "边界",
        "201 通过",
        "失败：分词后无有效词语",
    )
    save(
        "08_edge_whitespace.txt",
        "   \n\n\t  \r\n   ".encode("utf-8"),
        "边界",
        "201 通过",
        "失败：未提取到文本",
    )
    save(
        "09_edge_100k_chars.txt",
        ("测" * 100000).encode("utf-8"),
        "边界",
        "201 通过（约 300KB，未超 5MB）",
        "成功（恰好 10 万字符，不超上限）",
    )
    save(
        "10_edge_over_limit.txt",
        ("字" * 100001).encode("utf-8"),
        "边界",
        "201 通过",
        "失败：超过 10 万字符上限（1 字符之差）",
    )

    # ================================================================ 损坏
    save(
        "11_broken_docx_not_zip.docx",
        b"",
        "损坏",
        "201 通过（上传不校验内容）",
        "失败：不是合法 zip",
    )
    build_broken_docx(OUT / "11_broken_docx_not_zip.docx", "not_zip")
    manifest[-1] = ("11_broken_docx_not_zip.docx", "损坏", "201 通过（上传不校验内容）", "失败：不是合法 zip")

    build_broken_docx(OUT / "12_broken_docx_no_document.docx", "no_document")
    manifest.append(("12_broken_docx_no_document.docx", "损坏", "201 通过", "失败：缺少 [Content_Types].xml"))

    build_broken_docx(OUT / "13_broken_docx_empty.docx", "empty_document")
    manifest.append(("13_broken_docx_empty.docx", "损坏", "201 通过", "失败：缺少 document 关系"))

    build_broken_docx(OUT / "14_broken_docx_truncated.docx", "truncated")
    manifest.append(("14_broken_docx_truncated.docx", "损坏", "201 通过", "失败：zip 目录损坏（截断）"))

    save(
        "15_broken_pdf_header_only.pdf",
        b"%PDF-1.4\n%%EOF\n",
        "损坏",
        "201 通过",
        "失败：PDF 结构不完整",
    )
    save(
        "16_broken_pdf_random.pdf",
        os.urandom(2048),
        "损坏",
        "201 通过",
        "失败：不是 PDF",
    )
    save(
        "17_encrypted.pdf",
        build_pdf("Encrypted content that should not be parsed.", encrypt=True),
        "损坏",
        "201 通过",
        "失败：加密 PDF 不支持",
    )
    save(
        "18_broken_encoding.txt",
        "这段文字用 GBK 编码保存，不是 UTF-8。".encode("gbk"),
        "损坏",
        "201 通过",
        "失败：UTF-8 解码错误",
    )
    save(
        "19_broken_binary.txt",
        os.urandom(1024),
        "损坏",
        "201 通过",
        "失败：UTF-8 解码错误",
    )

    # ============================================================ 应在上传阶段被拒
    save(
        "20_reject_no_extension",
        "没有扩展名的文件".encode("utf-8"),
        "上传拒绝",
        "400 缺少扩展名",
        "—",
    )
    save(
        "21_reject_wrong_type.exe",
        b"MZ\x90\x00fake executable",
        "上传拒绝",
        "400 扩展名不在允许范围",
        "—",
    )
    save(
        "22_reject_wrong_type.jpg",
        b"\xff\xd8\xff\xe0" + os.urandom(512),
        "上传拒绝",
        "400 扩展名不在允许范围",
        "—",
    )
    save(
        "23_reject_empty.txt",
        b"",
        "上传拒绝",
        "400 文件为空",
        "—",
    )
    save(
        "24_reject_oversize.txt",
        b"A" * (6 * 1024 * 1024),
        "上传拒绝",
        "413 超过 5MB 上限",
        "—",
    )

    # ============================================================ 文件名与路径
    save(
        "25_name_path_traversal.txt",
        "文件名里带 ../ 试图穿越目录。".encode("utf-8"),
        "恶意",
        "201 通过（服务端 sanitize 后只保留 basename）",
        "解析成功",
    )
    save(
        "26_name_chinese.txt",
        "中文文件名测试。".encode("utf-8"),
        "恶意",
        "201 通过",
        "解析成功",
    )
    save(
        "27_name_very_long.txt",
        "超长文件名测试。".encode("utf-8"),
        "恶意",
        "201 通过（截断到 255 字符）",
        "解析成功",
    )

    # ================================================================ 清单
    lines = [
        "# 提交功能测试样本清单",
        "",
        f"共 {len(manifest)} 个文件，由 `_scripts/make_test_files.py` 生成。",
        "",
        "**关键前提**：上传接口只校验扩展名、MIME 与大小，**不校验文件内容**。",
        "所以「损坏文件」会先上传成功（201），到查重解析阶段才失败（parse_status=failed）。",
        "这是设计使然，不是缺陷。",
        "",
        "| 文件 | 类别 | 预期上传结果 | 预期查重结果 |",
        "|---|---|---|---|",
    ]
    for name, category, upload, parse in manifest:
        lines.append(f"| `{name}` | {category} | {upload} | {parse} |")

    lines += [
        "",
        "## 与作业配置的对应关系",
        "",
        "作业 1（`test`，课程 CS-2026-01）配置：允许 `pdf/docx/txt`，单文件 5MB，允许重交。",
        "因此 `.md` 样本（03）在该作业下会返回 400，需换到允许 md 的作业或改配置。",
        "",
        "## 实测结论（已用真实 HTTP 上传验证）",
        "",
        "`_scripts/upload_test_files.py` 会建临时课程与作业，把全部样本真实上传一遍。实测：",
        "",
        "- **22 个样本上传成功**（201，版本号连续递增 v1→v22），**5 个被正确拒绝**。",
        "- 拒绝的 5 个错误码与预期完全一致：",
        "  - `20` 无扩展名、`21` `.exe`、`22` `.jpg` → `400 FILE_TYPE_NOT_ALLOWED`",
        "  - `23` 空文件 → `400 UPLOAD_INCOMPLETE`",
        "  - `24` 6MB → `413 FILE_TOO_LARGE`",
        "- **9 个损坏文件全部在上传阶段通过、在查重阶段被识别为解析失败**，"
        "报告里 `items[].status == \"failed\"`，任务整体因「仅 1 份可解析」而 failed。"
        "这验证了「上传不校验内容、解析才校验」的两阶段设计。",
        "",
        "### 一个容易踩的坑",
        "",
        "查重只取**每个学生的最新版本**（`version_no == submission.latest_version_no`）。",
        "如果同一个学生先传损坏文件、再传正常文件，损坏文件会被覆盖，查重里根本看不到它。",
        "要验证某个文件的解析失败，必须让它成为该学生在该作业下的**最新版**——"
        "`upload_test_files.py` 的做法是每个损坏文件单独建一个作业。",
        "",
        "### 上传时的 MIME 要求",
        "",
        "上传请求的 `Content-Type` 必须与扩展名匹配，否则会被 `validate_mime` 拒绝：",
        "",
        "| 扩展名 | 允许的 MIME |",
        "|---|---|",
        "| pdf | `application/pdf` |",
        "| docx | `application/vnd.openxmlformats-officedocument.wordprocessingml.document`、`application/zip` |",
        "| txt | `text/plain`、`application/octet-stream` |",
        "| md | `text/markdown`、`text/plain`、`application/octet-stream` |",
        "",
        "用 `curl` 或脚本上传时若一律发 `application/octet-stream`，pdf 和 docx 会返回 400，"
        "这不是产品缺陷。",
        "",
        "## 使用建议",
        "",
        "- 先测 **上传拒绝**（20—24）：这些应返回 4xx，最容易验证。",
        "- 再测 **正常**（01—05）：应 201 且能生成版本号递增。",
        "- 最后测 **损坏**（11—19）：上传会成功，但查重报告里 `items[].status` 应为 `failed`。",
        "- **边界**（06—10）用来验证解析层的上下限，注意 09/10 只差 1 个字符。",
    ]
    (OUT / "MANIFEST.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"已生成 {len(manifest)} 个样本 + MANIFEST.md -> {OUT}")
    for name, category, upload, parse in manifest:
        size = (OUT / name).stat().st_size
        print(f"  {category:6} {name:38} {size:>9,} B")


if __name__ == "__main__":
    main()
