"""Après une mise à jour (pipeline/tout.py), une étape non produite (conservée, en échec, reportée, partielle) garde
sa version publiée alors que l'entrepôt a pu changer : ses essais « l'entrepôt redonne les mêmes octets » n'ont rien
à vérifier et sont sautés, avec la raison. Les essais de cohérence des données publiées ne sont jamais sautés. Sans
journal de passage (clone, intégration continue), rien ne change."""
from __future__ import annotations

import pytest

from passage_statuts import JOURNAL, RAPPORT, motif_saut, statuts_du_passage


def pytest_collection_modifyitems(config, items):
    statuts = statuts_du_passage(JOURNAL, RAPPORT)
    for item in items:
        if raison := motif_saut(item.path.stem, item.name, statuts):
            item.add_marker(pytest.mark.skip(reason=raison))
