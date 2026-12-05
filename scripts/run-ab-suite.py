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
import random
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


def crashed_trials_path(out_path: Path) -> Path:
    """Return the sidecar JSONL holding crashed trials next to ``out_path``.

    For ``records.jsonl`` this is ``records.crashed.jsonl``. Each line is
    ``{"task_id", "arm", "seed", "pair_id", "model_id", "error", "usage"}``,
    where ``usage`` has the trial-record ``usage`` shape or is null.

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


def _append_crashed_trial(path: Path, entry: dict[str, object]) -> None:
    """Append one crashed-trial line to the sidecar file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def _keep_dirs(
    schedule: list[tuple[str, str, int, str]], keep_root: Path | None
) -> list[Path | None]:
    """Return each scheduled trial's kept-workspace folder (or None).

    Raises:
        FileExistsError: If any folder already exists, so a rerun never mixes
            new workspaces with old ones.
    """
    if keep_root is None:
        return [None] * len(schedule)
    dirs = [keep_root / task / pair / arm for task, arm, _seed, pair in schedule]
    existing = [str(d) for d in dirs if d.exists()]
    if existing:
        msg = (
            f"error: --keep-workspaces folders already exist: {existing[:3]}; "
            "choose a new keep directory"
        )
        raise FileExistsError(msg)
    return list(dirs)


def run_ab_suite(
    tasks: list[str],
    arms: list[str],
    seeds: list[int],
    agent_cmd: str,
    *,
    model_id: str,
    provider: str,
    cohort: str = "small-fast",
    temperature: float = 0.0,
    max_output_tokens: int = 4096,
    out_path: Path | None = None,
    docker_image: str | None = None,
    docker_network: str = "none",
    isolation: str = "home",
    shuffle_seed: int = 42,
    append: bool = False,
    max_repairs: int = 3,
    agent_timeout_seconds: int = DEFAULT_AGENT_TIMEOUT_S,
    effort: str = DEFAULT_EFFORT,
    keep_workspaces: Path | None = None,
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
        temperature: Sampling temperature.
        max_output_tokens: Output token budget.
        out_path: Optional JSONL output file path.
        docker_image: Optional Docker image for workspace-only filesystem sandbox.
        docker_network: Docker network mode when ``docker_image`` is set.
        shuffle_seed: Deterministic seed controlling arm order randomization.
        append: Allow adding records to a non-empty ``out_path`` (for example
            to add seeds to an earlier run). Off by default so a rerun never
            silently mixes into old results.
        max_repairs: Repair attempts per trial after the first (0-3). With
            ``0`` each record is the first attempt, so its ``G4_tests``
            status is pass@1 on G4.
        agent_timeout_seconds: Wall-clock limit for each agent attempt.
        effort: Builder reasoning effort passed to every trial.
        keep_workspaces: Optional directory; each finished workspace is copied
            to ``<keep_workspaces>/<task_id>/<pair_id>/<arm>/``.
        root: Repository root directory.

    Returns:
        Summary dictionary produced by ``scripts/analyze-results.py``.

    Raises:
        RuntimeError: If a trial crashes (``TrialCrashedError``, for example a
            schema-invalid record or changed grader files). The trial's spend
            is first appended to ``crashed_trials_path(out_path)``.
        ValueError: If ``max_repairs`` is outside 0-3.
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
    trial_mod = _load_sibling("run-trial.py", root)
    analyzer_mod = _load_sibling("analyze-results.py", root)
    schedule = build_schedule(tasks, arms, seeds, shuffle_seed=shuffle_seed)
    keep_dirs = _keep_dirs(schedule, keep_workspaces)
    records: list[dict[str, object]] = []

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)

    for (task_id, arm, seed, pair_id), keep_dir in zip(
        schedule, keep_dirs, strict=True
    ):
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
                root=root,
            )
        except trial_mod.TrialCrashedError as exc:
            # Keep the crashed trial's spend before the suite stops.
            if out_path is not None:
                _append_crashed_trial(
                    crashed_trials_path(out_path),
                    {
                        "task_id": task_id,
                        "arm": arm,
                        "seed": seed,
                        "pair_id": pair_id,
                        "model_id": model_id,
                        "error": str(exc),
                        "usage": exc.usage,
                    },
                )
            raise
        records.append(rec)
        if out_path is not None:
            with out_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    summary: dict[str, object] = analyzer_mod.summarize_records(records)
    return summary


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
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument("--docker-image", default=None)
    parser.add_argument("--docker-network", default="none")
    parser.add_argument(
        "--isolation",
        choices=("home", "cli-native"),
        default="home",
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
        "--append",
        action="store_true",
        help="add records to an existing non-empty --out file instead of refusing",
    )
    parser.add_argument(
        "--agent-timeout-seconds",
        type=int,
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
        help="copy each finished workspace to DIR/<task>/<pair_id>/<arm>/",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``run-ab-suite.py``."""
    args = build_parser().parse_args(argv)
    try:
        summary = _run_from_args(args)
    except FileExistsError as exc:
        print(exc)
        return 2
    print(json.dumps(summary, indent=2))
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
        docker_image=args.docker_image,
        docker_network=args.docker_network,
        isolation=args.isolation,
        append=args.append,
        max_repairs=args.max_repairs,
        agent_timeout_seconds=args.agent_timeout_seconds,
        effort=args.effort,
        keep_workspaces=args.keep_workspaces,
        root=ROOT,
    )


if __name__ == "__main__":
    raise SystemExit(main())
