"""Garde-fou de publication : aucun axe publié ne perd de lignes sans motif compté.

    python pipeline/garde_lignes.py                 # compare site/data (et data/processed) à HEAD ; code 7 si perte
    python pipeline/garde_lignes.py --base REV      # autre référence git (ex. origin/main)

Une « ligne » est un enregistrement : élément d'une liste JSON (à toute profondeur), ligne d'un CSV hors en-tête.
Le compte se fait par axe (premier dossier sous site/data, ou le fichier lui-même au premier niveau) : un axe qui
découpe un fichier en plusieurs ne perd rien, un fichier supprimé perd toutes ses lignes.

Une perte n'est admise que si pipeline/pertes_autorisees.json la couvre :

    {"pertes": [{"axe": "local", "lignes_max": 1200, "motif": "...", "jusqu_au": "2026-12-31"}]}

`lignes_max` est le nombre de lignes que l'axe peut perdre à ce passage, `motif` le dit en clair (source qui retire
des données, correction d'un doublon...) ; une autorisation périmée (`jusqu_au` passé) ne compte plus.

Format étroit, « exception exacte » (clé `exceptions_exactes`, issue #3) : des fichiers nommés, chacun avec le nombre
de lignes perdues EXACT (égalité, pas un maximum) :

    {"exceptions_exactes": [{"axe": "dette", "motif": "...", "preuve": "...", "jusqu_au": "2026-12-28",
                             "fichiers": {"site/data/dette/detenteurs.json": 9}}]}

Pour un axe couvert par une exception valide, le contrôle se fait fichier par fichier et remplace celui de l'axe :
- chaque fichier nommé existe avant et après ;
- tous perdent exactement leur nombre (« tout ou rien ») ; si aucun ne perd rien, l'exception est dormante (les
  données publiées ont déjà les valeurs basses : rien à admettre, rien à refuser) ; tout autre cas est refusé ;
- aucun autre fichier de l'axe ne perd une ligne ou ne disparaît, même si une hausse ailleurs compense ;
- `jusqu_au` est inclus, jugé à la date de Paris (la plus tardive des deux dates, UTC ou Paris : la plus stricte
  pour la fin) ; une entrée incomplète, périmée ou incohérente ne vaut rien et un avertissement l'annonce.
Un axe sans exception valide garde exactement le contrôle général ci-dessus.

Contrôle par sous-dossier, EN PLUS du précédent (il n'admet rien que celui-ci refuse) : des hausses ailleurs dans
l'axe peuvent cacher des fichiers disparus. Chaque dossier (ses fichiers directs) est refusé s'il a moins de
fichiers qu'avant, ou s'il perd plus de la moitié de ses lignes. La tolérance sur les lignes laisse passer les
révisions ordinaires d'une source (fenêtre d'exercices qui glisse, correction), que le contrôle par axe borne déjà.
Admis : les pertes exactes d'une exception valide, et une entrée `pertes` valide qui nomme le dossier ou son axe
(`lignes_max` au moins égal aux lignes perdues par le dossier).
Une seule fenêtre glissante est reconnue, dans ce contrôle seulement : l'index des décisions d'une collectivité ne
liste les délibérations de subvention que des 3 dernières années (pipeline/local.py). Une année plus récente qui
entre fait sortir la plus ancienne : avant de refuser le dossier pour ses lignes, la comparaison est refaite sans ces
deux années, si l'année sortie garde son compte dans `deliberations_par_annee`. Bibliothèque standard seulement.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
AUTORISATIONS = ROOT / "pipeline" / "pertes_autorisees.json"
DOSSIERS = ("site/data", "data/processed")
CODE_PERTE = 7
IGNORES = {"site/data/meta.json", "site/data/mise_a_jour.json"}
INDEX_DECISIONS = re.compile(r"site/data/local/decisions/[^/]+/index\.json")
FENETRE_DELIBERATIONS = 3   # années listées par l'index (pipeline/local.py, `[-3:]`)


def compter(octets: bytes, nom: str) -> int:
    """Nombre d'enregistrements d'un fichier publié (0 si le format n'est pas tabulaire ni JSON)."""
    if nom.endswith(".json"):
        try:
            return _compter_json(json.loads(octets.decode("utf-8")))
        except (ValueError, UnicodeDecodeError):
            return 0
    if nom.endswith((".csv", ".tsv")):
        texte = octets.decode("utf-8", errors="replace")
        lignes = sum(1 for _ in csv.reader(io.StringIO(texte), delimiter="\t" if nom.endswith(".tsv") else ","))
        return max(0, lignes - 1)
    return 0


def _compter_json(x) -> int:
    pile, n = [x], 0
    while pile:
        v = pile.pop()
        if isinstance(v, list):
            n += len(v)
            pile.extend(v)
        elif isinstance(v, dict):
            pile.extend(v.values())
    return n


def axe(chemin: str) -> str:
    for d in DOSSIERS:
        if chemin.startswith(d + "/"):
            reste = chemin[len(d) + 1:]
            return f"{d}/{reste.split('/', 1)[0]}"
    return chemin


def _git(*args: str, entree: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, input=entree, capture_output=True, check=True).stdout


def fichiers_reference(base: str) -> dict[str, int]:
    """Lignes par fichier dans la révision `base` (git cat-file --batch, sans extraire l'arbre)."""
    lignes = _git("ls-tree", "-r", "-z", base, "--", *DOSSIERS).split(b"\0")
    objets = []
    for l in lignes:
        if not l:
            continue
        meta, chemin = l.split(b"\t", 1)
        if meta.split()[1] == b"blob":
            objets.append((chemin.decode(), meta.split()[2].decode()))
    objets = [(c, o) for c, o in objets if c not in IGNORES and c.endswith((".json", ".csv", ".tsv"))]
    sortie = _git("cat-file", "--batch", entree="\n".join(o for _, o in objets).encode() + b"\n")
    fichiers: dict[str, int] = {}
    pos = 0
    for c, _ in objets:
        fin_entete = sortie.index(b"\n", pos)
        taille = int(sortie[pos:fin_entete].split()[2])
        contenu = sortie[fin_entete + 1:fin_entete + 1 + taille]
        pos = fin_entete + 1 + taille + 1
        fichiers[c] = compter(contenu, c)
    return fichiers


def fichiers_courants() -> dict[str, int]:
    fichiers: dict[str, int] = {}
    for d in DOSSIERS:
        base = ROOT / d
        if not base.exists():
            continue
        for f in base.rglob("*"):
            c = f.relative_to(ROOT).as_posix()
            if f.is_file() and c not in IGNORES and f.suffix in (".json", ".csv", ".tsv") and "_restreint" not in f.parts:
                fichiers[c] = compter(f.read_bytes(), c)
    return fichiers


def par_axe(fichiers: dict[str, int]) -> dict[str, int]:
    comptes: dict[str, int] = {}
    for c, n in fichiers.items():
        comptes[axe(c)] = comptes.get(axe(c), 0) + n
    return comptes


def comptes_reference(base: str) -> dict[str, int]:
    """Lignes par axe dans la révision `base`."""
    return par_axe(fichiers_reference(base))


def comptes_courants() -> dict[str, int]:
    return par_axe(fichiers_courants())


def _nommable(chemin: str) -> bool:
    """Faux pour un chemin qui traverse une zone restreinte (`_restreint`) : ses noms peuvent être ceux de personnes
    physiques et ne sont jamais affichés."""
    return not any("_restreint" in partie for partie in chemin.split("/"))


def _diagnostic_public(message: str) -> str:
    # Le diagnostic peut répéter l'axe ou un chemin dans le motif d'une exception.
    # Garder le texte interne intact pour les calculs, sans publier un de ces noms.
    return message if _nommable(message) else "[détail restreint, non nommé]"


def detail_pertes(a: str, avant: dict[str, int], apres: dict[str, int], n: int = 5) -> list[str]:
    """Les `n` fichiers de l'axe `a` qui perdent le plus de lignes (diagnostic : ne change aucun verdict). Un fichier
    d'une zone restreinte est compté mais pas nommé."""
    pertes = sorted(((avant[c] - apres.get(c, 0), c) for c in avant if axe(c) == a and avant[c] > apres.get(c, 0)),
                    key=lambda t: (-t[0], t[1]))
    return [f"{c if _nommable(c) else '[chemin restreint, non nommé]'} : {avant[c]} -> {apres.get(c, 0)} (-{p})"
            for p, c in pertes[:n]]


def autorisations(aujourdhui: date | None = None) -> dict[str, dict]:
    if not AUTORISATIONS.exists():
        return {}
    jour = (aujourdhui or date.today()).isoformat()
    sortie = {}
    for p in json.loads(AUTORISATIONS.read_text(encoding="utf-8")).get("pertes", []):
        if not p.get("motif") or not isinstance(p.get("lignes_max"), int):
            continue   # une autorisation sans motif ni nombre ne vaut rien
        if p.get("jusqu_au") and p["jusqu_au"] < jour:
            continue
        nom = p["axe"] if "/" in p["axe"] else f"site/data/{p['axe']}"
        sortie[nom] = p
    return sortie


CHAMPS_EXACTS = {"axe", "motif", "preuve", "jusqu_au", "fichiers"}


def maintenant() -> datetime:
    return datetime.now(timezone.utc)


def jour_exception(quand: datetime) -> date:
    """Date retenue pour juger `jusqu_au` : celle de Paris (jamais antérieure à celle d'UTC). Sans base de fuseaux
    horaires, repli sur UTC+2 (jamais plus tôt que Paris), donc une fin d'exception jamais allongée."""
    if quand.tzinfo is None:
        raise ValueError("heure sans fuseau")
    try:
        from zoneinfo import ZoneInfo
        paris = quand.astimezone(ZoneInfo("Europe/Paris")).date()
    except Exception:
        paris = quand.astimezone(timezone(timedelta(hours=2))).date()
    return max(paris, quand.astimezone(timezone.utc).date())


def _exception_valide(e) -> tuple[dict | None, str]:
    if not isinstance(e, dict):
        return None, "entrée qui n'est pas un objet"
    inconnus = set(e) - CHAMPS_EXACTS
    if inconnus:
        return None, f"champ(s) non admis {sorted(inconnus)} (aucun maximum ni seuil par axe)"
    for k in ("axe", "motif", "preuve"):
        if not isinstance(e.get(k), str) or not e[k].strip():
            return None, f"« {k} » absent ou vide"
    try:
        fin = date.fromisoformat(e.get("jusqu_au"))
    except (TypeError, ValueError):
        return None, "« jusqu_au » absent ou pas une date AAAA-MM-JJ"
    nom = e["axe"] if "/" in e["axe"] else f"site/data/{e['axe']}"
    f = e.get("fichiers")
    if not isinstance(f, dict) or not f:
        return None, "« fichiers » absent ou vide"
    for c, n in f.items():
        if not c.startswith(nom + "/") or c.endswith("/"):
            return None, f"« {c} » n'est pas un fichier de l'axe {nom}"
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            return None, f"nombre de lignes de « {c} » : entier strictement positif attendu"
    return {"axe": nom, "motif": e["motif"], "preuve": e["preuve"], "fin": fin, "fichiers": dict(f)}, ""


def exceptions_exactes(doc: dict, quand: datetime | None = None) -> tuple[list[dict], list[str]]:
    """(exceptions valides et non périmées, avertissements sur les entrées écartées pour défaut de forme).

    Une exception périmée est écartée sans avertissement : elle a simplement cessé de valoir."""
    jour = jour_exception(quand or maintenant())
    valides, avertissements = [], []
    for i, e in enumerate(doc.get("exceptions_exactes", [])):
        v, erreur = _exception_valide(e)
        if v is None:
            avertissements.append(f"exception exacte n°{i + 1} ignorée : {erreur}")
        elif jour <= v["fin"]:
            valides.append(v)
    return valides, avertissements


def controler_exact(avant: dict[str, int], apres: dict[str, int],
                    exceptions: list[dict]) -> tuple[list[str], list[str], set[str]]:
    """(refus, pertes admises, axes jugés ici) : contrôle fichier par fichier des axes couverts par une exception
    exacte. Les axes jugés ici ne passent plus par `controler`."""
    refus, admises, axes = [], [], set()
    for e in exceptions:
        a = e["axe"]
        axes.add(a)
        nommes = e["fichiers"]
        manque = [c for c in sorted(nommes) if c not in avant or c not in apres]
        for c in manque:
            refus.append(f"{a} : fichier {c} absent {'de la référence' if c not in avant else 'après le passage'} "
                         f"(exception exacte : présence avant et après exigée)")
        ailleurs = [(c, avant[c], apres.get(c)) for c in sorted(avant)
                    if axe(c) == a and c not in nommes and (c not in apres or apres[c] < avant[c])]
        for c, av, ap in ailleurs:
            qui = c if _nommable(c) else "[chemin restreint, non nommé]"
            if ap is None:
                refus.append(f"{a} : {qui} absent après le passage (seules les pertes nommées sont admises)")
                continue
            refus.append(f"{a} : {qui} perd {av - ap} ligne(s) ({av} -> {ap}) alors que l'exception ne nomme "
                         f"que {', '.join(sorted(nommes))}")
        if manque:
            continue
        pertes = {c: avant[c] - apres[c] for c in nommes}
        if all(pertes[c] == n for c, n in nommes.items()):
            detail = ", ".join(f"{c} : -{n}" for c, n in sorted(nommes.items()))
            if not ailleurs:
                admises.append(f"{a} : {detail}, admis (exception exacte jusqu'au {e['fin'].isoformat()}) : "
                               f"{e['motif']} [preuve : {e['preuve']}]")
        elif not all(p <= 0 for p in pertes.values()):
            for c, n in sorted(nommes.items()):
                if pertes[c] != n:
                    refus.append(f"{a} : {c} {avant[c]} -> {apres[c]} (perte {pertes[c]}) ; l'exception exacte "
                                 f"n'admet que -{n} sur chaque fichier nommé, tout écart est refusé")
    return refus, admises, axes


def controler(avant: dict[str, int], apres: dict[str, int], permis: dict[str, dict]) -> tuple[list[str], list[str]]:
    """(refus, pertes admises) ; une perte au-delà de lignes_max est refusée."""
    refus, admises = [], []
    for a in sorted(avant):
        perte = avant[a] - apres.get(a, 0)
        if perte <= 0:
            continue
        p = permis.get(a)
        texte = f"{a} : {avant[a]} -> {apres.get(a, 0)} lignes ({perte} perdues)"
        if p and perte <= p["lignes_max"]:
            admises.append(f"{texte}, admis : {p['motif']}")
        else:
            refus.append(texte + (f", au-delà des {p['lignes_max']} admises" if p else ", sans motif compté"))
    return refus, admises


def par_dossier(fichiers: dict[str, int]) -> dict[str, tuple[int, int]]:
    """(nombre de fichiers, nombre de lignes) par dossier, fichiers directs seulement."""
    comptes: dict[str, tuple[int, int]] = {}
    for c, n in fichiers.items():
        d = c.rsplit("/", 1)[0]
        nf, nl = comptes.get(d, (0, 0))
        comptes[d] = (nf + 1, nl + n)
    return comptes


def fenetre_glissee(avant: bytes, apres: bytes) -> tuple[int, int]:
    """(lignes des années sorties, lignes des années entrées) de la fenêtre des délibérations d'un index de
    décisions ; (0, 0) si rien n'a glissé ou si le contenu n'a pas la forme attendue."""
    try:
        a, doc = json.loads(avant)["deliberations_subventions"], json.loads(apres)
        b, comptes = doc["deliberations_subventions"], doc["deliberations_par_annee"]
        if len(b) != FENETRE_DELIBERATIONS or not all(y.isdigit() for y in (*a, *b)):
            return 0, 0
        entrees = [y for y in b if y not in a and all(y > x for x in a)]
        sorties = [y for y in a if y not in b and y < min(b) and comptes.get(y)]
        if not entrees or not sorties or len(sorties) > len(entrees):
            return 0, 0
        return _compter_json({y: a[y] for y in sorties}), _compter_json({y: b[y] for y in entrees})
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0, 0


def controler_dossiers(avant: dict[str, int], apres: dict[str, int], exceptions: list[dict], permis: dict[str, dict],
                       lire: Callable[[str], tuple[bytes, bytes]] | None = None) -> tuple[list[str], list[str]]:
    """(refus, pertes admises) par dossier : moins de fichiers, ou plus de la moitié des lignes perdues."""
    apres = dict(apres)
    for e in exceptions:   # une perte nommée et exacte ne compte pas ici ; tout autre écart reste compté
        for c, n in e["fichiers"].items():
            if c in avant and c in apres and avant[c] - apres[c] == n:
                apres[c] = avant[c]
    refus, admises = [], []
    d_apres = par_dossier(apres)
    for d, (nf, nl) in sorted(par_dossier(avant).items()):
        nf2, nl2 = d_apres.get(d, (0, 0))
        if nf2 >= nf and 2 * nl2 >= nl:
            continue
        if nf2 >= nf and lire is not None:   # lignes seulement : un fichier disparu n'est jamais une fenêtre
            glisse = [fenetre_glissee(*lire(c)) for c in avant
                      if c.rsplit("/", 1)[0] == d and c in apres and INDEX_DECISIONS.fullmatch(c)]
            if 2 * (nl2 - sum(e for _, e in glisse)) >= nl - sum(s for s, _ in glisse):
                continue
        texte = f"{d} : {nf} -> {nf2} fichiers, {nl} -> {nl2} lignes"
        p = permis.get(d) or permis.get(axe(d + "/x"))
        if p and nl - nl2 <= p["lignes_max"]:
            admises.append(f"{texte}, admis : {p['motif']}")
        else:
            refus.append(texte)
    return refus, admises


def chemins_versionnes(base: str = "HEAD") -> set[str]:
    """Chemins de données de la révision `base` (ensemble vide si git ne répond pas : rien n'est alors nommé)."""
    try:
        sortie = _git("ls-tree", "-r", "-z", "--name-only", base, "--", *DOSSIERS)
    except (OSError, subprocess.CalledProcessError):
        return set()
    return {c.decode("utf-8", "replace") for c in sortie.split(b"\0") if c}


def fichiers_disparus(d: str, avant: dict[str, int], apres: dict[str, int], connus: set[str], n: int = 20) -> list[str]:
    """Les fichiers disparus du dossier `d`, `n` au plus (diagnostic : ne change aucun verdict). Seuls les chemins
    déjà versionnés sont nommés (les noms nouveaux viennent des données), jamais ceux d'une zone restreinte."""
    perdus = sorted(c for c in avant if c.rsplit("/", 1)[0] == d and c not in apres and c in connus)
    noms = [c if _nommable(c) else "[chemin restreint, non nommé]" for c in perdus[:n]]
    return noms + ([f"... et {len(perdus) - n} autre(s)"] if len(perdus) > n else [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="HEAD", help="révision de référence (défaut : HEAD, la version publiée)")
    a = ap.parse_args(argv)
    f_avant, f_apres = fichiers_reference(a.base), fichiers_courants()
    doc = json.loads(AUTORISATIONS.read_text(encoding="utf-8")) if AUTORISATIONS.exists() else {}
    exactes, avertissements = exceptions_exactes(doc, maintenant())
    for w in avertissements:
        print(f"::warning::{_diagnostic_public(w)}")
    refus_e, admises_e, axes_e = controler_exact(f_avant, f_apres, exactes)
    a_avant = {k: v for k, v in par_axe(f_avant).items() if k not in axes_e}
    refus, admises = controler(a_avant, par_axe(f_apres), autorisations())
    refus, admises = refus_e + refus, admises_e + admises
    refus_d, admises_d = controler_dossiers(
        f_avant, f_apres, exactes, autorisations(),
        lambda c: (_git("show", f"{a.base}:{c}"), (ROOT / c).read_bytes()))
    admises += admises_d
    for l in admises:
        print(f"perte admise : {_diagnostic_public(l)}")
    for l in refus:
        print(f"::error::perte de lignes refusée : {_diagnostic_public(l)}")
        for d in detail_pertes(l.split(" : ", 1)[0], f_avant, f_apres):
            print(f"    plus forte perte : {d}")
    for l in refus_d[:50]:
        print(f"::error::perte dans un sous-dossier refusée : {_diagnostic_public(l)}")
        for c in fichiers_disparus(l.split(" : ", 1)[0], f_avant, f_apres, set(f_avant)):   # f_avant : lu dans git
            print(f"    disparu : {c}")
    if len(refus_d) > 50:
        print(f"    ... et {len(refus_d) - 50} autre(s) sous-dossier(s)")
    if refus:
        print(f"{len(refus)} axe(s) perdent des lignes sans motif compté : publication refusée "
              f"(ajouter le motif et le nombre dans {AUTORISATIONS.relative_to(ROOT)} si la perte est voulue)")
    if refus_d:
        print(f"{len(refus_d)} sous-dossier(s) perdent des fichiers ou plus de la moitié de leurs lignes : "
              f"publication refusée (si la perte est voulue, une entrée `pertes` peut nommer le sous-dossier)")
    if refus or refus_d:
        return CODE_PERTE
    print("garde-fou : aucun axe publié ne perd de lignes sans motif compté")
    return 0


if __name__ == "__main__":
    sys.exit(main())
