"""Blind one baseline/treatment pair for reviewers.

Copies the two submissions into ``A/`` and ``B/`` folders in a seeded random
order, deletes protocol files, tool caches, and build outputs, scans what is
left for protocol text, and writes the sealed mapping outside the review
folders. Leaks are only reported, never edited out.

``--strip-mode`` picks how much is removed:

- ``standard`` (the default here) keeps the source text as written.
- ``code-only`` also removes the builder's own test files, binaries and prose
  notes, and strips comments and docstrings from source files without changing
  what the code does (Python files are re-printed from their syntax tree).
  When any file cannot be stripped safely, both sides are copied in
  ``standard`` mode and the file is listed under ``strip_errors``. This hides
  the style of tests and comments, the main tells of which side followed a
  written process.

The mapping records the ``strip_mode`` used and the ``requested_strip_mode``
so the report can state them.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import fnmatch
import json
import random
import re
import shutil
import sys
from pathlib import Path, PurePosixPath
from typing import NamedTuple

MAPPING_NAME = "sealed-mapping.json"
STRIP_MODES: tuple[str, ...] = ("standard", "code-only")

# Folders removed at any depth (protocol context and tool caches).
STRIPPED_DIRS: frozenset[str] = frozenset(
    {
        ".polyglot-context",
        ".git",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
    }
)
# Build output folders removed only at the submission root, so a real source
# folder such as ``src/build/`` is kept.
ROOT_ONLY_STRIPPED_DIRS: frozenset[str] = frozenset({"target", "build", "dist"})
# Exact file names removed from every copy. ``.polyglot-eval-workspace`` is the
# marker ``run-eval.py`` writes into every workspace (both arms), so it would
# otherwise flag every pair as a leak.
STRIPPED_FILES: frozenset[str] = frozenset(
    {"AGENTS.md", "GATES.md", "PROMPT.md", ".polyglot-eval-workspace"}
)
# File name patterns removed from every copy.
STRIPPED_GLOBS: tuple[str, ...] = ("*.log",)

# Lower-case text that reveals the protocol if it survives in a submission.
LEAK_MARKERS: tuple[str, ...] = (
    "polyglot",
    "edge-case matrix",
    "edge-case protocol",
    "mutation probe",
    "red run",
    "g4 tests",
    ".polyglot-context",
    "small-model-execution-loop",
    "pre-codegen-checklist",
    "do-not-generate-policy",
    "universal-guardrails",
    "three-mutant",
)


# One pattern per marker; a letter or digit may not come right before the match,
# so "scored run" does not trigger "red run". Suffixes are allowed, so plural
# and past forms such as "polyglots" and "red runs" are still caught.
LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (m, re.compile(rf"(?<![a-z0-9]){re.escape(m)}", re.IGNORECASE))
    for m in LEAK_MARKERS
)

# --------------------------------------------------------------------------- #
# Code-only mode: what counts as a builder test or a note
# --------------------------------------------------------------------------- #

# Folders that hold builder tests, removed at any depth in code-only mode.
TEST_DIR_NAMES: frozenset[str] = frozenset(
    {"test", "tests", "__tests__", "spec", "specs"}
)
# Tool output a test run leaves behind, removed in code-only mode.
RUN_OUTPUT_DIRS: frozenset[str] = frozenset(
    {".hypothesis", ".nyc_output", "coverage", "htmlcov"}
)
TEST_DIR_GLOBS: tuple[str, ...] = ("*.Tests", "*.Test")
# Builder test files by name, in any folder, removed in code-only mode.
TEST_FILE_GLOBS: tuple[str, ...] = (
    "test_*",
    "*_test.*",
    "*.test.*",
    "*.spec.*",
    "conftest.py",
    "*Test.java",
    "*Tests.java",
    "*Test.cs",
    "*Tests.cs",
    ".coverage*",
)
# ``.txt`` files that build tools read; every other one is treated as a note.
BUILD_TEXT_GLOBS: tuple[str, ...] = (
    "CMakeLists.txt",
    "requirements*.txt",
    "constraints*.txt",
)
# Prose files, removed in code-only mode: notes can describe the process.
DOC_SUFFIXES: frozenset[str] = frozenset({".md", ".markdown", ".rst", ".adoc"})

# --------------------------------------------------------------------------- #
# Code-only mode: comment syntax
# --------------------------------------------------------------------------- #

# Rust items compiled only for tests: ``#[cfg(test)]`` and ``#[test]`` (also
# ``#[tokio::test]`` and similar), and a whole file marked ``#![cfg(test)]``.
RUST_TEST_ATTR_RE = re.compile(
    r"#\[\s*(?:cfg\s*\(\s*test\s*\)|(?:[A-Za-z_]\w*\s*::\s*)*test)\s*\]"
)
RUST_TEST_FILE_RE = re.compile(r"#!\[\s*cfg\s*\(\s*test\s*\)\s*\]")
# Whole items a test attribute can be removed with. Anything else it can sit on
# (a field, a variant, a match arm, a statement) is left alone.
RUST_ITEM_RE = re.compile(
    r"(?:\s*#\[(?:[^\[\]]|\[[^\[\]]*\])*\])*"
    r"\s*(?:pub(?:\s*\([^)]*\))?\s+)?"
    r"(?:(?:async|unsafe|const|extern(?:\s+_+)?)\s+)*"
    r"(?P<kind>fn|mod|impl|use|struct|enum|union|trait|macro_rules)\b"
)
# After one of these tokens ``/`` divides and ``<`` compares; after any other
# token they start a JavaScript regular expression or a JSX element.
VALUE_TOKENS: frozenset[str] = frozenset({"ident", "num", "str", "close"})
# Keywords after which a JavaScript ``/`` starts a regular expression.
JS_REGEX_KEYWORDS: frozenset[str] = frozenset(
    {
        "return",
        "typeof",
        "instanceof",
        "in",
        "of",
        "new",
        "delete",
        "void",
        "throw",
        "case",
        "do",
        "else",
        "yield",
        "await",
    }
)
CPP_RAW_PREFIXES: frozenset[str] = frozenset({"R", "LR", "uR", "UR", "u8R"})
RUST_RAW_PREFIXES: frozenset[str] = frozenset({"r", "br", "cr"})
WHITESPACE = " \t\r\n"
WHITESPACE_RE = re.compile(r"[ \t\r\n]+")
SPACES_RE = re.compile(r"[ \t]*")
BLANK_REST_RE = re.compile(r"[ \t]*(?:\r?\n|\Z)")
CSHARP_PREFIX_RE = re.compile(r"[@$]+")
DOLLAR_TAG_RE = re.compile(r"\$(?:[A-Za-z_]\w*)?\$")
JSX_NAME_RE = re.compile(r"[\w$.:-]+")
# ``<T,>``, ``<T = X>`` and ``<T extends X>`` open type parameters, not elements.
TSX_GENERIC_RE = re.compile(r"<\s*[A-Za-z_$][\w$]*\s*(?:,|=(?!>)|extends\s+[^\s=])")
XML_PART_RE = re.compile(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->", re.DOTALL)
BLANK_LINES_RE = re.compile(r"(?:[ \t]*\r?\n)*")
# Comments a compiler or type checker reads are kept. GCC's
# -Wimplicit-fallthrough reads "fallthrough" comments in C and C++.
FALLTHROUGH_RE = re.compile(r"(?i)\bfall(?:s|ing)?[ \t-]*thr(?:ough|u)\b")
GO_DIRECTIVE_RE = re.compile(r"//(?:go:|export |line |extern |nolint)|// \+build")
CGO_IMPORT_RE = re.compile(r'^\s*import\s+(?:\(\s*)?"C"', re.MULTILINE)
# TypeScript reads ``@ts-`` directives, ``/// <reference>`` lines, and JSX
# pragmas; in JavaScript files it also reads JSDoc type tags.
TS_DIRECTIVE_RE = re.compile(r"/[/*]\**\s*(@ts-[\w-]+|@jsx\w*)((?:[ \t]+[^\s*]+)?)")
JSDOC_TAG_RE = re.compile(r"(?<!\S)@(\w+)")
JSDOC_TYPE_TAGS: frozenset[str] = frozenset(
    {
        "param",
        "arg",
        "argument",
        "returns",
        "return",
        "type",
        "typedef",
        "template",
        "callback",
        "property",
        "prop",
        "enum",
        "satisfies",
        "this",
        "extends",
        "augments",
        "implements",
        "overload",
        "import",
        "readonly",
        "private",
        "protected",
        "public",
        "override",
    }
)
# JSDoc tags whose type is followed by a name that belongs to the type.
JSDOC_NAMED_TAGS: frozenset[str] = frozenset(
    {"param", "arg", "argument", "property", "prop", "typedef", "callback", "template"}
)
JSDOC_NAME_RE = re.compile(r"\s*(\[[^\]]*\]|[\w$.]+(?:\s*,\s*[\w$.]+)*)")
JSDOC_CONTINUATION_RE = re.compile(r"\s*\n\s*\*?\s*")


class StripError(ValueError):
    """A source file whose comments cannot be removed safely."""


class Dialect(NamedTuple):
    """Comment and literal syntax of one family of languages."""

    line: tuple[str, ...] = ("//",)
    block: bool = True
    nested: bool = False
    quotes: str = "\"'"
    backtick: str = ""
    regex: bool = False
    jsx: bool = False
    rust: bool = False
    cpp_raw: bool = False
    digit_quote: bool = False
    continuation: bool = False
    csharp: bool = False
    text_block: bool = False
    sql: bool = False
    keep: str = ""  # which comments a tool reads: c, ts, js, go, or sql
    sections: bool = False  # a comment line splits the formatter's alignment runs


C_DIALECT = Dialect(digit_quote=True, continuation=True, cpp_raw=True, keep="c")
TS_DIALECT = Dialect(backtick="template", regex=True, keep="ts")
JS_DIALECT = Dialect(backtick="template", regex=True, keep="js")
DIALECTS: dict[str, Dialect] = {
    **dict.fromkeys(
        (".c", ".h", ".cc", ".cpp", ".cxx", ".c++", ".hh", ".hpp", ".hxx", ".h++"),
        C_DIALECT,
    ),
    ".ipp": C_DIALECT,
    **dict.fromkeys((".ts", ".mts", ".cts"), TS_DIALECT),
    ".tsx": TS_DIALECT._replace(jsx=True),
    **dict.fromkeys((".js", ".mjs", ".cjs"), JS_DIALECT),
    ".jsx": JS_DIALECT._replace(jsx=True),
    ".rs": Dialect(quotes='"', nested=True, rust=True),
    ".go": Dialect(backtick="raw", keep="go", sections=True),
    ".java": Dialect(text_block=True),
    ".cs": Dialect(csharp=True),
    **dict.fromkeys((".css", ".scss", ".less"), Dialect(line=())),
    **dict.fromkeys((".json", ".jsonc"), Dialect(quotes='"')),
    ".sql": Dialect(line=("--",), quotes="", sql=True, keep="sql"),
}
PYTHON_SUFFIXES: frozenset[str] = frozenset({".py", ".pyi"})
TOML_SUFFIXES: frozenset[str] = frozenset({".toml"})
XML_SUFFIXES: frozenset[str] = frozenset({".xml", ".csproj", ".props", ".targets"})


class _Lexer:
    """Copy source text without its comments, keeping every literal intact.

    ``out`` is the result. ``mask`` is the same text with literal contents
    replaced by ``_`` (newlines kept), so structure can be searched for
    without matching inside strings.
    """

    def __init__(self, src: str, dialect: Dialect) -> None:
        self.src = src
        self.d = dialect
        self.i = 0
        self.out: list[str] = []
        self.mask: list[str] = []
        self.prev = ""

    # Output helpers ---------------------------------------------------------

    def emit(self, text: str, *, literal: bool = False) -> None:
        """Append text; a literal's mask hides everything but newlines."""
        self.out.append(text)
        self.mask.append(re.sub(r"[^\n]", "_", text) if literal else text)

    def take(self, end: int, *, literal: bool = False) -> None:
        """Emit the source up to ``end`` and move there."""
        self.emit(self.src[self.i : end], literal=literal)
        self.i = end

    def trim(self) -> str:
        """Remove code spaces and tabs at the end of the output; return them."""
        removed = ""
        while self.mask:
            mask = self.mask[-1]
            kept = len(mask.rstrip(" \t"))
            removed = self.out[-1][kept:] + removed
            if kept:
                self.out[-1], self.mask[-1] = self.out[-1][:kept], mask[:kept]
                break
            self.out.pop()
            self.mask.pop()
        return removed

    def line_empty(self) -> bool:
        """Return whether the current output line holds nothing yet."""
        return not self.out or self.out[-1].endswith("\n")

    def tail(self, size: int) -> str:
        """Return the last ``size`` characters of the output."""
        text = ""
        for piece in reversed(self.out):
            text = piece + text
            if len(text) >= size:
                break
        return text[-size:]

    def drop_line(self, end: int) -> None:
        """Move past the rest of a line whose only content was a comment.

        Blank lines that follow are dropped too when the output already ends
        in a blank line or is empty, so removing a comment never leaves a
        run of blank lines or a leading blank line.
        """
        rest = BLANK_REST_RE.match(self.src, end)
        self.i = rest.end() if rest else end
        if not self.out or self.tail(2) == "\n\n":
            blanks = BLANK_LINES_RE.match(self.src, self.i)
            self.i = blanks.end() if blanks else self.i
        elif self.d.sections and self.splits_section():
            self.emit("\n")

    def splits_section(self) -> bool:
        """Return whether the dropped comment line sat between two code lines.

        gofmt aligns a run of specs, fields, or keys only up to a comment
        line, so the comment is replaced by the blank line that splits the
        run the same way. A comment right after an opening bracket or before
        a closing one splits nothing; the last line of a run of comments
        decides.
        """
        before = self.tail(200).rstrip("\n").rsplit("\n", 1)[-1].strip()
        after = self.src[self.i :].split("\n", 1)[0].strip()
        return (
            bool(before and after) and before[-1] not in "{(" and after[0] not in "})/"
        )

    def current_indent(self) -> str:
        """Return the spaces and tabs that open the current output line."""
        line = self.tail(200).rsplit("\n", 1)[-1]
        return line[: len(line) - len(line.lstrip(" \t"))]

    def peek(self, offset: int = 0) -> str:
        """Return the character at ``i + offset``, or ``""`` past the end."""
        index = self.i + offset
        return self.src[index] if 0 <= index < len(self.src) else ""

    def find(self, needle: str, start: int, what: str) -> int:
        """Return the index of ``needle`` from ``start``, or raise StripError."""
        index = self.src.find(needle, start)
        if index < 0:
            msg = f"unterminated {what}"
            raise StripError(msg)
        return index

    # Driver -----------------------------------------------------------------

    def run(self) -> tuple[str, str]:
        """Strip the whole source; return ``(text, mask)``."""
        self.code()
        return "".join(self.out), "".join(self.mask)

    def code(self, *, hole: bool = False) -> None:
        """Copy code to the end, or to the ``}`` that closes a hole."""
        depth = 0
        while self.i < len(self.src):
            char = self.src[self.i]
            if hole and char == "}" and depth == 0:
                self.take(self.i + 1)
                self.prev = "close"
                return
            if hole and char in "{}":
                depth += 1 if char == "{" else -1
            self.step()
        if hole:
            msg = "unterminated interpolation"
            raise StripError(msg)

    def step(self) -> None:
        """Copy one token, or drop one comment."""
        char = self.src[self.i]
        if char in WHITESPACE:
            match = WHITESPACE_RE.match(self.src, self.i)
            self.take(match.end() if match else self.i + 1)
            return
        if self.comment():
            return
        for handler in (
            self.quoted,
            self.backtick,
            self.number,
            self.identifier,
            self.prefixed,
            self.rust_quote,
            self.postfix,
            self.regex,
            self.jsx,
        ):
            if handler(char):
                return
        self.take(self.i + 1)
        self.prev = "close" if char in ")]}" else "op"

    # Comments ---------------------------------------------------------------

    def comment(self) -> bool:
        """Drop a comment at ``i``; return whether there was one."""
        if any(self.src.startswith(m, self.i) for m in self.d.line):
            self.line_comment()
            return True
        if self.d.block and self.src.startswith("/*", self.i):
            self.block_comment()
            return True
        return False

    def line_end(self) -> int:
        """Return where the line comment that starts at ``i`` ends."""
        end = self.src.find("\n", self.i)
        # In C and C++ a backslash at the end of the line continues the comment.
        while (
            self.d.continuation
            and end > 0
            and self.src.endswith(("\\", "\\\r"), 0, end)
        ):
            end = self.src.find("\n", end + 1)
        end = len(self.src) if end < 0 else end
        return end - 1 if self.src[:end].endswith("\r") else end

    def line_comment(self) -> None:
        """Drop a comment that runs to the end of the line."""
        end = self.line_end()
        if self.keep_comment(end):
            return
        self.i = end
        self.trim()
        if self.line_empty():
            self.drop_line(end)

    def keep_comment(self, end: int) -> bool:
        """Copy the comment ending at ``end`` if a tool reads it."""
        text = self.src[self.i : end]
        kept = _kept_comment(text, self.d.keep, self.current_indent())
        if kept is None:
            return False
        self.emit(kept)
        self.i = end
        return True

    def block_end(self) -> int:
        """Return the index just past the block comment that starts at ``i``."""
        if not self.d.nested:
            end = self.find("*/", self.i + 2, "block comment") + 2
            if self.d.sql and self.src.find("/*", self.i + 2, end) >= 0:
                msg = "nested block comment: SQL engines disagree where it ends"
                raise StripError(msg)
            return end
        depth, index = 0, self.i
        while True:
            opener = self.src.find("/*", index)
            closer = self.find("*/", index, "block comment")
            if 0 <= opener < closer:
                depth, index = depth + 1, opener + 2
                continue
            depth, index = depth - 1, closer + 2
            if depth == 0:
                return index

    def block_comment(self) -> None:
        """Drop a ``/* */`` comment, keeping lines and tokens apart."""
        end = self.block_end()
        if self.keep_comment(end):
            return
        spans_lines = "\n" in self.src[self.i : end]
        self.i = end
        indent = self.trim()
        if self.line_empty():
            if BLANK_REST_RE.match(self.src, end):
                self.drop_line(end)
                return
            # Code follows on the same line: keep that line's indent.
            spaces = SPACES_RE.match(self.src, end)
            self.i = spaces.end() if spaces else end
            self.emit(indent)
        elif spans_lines and self.d.continuation:
            # C turns a comment into one space, so a ``#define`` stays whole.
            if not BLANK_REST_RE.match(self.src, end):
                self.emit(" ")
        elif spans_lines:
            self.emit("\n")  # a line break still ends a JS or Go statement
        elif _would_join(self.tail(1), self.peek()):
            self.emit(" ")  # keep the tokens on either side apart

    # Quoted literals ----------------------------------------------------------

    def scan_escaped(self, start: int, quote: str, *, multiline: bool) -> int:
        """Return the index just past the closing ``quote`` (``\\`` escapes)."""
        index = start
        while index < len(self.src):
            char = self.src[index]
            if char == "\\":
                index += 2
                continue
            if char == quote:
                return index + 1
            if char == "\n" and not multiline:
                break
            index += 1
        msg = f"unterminated {quote} literal"
        raise StripError(msg)

    def scan_doubled(self, start: int, quote: str) -> int:
        """Return the index past ``quote``; a doubled quote is an escape."""
        index = start
        while True:
            index = self.find(quote, index, f"{quote} literal") + 1
            if not self.src.startswith(quote, index):
                return index
            index += 1

    def quoted(self, char: str) -> bool:
        """Copy a quoted literal; return whether one starts at ``i``."""
        if self.d.sql and char in "'\"":
            # PostgreSQL E'...' strings use backslash escapes.
            escaped = char == "'" and self.peek(-1) in {"e", "E"}
            end = (
                self.scan_escaped(self.i + 1, char, multiline=True)
                if escaped
                else self.scan_doubled(self.i + 1, char)
            )
        elif (self.d.text_block or self.d.csharp) and self.src.startswith(
            '"""', self.i
        ):
            end = self.triple_quoted(self.i)
        elif char in self.d.quotes:
            # Rust string literals may span lines.
            end = self.scan_escaped(self.i + 1, char, multiline=self.d.rust)
        else:
            return False
        self.take(end, literal=True)
        self.prev = "str"
        return True

    def triple_quoted(self, start: int) -> int:
        """Return the end of a Java text block or C# raw string at ``start``."""
        count = len(self.src[start:]) - len(self.src[start:].lstrip('"'))
        if self.d.csharp:
            return self.find('"' * count, start + count, "raw string") + count
        index = start + 3
        while True:
            index = self.scan_escaped(index, '"', multiline=True)
            if self.src.startswith('""', index):
                return index + 2

    def backtick(self, char: str) -> bool:
        """Copy a Go raw string or a JS template literal."""
        if char != "`" or not self.d.backtick:
            return False
        if self.d.backtick == "raw":
            self.take(self.find("`", self.i + 1, "raw string") + 1, literal=True)
        else:
            self.template()
        self.prev = "str"
        return True

    def template(self) -> None:
        """Copy a JS template literal; ``${...}`` holes are code."""
        self.take(self.i + 1, literal=True)
        while self.i < len(self.src):
            char = self.src[self.i]
            if char == "\\":
                self.take(self.i + 2, literal=True)
            elif char == "`":
                self.take(self.i + 1, literal=True)
                return
            elif self.src.startswith("${", self.i):
                self.hole(2)
            else:
                self.take(self.i + 1, literal=True)
        msg = "unterminated template literal"
        raise StripError(msg)

    def hole(self, opener: int) -> None:
        """Copy an interpolation opener of ``opener`` chars and the code in it."""
        self.take(self.i + opener)
        self.prev = "op"
        self.code(hole=True)

    # Words and numbers --------------------------------------------------------

    def number(self, char: str) -> bool:
        """Copy a number (C and C++ allow ``'`` digit separators)."""
        if not (char.isdigit() or (char == "." and self.peek(1).isdigit())):
            return False
        index = self.i + 1
        while index < len(self.src):
            here = self.src[index]
            separator = (
                self.d.digit_quote
                and here == "'"
                and self.src[index + 1 : index + 2].isalnum()
            )
            sign = here in "+-" and self.src[index - 1] in "eEpP"
            if not (here.isalnum() or here in "_." or separator or sign):
                break
            index += 1
        self.take(index)
        self.prev = "num"
        return True

    def identifier(self, char: str) -> bool:
        """Copy a word, then any raw string it prefixes."""
        if not (char.isalpha() or char == "_" or (char == "$" and self.d.regex)):
            return False
        index = self.i + 1
        while index < len(self.src) and (
            self.src[index].isalnum() or self.src[index] in "_$"
        ):
            index += 1
        word = self.src[self.i : index]
        self.take(index)
        self.prev = "op" if self.d.regex and word in JS_REGEX_KEYWORDS else "ident"
        if self.d.cpp_raw and word in CPP_RAW_PREFIXES and self.peek() == '"':
            self.cpp_raw_string()
        elif self.d.rust and word in RUST_RAW_PREFIXES:
            self.rust_raw_string()
        return True

    def cpp_raw_string(self) -> None:
        """Copy a C++ ``R"delim( ... )delim"`` literal."""
        open_paren = self.find("(", self.i + 1, "raw string")
        delimiter = self.src[self.i + 1 : open_paren]
        end = self.find(")" + delimiter + '"', open_paren, "raw string")
        self.take(end + len(delimiter) + 2, literal=True)
        self.prev = "str"

    def rust_raw_string(self) -> None:
        """Copy a Rust ``r#"..."#`` literal when one follows the prefix."""
        hashes = len(self.src[self.i :]) - len(self.src[self.i :].lstrip("#"))
        if self.peek(hashes) != '"':
            return  # a raw identifier such as ``r#type``
        closer = '"' + "#" * hashes
        end = self.find(closer, self.i + hashes + 1, "raw string")
        self.take(end + len(closer), literal=True)
        self.prev = "str"

    def rust_quote(self, char: str) -> bool:
        """Copy a Rust char literal; a lifetime such as ``'a`` stays code."""
        if not self.d.rust or char != "'":
            return False
        if self.peek(1) == "\\":
            end = self.scan_escaped(self.i + 1, "'", multiline=False)
            self.take(end, literal=True)
        elif self.peek(2) == "'":
            self.take(self.i + 3, literal=True)
        else:
            self.take(self.i + 1)
            return True
        self.prev = "str"
        return True

    # Prefixed strings ---------------------------------------------------------

    def prefixed(self, char: str) -> bool:
        """Copy C# ``@""``/``$""`` strings and SQL ``$tag$`` quotes."""
        if self.d.sql and char == "$":
            return self.dollar_quoted()
        if not self.d.csharp or char not in "@$":
            return False
        match = CSHARP_PREFIX_RE.match(self.src, self.i)
        marks = match.group() if match else ""
        if self.peek(len(marks)) != '"':
            return False
        if self.src.startswith('"""', self.i + len(marks)):
            end = self.triple_quoted(self.i + len(marks))
            self.take(end, literal=True)
        else:
            self.csharp_string(verbatim="@" in marks, holes="$" in marks)
        self.prev = "str"
        return True

    def csharp_step(self, *, verbatim: bool, holes: bool) -> int:
        """Return how many chars of a C# string body to copy as one literal.

        Returns 0 at the closing quote and -1 at an interpolation hole.
        """
        pair = self.src[self.i : self.i + 2]
        char = pair[:1]
        if (char == "\\" and not verbatim) or (pair == '""' and verbatim):
            return 2
        if holes and pair in {"{{", "}}"}:
            return 2
        if char == '"':
            return 0
        if holes and char == "{":
            return -1
        if char == "\n" and not verbatim:
            msg = "unterminated C# string"
            raise StripError(msg)
        return 1

    def csharp_string(self, *, verbatim: bool, holes: bool) -> None:
        """Copy a C# verbatim or interpolated string; ``{...}`` holes are code."""
        start = self.src.index('"', self.i)
        self.take(start + 1, literal=True)
        while self.i < len(self.src):
            size = self.csharp_step(verbatim=verbatim, holes=holes)
            if size == 0:
                self.take(self.i + 1, literal=True)
                return
            if size < 0:
                self.hole(1)
            else:
                self.take(self.i + size, literal=True)
        msg = "unterminated C# string"
        raise StripError(msg)

    def dollar_quoted(self) -> bool:
        """Copy a PostgreSQL ``$tag$ ... $tag$`` string."""
        match = DOLLAR_TAG_RE.match(self.src, self.i)
        if match is None:
            return False
        tag = match.group()
        end = self.find(tag, self.i + len(tag), "dollar-quoted string")
        self.take(end + len(tag), literal=True)
        self.prev = "str"
        return True

    # Regular expressions and JSX ----------------------------------------------

    def regex_end(self) -> int:
        """Return the end of a regex literal at ``i``, or -1 if there is none."""
        index, in_class = self.i + 1, False
        while index < len(self.src):
            here = self.src[index]
            if here == "\n":
                return -1  # not a regex after all: a division
            if here == "\\":
                index += 2
                continue
            if here == "/" and not in_class:
                index += 1
                while index < len(self.src) and self.src[index].isalpha():
                    index += 1
                return index
            in_class = (in_class or here == "[") and here != "]"
            index += 1
        return -1

    def postfix(self, char: str) -> bool:
        """Copy ``++``, ``--`` or a TS ``!`` after a value; it stays a value."""
        if not self.d.regex or self.prev not in VALUE_TOKENS:
            return False
        if self.src.startswith(("++", "--"), self.i):
            self.take(self.i + 2)
            return True
        if char == "!" and self.peek(1) != "=":
            self.take(self.i + 1)
            return True
        return False

    def after_block(self) -> bool:
        """Return whether a ``}`` ended the previous line."""
        tail = self.tail(200)
        code = tail.rstrip()
        return code.endswith("}") and "\n" in tail[len(code) :]

    def regex(self, char: str) -> bool:
        """Copy a JS regular expression literal where a value is expected."""
        if not self.d.regex or char != "/":
            return False
        if self.prev in VALUE_TOKENS and not self.after_block():
            return False
        end = self.regex_end()
        if end < 0:
            return False
        self.take(end, literal=True)
        self.prev = "str"
        return True

    def jsx(self, char: str) -> bool:
        """Copy a JSX element where a value is expected."""
        if not self.d.jsx or char != "<" or self.prev in VALUE_TOKENS:
            return False
        following = self.peek(1)
        if not (following.isalpha() or following in {"_", "$", ">"}):
            return False
        if TSX_GENERIC_RE.match(self.src, self.i):
            return False
        self.jsx_element()
        self.prev = "close"
        return True

    def jsx_element(self) -> None:
        """Copy one JSX element or fragment with its children."""
        self.take(self.i + 1)
        if self.peek() == ">":
            self.take(self.i + 1)
            self.jsx_children()
            return
        name = JSX_NAME_RE.match(self.src, self.i)
        if name is None:
            msg = "bad JSX tag"
            raise StripError(msg)
        self.take(name.end())
        if not self.jsx_attributes():
            self.jsx_children()

    def jsx_attributes(self) -> bool:
        """Copy a JSX tag's attributes; return True for a self-closing tag."""
        while self.i < len(self.src):
            char = self.src[self.i]
            if self.src.startswith("/>", self.i):
                self.take(self.i + 2)
                return True
            if char == ">":
                self.take(self.i + 1)
                return False
            if char in WHITESPACE:
                self.take(self.i + 1)
            elif not self.comment():
                self.jsx_attribute_part(char)
        msg = "unterminated JSX tag"
        raise StripError(msg)

    def jsx_attribute_part(self, char: str) -> None:
        """Copy one attribute name, value, or spread inside a JSX tag."""
        name = JSX_NAME_RE.match(self.src, self.i)
        if char == "{":
            self.hole(1)
        elif char in "\"'":
            end = self.find(char, self.i + 1, "JSX attribute") + 1
            self.take(end, literal=True)
        elif char == "<":
            self.jsx_element()
        elif char == "=":
            self.take(self.i + 1)
        elif name is not None:
            self.take(name.end())
        else:
            msg = f"unexpected {char!r} in JSX tag"
            raise StripError(msg)

    def jsx_children(self) -> None:
        """Copy JSX children up to and including the closing tag."""
        while self.i < len(self.src):
            char = self.src[self.i]
            if self.src.startswith("</", self.i):
                self.take(self.find(">", self.i, "JSX closing tag") + 1)
                return
            if char == "<":
                self.jsx_element()
            elif char == "{":
                self.hole(1)
            else:
                stops = [self.src.find(c, self.i) for c in "<{"]
                end = min((s for s in stops if s >= 0), default=len(self.src))
                self.take(end, literal=True)
        msg = "unterminated JSX element"
        raise StripError(msg)


