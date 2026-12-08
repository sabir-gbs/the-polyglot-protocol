"""Tests for ``scripts/blind-pair.py``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

blind = load_script("blind-pair.py")

STRIPPED_DIRS = [
    ".polyglot-context",
    ".git",
    "target",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
]
STRIPPED_FILES = [
    "AGENTS.md",
    "GATES.md",
    "PROMPT.md",
    "run.log",
    # Workspace marker that run-eval.py writes into every kept workspace.
    ".polyglot-eval-workspace",
]


def make_arm(root: Path, *, extra_comment: str = "") -> Path:
    """Create a submission folder with source, tests, and protocol debris."""
    root.mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "main.py").write_bytes(
        b"def f():\n    return 1\n" + extra_comment.encode()
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_main.py").write_bytes(b"def test_f():\n    assert True\n")
    for name in STRIPPED_DIRS:
        (root / name).mkdir()
        (root / name / "x.txt").write_text("polyglot", encoding="utf-8")
    for name in STRIPPED_FILES:
        (root / name).write_text("polyglot protocol", encoding="utf-8")
    return root


def run(
    tmp_path: Path, *, comment: str = "", pair_id: str = "p1", seed: int = 1
) -> tuple[dict[str, object], Path]:
    """Blind one pair and return the mapping and output directory."""
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat", extra_comment=comment)
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id=pair_id, seed=seed, out_dir=out)
    return mapping, out


def test_assignment_is_seeded_and_balanced() -> None:
    first = [blind.assign_sides(f"pair-{i}", 7) for i in range(200)]
    second = [blind.assign_sides(f"pair-{i}", 7) for i in range(200)]
    assert first == second
    on_a = sum(1 for sides in first if sides["A"] == "treatment")
    assert 80 <= on_a <= 120
    for sides in first:
        assert {sides["A"], sides["B"]} == {"baseline", "treatment"}


def test_protocol_files_and_build_outputs_are_removed(tmp_path: Path) -> None:
    mapping, out = run(tmp_path)
    for side in ("A", "B"):
        for name in STRIPPED_DIRS + STRIPPED_FILES:
            assert not (out / side / name).exists(), (side, name)
        assert (out / side / "src" / "main.py").read_bytes() == (
            b"def f():\n    return 1\n"
        )
        assert (out / side / "tests" / "test_main.py").read_bytes() == (
            b"def test_f():\n    assert True\n"
        )
    assert mapping["pair_id"] == "p1"


def test_leak_scan_flags_protocol_markers(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path, comment="# per polyglot edge-case matrix\n")
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    treatment_side = "A" if mapping["A"] == "treatment" else "B"
    baseline_side = "B" if treatment_side == "A" else "A"
    assert leaks[treatment_side]
    assert any("polyglot" in item for item in leaks[treatment_side])
    assert leaks[baseline_side] == []


def test_clean_copy_has_empty_leaks(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path)
    assert mapping["leaks"] == {"A": [], "B": []}


def test_build_folders_only_stripped_at_root(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        (arm / "src" / "build").mkdir()
        (arm / "src" / "build" / "real.py").write_text("x = 1\n", encoding="utf-8")
        (arm / "src" / "__pycache__").mkdir()
        (arm / "src" / "__pycache__" / "c.pyc").write_text("c", encoding="utf-8")
    out = tmp_path / "out"
    blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    for side in ("A", "B"):
        assert (out / side / "src" / "build" / "real.py").is_file()
        assert not (out / side / "src" / "__pycache__").exists()
        assert not (out / side / "build").exists()


def test_leak_markers_use_word_boundaries(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path, comment="# scored run of the tests\n")
    assert mapping["leaks"] == {"A": [], "B": []}
    mapping, _ = run(
        tmp_path / "again", comment="# the RED run first\n", pair_id="p2", seed=2
    )
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    assert any("red run" in item for side in leaks.values() for item in side)


def test_leak_markers_match_suffixed_and_dotted_forms(tmp_path: Path) -> None:
    text = "# polyglots, red runs, .polyglot-context, edge-case matrix\n"
    mapping, _ = run(tmp_path, comment=text)
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    joined = " ".join(item for side in leaks.values() for item in side)
    for marker in ("polyglot", "red run", ".polyglot-context", "edge-case matrix"):
        assert marker in joined, marker


def test_symlinks_are_skipped_and_reported(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("polyglot secret\n", encoding="utf-8")
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        (arm / "src" / "linkdir").symlink_to(outside, target_is_directory=True)
        (arm / "src" / "linkfile.py").symlink_to(outside / "secret.py")
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    skipped = mapping["skipped_symlinks"]
    assert isinstance(skipped, dict)
    for side in ("A", "B"):
        assert skipped[side] == ["src/linkdir", "src/linkfile.py"]
        assert not (out / side / "src" / "linkdir").exists()
        assert not (out / side / "src" / "linkfile.py").exists()
    assert mapping["leaks"] == {"A": [], "B": []}


def test_copies_do_not_keep_source_mtime(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        os.utime(arm / "src" / "main.py", (1_000_000_000, 1_000_000_000))
    out = tmp_path / "out"
    blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    for side in ("A", "B"):
        assert (out / side / "src" / "main.py").stat().st_mtime > 1_500_000_000


def test_cli_main_writes_mapping(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    out = tmp_path / "nested" / "out"
    args = ["--pair-id", "p9", "--seed", "3", "--baseline", str(base)]
    args += ["--treatment", str(treat), "--out", str(out)]
    assert blind.main(args) == 0
    mapping = json.loads((out / "sealed-mapping.json").read_text(encoding="utf-8"))
    assert mapping["pair_id"] == "p9"
    assert (out / "A" / "src" / "main.py").is_file()


def test_mapping_file_is_outside_review_folders(tmp_path: Path) -> None:
    mapping, out = run(tmp_path)
    path = out / "sealed-mapping.json"
    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8")) == mapping
    for side in ("A", "B"):
        assert not list((out / side).rglob("sealed-mapping.json"))


# --------------------------------------------------------------------------- #
# Code-only blinding (HIGH-01)
# --------------------------------------------------------------------------- #

MARK = "CMTMARK"

PY_SOURCE = '''"""Module docstring CMTMARK."""

import sys  # CMTMARK trailing


def add(a, b):
    """Add CMTMARK."""
    # CMTMARK full line
    return a + b


class Box:
    """Box CMTMARK."""

    def only_doc(self):
        """Only a docstring CMTMARK."""


URL = "http://keep # not a comment"
TEXT = \'\'\'triple "keep" text\'\'\'

if __name__ == "__main__":
    print(add(2, 3), URL, TEXT, Box().only_doc(), len(sys.argv))
'''

C_SOURCE = r"""/* CMTMARK header
 * block */
