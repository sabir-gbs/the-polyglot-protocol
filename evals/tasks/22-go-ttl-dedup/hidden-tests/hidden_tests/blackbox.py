"""Grader-owned black-box hidden-test runner for program-style eval tasks.

Tasks 22-29 share this file (a repository test keeps the copies identical).
The code under test is a separate process for every case, so it never shares a
process with the per-run nonce, the expected output, or the verdict:

1. This runner reads the nonce from standard input before anything else,
   points standard input at ``/dev/null``, and makes itself non-dumpable, so a
   same-user process cannot read its memory or write to its output.
2. It imports ``cases.py`` and, with ``--remove-cases``, deletes that file, so
   neither the build nor a program under test can read the expected output.
3. Only then, with ``--build <command>``, it builds the submission, so a build
   cannot compile the expected output into the program.
4. It runs each case's command in its own process group with only that case's
   input, then compares the exit code, standard output and (when the case asks)
   standard error and the files left behind.
5. It prints ``HIDDEN_OK <nonce>`` only when every case passed, then
   ``EDGE_CASES <passed>/<total> <nonce>``.

Run it as ``python3 -I``: the code under test can write to this directory,
and without that flag a module it left here would be imported by this process.

A case is a dict with ``name`` and ``argv`` and any of: ``stdin`` (str or
bytes), ``stdout`` (str or bytes, default empty), ``exit`` (default 0),
``stderr_has`` (substring), ``env`` (extra variables), ``files`` (list of
``(name, kind, mtime)`` created in a fresh directory that replaces ``@DIR@``
in ``argv``; kind is ``file``, ``dir``, ``link`` (to ``/dev/null``) or
``link:<target>``) and ``remaining`` (every path that directory must hold
afterwards, at any depth).
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import IO, Any

HERE = Path(__file__).resolve().parent
PR_SET_DUMPABLE = 4
OUTPUT_CAP = 4 << 20
CASE_TIMEOUT_SECONDS = 20.0
SHOWN_BYTES = 300


def read_nonce() -> str:
    """Take the nonce off standard input, then point input at ``/dev/null``."""
    nonce = sys.stdin.readline().strip()
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    return nonce


def make_undumpable() -> None:
    """Hide this process's memory and descriptors from other processes."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def load_cases(*, remove: bool) -> list[dict[str, Any]]:
    """Import ``cases.py`` and optionally delete it before any case runs."""
    sys.dont_write_bytecode = True
    path = HERE / "cases.py"
    spec = importlib.util.spec_from_file_location("polyglot_cases", path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if remove:
        path.unlink()
    cases: list[dict[str, Any]] = module.CASES
    return cases


def build(command: str) -> bool:
    """Run the build; True when it succeeded.

    Its standard input is the ``/dev/null`` that ``read_nonce`` left behind.
    """
    sys.stdout.flush()
    result = subprocess.run(  # noqa: S603 - the command comes from task.json
        ["/bin/sh", "-c", command], check=False
    )
    return result.returncode == 0


def _as_bytes(value: str | bytes) -> bytes:
    return value.encode("utf-8") if isinstance(value, str) else value


def _make_files(root: Path, files: list[tuple[str, str, int]]) -> None:
    for name, kind, mtime in files:
        path = root / name
        if kind == "dir":
            path.mkdir()
        elif kind == "link":
            path.symlink_to("/dev/null")
        elif kind.startswith("link:"):
            path.symlink_to(kind.removeprefix("link:"))
        else:
            path.write_bytes(b"x\n")
        os.utime(path, (mtime, mtime), follow_symlinks=False)


def _entries(root: Path) -> list[str]:
    """Every path under ``root``, relative to it; links are not followed."""
    found: list[str] = []
    for folder, dirs, names in os.walk(root):
        here = Path(folder).relative_to(root)
        found += [(here / name).as_posix() for name in (*dirs, *names)]
    return sorted(found)


def _wait(proc: subprocess.Popen[bytes], sinks: tuple[IO[bytes], ...]) -> str:
    """Wait for ``proc``; kill its group on timeout or runaway output."""
    deadline = time.monotonic() + CASE_TIMEOUT_SECONDS
    reason = ""
    while proc.poll() is None and not reason:
        if time.monotonic() > deadline:
            reason = "timed out"
        elif any(os.fstat(s.fileno()).st_size > OUTPUT_CAP for s in sinks):
            reason = "printed too much"
        else:
            time.sleep(0.005)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    return reason


def _shown(data: bytes) -> str:
    """Render output for the failure log without any verdict-like text."""
    text = repr(data[:SHOWN_BYTES])
    return text.replace("HIDDEN_OK", "HIDDEN-OK").replace("EDGE_CASES", "EDGE-CASES")


def run_case(case: dict[str, Any]) -> str:
    """Run one case and return its failure description, or ``""``."""
    with (
        tempfile.TemporaryDirectory(prefix="case-") as scratch,
        tempfile.TemporaryFile() as inp,
        tempfile.TemporaryFile() as out,
        tempfile.TemporaryFile() as err,
    ):
        root = Path(scratch)
        _make_files(root, case.get("files", []))
        argv = [str(a).replace("@DIR@", scratch) for a in case["argv"]]
        inp.write(_as_bytes(case.get("stdin", b"")))
        inp.seek(0)
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv comes from cases.py
                argv,
                stdin=inp,
                stdout=out,
                stderr=err,
                env={**os.environ, **case.get("env", {})},
                start_new_session=True,
            )
        except OSError as exc:
            return f"cannot start: {exc}"
        problem = _wait(proc, (out, err))
        out.seek(0)
        err.seek(0)
        stdout = out.read(OUTPUT_CAP + 1)
        stderr = err.read(OUTPUT_CAP + 1)
        want = _as_bytes(case.get("stdout", b""))
        if problem:
            return problem
        if proc.returncode != case.get("exit", 0):
            return (
                f"exit {proc.returncode}, want {case.get('exit', 0)}; "
                f"stderr {_shown(stderr)}"
            )
        if stdout != want:
            return f"stdout {_shown(stdout)}, want {_shown(want)}"
        if _as_bytes(case.get("stderr_has", b"")) not in stderr:
            return f"stderr {_shown(stderr)} lacks {case['stderr_has']!r}"
        if "remaining" in case:
            left = _entries(root)
            if left != sorted(case["remaining"]):
                return f"left {left!r}, want {sorted(case['remaining'])!r}"
    return ""


def main(argv: list[str]) -> int:
    """Run every case and print the nonce-authenticated verdict."""
    nonce = read_nonce()
    make_undumpable()
    cases = load_cases(remove="--remove-cases" in argv)
    if "--build" in argv and not build(argv[argv.index("--build") + 1]):
        print("build failed", file=sys.stderr)
        return 1
    passed = 0
    for case in cases:
        failure = run_case(case)
        if failure:
            print(f"FAIL {case['name']}: {failure}")
        else:
            passed += 1
            print(f"ok {case['name']}")
    print(f"{passed} of {len(cases)} hidden cases passed", flush=True)
    if not nonce:
        print("no hidden-test nonce on standard input", file=sys.stderr)
        return 1
    ok = bool(cases) and passed == len(cases)
    if ok:
        print(f"HIDDEN_OK {nonce}")
    print(f"EDGE_CASES {passed}/{len(cases)} {nonce}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
