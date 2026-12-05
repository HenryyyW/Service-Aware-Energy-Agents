"""Canonical on-disk locations for simulation run artifacts.

Run artifacts must never be written inside the source checkout.  The Vite dev
server watches the repository, so a file appearing under ``experiments/results``
triggers a full page reload and destroys whatever the user was doing (the D1
MVP-walkthrough defect).

Policy
------
``SAEA_RUN_OUTPUT_ROOT`` selects the artifact root.  When it is unset the root
is ``$XDG_STATE_HOME/saea/runs`` (``~/.local/state/saea/runs`` by default).
Every path below that root is namespaced by *purpose* and then by scenario and
run id::

    <root>/runs/<scenario_id>/<run_id>/        # user/API simulation runs
    <root>/validation/<scenario_id>/<run_id>/  # NL-config/repair validation runs

Benchmark and paper runs keep their explicit ``--output-dir``; only the
product defaults move out of the checkout.

The root is validated eagerly: pointing it inside the checkout fails closed so
a misconfigured environment cannot reintroduce the reload defect.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent

RUN_PURPOSES = ("runs", "validation")


def get_run_output_root() -> Path:
    """Return the artifact root, never inside the source checkout."""
    override = os.environ.get("SAEA_RUN_OUTPUT_ROOT")
    if override:
        root = Path(override).expanduser()
    else:
        state_home = os.environ.get("XDG_STATE_HOME")
        base = (
            Path(state_home).expanduser()
            if state_home
            else Path.home() / ".local" / "state"
        )
        root = base / "saea" / "runs"
    root = root.resolve()
    assert_outside_project(root)
    return root


def get_run_output_dir(scenario_id: str, run_id: str, *, purpose: str = "runs") -> Path:
    """Return the directory for one run's artifacts."""
    if purpose not in RUN_PURPOSES:
        raise ValueError(f"unknown run purpose {purpose!r}; expected {RUN_PURPOSES}")
    return get_run_output_root() / purpose / scenario_id / run_id


def find_run_output_dir(run_id: str) -> Optional[Path]:
    """Locate an existing run directory by run id, across purposes."""
    root = get_run_output_root()
    for purpose in RUN_PURPOSES:
        matches = sorted(root.glob(f"{purpose}/*/{run_id}"))
        for match in matches:
            if match.is_dir():
                return match
    return None


def is_inside_project(path: os.PathLike | str) -> bool:
    """True when *path* resolves to the checkout (or a subdirectory)."""
    try:
        Path(path).resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        return False
    return True


def assert_outside_project(path: os.PathLike | str) -> None:
    """Raise when *path* would write artifacts into the watched checkout."""
    if is_inside_project(path):
        raise ValueError(
            "run artifacts must live outside the checkout "
            f"({PROJECT_ROOT}); refusing {Path(path)}. "
            "Set SAEA_RUN_OUTPUT_ROOT to an external directory."
        )
