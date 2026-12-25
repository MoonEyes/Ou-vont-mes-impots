"""tests/version_gardee.py : quel statut est lu, et quelles années une version gardée peut ne pas porter."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import passage_statuts as ps  # noqa: E402
from version_gardee import annees_a_comparer, gardee  # noqa: E402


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
