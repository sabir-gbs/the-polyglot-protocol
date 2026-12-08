"""Paired multi-seed A/B benchmark orchestrator for The Polyglot Protocol.

Executes matched ``(task_id, seed)`` pairs across selected arms
(``baseline``, optional neutral ``baseline-retry`` control, and ``treatment``)
in deterministic counterbalanced/randomized order, assigns a shared ``pair_id``,
writes schema-valid JSONL records, and summarizes uplift via
``scripts/analyze-results.py``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
# Match ``scripts/run-trial.py`` defaults.
DEFAULT_AGENT_TIMEOUT_S = 300
DEFAULT_EFFORT = "medium"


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


def build_schedule(
    tasks: list[str],
    arms: list[str],
    seeds: list[int],
    *,
    shuffle_seed: int = 42,
) -> list[tuple[str, str, int, str]]:
    """Build a counterbalanced execution schedule of ``(task_id, arm, seed, pair_id)``.

    Args:
        tasks: Ordered list of eval task IDs.
        arms: Arms to execute for every ``(task_id, seed)`` pair.
        seeds: List of integer seeds per task.
        shuffle_seed: Deterministic PRNG seed for randomizing arm order per pair.

    Returns:
        List of ``(task_id, arm, seed, pair_id)`` tuples.

    Raises:
        None.

    Time complexity:
        O(T * S * A), where T is tasks, S is seeds, and A is arms.

    Space complexity:
        O(T * S * A).
    """
    rng = random.Random(shuffle_seed)  # noqa: S311
    schedule: list[tuple[str, str, int, str]] = []
    for task_id in tasks:
        for seed in seeds:
            pair_id = f"{task_id}:seed-{seed}"
            pair_arms = list(arms)
            rng.shuffle(pair_arms)
            for arm in pair_arms:
                schedule.append((task_id, arm, seed, pair_id))
    return schedule


def _check_schedule(tasks: list[str], arms: list[str], seeds: list[int]) -> None:
    """Refuse a value listed twice: it would run the same trial again.

    Raises:
        ValueError: Naming the flag and the repeated values.
    """
    listed: tuple[tuple[str, list[str]], ...] = (
        ("--tasks", tasks),
        ("--arms", arms),
        ("--seeds", [str(seed) for seed in seeds]),
    )
    for flag, values in listed:
        repeated = sorted(v for v, n in Counter(values).items() if n > 1)
        if repeated:
            msg = f"{flag} lists {', '.join(repeated)} more than once"
            raise ValueError(msg)


def _check_append(
    out_path: Path | None, schedule: list[tuple[str, str, int, str]], model_id: str
) -> None:
    """Refuse to append a trial that ``out_path`` already records.

    Raises:
        ValueError: Naming the first recorded trial, or if a line of
            ``out_path`` is not a JSON object.
    """
    if out_path is None or not out_path.is_file():
        return
    done: set[tuple[object, object, object]] = set()
    for line in out_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row: object = json.loads(line)
        if not isinstance(row, dict):
            msg = f"{out_path}: a line is not a JSON object"
            raise ValueError(msg)
        if row.get("model_id") == model_id:
            done.add((row.get("task_id"), row.get("seed"), row.get("arm")))
    for task_id, arm, seed, _ in schedule:
        if (task_id, seed, arm) in done:
            msg = (
                f"--append: {out_path} already has {task_id} seed {seed} {arm} "
                f"for {model_id}; drop it from the schedule or use a new --out"
            )
            raise ValueError(msg)


def crashed_trials_path(out_path: Path) -> Path:
    """Return the sidecar JSONL holding crashed trials next to ``out_path``.

    For ``records.jsonl`` this is ``records.crashed.jsonl``. Each line is
    ``{"task_id", "arm", "seed", "pair_id", "model_id", "error", "usage",
    "launch_error", "budget_stop"}``, where ``usage`` has the trial-record
    ``usage`` shape or is null, ``launch_error`` is True when the builder
    never reached a model (it could not start or was not logged in), and
    ``budget_stop`` is True when a repair attempt was not started because it
    could pass the campaign cap.

    Args:
        out_path: The suite's records JSONL path.

    Returns:
        Sidecar path in the same directory.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    return out_path.with_name(f"{out_path.stem}.crashed.jsonl")


