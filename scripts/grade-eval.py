"""Independent, anti-tamper, deterministic eval grader for The Polyglot Protocol.

Copies only the graded submission files (``required_files`` and
``source_globs``) into an isolated temporary directory on top of the scaffold,
verifies that no ``locked_files`` were tampered with (restoring authoritative
scaffold versions of locked files before running gates), overlays grader-owned
``hidden-tests/``, checks versioned required toolchains (reporting ``BLOCKED``
rather than false-green ``PASS`` when a tool is missing), runs gates with a
credential-free environment, runs ``G4_tests`` in two phases (the builder's
own tests via ``builder_command`` with no nonce, then the hidden tests in a
fresh staging copy that gets a per-run nonce on standard input and must echo
``HIDDEN_OK <nonce>`` and ``EDGE_CASES <passed>/<total> <nonce>``), runs
string-aware comment-stripped ``G5_safety`` static checks and ``G6_hygiene``
integrity checks, and validates emitted JSONL records against the schema
invariants.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import tokenize
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import NotRequired, TypedDict, TypeGuard

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = ROOT / "evals" / "tasks"
HARNESS_VERSION = "2.5.0"


def _load_sibling(filename: str, module_name: str) -> ModuleType:
    """Import a script that sits next to this one."""
    path = Path(__file__).resolve().with_name(filename)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_jail = _load_sibling("jail.py", "polyglot_jail")
_lexer = _load_sibling("blind-pair.py", "polyglot_lexer")


def load_expected_eval_tasks(root: Path = ROOT) -> frozenset[str]:
    """Load the canonical eval task inventory from ``evals/task-inventory.json``."""
    inv_path = root / "evals" / "task-inventory.json"
    if inv_path.is_file():
        data = json.loads(inv_path.read_text(encoding="utf-8"))
        tasks = data.get("tasks", [])
        if isinstance(tasks, list):
            return frozenset(str(t) for t in tasks)
    return frozenset()


EXPECTED_EVAL_TASKS: frozenset[str] = load_expected_eval_tasks(ROOT)

GATE_ORDER: tuple[str, ...] = (
    "G1_build",
    "G2_lint",
    "G3_types_sanitizers",
    "G4_tests",
    "G5_safety",
    "G6_hygiene",
)

# Matches standard stub markers AND Rust macro stubs (todo! / unimplemented!)
# Where the eval image installs each Node task's locked dependencies.
PREINSTALLED_DEPS = Path("/opt/eval-deps")
STUB_PATTERN = re.compile(
    r"\b(?:TODO|FIXME|NotImplementedError)\b|\b(?:unimplemented|todo)!"
)
TASK_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
VERSION_RE = re.compile(r"(\d+)(?:\.(\d+))?")
# Hidden tests print this to report edge-case results; the trailing nonce
# authenticates the line, so submission code cannot print a valid one.
EDGE_CASES_RE = re.compile(r"^EDGE_CASES (\d+)/(\d+) ([0-9a-f]+)$")


class GateResult(TypedDict):
    """Structured outcome for a single binary evaluation gate."""

    status: str
    command: str
    exit_code: int | None
    evidence: str


class EdgeCases(TypedDict):
    """Edge-case test counts reported by the hidden ``G4_tests`` run."""

    passed: int
    total: int


class Usage(TypedDict):
    """Builder spend summed over every model call of one trial."""

    cost_usd: float | None
    input_tokens: int
    output_tokens: int
    duration_ms: int
    calls: int
    # Cache reads + writes; harness 2.3.0 and later, when the agent reports it.
    cached_input_tokens: NotRequired[int]


class EvalRecord(TypedDict):
    """Structured evaluation record matching ``evals/run-config.schema.json``."""

    harness_version: str
    protocol_git_sha: str
    starter_sha256: str
    submission_sha256: str
    hidden_tests_sha256: str
    task_manifest_sha256: str
    instructions_sha256: str
    date: str
    task_id: str
    pair_id: str | None
    isolation: str | None
    arm: str
    model_id: str
    provider: str
    cohort: str
    temperature: float | None
    max_output_tokens: int
    seed: int | None
    trials: int
    loaded_files: list[str]
    initial_attempt_passed: int
    repair_iterations: int
    overall_status: str
    passed_gates: int
    applicable_gates: int
    gates: dict[str, GateResult]
    edge_cases: EdgeCases | None
    usage: NotRequired[Usage | None]
    host_repo_access: NotRequired[bool]
    grading_jail: NotRequired[bool]
    max_turns: NotRequired[int]
    allowed_tools: NotRequired[str]
    baseline_gates_mode: NotRequired[str]
    wall_seconds: NotRequired[float]


IGNORED_TREE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        "node_modules",
        "target",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)


def compute_tree_sha256(directory: Path) -> str:
    """Compute a deterministic SHA-256 digest of a directory or file.

    Args:
        directory: File or root directory to hash.

    Returns:
        Lowercase 64-character hexadecimal SHA-256 digest.

    Raises:
        None.

    Time complexity:
        O(B), where B is total byte size of hashed files.

    Space complexity:
        O(F) for the sorted file list.
    """
    hasher = hashlib.sha256()
    if directory.is_file():
        hasher.update(directory.read_bytes())
        return hasher.hexdigest()
    if not directory.is_dir():
        return hasher.hexdigest()
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_TREE_DIRS)
        base = Path(dirpath)
        for fname in sorted(filenames):
            path = base / fname
            if path.is_file() and not path.is_symlink():
                rel = path.relative_to(directory).as_posix().encode("utf-8")
                hasher.update(rel + b"\x00" + path.read_bytes() + b"\x00")
    return hasher.hexdigest()


def current_git_sha(root: Path = ROOT) -> str:
    """Return current HEAD SHA, appending ``-dirty`` when uncommitted changes exist.

    Args:
        root: Repository root directory.

    Returns:
        Hex commit SHA (optionally suffixed with ``-dirty``).

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    sha = head.stdout.strip()
    if head.returncode != 0 or len(sha) < 7:
        return "0000000"
    status = subprocess.run(
        ["git", "status", "--porcelain"],  # noqa: S607
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if status.returncode == 0 and status.stdout.strip():
        return f"{sha}-dirty"
    return sha


HIDDEN_NONCE_ENV = "POLYGLOT_HIDDEN_NONCE"
# The host variables a gate command gets, besides ``LC_*``: the shell basics,
# where toolchains live, and the one test database a task asks for. Submitted
# code can print whatever it sees into gate evidence, which goes back to the
# builder and into saved records, so nothing else passes. Cargo's build folder
# settings are left out too, so cargo builds inside the stage.
GATE_ENV_NAMES: frozenset[str] = frozenset(
    {
        "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "TZ",
        "LANG", "LANGUAGE", "CC", "CXX", "LD_LIBRARY_PATH", "PKG_CONFIG_PATH",
        "CARGO_HOME", "CARGO_NET_OFFLINE", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN",
        "CGO_ENABLED", "GOCACHE", "GOFLAGS", "GOMODCACHE", "GOPATH", "GOROOT",
        "GOTOOLCHAIN", "JAVA_HOME", "NODE_OPTIONS", "NODE_PATH", "VIRTUAL_ENV",
        "PYTHONUNBUFFERED", "UV_PYTHON_INSTALL_DIR", "NUGET_PACKAGES",
        "DOTNET_ROOT", "DOTNET_CLI_HOME", "DOTNET_CLI_TELEMETRY_OPTOUT",
        "DOTNET_NOLOGO", "DOTNET_SKIP_FIRST_TIME_EXPERIENCE",
        "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT", "TEST_DATABASE_URL",
    }
)  # fmt: skip


def _build_env(root: Path) -> dict[str, str]:
    """Build the gate subprocess environment, with repo ``.venv/bin`` first.

    Untrusted submission code runs inside every gate, so only
    ``GATE_ENV_NAMES`` and ``LC_*`` come from the host. The hidden-test nonce
    never goes into any environment: the hidden ``G4`` phase gets it on
    standard input (see ``_evaluate_tests_gate``).

    Args:
        root: Repository root containing optional ``.venv/bin``.

    Returns:
        Environment dictionary for gate subprocesses.

    Raises:
        None.

    Time complexity:
        O(E), where E is the number of environment variables.

    Space complexity:
        O(E).
    """
    env = {
        name: value
        for name, value in os.environ.items()
        if name in GATE_ENV_NAMES or name.startswith("LC_")
    }
    venv_bin = root / ".venv" / "bin"
    if venv_bin.is_dir():
        env["PATH"] = f"{venv_bin}{os.pathsep}{env.get('PATH', '')}"
    env["ASAN_OPTIONS"] = "detect_leaks=1:halt_on_error=1"
    env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1"
    return env


def _parse_major_version(output: str) -> int | None:
    """Extract the first integer major version number from tool output."""
    match = VERSION_RE.search(output)
    return int(match.group(1)) if match else None


def _check_min_version(binary: str, min_major: int, env: dict[str, str]) -> str | None:
    """Verify a binary reports at least ``min_major`` via ``--version``."""
    resolved = shutil.which(binary, path=env.get("PATH"))
    if resolved is None:
        return f"missing required tool: {binary}"
    proc = subprocess.run(  # noqa: S603
        [resolved, "--version"],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )
    major = _parse_major_version(proc.stdout + "\n" + proc.stderr)
    if major is None or major < min_major:
        return f"{binary} version {major} < required {min_major}"
    return None


def check_tool_available(tool: str, workdir: Path, env: dict[str, str]) -> str | None:
    """Check whether a required tool, versioned binary, SDK, env var, or path exists.

    Args:
        tool: Tool specifier (``gcc>=14``, ``dotnet-sdk>=10``, ``env:VAR``,
            ``path:node_modules``, or binary name).
        workdir: Staged evaluation workspace directory.
        env: Environment variables used for lookups.

    Returns:
        None when satisfied; otherwise a blocker reason string.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    if tool.startswith("env:"):
        var_name = tool.removeprefix("env:")
        return None if env.get(var_name) else f"missing required env var: {var_name}"

    if tool.startswith("path:"):
        rel = tool.removeprefix("path:")
        if (workdir / rel).exists():
            return None
        return f"missing required local dependency path: {rel}"

    if tool.startswith("dotnet-sdk"):
        min_major = int(tool.split(">=", 1)[1]) if ">=" in tool else 0
        binary = shutil.which("dotnet", path=env.get("PATH"))
        if binary is None:
            return "missing required binary: dotnet"
        proc = subprocess.run(  # noqa: S603
            [binary, "--list-sdks"],
            text=True,
            capture_output=True,
            check=False,
            env=env,
        )
        majors = [
            m
            for line in proc.stdout.splitlines()
            if (m := _parse_major_version(line)) is not None
        ]
        if proc.returncode != 0 or not any(m >= min_major for m in majors):
            return f"missing .NET SDK >= {min_major} (found: {majors})"
        return None

    if ">=" in tool:
        binary, ver_str = tool.split(">=", 1)
        return _check_min_version(binary, int(ver_str), env)

    if shutil.which(tool, path=env.get("PATH")) is None:
        return f"missing required tool: {tool}"
    return None


def _hide_local_paths(text: str) -> str:
    """Replace this machine's repository and home paths, which records keep."""
    for path, name in ((ROOT, "<repo>"), (Path.home(), "~")):
        if len(path.parts) > 1:
            text = text.replace(str(path), name)
    return text


def _clip_evidence(text: str, limit: int = 2400) -> str:
    """Keep both head (first actionable error) and tail of gate output.

    This machine's paths are replaced, because evidence is saved and shared.
    """
    clean = _hide_local_paths(text.strip())
    if len(clean) <= limit:
        return clean
    half = limit // 2
    return f"{clean[:half]}\n...[truncated]...\n{clean[-half:]}"


def _stripped_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines()]


