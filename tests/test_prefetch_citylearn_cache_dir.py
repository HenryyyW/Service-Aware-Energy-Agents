"""Regression tests: prefetch cache-dir resolution across CityLearn APIs.

The pinned profile (citylearn 3.0.2) exposes an absolute cache root as
``DataSet.DEFAULT_CACHE_DIRECTORY``; that path must be used unchanged.
citylearn >= 3.8 removed the attribute: the version-derived root moved to
the instance property ``DataSet().cache_directory`` (e.g.
``~/.cache/citylearn/v3.8.1``), while ``CONTENT_CACHE_DIRECTORY`` is only a
content-keyed subfolder name and must never be treated as a cache root.
Without a usable install, the fallback is the home-cache path of the
installed version, or the pinned default (``v3.0.2``).
"""

from __future__ import annotations

import importlib.metadata
import sys
import types
from pathlib import Path

import pytest

from scripts import prefetch_citylearn as pf


class _Fake302DataSet:
    """3.0.2 shape: absolute cache root as a class attribute."""

    DEFAULT_CACHE_DIRECTORY = "/home/fake/.cache/citylearn/v3.0.2"


class _Fake381DataSet:
    """3.8+ shape: no class attribute; version-derived instance property."""

    @property
    def cache_directory(self) -> str:
        return "/home/fake/.cache/citylearn/v3.8.1"


class _FakeBrokenDataSet:
    """Neither the 3.0.2 attribute nor a usable instance property."""


def _install_fake_citylearn(monkeypatch: pytest.MonkeyPatch, dataset_cls: type) -> None:
    """Put a fake ``citylearn.data.DataSet`` module pair into sys.modules."""
    fake_data = types.ModuleType("citylearn.data")
    fake_data.DataSet = dataset_cls
    fake_citylearn = types.ModuleType("citylearn")
    fake_citylearn.data = fake_data
    monkeypatch.setitem(sys.modules, "citylearn", fake_citylearn)
    monkeypatch.setitem(sys.modules, "citylearn.data", fake_data)


def test_cache_dir_302_uses_default_cache_directory(monkeypatch) -> None:
    _install_fake_citylearn(monkeypatch, _Fake302DataSet)
    result = pf._datasets_cache_dir()
    assert result == Path("/home/fake/.cache/citylearn/v3.0.2") / "datasets"


def test_cache_dir_381_uses_instance_cache_directory(monkeypatch) -> None:
    _install_fake_citylearn(monkeypatch, _Fake381DataSet)
    result = pf._datasets_cache_dir()
    assert result == Path("/home/fake/.cache/citylearn/v3.8.1") / "datasets"


def test_cache_dir_falls_back_to_version_derived_home_cache(monkeypatch) -> None:
    _install_fake_citylearn(monkeypatch, _FakeBrokenDataSet)
    monkeypatch.setattr("importlib.metadata.version", lambda _name: "3.8.9")
    result = pf._datasets_cache_dir()
    assert result == Path.home() / ".cache" / "citylearn" / "v3.8.9" / "datasets"


def test_installed_version_tag_without_install_is_pinned_default(monkeypatch) -> None:
    def _raise(_name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(_name)

    monkeypatch.setattr("importlib.metadata.version", _raise)
    assert pf._installed_version_tag() == "v3.0.2"


def test_cache_dir_real_citylearn_unchanged() -> None:
    """With the real package, the resolved dir matches the present attribute.

    On the pinned 3.0.2 profile this must land in the versioned
    ``v3.0.2/datasets`` directory exactly as before the migration work.
    """
    pytest.importorskip("citylearn")
    from citylearn.data import DataSet

    old = getattr(DataSet, "DEFAULT_CACHE_DIRECTORY", None)
    if old is not None:
        result = pf._datasets_cache_dir()
        assert result == Path(old) / "datasets"
        assert result.as_posix().endswith("v3.0.2/datasets")
    else:
        # 3.8+ profile: instance-derived, version-tagged root.
        expected = Path(DataSet().cache_directory) / "datasets"
        assert pf._datasets_cache_dir() == expected
