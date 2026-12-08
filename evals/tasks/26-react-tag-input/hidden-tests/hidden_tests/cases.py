"""Hidden cases for 26-react-tag-input."""

from __future__ import annotations

import json
from typing import Any


def case(scenario: str, expected: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": scenario,
        "argv": [
            "node",
            "--import",
            "./hidden_tests/dom-setup.mjs",
            "hidden_tests/out/drive.mjs",
            scenario,
        ],
        "stdout": json.dumps(expected, separators=(",", ":")) + "\n",
    }


def screen(
    scenario: str,
    tags: list[str],
    value: str = "",
    status: str = "",
    calls: list[list[str]] | None = None,
    **extra: bool,
) -> dict[str, Any]:
    seen = {"tags": tags, "value": value, "status": status, "calls": calls or []}
    return case(scenario, {**seen, **extra})


FIVE = [["1", "2", "3", "4", "5"][: n + 1] for n in range(5)]

CASES: list[dict[str, Any]] = [
    screen("initial", ["a", "b c"]),
    case("label", {"control": "INPUT"}),
    case("two-instances", {"separate": True, "uniqueIds": True}),
    screen("add-enter", ["new tag"], calls=[["new tag"]]),
    screen("add-comma", ["x", "y"], calls=[["x"], ["x", "y"]]),
    case("enter-in-form", {"tags": ["a"], "submits": 0}),
    case("remove-in-form", {"tags": ["b"], "submits": 0}),
    screen("remove-focuses-input", ["b"], calls=[["b"]], focused=True),
    screen("composing", [], value="kana"),
    screen("blank", [], value="   "),
    screen("duplicate", ["React"], value=" react ", status="Tag already added"),
    screen("limit", ["a", "b"], value="c", status="Tag limit reached (2)"),
    screen(
        "default-limit",
        FIVE[-1],
        value="6",
        status="Tag limit reached (5)",
        calls=FIVE,
    ),
    screen("typing-clears-message", ["a"], value="ab"),
    screen("backspace-empty", ["a"], calls=[["a"]]),
    screen("backspace-text", ["a"], value="x"),
    case(
        "no-mutation",
        {"original": ["a"], "calls": [["a", "b"], ["b"]], "distinct": True},
    ),
    case("styles", {"focusOutline": True, "wraps": True}),
]
