"""realisations : les liens d'évaluation de la Cour des comptes déjà publiés ne disparaissent pas parce que la
vérification ou la collecte n'a pas pu se faire (ccomptes.fr injoignable depuis le runner, collecte tuée à 3600 s).
Un échec explicite (404, pas un PDF) les retire toujours. Refs #3 (run 50727592998 : evaluations 0, 1211 lignes
perdues dont 1208 liens, 3 années de l'index)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import realisations as r  # noqa: E402

META = {"mission": "Agriculture", "libelle": "Économie et développement durable de l'agriculture"}
NEB24 = {"titre": "Agriculture 2024", "url": "https://x/neb24.pdf", "annee": 2024, "page": "https://x/p"}
NEB19 = {"titre": "Agriculture 2019", "url": "https://x/neb19.pdf", "annee": 2019, "page": "https://x/p"}
LIEN24 = {"type": "note d'exécution budgétaire (NEB)", "annee_execution": 2024, "url": NEB24["url"],
          "verifie": True, "verifie_le": "2026-11-10", "statut_http": 200}
LIEN19 = {**LIEN24, "annee_execution": 2019, "url": NEB19["url"]}
PUB = {"type": "publication", "titre": "t", "url": "https://x/pub", "verifie": True, "verifie_le": "2026-11-10",
       "statut_http": 200}


def urls(bloc):
    return [x["url"] for x in bloc["liens"]]


def test_sans_verification_ni_publie_le_comportement_est_inchange():
    assert r.bloc_evaluations("149", META, [NEB24], [], {})["liens"] == []


def test_lien_non_verifiable_garde_la_version_publiee():
    publie = {"liens": [LIEN24]}
    for verifs in ({}, {NEB24["url"]: {"statut": None, "erreur": "ConnectTimeout"}}):
        b = r.bloc_evaluations("149", META, [NEB24], [], verifs, publie=publie)
        assert b["liens"] == [LIEN24]


def test_echec_explicite_retire_toujours_le_lien():
    publie = {"liens": [LIEN24]}
    for v in ({"statut": 404}, {"statut": 200, "pdf": False}):
        b = r.bloc_evaluations("149", META, [NEB24], [], {NEB24["url"]: v}, publie=publie)
        assert b["liens"] == [] and b["liens_ecartes_non_verifies"] == 1


def test_lien_verifie_remplace_le_publie():
    v = {NEB24["url"]: {"statut": 200, "pdf": True, "verifie_le": "2026-12-21"}}
    b = r.bloc_evaluations("149", META, [NEB24], [], v, publie={"liens": [LIEN24]})
    assert urls(b) == [NEB24["url"]] and b["liens"][0]["verifie_le"] == "2026-12-21"


def test_annee_dont_la_page_n_est_pas_collectee_garde_ses_liens():
    publie = {"liens": [LIEN24, LIEN19]}
    b = r.bloc_evaluations("149", META, [NEB24], [], {}, publie=publie)        # page 2019 absente du cache
    assert urls(b) == [NEB24["url"], NEB19["url"]]


def test_flux_rss_absent_garde_les_publications_publiees():
    b = r.bloc_evaluations("149", META, [], [], {}, publie={"liens": [LIEN24, PUB]}, rss_absent=True)
    assert set(urls(b)) == {NEB24["url"], PUB["url"]}
    b = r.bloc_evaluations("149", META, [], [], {}, publie={"liens": [LIEN24, PUB]}, rss_absent=False)
    assert PUB["url"] not in urls(b)


def test_echec_explicite_retire_aussi_un_lien_publie_hors_candidats():
    b = r.bloc_evaluations("149", META, [], [], {NEB24["url"]: {"statut": 404}}, publie={"liens": [LIEN24]})
    assert b["liens"] == []


def test_index_garde_les_annees_publiees_sans_notes_collectees():
    publie = {"notes_execution_trouvees": 693, "annees": [2020, 2021, 2022], "liens_verifies": 962}
    assert r.index_evaluations([], {}, publie) == publie
    neuf = r.index_evaluations([NEB24], {NEB24["url"]: {"statut": 200}}, publie)
    assert neuf == {"notes_execution_trouvees": 1, "annees": [2024], "liens_verifies": 1}
    assert r.index_evaluations([NEB24], {}, publie)["liens_verifies"] == 962     # aucune vérification faite


# --- Relecture du 21/12 sur #5 (points 1 et 2) et mutation survivante ------------------------------------------------


def test_neb_publiee_hors_candidats_non_pdf_n_est_pas_reintroduite():
    """Point 1 : une NEB publiée dont la vérification dit statut 200 mais pdf False est retirée, y compris quand
    elle n'est plus candidate (neb vide)."""
    v = {NEB24["url"]: {"statut": 200, "pdf": False}}
    assert r.bloc_evaluations("149", META, [], [], v, publie={"liens": [LIEN24]})["liens"] == []
    assert r.bloc_evaluations("149", META, [NEB24], [], v, publie={"liens": [LIEN24]})["liens"] == []
    v = {NEB24["url"]: {"statut": 200}}                      # pdf absent = pas un PDF établi
    assert r.bloc_evaluations("149", META, [], [], v, publie={"liens": [LIEN24]})["liens"] == []


