"""Shared pytest helpers for loading kebab-case CLI scripts in ``scripts/``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_script(script_name: str) -> ModuleType:
    """Import a script file from ``scripts/`` by filename.

    Args:
        script_name: Filename under ``scripts/``, such as ``validate-workspace.py``.

    Returns:
        Loaded Python module object.

    Raises:
        RuntimeError: If the import spec or loader cannot be created.

    Time complexity:
        O(M), where M is the script file size.

    Space complexity:
        O(M) for module bytecode and namespace.
    """
    script_path = REPO_ROOT / "scripts" / script_name
    module_name = script_name.removesuffix(".py").replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        msg = f"unable to load script module: {script_path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
