"""fetch.get après un 429 (issue #14) : jamais avant le délai demandé ; délai absent ou trop long : abandon noté.

Et chez chaque appelant de fetch.get, ce refus laisse les fichiers en place. Sans réseau.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import beneficiaires  # noqa: E402
import fetch  # noqa: E402
import fiscalite_locale_series  # noqa: E402
import local_satellites  # noqa: E402
import operateurs  # noqa: E402
import qui_a_vote  # noqa: E402
import tout  # noqa: E402

URL = "https://exemple.invalid/x"


class Reponse:
    def __init__(self, status: int, entetes: dict | None = None):
        self.status_code, self.headers, self.content, self.text = status, entetes or {}, b"{}", ""


@pytest.fixture
def serveur(monkeypatch):
    """Répond toujours `etat["reponse"]` ; `appels` et `attentes` gardent la trace."""
    etat = {"reponse": Reponse(429), "appels": [], "attentes": []}

    def get(url, params=None, **k):
        etat["appels"].append(url)
        return etat["reponse"]

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr("time.sleep", etat["attentes"].append)
    return etat


def date_http(secondes: float) -> str:
    return format_datetime(datetime.now(timezone.utc) + timedelta(seconds=secondes), usegmt=True)


def refus(serveur) -> str:
    with pytest.raises(SystemExit) as e:
        fetch.get(URL)
    assert tout.RESEAU.search(str(e.value)) and "429" in str(e.value)
    return str(e.value)


def test_sans_retry_after_aucun_nouvel_essai(serveur):
    refus(serveur)
    assert len(serveur["appels"]) == 1 and serveur["attentes"] == []


def test_retry_after_30_s_attendu_a_chaque_essai(serveur):
    serveur["reponse"] = Reponse(429, {"Retry-After": "30"})
    refus(serveur)
    assert len(serveur["appels"]) == 5 and serveur["attentes"] == [30] * 4


def test_retry_after_900_s_aucun_nouvel_essai(serveur):
    serveur["reponse"] = Reponse(429, {"Retry-After": "900"})
    assert "900" in refus(serveur)
    assert len(serveur["appels"]) == 1 and serveur["attentes"] == []


def test_retry_after_en_date(serveur):
    serveur["reponse"] = Reponse(429, {"Retry-After": date_http(120)})
    refus(serveur)
    assert len(serveur["appels"]) == 5 and all(118 <= a <= 121 for a in serveur["attentes"])


def test_retry_after_en_date_lointaine_ou_illisible(serveur):
    for valeur in (date_http(900), "bientôt", "-5"):
        serveur["reponse"], serveur["appels"], = Reponse(429, {"Retry-After": valeur}), []
        refus(serveur)
        assert len(serveur["appels"]) == 1, valeur


def test_date_comptee_depuis_l_horloge_du_serveur(serveur):
    """L'horloge locale en avance ne fait pas revenir trop tôt."""
    serveur["reponse"] = Reponse(429, {"Date": date_http(-3600), "Retry-After": date_http(-3600 + 120)})
    refus(serveur)
    assert all(118 <= a <= 121 for a in serveur["attentes"]) and serveur["attentes"]


def test_les_5xx_gardent_leurs_reprises(serveur):
    serveur["reponse"] = Reponse(503, {"Retry-After": "900"})
    with pytest.raises(SystemExit):
        fetch.get(URL)
    assert len(serveur["appels"]) == 5 and serveur["attentes"] == [2, 4, 8, 16]


# --- Appelants : un refus garde ce qui est là ------------------------------------------------------------------------

def test_base_data_raw_intact(serveur, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "RAW", tmp_path)
    for src in (fetch.CONFIG["ods"][0], fetch.CONFIG["eurostat"][0]):
        (tmp_path / f"{src['id']}.json").write_text("ancien", encoding="utf-8")
    for fonction, src in ((fetch.fetch_ods, fetch.CONFIG["ods"][0]), (fetch.fetch_eurostat, fetch.CONFIG["eurostat"][0])):
        with pytest.raises(SystemExit):
            fonction(src)
        assert (tmp_path / f"{src['id']}.json").read_text(encoding="utf-8") == "ancien"


def test_beneficiaires_n_ecrit_rien(serveur, tmp_path, monkeypatch):
    cible = tmp_path / "piece.csv"
    monkeypatch.setitem(beneficiaires.SRC["plrg_titre_cat"], "chemin", cible)
    with pytest.raises(SystemExit):
        beneficiaires.telecharger_piece_jointe("plrg_titre_cat")
    assert not cible.exists()


def test_fiscalite_locale_ne_touche_pas_aux_extraits(serveur, tmp_path, monkeypatch):
    monkeypatch.setattr(fiscalite_locale_series, "EXTRAITS", tmp_path)
    (tmp_path / "rei_2024.csv.gz").write_bytes(b"ancien")
    with pytest.raises(SystemExit):
        fiscalite_locale_series.collecter(None)
    assert (tmp_path / "rei_2024.csv.gz").read_bytes() == b"ancien"


def test_qui_a_vote_garde_les_acteurs(serveur, tmp_path, monkeypatch):
    monkeypatch.setattr(qui_a_vote, "ENTREPOT", tmp_path)
    monkeypatch.setattr(qui_a_vote, "TEXTES", tmp_path / "textes")
    monkeypatch.setattr(qui_a_vote, "ACTEURS", tmp_path / "acteurs.zip")
    (tmp_path / "acteurs.zip").write_bytes(b"ancien")
    with pytest.raises(SystemExit):
        qui_a_vote.collecter()
    assert (tmp_path / "acteurs.zip").read_bytes() == b"ancien"


def test_operateurs_un_429_arrete_les_demandes_au_meme_serveur(serveur, tmp_path, monkeypatch):
    monkeypatch.setattr(operateurs, "LAKE", tmp_path)
    bon = operateurs.chemin_pdf(2025)
    bon.parent.mkdir(parents=True)
    bon.write_bytes(b"%PDF-1.7\n%%EOF\n")
    with pytest.raises(SystemExit) as e:
        operateurs.collecter()
    assert len(serveur["appels"]) == 1 and bon.exists()
    assert "2024, 2026" in str(e.value) and tout.FIN_ENTREE_ABSENTE.search(str(e.value))


def test_ofgl_un_429_remonte_a_l_appelant(serveur):
    with pytest.raises(SystemExit):
        local_satellites.modifie_le("ofgl-base-syndicats")
    assert len(serveur["appels"]) == 1
