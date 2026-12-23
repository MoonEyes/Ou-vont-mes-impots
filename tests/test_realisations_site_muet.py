"""realisations : un passage sans la Cour des comptes ne perd rien et ne dure pas une heure. Essais sans réseau.

Passage 51346513469 (23/12) : collecte tuée à 3600 s, documents.json jamais écrit ; les pages 2023 (liens
/fr/documents/<n>, plus quelques PDF directs) rendaient 2023 « présente », donc 110 notes 2023 publiées disparaissaient,
avec une publication sortie du flux RSS et trois années de l'index (114 lignes, refusées par la garde). Refs #14."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import realisations as r  # noqa: E402

MISSION = "Agriculture"
PROG = {"mission": MISSION, "libelle": "Économie et développement durable de l'agriculture"}


def note(annee: int, nom: str = "Agriculture") -> dict:
    return {"type": "note d'exécution budgétaire (NEB)", "annee_execution": annee, "titre_publie": f"{MISSION} {annee}",
            "url": f"{r.CC}/sites/default/files/NEB-{annee}-{nom}.pdf", "verifie": True,
            "verifie_le": "2026-11-16", "statut_http": 200}


PUB = {"type": "publication", "titre": "t", "url": f"{r.CC}/fr/publications/t", "verifie": True,
       "verifie_le": "2026-11-16", "statut_http": 200}
PUBLIES = [note(2023), note(2022), PUB]
INDEX = {"notes_execution_trouvees": 3, "annees": [2022, 2023], "liens_verifies": 3}


def bouton(url: str, titre: str) -> str:
    return f'<a href="{url}" data-document="{titre}">'


@pytest.fixture
def lac(tmp_path, monkeypatch):
    """Cache partiel : pages 2022 et 2023 lues, aucun documents.json, flux RSS qui ne cite plus la publication."""
    cache, sortie = tmp_path / "cc", tmp_path / "sortie"
    cache.mkdir()
    sortie.mkdir()
    monkeypatch.setattr(r, "CACHE_CC", cache)
    monkeypatch.setattr(r, "SORTIE", sortie)
    r.page_cc(2022).write_text(bouton("/fr/documents/1", f"{MISSION} 2022"), encoding="utf-8")
    r.page_cc(2023).write_text(bouton("/fr/documents/2", f"{MISSION} 2023")
                               + bouton("/sites/default/files/NEB-2023-Autre.pdf", "Autre 2023"), encoding="utf-8")
    (cache / "rss_publications.xml").write_text(
        "<rss><item><title>Autre chose</title><link>https://x/autre</link></item></rss>", encoding="utf-8")
    (sortie / "149.json").write_text(json.dumps({"evaluations": {"liens": PUBLIES}}), encoding="utf-8")
    (sortie / "index.json").write_text(json.dumps({"evaluations": INDEX}), encoding="utf-8")
    monkeypatch.setattr(r, "collecter_plrg", lambda *a: None)
    monkeypatch.setattr(r, "execution_plrg", lambda: ({"149": PROG}, {}))
    monkeypatch.setattr(r.time, "sleep", lambda s: None)
    return cache


def bloc() -> dict:
    neb, rss = r.notes_execution(), r.publications_rss()
    publies, _ = r.evaluations_publiees()
    return r.bloc_evaluations("149", PROG, neb, r.rss_rattachees(rss, {"149": PROG}), r.charger_verifications(),
                              publies["149"])


def site(monkeypatch, reponse) -> list[str]:
    appels = []

    def get(url, **kw):
        appels.append(url)
        return reponse(url)

    monkeypatch.setattr(requests, "get", get)
    return appels


class Reponse:
    def __init__(self, url, statut, corps=""):
        self.url, self.status_code, self.text, self.headers = url, statut, corps, {"content-type": "text/html"}

    def iter_content(self, n):
        yield self.text.encode()[:n]

    def close(self):
        pass


def muet(url):
    raise requests.ConnectTimeout(url)


def test_cache_partiel_apres_collecte_tuee_garde_les_liens_tels_quels(lac):
    liens = bloc()["liens"]
    assert sorted(liens, key=lambda x: x["url"]) == sorted(PUBLIES, key=lambda x: x["url"])  # dates comprises
    index = r.evaluations_publiees()[1]
    annees = {x["annee_execution"] for x in liens if x.get("annee_execution")}
    assert r.index_evaluations(r.notes_execution(), {}, index, annees, r.collecte_incomplete()) == INDEX


def test_site_muet_arret_rapide_et_rien_de_perdu(lac, monkeypatch, capsys):
    appels = site(monkeypatch, muet)
    r.collecter(420)
    assert len(appels) <= 40          # quelques adresses, pas les centaines du cache
    assert "serveur indisponible ou inaccessible" in capsys.readouterr().err
    assert len(bloc()["liens"]) == 3
    assert not r.fichier_documents().exists() or json.loads(r.fichier_documents().read_text()) == {}


@pytest.mark.parametrize("statut", [403, 429])
def test_refus_arrete_la_collecte_et_ne_retire_rien(lac, monkeypatch, statut):
    appels = site(monkeypatch, lambda u: Reponse(u, statut))
    r.collecter(420)
    assert len(appels) <= 8           # au plus les requêtes déjà en vol au moment du refus
    assert len(bloc()["liens"]) == 3


def test_budget_epuise_aucune_requete(lac, monkeypatch):
    appels = site(monkeypatch, muet)
    r.collecter(0)
    assert appels == [] and len(bloc()["liens"]) == 3


@pytest.mark.parametrize("statut", [404, 410])
def test_vraie_disparition_retire_le_lien_publie_meme_non_candidat(lac, monkeypatch, statut):
    r.fichier_verifications().write_text(json.dumps({PUB["url"]: {"statut": 200}}), encoding="utf-8")
    appels = site(monkeypatch, lambda u: Reponse(u, statut if u in {x["url"] for x in PUBLIES} else 404))
    r.collecter(420)
    assert PUB["url"] in appels       # relu bien que le cache le dise bon
    assert bloc()["liens"] == []


def test_relecture_muette_n_efface_pas_une_verification(lac, monkeypatch):
    avant = {PUB["url"]: {"statut": 200, "verifie_le": "2026-11-16"}}
    r.fichier_verifications().write_text(json.dumps(avant), encoding="utf-8")
    site(monkeypatch, muet)
    r.collecter(420)
    assert r.charger_verifications()[PUB["url"]] == avant[PUB["url"]]


def test_nouvelle_adresse_verifiee_remplace_l_ancienne_note(lac):
    url = f"{r.CC}/sites/default/files/NEB-2023-Agriculture_1.pdf"
    r.page_cc(2023).write_text(bouton(url, f"{MISSION} 2023"), encoding="utf-8")
    r.fichier_verifications().write_text(
        json.dumps({url: {"statut": 200, "pdf": True, "verifie_le": "2026-12-23"}}), encoding="utf-8")
    urls = {x["url"] for x in bloc()["liens"]}
    assert url in urls and note(2023)["url"] not in urls


def test_note_d_une_ancienne_mission_n_est_pas_gardee(lac):
    publies, _ = r.evaluations_publiees()
    autre = {**PROG, "mission": "Santé"}
    b = r.bloc_evaluations("149", autre, [], [], {}, publies["149"])
    assert [x["url"] for x in b["liens"]] == [PUB["url"]]
