"""Les fixtures web de la dette sont un instantané publié : un rafraîchissement des données ne doit pas faire échouer
la mise à jour (le workflow ne peut pas récrire les fixtures), mais une valeur inventée reste refusée (issue #3)."""
import copy

import pytest

import test_coherence as C


def test_un_trimestre_de_plus_ne_bloque_pas(monkeypatch):
    for rel in C.INSTANTANE_DETTE:
        C.lire(rel)
    encours = copy.deepcopy(C.lire("dette/encours.json"))
    e = encours["insee"]["Ensemble"]
    e["dernier_trimestre"] = {"periode": "2099-Q1", "md": 1.0}
    e.setdefault("trimestres", {})["2099-Q1"] = 1.0
    monkeypatch.setitem(C._cache, "dette/encours.json", encours)
    C.test_R15b_fixtures_web_dette_egales_site()


def test_une_valeur_inventee_dans_une_fixture_est_refusee(monkeypatch):
    vraie = C._fixture

    def fausse(rel):
        d = vraie(rel)
        if rel == "dette/encours.json":
            d["insee"]["Ensemble"]["md"]["2025"] += 1
        return d

    monkeypatch.setattr(C, "_fixture", fausse)
    with pytest.raises(AssertionError):
        C.test_R15b_fixtures_web_dette_egales_site()


def test_une_cle_disparue_des_donnees_est_refusee(monkeypatch):
    index = copy.deepcopy(C.lire("dette/index.json"))
    del index["synthese"]["encours_maastricht"]
    monkeypatch.setitem(C._cache, "dette/index.json", index)
    with pytest.raises(AssertionError):
        C.test_R15b_fixtures_web_dette_egales_site()
