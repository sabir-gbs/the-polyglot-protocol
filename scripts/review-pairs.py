"""Blind dual-auditor review and judge for protocol uplift benchmark pairs.

For each pair in a run directory (one ``baseline`` and one ``treatment``
submission of the same task and seed), this script:

1. blinds the pair into folders ``A/`` and ``B/`` with ``blind_pair`` from
   ``scripts/blind-pair.py`` (the arm mapping stays in a sealed file). The
   default ``--strip-mode code-only`` also removes both sides' own test
   files, notes, comments, and docstrings, which gave the arm away in the
   pilot; ``--strip-mode standard`` keeps them. Stripped copies are graded
   again, and a pair whose behaviour changed is shown in ``standard`` mode;
2. runs both auditors in parallel, each in its own private copy of the blinded
   folders, with a prompt that holds the task, both sides' gate results,
   edge-case counts, and measurements, labelled ``A`` and ``B`` only. The
   prompt and answer files live in a fresh temp folder during the call and
   are copied under the run directory afterwards, so the run directory's path
   (next to the sealed mappings) never reaches a reviewer's arguments, working
   directory, environment, or prompt;
3. runs the judge on both auditor reviews;
4. parses every answer against its line contract, retries a broken answer
   once, and records the result in ``reviews.jsonl`` (``OK``, ``INVALID``,
   ``ERROR``, or ``LAUNCH_ERROR``); raw answers go under ``reviews/``;
5. appends the cost of every model call to ``spend.jsonl`` and refuses a
   call unless the campaign total, plus a hold of ``--unknown-call-usd`` for
   each call still running and for this one, stays within ``--budget-usd``
   (so the two parallel auditors cannot both pass the cap). Every started
   call is charged, even if saving its output fails or it is interrupted.
   The campaign
   total (``scripts/uplift-spend.py``) covers builder spend in the records,
   crashed trials, and review spend, over this run directory and every
   ``--budget-run-dirs`` directory (each must exist), so builds and reviews
   share one cap. A call whose
   cost cannot be determined (timeout, unparsed output) is charged
   ``--unknown-call-usd`` (estimated). Codex reports tokens only, so its
   per-Mtok prices are required outside ``--dry-run``.

A pair is skipped (never blinded or reviewed) when either arm's record is
``BLOCKED`` or the two records disagree on ``task_id`` or ``model_id``.

A pair whose blinded copies still reveal their arm (protocol markers that
``blind_pair`` reported, or a ``CLAUDE.md`` or ``SKILL.md`` at any depth) is
never sent to a reviewer: it gets one ``LEAK`` record with the leak lists.
The judge never sees the auditors' ``GUESS`` lines.

The contracts are defined in ``evals/review/auditor-prompt.md`` and
``evals/review/judge-prompt.md``. Reviewer commands and models come from the
profile (``profiles/uplift-benchmark.md``); the judge uses the profile's
``orchestrator`` role.

A reviewer CLI that fails before it reaches a model (a non-zero exit with no
JSON output, as for a missing binary, or with zero tokens and zero cost, as
when it is not logged in) is charged $0.00, recorded as ``LAUNCH_ERROR``, and stops
the run at once: every later call would fail the same way.

A rerun reuses finished reviews from ``reviews.jsonl``, so a run stopped at the
budget cap can resume after the cap is raised. A review is reused only while
the blinded files it saw are unchanged (``blind_id``). ``LAUNCH_ERROR`` reviews
are not reused: a rerun retries them.

Exit codes: 0 done, 1 some reviews invalid or failed, 2 bad input,
3 budget reached, 4 a reviewer CLI could not start or log in.
"""

# No ``from __future__ import annotations``: Python 3.14 already defers
# annotations, and string annotations make ``dataclass`` look this module up
# in ``sys.modules``, which fails when tests load the script by file path.
import argparse
import contextlib
import glob
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from threading import Lock
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = ROOT / "profiles" / "uplift-benchmark.md"
DEFAULT_TASKS_DIR = ROOT / "evals" / "tasks"
TEMPLATE_DIR = ROOT / "evals" / "review"

CRITERIA: tuple[str, ...] = (
    "correctness",
    "edge_cases",
    "errors",
    "performance",
    "memory",
    "safety",
    "clarity",
    "tests",
    "scope",
    "maintainability",
)
SIDES: tuple[str, ...] = ("A", "B")
ARMS: tuple[str, ...] = ("baseline", "treatment")
AUDITOR_ROLES: tuple[str, ...] = ("auditor_a", "auditor_b")
JUDGE_ROLE = "judge"
# The judge is the profile's orchestrator; the auditors keep their own names.
PROFILE_ROLE_FOR: dict[str, str] = {
    "auditor_a": "auditor_a",
    "auditor_b": "auditor_b",
    JUDGE_ROLE: "orchestrator",
}
MAX_ATTEMPTS = 2
MAX_INSIGHTS = 10
MAX_GATE_EVIDENCE_CHARS = 1500
# Charged to the spend ledger for a call whose cost cannot be determined.
DEFAULT_UNKNOWN_CALL_USD = 3.00
LAUNCH_ERROR = "LAUNCH_ERROR"
# Spend totals are float sums; this keeps 49.9 + 0.1 counting as 50.0.
BUDGET_EPSILON = 1e-9

# A line that looks like a contract line must parse exactly, so a broken
# contract is never read as a shorter valid one. As in ``score-audit-gate.py``
# that means a keyword after only marks or a list number ("**SCORE A ...**"),
# or, after any prefix ("Auditor A: FINDING HIGH ..."), a keyword followed by
# its value in capitals. "My finding is high" is prose and stays ignored.
_LEAD = r"^(?:[\W_]|\d+[.)])*"
_GAP = r"(?:<[^<>\n]*>|[\W\d_])*"
_SEVERITY = r"(?:CRITICAL|HIGH|MEDIUM|LOW)"
AUDITOR_KEYWORD_RE = re.compile(
    rf"{_LEAD}(?:SCORE|FINDING|GUESS)\b"
    rf"|(?<![A-Za-z])(?i:finding)(?![A-Za-z]){_GAP}{_SEVERITY}\b"
    r"|(?<![A-Za-z])SCORE[\W_]+[AB][\W_]+\w+[\W_]*:\s*\d"
    r"|(?<![A-Za-z])GUESS[\W_]+[AB][\W_]+\d"
)
JUDGE_KEYWORD_RE = re.compile(
    rf"{_LEAD}(?:JUDGED|INSIGHT)\b"
    rf"|(?<![A-Za-z])(?i:judged)(?![A-Za-z]){_GAP}(?:{_SEVERITY}|NONE)\b"
    r"|(?<![A-Za-z])INSIGHT[\W_]+\d+\s*::"
)
SCORE_RE = re.compile(r"^SCORE (?P<side>A|B) (?P<criterion>\S+): (?P<value>\d+)$")
FINDING_RE = re.compile(
    r"^FINDING (?P<severity>CRITICAL|HIGH|MEDIUM|LOW) (?P<side>A|B) "
    r"(?P<location>\S+:\d+) (?P<evidence>test:\S+|measure:\S+|code) "
    r":: (?P<description>\S.*)$"
)
GUESS_RE = re.compile(r"^GUESS (?P<side>A|B) (?P<confidence>\d+)$")
JUDGED_RE = re.compile(
    r"^JUDGED (?P<severity>CRITICAL|HIGH|MEDIUM|LOW) (?P<side>A|B) "
    r"(?P<location>\S+:\d+) (?P<agreement>agreed|sol-only|opus-only) "
    r":: (?P<description>\S.*)$"
)
# The judge's explicit "no merged finding" line; it must be the only JUDGED line.
JUDGED_NONE = "JUDGED NONE"
INSIGHT_RE = re.compile(r"^INSIGHT (?P<rank>\d+) :: (?P<text>\S.*)$")
# Arm names and the protocol's name must never reach a reviewer. In machine
# output (gate evidence, measurement errors) every occurrence goes. In prose
# (the task prompt, an auditor's answer) the protocol name always goes, but an
# arm name only where it identifies an arm: in a path or identifier
# (".../treatment/a.py", "baseline-retry"), as an "arm" value, or as "the
# treatment arm". "Inconsistent treatment of CRLF" stays as written.
_ARM = r"(?:baseline|treatment)"
ARM_WORD_RE = re.compile(rf"polyglot|{_ARM}", re.IGNORECASE)
ARM_REFERENCE_RE = re.compile(
    r"polyglot"
    rf"|(?<=[/\\_-]){_ARM}"
    rf"|{_ARM}(?=[/\\]|[_-]\w|[ \t]+(?:arm|workspace)\b)"
    rf"""|(?:(?<=\barm=)|(?<=\barm )|(?<=\barm: )|(?<="arm": ")){_ARM}""",
    re.IGNORECASE,
)
REDACTED = "[redacted]"
# Instruction files a reviewer CLI may load on its own (Claude Code reads a
# nested CLAUDE.md); a blinded side holding one is refused as a leak.
INSTRUCTION_FILE_NAMES: frozenset[str] = frozenset({"claude.md", "skill.md"})
STRIP_MODES: tuple[str, ...] = ("standard", "code-only")
DEFAULT_STRIP_MODE = "code-only"
# Told to every reviewer of a code-only pair; the report drops ``tests`` scores.
CODE_ONLY_NOTE = (
    "Both versions were prepared the same way before you saw them: their own "
    "test files, comments, and docstrings were removed, and Python files were "
    "re-printed from their syntax tree. Judge the code that remains. Score "
    "`tests` 0 for both versions: that criterion is not reported in this mode."
)
# Environment variables a reviewer never needs and that can hold a caller's
# own working folder.
DROPPED_ENV: frozenset[str] = frozenset({"OLDPWD"})
# Words of a profile command, with shell quotes dropped (for uses_codex).
COMMAND_WORD_RE = re.compile(r"[^\s'\"]+")
SAFE_PAIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")

BlindFn = Callable[..., dict[str, object]]
Record = dict[str, object]
# (task_dir, pair, blind_dir, sealed mapping) -> where stripping changed behaviour
VerifyFn = Callable[[Path, "Pair", Path, dict[str, object]], list[str]]
MAPPING_NAME = "sealed-mapping.json"


class ContractError(ValueError):
    """Raised when a reviewer answer breaks its line contract."""


class BudgetReachedError(RuntimeError):
    """Raised before a model call when the spend ledger has reached the cap."""


class ReviewLaunchError(RuntimeError):
    """A reviewer CLI failed before reaching a model; the run stops."""


@dataclass(frozen=True)
class AuditorResult:
    """A parsed auditor answer: rubric scores, findings, and the arm guess."""

    scores: dict[str, dict[str, int]]
    findings: list[dict[str, str]]
    guess: dict[str, object]


@dataclass(frozen=True)
class JudgeResult:
    """A parsed judge answer: merged findings and ranked insights."""

    judged: list[dict[str, str]]
    insights: list[dict[str, object]]


@dataclass(frozen=True)
class RoleSpec:
    """The harness command and model that play one review role."""

    role: str
    harness: str
    model: str
    command: str


@dataclass(frozen=True)
class CallUsage:
    """Cost and token use of one model call; ``cost_usd`` is None if unknown."""

    cost_usd: float | None
    tokens: dict[str, int] | None
    estimated: bool


@dataclass
class CallTracker:
    """Set by ``run_harness`` once the reviewer process has started."""

    started: bool = False