class BudgetReachedError(RuntimeError):
    """Raised before a trial that could take campaign spend past the cap."""


def _budget_dirs(
    spend_mod: ModuleType,
    out_path: Path | None,
    budget_usd: float | None,
    budget_run_dirs: list[Path],
) -> list[Path]:
    """Return the campaign's run dirs (the current one first), or ``[]``.

    The current run dir may be new; every listed earlier run dir must exist,
    so a mistyped path cannot silently drop its spend from the cap.

    Raises:
        ValueError: If a budget is set but ``out_path`` is not
            ``<run-dir>/records.jsonl``, where the spend helper reads it; if
            ``budget_run_dirs`` is given without a budget; or if a listed run
            dir is missing or not a directory.
    """
    if budget_usd is None:
        if budget_run_dirs:
            msg = "error: --budget-run-dirs needs --budget-usd"
            raise ValueError(msg)
        return []
    spend_mod.require_run_dirs(budget_run_dirs)
    if out_path is None or out_path.name != "records.jsonl":
        msg = (
            "error: --budget-usd needs --out <run-dir>/records.jsonl so this "
            "run's builder spend counts toward the cap"
        )
        raise ValueError(msg)
    return [out_path.parent, *budget_run_dirs]


def _check_budget(
    spend_mod: ModuleType,
    run_dirs: list[Path],
    budget_usd: float,
    unknown_trial_usd: float,
    next_trial: str,
) -> float:
    """Refuse the next trial when spend plus one trial ceiling passes the cap.

    Returns:
        The campaign total so far, in USD.

    Raises:
        BudgetReachedError: If ``campaign total + unknown_trial_usd`` is above
            ``budget_usd``.
    """
    total = float(spend_mod.campaign_total(run_dirs, unknown_trial_usd))
    # Written to fail closed: a NaN total stops the suite.
    if not total + unknown_trial_usd <= budget_usd + 1e-9:
        msg = (
            f"budget reached: campaign spend ${total:.2f} plus the next-trial "
            f"ceiling ${unknown_trial_usd:.2f} would pass the ${budget_usd:.2f} "
            f"cap; stopping before {next_trial}. Records already written are kept."
        )
        raise BudgetReachedError(msg)
    return total


CRASH_EXIT = 4
LAUNCH_HINT = (
    "the builder never reached a model: check that --agent-cmd starts from the "
    "trial workspace (name repo scripts as {repo_root}/scripts/...) and that "
    "its CLI is logged in"
)


def _crash_note(exc: RuntimeError, crashed_path: Path | None) -> str:
    """Return the stderr diagnostic for a trial crash that stopped the suite."""
    where = f"; its spend is in {crashed_path}" if crashed_path is not None else ""
    if getattr(exc, "launch_error", False):
        return f"STOP builder launch failure: {exc}\n{LAUNCH_HINT}{where}."
    return (
        f"STOP trial crashed: {exc}{where}. Rerun with --continue-on-crash to "
        "log crashed trials and finish the others."
    )


