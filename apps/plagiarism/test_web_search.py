"""Unit tests for web search parsing and sentence scoring (no network access)."""
from __future__ import annotations

from django.test import SimpleTestCase

from apps.plagiarism.websearch import (
    _parse_360,
    _parse_bing,
    normalize_url,
    query_sentences,
    safe_result_url,
    token_containment,
)

HTML_360 = """
<ul class="result">
<li class="res-list">
  <h3 class="res-title"><a href="https://www.so.com/link?url=x">数据库事务讲解</a></h3>
  <span class="res-list-summary">数据库事务具有原子性一致性隔离性和持久性，事务把多条操作视为一个整体</span>
  <a data-mdurl="https://example.com/a">详情</a>
</li>
<li class="res-list">
  <h3 class="res-title"><a href="https://www.so.com/link?url=y">另一篇</a></h3>
  <p class="res-desc">事务提交与回滚的示例</p>
  <a data-mdurl="https://example.com/b">详情</a>
</li>
</ul>
"""

HTML_BING = """
<ol id="b_results">
<li class="b_algo">
  <h2><a href="https://example.com/one">数据库事务&nbsp;讲解</a></h2>
  <p class="b_lineclamp2">数据库事务具有原子性一致性隔离性和持久性</p>
</li>
<li class="b_algo">
  <h2><a href="https://example.com/two">无摘要结果</a></h2>
</li>
</ol>
"""


class ParserTests(SimpleTestCase):
    def test_parse_360_extracts_title_url_snippet(self):
        results = _parse_360(HTML_360)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "数据库事务讲解")
        self.assertEqual(results[0]["url"], "https://example.com/a")
        self.assertEqual(results[1]["url"], "https://example.com/b")
        self.assertIn("原子性", results[0]["snippet"])

    def test_parse_360_unescapes_entities_and_handles_empty(self):
        page = HTML_360.replace("数据库事务讲解", "A &amp; B &lt;tag&gt;")
        self.assertEqual(_parse_360(page)[0]["title"], "A & B <tag>")
        self.assertEqual(_parse_360(""), [])
        self.assertEqual(_parse_360("<html><body>no results</body></html>"), [])

    def test_parse_360_skips_malformed_blocks(self):
        broken = '<li class="res-list"><h3 class="res-title"><a href="x">only title</a></h3></li>'
        self.assertEqual(_parse_360(broken), [])
        mixed = broken + HTML_360.split("</ul>")[0].replace(
            '<ul class="result">\n<li class="res-list">', "", 1
        )
        self.assertEqual(len(_parse_360(mixed)), 1)

    def test_parse_360_deduplicates_same_normalized_url(self):
        duplicate = HTML_360.replace("https://example.com/b", "https://example.com/a/")
        duplicate = duplicate.replace("https://www.so.com/link?url=x", "https://www.so.com/link?url=z")
        results = _parse_360(duplicate)
        self.assertEqual([item["url"] for item in results], ["https://example.com/a"])

    def test_parse_bing_extracts_title_url_snippet(self):
        results = _parse_bing(HTML_BING)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://example.com/one")
        self.assertIn("数据库事务", results[0]["title"])
        self.assertIn("原子性", results[0]["snippet"])

    def test_parse_bing_empty_and_malformed(self):
        self.assertEqual(_parse_bing(""), [])
        self.assertEqual(_parse_bing("<li class=\"b_algo\"><h2><a href=\"x\">t</a></h2></li>"), [])
        self.assertEqual(_parse_bing("garbage <<<>>>"), [])

    def test_parse_bing_deduplicates_and_keeps_order(self):
        page = HTML_BING.replace("https://example.com/two", "https://example.com/one")
        page = page.replace("无摘要结果", "重复结果")
        results = _parse_bing(page)
        self.assertEqual([item["url"] for item in results], ["https://example.com/one"])

    def test_safe_result_url_rules(self):
        self.assertEqual(safe_result_url(" https://example.com/a "), "https://example.com/a")
        self.assertEqual(safe_result_url("http://example.com"), "http://example.com")
        for bad in ("", "   ", None, "javascript:alert(1)", "data:text/html,x",
                    "file:///etc/passwd", "ftp://example.com/a", "//example.com/a",
                    "https://", "https://example .com/a", "http://exa mple.com"):
            with self.subTest(url=bad):
                self.assertIsNone(safe_result_url(bad))

    def test_normalize_url_unifies_equivalent_forms(self):
        self.assertEqual(normalize_url("HTTPS://Example.com:443/a/"),
                         normalize_url("https://example.com/a"))
        self.assertEqual(normalize_url("http://example.com:80"),
                         normalize_url("http://example.com/"))
        self.assertNotEqual(normalize_url("https://example.com/Path"),
                            normalize_url("https://example.com/path"))
        self.assertNotEqual(normalize_url("https://example.com/a?x=1"),
                            normalize_url("https://example.com/a?x=2"))
        self.assertEqual(normalize_url("https://example.com/a?x=1#frag"),
                         normalize_url("https://example.com/a?x=1"))


class SentenceSelectionTests(SimpleTestCase):
    def test_selects_at_most_six_sentences_by_token_count(self):
        text = "。".join(
            f"第{i}句关于数据库事务原子性与一致性的描述文字内容，确保每个句子的分词数量各不相同" for i in range(10)
        )
        sentences = query_sentences(text)
        self.assertEqual(len(sentences), 6)
        self.assertTrue(all(12 <= len(s) <= 120 for s in sentences))

    def test_short_and_too_long_sentences_are_dropped(self):
        short = "短句。"
        long_sentence = "数据库事务具有原子性" * 20
        text = short + long_sentence + "。" + "数据库事务具有原子性一致性和持久性，事务把多条操作视为一个整体。"
        sentences = query_sentences(text)
        self.assertEqual(sentences, ["数据库事务具有原子性一致性和持久性，事务把多条操作视为一个整体"])

    def test_duplicate_sentences_are_collapsed(self):
        sentence = "数据库事务具有原子性一致性和持久性，事务把多条操作视为一个整体"
        sentences = query_sentences((sentence + "。") * 3)
        self.assertEqual(len(sentences), 1)

    def test_empty_text_and_punctuation_only(self):
        self.assertEqual(query_sentences(""), [])
        self.assertEqual(query_sentences("。。。！！！"), [])

    def test_limit_argument_is_respected(self):
        text = "。".join(
            f"第{i}句关于数据库事务原子性与一致性以及持久性的不同描述内容文字" for i in range(5)
        )
        self.assertEqual(len(query_sentences(text, limit=2)), 2)


class TokenContainmentTests(SimpleTestCase):
    def test_full_overlap_is_one(self):
        sentence = "数据库事务具有原子性一致性和持久性"
        self.assertEqual(token_containment(sentence, sentence), 1.0)

    def test_no_overlap_is_zero(self):
        self.assertEqual(token_containment("数据库事务原子性", "计算机网络分层模型协议栈"), 0.0)

    def test_partial_overlap_is_between_zero_and_one(self):
        sentence = "数据库事务具有原子性一致性和持久性"
        snippet = "数据库事务具有原子性和持久性"
        score = token_containment(sentence, snippet)
        self.assertGreater(score, 0)
        self.assertLess(score, 1)

    def test_empty_inputs_are_zero(self):
        self.assertEqual(token_containment("", "数据库"), 0.0)
        self.assertEqual(token_containment("数据库事务", ""), 0.0)
        self.assertEqual(token_containment("的", "的"), 0.0)
