"""Regression tests: prefetch cache-dir resolution across CityLearn APIs.

CityLearn 3.8 renamed ``DataSet.DEFAULT_CACHE_DIRECTORY`` to
``DataSet.CONTENT_CACHE_DIRECTORY``, which crashed ``scripts/prefetch_citylearn.py``
with an ``AttributeError`` on unpinned installs. The resolver must prefer the
old attribute, fall back to the renamed one, then to the home-cache path —
with behavior on the uv.lock-pinned 3.0.2 (old attribute present) unchanged.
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
    fake_data.DataSet = types.SimpleNamespace(**attrs)
    fake_citylearn = types.ModuleType("citylearn")
    fake_citylearn.data = fake_data
    monkeypatch.setitem(sys.modules, "citylearn", fake_citylearn)
    monkeypatch.setitem(sys.modules, "citylearn.data", fake_data)


def test_cache_dir_prefers_default_cache_directory(monkeypatch) -> None:
    _install_fake_citylearn(monkeypatch, {"DEFAULT_CACHE_DIRECTORY": "/cache/old"})
    assert pf._datasets_cache_dir() == Path("/cache/old") / "datasets"


def test_cache_dir_falls_back_to_content_cache_directory(monkeypatch) -> None:
    # Simulates citylearn >= 3.8, where only the renamed attribute exists.
    _install_fake_citylearn(monkeypatch, {"CONTENT_CACHE_DIRECTORY": "/cache/new"})
    assert pf._datasets_cache_dir() == Path("/cache/new") / "datasets"


def test_cache_dir_falls_back_to_home_cache_without_any_attribute(
    monkeypatch,
) -> None:
    _install_fake_citylearn(monkeypatch, {})
    expected = Path.home() / ".cache" / "citylearn" / "v3.0.2" / "datasets"
    assert pf._datasets_cache_dir() == expected


def test_cache_dir_real_citylearn_unchanged() -> None:
    """With the real package, the resolved dir matches the present attribute."""
    pytest.importorskip("citylearn")
    from citylearn.data import DataSet

    old = getattr(DataSet, "DEFAULT_CACHE_DIRECTORY", None)
    new = getattr(DataSet, "CONTENT_CACHE_DIRECTORY", None)
    if old is not None:
        assert pf._datasets_cache_dir() == Path(old) / "datasets"
    elif new is not None:
        assert pf._datasets_cache_dir() == Path(new) / "datasets"
    else:
        expected = Path.home() / ".cache" / "citylearn" / "v3.0.2" / "datasets"
        assert pf._datasets_cache_dir() == expected
