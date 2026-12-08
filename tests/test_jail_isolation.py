"""RC review: nothing one jailed run leaves behind is there for the next.

The kernel keyring is shared between processes however they are namespaced, so
both sandboxes refuse its system calls; and the submission's own tests run
where the hidden tests do not exist.
"""

from __future__ import annotations

import errno
import shutil
import struct
import subprocess
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")
jail = load_script("jail.py")
trial_driver = load_script("run-trial.py")

RUBY_TASK = REPO_ROOT / "evals" / "tasks" / "29-ruby-team-scores"

# Prints the errno of each keyring call; EPERM is 1.
KEYRING_PROBE = """\
import ctypes, platform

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
"""
REFUSED = "add 1\nrequest 1\nkeyctl 1"


def test_graded_and_measured_code_cannot_use_the_kernel_keyring(
    tmp_path: Path,
) -> None:
    (tmp_path / "probe.py").write_text(KEYRING_PROBE, encoding="utf-8")
    result = grader._run_shell_gate(
        "python3 probe.py", tmp_path, grader._build_env(REPO_ROOT)
    )
    assert result["status"] == "PASS", result["evidence"]
    assert str(result["evidence"]).strip() == REFUSED


def test_a_builder_cannot_use_the_kernel_keyring(tmp_path: Path) -> None:
    workspace, home = tmp_path / "workspace", tmp_path / "home"
    workspace.mkdir()
    home.mkdir()
    (workspace / "probe.py").write_text(KEYRING_PROBE, encoding="utf-8")
    bwrap = shutil.which("bwrap")
    assert bwrap is not None, "the sandbox needs bubblewrap"
    command = trial_driver.build_bwrap_sandbox_cmd(
        bwrap,
        ["python3", "probe.py"],
        root=REPO_ROOT,
        workspace=workspace,
        sandbox_home=home,
        writable_files=[],
        read_only_files=[],
        read_only_mounts=[],
    )
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert done.stdout.strip() == REFUSED, done.stderr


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
        ("x86_64", 0xC000003E, 0, (248, 249, 250, 0x40000000 | 250)),
        ("aarch64", 0xC00000B7, 63, (217, 218, 219)),
    ],
)
def test_the_keyring_filter_refuses_only_what_it_should(
    machine: str, arch: int, read: int, refused: tuple[int, ...]
) -> None:
    program = jail.keyring_filter(machine)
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
