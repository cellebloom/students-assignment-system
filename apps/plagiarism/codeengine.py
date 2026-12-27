"""Stage 2: language-aware code tokenization and normalization.

Pure functions only: no network, no database, no execution of source code.
All uploaded source is treated as untrusted text.

Design notes
============
* Comments are removed from comparison tokens; string literal contents are
  preserved (as opaque ``STR`` tokens) because distinctive string content is
  itself copying evidence.
* Identifier names are preserved by default (no normalization) per product
  decision; identifier renaming therefore lowers similarity, which is reported
  honestly.
* Token records carry ``line`` (1-based source line) so matched fragments can
  be mapped back to the original file for teacher display.
* Every language uses its own lexical rules; one language's parser rules are
  never applied to another language's source.
* Malformed or ambiguous syntax is not "repaired": tokenization is lexical, so
  it tolerates broken syntax, but callers must not claim semantic parsing.
"""

import re
from pathlib import Path

# Extensions the code engine understands, mirroring the upload allowlist in
# apps/submissions/services.py (CODE_EXTENSIONS). Kept separate so the upload
# allowlist remains the single authority for what may be uploaded.
CODE_TOKEN_EXTENSIONS = frozenset({"py", "js", "java", "c", "cpp", "h", "hpp"})

LANGUAGE_BY_SUFFIX = {
    "py": "python",
    "js": "javascript",
    "java": "java",
    "c": "c",
    "cpp": "cpp",
    "h": "c",
    "hpp": "cpp",
}

MAX_CODE_FILE_BYTES = 10 * 1024 * 1024      # aligns with the upload limit
MAX_CODE_CHARS = 100_000                    # aligns with extract_text limits

# Token kinds
KEYWORD = "kw"
IDENT = "id"
NUMBER = "num"
STRING = "str"
OPERATOR = "op"

# Per-language keyword sets (enough to distinguish structural words; kept
# conservative — unknown words simply become identifiers).
KEYWORDS = {
    "python": {
        "False", "None", "True", "and", "as", "assert", "async", "await",
        "break", "class", "continue", "def", "del", "elif", "else", "except",
        "finally", "for", "from", "global", "if", "import", "in", "is",
        "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try",
        "while", "with", "yield",
    },
    "javascript": {
        "async", "await", "break", "case", "catch", "class", "const",
        "continue", "default", "delete", "do", "else", "export", "extends",
        "finally", "for", "function", "if", "import", "in", "instanceof",
        "let", "new", "of", "return", "static", "super", "switch", "this",
        "throw", "try", "typeof", "var", "void", "while", "yield",
    },
    "java": {
        "abstract", "assert", "boolean", "break", "byte", "case", "catch",
        "char", "class", "const", "continue", "default", "do", "double",
        "else", "enum", "extends", "final", "finally", "float", "for", "goto",
        "if", "implements", "import", "instanceof", "int", "interface", "long",
        "native", "new", "package", "private", "protected", "public",
        "return", "short", "static", "strictfp", "super", "switch",
        "synchronized", "this", "throw", "throws", "transient", "try", "void",
        "volatile", "while",
    },
    # C and C++ share a keyword core; C++ adds its own. Distinct string/comment
    # handling is done in the scanner below.
    "c": {
        "auto", "break", "case", "char", "const", "continue", "default",
        "do", "double", "else", "enum", "extern", "float", "for", "goto",
        "if", "inline", "int", "long", "register", "restrict", "return",
        "short", "signed", "sizeof", "static", "struct", "switch", "typedef",
        "union", "unsigned", "void", "volatile", "while",
    },
}
KEYWORDS["cpp"] = KEYWORDS["c"] | {
    "alignas", "alignof", "and", "asm", "bool", "catch", "class",
    "compl", "constexpr", "const_cast", "decltype", "delete", "dynamic_cast",
    "explicit", "export", "false", "friend", "inline", "mutable",
    "namespace", "new", "noexcept", "nullptr", "operator", "private",
    "protected", "public", "reinterpret_cast", "static_assert",
    "static_cast", "template", "this", "throw", "true", "try",
    "typeid", "typename", "using", "virtual",
}