class RunningCalls:
    """Reviewer processes in flight, so an interrupt can stop all of them.

    Ctrl-C reaches only the main thread, and each reviewer runs in its own
    session, so nothing else would stop a call made from a worker thread.
    """

    def __init__(self) -> None:
        """Start with nothing running."""
        self._lock = Lock()
        self._groups: set[int] = set()
        self.stopped = False

    def add(self, pid: int) -> None:
        """Track a started reviewer; kill it at once if the run was stopped."""
        with self._lock:
            self._groups.add(pid)
            if self.stopped:
                _kill_group(pid)

    def discard(self, pid: int) -> None:
        """Forget a reviewer that has exited."""
        with self._lock:
            self._groups.discard(pid)

    def stop(self) -> None:
        """Kill every tracked reviewer and refuse later ones."""
        with self._lock:
            self.stopped = True
            for pid in self._groups:
                _kill_group(pid)


class ReviewStoppedError(RuntimeError):
    """A review was cut short because the run was interrupted."""


def _kill_group(pid: int) -> None:
    """Kill a reviewer's whole process group, if it still exists."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def _free_call() -> CallUsage:
    """Return the usage of a call that never reached a model: $0.00, no tokens."""
    return CallUsage(0.0, {"input": 0, "output": 0}, estimated=False)


@dataclass(frozen=True)
class CallResult:
    """Answer text, usage, and error (None on a clean exit) of one call.

    ``launch_error`` is True when the CLI never reached a model (see
    ``is_launch_failure``); such a call is free.
    """

    text: str
    usage: CallUsage
    error: str | None
    launch_error: bool = False


@dataclass(frozen=True)
class Pair:
    """One task and seed with a record and a kept workspace for both arms."""

    task_id: str
    pair_id: str
    seed: int | None
    records: dict[str, Record]
    workspaces: dict[str, Path]
    model_id: str = ""  # the builder, not a reviewer
    # True when this model's old, model-less folders and rows are its own.
    owns_legacy: bool = True

    @property
    def label(self) -> str:
        """Name the pair in messages: ``pair_id [builder model]``."""
        return f"{self.pair_id} [{self.model_id}]"


# --------------------------------------------------------------------------- #
# Contract parsing
# --------------------------------------------------------------------------- #


def is_guess_contract_line(line: str) -> bool:
    """Return True when ``parse_auditor_output`` reads ``line`` as a GUESS line.

    This is the parser's own test (contract keyword after stripping, then a
    ``GUESS `` prefix), shared so the judge-prompt filter cannot drift from it.
    A FINDING whose description holds the word GUESS is not a GUESS line.
    """
    stripped = line.strip()
    return bool(AUDITOR_KEYWORD_RE.search(stripped)) and stripped.startswith("GUESS ")


def _contract_lines(text: str, keyword_re: re.Pattern[str]) -> Iterator[str]:
    """Yield stripped lines that look like contract lines."""
    for raw in text.splitlines():
        line = raw.strip()
        if keyword_re.search(line):
            yield line


def _parse_score(line: str, scores: dict[str, dict[str, int]]) -> None:
    """Add one ``SCORE`` line to ``scores`` or raise ``ContractError``."""
    match = SCORE_RE.match(line)
    if match is None:
        msg = f"malformed SCORE line: {line!r}"
        raise ContractError(msg)
    side, criterion = match["side"], match["criterion"]
    value = int(match["value"])
    if criterion not in CRITERIA:
        msg = f"unknown criterion {criterion!r} in: {line!r}"
        raise ContractError(msg)
    if not 0 <= value <= 10:
        msg = f"score out of range 0-10: {line!r}"
        raise ContractError(msg)
    if criterion in scores[side]:
        msg = f"duplicate score for {side} {criterion}: {line!r}"
        raise ContractError(msg)
    scores[side][criterion] = value


def _parse_finding(line: str) -> dict[str, str]:
    """Return one ``FINDING`` line as a dict or raise ``ContractError``."""
    match = FINDING_RE.match(line)
    if match is None:
        msg = f"malformed FINDING line: {line!r}"
        raise ContractError(msg)
    return {
        key: match[key]
        for key in ("severity", "side", "location", "evidence", "description")
    }


def _parse_guess(line: str) -> dict[str, object]:
    """Return one ``GUESS`` line as a dict or raise ``ContractError``."""
    match = GUESS_RE.match(line)
    if match is None:
        msg = f"malformed GUESS line: {line!r}"
        raise ContractError(msg)
    confidence = int(match["confidence"])
    if not 0 <= confidence <= 100:
        msg = f"guess confidence out of range 0-100: {line!r}"
        raise ContractError(msg)
    return {"side": match["side"], "confidence": confidence}


def parse_auditor_output(text: str) -> AuditorResult:
    """Parse an auditor answer against the auditor line contract.

    Contract: exactly 20 ``SCORE`` lines (every criterion for ``A`` and ``B``),
    any number of ``FINDING`` lines, and exactly one ``GUESS`` line. Other
    lines are ignored unless they start with a contract keyword, in which case
    they must parse.

    Args:
        text: The auditor's final answer.

    Returns:
        Parsed scores (criteria in rubric order), findings, and guess.

    Raises:
        ContractError: On any malformed, duplicate, missing, or out-of-range
            contract line.

    Time complexity:
        O(L), where L is the answer length.

    Space complexity:
        O(F) for F findings.
    """
    scores: dict[str, dict[str, int]] = {side: {} for side in SIDES}
    findings: list[dict[str, str]] = []
    guesses: list[dict[str, object]] = []
    for line in _contract_lines(text, AUDITOR_KEYWORD_RE):
        if line.startswith("SCORE "):
            _parse_score(line, scores)
        elif line.startswith("FINDING "):
            findings.append(_parse_finding(line))
        elif is_guess_contract_line(line):
            guesses.append(_parse_guess(line))
        else:
            msg = f"malformed contract line: {line!r}"
            raise ContractError(msg)
    count = sum(len(side_scores) for side_scores in scores.values())
    if count != len(CRITERIA) * len(SIDES):
        msg = f"expected {len(CRITERIA) * len(SIDES)} SCORE lines, got {count}"
        raise ContractError(msg)
    if len(guesses) != 1:
        msg = f"expected exactly one GUESS line, got {len(guesses)}"
        raise ContractError(msg)
    ordered = {side: {name: scores[side][name] for name in CRITERIA} for side in SIDES}
    return AuditorResult(scores=ordered, findings=findings, guess=guesses[0])


def _parse_judged(line: str) -> dict[str, str]:
    """Return one ``JUDGED`` line as a dict or raise ``ContractError``."""
    match = JUDGED_RE.match(line)
    if match is None:
        msg = f"malformed JUDGED line: {line!r}"
        raise ContractError(msg)
    return {
        key: match[key]
        for key in ("severity", "side", "location", "agreement", "description")
    }


def _parse_insight(line: str, expected_rank: int) -> dict[str, object]:
    """Return one ``INSIGHT`` line as a dict or raise ``ContractError``."""
    match = INSIGHT_RE.match(line)
    if match is None:
        msg = f"malformed INSIGHT line: {line!r}"
        raise ContractError(msg)
    rank = int(match["rank"])
    if rank != expected_rank:
        msg = f"INSIGHT rank {rank} out of order; expected {expected_rank}"
        raise ContractError(msg)
    return {"rank": rank, "text": match["text"]}


def parse_judge_output(text: str) -> JudgeResult:
    """Parse a judge answer against the judge line contract.

    Contract: one or more ``JUDGED`` lines, or exactly one ``JUDGED NONE``
    line (no merged finding) and no other ``JUDGED`` line, plus 1 to 10
    ``INSIGHT`` lines whose ranks run ``1..n`` in order. Other lines are
    ignored unless they start with a contract keyword, in which case they
    must parse.

    Args:
        text: The judge's final answer.

    Returns:
        Parsed judged findings (empty for ``JUDGED NONE``) and insights.

    Raises:
        ContractError: On any malformed contract line, no ``JUDGED`` line,
            ``JUDGED NONE`` next to another ``JUDGED`` line, or a wrong number
            or order of ``INSIGHT`` lines.

    Time complexity:
        O(L), where L is the answer length.

    Space complexity:
        O(J + I) for J judged findings and I insights.
    """
    judged: list[dict[str, str]] = []
    insights: list[dict[str, object]] = []
    none_lines = 0
    for line in _contract_lines(text, JUDGE_KEYWORD_RE):
        if line == JUDGED_NONE:
            none_lines += 1
        elif line.startswith("JUDGED "):
            judged.append(_parse_judged(line))
        elif line.startswith("INSIGHT "):
            insights.append(_parse_insight(line, len(insights) + 1))
        else:
            msg = f"malformed contract line: {line!r}"
            raise ContractError(msg)
    if none_lines and (judged or none_lines > 1):
        msg = f"{JUDGED_NONE} must be the only JUDGED line"
        raise ContractError(msg)
    if not judged and not none_lines:
        msg = f"expected at least one JUDGED line (or {JUDGED_NONE})"
        raise ContractError(msg)
    if not 1 <= len(insights) <= MAX_INSIGHTS:
        msg = f"expected 1 to {MAX_INSIGHTS} INSIGHT lines, got {len(insights)}"
        raise ContractError(msg)
    return JudgeResult(judged=judged, insights=insights)


# --------------------------------------------------------------------------- #
# Profile, sibling scripts, and run-directory inputs
# --------------------------------------------------------------------------- #


def _load_sibling(script_name: str, root: Path = ROOT) -> ModuleType:
    """Dynamically load a sibling stdlib script under ``scripts/``."""
    path = root / "scripts" / script_name
    spec = importlib.util.spec_from_file_location(
        script_name.removesuffix(".py").replace("-", "_"), path
    )
    if spec is None or spec.loader is None:
        msg = f"cannot load sibling script: {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_paths = _load_sibling("uplift-paths.py")


def load_profile(path: Path) -> dict[str, RoleSpec]:
    """Load the review roles (auditors and judge) from a model profile.

    The profile must pass ``validate_profile`` from
    ``scripts/validate-workspace.py``. A role's model comes from ``pins`` when
    it holds a harness and model for that role, else from ``fallback``.

    Args:
        path: Profile Markdown file with one fenced ``json`` block.

    Returns:
        Mapping of ``auditor_a``, ``auditor_b``, and ``judge`` to their specs.

    Raises:
        ValueError: If the profile is missing, invalid, or names an unknown
            harness.

    Time complexity:
        O(B), where B is the profile size.

    Space complexity:
        O(B).
    """
    validator = _load_sibling("validate-workspace.py")
    try:
        data = validator.extract_profile_json(path.read_text(encoding="utf-8"))
    except OSError as error:
        msg = f"cannot read profile {path}: {error}"
        raise ValueError(msg) from error
    errors, _warnings = validator.validate_profile(data, date.today())
    if errors:
        msg = f"invalid profile {path}: " + "; ".join(errors)
        raise ValueError(msg)
    roles: dict[str, RoleSpec] = {}
    for role, profile_role in PROFILE_ROLE_FOR.items():
        pinned = data["pins"].get(profile_role)
        entry = pinned if isinstance(pinned, dict) else data["fallback"][profile_role]
        harness = str(entry["harness"])
        command = data["harnesses"].get(harness, {}).get("command")
        if not isinstance(command, str):
            msg = f"profile role {profile_role} uses unknown harness {harness!r}"
            raise ValueError(msg)
        roles[role] = RoleSpec(role, harness, str(entry["model"]), command)
    return roles


def read_jsonl(path: Path) -> list[Record]:
    """Read a JSON Lines file of objects; a missing file gives an empty list.

    Args:
        path: File to read.

    Returns:
        One dict per non-blank line.

    Raises:
        ValueError: If a line is not a JSON object.

    Time complexity:
        O(B), where B is the file size.

    Space complexity:
        O(B).
    """
    if not path.is_file():
        return []
    rows: list[Record] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            msg = f"{path}:{number}: invalid JSON: {error}"
            raise ValueError(msg) from error
        if not isinstance(row, dict):
            msg = f"{path}:{number}: expected a JSON object"
            raise ValueError(msg)
        rows.append(row)
    return rows


def _pair_problem(pair_id: str, records: dict[str, Record]) -> str:
    """Return why a pair's records cannot be reviewed, or an empty string."""
    if not SAFE_PAIR_RE.match(pair_id) or ".." in pair_id:
        return "unsafe pair_id"
    missing = [arm for arm in ARMS if arm not in records]
    if missing:
        return f"no record for arm(s) {', '.join(missing)}"
    blocked = [arm for arm in ARMS if records[arm].get("overall_status") == "BLOCKED"]
    if blocked:
        return f"arm(s) {', '.join(blocked)} BLOCKED"
    for key in ("task_id", "model_id"):
        values = [records[arm].get(key) for arm in ARMS]
        if values[0] != values[1]:
            return f"{key} differs between arms ({values[0]!r} vs {values[1]!r})"
    task_id = records[ARMS[0]].get("task_id")
    if _paths.safe_dir_slug(str(task_id)) != task_id:
        return f"unsafe task_id {task_id!r}"
    return ""


