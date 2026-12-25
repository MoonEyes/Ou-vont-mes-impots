"""tests/version_gardee.py : quel statut est lu, et quelles années une version gardée peut ne pas porter."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import passage_statuts as ps  # noqa: E402
from version_gardee import (annees_a_comparer, gardee, millesime_suivant, sans_renvoi_admis,  # noqa: E402
                            valeur_admise)


def test_statut_lu_dans_le_rapport_puis_le_journal(tmp_path, monkeypatch):
    rapport, journal = tmp_path / "rapport.json", tmp_path / "journal.json"
    monkeypatch.setattr(ps, "RAPPORT", rapport)
    monkeypatch.setattr(ps, "JOURNAL", journal)
    assert not gardee("sport")   # ni rapport ni journal : contrôles stricts

    def ecrire(f, statut):
        f.write_text(json.dumps({"etapes": [{"etape": "sport", "statut": statut}]}), encoding="utf-8")

    for statut, attendu in [("produit", False), ("partiel", False), ("conserve", True), ("echec", True),
                            ("reporte", True)]:
        ecrire(rapport, statut)   # CI sans journal : le rapport publié suffit
        assert gardee("sport") is attendu, statut
        assert not gardee("dette")
    ecrire(journal, "produit")   # le passage en cours l'emporte
    assert not gardee("sport")


def test_seule_une_annee_plus_recente_peut_manquer():
    assert annees_a_comparer([2023, 2024], [2023, 2024, 2025], True) == [2023, 2024]
    assert annees_a_comparer([2023, 2024], [2023, 2024], False) == [2023, 2024]
    for copie, source, ancien in [([2024], [2023, 2024], True), ([2023], [2023, 2024, 2025], True),
                                  ([], [2023], True), ([2023, 2025], [2023, 2024, 2025], True),
                                  ([2023], [2023, 2024], False), ([2023, 2024], [2023], True)]:
        with pytest.raises(AssertionError):
            annees_a_comparer(copie, source, ancien)


def test_valeur_absente_admise_sur_la_derniere_annee_seulement():
    assert valeur_admise(None, 5, 2025, 2025, True) and valeur_admise(5, 5, 2024, 2025, False)
    for copie, source, annee, ancien in [(None, 5, 2024, True), (None, 5, 2025, False), (4, 5, 2025, True),
                                         (5, None, 2025, True)]:
        assert not valeur_admise(copie, source, annee, 2025, ancien), (copie, source, annee, ancien)


def test_une_annee_au_plus_sans_renvoi():
    annees = ["2023", "2024", "2025"]
    assert sans_renvoi_admis("2025", annees, ["2023", "2024"], True)
    assert not sans_renvoi_admis("2024", annees, ["2023"], True)
    assert not sans_renvoi_admis("2025", annees, ["2023", "2024"], False)
    assert not sans_renvoi_admis("2025", annees, [], True)


def test_millesime_suivant_seulement():
    assert millesime_suivant("Exécution 2025", "Exécution 2024")
    for source, copie in [("Exécution 2024", "Exécution 2024"), ("Exécution 2026", "Exécution 2024"),
                          ("Exécution 2024", "Exécution 2025"), ("LFI 2025", "Exécution 2024"),
                          ("Exécution 2025", None), ("Exécution 2025", "x")]:
        assert not millesime_suivant(source, copie), (source, copie)
