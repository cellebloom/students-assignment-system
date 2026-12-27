"""Small-class text comparison; no network, OCR or code plagiarism claims."""

import re
import zipfile
from difflib import SequenceMatcher
from pathlib import Path

# Single source of truth: extensions the document-based extractor can parse.
# Code files (and doc/zip) are excluded from document plagiarism workflows;
# upload/download support for them is unaffected.
EXTRACTABLE_EXTENSIONS = frozenset({"txt", "md", "docx", "pdf"})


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


def _token_spans(text):
    """Return normalized comparison tokens together with their source offsets."""
    import jieba

    stopwords = {"的", "了", "和", "是", "在", "与", "及", "或"}
    spans = []
    for word, start, end in jieba.tokenize(text):
        normalized = word.lower().strip()
        if normalized and normalized not in stopwords and re.search(r"[\w\u4e00-\u9fff]", normalized):
            spans.append((normalized, start, end))
    return spans


def matching_fragments(left_text, right_text, min_tokens=3, max_fragments=8):
    """Locate substantial shared token sequences and preserve character offsets."""
    if left_text and left_text == right_text:
        return [{"left_start": 0, "left_end": len(left_text),
                 "right_start": 0, "right_end": len(right_text)}]
    left = _token_spans(left_text)
    right = _token_spans(right_text)
    if not left or not right:
        return []

    matcher = SequenceMatcher(
        None,
        [item[0] for item in left],
        [item[0] for item in right],
        autojunk=False,
    )
    fragments = []
    for block in matcher.get_matching_blocks():
        if block.size < min_tokens:
            continue
        left_start, left_end = left[block.a][1], left[block.a + block.size - 1][2]
        right_start, right_end = right[block.b][1], right[block.b + block.size - 1][2]
        # Ignore very short common phrases even when jieba splits them into several tokens.
        if min(left_end - left_start, right_end - right_start) < 8:
            continue
        fragments.append({
            "left_start": left_start,
            "left_end": left_end,
            "right_start": right_start,
            "right_end": right_end,
        })

    fragments.sort(
        key=lambda item: min(
            item["left_end"] - item["left_start"],
            item["right_end"] - item["right_start"],
        ),
        reverse=True,
    )
    return fragments[:max_fragments]


def fragment_excerpt(text, start, end, context=70):
    """Create a compact, highlight-ready excerpt around a matched range."""
    excerpt_start = max(0, start - context)
    excerpt_end = min(len(text), end + context)
    return {
        "before": ("…" if excerpt_start else "") + text[excerpt_start:start],
        "match": text[start:end],
        "after": text[end:excerpt_end] + ("…" if excerpt_end < len(text) else ""),
    }


def similarities(texts, current=None):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    matrix = TfidfVectorizer(tokenizer=tokenize, token_pattern=None, lowercase=False).fit_transform(texts)
    return cosine_similarity(matrix if current is None else matrix[current], matrix)
