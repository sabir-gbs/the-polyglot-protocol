"""Tests for ``scripts/validate-workspace.py``."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

vw = load_script("validate-workspace.py")
install_skill = load_script("install-skill.py")


def _seed_minimal_workspace(base: Path) -> None:
    """Create minimal required workspace files and SKILL.md frontmatter."""
    for rel in vw.REQUIRED_WORKSPACE_FILES:
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel == Path("SKILL.md"):
            target.write_text(
                "---\nname: the-polyglot-protocol\ndescription: test\n---\n# Skill\n",
                encoding="utf-8",
            )
        else:
            target.write_text("# Heading\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("notes-2026-05-23", True),
        ("20260523-audit", True),
        ("release-2025-12", True),
        ("oauth2-guide", False),
        ("http3-notes", False),
        ("python", False),
    ],
)
def test_has_date_in_stem(stem: str, expected: bool) -> None:
    assert vw.has_date_in_stem(stem) is expected


@pytest.mark.parametrize(
    ("rel_path", "expected"),
    [
        (Path("tests/test_install_skill.py"), True),
        (Path("tests/conftest.py"), True),
        (Path("tests/__init__.py"), True),
        (Path("tests/helper_mod.py"), False),
        (Path("tests/TestBad.py"), False),
        (Path("scripts/my_script.py"), False),
    ],
)
def test_is_allowed_python_test_file(rel_path: Path, expected: bool) -> None:
    assert vw.is_allowed_python_test_file(rel_path) is expected


def test_repo_files_and_links_pass() -> None:
    assert vw.check_files(REPO_ROOT) == []
    assert vw.check_markdown_links(REPO_ROOT) == []
    assert vw.check_skill_package_sync(REPO_ROOT) == []


def test_check_files_ignores_git_directory(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    git_hook = tmp_path / ".git" / "hooks" / "pre_commit.sh"
    git_hook.parent.mkdir(parents=True, exist_ok=True)
    git_hook.write_text("#!/bin/sh\n", encoding="utf-8")
    assert vw.check_files(tmp_path) == []


def test_checkout_beneath_venv_ancestor_is_still_validated(tmp_path: Path) -> None:
    nested_root = tmp_path / ".venv" / "checkout"
    _seed_minimal_workspace(nested_root)
    (nested_root / "BadName.md").write_text("# Heading\n", encoding="utf-8")
    errors: list[str] = vw.check_files(nested_root)
    assert any("BadName.md" in err for err in errors)


def test_missing_skill_frontmatter_and_entrypoint_detected(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "SKILL.md").write_text("# No frontmatter\n", encoding="utf-8")
    (tmp_path / "adapters/codex/AGENTS.md").unlink()
    errors: list[str] = vw.check_files(tmp_path)
    assert any("frontmatter" in err for err in errors)
    assert any("adapters/codex/AGENTS.md" in err for err in errors)


def test_exact_frontmatter_rejects_fork_name_and_empty_description(
    tmp_path: Path,
) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "SKILL.md").write_text(
        "---\nname: the-polyglot-protocol-fork\ndescription:\n---\n# Skill\n",
        encoding="utf-8",
    )
    errors: list[str] = vw.check_skill_frontmatter(tmp_path)
    assert any("exact 'name: the-polyglot-protocol'" in err for err in errors)
    assert any("non-empty 'description'" in err for err in errors)


def test_check_files_flags_bad_names_and_missing_heading(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "BadName.md").write_text("# Heading\n", encoding="utf-8")
    (tmp_path / "notes-2026-05-23.md").write_text("# Heading\n", encoding="utf-8")
    (tmp_path / "no-heading.md").write_text("plain text only\n", encoding="utf-8")

    errors: list[str] = vw.check_files(tmp_path)
    assert any("uppercase filename" in err for err in errors)
    assert any("date-like filename" in err for err in errors)
    assert any("markdown file has no heading" in err for err in errors)


def test_check_markdown_links_and_backtick_paths(tmp_path: Path) -> None:
    (tmp_path / "existing.md").write_text("# Existing\n", encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(
        "# Doc\n\n"
        "[Good](existing.md)\n"
        "[External](https://example.com/path)\n"
        "[Anchor](#section)\n"
        "```md\n"
        "[IgnoredInFence](does-not-exist.md)\n"
        "```\n"
        "[Broken](missing-target.md)\n"
        "See `docs/nonexistent-guide.md`.\n",
        encoding="utf-8",
    )

    errors: list[str] = vw.check_markdown_links(tmp_path)
    assert any("missing-target.md" in err for err in errors)
    assert any("docs/nonexistent-guide.md" in err for err in errors)


def test_check_skill_package_sync_detects_missing_dir_missing_file_and_drift(
    tmp_path: Path,
) -> None:
    root_scripts = tmp_path / "scripts"
    root_scripts.mkdir(parents=True)
    (root_scripts / "validate-workspace.py").write_text("v1", encoding="utf-8")
    (root_scripts / "validate-language-guidance.py").write_text("v1", encoding="utf-8")

    # Vendored dir exists without scripts/
    (tmp_path / "the-polyglot-protocol").mkdir()
    missing_dir_errors: list[str] = vw.check_skill_package_sync(tmp_path)
    assert any("missing scripts/" in err for err in missing_dir_errors)

    pkg_scripts = tmp_path / "the-polyglot-protocol" / "scripts"
    pkg_scripts.mkdir(parents=True)
    (pkg_scripts / "validate-workspace.py").write_text("v2", encoding="utf-8")

    errors: list[str] = vw.check_skill_package_sync(tmp_path)
    assert any(
        "out of sync" in err and "validate-workspace.py" in err for err in errors
    )
    assert any(
        "missing" in err and "validate-language-guidance.py" in err for err in errors
    )


def test_agent_worktrees_under_dot_claude_are_ignored(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    nested = tmp_path / ".claude" / "worktrees" / "wt" / "docs"
    nested.mkdir(parents=True)
    (nested / "notes.md").write_text("# Notes\n\nSee `scripts/missing.py`.\n")
    assert not any(".claude" in err for err in vw.check_markdown_links(tmp_path))


def test_benchmark_run_artifacts_are_ignored(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    for sub in ("workspaces", "blind", "reviews"):
        bad = tmp_path / "evals" / "results" / "run-1" / sub / "x:seed-0"
        bad.mkdir(parents=True)
        (bad / "GATES.md").write_text("no heading\n")
    kept = tmp_path / "evals" / "results" / "run-1" / "Notes.md"
    kept.write_text("# Notes\n")
    files = [p.relative_to(tmp_path) for p in vw.iter_workspace_files(tmp_path)]
    assert not any(vw.is_run_artifact_parts(p.parts) for p in files)
    assert Path("evals/results/run-1/Notes.md") in files
    assert vw.is_ignored_rel_path(Path("evals/results/run-1/blind/A/x.py"))
    assert not vw.is_ignored_rel_path(Path("evals/tasks/workspaces/x.py"))


def _dockerignore_rules() -> list[tuple[bool, re.Pattern[str]]]:
    """Parse ``.dockerignore`` into ``(negated, regex)`` rules in file order.

    Follows Docker's matcher: a leading ``/`` is dropped, ``**`` spans any
    number of folders, ``*`` and ``?`` stay inside one path segment, and a
    rule excludes a path when it matches the path or any of its parents.
    """
    rules: list[tuple[bool, re.Pattern[str]]] = []
    text = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line.removeprefix("!").strip().lstrip("/").rstrip("/")
        regex, i = "", 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                regex, i = regex + "(?:.*/)?", i + 3
            elif pattern.startswith("**", i):
                regex, i = regex + ".*", i + 2
            elif pattern[i] == "*":
                regex, i = regex + "[^/]*", i + 1
            elif pattern[i] == "?":
                regex, i = regex + "[^/]", i + 1
            else:
                regex, i = regex + re.escape(pattern[i]), i + 1
        rules.append((negated, re.compile(regex)))
    return rules


def _docker_excludes(rules: list[tuple[bool, re.Pattern[str]]], rel: str) -> bool:
    parts = rel.split("/")
    candidates = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    excluded = False
    for negated, regex in rules:
        if any(regex.fullmatch(c) for c in candidates):
            excluded = not negated
    return excluded


def test_dockerignore_keeps_secrets_agent_state_and_results_out() -> None:
    rules = _dockerignore_rules()
    names = sorted(install_skill.ALWAYS_EXCLUDED_NAMES | {".superpowers"})
    must_exclude = [
        *names,
        *(f"evals/tasks/01-x/scaffold/{name}" for name in names),
        *(f"{p}" for p in install_skill.ALWAYS_EXCLUDED_PREFIXES),
        ".env",
        ".env.local",
        ".env.production",
        "scripts/.env",
        "evals/tasks/01-x/.env.local",
        ".envrc",
        ".env-local",
        ".env_production",
        "prod.env",
        "evals/tasks/01-x/prod.env",
        "scripts/server.pem",
        "id.key",
        ".netrc",
        ".npmrc",
        "evals/tasks/01-x/scaffold/.npmrc",
        ".aws/credentials",
        ".cursor/mcp.json",
        *(f"x{s}" for s in install_skill.ALWAYS_EXCLUDED_SUFFIXES),
        *(f"evals/tasks/01-x/x{s}" for s in install_skill.ALWAYS_EXCLUDED_SUFFIXES),
        "suite.out",
        "evals/results/uplift-pilot/suite.pid",
        "evals/results",
        "evals/results/uplift-pilot/report.md",
        ".claude/worktrees/wt/SKILL.md",
        ".superpowers/sdd/progress.md",
        "dist",
        "build",
        "coverage",
    ]
    leaked = [rel for rel in must_exclude if not _docker_excludes(rules, rel)]
    assert leaked == []
    assert not _docker_excludes(rules, ".env.example")


def test_dockerignore_keeps_every_tracked_file_the_image_needs() -> None:
    git = shutil.which("git")
    assert git is not None
    tracked = (
        subprocess.run(
            [git, "ls-files", "-z"],
            cwd=REPO_ROOT,
            capture_output=True,
            check=True,
        )
        .stdout.decode("utf-8")
        .split("\0")
    )
    rules = _dockerignore_rules()
    dropped = [
        rel
        for rel in tracked
        if rel and not rel.startswith("evals/results/") and _docker_excludes(rules, rel)
    ]
    assert dropped == []
    for needed in ("SKILL.md", "scripts/grade-eval.py", "evals/tasks"):
        assert not _docker_excludes(rules, needed)


def _flat(rel: str) -> str:
    """Return a repo file's text with runs of whitespace collapsed."""
    return " ".join((REPO_ROOT / rel).read_text(encoding="utf-8").split())