#include <stdio.h>

// CMTMARK line
static int add(int a, int b) { return a /* CMTMARK inline */ + b; }

int main(void) {
    const char *s = "http://keep /* not */ // not";
    char c = '/';  // CMTMARK
    printf("%d %s %c\n", add(2, 3), s, c);
    return 0;
}
"""

CPP_SOURCE = r"""#include <cstdio>
#include <string>
/// CMTMARK doc
int main() {
    std::string raw = R"x(// keep /* keep */)x";  // CMTMARK
    long n = 1'000'000; /* CMTMARK */
    char q = '\'';
    std::printf("%s %ld %c\n", raw.c_str(), n, q);
    return 0;
}
"""

TS_SOURCE = r"""/** CMTMARK jsdoc */
export function add(a: number, b: number): number {
  return a + b; // CMTMARK
}
const re = /\/\/keep/g; // CMTMARK regex
const t = `tmpl // keep ${add(1, /* CMTMARK */ 2)} /* keep */`;
const half = 10 / 2 / 5;
console.log(add(2, 3), re.source, t, half, "it's // keep");
"""

RUST_SOURCE = r"""//! CMTMARK crate doc
/// CMTMARK doc
pub fn add(a: i32, b: i32) -> i32 {
    a + b /* CMTMARK /* nested */ still */
}

pub fn label<'a>(s: &'a str) -> &'a str {
    let _c = '"';
    let _r = r#"// keep "quoted" /* keep */"#;
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn adds() {
        assert_eq!(add(1, 2), 3); // CMTMARK
    }
}
"""

RUST_EXPECTED = r"""pub fn add(a: i32, b: i32) -> i32 {
    a + b
}