class _Blanker(_Lexer):
    """Turn comments into spaces, so every offset in the source still holds."""

    def blank(self, end: int) -> None:
        """Emit spaces and newlines in place of the source up to ``end``."""
        self.emit(re.sub(r"[^\n]", " ", self.src[self.i : end]))
        self.i = end

    def line_comment(self) -> None:
        """Blank a comment that runs to the end of the line."""
        self.blank(self.line_end())

    def block_comment(self) -> None:
        """Blank a ``/* */`` comment."""
        self.blank(self.block_end())

    def dollar_quoted(self) -> bool:
        """Blank comments inside a PostgreSQL function body too."""
        if not super().dollar_quoted():
            return False
        quoted = self.out.pop()
        self.mask.pop()
        tag = quoted[: quoted.index("$", 1) + 1]
        body = quoted[len(tag) : -len(tag)]
        # A body in another language may not lex as SQL; it then stays whole.
        with contextlib.suppress(StripError):
            body = _Blanker(body, self.d).run()[0]
        self.emit(tag + body + tag, literal=True)
        return True


def blank_comments(name: str, text: str) -> tuple[str, str]:
    """Blank comments in place, for scanners that report on real code.

    Args:
        name: File name; its suffix selects the language.
        text: File contents.

    Returns:
        ``(code, mask)``, each as long as ``text``. ``code`` keeps string
        literals; ``mask`` also hides their contents as ``_``. A file type
        without a dialect comes back unchanged in both.

    Raises:
        StripError: If the file cannot be lexed.

    Time complexity:
        O(N) for N characters.

    Space complexity:
        O(N).
    """
    dialect = DIALECTS.get(Path(name).suffix.lower())
    if dialect is None:
        return text, text
    try:
        return _Blanker(text, dialect).run()
    except RecursionError as error:
        msg = "too deeply nested to lex"
        raise StripError(msg) from error


