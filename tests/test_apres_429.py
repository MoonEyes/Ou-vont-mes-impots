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


# --- ministeres.json : les cas relevés par le juge (lignes tronquées à cinq, fonctions, années) -----------------------

ASSEMBLEE = "Député"


def _declare(ident, nom, cibles, domaines=("Santé",), an=2025, **k):
    """Organisation qui déclare, pour l'année `an`, une action par couple (fonction, cible) de `cibles`."""
    import controle
    actions = [{"reponsablesPublics": [f"{f or controle.FONCTION_GOUV} - {c}"]} for f, c in cibles]
    org = _actif(ident, nom, **k)
    exercice = org["exercices"][0]["publicationCourante"]
    activites = [{"publicationCourante": {"domainesIntervention": list(domaines),
                                          "actionsRepresentationInteret": actions}}]
    return {**org, "exercices": [{"publicationCourante": {**exercice, "dateFin": f"31-12-{an}",
                                                          "activites": activites}}]}


def _exclure(neuf, autres, publiee, aujourd_hui):
    """Publie `autres` + `publiee`, puis `aujourd_hui` l'exclut pendant qu'une organisation sort (volet gardé).
    Renvoie (ministeres.json attendu : une production de `autres` seuls, celui obtenu)."""
    import controle

    def vue():
        m = neuf.lire("lobbying/ministeres.json")
        return ({(c["fonction"], c["cible"]): (c["actions"], c["organisations"], c["par_annee"]) for c in m["cibles"]},
                {d["domaine"]: (d["activites"], d["organisations"]) for d in m["domaines"]})

    sortante = _actif("W9", "Organisation Sortante")
    _publier(neuf, *autres, sortante)
    attendu = vue()
    _publier(neuf, *autres, sortante, publiee)
    neuf.repertoire(*autres, {**aujourd_hui, **EXCLUE})
    controle.produire()
    return attendu, vue(), neuf.lire("lobbying/organisations.json")["retraits_depuis_publication"]["agregats_approches"]


def test_un_meme_nom_sous_deux_fonctions_ne_touche_pas_aux_autres(neuf):
    autre = _declare("W1", "Organisation Alpha", [(ASSEMBLEE, "Justice")] * 3)
    publiee = _declare("W2", "Organisation Beta", [(None, "Justice")] * 2)
    aujourd_hui = _declare("W2", "Organisation Beta", [(None, "Justice")])
    attendu, obtenu, approches = _exclure(neuf, [autre], publiee, aujourd_hui)
    assert obtenu == attendu and approches == 1


SIX = [(None, f"Cible {i}") for i in range(6)]
NOMS_SIX = tuple(f"Domaine {i}" for i in range(6))


def test_plus_de_cinq_cibles_et_une_activite_ajoutee(neuf):
    autre = _declare("W1", "Organisation Alpha", SIX, NOMS_SIX)
    publiee = _declare("W2", "Organisation Beta", SIX, NOMS_SIX)
    ajout = _declare("W2", "Organisation Beta", [(None, "Cible 0")], ("Domaine 0",))
    exercice = publiee["exercices"][0]["publicationCourante"]
    activites = exercice["activites"] + ajout["exercices"][0]["publicationCourante"]["activites"]
    aujourd_hui = {**publiee, "exercices": [{"publicationCourante": {**exercice, "activites": activites}}]}
    attendu, obtenu, approches = _exclure(neuf, [autre], publiee, aujourd_hui)
    assert obtenu == attendu and approches == 1


def test_ex_aequo_dans_un_autre_ordre(neuf):
    autre = _declare("W1", "Organisation Alpha", SIX, NOMS_SIX)
    publiee = _declare("W2", "Organisation Beta", SIX, NOMS_SIX)
    aujourd_hui = _declare("W2", "Organisation Beta", SIX[::-1], NOMS_SIX[::-1])
    attendu, obtenu, approches = _exclure(neuf, [autre], publiee, aujourd_hui)
    assert obtenu == attendu and approches == 1   # plus de cinq : rien ne prouve que la ligne dit tout


def test_une_annee_ne_perd_pas_plus_qu_elle_n_a(neuf):
    autre = _declare("W1", "Organisation Alpha", [(None, "Justice")] * 4, an=2024)
    publiee = _declare("W2", "Organisation Beta", [(None, "Justice")] * 2, an=2024)
    aujourd_hui = _declare("W2", "Organisation Beta", [(None, "Justice")] * 3, an=2025)
    attendu, obtenu, approches = _exclure(neuf, [autre], publiee, aujourd_hui)
    assert obtenu == attendu and approches == 1


def test_exercice_redate_est_dit(neuf):
    autre = _declare("W1", "Organisation Alpha", [(None, "Justice")])
    publiee = _declare("W2", "Organisation Beta", [(None, "Justice")], an=2024)
    aujourd_hui = _declare("W2", "Organisation Beta", [(None, "Justice")], an=2025)
    assert _exclure(neuf, [autre], publiee, aujourd_hui)[2] == 1


def test_sirene_le_budget_borne_les_pauses(api):
    api["reponses"] = lambda n: (429, {"Retry-After": "300"})
    sirene.resoudre(SIRENS[:5], budget_s=60, cache={}, paralleles=1)
    assert api["horloge"] - 1000.0 <= 60


# --- Contre-revue : créneaux réservés, fonction d'une cible que la version publiée ne dit pas -------------------------

def test_sirene_apres_l_echeance_les_creneaux_restent_tenus(api):
    """Arrivées tardives : la pause est finie mais un créneau est déjà pris."""
    sirene._frein.update(jusqua=1030.0, creneau=1030.3)
    api["horloge"] = 1030.0
    partis = []
    for _ in range(3):
        assert sirene._attendre()
        partis.append(api["horloge"])
    assert all(b - a >= sirene.PAUSE_S - 1e-6 for a, b in zip([1030.3 - sirene.PAUSE_S] + partis, partis))


def test_sirene_limite_depassee_meme_pause_finie(api):
    sirene._frein.update(jusqua=1020.0)
    api["horloge"] = 1030.0
    assert not sirene._attendre(1029.9)


def test_meme_nom_sous_une_autre_fonction_est_dit_approche(neuf):
    """Mêmes nombres, mêmes dépenses, mais la fonction a changé : la version publiée ne permet pas de le voir."""
    autre = _declare("W1", "Organisation Alpha", [(ASSEMBLEE, "Justice")])
    publiee = _declare("W2", "Organisation Beta", [(None, "Justice")])
    aujourd_hui = _declare("W2", "Organisation Beta", [(ASSEMBLEE, "Justice")])
    assert _exclure(neuf, [autre], publiee, aujourd_hui)[2] == 1


@pytest.mark.parametrize("cibles,domaines", [([(None, "Justice"), (None, "Logement")], ("Santé", "Budget"))])
def test_repartition_invisible_est_dite_approchee(neuf, cibles, domaines):
    """Deux activités et deux domaines : la ligne publiée ne dit pas lequel va avec quelle cible."""
    org = _declare("W2", "Organisation Beta", cibles, domaines)
    exercice = org["exercices"][0]["publicationCourante"]
    org = {**org, "exercices": [{"publicationCourante": {**exercice, "activites": exercice["activites"] * 2}}]}
    assert _exclure(neuf, [_declare("W1", "Organisation Alpha", cibles[:1])], org, org)[2] == 1