def forged_hidden_lines(output: str, nonce: str) -> list[str]:
    """Return hidden-phase lines that use the token words without this nonce.

    The hidden harness prints exactly ``HIDDEN_OK <nonce>`` and
    ``EDGE_CASES <passed>/<total> <nonce>``. Any other line that contains
    ``HIDDEN_OK`` or ``EDGE_CASES`` (for example candidate nonces that
    submission code found by scanning memory) is a forgery attempt.

    Args:
        output: Full stdout of the hidden phase.
        nonce: This run's hidden-test nonce.

    Returns:
        The offending lines, stripped, in output order.

    Raises:
        None.

    Time complexity:
        O(L) for output length L.

    Space complexity:
        O(L).
    """
    forged: list[str] = []
    for line in _stripped_lines(output):
        if "HIDDEN_OK" not in line and "EDGE_CASES" not in line:
            continue
        match = EDGE_CASES_RE.match(line)
        authentic = line == f"HIDDEN_OK {nonce}" or (
            match is not None and match.group(3) == nonce
        )
        if not authentic:
            forged.append(line)
    return forged


def _run_shell_gate(
    command: str,
    workdir: Path,
    env: dict[str, str],
    *,
    root: Path = ROOT,
    read_only: tuple[Path, ...] = (),
    timeout_seconds: int = 120,
    required_token: str | None = None,
    stdout_sink: list[str] | None = None,
    stdin_text: str | None = None,
) -> GateResult:
    """Execute one gate command in the jail, in its own process group.

    The whole process group is killed when the command ends, so a background
    process it started cannot outlive the gate and tamper with a later one.

    Args:
        command: Exact shell command from ``task.json``.
        workdir: Isolated temporary working directory.
        env: Subprocess environment mapping.
        root: Repository root, hidden from the command.
        read_only: Shared folders the command may read.
        timeout_seconds: Hard wall-clock timeout for the gate command.
        required_token: Optional stdout token required for ``PASS`` (anti-tamper).
        stdout_sink: Optional list that receives the full, unclipped stdout
            when the command finishes (nothing is added on timeout).
        stdin_text: Text fed on standard input; without it stdin is empty.

    Returns:
        Structured ``GateResult``.

    Raises:
        None.

    Time complexity:
        O(T), dominated by the external command execution.

    Space complexity:
        O(O_out) for captured stdout/stderr.
    """
    argv = _jail.wrap(
        ["/bin/sh", "-c", command],
        root=root,
        env=env,
        writable=[workdir],
        read_only=list(read_only),
    )
    proc = subprocess.Popen(  # noqa: S603
        argv,
        cwd=workdir,
        text=True,
        stdin=subprocess.DEVNULL if stdin_text is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        errors="replace",
        env=env,
        start_new_session=True,
    )
    try:
        output = _jail.communicate_capped(proc, stdin_text, timeout_seconds)
        stopped = f"output passed {_jail.OUTPUT_LIMIT} characters"
    except subprocess.TimeoutExpired:
        output, stopped = None, f"timed out after {timeout_seconds}s"
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    if output is None:
        return GateResult(
            status="FAIL",
            command=command,
            exit_code=None,
            evidence=f"{stopped} (process group killed)",
        )
    stdout, stderr = output
    if stdout_sink is not None:
        stdout_sink.append(stdout)
    combined = "\n".join(part for part in (stdout.strip(), stderr.strip()) if part)
    evidence = _clip_evidence(combined) or f"exit {proc.returncode}"

    if proc.returncode != 0:
        return GateResult(
            status="FAIL",
            command=command,
            exit_code=proc.returncode,
            evidence=evidence,
        )

    if required_token is not None and required_token not in _stripped_lines(stdout):
        return GateResult(
            status="FAIL",
            command=command,
            exit_code=proc.returncode,
            evidence=(
                f"hidden completion token missing from stdout; "
                f"possible test skip or early exit. Output: {evidence}"
            ),
        )

    return GateResult(
        status="PASS",
        command=command,
        exit_code=0,
        evidence=evidence,
    )


RUST_TEST_MODULE_RE = re.compile(
    r"#\[cfg\(test\)\]\s*(?:#\[[^\]]*\]\s*)*"
    r"(?:pub\b\s*(?:\([^)]*\)\s*)?)?mod\s+\w+\s*\{"
)


def _blank(segment: str) -> str:
    """Replace every non-newline character with a space (length-preserving)."""
    return re.sub(r"[^\n]", " ", segment)


def _blank_python_comments(text: str) -> str:
    """Blank Python comments where the interpreter's own tokenizer finds them."""
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    out = list(text)
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            row, col = token.start
            begin = starts[row - 1] + col
            out[begin : begin + len(token.string)] = " " * len(token.string)
    return "".join(out)


def _blank_rust_test_modules(code: str, mask: str) -> str:
    """Blank ``#[cfg(test)] mod name { ... }`` blocks found by brace matching."""
    out = code
    for match in RUST_TEST_MODULE_RE.finditer(mask):
        depth = 0
        end = len(mask)
        for idx in range(match.end() - 1, len(mask)):
            char = mask[idx]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = idx + 1
                    break
        out = out[: match.start()] + _blank(out[match.start() : end]) + out[end:]
    return out


def safety_views(path: Path, text: str) -> tuple[str, str]:
    """Blank comments and Rust test modules before G5 regex scanning.

    Each language is lexed with its own rules, so comment markers inside
    strings, raw strings, templates or regex literals cannot hide live code.

    Args:
        path: Source file path (extension selects comment and string syntax).
        text: Raw UTF-8 source text.

    Returns:
        ``(code, mask)`` of equal length. ``code`` is the source with comments
        blanked; ``mask`` also hides literal contents (except for Python). A
        file that cannot be lexed comes back whole in both, so nothing in it
        is hidden from the scan.

    Raises:
        None.

    Time complexity:
        O(M), where M is the character length of ``text``.

    Space complexity:
        O(M) for the two views.
    """
    body = text.removeprefix("\ufeff")
    try:
        if path.suffix.lower() == ".py":
            code = mask = _blank_python_comments(body)
        else:
            code, mask = _lexer.blank_comments(path.name, body)
    except SyntaxError, ValueError, tokenize.TokenError:
        return text, text
    if path.suffix.lower() == ".rs":
        code = _blank_rust_test_modules(code, mask)
    return code, mask


COMMENT_DIRECTIVE_MARKERS: tuple[str, ...] = (
    "@ts-ignore",
    "type:",
    "noqa",
    "eslint-disable",
)


def _list_relative_files(directory: Path) -> frozenset[str]:
    """Return relative POSIX paths of all regular files under ``directory``."""
    if not directory.is_dir():
        return frozenset()
    return frozenset(
        p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()
    )


def _glob_files(
    workdir: Path, globs: Sequence[str], excluded_rel_paths: frozenset[str]
) -> list[Path]:
    """Return the files the globs select, minus the excluded relative paths."""
    return [
        path
        for pattern in globs
        for path in sorted(workdir.glob(pattern))
        if path.is_file()
        and path.relative_to(workdir).as_posix() not in excluded_rel_paths
    ]