pub fn label<'a>(s: &'a str) -> &'a str {
    let _c = '"';
    let _r = r#"// keep "quoted" /* keep */"#;
    s
}
"""

# Builder-authored test files and notes that code-only mode removes.
TEST_FILES = (
    "tests/test_calc.py",
    "src/conftest.py",
    "src/calc_test.py",
    "src/calc.test.ts",
    "src/calc.spec.tsx",
    "test/helper.ts",
    "__tests__/thing.js",
    "tests/test_calc.c",
    "tests/test_calc.cpp",
    "tests/integration.rs",
    "pool_test.go",
    "src/test/java/money/MoneyTest.java",
    "src/MoneyTests.cs",
    "NOTES.md",
)
SOURCES = {
    "src/calc.py": PY_SOURCE,
    "src/calc.c": C_SOURCE,
    "src/calc.cpp": CPP_SOURCE,
    "src/calc.ts": TS_SOURCE,
    "src/lib.rs": RUST_SOURCE,
}


def make_code_arm(root: Path) -> Path:
    """Create a multi-language submission with comments, docstrings, and tests."""
    for rel, text in SOURCES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    for rel in TEST_FILES:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("test body\n", encoding="utf-8")
    return root


def _run_program(source: Path, work: Path) -> str:
    """Compile (when needed) and run one program; return its standard output."""
    work.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".py":
        cmd = [sys.executable, str(source)]
    elif source.suffix == ".ts":
        cmd = ["node", str(source)]
    else:
        compiler = "gcc" if source.suffix == ".c" else "g++"
        binary = work / "prog"
        subprocess.run(
            [compiler, "-Wall", "-Werror", str(source), "-o", str(binary)],
            check=True,
            capture_output=True,
        )
        cmd = [str(binary)]
    done = subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=work)
    return done.stdout


def test_code_only_strips_tests_comments_and_docstrings_preserving_code(
    tmp_path: Path,
) -> None:
    base = make_code_arm(tmp_path / "base")
    treat = make_code_arm(tmp_path / "treat")
    out = tmp_path / "out"
    mapping = blind.blind_pair(
        base, treat, pair_id="p", seed=1, out_dir=out, strip_mode="code-only"
    )
    assert mapping["strip_mode"] == "code-only"
    assert mapping["strip_errors"] == {"A": [], "B": []}
    for side in ("A", "B"):
        root = out / side
        for rel in TEST_FILES:
            assert not (root / rel).exists(), (side, rel)
        kept = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.*"))
        assert kept == sorted(SOURCES), (side, kept)
        for rel in SOURCES:
            text = (root / rel).read_text(encoding="utf-8")
            assert MARK not in text, (side, rel, text)
        # Python: no docstring or comment survives, strings that look like
        # comments do, and the module still runs the same.
        py = (root / "src" / "calc.py").read_text(encoding="utf-8")
        assert "#" not in py.replace("# not a comment", "")
        assert "http://keep # not a comment" in py
        # Comment-like text inside string, raw string, regex, and template
        # literals is code and stays.
        c_text = (root / "src" / "calc.c").read_text(encoding="utf-8")
        assert '"http://keep /* not */ // not"' in c_text
        cpp_text = (root / "src" / "calc.cpp").read_text(encoding="utf-8")
        assert 'R"x(// keep /* keep */)x"' in cpp_text
        assert "1'000'000" in cpp_text
        ts_text = (root / "src" / "calc.ts").read_text(encoding="utf-8")
        assert r"/\/\/keep/g" in ts_text
        assert "`tmpl // keep ${add(1, 2)} /* keep */`" in ts_text
        assert (root / "src" / "lib.rs").read_text(encoding="utf-8") == RUST_EXPECTED
        for rel in ("src/calc.py", "src/calc.c", "src/calc.cpp", "src/calc.ts"):
            original = _run_program(base / rel, tmp_path / "run" / side / "orig")
            stripped = _run_program(root / rel, tmp_path / "run" / side / "new")
            assert stripped == original, (side, rel)
            assert original.strip(), rel


def test_standard_mode_is_the_default_and_keeps_tests_and_comments(
    tmp_path: Path,
) -> None:
    base = make_code_arm(tmp_path / "base")
    treat = make_code_arm(tmp_path / "treat")
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    assert mapping["strip_mode"] == "standard"
    for side in ("A", "B"):
        assert (out / side / "tests" / "test_calc.py").is_file()
        assert (out / side / "src" / "lib.rs").read_text(encoding="utf-8") == (
            RUST_SOURCE
        )


def test_new_cache_dirs_are_stripped_and_new_markers_flagged(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        for name in (".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv"):
            (arm / "src" / name).mkdir()
            (arm / "src" / name / "data.txt").write_text("cache", encoding="utf-8")
            (arm / name).mkdir()
            (arm / name / "data.txt").write_text("cache", encoding="utf-8")
    (treat / "src" / "notes.py").write_text(
        "# Pre-codegen-checklist done.\n# do-not-generate-policy applied.\n"
        "# universal-guardrails held.\n# three-mutant probe killed all.\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    for side in ("A", "B"):
        for name in (".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv"):
            assert not (out / side / name).exists(), (side, name)
            assert not (out / side / "src" / name).exists(), (side, name)
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    treatment_side = "A" if mapping["A"] == "treatment" else "B"
    found = " ".join(leaks[treatment_side])
    for marker in (
        "pre-codegen-checklist",
        "do-not-generate-policy",
        "universal-guardrails",
        "three-mutant",
    ):
        assert f"src/notes.py: {marker}" in found, marker
    assert leaks["B" if treatment_side == "A" else "A"] == []


def test_cli_strip_mode_flag_runs_as_a_real_process(tmp_path: Path) -> None:
    base = make_code_arm(tmp_path / "base")
    treat = make_code_arm(tmp_path / "treat")
    out = tmp_path / "out"
    script = REPO_ROOT / "scripts" / "blind-pair.py"
    args = [sys.executable, str(script), "--pair-id", "p9", "--seed", "3"]
    args += ["--baseline", str(base), "--treatment", str(treat), "--out", str(out)]
    done = subprocess.run(
        [*args, "--strip-mode", "code-only"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    mapping = json.loads((out / "sealed-mapping.json").read_text(encoding="utf-8"))
    assert mapping["strip_mode"] == "code-only"
    assert not (out / "A" / "tests").exists()
    bad = subprocess.run([*args, "--strip-mode", "tests-only"], capture_output=True)
    assert bad.returncode == 2
    assert b"invalid choice" in bad.stderr


STRIP_CASES: dict[str, tuple[str, str]] = {
    # JSX text keeps "//" and apostrophes; a JSX comment hole becomes empty.
    "jsx.tsx": (
        "export const A = () => (\n"
        '  <a href="http://x">Don\'t // keep {/* CMTMARK */} {1 / 2}</a> // CMTMARK\n'
        ");\n",
        "export const A = () => (\n"
        '  <a href="http://x">Don\'t // keep {} {1 / 2}</a>\n'
        ");\n",
    ),
    # Go raw strings and runes.
    "pool.go": (
        'package pool\n\n// CMTMARK\nvar s = `// keep` + "/* keep */" // CMTMARK\n'
        "var r = '/'\n",
        "package pool\n\nvar s = `// keep` + \"/* keep */\"\nvar r = '/'\n",
    ),
    # A comment that spans lines still ends the statement (JS and Go).
    "asi.js": (
        "function f() {\n  return /* CMTMARK\n  */ 1;\n}\n",
        "function f() {\n  return\n 1;\n}\n",
    ),
    # CSS has no line comments: "//" in a url is code.
    "site.css": (
        "/* CMTMARK */\na { background: url(http://x/y.png); } /* CMTMARK */\n",
        "a { background: url(http://x/y.png); }\n",
    ),
    # SQL line and block comments; quotes and dollar quotes keep their text.
    "up.sql": (
        "-- CMTMARK\nSELECT '-- keep', $$ /* keep */ $$; /* CMTMARK */\n"
        "SELECT 'it''s' -- CMTMARK\n;\n",
        "SELECT '-- keep', $$ /* keep */ $$;\nSELECT 'it''s'\n;\n",
    ),
    # C# verbatim and interpolated strings.
    "Money.cs": (
        '/// CMTMARK\nvar p = @"C:\\// keep";\nvar q = $"{x["k"]} // keep";'
        " // CMTMARK\n",
        'var p = @"C:\\// keep";\nvar q = $"{x["k"]} // keep";\n',
    ),
    # Java text blocks.
    "Money.java": (
        'class M { String s = """\n  // keep\n  """; } // CMTMARK\n',
        'class M { String s = """\n  // keep\n  """; }\n',
    ),
    # TOML hash comments, but not inside strings.
    "Cargo.toml": (
        '# CMTMARK\n[package]\nname = "a#b" # CMTMARK\n',
        '[package]\nname = "a#b"\n',
    ),
    # XML comments in a C# project file.
    "App.csproj": (
        "<Project>\n  <!-- CMTMARK -->\n  <A>1</A>\n</Project>\n",
        "<Project>\n  <A>1</A>\n</Project>\n",
    ),
    # Comments a compiler or type checker reads are code and stay: JSDoc
    # types in JavaScript (prose dropped), TS directives, C fallthrough
    # markers, Go directives, SQL optimizer hints.
    "merge.js": (
        "/**\n * Merge CMTMARK prose.\n * @param {Record<string,\n *   number>} a"
        " the CMTMARK base\n * @returns {number} CMTMARK total\n */\n"
        "function f(a) { return 1; }\n/** CMTMARK only prose */\nf({});\n",
        "/**\n * @param {Record<string, number>} a\n * @returns {number}\n */\n"
        "function f(a) { return 1; }\nf({});\n",
    ),
    "types.ts": (
        '/// <reference types="node" />\n// @ts-expect-error CMTMARK reason\n'
        "const x: number = 'a';\n/** @param {string} a CMTMARK */\n"
        "export const y = 1;\n",
        '/// <reference types="node" />\n// @ts-expect-error\n'
        "const x: number = 'a';\nexport const y = 1;\n",
    ),
    "switch.c": (
        "int f(int x) {\n  switch (x) {\n  case 1: x++; /* CMTMARK falls through */"
        "\n  case 2: x++; // fall-through\n  default: break;\n  }\n  return x;\n}\n",
        "int f(int x) {\n  switch (x) {\n  case 1: x++; /* fallthrough */"
        "\n  case 2: x++; // fallthrough\n  default: break;\n  }\n  return x;\n}\n",
    ),
    "embed.go": (
        "//go:build linux\n\n// CMTMARK package doc\npackage p\n\n"
        "//go:embed data.txt\nvar data string\n",
        "//go:build linux\n\npackage p\n\n//go:embed data.txt\nvar data string\n",
    ),
    # gofmt aligns runs of specs; a dropped comment line between two of them
    # leaves a blank line, so the stripped file is still gofmt-clean.
    "align.go": (
        "package p\n\nconst (\n\tx = 1\n\t// CMTMARK\n\tyyyyyy = 2\n)\n\n"
        "type T struct {\n\t// CMTMARK first\n\tA int\n\t/* CMTMARK */\n"
        "\t// CMTMARK\n\tLongName string\n\t// CMTMARK last\n\t// CMTMARK\n}\n\n"
        "func f() int {\n\tv := 1\n\t\n\t// CMTMARK\n\tw := v\n"
        "\t// CMTMARK\n\n\treturn w\n}\n",
        "package p\n\nconst (\n\tx = 1\n\n\tyyyyyy = 2\n)\n\n"
        "type T struct {\n\tA int\n\n\tLongName string\n}\n\n"
        "func f() int {\n\tv := 1\n\t\n\tw := v\n\n\treturn w\n}\n",
    ),
    "hint.sql": (
        "SELECT /*+ IndexScan(t) */ 1 /* CMTMARK */;\n",
        "SELECT /*+ IndexScan(t) */ 1;\n",
    ),
    # A dropped comment never joins two tokens into a new one ("a--b").
    "join.c": (
        "int f(int a, int b) { return a/**/-/**/-b + a/* CMTMARK */; }\n",
        "int f(int a, int b) { return a- -b + a; }\n",
    ),
    # Removing a comment never leaves a leading blank line or two blank lines.
    "blank.rs": (
        "//! CMTMARK\n\nuse std::fmt;\n\n// CMTMARK\n\nfn a() {}\n",
        "use std::fmt;\n\nfn a() {}\n",
    ),
}


