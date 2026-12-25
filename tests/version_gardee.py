"""Une étape qui garde sa version publiée peut être en retard d'une édition sur les fichiers qu'elle recopie : les
essais qui croisent les deux comparent alors les années communes. Un écart sur une même année reste une erreur."""
from __future__ import annotations

import json

import passage_statuts as ps

GARDEE = {"conserve", "echec", "reporte"}


def gardee(etape: str) -> bool:
    """Dernier statut connu : rapport publié (seul présent hors passage), puis journal du passage en cours."""
    statut = None
    for f in (ps.RAPPORT, ps.JOURNAL):
        if f.exists():
            for e in json.loads(f.read_text(encoding="utf-8"))["etapes"]:
                if e["etape"] == etape:
                    statut = e["statut"]
    return statut in GARDEE
