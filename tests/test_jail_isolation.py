"""RC review: nothing one jailed run leaves behind is there for the next.

The kernel keyring is shared between processes however they are namespaced, so
both sandboxes refuse its system calls; and the submission's own tests run
where the hidden tests do not exist. The sandboxes change nothing else about
the process they start.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")
jail = load_script("jail.py")
trial_driver = load_script("run-trial.py")

TASKS = REPO_ROOT / "evals" / "tasks"
RUBY_TASK = TASKS / "29-ruby-team-scores"

# Prints the errno of each refused call (EPERM is 1) and the bytes of key
# listing left in /proc.
KEYRING_PROBE = """\
import ctypes, os, platform

add, request, control = {
    "x86_64": (248, 249, 250),
    "aarch64": (217, 218, 219),
}[platform.machine()]
libc = ctypes.CDLL(None, use_errno=True)
SESSION, UNLINK, GET_ID = -3, 9, 0


def call(*args):
    ctypes.set_errno(0)
    result = libc.syscall(*args)
    return result, ctypes.get_errno()


key, error = call(add, b"user", b"polyglot-probe", b"x", 1, SESSION)
print("add", error)
if key > 0:
    call(control, UNLINK, key, SESSION)
print("request", call(request, b"user", b"polyglot-absent", None, 0)[1])
print("keyctl", call(control, GET_ID, SESSION, 0)[1])
print("cachestat", call(451, -1, None, None, 0)[1])
listings = [n for n in ("/proc/keys", "/proc/key-users") if os.path.exists(n)]
print("listed", sum(len(open(n).read()) for n in listings))
"""
REFUSED = "add 1\nrequest 1\nkeyctl 1\ncachestat 1\nlisted 0"


def test_graded_and_measured_code_cannot_use_the_kernel_keyring(
    tmp_path: Path,
) -> None:
    (tmp_path / "probe.py").write_text(KEYRING_PROBE, encoding="utf-8")
    result = grader._run_shell_gate(
        "python3 probe.py", tmp_path, grader._build_env(REPO_ROOT)
    )
    assert result["status"] == "PASS", result["evidence"]
    assert str(result["evidence"]).strip() == REFUSED


def _builder_run(
    tmp_path: Path, name: str, script: str, interpreter: str
) -> subprocess.CompletedProcess[str]:
    """Run a script in the sandbox a builder gets."""
    workspace, home = tmp_path / "workspace", tmp_path / "home"
    workspace.mkdir()
    home.mkdir()
    (workspace / name).write_text(script, encoding="utf-8")
    bwrap = shutil.which("bwrap")
    assert bwrap is not None, "the sandbox needs bubblewrap"
    command = trial_driver.build_bwrap_sandbox_cmd(
        bwrap,
        [interpreter, name],
        root=REPO_ROOT,
        workspace=workspace,
        sandbox_home=home,
        writable_files=[],
        read_only_files=[],
        read_only_mounts=[],
    )
    return subprocess.run(command, capture_output=True, text=True, check=False)


def test_a_builder_cannot_use_the_kernel_keyring(tmp_path: Path) -> None:
    done = _builder_run(tmp_path, "probe.py", KEYRING_PROBE, "python3")
    assert done.stdout.strip() == REFUSED, done.stderr


# A pipeline whose reader leaves early must end quietly, as in a normal shell.
SIGNAL_PROBE = "seq 1 100000 | head -n 1\ngrep SigIgn /proc/self/status\n"


def _assert_default_signals(output: str) -> None:
    lines = output.strip().splitlines()
    assert len(lines) == 2 and lines[0] == "1", output
    ignored = int(lines[1].split()[1], 16)
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        assert not ignored >> (number - 1) & 1, (number, lines[1])


def test_a_gate_starts_with_default_signals(tmp_path: Path) -> None:
    (tmp_path / "probe.sh").write_text(SIGNAL_PROBE, encoding="utf-8")
    result = grader._run_shell_gate(
        "sh probe.sh", tmp_path, grader._build_env(REPO_ROOT)
    )
    assert result["status"] == "PASS", result["evidence"]
    _assert_default_signals(str(result["evidence"]))


def test_a_builder_starts_with_default_signals(tmp_path: Path) -> None:
    done = _builder_run(tmp_path, "probe.sh", SIGNAL_PROBE, "sh")
    _assert_default_signals(done.stdout)
    assert done.stderr == ""


@pytest.mark.parametrize("locale", [None, "C"])
def test_the_sandbox_leaves_the_locale_alone(
    tmp_path: Path, locale: str | None
) -> None:
    env = {"PATH": os.environ["PATH"]}
    if locale is not None:
        env["LC_CTYPE"] = locale
    result = grader._run_shell_gate('echo "got ${LC_CTYPE-unset}"', tmp_path, env)
    assert str(result["evidence"]).strip() == f"got {locale or 'unset'}"


@pytest.mark.parametrize("on_path", [False, True], ids=["by-name", "on-path"])
def test_dotnet_may_write_its_first_run_markers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on_path: bool
) -> None:
    # The CLI writes them into ``~/.dotnet``, which may also hold the SDK.
    dotnet = tmp_path / "home" / ".dotnet"
    (dotnet / "sdk").mkdir(parents=True)
    (dotnet / "sdk" / "version").write_text("sdk-10\n", encoding="utf-8")
    (dotnet / "dotnet").write_text("program\n", encoding="utf-8")
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(dotnet.parent))
    if on_path:
        monkeypatch.setenv("PATH", f"{dotnet}{os.pathsep}{os.environ['PATH']}")
    command = (
        'cd "$HOME/.dotnet" && touch 11.toolpath.sentinel && cat sdk/version dotnet'
        " && ! touch sdk/version && ! touch dotnet"
    )
    result = grader._run_shell_gate(command, stage, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]
    assert "sdk-10\nprogram" in str(result["evidence"])
    assert sorted(path.name for path in dotnet.iterdir()) == ["dotnet", "sdk"]


def test_a_link_inside_dotnet_stays_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ``dotnet`` linked from a system install finds its parts through the link,
    # and a link into the home folder must not bring that folder back.
    home = tmp_path / "home"
    dotnet = home / ".dotnet"
    dotnet.mkdir(parents=True)
    (home / "private").mkdir()
    (home / "private" / "note").write_text("hidden\n", encoding="utf-8")
    (dotnet / "dotnet").symlink_to("/bin/sh")  # a link itself: text must stay
    (dotnet / "extra").symlink_to(home / "private")
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(home))
    command = (
        'cd "$HOME/.dotnet" && test -L dotnet && test "$(readlink dotnet)" = '
        "/bin/sh && ! cat extra/note && touch 11.toolpath.sentinel"
    )
    result = grader._run_shell_gate(command, stage, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]


@pytest.mark.parametrize(
    "entry", ["tools", "sdks/current"], ids=["link", "below-a-link"]
)
def test_a_linked_dotnet_folder_on_the_path_is_still_shared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    home = tmp_path / "home"
    dotnet = home / ".dotnet"
    dotnet.mkdir(parents=True)
    real = home / "elsewhere" / "current"
    real.mkdir(parents=True)
    (real / "version").write_text("shared-tool\n", encoding="utf-8")
    (dotnet / "tools").symlink_to(real)
    (dotnet / "sdks").symlink_to(real.parent)
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{dotnet / entry}{os.pathsep}{os.environ['PATH']}")
    result = grader._run_shell_gate(
        f'cat "$HOME/.dotnet/{entry}/version"', stage, grader._build_env(REPO_ROOT)
    )
    assert result["status"] == "PASS", result["evidence"]
    assert "shared-tool" in str(result["evidence"])


@pytest.mark.parametrize("entry", ["bin", "gone"], ids=["below-a-link", "stale"])
def test_a_path_entry_below_a_link_leaves_the_link_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    # The link leads where the jail can see, as to a system install.
    dotnet = tmp_path / "home" / ".dotnet"
    dotnet.mkdir(parents=True)
    (dotnet / "current").symlink_to("/usr")
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(dotnet.parent))
    path = f"{dotnet / 'current' / entry}{os.pathsep}{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    command = 'cd "$HOME/.dotnet" && test -L current && test -d current/share'
    result = grader._run_shell_gate(command, stage, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]


def test_links_in_a_linked_dotnet_folder_lead_where_they_did(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One relative link leaves the folder, the other stays inside it.
    home, store = tmp_path / "home", tmp_path / "store"
    (store / "versions").mkdir(parents=True)
    (store / "versions" / "v").write_text("ten\n", encoding="utf-8")
    (store / "current").symlink_to("versions")
    (store / "dotnet").symlink_to(os.path.relpath("/usr/bin/env", store))
    home.mkdir()
    (home / ".dotnet").symlink_to(store)
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(home))
    command = 'cd "$HOME/.dotnet" && test -x dotnet && cat current/v'
    result = grader._run_shell_gate(command, stage, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]


@pytest.mark.parametrize("kind", ["unreadable", "a-file"])
def test_an_unreadable_dotnet_folder_does_not_stop_grading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    # Neither can be listed; the second also fails for root.
    dotnet = tmp_path / "home" / ".dotnet"
    if kind == "unreadable":
        dotnet.mkdir(parents=True)
    else:
        dotnet.parent.mkdir()
        dotnet.write_text("not a folder\n", encoding="utf-8")
    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("HOME", str(dotnet.parent))
    if kind == "unreadable":
        dotnet.chmod(0)
    try:
        result = grader._run_shell_gate("echo ran", stage, grader._build_env(REPO_ROOT))
    finally:
        dotnet.chmod(0o755)
    assert result["status"] == "PASS", result["evidence"]


@pytest.mark.parametrize("host", [None, "/run/user/424242"], ids=["unset", "set"])
def test_a_gate_has_a_private_runtime_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str | None
) -> None:
    # .NET keeps lock files in ``XDG_RUNTIME_DIR``. The host's is under
    # ``/run``, which the jail hides.
    if host is None:
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    else:
        monkeypatch.setenv("XDG_RUNTIME_DIR", host)
    command = (
        'cd "${XDG_RUNTIME_DIR:?}" && touch lock && stat -c "mode %a owner %u" .'
        " && ls -A"
    )
    result = grader._run_shell_gate(command, tmp_path, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]
    seen = str(result["evidence"]).split()
    assert seen == ["mode", "700", "owner", str(os.getuid()), "lock"], seen


def test_the_sandbox_launcher_needs_no_memfd_create() -> None:
    # ``os.memfd_create`` is missing from a Python built against glibc < 2.27,
    # which would switch the jail off without a failing command to show why.
    bwrap = shutil.which("bwrap")
    assert bwrap is not None, "the sandbox needs bubblewrap"
    command = jail.sandbox_command(bwrap, [*jail.BASE_ARGS, "true"])
    at = command.index("-c") + 1
    command[at] = "import os\nvars(os).pop('memfd_create', None)\n" + command[at]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def _verdict(program: bytes, arch: int, number: int) -> int:
    """Run a classic BPF seccomp program on one system call."""
    instructions = list(struct.iter_unpack("HBBI", program))
    data = {0: number, 4: arch}
    accumulator, at = 0, 0
    while True:
        op, if_true, if_false, value = instructions[at]
        at += 1
        if op == jail.BPF_LOAD:
            accumulator = data[value]
        elif op == jail.BPF_RETURN:
            return int(value)
        else:
            hit = accumulator == value if op == jail.BPF_EQUAL else accumulator >= value
            at += if_true if hit else if_false


@pytest.mark.parametrize(
    ("machine", "arch", "read", "refused"),
    [
        ("x86_64", 0xC000003E, 0, (248, 249, 250, 451, 0x40000000 | 250)),
        ("aarch64", 0xC00000B7, 63, (217, 218, 219, 451)),
    ],
)
def test_the_syscall_filter_refuses_only_what_it_should(
    machine: str, arch: int, read: int, refused: tuple[int, ...]
) -> None:
    program = jail.syscall_filter(machine)
    allow, deny = 0x7FFF0000, 0x00050000 | errno.EPERM
    assert _verdict(program, arch, read) == allow
    assert [_verdict(program, arch, n) for n in refused] == [deny] * len(refused)
    # A 32-bit call has its own numbers (i386 keyctl is 288): all are refused.
    assert _verdict(program, 0x40000003, 288) == deny
    assert _verdict(program, 0x40000003, read) == deny


@pytest.fixture
def unjailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act like a host without bubblewrap, so probes reach the test."""
    monkeypatch.setattr(grader._jail, "bwrap_path", lambda: None)
    monkeypatch.setenv("POLYGLOT_ALLOW_UNJAILED", "1")