def test_strip_source_handles_each_language_dialect() -> None:
    for name, (source, expected) in STRIP_CASES.items():
        stripped = blind.strip_source(name, source)
        assert stripped == expected, (name, stripped)
        assert MARK not in stripped, name


def test_cgo_file_is_never_stripped() -> None:
    source = '// #include <stdio.h>\nimport "C"\n'
    with pytest.raises(blind.StripError, match="cgo"):
        blind.strip_source("c.go", source)


def test_unparsable_file_is_kept_unchanged_and_recorded(tmp_path: Path) -> None:
    base = make_code_arm(tmp_path / "base")
    treat = make_code_arm(tmp_path / "treat")
    broken = "def f(:\n    return 1  # CMTMARK\n"
    unterminated = 'int main(void) { return "open; } // CMTMARK\n'
    for arm in (base, treat):
        (arm / "src" / "broken.py").write_text(broken, encoding="utf-8")
        (arm / "src" / "open.c").write_text(unterminated, encoding="utf-8")
    out = tmp_path / "out"
    mapping = blind.blind_pair(
        base, treat, pair_id="p", seed=1, out_dir=out, strip_mode="code-only"
    )
    errors = mapping["strip_errors"]
    assert isinstance(errors, dict)
    for side in ("A", "B"):
        assert (out / side / "src" / "broken.py").read_text(encoding="utf-8") == broken
        assert (out / side / "src" / "open.c").read_text(encoding="utf-8") == (
            unterminated
        )
        assert [e.split(":")[0] for e in errors[side]] == [
            "src/broken.py",
            "src/open.c",
        ]


