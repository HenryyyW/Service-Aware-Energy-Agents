"""The suite must skip on a clean runner, not fail.

The paper's evidence -- the bundles, the 381-era parity snapshots, the
recovered 381-era quarantine -- lives on the measurement machine, not in
the repository.  A test that opens one of those roots without a guard
passes here and fails on GitHub's runner, which is exactly how the pushed
branch went red: two checks read the parity snapshots and the recovered
quarantine, and neither skipped when the evidence was absent.

This gate runs the evidence-dependent test files again with the roots
pointed at nothing (``SAEA_CI_ABSENT_EVIDENCE``) and requires that the
result is a clean pass with skips -- never a failure.  It is the CI
condition, executed inside CI.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# The test files that read something outside the repository.
EVIDENCE_TESTS = (
    "tests/test_paper_number_coverage.py",
    "tests/test_paper_m2b_repair_accounting.py",
    "tests/test_paper_reconciliation_tables.py",
    "tests/test_paper_screen_and_coverage_claims.py",
    "tests/test_paper_version_audit.py",
)


@pytest.fixture(scope="module")
def clean_runner() -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["SAEA_CI_ABSENT_EVIDENCE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", *EVIDENCE_TESTS],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


def test_the_evidence_tests_pass_without_the_evidence(clean_runner):
    out = clean_runner.stdout + clean_runner.stderr
    assert clean_runner.returncode == 0, out[-4000:]


def test_the_evidence_tests_actually_skipped(clean_runner):
    out = clean_runner.stdout + clean_runner.stderr
    # A pass with no skip would mean the switch did nothing and the gate
    # proves nothing.
    assert "skipped" in out, out[-2000:]
    assert "failed" not in out, out[-2000:]


def test_every_evidence_test_file_is_listed():
    """A file that opens machine-only evidence must be covered one way."""
    listed = set(EVIDENCE_TESTS)
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        text = path.read_text()
        if "/home/user/OpenBot/Shared" not in text:
            continue
        # A path that is only named, never opened, needs no guard: the
        # bundle-path checker compares names and reads no file.
        if "check_bundle_paths" in text:
            continue
        relative = f"tests/{path.name}"
        if relative in listed:
            continue
        # Otherwise the file must guard the read itself, so it passes on a
        # runner that has none of the evidence.
        assert (
            ".exists()" in text or ".is_dir()" in text
        ), f"{relative} names machine-only evidence but neither joins the clean-runner gate nor guards the read"
