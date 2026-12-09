"""The screen-leg runner's per-cell hosted settings.

The runner forks the archived 381 screen runner. The archived runner pinned
``SAEA_LLM_NUM_PREDICT=512`` and the hosted api path reads that variable as
its completion budget (``src/controllers/llm_agent.py``), so a reasoning model
was truncated on every call and the controller fell back on every step. The
2026-12-06 lightning attempt measured exactly that (24 calls, 24 parse
failures, 24 fallback steps, first_attempt_validity 0.0).

These tests pin the three settings that decide whether a cell is a model
result or a settings artefact: the model, the completion budget and the
timeout - plus the manifest row that records them.
"""

import json
from pathlib import Path

import pytest

from experiments import run_screen_leg


class _FakeProc:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def captured_env(monkeypatch, tmp_path):
    """Capture the environment the runner hands to a cell."""
    captured = {}

    def fake_popen(cmd, stdout=None, stderr=None, env=None, cwd=None, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = env
        captured["cwd"] = cwd
        return _FakeProc()

    monkeypatch.setattr(run_screen_leg.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(run_screen_leg, "VAULT", str(tmp_path / "key"))
    (tmp_path / "key").write_text("x" * 70)
    monkeypatch.setattr(run_screen_leg, "MAX_TOKENS", 32768)
    monkeypatch.setattr(run_screen_leg, "TIMEOUT_S", "300")
    monkeypatch.setattr(
        run_screen_leg, "MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"
    )
    return captured


def _cell(root: Path):
    return {
        "plan": "m2b",
        "scenario": "scenario_a",
        "controller": "llm_agent_verified",
        "seed": 42,
        "llm": True,
        "root": root,
        "epoch": "recovery",
        "hostile": "out_of_bounds",
        "run_id": "recovery_scenario_a_llm_agent_verified_42",
    }


def test_cell_runs_with_the_selected_model_budget_and_timeout(captured_env, tmp_path):
    run_screen_leg.run_cell(_cell(tmp_path), 60, tmp_path, "python")

    env = captured_env["env"]
    assert env["AGENT_BACKEND"] == "api:nvidia/nemotron-3.5-lightning-30b-a3b"
    assert env["SAEA_LLM_NUM_PREDICT"] == "32768"
    assert env["SAEA_LLM_MAX_TOKENS"] == "32768"
    assert env["SAEA_LLM_TIMEOUT_S"] == "300"
    assert env["SAEA_LLM_TEMPERATURE"] == "0"


def test_manifest_and_quarantine_stay_inside_the_leg_root(tmp_path, monkeypatch):
    """The archived 381 manifest holds the recorded laguna leg's rows under
    the same run ids; reusing it would make the resume logic skip cells this
    leg has never run, and would write this leg's rows into the archive."""

    leg_root = tmp_path / "lightning_legs" / "m2b"
    seen = {}
    monkeypatch.setattr(
        run_screen_leg,
        "run_cell",
        lambda cell, timeout, repo, python: seen.setdefault("verdict", ("CLEAN", {})),
    )
    monkeypatch.setattr(run_screen_leg, "enforce_guard", lambda: None)
    monkeypatch.setattr(
        run_screen_leg,
        "preflight",
        lambda *a, **k: True,
    )
    monkeypatch.setattr(
        run_screen_leg.sys,
        "argv",
        [
            "run_screen_leg.py",
            "--plan",
            "m2b",
            "--root",
            str(leg_root),
            "--limit",
            "1",
        ],
    )
    run_screen_leg.main()

    manifest = leg_root / "m2b_serial_manifest.jsonl"
    assert manifest.exists()
    rows = [
        json.loads(line) for line in manifest.read_text().splitlines() if line.strip()
    ]
    assert rows, "the leg's manifest must record the cell it ran"
    row = rows[0]
    assert row["model"] == run_screen_leg.MODEL
    assert row["max_tokens"] == run_screen_leg.MAX_TOKENS
    assert row["timeout_s"] == run_screen_leg.TIMEOUT_S
    assert row["verdict"] == "CLEAN"
