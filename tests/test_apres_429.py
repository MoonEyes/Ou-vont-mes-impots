"""Après un refus 429 (issue #14, lot I18) : plus de demande au même serveur pendant le passage, `Retry-After`
respecté, et ministeres.json juste après une exclusion. Serveurs simulés, données inventées, aucun réseau."""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import formation  # noqa: E402
import local_satellites  # noqa: E402
import sirene  # noqa: E402
from test_controle_volets import ALPHA, GAMMA, _actif, _agregats, _publier, neuf  # noqa: E402,F401
from test_telechargements_caches import Reponse, portail, satellites  # noqa: E402,F401


# --- local_satellites et formation : un 429 arrête les demandes à ce serveur ------------------------------------------

def _hotes(appels, hote):
    return [u for u in appels if urlparse(u).netloc == hote]


def _freine(monkeypatch, satellites, hote):
    """Le portail simulé des satellites répond 429 pour `hote`."""
    bon = requests.get

    def get(url, params=None, **k):
        if urlparse(url).netloc == hote:
            satellites["appels"].append(url)
            return Reponse(status=429)
        return bon(url, params, **k)

    monkeypatch.setattr(requests, "get", get)


def test_sispea_un_429_arrete_les_fichiers_suivants(satellites, monkeypatch):
    local_satellites.collecter()                       # les fichiers d'un passage précédent sont là
    _freine(monkeypatch, satellites, "data.ofb.fr")
    satellites["appels"].clear()
    etat = local_satellites.collecter(forcer=True)
    assert len(_hotes(satellites["appels"], "data.ofb.fr")) == 1
    codes = [f"sispea_{c}" for c in local_satellites.SISPEA_FICHES]
    assert all("429" in etat[c] for c in codes)
    assert etat["banatic"] == "ok"   # les autres serveurs sont demandés


def test_datagouv_un_429_arrete_aussi_le_stock_sirene(satellites, monkeypatch):
    local_satellites.collecter()
    _freine(monkeypatch, satellites, "www.data.gouv.fr")
    satellites["appels"].clear()
    vu = []
    monkeypatch.setattr(local_satellites, "collecter_sieges", lambda sirens: vu.append(sirens) or {})
    etat = local_satellites.collecter(forcer=True)
    assert len(_hotes(satellites["appels"], "www.data.gouv.fr")) == 1
    assert not vu and "429" in etat["extrait_sieges_ccas"]


def test_stock_sirene_un_429_n_est_pas_reessaye(monkeypatch):
    appels = portail(monkeypatch, lambda url, params: Reponse(status=429))
    assert local_satellites.url_stock_etablissements() is None and len(appels) == 1


def test_formation_un_429_arrete_le_portail(tmp_path, monkeypatch):
    monkeypatch.setattr(formation, "ROOT", tmp_path)
    monkeypatch.setattr(formation, "BRUT", tmp_path / "brut")
    monkeypatch.setattr(formation, "MANIFESTE", tmp_path / "manifeste.json")
    monkeypatch.setattr(formation, "sirens_a_resoudre", lambda: [])
    cdc = urlparse(formation.CDC).netloc
    appels = portail(monkeypatch, lambda url, params: Reponse(status=429))
    etat = formation.collecter(forcer=True)
    assert len(_hotes(appels, cdc)) == 1
    assert all("429" in etat[sid] for sid in formation.SOURCES)
    assert len(_hotes(appels, urlparse(formation.RUF_URL).netloc)) == 1   # autre serveur : demandé une fois