DEV_WORKFLOW = "docs/workflow/dev-workflow.md"
GROUP_AUDIT = "docs/workflow/artifact-group-audit-workflow.md"
CITED_AUDIT_RE = re.compile(
    r"(?:[A-Z][\w-]*,? (?:And )?)*[A-Z][\w-]* "
    r"(?:Audit Loop|Audit Criteria|Protocol Audit)\b"
)


def test_cited_dev_workflow_audit_sections_exist() -> None:
    headings = set(
        re.findall(
            r"^#{2,4} (.+)$",
            (REPO_ROOT / DEV_WORKFLOW).read_text(encoding="utf-8"),
            re.MULTILINE,
        )
    )
    cited = {
        name.removeprefix("the ").split(", ")[-1]
        for rel in (DEV_WORKFLOW, GROUP_AUDIT)
        for name in CITED_AUDIT_RE.findall(_flat(rel))
        if not name.startswith("Production")
    }

    assert cited
    assert cited - headings == set()


@pytest.mark.parametrize("rel", [DEV_WORKFLOW, GROUP_AUDIT])
def test_workflow_docs_keep_the_rubric_for_guidance_files(rel: str) -> None:
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    # A table row or a paragraph is one statement.
    statements = [
        " ".join(part.split())
        for block in text.split("\n\n")
        for part in (block.splitlines() if block.startswith("|") else [block])
        if "scoring-rubric.md" in part
    ]

    assert statements
    for statement in statements:
        assert "guidance" in statement.lower(), statement
        assert "generated code and" not in statement.lower(), statement


