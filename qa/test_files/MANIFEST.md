# 提交功能测试样本清单

共 27 个文件，由 `_scripts/make_test_files.py` 生成。

**关键前提**：上传接口只校验扩展名、MIME 与大小，**不校验文件内容**。
所以「损坏文件」会先上传成功（201），到查重解析阶段才失败（parse_status=failed）。
这是设计使然，不是缺陷。

| 文件 | 类别 | 预期上传结果 | 预期查重结果 |
|---|---|---|---|
| `01_normal_utf8.txt` | 正常 | 201 通过 | 解析成功 |
| `02_normal_bom.txt` | 正常 | 201 通过 | 解析成功（BOM 被正确剥离） |
| `03_normal.md` | 正常 | 作业1下 400（不允许 md）；改配置后 201 | 解析成功（引擎支持 md） |
| `04_normal.pdf` | 正常 | 201 通过 | 解析成功（文字型 PDF） |
| `05_normal.docx` | 正常 | 201 通过 | 解析成功（含表格） |
| `06_edge_1byte.txt` | 边界 | 201 通过（大小检查通过） | 成功（仅 1 个词，仍会计入查重比对） |
| `07_edge_only_stopwords.txt` | 边界 | 201 通过 | 失败：分词后无有效词语 |
| `08_edge_whitespace.txt` | 边界 | 201 通过 | 失败：未提取到文本 |
| `09_edge_100k_chars.txt` | 边界 | 201 通过（约 300KB，未超 5MB） | 成功（恰好 10 万字符，不超上限） |
| `10_edge_over_limit.txt` | 边界 | 201 通过 | 失败：超过 10 万字符上限（1 字符之差） |
| `11_broken_docx_not_zip.docx` | 损坏 | 201 通过（上传不校验内容） | 失败：不是合法 zip |
| `12_broken_docx_no_document.docx` | 损坏 | 201 通过 | 失败：缺少 [Content_Types].xml |
| `13_broken_docx_empty.docx` | 损坏 | 201 通过 | 失败：缺少 document 关系 |
| `14_broken_docx_truncated.docx` | 损坏 | 201 通过 | 失败：zip 目录损坏（截断） |
| `15_broken_pdf_header_only.pdf` | 损坏 | 201 通过 | 失败：PDF 结构不完整 |
| `16_broken_pdf_random.pdf` | 损坏 | 201 通过 | 失败：不是 PDF |
| `17_encrypted.pdf` | 损坏 | 201 通过 | 失败：加密 PDF 不支持 |
| `18_broken_encoding.txt` | 损坏 | 201 通过 | 失败：UTF-8 解码错误 |
| `19_broken_binary.txt` | 损坏 | 201 通过 | 失败：UTF-8 解码错误 |
| `20_reject_no_extension` | 上传拒绝 | 400 缺少扩展名 | — |
| `21_reject_wrong_type.exe` | 上传拒绝 | 400 扩展名不在允许范围 | — |
| `22_reject_wrong_type.jpg` | 上传拒绝 | 400 扩展名不在允许范围 | — |
| `23_reject_empty.txt` | 上传拒绝 | 400 文件为空 | — |
| `24_reject_oversize.txt` | 上传拒绝 | 413 超过 5MB 上限 | — |
| `25_name_path_traversal.txt` | 恶意 | 201 通过（服务端 sanitize 后只保留 basename） | 解析成功 |
| `26_name_chinese.txt` | 恶意 | 201 通过 | 解析成功 |
| `27_name_very_long.txt` | 恶意 | 201 通过（截断到 255 字符） | 解析成功 |

## 与作业配置的对应关系

作业 1（`test`，课程 CS-2026-01）配置：允许 `pdf/docx/txt`，单文件 5MB，允许重交。
因此 `.md` 样本（03）在该作业下会返回 400，需换到允许 md 的作业或改配置。

## 实测结论（已用真实 HTTP 上传验证）

`_scripts/upload_test_files.py` 会建临时课程与作业，把全部样本真实上传一遍。实测：

- **22 个样本上传成功**（201，版本号连续递增 v1→v22），**5 个被正确拒绝**。
- 拒绝的 5 个错误码与预期完全一致：
  - `20` 无扩展名、`21` `.exe`、`22` `.jpg` → `400 FILE_TYPE_NOT_ALLOWED`
  - `23` 空文件 → `400 UPLOAD_INCOMPLETE`
  - `24` 6MB → `413 FILE_TOO_LARGE`
- **9 个损坏文件全部在上传阶段通过、在查重阶段被识别为解析失败**，报告里 `items[].status == "failed"`，任务整体因「仅 1 份可解析」而 failed。这验证了「上传不校验内容、解析才校验」的两阶段设计。

### 一个容易踩的坑

查重只取**每个学生的最新版本**（`version_no == submission.latest_version_no`）。
如果同一个学生先传损坏文件、再传正常文件，损坏文件会被覆盖，查重里根本看不到它。
要验证某个文件的解析失败，必须让它成为该学生在该作业下的**最新版**——`upload_test_files.py` 的做法是每个损坏文件单独建一个作业。

### 上传时的 MIME 要求

上传请求的 `Content-Type` 必须与扩展名匹配，否则会被 `validate_mime` 拒绝：

| 扩展名 | 允许的 MIME |
|---|---|
| pdf | `application/pdf` |
| docx | `application/vnd.openxmlformats-officedocument.wordprocessingml.document`、`application/zip` |
| txt | `text/plain`、`application/octet-stream` |
| md | `text/markdown`、`text/plain`、`application/octet-stream` |

用 `curl` 或脚本上传时若一律发 `application/octet-stream`，pdf 和 docx 会返回 400，这不是产品缺陷。

## 使用建议

- 先测 **上传拒绝**（20—24）：这些应返回 4xx，最容易验证。
- 再测 **正常**（01—05）：应 201 且能生成版本号递增。
- 最后测 **损坏**（11—19）：上传会成功，但查重报告里 `items[].status` 应为 `failed`。
- **边界**（06—10）用来验证解析层的上下限，注意 09/10 只差 1 个字符。
