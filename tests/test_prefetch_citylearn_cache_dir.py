"""Regression tests: prefetch cache-dir resolution across CityLearn APIs.

CityLearn 3.8 removed ``DataSet.DEFAULT_CACHE_DIRECTORY``. The resolver must
use the official instance ``cache_directory`` instead of mistaking the relative
``CONTENT_CACHE_DIRECTORY`` folder name for an absolute cache root.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from scripts import prefetch_citylearn as pf


def _install_fake_citylearn(monkeypatch: pytest.MonkeyPatch, attrs: dict) -> None:
    """Put a fake ``citylearn.data.DataSet`` with exactly *attrs* in sys.modules."""
    fake_data = types.ModuleType("citylearn.data")
    fake_data.DataSet = type("FakeDataSet", (), attrs)
    fake_citylearn = types.ModuleType("citylearn")
    fake_citylearn.data = fake_data
    monkeypatch.setitem(sys.modules, "citylearn", fake_citylearn)
    monkeypatch.setitem(sys.modules, "citylearn.data", fake_data)


def test_cache_dir_prefers_default_cache_directory(monkeypatch) -> None:
    _install_fake_citylearn(monkeypatch, {"DEFAULT_CACHE_DIRECTORY": "/cache/old"})
    assert pf._datasets_cache_dir() == Path("/cache/old") / "datasets"


def test_cache_dir_uses_instance_cache_directory(monkeypatch) -> None:
    # CONTENT_CACHE_DIRECTORY is a relative folder name in CityLearn 3.8, not
    # the root. The instance property is the authoritative absolute root.
    _install_fake_citylearn(
        monkeypatch,
        {
            "CONTENT_CACHE_DIRECTORY": "datasets_by_content",
            "cache_directory": "/cache/new",
        },
    )
    assert pf._datasets_cache_dir() == Path("/cache/new") / "datasets"


def test_cache_dir_falls_back_to_home_cache_without_any_attribute(
    monkeypatch,
) -> None:
    _install_fake_citylearn(monkeypatch, {})
    expected = Path.home() / ".cache" / "citylearn" / "v3.8.1" / "datasets"
    assert pf._datasets_cache_dir() == expected


def test_cache_dir_real_citylearn_unchanged() -> None:
    """With the real package, the resolved dir matches the present attribute."""
    pytest.importorskip("citylearn")
    from citylearn.data import DataSet

    old = getattr(DataSet, "DEFAULT_CACHE_DIRECTORY", None)
    cache_root = old or getattr(DataSet(), "cache_directory", None)
    if cache_root is not None:
        assert pf._datasets_cache_dir() == Path(cache_root) / "datasets"
    else:
        expected = Path.home() / ".cache" / "citylearn" / "v3.8.1" / "datasets"
        assert pf._datasets_cache_dir() == expected
