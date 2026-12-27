"""Stage 2: code tokenization tests (pure functions, no DB)."""
import tempfile
from pathlib import Path

from django.test import SimpleTestCase

from apps.plagiarism import codeengine
from apps.plagiarism.codeengine import (
    CodeTokenError,
    comparable_values,
    language_for,
    read_source,
    tokenize_code,
)


def values_of(source, language):
    return comparable_values(tokenize_code(source, language))


class LanguageDetectionTests(SimpleTestCase):
    def test_languages(self):
        self.assertEqual(language_for("a.py"), "python")
        self.assertEqual(language_for("b.JS"), "javascript")
        self.assertEqual(language_for("Main.java"), "java")
        self.assertEqual(language_for("x.c"), "c")
        self.assertEqual(language_for("x.cpp"), "cpp")
        self.assertEqual(language_for("x.h"), "c")
        self.assertEqual(language_for("x.hpp"), "cpp")
        self.assertIsNone(language_for("x.txt"))
        self.assertIsNone(language_for("noext"))


class PythonTokenTests(SimpleTestCase):
    def test_comments_removed_strings_kept(self):
        values = values_of("# this is a comment\nprint('hello world')\n", "python")
        self.assertNotIn("this", values)
        self.assertIn("print", values)
        # string collapsed to marker
        self.assertEqual(values.count("<STR>"), 1)

    def test_triple_quoted_docstring_is_one_string_token(self):
        values = values_of('"""\nmulti\nline\n"""\nx = 1\n', "python")
        self.assertEqual(values.count("<STR>"), 1)
        self.assertIn("x", values)

    def test_keywords_and_identifiers(self):
        values = values_of("def greet(name):\n    return name\n", "python")
        self.assertIn("def", values)
        self.assertIn("return", values)
        self.assertIn("greet", values)
        self.assertIn("name", values)

    def test_identifiers_preserved_not_normalized(self):
        left = values_of("total = alpha + beta\n", "python")
        right = values_of("total = gamma + delta\n", "python")
        self.assertEqual(left[-2:], ["alpha", "beta"])
        self.assertEqual(right[-2:], ["gamma", "delta"])

    def test_escaped_quote_in_string(self):
        values = values_of(r"s = 'it\'s fine'", "python")
        self.assertEqual(values.count("<STR>"), 1)

    def test_unicode_identifiers(self):
        values = values_of("def 你好(世界):\n    return 世界\n", "python")
        self.assertIn("你好", values)
        self.assertIn("世界", values)

    def test_line_numbers(self):
        tokens = tokenize_code("a = 1\nb = 2\nc = 3\n", "python")
        self.assertEqual([t.line for t in tokens if t.value == "b"], [2])
        self.assertEqual(tokens[-1].line, 3)

    def test_unterminated_string_raises(self):
        with self.assertRaises(CodeTokenError):
            tokenize_code("s = 'no close\n", "python")

    def test_unterminated_comment_raises(self):
        with self.assertRaises(CodeTokenError):
            tokenize_code("x = 1\n'''never closed", "python")

    def test_empty_source_yields_no_tokens(self):
        self.assertEqual(values_of("", "python"), [])


class JavaScriptTokenTests(SimpleTestCase):
    def test_line_and_block_comments(self):
        values = values_of("// note\nlet x = 1; /* block */ let y = 2;\n", "javascript")
        self.assertNotIn("note", values)
        self.assertIn("let", values)
        self.assertIn("x", values)
        self.assertIn("y", values)

    def test_template_literal_is_string(self):
        values = values_of("const msg = `hello ${name}`;\n", "javascript")
        self.assertEqual(values.count("<STR>"), 1)
        self.assertIn("const", values)


class JavaTokenTests(SimpleTestCase):
    def test_class_tokens(self):
        values = values_of("public class Main { static void main() {} }\n", "java")
        self.assertIn("public", values)
        self.assertIn("class", values)
        self.assertIn("Main", values)

    def test_char_literal(self):
        values = values_of("char c = 'x';\n", "java")
        self.assertEqual(values.count("<STR>"), 1)


class CTokenTests(SimpleTestCase):
    def test_preprocessor_is_single_token(self):
        tokens = tokenize_code("#include <stdio.h>\nint main(void){return 0;}\n", "c")
        pre = [t for t in tokens if t.value.startswith("#include")]
        self.assertEqual(len(pre), 1)
        values = [t.value for t in tokens]
        self.assertIn("int", values)
        self.assertIn("main", values)

    def test_block_comment_multiline(self):
        values = values_of("/* start\nmiddle\nend */ int x;\n", "c")
        self.assertNotIn("middle", values)
        self.assertIn("int", values)
        # tokens after the comment carry correct line numbers
        tokens = tokenize_code("/* a\nb */\nint y;\n", "c")
        self.assertEqual([t.line for t in tokens if t.value == "int"], [3])


class CppTokenTests(SimpleTestCase):
    def test_raw_string(self):
        values = values_of('auto s = R"(hello(1)world)";\n', "cpp")
        self.assertEqual(values.count("<STR>"), 1)

    def test_multi_char_operators(self):
        tokens = tokenize_code("a <<= b; c != d;\n", "cpp")
        values = [t.value for t in tokens]
        self.assertIn("<<=", values)
        self.assertIn("!=", values)
        # operators are captured with correct kinds
        self.assertIn("<<=", [t.value for t in tokens if t.kind == codeengine.OPERATOR])


class ReadSourceTests(SimpleTestCase):
    def test_utf8_bom(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.py"
            path.write_bytes(b"\xef\xbb\xbfprint(1)\n")
            self.assertEqual(read_source(path), "print(1)\n")

    def test_invalid_encoding(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.py"
            path.write_bytes(b"\xff\xfe\xff")
            with self.assertRaises(CodeTokenError):
                read_source(path)

    def test_oversized(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.py"
            path.write_bytes(b"x" * (codeengine.MAX_CODE_FILE_BYTES + 1))
            with self.assertRaises(CodeTokenError):
                read_source(path)

    def test_char_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.py"
            path.write_text("x" * (codeengine.MAX_CODE_CHARS + 1), encoding="utf-8")
            with self.assertRaises(CodeTokenError):
                read_source(path)

    def test_malformed_source_is_lexically_tolerated(self):
        # Lexical scanning does not require valid syntax.
        values = values_of("def broken(:\n    )\n", "python")
        self.assertIn("def", values)
