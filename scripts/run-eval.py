"""Provision isolated, tamper-safe A/B eval workspaces and public gate contracts.

Ensures:
- Both Baseline and Treatment workspaces receive the exact same frozen
  ``scaffold/``, ``PROMPT.md``, and public ``GATES.md`` (never leaking hidden
  tests).
- Baseline receives ZERO protocol files or arm labels inside the workspace
  (metadata is written to an external context file).
- Treatment receives the exact pinned `.polyglot-context/` bundle plus a
  workspace ``AGENTS.md`` routing to it; Baseline receives a matched neutral
  ``AGENTS.md``.
- ``--force`` refuses to delete ancestors, symlinks, or unrelated non-empty
  directories lacking ``.polyglot-eval-workspace``, and swaps atomically.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKER_FILE = ".polyglot-eval-workspace"
TASK_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
VALID_ARMS: frozenset[str] = frozenset({"baseline", "baseline-retry", "treatment"})
BASE_TREATMENT_FILES: tuple[str, ...] = (
    "SKILL.md",
    "docs/workflow/small-model-execution-loop.md",
    "docs/workflow/edge-case-protocol.md",
    "docs/languages/pre-codegen-checklist.md",
    "docs/languages/do-not-generate-policy.md",
)
MD_LINK_RE = re.compile(r"(!?)\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
EXTERNAL_PREFIXES: tuple[str, ...] = ("http://", "https://", "mailto:", "tel:", "#")


def _validate_workspace_target(root: Path, workspace: Path) -> Path:
    """Reject overlapping source/parent paths and symlink destinations."""
    if workspace.is_symlink():
        msg = f"error: eval workspace cannot be a symlink: {workspace}"
        raise SystemExit(msg)
    resolved_root = root.resolve()
    resolved_ws = workspace.expanduser().resolve()
    if resolved_ws == resolved_root:
        msg = f"error: eval workspace cannot be the repo root: {resolved_ws}"
        raise SystemExit(msg)
    if resolved_root in resolved_ws.parents:
        msg = f"error: eval workspace cannot be inside repo root: {resolved_ws}"
        raise SystemExit(msg)
    if resolved_ws in resolved_root.parents:
        msg = f"error: eval workspace cannot be a parent of repo root: {resolved_ws}"
        raise SystemExit(msg)
    return resolved_ws


def _is_safe_existing_workspace(workspace: Path) -> bool:
    """Return True only if ``workspace`` is empty or carries our eval marker."""
    if not workspace.is_dir():
        return False
    if not any(workspace.iterdir()):
        return True
    return (workspace / MARKER_FILE).is_file()


def _entrypoints(manifest: dict[str, object]) -> list[str]:
    """Return the build command and the command that runs the builder's tests."""
    public = manifest.get("public_commands", [])
    commands = [str(c) for c in public] if isinstance(public, list) else []
    gates = manifest.get("gates", {})
    tests = gates.get("G4_tests", {}) if isinstance(gates, dict) else {}
    own = tests.get("builder_command") if isinstance(tests, dict) else None
    test_command = str(own) if own else (commands[-1] if commands else "")
    return list(dict.fromkeys([*commands[:1], test_command]))


def _render_public_gates_md(
    manifest: dict[str, object], *, minimal: bool = False
) -> str:
    """Generate ``GATES.md`` exposing public contract, gates, and safety rules.

    ``minimal`` keeps only the files and the build and test commands.
    """
    lines = [
        f"# Public Verification Gates — {manifest.get('id', '')}",
        "",
        *(
            []
            if minimal
            else ["These public rules govern both Baseline and Treatment arms.", ""]
        ),
        "## Required Files",
        "",
    ]
    raw_req = manifest.get("required_files", [])
    if isinstance(raw_req, list):
        lines.extend(f"- `{item}`" for item in raw_req)

    raw_locked = manifest.get("locked_files", [])
    if isinstance(raw_locked, list) and raw_locked:
        lines.extend(["", "## Locked Files (Do Not Modify)", ""])
        lines.extend(f"- `{item}`" for item in raw_locked)

    if minimal:
        lines.extend(["", "## Build and Test Commands", "", "```sh"])
        lines.extend([*_entrypoints(manifest), "```"])
        return "\n".join(lines) + "\n"

    lines.extend(["", "## Public Commands (Run Before Finishing)", ""])
    raw_public = manifest.get("public_commands", [])
    if isinstance(raw_public, list) and raw_public:
        lines.append("```sh")
        lines.extend(str(cmd) for cmd in raw_public)
        lines.append("```")

    raw_banned = manifest.get("banned_patterns", [])
    if isinstance(raw_banned, list) and raw_banned:
        lines.extend(["", "## Banned Unsafe Patterns (G5)", ""])
        for rule in raw_banned:
            if isinstance(rule, dict):
                lines.append(
                    f"- `{rule.get('pattern', '')}` — {rule.get('reason', '')}"
                )

    return "\n".join(lines) + "\n"


