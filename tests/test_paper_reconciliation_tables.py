"""Tests for the §4.5 worked-day reconciliation checker.

Section 4.5 is the paper's one audited day -- device power, building power
and the settlement ledger, derived from the bundle's own trajectories and
settlement records.  Its numbers were checked by hand rather than by a
gate, so these tests pin that a wrong cell is caught.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "docs" / "reviewer_response" / "check_reconciliation_tables.py"
TEX = REPO_ROOT / "arxiv_submission" / "arxiv_main.tex"
BUNDLE = Path("/home/user/OpenBot/Shared/paper_artifacts_383")

# A clean CI runner has none of the measurement machine's evidence.  The
# switch points the roots at nothing so the suite proves it skips there
# instead of failing (tests/test_ci_runner_paths.py).
if os.environ.get("SAEA_CI_ABSENT_EVIDENCE"):
    BUNDLE = Path("/nonexistent/ci-evidence")

pytestmark = pytest.mark.skipif(
    not BUNDLE.is_dir(), reason="the matrix bundle is not on this machine"
)


def _load():
    spec = importlib.util.spec_from_file_location(
        "check_reconciliation_tables", CHECKER
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_reconciliation_tables"] = module
    spec.loader.exec_module(module)
    return module


check_reconciliation_tables = _load()


def run_checker(tex_text: str):
    tmp = Path("/tmp/opencode/recon_table_test.tex")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(tex_text)
    proc = subprocess.run(
        [
            sys.executable,
            str(CHECKER),
            "--bundle",
            str(BUNDLE),
            "--tex",
            str(tmp),
        ],
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout + proc.stderr


def test_the_committed_paper_passes():
    """The paper as committed carries the bundle's worked-day tables."""
    proc = subprocess.run(
        [sys.executable, str(CHECKER), "--bundle", str(BUNDLE)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_wrong_device_value_is_caught():
    tex = TEX.read_text().replace(
        "1 & building\\_2\\_battery & -4.286", "1 & building\\_2\\_battery & -4.386"
    )
    code, out = run_checker(tex)
    assert code == 1
    assert "requested_kw" in out


def test_a_wrong_ledger_value_is_caught():
    tex = TEX.read_text().replace(
        "Community volume traded (kWh) & 18.97 & 18.97",
        "Community volume traded (kWh) & 19.97 & 18.97",
    )
    code, out = run_checker(tex)
    assert code == 1
    assert "Community volume traded" in out


def test_a_wrong_building_value_is_caught():
    tex = TEX.read_text().replace(
        "building\\_0 & 38.59 & 45.69", "building\\_0 & 38.69 & 45.69"
    )
    code, out = run_checker(tex)
    assert code == 1
    assert "net_load_kwh" in out


def test_a_missing_table_is_caught():
    tex = TEX.read_text().replace("\\label{tab:recon-buildings}", "\\label{tab:gone}")
    code, out = run_checker(tex)
    assert code != 0
    assert "tab:recon-buildings" in out


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