def test_python_deep_guide_says_the_fast_path_overrides_its_audit() -> None:
    text = (REPO_ROOT / "docs/languages/python/python.md").read_text(encoding="utf-8")
    section = text.split("## Production Audit Workflow", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(section.replace(">", " ").split())

    assert "small-model-execution-loop.md` overrides this section" in flat


def test_validator_exclusion_lists_match_the_installer() -> None:
    assert {
        f"scripts/{name}" for name in install_skill.DEV_ONLY_SCRIPTS
    } == vw.LEAN_EXCLUDED_SCRIPTS
    assert vw.is_eval_fixture_file(Path("evals/tasks/14-x/bench/Bad_Name.py"))


@pytest.mark.parametrize("doc", sorted(install_skill.KEEP_WORKFLOW_FILES))
def test_backtick_paths_are_checked_in_every_installed_workflow_doc(
    tmp_path: Path, doc: str
) -> None:
    target = tmp_path / "docs" / "workflow" / doc
    target.parent.mkdir(parents=True)
    target.write_text("# Doc\n\nRun `scripts/no-such-tool.py`.\n", encoding="utf-8")

    assert vw.check_markdown_links(tmp_path) == [
        f"broken backtick repo path: docs/workflow/{doc}:3 -> scripts/no-such-tool.py"
    ]


def test_model_neutral_check_covers_workflow_docs_and_every_family(
    tmp_path: Path,
) -> None:
    names = [
        "Fable",
        "Inkling",
        "MiniMax",
        "Claude",
        "Llama",
        "Mistral",
        "GPT-6",
        "claude-sonnet-5-5",
    ]
    for name in names:
        assert vw.find_model_names(f"use {name} here"), name
    harness_only = "Claude Code, `adapters/claude-code/CLAUDE.md`, `claude -p`"
    assert vw.find_model_names(harness_only) == []

    for doc in ("small-model-execution-loop.md", "edge-case-protocol.md"):
        target = tmp_path / "docs" / "workflow" / doc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# Doc\n\nRun it on Mistral.\n", encoding="utf-8")
    errors = vw.check_core_docs_model_neutral(tmp_path)
    assert [error.split()[0] for error in errors] == [
        "docs/workflow/small-model-execution-loop.md",
        "docs/workflow/edge-case-protocol.md",
    ]
    assert vw.check_core_docs_model_neutral(REPO_ROOT) == []


CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
DOCKERFILE = REPO_ROOT / "evals" / "environment" / "Dockerfile"
GIT = shutil.which("git") or "git"
BASH = shutil.which("bash") or "bash"


def test_ci_has_read_only_token_concurrency_and_bench_smoke() -> None:
    ci = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "\npermissions:\n  contents: read\n" in ci
    assert "\nconcurrency:\n  group: ${{ github.workflow }}-${{ github.ref }}\n" in ci
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in ci
    assert "(02, 03, 04,\n      # 13, 18)" in ci
    assert "python scripts/grade-eval.py --verify-bench\n" in ci
    assert "grade-eval.py --verify-bench --strict" in ci
    assert "needs: changes\n    if: needs.changes.outputs.docker == 'true'\n" in ci


def test_ci_keeps_no_git_token_and_installs_only_hashed_tools() -> None:
    ci = CI_WORKFLOW.read_text(encoding="utf-8")
    checkouts = [s for s in ci.split("\n      - ") if "actions/checkout@" in s]
    assert checkouts
    assert all("persist-credentials: false" in step for step in checkouts)

    lock = (REPO_ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    entries = [e for e in re.split(r"\n(?=\S)", lock.strip()) if e[0] != "#"]
    assert entries
    assert all("--hash=sha256:" in entry for entry in entries)
    docker = DOCKERFILE.read_text(encoding="utf-8")
    assert "pip install --require-hashes -r requirements-dev.txt\n" in ci
    assert "--require-hashes -r /tmp/requirements-dev.txt" in docker


def _docker_scope_script() -> str:
    ci = CI_WORKFLOW.read_text(encoding="utf-8")
    block = re.search(r"id: scope\n.*?run: \|\n((?: {10}[^\n]*\n)+)", ci, re.DOTALL)
    assert block is not None, "ci.yml has no 'scope' step"
    return textwrap.dedent(block.group(1))


@pytest.mark.parametrize(
    ("event", "changed", "expected"),
    [
        ("pull_request", "evals/tasks/x/task.json", "true"),
        ("pull_request", "scripts/grade-eval.py", "true"),
        ("pull_request", "requirements-dev.txt", "true"),
        ("pull_request", ".dockerignore", "true"),
        ("pull_request", ".github/workflows/ci.yml", "true"),
        ("pull_request", "docs/languages/go.md", "false"),
        ("push", "readme.md", "true"),
        ("workflow_dispatch", "readme.md", "true"),
    ],
)
def test_docker_matrix_runs_for_changes_that_can_break_it(
    tmp_path: Path, event: str, changed: str, expected: str
) -> None:
    def git(*args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.org"]
        subprocess.run([GIT, *identity, *args], cwd=tmp_path, check=True)

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    target = tmp_path / changed
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "change")
    output = tmp_path / ".github-output"
    env = {**os.environ, "EVENT_NAME": event, "GITHUB_OUTPUT": str(output)}
    script = _docker_scope_script()
    subprocess.run([BASH, "-e", "-c", script], cwd=tmp_path, env=env, check=True)
    assert output.read_text(encoding="utf-8") == f"docker={expected}\n"


def test_dockerfile_verifies_every_download() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    runs = [line for line in text.splitlines() if line.startswith("RUN ")]
    downloads = [run for run in runs if "https://" in run]
    assert len(downloads) == 5  # uv, Node.js, rustup, Go, .NET
    for run in downloads:
        assert re.search(r"sha(256|512)sum -c", run), run[:80]
        assert not re.search(r"curl[^&;]*\|", run), run[:80]
    assert not re.search(r"^ADD +https?:", text, re.MULTILINE)


def test_container_toolchains_match_the_documented_baselines() -> None:
    table = (REPO_ROOT / "docs" / "language-guidelines.md").read_text(encoding="utf-8")
    docker = DOCKERFILE.read_text(encoding="utf-8")
    versions = {}
    for row, arg in (
        ("Node.js", "NODE_VERSION"),
        ("Go", "GO_VERSION"),
        ("Rust", "RUST_VERSION"),
    ):
        found = re.search(rf"^\| {re.escape(row)} \|[^|]*?`([0-9.]+)`", table, re.M)
        assert found is not None, row
        versions[row] = found.group(1)
        assert f"ARG {arg}={versions[row]}\n" in docker
    major = versions["Node.js"].split(".")[0]
    assert f'node-version: "{major}"' in CI_WORKFLOW.read_text(encoding="utf-8")


AGENT_ADAPTERS = (
    "adapters/gemini-cli/GEMINI.md",
    "adapters/gemini-cli/readme.md",
    "adapters/cursor/AGENTS.md",
    "adapters/cursor/readme.md",
    "adapters/copilot/copilot-instructions.md",
    "adapters/copilot/readme.md",
)


def test_every_adapter_file_is_required(tmp_path: Path) -> None:
    errors = vw.check_files(tmp_path)
    for rel in AGENT_ADAPTERS:
        assert f"missing required workspace file: {rel}" in errors


def test_adapters_scope_the_validator_to_the_skill_itself() -> None:
    adapters = sorted((REPO_ROOT / "adapters").rglob("*.md"))
    assert len(adapters) == 12
    for path in adapters:
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "`python3 scripts/validate-workspace.py`" in text, path
        assert "only when you edit this protocol skill" in text, path


def test_only_active_workflow_docs_stay_at_the_top_level() -> None:
    workflow = REPO_ROOT / "docs" / "workflow"
    names = {p.name for p in workflow.glob("*.md")}
    assert names >= {*vw.INSTALLED_WORKFLOW_DOCS, "readme.md"}
    assert len(names) <= 10, sorted(names)


def test_archive_references_are_checked_only_where_the_archive_exists(
    tmp_path: Path,
) -> None:
    doc = tmp_path / "notes.md"
    doc.write_text(
        "# Notes\n\n`docs/workflow/archive/gone.md` and "
        "[plan](docs/workflow/archive/gone.md)\n",
        encoding="utf-8",
    )
    assert vw.check_markdown_links(tmp_path) == []

    (tmp_path / "docs" / "workflow" / "archive").mkdir(parents=True)
    errors = vw.check_markdown_links(tmp_path)
    assert [e.split(":")[0] for e in errors] == [
        "broken markdown link",
        "broken backtick repo path",
    ]


def test_the_gemini_harness_name_is_not_a_model_name() -> None:
    text = "Gemini CLI reads `GEMINI.md` in `adapters/gemini-cli/`."
    assert vw.find_model_names(text) == []
    assert vw.find_model_names("Gemini 3 Pro and Gemini-CLI") == ["Gemini"]


def test_skill_version_matches_the_newest_changelog_release() -> None:
    skill = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = skill.split("---\n")[1]
    # The Agent Skills spec allows a version only under ``metadata``.
    declared = re.search(
        r'^metadata:\n(?:  .*\n)*?  version: "([^"]+)"$', frontmatter, re.MULTILINE
    )
    assert declared, frontmatter
    changelog = (REPO_ROOT / "changelog.md").read_text(encoding="utf-8")
    newest = re.search(r"^## (\S+)", changelog, re.MULTILINE)
    assert newest
    assert newest.group(1) == declared.group(1)
    readme = (REPO_ROOT / "readme.md").read_text(encoding="utf-8")
    assert f"Version `{declared.group(1)}`" in readme