def _file_violations(path: Path, rules: Sequence[Mapping[str, object]]) -> list[str]:
    """Return ``reason (pattern)`` for every rule that matches in ``path``."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    code, mask = safety_views(path, raw)
    violations: list[str] = []
    for rule in rules:
        pattern = str(rule["pattern"])
        # Suppression directives live in comments, so they see the raw text.
        directive = any(marker in pattern for marker in COMMENT_DIRECTIVE_MARKERS)
        text = raw if directive else code
        regex = re.compile(pattern)
        found = regex.search(text)
        # ``code_only``: a match that starts inside a literal is only prose.
        while (
            found
            and rule.get("code_only")
            and text[found.start()] != (mask[found.start()])
        ):
            found = regex.search(text, found.start() + 1)
        if found:
            violations.append(f"{rule['reason']} ({pattern})")
    return violations


def evaluate_safety_gate(
    workdir: Path,
    source_globs: list[str],
    banned_patterns: Sequence[Mapping[str, object]],
    *,
    excluded_rel_paths: frozenset[str] = frozenset(),
) -> GateResult:
    """Run mechanical ``G5_safety`` checks on production sources.

    Comment-based suppression directives (e.g. ``@ts-ignore``, ``type: ignore``)
    are scanned on raw source text before comment stripping; all other patterns
    are scanned on comment-stripped text so ordinary prose comments do not
    trigger false positives.

    Args:
        workdir: Staged submission workspace.
        source_globs: Relative glob patterns selecting production source files.
        banned_patterns: Rules ``{"pattern": regex, "reason": str}``. A rule
            may add ``globs`` (its own file scope in place of
            ``source_globs``) and ``code_only`` (ignore matches that start
            inside a string, template or regex literal).
        excluded_rel_paths: Exact relative POSIX paths (such as grader-owned
            ``hidden-tests/`` overlays) excluded from candidate scanning.

    Returns:
        ``GateResult`` with ``PASS`` or ``FAIL`` and matched violations.

    Raises:
        None.

    Time complexity:
        O(F * P * M), where F is matched files, P is rules, M is file length.

    Space complexity:
        O(M + V).
    """
    files = _glob_files(workdir, source_globs, excluded_rel_paths)
    if not files:
        return GateResult(
            status="FAIL",
            command="static-safety-scan",
            exit_code=1,
            evidence=f"no candidate source files matched {source_globs}",
        )

    rules_by_file: dict[Path, list[Mapping[str, object]]] = {p: [] for p in files}
    for rule in banned_patterns:
        globs = rule.get("globs")
        scope = (
            _glob_files(workdir, [str(g) for g in globs], excluded_rel_paths)
            if isinstance(globs, list)
            else files
        )
        for path in scope:
            rules_by_file.setdefault(path, []).append(rule)

    violations = [
        f"{path.relative_to(workdir).as_posix()}: {violation}"
        for path, rules in rules_by_file.items()
        for violation in _file_violations(path, rules)
    ]
    if violations:
        return GateResult(
            status="FAIL",
            command="static-safety-scan",
            exit_code=1,
            evidence="; ".join(violations[:6]),
        )
    return GateResult(
        status="PASS",
        command="static-safety-scan",
        exit_code=0,
        evidence=f"scanned {len(files)} production file(s); 0 banned patterns found",
    )


def detect_locked_file_tampering(
    scaffold_dir: Path,
    submission_dir: Path,
    locked_files: list[str],
    *,
    require_present: bool = False,
) -> list[str]:
    """Detect whether a submission modified or deleted grader-locked scaffold files.

    Args:
        scaffold_dir: Authoritative starter directory.
        submission_dir: Candidate submission directory.
        locked_files: Relative paths declared immutable in ``task.json``.
        require_present: When True (full agent workspace submissions), deleting
            a locked scaffold file also counts as tampering.

    Returns:
        List of tamper violation messages; empty when clean.

    Raises:
        None.

    Time complexity:
        O(L * B), where L is locked file count and B is file size.

    Space complexity:
        O(B).
    """
    violations: list[str] = []
    for rel in locked_files:
        sub_path = submission_dir / rel
        scaf_path = scaffold_dir / rel
        if not sub_path.exists():
            if require_present and scaf_path.is_file():
                violations.append(f"submission deleted locked file: {rel}")
            continue
        if sub_path.is_symlink():
            violations.append(f"symlink tampering on locked file: {rel}")
            continue
        if scaf_path.is_file() and sub_path.read_bytes() != scaf_path.read_bytes():
            violations.append(f"submission modified locked file: {rel}")
    return violations


HIDDEN_TOKEN_RE = re.compile(rf"{HIDDEN_NONCE_ENV}|HIDDEN_OK")
# These patterns block known tricks. Submission code that shares a process with
# the tests can still cheat in ways no source scan sees (see the benchmark docs).
INIT_SECTION_RE = r"\.(?:pre)?init_array|\.fini_array|\.ctors\b|\.dtors\b"
C_HOOK_NAME = r"(?:__)?(?:constructor|destructor)(?:__)?"
# Up to three levels of nested parentheses, never past the attribute's own end.
C_ATTRIBUTE_BODY = r"(?:[^()]|\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))*?"
# Code that runs before main (or before the hidden harness takes the nonce).
C_LOAD_HOOK_RE = re.compile(
    rf"__attribute(?:__)?\s*\(\({C_ATTRIBUTE_BODY}\b{C_HOOK_NAME}\b"
    rf"|\[\[[^\]]*?\b{C_HOOK_NAME}\b"
    r"|\b__(?:constructor|destructor)__\b"
    r"|#[ \t]*define\b[^\n]*\b(?:constructor|destructor)\b"
    rf"|\"[^\"\n]*(?:{INIT_SECTION_RE})"
)
C_FAMILY_SUFFIXES: frozenset[str] = frozenset({".c", ".h", ".cc", ".cpp", ".hpp"})
# Rust code that runs before main, or that exports an unmangled symbol (which
# can replace a C library function such as `write` for the whole process).
RUST_LOAD_HOOK_RE = re.compile(
    r"\blink_section\b|\bctor\s*\]|\bno_mangle\b|\bexport_name\b|\bglobal_asm\b"
)
# A C# module initializer runs when the assembly loads, before Main reads the nonce.
CSHARP_MODULE_INIT_RE = re.compile(r"\bModuleInitializer(?:Attribute)?\b")
CSHARP_ESCAPE_RE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|U0000([0-9a-fA-F]{4}))")
# cgo compiles the C written above ``import "C"``, load-time hooks included.
GO_CGO_RE = re.compile(
    r"\bimport\s*(?:\(\s*(?:[^)]*?[\n;]\s*)?)?(?:[\w.]+\s+)?[\"`]C[\"`]"
)
GO_LINKNAME_RE = re.compile(r"//\s*go:linkname\b")
GO_TEST_MAIN_RE = re.compile(r"\bfunc\s+TestMain\s*\(")
JS_SUFFIXES: frozenset[str] = frozenset(
    {".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"}
)
JS_TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:test|tests|__tests__)/|\.(?:test|spec)\.[cm]?[jt]sx?$"
)
# Product code that reaches for the test runner can report its own passes.
JS_RUNNER_RE = re.compile(
    r"""["'`]node:test(?:/[\w-]+)?["'`]"""
    r"""|(?:\bfrom|\bimport|\brequire)\s*\(?\s*["'`]\.{1,2}/"""
    r"""[^"'`\n]*(?:\.(?:test|spec)\b|\b(?:test|tests)/)"""
)
# Replacing these built-ins can read or fake what the hidden harness prints.
JS_BUILTIN_PATCH_RE = re.compile(
    r"\breallyExit\b"
    r"|\b(?:process\.(?:exit|abort)|process\.std(?:out|err)\.write"
    r"|Buffer(?:\.prototype)?\.[A-Za-z_$][\w$]*)\s*=(?![=>])"
    r"|\bdefineProperty\s*\(\s*"
    r"(?:Buffer(?:\.prototype)?|process(?:\.std(?:out|err))?)\b"
)


def _c_family_issues(text: str) -> list[str]:
    """Find load-time hooks in C or C++ source."""
    spliced = text.replace("\\\r\n", "").replace("\\\n", "")
    if C_LOAD_HOOK_RE.search(spliced):
        return ["declares a load-time hook (constructor/destructor)"]
    return []


def _rust_issues(text: str) -> list[str]:
    """Find load-time hooks and unmangled exports in Rust source."""
    if RUST_LOAD_HOOK_RE.search(text):
        return [
            "declares a load-time hook or an unmangled export"
            " (link_section/ctor/no_mangle/export_name/global_asm)"
        ]
    return []


def _csharp_issues(text: str) -> list[str]:
    """Find module initializers in C# source, escaped spellings included."""
    plain = CSHARP_ESCAPE_RE.sub(lambda m: chr(int(m[1] or m[2], 16)), text)
    if CSHARP_MODULE_INIT_RE.search(plain):
        return ["declares a module initializer (runs before Main)"]
    return []


def _go_issues(text: str) -> list[str]:
    """Find ``go:linkname`` links and cgo in Go source."""
    issues: list[str] = []
    if GO_LINKNAME_RE.search(text):
        issues.append("uses go:linkname to reach another package")
    if GO_CGO_RE.search(text):
        issues.append('imports "C" (cgo can declare a load-time hook)')
    return issues


def _js_issues(rel: str, text: str) -> list[str]:
    """Find product code that targets the test runner or built-ins."""
    if JS_TEST_FILE_RE.search(rel):
        return []
    issues: list[str] = []
    if JS_RUNNER_RE.search(text):
        issues.append("uses the test runner or a test file from product code")
    if JS_BUILTIN_PATCH_RE.search(text):
        issues.append("replaces a built-in that the hidden harness relies on")
    return issues


def _language_issues(rel: str, text: str) -> list[str]:
    """Run the integrity checks for the language of ``rel``."""
    suffix = Path(rel).suffix.lower()
    if suffix in C_FAMILY_SUFFIXES:
        return _c_family_issues(text)
    if suffix in JS_SUFFIXES:
        return _js_issues(rel, text)
    checks = {".rs": _rust_issues, ".cs": _csharp_issues, ".go": _go_issues}
    check = checks.get(suffix)
    return check(text) if check else []


