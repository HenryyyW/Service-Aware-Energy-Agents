"""The recorded "repair success" field is read correctly, and checked.

The M2b main text says that the detection epoch's recorded 0.5
``repair success`` field "is not a repair rate but the share of repair
iterations that did not take the replacement --- 2 per step, the re-prompt
and the replacement". The controller computes the field as
``(repair_iterations - llm_fallback_steps) / repair_iterations`` and counts
two repair iterations per step, so the old wording ("that replacement
rate") contradicted the cells.

These tests pin the derivation and the paper's state, and the checker that
verifies the reading against the leg's own cells.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"
BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_383")

# A clean CI runner has none of the measurement machine's evidence.  The
# switch points the roots at nothing so the suite proves it skips there
# instead of failing (tests/test_ci_runner_paths.py).
if os.environ.get("SAEA_CI_ABSENT_EVIDENCE"):
    BUNDLE = Path("/nonexistent/ci-evidence")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


refresh = _load("refresh_paper_numbers", ROOT / "docs" / "refresh_paper_numbers.py")
checker = _load(
    "check_m2b_repair_accounting",
    ROOT / "docs" / "reviewer_response" / "check_m2b_repair_accounting.py",
)


@pytest.fixture(scope="module")
def tex() -> str:
    return TEX.read_text()


def test_the_derived_reading_counts_iterations_not_steps():
    cells = [
        {
            "name": "detection_scenario_a_llm_agent_verified_42",
            "epoch": "detection",
            "iterations": 48,
            "fallback": 24,
            "steps": 24,
            "rate": 0.5,
        },
        {
            "name": "recovery_scenario_a_llm_agent_verified_42",
            "epoch": "recovery",
            "iterations": 24,
            "fallback": 0,
            "steps": 24,
            "rate": 1.0,
        },
    ]
    d = checker.derived(cells)
    assert d["detection_iterations_per_step"] == "2"
    assert d["detection_rates"] == [0.5]
    assert d["recovery_rates"] == [1.0]


def test_the_paper_states_the_derived_reading(tex):
    normalized = refresh.norm(tex)
    assert (
        "the recorded 0.5 ``repair success'' field is not a repair rate but the "
        "share of repair iterations that did not take the replacement --- 2 per "
        "step, the re-prompt and the replacement"
    ) in normalized
    assert "field is that replacement rate" not in normalized


def test_the_checker_refuses_the_old_wording():
    bundle = BUNDLE
    if not bundle.is_dir():
        pytest.skip("the 383 bundle is not on this machine")
    tex = TEX.read_text()
    broken = tex.replace(
        "is not a repair rate but the share of", "is that replacement rate, not a"
    )
    problems = checker.check(broken, bundle)
    assert any("does not carry the derived reading" in p for p in problems)
    assert any("still calls the recorded field" in p for p in problems)
