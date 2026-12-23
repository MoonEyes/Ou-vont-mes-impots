"""Fixtures web du calcul personnel : instantané publié. Un rafraîchissement des données ne doit pas faire échouer la
mise à jour (le workflow ne peut pas récrire les fixtures), une valeur inventée ou une clé disparue reste refusée
(issue #14)."""
import copy

import pytest

import test_coherence as C


def _changer(monkeypatch, rel, modifier):
    d = copy.deepcopy(C.lire(rel))
    modifier(d)
    monkeypatch.setitem(C._cache, rel, d)


def _part(d):
    d["prelevements"]["tva"]["ventilation"][0]["part"] += 0.001


def _tranche(d):
    d["tranches"][0]["taxes_produits_eur_par_uc"]["central"] += 1


def _teom(d):
    d["communes"]["69123"][4] += 1


def _deficit(d):
    d["etat"]["annees"]["Exécution 2024"]["depenses_nettes_bg_md"] += 0.1


@pytest.mark.parametrize("rel,modifier", [
    ("prelevements/affectation.json", _part),
    ("prelevements/tva_conso.json", _tranche),
    ("prelevements/taxe_fonciere/69.json", _teom),
    ("deficit.json", _deficit),
])
def test_une_valeur_rafraichie_ne_bloque_pas(monkeypatch, rel, modifier):
    _changer(monkeypatch, rel, modifier)
    C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()


def test_un_total_de_l_etat_revise_ne_bloque_pas(monkeypatch):
    monkeypatch.setattr(C, "TOTAL_MD", C.TOTAL_MD + 0.1)
    C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()


def test_une_commune_disparue_hors_lyon_ne_bloque_pas(monkeypatch):
    _changer(monkeypatch, "prelevements/taxe_fonciere/69.json", lambda d: d["communes"].pop("69001"))
    C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()


@pytest.mark.parametrize("rel,modifier", [
    ("prelevements/affectation.json", _part),
    ("prelevements/tva_conso.json", _tranche),
    ("prelevements/taxe_fonciere/69.json", _teom),
    ("arbre/racine.json", lambda d: d.update(md=d["md"] + 1)),
    ("deficit.json", _deficit),
])
def test_une_valeur_inventee_dans_une_fixture_est_refusee(monkeypatch, rel, modifier):
    vraie = C._fixture

    def fausse(r):
        d = vraie(r)
        if r == rel:
            modifier(d)
        return d

    monkeypatch.setattr(C, "_fixture", fausse)
    with pytest.raises(AssertionError):
        C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()


@pytest.mark.parametrize("rel,supprimer", [
    ("prelevements/affectation.json", lambda d: d["prelevements"].pop("tva")),
    ("prelevements/tva_conso.json", lambda d: d.pop("tranches")),
    ("prelevements/taxe_fonciere/69.json", lambda d: d["communes"].pop("69123")),
    ("deficit.json", lambda d: d.pop("etat")),
])
def test_une_cle_disparue_des_donnees_est_refusee(monkeypatch, rel, supprimer):
    _changer(monkeypatch, rel, supprimer)
    with pytest.raises(AssertionError):
        C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()
