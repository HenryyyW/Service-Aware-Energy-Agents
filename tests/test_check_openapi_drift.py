"""Tests for the OpenAPI schema-drift gate (scripts/check_openapi_drift.py).

The gate exists because the committed ``backend/openapi.json`` is the
contract the frontend and external consumers see: when an API change
regenerates a different schema, CI must fail with the differing paths so the
baseline is updated deliberately in the same PR rather than silently drifting.

The failure mode that matters is the *false negative* -- a schema change that
sneaks through because the checker fails to notice. These tests therefore
cover both the clean path and an injected drift, plus the reporting helper
that names the differing paths.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_openapi_drift.py"
BASELINE = REPO_ROOT / "backend" / "openapi.json"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_openapi_drift", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


check_openapi_drift = _load_module()


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def test_committed_baseline_matches_the_app():
    """The committed baseline must be in sync, or CI is permanently red."""
    result = _run()
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_baseline_file_is_present_and_is_json():
    assert BASELINE.is_file()
    schema = json.loads(BASELINE.read_text(encoding="utf-8-sig"))
    assert "paths" in schema
    assert "components" in schema


def test_missing_baseline_fails():
    result = _run("--baseline", str(REPO_ROOT / "does-not-exist.json"))
    assert result.returncode == 1
    assert "no committed baseline" in result.stderr


def test_injected_drift_fails_and_names_the_path(tmp_path):
    """A changed schema must fail the gate and report where it differs."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8-sig"))
    baseline["paths"]["/health"]["get"]["summary"] = "Drifted summary"
    drifted = tmp_path / "openapi.json"
    drifted.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")

    result = _run("--baseline", str(drifted))
    assert result.returncode == 1
    assert "does not match the app" in result.stderr
    assert "paths./health.get.summary" in result.stderr


def test_path_missing_from_the_baseline_is_reported_as_added(tmp_path):
    """The app has a path the committed baseline lacks -> the app added it."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8-sig"))
    baseline["paths"].pop("/health", None)
    drifted = tmp_path / "openapi.json"
    drifted.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")

    result = _run("--baseline", str(drifted))
    assert result.returncode == 1
    assert "added: paths./health" in result.stderr


def test_path_only_in_the_baseline_is_reported_as_removed(tmp_path):
    """The baseline has a path the app no longer serves -> the app removed it."""
    baseline = json.loads(BASELINE.read_text(encoding="utf-8-sig"))
    baseline["paths"]["/api/not-in-the-app"] = {"get": {"responses": {}}}
    drifted = tmp_path / "openapi.json"
    drifted.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")

    result = _run("--baseline", str(drifted))
    assert result.returncode == 1
    assert "removed: paths./api/not-in-the-app" in result.stderr


def test_update_regenerates_a_matching_baseline(tmp_path):
    target = tmp_path / "openapi.json"
    result = _run("--update", "--baseline", str(target))
    assert result.returncode == 0, result.stderr
    assert target.is_file()

    # The regenerated baseline must then satisfy the comparison.
    check = _run("--baseline", str(target))
    assert check.returncode == 0, check.stderr


@pytest.mark.parametrize(
    "baseline,current,expected",
    [
        ({"a": 1}, {"a": 1}, []),
        ({"a": 1}, {"a": 2}, ["a"]),
        ({"a": 1}, {"b": 1}, ["removed: a", "added: b"]),
        ({}, {"a": {"b": 1}}, ["added: a"]),
        ({"a": {"b": 1}}, {"a": {"b": 2}}, ["a.b"]),
    ],
)
def test_differing_paths(baseline, current, expected):
    assert check_openapi_drift.differing_paths(baseline, current) == expected


def test_normalized_is_key_order_independent():
    a = {"b": 1, "a": {"y": 2, "x": 1}}
    b = {"a": {"x": 1, "y": 2}, "b": 1}
    assert check_openapi_drift.normalized(a) == check_openapi_drift.normalized(b)