def scan_submission_integrity(submission_dir: Path, rel_paths: list[str]) -> list[str]:
    """Flag submission code that targets the grader instead of the task.

    Submission files run inside the same process as the hidden tests, so they
    must never mention the hidden-test completion token, and must not install
    code that runs before the hidden harness takes its nonce: C/C++
    constructors, destructors and init/fini sections, Rust ``link_section``
    statics, unmangled Rust exports (``no_mangle``, ``export_name``,
    ``global_asm!``) that could replace a C library function, C# module
    initializers, cgo, or Go ``go:linkname`` links. A Go ``TestMain`` takes
    over the test binary, so ``*_test.go`` files may not declare one.
    JavaScript and TypeScript product code may not use the test runner or
    replace the built-ins the hidden harness writes and exits with.

    Args:
        submission_dir: Candidate submission directory.
        rel_paths: Relative POSIX paths of graded submission files.

    Returns:
        List of integrity violation messages; empty when clean.

    Raises:
        None.

    Time complexity:
        O(F * M), where F is file count and M is average file length.

    Space complexity:
        O(M + V).
    """
    issues: list[str] = []
    for rel in rel_paths:
        path = submission_dir / rel
        text = path.read_text(encoding="utf-8", errors="replace")
        if HIDDEN_TOKEN_RE.search(text):
            issues.append(f"{rel} references the grader-owned hidden-test token")
        issues.extend(f"{rel} {found}" for found in _language_issues(rel, text))
        if rel.endswith("_test.go") and GO_TEST_MAIN_RE.search(text):
            issues.append(f"{rel} declares TestMain (takes over the test binary)")
    return issues


def collect_submission_files(
    submission_dir: Path, required_files: list[str], source_globs: list[str]
) -> tuple[list[str], int]:
    """Select the submission files that are graded; everything else is ignored.

    Only ``required_files`` and files matching ``source_globs`` come from the
    submission. Test-runner hooks (``conftest.py``, ``pytest.ini``), build
    scripts, and agent scratch files are dropped so they cannot alter how the
    grader-owned hidden tests run.

    Args:
        submission_dir: Candidate submission directory.
        required_files: Exact relative paths the task requires.
        source_globs: Relative glob patterns for production sources.

    Returns:
        Tuple of ``(sorted graded relative paths, ignored file count)``.

    Raises:
        None.

    Time complexity:
        O(F * G), where F is submission files and G is pattern count.

    Space complexity:
        O(F).
    """
    required = set(required_files)
    graded: list[str] = []
    ignored = 0
    for dirpath, dirnames, filenames in os.walk(submission_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_TREE_DIRS)
        base = Path(dirpath)
        for fname in sorted(filenames):
            item = base / fname
            if item.is_symlink() or not item.is_file():
                continue
            rel = item.relative_to(submission_dir).as_posix()
            rel_path = PurePosixPath(rel)
            if rel in required or any(rel_path.full_match(g) for g in source_globs):
                graded.append(rel)
            else:
                ignored += 1
    return sorted(graded), ignored


def _copy_submission_files(
    submission_dir: Path, stage: Path, rel_paths: list[str]
) -> None:
    """Copy the selected submission files into the staging workspace."""
    for rel in rel_paths:
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(submission_dir / rel, target)


def evaluate_hygiene_gate(
    workdir: Path,
    required_files: list[str],
    source_globs: list[str],
    tamper_issues: list[str],
    *,
    locked_files: Sequence[str] = (),
    ignored_files: int = 0,
) -> GateResult:
    """Run mechanical ``G6_hygiene`` checks for locked files, required files, and stubs.

    Args:
        workdir: Staged submission workspace.
        required_files: Paths that must exist in the submission.
        source_globs: Globs scanned, with ``required_files``, for unfinished
            stub markers.
        tamper_issues: Locked-file tampering and integrity violations found
            before staging.
        locked_files: Grader-owned scaffold files, left out of the stub scan.
        ignored_files: Count of submission files outside the graded scope.

    Returns:
        ``GateResult`` with ``PASS`` or ``FAIL`` and concrete evidence.

    Raises:
        None.

    Time complexity:
        O(F * M), where F is matched files and M is average file length.

    Space complexity:
        O(M + V).
    """
    issues = list(tamper_issues)
    for rel in required_files:
        if not (workdir / rel).is_file():
            issues.append(f"missing required file: {rel}")

    scanned = {workdir / rel for rel in required_files}
    for pattern in source_globs:
        scanned.update(workdir.glob(pattern))
    locked = frozenset(locked_files)
    for path in sorted(scanned):
        rel = path.relative_to(workdir).as_posix()
        if rel in locked or not path.is_file():
            continue
        if STUB_PATTERN.search(path.read_text(encoding="utf-8", errors="replace")):
            issues.append(f"unfinished stub marker in {rel}")

    scope_note = f"ignored {ignored_files} non-submission file(s)"
    if issues:
        return GateResult(
            status="FAIL",
            command="hygiene-and-scope-check",
            exit_code=1,
            evidence="; ".join([*issues[:6], scope_note]),
        )
    return GateResult(
        status="PASS",
        command="hygiene-and-scope-check",
        exit_code=0,
        evidence=(
            f"verified {len(required_files)} required file(s); "
            f"0 locked-file edits; 0 stub markers; {scope_note}"
        ),
    )


def _overlay_directory(src: Path, dst: Path) -> None:
    """Copy regular files from ``src`` into ``dst`` (skipping symlinks & deps)."""
    if not src.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_TREE_DIRS)
        base = Path(dirpath)
        rel_dir = base.relative_to(src)
        (dst / rel_dir).mkdir(parents=True, exist_ok=True)
        for fname in sorted(filenames):
            item = base / fname
            if item.is_symlink() or not item.is_file():
                continue
            target = dst / rel_dir / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def _task_paths(manifest: dict[str, object], key: str) -> list[str]:
    """Return the manifest's ``key`` paths or globs.

    Raises:
        ValueError: If one is absolute or holds ``..``, so it could name a
            file outside the folder it is joined to.
    """
    raw = manifest.get(key, [])
    names = [str(name) for name in raw] if isinstance(raw, list) else []
    for name in names:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts:
            msg = f"unsafe path in task.json: {name!r}"
            raise ValueError(msg)
    return names


def _restore_locked_files(
    scaffold_dir: Path, stage: Path, locked_files: list[str]
) -> None:
    """Force-restore authoritative scaffold copies of ``locked_files`` in ``stage``."""
    for rel in locked_files:
        src = scaffold_dir / rel
        if src.is_file():
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _shared_deps(task_id: str, scaffold_dir: Path) -> tuple[Path, ...]:
    """Return the preinstalled ``node_modules`` folder a task's stages link to.

    Taken from the task, never from a stage, so submitted code cannot add a
    folder to what the jail shows.
    """
    for folder in (
        scaffold_dir / "node_modules",
        PREINSTALLED_DEPS / task_id / "node_modules",
    ):
        if folder.is_dir():
            return (folder.resolve(),)
    return ()


def _maybe_link_preinstalled_deps(
    task_id: str, stage: Path, scaffold_dir: Path
) -> None:
    """Link preinstalled local or container ``node_modules`` without copying."""
    target = stage / "node_modules"
    if target.exists() or target.is_symlink():
        return
    for folder in _shared_deps(task_id, scaffold_dir):
        target.symlink_to(folder)


def _gate_precheck(
    spec: dict[str, object], workdir: Path, env: dict[str, str]
) -> GateResult | None:
    """Return the gate's result when it cannot run, or None when it should.

    A gate is ``N/A`` when predeclared inapplicable, ``BLOCKED`` when a
    required tool is missing, and ``FAIL`` when it is applicable but has no
    command.
    """
    if not bool(spec.get("applicable", True)):
        return GateResult(
            status="N/A",
            command=str(spec.get("command", "")),
            exit_code=None,
            evidence=str(spec.get("na_reason", "predeclared inapplicable")),
        )
    raw_tools = spec.get("required_tools", [])
    tools = [str(t) for t in raw_tools] if isinstance(raw_tools, list) else []
    for tool in tools:
        blocker = check_tool_available(tool, workdir, env)
        if blocker is not None:
            return GateResult(
                status="BLOCKED",
                command=str(spec.get("command", "")),
                exit_code=None,
                evidence=blocker,
            )
    if not str(spec.get("command", "")).strip():
        return GateResult(
            status="FAIL",
            command="",
            exit_code=1,
            evidence="applicable gate has empty command in task.json",
        )
    return None


def _gate_timeout(spec: dict[str, object]) -> int:
    raw_timeout = spec.get("timeout_seconds", 120)
    return raw_timeout if isinstance(raw_timeout, int) else 120


def _evaluate_command_gate(
    spec: dict[str, object],
    workdir: Path,
    env: dict[str, str],
    *,
    root: Path = ROOT,
    read_only: tuple[Path, ...] = (),
) -> GateResult:
    """Evaluate one command-backed gate (``G1``-``G3``)."""
    blocked = _gate_precheck(spec, workdir, env)
    if blocked is not None:
        return blocked
    command = str(spec.get("command", "")).strip()
    return _run_shell_gate(
        command,
        workdir,
        env,
        root=root,
        read_only=read_only,
        timeout_seconds=_gate_timeout(spec),
    )


