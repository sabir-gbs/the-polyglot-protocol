"""Run submitted code under bubblewrap, away from the repo and the user's files.

Graded and measured commands run untrusted code. Inside the jail the
repository, the home folder, temporary folders, and ``/run`` are empty, there
is no network, and a new process namespace hides every host process and ends
background ones with the command. Only the named folders come back. The kernel
keyring calls are refused and the key listings in ``/proc`` are blank, because
keyrings are not namespaced and would carry data from one run to the next (and
show the caller's own keys). ``cachestat`` is refused too: it reports what an
earlier run left in the shared page cache.

Where bubblewrap cannot start, nothing runs unless ``ALLOW_UNJAILED_ENV`` is
``1``, which a disposable container (the eval Docker image sets it) or VM may
do; callers then run the command as is and record that it was not jailed.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import functools
import os
import platform
import resource
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import IO

PROBE_TIMEOUT_S = 30
PR_SET_DUMPABLE = 4
# Limits for each sandbox. Processes are counted per user namespace, so a fork
# bomb stops inside it (the kernel does not limit root). Memory has no cap of
# its own; the launcher makes sandboxed processes the first the kernel kills.
PROCESS_LIMIT = 4096
FILE_LIMIT_BYTES = 4 * 1024**3
# Most characters of one output stream the harness keeps from submitted code.
OUTPUT_LIMIT = 16 * 1024**2
# Set to ``1`` only where the whole machine or container is the boundary.
ALLOW_UNJAILED_ENV = "POLYGLOT_ALLOW_UNJAILED"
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
# Where a jailed command's ``XDG_RUNTIME_DIR`` points: an empty folder of its
# own under the hidden ``/run``. The host's is hidden with the rest of ``/run``,
# and tools such as .NET keep lock files there.
RUNTIME_DIR = "/run/polyglot-runtime"
BASE_ARGS: tuple[str, ...] = (
    "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
    "--unshare-pid", "--unshare-ipc", "--unshare-net",
    "--die-with-parent", "--new-session",
)  # fmt: skip
# Per machine: audit architecture, then add_key, request_key, keyctl, cachestat.
REFUSED_CALLS: dict[str, tuple[int, ...]] = {
    "x86_64": (0xC000003E, 248, 249, 250, 451),
    "aarch64": (0xC00000B7, 217, 218, 219, 451),
}
X32_SYSCALL_BIT = 0x40000000
# Classic BPF: load a word, jump if equal or at least, return a verdict.
BPF_LOAD, BPF_EQUAL, BPF_AT_LEAST, BPF_RETURN = 0x20, 0x15, 0x35, 0x06
SECCOMP_ALLOW, SECCOMP_ERRNO = 0x7FFF0000, 0x00050000
# Files that list the keys without a system call the filter would see.
KEY_LISTINGS: tuple[str, ...] = ("/proc/keys", "/proc/key-users")
# Hands the filter to bwrap through a pipe (it is far smaller than the buffer).
# It first puts itself in a Landlock domain that cannot connect to abstract Unix
# sockets made outside it (the X server, D-Bus): a builder shares the host's
# network, where those live. Where the kernel is too old the call fails and
# nothing changes. A setuid bwrap would lose its rights, so it is left alone.
# Python ignores two signals and may set LC_CTYPE as it starts, so both are put
# back: the command gets the signals and environment this process was given.
SECCOMP_LAUNCHER = """
import ctypes, os, signal, struct, sys
libc = ctypes.CDLL(None)
scope = struct.pack("QQQ", 0, 0, 1)
ruleset = libc.syscall(444, scope, len(scope), 0)
if ruleset >= 0:
    if not os.stat(sys.argv[2]).st_mode & 0o4000:
        libc.prctl(38, 1, 0, 0, 0)
        libc.syscall(446, ruleset, 0)
    os.close(ruleset)
try:
    with open("/proc/self/oom_score_adj", "w") as score:
        score.write("1000")