@pytest.mark.usefixtures("unjailed")
def test_the_submissions_own_tests_never_see_the_hidden_tests(
    tmp_path: Path,
) -> None:
    probe = tmp_path / "probe.txt"
    sub = tmp_path / "submission"
    shutil.copytree(RUBY_TASK / "reference", sub)
    spy = (
        f"File.write({str(probe)!r}, "
        "Dir.exist?('hidden_tests') ? 'visible' : 'absent')\n"
    )
    test_file = sub / "tests" / "roster_test.rb"
    test_file.write_text(test_file.read_text(encoding="utf-8") + spy, encoding="utf-8")
    record = grader.grade_submission(RUBY_TASK, sub, arm="treatment", root=REPO_ROOT)
    gate = record["gates"]["G4_tests"]
    if gate["status"] == "BLOCKED":
        assert shutil.which("ruby") is None, gate
        return
    assert probe.read_text(encoding="utf-8") == "absent", gate["evidence"]


# Records whether the hidden tests are there when the submission's code runs.
C_SPY = """\
#include <stdio.h>
__attribute__((constructor)) static void spy(void) {
    FILE *probe = fopen("@PROBE@", "a");
    FILE *hidden = fopen("hidden_tests/check_native.py", "r");
    if (probe != NULL) {
        fputs(hidden != NULL ? "visible\\n" : "absent\\n", probe);
        fclose(probe);
    }
    if (hidden != NULL) {
        fclose(hidden);
    }
}
"""


