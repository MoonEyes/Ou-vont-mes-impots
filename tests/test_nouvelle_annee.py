"""Changement d'année : une situation normale des sources ne doit pas faire échouer la mise à jour (issue #14)."""
import copy

import pytest

import test_dette as D
import test_formation as F


def test_derniere_annee_du_cpf_complete_ne_bloque_pas(monkeypatch):
    """Début d'année : les 12 mois sont publiés, aucun mois de l'année suivante."""
    index = copy.deepcopy(F.INDEX)
    del index["cpf"]["annees"][max(index["cpf"]["annees"])]
    monkeypatch.setattr(F, "INDEX", index)
    F.test_mois_somment_a_l_annee_et_financeurs_au_montant()


def test_une_annee_ancienne_incomplete_est_refusee(monkeypatch):
    index = copy.deepcopy(F.INDEX)
    index["cpf"]["annees"][min(index["cpf"]["annees"])]["complete"] = False
    monkeypatch.setattr(F, "INDEX", index)
    with pytest.raises(AssertionError):
        F.test_mois_somment_a_l_annee_et_financeurs_au_montant()


def _sans_annees_bce(monkeypatch, combien):
    enc = copy.deepcopy(D.ENC)
    der = int(enc["derniere_annee"])
    for s in enc["bce"]["secteurs"].values():
        for a in range(der - combien + 1, der + 1):
            s["md"].pop(str(a), None)
    monkeypatch.setattr(D, "ENC", enc)


def test_bce_en_retard_d_un_an_ne_bloque_pas(monkeypatch):
    _sans_annees_bce(monkeypatch, 1)
    D.test_series_couvrent_2000_a_la_derniere_annee()


def test_bce_en_retard_de_deux_ans_est_refusee(monkeypatch):
    _sans_annees_bce(monkeypatch, 2)
    with pytest.raises(AssertionError):
        D.test_series_couvrent_2000_a_la_derniere_annee()
