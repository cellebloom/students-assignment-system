"""Small-class text comparison; no network, OCR or code plagiarism claims."""

import re
import zipfile
from pathlib import Path


def extract_text(path):
    path = Path(path)
    if path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("查重文件上限为10MB")
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        text = path.read_text(encoding="utf-8-sig")
    elif suffix == ".docx":
        from docx import Document

        with zipfile.ZipFile(path) as archive:
            if sum(i.file_size for i in archive.infolist()) > 30 * 1024 * 1024:
                raise ValueError("DOCX解压后过大")
        document = Document(path)
        text = "\n".join(
            [p.text for p in document.paragraphs] + [c.text for t in document.tables for r in t.rows for c in r.cells]
        )
    elif suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        if reader.is_encrypted or len(reader.pages) > 100:
            raise ValueError("不支持加密PDF或超过100页的PDF")
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
    else:
        raise ValueError("查重仅支持UTF-8 TXT/MD、DOCX、文字型PDF")
    if not text.strip():
        raise ValueError("未提取到文本；扫描件需先转为文字文档")
    if len(text) > 100000:
        raise ValueError("单篇文本不得超过10万字符")
    return text


def tokenize(text):
    import jieba

    return [
        s.lower()
        for s in jieba.lcut(text)
        if re.search(r"[\w\u4e00-\u9fff]", s) and s not in {"的", "了", "和", "是", "在", "与", "及", "或"}
    ]


def similarities(texts):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    matrix = TfidfVectorizer(tokenizer=tokenize, token_pattern=None, lowercase=False).fit_transform(texts)
    return cosine_similarity(matrix)