def _resolve_safe_rel_path(root: Path, rel: str) -> Path:
    """Resolve ``rel`` inside ``root`` while rejecting path traversal."""
    resolved_root = root.resolve()
    candidate = (resolved_root / rel).resolve()
    if resolved_root not in candidate.parents:
        msg = f"error: path escapes repository root: {rel}"
        raise SystemExit(msg)
    if not candidate.is_file():
        msg = f"missing required protocol file: {rel}"
        raise FileNotFoundError(msg)
    return candidate


def _sanitize_bundle_markdown(
    text: str, *, rel_path: Path, bundled_paths: frozenset[Path]
) -> str:
    """Replace relative Markdown links pointing outside ``.polyglot-context/``."""
    out_lines: list[str] = []
    in_fence = False

    def _rewrite(match: re.Match[str]) -> str:
        bang, label, raw_target = match.group(1), match.group(2), match.group(3)
        if bang or raw_target.startswith(EXTERNAL_PREFIXES):
            return match.group(0)
        target_part = raw_target.split("#", 1)[0].split("?", 1)[0]
        if not target_part:
            return match.group(0)
        # Resolve the link as text: the host's own files must not matter.
        joined = posixpath.join("/", rel_path.parent.as_posix(), target_part)
        resolved = Path(posixpath.normpath(joined).lstrip("/"))
        if resolved in bundled_paths:
            return match.group(0)
        return f"`{label}`"

    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            out_lines.append(line)
        elif in_fence:
            out_lines.append(line)
        else:
            out_lines.append(MD_LINK_RE.sub(_rewrite, line))
    return "".join(out_lines)


def _render_agents_md(arm: str) -> str:
    """Render workspace ``AGENTS.md`` for the selected evaluation arm."""
    if arm == "treatment":
        return (
            "# Workspace Instructions\n\n"
            "Follow `.polyglot-context/SKILL.md`, "
            "`.polyglot-context/docs/workflow/small-model-execution-loop.md`, "
            "`.polyglot-context/docs/workflow/edge-case-protocol.md`, "
            "`.polyglot-context/docs/languages/pre-codegen-checklist.md`, "
            "`.polyglot-context/docs/languages/do-not-generate-policy.md`, "
            "and the language cards under `.polyglot-context/docs/languages/`.\n"
            "Implement the exact contract in `PROMPT.md` and satisfy `GATES.md`.\n"
        )
    if arm == "baseline-retry":
        return (
            "# Workspace Instructions\n\n"
            "Implement the exact contract in `PROMPT.md`. Before finishing, run every "
            "public command in `GATES.md`; if any command fails, diagnose the root "
            "cause and repair it (up to 3 targeted repair iterations) until all "
            "public commands exit 0.\n"
        )
    return (
        "# Workspace Instructions\n\n"
        "Implement the exact contract in `PROMPT.md` and satisfy every "
        "public command and rule listed in `GATES.md`.\n"
    )