def _would_join(before: str, after: str) -> bool:
    """Return whether two characters would merge into one token if adjacent.

    Two word characters would (``a/**/b``), and so would two operator
    characters (``-/**/-``). Brackets, separators, and whitespace never do.
    """
    if not before or not after or before in WHITESPACE or after in WHITESPACE:
        return False
    if before in "()[]{},;" or after in "()[]{},;":
        return False
    is_word = [c.isalnum() or c in "_$" for c in (before, after)]
    return is_word[0] == is_word[1]


def _kept_comment(text: str, rule: str, indent: str) -> str | None:
    """Return what to keep of a comment a tool reads, or None to drop it.

    Args:
        text: The whole comment, markers included.
        rule: The dialect's ``keep`` rule.
        indent: Indent of the line the comment is on.

    Returns:
        The text to copy in place of the comment, or None.

    Raises:
        None.

    Time complexity:
        O(C) for comment length C.

    Space complexity:
        O(C).
    """
    line = text.startswith("//") or text.startswith("--")
    if rule == "c" and FALLTHROUGH_RE.search(text):
        return "// fallthrough" if line else "/* fallthrough */"
    if rule == "go" and GO_DIRECTIVE_RE.match(text):
        return text.rstrip()
    if rule == "sql" and text.startswith(("/*+", "/*!")):
        return text
    if rule in {"ts", "js"} and text.startswith("/// <"):
        return text.rstrip()
    directive = TS_DIRECTIVE_RE.match(text) if rule in {"ts", "js"} else None
    if directive:
        # Keep the directive (and a JSX pragma's argument), not the prose.
        name, argument = directive.group(1), directive.group(2)
        kept = name + argument if name.startswith("@jsx") else name
        return f"// {kept}" if line else f"/* {kept} */"
    if rule == "js" and text.startswith("/**") and not text.startswith("/**/"):
        return _reduce_jsdoc(text, indent)
    return None