def _split_models(
    models: dict[str, dict[str, Record]],
) -> list[tuple[str, tuple[str, ...], dict[str, Record]]]:
    """Return ``(label models, record models, records)`` for each candidate pair.

    Models that each hold only part of a pair, and together hold both arms,
    are one mismatched pair, so the reason given is the differing model.
    """
    partial = {m: arms for m, arms in models.items() if set(arms) != set(ARMS)}
    merged = {arm: row for arms in partial.values() for arm, row in arms.items()}
    mixed = len(partial) > 1 and set(merged) == set(ARMS)
    found: list[tuple[str, tuple[str, ...], dict[str, Record]]] = [
        (model, (model,), arms)
        for model, arms in sorted(models.items())
        if not (mixed and model in partial)
    ]
    if mixed:
        names = tuple(sorted(partial))
        found.append((", ".join(names), names, merged))
    return found


def find_pairs(run_dir: Path) -> tuple[list[Pair], list[str]]:
    """Group ``records.jsonl`` into reviewable pairs, keyed by model and pair.

    A pair needs a record and a kept workspace for both ``baseline`` and
    ``treatment``, neither record ``BLOCKED``, and the same ``task_id`` and
    ``model_id`` in both. Several builder models may share a ``pair_id``; each
    is its own pair. When an arm has several records, the last one wins.
    Workspaces are ``workspaces/<model>/<task>/<pair>/<arm>/``, or the old
    model-less folder for the one model that can own it.

    Args:
        run_dir: Run directory holding ``records.jsonl`` and ``workspaces/``.

    Returns:
        ``(pairs, skipped)``: reviewable pairs sorted by ``pair_id`` and
        model, and one note per pair that cannot be reviewed, with the reason.

    Raises:
        ValueError: If ``records.jsonl`` holds a malformed line.

    Time complexity:
        O(R log R) for R records.

    Space complexity:
        O(R).
    """
    grouped: dict[str, dict[str, dict[str, Record]]] = {}
    for record in read_jsonl(run_dir / "records.jsonl"):
        pair_id = record.get("pair_id")
        arm = record.get("arm")
        if isinstance(pair_id, str) and arm in ARMS:
            models = grouped.setdefault(pair_id, {})
            models.setdefault(str(record.get("model_id")), {})[str(arm)] = record
    pairs: list[Pair] = []
    skipped: list[str] = []
    for pair_id in sorted(grouped):
        for label, names, records in _split_models(grouped[pair_id]):
            note = f"{pair_id} [{label}]"
            problem = _pair_problem(pair_id, records)
            if problem:
                skipped.append(f"{note}: {problem}")
                continue
            model_id = names[0]
            task_id = str(records[ARMS[0]]["task_id"])
            owner = _paths.legacy_owner(run_dir, task_id, pair_id, grouped[pair_id])
            workspaces = {
                arm: _paths.find_workspace(
                    run_dir,
                    model_id,
                    task_id,
                    pair_id,
                    arm,
                    legacy_allowed=owner == model_id,
                )
                for arm in ARMS
            }
            lost = [arm for arm in ARMS if not workspaces[arm].is_dir()]
            if lost:
                skipped.append(f"{note}: no kept workspace for arm {lost[0]}")
                continue
            seed = records[ARMS[0]].get("seed")
            pairs.append(
                Pair(
                    task_id=task_id,
                    pair_id=pair_id,
                    seed=seed if isinstance(seed, int) else None,
                    records=records,
                    workspaces=workspaces,
                    model_id=model_id,
                    owns_legacy=owner == model_id,
                )
            )
    return pairs, skipped


# --------------------------------------------------------------------------- #
# Prompt rendering
# --------------------------------------------------------------------------- #


def redact_arms(text: str) -> str:
    """Replace arm references and the protocol name in text holding prose."""
    return ARM_REFERENCE_RE.sub(REDACTED, text)


def redact_run_dir(text: str, run_dir: Path) -> str:
    """Replace the run directory's path and name so a reviewer never sees them.

    The run directory holds the sealed mappings and both arms' workspaces, so
    its location must not reach a reviewer. Every spelling of its path is
    replaced, then its name wherever it stands as a path component.

    Args:
        text: Prompt text.
        run_dir: The run directory.

    Returns:
        ``text`` with the path and the name replaced by ``[run-dir]``.

    Raises:
        None.

    Time complexity:
        O(T) for text size T.

    Space complexity:
        O(T).
    """
    spellings = {str(run_dir), str(run_dir.absolute()), str(run_dir.resolve())}
    for spelling in sorted(spellings - {"", "."}, key=len, reverse=True):
        text = text.replace(spelling, "[run-dir]")
    name = re.escape(run_dir.resolve().name)
    if not name:
        return text
    component = rf"(?<=[/\\]){name}(?=[/\\]|\b)|\b{name}(?=[/\\])"
    return re.sub(component, "[run-dir]", text)


def _format_stats(name: str, stats: object) -> str:
    """Format a ``{"median","min","max"}`` block as one phrase."""
    if not isinstance(stats, dict):
        return ""
    return (
        f"{name} median {stats.get('median')} "
        f"(min {stats.get('min')}, max {stats.get('max')})"
    )


def _format_measurement(row: Record) -> str:
    """Format one measurement record as a Markdown bullet."""
    head = f"  - `{row.get('name')}`: {row.get('status')}"
    if row.get("status") != "OK":
        return f"{head}: {row.get('error')}"
    parts = [f"{row.get('repeats')} repeats"]
    for metric in ("wall_s", "cpu_s", "max_rss_kib", "gpu_time_ms", "gpu_mem_mib"):
        phrase = _format_stats(metric, row.get(metric))
        if phrase:
            parts.append(phrase)
    kpis = row.get("kpis")
    if isinstance(kpis, dict):
        for kpi_name, kpi in sorted(kpis.items()):
            if isinstance(kpi, dict):
                parts.append(
                    f"KPI {kpi_name} median {kpi.get('median')} {kpi.get('unit')}"
                )
    if row.get("error"):
        parts.append(f"note: {row.get('error')}")
    return f"{head}; " + "; ".join(parts)


def _format_gates(record: Record) -> list[str]:
    """Format a record's gate results; failed gates keep clipped evidence."""
    gates = record.get("gates")
    if not isinstance(gates, dict):
        return ["- Gates: not recorded"]
    lines = ["- Gates:"]
    for gate_name in sorted(gates):
        gate = gates[gate_name]
        if not isinstance(gate, dict):
            continue
        status = gate.get("status")
        lines.append(f"  - `{gate_name}`: {status} (exit {gate.get('exit_code')})")
        evidence = str(gate.get("evidence") or "").strip()
        if status in ("FAIL", "BLOCKED") and evidence:
            clipped = evidence[-MAX_GATE_EVIDENCE_CHARS:]
            lines.extend(f"    > {part}" for part in clipped.splitlines())
    return lines


def _is_builder(pair: Pair, model_id: object) -> bool:
    """Whether a row naming ``model_id`` (None for old rows) is this pair's."""
    if model_id is None:
        return pair.owns_legacy
    return model_id == pair.model_id


def render_side(side: str, record: Record, measurements: list[Record]) -> str:
    """Render one version's gate results, edge-case count, and measurements.

    Args:
        side: ``A`` or ``B``.
        record: The arm's trial record.
        measurements: Measurement records for that arm of the pair.

    Returns:
        A Markdown section headed ``### Version <side>``.

    Raises:
        None.

    Time complexity:
        O(G + M) for G gates and M measurements.

    Space complexity:
        O(G + M).
    """
    lines = [
        f"### Version {side}",
        "",
        f"- Overall grade: {record.get('overall_status')} "
        f"({record.get('passed_gates')}/{record.get('applicable_gates')} "
        "applicable gates passed)",
    ]
    edge = record.get("edge_cases")
    if isinstance(edge, dict):
        lines.append(
            f"- Hidden edge-case tests passed: {edge.get('passed')}/{edge.get('total')}"
        )
    else:
        lines.append("- Hidden edge-case tests passed: not reported")
    lines.extend(_format_gates(record))
    if measurements:
        lines.append("- Measurements:")
        lines.extend(_format_measurement(row) for row in measurements)
    else:
        lines.append("- Measurements: none recorded")
    return "\n".join(lines)


def render_evidence(
    pair: Pair, mapping: dict[str, object], measurements: list[Record]
) -> str:
    """Render both sides' results in ``A``, ``B`` order through the mapping.

    Args:
        pair: The pair under review.
        mapping: Sealed mapping with ``A`` and ``B`` set to arm names.
        measurements: All measurement records of the run.

    Returns:
        Markdown with one section per side, arm names redacted.

    Raises:
        None.

    Time complexity:
        O(M + G) for M measurement records and G gates.

    Space complexity:
        O(M + G).
    """
    sections = []
    for side in SIDES:
        arm = str(mapping[side])
        rows = [
            row
            for row in measurements
            if row.get("pair_id") == pair.pair_id
            and row.get("arm") == arm
            and _is_builder(pair, row.get("model_id"))
        ]
        sections.append(render_side(side, pair.records[arm], rows))
    return ARM_WORD_RE.sub(REDACTED, "\n\n".join(sections))


def render_prompt(template: str, values: dict[str, str]) -> str:
    """Fill ``{{name}}`` placeholders in a template, then redact arm names.

    Args:
        template: Prompt template text.
        values: Placeholder name to replacement text.

    Returns:
        The rendered prompt with every arm name replaced.

    Raises:
        None.

    Time complexity:
        O(T * V), for template size T and V values.

    Space complexity:
        O(T + sum of value sizes).
    """
    rendered = template
    for name, value in values.items():
        placeholder = "{{" + name + "}}"
        if not value.strip():
            # An empty value takes its paragraph break with it.
            rendered = rendered.replace(placeholder + "\n\n", "")
        rendered = rendered.replace(placeholder, value.strip())
    return redact_arms(rendered)


# --------------------------------------------------------------------------- #
# Running a harness command and reading its usage
# --------------------------------------------------------------------------- #


def _int(value: object) -> int:
    """Return ``value`` as an int when it is a plain int, else 0."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _as_float(value: object) -> float | None:
    """Return a finite int or float (not a bool) as a float, else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    # A comparison, not ``isfinite``: a huge int overflows it.
    if not -sys.float_info.max <= value <= sys.float_info.max:
        return None
    return float(value)


def _usage_dicts(node: object) -> Iterator[dict[str, object]]:
    """Yield every dict under ``node`` that holds input and output token counts."""
    if isinstance(node, dict):
        if isinstance(node.get("input_tokens"), int) and isinstance(
            node.get("output_tokens"), int
        ):
            yield node
        for value in node.values():
            yield from _usage_dicts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _usage_dicts(value)


