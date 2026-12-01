"""Tests for the dispatch-vs-regime verifier (scripts/check_dispatch_regimes.py).

The verifier is the committed derivation of the paper's dispatch-parity
claims: under LMP only MPC and RL change per-step dispatch, and under P2P
nothing changes for any controller. The tests build a miniature bundle with
the real directory shape (``<leg>/<scenario>/<scenario>_<controller>_<seed>/
trajectories.jsonl.gz``) and check that the verifier accepts the pattern the
paper claims, rejects any deviation, and skips cleanly when no bundle is
present (forks and fresh clones have none).
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_dispatch_regimes.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_dispatch_regimes", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_dispatch_regimes = _load_module()


SCENARIOS = ("scenario_a", "scenario_b", "scenario_c", "scenario_d", "scenario_e")
CONTROLLERS = ("rule_based", "multi_agent", "centralized", "mpc", "rl")
SEEDS = (42, 123, 2024, 3456, 456, 5555, 789, 1234, 9999, 31415)
LEGS = ("pool_tou", "lmp", "p2p")


def _actions(value_kw: float) -> list[dict]:
    return [{"asset_id": "battery_1", "action_type": "charge", "value_kw": value_kw}]


def _write_run(
    bundle: Path, leg: str, scenario: str, controller: str, seed: int, value_kw: float
) -> None:
    """Write one miniature run directory with 3 trajectory steps."""
    run_dir = bundle / leg / scenario / f"{scenario}_{controller}_{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
        for step in range(3):
            handle.write(
                json.dumps(
                    {
                        "step": step,
                        "applied_actions": _actions(value_kw),
                    }
                )
                + "\n"
            )


@pytest.fixture()
def paper_pattern_bundle(tmp_path: Path) -> Path:
    """A miniature bundle that matches the paper's claims exactly.

    rule_based / multi_agent / centralized dispatch identically in every
    leg; mpc and rl change dispatch under lmp only; p2p never changes
    anything. value_kw 1.0 everywhere except the deliberately differing
    lmp runs (2.0).
    """
    bundle = tmp_path / "paper_artifacts_381"
    for scenario in SCENARIOS:
        for controller in CONTROLLERS:
            for seed in SEEDS:
                dispatch_value = 1.0
                for leg in LEGS:
                    value = dispatch_value
                    if leg == "lmp" and controller in ("mpc", "rl"):
                        value = 2.0
                    _write_run(bundle, leg, scenario, controller, seed, value)
    return bundle


class TestPatternVerification:
    def test_paper_pattern_passes(self, paper_pattern_bundle: Path, capsys):
        code = check_dispatch_regimes.main(["--bundle", str(paper_pattern_bundle)])
        output = capsys.readouterr().out
        assert code == 0
        assert "matches the paper's claim" in output
        # pool_tou vs lmp: mpc (50) + rl (50) differ, of 250 paired seeds.
        assert "100/250 paired seeds differ" in output
        # pool_tou vs p2p: identical everywhere, 250/250 paired seeds.
        assert "0/250 paired seeds differ" in output

    def test_extra_rule_based_dispatch_under_lmp_fails(
        self, paper_pattern_bundle: Path
    ):
        # A single rule_based seed starts changing dispatch under lmp —
        # exactly the kind of stale-claim drift the gate exists for.
        drift = paper_pattern_bundle / "lmp" / "scenario_a" / "scenario_a_rule_based_42"
        (drift / "trajectories.jsonl.gz").unlink()
        _write_run(
            paper_pattern_bundle,
            "lmp",
            "scenario_a",
            "rule_based",
            42,
            2.0,
        )
        assert check_dispatch_regimes.main(["--bundle", str(paper_pattern_bundle)]) == 1

    def test_mpc_stopping_to_change_dispatch_fails(self, paper_pattern_bundle: Path):
        # MPC dispatch becomes identical to pool_tou under lmp — the paper's
        # claim ("only MPC and RL change dispatch") is no longer derived.
        identical = paper_pattern_bundle / "lmp" / "scenario_b" / "scenario_b_mpc_123"
        (identical / "trajectories.jsonl.gz").unlink()
        _write_run(
            paper_pattern_bundle,
            "lmp",
            "scenario_b",
            "mpc",
            123,
            1.0,
        )
        code = check_dispatch_regimes.main(["--bundle", str(paper_pattern_bundle)])
        assert code == 1

    def test_missing_bundle_skips_green(self, tmp_path: Path, capsys):
        code = check_dispatch_regimes.main(["--bundle", str(tmp_path / "nope")])
        output = capsys.readouterr().out
        assert code == 0
        assert "skipping" in output


class TestDetails:
    def test_controller_alias_rl_single(self):
        assert check_dispatch_regimes.canonical_controller("rl_single") == "rl"
        assert check_dispatch_regimes.canonical_controller("rl") == "rl"

    def test_action_hash_is_stable_across_processes(self, tmp_path: Path):
        # hash() would vary with PYTHONHASHSEED; the script must use sha256.
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
            handle.write(json.dumps({"applied_actions": _actions(1.0)}) + "\n")
        first = check_dispatch_regimes.action_hash(run_dir)
        second = check_dispatch_regimes.action_hash(run_dir)
        assert first == second
        assert first.startswith("1:")

    def test_action_hash_distinguishes_values_and_step_counts(self, tmp_path: Path):
        hashes = []
        for value_kw, steps in ((1.0, 3), (2.0, 3), (1.0, 4)):
            run_dir = tmp_path / f"run_{value_kw}_{steps}"
            run_dir.mkdir()
            with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
                for _ in range(steps):
                    handle.write(
                        json.dumps({"applied_actions": _actions(value_kw)}) + "\n"
                    )
            hashes.append(check_dispatch_regimes.action_hash(run_dir))
        assert len(set(hashes)) == 3

    def test_value_kw_is_rounded_before_hashing(self, tmp_path: Path):
        hashes = []
        for value_kw in (1.0000001, 1.0000004):
            run_dir = tmp_path / f"run_{value_kw}"
            run_dir.mkdir()
            with gzip.open(run_dir / "trajectories.jsonl.gz", "wt") as handle:
                handle.write(json.dumps({"applied_actions": _actions(value_kw)}) + "\n")
            hashes.append(check_dispatch_regimes.action_hash(run_dir))
        assert hashes[0] == hashes[1]

    def test_uncompressed_trajectory_file_is_accepted(self, tmp_path: Path):
        # A raw protected run dir carries trajectories.jsonl (uncompressed,
        # ~7.5 MB) where the bundle carries the .gz — both must hash.
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "trajectories.jsonl").write_text(
            json.dumps({"applied_actions": _actions(1.0)}) + "\n"
        )
        compressed = tmp_path / "run_gz"
        compressed.mkdir()
        with gzip.open(compressed / "trajectories.jsonl.gz", "wt") as handle:
            handle.write(json.dumps({"applied_actions": _actions(1.0)}) + "\n")
        assert (
            check_dispatch_regimes.action_hash(run_dir)
            == check_dispatch_regimes.action_hash(compressed)
        )

    def test_missing_trajectory_file_raises(self, tmp_path: Path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        with pytest.raises(FileNotFoundError):
            check_dispatch_regimes.action_hash(run_dir)