# --- sirene : Retry-After, arrêt partagé, plafond ---------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch, tmp_path):
    """API simulée, horloge factice : `time.sleep` avance l'horloge."""
    import threading
    monkeypatch.setattr(sirene, "CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(sirene, "_frein", {"arret": False, "jusqua": 0.0, "creneau": 0.0})
    etat = {"horloge": 1000.0, "attentes": [], "appels": [], "reponses": lambda n: (429, {})}
    verrou = threading.Lock()

    def dormir(s):
        with verrou:
            etat["attentes"].append(s)
            etat["horloge"] += max(0, s)

    def get(url, params=None, **k):
        with verrou:
            etat["appels"].append((etat["horloge"], params["q"]))
            code, entetes = etat["reponses"](len(etat["appels"]))
        r = Reponse(status=code)
        r.headers = entetes
        r.json = lambda: {"results": [{"siren": params["q"], "nature_juridique": "5710", "nom_complet": "ACME"}]}
        return r

    monkeypatch.setattr(sirene.time, "sleep", dormir)
    monkeypatch.setattr(sirene.time, "monotonic", lambda: etat["horloge"])
    monkeypatch.setattr(requests, "get", get)
    return etat


SIRENS = [f"{i:09d}" for i in range(100_000_000, 100_000_200)]


@pytest.mark.parametrize("entetes", [{}, {"Retry-After": "900"}])
def test_sirene_sans_delai_ou_trop_long_arret_pour_tous(api, entetes):
    api["reponses"] = lambda n: (429, entetes)
    _, restants = sirene.resoudre(SIRENS, cache={})
    assert restants == len(SIRENS) and len(api["appels"]) <= 10   # au plus les demandes déjà parties
    n = len(api["appels"])
    assert sirene.resoudre(SIRENS, cache={})[1] == len(SIRENS) and sirene._interroger(SIRENS[0]) is None
    assert len(api["appels"]) == n                               # l'arrêt vaut pour tout le passage
    assert sum(api["attentes"]) < 5                              # pas d'espacement pour rien une fois arrêté


def test_sirene_retry_after_attendu_par_tous_les_fils(api):
    api["reponses"] = lambda n: (429, {"Retry-After": "30"}) if n == 1 else (200, {})
    cache, restants = sirene.resoudre(SIRENS[:30], cache={}, paralleles=1)
    assert restants == 0 and api["appels"][1][0] >= api["appels"][0][0] + 30


def test_sirene_429_repetes_finissent_par_arreter(api):
    api["reponses"] = lambda n: (429, {"Retry-After": "30"})
    assert sirene._interroger(SIRENS[0]) is None and len(api["appels"]) == 5
    heures = [h for h, _ in api["appels"]]
    assert all(b - a >= 30 for a, b in zip(heures, heures[1:]))
    assert sirene._interroger(SIRENS[1]) is None and len(api["appels"]) == 5


def test_sirene_apres_la_pause_les_demandes_restent_espacees(api):
    sirene._freiner(30)
    partis = []
    for _ in range(3):
        depart = api["horloge"] = 1000.0   # trois fils qui arrivent au même instant
        assert sirene._attendre()
        partis.append(api["horloge"] - depart)
    assert partis == pytest.approx([30, 30 + sirene.PAUSE_S, 30 + 2 * sirene.PAUSE_S])


# --- ministeres.json après une exclusion (#56) ------------------------------------------------------------------------

def _viser(org, *ministeres, domaines=("Santé", "Budget")):
    """La même organisation, qui déclare désormais une action par ministère cité."""
    import controle
    actions = [{"reponsablesPublics": [f"{controle.FONCTION_GOUV} - {m}"]} for m in ministeres]
    exercice = org["exercices"][0]["publicationCourante"]
    activite = {"publicationCourante": {"domainesIntervention": list(domaines), "actionsRepresentationInteret": actions}}
    return {**org, "exercices": [{"publicationCourante": {**exercice, "activites": [activite]}}]}


BETA = _actif("W2", "Organisation Beta", ministere="Logement", domaine="Impôts")
EXCLUE = {"categorieOrganisation": {"code": "AVIND", "label": "Avocat"}}


@pytest.mark.parametrize("autres,aujourd_hui", [
    ((ALPHA, GAMMA), _viser(BETA, "Logement", "Justice", domaines=("Impôts", "Budget"))),   # cible ajoutée
    ((ALPHA,), _viser(BETA, "Logement", "Justice", domaines=("Impôts", "Budget"))),
    ((ALPHA, GAMMA), _viser(BETA, "Justice", domaines=("Impôts", "Budget"))),               # cible remplacée
    ((ALPHA, GAMMA), _viser(BETA, "Logement")),                                             # domaine remplacé
])
def test_exclue_qui_a_change_sa_declaration(neuf, autres, aujourd_hui):
    """On soustrait ce que l'exclue avait apporté à la version publiée, et le changement est dit."""
    _publier(neuf, *autres)
    attendu = _agregats(neuf)
    _publier(neuf, *autres, BETA)
    neuf.repertoire(autres[0], {**aujourd_hui, **EXCLUE})   # et une autre sortie, le volet est gardé
    if len(autres) == 1:
        neuf.repertoire({**aujourd_hui, **EXCLUE})
    import controle
    controle.produire()
    assert _agregats(neuf) == attendu
    assert neuf.lire("lobbying/ministeres.json")["retraits_depuis_publication"]["agregats_approches"] == 1