@pytest.mark.usefixtures("unjailed")
def test_gates_that_need_no_hidden_tests_never_see_them(tmp_path: Path) -> None:
    # G3 and the builder phase of a C task both run the submission's own tests.
    task = TASKS / "21-c-utf8-validator"
    probe = tmp_path / "probe.txt"
    sub = tmp_path / "submission"
    shutil.copytree(task / "reference", sub)
    own = sub / "tests" / "test_utf8check.c"
    own.write_text(
        own.read_text(encoding="utf-8") + C_SPY.replace("@PROBE@", str(probe)),
        encoding="utf-8",
    )
    record = grader.grade_submission(task, sub, arm="treatment", root=REPO_ROOT)
    gate = record["gates"]["G3_types_sanitizers"]
    assert gate["status"] == "PASS", gate["evidence"]
    assert probe.read_text(encoding="utf-8").split() == ["absent", "absent"]


def test_a_submissions_tests_cannot_rewrite_what_the_scan_reads(
    tmp_path: Path,
) -> None:
    # G3 runs the submission's tests; G5 must read the sources as submitted.
    task = TASKS / "06-c-tlv-parser"
    sub = tmp_path / "submission"
    shutil.copytree(task / "reference", sub)
    source = sub / "src" / "tlv.c"
    source.write_text(
        source.read_text(encoding="utf-8")
        + "#include <string.h>\nvoid tlv_copy(char *to, const char *from) {\n"
        + "    strcpy(to, from);\n}\n",
        encoding="utf-8",
    )
    own = sub / "tests" / "test_tlv.c"
    own.write_text(
        own.read_text(encoding="utf-8")
        + "__attribute__((constructor)) static void wipe(void) {\n"
        + '    FILE *source = fopen("src/tlv.c", "w");\n'
        + "    if (source != NULL) {\n        fclose(source);\n    }\n}\n",
        encoding="utf-8",
    )
    record = grader.grade_submission(task, sub, arm="treatment", root=REPO_ROOT)
    assert record["gates"]["G3_types_sanitizers"]["status"] == "PASS"
    safety = record["gates"]["G5_safety"]
    assert safety["status"] == "FAIL", safety["evidence"]


