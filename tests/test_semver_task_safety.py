"""G5 import-ban rules of ``18-ts-semver-resolver`` match statements only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")

TASK_DIR = REPO_ROOT / "evals" / "tasks" / "18-ts-semver-resolver"


def _banned_patterns() -> list[dict[str, str]]:
    """Load the task's G5 banned-pattern rules."""
    manifest = json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))
    rules: list[dict[str, str]] = manifest["banned_patterns"]
    return rules


def _scan(tmp_path: Path, source: str) -> str:
    """Write ``source`` as ``src/semver.ts`` and return the G5 status."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "semver.ts").write_text(source, encoding="utf-8")
    result = grader.evaluate_safety_gate(tmp_path, ["src/**/*.ts"], _banned_patterns())
    status: str = result["status"]
    return status


@pytest.mark.parametrize(
    "source",
    [
        'export const HINT = "copy the range from \\"semver\\" docs";\n',
        "export const MSG = `expected a version from 'npm' output`;\n",
        "const msg = 'value from \"lodash\" is not allowed';\nexport { msg };\n",
        'import { readFileSync } from "node:fs";\nexport const r = readFileSync;\n',
        'import { parse } from "./parse.ts";\nexport { parse };\n',
        'import type { SemVer } from "./types.ts";\nexport type { SemVer };\n',
        'export * from "./types.ts";\n',
        "export const parts = Array.from('1.2.3');\n",
    ],
)
def test_string_literals_and_local_imports_pass_g5(tmp_path: Path, source: str) -> None:
    assert _scan(tmp_path, source) == "PASS"


@pytest.mark.parametrize(
    "source",
    [
        'import semver from "semver";\n',
        "import { satisfies } from 'semver';\n",
        'import {\n  satisfies,\n  parse,\n} from "semver";\n',
        'import * as sv from "semver"\nexport const s = sv;\n',
        'export { satisfies } from "semver";\n',
        'export * from "lodash";\n',
        'import "reflect-metadata";\n',
        'export async function load() {\n  return await import("semver");\n}\n',
        'const sv = require("semver");\n',
    ],
)
def test_package_imports_fail_g5(tmp_path: Path, source: str) -> None:
    assert _scan(tmp_path, source) == "FAIL"
