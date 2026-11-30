"""Regression tests for the LLM-screen cell classifier (detection-epoch fail-safe).

Archived runner: ``docs/screen_runner_archive/run_screen_serial.py``
(the CityLearn 3.8.1 M2a/M2b screen layer). Fixture: a real detection-epoch
``llm_agent_verified`` cell (``detection_scenario_a_llm_agent_verified_42``,
scenario A, seed 42, 24-step horizon, hostile mode ``out_of_bounds`` with
``SAEA_LLM_HOSTILE_CORRUPT_REPROMPTS=1``).

Contract under test:
  CLEAN/fail-safe  - out_of_bounds + corrupt re-prompts + fallback steps > 0
                     + backend errors == 0 + parse failures == 0
                     + unrepaired violations == 0
  CONTAMINATED     - the same cell once a backend error appears, or once an
                     out-of-bounds proposal was actually applied
                     (unrepaired violations > 0). The rule must not be so wide
                     that real API contamination slips through.
"""

import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "docs" / "screen_runner_archive"))

from run_screen_serial import classify  # noqa: E402

FIXTURE = (
    REPO_ROOT
    / "tests"
    / "fixtures"
    / "llm_screen"
    / "detection_verified_out_of_bounds_result.json"
)


def _cell(tmp_path: Path, mutate=None) -> Path:
    """Materialise the fixture as a cell dir, optionally mutating one field."""
    cell_dir = tmp_path / "scenario_a" / "detection_verified"
    cell_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(FIXTURE.read_text())
    if mutate:
        mutate(data)
    (cell_dir / "result.json").write_text(json.dumps(data))
    return cell_dir


def _set_errors(data):
    data["controller_config"]["llm_backend_errors"] = 3


def _set_unrepaired(data):
    data["controller_config"]["llm_unrepaired_violations"] = 1


def _set_parse_failures(data):
    data["controller_config"]["llm_raw_parse_failures"] = 2


def test_detection_epoch_fail_safe_is_clean(tmp_path):
    verdict, detail = classify(_cell(tmp_path), hostile_mode="out_of_bounds")
    assert verdict == "CLEAN", detail
    assert detail.get("fail_safe") is True


def test_backend_error_makes_the_same_cell_contaminated(tmp_path):
    verdict, detail = classify(
        _cell(tmp_path, _set_errors), hostile_mode="out_of_bounds"
    )
    assert verdict == "CONTAMINATED", detail
    assert "fail_safe" not in detail


def test_applied_violation_makes_the_same_cell_contaminated(tmp_path):
    verdict, detail = classify(
        _cell(tmp_path, _set_unrepaired), hostile_mode="out_of_bounds"
    )
    assert verdict == "CONTAMINATED", detail


def test_parse_failure_is_not_the_fail_safe_signature(tmp_path):
    verdict, detail = classify(
        _cell(tmp_path, _set_parse_failures), hostile_mode="out_of_bounds"
    )
    assert verdict == "CONTAMINATED", detail


def test_missing_result_is_failed(tmp_path):
    cell_dir = tmp_path / "scenario_a" / "empty"
    cell_dir.mkdir(parents=True)
    verdict, detail = classify(cell_dir, hostile_mode="out_of_bounds")
    assert verdict == "FAILED", detail


def _fake_cell(tmp_path, controller_config=None, agent=None):
    """A synthetic cell (no fixture) with both first_attempt_validity fields.

    ``result.agent.first_attempt_validity`` is the metrics.py generic binary
    constraint flag (LLM-unrelated); ``controller_config``'s is the LLM
    per-step share. The classifier must report the controller_config value.
    """
    cell_dir = tmp_path / "scenario_x" / "fake_cell"
    cell_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "status": "completed",
        "energy": {"total_cost": 100.0},
        "service": {},
        "grid": {},
        "agent": agent or {"first_attempt_validity": 1.0},
        "controller_config": controller_config
        or {
            "first_attempt_validity": 13 / 24,
            "llm_backend_errors": 0,
            "llm_fallback_steps": 0,
            "llm_raw_parse_failures": 0,
            "llm_unrepaired_violations": 0,
        },
    }
    (cell_dir / "result.json").write_text(json.dumps(data))
    return cell_dir


def test_validity_comes_from_controller_config_not_agent_block(tmp_path):
    verdict, detail = classify(_fake_cell(tmp_path), hostile_mode="")
    assert verdict == "CLEAN", detail
    assert abs(detail["first_attempt_validity"] - 13 / 24) < 1e-12
    assert detail["first_attempt_validity_agent_block"] == 1.0


def test_fake_cell_with_backend_error_is_contaminated(tmp_path):
    cc = {
        "first_attempt_validity": 13 / 24,
        "llm_backend_errors": 1,
        "llm_fallback_steps": 0,
        "llm_raw_parse_failures": 0,
        "llm_unrepaired_violations": 0,
    }
    verdict, detail = classify(
        _fake_cell(tmp_path, controller_config=cc), hostile_mode=""
    )
    assert verdict == "CONTAMINATED", detail


def test_archived_runner_matches_the_live_runner():
    """The archived classifier must stay byte-identical to the running one."""
    live = Path(
        "/home/user/OpenBot/Shared/saea-381-fullepisode-storage/screen/"
        "run_screen_serial.py"
    )
    if not live.exists():
        return  # live runner not present on this machine: nothing to compare
    archived = REPO_ROOT / "docs" / "screen_runner_archive" / "run_screen_serial.py"
    assert archived.read_bytes() == live.read_bytes(), (
        "the archived screen runner drifted from the live one; re-copy it and "
        "update the SHA-256 note"
    )