# --- deep scan: stripping must not delete or change code -----------------------


@pytest.mark.parametrize(
    "source",
    [
        "pub struct S {\n    pub a: u8,\n    #[cfg(test)]\n    pub probe: u8,\n"
        "    pub b: u8,\n}\npub fn keep() {}\n",
        "enum E {\n    A,\n    #[cfg(test)]\n    Probe,\n    B,\n}\nfn keep() {}\n",
        "fn f(x: u8) -> u8 {\n    match x {\n        #[cfg(test)]\n        9 => 1,\n"
        "        _ => 2,\n    }\n}\nfn keep() {}\n",
    ],
)
def test_rust_cfg_test_on_a_part_of_an_item_keeps_the_code(source: str) -> None:
    assert blind.strip_source("lib.rs", source) == source


@pytest.mark.parametrize(
    "item",
    [
        "use crate::{a, b};\n",
        "pub(crate) struct Probe {\n    a: u8,\n}\n",
        "#[derive(Debug)]\nenum Probe {\n    A,\n}\n",
        "mod tests;\n",
    ],
)
def test_rust_cfg_test_items_are_removed_whole(item: str) -> None:
    source = f"#[cfg(test)]\n{item}fn keep() {{}}\n"
    assert blind.strip_source("lib.rs", source) == "fn keep() {}\n"


