"""The determinism probe is the cell the bundle actually re-ran.

The paper used to name "scenario E x MPC x seed 42" as the probe cell whose
KPIs a re-run reproduces byte-for-byte.  No such re-run exists: that cell was
run once, and the byte-for-byte agreement found for its cost value comes from
scenarios A, D and E being bit-identical by construction inside one leg.  The
bundle's own ``*_d_rerun`` audit subsets are the real evidence: a second,
separate invocation of scenario D x rule_based x seed 42 whose KPI file is
byte-identical to the main leg's cell.

These tests pin the correction and the derivation: the probe numbers come from
the bundle, never from the paper.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "arxiv_submission" / "arxiv_main.tex"

_spec = importlib.util.spec_from_file_location(
    "check_determinism_probe",
    ROOT / "docs" / "reviewer_response" / "check_determinism_probe.py",
)
checker = importlib.util.module_from_spec(_spec)
sys.modules["check_determinism_probe"] = checker
_spec.loader.exec_module(checker)

PROBE_JSON = ROOT / "docs" / "reviewer_response" / "determinism_probe_result.json"


def _cell(root: Path, role: str, leg: str) -> Path:
    """The main cell and its re-run cell for one regime."""
    if role == "main":
        return root / "matrix" / leg / "scenario_d" / "scenario_d_rule_based_42"
    return (
        root / "matrix" / f"{leg}_d_rerun" / "scenario_d" / "scenario_d_rule_based_42"
    )


def _write_bundle(root: Path) -> Path:
    """A minimal bundle with byte-identical re-run cells."""
    kpis = {
        "actual_total_bill": 177.4142116642228,
        "voltage_violations_count": 0,
    }
    for leg in ("pool_tou", "lmp", "p2p"):
        for role, stamp, where in (
            ("main", "2026-12-02T03:02:30.569361", "main"),
            ("rerun", "2026-12-02T02:38:21.038460", "d_audit"),
        ):
            cell = _cell(root, role, leg)
            cell.mkdir(parents=True)
            (cell / "kpis.json").write_text(json.dumps(kpis))
            (cell / "manifest.json").write_text(json.dumps({"run_id": "x"}))
            (cell / "failure_history.json").write_text("[]")
            (cell / "result.json").write_text(
                json.dumps(
                    {
                        "start_time": stamp,
                        "logs_file": f"/root/{leg}/{where}/cell/experiment.log",
                        "energy": {"peak_demand_kw": 29.21070098876953},
                        "service": {"ev_completion_rate": 0.02857142857142857},
                    }
                )
            )
    return root


@pytest.fixture()
def bundle(tmp_path: Path) -> Path:
    return _write_bundle(tmp_path / "bundle")


def test_the_bundle_proves_the_byte_identity(bundle: Path):
    assert checker.bundle_problems(bundle) == []


def test_a_differing_kpi_file_is_caught(tmp_path: Path, bundle: Path):
    cell = _cell(bundle, "rerun", "pool_tou")
    (cell / "kpis.json").write_text(json.dumps({"actual_total_bill": 1.0}))
    problems = checker.bundle_problems(bundle)
    assert any("kpis.json differs" in p for p in problems)


def test_one_invocation_recorded_twice_is_caught(tmp_path: Path, bundle: Path):
    cell = _cell(bundle, "rerun", "pool_tou")
    data = json.loads((cell / "result.json").read_text())
    data["start_time"] = "2026-12-02T03:02:30.569361"
    (cell / "result.json").write_text(json.dumps(data))
    problems = checker.bundle_problems(bundle)
    assert any("one invocation recorded twice" in p for p in problems)


def test_the_paper_s_sentence_must_carry_the_derived_numbers(bundle: Path):
    sentence = (
        "probe cell: scenario D x rule_based x seed 42, cost "
        "177.4142116642228 USD, peak 29.21070098876953 kW, EV completion "
        "0.02857142857142857, zero voltage violations"
    )
    assert checker.check(sentence, bundle) == []
    wrong = sentence.replace("177.4142116642228", "426.3486692551061878")
    problems = checker.check(wrong, bundle)
    assert any("derived numbers" in p for p in problems)


def test_the_paper_names_the_cell_the_bundle_re_ran():
    tex = TEX.read_text()
    assert "probe cell: scenario D" in tex
    assert "probe cell: scenario E" not in tex
    assert "zero voltage violations" in tex


def test_the_probe_numbers_are_derived_not_typed():
    """The committed probe artifact carries the numbers the paper prints."""
    if not PROBE_JSON.is_file():
        pytest.skip("the probe artifact is written by the final-pass run")
    probe = json.loads(PROBE_JSON.read_text())
    tex = TEX.read_text()
    for value in (probe["cost"], probe["peak"], probe["ev"]):
        assert repr(value) in tex