def _log_crash(
    exc: RuntimeError,
    out_path: Path | None,
    trial: dict[str, object],
    *,
    continue_on_crash: bool,
) -> None:
    """Log a crashed trial's spend, then stop the suite unless it may go on.

    Args:
        exc: The ``TrialCrashedError`` (from the loaded ``run-trial.py``).
        out_path: Suite records path, or None (then nothing is logged).
        trial: Trial identity: task, arm, seed, pair and model.
        continue_on_crash: Whether an ordinary crash lets the suite go on.

    Returns:
        None when the suite goes on with the next trial.

    Raises:
        BudgetReachedError: If a repair was refused by the budget.
        RuntimeError: ``exc`` itself for a launch failure, or for any crash
            without ``continue_on_crash``.
    """
    launch_error = bool(getattr(exc, "launch_error", False))
    budget_stop = bool(getattr(exc, "budget_stop", False))
    if out_path is not None:
        _append_crashed_trial(
            crashed_trials_path(out_path),
            {
                **trial,
                "error": str(exc),
                "usage": getattr(exc, "usage", None),
                "launch_error": launch_error,
                "budget_stop": budget_stop,
            },
        )
    if budget_stop:
        msg = f"{exc}. Records already written are kept."
        raise BudgetReachedError(msg) from exc
    if launch_error or not continue_on_crash:
        raise exc


