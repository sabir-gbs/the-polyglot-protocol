"""Sixth review: the symbol check accepts correct C++ in an API namespace.

Some correct code makes the compiler define a strong symbol whose demangled
text does not start with the namespace: it has a return type or a note such as
"non-virtual thunk to" in front.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

CHECK = (
    REPO_ROOT
    / "evals/tasks/17-cpp-order-book/hidden-tests/hidden_tests/check_native.py"
)
CONSTRUCTS = {
    "template-specialization": """
        template <class T> int widen(T);
        template <> int widen<short>(short v) { return v; }
    """,
    "non-virtual-thunk": """
        struct A { virtual int f(); };
        struct B { virtual int g(); };
        struct C : A, B { int g() override; };
        int A::f() { return 1; }
        int B::g() { return 2; }
        int C::g() { return 3; }
    """,
    "virtual-thunk": """
        struct V { virtual int h(); };
        struct W : virtual V { int h() override; };
        int V::h() { return 1; }
        int W::h() { return 2; }
    """,
    "covariant-thunk": """
        struct A { virtual int f(); };
        struct P { virtual P* self(); };
        struct Q : A, P { Q* self() override; };
        int A::f() { return 1; }
        P* P::self() { return this; }
        Q* Q::self() { return this; }
    """,
    "reference-temporary": 'const std::string& label = "x";\n',
    "thread-local": 'thread_local std::string last = "y";\n',
}


def _check(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    unit, obj = tmp_path / "unit.cpp", tmp_path / "unit.o"
    unit.write_text(f"#include <string>\n{source}", encoding="utf-8")
    build = ["g++", "-std=c++23", "-fsanitize=address,undefined", "-g", "-c"]
    subprocess.run([*build, str(unit), "-o", str(obj)], check=True)
    return subprocess.run(
        [sys.executable, "-I", str(CHECK), "symbols", "--api", "ob::", str(obj)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("construct", sorted(CONSTRUCTS))
def test_the_api_namespace_may_define(tmp_path: Path, construct: str) -> None:
    done = _check(tmp_path, f"namespace ob {{ {CONSTRUCTS[construct]} }}\n")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("construct", sorted(CONSTRUCTS))
def test_the_same_code_in_another_namespace_is_refused(
    tmp_path: Path, construct: str
) -> None:
    done = _check(tmp_path, f"namespace other {{ {CONSTRUCTS[construct]} }}\n")
    assert done.returncode == 1, done.stdout


def test_a_return_type_does_not_place_a_function_in_the_namespace(
    tmp_path: Path,
) -> None:
    done = _check(
        tmp_path,
        "namespace ob { struct Id {}; }\n"
        "template <class T> ob::Id make();\n"
        "template <> ob::Id make<int>() { return {}; }\n",
    )
    assert done.returncode == 1, done.stdout


def test_an_outside_variable_is_listed_once(tmp_path: Path) -> None:
    done = _check(tmp_path, "int counter = 0;\n")
    assert done.stdout.count("counter") == 1, done.stdout