def find_token_usage(stdout: str) -> dict[str, int] | None:
    """Find token totals in a JSON Lines event stream (Codex ``--json``).

    The last event object holding ``input_tokens`` and ``output_tokens`` wins.
    ``codex exec --json`` reports the thread's running total on each
    ``turn.completed`` (checked in the 0.174.0 source), so adding the events
    up would count earlier turns twice.
    Reasoning tokens are added to output tokens when ``total_tokens`` shows
    they were counted separately, or when no total is given (so a budget
    estimate errs high, not low). Cached input is counted in the input total;
    ``parse_call_usage`` prices it separately only when given a cached rate.

    Args:
        stdout: The CLI's standard output.

    Returns:
        ``{"input": int, "output": int}``, or None when no usage was found.

    Raises:
        None.

    Time complexity:
        O(B), where B is the output size.

    Space complexity:
        O(E) for the largest event E.
    """
    usage: dict[str, object] | None = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        for found in _usage_dicts(event):
            usage = found
    if usage is None:
        return None
    input_tokens = _int(usage.get("input_tokens"))
    output_tokens = _int(usage.get("output_tokens"))
    reasoning = _int(usage.get("reasoning_output_tokens"))
    total = usage.get("total_tokens")
    if not isinstance(total, int) or total >= input_tokens + output_tokens + reasoning:
        output_tokens += reasoning
    return {"input": input_tokens, "output": output_tokens}


def find_cached_input_tokens(stdout: str) -> int:
    """Return the cached input tokens of the last Codex usage event, or 0.

    Args:
        stdout: The CLI's standard output (JSON Lines).

    Returns:
        ``cached_input_tokens`` from the same event ``find_token_usage``
        reads, or 0 when absent.

    Raises:
        None.

    Time complexity:
        O(B), where B is the output size.

    Space complexity:
        O(E) for the largest event E.
    """
    cached = 0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        for found in _usage_dicts(event):
            cached = _int(found.get("cached_input_tokens"))
    return cached


def _claude_json(stdout: str) -> dict[str, object] | None:
    """Return Claude Code's ``--output-format json`` object, or None.

    The object is recognised by ``type == "result"`` or by a
    ``total_cost_usd`` key, never by ``result``: error results (for example
    subtype ``error_max_turns``) carry cost and usage but no ``result``, and
    their cost must still reach the spend ledger.
    """
    try:
        data = json.loads(stdout.strip())
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict) and (
        data.get("type") == "result" or "total_cost_usd" in data
    ):
        return data
    return None


def claude_error(stdout: str) -> str | None:
    """Return why Claude Code's result says the run failed, or None.

    The CLI can exit 0 and still report ``is_error`` (max turns, a failed
    request); its text is then not a review.
    """
    data = _claude_json(stdout)
    if data is None or data.get("is_error") is not True:
        return None
    return f"reviewer reported an error: {data.get('subtype') or 'no subtype'}"


def parse_call_usage(
    stdout: str, rates: tuple[float, ...] | None
) -> tuple[str | None, CallUsage]:
    """Read answer text and usage from a reviewer CLI's standard output.

    Claude Code JSON gives the answer in ``result`` (empty for an error
    result) and the real cost in ``total_cost_usd``. Otherwise the output is
    read as a Codex event stream: tokens come from its usage object and the
    cost is estimated from ``rates`` (USD per million input and output
    tokens), or unknown without them.

    Args:
        stdout: The CLI's standard output.
        rates: ``(usd_per_mtok_in, usd_per_mtok_out)``, optionally followed
            by ``usd_per_mtok_cached_in`` for cached input, or None.

    Returns:
        ``(answer_text_or_None, usage)``; the text is None when the answer is
        not in standard output (Codex writes it to ``{output_file}``).

    Raises:
        None.

    Time complexity:
        O(B), where B is the output size.

    Space complexity:
        O(B).
    """
    claude = _claude_json(stdout)
    if claude is not None:
        cost = claude.get("total_cost_usd")
        raw_usage = claude.get("usage")
        tokens = None
        if isinstance(raw_usage, dict):
            tokens = {
                "input": _int(raw_usage.get("input_tokens"))
                + _int(raw_usage.get("cache_creation_input_tokens"))
                + _int(raw_usage.get("cache_read_input_tokens")),
                "output": _int(raw_usage.get("output_tokens")),
            }
        known = _as_float(cost)
        return str(claude.get("result") or ""), CallUsage(known, tokens, known is None)
    tokens = find_token_usage(stdout)
    if tokens is not None and rates is not None:
        cached = 0
        if len(rates) > 2:
            cached = min(find_cached_input_tokens(stdout), tokens["input"])
        cached_rate = rates[2] if len(rates) > 2 else rates[0]
        cost_usd = (
            (tokens["input"] - cached) * rates[0]
            + cached * cached_rate
            + tokens["output"] * rates[1]
        ) / 1e6
        known = cost_usd if math.isfinite(cost_usd) else None
        return None, CallUsage(known, tokens, estimated=True)
    return None, CallUsage(None, tokens, estimated=True)


def _has_json_output(stdout: str) -> bool:
    """Return whether standard output, or any line of it, is a JSON object."""
    for chunk in (stdout, *stdout.splitlines()):
        try:
            value = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return True
    return False


AUTH_ERROR_RE = re.compile(
    r"\b401\b|unauthori[sz]ed|not logged in|authentication|api[ _-]?key",
    re.IGNORECASE,
)


def _failed_on_login(stdout: str) -> bool:
    """Return whether an event stream failed on login before any model work.

    Codex reports a rejected login as JSON ``error`` and ``turn.failed``
    events. Any ``item.*`` event or token count means a model was reached.
    """
    if find_token_usage(stdout) is not None:
        return False
    messages: list[str] = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        kind = str(event.get("type"))
        if kind.startswith("item."):
            return False
        if kind in {"error", "turn.failed"}:
            error = event.get("error")
            source = error if isinstance(error, dict) else event
            messages.append(str(source.get("message")))
    return any(AUTH_ERROR_RE.search(message) for message in messages)


def is_launch_failure(returncode: int | None, stdout: str, usage: CallUsage) -> bool:
    """Return whether a reviewer call failed before reaching a model.

    A launch failure exits non-zero and either prints no JSON at all (as when
    the shell cannot find or run the CLI, exit 127 or 126), reports a zero
    cost with zero tokens (Claude Code's answer when it is not logged in), or
    is an event stream that failed on login (Codex). A timeout
    (``returncode`` None), a clean exit, a process killed by a signal
    (negative, or above 128 from the shell), or a call that used tokens or
    cost money is a model error, never a launch failure.

    Args:
        returncode: The CLI's exit code, or None when it timed out.
        stdout: The CLI's standard output.
        usage: Usage parsed from ``stdout``.

    Returns:
        True for a launch or login failure.

    Raises:
        None.

    Time complexity:
        O(B) for output size B.

    Space complexity:
        O(B).
    """
    if returncode is None or not 0 < returncode <= 128:
        return False
    if not _has_json_output(stdout) or _failed_on_login(stdout):
        return True
    tokens = usage.tokens
    return (
        usage.cost_usd == 0
        and tokens is not None
        and tokens["input"] + tokens["output"] == 0
    )


def render_command(spec: RoleSpec, **paths: Path) -> str:
    """Fill a profile command's placeholders with shell-quoted values.

    Args:
        spec: Role spec whose command template is filled.
        **paths: ``workdir``, ``prompt_file``, and ``output_file`` paths.

    Returns:
        A shell command string.

    Raises:
        None.

    Time complexity:
        O(C), where C is the command length.

    Space complexity:
        O(C).
    """
    command = spec.command.replace("{model}", shlex.quote(spec.model))
    for name, value in paths.items():
        command = command.replace("{" + name + "}", shlex.quote(str(value)))
    return command