def test_c_comment_inside_a_define_keeps_the_directive_on_one_line() -> None:
    source = "#define TOTAL 1 /* one\n   two */ + 2\nint x = TOTAL;\n"
    first = blind.strip_source("a.c", source).splitlines()[0]
    assert first.split() == ["#define", "TOTAL", "1", "+", "2"]


@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        (
            "a.js",
            "const n = i++ / 2; // half\n",
            "const n = i++ / 2;\n",
        ),
        (
            "a.js",
            "function f() {}\n/ab[//]c/.test(s); // x\n",
            "function f() {}\n/ab[//]c/.test(s);\n",
        ),
        ("a.ts", "const r = a! / 2; // half\n", "const r = a! / 2;\n"),
        (
            "a.tsx",
            "const id = <T,>(x: T) => x; // id\n",
            "const id = <T,>(x: T) => x;\n",
        ),
        (
            "a.rs",
            'let s = "a\nb // text";\n// gone\n',
            'let s = "a\nb // text";\n',
        ),
        (
            "a.c",
            "// a \\\r\nint hidden;\r\nint kept;\r\n",
            "int kept;\n",  # the stripper ends every file with one newline
        ),
        ("a.c", "// a \\\nint hidden;\nint kept;\n", "int kept;\n"),
        (
            "a.cpp",
            'auto s = R"x(// text)x"; // c\n',
            'auto s = R"x(// text)x";\n',
        ),
        ("a.js", "const re = /\\/\\//; // c\n", "const re = /\\/\\//;\n"),
        ("a.py", "﻿# c\nx = 1\n", "x = 1\n"),
        (
            "tool.py",
            "#!/usr/bin/env python3\nprint(1)  # c\n",
            "#!/usr/bin/env python3\nprint(1)\n",
        ),
    ],
)
def test_stripping_keeps_the_code_intact(name: str, source: str, expected: str) -> None:
    assert blind.strip_source(name, source) == expected