def _populate_staged_workspace(
    staged: Path,
    *,
    task_id: str,
    arm: str,
    scaffold_dir: Path,
    prompt_file: Path,
    manifest: dict[str, object],
    treatment_sources: list[tuple[str, Path]],
    minimal_gates: bool,
) -> str:
    """Populate ``staged`` workspace and return SHA-256 hex of delivered guidance."""
    hasher = hashlib.sha256()
    shutil.copytree(
        scaffold_dir, staged, ignore=shutil.ignore_patterns("node_modules", "target")
    )
    shutil.copy2(prompt_file, staged / "PROMPT.md")
    (staged / "GATES.md").write_text(
        _render_public_gates_md(manifest, minimal=minimal_gates), encoding="utf-8"
    )
    (staged / MARKER_FILE).write_text(f"{task_id}\n", encoding="utf-8")

    if arm == "treatment":
        bundle = staged / ".polyglot-context"
        bundled_paths = frozenset(Path(rel) for rel, _ in treatment_sources)
        for rel, src in treatment_sources:
            dst = bundle / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            content = src.read_text(encoding="utf-8")
            if src.suffix == ".md":
                content = _sanitize_bundle_markdown(
                    content, rel_path=Path(rel), bundled_paths=bundled_paths
                )
            dst.write_text(content, encoding="utf-8")
            hasher.update(rel.encode("utf-8") + b"\x00" + content.encode("utf-8"))

    agents_text = _render_agents_md(arm)
    (staged / "AGENTS.md").write_text(agents_text, encoding="utf-8")
    hasher.update(agents_text.encode("utf-8"))

    target_nm = staged / "node_modules"
    local_nm = scaffold_dir / "node_modules"
    container_nm = Path("/opt/eval-deps") / task_id / "node_modules"
    if local_nm.is_dir() and not target_nm.exists():
        target_nm.symlink_to(local_nm.resolve())
    elif container_nm.is_dir() and not target_nm.exists():
        target_nm.symlink_to(container_nm)
    return hasher.hexdigest()


def _swap_staged_workspace(
    resolved_ws: Path,
    *,
    task_id: str,
    arm: str,
    scaffold_dir: Path,
    prompt_file: Path,
    manifest: dict[str, object],
    treatment_sources: list[tuple[str, Path]],
    minimal_gates: bool,
) -> str:
    """Build staged workspace in a sibling temp dir and atomically swap into place."""
    resolved_ws.parent.mkdir(parents=True, exist_ok=True)
    staging_parent = Path(
        tempfile.mkdtemp(prefix=".eval-stage-", dir=resolved_ws.parent)
    )
    staged = staging_parent / "ws"
    backup = staging_parent / "backup"
    moved_existing = False
    try:
        instructions_sha256 = _populate_staged_workspace(
            staged,
            task_id=task_id,
            arm=arm,
            scaffold_dir=scaffold_dir,
            prompt_file=prompt_file,
            manifest=manifest,
            treatment_sources=treatment_sources,
            minimal_gates=minimal_gates,
        )
        if resolved_ws.exists():
            resolved_ws.rename(backup)
            moved_existing = True
        staged.rename(resolved_ws)
    except BaseException:
        if moved_existing and backup.exists() and not resolved_ws.exists():
            backup.rename(resolved_ws)
        raise
    finally:
        if staging_parent.exists():
            shutil.rmtree(staging_parent, ignore_errors=True)
    return instructions_sha256


def _ensure_replaceable_workspace(resolved_ws: Path, *, force: bool) -> None:
    """Verify ``resolved_ws`` does not exist or is safe to replace under ``--force``."""
    if not resolved_ws.exists():
        return
    if not force:
        msg = f"workspace already exists: {resolved_ws} (pass --force to replace)"
        raise SystemExit(msg)
    if not _is_safe_existing_workspace(resolved_ws):
        msg = f"error: refusing to delete unrelated non-empty directory: {resolved_ws}"
        raise SystemExit(msg)


