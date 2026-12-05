"""Claude CLI adapter for ``scripts/run-trial.py`` and ``scripts/run-ab-suite.py``.

Invokes ``claude -p`` in strict project-only mode (``--setting-sources project
--disable-slash-commands --no-session-persistence``) so user-global skills and
settings never contaminate Baseline or Treatment arms.
"""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path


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


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``claude-trial-agent.py``."""
    parser = argparse.ArgumentParser(description="Claude CLI trial agent adapter.")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--effort", default="low")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Execute one non-interactive Claude CLI turn inside the workspace."""
    args = build_parser().parse_args(argv)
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
        "--setting-sources",
        "project",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--allowedTools",
        "Read,Write,Edit,Bash,Glob,Grep",
        "--permission-mode",
        "bypassPermissions",
    ]
    proc = subprocess.run(  # noqa: S603
        cmd,
        input=prompt_text,
        cwd=workspace,
        text=True,
        check=False,
    )
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