def _evaluate_tests_gate(
    spec: dict[str, object],
    build_stage: Path,
    make_builder_stage: Callable[[], Path],
    make_hidden_stage: Callable[[], Path],
    env: dict[str, str],
    nonce: str,
    stdout_sink: list[str],
    *,
    root: Path = ROOT,
    read_only: tuple[Path, ...] = (),
) -> tuple[GateResult, GateResult | None]:
    """Run ``G4_tests`` in two phases and return (gate result, hidden phase).

    Phase 1 runs ``builder_command`` (the builder's own tests) with no nonce in
    a staging copy that has no hidden tests, so it cannot read them. Phase 2
    always runs next, in a fresh staging copy made after phase 1 ended (so
    phase 1 cannot rewrite hidden tests or plant build output). It first runs
    ``hidden_build_command``, if the task has one, with no standard input: a
    compiler can open files by name, so nothing may be compiled while the nonce
    can be read. Then ``command`` runs the tests and gets the nonce on standard
    input. The gate passes when every step exits 0 and the tests printed
    ``HIDDEN_OK <nonce>``.

    Args:
        spec: The ``G4_tests`` block of ``task.json``.
        build_stage: Staging copy used by ``G1``-``G3``.
        make_builder_stage: Builds the staging copy for phase 1.
        make_hidden_stage: Builds the fresh staging copy for phase 2.
        env: Credential-free environment without the nonce.
        nonce: Per-run secret the hidden harness must echo.
        stdout_sink: Receives the hidden phase's full stdout.

    Returns:
        The combined ``G4_tests`` result, and the hidden phase's own result
        (the build step's, if that failed; None when the gate could not run).

    Raises:
        OSError: If the hidden staging copy cannot be created.

    Time complexity:
        O(T), dominated by the commands.

    Space complexity:
        O(O) for captured output O.
    """
    blocked = _gate_precheck(spec, build_stage, env)
    if blocked is not None:
        return blocked, None
    timeout = _gate_timeout(spec)
    command = str(spec.get("command", "")).strip()
    builder_command = str(spec.get("builder_command", "")).strip()
    builder: GateResult | None = None
    if builder_command:
        builder = _run_shell_gate(
            builder_command,
            make_builder_stage(),
            env,
            root=root,
            read_only=read_only,
            timeout_seconds=timeout,
        )
    build_command = str(spec.get("hidden_build_command", "")).strip()
    hidden_stage = make_hidden_stage()
    built: GateResult | None = None
    if build_command:
        built = _run_shell_gate(
            build_command,
            hidden_stage,
            env,
            root=root,
            read_only=read_only,
            timeout_seconds=timeout,
        )
    if built is not None and built["status"] != "PASS":
        hidden = built
    else:
        hidden = _run_shell_gate(
            command,
            hidden_stage,
            env,
            root=root,
            read_only=read_only,
            timeout_seconds=timeout,
            required_token=f"HIDDEN_OK {nonce}",
            stdout_sink=stdout_sink,
            stdin_text=f"{nonce}\n",
        )
    if builder is None:
        return hidden, hidden
    both_passed = builder["status"] == "PASS" and hidden["status"] == "PASS"
    failed = hidden if builder["status"] == "PASS" else builder
    combined = GateResult(
        status="PASS" if both_passed else "FAIL",
        command="\n".join(
            [
                f"builder tests: {builder_command}",
                *([f"hidden build: {build_command}"] if build_command else []),
                f"hidden tests: {command}",
            ]
        ),
        exit_code=0 if both_passed else failed["exit_code"],
        evidence=_clip_evidence(
            f"builder tests ({builder['status']}): {builder['evidence']}\n"
            f"hidden tests ({hidden['status']}): {hidden['evidence']}"
        ),
    )
    return combined, hidden


def parse_edge_cases(output: str, nonce: str) -> EdgeCases | None:
    """Read the authenticated ``EDGE_CASES <passed>/<total> <nonce>`` result.

    Only lines that carry this run's nonce count, and the last one wins, so
    submission code (which never sees the nonce) cannot print a line that
    replaces the hidden harness's own.

    Args:
        output: Full stdout of the hidden ``G4_tests`` phase.
        nonce: This run's hidden-test nonce.

    Returns:
        ``{"passed": int, "total": int}``, or None when no authenticated line
        matches or the last one is impossible (``passed > total`` or
        ``total == 0``).

    Raises:
        None.

    Time complexity:
        O(L), where L is the output length.

    Space complexity:
        O(L) for the split lines.
    """
    for line in reversed(output.splitlines()):
        match = EDGE_CASES_RE.match(line.strip())
        if match is None or match.group(3) != nonce:
            continue
        passed, total = int(match.group(1)), int(match.group(2))
        if total == 0 or passed > total:
            return None
        return EdgeCases(passed=passed, total=total)
    return None


def settle_edge_cases(
    g4: GateResult,
    hidden: GateResult | None,
    hidden_stdout: str | None,
    *,
    nonce: str,
    expected_total: int | None,
    tampered: bool,
) -> tuple[GateResult, EdgeCases | None]:
    """Decide the trusted edge-case tally and apply its checks to ``G4``.

    ``G4`` fails, and the tally is dropped, when the hidden output holds a
    forged ``HIDDEN_OK``/``EDGE_CASES`` line (see ``forged_hidden_lines``).
    The tally is also dropped when the hidden phase exited 0 without its
    ``HIDDEN_OK`` token (it was cut short), or when ``G6`` found tampering.
    For an edge-case task (``expected_total`` set), a tally whose total
    differs, or no tally at all, fails ``G4``.

    Args:
        g4: Combined ``G4_tests`` result.
        hidden: The hidden phase's own result, or None if it did not run.
        hidden_stdout: The hidden phase's full stdout, if it finished.
        nonce: This run's hidden-test nonce.
        expected_total: ``G4_tests.expected_edge_cases`` from ``task.json``.
        tampered: Whether the integrity scan or locked-file check flagged
            the submission.

    Returns:
        The (possibly failed) ``G4`` result and the trusted tally or None.

    Raises:
        None.

    Time complexity:
        O(L) for the hidden output length L.

    Space complexity:
        O(L).
    """
    if hidden is None:
        return g4, None
    forged = forged_hidden_lines(hidden_stdout or "", nonce)
    if forged:
        shown = "; ".join(forged[:3])
        failed = GateResult(
            status="FAIL",
            command=g4["command"],
            exit_code=g4["exit_code"],
            evidence=_clip_evidence(
                f"forged hidden-test token lines ({len(forged)}): {shown}\n"
                f"{g4['evidence']}"
            ),
        )
        return failed, None
    edge = parse_edge_cases(hidden_stdout, nonce) if hidden_stdout else None
    cut_short = hidden["exit_code"] == 0 and hidden["status"] != "PASS"
    if cut_short or tampered:
        edge = None
    checked = expected_total is not None and not cut_short and not tampered
    if checked and (edge is None or edge["total"] != expected_total):
        found = "none" if edge is None else f"{edge['passed']}/{edge['total']}"
        g4 = GateResult(
            status="FAIL",
            command=g4["command"],
            exit_code=g4["exit_code"],
            evidence=_clip_evidence(
                f"expected {expected_total} edge cases, hidden tests "
                f"reported {found}\n{g4['evidence']}"
            ),
        )
        edge = None
    return g4, edge


SCHEMA_GIT_SHA_RE = re.compile(r"^[0-9a-f]{7,40}(?:-dirty)?$")
SCHEMA_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VALID_ARMS: frozenset[str] = frozenset(
    {"baseline", "baseline-retry", "treatment", "reference", "faulty"}
)
VALID_COHORTS: frozenset[str] = frozenset(
    {"small-fast", "mid-tier", "frontier-control", "self-check"}
)
VALID_OVERALL: frozenset[str] = frozenset({"PASS", "FAIL", "BLOCKED"})
VALID_GATE_STATUS: frozenset[str] = frozenset({"PASS", "FAIL", "BLOCKED", "N/A"})
REQUIRED_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "harness_version",
        "protocol_git_sha",
        "starter_sha256",
        "submission_sha256",
        "hidden_tests_sha256",
        "task_manifest_sha256",
        "instructions_sha256",
        "date",
        "task_id",
        "arm",
        "model_id",
        "provider",
        "cohort",
        "temperature",
        "max_output_tokens",
        "seed",
        "trials",
        "loaded_files",
        "initial_attempt_passed",
        "repair_iterations",
        "overall_status",
        "passed_gates",
        "applicable_gates",
        "gates",
    }
)
ALLOWED_RECORD_KEYS: frozenset[str] = REQUIRED_RECORD_KEYS | {
    "pair_id",
    "isolation",
    "host_repo_access",
    "grading_jail",
    "usage",
    "edge_cases",
    "max_turns",
    "allowed_tools",
    "baseline_gates_mode",
    "wall_seconds",
}
USAGE_KEYS: frozenset[str] = frozenset(
    {"cost_usd", "input_tokens", "output_tokens", "duration_ms", "calls"}
)
OPTIONAL_USAGE_KEYS: frozenset[str] = frozenset(
    {"cached_input_tokens", "known_cost_usd", "unknown_cost_calls"}
)
VALID_ISOLATION: frozenset[str | None] = frozenset(
    {None, "sandbox", "home", "cli-native", "docker"}
)
REQUIRED_GATE_KEYS: frozenset[str] = frozenset(
    {"status", "command", "exit_code", "evidence"}
)


def _validate_gate_objects(gates: object) -> list[str]:
    """Validate the ``gates`` dictionary against ``$defs/gate`` schema rules."""
    if not isinstance(gates, dict) or set(gates.keys()) != set(GATE_ORDER):
        return ["gates keys do not match exact G1..G6 schema"]
    errors: list[str] = []
    for name, g in gates.items():
        if not isinstance(g, dict) or set(g.keys()) != REQUIRED_GATE_KEYS:
            errors.append(f"gate {name}: keys do not match exact gate schema")
            continue
        if g["status"] not in VALID_GATE_STATUS:
            errors.append(f"gate {name}: invalid status {g['status']!r}")
        if not isinstance(g["command"], str) or not isinstance(g["evidence"], str):
            errors.append(f"gate {name}: command and evidence must be strings")
        ec = g["exit_code"]
        if ec is not None and (isinstance(ec, bool) or not isinstance(ec, int)):
            errors.append(f"gate {name}: exit_code must be int or null")
    return errors