def test_neb_publiee_hors_candidats_pdf_ok_ou_non_verifiee_reste_reprise():
    publie = {"liens": [LIEN24]}
    for v in ({NEB24["url"]: {"statut": 200, "pdf": True}}, {NEB24["url"]: {"statut": None}}, {}):
        assert urls(r.bloc_evaluations("149", META, [], [], v, publie=publie)) == [NEB24["url"]]


def test_publication_non_neb_conserve_sa_regle():
    """La règle pdf ne vaut que pour une NEB : une publication du flux garde la sienne (statut 200 suffit)."""
    v = {PUB["url"]: {"statut": 200, "pdf": False}}
    b = r.bloc_evaluations("149", META, [], [], v, publie={"liens": [PUB]}, rss_absent=True)
    assert urls(b) == [PUB["url"]]
    b = r.bloc_evaluations("149", META, [], [], v, publie={"liens": [PUB]}, rss_absent=False)
    assert urls(b) == []


def test_publication_du_flux_presente_sans_verification_garde_la_version_publiee():
    """Mutation survivante : le flux RSS est présent et rattache la publication au programme, mais sa vérification
    est absente ou nulle : le lien publié est repris ; un 404 explicite le retire ; sans publié, il est écarté."""
    cand = {"titre": "t", "url": PUB["url"], "programme": "149"}
    publie = {"liens": [PUB]}
    for verifs in ({}, {PUB["url"]: {"statut": None}}):
        b = r.bloc_evaluations("149", META, [], [cand], verifs, publie=publie, rss_absent=False)
        assert b["liens"] == [PUB] and b["liens_ecartes_non_verifies"] == 0
        b = r.bloc_evaluations("149", META, [], [cand], verifs, publie=None, rss_absent=False)
        assert b["liens"] == [] and b["liens_ecartes_non_verifies"] == 1
    b = r.bloc_evaluations("149", META, [], [cand], {PUB["url"]: {"statut": 404}}, publie=publie)
    assert b["liens"] == []
    autre = {**cand, "programme": "150"}                      # candidat d'un autre programme : ignoré ici
    b = r.bloc_evaluations("149", META, [], [autre], {}, publie=publie, rss_absent=False)
    assert b["liens"] == []


PUBLIE_INDEX = {"notes_execution_trouvees": 693, "annees": [2020, 2021, 2022], "liens_verifies": 9}


def test_index_distingue_absence_de_verification_et_echec_explicite():
    """Point 2 : 9 publiés ; 404/410 -> 0 ; statut absent -> 9 ; avec ou sans NEB résolues."""
    echecs = ({NEB24["url"]: {"statut": 404}}, {NEB24["url"]: {"statut": 410}},
              {"a": {"statut": 404}, "b": {"statut": 410}})
    absents = ({}, {NEB24["url"]: {"statut": None, "erreur": "ConnectTimeout"}})
    for neb in ([], [NEB24]):
        for v in echecs:
            assert r.index_evaluations(neb, v, PUBLIE_INDEX)["liens_verifies"] == 0
        for v in absents:
            assert r.index_evaluations(neb, v, PUBLIE_INDEX)["liens_verifies"] == 9
    # un échec explicite mêlé à des vérifications absentes : aucun 200, donc 0 vérifié (pas de reprise de l'ancien)
    mixte = {"a": {"statut": 404}, "b": {"statut": None}}
    assert r.index_evaluations([NEB24], mixte, PUBLIE_INDEX)["liens_verifies"] == 0
    # un seul 200 : le compte est celui du passage
    assert r.index_evaluations([NEB24], {"a": {"statut": 200}, "b": {"statut": 404}}, PUBLIE_INDEX)["liens_verifies"] == 1


def test_index_echec_explicite_sans_note_garde_les_autres_champs_historiques():
    b = r.index_evaluations([], {NEB24["url"]: {"statut": 404}}, PUBLIE_INDEX)
    assert b == {**PUBLIE_INDEX, "liens_verifies": 0}
    assert PUBLIE_INDEX["liens_verifies"] == 9                # le publié n'est pas modifié en place
    assert r.index_evaluations([], {NEB24["url"]: {"statut": None}}, PUBLIE_INDEX) == PUBLIE_INDEX


def test_index_les_annees_resolues_ne_prouvent_pas_la_disponibilite():
    """Une NEB résolue (année connue) dont la vérification est absente ne retire rien et ne change pas le compteur."""
    b = r.index_evaluations([NEB24], {}, PUBLIE_INDEX)
    assert b == {"notes_execution_trouvees": 1, "annees": [2024], "liens_verifies": 9}


def test_index_sans_note_compte_les_liens_verifies_pendant_le_passage():
    for statuts in ([200], [200, 404], [200, 200, None]):
        verifs = {str(i): {"statut": s} for i, s in enumerate(statuts)}
        assert r.index_evaluations([], verifs, PUBLIE_INDEX) == {
            **PUBLIE_INDEX, "liens_verifies": statuts.count(200)}
    assert PUBLIE_INDEX["liens_verifies"] == 9