class CodeTokenError(Exception):
    """Raised when the source cannot be safely tokenized (encoding, size)."""


class Token:
    """One lexical token with its original source position."""

    __slots__ = ("kind", "value", "line", "start", "end")

    def __init__(self, kind, value, line, start, end):
        self.kind = kind
        self.value = value
        self.line = line
        self.start = start
        self.end = end

    def __repr__(self):  # pragma: no cover - debug aid
        return f"Token({self.kind},{self.value!r},line={self.line})"


def language_for(filename: str) -> str | None:
    """Map a filename to a language name; None when unsupported."""
    suffix = Path(filename).suffix.lower().lstrip(".")
    return LANGUAGE_BY_SUFFIX.get(suffix)


def read_source(path) -> str:
    """Read a stored source file with explicit limits and encoding rules.

    Raises CodeTokenError for oversized or undecodable input. Never truncates.
    """
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_CODE_FILE_BYTES:
        raise CodeTokenError(f"代码文件上限为{MAX_CODE_FILE_BYTES // (1024 * 1024)}MB")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CodeTokenError("源代码必须使用 UTF-8 编码") from exc
    if len(text) > MAX_CODE_CHARS:
        raise CodeTokenError(f"单篇源代码不得超过{MAX_CODE_CHARS}字符")
    return text