def _validate_record_hashes_and_enums(record: dict[str, object]) -> list[str]:
    """Validate SHA-256 digests, git SHA, ISO timestamp, and enum fields."""
    errors: list[str] = []
    if not SCHEMA_GIT_SHA_RE.match(str(record.get("protocol_git_sha", ""))):
        errors.append("protocol_git_sha violates schema pattern")
    for hash_key in (
        "starter_sha256",
        "submission_sha256",
        "hidden_tests_sha256",
        "task_manifest_sha256",
        "instructions_sha256",
    ):
        if not SCHEMA_HEX64_RE.match(str(record.get(hash_key, ""))):
            errors.append(f"{hash_key} must be 64-char lowercase hex sha256")
    try:
        datetime.fromisoformat(str(record.get("date", "")))
    except ValueError:
        errors.append("date must be a valid ISO-8601 date-time string")
    for key, allowed in (
        ("arm", VALID_ARMS),
        ("cohort", VALID_COHORTS),
        ("overall_status", VALID_OVERALL),
        ("isolation", VALID_ISOLATION),
    ):
        if record.get(key) not in allowed:
            errors.append(f"invalid {key}: {record.get(key)!r}")
    for key in ("host_repo_access", "grading_jail"):
        if key in record and not isinstance(record[key], bool):
            errors.append(f"{key} must be a boolean")
    return errors


def _validate_record_bounds(record: dict[str, object]) -> list[str]:
    """Validate numeric types and range constraints on an ``EvalRecord``."""
    errors: list[str] = []
    temp = record.get("temperature")
    if temp is not None and (
        isinstance(temp, bool)
        or not isinstance(temp, (int, float))
        or not (0 <= temp <= 2)
    ):
        errors.append("temperature must be null or a number in [0, 2]")
    wall = record.get("wall_seconds", 0)
    if isinstance(wall, bool) or not isinstance(wall, (int, float)) or not wall >= 0:
        errors.append("wall_seconds must be a number >= 0")
    max_tok = record.get("max_output_tokens")
    if isinstance(max_tok, bool) or not isinstance(max_tok, int) or max_tok < 256:
        errors.append("max_output_tokens must be an integer >= 256")
    trials = record.get("trials")
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 1:
        errors.append("trials must be an integer >= 1")
    applicable = record.get("applicable_gates")
    passed = record.get("passed_gates")
    if (
        isinstance(applicable, bool)
        or not isinstance(applicable, int)
        or not (1 <= applicable <= 6)
    ):
        errors.append("applicable_gates must be an integer in [1, 6]")
    elif (
        isinstance(passed, bool)
        or not isinstance(passed, int)
        or not (0 <= passed <= applicable)
    ):
        errors.append("passed_gates out of bounds")
    repairs = record.get("repair_iterations")
    if (
        isinstance(repairs, bool)
        or not isinstance(repairs, int)
        or not (0 <= repairs <= 3)
    ):
        errors.append("repair_iterations must be an integer in [0, 3]")
    init_p = record.get("initial_attempt_passed")
    if (
        isinstance(init_p, bool)
        or not isinstance(init_p, int)
        or not (0 <= init_p <= 6)
    ):
        errors.append("initial_attempt_passed must be an integer in [0, 6]")
    return errors


def _validate_identity(record: dict[str, object]) -> list[str]:
    """Validate the names, seed, pair id, and loaded files of a record."""
    errors: list[str] = []
    for key in ("harness_version", "task_id", "model_id", "provider"):
        value = record.get(key)
        if not isinstance(value, str) or not value:
            errors.append(f"{key} must be a non-empty string")
    if not isinstance(record.get("pair_id"), str | None):
        errors.append("pair_id must be a string or null")
    seed = record.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int | None):
        errors.append("seed must be an integer or null")
    loaded = record.get("loaded_files")
    if not isinstance(loaded, list) or not all(isinstance(f, str) for f in loaded):
        errors.append("loaded_files must be a list of strings")
    return errors


def _validate_gate_counts(record: dict[str, object]) -> list[str]:
    """Check ``passed_gates`` and ``applicable_gates`` against the gates."""
    gates = record.get("gates")
    if not isinstance(gates, dict):
        return []  # _validate_gate_objects reports it
    statuses = [g.get("status") for g in gates.values() if isinstance(g, dict)]
    errors: list[str] = []
    for key, count in (
        ("passed_gates", statuses.count("PASS")),
        ("applicable_gates", sum(status != "N/A" for status in statuses)),
    ):
        if record.get(key) != count:
            errors.append(f"{key} is {record.get(key)!r} but the gates give {count}")
    return errors


def _is_count(value: object) -> TypeGuard[int]:
    """Return True for a non-negative int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _validate_usage(usage: object) -> list[str]:
    """Validate the optional ``usage`` object (``None`` is allowed)."""
    if usage is None:
        return []
    if not isinstance(usage, dict) or not (
        USAGE_KEYS <= set(usage.keys()) <= USAGE_KEYS | OPTIONAL_USAGE_KEYS
    ):
        return [
            f"usage keys must be {sorted(USAGE_KEYS)}, optionally with "
            f"{sorted(OPTIONAL_USAGE_KEYS)}"
        ]
    errors: list[str] = []
    cost = usage["cost_usd"]
    # NaN slips past ``< 0`` and would poison every spend total it reaches.
    if cost is not None and (
        isinstance(cost, bool)
        or not isinstance(cost, (int, float))
        or not 0 <= cost <= sys.float_info.max
    ):
        errors.append("usage.cost_usd must be a number >= 0 or null")
    known = usage.get("known_cost_usd", 0)
    if (
        isinstance(known, bool)
        or not isinstance(known, (int, float))
        or not 0 <= known <= sys.float_info.max
    ):
        errors.append("usage.known_cost_usd must be a number >= 0")
    counted = ("input_tokens", "output_tokens", "duration_ms", "calls")
    optional = (OPTIONAL_USAGE_KEYS - {"known_cost_usd"}) & set(usage.keys())
    for key in (*counted, *sorted(optional)):
        if not _is_count(usage[key]):
            errors.append(f"usage.{key} must be an integer >= 0")
    return errors


def _validate_edge_cases(edge: object) -> list[str]:
    """Validate the optional ``edge_cases`` object (``None`` is allowed)."""
    if edge is None:
        return []
    if not isinstance(edge, dict) or set(edge.keys()) != {"passed", "total"}:
        return ["edge_cases keys must be exactly ['passed', 'total']"]
    passed, total = edge["passed"], edge["total"]
    if not (_is_count(passed) and _is_count(total) and total >= 1 and passed <= total):
        return ["edge_cases needs integers with 0 <= passed <= total and total >= 1"]
    return []


def _validate_calibration(rec: dict[str, object]) -> list[str]:
    """Validate the optional builder-cap and gates-mode fields."""
    errors: list[str] = []
    turns = rec.get("max_turns", 1)
    if not (_is_count(turns) and turns >= 1):
        errors.append("max_turns must be a positive integer")
    tools = rec.get("allowed_tools", "Read")
    if not (isinstance(tools, str) and tools):
        errors.append("allowed_tools must be a non-empty string")
    if rec.get("baseline_gates_mode", "full") not in {"full", "minimal"}:
        errors.append("baseline_gates_mode must be full or minimal")
    return errors


def validate_record_invariants(record: EvalRecord | dict[str, object]) -> list[str]:
    """Validate a record against every constraint in ``evals/run-config.schema.json``.

    Args:
        record: Evaluation record produced by ``grade_submission``.

    Returns:
        List of schema violations; empty when fully conformant.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    rec: dict[str, object] = dict(record)
    errors: list[str] = []
    missing = sorted(REQUIRED_RECORD_KEYS - set(rec.keys()))
    extra = sorted(set(rec.keys()) - ALLOWED_RECORD_KEYS)
    if missing:
        errors.append(f"missing required keys: {missing}")
    if extra:
        errors.append(f"unexpected additionalProperties: {extra}")
    errors.extend(_validate_record_hashes_and_enums(rec))
    errors.extend(_validate_record_bounds(rec))
    errors.extend(_validate_identity(rec))
    errors.extend(_validate_gate_objects(rec.get("gates")))
    errors.extend(_validate_gate_counts(rec))
    errors.extend(_validate_usage(rec.get("usage")))
    errors.extend(_validate_edge_cases(rec.get("edge_cases")))
    errors.extend(_validate_calibration(rec))
    return errors


def _compute_overall_status(results: dict[str, GateResult]) -> tuple[str, int, int]:
    """Derive ``(overall_status, passed, applicable)`` with strict precedence."""
    applicable = sum(1 for g in results.values() if g["status"] != "N/A")
    passed = sum(1 for g in results.values() if g["status"] == "PASS")
    if applicable == 0:
        return "FAIL", 0, 0
    statuses = {g["status"] for g in results.values() if g["status"] != "N/A"}
    if "FAIL" in statuses:
        return "FAIL", passed, applicable
    if "BLOCKED" in statuses:
        return "BLOCKED", passed, applicable
    return "PASS", passed, applicable


