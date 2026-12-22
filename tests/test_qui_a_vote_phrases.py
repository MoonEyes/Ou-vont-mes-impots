"""Banc d'essai de phrases pour le rôle des citations (pipeline/qui_a_vote.py).

La référence est le comportement de `main` (rôle de l'alinéa entier), figé dans tests/donnees/qui_a_vote_phrases.json.
Une citation n'en est écartée que si la phrase dit clairement que l'article est seulement cité, selon quatre patrons
fermés (liste « ecartees », remplie à la main, avec son motif) :
P1  un article « de la loi n° … » n'est jamais un article de code ;
P2  l'article est suivi de « est applicable » ou « s'applique » en fin de phrase (ou avant « et l'article ») ;
P3  « À / Au / Aux … l'article B …, » avec un seul verbe (suppression, ou mots entre guillemets remplacés, insérés ou
    supprimés) : l'article A introduit par un mot de renvoi n'est qu'une référence ;
P4  « Par dérogation à A, B est abrogé… », « Pour les … mentionnés à A, B est abrogé… », « B est abrogé pour les …
    mentionnés à A » : un seul verbe de modification, attaché à B.
Au moindre doute : comme `main`."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import qui_a_vote as Q  # noqa: E402

BANC = json.loads((Path(__file__).resolve().parent / "donnees" / "qui_a_vote_phrases.json").read_text(encoding="utf-8"))


def _nom(i: int, e: dict) -> str:
    return f"{i}-{e['origine']}-{e['source']}"


def _bloc(e: dict) -> list[str]:
    return ([e["entete"]] if "entete" in e else []) + [e["alinea"]]


def _paires(liste: list) -> set[tuple[str, str]]:
    return {(c, a) for c, a in liste}


CAS = [pytest.param(e, id=_nom(i, e)) for i, e in enumerate(BANC)]
FICTIFS = [pytest.param(e, id=_nom(i, e)) for i, e in enumerate(BANC) if "impot" in e]


@pytest.mark.parametrize("e", CAS)
def test_citations_modifiees_comme_main_moins_les_ecartees(e):
    assert set(Q.citations_modifiees(_bloc(e))) == _paires(e["citations"]) - _paires(e["ecartees"]), e.get("motif")


@pytest.mark.parametrize("e", CAS)
def test_propriete_rien_de_ce_que_main_retient_n_est_ecarte_hors_de_la_liste(e):
    perdues = _paires(e["citations"]) - set(Q.citations_modifiees(_bloc(e))) - _paires(e["ecartees"])
    assert not perdues, e["alinea"]


@pytest.mark.parametrize("e", FICTIFS)
def test_les_phrases_du_dernier_refus_restent_retenues(e):
    ok, motif = Q.objet_de_l_impot(e["impot"], _bloc(e))
    assert ok, (motif, e["alinea"])


def test_chaque_ecartee_est_retenue_par_main_et_motivee():
    for e in BANC:
        assert _paires(e["ecartees"]) <= _paires(e["citations"])
        assert bool(e["ecartees"]) == e.get("motif", "").startswith(("P1", "P2", "P3", "P4")), e["alinea"]
