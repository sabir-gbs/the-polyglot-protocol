"""Run submitted code under bubblewrap, away from the repo and the user's files.

Graded and measured commands run untrusted code. Inside the jail the
repository, the home folder, temporary folders, and ``/run`` are empty, there
is no network, and a new process namespace hides every host process and ends
background ones with the command. Only the named folders come back.

Where bubblewrap cannot start (for example inside the eval Docker image),
callers run the command as is and record that it was not jailed.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROBE_TIMEOUT_S = 30
PR_SET_DUMPABLE = 4
# Folders tools write inside a shared ``node_modules`` (Vite fails without them).
DEPS_CACHE_DIRS: tuple[str, ...] = (".cache", ".vite", ".vite-temp")
# Toolchain folders under ``HOME`` that hold programs and packages, no secrets.
HOME_TOOLCHAIN_DIRS: tuple[str, ...] = (
    ".rustup",
    ".cargo/bin",
    ".cargo/registry",
    ".dotnet",
    ".nuget/packages",
    ".m2/repository",
    "go/pkg/mod",
    ".local/share/mise/installs",
)
BASE_ARGS: tuple[str, ...] = (
    "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
    "--unshare-pid", "--unshare-ipc", "--unshare-net",
    "--die-with-parent", "--new-session",
)  # fmt: skip


def masked_paths(root: Path) -> list[Path]:
    """Return host paths a sandbox hides behind empty tmpfs mounts.

    The repository, the user's home (agent logins, transcripts, other
    clones), temporary dirs (other trials), and ``/run`` (the Docker socket,
    D-Bus, and other service sockets) are hidden. A path inside another hidden
    path is dropped, because it is already hidden.

    Args:
        root: Repository root.

    Returns:
        Resolved paths, outermost first.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    # S108: these temp paths are hidden behind tmpfs here, never written to.
    candidates = {
        Path("/tmp"),  # noqa: S108
        Path("/var/tmp"),  # noqa: S108
        Path("/run"),
        Path(tempfile.gettempdir()),
        Path.home(),
        root,
    }
    resolved = sorted(
        {p.resolve() for p in candidates if p.exists() and len(p.resolve().parts) > 1},
        key=lambda p: (len(p.parts), str(p)),
    )
    masked: list[Path] = []
    for path in resolved:
        if not any(path.is_relative_to(parent) for parent in masked):
            masked.append(path)
    return masked


@functools.cache
def bwrap_path() -> str | None:
    """Return ``bwrap`` if it can build a jail on this host, else None.

    The first failure prints a warning to standard error.
    """
    bwrap = shutil.which("bwrap")
    if bwrap is not None:
        try:
            # S603: fixed argv; ``bwrap`` comes from ``shutil.which``.
            probe = subprocess.run(  # noqa: S603
                [bwrap, *BASE_ARGS, "true"],
                capture_output=True,
                timeout=PROBE_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            probe = None
        if probe is not None and probe.returncode == 0:
            return bwrap
    print(
        "warning: bubblewrap cannot start here, so submitted code is NOT jailed; "
        "records say so",
        file=sys.stderr,
    )
    return None


def _toolchain_dirs(env: dict[str, str]) -> list[Path]:
    """Return folders under ``HOME`` that ``env``'s toolchains need to read."""
    home = Path.home()
    found = [home / name for name in HOME_TOOLCHAIN_DIRS]
    for entry in env.get("PATH", "").split(os.pathsep):
        path = Path(entry)
        if not entry or not path.is_absolute() or not path.is_relative_to(home):
            continue
        # A versioned install (``.../node/26/bin``) also needs its ``lib``.
        deep = path.name == "bin" and len(path.parent.relative_to(home).parts) >= 3
        found.append(path.parent if deep else path)
    return found


def _scratch_caches(read_only: list[Path]) -> list[str]:
    """Return mounts giving each shared ``node_modules`` throwaway cache folders.

    The empty folders are made on the host because a mount needs a target and
    the shared tree is read-only inside the jail.
    """
    mounts: list[str] = []
    for deps in read_only:
        if deps.name != "node_modules":
            continue
        for name in DEPS_CACHE_DIRS:
            cache = deps.resolve() / name
            with contextlib.suppress(OSError):
                cache.mkdir(exist_ok=True)
            if cache.is_dir() and not cache.is_symlink():
                mounts += ["--tmpfs", str(cache)]
    return mounts


def wrap(
    argv: list[str],
    *,
    root: Path,
    env: dict[str, str],
    writable: list[Path],
    read_only: list[Path],
    devices: list[Path] | None = None,
) -> list[str]:
    """Return ``argv`` wrapped so it runs inside the jail.

    Args:
        argv: Command to run.
        root: Repository root, hidden except for its ``.venv``.
        env: Environment the command will get; its ``PATH`` names toolchains.
        writable: Folders the command may change; the first is its working dir.
        read_only: Folders it may read, such as shared ``node_modules``. Tool
            caches inside a ``node_modules`` are writable and thrown away.
        devices: Device nodes (such as a GPU's) the command may open; the
            jail's ``/dev`` otherwise has none.

    Returns:
        The full argument list, or ``argv`` unchanged when no jail can start.

    Raises:
        None.

    Time complexity:
        O(P), where P is the number of ``PATH`` entries.

    Space complexity:
        O(P).
    """
    bwrap = bwrap_path()
    if bwrap is None:
        return argv
    masked = masked_paths(root)
    cmd = [bwrap, *BASE_ARGS]
    for path in masked:
        cmd += ["--tmpfs", str(path)]
    shared = [
        root / ".venv",
        Path(sys.base_prefix),
        *_toolchain_dirs(env),
        *read_only,
    ]
    # Outer folders first, so a later bind never hides an earlier one.
    for path in sorted({p.absolute() for p in shared if p.is_dir()}):
        if any(path.is_relative_to(m) for m in masked) and path not in masked:
            cmd += ["--ro-bind", str(path.resolve()), str(path)]
    cmd += _scratch_caches(read_only)
    for path in writable:
        cmd += ["--bind", str(path.resolve()), str(path.resolve())]
    for device in devices or []:
        cmd += ["--dev-bind", str(device), str(device)]
    return [*cmd, "--chdir", str(writable[0].resolve()), "--", *argv]


def hide_this_process() -> None:
    """Stop same-user processes from reading this one through ``/proc``.

    Clearing the dumpable flag blocks ``/proc/<pid>/environ``, ``/proc/<pid>/fd``
    and ``ptrace``. Linux only; elsewhere it does nothing.
    """
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
