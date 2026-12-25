"""Collecte de la dette : un serveur auquel on n'arrive pas à se connecter n'est pas réessayé pour chaque source.

Passage du 24/12/2026 : www.senat.fr injoignable depuis GitHub, trois sources, environ 11 minutes chacune."""
import json
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import dette  # noqa: E402


class Reponse:
    status_code = 200
    content = b"nouveau"


@pytest.fixture
def reseau(monkeypatch, tmp_path):
    """Sources : deux sur un serveur muet, une sur un serveur qui répond. Rend (appels, pannes par serveur)."""
    appels, pannes = [], {"muet.exemple": requests.ConnectionError("connexion impossible")}

    def get(url, **kw):
        appels.append((url, kw["timeout"]))
        hote = url.split("/")[2]
        if hote in pannes:
            raise pannes[hote]
        return Reponse()

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(dette.time, "sleep", lambda s: None)
    monkeypatch.setattr(dette, "API", tmp_path)
    monkeypatch.setattr(dette, "RESEAU", {
        "a": ("https://muet.exemple/a", "html", "A", "l"), "b": ("https://muet.exemple/b", "html", "B", "l"),
        "c": ("https://ok.exemple/c", "csv", "C", "l")})
    monkeypatch.setattr(dette, "HOTES_MUETS", set())
    import fetch
    monkeypatch.setattr(fetch, "remplacer_si_valide", lambda tmp, cible: tmp.replace(cible))
    return appels, pannes


def journal(tmp_path):
    return json.loads((tmp_path / "_journal.json").read_text(encoding="utf-8"))


def test_un_serveur_muet_n_est_essaye_que_pour_la_premiere_source(reseau, tmp_path):
    appels, _ = reseau
    (tmp_path / "b.html").write_bytes(b"ancien")
    dette.collecter()
    assert [u[-1] for u, _ in appels] == ["a"] * 5 + ["c"]
    j = journal(tmp_path)
    assert j["a"]["statut"] == j["b"]["statut"] == "echec" and "muet.exemple" in j["b"]["motif"]
    assert j["c"]["statut"] == "ok"
    assert (tmp_path / "b.html").read_bytes() == b"ancien"     # la version déjà présente reste
    assert appels[0][1] == (20, 180)                             # connexion bornée, lecture inchangée


@pytest.mark.parametrize("panne", [requests.ReadTimeout("lecture trop longue"), None])
def test_un_serveur_qui_repond_mal_reste_essaye(reseau, monkeypatch, panne):
    """Lecture trop longue ou erreur 503 : le serveur est joint, chaque source garde ses essais."""
    appels, pannes = reseau
    if panne:
        pannes["muet.exemple"] = panne
    else:
        del pannes["muet.exemple"]

        class Indisponible(Reponse):
            status_code, content = 503, b""
        monkeypatch.setattr(requests, "get", lambda url, **kw: appels.append((url, kw["timeout"])) or (
            Indisponible() if "muet" in url else Reponse()))
    dette.collecter()
    assert [u[-1] for u, _ in appels] == ["a"] * 5 + ["b"] * 5 + ["c"]
    assert not dette.HOTES_MUETS
