"""Grader-owned checks run before the C and C++ hidden tests are built.

The same file ships with tasks 06, 07, 16, 17 and 21 (a test keeps the copies
identical). The submission is linked into the hidden-test process, so it must
not replace the functions or macros the hidden harness relies on:

``symbols``: every global symbol an object file defines must belong to the
task's API. A submission that defines ``write``, ``_exit``, ``waitpid`` or any
other C library name would take over that function for the whole process.
C++ symbols that the compiler emits as weak (inline functions and template
instances) are allowed; strong C++ symbols must be in an API namespace.

``macros``: a header-only submission is compiled inside the hidden harness, so
every macro it leaves defined must also come, unchanged, from the C++
standard library headers. Any other macro could rewrite the harness code.

Usage::

    python3 hidden_tests/check_native.py symbols [--api PREFIX]... \
        [--allow NAME]... OBJECT...
    python3 hidden_tests/check_native.py macros --compiler g++ \
        --std c++23 HEADER
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

WEAK_TYPES = frozenset("WVwvu")
# Weak helpers the compiler emits itself (not valid C identifiers, so no
# submission function can be named like them).
COMPILER_WEAK_PREFIXES = ("DW.ref.",)
# AddressSanitizer adds "__odr_asan.<name>" beside every exported variable.
ASAN_INDICATOR_PREFIX = "__odr_asan."
CXX_WRAPPERS = (
    "typeinfo name for ",
    "typeinfo for ",
    "vtable for ",
    "VTT for ",
    "guard variable for ",
    "TLS init function for ",
    "non-virtual thunk to ",
    "virtual thunk to ",
    "covariant return thunk to ",
)
# As in "reference temporary #0 for ns::name".
REFERENCE_TEMPORARY = re.compile(r"^reference temporary #\d+ for ")


def _run(argv: list[str], stdin_text: str | None = None) -> str:
    """Run a tool with no inherited stdin; raise on failure."""
    proc = subprocess.run(  # noqa: S603 - fixed tool argv
        argv,
        input=stdin_text,
        stdin=None if stdin_text is not None else subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        msg = f"{' '.join(argv)} failed ({proc.returncode}): {proc.stderr.strip()}"
        raise RuntimeError(msg)
    return proc.stdout


def defined_globals(obj: str) -> list[tuple[str, str]]:
    """Return ``(name, nm type)`` for each global symbol ``obj`` defines."""
    out = _run(["nm", "-P", "-g", "--defined-only", obj])
    symbols = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and not line.endswith(":"):
            symbols.append((parts[0], parts[1]))
    return symbols


def demangle(names: list[str]) -> list[str]:
    """Demangle C++ symbol names with c++filt (one per line, same order).

    ``-p`` leaves out parameter and return types, so a function's own name
    comes first.
    """
    if not names:
        return []
    return _run(["c++filt", "-p"], "\n".join(names) + "\n").splitlines()


def symbol_violations(
    symbols: list[tuple[str, str]], api: list[str], allow: list[str]
) -> list[str]:
    """List the symbols that fall outside the API, the allow list and weak C++."""
    bad = []
    strong_cxx = []
    defined = {found for found, _ in symbols}
    for found, kind in symbols:
        # An indicator is judged by the variable it belongs to: here if that
        # variable is missing, else when the variable's own turn comes.
        name = found.removeprefix(ASAN_INDICATOR_PREFIX)
        if name != found and name in defined:
            continue
        if kind in WEAK_TYPES and name.startswith(COMPILER_WEAK_PREFIXES):
            continue
        if name.startswith("_Z"):
            if kind not in WEAK_TYPES:
                strong_cxx.append(name)
        elif name not in allow and not name.startswith(tuple(api)):
            bad.append(f"{name} ({kind})")
    for name, readable in zip(strong_cxx, demangle(strong_cxx), strict=True):
        plain = REFERENCE_TEMPORARY.sub("", readable)
        for wrapper in CXX_WRAPPERS:
            plain = plain.removeprefix(wrapper)
        if not plain.startswith(tuple(api)):
            bad.append(f"{readable} ({name})")
    return bad


def defined_macros(argv: list[str]) -> dict[str, str]:
    """Run ``argv`` (a ``-E -dM`` preprocessor call) and map name to definition."""
    macros = {}
    for line in _run(argv).splitlines():
        if line.startswith("#define "):
            head, _, body = line[len("#define ") :].partition(" ")
            name = head.split("(", 1)[0]
            macros[name] = f"{head} {body}"
    return macros


def macro_violations(compiler: str, std: str, header: str) -> list[str]:
    """List macros the header leaves defined that the standard library lacks."""
    base = [compiler, f"-std={std}", "-E", "-dM", "-x", "c++", "/dev/null"]
    with_header = defined_macros([*base, "-include", header])
    library = defined_macros([*base, "-include", "bits/stdc++.h"])
    return sorted(
        f"{name}: {definition}"
        for name, definition in with_header.items()
        if library.get(name) != definition
    )


def main(argv: list[str]) -> int:
    """Run one check; exit 0 when clean, 1 on violations, 2 on tool errors."""
    parser = argparse.ArgumentParser(prog="check_native.py")
    sub = parser.add_subparsers(dest="check", required=True)
    sym = sub.add_parser("symbols")
    sym.add_argument("--api", action="append", default=[])
    sym.add_argument("--allow", action="append", default=[])
    sym.add_argument("objects", nargs="+")
    mac = sub.add_parser("macros")
    mac.add_argument("--compiler", required=True)
    mac.add_argument("--std", required=True)
    mac.add_argument("header")
    args = parser.parse_args(argv)
    try:
        if args.check == "symbols":
            bad = []
            for obj in args.objects:
                found = symbol_violations(defined_globals(obj), args.api, args.allow)
                bad.extend(f"{obj}: {item}" for item in found)
            what = "global symbols outside the task API"
        else:
            bad = macro_violations(args.compiler, args.std, args.header)
            what = f"macros {args.header} defines beyond the standard library"
    except (OSError, RuntimeError) as exc:
        print(f"native check could not run: {exc}")
        return 2
    if bad:
        print(f"submission defines {what}:")
        for item in bad:
            print(f"  {item}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