def _brace_end(text: str) -> int:
    """Return the index just past the ``}`` that closes ``text[0]``, or -1."""
    depth = 0
    for index, char in enumerate(text):
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth == 0:
            return index + 1
    return -1


def _jsdoc_tag(segment: str) -> str | None:
    """Return one JSDoc tag with its type and name, without its description."""
    match = re.match(r"@(\w+)", segment)
    if match is None or match.group(1) not in JSDOC_TYPE_TAGS:
        return None
    tag = match.group(1)
    rest = segment[match.end() :]
    if tag == "import":
        return "@import" + rest.split("\n", 1)[0].rstrip()
    kept = "@" + tag
    stripped = rest.lstrip()
    if stripped.startswith("{"):
        close = _brace_end(stripped)
        if close < 0:
            return None  # an unbalanced type: drop the tag rather than guess
        kept += " " + JSDOC_CONTINUATION_RE.sub(" ", stripped[:close])
        stripped = stripped[close:]
    if tag in JSDOC_NAMED_TAGS:
        name = JSDOC_NAME_RE.match(stripped)
        if name:
            kept += " " + name.group(1)
    return kept


def _reduce_jsdoc(text: str, indent: str) -> str | None:
    """Keep a JSDoc comment's type tags and drop its prose.

    In a JavaScript file TypeScript reads JSDoc types, so they are code.

    Args:
        text: The ``/** ... */`` comment.
        indent: Indent of the line the comment starts on.

    Returns:
        The comment rebuilt from its type tags only, or None if it has none.

    Raises:
        None.

    Time complexity:
        O(C) for comment length C.

    Space complexity:
        O(C).
    """
    body = text[3:-2]
    starts = [m.start() for m in JSDOC_TAG_RE.finditer(body)]
    stops = [*starts[1:], len(body)] if starts else []
    tags = [
        tag
        for start, stop in zip(starts, stops, strict=True)
        if (tag := _jsdoc_tag(body[start:stop].rstrip(" \t*\n"))) is not None
    ]
    if not tags:
        return None
    if "\n" not in text:
        return "/** " + " ".join(tags) + " */"
    lines = "".join(f"{indent} * {tag}\n" for tag in tags)
    return f"/**\n{lines}{indent} */"


