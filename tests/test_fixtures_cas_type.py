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


def _administrations(monkeypatch, plus):
    """Rafraîchissement cohérent des comptes des administrations."""
    def meta(d):
        c = d["controle"]["arbre_administrations"]
        c["somme_md"] += plus
        c["total_consolide_s13_md"] += plus

    def methode(d):
        d["somme_administrations_md"] += plus
        d["total_consolide_md"] += plus

    _changer(monkeypatch, "meta.json", meta)
    _changer(monkeypatch, "arbre_administrations/methode.json", methode)


def test_des_comptes_des_administrations_rafraichis_ne_bloquent_pas(monkeypatch):
    _administrations(monkeypatch, 0.1)
    C.test_R28a_methode_administrations_ecart_egale_difference()


def test_un_controle_invente_dans_la_fixture_est_refuse(monkeypatch):
    vraie = C._fixture

    def fausse(r):
        d = vraie(r)
        if r == "meta.json":
            d["controle"]["arbre_administrations"]["somme_md"] += 1
        return d

    monkeypatch.setattr(C, "_fixture", fausse)
    with pytest.raises(AssertionError):
        C.test_R28a_methode_administrations_ecart_egale_difference()


def test_une_cle_de_controle_disparue_est_refusee(monkeypatch):
    _changer(monkeypatch, "meta.json", lambda d: d["controle"]["arbre_administrations"].pop("somme_md"))
    with pytest.raises((AssertionError, KeyError)):
        C.test_R28a_methode_administrations_ecart_egale_difference()


def test_un_ordre_different_des_sources_ecartees_ne_bloque_pas(monkeypatch):
    _changer(monkeypatch, "prelevements/affectation.json", lambda d: d["sources_ecartees"].reverse())
    C.test_R15_fixtures_web_entrees_du_cas_type_egales_site()


def _ecarts_figes():
    """Deux écarts par détenteur de l'instantané publié : la source du jour peut n'en avoir plus aucun."""
    return copy.deepcopy([e for e in C._fixture("dette/detenteurs.json")["ecarts"] if "agregat" not in e][:2])


def _ecart_sans_detenteur(d):
    d["ecarts"] = _ecarts_figes()
    d["ecarts"][0].pop("detenteur")


@pytest.mark.parametrize("ecarts", [
    lambda: [],                                                                  # plus aucun écart à la source
    lambda: [{"annee": "2025", "agregat": "Ensemble APU", "ecart_md": 0.4}],     # seule la ligne d'ensemble reste
    _ecarts_figes,
])
def test_des_ecarts_de_la_dette_qui_disparaissent_ne_bloquent_pas(monkeypatch, ecarts):
    _changer(monkeypatch, "dette/detenteurs.json", lambda d: d.update(ecarts=ecarts()))
    C.test_R15b_fixtures_web_dette_egales_site()


@pytest.mark.parametrize("rel,supprimer,essai", [
    ("prelevements/affectation.json", lambda d: d["prelevements"]["tva"]["ventilation"][0].pop("part"),
     "test_R15_fixtures_web_entrees_du_cas_type_egales_site"),
    ("dette/detenteurs.json", _ecart_sans_detenteur, "test_R15b_fixtures_web_dette_egales_site"),
])
def test_une_cle_disparue_d_un_seul_element_est_refusee(monkeypatch, rel, supprimer, essai):
    C.lire(rel)
    _changer(monkeypatch, rel, supprimer)
    with pytest.raises(AssertionError):
        getattr(C, essai)()
