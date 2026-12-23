"""Encours de la dette dans dette/index.json : vide, en texte ou négatif, il est refusé avant publication (issue #14)."""
import copy

import pytest

import test_contrat as T

CHEMINS = [("md",), ("pct_pib",), ("eurostat_md",), ("dernier_trimestre", "md")]


def _index(chemin, valeur):
    doc = copy.deepcopy(T._charger("dette/index.json"))
    cible = doc["synthese"]["encours_maastricht"]
    for k in chemin[:-1]:
        cible = cible[k]
    cible[chemin[-1]] = valeur
    return doc


@pytest.mark.parametrize("valeur", [None, "", "3460.1", {}, -1, 0])
@pytest.mark.parametrize("chemin", CHEMINS, ids=".".join)
def test_encours_non_exploitable_refuse(chemin, valeur):
    assert T._erreurs("dette_index.schema.json", _index(chemin, valeur))


@pytest.mark.parametrize("chemin", CHEMINS, ids=".".join)
def test_encours_different_accepte(chemin):
    assert not T._erreurs("dette_index.schema.json", _index(chemin, 4000.5))


def test_dernier_trimestre_sans_valeur_refuse():
    doc = _index(("dernier_trimestre",), {"periode": "2099-Q1"})
    assert T._erreurs("dette_index.schema.json", doc)


@pytest.mark.parametrize("valeur", [None, "", "292.6", -1, 0])
def test_dette_sociale_annee_non_exploitable_refusee(valeur):
    doc = copy.deepcopy(T._charger("dette/index.json"))
    doc["dette_sociale"]["asso_maastricht_md"]["2025"] = valeur
    assert T._erreurs("dette_index.schema.json", doc)


def test_dette_sociale_serie_vide_refusee():
    doc = copy.deepcopy(T._charger("dette/index.json"))
    doc["dette_sociale"]["asso_maastricht_md"] = {}
    assert T._erreurs("dette_index.schema.json", doc)


@pytest.mark.parametrize("cle", ["eurostat_md", "dernier_trimestre"])
def test_encours_absent_refuse(cle):
    doc = copy.deepcopy(T._charger("dette/index.json"))
    del doc["synthese"]["encours_maastricht"][cle]
    assert T._erreurs("dette_index.schema.json", doc)