def run_harness(
    spec: RoleSpec,
    *,
    workdir: Path,
    prompt_file: Path,
    output_file: Path,
    timeout_seconds: int,
    rates: tuple[float, ...] | None,
    tracker: CallTracker | None = None,
    env: dict[str, str] | None = None,
    running: RunningCalls | None = None,
) -> CallResult:
    """Run one reviewer command and collect its answer and usage.

    The command runs through the shell (profile commands use ``<``
    redirection) with ``workdir`` as its working directory. Standard output
    and error are kept next to ``output_file`` as ``.stdout`` and ``.stderr``.

    Args:
        spec: Role spec with command and model.
        workdir: Private copy of the blinded pair.
        prompt_file: Rendered prompt, fed on standard input by the command.
        output_file: Where the answer text is written (Codex writes it itself).
        timeout_seconds: Wall-clock limit; the process group is killed after.
        rates: Per-Mtok prices for token-only CLIs, or None.
        tracker: Marked ``started`` as soon as the process runs, so a caller
            can charge a call that raised afterwards.
        env: Environment for the command; None inherits this process's.
        running: Registry that lets an interrupt kill this call.

    Returns:
        The call's answer, usage, and error (None on exit code 0). A call that
        never reached a model (the shell cannot start, or
        ``is_launch_failure``) has ``launch_error`` set and a zero cost.

    Raises:
        OSError: If an output file cannot be written.
        KeyboardInterrupt: If interrupted; the process group is killed first.

    Time complexity:
        O(T + B) for run time T and output size B.

    Space complexity:
        O(B).
    """
    # The command runs in ``workdir``, so relative paths (from a relative
    # ``--run-dir``) would point inside the private copy; make them absolute.
    prompt_file = prompt_file.resolve()
    output_file = output_file.resolve()
    command = render_command(
        spec, workdir=workdir, prompt_file=prompt_file, output_file=output_file
    )
    output_file.unlink(missing_ok=True)
    try:
        proc = subprocess.Popen(  # noqa: S602 - profile commands need shell redirection
            command,
            shell=True,
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as exc:
        output_file.with_suffix(".stderr").write_text(f"{exc}\n", encoding="utf-8")
        output_file.write_text("", encoding="utf-8")
        return CallResult("", _free_call(), f"launch failed: {exc}", launch_error=True)
    if tracker is not None:
        tracker.started = True
    tracked = running or RunningCalls()
    tracked.add(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        stdout, stderr = proc.communicate()
        error: str | None = f"timed out after {timeout_seconds}s"
    except BaseException:
        # Interrupted (Ctrl-C): the reviewer runs in its own session, so it
        # would keep spending unless its whole process group is killed.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        raise
    else:
        error = None if proc.returncode == 0 else f"exit {proc.returncode}"
    tracked.discard(proc.pid)
    output_file.with_suffix(".stdout").write_text(stdout, encoding="utf-8")
    output_file.with_suffix(".stderr").write_text(stderr, encoding="utf-8")
    text, usage = parse_call_usage(stdout, rates)
    timed_out = error is not None and error.startswith("timed out")
    if timed_out:
        # A killed call leaves no final usage; any partial count would
        # understate the spend, so its cost is unknown (charged the ceiling).
        usage = CallUsage(None, None, estimated=True)
    elif is_launch_failure(proc.returncode, stdout, usage):
        output_file.write_text(text or "", encoding="utf-8")
        detail = stderr.strip().splitlines()[-1:] or ["no error output"]
        return CallResult(
            text or "",
            _free_call(),
            f"launch failed: exit {proc.returncode}: {detail[0][:300]}",
            launch_error=True,
        )
    if error is None:
        error = claude_error(stdout)
    if text is None:
        text = (
            output_file.read_text(encoding="utf-8", errors="replace")
            if output_file.is_file()
            else stdout
        )
    output_file.write_text(text, encoding="utf-8")
    return CallResult(text=text, usage=usage, error=error)


# --------------------------------------------------------------------------- #
# Budget and records
# --------------------------------------------------------------------------- #


class Budget:
    """Thread-safe spend ledger that never lets running calls pass the cap.

    The starting total is the campaign spend so far (builds, crashed builds,
    and review calls, estimated charges included); each settled call adds to
    it. Before a call starts, ``reserve`` holds its worst-case cost (the
    unknown-call ceiling) under the same lock that checks the cap, so two
    calls started at once can never both pass it; ``settle`` releases the
    hold and records what the call really cost.
    """

    def __init__(
        self,
        ledger: Path,
        limit_usd: float,
        unknown_call_usd: float = DEFAULT_UNKNOWN_CALL_USD,
        *,
        spent_usd: float = 0.0,
    ) -> None:
        """Start from ``spent_usd``, the campaign total that includes ``ledger``.

        Args:
            ledger: This run's ``spend.jsonl``; new calls are appended to it.
            limit_usd: Campaign cap in USD.
            unknown_call_usd: Charge for a call whose cost is unknown, and the
                amount held for each call while it runs.
            spent_usd: Campaign spend so far, from ``campaign_total``.
        """
        self._ledger = ledger
        self._limit = limit_usd
        self._unknown_call_usd = unknown_call_usd
        self._lock = Lock()
        self._spent = spent_usd
        self._reserved = 0.0
        self._holds = 0

    @property
    def spent(self) -> float:
        """Return the ledger total in USD."""
        with self._lock:
            return self._spent

    @property
    def reserved(self) -> float:
        """Return the USD held for calls that are still running."""
        with self._lock:
            return self._reserved

    @property
    def unknown_call_usd(self) -> float:
        """Return the charge for a call of unknown cost (also its hold)."""
        return self._unknown_call_usd

    def reserve(self, estimated_usd: float) -> bool:
        """Hold ``estimated_usd`` for a call about to start.

        Args:
            estimated_usd: Worst-case cost of the call.

        Returns:
            True, with the amount held, iff ``spent + reserved +
            estimated_usd`` stays within the cap; False otherwise (nothing
            is held). A NaN anywhere refuses.

        Raises:
            None.

        Time complexity:
            O(1).

        Space complexity:
            O(1).
        """
        with self._lock:
            # Written to fail closed: a NaN spend, hold, or limit refuses.
            total = self._spent + self._reserved + estimated_usd
            if not total <= self._limit + BUDGET_EPSILON:
                return False
            self._reserved += estimated_usd
            self._holds += 1
            return True

    def refusal(self, estimated_usd: float) -> str:
        """Return the message for a call that ``reserve`` refused."""
        with self._lock:
            return (
                f"budget reached: spent ${self._spent:.4f} and held "
                f"${self._reserved:.2f} for running calls of the "
                f"${self._limit:.2f} cap; a call that may cost "
                f"${estimated_usd:.2f} is not made"
            )

    def settle(
        self,
        role: str,
        model_id: str,
        usage: CallUsage | None,
        reserved_usd: float,
        duration_s: float | None = None,
    ) -> None:
        """Release a call's hold and append what it cost to the ledger.

        A call whose cost cannot be determined (timeout, unparsed output,
        missing usage, or a NaN, infinite or negative cost) is charged the
        unknown-call ceiling, marked estimated, so the cap is never reached
        on an undercount. ``usage`` None means the call never started: the
        hold is released and nothing is charged.

        Args:
            role: Review role of the call.
            model_id: Model the call used.
            usage: The call's usage, or None if it never started.
            reserved_usd: Amount ``reserve`` held for this call.
            duration_s: Wall-clock seconds the call took, when known.

        Returns:
            None.

        Raises:
            OSError: If the ledger cannot be written; the hold is still
                released and the spend still counted.

        Time complexity:
            O(1).

        Space complexity:
            O(1).
        """
        entry: dict[str, object] | None = None
        cost = 0.0
        if usage is not None:
            stage = JUDGE_ROLE if role == JUDGE_ROLE else "review"
            given = usage.cost_usd
            known = given is not None and math.isfinite(given) and given >= 0
            if known and given is not None:
                cost = given
            else:
                cost = self._unknown_call_usd
                print(
                    f"WARNING: cost unknown for a {role} call; charged the "
                    f"unknown-call ceiling ${cost:.2f} (estimated).",
                    file=sys.stderr,
                )
            entry = {
                "stage": stage,
                "role": role,
                "model_id": model_id,
                "cost_usd": cost,
                "estimated": usage.estimated or not known,
            }
            if duration_s is not None:
                entry["duration_s"] = round(duration_s, 3)
        with self._lock:
            self._holds -= 1
            # Exactly zero once no call runs, whatever rounding left behind.
            self._reserved = 0.0 if self._holds <= 0 else self._reserved - reserved_usd
            self._spent += cost
            if entry is not None:
                self._ledger.parent.mkdir(parents=True, exist_ok=True)
                with self._ledger.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry) + "\n")


def _sum_usage(usages: list[CallUsage]) -> tuple[float | None, dict[str, int] | None]:
    """Sum cost and tokens over attempts; unknown if any attempt is unknown."""
    if not usages:
        return None, None
    costs = [u.cost_usd for u in usages]
    cost = None if any(c is None for c in costs) else sum(c or 0.0 for c in costs)
    token_list = [u.tokens for u in usages]
    tokens = None
    if all(t is not None for t in token_list):
        tokens = {
            "input": sum(t["input"] for t in token_list if t is not None),
            "output": sum(t["output"] for t in token_list if t is not None),
        }
    return cost, tokens


@dataclass
class ReviewOutcome:
    """Status and parsed answer of a role after all its attempts."""

    status: str = "ERROR"
    attempts: int = 0
    parsed: AuditorResult | JudgeResult | None = None
    usages: list[CallUsage] = field(default_factory=list)
    raw_path: str = ""


def build_record(pair: Pair, spec: RoleSpec, outcome: ReviewOutcome) -> Record:
    """Build one ``reviews.jsonl`` record.

    Args:
        pair: The reviewed pair.
        spec: The role that reviewed it.
        outcome: Status, attempts, parsed answer, and usage.

    Returns:
        A review record in the Shared Interfaces format.

    Raises:
        None.

    Time complexity:
        O(F) for F findings.

    Space complexity:
        O(F).
    """
    parsed = outcome.parsed
    cost, tokens = _sum_usage(outcome.usages)
    auditor = parsed if isinstance(parsed, AuditorResult) else None
    judge = parsed if isinstance(parsed, JudgeResult) else None
    return {
        "pair_id": pair.pair_id,
        "builder_model_id": pair.model_id,
        "task_id": pair.task_id,
        "seed": pair.seed,
        "model_id": spec.model,
        "role": spec.role,
        "status": outcome.status,
        "attempts": outcome.attempts,
        "scores": auditor.scores if auditor else None,
        "findings": auditor.findings if auditor else [],
        "guess": auditor.guess if auditor else None,
        "judged": judge.judged if judge else [],
        "insights": judge.insights if judge else [],
        "cost_usd": cost,
        "tokens": tokens,
        "raw_path": outcome.raw_path,
    }


# --------------------------------------------------------------------------- #
# Review pipeline
# --------------------------------------------------------------------------- #


@dataclass
class ReviewContext:
    """Everything a review of one pair needs."""

    run_dir: Path
    tasks_dir: Path
    roles: dict[str, RoleSpec]
    blind_fn: BlindFn
    templates: dict[str, str]
    measurements: list[Record]
    existing: dict[tuple[str, str, str], Record]  # (builder, pair_id, role)
    budget: Budget | None = None
    rates: tuple[float, ...] | None = None
    timeout_seconds: int = 1800
    strip_mode: str = DEFAULT_STRIP_MODE
    verify_fn: VerifyFn | None = None
    blind_ids: dict[tuple[str, str], object] = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)
    running: RunningCalls = field(default_factory=RunningCalls)

    def pair_dir(self, pair: Pair) -> Path:
        """Return (and create) ``reviews/<model>/<pair>/`` for raw outputs."""
        root = self.run_dir / "reviews"
        path = Path(_paths.pair_dir(root, pair.model_id, pair.pair_id))
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save(self, record: Record) -> None:
        """Append one record to ``reviews.jsonl``, tied to what was reviewed."""
        key = (str(record.get("builder_model_id")), str(record.get("pair_id")))
        blind_id = self.blind_ids.get(key)
        if blind_id is not None:
            record["blind_id"] = blind_id
        with (
            self.lock,
            (self.run_dir / "reviews.jsonl").open("a", encoding="utf-8") as handle,
        ):
            handle.write(json.dumps(record) + "\n")


def task_keep_globs(task_dir: Path) -> tuple[str, ...] | None:
    """Return globs of the files a code-only reviewer may see.

    These are the graded files: the task's ``source_globs``, its required and
    locked files, and the scaffold's own files. Everything else in a workspace
    (notes, logs, tool folders) can say which arm built it.

    Args:
        task_dir: Folder of the task.

    Returns:
        The globs, or None when the task names no ``source_globs``.

    Raises:
        OSError: If the manifest cannot be read.
        ValueError: If the manifest is not valid JSON.

    Time complexity:
        O(F log F) for F scaffold files.

    Space complexity:
        O(F).
    """
    manifest_path = task_dir / "task.json"
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = manifest.get("source_globs")
    if not sources:
        return None
    scaffold = task_dir / "scaffold"
    fixed = [
        *manifest.get("required_files", []),
        *manifest.get("locked_files", []),
        *(
            path.relative_to(scaffold).as_posix()
            for path in sorted(scaffold.rglob("*"))
            if path.is_file() and "node_modules" not in path.parts
        ),
    ]
    return (*sources, *(glob.escape(str(name)) for name in fixed))


def _behaviour(record: Record) -> dict[str, object]:
    """Pick the parts of a grade that stripping comments must not change."""
    gates = record.get("gates")
    found = gates if isinstance(gates, dict) else {}
    seen: dict[str, object] = {
        name: (found.get(name) or {}).get("status") for name in ("G1_build", "G4_tests")
    }
    seen["edge_cases"] = record.get("edge_cases")
    return seen


def verify_stripped(
    task_dir: Path, pair: Pair, blind_dir: Path, mapping: dict[str, object]
) -> list[str]:
    """Grade each stripped copy and list where it behaves unlike the original.

    Each side's blinded files are laid over a copy of its workspace, which is
    then graded; build, tests, and edge cases must match the arm's record.

    Args:
        task_dir: Folder of the task.
        pair: Pair that was blinded.
        blind_dir: Folder holding ``A/`` and ``B/``.
        mapping: Sealed mapping of side to arm.

    Returns:
        One line per difference; empty when both sides still behave the same.

    Raises:
        RuntimeError: If the grader cannot be loaded.

    Time complexity:
        O(S + grading time) for submission size S.

    Space complexity:
        O(S) on disk.
    """
    grader = _load_sibling("grade-eval.py")
    problems: list[str] = []
    for side in SIDES:
        arm = str(mapping[side])
        try:
            with tempfile.TemporaryDirectory(prefix="strip-check-") as tmp:
                work = Path(tmp) / "work"
                shutil.copytree(pair.workspaces[arm], work, symlinks=True)
                shutil.copytree(
                    blind_dir / side, work, symlinks=True, dirs_exist_ok=True
                )
                graded = grader.grade_submission(task_dir, work, arm=arm)
        except (OSError, RuntimeError, ValueError) as error:
            problems.append(f"{arm}: the stripped copy could not be checked: {error}")
            continue
        now = _behaviour(graded)
        for name, was in _behaviour(pair.records[arm]).items():
            if was != now[name]:
                problems.append(f"{arm} {name}: {was} became {now[name]}")
    return problems