def _append_crashed_trial(path: Path, entry: dict[str, object]) -> None:
    """Append one crashed-trial line to the sidecar file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def _keep_dirs(
    schedule: list[tuple[str, str, int, str]],
    keep_root: Path | None,
    model_id: str,
    paths_mod: ModuleType,
) -> list[Path | None]:
    """Return each scheduled trial's kept-workspace folder (or None).

    Folders are ``<keep_root>/<model>/<task>/<pair>/<arm>`` with every part
    slugged (``uplift-paths.py``), so two models share a keep directory
    without colliding and no folder holds a ``:``.

    Raises:
        FileExistsError: If any folder already exists, or two trials map to
            one folder, so a rerun never mixes new workspaces with old ones.
    """
    if keep_root is None:
        return [None] * len(schedule)
    dirs: list[Path] = [
        paths_mod.workspace_dir(keep_root, model_id, task, pair, arm)
        for task, arm, _seed, pair in schedule
    ]
    if len(set(dirs)) != len(dirs):
        msg = (
            "error: two trials map to the same --keep-workspaces folder; "
            "task or pair ids differ only in characters a folder name drops"
        )
        raise FileExistsError(msg)
    existing = [str(d) for d in dirs if d.exists()]
    if existing:
        msg = (
            f"error: --keep-workspaces folders already exist: {existing[:3]}; "
            "choose a new keep directory"
        )
        raise FileExistsError(msg)
    return list(dirs)


def _require_containment(
    trial_mod: ModuleType,
    isolation: str,
    docker_image: str | None,
    allow_host_repo_access: bool,
) -> None:
    """Refuse a suite whose builders could read the grader's files.

    Raises:
        ValueError: If ``isolation`` is uncontained without the opt-in, or
            the ``sandbox`` cannot run on this host.
    """
    if docker_image:
        return
    if isolation in trial_mod.UNCONTAINED_ISOLATION and not allow_host_repo_access:
        msg = (
            f"error: --isolation {isolation} leaves the repository readable by "
            "the builder, so it can read every task's reference/ and "
            "hidden-tests/. Use --isolation sandbox (the default) or "
            "--docker-image, or pass --allow-host-repo-access to run "
            "uncontained anyway (records and the report flag it)."
        )
        raise ValueError(msg)
    if isolation == trial_mod.SANDBOX_ISOLATION:
        trial_mod.require_sandbox()


def run_ab_suite(
    tasks: list[str],
    arms: list[str],
    seeds: list[int],
    agent_cmd: str,
    *,
    model_id: str,
    provider: str,
    cohort: str = "small-fast",
    temperature: float | None = None,
    max_output_tokens: int = 4096,
    out_path: Path | None = None,
    docker_image: str | None = None,
    docker_network: str = "none",
    isolation: str = "sandbox",
    allow_host_repo_access: bool = False,
    shuffle_seed: int = 42,
    append: bool = False,
    max_repairs: int = 3,
    agent_timeout_seconds: int = DEFAULT_AGENT_TIMEOUT_S,
    effort: str = DEFAULT_EFFORT,
    keep_workspaces: Path | None = None,
    baseline_gates_mode: str = "full",
    budget_usd: float | None = None,
    budget_run_dirs: list[Path] | None = None,
    unknown_trial_usd: float | None = None,
    continue_on_crash: bool = False,
    root: Path = ROOT,
) -> dict[str, object]:
    """Run all paired trials in ``schedule`` and return analyzed uplift summary.

    Args:
        tasks: Eval task IDs to run.
        arms: Experiment arms (e.g., ``["baseline", "treatment"]``).
        seeds: Random seeds per task (recommended ``>= 5``).
        agent_cmd: Agent command template passed to ``scripts/run-trial.py``.
        model_id: Exact model identifier.
        provider: Model provider identifier.
        cohort: Model cohort classification.
        temperature: Sampling temperature, or None when not controlled.
        max_output_tokens: Output token budget.
        out_path: Optional JSONL output file path.
        docker_image: Optional Docker image for workspace-only filesystem sandbox.
        docker_network: Docker network mode when ``docker_image`` is set.
        isolation: Builder isolation (``sandbox`` by default). ``home`` and
            ``cli-native`` leave every task's ``reference/`` and
            ``hidden-tests/`` readable, so they need ``allow_host_repo_access``
            unless ``docker_image`` is set.
        allow_host_repo_access: Run an uncontained isolation mode anyway; each
            record then has ``host_repo_access: true`` and the report flags it.
        shuffle_seed: Deterministic seed controlling arm order randomization.
        append: Allow adding records to a non-empty ``out_path`` (for example
            to add seeds to an earlier run). Off by default so a rerun never
            silently mixes into old results.
        max_repairs: Repair attempts per trial after the first (0-3). With
            ``0`` each record is the first attempt, so its ``G4_tests``
            status is pass@1 on G4.
        agent_timeout_seconds: Wall-clock limit for each agent attempt.
        effort: Builder reasoning effort passed to every trial.
        baseline_gates_mode: ``full``, or ``minimal`` to leave lint, type and
            banned-pattern rules out of the baseline arms' ``GATES.md``.
        keep_workspaces: Optional directory; each finished workspace is copied
            to ``<keep_workspaces>/<model>/<task_id>/<pair_id>/<arm>/``, each
            part slugged so no folder holds a ``:``.
        budget_usd: Optional campaign cap in USD. Before each trial the
            campaign total (``scripts/uplift-spend.py`` over this run's
            directory and ``budget_run_dirs``) plus ``unknown_trial_usd`` must
            not pass it, and before each repair attempt the trial's spend so
            far plus ``unknown_trial_usd`` must fit in what was left. Needs
            ``out_path`` named ``records.jsonl``.
        budget_run_dirs: Earlier run dirs of the same campaign (tuning rounds).
            Each must exist as a directory; only this run's own dir may be new.
        unknown_trial_usd: Ceiling for a trial with unknown cost, also used as
            the expected cost of the next trial (default from the helper).
        continue_on_crash: Log a crashed trial to
            ``crashed_trials_path(out_path)`` and go on with the next one,
            instead of stopping. A launch failure still stops the suite,
            because every later trial would fail the same way.
        root: Repository root directory.

    Returns:
        Summary dictionary produced by ``scripts/analyze-results.py``, plus
        ``crashed_trials``: the number of trials this run logged as crashed
        (0 unless ``continue_on_crash``).

    Raises:
        RuntimeError: If a trial crashes (``TrialCrashedError``, for example a
            schema-invalid record or changed grader files) and
            ``continue_on_crash`` is False, or the builder cannot reach a
            model (``launch_error=True``) on its first attempt. The trial's
            spend is first appended to ``crashed_trials_path(out_path)``.
        ValueError: If ``max_repairs`` is outside 0-3; a budget is set
            without ``out_path`` named ``records.jsonl``; ``budget_usd`` or
            ``unknown_trial_usd`` is not a finite number >= 0; the isolation
            leaves the repo readable without ``allow_host_repo_access``; the
            ``sandbox`` cannot run on this host (``SandboxUnavailableError``);
            ``budget_run_dirs`` is given without a budget; or a listed run dir
            is missing or not a directory.
        BudgetReachedError: Before a trial, or a repair attempt, that could
            pass ``budget_usd``; records already written stay intact, and a
            trial stopped mid-way is logged to ``crashed_trials_path``.
        FileExistsError: If ``out_path`` already holds records and ``append``
            is False, or a kept-workspace folder for this schedule already
            exists (checked before any trial runs).

    Time complexity:
        O(T * S * A * R), where R <= 4 attempts per trial.

    Space complexity:
        O(T * S * A) for collected records.
    """
    if (
        out_path is not None
        and not append
        and out_path.is_file()
        and out_path.stat().st_size > 0
    ):
        msg = (
            f"error: {out_path} already contains results; choose a new --out "
            "file or pass --append to add to it"
        )
        raise FileExistsError(msg)
    _check_schedule(tasks, arms, seeds)
    _check_append(out_path, build_schedule(tasks, arms, seeds), model_id)
    trial_mod = _load_sibling("run-trial.py", root)
    _require_containment(trial_mod, isolation, docker_image, allow_host_repo_access)
    analyzer_mod = _load_sibling("analyze-results.py", root)
    spend_mod = _load_sibling("uplift-spend.py", root)
    trial_ceiling = (
        float(spend_mod.DEFAULT_UNKNOWN_TRIAL_USD)
        if unknown_trial_usd is None
        else unknown_trial_usd
    )
    if budget_usd is not None:
        spend_mod.require_finite_non_negative("--budget-usd", budget_usd)
    spend_mod.require_finite_non_negative("--unknown-trial-usd", trial_ceiling)
    budget_dirs = _budget_dirs(
        spend_mod, out_path, budget_usd, list(budget_run_dirs or [])
    )
    schedule = build_schedule(tasks, arms, seeds, shuffle_seed=shuffle_seed)
    keep_dirs = _keep_dirs(
        schedule, keep_workspaces, model_id, _load_sibling("uplift-paths.py", root)
    )
    records: list[dict[str, object]] = []
    crashed = 0

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)

    for (task_id, arm, seed, pair_id), keep_dir in zip(
        schedule, keep_dirs, strict=True
    ):
        remaining: float | None = None
        if budget_usd is not None:
            spent = _check_budget(
                spend_mod, budget_dirs, budget_usd, trial_ceiling, f"{pair_id} {arm}"
            )
            remaining = budget_usd - spent
        try:
            rec: dict[str, object] = trial_mod.run_single_trial(
                task_id,
                arm,
                agent_cmd,
                model_id=model_id,
                provider=provider,
                cohort=cohort,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                seed=seed,
                pair_id=pair_id,
                docker_image=docker_image,
                docker_network=docker_network,
                isolation=isolation,
                max_repairs=max_repairs,
                agent_timeout_seconds=agent_timeout_seconds,
                effort=effort,
                keep_workspace=keep_dir,
                baseline_gates_mode=baseline_gates_mode,
                budget_remaining_usd=remaining,
                repair_reserve_usd=trial_ceiling,
                root=root,
            )
        except trial_mod.TrialCrashedError as exc:
            _log_crash(
                exc,
                out_path,
                {
                    "task_id": task_id,
                    "arm": arm,
                    "seed": seed,
                    "pair_id": pair_id,
                    "model_id": model_id,
                },
                continue_on_crash=continue_on_crash,
            )
            crashed += 1
            print(f"CRASHED {pair_id} {arm}: {exc}", file=sys.stderr, flush=True)
            continue
        except KeyboardInterrupt as exc:
            usage = getattr(exc, "usage", None)
            if out_path is not None and usage is not None:
                _append_crashed_trial(
                    crashed_trials_path(out_path),
                    {
                        "task_id": task_id,
                        "arm": arm,
                        "seed": seed,
                        "pair_id": pair_id,
                        "model_id": model_id,
                        "error": "interrupted",
                        "usage": usage,
                        "launch_error": False,
                        "budget_stop": False,
                    },
                )
            raise
        records.append(rec)
        if out_path is not None:
            with out_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    summary: dict[str, object] = analyzer_mod.summarize_records(records)
    summary["crashed_trials"] = crashed
    return summary


def _require_clean_git(root: Path) -> None:
    """Refuse to start when the harness checkout has uncommitted changes.

    Fails closed: raises ``ValueError`` when ``git status`` cannot run or lists
    any change. Inherited ``GIT_DIR``/``GIT_WORK_TREE`` are dropped so that
    ``root`` itself is the checkout inspected.
    """
    env = {
        name: value
        for name, value in os.environ.items()
        if name not in {"GIT_DIR", "GIT_WORK_TREE"}
    }
    command = ["git", "-C", str(root), "status", "--porcelain"]
    # A user's ``status.showUntrackedFiles=no`` must not hide new files.
    command.append("--untracked-files=normal")
    try:
        # Fixed git argv with no shell; the only variable part is this checkout.
        proc = subprocess.run(  # noqa: S603
            command, capture_output=True, text=True, check=False, env=env
        )
    except OSError as exc:
        msg = f"--require-clean-git: git status failed: {exc}"
        raise ValueError(msg) from exc
    if proc.returncode != 0:
        msg = f"--require-clean-git: git status failed: {proc.stderr.strip()}"
        raise ValueError(msg)
    if proc.stdout.strip():
        msg = f"--require-clean-git: {root} has uncommitted changes:\n{proc.stdout}"
        raise ValueError(msg.rstrip())


def _positive_int(text: str) -> int:
    """Parse an argparse value that must be a whole number of at least 1."""
    value = int(text)
    if value < 1:
        msg = f"must be at least 1, got {value}"
        raise argparse.ArgumentTypeError(msg)
    return value


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``run-ab-suite.py``."""
    parser = argparse.ArgumentParser(
        description="Run counterbalanced paired A/B eval suites across tasks and seeds."
    )
    parser.add_argument(
        "--tasks",
        nargs="+",
        required=True,
        help="one or more task IDs under evals/tasks/",
    )
    parser.add_argument(
        "--arms",
        nargs="+",
        default=["baseline", "treatment"],
        choices=("baseline", "baseline-retry", "treatment"),
        help="arms to pair per (task, seed) (default: baseline treatment)",
    )
    parser.add_argument(
        "--seeds",
        nargs="+",
        type=int,
        default=[0, 1, 2, 3, 4],
        help="seeds per task (default: 0 1 2 3 4)",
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
    parser.add_argument("--docker-image", default=None)
    parser.add_argument("--docker-network", default="none")
    parser.add_argument(
        "--isolation",
        choices=("sandbox", "home", "cli-native"),
        default="sandbox",
        help="sandbox (default) hides the repo from the builder with bubblewrap; "
        "home and cli-native leave reference/ and hidden-tests/ readable and "
        "need --allow-host-repo-access",
    )
    parser.add_argument(
        "--allow-host-repo-access",
        action="store_true",
        help="run an uncontained --isolation anyway; records and the report flag it",
    )
    parser.add_argument(
        "--max-repairs",
        type=int,
        choices=(0, 1, 2, 3),
        default=3,
        help="repair attempts per trial after the first (default: 3; "
        "0 makes each record's G4 status pass@1 on G4)",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--shuffle-seed",
        type=int,
        default=42,
        help="seed for the arm order inside each pair (default: 42)",
    )
    parser.add_argument(
        "--append",
        action="store_true",
        help="add records to an existing non-empty --out file instead of refusing",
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
        "--keep-workspaces",
        type=Path,
        default=None,
        metavar="DIR",
        help="copy each finished workspace to DIR/<model>/<task>/<pair_id>/<arm>/ "
        "(each part with ':' and other unsafe characters replaced by '__')",
    )
    parser.add_argument(
        "--budget-usd",
        type=float,
        default=None,
        help="campaign spend cap; stop (exit 3) before a trial that could pass it",
    )
    parser.add_argument(
        "--budget-run-dirs",
        nargs="+",
        type=Path,
        default=[],
        metavar="DIR",
        help="earlier run dirs of the campaign (each must exist); this run's "
        "dir is always included and may be new",
    )
    parser.add_argument(
        "--unknown-trial-usd",
        type=float,
        default=None,
        help="cost charged for a trial with unknown cost, and the expected cost "
        "of the next trial (default: 1.00)",
    )
    parser.add_argument(
        "--continue-on-crash",
        action="store_true",
        help="log a crashed trial to <out>.crashed.jsonl and run the rest "
        f"(exit {CRASH_EXIT} at the end); a builder launch failure still stops",
    )
    parser.add_argument(
        "--baseline-gates-mode",
        choices=("full", "minimal"),
        default="full",
        help="minimal gives the baseline arms only the files, locked files and "
        "build and test commands (default: full)",
    )
    parser.add_argument(
        "--require-clean-git",
        action="store_true",
        help="stop (exit 2) before any trial if this checkout has uncommitted "
        "or untracked files",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``run-ab-suite.py``.

    Exit codes: 0 done, 2 bad input, 3 budget reached, 4 a trial crashed or
    the builder could not reach a model (see ``<out>.crashed.jsonl``).
    """
    args = build_parser().parse_args(argv)
    try:
        if args.require_clean_git:
            _require_clean_git(ROOT)
        summary = _run_from_args(args)
    except FileExistsError as exc:
        print(exc, file=sys.stderr)
        return 2
    except BudgetReachedError as exc:
        print(f"STOP {exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    except RuntimeError as exc:
        # run-trial.py is loaded per run, so match its error class by name.
        if type(exc).__name__ != "TrialCrashedError":
            raise
        print(_crash_note(exc, crashed_trials_path(args.out)), file=sys.stderr)
        return CRASH_EXIT
    print(json.dumps(summary, indent=2))
    crashed = summary.get("crashed_trials")
    if isinstance(crashed, int) and crashed > 0:
        print(
            f"WARNING: {crashed} trial(s) crashed and were logged to "
            f"{crashed_trials_path(args.out)}; their pairs are incomplete.",
            file=sys.stderr,
        )
        return CRASH_EXIT
    return 0


def _run_from_args(args: argparse.Namespace) -> dict[str, object]:
    """Run the suite described by parsed CLI ``args``."""
    return run_ab_suite(
        args.tasks,
        args.arms,
        args.seeds,
        args.agent_cmd,
        model_id=args.model_id,
        provider=args.provider,
        cohort=args.cohort,
        temperature=args.temperature,
        max_output_tokens=args.max_output_tokens,
        out_path=args.out,
        shuffle_seed=args.shuffle_seed,
        docker_image=args.docker_image,
        docker_network=args.docker_network,
        isolation=args.isolation,
        allow_host_repo_access=args.allow_host_repo_access,
        append=args.append,
        max_repairs=args.max_repairs,
        agent_timeout_seconds=args.agent_timeout_seconds,
        effort=args.effort,
        keep_workspaces=args.keep_workspaces,
        baseline_gates_mode=args.baseline_gates_mode,
        budget_usd=args.budget_usd,
        budget_run_dirs=args.budget_run_dirs,
        unknown_trial_usd=args.unknown_trial_usd,
        continue_on_crash=args.continue_on_crash,
        root=ROOT,
    )


if __name__ == "__main__":
    raise SystemExit(main())