def provision_workspace(
    task_id: str,
    arm: str,
    workspace: Path,
    *,
    force: bool = False,
    context_out: Path | None = None,
    baseline_gates_mode: str = "full",
    root: Path = ROOT,
) -> dict[str, object]:
    """Create an isolated benchmark workspace for ``task_id`` and ``arm``.

    Args:
        task_id: Task directory name under ``evals/tasks/``.
        arm: Either ``baseline`` or ``treatment``.
        workspace: Destination directory for the provisioned workspace.
        force: Replace an existing empty or marker-owned eval workspace.
        context_out: External JSON path for run context metadata (defaults to
            ``<workspace>.context.json`` outside the workspace).
        baseline_gates_mode: ``full``, or ``minimal`` to leave lint, type and
            banned-pattern rules out of the baseline arms' ``GATES.md``.
        root: Repository root directory.

    Returns:
        Context manifest dictionary written to ``context_out``.

    Raises:
        FileNotFoundError: If the task manifest, scaffold, or cards are missing.
        SystemExit: On invalid ``task_id``/``arm``/``baseline_gates_mode``,
            unsafe path, or unowned non-empty destination.

    Time complexity:
        O(F + B), where F is copied file count and B is byte size.

    Space complexity:
        O(B) in a sibling staging directory during swap.
    """
    if not TASK_ID_PATTERN.match(task_id):
        msg = f"error: invalid task_id: {task_id!r}"
        raise SystemExit(msg)
    if arm not in VALID_ARMS:
        msg = f"error: invalid arm {arm!r}; expected one of {sorted(VALID_ARMS)}"
        raise SystemExit(msg)

    if baseline_gates_mode not in {"full", "minimal"}:
        msg = f"error: invalid baseline_gates_mode {baseline_gates_mode!r}"
        raise SystemExit(msg)

    resolved_ws = _validate_workspace_target(root, workspace)
    task_dir = root / "evals" / "tasks" / task_id
    task_json = task_dir / "task.json"
    scaffold_dir = task_dir / "scaffold"
    prompt_file = task_dir / "prompt.md"

    if not (task_json.is_file() and scaffold_dir.is_dir() and prompt_file.is_file()):
        msg = f"incomplete eval task package: {task_dir}"
        raise FileNotFoundError(msg)

    manifest: dict[str, object] = json.loads(task_json.read_text(encoding="utf-8"))
    raw_cards = manifest.get("cards", [])
    cards = [str(c) for c in raw_cards] if isinstance(raw_cards, list) else []

    loaded_files: list[str] = []
    treatment_sources: list[tuple[str, Path]] = []
    if arm == "treatment":
        loaded_files = [*BASE_TREATMENT_FILES, *cards]
        treatment_sources = [
            (rel, _resolve_safe_rel_path(root, rel)) for rel in loaded_files
        ]

    _ensure_replaceable_workspace(resolved_ws, force=force)
    instructions_sha256 = _swap_staged_workspace(
        resolved_ws,
        task_id=task_id,
        arm=arm,
        scaffold_dir=scaffold_dir,
        prompt_file=prompt_file,
        manifest=manifest,
        treatment_sources=treatment_sources,
        minimal_gates=baseline_gates_mode == "minimal" and arm != "treatment",
    )

    ctx_path = (
        context_out
        if context_out is not None
        else resolved_ws.parent / f"{resolved_ws.name}.context.json"
    )
    context: dict[str, object] = {
        "task_id": task_id,
        "arm": arm,
        "workspace": str(resolved_ws),
        "non_interactive": True,
        "max_repair_iterations": 3,
        "loaded_files": loaded_files,
        "instructions_sha256": instructions_sha256,
        "prompt_file": "PROMPT.md",
        "gates_file": "GATES.md",
    }
    ctx_path.parent.mkdir(parents=True, exist_ok=True)
    ctx_path.write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
    return context


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``run-eval.py``."""
    parser = argparse.ArgumentParser(
        description="Provision isolated A/B eval workspaces for The Polyglot Protocol."
    )
    parser.add_argument("--task", required=True, help="task ID under evals/tasks/")
    parser.add_argument(
        "--arm",
        choices=("baseline", "baseline-retry", "treatment"),
        required=True,
        help="experiment arm (baseline, baseline-retry control, or treatment)",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        required=True,
        help="output directory for the clean provisioned workspace",
    )
    parser.add_argument(
        "--context-out",
        type=Path,
        help="external JSON path for run context metadata",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing empty or marker-owned eval workspace",
    )
    parser.add_argument(
        "--baseline-gates-mode",
        choices=("full", "minimal"),
        default="full",
        help="minimal gives the baseline arms only the files, locked files and "
        "build and test commands",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for provisioning an isolated A/B eval workspace."""
    parser = build_parser()
    args = parser.parse_args(argv)
    context = provision_workspace(
        args.task,
        args.arm,
        args.workspace,
        force=args.force,
        context_out=args.context_out,
        baseline_gates_mode=args.baseline_gates_mode,
        root=ROOT,
    )
    print(json.dumps(context, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