except OSError:
    pass
reader, writer = os.pipe()
os.write(writer, bytes.fromhex(sys.argv[1]))
os.close(writer)
os.set_inheritable(reader, True)
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
with open("/proc/self/environ", "rb") as given:
    pairs = [entry.partition(b"=") for entry in given.read().split(b"\\0") if entry]
os.execve(
    sys.argv[2],
    [sys.argv[2], "--seccomp", str(reader), *sys.argv[3:]],
    {name: value for name, _, value in pairs},
)
"""


def syscall_filter(machine: str) -> bytes | None:
    """Return a seccomp program that refuses the calls in ``REFUSED_CALLS``.

    Calls made for another architecture (32-bit or x32) are refused as well,
    because their numbers differ; such programs cannot run in a sandbox.

    Args:
        machine: ``platform.machine()`` of the host.

    Returns:
        The program in the kernel's ``sock_filter`` layout, or None for a
        machine whose call numbers are not listed.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    calls = REFUSED_CALLS.get(machine)
    if calls is None:
        return None
    arch, *numbers = calls
    checks = [(BPF_AT_LEAST, X32_SYSCALL_BIT)] if machine == "x86_64" else []
    checks += [(BPF_EQUAL, number) for number in numbers]
    # Each jump counts the instructions skipped to reach the refusal, the last.
    program = [
        (BPF_LOAD, 0, 0, 4),  # the architecture of this call
        (BPF_EQUAL, 0, len(checks) + 2, arch),
        (BPF_LOAD, 0, 0, 0),  # its number
        *((op, len(checks) - i, 0, value) for i, (op, value) in enumerate(checks)),
        (BPF_RETURN, 0, 0, SECCOMP_ALLOW),
        (BPF_RETURN, 0, 0, SECCOMP_ERRNO | errno.EPERM),
    ]
    return b"".join(struct.pack("HBBI", *instruction) for instruction in program)


def sandbox_command(bwrap: str, args: list[str]) -> list[str]:
    """Return the command that runs ``bwrap`` with ``REFUSED_CALLS`` refused.

    Args:
        bwrap: Path of the ``bwrap`` executable.
        args: Its arguments.

    Returns:
        The full argument list. It replaces itself with ``bwrap``, so the
        process id and group stay those of the command started.

    Raises:
        None.

    Time complexity:
        O(A) for A arguments.

    Space complexity:
        O(A).
    """
    program = syscall_filter(platform.machine())
    if program is None:
        return [bwrap, *args]
    return [sys.executable, "-I", "-c", SECCOMP_LAUNCHER, program.hex(), bwrap, *args]


def landlock_abi() -> int:
    """Return the kernel's Landlock ABI version, or 0 or less where it has none."""
    # landlock_create_ruleset with LANDLOCK_CREATE_RULESET_VERSION.
    return int(ctypes.CDLL(None).syscall(444, None, 0, 1))


def limit_command() -> list[str]:
    """Return the ``prlimit`` prefix that caps a command run inside a sandbox."""
    wanted = (
        ("nproc", resource.RLIMIT_NPROC, PROCESS_LIMIT),
        ("fsize", resource.RLIMIT_FSIZE, FILE_LIMIT_BYTES),
    )
    flags = []
    for name, kind, value in wanted:
        # A limit above the one this process already has cannot be set.
        hard = resource.getrlimit(kind)[1]
        flags.append(
            f"--{name}={value if hard == resource.RLIM_INFINITY else min(value, hard)}"
        )
    return [shutil.which("prlimit") or "prlimit", *flags, "--core=0", "--"]


def _kill_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


def _drain(group: int, stream: IO[str], into: list[str], over: threading.Event) -> None:
    """Read ``stream`` into ``into``; past ``OUTPUT_LIMIT``, kill ``group``."""
    size = 0
    with stream:
        while chunk := stream.read(65536):
            size += len(chunk)
            if size > OUTPUT_LIMIT:
                over.set()
                _kill_group(group)
                return
            into.append(chunk)


