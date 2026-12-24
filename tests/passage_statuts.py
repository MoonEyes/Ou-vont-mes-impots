"""Statuts du dernier passage de pipeline/tout.py, lus par tests/conftest.py et par les essais. Module à part : le
dépôt a un autre conftest.py (collecte/tests), « import conftest » y serait ambigu."""
from __future__ import annotations

import json
import re
from pathlib import Path

JOURNAL = Path(__file__).resolve().parent.parent / "data" / "lake" / "_cache" / "tout" / "journal.json"
REPRODUCTION = re.compile(r"reproducti|deux_fois_(?:donne|meme)|deux_productions|identique_aux_fichiers_publies")
SUR_DONNEES_FICTIVES = {("test_fraicheur", "test_deux_productions_identiques_octet_pour_octet")}


def statuts_du_passage(journal: Path) -> dict[str, str]:
    if not journal.exists():
        return {}
    return {e["etape"]: e["statut"] for e in json.loads(journal.read_text(encoding="utf-8"))["etapes"]}


def page_refusee(journal: Path, etape: str, fichier: str) -> bool:
    """Étape non produite à ce passage ET ce fichier refusé par sa source en 429 (noté par tout.py)."""
    if not journal.exists():
        return False
    return any(e["etape"] == etape and e["statut"] != "produit"
               and any(fichier in s["constat"] and "HTTP 429" in s["constat"] for s in e.get("sources_inaccessibles", []))
               for e in json.loads(journal.read_text(encoding="utf-8"))["etapes"])


def motif_saut(module: str, nom: str, statuts: dict[str, str]) -> str | None:
    etape = module.removeprefix("test_")
    statut = statuts.get(etape)
    if statut in (None, "produit") or "synthetique" in nom or (module, nom) in SUR_DONNEES_FICTIVES or not \
            REPRODUCTION.search(nom):
        return None
    return f"étape {etape} « {statut} » au dernier passage : version publiée gardée, rien à reproduire"
