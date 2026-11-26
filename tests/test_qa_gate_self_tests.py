"""Run the built-in gate self-tests as pytest cases.

Each self-test is hermetic (temp repositories only) and validates the CLI
entry point plus its runtime-compatible fixtures, so a regression in either
the validator or the fixture shape fails the suite.
"""

from __future__ import annotations

from scripts import (
    merge_leg_status,
    preflight_rerun,
    release_gate,
    verify_artifact_hashes,
    verify_leg_completeness,
)


def test_preflight_self_test_passes():
    approval_root = release_gate.APPROVAL_ROOT
    assert preflight_rerun.self_test() == 0
    assert release_gate.APPROVAL_ROOT == approval_root


def test_merge_status_self_test_passes():
    approval_root = release_gate.APPROVAL_ROOT
    assert merge_leg_status.self_test() == 0
    assert release_gate.APPROVAL_ROOT == approval_root


def test_leg_completeness_self_test_passes():
    assert verify_leg_completeness.self_test() == 0


def test_artifact_hashes_self_test_passes():
    approval_root = release_gate.APPROVAL_ROOT
    assert verify_artifact_hashes.self_test() == 0
    assert release_gate.APPROVAL_ROOT == approval_root


def test_preflight_cli_rejects_missing_flags_with_exit_2(capsys):
    assert preflight_rerun.main([]) == 2
    assert "missing required flags" in capsys.readouterr().out


def test_merge_cli_rejects_missing_flags_with_exit_2(capsys):
    assert merge_leg_status.main([]) == 2
    assert "missing flags" in capsys.readouterr().out


def test_leg_completeness_cli_rejects_missing_flags_with_exit_2(capsys):
    assert verify_leg_completeness.main([]) == 2
    assert "missing flags" in capsys.readouterr().out


def test_artifact_hashes_cli_rejects_missing_flags_with_exit_2(capsys):
    assert verify_artifact_hashes.main([]) == 2
    assert "--matrix and --reviewed-commit are required" in capsys.readouterr().out
