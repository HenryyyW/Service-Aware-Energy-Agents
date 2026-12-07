"""The matrix legs-of-record provenance sentence is checked against the bundle.

The paper used to name the 381-era matrix: "executed 2026-11-29 on the final
code under CityLearn v3.8.1 (commit f1434b2c ...)".  The bundle the paper
cites records a different run -- the 2026-12-02 time-base/P2P-order repair
re-run at commit 7c2d4a0b -- so the sentence was false and contradicted the
paper's own appendix.

These tests pin the correction: the checker accepts the paper's sentence only
when the commit, the dirty flag, the CityLearn version and the run date all
match the bundle, and the paper must not carry the superseded commit or date.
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
    "check_matrix_legs_provenance",
    ROOT / "docs" / "reviewer_response" / "check_matrix_legs_provenance.py",
)
checker = importlib.util.module_from_spec(_spec)
sys.modules["check_matrix_legs_provenance"] = checker
_spec.loader.exec_module(checker)

COMMIT = "7c2d4a0bd498c8d3d18a4dd90e9e842b02afd517"
DATE = "2026-12-02"

GOOD_SENTENCE = (
    "The legs of record are the complete three-regime re-run executed "
    f"{DATE} at the reviewed commit \\texttt{{7c2d4a0b}} under CityLearn "
    "v3.8.1 (every manifest \\texttt{git\\_dirty=false} and "
    "\\texttt{packages.citylearn=3.8.1}):"
)


def _write_bundle(
    root: Path,
    *,
    commit: str = COMMIT,
    dirty: bool = False,
    citylearn: str = "3.8.1",
    run_date: str = DATE,
) -> Path:
    """A minimal bundle with the three matrix legs the checker reads."""
    for leg in ("pool_tou", "lmp", "p2p"):
        cell = root / "matrix" / leg / "scenario_e" / "scenario_e_mpc_42"
        cell.mkdir(parents=True)
        (cell / "manifest.json").write_text(
            json.dumps(
                {
                    "run_id": "scenario_e_mpc_42",
                    "git_commit": commit,
                    "git_dirty": dirty,
                    "packages": {"citylearn": citylearn},
                    "effective_timestep_minutes": 60,
                }
            )
        )
        (cell / "result.json").write_text(
            json.dumps({"start_time": f"{run_date}T02:43:55.939611"})
        )
    (root / "BUNDLE_MANIFEST.json").write_text(
        json.dumps(
            {
                "reviewed_commit": commit,
                "legs": {
                    "matrix": {
                        "plan_file": (
                            "/home/user/.saea-approvals/timebase_382_"
                            f"{run_date}/run_plan.json"
                        ),
                        "cells": 3,
                    }
                },
            }
        )
    )
    return root


@pytest.fixture()
def bundle(tmp_path: Path) -> Path:
    return _write_bundle(tmp_path / "bundle")


def test_the_paper_s_sentence_matches_the_bundle(bundle: Path):
    assert checker.check(GOOD_SENTENCE, bundle) == []


def test_a_wrong_commit_is_caught(bundle: Path):
    wrong = GOOD_SENTENCE.replace("7c2d4a0b", "f1434b2c")
    problems = checker.check(wrong, bundle)
    assert any("f1434b2c" in p for p in problems)


def test_a_wrong_date_is_caught(bundle: Path):
    wrong = GOOD_SENTENCE.replace(DATE, "2026-11-29")
    problems = checker.check(wrong, bundle)
    assert any("2026-11-29" in p for p in problems)


def test_a_dirty_manifest_is_caught(tmp_path: Path):
    bundle = _write_bundle(tmp_path / "dirty", dirty=True)
    problems = checker.check(GOOD_SENTENCE, bundle)
    assert any("git_dirty" in p for p in problems)


def test_a_different_citylearn_version_is_caught(tmp_path: Path):
    bundle = _write_bundle(tmp_path / "cl", citylearn="3.0.2")
    problems = checker.check(GOOD_SENTENCE, bundle)
    assert any("3.0.2" in p for p in problems)


def test_the_second_dated_reference_has_to_agree(bundle: Path):
    tex = GOOD_SENTENCE + " superseded by the 2026-11-29 v3.8.1 legs of record above"
    problems = checker.check(tex, bundle)
    assert any("2026-11-29" in p for p in problems)


def test_the_paper_does_not_carry_the_superseded_commit_or_date():
    tex = TEX.read_text()
    assert "f1434b2c" not in tex
    assert "2026-11-29 v3.8.1 legs of record" not in tex
    assert GOOD_SENTENCE.split("The legs of record")[1] in tex.replace("\n", " ")