class _Scanner:
    """Lexical scanner shared by all languages with per-language config."""

    def __init__(self, language: str, text: str):
        self.language = language
        self.text = text
        self.pos = 0
        self.line = 1
        self.tokens: list[Token] = []
        self.keywords = KEYWORDS[language]
        # C/C++ treat #include/#define lines as single preprocessor tokens so
        # macro-heavy but semantically identical files stay comparable.
        self.preprocessor = language in {"c", "cpp"}
        self.raw_strings = language == "cpp"
        self.template_literals = language == "javascript"

    def _emit(self, kind, value, start):
        self.tokens.append(Token(kind, value, self.line, start, self.pos))

    def _error(self, message):
        raise CodeTokenError(f"{message}（第 {self.line} 行）")

    def _skip_comment_or_string(self) -> bool:
        """Consume comments (dropped) and string literals (emitted as STR).

        Returns True when something was consumed.
        """
        text, start = self.text, self.pos
        ch = text[start] if start < len(text) else ""

        # Line comments
        if text.startswith("//", start):
            end = text.find("\n", start)
            self.pos = len(text) if end == -1 else end  # newline handled below
            return True
        if self.language == "python" and ch == "#":
            end = text.find("\n", start)
            self.pos = len(text) if end == -1 else end
            return True

        # Block comments
        if text.startswith("/*", start):
            end = text.find("*/", start + 2)
            if end == -1:
                self._error("注释未闭合")
            self.line += text.count("\n", start, end)
            self.pos = end + 2
            return True

        # Python triple-quoted strings (may act as docstrings but are strings)
        if self.language == "python" and text.startswith(('"""', "'''"), start):
            quote = text[start:start + 3]
            end = text.find(quote, start + 3)
            if end == -1:
                self._error("字符串未闭合")
            self.line += text.count("\n", start, end)
            body = text[start + 3:end]
            self.pos = end + 3
            self._emit(STRING, body, start)
            return True

        # C++ raw strings R"delim( ... )delim"
        if self.raw_strings and ch == "R":
            match = re.match(r'R"([^()\\\s]*)\(', text[start:])
            if match:
                delim = match.group(1)
                closing = f"){delim}\""
                end = text.find(closing, start + match.end())
                if end == -1:
                    self._error("原始字符串未闭合")
                self.line += text.count("\n", start, end)
                body = text[start + match.end():end]
                self.pos = end + len(closing)
                self._emit(STRING, body, start)
                return True

        # JavaScript template literals `...${...}...`
        if self.template_literals and ch == "`":
            i = start + 1
            while i < len(text):
                c = text[i]
                if c == "\\" and i + 1 < len(text):
                    i += 2
                    continue
                if c == "`":
                    body = text[start + 1:i]
                    self.line += text.count("\n", start, i)
                    self.pos = i + 1
                    self._emit(STRING, body, start)
                    return True
                if c == "\n":
                    self.line += 1
                i += 1
            self._error("模板字符串未闭合")

        # Quoted strings / char literals
        if ch in {"'", '"'}:
            quote = ch
            i = start + 1
            while i < len(text):
                c = text[i]
                if c == "\\" and i + 1 < len(text):
                    i += 2  # skip escaped character (e.g. \" \\ \n)
                    continue
                if c == quote:
                    body = text[start + 1:i]
                    self.line += text.count("\n", start, i)
                    self.pos = i + 1
                    self._emit(STRING, body, start)
                    return True
                if c == "\n":
                    # Unterminated single-line string: report, never guess.
                    self._error("字符串未闭合")
                i += 1
            self._error("字符串未闭合")
        return False

    def _scan_preprocessor(self):
        # Position is at '#'; consume to end of line, honouring line comments.
        start = self.pos
        end = self.text.find("\n", start)
        end = len(self.text) if end == -1 else end
        value = self.text[start:end].rstrip()
        self.line += self.text.count("\n", start, end)
        self.pos = end
        self._emit(OPERATOR, value, start)

    def scan(self) -> list[Token]:
        text = self.text
        length = len(text)
        ident_start = re.compile(r"[A-Za-z_$]")
        number_start = re.compile(r"[0-9]")
        while self.pos < length:
            start = self.pos
            ch = text[self.pos]

            # Whitespace
            if ch in " \t\r\n":
                if ch == "\n":
                    self.line += 1
                self.pos += 1
                continue

            if self._skip_comment_or_string():
                continue

            if self.preprocessor and ch == "#":
                self._scan_preprocessor()
                continue

            # Identifiers / keywords (Python allows unicode identifiers;
            # JS/Java/C/C++ ASCII, but accepting unicode is harmless here)
            if ident_start.match(ch) or ("\u4e00" <= ch <= "\u9fff"):
                i = start + 1
                while i < length and (text[i].isalnum() or text[i] in "_$" or "\u4e00" <= text[i] <= "\u9fff"):
                    i += 1
                word = text[start:i]
                kind = KEYWORD if word in self.keywords else IDENT
                self.pos = i
                self._emit(kind, word, start)
                continue

            # Numbers (integer/float/hex-lite; enough for similarity work)
            if number_start.match(ch):
                i = start + 1
                while i < length and (text[i].isalnum() or text[i] in "._"):
                    i += 1
                self.pos = i
                self._emit(NUMBER, text[start:i], start)
                continue

            # Multi-character operators (longest match first)
            for op in ("<<=", ">>=", "...", "===", "!==", "**=", "&&", "||",
                       "==", "!=", "<=", ">=", "<<", ">>", "++", "--", "+=",
                       "-=", "*=", "/=", "%=", "&=", "|=", "^=", "->", "::",
                       "=>", "<<="):
                if text.startswith(op, start):
                    self.pos = start + len(op)
                    self._emit(OPERATOR, op, start)
                    break
            else:
                self.pos = start + 1
                self._emit(OPERATOR, ch, start)
        return self.tokens


def tokenize_code(source: str, language: str) -> list[Token]:
    """Tokenize source text for the given language. Pure function."""
    if language not in KEYWORDS:
        raise CodeTokenError(f"不支持的语言：{language}")
    scanner = _Scanner(language, source)
    return scanner.scan()


def comparable_tokens(tokens: list[Token]) -> list[Token]:
    """Tokens used for similarity: everything except pure operators/delimiters.

    String literals collapse to a fixed marker so identical literal *contents*
    do not dominate the score, while their presence still counts structurally.
    Identifiers keep original names (normalization disabled by design).
    """
    return [
        t for t in tokens
        if t.kind in {KEYWORD, IDENT, NUMBER, STRING}
    ]


def comparable_values(tokens: list[Token]) -> list[str]:
    """Comparison values with string contents collapsed to a marker."""
    return [t.value if t.kind != STRING else "<STR>" for t in comparable_tokens(tokens)]