def communicate_capped(
    proc: subprocess.Popen[str], text: str | None, timeout: float
) -> tuple[str, str] | None:
    """Do ``proc.communicate`` for untrusted code, keeping a bounded output.

    Args:
        proc: Process with piped output, leading its own process group.
        text: Text for its standard input, when that is a pipe.
        timeout: Wall-clock limit in seconds.

    Returns:
        ``(stdout, stderr)``, or None when a stream passed ``OUTPUT_LIMIT``;
        the process group is then killed.

    Raises:
        subprocess.TimeoutExpired: After killing the process group.

    Time complexity:
        O(T) for the run time T.

    Space complexity:
        O(OUTPUT_LIMIT).
    """
    over = threading.Event()
    kept: list[list[str]] = []
    readers = []
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            kept.append([])
            args = (proc.pid, stream, kept[-1], over)
            readers.append(threading.Thread(target=_drain, args=args, daemon=True))
            readers[-1].start()
    deadline = time.monotonic() + timeout
    if proc.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.write(text or "")
        with contextlib.suppress(BrokenPipeError):
            proc.stdin.close()
    for reader in readers:
        reader.join(max(0.0, deadline - time.monotonic()))
    try:
        if any(reader.is_alive() for reader in readers):
            raise subprocess.TimeoutExpired(proc.args, timeout)
        proc.wait(max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        _kill_group(proc.pid)
        proc.wait()
        raise
    if over.is_set():
        return None
    return "".join(kept[0]), "".join(kept[1])


def blank_key_listings() -> list[str]:
    """Return mounts, after ``--proc``, that leave ``KEY_LISTINGS`` empty."""
    return [
        argument
        for path in KEY_LISTINGS
        if Path(path).exists()
        for argument in ("--dev-bind", "/dev/null", path)
    ]


def masked_paths(root: Path) -> list[Path]:
    """Return host paths a sandbox hides behind empty tmpfs mounts.

    The repository, the user's home (agent logins, transcripts, other
    clones), temporary dirs (other trials), ``/run`` (the Docker socket,
    D-Bus, and other service sockets), and ``/mnt``, ``/media`` and ``/srv``
    (mounted drives and served files) are hidden. A path inside another hidden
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
        # Mounted drives and served folders hold backups and other clones.
        Path("/mnt"),
        Path("/media"),
        Path("/srv"),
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

    Where running unjailed was allowed, the first failure prints a warning to
    standard error.
    """
    bwrap = shutil.which("bwrap")
    if bwrap is not None:
        try:
            # S603: fixed argv; ``bwrap`` comes from ``shutil.which``.
            probe = subprocess.run(  # noqa: S603
                sandbox_command(bwrap, [*BASE_ARGS, "true"]),
                capture_output=True,
                timeout=PROBE_TIMEOUT_S,
                check=False,
            )
        except OSError, subprocess.TimeoutExpired:
            probe = None
        if probe is not None and probe.returncode == 0:
            return bwrap
    if os.environ.get(ALLOW_UNJAILED_ENV) == "1":
        print(
            "warning: bubblewrap cannot start here, so submitted code is NOT "
            "jailed; records say so",
            file=sys.stderr,
        )
    return None


class JailUnavailableError(ValueError):
    """Submitted code would run unjailed and the operator did not allow that."""


def require_jail() -> str | None:
    """Return ``bwrap``, or None where running unjailed was allowed.

    Call this before doing any work that ends in running submitted code.

    Returns:
        The path of ``bwrap``, or None when no jail can start and
        ``ALLOW_UNJAILED_ENV`` is ``1``.

    Raises:
        JailUnavailableError: If no jail can start and that was not allowed.

    Time complexity:
        O(1) after the first probe.

    Space complexity:
        O(1).
    """
    bwrap = bwrap_path()
    if bwrap is None and os.environ.get(ALLOW_UNJAILED_ENV) != "1":
        msg = (
            "error: bubblewrap cannot start here, so submitted code would run "
            "with your files, network and processes in reach. Install or enable "
            f"bubblewrap, or set {ALLOW_UNJAILED_ENV}=1 inside a disposable "
            "container or VM."
        )
        raise JailUnavailableError(msg)
    return bwrap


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


def _split_dotnet(shared: list[Path]) -> tuple[list[Path], list[Path]]:
    """Share ``~/.dotnet`` entry by entry.

    The .NET CLI creates first-run files in it, so inside the jail the folder
    itself must be writable (what is written there is thrown away) while what
    it holds stays read-only. A link in it is recreated as a link, because
    ``dotnet`` finds its install through one, and binding the target instead
    would also bring back whatever the link points at; a link into a hidden
    folder therefore leads nowhere. Only a link that ``shared`` names itself is
    bound, and what ``shared`` names below a link comes back where it leads.

    Args:
        shared: Paths to bring back into the jail.

    Returns:
        The paths to bind and the links to recreate: ``shared`` and no links
        when there is no ``~/.dotnet`` that can be listed.
    """
    dotnet = Path.home() / ".dotnet"
    try:
        entries = list(dotnet.iterdir())
    except OSError:
        return shared, []
    named = [path for path in shared if path != dotnet]
    links = [entry for entry in entries if entry.is_symlink() and entry not in named]
    named = [
        path.resolve() if any(link in path.parents for link in links) else path
        for path in named
    ]
    return named + [entry for entry in entries if not entry.is_symlink()], links


def _link_target(link: Path) -> str:
    """Return the text that makes a link recreated at ``link`` lead where it did.

    A relative link that leaves its folder is replaced by the place it reaches
    on the host: ``~/.dotnet`` may itself be a link, and then the same text read
    from inside the jail would reach somewhere else.
    """
    target = link.readlink()
    stays = Path(os.path.normpath(link.parent / target)).is_relative_to(link.parent)
    return str(target if target.is_absolute() or stays else link.resolve())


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
        The full argument list, or ``argv`` unchanged when no jail can start
        and running unjailed was allowed.

    Raises:
        JailUnavailableError: If no jail can start and that was not allowed.

    Time complexity:
        O(P), where P is the number of ``PATH`` entries.

    Space complexity:
        O(P).
    """
    bwrap = require_jail()
    if bwrap is None:
        return argv
    masked = masked_paths(root)
    cmd = [*BASE_ARGS, *blank_key_listings()]
    for path in masked:
        cmd += ["--tmpfs", str(path)]
    cmd += ["--perms", "0700", "--dir", RUNTIME_DIR]
    cmd += ["--setenv", "XDG_RUNTIME_DIR", RUNTIME_DIR]
    shared, links = _split_dotnet(
        [root / ".venv", Path(sys.base_prefix), *_toolchain_dirs(env), *read_only]
    )
    # Outer folders first, so a later bind never hides an earlier one.
    for path in sorted({p.absolute() for p in shared if p.exists()}):
        if any(path.is_relative_to(m) for m in masked) and path not in masked:
            cmd += ["--ro-bind", str(path.resolve()), str(path)]
    for link in links:
        if any(link.is_relative_to(m) for m in masked):
            cmd += ["--symlink", _link_target(link), str(link)]
    cmd += _scratch_caches(read_only)
    for path in writable:
        cmd += ["--bind", str(path.resolve()), str(path.resolve())]
    for device in devices or []:
        cmd += ["--dev-bind", str(device), str(device)]
    cmd += ["--chdir", str(writable[0].resolve()), "--", *limit_command(), *argv]
    return sandbox_command(bwrap, cmd)


def hide_this_process() -> None:
    """Stop same-user processes from reading this one through ``/proc``.

    Clearing the dumpable flag blocks ``/proc/<pid>/environ``, ``/proc/<pid>/fd``
    and ``ptrace``. Linux only; elsewhere it does nothing.
    """
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
