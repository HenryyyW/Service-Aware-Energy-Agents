"""Regression tests: preflight applies the protected max_steps default.

The documented preflight invocation omits ``--max-steps``. The dry-run probe
must then validate under the protected default (168) while the caller's
namespace keeps ``None``; an explicit non-168 value must still fail closed
exactly as the supervisor would reject it, with zero writes and zero launch.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pytest

from scripts import preflight_rerun as pf
from scripts import release_gate as rg
from scripts import run_benchmark_supervisor as sup


@pytest.fixture()
def protected_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """One valid protected invocation fixture (same shape as the self-test)."""
    repo = pf._fixture_repo(tmp_path)
    commit = pf._commit_of(repo)
    plan_path = pf._write_plan(repo, commit)
    approval_root = tmp_path / "approval-root"
    monkeypatch.setenv("SAEA_APPROVAL_ROOT", str(approval_root))
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    output_dir = (
        approval_root
        / "primary"
        / "pooltou"
        / "d_audit"
        / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
    )
    approval_dir = approval_root / "primary" / "pooltou" / "d_audit"
    approval_dir.mkdir(parents=True)
    approval_path = approval_dir / "ap-001.json"
    cells = [
        {
            "scenario_id": "scenario_d",
            "config": "configs/scenario_d.yaml",
            "controller": "rule_based",
            "seed": 42,
        }
    ]
    pf._write_approval(
        approval_path,
        commit=commit,
        output_dir=output_dir,
        inventory_sha256=rg.inventory_digest(cells),
        environment_lock_sha256=rg.sha256_file(repo / "uv.lock"),
        repo=repo,
        cells=cells,
        plan_path=plan_path,
    )
    monkeypatch.setattr(sup, "REPO", repo)
    return {
        "repo": repo,
        "commit": commit,
        "approval_path": approval_path,
        "plan_path": plan_path,
        "output_dir": output_dir,
    }


def _args(fixture: dict, max_steps) -> argparse.Namespace:
    """The preflight namespace, mirroring the documented invocation."""
    return argparse.Namespace(
        plan="primary",
        phase="pooltou",
        subset="d_audit",
        commit=fixture["commit"],
        approval_file=str(fixture["approval_path"]),
        plan_file=str(fixture["plan_path"]),
        output_dir=str(fixture["output_dir"]),
        max_steps=max_steps,
        retries=0,
        python=sys.executable,
        scenarios=None,
        controllers=None,
        seeds=None,
        force=False,
        no_manifest_check=False,
        rl_policy_dir=None,
        rl_policy_prefix="",
        experiment_module="experiments.run_experiment",
        dry_run=True,
    )


def test_preflight_omitted_max_steps_uses_protected_default(
    protected_fixture, capsys
) -> None:
    args = _args(protected_fixture, None)
    code = pf.run_preflight(args)
    out = capsys.readouterr().out
    assert code == 0
    assert "PROTECTED RELEASE CONTRACT FAILED" not in out
    assert "max_steps=168" in out
    assert "--max-steps 168" in out
    assert "omitted" in out
    # The caller's namespace keeps the omitted None unchanged.
    assert args.max_steps is None
    # Zero writes: validation only, the output directory must not exist.
    assert not Path(protected_fixture["output_dir"]).exists()


def test_preflight_explicit_max_steps_168_passes(protected_fixture, capsys) -> None:
    args = _args(protected_fixture, 168)
    code = pf.run_preflight(args)
    out = capsys.readouterr().out
    assert code == 0
    assert "PROTECTED RELEASE CONTRACT FAILED" not in out
    assert "max_steps=168" in out
    # No omitted-note when the caller passed the value explicitly.
    assert "omitted" not in out
    assert not Path(protected_fixture["output_dir"]).exists()


def test_preflight_explicit_max_steps_100_fails_closed(
    protected_fixture, capsys
) -> None:
    args = _args(protected_fixture, 100)
    code = pf.run_preflight(args)
    out = capsys.readouterr().out
    assert code == 2
    assert "PROTECTED RELEASE CONTRACT FAILED" in out
    assert "--max-steps" in out
    assert "168" in out
    assert "100" in out
    # Zero writes, zero launch: the probe is validation-only and never runs
    # a child process.
    assert not Path(protected_fixture["output_dir"]).exists()
