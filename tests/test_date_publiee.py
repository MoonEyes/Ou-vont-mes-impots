"""Un passage qui traverse minuit UTC (tests/date_publiee.py), sans entrepôt."""
import json
from unittest import mock

import pytest

import date_publiee as D


@pytest.fixture
def passage(tmp_path, monkeypatch):
    """L'étape de l'eau collecte le 23 à 23 h 42 ; une étape plus tardive recollecte une source partagée le 24."""
    manifeste = tmp_path / "manifest.json"
    manifeste.write_text(json.dumps({
        "eau": {"domaine": "eau_environnement", "collecte_le": "2026-12-23T23:42:23+00:00"},
        "fonds_vert": {"domaine": "subventions", "collecte_le": "2026-12-24T00:53:28+00:00"},
    }), encoding="utf-8")
    monkeypatch.setattr(D.reproductible, "MANIFESTE", manifeste)
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)

    def publie(date):
        f = tmp_path / "index.json"
        f.write_text(json.dumps({"collecte_le": date}), encoding="utf-8")
        return f
    return publie


def _date(env):
    with mock.patch.dict(D.os.environ, env, clear=True):
        return D.reproductible.date_sources("eau_environnement", "subventions")


def test_la_date_publiee_la_veille_est_rejouee(passage):
    assert D.reproductible.date_sources("eau_environnement", "subventions") == "2026-12-24"
    assert _date(D.env_publie(passage("2026-12-23"), "eau_environnement", "subventions")) == "2026-12-23"


def test_une_date_publiee_apres_la_derniere_collecte_est_refusee(passage):
    with pytest.raises(AssertionError):
        D.env_publie(passage("2026-12-25"), "eau_environnement", "subventions")
