"""Une étape qui garde sa version publiée peut être en retard d'une édition sur les fichiers qu'elle recopie : les
essais qui croisent les deux comparent alors les années communes. Seule une année postérieure à la version gardée
peut manquer (une édition au plus) ; une année absente au milieu ou un écart sur une même année reste une erreur."""
from __future__ import annotations

import json
import re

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


def valeur_admise(copie, source, annee, derniere_annee, ancien: bool) -> bool:
    """La valeur recopiée est celle de la source. Étape gardée : sa dernière année peut ne pas l'avoir encore."""
    return copie == source or (ancien and copie is None and annee == derniere_annee)


def sans_renvoi_admis(annee, annees, renvoyees, ancien: bool) -> bool:
    """Étape gardée : seule sa dernière année peut précéder l'arrivée de cette année dans la vue renvoyée."""
    return ancien and bool(renvoyees) and annee == max(annees)


def millesime_suivant(source, copie) -> bool:
    """`source` porte le même libellé de millésime que `copie`, un an plus tard."""
    m, n = (re.fullmatch(r"(\D*)(\d{4})", str(x)) for x in (source, copie))
    return bool(m and n) and m[1] == n[1] and int(m[2]) == int(n[2]) + 1
