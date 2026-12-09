"""End-to-end A/B trial driver enforcing isolated HOME and 1+3 repair loop.

Provisions a clean workspace via ``scripts/run-eval.py``, isolates the agent
process with a fresh temporary ``HOME`` / ``XDG_CONFIG_HOME`` / ``CODEX_HOME``
so globally installed skills never contaminate Baseline runs, executes up to
1 initial attempt + 3 feedback-driven repair iterations delivering identical
gate output to both arms, and writes schema-valid JSONL via
``scripts/grade-eval.py``.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
MAX_REPAIRS = 3
DEFAULT_AGENT_TIMEOUT_S = 300
DEFAULT_EFFORT = "medium"
# The agent appends one JSON usage line per model call to this file.
USAGE_FILE_ENV = "POLYGLOT_USAGE_FILE"
DOCKER_USAGE_PATH = "/tmp/usage.jsonl"  # noqa: S108
USAGE_COUNT_KEYS: tuple[str, ...] = ("input_tokens", "output_tokens", "duration_ms")
# Matches DEFAULT_UNKNOWN_TRIAL_USD in uplift-spend.py.
DEFAULT_REPAIR_RESERVE_USD = 1.00
# Optional per-call count (cache reads + writes); older agents leave it out.
CACHED_INPUT_KEY = "cached_input_tokens"
# Build output and tool caches left out of kept workspaces (not the submission).
KEEP_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "target",
    }
)
DOCKER_MEMORY = "4g"
DOCKER_PIDS_LIMIT = 512
DOCKER_CPUS = "2"
DOCKER_KILL_TIMEOUT_S = 30
# Agent credentials and endpoints forwarded into the sandbox by name only
# (``-e NAME``), so values never appear in the docker command line.
# The credential variables each provider's builder gets. A builder never gets
# another provider's key, and an unknown provider gets none.
PROVIDER_ENV: dict[str, tuple[str, ...]] = {
    "anthropic": (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_OAUTH_TOKEN",
    ),
    "openai": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}
# Other host variables a sandboxed builder keeps (plus ``LC_*``). Everything
# else, such as other tokens or ``DOCKER_HOST``, stays outside.
SANDBOX_ENV_NAMES: frozenset[str] = frozenset(
    {
        "PATH", "LANG", "LANGUAGE", "TERM", "COLORTERM", "NO_COLOR", "TZ",
        "USER", "LOGNAME", "SHELL",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
        "http_proxy", "https_proxy", "no_proxy",
    }
)  # fmt: skip
DOCKER_EVAL_ENV: tuple[str, ...] = (
    "EVAL_MODEL_ID",
    "EVAL_PROVIDER",
    "EVAL_TEMPERATURE",
    "EVAL_MAX_OUTPUT_TOKENS",
    "EVAL_SEED",
    "EVAL_EFFORT",
)


def _load_sibling(script_name: str, root: Path = ROOT) -> ModuleType:
    """Import a sibling kebab-case script module from ``scripts/``."""
    path = root / "scripts" / script_name
    spec = importlib.util.spec_from_file_location(
        script_name.removesuffix(".py").replace("-", "_"), path
    )
    if spec is None or spec.loader is None:
        msg = f"unable to load sibling script: {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


INTEGRITY_SKIP_DIRS: frozenset[str] = frozenset({"__pycache__"})


def compute_integrity_digest(paths: list[Path]) -> str:
    """Hash grader-owned files, including ``node_modules`` and symlink targets.

    Unlike ``compute_tree_sha256`` in the grader, nothing under the given paths
    is skipped except bytecode caches, so an agent editing shared dependencies,
    hidden tests, references, manifests, or the harness scripts changes the
    digest.

    Args:
        paths: Files or directories to fingerprint (missing paths are recorded).

    Returns:
        Lowercase 64-character hexadecimal SHA-256 digest.

    Raises:
        None.

    Time complexity:
        O(B), where B is the total byte size of hashed files.

    Space complexity:
        O(F) for the sorted directory listings.
    """
    hasher = hashlib.sha256()
    for top in paths:
        hasher.update(str(top).encode("utf-8") + b"\x00")
        if top.is_file() and not top.is_symlink():
            hasher.update(top.read_bytes())
            continue
        if not top.is_dir():
            hasher.update(b"<missing>")
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = sorted(d for d in dirnames if d not in INTEGRITY_SKIP_DIRS)
            base = Path(dirpath)
            for name in sorted(
                [*filenames, *(d for d in dirnames if (base / d).is_symlink())]
            ):
                item = base / name
                rel = item.relative_to(top).as_posix().encode("utf-8")
                if item.is_symlink():
                    target = os.readlink(item).encode("utf-8")
                    hasher.update(b"L" + rel + b"\x00" + target + b"\x00")
                elif item.is_file():
                    hasher.update(b"F" + rel + b"\x00" + item.read_bytes() + b"\x00")
    return hasher.hexdigest()


def _grader_owned_paths(root: Path, task_dir: Path) -> list[Path]:
    """Return the paths an agent must never modify during a trial."""
    return [task_dir, root / "scripts", root / "evals" / "task-inventory.json"]


def _assert_grader_files_unchanged(
    paths: list[Path], expected_digest: str, *, attempt: int, task_id: str
) -> None:
    """Raise when an agent attempt modified grader-owned files.

    Args:
        paths: Grader-owned paths fingerprinted before the first attempt.
        expected_digest: Digest recorded before the first attempt.
        attempt: Zero-based attempt index, for the error message.
        task_id: Task identifier, for the error message.

    Raises:
        RuntimeError: If the current digest differs from ``expected_digest``.
    """
    if compute_integrity_digest(paths) != expected_digest:
        msg = (
            f"error: grader-owned files changed during agent attempt {attempt} "
            f"({task_id}); trial is invalid and was not graded. Restore evals/ "
            "and scripts/ from git before rerunning."
        )
        raise RuntimeError(msg)


HIDDEN_REDACTION_NOTE = (
    "[redacted: diagnostic located in a grader-owned hidden test; make the public "
    "API and behavior match PROMPT.md]"
)
_CONTINUATION_PREFIXES: tuple[str, ...] = (" ", "\t", "|", "-->", "=", "...")
_GUTTER_RE = re.compile(r"^\s*\d+\s*[|:]")


def hidden_test_tokens(task_dir: Path) -> list[str]:
    """Return path tokens that identify a task's grader-owned hidden tests.

    Tokens are each hidden file's path relative to the ``hidden-tests/``
    overlay (as compilers print it), its basename, and its stem when the stem
    names it as hidden (for example the cargo test-target name).

    Args:
        task_dir: Task directory containing ``hidden-tests/``.

    Returns:
        Unique tokens, longest first.

    Raises:
        None.

    Time complexity:
        O(F), where F is the hidden-test file count.

    Space complexity:
        O(F).
    """
    hidden_dir = task_dir / "hidden-tests"
    tokens: set[str] = set()
    if hidden_dir.is_dir():
        for path in hidden_dir.rglob("*"):
            if not path.is_file():
                continue
            tokens.add(path.relative_to(hidden_dir).as_posix())
            tokens.add(path.name)
            if "hidden" in path.stem.lower():
                tokens.add(path.stem)
    return sorted(tokens, key=lambda tok: (-len(tok), tok))


def redact_hidden_diagnostics(text: str, tokens: list[str]) -> str:
    """Drop compiler/linter diagnostics that point into hidden-test files.

    Output is split into diagnostics: a line that starts at column 0 opens one,
    and indented lines, numbered source-snippet gutters (``12 |``), ``-->``
    locations, ``=`` notes, and ``...`` elisions continue it. Any diagnostic
    that mentions a hidden-test token is replaced by one redaction note, so
    quoted hidden-test source, assertion text, and identifiers never reach the
    agent as repair feedback.

    Args:
        text: Gate evidence text.
        tokens: Hidden-test path tokens from ``hidden_test_tokens``.

    Returns:
        ``text`` with hidden-test diagnostics replaced.

    Raises:
        None.

    Time complexity:
        O(L * T), where L is line count and T is token count.

    Space complexity:
        O(L).
    """
    if not tokens or not text:
        return text
    pattern = re.compile(
        r"(?<![\w.-])(?:" + "|".join(re.escape(tok) for tok in tokens) + r")(?!\w)"
    )
    groups: list[list[str]] = []
    for line in text.splitlines():
        continues = bool(line.strip()) and (
            line.startswith(_CONTINUATION_PREFIXES) or bool(_GUTTER_RE.match(line))
        )
        if continues and groups and groups[-1] and groups[-1][0].strip():
            groups[-1].append(line)
        else:
            groups.append([line])
    out: list[str] = []
    for group in groups:
        if any(pattern.search(line) for line in group):
            if not out or out[-1] != HIDDEN_REDACTION_NOTE:
                out.append(HIDDEN_REDACTION_NOTE)
        else:
            out.extend(group)
    return "\n".join(out)


def _format_gate_feedback(
    record: dict[str, object], hidden_tokens: list[str] | None = None
) -> str:
    """Render deterministic repair feedback without leaking hidden-test internals.

    ``G4_tests`` evidence is never forwarded. Other gates forward their evidence
    with diagnostics that point into hidden-test files removed, because a gate
    with ``needs_hidden_tests`` compiles or runs them and can quote their source
    in errors.
    """
    tokens = hidden_tokens or []
    gates = record.get("gates", {})
    if not isinstance(gates, dict):
        return ""
    lines = [
        f"Overall status: {record.get('overall_status')} "
        f"({record.get('passed_gates')}/{record.get('applicable_gates')})"
    ]
    for name, raw in gates.items():
        if not isinstance(raw, dict) or raw.get("status") in {"PASS", "N/A"}:
            continue
        if name == "G4_tests":
            lines.append(
                "[G4_tests] status=FAIL\n"
                "evidence: hidden acceptance tests failed; re-check edge cases in "
                "PROMPT.md and verify with public commands in GATES.md\n"
            )
        else:
            lines.append(
                f"[{name}] status={raw.get('status')} exit={raw.get('exit_code')}\n"
                f"command: {raw.get('command')}\n"
                "evidence:\n"
                f"{redact_hidden_diagnostics(str(raw.get('evidence')), tokens)}\n"
            )
    return "\n".join(lines)


def _format_agent_command(
    template: str,
    *,
    workspace: Path,
    prompt: Path,
    feedback: Path,
    attempt: int,
    model: str,
    effort: str = DEFAULT_EFFORT,
    repo_root: Path = ROOT,
) -> list[str]:
    """Expand the agent command template's placeholders safely.

    Placeholders: ``{workspace}``, ``{prompt}``, ``{feedback}``, ``{attempt}``,
    ``{model}``, ``{effort}``, and ``{repo_root}``. The agent runs with the
    workspace as its working directory, so a profile command names a repo
    script as ``{repo_root}/scripts/<name>.py``, never by a relative path.
    """
    rendered = template.format(
        workspace=shlex.quote(str(workspace)),
        prompt=shlex.quote(str(prompt)),
        feedback=shlex.quote(str(feedback)),
        attempt=attempt,
        model=shlex.quote(model),
        effort=shlex.quote(effort),
        repo_root=shlex.quote(str(repo_root)),
    )
    return shlex.split(rendered)


def _kill_container(name: str) -> None:
    """Stop and remove a sandbox container; killing the client alone leaves it."""
    for args in (["docker", "kill", name], ["docker", "rm", "-f", name]):
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(  # noqa: S603
                args,
                capture_output=True,
                check=False,
                timeout=DOCKER_KILL_TIMEOUT_S,
            )


def _invoke_agent(
    cmd: list[str],
    *,
    workspace: Path,
    env: dict[str, str],
    timeout_seconds: int,
    container_name: str | None = None,
) -> tuple[int | None, bool]:
    """Run one agent turn in a process group; return ``(exit_code, timed_out)``.

    On timeout the whole process group is killed. When the turn runs in a
    Docker sandbox, ``container_name`` is also killed and removed, because the
    container keeps running after its ``docker run`` client dies.

    Raises:
        AgentLaunchError: If the agent program cannot be started at all.
    """
    try:
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            cwd=workspace,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        msg = f"cannot start the agent command {cmd[0]!r}: {exc}"
        raise AgentLaunchError(msg) from exc
    try:
        proc.wait(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        if container_name is not None:
            _kill_container(container_name)
        return None, True
    except BaseException:
        # Interrupted: the agent runs in its own session, so it would keep
        # spending unless its whole process group is killed.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        if container_name is not None:
            _kill_container(container_name)
        raise
    return proc.returncode, False


def external_symlink_targets(workspace: Path) -> list[Path]:
    """Return resolved targets of workspace symlinks that point outside it.

    Provisioned TypeScript/JavaScript workspaces link ``node_modules`` to a
    shared host directory; the sandbox mounts each such target read-only at
    the same absolute path so the link resolves inside the container while the
    shared dependencies stay immutable.

    Args:
        workspace: Provisioned trial workspace.

    Returns:
        Sorted unique external targets that exist.

    Raises:
        None.

    Time complexity:
        O(N), where N is the workspace entry count (symlinks are not followed).

    Space complexity:
        O(N).
    """
    root = workspace.resolve()
    targets: set[Path] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        base = Path(dirpath)
        for name in [*dirnames, *filenames]:
            item = base / name
            if not item.is_symlink():
                continue
            resolved = item.resolve()
            if resolved.exists() and not resolved.is_relative_to(root):
                targets.add(resolved)
    return sorted(targets)


def _host_user() -> str | None:
    """Return ``uid:gid`` of the invoking user, or None where unsupported."""
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    if getuid is None or getgid is None:
        return None
    return f"{getuid()}:{getgid()}"


def _bind(source: Path, target: str, *, read_only: bool) -> list[str]:
    """Render a ``-v`` bind mount, rejecting paths docker would mis-split."""
    if ":" in str(source) or ":" in target:
        msg = f"error: cannot bind-mount a path containing ':': {source}"
        raise ValueError(msg)
    return ["-v", f"{source}:{target}{':ro' if read_only else ''}"]


def build_docker_sandbox_cmd(
    docker_image: str,
    inner_cmd: list[str],
    *,
    workspace: Path,
    feedback_file: Path,
    attempt: int,
    network: str = "none",
    container_name: str | None = None,
    user: str | None = None,
    read_only_mounts: list[Path] | None = None,
    forward_env: list[str] | None = None,
    usage_file: Path | None = None,
    memory: str = DOCKER_MEMORY,
    pids_limit: int = DOCKER_PIDS_LIMIT,
    cpus: str = DOCKER_CPUS,
) -> list[str]:
    """Wrap ``inner_cmd`` in a disposable, resource-limited container.

    Only ``workspace`` is writable. The feedback file and any
    ``read_only_mounts`` (shared dependencies) are mounted read-only. The
    container runs as ``user`` (the host user by default, so files it writes
    stay removable), drops all capabilities, and has memory, CPU, and process
    limits. ``forward_env`` names are passed with ``-e NAME`` so docker copies
    their values from the client environment without putting them in argv.

    Args:
        docker_image: Sandbox image.
        inner_cmd: Agent command to run inside the container.
        workspace: Host workspace mounted at ``/workspace``.
        feedback_file: Host feedback file mounted at ``/tmp/feedback.txt``.
        attempt: Zero-based attempt index.
        network: Docker network mode.
        container_name: Name used to kill the container on timeout.
        user: ``uid:gid`` to run as; defaults to the invoking host user.
        read_only_mounts: Host paths mounted read-only at the same path.
        forward_env: Environment variable names to forward by name.
        usage_file: Existing host usage JSONL file, mounted writable at
            ``/tmp/usage.jsonl`` and named in ``POLYGLOT_USAGE_FILE``.
        memory: Memory and memory+swap limit.
        pids_limit: Maximum process count.
        cpus: CPU quota.

    Returns:
        The full ``docker run`` argument list.

    Raises:
        ValueError: If a mounted path contains ``:``.
    """
    run_user = user if user is not None else _host_user()
    cmd = ["docker", "run", "--rm", f"--network={network}"]
    if container_name is not None:
        cmd += ["--name", container_name]
    if run_user is not None:
        cmd += ["--user", run_user]
    cmd += [
        f"--memory={memory}",
        f"--memory-swap={memory}",
        f"--pids-limit={pids_limit}",
        f"--cpus={cpus}",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
    ]
    cmd += _bind(workspace.resolve(), "/workspace", read_only=False)
    cmd += _bind(feedback_file.resolve(), "/tmp/feedback.txt", read_only=True)  # noqa: S108
    for mount in read_only_mounts or []:
        cmd += _bind(mount, str(mount), read_only=True)
    if usage_file is not None:
        cmd += _bind(usage_file.resolve(), DOCKER_USAGE_PATH, read_only=False)
        cmd += ["-e", f"{USAGE_FILE_ENV}={DOCKER_USAGE_PATH}"]
    for name in forward_env or []:
        cmd += ["-e", name]
    return [
        *cmd,
        "-w",
        "/workspace",
        "-e",
        "HOME=/tmp",
        "-e",
        "EVAL_PROMPT_FILE=/workspace/PROMPT.md",
        "-e",
        "EVAL_GATES_FILE=/workspace/GATES.md",
        "-e",
        "EVAL_FEEDBACK_FILE=/tmp/feedback.txt",
        "-e",
        f"EVAL_ATTEMPT={attempt}",
        docker_image,
        *inner_cmd,
    ]


SANDBOX_ISOLATION = "sandbox"
# Modes that leave the repository, and so every task's ``reference/`` and
# ``hidden-tests/``, readable by the builder.
UNCONTAINED_ISOLATION: frozenset[str] = frozenset({"home", "cli-native"})
ISOLATION_CHOICES: tuple[str, ...] = ("sandbox", "home", "cli-native")
SANDBOX_PROBE_TIMEOUT_S = 30
# Agent login files copied into the sandbox home:
# (provider, config-dir environment variable, default dir under HOME, file name).
AGENT_CREDENTIAL_FILES: tuple[tuple[str, str, str, str], ...] = (
    ("anthropic", "CLAUDE_CONFIG_DIR", ".claude", ".credentials.json"),
    ("openai", "CODEX_HOME", ".codex", "auth.json"),
)
MAX_CREDENTIAL_BYTES = 1 << 20
# Login fields that say whose account it is. A token refresh never changes them.
IDENTITY_FIELDS: frozenset[str] = frozenset(
    {
        "account_id", "accountUuid", "organizationUuid", "auth_mode",
        "OPENAI_API_KEY", "email",
    }
)  # fmt: skip


class SandboxUnavailableError(ValueError):
    """The ``sandbox`` isolation mode cannot run on this host."""


def require_sandbox() -> str:
    """Return the ``bwrap`` path after proving it can build a sandbox here.

    Returns:
        Absolute path of the bubblewrap executable.

    Raises:
        SandboxUnavailableError: If ``bwrap`` is not on ``PATH`` or cannot
            create a user namespace on this host.
    """
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        msg = (
            "error: --isolation sandbox needs bubblewrap (bwrap) on PATH to hide "
            "the repository from the builder; install it (for example "
            "`apt-get install bubblewrap`)"
        )
        raise SandboxUnavailableError(msg)
    jail = _load_sibling("jail.py")
    probe_cmd = jail.sandbox_command(
        bwrap,
        [
            "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
            "--unshare-pid", "--die-with-parent", "true",
        ],
    )  # fmt: skip
    try:
        # S603: fixed argv; ``bwrap`` comes from ``shutil.which``.
        probe = subprocess.run(  # noqa: S603
            probe_cmd,
            capture_output=True,
            text=True,
            timeout=SANDBOX_PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"error: bwrap could not start a sandbox: {exc}"
        raise SandboxUnavailableError(msg) from exc
    if probe.returncode != 0:
        msg = (
            f"error: bwrap cannot create a sandbox on this host (exit "
            f"{probe.returncode}): {probe.stderr.strip()}; unprivileged user "
            "namespaces may be turned off"
        )
        raise SandboxUnavailableError(msg)
    if jail.landlock_abi() < 6:
        print(
            "warning: this kernel cannot keep builders off the host's abstract "
            "sockets (X server, D-Bus); that needs Linux 6.12 with Landlock",
            file=sys.stderr,
        )
    return bwrap


def build_bwrap_sandbox_cmd(
    bwrap: str,
    inner_cmd: list[str],
    *,
    root: Path,
    workspace: Path,
    sandbox_home: Path,
    writable_files: list[Path],
    read_only_files: list[Path],
    read_only_mounts: list[Path],
) -> list[str]:
    """Wrap ``inner_cmd`` so the builder cannot see the repository.

    The kernel keyring calls are refused (see ``jail.syscall_filter``) and the
    key listings in ``/proc`` are blank, so a builder cannot read the caller's
    keys.

    The host root is mounted read-only, then the paths from
    ``jail.masked_paths`` are replaced by empty tmpfs mounts, so
    ``evals/tasks/*/reference`` and ``hidden-tests`` do not exist inside.
    Only these come back: the repo ``.venv`` and ``read_only_mounts`` (shared
    dependencies) read-only, ``read_only_files`` and files named on the agent
    command line read-only (never anything under ``evals/``), and the
    workspace, ``sandbox_home``, and ``writable_files`` writable. The network
    is shared so API-backed agents still work.

    Args:
        bwrap: Path of the ``bwrap`` executable.
        inner_cmd: Agent command to run inside the sandbox.
        root: Repository root (hidden).
        workspace: Trial workspace, writable and the working directory.
        sandbox_home: Fresh ``HOME`` for the agent, writable.
        writable_files: Extra files the agent may write (the usage log).
        read_only_files: Extra files the agent may read (the feedback file).
        read_only_mounts: Directories the agent may read, such as
            ``node_modules`` targets of workspace symlinks.

    Returns:
        The full ``bwrap`` argument list.
    """
    jail = _load_sibling("jail.py")
    masked = jail.masked_paths(root)
    evals_dir = (root / "evals").resolve()

    def hidden(path: Path) -> bool:
        return any(path.is_relative_to(m) for m in masked)

    cmd = [
        "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
        "--unshare-pid", "--unshare-ipc", "--die-with-parent", "--new-session",
    ]  # fmt: skip
    cmd += jail.blank_key_listings()
    for path in masked:
        cmd += ["--tmpfs", str(path)]
    ro_dirs = [d.resolve() for d in [root / ".venv", *read_only_mounts] if d.is_dir()]
    ro_dirs = [d for d in ro_dirs if hidden(d)]
    for directory in sorted(set(ro_dirs)):
        cmd += ["--ro-bind", str(directory), str(directory)]
    named = [Path(t) for t in inner_cmd if Path(t).is_absolute() and Path(t).is_file()]
    ro_files: set[Path] = set()
    # DNS: /etc/resolv.conf often links into /run, which is hidden.
    for item in [Path("/etc/resolv.conf").resolve(), *read_only_files, *named]:
        path = Path(os.path.abspath(item))
        if (
            path.is_file()
            and hidden(path)
            and not path.resolve().is_relative_to(evals_dir)
            and not any(path.is_relative_to(d) for d in ro_dirs)
        ):
            ro_files.add(path)
    for path in sorted(ro_files):
        cmd += ["--ro-bind", str(path), str(path)]
    for path in [workspace, sandbox_home, *writable_files]:
        resolved = str(path.resolve())
        cmd += ["--bind", resolved, resolved]
    cmd += ["--chdir", str(workspace.resolve()), "--"]
    cmd += [*jail.limit_command(), *inner_cmd]
    command: list[str] = jail.sandbox_command(bwrap, cmd)
    return command


class StagedCredential:
    """An agent login file copied into the sandbox home."""

    def __init__(self, host: Path, sandbox: Path, original: bytes) -> None:
        """Remember where the file came from and the bytes copied in."""
        self.host = host
        self.sandbox = sandbox
        self.original = original


def stage_agent_credentials(
    sandbox_home: Path, host_env: dict[str, str], provider: str
) -> list[StagedCredential]:
    """Copy the host's login file for ``provider`` into ``sandbox_home``.

    The sandbox hides the real home, so the builder gets a copy of only its own
    provider's login file (never transcripts, skills, or settings).

    Args:
        sandbox_home: Fresh ``HOME`` given to the agent.
        host_env: Host environment (reads ``HOME`` and config-dir variables).
        provider: Model provider of the builder.

    Returns:
        One entry per login file copied.
    """
    home = Path(host_env.get("HOME") or Path.home())
    staged: list[StagedCredential] = []
    for owner, env_name, default_dir, file_name in AGENT_CREDENTIAL_FILES:
        if owner != provider.lower():
            continue
        configured = host_env.get(env_name)
        host = (Path(configured) if configured else home / default_dir) / file_name
        if not host.is_file():
            continue
        data = host.read_bytes()
        target = sandbox_home.resolve() / default_dir / file_name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.parent.chmod(0o700)
        target.write_bytes(data)
        target.chmod(0o600)
        staged.append(StagedCredential(host, target, data))
    return staged


def _read_plain_file(path: Path) -> bytes | None:
    """Read ``path`` only if the builder left a small plain file there.

    ``path`` holds no links when it is staged, so any link now in it changes
    what it resolves to. The builder's processes are gone by this point, so
    the check cannot be raced.
    """
    try:
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > MAX_CREDENTIAL_BYTES
            or path.resolve() != path
        ):
            return None
        return path.read_bytes()
    except OSError:
        return None


def _keeps_shape(original: object, new: object) -> bool:
    """Whether ``new`` keeps every key of ``original`` with the same JSON type."""
    if isinstance(original, dict):
        return isinstance(new, dict) and all(
            key in new and _keeps_shape(value, new[key])
            for key, value in original.items()
        )
    return type(original) is type(new)


def _identity(login: object, at: tuple[str, ...] = ()) -> dict[tuple[str, ...], object]:
    """Return every account-naming field of ``login``, keyed by where it sits."""
    found: dict[tuple[str, ...], object] = {}
    if isinstance(login, dict):
        for key, value in login.items():
            if key in IDENTITY_FIELDS:
                found[(*at, key)] = value
            else:
                found |= _identity(value, (*at, key))
    return found


def _is_refreshed_login(original: bytes, data: bytes) -> bool:
    """Whether ``data`` is the copied-in login with only its tokens renewed.

    It must be JSON laid out like the original, with the same account fields:
    none changed, added or removed.
    """
    try:
        before = json.loads(original.decode("utf-8"))
        after = json.loads(data.decode("utf-8"))
        return (
            isinstance(before, dict)
            and bool(before)
            and _keeps_shape(before, after)
            and _identity(before) == _identity(after)
        )
    except UnicodeDecodeError, ValueError, RecursionError:
        return False


def return_refreshed_credentials(staged: list[StagedCredential]) -> None:
    """Copy login files the agent refreshed back to the host.

    A refresh rotates the token, so the host copy goes stale unless the new
    file comes back. The builder controls the sandbox copy, so it comes back
    only when it is still a plain file (no link or pipe), changed, is laid out
    like the login copied in and names the same account, and the host file
    still holds the bytes copied in (so a refresh on the host during the trial
    is never overwritten). The
    host file is replaced atomically with mode ``0600``.

    Args:
        staged: Files from ``stage_agent_credentials``; their ``original``
            is updated after a copy back.
    """
    for item in staged:
        data = _read_plain_file(item.sandbox)
        if data == item.original:
            continue
        if data is None or not _is_refreshed_login(item.original, data):
            print(
                f"warning: the agent's {item.sandbox.name} is not a refreshed "
                "login; the host copy is unchanged",
                file=sys.stderr,
            )
            continue
        try:
            current: bytes | None = item.host.read_bytes()
        except OSError:
            current = None
        if current != item.original:
            print(
                f"warning: {item.host} changed on the host during the trial; "
                "keeping the host copy",
                file=sys.stderr,
            )
            continue
        fd, tmp_name = tempfile.mkstemp(dir=item.host.parent, prefix=".refresh-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            Path(tmp_name).chmod(0o600)
            Path(tmp_name).replace(item.host)
        except OSError:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        item.original = data


def _build_agent_env(
    *,
    root: Path,
    workspace: Path,
    feedback_file: Path,
    isolated_home: Path | None,
    eval_values: dict[str, str],
    docker_network: str | None,
    provider: str,
    sandboxed: bool = False,
) -> tuple[dict[str, str], list[str]]:
    """Build the agent environment and the names to forward into a sandbox.

    Args:
        root: Repository root (its ``.venv/bin`` is prepended to ``PATH``).
        workspace: Trial workspace.
        feedback_file: Repair feedback file.
        isolated_home: Temporary ``HOME`` for ``home`` isolation, else None.
        eval_values: ``EVAL_*`` provenance values for the agent.
        docker_network: Container network mode, or None without Docker.
        provider: Model provider; only its credential variables are passed on.
        sandboxed: True for bubblewrap, which gets a short list of host
            variables instead of the whole environment.

    Returns:
        ``(env, forward_names)``. Agent credentials are forwarded only when the
        container has a network; with ``none`` they would be useless, so they
        stay out and a warning explains why API-backed agents will fail.
    """
    agent_env = PROVIDER_ENV.get(provider.lower(), ())
    others = {name for names in PROVIDER_ENV.values() for name in names}
    others -= set(agent_env)
    env = {name: value for name, value in os.environ.items() if name not in others}
    if sandboxed:
        env = {
            name: value
            for name, value in env.items()
            if name in SANDBOX_ENV_NAMES or name.startswith("LC_") or name in agent_env
        }
    venv_bin = root / ".venv" / "bin"
    if venv_bin.is_dir():
        env["PATH"] = f"{venv_bin}{os.pathsep}{env.get('PATH', '')}"
    if isolated_home is not None:
        env["HOME"] = str(isolated_home)
        env["XDG_CONFIG_HOME"] = str(isolated_home / ".config")
        env["CODEX_HOME"] = str(isolated_home / ".codex")
    env["EVAL_PROMPT_FILE"] = str(workspace / "PROMPT.md")
    env["EVAL_GATES_FILE"] = str(workspace / "GATES.md")
    env["EVAL_FEEDBACK_FILE"] = str(feedback_file)
    env.update(eval_values)
    forward = [name for name in DOCKER_EVAL_ENV if name in env]
    if docker_network == "none":
        print(
            "warning: --docker-network none blocks model API access and agent "
            "credentials are not forwarded; use --docker-network bridge for "
            "API-backed agents",
            file=sys.stderr,
        )
    elif docker_network is not None:
        forward += [name for name in agent_env if name in env]
    return env, forward


def _usage_line(raw: str) -> tuple[float | None, list[int], int | None] | None:
    """Parse one usage JSONL line into ``(cost_usd, counts, cached_input)``.

    ``counts`` follows ``USAGE_COUNT_KEYS``; ``cached_input`` is the optional
    ``cached_input_tokens`` count, or None when the line has none. Returns
    None when the line is not a usage object with non-negative counts and a
    non-negative or null cost. A NaN or infinite cost gives ``cost_usd`` None
    (unknown).
    """
    try:
        line: object = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(line, dict):
        return None
    counts: list[int] = []
    for key in USAGE_COUNT_KEYS:
        value = line.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        counts.append(value)
    cached = line.get(CACHED_INPUT_KEY)
    if cached is not None and (
        isinstance(cached, bool) or not isinstance(cached, int) or cached < 0
    ):
        return None
    cost = line.get("cost_usd")
    if cost is None:
        return None, counts, cached
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0:
        return None
    # NaN, infinity, or a huge int is not a real amount: count it as unknown.
    return (float(cost) if cost <= sys.float_info.max else None), counts, cached


def _is_caps_line(raw: str) -> bool:
    """Whether ``raw`` is the adapter's ``{"caps": ...}`` line, not a call."""
    try:
        line: object = json.loads(raw)
    except ValueError:
        return False
    return isinstance(line, dict) and set(line) == {"caps"}


def _usage_lines(usage_file: Path) -> list[str]:
    """Return the usage file's lines, or none when it is missing."""
    if not usage_file.is_file():
        return []
    # Undecodable bytes only spoil their own line, never the whole summary.
    return usage_file.read_text(encoding="utf-8", errors="replace").splitlines()


def builder_caps(usage_file: Path) -> dict[str, object]:
    """Return the turn and tool caps the builder adapter reported, if any.

    The adapter writes its ``{"caps": ...}`` line before it starts the model,
    so the first valid value of each cap is kept.

    Args:
        usage_file: Trial usage JSONL file.

    Returns:
        Any of ``max_turns`` and ``allowed_tools``; empty without caps.

    Raises:
        None.

    Time complexity:
        O(N), where N is the file size.

    Space complexity:
        O(N) for the file text.
    """
    found: dict[str, object] = {}
    for raw in _usage_lines(usage_file):
        try:
            line: object = json.loads(raw)
        except ValueError:
            continue
        caps = line.get("caps") if isinstance(line, dict) else None
        if not isinstance(caps, dict):
            continue
        turns, tools = caps.get("max_turns"), caps.get("allowed_tools")
        if isinstance(turns, int) and not isinstance(turns, bool) and turns > 0:
            found.setdefault("max_turns", turns)
        if isinstance(tools, str) and tools:
            found.setdefault("allowed_tools", tools)
    return found


def summarize_usage(
    usage_file: Path, *, skip_lines: int = 0
) -> dict[str, object] | None:
    """Sum the per-call usage lines an agent wrote during one trial.

    Any other non-empty line (cut off, or not a usage object) counts as a
    call of unknown cost and adds no tokens; blank and caps lines are not
    calls. ``cost_usd`` is null
    when any counted call had an unknown cost, because a partial sum would
    understate spend; ``known_cost_usd`` and ``unknown_cost_calls`` then keep
    what is known for the spend ledger. ``cached_input_tokens`` sums the calls
    that reported it and is left out when none did.

    Args:
        usage_file: JSONL file named by ``POLYGLOT_USAGE_FILE``.
        skip_lines: Lines to leave out, so one attempt can be summed alone.

    Returns:
        ``{"cost_usd", "input_tokens", "output_tokens", "duration_ms",
        "calls"}`` plus ``cached_input_tokens`` when a call reported it, or
        None when the file is missing or records no call.

    Raises:
        None.

    Time complexity:
        O(N), where N is the file size.

    Space complexity:
        O(N) for the file text.
    """
    totals = [0] * len(USAGE_COUNT_KEYS)
    known_total = 0.0
    unknown_calls = 0
    cached_total: int | None = None
    calls = 0
    for raw in _usage_lines(usage_file)[skip_lines:]:
        if not raw.strip() or _is_caps_line(raw):
            continue
        calls += 1
        parsed = _usage_line(raw)
        if parsed is None:
            unknown_calls += 1
            continue
        cost, counts, cached = parsed
        if cached is not None:
            cached_total = (cached_total or 0) + cached
        totals = [a + b for a, b in zip(totals, counts, strict=True)]
        if cost is None:
            unknown_calls += 1
        else:
            known_total += cost
    if calls == 0:
        return None
    summary: dict[str, object] = {
        # One unknown cost makes the trial's total unknown.
        "cost_usd": None if unknown_calls else round(known_total, 6),
        **dict(zip(USAGE_COUNT_KEYS, totals, strict=True)),
        "calls": calls,
    }
    if cached_total is not None:
        summary[CACHED_INPUT_KEY] = cached_total
    if unknown_calls:
        summary["known_cost_usd"] = round(known_total, 6)
        summary["unknown_cost_calls"] = unknown_calls
    return summary


def _collect_usage(agent_usage: Path, usage_file: Path) -> None:
    """Move one attempt's usage lines into the file no builder can reach.

    The builder runs beside its adapter and can rewrite the file the adapter
    writes, so each attempt gets that file empty and the totals live here.
    """
    if not agent_usage.is_file():
        return
    text = agent_usage.read_text(encoding="utf-8", errors="replace")
    if text:
        with usage_file.open("a", encoding="utf-8") as handle:
            handle.write(text if text.endswith("\n") else f"{text}\n")
    agent_usage.write_text("", encoding="utf-8")


def record_timed_out_call(usage_file: Path, timeout_seconds: int) -> None:
    """Append an unknown-cost line for a call killed by timeout or Ctrl-C.

    The killed agent never wrote its own line, but the model may still have
    billed for the call, so the trial's cost must read as unknown, not low.

    Args:
        usage_file: Trial usage JSONL file.
        timeout_seconds: Timeout that ended the call, recorded as its duration.

    Returns:
        None.

    Raises:
        OSError: If the file cannot be written.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    line = {
        "cost_usd": None,
        "input_tokens": 0,
        "output_tokens": 0,
        "duration_ms": timeout_seconds * 1000,
    }
    # Start on a fresh line if the killed agent left a half-written one.
    text = (
        usage_file.read_text(encoding="utf-8", errors="replace")
        if usage_file.is_file()
        else ""
    )
    lead = "\n" if text and not text.endswith("\n") else ""
    with usage_file.open("a", encoding="utf-8") as fh:
        fh.write(lead + json.dumps(line) + "\n")


class AgentLaunchError(RuntimeError):
    """The agent program could not be started (missing binary, no permission)."""


class TrialCrashedError(RuntimeError):
    """A trial failed after it may have spent money on model calls.

    The message is the original error's message. ``usage`` holds the spend
    summed from the usage file before the trial directory was deleted (None
    when no call wrote a usage line), so callers can still record it.
    ``launch_error`` is True when the builder never reached a model (it could
    not start, or exited on attempt 0 without output; see
    ``is_launch_failure``): every later trial would fail the same way.
    ``budget_stop`` is True when a repair attempt was not started because it
    could take campaign spend past the cap.
    """

    def __init__(
        self,
        message: str,
        *,
        usage: dict[str, object] | None,
        launch_error: bool = False,
        budget_stop: bool = False,
    ) -> None:
        """Store ``message``, the trial's ``usage``, and why it stopped."""
        super().__init__(message)
        self.usage = usage
        self.launch_error = launch_error
        self.budget_stop = budget_stop


class TrialInterruptedError(KeyboardInterrupt):
    """Ctrl-C during a trial; ``usage`` holds the spend so far, or None."""

    def __init__(self, *, usage: dict[str, object] | None) -> None:
        """Keep the trial's ``usage`` for the spend ledger."""
        super().__init__("trial interrupted")
        self.usage = usage


def trial_spend(usage_file: Path, unknown_call_usd: float) -> float:
    """Return a trial's spend so far, charging each unknown-cost call a ceiling.

    Args:
        usage_file: Trial usage JSONL file.
        unknown_call_usd: Charge for a call whose cost is unknown.

    Returns:
        Known costs plus ``unknown_call_usd`` per call of unknown cost; 0.0
        when the file is missing.

    Raises:
        None.

    Time complexity:
        O(N) for file size N.

    Space complexity:
        O(N).
    """
    if not usage_file.is_file():
        return 0.0
    total = 0.0
    text = usage_file.read_text(encoding="utf-8", errors="replace")
    for raw in text.splitlines():
        parsed = _usage_line(raw) if raw.strip() else None
        if parsed is not None:
            cost = parsed[0]
            total += unknown_call_usd if cost is None else cost
    return total


def _check_repair_budget(
    *,
    attempt: int,
    label: str,
    usage_file: Path,
    remaining_usd: float | None,
    reserve_usd: float,
) -> None:
    """Refuse a repair attempt whose cost could pass the campaign cap.

    Args:
        attempt: Zero-based attempt about to start; attempt 0 is never
            refused here (the suite checked it before the trial).
        label: Trial label for the message.
        usage_file: Trial usage JSONL file.
        remaining_usd: Campaign budget left when the trial started, or None
            for no cap.
        reserve_usd: Worst-case cost of one more attempt.

    Returns:
        None.

    Raises:
        TrialCrashedError: With ``budget_stop=True`` when the trial's spend
            plus ``reserve_usd`` would pass ``remaining_usd``.

    Time complexity:
        O(N) for usage file size N.

    Space complexity:
        O(N).
    """
    if attempt == 0 or remaining_usd is None:
        return
    spent = trial_spend(usage_file, reserve_usd)
    # Written to fail closed: a NaN anywhere stops the repair.
    if not spent + reserve_usd <= remaining_usd + 1e-9:
        msg = (
            f"budget reached: {label} has spent ${spent:.2f}; repair attempt "
            f"{attempt} (up to ${reserve_usd:.2f}) could pass the "
            f"${remaining_usd:.2f} left in the campaign, so it was not started "
            "and the trial was not graded"
        )
        raise TrialCrashedError(
            msg, usage=summarize_usage(usage_file), budget_stop=True
        )


def is_launch_failure(
    *,
    exit_code: int | None,
    timed_out: bool,
    workspace_changed: bool,
    usage: dict[str, object] | None,
) -> bool:
    """Return whether an attempt-0 agent run failed before reaching a model.

    A launch failure (missing script, bad interpreter, no login) exits non-zero
    without editing the workspace and without any model output or spend. A
    timeout, an edit, an output token, or a positive cost is a real model
    attempt and goes on into the repair loop instead.

    Args:
        exit_code: Agent exit code, or None when it was killed.
        timed_out: Whether the attempt hit its wall-clock limit.
        workspace_changed: Whether any workspace file changed in the attempt.
        usage: ``summarize_usage`` result for the trial so far, or None.

    Returns:
        True only for a non-zero exit with no edit, no output tokens, and a
        cost that is zero or unknown.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    if timed_out or exit_code in (None, 0) or workspace_changed:
        return False
    if usage is None:
        return True
    output = usage.get("output_tokens")
    cost = usage.get("cost_usd")
    no_output = isinstance(output, int) and output == 0
    return no_output and (cost is None or cost == 0)


def workspace_snapshot(workspace: Path) -> dict[str, str]:
    """Fingerprint every entry under ``workspace`` without following links.

    Args:
        workspace: Trial workspace.

    Returns:
        ``{hex of the relative path: fingerprint}``: a regular file's
        SHA-256, a symlink's target, ``"dir"``, or ``"special"`` for a FIFO,
        socket, or device (never opened).

    Raises:
        OSError: If an entry cannot be read.

    Time complexity:
        O(B) for B bytes under the workspace (linked folders are not walked).

    Space complexity:
        O(N) for N entries.
    """
    snapshot: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(workspace):
        base = Path(dirpath)
        for name in [*dirnames, *filenames]:
            item = base / name
            key = os.fsencode(item.relative_to(workspace)).hex()
            if item.is_symlink():
                snapshot[key] = "link:" + os.fsencode(os.readlink(item)).hex()
            elif item.is_dir():
                snapshot[key] = "dir"
            elif item.is_file():
                snapshot[key] = hashlib.sha256(item.read_bytes()).hexdigest()
            else:
                # Never open a FIFO or device: reading it could block forever.
                snapshot[key] = "special"
    return snapshot


NO_SPEND: dict[str, object] = {
    "cost_usd": 0.0,
    "input_tokens": 0,
    "output_tokens": 0,
    "duration_ms": 0,
    "calls": 0,
}


def _launch_crash(
    label: str, program: str, reason: str, usage_file: Path, *, found: bool
) -> TrialCrashedError:
    """Return the error for a builder that never reached a model.

    When the program is not even ``found``, nothing can have been spent.
    """
    msg = (
        f"error: builder launch failed on {label}: {reason}. Check that the "
        f"agent command starts ({program}) and is logged in; nothing was graded."
    )
    usage = summarize_usage(usage_file)
    if usage is None and not found:
        usage = dict(NO_SPEND)
    return TrialCrashedError(msg, usage=usage, launch_error=True)


def _run_agent_attempt(
    cmd: list[str],
    *,
    label: str,
    program: str,
    found: bool,
    workspace: Path,
    env: dict[str, str],
    timeout_seconds: int,
    container_name: str | None,
    usage_file: Path,
    agent_usage: Path,
    staged: list[StagedCredential],
) -> None:
    """Run one agent attempt and stop the trial if it never reached a model.

    Args:
        cmd: Full command, sandbox wrapper included.
        label: ``"attempt N of <task> <arm>"``, for the error message.
        program: The agent command before any sandbox wrapper, for the error.
        found: Whether the agent program exists (always True under Docker).
        workspace: Trial workspace (the agent's working directory).
        env: Agent environment.
        timeout_seconds: Wall-clock limit for the attempt.
        container_name: Docker container to kill on timeout, or None.
        usage_file: Trial usage JSONL file, out of the agent's reach.
        agent_usage: Empty usage file the agent writes this attempt.
        staged: Credentials staged into the sandbox home.

    Returns:
        None.

    Raises:
        TrialCrashedError: With ``launch_error=True`` if the agent cannot be
            started, or if the attempt is a launch failure.
        KeyboardInterrupt: If interrupted; the call is first logged with an
            unknown cost.

    Time complexity:
        O(T + B) for agent run time T and workspace size B.

    Space complexity:
        O(N) for the workspace snapshot of N entries.
    """
    before = workspace_snapshot(workspace)
    earlier_lines = len(_usage_lines(usage_file))
    try:
        try:
            exit_code, timed_out = _invoke_agent(
                cmd,
                workspace=workspace,
                env=env,
                timeout_seconds=timeout_seconds,
                container_name=container_name,
            )
        finally:
            _collect_usage(agent_usage, usage_file)
    except AgentLaunchError as exc:
        raise _launch_crash(label, program, str(exc), usage_file, found=found) from exc
    except KeyboardInterrupt:
        record_timed_out_call(usage_file, 0)
        raise
    return_refreshed_credentials(staged)
    if timed_out:
        record_timed_out_call(usage_file, timeout_seconds)
    if is_launch_failure(
        exit_code=exit_code,
        timed_out=timed_out,
        workspace_changed=workspace_snapshot(workspace) != before,
        usage=summarize_usage(usage_file, skip_lines=earlier_lines),
    ):
        reason = (
            f"exit {exit_code} with no workspace edit, no model output, and no spend"
        )
        raise _launch_crash(label, program, reason, usage_file, found=found)


@contextlib.contextmanager
def _carry_usage_on_crash(usage_file: Path) -> Iterator[None]:
    """Re-raise any error as ``TrialCrashedError`` carrying the trial's usage.

    Args:
        usage_file: Trial usage JSONL file; it must still exist on error.

    Returns:
        A context manager that yields nothing.

    Raises:
        TrialCrashedError: Wrapping any ``Exception`` raised inside the block.
        TrialInterruptedError: Wrapping a ``KeyboardInterrupt``.

    Time complexity:
        O(N) on error, where N is the usage file size; O(1) otherwise.

    Space complexity:
        O(N) on error.
    """
    try:
        yield
    except TrialCrashedError:
        raise
    except KeyboardInterrupt as exc:
        raise TrialInterruptedError(usage=summarize_usage(usage_file)) from exc
    except Exception as exc:
        raise TrialCrashedError(str(exc), usage=summarize_usage(usage_file)) from exc


def _keep_workspace_or_warn(workspace: Path, dest: Path) -> None:
    """Copy the workspace to ``dest``; on failure warn instead of raising.

    A failed copy (disk full, special files, an existing destination) must
    not throw away a valid record that already carries its spend.
    """
    try:
        keep_workspace_copy(workspace, dest)
    except OSError as exc:
        print(
            f"warning: could not keep workspace at {dest}: {exc}",
            file=sys.stderr,
        )


def _ignore_build_dirs(directory: str, names: list[str]) -> set[str]:
    """``copytree`` ignore hook: skip real build/cache dirs, keep symlinks."""
    base = Path(directory)
    return {
        name
        for name in names
        if name in KEEP_SKIP_DIRS
        and (base / name).is_dir()
        and not (base / name).is_symlink()
    }


def keep_workspace_copy(workspace: Path, dest: Path) -> None:
    """Copy a finished trial workspace to ``dest`` for later measurement.

    Symlinks (such as a shared ``node_modules``) are copied as links, and
    build output and tool caches (``target/``, ``__pycache__/``, ...) are left
    out because they are not part of the submission. The copy is built in a
    temporary sibling folder and renamed, so ``dest`` is complete or absent.

    Args:
        workspace: Trial workspace after the last agent attempt.
        dest: Destination directory; must not exist yet.

    Returns:
        None.

    Raises:
        FileExistsError: If ``dest`` already exists.
        OSError: If a file cannot be copied.

    Time complexity:
        O(B), where B is the copied byte size.

    Space complexity:
        O(B) on disk.
    """
    if dest.exists():
        msg = f"error: keep-workspace destination already exists: {dest}"
        raise FileExistsError(msg)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tmp-", dir=dest.parent) as staging:
        staged = Path(staging) / dest.name
        shutil.copytree(workspace, staged, symlinks=True, ignore=_ignore_build_dirs)
        staged.rename(dest)


def _sandbox_for(isolation: str, docker_image: str | None) -> str | None:
    """Validate ``isolation``; return the ``bwrap`` path when it is used.

    Raises:
        ValueError: If ``isolation`` is not a known mode, or the submission
            could not be graded in a jail (checked before any builder runs).
        SandboxUnavailableError: If ``sandbox`` cannot run on this host.
    """
    if isolation not in ISOLATION_CHOICES:
        msg = f"isolation must be one of {', '.join(ISOLATION_CHOICES)}: {isolation}"
        raise ValueError(msg)
    # Refuse builders whose code could not then be graded in a jail.
    _load_sibling("jail.py").require_jail()
    if isolation == SANDBOX_ISOLATION and not docker_image:
        return require_sandbox()
    return None


def _prepare_sandbox_home(
    env: dict[str, str], sandbox_home: Path, *, provider: str, enabled: bool
) -> list[StagedCredential]:
    """Point the agent at its sandbox home and copy its login file in.

    Returns:
        The staged login files (empty when ``enabled`` is False).
    """
    if not enabled:
        return []
    staged = stage_agent_credentials(sandbox_home, dict(os.environ), provider)
    claude_dir = sandbox_home / ".claude"
    claude_dir.mkdir(mode=0o700, exist_ok=True)
    env["CLAUDE_CONFIG_DIR"] = str(claude_dir)
    # S108: /tmp inside the sandbox is a fresh, private tmpfs.
    env["TMPDIR"] = "/tmp"  # noqa: S108
    return staged


def run_single_trial(
    task_id: str,
    arm: str,
    agent_cmd: str,
    *,
    model_id: str,
    provider: str,
    cohort: str = "small-fast",
    temperature: float | None = None,
    max_output_tokens: int = 4096,
    seed: int | None = 0,
    pair_id: str | None = None,
    max_repairs: int = MAX_REPAIRS,
    agent_timeout_seconds: int = DEFAULT_AGENT_TIMEOUT_S,
    docker_image: str | None = None,
    docker_network: str = "none",
    isolation: str = "home",
    effort: str = DEFAULT_EFFORT,
    keep_workspace: Path | None = None,
    baseline_gates_mode: str = "full",
    budget_remaining_usd: float | None = None,
    repair_reserve_usd: float = DEFAULT_REPAIR_RESERVE_USD,
    root: Path = ROOT,
) -> dict[str, object]:
    """Execute one isolated trial (1 initial attempt + up to ``max_repairs``).

    Args:
        task_id: Task identifier under ``evals/tasks/``.
        arm: ``baseline`` or ``treatment``.
        agent_cmd: Command template executed in the workspace; receives
            ``EVAL_PROMPT_FILE``, ``EVAL_FEEDBACK_FILE``, ``EVAL_ATTEMPT``,
            ``EVAL_EFFORT``, ``POLYGLOT_USAGE_FILE``, and isolated ``HOME`` /
            ``XDG_CONFIG_HOME`` / ``CODEX_HOME``. Its placeholders are listed
            in ``_format_agent_command``; ``{model}`` is ``model_id``.
        model_id: Model identifier for provenance.
        provider: Model provider for provenance.
        cohort: Model size cohort.
        temperature: Sampling temperature the agent applies, or None when it
            is not controlled (recorded as null, no ``EVAL_TEMPERATURE``).
        max_output_tokens: Output token budget.
        seed: Optional seed.
        pair_id: Optional ``<task>:seed-<n>`` key shared by paired arms.
        max_repairs: Maximum repair iterations (capped at 3).
        agent_timeout_seconds: Wall-clock limit for each agent attempt.
        docker_image: Optional sandbox image.
        docker_network: Sandbox network mode.
        isolation: ``sandbox`` (bubblewrap hides the repo, home, and temp
            dirs), ``home``, or ``cli-native``; recorded as ``docker`` when
            ``docker_image`` is set. The record's ``host_repo_access`` is
            True for ``home`` and ``cli-native``.
        effort: Builder reasoning effort, exported as ``EVAL_EFFORT`` and the
            ``{effort}`` template placeholder.
        keep_workspace: Optional directory that receives a copy of the final
            workspace; it must not exist yet.
        budget_remaining_usd: Campaign budget left when the trial starts, or
            None for no cap. Before each repair attempt the trial's spend so
            far plus ``repair_reserve_usd`` must fit in it.
        repair_reserve_usd: Worst-case cost of one repair attempt (also
            charged for a call of unknown cost).
        root: Repository root directory.

    Returns:
        Final ``EvalRecord`` dictionary with truthful ``initial_attempt_passed``
        and ``repair_iterations``, plus ``usage`` summed over every agent call
        (null when the agent wrote no usage line).

    Raises:
        ValueError: If ``max_repairs`` exceeds 3 or ``isolation`` is unknown.
        SandboxUnavailableError: If ``sandbox`` isolation cannot run here.
        TrialCrashedError: If anything fails after the trial directory exists,
            for example grader-owned files changing during an agent attempt, a
            grader error, or a schema-invalid record. It is a ``RuntimeError``
            that keeps the original message and carries the trial's ``usage``.
            It has ``launch_error=True``, with no record and no repair
            attempt, when the agent cannot start or attempt 0 fails before
            reaching a model (``is_launch_failure``). It has
            ``budget_stop=True``, with no record, when a repair attempt could
            pass ``budget_remaining_usd`` and was not started. A failed
            ``keep_workspace`` copy only prints a warning.

    Time complexity:
        O(R * T), where R <= 4 attempts and T is agent + grading runtime.

    Space complexity:
        O(B) in a temporary trial directory cleaned up on exit.
    """
    if not (0 <= max_repairs <= MAX_REPAIRS):
        msg = f"max_repairs must be between 0 and {MAX_REPAIRS}, got {max_repairs}"
        raise ValueError(msg)
    bwrap = _sandbox_for(isolation, docker_image)

    runner = _load_sibling("run-eval.py", root)
    grader = _load_sibling("grade-eval.py", root)
    task_dir = root / "evals" / "tasks" / task_id

    with contextlib.ExitStack() as stack:
        tmp_root = Path(
            stack.enter_context(tempfile.TemporaryDirectory(prefix="polyglot-trial-"))
        )
        # Outside the workspace, so usage lines are never graded or blinded.
        usage_file = tmp_root / "usage.jsonl"
        usage_file.write_text("", encoding="utf-8")
        # The only usage file the agent gets; emptied after every attempt.
        agent_usage = tmp_root / "agent-usage.jsonl"
        agent_usage.write_text("", encoding="utf-8")
        # Entered last so it exits first: it reads the usage file before the
        # temporary directory, and the spend it holds, is deleted.
        stack.enter_context(_carry_usage_on_crash(usage_file))
        workspace = tmp_root / "workspace"
        context_file = tmp_root / "context.json"
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()
        feedback_file = tmp_root / "feedback.txt"
        feedback_file.write_text("", encoding="utf-8")

        ctx = runner.provision_workspace(
            task_id,
            arm,
            workspace,
            context_out=context_file,
            baseline_gates_mode=baseline_gates_mode,
            root=root,
        )
        loaded_files = [str(x) for x in ctx["loaded_files"]]
        instr_hash = str(ctx["instructions_sha256"])
        guarded_paths = _grader_owned_paths(root, task_dir)
        expected_digest = compute_integrity_digest(guarded_paths)
        recorded_isolation = "docker" if docker_image else isolation
        # Fixed before the builder runs: a link it makes later is never mounted.
        shared_mounts = external_symlink_targets(workspace)
        hidden_tokens = hidden_test_tokens(task_dir)

        env, docker_forward = _build_agent_env(
            root=root,
            workspace=workspace,
            feedback_file=feedback_file,
            isolated_home=(
                isolated_home if isolation in {"home", SANDBOX_ISOLATION} else None
            ),
            eval_values={
                "EVAL_MODEL_ID": model_id,
                "EVAL_PROVIDER": provider,
                **(
                    {"EVAL_TEMPERATURE": str(temperature)}
                    if temperature is not None
                    else {}
                ),
                "EVAL_MAX_OUTPUT_TOKENS": str(max_output_tokens),
                **({"EVAL_SEED": str(seed)} if seed is not None else {}),
                "EVAL_EFFORT": effort,
            },
            docker_network=docker_network if docker_image else None,
            provider=provider,
            sandboxed=bwrap is not None,
        )
        env[USAGE_FILE_ENV] = str(agent_usage)
        staged = _prepare_sandbox_home(
            env, isolated_home, provider=provider, enabled=bwrap is not None
        )

        started = time.monotonic()
        initial_passed: int | None = None
        last_record: dict[str, object] = {}
        repairs_used = 0

        for attempt in range(max_repairs + 1):
            _check_repair_budget(
                attempt=attempt,
                label=f"{task_id} {arm}",
                usage_file=usage_file,
                remaining_usd=budget_remaining_usd,
                reserve_usd=repair_reserve_usd,
            )
            env["EVAL_ATTEMPT"] = str(attempt)
            ws_arg = Path("/workspace") if docker_image else workspace
            prompt_arg = ws_arg / "PROMPT.md"
            fb_arg = Path("/tmp/feedback.txt") if docker_image else feedback_file  # noqa: S108
            cmd = _format_agent_command(
                agent_cmd,
                workspace=ws_arg,
                prompt=prompt_arg,
                feedback=fb_arg,
                attempt=attempt,
                model=model_id,
                effort=effort,
                repo_root=root,
            )
            program = shlex.join(cmd)
            found = bool(docker_image) or shutil.which(cmd[0]) is not None
            container_name: str | None = None
            if docker_image:
                container_name = f"polyglot-trial-{uuid.uuid4().hex[:12]}-a{attempt}"
                cmd = build_docker_sandbox_cmd(
                    docker_image,
                    cmd,
                    workspace=workspace,
                    feedback_file=feedback_file,
                    attempt=attempt,
                    network=docker_network,
                    container_name=container_name,
                    read_only_mounts=shared_mounts,
                    forward_env=docker_forward,
                    usage_file=agent_usage,
                )
            elif bwrap is not None:
                cmd = build_bwrap_sandbox_cmd(
                    bwrap,
                    cmd,
                    root=root,
                    workspace=workspace,
                    sandbox_home=isolated_home,
                    writable_files=[agent_usage],
                    read_only_files=[feedback_file],
                    read_only_mounts=shared_mounts,
                )
            _run_agent_attempt(
                cmd,
                label=f"attempt {attempt} of {task_id} {arm}",
                program=program,
                found=found,
                workspace=workspace,
                env=env,
                timeout_seconds=agent_timeout_seconds,
                container_name=container_name,
                usage_file=usage_file,
                agent_usage=agent_usage,
                staged=staged,
            )
            _assert_grader_files_unchanged(
                guarded_paths, expected_digest, attempt=attempt, task_id=task_id
            )
            record: dict[str, object] = grader.grade_submission(
                task_dir,
                workspace,
                arm=arm,
                model_id=model_id,
                provider=provider,
                cohort=cohort,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                seed=seed,
                trials=1,
                loaded_files=loaded_files,
                instructions_sha256=instr_hash,
                initial_attempt_passed=(
                    initial_passed if initial_passed is not None else None
                ),
                repair_iterations=attempt,
                pair_id=pair_id,
                isolation=recorded_isolation,
                root=root,
            )
            if initial_passed is None:
                initial_passed = int(str(record["passed_gates"]))
                record["initial_attempt_passed"] = initial_passed
            last_record = record
            repairs_used = attempt
            if record["overall_status"] in {"PASS", "BLOCKED"}:
                break
            feedback_file.write_text(
                _format_gate_feedback(record, hidden_tokens), encoding="utf-8"
            )

        last_record["repair_iterations"] = repairs_used
        last_record["wall_seconds"] = round(time.monotonic() - started, 3)
        last_record["usage"] = summarize_usage(usage_file)
        last_record.update(builder_caps(usage_file))
        if baseline_gates_mode != "full":
            last_record["baseline_gates_mode"] = baseline_gates_mode
        last_record["host_repo_access"] = recorded_isolation in UNCONTAINED_ISOLATION
        inv_errors = grader.validate_record_invariants(last_record)
        if inv_errors:
            msg = f"error: trial emitted schema-invalid record: {inv_errors}"
            raise RuntimeError(msg)
        if keep_workspace is not None:
            _keep_workspace_or_warn(workspace, keep_workspace)
        return last_record


def _positive_int(text: str) -> int:
    """Parse an argparse value that must be a whole number of at least 1."""
    value = int(text)
    if value < 1:
        msg = f"must be at least 1, got {value}"
        raise argparse.ArgumentTypeError(msg)
    return value


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``run-trial.py``."""
    parser = argparse.ArgumentParser(
        description="Run isolated A/B eval trial with 1+3 feedback repair loop."
    )
    parser.add_argument("--task", required=True)
    parser.add_argument(
        "--arm",
        choices=("baseline", "baseline-retry", "treatment"),
        required=True,
    )
    parser.add_argument("--agent-cmd", required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument(
        "--cohort",
        choices=("small-fast", "mid-tier", "frontier-control"),
        default="small-fast",
    )
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--pair-id", default=None)
    parser.add_argument(
        "--docker-image",
        default=None,
        help="optional Docker image to sandbox agent filesystem to workspace only",
    )
    parser.add_argument(
        "--docker-network",
        default="none",
        help="Docker network mode when --docker-image is set (default: none)",
    )
    parser.add_argument(
        "--isolation",
        choices=ISOLATION_CHOICES,
        default=SANDBOX_ISOLATION,
        help="sandbox (default)=bubblewrap hides the repo and home, keeps agent "
        "login; "
        "home=temp HOME only; cli-native=rely on CLI --setting-sources flags "
        "(home and cli-native leave reference/ and hidden-tests/ readable)",
    )
    parser.add_argument(
        "--agent-timeout-seconds",
        type=_positive_int,
        default=DEFAULT_AGENT_TIMEOUT_S,
        help=f"wall-clock limit per agent attempt (default: {DEFAULT_AGENT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--effort",
        default=DEFAULT_EFFORT,
        help=f"builder reasoning effort as EVAL_EFFORT (default: {DEFAULT_EFFORT})",
    )
    parser.add_argument(
        "--baseline-gates-mode",
        choices=("full", "minimal"),
        default="full",
        help="what the baseline arms' GATES.md says (default: full)",
    )
    parser.add_argument(
        "--max-repairs",
        type=int,
        choices=tuple(range(MAX_REPAIRS + 1)),
        default=MAX_REPAIRS,
        help=f"repair attempts after the first (default: {MAX_REPAIRS})",
    )
    parser.add_argument(
        "--keep-workspace",
        type=Path,
        default=None,
        metavar="DIR",
        help="copy the finished workspace to DIR (must not exist)",
    )
    parser.add_argument("--out", type=Path, help="JSONL file to append trial record")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``run-trial.py``."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not (ROOT / "evals" / "tasks" / args.task / "task.json").is_file():
        print(f"error: unknown task: {args.task}", file=sys.stderr)
        return 2
    try:
        record = run_single_trial(
            args.task,
            args.arm,
            args.agent_cmd,
            model_id=args.model_id,
            provider=args.provider,
            cohort=args.cohort,
            temperature=args.temperature,
            max_output_tokens=args.max_output_tokens,
            seed=args.seed,
            pair_id=args.pair_id,
            docker_image=args.docker_image,
            docker_network=args.docker_network,
            isolation=args.isolation,
            agent_timeout_seconds=args.agent_timeout_seconds,
            effort=args.effort,
            baseline_gates_mode=args.baseline_gates_mode,
            max_repairs=args.max_repairs,
            keep_workspace=args.keep_workspace,
            root=ROOT,
        )
    except TrialCrashedError as exc:
        # Show the spend so a crashed trial's cost is never invisible.
        print(f"{exc}\ncrashed trial usage: {json.dumps(exc.usage)}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        # Bad input found before any builder call (unknown task, say).
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    print(json.dumps(record, indent=2))
    return 0 if record.get("overall_status") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
