"""Métadonnées des licences : préserver la version déclarée, sans pilotage du pipeline ni données réelles."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import datapackage as D  # noqa: E402


@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte 1.0", "etalab-1.0"),  # libellé présent dans le catalogue
    ("Licence Ouverte v1.0", "etalab-1.0"),
    ("Licence Ouverte (Etalab) 1.0", "etalab-1.0"),
    ("Open License 1.0", "etalab-1.0"),
    ("Open Licence v1.0", "etalab-1.0"),
    ("fr-lo-1.0", "etalab-1.0"),
    ("Etalab 1.0", "etalab-1.0"),
    ("Licence Ouverte 2.0", "etalab-2.0"),
    ("Licence Ouverte 2.0 (document version 1.0)", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; ODbL 1.0", "ODbL-1.0"),  # priorité historique
    ("Eurostat", "eurostat"),
    ("Réutilisation autorisée (décision 2011/833/UE)", "ue-2011-833"),
    ("CC0", "CC0-1.0"),
    ("Licence inconnue", "non-precisee"),
    (None, "non-precisee"),
    ("Licence Ouverte 1.0.1", "non-precisee"),
    ("Licence Ouverte 1.0-beta", "non-precisee"),
    ("Licence Ouverte 1.0rc1", "non-precisee"),
    ("Licence Ouverte 2.0 (document v1.0)", "etalab-2.0"),
    ("Licence Ouverte 2.0 (ancienne v1.0)", "etalab-2.0"),
    ("Licence Ouverte 3.0", "non-precisee"),
    ("Licence Ouverte 3.0 (ancienne v1.0)", "non-precisee"),
    ("Licence Ouverte 2.1", "non-precisee"),
    ("Licence Ouverte 2.0+local", "non-precisee"),
    ("Licence Ouverte 1.0 ; Licence Ouverte 2.0", "non-precisee"),
    ("Licence Ouverte 2.0 ; Etalab 2.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 ; Etalab 3.0", "non-precisee"),
    ("Licence Ouverte v 1.0", "etalab-1.0"),
    ("Licence Ouverte (document v1.0)", "non-precisee"),
    ("Licence Ouverte 1.0 (date 2026)", "etalab-1.0"),
    ("Licence Ouverte (Etalab) 2.0", "etalab-2.0"),
    ("Etalab-3.0", "non-precisee"),
    ("fr-lo-1.0-beta", "non-precisee"),
    ("Licence Ouverte", "etalab-2.0"),
    ("Licence Ouverte 1.0 beta", "non-precisee"),
    ("Licence Ouverte 1.0 / 2.0", "non-precisee"),
])
def test_version_de_licence_non_substituee(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


@pytest.mark.parametrize("code", list(D.LIBELLES_LICENCE))
def test_licence_canonique_et_libelle_idempotents(code):
    assert D.normaliser_licence(code) == code
    assert D.normaliser_licence(D.LIBELLES_LICENCE[code]) == code
