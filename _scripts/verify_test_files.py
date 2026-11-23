"""验证样本的真实解析行为，输出与 MANIFEST 预期是否一致。

只读：不写数据库、不改文件。调用与查重服务相同的 extract_text / tokenize。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import django  # noqa: E402

django.setup()

from apps.plagiarism.engine import extract_text, tokenize  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "qa" / "test_files"

# 作业 1 允许 pdf/docx/txt，单文件 5MB
ALLOWED = {"pdf", "docx", "txt"}
MAX_MB = 5

rows = []
for path in sorted(OUT.iterdir()):
    if path.name == "MANIFEST.md":
        continue
    suffix = path.suffix.lower().lstrip(".")
    size = path.stat().st_size

    # ---- 模拟上传阶段校验（validate_extension / validate_size）----
    if not suffix:
        upload = "拒绝：缺少扩展名"
    elif suffix not in ALLOWED:
        upload = f"拒绝：扩展名 {suffix} 不在允许范围"
    elif size == 0:
        upload = "拒绝：文件为空"
    elif size > MAX_MB * 1024 * 1024:
        upload = f"拒绝：超过 {MAX_MB}MB"
    else:
        upload = "通过"

    # ---- 模拟查重解析阶段（extract_text + tokenize）----
    if upload != "通过":
        parse = "—"
    else:
        try:
            text = extract_text(path)
            tokens = tokenize(text)
            if not tokens:
                parse = "失败：无可比较词语"
            else:
                parse = f"成功（{len(tokens)} 词）"
        except Exception as exc:  # noqa: BLE001 - 这里就是要看真实异常类型
            parse = f"失败：{type(exc).__name__}: {str(exc)[:52]}"

    rows.append((path.name, size, upload, parse))

print(f"{'文件':<40} {'大小':>10}  {'上传':<28} 查重解析")
print("-" * 118)
for name, size, upload, parse in rows:
    print(f"{name:<40} {size:>10,}  {upload:<28} {parse}")

print()
print(f"共 {len(rows)} 个样本")
