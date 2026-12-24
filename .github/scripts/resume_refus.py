"""Résumé d'un passage refusé par « Valider » (.github/workflows/data.yml) : des noms seulement, jamais de donnée.

    python .github/scripts/resume_refus.py <contrôle> <junit.xml> <sortie.txt>

Le dépôt est public et les données refusées ne sont pas validées : rien de ce qu'elles contiennent n'est repris.
  - contrôle : le nom de la commande qui a échoué, pris dans une liste fixe ;
  - essais : module et fonction des essais rouges, sans les paramètres ni les messages (ils peuvent citer des valeurs) ;
  - fichiers : seuls les chemins déjà versionnés (donc déjà publics) sont nommés ; les nouveaux sont comptés par
    dossier déjà versionné, leur nom venant des données.
"""
from __future__ import annotations

import collections
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

CHEMINS = ("data/raw", "data/processed", "site/data", "docs/datapackage")
CONTROLES = ("frictionless", "contrat", "garde_lignes", "pytest")
NOM_D_ESSAI = re.compile(r"[A-Za-z0-9_.]+")


def _git(*args: str) -> list[str]:
    sortie = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return [x for x in sortie.decode("utf-8", "surrogateescape").split("\0") if x]


def fichiers() -> list[str]:
    connus = set(_git("ls-tree", "-r", "-z", "--name-only", "HEAD", "--", *CHEMINS))
    dossiers = {str(d) for f in connus for d in PurePosixPath(f).parents} | set(CHEMINS)
    lignes, nouveaux = [], collections.Counter()
    for entree in _git("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", *CHEMINS):
        etat, chemin = entree[:2], entree[3:]
        if "_restreint" in PurePosixPath(chemin).parts:
            continue
        if chemin in connus:
            lignes.append(f"{'supprimé' if 'D' in etat else 'modifié'} : {chemin}")
        else:
            nouveaux[next((str(d) for d in PurePosixPath(chemin).parents if str(d) in dossiers), ".")] += 1
    return sorted(lignes) + [f"nouveaux fichiers sous {d} : {n}" for d, n in sorted(nouveaux.items())]


def essais_rouges(junit: Path) -> list[str]:
    if not junit.exists():
        return []
    noms = set()
    for cas in ET.parse(junit).getroot().iter("testcase"):
        if cas.find("failure") is None and cas.find("error") is None:
            continue
        nom = ".".join(x for x in (cas.get("classname"), (cas.get("name") or "").split("[")[0]) if x)
        noms.add(nom if NOM_D_ESSAI.fullmatch(nom) else "(nom non repris)")
    return sorted(noms)


def main(controle: str, junit: str, sortie: str) -> None:
    lignes = ["Passage refusé : données non publiées, non jointes.",
              f"Contrôle en échec : {controle if controle in CONTROLES else 'inconnu'}",
              "", "Essais rouges :", *essais_rouges(Path(junit)), "", "Fichiers de données touchés :", *fichiers()]
    Path(sortie).write_text("\n".join(lignes) + "\n", encoding="utf-8", errors="backslashreplace")


if __name__ == "__main__":
    main(*sys.argv[1:])