def test_python_docstrings_the_code_reads_are_kept() -> None:
    module = '"""Usage: tool FILE"""\nprint(__doc__)\n'
    assert "Usage: tool FILE" in blind.strip_source("a.py", module)
    function = 'def f():\n    """help text"""\n\n\nprint(f.__doc__)\n'
    assert "help text" in blind.strip_source("a.py", function)


def test_sql_nested_comment_is_refused_rather_than_guessed() -> None:
    source = "/* outer /* inner */ DROP TABLE t; */\nSELECT 1;\n"
    with pytest.raises(blind.StripError):
        blind.strip_source("a.sql", source)


def _pair(tmp_path: Path, files: dict[str, bytes], **options: object) -> Path:
    """Blind two identical submissions in code-only mode; return one side."""
    for arm in ("baseline", "treatment"):
        for rel, data in files.items():
            (tmp_path / arm / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / arm / rel).write_bytes(data)
    out = tmp_path / "out"
    blind.blind_pair(
        tmp_path / "baseline",
        tmp_path / "treatment",
        pair_id="p",
        seed=1,
        out_dir=out,
        strip_mode="code-only",
        **options,
    )
    return out / "A"


def _kept(side: Path) -> list[str]:
    return sorted(p.relative_to(side).as_posix() for p in side.rglob("*"))


def test_code_only_removes_every_kind_of_test_and_note(tmp_path: Path) -> None:
    gone = [
        "src/tests.rs",
        "test.py",
        "tests.py",
        "test.js",
        "Tests/UnitCase.cs",
        "spec/a.js",
        "EDGE_CASES.txt",
        ".coverage",
        "coverage/lcov.info",
        ".hypothesis/seed",
        "docs/plan.md",
    ]
    keep = ["CMakeLists.txt", "requirements.txt", "src/main.py"]
    files = dict.fromkeys([*gone, *keep], b"x = 1\n")
    files["bin/tool"] = b"\x7fELF\0\0"
    side = _pair(tmp_path, files)
    assert _kept(side) == sorted([*keep, "src"])


def test_code_only_can_keep_just_the_graded_files(tmp_path: Path) -> None:
    files = dict.fromkeys(
        ("src/main.py", "pyproject.toml", "design.txt", "run.sh"), b"x = 1\n"
    )
    side = _pair(tmp_path, files, keep=("src/**/*.py", "pyproject.toml"))
    assert _kept(side) == ["pyproject.toml", "src", "src/main.py"]


def test_a_file_that_cannot_be_stripped_puts_both_sides_in_standard_mode(
    tmp_path: Path,
) -> None:
    for arm, body in (("baseline", "// note\n"), ("treatment", '"open\n')):
        (tmp_path / arm).mkdir()
        (tmp_path / arm / "a.c").write_text(body + "int x; // c\n", encoding="utf-8")
    out = tmp_path / "out"
    mapping = blind.blind_pair(
        tmp_path / "baseline",
        tmp_path / "treatment",
        pair_id="p",
        seed=1,
        out_dir=out,
        strip_mode="code-only",
    )
    assert mapping["strip_mode"] == "standard"
    assert mapping["requested_strip_mode"] == "code-only"
    assert "a.c" in json.dumps(mapping["strip_errors"])
    for side in ("A", "B"):
        assert "// c" in (out / side / "a.c").read_text(encoding="utf-8")


def test_blanking_comments_keeps_every_offset_in_the_task_sources() -> None:
    sources = [
        path
        for kind in ("reference", "faulty", "scaffold")
        for path in sorted(REPO_ROOT.glob(f"evals/tasks/*/{kind}/**/*"))
        if path.is_file()
        and "node_modules" not in path.parts
        and path.suffix in blind.DIALECTS
    ]
    assert len(sources) > 40

    for path in sources:
        text = path.read_text(encoding="utf-8")
        code, mask = blind.blank_comments(path.name, text)
        for view in (code, mask):
            assert len(view) == len(text), path
            assert view.count("\n") == text.count("\n"), path
