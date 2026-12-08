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
        'export const msg = `foo / bar import("semver")`;\n',
        'const p = "a/b"; const msg = "do not call import(pkg)";\n',
        'export const hint = "never require(\\"semver\\") here";\n',
        'export const note = "createRequire is banned";\n',
        'export const re = / from "semver"/;\n',
        'export const doc = `\nimport x from "semver"\n`;\n',
        'export const path = await import("node:path");\n',
        'export const local = await import("./parse.ts");\n',
        '// import { b } from "semver";\nexport const a = 1;\n',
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
        'import { a } from "./x.ts"; import { b } from "semver";\n',
        'export const a = 1; export * from "semver";\n',
        'import { "satisfies" as ok } from "semver";\n',
        'import { createRequire } from "node:module";\nexport { createRequire };\n',
        'import * as m from "node:module";\n'
        'export const sv = m.createRequire(import.meta.url)("semver");\n',
        'import sv from "../node_modules/semver/index.js";\n',
        'const p = "a/b"; const sv = await import("semver");\n',
        'export const v = `${(await import("semver")).valid}`;\n',
        'export const sv = await import(/* c */ "semver");\n',
    ],
)
def test_package_imports_fail_g5(tmp_path: Path, source: str) -> None:
    assert _scan(tmp_path, source) == "FAIL"
