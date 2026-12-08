"""Claude CLI adapter for ``scripts/run-trial.py`` and ``scripts/run-ab-suite.py``.

Invokes ``claude -p`` in strict project-only mode (``--setting-sources project
--strict-mcp-config --disable-slash-commands --no-session-persistence``) so
user-global skills, settings, and MCP servers never contaminate Baseline or
Treatment arms. The builder process gets none of the harness's own variables
(``POLYGLOT_USAGE_FILE`` and ``EVAL_*``), and on Linux it cannot read them
from this adapter through ``/proc`` either.

The CLI runs with ``--output-format json``. The adapter prints the model's
final ``result`` text and, when ``POLYGLOT_USAGE_FILE`` is set, appends one
JSON usage line per call (``cost_usd``, ``input_tokens``,
``cached_input_tokens``, ``output_tokens``, ``duration_ms``) so the trial
driver can sum builder spend. ``input_tokens`` is the CLI's uncached input;
``cached_input_tokens`` adds its cache reads and cache writes.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

USAGE_FILE_ENV = "POLYGLOT_USAGE_FILE"
EFFORT_ENV = "EVAL_EFFORT"
DEFAULT_EFFORT = "medium"
HARNESS_ENV_PREFIX = "EVAL_"
PR_SET_DUMPABLE = 4  # Linux prctl option
BUILDER_TOOLS = ("Read", "Write", "Edit", "Bash", "Glob", "Grep")


def hide_from_builder() -> None:
    """Stop the builder from reading this process through ``/proc``.

    Clearing the dumpable flag blocks ``/proc/<pid>/environ``, ``/proc/<pid>/fd``
    and ``ptrace``. Linux only; elsewhere it does nothing. This is a copy of
    ``jail.hide_this_process``: the sandbox shows this file but not its
    siblings.
    """
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


def builder_env(environ: dict[str, str]) -> dict[str, str]:
    """Return ``environ`` without the variables meant only for this adapter.

    Args:
        environ: The adapter's environment.

    Returns:
        A copy without ``POLYGLOT_USAGE_FILE`` and every ``EVAL_*`` name.

    Raises:
        None.

    Time complexity:
        O(V), where V is the number of variables.

    Space complexity:
        O(V).
    """
    return {
        name: value
        for name, value in environ.items()
        if name != USAGE_FILE_ENV and not name.startswith(HARNESS_ENV_PREFIX)
    }


def build_prompt_text(workspace: Path, feedback_file: Path | None, attempt: int) -> str:
    """Assemble the deterministic non-interactive task prompt for one attempt."""
    agents_md = (workspace / "AGENTS.md").read_text(encoding="utf-8")
    prompt_md = (workspace / "PROMPT.md").read_text(encoding="utf-8")
    gates_md = (workspace / "GATES.md").read_text(encoding="utf-8")
    parts = [
        "Operate strictly inside the current working directory. "
        "Do NOT inspect parent directories or paths outside the workspace.",
        f"## AGENTS.md\n\n{agents_md}",
        f"## PROMPT.md\n\n{prompt_md}",
        f"## GATES.md\n\n{gates_md}",
    ]
    if attempt > 0 and feedback_file is not None and feedback_file.is_file():
        fb = feedback_file.read_text(encoding="utf-8").strip()
        if fb:
            parts.append(
                f"## Previous Grader Feedback (Repair Attempt {attempt})\n\n{fb}"
            )
    parts.append(
        "Complete all required edits now without asking questions. "
        "Do not modify any locked file listed in GATES.md."
    )
    return "\n\n---\n\n".join(parts)


def _count(value: object) -> int | None:
    """Return ``value`` when it is a non-negative int (not a bool), else None."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _result_payload(stdout: str) -> dict[str, object] | None:
    """Return the CLI's final result object from its JSON stdout, or None."""
    try:
        parsed: object = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(parsed, dict):
        return parsed
    # Some CLI modes print a list of events; the final result is the last one.
    if isinstance(parsed, list):
        for item in reversed(parsed):
            # An error result (max turns, say) has a cost but no text.
            if isinstance(item, dict) and (
                item.get("type") == "result"
                or "total_cost_usd" in item
                or "result" in item
            ):
                return item
    return None


