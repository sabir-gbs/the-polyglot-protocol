"""Run-directory paths for the protocol uplift benchmark, keyed by model and pair.

One run directory can hold several builder models on the same tasks and
seeds, and a ``pair_id`` (``<task>:seed-<n>``) repeats across them. Every
folder written per pair therefore names the model too, and every part of the
path goes through ``safe_dir_slug``, so no new folder holds a ``:`` (which
``docker -v`` would mis-split) or any other character outside
``[A-Za-z0-9._-]``:

- kept builder workspaces: ``workspaces/<model>/<task>/<pair>/<arm>/``
  (``run-ab-suite.py`` writes them; ``measure-submission.py`` and
  ``review-pairs.py`` read them);
- blinded pairs: ``blind/<model>/<pair>/`` and raw review outputs:
  ``reviews/<model>/<pair>/`` (``review-pairs.py``; ``build-uplift-report.py``
  reads the sealed mappings).

Run directories written before this layout keep their folders: the ``find_*``
helpers fall back to the old ``workspaces/<task>/<pair>/<arm>/`` and
``blind/<pair>/`` paths when only those exist.

This module is imported by the scripts above; it has no command line.
"""

import re
from collections.abc import Iterable
from pathlib import Path

UNSAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]")
UNSAFE_REPLACEMENT = "__"
WORKSPACES_DIR = "workspaces"
BLIND_DIR = "blind"
REVIEWS_DIR = "reviews"


def safe_dir_slug(value: str) -> str:
    """Return ``value`` as one safe folder name.

    Each character outside ``[A-Za-z0-9._-]`` (``:``, ``/``, a space...)
    becomes ``__``. A name made only of dots (``.``, ``..``) or an empty
    name, which would point at the folder itself or its parent, has every
    dot replaced too, so the result always names a new child folder.

    Args:
        value: A model id, task id, pair id, or arm.

    Returns:
        The folder name; the same input always gives the same name.

    Raises:
        None.

    Time complexity:
        O(N) for N characters.

    Space complexity:
        O(N).
    """
    slug = UNSAFE_CHARS_RE.sub(UNSAFE_REPLACEMENT, value)
    if not slug.strip("."):
        slug = slug.replace(".", UNSAFE_REPLACEMENT) or UNSAFE_REPLACEMENT
    return slug


def workspace_dir(
    root: Path, model_id: str, task_id: str, pair_id: str, arm: str
) -> Path:
    """Return the kept-workspace folder ``<root>/<model>/<task>/<pair>/<arm>``.

    Args:
        root: The ``--keep-workspaces`` folder (``<run_dir>/workspaces``).
        model_id: Builder model id.
        task_id: Task id.
        pair_id: Pair id shared by both arms.
        arm: ``baseline`` or ``treatment``.

    Returns:
        The path, each part slugged.

    Raises:
        None.

    Time complexity:
        O(L) for the total id length.

    Space complexity:
        O(L).
    """
    parts = (model_id, task_id, pair_id, arm)
    return root.joinpath(*(safe_dir_slug(part) for part in parts))


def legacy_owner(
    run_dir: Path, task_id: str, pair_id: str, models: Iterable[str]
) -> str | None:
    """Name the model that a pair's old, model-less folders belong to.

    Old run directories kept one folder per pair whoever built it. Only a
    model with no workspace of its own can own it, and only when it is the
    one such model; otherwise nobody can tell whose code it is.

    Args:
        run_dir: Run directory holding ``workspaces/``.
        task_id: Task id.
        pair_id: Pair id.
        models: Every builder model with a record for this pair.

    Returns:
        The owning model, or None when there is none or more than one.

    Raises:
        None.

    Time complexity:
        O(M * L) for M models.

    Space complexity:
        O(M).
    """
    root = run_dir / WORKSPACES_DIR
    without = {
        model
        for model in models
        if not workspace_dir(root, model, task_id, pair_id, "x").parent.is_dir()
    }
    return without.pop() if len(without) == 1 else None


def find_workspace(
    run_dir: Path,
    model_id: str,
    task_id: str,
    pair_id: str,
    arm: str,
    *,
    legacy_allowed: bool = True,
) -> Path:
    """Return a trial's kept workspace, falling back to the pre-model layout.

    Args:
        run_dir: Run directory holding ``workspaces/``.
        model_id: Builder model id.
        task_id: Task id.
        pair_id: Pair id.
        arm: Arm name.
        legacy_allowed: False when this model does not own the old folders
            (see ``legacy_owner``).

    Returns:
        ``workspaces/<model>/<task>/<pair>/<arm>`` when it is a folder, the
        old ``workspaces/<task>/<pair>/<arm>`` is not, or it is not allowed;
        otherwise the old path.

    Raises:
        None.

    Time complexity:
        O(L) plus two ``stat`` calls.

    Space complexity:
        O(L).
    """
    root = run_dir / WORKSPACES_DIR
    current = workspace_dir(root, model_id, task_id, pair_id, arm)
    legacy = root / task_id / pair_id / arm
    if current.is_dir() or not legacy_allowed or not _is_child_dir(root, legacy):
        return current
    return legacy


def pair_dir(root: Path, model_id: str, pair_id: str) -> Path:
    """Return a pair's folder, ``<root>/<model>/<pair>`` (blind or reviews).

    Args:
        root: ``<run_dir>/blind`` or ``<run_dir>/reviews``.
        model_id: Builder model id.
        pair_id: Pair id.

    Returns:
        The path, each part slugged.

    Raises:
        None.

    Time complexity:
        O(L) for the id length.

    Space complexity:
        O(L).
    """
    return root / safe_dir_slug(model_id) / safe_dir_slug(pair_id)


def find_blind_dir(run_dir: Path, model_id: str, pair_id: str) -> Path:
    """Return a pair's blinded folder, falling back to the pre-model ``blind/<pair>``.

    The old folder is used only when it already holds a sealed mapping and the
    new one does not, so a pair blinded before this layout is never blinded
    a second time (that would draw a new side mapping).

    Args:
        run_dir: Run directory.
        model_id: Builder model id.
        pair_id: Pair id.

    Returns:
        The folder to read the blinded pair from, or to blind it into.

    Raises:
        None.

    Time complexity:
        O(L) plus two ``stat`` calls.

    Space complexity:
        O(L).
    """
    root = run_dir / BLIND_DIR
    current = pair_dir(root, model_id, pair_id)
    legacy = root / pair_id
    sealed = "sealed-mapping.json"
    if (current / sealed).is_file() or not _is_child_dir(root, legacy):
        return current
    return legacy if (legacy / sealed).is_file() else current


def _is_child_dir(root: Path, path: Path) -> bool:
    """Return whether ``path`` is a folder strictly inside ``root``.

    Guards the legacy fallbacks, whose ids are not slugged: an id such as
    ``..`` must never lead outside the run directory.
    """
    try:
        inside = path.resolve().is_relative_to(root.resolve())
    except OSError, RuntimeError:
        return False
    return inside and path.resolve() != root.resolve() and path.is_dir()
