"""Web source comparison: query a search engine and score matches by token overlap.

This is a best-effort *snippet-level* comparison, not a web crawler. It only
looks at the search result title/snippet returned for a handful of long
sentences. Search engines can block or rate-limit requests, so every failure is
reported instead of being silently treated as "no match".
"""
from __future__ import annotations

import html
import re
import urllib.parse
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings

from .engine import tokenize

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
MAX_QUERIES_PER_VERSION = 6
ALLOWED_URL_SCHEMES = {"http", "https"}


class WebSearchError(Exception):
    """The search provider could not be reached or returned unusable HTML."""


def _clean(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def safe_result_url(url) -> str | None:
    """Return the URL when it is a syntactically valid http(s) URL, else None."""
    if not isinstance(url, str):
        return None
    text = url.strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ALLOWED_URL_SCHEMES:
        return None
    if not parts.hostname:
        return None
    try:
        parts.port
    except ValueError:
        return None
    return text


def normalize_url(url: str) -> str:
    """Canonical grouping key for a source URL (scheme/host case, fragment, default port, trailing slash)."""
    text = (url or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if not host:
        return text
    netloc = host
    try:
        port = parts.port
    except ValueError:
        port = None
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    if port and not default_port:
        netloc = f"{netloc}:{port}"
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _parse_360(page: str) -> list[dict]:
    results = []
    seen = set()
    for block in re.split(r'<li[^>]*class="res-list[^"]*"', page)[1:]:
        block = block.split("</li>")[0]
        title_match = re.search(r'<h3[^>]*class="res-title"[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not title_match:
            continue
        title = _clean(title_match.group(2))
        if not title:
            continue
        # 360 wraps outbound links; data-mdurl carries the real destination.
        real = re.search(r'data-mdurl="([^"]+)"', block)
        link = html.unescape(real.group(1)) if real else html.unescape(title_match.group(1))
        snippet_match = re.search(r'<span[^>]*class="res-list-summary"[^>]*>(.*?)</span>', block, re.S)
        if snippet_match is None:
            snippet_match = re.search(r'<p[^>]*class="res-desc"[^>]*>(.*?)</p>', block, re.S)
        snippet = _clean(snippet_match.group(1)) if snippet_match else ""
        if not snippet:
            continue
        key = normalize_url(link)
        if key in seen:
            continue
        seen.add(key)
        results.append({"title": title, "url": link, "snippet": snippet})
    return results


def _parse_bing(page: str) -> list[dict]:
    results = []
    seen = set()
    for block in re.split(r'<li class="b_algo"', page)[1:]:
        block = block.split("</li>")[0]
        title_match = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not title_match:
            continue
        title = _clean(title_match.group(2))
        snippet_match = re.search(r'<p[^>]*class="[^"]*b_lineclamp[^"]*"[^>]*>(.*?)</p>', block, re.S)
        snippet = _clean(snippet_match.group(1)) if snippet_match else ""
        if not title or not snippet:
            continue
        link = html.unescape(title_match.group(1))
        key = normalize_url(link)
        if key in seen:
            continue
        seen.add(key)
        results.append({"title": title, "url": link, "snippet": snippet})
    return results


def search(query: str, *, template: str | None = None, timeout: int | None = None) -> list[dict]:
    template = template or getattr(settings, "WEB_SEARCH_URL_TEMPLATE", "https://www.so.com/s?q={query}")
    timeout = timeout or int(getattr(settings, "WEB_SEARCH_TIMEOUT", 10))
    url = template.format(query=urllib.parse.quote(query))
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            page = response.read().decode("utf-8", errors="ignore")
    except Exception as exc:  # noqa: BLE001 - reported through the task error
        raise WebSearchError(f"搜索服务请求失败：{type(exc).__name__}") from exc
    if "so.com" in url:
        return _parse_360(page)
    if "bing.com" in url:
        return _parse_bing(page)
    raise WebSearchError("不支持的搜索服务地址，请设置 WEB_SEARCH_URL_TEMPLATE")


def query_sentences(text: str, limit: int = MAX_QUERIES_PER_VERSION) -> list[str]:
    """Pick long, distinctive sentences worth searching for."""
    parts = re.split(r"[。！？!?;\n]+", text or "")
    candidates = []
    seen = set()
    for part in parts:
        cleaned = part.strip()
        if not (12 <= len(cleaned) <= 120):
            continue
        tokens = tokenize(cleaned)
        if len(tokens) < 4:
            continue
        key = " ".join(tokens)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((len(tokens), cleaned))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [text for _, text in candidates[:limit]]


def token_containment(sentence: str, snippet: str) -> float:
    """Share of the sentence's meaningful tokens that also occur in the snippet."""
    wanted = set(tokenize(sentence))
    if not wanted:
        return 0.0
    found = set(tokenize(snippet)) & wanted
    return len(found) / len(wanted)