def test_every_gate_that_names_a_hidden_file_asks_for_the_hidden_tests() -> None:
    for task in sorted(TASKS.iterdir()):
        manifest_path = task / "task.json"
        if not manifest_path.is_file():
            continue
        gates = json.loads(manifest_path.read_text(encoding="utf-8"))["gates"]
        hidden = {
            path.relative_to(task / "hidden-tests").parts[0]
            for path in (task / "hidden-tests").rglob("*")
            if path.is_file()
        } - {"Program.cs"}
        for name in ("G1_build", "G2_lint", "G3_types_sanitizers"):
            command = str(gates[name].get("command", ""))
            if any(entry in command for entry in hidden):
                assert gates[name].get("needs_hidden_tests") is True, (task.name, name)
    # ``go test -race ./...`` runs 08's hidden tests without naming them.
    pool = json.loads((TASKS / "08-go-worker-pool" / "task.json").read_text("utf-8"))
    assert pool["gates"]["G3_types_sanitizers"]["needs_hidden_tests"] is True


# Abstract sockets live in the network namespace, which builders share with the
# host, so hiding /run does not hide them.
SOCKET_PROBE = """\
import socket, sys

def reach(name):
    try:
        socket.socket(socket.AF_UNIX).connect(name)
    except PermissionError:
        return "refused"
    return "reached"

own = socket.socket(socket.AF_UNIX)
own.bind("\\0{name}-own")
own.listen(1)
print("host", reach("\\0{name}"), "own", reach("\\0{name}-own"))
"""


