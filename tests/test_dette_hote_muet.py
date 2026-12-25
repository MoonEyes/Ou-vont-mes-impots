"""Collecte de la dette : un serveur auquel on n'arrive pas à se connecter n'est pas réessayé pour chaque source.

Passage du 24/12/2026 : www.senat.fr injoignable depuis GitHub, trois sources, environ 11 minutes chacune."""
import json
import sys
from pathlib import Path

import pytest
import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError, ProtocolError, ReadTimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import dette  # noqa: E402


def injoignable():
    """Forme levée par requests au passage du 24/12 : « Failed to establish a new connection »."""
    return requests.ConnectionError(MaxRetryError(None, "/", NewConnectionError(None, "Network is unreachable")))


class Reponse:
    status_code = 200
    content = b"nouveau"


@pytest.fixture
def reseau(monkeypatch, tmp_path):
    """Sources : deux sur un serveur muet, une sur un serveur qui répond. Rend (appels, pannes par serveur)."""
    appels, pannes = [], {"muet.exemple": injoignable()}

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


def test_delai_de_connexion_depasse(reseau):
    appels, pannes = reseau
    pannes["muet.exemple"] = requests.ConnectTimeout("délai de connexion")
    dette.collecter()
    assert [u[-1] for u, _ in appels] == ["a"] * 5 + ["c"]


@pytest.mark.parametrize("panne", [
    requests.ReadTimeout("lecture trop longue"),
    requests.ConnectionError(ReadTimeoutError(None, "/", "le corps s'arrête en cours de route")),
    requests.ConnectionError(ProtocolError("Connection aborted.")),
    None], ids=["lecture", "corps", "coupure", "503"])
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


def test_un_refus_de_connexion_reel_est_reconnu(monkeypatch):
    """Port fermé sur la machine : la forme que requests lève vraiment, sans réseau."""
    import socket
    for v in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(v, raising=False)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(requests.ConnectionError) as e:
        requests.get(f"http://127.0.0.1:{port}/", timeout=5)
    assert dette._connexion_impossible(e.value)