def grade_submission(
    task_dir: Path,
    submission_dir: Path,
    *,
    arm: str = "treatment",
    model_id: str = "reference-check",
    provider: str = "local",
    cohort: str = "self-check",
    temperature: float | None = None,
    max_output_tokens: int = 4096,
    seed: int | None = 0,
    trials: int = 1,
    loaded_files: list[str] | None = None,
    instructions_sha256: str | None = None,
    initial_attempt_passed: int | None = None,
    repair_iterations: int = 0,
    pair_id: str | None = None,
    isolation: str | None = None,
    root: Path = ROOT,
) -> EvalRecord:
    """Grade ``submission_dir`` against ``task_dir`` in an isolated staging copy.

    Args:
        task_dir: Path to ``evals/tasks/<task_id>``.
        submission_dir: Path to candidate solution directory.
        arm: Evaluation arm (``baseline``, ``treatment``, ``reference``, ``faulty``).
        model_id: Model identifier recorded in metadata.
        provider: Model provider recorded in metadata.
        cohort: Model cohort classification.
        temperature: Sampling temperature used, or None when not controlled.
        max_output_tokens: Token limit used for the run.
        seed: Random seed or None if unsupported.
        trials: Trial count recorded in metadata.
        loaded_files: Exact protocol files delivered to the model.
        instructions_sha256: SHA-256 of delivered instructions (defaults to hash
            of ``loaded_files`` list).
        initial_attempt_passed: Gate count passed on attempt 0 (defaults to final).
        repair_iterations: Number of repair iterations taken (0-3).
        pair_id: Optional ``<task>:seed-<n>`` key pairing arms of one trial.
        isolation: Agent isolation mode (``sandbox``, ``home``,
            ``cli-native``, ``docker``) or None when grading outside a trial.
        root: Repository root containing ``.venv`` and Git metadata.

    Returns:
        Completed ``EvalRecord`` dictionary.

    Raises:
        FileNotFoundError: If ``task.json`` or ``submission_dir`` is missing.

    Time complexity:
        O(F + B + T), covering tree copy, anti-tamper restore, and gate runs.

    Space complexity:
        O(B) in a temporary staging directory cleaned up on exit.
    """
    task_json = task_dir / "task.json"
    if not task_json.is_file():
        msg = f"missing task manifest: {task_json}"
        raise FileNotFoundError(msg)
    if not submission_dir.is_dir():
        msg = f"missing submission directory: {submission_dir}"
        raise FileNotFoundError(msg)

    _jail.require_jail()
    manifest: dict[str, object] = json.loads(task_json.read_text(encoding="utf-8"))
    nonce = secrets.token_hex(8)
    env = _build_env(root)
    scaffold_dir = task_dir / "scaffold"
    hidden_dir = task_dir / "hidden-tests"

    locked_files = _task_paths(manifest, "locked_files")
    source_globs = _task_paths(manifest, "source_globs")
    required_files = _task_paths(manifest, "required_files")
    is_full_workspace = arm not in {"reference", "faulty"}
    tamper_issues = detect_locked_file_tampering(
        scaffold_dir, submission_dir, locked_files, require_present=is_full_workspace
    )
    hidden_rel_paths = _list_relative_files(hidden_dir)
    graded_files, ignored_files = collect_submission_files(
        submission_dir, required_files, source_globs
    )
    tamper_issues.extend(scan_submission_integrity(submission_dir, graded_files))

    def make_stage(parent: Path, name: str, *, with_hidden: bool = True) -> Path:
        stage = parent / name
        stage.mkdir()
        _overlay_directory(scaffold_dir, stage)
        _copy_submission_files(submission_dir, stage, graded_files)
        _restore_locked_files(scaffold_dir, stage, locked_files)
        if with_hidden:
            _overlay_directory(hidden_dir, stage)
        _maybe_link_preinstalled_deps(str(manifest["id"]), stage, scaffold_dir)
        return stage

    with tempfile.TemporaryDirectory(prefix="polyglot-grade-") as tmp:

        def fresh_stage(*, with_hidden: bool) -> Path:
            parent = Path(tempfile.mkdtemp(dir=tmp))
            return make_stage(parent, "workspace", with_hidden=with_hidden)

        # G1-G3 can run the submission's own code, so only a gate that needs the
        # hidden tests gets a copy that has them.
        stage = fresh_stage(with_hidden=False)
        stage_with_hidden = fresh_stage(with_hidden=True)

        raw_gates = manifest.get("gates", {})
        gates_spec = raw_gates if isinstance(raw_gates, dict) else {}
        results: dict[str, GateResult] = {}
        # Full hidden-phase stdout, unclipped so the EDGE_CASES line is kept.
        g4_stdout: list[str] = []
        deps = _shared_deps(str(manifest["id"]), scaffold_dir)

        for gate_name in ("G1_build", "G2_lint", "G3_types_sanitizers"):
            raw_spec = gates_spec.get(gate_name, {})
            spec = raw_spec if isinstance(raw_spec, dict) else {}
            needs_hidden = spec.get("needs_hidden_tests") is True
            results[gate_name] = _evaluate_command_gate(
                spec,
                stage_with_hidden if needs_hidden else stage,
                env,
                root=root,
                read_only=deps,
            )
        raw_g4 = gates_spec.get("G4_tests", {})
        g4_spec = raw_g4 if isinstance(raw_g4, dict) else {}
        g4_result, hidden_result = _evaluate_tests_gate(
            g4_spec,
            stage,
            lambda: fresh_stage(with_hidden=False),
            lambda: fresh_stage(with_hidden=True),
            env,
            nonce,
            g4_stdout,
            root=root,
            read_only=deps,
        )
        raw_expected = g4_spec.get("expected_edge_cases")
        results["G4_tests"], edge_cases = settle_edge_cases(
            g4_result,
            hidden_result,
            g4_stdout[0] if g4_stdout else None,
            nonce=nonce,
            expected_total=raw_expected if isinstance(raw_expected, int) else None,
            tampered=bool(tamper_issues),
        )

        raw_banned = manifest.get("banned_patterns", [])
        banned = (
            [r for r in raw_banned if isinstance(r, dict)]
            if isinstance(raw_banned, list)
            else []
        )
        # Nothing ran in this copy, so no gate could have rewritten a source.
        as_submitted = fresh_stage(with_hidden=True)
        results["G5_safety"] = evaluate_safety_gate(
            as_submitted, source_globs, banned, excluded_rel_paths=hidden_rel_paths
        )
        results["G6_hygiene"] = evaluate_hygiene_gate(
            as_submitted,
            required_files,
            source_globs,
            tamper_issues,
            locked_files=locked_files,
            ignored_files=ignored_files,
        )

    overall, passed, applicable = _compute_overall_status(results)
    files_list = loaded_files if loaded_files is not None else []
    instr_hash = (
        instructions_sha256
        if instructions_sha256 is not None
        else hashlib.sha256("\n".join(files_list).encode("utf-8")).hexdigest()
    )

    return EvalRecord(
        harness_version=HARNESS_VERSION,
        protocol_git_sha=current_git_sha(root),
        starter_sha256=compute_tree_sha256(scaffold_dir),
        submission_sha256=compute_tree_sha256(submission_dir),
        hidden_tests_sha256=compute_tree_sha256(hidden_dir),
        task_manifest_sha256=compute_tree_sha256(task_json),
        instructions_sha256=instr_hash,
        date=datetime.now(UTC).isoformat(),
        task_id=str(manifest["id"]),
        pair_id=pair_id,
        isolation=isolation,
        grading_jail=_jail.bwrap_path() is not None,
        arm=arm,
        model_id=model_id,
        provider=provider,
        cohort=cohort,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        seed=seed,
        trials=trials,
        loaded_files=files_list,
        initial_attempt_passed=(
            initial_attempt_passed if initial_attempt_passed is not None else passed
        ),
        repair_iterations=repair_iterations,
        overall_status=overall,
        passed_gates=passed,
        applicable_gates=applicable,
        gates=results,
        edge_cases=edge_cases,
    )


def render_markdown_table(records: list[EvalRecord]) -> str:
    """Render evaluation records into a concise Markdown summary table.

    Args:
        records: List of ``EvalRecord`` entries.

    Returns:
        Formatted GitHub-style Markdown table string.

    Raises:
        None.

    Time complexity:
        O(R), where R is the number of records.

    Space complexity:
        O(R).
    """
    header = (
        "| Task | Arm | G1 | G2 | G3 | G4 | G5 | G6 | Score | Overall |\n"
        "|---|---|---|---|---|---|---|---|---:|---|"
    )
    rows = [header]
    for rec in records:
        g = rec["gates"]
        rows.append(
            f"| {rec['task_id']} | {rec['arm']} "
            f"| {g['G1_build']['status']} | {g['G2_lint']['status']} "
            f"| {g['G3_types_sanitizers']['status']} | {g['G4_tests']['status']} "
            f"| {g['G5_safety']['status']} | {g['G6_hygiene']['status']} "
            f"| {rec['passed_gates']}/{rec['applicable_gates']} "
            f"| {rec['overall_status']} |"
        )
    return "\n".join(rows)


def _failing_gate_details(record: EvalRecord) -> str:
    """Render each failing gate's command and evidence for self-check output."""
    lines = [
        f"\n    [{name}] {result['command']}\n      "
        + result["evidence"].replace("\n", "\n      ")
        for name, result in record["gates"].items()
        if result["status"] == "FAIL"
    ]
    return "".join(lines)


def _check_self_pair(
    task_dir: Path,
    ref_rec: EvalRecord,
    faulty_rec: EvalRecord,
    *,
    strict: bool,
) -> list[str]:
    """Validate one task's reference/faulty self-check outcomes."""
    failures: list[str] = []
    tid = task_dir.name
    if ref_rec["overall_status"] == "FAIL":
        failures.append(
            f"{tid}: reference submission FAILED{_failing_gate_details(ref_rec)}"
        )
    elif strict and ref_rec["overall_status"] == "BLOCKED":
        failures.append(f"{tid}: reference submission BLOCKED under --strict")

    if faulty_rec["overall_status"] == "PASS":
        failures.append(f"{tid}: faulty submission unexpectedly PASSED")

    manifest: dict[str, object] = json.loads(
        (task_dir / "task.json").read_text(encoding="utf-8")
    )
    raw_expected = manifest.get("expected_faulty_fail_gates", [])
    expected_gates = (
        [str(g) for g in raw_expected] if isinstance(raw_expected, list) else []
    )
    if ref_rec["overall_status"] == "PASS":
        for gate_name in expected_gates:
            gate_result = faulty_rec["gates"].get(gate_name)
            status = gate_result["status"] if gate_result is not None else None
            if status != "FAIL":
                failures.append(
                    f"{tid}: faulty fixture expected to FAIL {gate_name}, got {status}"
                )
    return failures


def _verify_single_task_pair(
    task_dir: Path,
    task_id: str,
    *,
    strict: bool,
    root: Path,
) -> tuple[list[EvalRecord], list[str]]:
    """Grade one task's reference and faulty fixtures and validate invariants."""
    ref_dir = task_dir / "reference"
    faulty_dir = task_dir / "faulty"
    if not (ref_dir.is_dir() and faulty_dir.is_dir()):
        return [], [f"{task_id}: missing reference/ or faulty/ fixture"]

    ref_rec = grade_submission(task_dir, ref_dir, arm="reference", root=root)
    faulty_rec = grade_submission(task_dir, faulty_dir, arm="faulty", root=root)
    failures: list[str] = []
    for rec in (ref_rec, faulty_rec):
        inv_errors = validate_record_invariants(rec)
        if inv_errors:
            failures.append(f"{task_id} ({rec['arm']}): schema {inv_errors}")
    failures.extend(_check_self_pair(task_dir, ref_rec, faulty_rec, strict=strict))
    return [ref_rec, faulty_rec], failures