def parse_cli_output(stdout: str, elapsed_ms: int) -> tuple[str, dict[str, object]]:
    """Split ``claude --output-format json`` stdout into result text and usage.

    Missing or unparsable JSON never raises: the raw stdout is returned as the
    text and the usage line has ``cost_usd`` null and zero tokens.

    Args:
        stdout: Everything the CLI printed to stdout.
        elapsed_ms: Wall-clock time the adapter measured for the call, used
            when the CLI does not report ``duration_ms``.

    Returns:
        ``(text, usage)``, where ``usage`` has the keys ``cost_usd``,
        ``input_tokens``, ``cached_input_tokens``, ``output_tokens``, and
        ``duration_ms``.

    Raises:
        None.

    Time complexity:
        O(N), where N is the stdout length.

    Space complexity:
        O(N) for the parsed JSON.
    """
    payload = _result_payload(stdout)
    if payload is None:
        return stdout, {
            "cost_usd": None,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "duration_ms": elapsed_ms,
        }
    raw_cost = payload.get("total_cost_usd")
    cost = (
        float(raw_cost)
        if isinstance(raw_cost, (int, float))
        and not isinstance(raw_cost, bool)
        and math.isfinite(raw_cost)
        and raw_cost >= 0
        else None
    )
    raw_usage = payload.get("usage")
    tokens = raw_usage if isinstance(raw_usage, dict) else {}
    duration = _count(payload.get("duration_ms"))
    result = payload.get("result")
    return (result if isinstance(result, str) else stdout), {
        "cost_usd": cost,
        "input_tokens": _count(tokens.get("input_tokens")) or 0,
        "cached_input_tokens": (_count(tokens.get("cache_read_input_tokens")) or 0)
        + (_count(tokens.get("cache_creation_input_tokens")) or 0),
        "output_tokens": _count(tokens.get("output_tokens")) or 0,
        "duration_ms": duration if duration is not None else elapsed_ms,
    }


def append_usage_line(usage: dict[str, object], usage_file: Path) -> None:
    """Append one JSON usage line to ``usage_file``, creating parents.

    Args:
        usage: Usage mapping from ``parse_cli_output``.
        usage_file: JSONL file the trial driver reads after the trial.

    Returns:
        None.

    Raises:
        OSError: If the file cannot be written.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    usage_file.parent.mkdir(parents=True, exist_ok=True)
    with usage_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(usage) + "\n")


def _positive_int(text: str) -> int:
    """Parse ``--max-turns``."""
    if not text.isdecimal() or int(text) < 1:
        msg = f"must be a positive integer: {text!r}"
        raise argparse.ArgumentTypeError(msg)
    return int(text)


def _tool_list(text: str) -> str:
    """Parse ``--allowed-tools``: some of the builder's own tools, comma-separated."""
    names = [name.strip() for name in text.split(",") if name.strip()]
    if not names or set(names) - set(BUILDER_TOOLS):
        msg = f"must be a non-empty list of {','.join(BUILDER_TOOLS)}: {text!r}"
        raise argparse.ArgumentTypeError(msg)
    return ",".join(names)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``claude-trial-agent.py``."""
    parser = argparse.ArgumentParser(description="Claude CLI trial agent adapter.")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument(
        "--effort",
        default=os.environ.get(EFFORT_ENV) or DEFAULT_EFFORT,
        help=f"reasoning effort (default: ${EFFORT_ENV}, else {DEFAULT_EFFORT})",
    )
    parser.add_argument(
        "--max-turns",
        type=_positive_int,
        help="cap the agentic turns of each attempt (default: no cap)",
    )
    parser.add_argument(
        "--allowed-tools",
        type=_tool_list,
        help="the only tools the builder has, for example Read,Write,Edit,Glob,Grep "
        f"(default: {','.join(BUILDER_TOOLS)} pre-approved, none removed)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Execute one non-interactive Claude CLI turn inside the workspace."""
    args = build_parser().parse_args(argv)
    hide_from_builder()
    workspace = Path.cwd()
    attempt = int(os.environ.get("EVAL_ATTEMPT", "0"))
    fb_env = os.environ.get("EVAL_FEEDBACK_FILE")
    fb_path = Path(fb_env) if fb_env else None
    prompt_text = build_prompt_text(workspace, fb_path, attempt)

    cmd = [
        "claude",
        "-p",
        "--model",
        args.model,
        "--effort",
        args.effort,
        "--output-format",
        "json",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--allowedTools",
        args.allowed_tools or ",".join(BUILDER_TOOLS),
        # The builder may act freely, but only inside its own trial workspace.
        "--permission-mode",
        "bypassPermissions",
    ]
    caps: dict[str, object] = {}
    if args.max_turns:
        cmd += ["--max-turns", str(args.max_turns)]
        caps["max_turns"] = args.max_turns
    if args.allowed_tools:
        # Under bypassPermissions only --tools removes a tool.
        cmd += ["--tools", args.allowed_tools]
        caps["allowed_tools"] = args.allowed_tools
    usage_env = os.environ.get(USAGE_FILE_ENV)
    if usage_env and caps:
        # Written first, so a call that times out is still labelled.
        append_usage_line({"caps": caps}, Path(usage_env))
    started = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            input=prompt_text,
            cwd=workspace,
            env=builder_env(dict(os.environ)),
            text=True,
            stdout=subprocess.PIPE,
            check=False,
        )
    except FileNotFoundError:
        print("error: claude CLI not found on PATH", file=sys.stderr)
        return 127
    elapsed_ms = int((time.monotonic() - started) * 1000)
    text, usage = parse_cli_output(proc.stdout, elapsed_ms)
    print(text)
    if usage_env:
        append_usage_line(usage, Path(usage_env))
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
