"""Tests for the coast tagger's save when the whole coast was removed."""

import sys
from types import ModuleType

import pytest
import shapely

from src.api.routers import coast_tagger
from src.i18n.errors import LocalizedHTTPException

RESOLUTIONS = {"full": None, "low": 1000}


@pytest.fixture
def geo(tmp_path, monkeypatch):
    # scripts/ is not in the repository: only its resolution list is needed here
    scripts = ModuleType("scripts")
    scripts.convert_geo = ModuleType("scripts.convert_geo")
    scripts.convert_geo.RESOLUTIONS = RESOLUTIONS
    monkeypatch.setitem(sys.modules, "scripts", scripts)
    monkeypatch.setitem(sys.modules, "scripts.convert_geo", scripts.convert_geo)
    monkeypatch.setattr(coast_tagger, "GEO", tmp_path)
    return tmp_path


def _untagged_outline(undo: list):
    outline = object.__new__(coast_tagger.Outline)
    outline.code = "AR"
    outline.undo = undo
    outline.lines = shapely.MultiLineString
    return outline


def _store_coast(geo, code):
    paths = [geo / res / "coast" / f"{code}.parquet" for res in RESOLUTIONS]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"coast")
    return paths


def test_coast_is_deleted_at_every_resolution_when_the_user_removes_all_of_it(geo):
    # Arrange
    removed = _store_coast(geo, "AR")
    other = _store_coast(geo, "UY")

    # Act
    lines = _untagged_outline(undo=["edit"]).save()

    # Assert
    assert lines == 0
    assert not any(path.exists() for path in removed)
    assert all(path.exists() for path in other)  # invariant: other countries untouched


def test_stored_coast_is_kept_when_nothing_was_edited(geo):
    # Arrange
    stored = _store_coast(geo, "AR")

    # Act & Assert
    with pytest.raises(LocalizedHTTPException):
        _untagged_outline(undo=[]).save()
    assert all(path.exists() for path in stored)


def test_save_is_rejected_when_there_was_never_a_coast(geo):
    # Act & Assert
    with pytest.raises(LocalizedHTTPException):
        _untagged_outline(undo=["edit"]).save()
