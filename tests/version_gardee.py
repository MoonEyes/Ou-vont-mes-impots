"""Une étape qui garde sa version publiée peut être en retard d'une édition sur les fichiers qu'elle recopie : les
essais qui croisent les deux comparent alors les années communes. Seule une année postérieure à la version gardée
peut manquer (une édition au plus) ; une année absente au milieu ou un écart sur une même année reste une erreur."""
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


def annees_a_comparer(copie, source, ancien: bool) -> list:
    """Années de `source` que `copie` doit porter. Étape produite : toutes, et pas d'autre. Étape gardée : toutes
    celles jusqu'à sa dernière année, et au plus une année plus récente peut lui manquer."""
    copie, source = sorted(copie), sorted(source)
    attendues = [a for a in source if copie and a <= copie[-1]] if ancien else source
    assert copie and copie == attendues and len(source) - len(attendues) <= 1, (copie, source)
    return attendues