def _item_end(mask: str, start: int, *, is_use: bool) -> int:
    """Return the end of the Rust item that continues at ``start`` in ``mask``.

    An item ends at its first top-level ``;`` or at the ``}`` that closes its
    first top-level ``{``; the braces of a ``use`` list belong to its path, so
    only its ``;`` ends it. Literals are already masked out.
    """
    openers, closers = ("([{", ")]}") if is_use else ("([", ")]")
    depth = 0
    index = start
    while index < len(mask):
        char = mask[index]
        if char in openers:
            depth += 1
        elif char in closers:
            depth -= 1
        elif char == ";" and depth == 0:
            return index + 1
        elif char == "{" and depth == 0:
            return _close_brace(mask, index) + 1
        index += 1
    msg = "unterminated test item"
    raise StripError(msg)


def _close_brace(mask: str, start: int) -> int:
    """Return the index of the ``}`` matching the ``{`` at ``start``."""
    depth = 0
    for index in range(start, len(mask)):
        if mask[index] == "{":
            depth += 1
        elif mask[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    msg = "unbalanced braces"
    raise StripError(msg)


def _drop_rust_tests(text: str, mask: str) -> str:
    """Remove ``#[cfg(test)]`` and ``#[test]`` items from stripped Rust code."""
    if RUST_TEST_FILE_RE.search(mask):
        return ""
    position = 0
    while match := RUST_TEST_ATTR_RE.search(mask, position):
        start = match.start()
        item = RUST_ITEM_RE.match(mask, match.end())
        if item is None:
            position = match.end()
            continue
        end = _item_end(mask, item.end(), is_use=item["kind"] == "use")
        line_start = text.rfind("\n", 0, start) + 1
        if not text[line_start:start].strip():
            start = line_start
        rest = BLANK_REST_RE.match(text, end)
        if rest and not text[line_start : match.start()].strip():
            end = rest.end()
        text, mask = text[:start] + text[end:], mask[:start] + mask[end:]
    return text


def _strip_python(text: str) -> str:
    """Re-print Python code from its syntax tree without docstrings or comments."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        msg = f"cannot parse: {error}"
        raise StripError(msg) from error
    nodes = list(ast.walk(tree))
    # Code that reads a docstring keeps it: argparse help, for example.
    reads_any = any(isinstance(n, ast.Attribute) and n.attr == "__doc__" for n in nodes)
    reads_module = any(isinstance(n, ast.Name) and n.id == "__doc__" for n in nodes)
    for node in [] if reads_any else nodes:
        if reads_module and isinstance(node, ast.Module):
            continue
        if not isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            continue
        body = node.body
        first = body[0] if body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            del body[0]
            if not body and not isinstance(node, ast.Module):
                body.append(ast.Pass())
    try:
        printed = ast.unparse(tree)
    except RecursionError as error:
        msg = "too deeply nested to re-print"
        raise StripError(msg) from error
    if text.startswith("#!"):
        printed = f"{text.splitlines()[0]}\n{printed}".rstrip("\n")
    return printed + "\n" if printed else ""


def _strip_toml(text: str) -> str:
    """Remove TOML ``#`` comments that start a line or follow a space."""
    lines: list[str] = []
    quote = ""
    for line in text.splitlines(keepends=True):
        cut, quote = _toml_comment_start(line, quote)
        if cut < 0:
            lines.append(line)
            continue
        kept = line[:cut].rstrip(" \t")
        if kept:
            lines.append(kept + line[len(line.rstrip("\r\n")) :])
    return "".join(lines)


def _toml_comment_start(line: str, quote: str) -> tuple[int, str]:
    """Return ``(comment index or -1, open quote after the line)``."""
    index = 0
    while index < len(line):
        if quote:
            if line.startswith("\\", index) and quote.startswith('"'):
                index += 2
                continue
            if line.startswith(quote, index):
                index, quote = index + len(quote), ""
                continue
            index += 1
            continue
        char = line[index]
        if char in "\"'":
            quote = char * 3 if line.startswith(char * 3, index) else char
            index += len(quote)
            continue
        if char == "#" and (index == 0 or line[index - 1] in " \t"):
            return index, quote
        index += 1
    if len(quote) == 1:
        quote = ""  # a single-line string cannot run past the line
    return -1, quote


def _strip_xml(text: str) -> str:
    """Remove ``<!-- -->`` comments, keeping CDATA sections."""
    lexer = _Lexer(text, Dialect(line=(), block=False))
    for match in XML_PART_RE.finditer(text):
        lexer.take(match.start())
        if match.group().startswith("<![CDATA["):
            lexer.take(match.end(), literal=True)
            continue
        lexer.i = match.end()
        lexer.trim()
        if lexer.line_empty():
            rest = BLANK_REST_RE.match(text, lexer.i)
            if rest:
                lexer.i = rest.end()
    lexer.take(len(text))
    return "".join(lexer.out)


def strip_source(name: str, text: str) -> str:
    """Return ``text`` without comments (and docstrings, for Python).

    Literals are never changed, so the code does the same thing. Rust items
    compiled only for tests (``#[cfg(test)]``, ``#[test]``) are removed too.

    Args:
        name: File name; its suffix selects the language.
        text: File contents.

    Returns:
        The stripped text, ending in one newline unless it is empty. A file
        type without a stripping rule is returned unchanged.

    Raises:
        StripError: If the file cannot be parsed safely (an unterminated
            literal, a Python syntax error, an unbalanced item).

    Time complexity:
        O(N) for N characters, plus O(N * T) for T Rust test items.

    Space complexity:
        O(N).
    """
    suffix = Path(name).suffix.lower()
    text = text.removeprefix("\ufeff")
    if suffix in PYTHON_SUFFIXES:
        return _strip_python(text)
    if suffix in TOML_SUFFIXES:
        stripped = _strip_toml(text)
    elif suffix in XML_SUFFIXES:
        stripped = _strip_xml(text)
    elif suffix in DIALECTS:
        dialect = DIALECTS[suffix]
        if dialect.keep == "go" and CGO_IMPORT_RE.search(text):
            msg = 'cgo file: the comment before import "C" is C code'
            raise StripError(msg)
        stripped, mask = _Lexer(text, dialect).run()
        if dialect.rust:
            stripped = _drop_rust_tests(stripped, mask)
    else:
        return text
    stripped = stripped.rstrip()
    return stripped + "\n" if stripped else ""


def is_test_or_note(rel: Path, *, is_dir: bool) -> bool:
    """Return whether code-only mode removes this file or folder.

    Args:
        rel: Path relative to the submission root.
        is_dir: True for a folder.

    Returns:
        True for builder test folders and files and for prose notes.

    Raises:
        None.

    Time complexity:
        O(G) for G name patterns.

    Space complexity:
        O(1).
    """
    name = rel.name
    if is_dir:
        return name.lower() in TEST_DIR_NAMES | RUN_OUTPUT_DIRS or any(
            fnmatch.fnmatchcase(name, g) for g in TEST_DIR_GLOBS
        )
    if rel.suffix.lower() in DOC_SUFFIXES or rel.stem.lower() in {"test", "tests"}:
        return True
    if rel.suffix.lower() == ".txt":
        return not any(fnmatch.fnmatchcase(name, g) for g in BUILD_TEXT_GLOBS)
    return any(fnmatch.fnmatchcase(name, g) for g in TEST_FILE_GLOBS)


# --------------------------------------------------------------------------- #
# Blinding
# --------------------------------------------------------------------------- #


class _CopyLog(NamedTuple):
    """What one side's copy skipped or could not strip."""

    skipped: list[str]
    strip_errors: list[str]


def assign_sides(pair_id: str, seed: int) -> dict[str, str]:
    """Decide which arm is shown as ``A`` and which as ``B``.

    Args:
        pair_id: Identifier of the pair.
        seed: Run seed.

    Returns:
        ``{"A": arm, "B": arm}`` where arms are ``baseline`` or ``treatment``.

    Raises:
        None.

    Time complexity:
        O(L), where L is the length of the seed string.

    Space complexity:
        O(1) beyond the random generator state.
    """
    rng = random.Random(f"{pair_id}:{seed}")  # noqa: S311 - not security related
    if rng.random() < 0.5:
        return {"A": "treatment", "B": "baseline"}
    return {"A": "baseline", "B": "treatment"}


def _is_stripped(path: Path, *, at_root: bool) -> bool:
    """Return True when a file or folder name is on the removal list."""
    name = path.name
    if path.is_dir() and not path.is_symlink():
        return name in STRIPPED_DIRS or (at_root and name in ROOT_ONLY_STRIPPED_DIRS)
    return name in STRIPPED_FILES or any(path.match(g) for g in STRIPPED_GLOBS)


def _copy_file(entry: Path, target: Path, rel: str, *, log: _CopyLog | None) -> None:
    """Copy one file; with a ``log`` (code-only mode) strip its comments.

    Code-only mode leaves binary files out: they are build or run output.
    """
    data = entry.read_bytes()
    if log is not None and b"\0" in data:
        return
    if log is not None:
        try:
            text = data.decode("utf-8")
            stripped = strip_source(entry.name, text)
        except (UnicodeDecodeError, StripError) as error:
            log.strip_errors.append(f"{rel}: {error}")
        else:
            data = stripped.encode("utf-8")
    # Bytes and mode only; timestamps could hint at run order.
    target.write_bytes(data)
    shutil.copymode(entry, target)


def _copy_clean(
    source: Path,
    dest: Path,
    *,
    root: Path,
    log: _CopyLog,
    code_only: bool,
    keep: tuple[str, ...] | None,
    at_root: bool = True,
) -> None:
    """Copy ``source`` into ``dest`` while skipping stripped names.

    Args:
        source: Folder to copy.
        dest: Folder to create.
        root: Submission root, used to name skipped entries.
        log: Receives skipped symlinks and files that could not be stripped.
        code_only: Also drop tests and notes and strip comments.
        keep: In code-only mode, globs of the only files to copy; None keeps
            every file that is not dropped.
        at_root: True for the submission root, where build folders are removed.

    Returns:
        None.

    Raises:
        OSError: If a file cannot be read or written.

    Time complexity:
        O(F + B), where F is the number of entries and B the bytes copied.

    Space complexity:
        O(D + S), for folder depth D and largest file size S.
    """
    dest.mkdir(parents=True)
    for entry in sorted(source.iterdir()):
        rel = entry.relative_to(root)
        if entry.is_symlink():
            # Never follow links: they could pull in content from outside.
            log.skipped.append(rel.as_posix())
            continue
        if _is_stripped(entry, at_root=at_root) or (
            code_only and is_test_or_note(rel, is_dir=entry.is_dir())
        ):
            continue
        target = dest / entry.name
        if entry.is_dir():
            _copy_clean(
                entry,
                target,
                root=root,
                log=log,
                code_only=code_only,
                keep=keep,
                at_root=False,
            )
            if code_only and not any(target.iterdir()):
                target.rmdir()
        elif (
            not code_only
            or keep is None
            or any(PurePosixPath(rel.as_posix()).full_match(g) for g in keep)
        ):
            _copy_file(entry, target, rel.as_posix(), log=log if code_only else None)


def scan_leaks(folder: Path) -> list[str]:
    """List protocol markers found in the text files of a folder.

    Args:
        folder: Blinded submission folder.

    Returns:
        Sorted entries of the form ``<relative path>: <marker>``.

    Raises:
        OSError: If a file cannot be read.

    Time complexity:
        O(B * M), where B is total bytes and M the marker count.

    Space complexity:
        O(S), where S is the largest file size.
    """
    found: list[str] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # binary file
        text = data.decode("utf-8", errors="ignore")
        rel = path.relative_to(folder).as_posix()
        # The file name itself can also reveal the protocol.
        for marker, pattern in LEAK_PATTERNS:
            if pattern.search(text) or pattern.search(rel):
                found.append(f"{rel}: {marker}")
    return found


def _copy_sides(
    sources: dict[str, Path],
    folders: dict[str, Path],
    *,
    code_only: bool,
    keep: tuple[str, ...] | None,
) -> dict[str, _CopyLog]:
    """Replace each side's folder with a fresh copy; return what was skipped."""
    logs: dict[str, _CopyLog] = {}
    for side, dest in folders.items():
        if dest.exists():
            shutil.rmtree(dest)
        logs[side] = _CopyLog([], [])
        _copy_clean(
            sources[side],
            dest,
            root=sources[side],
            log=logs[side],
            code_only=code_only,
            keep=keep,
        )
    return logs


def blind_pair(
    baseline: Path,
    treatment: Path,
    *,
    pair_id: str,
    seed: int,
    out_dir: Path,
    strip_mode: str = "standard",
    keep: tuple[str, ...] | None = None,
    model_id: str | None = None,
) -> dict[str, object]:
    """Build the blinded ``A/`` and ``B/`` folders and the sealed mapping.

    Args:
        baseline: Baseline submission folder.
        treatment: Treatment submission folder.
        pair_id: Identifier of the pair.
        seed: Run seed.
        out_dir: Output folder; receives ``A/``, ``B/`` and the mapping.
        strip_mode: ``standard`` or ``code-only`` (see the module docstring).
        keep: In code-only mode, globs of the only files to copy, usually the
            task's graded files.
        model_id: Builder model of the pair; recorded in the mapping so a
            run directory with several models keys each pair by
            ``(model_id, pair_id)``. None leaves it out.

    A file that cannot be stripped safely puts both sides in ``standard``
    mode, so the two are always treated alike; the mapping then has
    ``strip_mode`` ``standard``, ``requested_strip_mode`` ``code-only``, and
    the ``strip_errors``.

    Returns:
        The mapping that was written to ``out_dir/sealed-mapping.json``.

    Raises:
        ValueError: If ``strip_mode`` is unknown.
        OSError: If files cannot be read or written.

    Time complexity:
        O(F + B) for copying, stripping, and scanning both submissions.

    Space complexity:
        O(S), where S is the largest file size.
    """
    if strip_mode not in STRIP_MODES:
        msg = f"unknown strip mode {strip_mode!r}; use one of {STRIP_MODES}"
        raise ValueError(msg)
    sides = assign_sides(pair_id, seed)
    sources = {"baseline": baseline, "treatment": treatment}
    out_dir.mkdir(parents=True, exist_ok=True)
    folders = {side: out_dir / side for side in ("A", "B")}
    sides_sources = {side: sources[sides[side]] for side in folders}
    used = strip_mode
    logs = _copy_sides(sides_sources, folders, code_only=used == "code-only", keep=keep)
    errors = {side: log.strip_errors for side, log in logs.items()}
    if any(errors.values()):
        used = "standard"
        logs = _copy_sides(sides_sources, folders, code_only=False, keep=None)
    mapping: dict[str, object] = {
        "pair_id": pair_id,
        "seed": seed,
        "A": sides["A"],
        "B": sides["B"],
        "strip_mode": used,
        "requested_strip_mode": strip_mode,
        "leaks": {side: scan_leaks(folder) for side, folder in folders.items()},
        "skipped_symlinks": {side: log.skipped for side, log in logs.items()},
        "strip_errors": errors,
    }
    if model_id is not None:
        mapping["model_id"] = model_id
    (out_dir / MAPPING_NAME).write_text(
        json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return mapping


def main(argv: list[str] | None = None) -> int:
    """Run the command line interface.

    Args:
        argv: Optional argument list; defaults to ``sys.argv``.

    Returns:
        Process exit code, 0 on success.

    Raises:
        SystemExit: If arguments are invalid.

    Time complexity:
        Same as ``blind_pair``.

    Space complexity:
        Same as ``blind_pair``.
    """
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--pair-id", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--treatment", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model-id", default=None, help="builder model of the pair")
    parser.add_argument(
        "--strip-mode",
        choices=STRIP_MODES,
        default="standard",
        help="code-only also removes builder tests, comments, and docstrings",
    )
    args = parser.parse_args(argv)
    mapping = blind_pair(
        args.baseline,
        args.treatment,
        pair_id=args.pair_id,
        seed=args.seed,
        out_dir=args.out,
        strip_mode=args.strip_mode,
        model_id=args.model_id,
    )
    leaks = mapping["leaks"]
    count = sum(len(v) for v in leaks.values()) if isinstance(leaks, dict) else 0
    print(f"blinded {args.pair_id} ({args.strip_mode}): {count} leak(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