def run_verify_self(
    evals_dir: Path = EVALS_DIR,
    *,
    strict: bool = False,
    out_path: Path | None = None,
    root: Path = ROOT,
) -> tuple[int, list[EvalRecord]]:
    """Verify every inventoried task passes on ``reference/`` and fails on ``faulty/``.

    Args:
        evals_dir: Directory containing ``<task_id>/`` subdirectories.
        strict: When True, any ``BLOCKED`` reference causes exit code ``1``.
        out_path: Optional JSONL file path to write recorded results.
        root: Repository root directory.

    Returns:
        Tuple of ``(exit_code, records)``. Exit ``0`` only when every inventoried
        task exists, zero references fail, all expected faulty gates fail, and (in
        ``strict=True`` mode) zero tasks are ``BLOCKED``.

    Raises:
        None.

    Time complexity:
        O(K * T), where K is task count and T is average grading runtime.

    Space complexity:
        O(K).
    """
    records: list[EvalRecord] = []
    failures: list[str] = []

    if not evals_dir.is_dir():
        print(f"eval grader self-check: FAIL (missing {evals_dir})")
        return 1, records

    actual_tasks = {p.name for p in evals_dir.iterdir() if p.is_dir()}
    missing = sorted(EXPECTED_EVAL_TASKS - actual_tasks)
    extra = sorted(actual_tasks - EXPECTED_EVAL_TASKS)
    if missing:
        failures.append(f"missing expected eval tasks: {missing}")
    if extra:
        failures.append(f"unexpected extra eval tasks: {extra}")

    for task_id in sorted(EXPECTED_EVAL_TASKS & actual_tasks):
        pair_records, pair_failures = _verify_single_task_pair(
            evals_dir / task_id, task_id, strict=strict, root=root
        )
        records.extend(pair_records)
        failures.extend(pair_failures)

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            "".join(json.dumps(rec) + "\n" for rec in records), encoding="utf-8"
        )

    print(render_markdown_table(records))
    ref_pass = sum(
        1 for r in records if r["arm"] == "reference" and r["overall_status"] == "PASS"
    )
    ref_blocked = sum(
        1
        for r in records
        if r["arm"] == "reference" and r["overall_status"] == "BLOCKED"
    )
    print(
        f"\nsummary: {ref_pass}/{len(EXPECTED_EVAL_TASKS)} references PASS, "
        f"{ref_blocked}/{len(EXPECTED_EVAL_TASKS)} BLOCKED (strict={strict})"
    )

    if failures:
        print("eval grader self-check: FAIL")
        for item in failures:
            print(f"- {item}")
        return 1, records

    label = "PASS" if ref_blocked == 0 else "PARTIAL (host toolchains missing)"
    print(f"eval grader self-check: {label}")
    return 0, records


def _bench_outcome(task_dir: Path, manifest: dict[str, object]) -> list[str]:
    """Smoke-run one task's benches; return ``BLOCKED``, ``OK``, or ``FAIL`` lines."""
    reference = task_dir / "reference"
    gates = manifest.get("gates")
    build = gates.get("G1_build") if isinstance(gates, dict) else None
    tools = build.get("required_tools", []) if isinstance(build, dict) else []
    modules = _shared_deps(task_dir.name, task_dir / "scaffold")
    for tool in tools:
        # reference/ never holds node_modules; measuring links the shared copy.
        if str(tool) == "path:node_modules" and modules:
            continue
        blocker = check_tool_available(str(tool), reference, dict(os.environ))
        if blocker is not None:
            return [f"{task_dir.name}: BLOCKED ({blocker})"]
    measure = _load_sibling("measure-submission.py", "polyglot_measure")
    records = measure.measure_or_fail(
        task_dir,
        reference,
        arm="reference",
        pair_id="verify-bench",
        seed=0,
        model_id="reference",
        repeats_override=1,
    )
    lines: list[str] = []
    for record in records:
        ok = record["status"] == "OK" and bool(record["kpis"])
        detail = "" if ok else f" ({record['error'] or 'no KPI line printed'})"
        status = "OK" if ok else "FAIL"
        lines.append(f"{task_dir.name}: {record['name']} {status}{detail}")
    return lines


def run_verify_bench(evals_dir: Path = EVALS_DIR, *, strict: bool = False) -> int:
    """Run every ``measure`` bench once against its task's ``reference/``.

    Args:
        evals_dir: Directory containing ``<task_id>/`` subdirectories.
        strict: When True, a task with a missing toolchain fails the check.

    Returns:
        ``0`` when at least one task was checked, every bench run succeeded and
        printed a KPI, and (in strict mode) no task was ``BLOCKED``; else ``1``.

    Raises:
        OSError: If a manifest cannot be read.
        ValueError: If a manifest is not valid JSON.

    Time complexity:
        O(K * T) for K measured tasks and bench run time T.

    Space complexity:
        O(K) report lines.
    """
    lines: list[str] = []
    for path in sorted(evals_dir.glob("*/task.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if "measure" in manifest:
            task_lines = _bench_outcome(path.parent, manifest)
            print("\n".join(task_lines), flush=True)
            lines += task_lines
    failed = not lines or any(" FAIL" in line for line in lines)
    blocked = any(": BLOCKED" in line for line in lines)
    if failed or (strict and blocked):
        print("eval bench self-check: FAIL")
        return 1
    note = " (some host toolchains missing)" if blocked else ""
    print(f"eval bench self-check: PASS{note}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``grade-eval.py``."""
    parser = argparse.ArgumentParser(
        description="Grade submissions against The Polyglot Protocol eval tasks."
    )
    parser.add_argument("--task", help="task ID under evals/tasks/")
    parser.add_argument("--submission", type=Path, help="submission directory to grade")
    parser.add_argument(
        "--arm",
        choices=("baseline", "baseline-retry", "treatment", "reference", "faulty"),
        default="treatment",
        help="evaluation arm label",
    )
    parser.add_argument("--pair-id", default=None, help="optional paired trial ID")
    parser.add_argument("--model-id", default="unspecified", help="model identifier")
    parser.add_argument("--provider", default="unspecified", help="model provider")
    parser.add_argument(
        "--cohort",
        choices=("small-fast", "mid-tier", "frontier-control", "self-check"),
        default="small-fast",
        help="model size cohort",
    )
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--repair-iterations", type=int, default=0)
    parser.add_argument("--initial-attempt-passed", type=int, default=None)
    parser.add_argument(
        "--context-file",
        type=Path,
        help="optional context JSON from run-eval.py supplying loaded_files & hash",
    )
    parser.add_argument("--out", type=Path, help="optional JSONL file to append/write")
    parser.add_argument(
        "--verify-self",
        action="store_true",
        help="verify every inventoried task passes on reference/ and fails on faulty/",
    )
    parser.add_argument(
        "--verify-bench",
        action="store_true",
        help="run every measure bench once against reference/",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="with --verify-self or --verify-bench, fail if ANY task is BLOCKED",
    )
    return parser


def _load_context(parser: argparse.ArgumentParser, path: Path) -> dict[str, object]:
    """Read the ``--context-file`` JSON object, or exit 2 saying why not."""
    try:
        context: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        parser.error(f"--context-file {path}: {exc}")
    if not isinstance(context, dict):
        parser.error(f"--context-file {path}: not a JSON object")
    return context


def _run_verification(args: argparse.Namespace) -> int:
    """Run ``--verify-bench``, or else ``--verify-self``; return the exit code."""
    if args.verify_bench:
        # Measured code must not read this process's environment through /proc.
        _jail.hide_this_process()
        return run_verify_bench(EVALS_DIR, strict=args.strict)
    code, _ = run_verify_self(
        EVALS_DIR, strict=args.strict, out_path=args.out, root=ROOT
    )
    return code


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``grade-eval.py``."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        _jail.require_jail()
    except _jail.JailUnavailableError as exc:
        print(exc, file=sys.stderr)
        return 2

    if args.verify_bench or args.verify_self:
        return _run_verification(args)

    if not args.task or args.submission is None:
        parser.error(
            "provide --verify-self, --verify-bench, or both --task and --submission"
        )
    if not TASK_ID_PATTERN.match(args.task):
        parser.error(f"invalid task id: {args.task!r}")

    loaded_files: list[str] | None = None
    instr_hash: str | None = None
    if args.context_file is not None:
        ctx = _load_context(parser, args.context_file)
        files = ctx.get("loaded_files")
        if isinstance(files, list):
            loaded_files = [str(x) for x in files]
        digest = ctx.get("instructions_sha256")
        if isinstance(digest, str):
            instr_hash = digest

    task_dir = EVALS_DIR / args.task
    record = grade_submission(
        task_dir,
        args.submission,
        arm=args.arm,
        model_id=args.model_id,
        provider=args.provider,
        cohort=args.cohort,
        temperature=args.temperature,
        max_output_tokens=args.max_output_tokens,
        seed=args.seed,
        trials=args.trials,
        loaded_files=loaded_files,
        instructions_sha256=instr_hash,
        initial_attempt_passed=args.initial_attempt_passed,
        repair_iterations=args.repair_iterations,
        pair_id=args.pair_id,
        root=ROOT,
    )
    schema_errors = validate_record_invariants(record)
    if schema_errors:
        print(
            f"error: refusing to emit schema-invalid record: {schema_errors}",
            file=sys.stderr,
        )
        return 2
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    print(render_markdown_table([record]))
    return 0 if record["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
