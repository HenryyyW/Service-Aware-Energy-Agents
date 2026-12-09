"""Tests for the paper's artifact pointers (docs/reviewer_response/check_bundle_paths.py).

The paper points the reader at the artifacts by path.  A path that names a
bundle the release does not carry is a dead pointer: the 384 release made
that possible twice -- the 382 bundle was deleted after the paper was
written, and the 381 bundle's quarantine evidence is published as an asset
rather than as a directory.  These tests pin the rule that every bundle
directory path in the paper names the bundle of record, and that a legacy
bundle is named only as a published asset.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "docs" / "reviewer_response" / "check_bundle_paths.py"
TEX = REPO_ROOT / "arxiv_submission" / "arxiv_main.tex"


def _load():
    spec = importlib.util.spec_from_file_location("check_bundle_paths", CHECKER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_bundle_paths"] = module
    spec.loader.exec_module(module)
    return module


check_bundle_paths = _load()


def run_checker(tex_text: str, bundle_name: str = "paper_artifacts_384"):
    """Run the checker over a tex text; return its exit status and output."""
    tmp = Path("/tmp/opencode/bundle_path_test.tex")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(tex_text)
    proc = subprocess.run(
        [
            sys.executable,
            str(CHECKER),
            "--bundle",
            f"/home/user/OpenBot/Shared/{bundle_name}",
            "--tex",
            str(tmp),
        ],
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout + proc.stderr


GOOD = (
    "\\textbf{Leg.} The leg of record "
    "\\texttt{paper\\_artifacts\\_384/matrix/pool\\_tou} carries every run.\n"
)


def test_the_committed_paper_passes():
    """The paper as committed names the bundle of record only."""
    proc = subprocess.run(
        [
            sys.executable,
            str(CHECKER),
            "--bundle",
            "/home/user/OpenBot/Shared/paper_artifacts_384",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_legacy_bundle_path_is_rejected():
    """A path into a bundle the release does not carry is a dead pointer."""
    tex = GOOD + (
        "The older leg is at "
        "\\texttt{paper\\_artifacts\\_382/matrix/lmp} and is superseded.\n"
    )
    code, out = run_checker(tex)
    assert code == 1
    assert "382" in out


def test_a_legacy_bundle_directory_path_is_rejected():
    """A legacy bundle may be named as an asset, not as a directory path."""
    tex = GOOD + (
        "The 381-era evidence is at "
        "\\texttt{paper\\_artifacts\\_381/m2a\\_contaminated\\_429/} and is "
        "superseded.\n"
    )
    code, out = run_checker(tex)
    assert code == 1
    assert "381" in out


def test_a_legacy_bundle_as_a_published_asset_is_accepted():
    """Naming a legacy bundle by its published asset name is correct."""
    tex = GOOD + (
        "The 381-era evidence ships as "
        "\\texttt{paper-artifacts-381-m2a-contaminated-429.zip}.\n"
    )
    code, out = run_checker(tex)
    assert code == 0, out


def test_the_bundle_of_record_must_be_named():
    """A paper that names no bundle of record fails."""
    tex = "No bundle is named here at all.\n"
    code, out = run_checker(tex)
    assert code == 1
    assert "never names" in out


def test_the_bundle_of_record_must_be_named_in_a_leg_of_record_line():
    """The bundle of record must be named where the leg of record is named."""
    tex = "The runs live in \\texttt{paper\\_artifacts\\_384/matrix/pool\\_tou}.\n"
    code, out = run_checker(tex)
    assert code == 1
    assert "leg of record" in out


def test_the_normalizer_undoes_the_latex_escaping():
    """The patterns see plain paths, not LaTeX."""
    plain = check_bundle_paths.normalize("\\texttt{paper\\_artifacts\\_384/matrix/lmp}")
    assert "paper_artifacts_384/matrix/lmp" in plain


def test_the_allowbreak_split_is_normalized():
    """A path split by \\allowbreak is still one path."""
    plain = check_bundle_paths.normalize(
        "\\texttt{paper\\_}\\allowbreak\\texttt{artifacts\\_384/}"
        "\\allowbreak\\texttt{matrix/lmp}"
    )
    assert "paper_artifacts_384/" in plain
    assert "allowbreak" not in plain


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
