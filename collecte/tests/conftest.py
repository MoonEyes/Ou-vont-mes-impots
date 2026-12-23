import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import collecte as C  # noqa: E402


@pytest.fixture
def lac(tmp_path, monkeypatch):
    lake = tmp_path / "data" / "lake"
    monkeypatch.setattr(C, "ROOT", tmp_path)
    monkeypatch.setattr(C, "LAKE", lake)
    monkeypatch.setattr(C, "MANIFEST", lake / "manifest.json")
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    return lake