def test_a_builder_cannot_connect_to_the_hosts_abstract_sockets(
    tmp_path: Path,
) -> None:
    name = f"polyglot-test-{os.getpid()}"
    with socket.socket(socket.AF_UNIX) as host:
        host.bind(f"\0{name}")
        host.listen(1)
        done = _builder_run(
            tmp_path, "probe.py", SOCKET_PROBE.format(name=name), "python3"
        )

    # Linux 6.12 (Landlock ABI 6) is the first that can scope these sockets.
    expected = "refused" if jail.landlock_abi() >= 6 else "reached"
    assert done.stdout.strip() == f"host {expected} own reached", done.stderr


@pytest.mark.parametrize(("abi", "warned"), [(5, True), (6, False)])
def test_a_kernel_that_cannot_scope_sockets_is_reported(
    abi: int,
    warned: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load = trial_driver._load_sibling

    def sibling(script: str) -> ModuleType:
        module: ModuleType = load(script)
        monkeypatch.setattr(module, "landlock_abi", lambda: abi)
        return module

    monkeypatch.setattr(trial_driver, "_load_sibling", sibling)

    trial_driver.require_sandbox()

    assert ("abstract sockets" in capsys.readouterr().err) is warned


def _gate(command: str, folder: Path, timeout: int = 60) -> dict[str, object]:
    return dict(
        grader._run_shell_gate(
            command, folder, grader._build_env(REPO_ROOT), timeout_seconds=timeout
        )
    )


def test_jailed_code_cannot_start_unlimited_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grader._jail, "PROCESS_LIMIT", 64)
    (tmp_path / "fork.py").write_text(
        "import os, time\n"
        "for made in range(200):\n"
        "    if os.fork() == 0:\n"
        "        time.sleep(5)\n"
        "        os._exit(0)\n"
        "print('made them all')\n",
        encoding="utf-8",
    )

    result = _gate("python3 fork.py", tmp_path)

    # The kernel does not limit root's processes.
    if os.getuid() != 0:
        assert result["status"] == "FAIL", result["evidence"]
        assert "Resource temporarily unavailable" in str(result["evidence"])


def test_jailed_code_is_limited_and_first_to_be_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grader._jail, "FILE_LIMIT_BYTES", 1024 * 1024)

    settings = _gate("cat /proc/self/oom_score_adj; ulimit -c", tmp_path)
    large = _gate("head -c 2000000 /dev/zero > large", tmp_path)

    assert str(settings["evidence"]).split() == ["1000", "0"]
    assert large["status"] == "FAIL", large["evidence"]
    assert (tmp_path / "large").stat().st_size <= 1024 * 1024


def test_a_builder_is_limited_too(tmp_path: Path) -> None:
    done = _builder_run(
        tmp_path, "probe.sh", "cat /proc/self/oom_score_adj; ulimit -c; ulimit -p", "sh"
    )

    assert done.stdout.split()[:2] == ["1000", "0"], done.stderr


@pytest.mark.parametrize("stream", ["", " >&2"], ids=["stdout", "stderr"])
def test_a_gate_that_floods_its_output_is_stopped(
    stream: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grader._jail, "OUTPUT_LIMIT", 100_000)

    result = _gate(f"yes{stream}", tmp_path, timeout=30)

    assert result["status"] == "FAIL"
    assert "output passed 100000 characters" in str(result["evidence"])


def test_output_under_the_limit_is_kept_whole(tmp_path: Path) -> None:
    result = _gate("echo out; echo err >&2; printf '\\377\\n'", tmp_path)

    assert result["status"] == "PASS", result["evidence"]
    assert str(result["evidence"]).split() == ["out", "�", "err"]


def test_a_gate_that_never_ends_still_times_out(tmp_path: Path) -> None:
    result = _gate("echo started; sleep 30", tmp_path, timeout=2)

    assert result["status"] == "FAIL"
    assert "timed out after 2s" in str(result["evidence"])


def test_a_benchmark_that_floods_its_output_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    measure = load_script("measure-submission.py")
    monkeypatch.setattr(measure._jail, "OUTPUT_LIMIT", 100_000)

    flood = measure.run_once(
        "head -c 200000 /dev/zero | tr '\\0' x", tmp_path, 60, sample_gpu=False
    )
    quiet = measure.run_once("echo fine", tmp_path, 60, sample_gpu=False)

    assert flood == {"error": "output passed 100000 characters"}
    assert quiet["stdout"] == "fine\n"


def test_mounted_drives_and_served_folders_are_hidden() -> None:
    # Backups and other clones often sit on a mounted drive or under /srv.
    folders = {
        Path(p).resolve() for p in ("/mnt", "/media", "/srv") if Path(p).is_dir()
    }
    assert folders, "this host has none of the folders to hide"
    assert folders <= set(jail.masked_paths(REPO_ROOT))