def _read_mapping(sealed: Path, pair_id: str) -> dict[str, object]:
    """Read a sealed mapping, refusing one that does not name both arms."""
    try:
        mapping = json.loads(sealed.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        msg = f"{pair_id}: blinding left no readable sealed mapping: {error}"
        raise RuntimeError(msg) from error
    if not isinstance(mapping, dict) or sorted(
        str(mapping.get(side)) for side in SIDES
    ) != list(ARMS):
        msg = f"{pair_id}: sealed mapping must map A and B to both arms"
        raise RuntimeError(msg)
    return mapping


def _blinded_digest(blind_dir: Path, strip_mode: str) -> str:
    """Fingerprint exactly what a reviewer of ``A/`` and ``B/`` would see."""
    digest = hashlib.sha256(strip_mode.encode())
    for side in SIDES:
        for path in sorted((blind_dir / side).rglob("*")):
            if path.is_file() and not path.is_symlink():
                data = path.read_bytes()
                name = path.relative_to(blind_dir).as_posix()
                digest.update(f"\0{name}\0{len(data)}\0".encode())
                digest.update(data)
    return digest.hexdigest()


def _blind(ctx: ReviewContext, pair: Pair, blind_dir: Path) -> None:
    """Blind a pair, check the stripped copies, and seal the result.

    The mapping gets its final name only after the check, so an interrupted
    run blinds the pair again instead of using an unchecked copy.
    """
    blind_dir.parent.mkdir(parents=True, exist_ok=True)
    task_dir = ctx.tasks_dir / pair.task_id
    keep = task_keep_globs(task_dir)
    limits: dict[str, object] = {} if keep is None else {"keep": keep}
    sealed = blind_dir / MAPPING_NAME
    pending = blind_dir / "unchecked-mapping.json"

    def run(strip_mode: str) -> dict[str, object]:
        ctx.blind_fn(
            pair.workspaces["baseline"],
            pair.workspaces["treatment"],
            pair_id=pair.pair_id,
            model_id=pair.model_id,
            seed=pair.seed if pair.seed is not None else 0,
            out_dir=blind_dir,
            strip_mode=strip_mode,
            **limits,
        )
        if sealed.is_file():
            sealed.replace(pending)
        return _read_mapping(pending, pair.pair_id)

    mapping = run(ctx.strip_mode)
    if ctx.verify_fn is not None and mapping.get("strip_mode") == "code-only":
        problems = ctx.verify_fn(task_dir, pair, blind_dir, mapping)
        if problems:
            mapping = run("standard")
            mapping["requested_strip_mode"] = ctx.strip_mode
            mapping["strip_fallback"] = problems
    if all((blind_dir / side).is_dir() for side in SIDES):
        used = str(mapping.get("strip_mode", "standard"))
        mapping["blind_id"] = _blinded_digest(blind_dir, used)
    pending.write_text(
        json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    pending.replace(sealed)


def _blind_dir(ctx: ReviewContext, pair: Pair) -> Path:
    """Return the pair's blinded folder, old layout only for its owner."""
    if pair.owns_legacy:
        found: Path = _paths.find_blind_dir(ctx.run_dir, pair.model_id, pair.pair_id)
        return found
    root = ctx.run_dir / "blind"
    return Path(_paths.pair_dir(root, pair.model_id, pair.pair_id))


def ensure_blinded(ctx: ReviewContext, pair: Pair) -> tuple[Path, dict[str, object]]:
    """Blind a pair into ``blind/<model>/<pair>/`` unless that was already done.

    Args:
        ctx: Review context with the ``blind_pair`` function.
        pair: Pair to blind.

    Returns:
        ``(blind_dir, sealed_mapping)``.

    Raises:
        RuntimeError: If blinding did not leave ``A/``, ``B/``, and a valid
            ``sealed-mapping.json``, or an earlier blinding used another
            strip mode than ``ctx.strip_mode``.

    Time complexity:
        O(S), where S is the size of both submissions, plus grading time when
        a stripped copy is checked.

    Space complexity:
        O(S) on disk.
    """
    blind_dir = _blind_dir(ctx, pair)
    sealed = blind_dir / MAPPING_NAME
    if not sealed.is_file():
        _blind(ctx, pair, blind_dir)
    mapping = _read_mapping(sealed, pair.pair_id)
    if not _is_builder(pair, mapping.get("model_id", pair.model_id)):
        msg = (
            f"{pair.label}: {blind_dir} holds a pair of model "
            f"{mapping.get('model_id')!r}"
        )
        raise RuntimeError(msg)
    if not all((blind_dir / side).is_dir() for side in SIDES):
        msg = f"{pair.pair_id}: blinding did not create A/ and B/"
        raise RuntimeError(msg)
    sealed_mode = mapping.get("requested_strip_mode") or mapping.get(
        "strip_mode", "standard"
    )
    if sealed_mode != ctx.strip_mode:
        msg = (
            f"{pair.pair_id}: blinded with strip mode {sealed_mode!r}; rerun "
            f"with --strip-mode {sealed_mode}, or delete {blind_dir} to blind "
            f"it again with --strip-mode {ctx.strip_mode}"
        )
        raise RuntimeError(msg)
    ctx.blind_ids[(pair.model_id, pair.pair_id)] = mapping.get("blind_id")
    return blind_dir, mapping


def _saved(ctx: ReviewContext, pair: Pair, role: str) -> Record | None:
    """Return the last saved review of this model's pair for ``role``."""
    row = ctx.existing.get((pair.model_id, pair.pair_id, role))
    if row is None and pair.owns_legacy:
        # Rows written before reviews named their builder have no model.
        row = ctx.existing.get(("", pair.pair_id, role))
    return row


def _reusable(ctx: ReviewContext, pair: Pair, role: str) -> Record | None:
    """Return a saved review only if it saw the same blinded files."""
    row = _saved(ctx, pair, role)
    key = (pair.model_id, pair.pair_id)
    if row is None or row.get("blind_id") != ctx.blind_ids.get(key):
        return None
    return row


def _links(folder: str, names: list[str]) -> list[str]:
    """Return the ``names`` in ``folder`` that are links, for ``copytree``."""
    return [name for name in names if (Path(folder) / name).is_symlink()]


@contextlib.contextmanager
def review_copy(blind_dir: Path) -> Iterator[Path]:
    """Yield a private temp copy of a blinded pair's ``A/`` and ``B/``.

    The copy lives in the system temp directory, outside any repository, so a
    reviewer CLI cannot pick up project instructions (``AGENTS.md``,
    ``CLAUDE.md``) from parent folders, and cannot see the sealed mapping.
    Links are left out, so the copy never points a reviewer at another file.
    """
    with tempfile.TemporaryDirectory(prefix="blind-review-") as tmp:
        workdir = Path(tmp)
        for side in SIDES:
            shutil.copytree(blind_dir / side, workdir / side, ignore=_links)
        yield workdir


def _check_answer(
    call: CallResult, role: str, output_file: Path
) -> tuple[str, AuditorResult | JudgeResult | None]:
    """Classify one call as ``OK``, ``INVALID``, or ``ERROR``."""
    error_file = output_file.with_suffix(".error.txt")
    if call.error is not None:
        error_file.write_text(call.error + "\n", encoding="utf-8")
        return "ERROR", None
    try:
        if role == JUDGE_ROLE:
            return "OK", parse_judge_output(call.text)
        return "OK", parse_auditor_output(call.text)
    except ContractError as error:
        error_file.write_text(f"{error}\n", encoding="utf-8")
        return "INVALID", None


def run_review(
    ctx: ReviewContext, pair: Pair, role: str, prompt: str, blind_dir: Path
) -> Record:
    """Run one role on one pair, retrying a broken answer once.

    Args:
        ctx: Review context.
        pair: Pair under review.
        role: ``auditor_a``, ``auditor_b``, or ``judge``.
        prompt: Rendered prompt.
        blind_dir: Blinded pair folder to copy for this review.

    Returns:
        The review record (status ``OK``, ``INVALID``, or ``ERROR``).

    Raises:
        BudgetReachedError: Before any attempt whose unknown-call hold could
            pass the cap; the unfinished review is then not recorded.

    Time complexity:
        O(MAX_ATTEMPTS * call time).

    Space complexity:
        O(answer size).
    """
    spec = ctx.roles[role]
    pair_dir = ctx.pair_dir(pair)
    prompt_file = pair_dir / f"{role}-prompt.md"
    prompt_file.write_text(redact_run_dir(prompt, ctx.run_dir), encoding="utf-8")
    outcome = ReviewOutcome()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        output_file = pair_dir / f"{role}-attempt-{attempt}.txt"
        if ctx.running.stopped:
            raise ReviewStoppedError(role)
        call = _paid_call(ctx, spec, prompt_file, output_file, blind_dir)
        if ctx.running.stopped and call.error is not None:
            # Killed by the interrupt: charged, but not recorded, so a rerun
            # makes the review again.
            raise ReviewStoppedError(role)
        outcome.usages.append(call.usage)
        outcome.attempts = attempt
        outcome.raw_path = output_file.relative_to(ctx.run_dir).as_posix()
        if call.launch_error:
            # Retrying cannot help: the CLI never reached a model.
            output_file.with_suffix(".error.txt").write_text(
                f"{call.error}\n", encoding="utf-8"
            )
            outcome.status, outcome.parsed = LAUNCH_ERROR, None
            break
        outcome.status, outcome.parsed = _check_answer(call, role, output_file)
        if outcome.status == "OK":
            break
    return build_record(pair, spec, outcome)


def _paid_call(
    ctx: ReviewContext,
    spec: RoleSpec,
    prompt_file: Path,
    output_file: Path,
    blind_dir: Path,
) -> CallResult:
    """Make one reviewer call inside a budget hold that is always settled.

    The hold (the unknown-call ceiling) is taken before the call starts. The
    ``finally`` block settles it on every exit, ``KeyboardInterrupt``
    included: with the call's usage, with the unknown-call ceiling when the
    process started but its result was lost, or with nothing when it never
    started.

    Args:
        ctx: Review context with the budget.
        spec: Role that makes the call.
        prompt_file: Rendered prompt.
        output_file: Answer file for this attempt.
        blind_dir: Blinded pair to copy for the reviewer.

    Returns:
        The call result.

    Raises:
        BudgetReachedError: If the hold would let spend pass the cap; no
            call is made.
        OSError: If the copy or an output file cannot be written.

    Time complexity:
        O(call time + S) for the size S of the blinded pair.

    Space complexity:
        O(S) on disk for the private copy.
    """
    budget = ctx.budget
    hold = 0.0
    if budget is not None:
        hold = budget.unknown_call_usd
        if not budget.reserve(hold):
            raise BudgetReachedError(budget.refusal(hold))
    tracker = CallTracker()
    call: CallResult | None = None
    started = time.monotonic()
    try:
        with (
            review_copy(blind_dir) as workdir,
            tempfile.TemporaryDirectory(prefix="review-io-") as io_tmp,
        ):
            # The reviewer only ever sees temp paths; its files are copied
            # under the run directory once it has exited.
            io_dir = Path(io_tmp)
            temp_prompt = io_dir / "prompt.md"
            temp_output = io_dir / "answer.txt"
            shutil.copyfile(prompt_file, temp_prompt)
            try:
                call = run_harness(
                    spec,
                    workdir=workdir,
                    prompt_file=temp_prompt,
                    output_file=temp_output,
                    timeout_seconds=ctx.timeout_seconds,
                    rates=ctx.rates,
                    tracker=tracker,
                    env=reviewer_env(ctx.run_dir, workdir),
                    running=ctx.running,
                )
            finally:
                _keep_outputs(temp_output, output_file)
    finally:
        if budget is not None:
            if call is not None:
                usage: CallUsage | None = call.usage
            elif tracker.started:
                usage = CallUsage(None, None, estimated=True)  # result lost
            else:
                usage = None  # never started: nothing to charge
            elapsed = time.monotonic() - started
            budget.settle(spec.role, spec.model, usage, hold, elapsed)
    return call


def _keep_outputs(temp_output: Path, output_file: Path) -> None:
    """Copy a call's answer, stdout, and stderr files to their kept names."""
    for suffix in ("", ".stdout", ".stderr"):
        source = temp_output.with_suffix(suffix) if suffix else temp_output
        if source.is_file():
            target = output_file.with_suffix(suffix) if suffix else output_file
            shutil.copyfile(source, target)


def reviewer_env(run_dir: Path, workdir: Path) -> dict[str, str]:
    """Return the environment for a reviewer CLI, without the run directory.

    ``PWD`` is set to the private copy, ``OLDPWD`` is dropped, and so is any
    variable whose value names the run directory.

    Args:
        run_dir: The run directory, which must stay hidden.
        workdir: The reviewer's private working folder.

    Returns:
        A copy of ``os.environ`` with those changes.

    Raises:
        None.

    Time complexity:
        O(E) for E environment variables.

    Space complexity:
        O(E).
    """
    hidden = {str(run_dir.absolute()), str(run_dir.resolve())}
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in DROPPED_ENV and not any(h in value for h in hidden)
    }
    env["PWD"] = str(workdir)
    return env


def _launch_stop(ctx: ReviewContext, record: Record) -> ReviewLaunchError:
    """Return the error that stops the run after a ``LAUNCH_ERROR`` record."""
    role = str(record.get("role"))
    spec = ctx.roles[role]
    stored = Path(str(record.get("raw_path"))).with_suffix(".error.txt")
    error_file = _paths.path_in_run(ctx.run_dir, str(stored))
    reason = (
        error_file.read_text(encoding="utf-8").strip()
        if error_file.is_file()
        else "launch failed"
    )
    msg = (
        f"{record.get('pair_id')} {role}: reviewer CLI did not reach a model "
        f"({reason}). Check that the {spec.harness} command is installed and "
        "logged in, then rerun: finished reviews are kept and this one is "
        "retried. Charged $0.00."
    )
    return ReviewLaunchError(msg)


def _stop_reviews(ctx: ReviewContext, futures: list[Future[Record]]) -> None:
    """Kill the running reviewers, then save the reviews that had finished."""
    ctx.running.stop()
    wait(futures)
    for future in futures:
        if future.exception() is None:
            ctx.save(future.result())


def _run_auditors(
    ctx: ReviewContext, pair: Pair, prompt: str, blind_dir: Path
) -> dict[str, Record]:
    """Run both auditors in parallel; reuse records from an earlier run.

    Finished reviews are saved even when the other auditor fails or hits the
    budget cap; the error is raised after saving, a ``BudgetReachedError``
    first so the run stops with the budget exit code, then a
    ``ReviewLaunchError`` for a ``LAUNCH_ERROR`` review.
    """
    results: dict[str, Record] = {}
    futures: dict[str, Future[Record]] = {}
    with ThreadPoolExecutor(max_workers=len(AUDITOR_ROLES)) as pool:
        try:
            for role in AUDITOR_ROLES:
                earlier = _reusable(ctx, pair, role)
                if earlier is not None:
                    results[role] = earlier
                else:
                    futures[role] = pool.submit(
                        run_review, ctx, pair, role, prompt, blind_dir
                    )
            wait(futures.values())
        except KeyboardInterrupt:
            _stop_reviews(ctx, list(futures.values()))
            raise
    errors: list[RuntimeError | OSError] = []
    for role, future in futures.items():
        try:
            record = future.result()
        except (RuntimeError, OSError) as error:
            errors.append(error)
            continue
        ctx.save(record)
        results[role] = record
    errors.sort(key=lambda error: not isinstance(error, BudgetReachedError))
    if errors and isinstance(errors[0], BudgetReachedError):
        raise errors[0]
    for role in AUDITOR_ROLES:
        if role in futures and results.get(role, {}).get("status") == LAUNCH_ERROR:
            raise _launch_stop(ctx, results[role])
    if errors:
        raise errors[0]
    return {role: results[role] for role in AUDITOR_ROLES}


def strip_guess_lines(text: str) -> str:
    """Remove the ``GUESS`` contract lines from an auditor answer.

    Only lines that ``parse_auditor_output`` treats as GUESS lines are
    removed (see ``is_guess_contract_line``); a FINDING or prose line that
    mentions the word stays. The stored auditor record keeps its guess; only
    the judge's copy of the answer loses it.

    Args:
        text: Auditor answer.

    Returns:
        The answer without its guess lines.

    Raises:
        None.

    Time complexity:
        O(L), where L is the answer length.

    Space complexity:
        O(L).
    """
    kept = [line for line in text.splitlines() if not is_guess_contract_line(line)]
    return "\n".join(kept)


def _auditor_text(ctx: ReviewContext, record: Record) -> str:
    """Return an auditor's answer for the judge prompt, or a note if invalid."""
    if record.get("status") != "OK":
        return (
            f"(No valid review: this auditor's answer was {record.get('status')} "
            f"after {record.get('attempts')} attempt(s). Ignore it.)"
        )
    stored = _paths.path_in_run(ctx.run_dir, str(record["raw_path"]))
    raw = stored.read_text(encoding="utf-8")
    return strip_guess_lines(raw)


def _run_judge(
    ctx: ReviewContext,
    pair: Pair,
    values: dict[str, str],
    auditors: dict[str, Record],
    blind_dir: Path,
) -> Record:
    """Run the judge on both auditor reviews; skip it when neither is valid."""
    if not any(record.get("status") == "OK" for record in auditors.values()):
        note = ctx.pair_dir(pair) / f"{JUDGE_ROLE}-skipped.txt"
        note.write_text(
            "Judge not run: no auditor gave a valid review.\n", encoding="utf-8"
        )
        outcome = ReviewOutcome(raw_path=note.relative_to(ctx.run_dir).as_posix())
        record = build_record(pair, ctx.roles[JUDGE_ROLE], outcome)
    else:
        judge_values = dict(values)
        for role in AUDITOR_ROLES:
            judge_values[f"{role}_output"] = _auditor_text(ctx, auditors[role])
        prompt = render_prompt(ctx.templates[JUDGE_ROLE], judge_values)
        record = run_review(ctx, pair, JUDGE_ROLE, prompt, blind_dir)
    ctx.save(record)
    if record.get("status") == LAUNCH_ERROR:
        raise _launch_stop(ctx, record)
    return record


def _prompt_values(
    ctx: ReviewContext, pair: Pair, mapping: dict[str, object]
) -> dict[str, str]:
    """Return the shared placeholder values: task, evidence, blinding note."""
    task_prompt = (ctx.tasks_dir / pair.task_id / "prompt.md").read_text(
        encoding="utf-8"
    )
    code_only = mapping.get("strip_mode") == "code-only"
    return {
        "task_prompt": task_prompt,
        "evidence": render_evidence(pair, mapping, ctx.measurements),
        "blinding_note": CODE_ONLY_NOTE if code_only else "",
    }


def find_leaks(blind_dir: Path, mapping: dict[str, object]) -> dict[str, list[str]]:
    """Return the arm-revealing leaks of a blinded pair, per side.

    Combines the protocol markers that ``blind_pair`` reported in the sealed
    mapping's ``leaks`` with any instruction file (``CLAUDE.md``,
    ``SKILL.md``, any case, any depth) left in ``A/`` or ``B/``. A mapping
    without a ``leaks`` object counts as a leak on both sides, because the
    pair was never scanned.

    Args:
        blind_dir: Folder holding ``A/`` and ``B/``.
        mapping: Sealed mapping written by ``blind_pair``.

    Returns:
        ``{"A": [...], "B": [...]}``; both lists empty when the pair is clean.

    Raises:
        None.

    Time complexity:
        O(F + K) for F files in both sides and K reported leaks.

    Space complexity:
        O(K + I) for I instruction files found.
    """
    reported = mapping.get("leaks")
    leaks: dict[str, list[str]] = {side: [] for side in SIDES}
    for side in SIDES:
        items = reported.get(side) if isinstance(reported, dict) else None
        if not isinstance(reported, dict):
            leaks[side].append("blind_pair reported no leak scan")
        elif isinstance(items, list):
            leaks[side].extend(str(item) for item in items)
        elif items:
            leaks[side].append(str(items))
        root = blind_dir / side
        leaks[side].extend(
            f"instruction file: {path.relative_to(root).as_posix()}"
            for path in sorted(root.rglob("*"))
            if path.name.lower() in INSTRUCTION_FILE_NAMES
        )
    return leaks


def _leak_record(ctx: ReviewContext, pair: Pair, leaks: dict[str, list[str]]) -> Record:
    """Save and return the ``LEAK`` record that excludes a pair from review."""
    note = ctx.pair_dir(pair) / "leak.txt"
    note.write_text(
        "Pair not reviewed: the blinded copies reveal their arm.\n"
        + json.dumps(leaks, indent=2)
        + "\n",
        encoding="utf-8",
    )
    outcome = ReviewOutcome(
        status="LEAK", raw_path=note.relative_to(ctx.run_dir).as_posix()
    )
    # One pair-level record under the judge role: a rerun then skips the pair.
    record = build_record(pair, ctx.roles[JUDGE_ROLE], outcome)
    record["leaks"] = leaks
    ctx.save(record)
    return record


def review_pair(ctx: ReviewContext, pair: Pair) -> list[Record]:
    """Blind, audit, and judge one pair; return its review records.

    Saved reviews are reused only when they saw the same blinded files (their
    ``blind_id``); a pair that was blinded again with other code is reviewed
    again. A pair whose blinded copies leak their arm (see ``find_leaks``) is never
    sent to a reviewer; it gets one ``LEAK`` record with the leak lists.

    Args:
        ctx: Review context.
        pair: Pair to review.

    Returns:
        The pair's auditor and judge records (reused ones included).

    Raises:
        BudgetReachedError: When the cap stops the next model call; finished
            records are already saved.
        RuntimeError: If blinding fails.

    Time complexity:
        O(S + 3 * MAX_ATTEMPTS * call time), for submission size S.

    Space complexity:
        O(S) on disk.
    """
    if _saved(ctx, pair, JUDGE_ROLE) is not None:
        # A judged pair that is still sealed needs no new blinding.
        sealed = _blind_dir(ctx, pair) / MAPPING_NAME
        if sealed.is_file():
            mapping = _read_mapping(sealed, pair.pair_id)
            ctx.blind_ids[(pair.model_id, pair.pair_id)] = mapping.get("blind_id")
        else:
            ensure_blinded(ctx, pair)
        if _reusable(ctx, pair, JUDGE_ROLE) is not None:
            return [
                row
                for role in (*AUDITOR_ROLES, JUDGE_ROLE)
                if (row := _reusable(ctx, pair, role)) is not None
            ]
    blind_dir, mapping = ensure_blinded(ctx, pair)
    leaks = find_leaks(blind_dir, mapping)
    if any(leaks.values()):
        return [_leak_record(ctx, pair, leaks)]
    values = _prompt_values(ctx, pair, mapping)
    auditor_prompt = render_prompt(ctx.templates["auditor"], values)
    auditors = _run_auditors(ctx, pair, auditor_prompt, blind_dir)
    judge = _run_judge(ctx, pair, values, auditors, blind_dir)
    return [*auditors.values(), judge]


def dry_run_pair(ctx: ReviewContext, pair: Pair) -> None:
    """Blind a pair, write its rendered prompts, and print the commands.

    No model is called and nothing is added to ``reviews.jsonl`` or
    ``spend.jsonl``. The judge prompt holds placeholder auditor text.

    Args:
        ctx: Review context.
        pair: Pair to prepare.

    Returns:
        None.

    Raises:
        RuntimeError: If blinding fails.

    Time complexity:
        O(S) for submission size S.

    Space complexity:
        O(S) on disk.
    """
    blind_dir, mapping = ensure_blinded(ctx, pair)
    leaks = find_leaks(blind_dir, mapping)
    if any(leaks.values()):
        print(f"DRY-RUN {pair.label}: LEAK, would not be reviewed: {leaks}")
        return
    values = _prompt_values(ctx, pair, mapping)
    pair_dir = ctx.pair_dir(pair)
    auditor_prompt = redact_run_dir(
        render_prompt(ctx.templates["auditor"], values), ctx.run_dir
    )
    for role in AUDITOR_ROLES:
        (pair_dir / f"{role}-prompt.md").write_text(auditor_prompt, encoding="utf-8")
        values[f"{role}_output"] = f"(dry run: the {role} answer goes here)"
    judge_prompt = redact_run_dir(
        render_prompt(ctx.templates[JUDGE_ROLE], values), ctx.run_dir
    )
    (pair_dir / f"{JUDGE_ROLE}-prompt.md").write_text(judge_prompt, encoding="utf-8")
    for role in (*AUDITOR_ROLES, JUDGE_ROLE):
        command = render_command(
            ctx.roles[role],
            workdir=Path(f"<private copy of {blind_dir}>"),
            prompt_file=pair_dir / f"{role}-prompt.md",
            output_file=pair_dir / f"{role}-attempt-1.txt",
        )
        print(f"DRY-RUN {pair.label} {role}: {command}")


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #


def _positive_int(text: str) -> int:
    """Parse an argparse value that must be a whole number of at least 1."""
    value = int(text)
    if value < 1:
        msg = f"must be at least 1, got {value}"
        raise argparse.ArgumentTypeError(msg)
    return value


def build_parser() -> argparse.ArgumentParser:
    """Build the ``review-pairs.py`` argument parser."""
    parser = argparse.ArgumentParser(
        description="Blind dual-auditor review and judge for benchmark pairs."
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--budget-usd", type=float, required=True)
    parser.add_argument(
        "--budget-run-dirs",
        nargs="+",
        type=Path,
        default=[],
        metavar="DIR",
        help="other run dirs of the campaign whose spend counts toward the cap "
        "(each must exist); --run-dir is always included",
    )
    parser.add_argument(
        "--unknown-trial-usd",
        type=float,
        default=None,
        help="cost charged for a build trial with unknown cost (default: 1.00)",
    )
    parser.add_argument("--codex-usd-per-mtok-in", type=float, default=None)
    parser.add_argument("--codex-usd-per-mtok-out", type=float, default=None)
    parser.add_argument(
        "--codex-usd-per-mtok-cached",
        type=float,
        default=None,
        help="price of cached Codex input (default: billed as plain input)",
    )
    parser.add_argument("--only-pair", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--strip-mode",
        choices=STRIP_MODES,
        default=DEFAULT_STRIP_MODE,
        help=(
            "how blinding prepares each pair: code-only (default) also removes "
            "both sides' own tests, notes, comments, and docstrings"
        ),
    )
    parser.add_argument("--tasks-dir", type=Path, default=DEFAULT_TASKS_DIR)
    parser.add_argument("--timeout-seconds", type=_positive_int, default=1800)
    parser.add_argument(
        "--unknown-call-usd",
        type=float,
        default=DEFAULT_UNKNOWN_CALL_USD,
        help="spend charged for a call whose cost cannot be determined",
    )
    return parser


def uses_codex(spec: RoleSpec) -> bool:
    """Return True when a role's command runs the Codex CLI (token-priced).

    Any word of the command counts, so an ``env VAR=1`` prefix or a quoted or
    absolute path cannot hide Codex from the price check.
    """
    return any(
        Path(word).name == "codex" for word in COMMAND_WORD_RE.findall(spec.command)
    )


def _check_spend_inputs(args: argparse.Namespace, ctx: ReviewContext) -> None:
    """Require Codex prices, a sane cap, and a sane ceiling before any paid call."""
    if not math.isfinite(args.budget_usd) or args.budget_usd < 0:
        msg = "--budget-usd must be a finite number >= 0"
        raise ValueError(msg)
    if not math.isfinite(args.unknown_call_usd) or args.unknown_call_usd < 0:
        msg = "--unknown-call-usd must be a finite number >= 0"
        raise ValueError(msg)
    codex_roles = [role for role, spec in ctx.roles.items() if uses_codex(spec)]
    if codex_roles and ctx.rates is None:
        msg = (
            f"role(s) {', '.join(codex_roles)} use the Codex CLI, which reports "
            "tokens but no cost: pass --codex-usd-per-mtok-in and "
            "--codex-usd-per-mtok-out"
        )
        raise ValueError(msg)


def _campaign_spent(args: argparse.Namespace) -> float:
    """Return the campaign spend so far over ``--run-dir`` and ``--budget-run-dirs``.

    Raises:
        ValueError: If a spend file is malformed, the ceiling is invalid, or a
            ``--budget-run-dirs`` entry is missing or not a directory (a typo
            there would otherwise drop that run's spend from the cap).
    """
    spend_mod = _load_sibling("uplift-spend.py")
    ceiling = (
        float(spend_mod.DEFAULT_UNKNOWN_TRIAL_USD)
        if args.unknown_trial_usd is None
        else float(args.unknown_trial_usd)
    )
    if not math.isfinite(ceiling) or ceiling < 0:
        msg = "--unknown-trial-usd must be a finite number >= 0"
        raise ValueError(msg)
    spend_mod.require_run_dirs(args.budget_run_dirs)
    run_dirs = [args.run_dir, *args.budget_run_dirs]
    return float(spend_mod.campaign_total(run_dirs, ceiling))


def _rates(args: argparse.Namespace) -> tuple[float, ...] | None:
    """Return the per-Mtok prices (in, out[, cached in]), or None if not given."""
    rate_in, rate_out = args.codex_usd_per_mtok_in, args.codex_usd_per_mtok_out
    if (rate_in is None) != (rate_out is None):
        msg = "give both --codex-usd-per-mtok-in and --codex-usd-per-mtok-out"
        raise ValueError(msg)
    rate_cached = args.codex_usd_per_mtok_cached
    if rate_in is None or rate_out is None:
        if rate_cached is not None:
            msg = "--codex-usd-per-mtok-cached needs the input and output prices"
            raise ValueError(msg)
        return None
    # A NaN price makes every cost NaN, and a NaN spend never reaches the cap.
    given = (("in", rate_in), ("out", rate_out), ("cached", rate_cached))
    for name, rate in given:
        if rate is not None and (not math.isfinite(rate) or rate < 0):
            msg = f"--codex-usd-per-mtok-{name} must be a finite number >= 0"
            raise ValueError(msg)
    if rate_cached is None:
        return float(rate_in), float(rate_out)
    return float(rate_in), float(rate_out), float(rate_cached)


def _select_pairs(args: argparse.Namespace) -> list[Pair]:
    """Find reviewable pairs, report skipped ones, apply ``--only-pair``."""
    pairs, skipped = find_pairs(args.run_dir)
    for note in skipped:
        print(f"SKIP {note}", file=sys.stderr)
    if args.only_pair is not None:
        pairs = [pair for pair in pairs if pair.pair_id == args.only_pair]
        if not pairs:
            msg = f"no reviewable pair with pair_id {args.only_pair!r}"
            raise ValueError(msg)
    missing = [
        pair.task_id
        for pair in pairs
        if not (args.tasks_dir / pair.task_id / "prompt.md").is_file()
    ]
    if missing:
        msg = f"task prompt.md not found under {args.tasks_dir}: {sorted(set(missing))}"
        raise ValueError(msg)
    return pairs


def _build_context(args: argparse.Namespace, blind_fn: BlindFn | None) -> ReviewContext:
    """Load the profile, templates, measurements, and earlier reviews."""
    # A LAUNCH_ERROR review never reached a model: leave it out so it is retried.
    existing = {
        (
            str(row.get("builder_model_id") or ""),
            str(row.get("pair_id")),
            str(row.get("role")),
        ): row
        for row in read_jsonl(args.run_dir / "reviews.jsonl")
        if row.get("status") != LAUNCH_ERROR
    }
    return ReviewContext(
        run_dir=args.run_dir,
        tasks_dir=args.tasks_dir,
        roles=load_profile(args.profile),
        blind_fn=blind_fn or _load_sibling("blind-pair.py").blind_pair,
        templates={
            "auditor": (TEMPLATE_DIR / "auditor-prompt.md").read_text(encoding="utf-8"),
            JUDGE_ROLE: (TEMPLATE_DIR / "judge-prompt.md").read_text(encoding="utf-8"),
        },
        measurements=read_jsonl(args.run_dir / "measurements.jsonl"),
        existing=existing,
        rates=_rates(args),
        timeout_seconds=args.timeout_seconds,
        strip_mode=args.strip_mode,
        # An injected blinding function is a stand-in with nothing to grade.
        verify_fn=None if blind_fn else verify_stripped,
    )


def _review_all(ctx: ReviewContext, pairs: list[Pair]) -> int:
    """Review every pair and return the exit code."""
    failed = False
    for pair in pairs:
        try:
            records = review_pair(ctx, pair)
        except BudgetReachedError as error:
            print(f"STOP {error}", file=sys.stderr)
            return 3
        except ReviewLaunchError as error:
            print(f"STOP launch failure: {error}", file=sys.stderr)
            return 4
        except (RuntimeError, OSError) as error:
            print(f"ERROR {pair.pair_id} [{pair.model_id}]: {error}", file=sys.stderr)
            failed = True
            continue
        bad = [r for r in records if r.get("status") != "OK"]
        failed = failed or bool(bad)
        # Flushed so a redirected log shows each pair as it finishes.
        print(
            f"{pair.pair_id} [{pair.model_id}]: "
            + ", ".join(f"{r.get('role')}={r.get('status')}" for r in records),
            flush=True,
        )
    return 1 if failed else 0


def main(argv: list[str] | None = None, *, blind_pair_fn: BlindFn | None = None) -> int:
    """CLI entry point.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``).
        blind_pair_fn: Replacement for ``blind_pair`` from
            ``scripts/blind-pair.py``, for tests.

    Returns:
        Exit code: 0 done, 1 some reviews invalid or failed, 2 bad input,
        3 budget reached, 4 a reviewer CLI could not start or log in.

    Raises:
        None.

    Time complexity:
        O(P * review time) for P pairs.

    Space complexity:
        O(P) records plus raw outputs on disk.
    """
    args = build_parser().parse_args(argv)
    try:
        # Code-only blinding grades each stripped copy before any review.
        if args.strip_mode == "code-only" and not args.dry_run:
            _load_sibling("jail.py").require_jail()
        _paths.refuse_outward_links(args.run_dir)
        ctx = _build_context(args, blind_pair_fn)
        pairs = _select_pairs(args)
        if not args.dry_run:
            _check_spend_inputs(args, ctx)
            ctx.budget = Budget(
                args.run_dir / "spend.jsonl",
                args.budget_usd,
                args.unknown_call_usd,
                spent_usd=_campaign_spent(args),
            )
    except (ValueError, OSError, RuntimeError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 2
    if args.dry_run:
        try:
            for pair in pairs:
                dry_run_pair(ctx, pair)
        except (OSError, RuntimeError) as error:
            print(f"ERROR {error}", file=sys.stderr)
            return 2
        return 0
    return _review_all(ctx, pairs)


if __name__ == "__main__":
    raise SystemExit(main())
