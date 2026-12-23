"""Après une mise à jour (pipeline/tout.py), une étape non produite (conservée, en échec, reportée, partielle) garde
sa version publiée alors que l'entrepôt a pu changer : ses essais « l'entrepôt redonne les mêmes octets » n'ont rien
à vérifier et sont sautés, avec la raison. Les essais de cohérence des données publiées ne sont jamais sautés. Sans
journal de passage (clone, intégration continue), rien ne change."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

JOURNAL = Path(__file__).resolve().parent.parent / "data" / "lake" / "_cache" / "tout" / "journal.json"
REPRODUCTION = re.compile(r"reproducti|deux_fois_(?:donne|meme)|deux_productions|identique_aux_fichiers_publies")
SUR_DONNEES_FICTIVES = {("test_fraicheur", "test_deux_productions_identiques_octet_pour_octet")}


def statuts_du_passage(journal: Path) -> dict[str, str]:
    if not journal.exists():
        return {}
    return {e["etape"]: e["statut"] for e in json.loads(journal.read_text(encoding="utf-8"))["etapes"]}


def motif_saut(module: str, nom: str, statuts: dict[str, str]) -> str | None:
    etape = module.removeprefix("test_")
    statut = statuts.get(etape)
    if statut in (None, "produit") or "synthetique" in nom or (module, nom) in SUR_DONNEES_FICTIVES or not \
            REPRODUCTION.search(nom):
        return None
    return f"étape {etape} « {statut} » au dernier passage : version publiée gardée, rien à reproduire"


def pytest_collection_modifyitems(config, items):
    statuts = statuts_du_passage(JOURNAL)
    for item in items:
        if raison := motif_saut(item.path.stem, item.name, statuts):
            item.add_marker(pytest.mark.skip(reason=raison))
