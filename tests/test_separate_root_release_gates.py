"""Direct release-gate tests for the separate-root plan-subset model.

These tests use the real fixture writer and protected supervisor to create two
valid, independently rooted primary-plan invocations (``main`` and
``d_audit``).  The verifier, merger, and raw-results packager are then
exercised through their public entry points so their complete-plan coverage
and fail-closed behavior are proven directly rather than only through their
built-in self-tests.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from docs import build_raw_results as raw_results
from scripts import merge_leg_status
from scripts import release_gate as rg
from scripts import run_benchmark_supervisor as sup
from scripts import verify_artifact_hashes

EXPERIMENT_MODULE = "fake_experiment"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout


def _cell() -> dict:
    return {
        "scenario_id": "scenario_d",
        "config": "configs/m1/pool_tou/scenario_d.yaml",
        "controller": "rule_based",
        "seed": 42,
    }


def _write_plan(repo: Path, commit: str, plan_path: Path) -> None:
    plan_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "plan_id": "separate-root-fixture",
                "reviewed_commit": commit,
                "environment_lock_sha256": rg.sha256_file(repo / "uv.lock"),
                "subsets": {
                    "primary": {
                        "main": [_cell()],
                        "d_audit": [_cell()],
                    },
                    "fallback": {"all": None},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_approval(
    path: Path,
    *,
    repo: Path,
    plan_path: Path,
    commit: str,
    subset: str,
    output_dir: Path,
    phase: str = "pooltou",
) -> None:
    cells = [_cell()]
    bindings, errors = rg.input_binding_map(
        cells,
        repo,
        plan_path=plan_path,
    )
    assert errors == []
    approval = {
        "status": "approved",
        "launch_approved": True,
        "approval_id": path.stem,
        "reviewed_commit": commit,
        "plan": "primary",
        "phase": phase,
        "subset": subset,
        "plan_id": "separate-root-fixture",
        "inventory_sha256": rg.inventory_digest(cells),
        "output_dir": str(output_dir.absolute()),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": rg.sha256_file(repo / "uv.lock"),
        "approver": "separate-root-fixture",
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "fallback_approved": False,
        "experiment_module": EXPERIMENT_MODULE,
        "input_bindings": bindings,
    }
    path.write_text(json.dumps(approval, indent=2), encoding="utf-8")


@pytest.fixture()
def separate_roots(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    (repo / "uv.lock").write_text("lock\n", encoding="utf-8")
    config = repo / "configs" / "m1" / "pool_tou" / "scenario_d.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("scenario: d\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    commit = _git(repo, "rev-parse", "HEAD").strip()

    plan_path = tmp_path / "run_plan.json"
    _write_plan(repo, commit, plan_path)

    approval_root = tmp_path / "approval-root"
    outputs: dict[str, Path] = {}
    approvals: dict[str, Path] = {}
    for subset in ("main", "d_audit"):
        approval_dir = approval_root / "primary" / "pooltou" / subset
        approval_dir.mkdir(parents=True)
        approval_path = approval_dir / f"ap-{subset}.json"
        output_dir = (
            approval_dir
            / f"baxis_rerun_pooltou_contract60_{commit[:7]}_2026-11-23_primary"
        )
        _write_approval(
            approval_path,
            repo=repo,
            plan_path=plan_path,
            commit=commit,
            subset=subset,
            output_dir=output_dir,
        )
        outputs[subset] = output_dir
        approvals[subset] = approval_path

    fake_dir = tmp_path / "fake_module"
    fake_dir.mkdir()
    shutil.copy2(
        Path(__file__).resolve().parents[1] / "test_fake_module.py",
        fake_dir / f"{EXPERIMENT_MODULE}.py",
    )
    monkeypatch.setenv(
        "PYTHONPATH",
        str(fake_dir)
        + (
            os.pathsep + os.environ["PYTHONPATH"]
            if os.environ.get("PYTHONPATH")
            else ""
        ),
    )
    monkeypatch.setattr(rg, "APPROVAL_ROOT", approval_root)
    monkeypatch.setattr(sup, "REPO", repo)
    monkeypatch.setattr(merge_leg_status, "REPO", repo)
    monkeypatch.setattr(verify_artifact_hashes, "REPO", repo)
    monkeypatch.setattr(raw_results, "REPO", repo)

    for subset in ("main", "d_audit"):
        args = [
            "--plan",
            "primary",
            "--phase",
            "pooltou",
            "--subset",
            subset,
            "--commit",
            commit,
            "--approval-file",
            str(approvals[subset]),
            "--plan-file",
            str(plan_path),
            "--output-dir",
            str(outputs[subset]),
            "--python",
            sys.executable,
            "--experiment-module",
            EXPERIMENT_MODULE,
            "--max-steps",
            "168",
            "--retries",
            "0",
        ]
        assert sup.main(args) == 0

    return {
        "repo": repo,
        "commit": commit,
        "plan": plan_path,
        "approval_root": approval_root,
        "outputs": outputs,
        "approvals": approvals,
        "receipts": {
            subset: outputs[subset] / "receipts" / f"{subset}.json"
            for subset in ("main", "d_audit")
        },
    }


@pytest.fixture()
def release_roots(separate_roots):
    """Create every primary-plan phase/subset invocation for global coverage."""
    fx = separate_roots
    release_outputs = {
        phase: {subset: fx["outputs"][subset] for subset in ("main", "d_audit")}
        for phase in ("pooltou",)
    }
    release_approvals = {
        phase: {subset: fx["approvals"][subset] for subset in ("main", "d_audit")}
        for phase in ("pooltou",)
    }
    for phase in ("lmp", "p2p"):
        release_outputs[phase] = {}
        release_approvals[phase] = {}
        for subset in ("main", "d_audit"):
            approval_dir = fx["approval_root"] / "primary" / phase / subset
            approval_dir.mkdir(parents=True)
            approval_path = approval_dir / f"ap-{subset}.json"
            output_dir = (
                approval_dir / f"baxis_rerun_{phase}_contract60_{fx['commit'][:7]}_"
                "2026-11-23_primary"
            )
            _write_approval(
                approval_path,
                repo=fx["repo"],
                plan_path=fx["plan"],
                commit=fx["commit"],
                subset=subset,
                output_dir=output_dir,
                phase=phase,
            )
            args = [
                "--plan",
                "primary",
                "--phase",
                phase,
                "--subset",
                subset,
                "--commit",
                fx["commit"],
                "--approval-file",
                str(approval_path),
                "--plan-file",
                str(fx["plan"]),
                "--output-dir",
                str(output_dir),
                "--python",
                sys.executable,
                "--experiment-module",
                EXPERIMENT_MODULE,
                "--max-steps",
                "168",
                "--retries",
                "0",
            ]
            assert sup.main(args) == 0
            release_outputs[phase][subset] = output_dir
            release_approvals[phase][subset] = approval_path
    fx["release_outputs"] = release_outputs
    fx["release_approvals"] = release_approvals
    return fx


def _verify_args(fx: dict, *, experiment_module: str = EXPERIMENT_MODULE) -> list[str]:
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        experiment_module,
    ]
    for subset in ("main", "d_audit"):
        args.extend(["--matrix", str(fx["outputs"][subset])])
        args.extend(["--receipt", str(fx["receipts"][subset])])
    return args


def _merge_args(
    fx: dict,
    aggregate: Path,
    *,
    roots: dict[str, Path] | None = None,
    experiment_module: str = EXPERIMENT_MODULE,
) -> list[str]:
    roots = roots or fx["outputs"]
    args = [
        "--output-dir",
        str(aggregate),
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        experiment_module,
    ]
    for subset, root in roots.items():
        args.extend(["--subset-root", f"{subset}={root}"])
    return args


def _release_merge_args(
    fx: dict,
    aggregate: Path,
    *,
    omit: tuple[str, str] | None = None,
) -> list[str]:
    args = [
        "--output-dir",
        str(aggregate),
        "--plan",
        "primary",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        EXPERIMENT_MODULE,
    ]
    for phase in ("pooltou", "lmp", "p2p"):
        for subset in ("main", "d_audit"):
            if omit == (phase, subset):
                continue
            args.extend(
                [
                    "--invocation-root",
                    f"{phase}:{subset}={fx['release_outputs'][phase][subset]}",
                ]
            )
    return args


def _raw_args(fx: dict, *, experiment_module: str = EXPERIMENT_MODULE) -> list[str]:
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        experiment_module,
    ]
    for subset in ("main", "d_audit"):
        args.extend(["--matrix", str(fx["outputs"][subset])])
        args.extend(["--receipt", str(fx["receipts"][subset])])
    return args


def test_verifier_accepts_complete_primary_plan(separate_roots, capsys):
    assert verify_artifact_hashes.main(_verify_args(separate_roots)) == 0
    assert "[artifact-hashes] OK" in capsys.readouterr().out


def test_verifier_accepts_environment_approval_root_without_module_override(
    separate_roots, tmp_path, monkeypatch
):
    fx = separate_roots
    monkeypatch.setenv("SAEA_APPROVAL_ROOT", str(fx["approval_root"]))
    monkeypatch.setattr(rg, "APPROVAL_ROOT", tmp_path / "wrong-module-default")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 0


def test_verifier_rejects_noncanonical_receipt_id(separate_roots, capsys):
    fx = separate_roots
    receipt_path = fx["receipts"]["d_audit"]
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["receipt_id"] = "free-form-receipt-id"
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "receipt.receipt_id must be" in output


@pytest.mark.parametrize("target_kind", ["plan", "approval", "receipt", "result"])
def test_verifier_rejects_symlinked_bound_file(separate_roots, capsys, target_kind):
    fx = separate_roots
    if target_kind == "plan":
        target = fx["plan"]
    elif target_kind == "approval":
        target = fx["approvals"]["d_audit"]
    elif target_kind == "receipt":
        target = fx["receipts"]["d_audit"]
    else:
        target = (
            fx["outputs"]["d_audit"]
            / "scenario_d"
            / "scenario_d_rule_based_42"
            / "result.json"
        )
    backup = target.with_name(target.name + ".real")
    target.rename(backup)
    try:
        os.symlink(backup, target)
    except (OSError, NotImplementedError):
        backup.rename(target)
        pytest.skip("symlink creation is not permitted on this account")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "symlink" in output.lower() or "unreadable/corrupt" in output.lower()


def test_verifier_rejects_dirty_checkout(separate_roots, capsys):
    fx = separate_roots
    (fx["repo"] / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "worktree not clean" in output


def test_verifier_rejects_missing_required_subset(separate_roots, capsys):
    fx = separate_roots
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        EXPERIMENT_MODULE,
        "--matrix",
        str(fx["outputs"]["d_audit"]),
        "--receipt",
        str(fx["receipts"]["d_audit"]),
    ]
    assert verify_artifact_hashes.main(args) == 2
    output = capsys.readouterr().out
    assert "missing required receipt subset(s)" in output
    assert "main" in output


def test_verifier_rejects_duplicate_subset_receipt(separate_roots, capsys):
    fx = separate_roots
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        EXPERIMENT_MODULE,
        "--matrix",
        str(fx["outputs"]["main"]),
        "--receipt",
        str(fx["receipts"]["d_audit"]),
        "--matrix",
        str(fx["outputs"]["d_audit"]),
        "--receipt",
        str(fx["receipts"]["d_audit"]),
    ]
    assert verify_artifact_hashes.main(args) == 2
    output = capsys.readouterr().out
    assert "duplicate receipt for plan/phase/subset" in output


def test_verifier_rejects_wrong_experiment_module(separate_roots, capsys):
    assert (
        verify_artifact_hashes.main(
            _verify_args(separate_roots, experiment_module="wrong.module")
        )
        == 2
    )
    output = capsys.readouterr().out
    assert "experiment_module" in output


def test_verifier_rejects_reused_matrix_root(separate_roots, capsys):
    fx = separate_roots
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        EXPERIMENT_MODULE,
        "--matrix",
        str(fx["outputs"]["main"]),
        "--receipt",
        str(fx["receipts"]["main"]),
        "--matrix",
        str(fx["outputs"]["main"]),
        "--receipt",
        str(fx["receipts"]["d_audit"]),
    ]
    assert verify_artifact_hashes.main(args) == 2
    output = capsys.readouterr().out
    assert "duplicate matrix directory" in output


def test_verifier_rejects_unexpected_physical_receipt(separate_roots, capsys):
    fx = separate_roots
    receipt_dir = fx["outputs"]["d_audit"] / "receipts"
    shutil.copy2(fx["receipts"]["d_audit"], receipt_dir / "unexpected.json")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "unexpected receipt in protected output root" in output


def test_verifier_rejects_extra_physical_content(separate_roots, capsys):
    fx = separate_roots
    run_dir = fx["outputs"]["d_audit"] / "scenario_d" / "scenario_d_rule_based_42"
    (run_dir / "unexpected.txt").write_text("extra\n", encoding="utf-8")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "unexpected artifact file" in output


def test_verifier_rejects_mixed_receipt_identity(separate_roots, capsys):
    fx = separate_roots
    receipt_path = fx["receipts"]["d_audit"]
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["phase"] = "lmp"
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "does not match expected primary/pooltou" in output


def test_verifier_rejects_noncanonical_root_parent(separate_roots, tmp_path, capsys):
    fx = separate_roots
    escaped = (
        tmp_path
        / "escaped"
        / (f"baxis_rerun_pooltou_contract60_{fx['commit'][:7]}_2026-11-23_primary")
    )
    args = _verify_args(fx)
    matrix_args = args.index("--matrix")
    args[matrix_args + 1] = str(escaped)
    assert verify_artifact_hashes.main(args) == 2
    output = capsys.readouterr().out
    assert "canonical" in output
    assert "parent" in output


def test_verifier_rejects_non_regular_bound_input(separate_roots, capsys):
    fx = separate_roots
    config = fx["repo"] / "configs" / "m1" / "pool_tou" / "scenario_d.yaml"
    config.unlink()
    config.mkdir()
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "not a regular file" in output


@pytest.mark.parametrize("target_kind", ["receipt", "result"])
def test_verifier_rejects_non_regular_receipt_or_result(
    separate_roots, capsys, target_kind
):
    fx = separate_roots
    if target_kind == "receipt":
        target = fx["receipts"]["d_audit"]
    else:
        target = (
            fx["outputs"]["d_audit"]
            / "scenario_d"
            / "scenario_d_rule_based_42"
            / "result.json"
        )
    target.unlink()
    target.mkdir()

    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    if target_kind == "receipt":
        assert "not a regular file" in output
    else:
        assert "unexpected artifact directory" in output


def test_merge_accepts_complete_primary_plan(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 0
    status = json.loads((aggregate / "merge_status.json").read_text(encoding="utf-8"))
    assert status["expected_subsets"] == ["main", "d_audit"]
    assert status["invocations_finished"] == 2
    assert status["phase_complete"] is True
    assert status["phase_finished"] is True
    assert "plan_complete" not in status
    assert Path(status["output_dir"]) == aggregate
    assert aggregate not in set(fx["outputs"].values())
    assert (
        "[merge] wrote merge_status.json/merge_summary.json" in capsys.readouterr().out
    )


def test_release_merge_accepts_every_phase_and_subset(release_roots, tmp_path, capsys):
    fx = release_roots
    aggregate = tmp_path / "release-aggregate"
    assert merge_leg_status.main(_release_merge_args(fx, aggregate)) == 0
    status = json.loads((aggregate / "merge_status.json").read_text(encoding="utf-8"))
    assert status["expected_invocations"] == [
        "primary:pooltou:main",
        "primary:pooltou:d_audit",
        "primary:lmp:main",
        "primary:lmp:d_audit",
        "primary:p2p:main",
        "primary:p2p:d_audit",
    ]
    assert status["invocations_finished"] == 6
    assert status["plan_complete"] is True
    assert status["finished"] is True
    assert all(state["phase_complete"] for state in status["phase_states"].values())
    assert "[merge-release]" in capsys.readouterr().out


@pytest.mark.parametrize("omitted", [("lmp", "main"), ("p2p", "d_audit")])
def test_release_merge_rejects_missing_phase_subset(
    release_roots, tmp_path, capsys, omitted
):
    fx = release_roots
    aggregate = tmp_path / "release-aggregate"
    assert merge_leg_status.main(_release_merge_args(fx, aggregate, omit=omitted)) == 2
    output = capsys.readouterr().out
    assert "missing required release invocation root" in output
    assert not (aggregate / "merge_status.json").exists()
    assert not (aggregate / "merge_summary.json").exists()


def test_release_merge_rejects_reused_unexpected_and_duplicate_roots(
    release_roots, tmp_path, capsys
):
    fx = release_roots
    aggregate = tmp_path / "release-aggregate"

    reused = _release_merge_args(fx, aggregate)
    lmp_index = next(
        index for index, value in enumerate(reused) if value.startswith("lmp:main=")
    )
    pooltou_index = next(
        index for index, value in enumerate(reused) if value.startswith("pooltou:main=")
    )
    reused[lmp_index] = "lmp:main=" + reused[pooltou_index].split("=", 1)[1]
    assert merge_leg_status.main(reused) == 2
    assert "reused" in capsys.readouterr().out

    unexpected = _release_merge_args(fx, aggregate)
    unexpected.extend(
        [
            "--invocation-root",
            f"pooltou:other={fx['release_outputs']['pooltou']['main']}",
        ]
    )
    assert merge_leg_status.main(unexpected) == 2
    assert "unexpected release invocation root" in capsys.readouterr().out

    duplicate = _release_merge_args(fx, aggregate)
    duplicate.extend(
        [
            "--invocation-root",
            f"lmp:main={fx['release_outputs']['lmp']['main']}",
        ]
    )
    assert merge_leg_status.main(duplicate) == 2
    assert "duplicate invocation" in capsys.readouterr().out
    assert not (aggregate / "merge_status.json").exists()


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_merge_rejects_invalid_summary_input(separate_roots, tmp_path, capsys, kind):
    fx = separate_roots
    summary_path = fx["outputs"]["d_audit"] / "summary_d_audit.json"
    backup = tmp_path / "summary_d_audit.real"
    summary_path.rename(backup)
    if kind == "symlink":
        try:
            os.symlink(backup, summary_path)
        except (OSError, NotImplementedError):
            backup.rename(summary_path)
            pytest.skip("symlink creation is not permitted on this account")
    else:
        summary_path.mkdir()

    aggregate = tmp_path / "aggregate"
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 2
    output = capsys.readouterr().out
    assert "summary_d_audit.json" in output
    assert "symlink" in output.lower() or "not a regular file" in output.lower()
    assert not (aggregate / "merge_status.json").exists()
    assert not (aggregate / "merge_summary.json").exists()


def test_merge_counts_only_receipts_with_finished_summaries(separate_roots, tmp_path):
    fx = separate_roots
    (fx["outputs"]["d_audit"] / "summary_d_audit.json").unlink()
    aggregate = tmp_path / "aggregate"
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 0
    status = json.loads((aggregate / "merge_status.json").read_text(encoding="utf-8"))
    assert status["invocations_finished"] == 1
    assert status["phase_complete"] is False
    assert status["phase_finished"] is False
    assert "plan_complete" not in status


def test_merge_rejects_plan_change_at_write_boundary(
    separate_roots, tmp_path, monkeypatch, capsys
):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    original = rg.plan_snapshot_current_errors

    def mutate_then_check(snapshot):
        fx["plan"].write_text(
            fx["plan"].read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        return original(snapshot)

    monkeypatch.setattr(rg, "plan_snapshot_current_errors", mutate_then_check)
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 2
    output = capsys.readouterr().out
    assert "changed" in output
    assert not (aggregate / "merge_status.json").exists()
    assert not (aggregate / "merge_summary.json").exists()


def test_merge_rejects_aggregate_equal_to_invocation_root(separate_roots, capsys):
    fx = separate_roots
    aggregate = fx["outputs"]["main"]
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 2
    output = capsys.readouterr().out
    assert "aggregate output directory must be separate" in output
    assert not (aggregate / "merge_status.json").exists()


@pytest.mark.parametrize("placement", ["below", "above"])
def test_merge_rejects_overlapping_aggregate_directory(
    separate_roots, tmp_path, capsys, placement
):
    fx = separate_roots
    if placement == "below":
        aggregate = fx["outputs"]["main"] / "aggregate"
    else:
        aggregate = fx["approval_root"] / "primary" / "pooltou"
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 2
    output = capsys.readouterr().out
    assert "aggregate output directory must be separate" in output
    assert not (aggregate / "merge_status.json").exists()


def test_merge_rejects_non_directory_aggregate(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate-file"
    aggregate.write_text("not a directory\n", encoding="utf-8")
    assert merge_leg_status.main(_merge_args(fx, aggregate)) == 2
    output = capsys.readouterr().out
    assert "aggregate output directory must be a directory" in output
    assert aggregate.read_text(encoding="utf-8") == "not a directory\n"


def test_merge_rejects_missing_required_subset(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    roots = {"d_audit": fx["outputs"]["d_audit"]}
    assert merge_leg_status.main(_merge_args(fx, aggregate, roots=roots)) == 2
    assert "missing required subset root(s): ['main']" in capsys.readouterr().out
    assert not aggregate.exists()


def test_merge_rejects_reused_invocation_root(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    roots = {
        "main": fx["outputs"]["main"],
        "d_audit": fx["outputs"]["main"],
    }
    assert merge_leg_status.main(_merge_args(fx, aggregate, roots=roots)) == 2
    assert "reused by multiple subsets" in capsys.readouterr().out
    assert not aggregate.exists()


def test_merge_rejects_unexpected_subset_root(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    roots = {
        "main": fx["outputs"]["main"],
        "d_audit": fx["outputs"]["d_audit"],
        "all": fx["outputs"]["d_audit"],
    }
    assert merge_leg_status.main(_merge_args(fx, aggregate, roots=roots)) == 2
    output = capsys.readouterr().out
    assert "unexpected subset root(s): ['all']" in output
    assert not aggregate.exists()


def test_merge_rejects_wrong_experiment_module(separate_roots, tmp_path, capsys):
    fx = separate_roots
    aggregate = tmp_path / "aggregate"
    assert (
        merge_leg_status.main(
            _merge_args(fx, aggregate, experiment_module="wrong.module")
        )
        == 2
    )
    output = capsys.readouterr().out
    assert "experiment_module" in output
    assert not aggregate.exists()


def test_raw_results_validates_all_payloads_before_any_write(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    original = raw_results.build_payload
    calls = {"count": 0}

    def fail_second(matrix_dir, cells):
        calls["count"] += 1
        if calls["count"] == 2:
            raise ValueError("malformed later matrix")
        return original(matrix_dir, cells)

    monkeypatch.setattr(raw_results, "build_payload", fail_second)
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *_raw_args(fx)])
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    assert "malformed later matrix" in capsys.readouterr().out
    for subset in ("main", "d_audit"):
        assert not (fx["outputs"][subset] / "raw_results.json").exists()


def test_raw_results_rejects_plan_change_at_write_boundary(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    original = rg.plan_snapshot_current_errors

    def mutate_then_check(snapshot):
        fx["plan"].write_text(
            fx["plan"].read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        return original(snapshot)

    monkeypatch.setattr(rg, "plan_snapshot_current_errors", mutate_then_check)
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *_raw_args(fx)])
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    assert "changed" in capsys.readouterr().out
    for subset in ("main", "d_audit"):
        assert not (fx["outputs"][subset] / "raw_results.json").exists()


def test_raw_results_rejects_approval_change_at_write_boundary(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    original = raw_results.build_payload

    def mutate_after_first(matrix_dir, cells):
        rows = original(matrix_dir, cells)
        approval = fx["approvals"]["d_audit"]
        approval.write_text(
            approval.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        return rows

    monkeypatch.setattr(raw_results, "build_payload", mutate_after_first)
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *_raw_args(fx)])
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    assert "approval" in capsys.readouterr().out.lower()
    for subset in ("main", "d_audit"):
        assert not (fx["outputs"][subset] / "raw_results.json").exists()


def test_raw_results_accepts_complete_primary_plan(separate_roots, monkeypatch, capsys):
    fx = separate_roots
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *_raw_args(fx)])
    raw_results.main()
    for subset in ("main", "d_audit"):
        packaged = json.loads(
            (fx["outputs"][subset] / "raw_results.json").read_text(encoding="utf-8")
        )
        assert len(packaged) == 1
        assert packaged[0]["run_id"] == "scenario_d_rule_based_42"
    assert "1 runs" in capsys.readouterr().out


def test_raw_results_rejects_missing_required_subset(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    args = [
        "--plan",
        "primary",
        "--phase",
        "pooltou",
        "--reviewed-commit",
        fx["commit"],
        "--plan-file",
        str(fx["plan"]),
        "--experiment-module",
        EXPERIMENT_MODULE,
        "--matrix",
        str(fx["outputs"]["d_audit"]),
        "--receipt",
        str(fx["receipts"]["d_audit"]),
    ]
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *args])
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    output = capsys.readouterr().out
    assert "missing required receipt subset(s)" in output
    assert not (fx["outputs"]["d_audit"] / "raw_results.json").exists()


def test_raw_results_rejects_wrong_experiment_module(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    monkeypatch.setattr(
        sys,
        "argv",
        ["build_raw_results.py", *_raw_args(fx, experiment_module="wrong.module")],
    )
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    output = capsys.readouterr().out
    assert "experiment_module" in output
    for subset in ("main", "d_audit"):
        assert not (fx["outputs"][subset] / "raw_results.json").exists()


def test_raw_results_rejects_extra_physical_content(
    separate_roots, monkeypatch, capsys
):
    fx = separate_roots
    run_dir = fx["outputs"]["d_audit"] / "scenario_d" / "scenario_d_rule_based_42"
    (run_dir / "unexpected.txt").write_text("extra\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["build_raw_results.py", *_raw_args(fx)])
    with pytest.raises(SystemExit) as exc:
        raw_results.main()
    assert exc.value.code == 2
    output = capsys.readouterr().out
    assert "unexpected artifact file" in output
    for subset in ("main", "d_audit"):
        assert not (fx["outputs"][subset] / "raw_results.json").exists()


def test_tampered_artifact_with_intact_receipt_is_rejected(separate_roots, capsys):
    fx = separate_roots
    result = (
        fx["outputs"]["d_audit"]
        / "scenario_d"
        / "scenario_d_rule_based_42"
        / "result.json"
    )
    original = result.read_bytes()
    original_receipt = fx["receipts"]["d_audit"].read_bytes()
    result.write_bytes(original + b" ")
    assert verify_artifact_hashes.main(_verify_args(fx)) == 2
    output = capsys.readouterr().out
    assert "digest does not match" in output or "changed" in output
    assert result.read_bytes() == original + b" "
    assert fx["receipts"]["d_audit"].read_bytes() == original_receipt
