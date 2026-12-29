"""Métadonnées de réutilisation des données publiées dans site/data (docs/REUTILISER.md).

Écrit dans docs/datapackage/ :
  datapackage.json   Frictionless Data Package v2 : une ressource par famille de fichiers du contrat d'interface
                     (motifs de docs/valider_contrat.py), schéma JSON référencé (docs/schemas), licence des données
                     dérivées, sources d'origine et leur licence, millésimes lus dans l'en-tête des fichiers ;
                     les trois tables CSV reprennent les schémas Frictionless du datapackage.json racine
                     ; une ressource produite par une étape relevée dans pipeline/lignee.json cite la version de
                     ses entrées (`versions_sources` : sha256, taille, source, date de collecte, date de l'étape)
  fichiers.csv       inventaire : chaque fichier versionné de site/data, sa ressource, son schéma, ses URL
  sources.csv        lignée : chaque jeu d'origine lu par une étape du pipeline (pipeline/entrees_lac.json,
                     pipeline/sources.json), éditeur, URL, licence telle que publiée et licence normalisée
  dcat.jsonld        description DCAT-AP (moissonnage data.gouv.fr et portails européens)
  schemaorg.jsonld   description schema.org Dataset (moteurs de recherche de jeux de données)

Le datapackage.json racine reste celui des contrôles Frictionless du pipeline (tables CSV) ; il n'est pas modifié.

Reproductible : même dépôt, même sortie octet pour octet. Fichiers lus via `git ls-files` ; date = dernière collecte
de l'entrepôt (pipeline/reproductible.py) ; sans entrepôt (clone sans data/lake), la lignée et la date reprennent
les fichiers déjà écrits dans docs/datapackage/.

Usage :
    python pipeline/datapackage.py              # écrit docs/datapackage/
    python pipeline/datapackage.py --controle   # code 1 si docs/datapackage/ n'est pas à jour
    python pipeline/datapackage.py --verifier   # validation Frictionless (descripteur et tables CSV locales)
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "data"
SORTIE = ROOT / "docs" / "datapackage"
SCHEMAS = ROOT / "docs" / "schemas"
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "docs"))
import reproductible  # noqa: E402
import tout  # noqa: E402
import valider_contrat  # noqa: E402

# URL stables : le site publie site/data (JSON seulement) sous /data/ ; les CSV et docs/ sont lus dans le dépôt.
SITE_WEB = "https://mooneyes.github.io/Ou-vont-mes-impots/"
PAGES_DATA = SITE_WEB + "data/"
DEPOT = "https://github.com/MoonEyes/Ou-vont-mes-impots"
BRUT = "https://raw.githubusercontent.com/MoonEyes/Ou-vont-mes-impots/main/"
PROJET = "Projet citoyen Le billet découpé"
TITRE = "Le billet découpé : données publiques retraitées sur les dépenses et recettes publiques"
DESCRIPTION = (
    "Budget de l'État, Sécurité sociale, collectivités, prélèvements, dette, bénéficiaires nommés (personnes morales), "
    "décisions et contrôle, retraités à partir de jeux publics ouverts (data.economie.gouv.fr, data.gouv.fr, Eurostat, "
    "Insee, DGFiP, OFGL, Assemblée nationale, Sénat, DILA, CNCCFP, HATVP, Cour des comptes). Site citoyen, non "
    "officiel. Chaque fichier JSON porte son millésime et sa source ; un montant écarté est publié avec sa raison. "
    "Précautions de lecture et exemples : docs/REUTILISER.md.")
MOTS_CLES = ["budget de l'État", "finances publiques", "impôts", "dépense publique", "Sécurité sociale",
             "collectivités territoriales", "prélèvements obligatoires", "dette publique", "subventions",
             "marchés publics", "COFOG", "LOLF"]

LICENCES = {
    "etalab-2.0": {"name": "etalab-2.0", "path": "https://www.etalab.gouv.fr/licence-ouverte-open-licence/",
                   "title": "Licence Ouverte 2.0 (Etalab)"},
    "ODbL-1.0": {"name": "ODbL-1.0", "path": "https://opendatacommons.org/licenses/odbl/1-0/",
                 "title": "Open Database License 1.0"},
    "MIT": {"name": "MIT", "path": DEPOT + "/blob/main/LICENSE", "title": "Licence MIT (code)"},
}
# Libellés des licences d'origine une fois normalisées (sources.csv, colonne licence_normalisee).
LIBELLES_LICENCE = {
    "etalab-2.0": "Licence Ouverte 2.0",
    "etalab-1.0": "Licence Ouverte 1.0",
    "ODbL-1.0": "ODbL 1.0 (partage à l'identique)",
    "CC0-1.0": "CC0 / domaine public",
    "eurostat": "Eurostat, réutilisation libre avec mention de la source",
    "ue-2011-833": "Union européenne, réutilisation autorisée (décision 2011/833/UE)",
    "document-administratif": "document administratif public, réutilisation libre avec mention (CRPA, art. L321-1)",
    "non-precisee": "licence non précisée par l'éditeur",
}
PORTAILS_LIBELLE = {"economie": "data.economie.gouv.fr", "datagouv": "data.gouv.fr", "ofgl": "data.ofgl.fr",
                    "esr": "data.enseignementsup-recherche.gouv.fr", "eurostat": "Eurostat"}


# Grammaire fermée des déclarations : alias réel puis version, éventuellement liste.
# Une phrase libre n'est pas analysée comme une déclaration de licence.
_LO = re.compile(r"(?<![^\W_])(?:licence[\s_-]+ouverte|open[\s_-]+licen[cs]e|fr[\s_-]+lo|[eé]talab|lov2)(?![^\W_])")
_MOIS_LO = r"janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre"
_DATE_LO = re.compile(
    rf"(?<![^\W_])(?:\d{{4}}[-/](?:0?[1-9]|1[0-2])[-/](?:0?[1-9]|[12]\d|3[01])|"
    rf"(?:0?[1-9]|[12]\d|3[01])([/.-])(?:0?[1-9]|1[0-2])\1\d{{4}}|(?:0?[1-9]|1[0-2])/\d{{4}}|\d{{4}}/(?:0?[1-9]|1[0-2])|"
    rf"\d{{1,2}}(?:er|e|ème)?\s+(?:{_MOIS_LO})(?:\s+\d{{4}})?|"
    rf"\d(?:er|e|ème)?\s+(?:trimestre|semestre)(?:\s+\d{{4}})?|"
    rf"(?:d['’]\s*)?(?:{_MOIS_LO})\s+\d{{4}})(?![^\W_])"
)
# Une extension de document termine un nom de fichier ou un chemin, pas un numéro de version.
# Aucun accès URL, ni liste d'hôtes. Ne pas tronquer p. ex. « 1.0.beta » ou « 2.0.pdf.local ».
_EXTENSION_LO = re.compile(r"\.(?:pdf|html?|json|txt|docx?|odt|md|xml|rdf)(?=$|[\s?#)\]};,])")
_ROLE_DOC_LO = r"(?:document|notice|fichier|file|[ée]dition)"
_ROLE_HIST_LO = r"(?:ancienne|previous|old)"
_NOTICE_LO = re.compile(rf"\(\s*(?:{_ROLE_HIST_LO}\b|(?:version\s+(?:du|de la)\s+)?{_ROLE_DOC_LO}\b)[^()]*\)")
# Même rôle documentaire/historique à l'extérieur des parenthèses. Le rôle ne masque
# que le jeton immédiatement lié, pas une déclaration de licence indépendante qui suit.
_NOTICE_AVANT_LO = re.compile(rf"(?<![^\W_])(?:{_ROLE_HIST_LO}|{_ROLE_DOC_LO})(?![^\W_])[\s_:=(\[]*")
_HIST_APRES_LO = re.compile(r"\s+(?:ancienne|pr[ée]c[ée]dente|previous|old)\b")
# Un complément nominal explicite peut attribuer une version à la licence ou à un autre objet.
# Ne le lire que lorsqu'il fait partie d'une déclaration fermée, jamais pour glaner les nombres de la prose.
_RELATION_LO = r"(?:de\s+la|de\s+l['’]|du|des|d['’]|de|of(?:\s+the)?)"
_NOM_LO = r"(?!(?:v(?:ersion)?)[.\s:=_]*[+-]?\d)(?!(?:v|version)(?![^\W_]))[^\W\d_]+(?:[’'\-][^\W\d_]+)*"
_COMPLEMENT_LO = rf"{_RELATION_LO}\s*(?P<role>{_NOM_LO}(?:[\s_]+{_NOM_LO})*)"
# Deux noms d'éditeur attestés dans les sources du dépôt. Ce suffixe de provenance ne
# déplace pas une version déjà attachée ; aucun nom propre arbitraire n'est interprété.
_EMETTEUR_LO = re.compile(r"^(?:(?:mission\s+)?[eé]talab|dila)(?![^\W_])")
_TETE_LICENCE_LO = re.compile(r"^(?:licen[cs]e|[eé]talab|lo|lov2|fr[\s_-]+lo|open[\s_-]+licen[cs]e)(?![^\W_])")
_ATTRIBUTION_AVANT_LO = re.compile(rf"(?<![^\W_])version\s+{_COMPLEMENT_LO}[\s:=]*(?=(?:v(?:ersion)?[.\s:=_]*[+-]?)?\d)")
_ATTRIBUTION_APRES_LO = re.compile(rf"\s+{_COMPLEMENT_LO}")
# Un localisateur URL ne déclare pas les versions de son hôte, requête ou fragment.
_URL_LO = re.compile(r"https?://[^/\s?#)\]}]+(?P<chemin>/[^?#\s)\]}]*)?(?:[?#][^\s)\]}]*)?")
_MARQUEUR_BRUT_LO = re.compile(r"\bv(?:ersion)?\s*\d")
# Le numéro complet est indivisible. Les suffixes inconnus restent des versions inconnues.
_JETON_LO = re.compile(r"(?<![^\W_])(?:(v(?:ersion)?[.\s:=_]*)([+-]?))?(\d+(?:[._-]\d+)*(?:[a-z][\w.+-]*|[-+_][a-z0-9][\w.+-]*)?)")
_QUALIFICATIF_VERSION = re.compile(r"\s+(?:alpha|beta|rc|dev|preview|pre(?:release)?)(?:[ -]?\d+)?\b")
_MOT_SUIVANT = re.compile(r"\s+([^\W\d_]+)\b")
_FORMAT_LO = re.compile(r"[\s()\[\]{}/,:;=_\-]*")
# Les opérateurs appartiennent à une liste de versions, pas à une liste de noms de métadonnées.
# Le texte libre interrompt cette grammaire.
# Représentations typographiques du même opérateur de transition. Ni signe SQL,
# ni comparaison numérique : uniquement une flèche entière ASCII ou Unicode.
_FLECHE_LO = re.compile(r"(?<![<>=-])<?(?:-+|=+)>(?![<>=-])|[→⇒↔⇔]")
_OPERATEUR_LO = re.compile(
    r"[\s()\[\]{},;.:]*(?:(?:et|ou|puis|and|or|à)\b|"
    r"remplac[ée]e?(?:\s+ensuite)?\s+par|remplace(?:nt)?\b(?:\s+ensuite)?|mis(?:e)?\s+à\s+jour\s+en)"
    r"[\s()\[\]{},;.:]*(?:(?:la|le|une|un)\s+)?"
)
_SEPARATEUR_LISTE_LO = re.compile(r"[\s()\[\]{}.:]*[&,;|/+→-]+[\s()\[\]{},;.:]*")
_DEBUT_OPERATEUR_LO = re.compile(r"(?:et|ou|puis|and|or|à|remplac[ée]e?|mis(?:e)?)(?![^\W_])")
_BORNE_DECLARATION_LO = re.compile(r"(?:^|[([{,;:/|&_+-])\s*(?:(?:la|le|une|un)\s+)?$")
_REPRISE_NOM_LO = re.compile(r"(?<![^\W_])(?:et|ou|puis|and|or|à)\s+(?:(?:la|le|une|un)\s+)?$")
_FIN_COMPATIBILITE_LO = re.compile(r"\s+(?:compatible|compatibilit[ée]|compatibility)(?![^\W_])")


def _masquer_lo(texte: str, motif: re.Pattern) -> str:
    # Conservation des frontières/positions : une date ou une notice ne colle pas deux jetons.
    return motif.sub(lambda m: " " * len(m.group(0)), texte)


def _chemin_url_lo(m: re.Match) -> str:
    """Ne lire que le nom de fichier terminal ; ni dossier API ni paramètres URL."""
    chemin = m.group("chemin")
    if not chemin:
        return " " * len(m.group(0))
    nom = chemin.rsplit("/", 1)[-1]
    debut = m.end("chemin") - len(nom)
    return " " * (debut - m.start()) + nom + " " * (m.end() - m.end("chemin"))


def _borne_declaration_lo(texte: str, pos: int) -> bool:
    # Un nom au milieu d'une phrase libre peut être un éditeur ou un objet cité.
    # Seul le début d'une déclaration ou une coordination reconnue peut le réintroduire.
    avant = texte[:pos]
    return bool(_BORNE_DECLARATION_LO.search(avant) or _REPRISE_NOM_LO.search(avant))


def _versions_licence_ouverte(brut: str) -> tuple[set[str], bool]:
    """Lire les déclarations fermées de version, jamais les nombres d'une phrase libre.

    Une preuve commence par un alias et un jeton directement attaché, ou une attribution
    explicite à la licence. Une liste continue uniquement par des opérateurs reconnus.
    Les autres compléments ne fournissent aucune version ; le repli demeure historique.
    """
    texte = unicodedata.normalize("NFKC", brut).casefold()
    texte = "".join("-" if unicodedata.category(c) == "Pd" or c == "−" else c for c in texte)
    texte = re.sub(r"(?<=\d),(?=\d)", ".", texte)
    texte = re.sub(r"\s+", " ", texte)
    texte = _URL_LO.sub(_chemin_url_lo, texte)
    texte = _FLECHE_LO.sub("→", texte)
    texte = _masquer_lo(_masquer_lo(texte, _DATE_LO), _EXTENSION_LO)
    aliases = list(_LO.finditer(texte))
    if not aliases:
        return set(), False
    noms = [n for n in aliases if _borne_declaration_lo(texte, n.start())]
    notices = [m.span() for m in _NOTICE_LO.finditer(texte)]
    attributions = {m.end(): (bool(_TETE_LICENCE_LO.match(m.group("role"))), m.start(), bool(_LO.match(m.group("role")))) for m in _ATTRIBUTION_AVANT_LO.finditer(texte)}
    positions_notice = {m.end() for m in _NOTICE_AVANT_LO.finditer(texte)}
    versions: set[str] = {"2.0"} if any(n.group(0) == "lov2" for n in noms) else set()
    reserve = False
    indice_nom = -1
    indice_notice = 0
    fin_liste: int | None = None
    for jeton in _JETON_LO.finditer(texte):
        marqueur, signe, numero = jeton.groups()
        if signe:
            numero = signe + numero
        debut, fin = jeton.span()
        while indice_nom + 1 < len(noms) and noms[indice_nom + 1].start() <= debut:
            indice_nom += 1
        if indice_nom >= 0 and debut < noms[indice_nom].end():
            continue
        while indice_notice < len(notices) and notices[indice_notice][1] <= debut:
            indice_notice += 1
        dans_notice = indice_notice < len(notices) and notices[indice_notice][0] <= debut < notices[indice_notice][1]
        ancien = bool(marqueur and _HIST_APRES_LO.match(texte, fin))
        attribution = attributions.get(debut)
        avant = attribution[0] if attribution else None
        apres = _ATTRIBUTION_APRES_LO.match(texte, fin) if marqueur or avant is not None else None
        apres_licence = None
        alias_explicite = bool(attribution and avant is True and attribution[2])
        if apres:
            role = apres.group("role")
            if _TETE_LICENCE_LO.match(role):
                apres_licence = True
                alias_explicite = alias_explicite or bool(_LO.match(role))
            elif not _EMETTEUR_LO.match(role):
                apres_licence = False
        origine = attribution[1] if attribution else debut
        gap_origine = texte[fin_liste:origine] if fin_liste is not None and fin_liste <= origine else ""
        rattache = indice_nom >= 0 and bool(_FORMAT_LO.fullmatch(texte[noms[indice_nom].end():origine]))
        explicite = (avant is True or apres_licence is True) and (
            alias_explicite or rattache or _borne_declaration_lo(texte, origine)
            or bool(gap_origine and _OPERATEUR_LO.fullmatch(gap_origine))
        )
        # Deux attributions explicites opposées dans la déclaration restent
        # contradictoires, même si l'une désigne une notice.
        if explicite and (avant is False or apres_licence is False):
            versions.add("attribution-contradictoire")
            continue
        if dans_notice or debut in positions_notice or ancien:
            if indice_nom >= 0 and marqueur and _MARQUEUR_BRUT_LO.match(texte, debut):
                reserve = True
            continue
        # Un numéro ne peut être retenu que dans une déclaration syntaxiquement
        # rattachée : alias, attribution explicite ou opérateur de liste.
        attache = indice_nom >= 0 and bool(_FORMAT_LO.fullmatch(texte[noms[indice_nom].end():debut]))
        gap = texte[fin_liste:debut] if fin_liste is not None and fin_liste <= debut else ""
        operateur = bool(gap and _OPERATEUR_LO.fullmatch(gap))
        separateur = bool(gap and _SEPARATEUR_LISTE_LO.fullmatch(gap))
        if avant is False or apres_licence is False:
            continue
        if not (attache or operateur or separateur or explicite):
            continue
        if indice_nom < 0 and not explicite:
            continue
        qual = _QUALIFICATIF_VERSION.match(texte, fin)
        if qual:
            numero += qual.group(0)
            fin = qual.end()
        # Un entier nu ou une décimale ambiguë suivie d'un nom/mesure n'est pas
        # une version déclarée, sauf marqueur ou opérateur explicite de liste.
        brut_num = numero.replace("_", ".").replace("-", ".") if re.fullmatch(r"\d+(?:[._-]\d+)+", numero) else numero
        entier = re.fullmatch(r"\d+", numero) is not None
        decimal_simple = re.fullmatch(r"\d+(?:[._-]\d+)+", numero) is not None
        mot = _MOT_SUIVANT.match(texte, fin)
        mot_prose = bool(mot and not _DEBUT_OPERATEUR_LO.match(texte, mot.start(1)) and not _LO.match(texte, mot.start(1)))
        if not marqueur and not explicite and not operateur:
            if entier and len(numero) >= 3:
                continue
            provenance = _ATTRIBUTION_APRES_LO.match(texte, fin)
            provenance_explicite = bool(provenance and (_TETE_LICENCE_LO.match(provenance.group("role")) or _EMETTEUR_LO.match(provenance.group("role"))))
            if (entier or decimal_simple) and mot_prose and not (provenance_explicite or _FIN_COMPATIBILITE_LO.match(texte, fin)):
                continue
        # Aucun préfixe de jeton malformé (2.0_ / 1.0..1 / 1.0.beta).
        suite = texte[fin:]
        if suite and (suite[0] in "+_" or (suite[0] == "." and len(suite) > 1 and (suite[1].isalnum() or suite[1] in ".+-_"))
                      or (suite[0] == "-" and (len(suite) == 1 or not suite[1].isspace()))):
            brut_num += suite[0]
        versions.add({"1": "1.0", "2": "2.0"}.get(brut_num, brut_num))
        fin_liste = apres.end() if apres and (apres_licence is True or _EMETTEUR_LO.match(apres.group("role"))) else fin
    return versions, reserve


def normaliser_licence(brut: str | None) -> str:
    t = (brut or "").strip().lower()
    # Les identifiants normalisés doivent se relire sans changement de version.
    canonique = next((code for code in LIBELLES_LICENCE if t == code.lower()), None)
    if canonique is not None:
        return canonique
    if "odbl" in t or "open database" in t:
        return "ODbL-1.0"
    if "eurostat" in t:
        return "eurostat"
    if "2011/833" in t:
        return "ue-2011-833"
    if "cc0" in t or "other-pd" in t or "domaine public" in t:
        return "CC0-1.0"
    versions, marqueur_non_attribue = _versions_licence_ouverte(t)
    if versions:
        if versions == {"1.0"}:
            return "etalab-1.0"
        if versions == {"2.0"}:
            return "etalab-2.0"
        return "non-precisee"
    if any(k in t for k in ("ouverte", "fr-lo", "lov2", "open license", "etalab")):
        # Un marqueur dans une autre partie du libellé ne déclare pas la version de cette licence.
        if marqueur_non_attribue:
            return "non-precisee"
        # Aucun jeton déclaré : repli historique exact, sans inférer de vérité juridique.
        if "v1.0" in t and ("ouverte" in t or "open license" in t):
            return "etalab-1.0"
        return "etalab-2.0"
    if "document" in t and "administratif" in t:
        return "document-administratif"
    return "non-precisee"


# --- Fichiers et familles ----------------------------------------------------------------------------------------

def fichiers_versionnes() -> list[str]:
    """Fichiers suivis de site/data (chemins relatifs à site/data), triés ; parcours du dossier hors dépôt git."""
    r = subprocess.run(["git", "ls-files", "-z", "site/data"], cwd=ROOT, capture_output=True)
    if r.returncode == 0:
        liste = [p.decode("utf-8").removeprefix("site/data/") for p in r.stdout.split(b"\0") if p]
    else:
        liste = [p.relative_to(SITE).as_posix() for p in SITE.rglob("*") if p.is_file()]
    return sorted(p for p in liste if (SITE / p).is_file())


def correspond(chemin: str, motif: str) -> bool:
    """Motif glob segment par segment (« * » ne traverse pas « / », comme glob.glob dans valider_contrat)."""
    a, b = chemin.split("/"), motif.split("/")
    return len(a) == len(b) and all(fnmatchcase(x, y) for x, y in zip(a, b))


def nom_ressource(motif: str, court: bool = True) -> str:
    """« local/decisions/*/[0-9]*.json » -> « local-decisions-x-n » ; « arbre/*.json » -> « arbre » (court)."""
    s = motif.removesuffix(".json").replace("[0-9n]*", "-n").replace("[0-9]*", "-n").replace("*", "-x")
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    if court:
        s = re.sub(r"(-x)+$", "", s)
    return s or "racine"


def familles(fichiers: list[str]) -> tuple[list[dict], list[str]]:
    """Une famille par motif du contrat portant au moins un fichier versionné ; fichiers JSON hors motif à part."""
    restants = [f for f in fichiers if f.endswith(".json")]
    out, noms = [], set()
    for schema, motif, _etat in valider_contrat.FICHIERS:
        pris = [f for f in restants if correspond(f, motif)]
        if not pris:
            continue
        restants = [f for f in restants if f not in set(pris)]
        nom = nom_ressource(motif)
        if nom in noms:
            nom = nom_ressource(motif, court=False)
        while nom in noms:
            nom += "-bis"
        noms.add(nom)
        out.append({"nom": nom, "motif": motif, "schema": schema, "fichiers": pris})
    return out, restants


def etape_de(chemin_site: str) -> str | None:
    rel = "site/data/" + chemin_site
    meilleure = None
    for e in tout.ETAPES:
        for s in e.sorties:
            if rel == s or rel.startswith(s + "/"):
                if meilleure is None or len(s) > meilleure[0]:
                    meilleure = (len(s), e.id)
    return meilleure[1] if meilleure else None


def entetes(fichiers: list[str]) -> tuple[list[str], list[tuple[str, int]]]:
    """Millésimes et sources déclarés dans l'en-tête des fichiers (règle commune du contrat)."""
    millesimes, sources = set(), Counter()
    for f in fichiers:
        try:
            doc = json.loads((SITE / f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict):
            continue
        m = doc.get("millesime")
        if isinstance(m, str):
            millesimes.add(m)
        elif isinstance(m, dict):
            millesimes.update(str(v) for v in m.values() if isinstance(v, (str, int)))
        if isinstance(doc.get("source"), str):
            sources[doc["source"]] += 1
    return sorted(millesimes), sorted(sources.items(), key=lambda kv: (-kv[1], kv[0]))


# --- Lignée des sources ------------------------------------------------------------------------------------------

COLONNES_SOURCES = ["etape", "source_id", "editeur", "titre", "url", "licence_source", "licence_normalisee"]


def _url_jeu(entree: dict, portails: dict) -> str:
    portail, jeu = entree.get("portail"), entree.get("dataset")
    if portail == "datagouv" and jeu:
        return f"https://www.data.gouv.fr/fr/datasets/{jeu}/"
    if portail and jeu and portails.get(portail.removeprefix("ods_")):
        return f"{portails[portail.removeprefix('ods_')].rstrip('/')}/explore/dataset/{jeu}/"
    if portail and jeu and portails.get(portail):
        return f"{portails[portail].rstrip('/')}/explore/dataset/{jeu}/"
    for f in entree.get("fichiers") or []:
        if isinstance(f, dict) and str(f.get("url", "")).startswith("http"):
            return f["url"]
    u = entree.get("url")
    return u if isinstance(u, str) and u.startswith("http") else ""


def lignee() -> list[dict]:
    """Jeux d'origine par étape. Exige l'entrepôt (data/lake/manifest.json) ; sinon relit docs/datapackage/sources.csv."""
    if not reproductible.MANIFESTE.exists():
        chemin = SORTIE / "sources.csv"
        if chemin.exists():
            with chemin.open(encoding="utf-8", newline="") as fh:
                return list(csv.DictReader(fh))
        return []
    manifeste = json.loads(reproductible.MANIFESTE.read_text(encoding="utf-8"))
    catalogue = json.loads((ROOT / "collecte" / "catalogue.json").read_text(encoding="utf-8"))
    portails = dict(catalogue.get("portails", {}))
    cat = {s["id"]: s for s in catalogue.get("sources", [])}
    lignes = []
    # étape base : pipeline/sources.json (data/raw, hors entrepôt)
    cfg = json.loads((ROOT / "pipeline" / "sources.json").read_text(encoding="utf-8"))
    for s in cfg.get("ods", []) + cfg.get("ods_pieces_jointes", []):
        lignes.append({"etape": "base", "source_id": s["id"], "editeur": "data.economie.gouv.fr",
                       "titre": s.get("description", ""),
                       "url": f"https://data.economie.gouv.fr/explore/dataset/{s['dataset']}/",
                       "licence_source": "Licence Ouverte 2.0"})
    for s in cfg.get("eurostat", []):
        lignes.append({"etape": "base", "source_id": s["id"], "editeur": "Eurostat",
                       "titre": s.get("description", ""),
                       "url": f"https://ec.europa.eu/eurostat/databrowser/view/{s['dataset']}/default/table",
                       "licence_source": "Eurostat, reutilisation libre avec mention"})
    entrees = json.loads((ROOT / "pipeline" / "entrees_lac.json").read_text(encoding="utf-8"))
    for etape, d in entrees.get("etapes", {}).items():
        for sid in sorted(d.get("sources", {})):
            e = {**cat.get(sid, {}), **(manifeste.get(sid) or {})}
            portail = e.get("portail") or ""
            editeur = e.get("producteur") or PORTAILS_LIBELLE.get(portail) or portail.removeprefix("ods_") or ""
            if not editeur:
                u = _url_jeu(e, portails)
                editeur = re.sub(r"^https?://([^/]+).*$", r"\1", u) if u else (e.get("domaine") or "")
            lignes.append({"etape": etape, "source_id": sid, "editeur": editeur,
                           "titre": (e.get("titre") or "").split(" ; collecte par ")[0],
                           "url": _url_jeu(e, portails), "licence_source": e.get("licence") or ""})
    for ligne in lignes:
        ligne["licence_normalisee"] = normaliser_licence(ligne["licence_source"])
    return sorted(lignes, key=lambda x: (x["etape"], x["source_id"]))


# --- Versions des entrées (pipeline/lignee.json) -----------------------------------------------------------------

LIGNEE = ROOT / "pipeline" / "lignee.json"


def versions_entrees() -> dict[str, dict]:
    """Par étape relevée dans pipeline/lignee.json (versionné, lu sans entrepôt) : date de production et, pour chaque
    fichier d'entrée, sha256, taille, identifiant de source du catalogue et date de collecte quand elle est connue."""
    try:
        doc = json.loads(LIGNEE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for etape, d in sorted((doc.get("etapes") or {}).items()):
        fichiers = [{"chemin": chemin, "source_id": f.get("source"), "sha256": f.get("sha256"),
                     "octets": f.get("octets"), "collecte_le": f.get("collecte_le")}
                    for chemin, f in sorted((d.get("fichiers") or {}).items()) if f.get("sha256")]
        if fichiers:
            out[etape] = {"releve": "pipeline/lignee.json", "date_sources": d.get("date_sources"),
                          "fichiers": fichiers}
    return out


# --- Construction ------------------------------------------------------------------------------------------------

def _schema_desc(nom: str) -> tuple[str, str]:
    try:
        s = json.loads((SCHEMAS / nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    titre = str(s.get("title") or "")
    return titre, (titre.split(" : ", 1)[1] if " : " in titre else titre)


def _sources_ressource(lignes: list[dict], declarees: list[tuple[str, int]]) -> list[dict]:
    """Sources groupées par éditeur et licence (détail par jeu : sources.csv) ; à défaut, sources de l'en-tête."""
    groupes = defaultdict(list)
    for li in lignes:
        groupes[(li["editeur"] or "éditeur non renseigné", li["licence_normalisee"])].append(li)
    if len(groupes) > MAX_GROUPES:  # beaucoup d'éditeurs (étape local) : un groupe par licence
        par_licence = defaultdict(list)
        for li in lignes:
            par_licence[li["licence_normalisee"]].append(li)
        return [{"title": f"{len(jeux)} jeux de {len({j['editeur'] for j in jeux})} éditeurs (dont "
                          + ", ".join(sorted({j['editeur'] for j in jeux if j['editeur']})[:5])
                          + f") ; détail par jeu : sources.csv, étape {jeux[0]['etape']}",
                 "licence": LIBELLES_LICENCE[lic], "licence_normalisee": lic}
                for lic, jeux in sorted(par_licence.items())]
    out = []
    for (editeur, lic), jeux in sorted(groupes.items()):
        s = {"title": f"{editeur} ({len(jeux)} jeu{'x' if len(jeux) > 1 else ''})" if len(jeux) > 1
             else f"{editeur} : {jeux[0]['titre']}".rstrip(" :"),
             "licence": LIBELLES_LICENCE[lic], "licence_normalisee": lic}
        if len(jeux) == 1 and jeux[0]["url"]:
            s["path"] = jeux[0]["url"]
        out.append(s)
    if not out:
        out = [{"title": t, "licence": "voir la source citée", "licence_normalisee": "non-precisee"}
               for t, _n in declarees[:10]]
    return out


MAX_GROUPES = 12


def _motif_licence(lignes: list[dict]) -> str:
    odbl = sorted({li["editeur"] for li in lignes if li["licence_normalisee"] == "ODbL-1.0"})
    if odbl:
        return ("ODbL par prudence : l'étape du pipeline qui produit ces fichiers lit au moins un jeu sous ODbL ("
                + ", ".join(odbl[:5]) + (", ..." if len(odbl) > 5 else "") + ") ; la lignée est connue par étape, "
                "pas par fichier.")
    if not lignes:
        return "Licence Ouverte 2.0 ; lignée non relevée pour cette étape : voir le champ source de chaque fichier."
    return "Licence Ouverte 2.0 : aucune source de l'étape n'impose de partage à l'identique ; mentionner les sources."


def _licence_derivee(lignes: list[dict]) -> list[dict]:
    """ODbL dès qu'une source de l'étape est sous ODbL (partage à l'identique) ; sinon Licence Ouverte 2.0."""
    if any(li["licence_normalisee"] == "ODbL-1.0" for li in lignes):
        return [LICENCES["ODbL-1.0"]]
    return [LICENCES["etalab-2.0"]]


def construire() -> dict[str, str]:
    """Contenu de chaque fichier de docs/datapackage/ (nom -> texte)."""
    fichiers = fichiers_versionnes()
    fams, orphelins = familles(fichiers)
    lignes = lignee()
    versions = versions_entrees()
    par_etape = defaultdict(list)
    for li in lignes:
        par_etape[li["etape"]].append(li)
    racine = json.loads((ROOT / "datapackage.json").read_text(encoding="utf-8"))
    tables = {r["path"].removeprefix("site/data/"): r for r in racine.get("resources", [])
              if str(r.get("path", "")).startswith("site/data/")}

    ressources, inventaire, annees = [], [], set()
    for fam in fams:
        etape = etape_de(fam["fichiers"][0])
        millesimes, declarees = entetes(fam["fichiers"])
        annees.update(int(a) for m in millesimes
                      for a in re.findall(r"\b(19[89]\d|20[0-4]\d)\b", m.replace("France 2030", "")))
        lin = par_etape.get(etape or "", [])
        titre_schema, desc = _schema_desc(fam["schema"])
        exemple = fam["fichiers"][0]
        n = len(fam["fichiers"])
        r = {
            "name": fam["nom"],
            "title": desc or fam["motif"],
            "description": (f"{titre_schema}. " if titre_schema else "")
            + (f"Famille de {n} fichiers (motif site/data/{fam['motif']}) ; `path` désigne le premier, liste complète "
               f"dans la ressource `inventaire`." if n > 1 else f"Fichier site/data/{exemple}."),
            "path": PAGES_DATA + exemple,
            "format": "json",
            "mediatype": "application/json",
            "encoding": "utf-8",
            "jsonSchema": BRUT + "docs/schemas/" + fam["schema"],
            "licenses": _licence_derivee(lin),
            "licence_motif": _motif_licence(lin),
            "sources": _sources_ressource(lin, declarees),
            "motif": "site/data/" + fam["motif"],
            "nombre_fichiers": n,
            "etape_pipeline": etape or "non rattachée",
            "millesimes": millesimes[:40],
            "sources_declarees": [t for t, _ in declarees[:10]],
        }
        if etape in versions:
            r["versions_sources"] = versions[etape]
        ressources.append(r)
        for f in fam["fichiers"]:
            inventaire.append((f, fam["nom"], fam["schema"]))
    # fichiers JSON hors motif (ne devrait pas arriver : tests/test_contrat.py l'interdit)
    for f in orphelins:
        inventaire.append((f, "hors-contrat", ""))
    # tables CSV : schémas Frictionless du datapackage.json racine
    for f in fichiers:
        if f.endswith(".json"):
            continue
        t = tables.get(f)
        etape = etape_de(f)
        lin = par_etape.get(etape or "", [])
        nom = (t or {}).get("name") or nom_ressource(f.rsplit(".", 1)[0])
        r = {"name": nom, "type": "table", "title": (t or {}).get("description", f),
             "description": ((t or {}).get("description", "") + " Table CSV (non publiée sur le site, lue dans le dépôt).").strip(),
             "path": BRUT + "site/data/" + f, "format": f.rsplit(".", 1)[-1], "mediatype": "text/csv",
             "encoding": "utf-8", "licenses": _licence_derivee(lin), "licence_motif": _motif_licence(lin),
             "sources": _sources_ressource(lin, []),
             "etape_pipeline": etape or "non rattachée"}
        if t and t.get("schema"):
            r["schema"] = t["schema"]
        if etape in versions:
            r["versions_sources"] = versions[etape]
        if not r["sources"]:
            r["sources"] = [{"title": "voir site/data/" + f.rsplit("/", 1)[0] + "/ (fichiers JSON de la même étape)",
                             "licence": "voir la source citée", "licence_normalisee": "non-precisee"}]
        ressources.append(r)
        inventaire.append((f, nom, ""))

    # inventaire et lignée : ressources tabulaires locales (chemins relatifs au descripteur)
    ressources.append({
        "name": "inventaire", "type": "table", "title": "Inventaire des fichiers de site/data",
        "description": "Chaque fichier versionné de site/data : ressource (famille), schéma du contrat, URL de "
                       "téléchargement (site pour les JSON, dépôt pour les CSV).",
        "path": "fichiers.csv", "format": "csv", "mediatype": "text/csv", "encoding": "utf-8",
        "licenses": [LICENCES["etalab-2.0"]],
        "sources": [{"title": PROJET, "path": DEPOT}],
        "schema": {"fields": [
            {"name": "chemin", "type": "string", "constraints": {"required": True, "unique": True}},
            {"name": "ressource", "type": "string", "constraints": {"required": True}},
            {"name": "schema", "type": "string"},
            {"name": "url", "type": "string", "constraints": {"required": True}}],
            "primaryKey": ["chemin"]}})
    ressources.append({
        "name": "sources", "type": "table", "title": "Lignée : jeux d'origine par étape du pipeline",
        "description": "Jeux publics lus par chaque étape (pipeline/entrees_lac.json et pipeline/sources.json), avec "
                       "l'éditeur, l'URL, la licence telle que publiée et sa forme normalisée.",
        "path": "sources.csv", "format": "csv", "mediatype": "text/csv", "encoding": "utf-8",
        "licenses": [LICENCES["etalab-2.0"]],
        "sources": [{"title": PROJET, "path": DEPOT}],
        "schema": {"fields": [{"name": c, "type": "string"} for c in COLONNES_SOURCES],
                   "primaryKey": ["etape", "source_id"]}})

    date = _date()
    version = _version_contrat()
    toutes = sorted({(li["editeur"], li["licence_normalisee"]) for li in lignes})
    editeurs = defaultdict(set)
    for ed, lic in toutes:
        editeurs[ed or "éditeur non renseigné"].add(lic)
    package = {
        "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
        "name": "ou-vont-mes-impots",
        "id": DEPOT,
        "title": TITRE,
        "description": DESCRIPTION,
        "homepage": SITE_WEB,
        "version": version,
        "created": date,
        "keywords": MOTS_CLES,
        "image": SITE_WEB + "favicon.svg",
        "licenses": [LICENCES["etalab-2.0"], LICENCES["ODbL-1.0"]],
        "licence_donnees": "Licence Ouverte 2.0, sauf ressources dont une source est sous ODbL (licence ODbL indiquée "
                           "dans la ressource). Mention de chaque source d'origine requise (champ sources).",
        "licence_code": LICENCES["MIT"],
        "contributors": [{"title": PROJET, "path": DEPOT, "roles": ["creator", "publisher", "maintainer"]}],
        "sources": [{"title": ed, "licence": " ; ".join(LIBELLES_LICENCE[x] for x in sorted(lics))}
                    for ed, lics in sorted(editeurs.items())],
        "couverture_temporelle": f"{min(annees)}/{max(annees)}" if annees else None,
        "signaler_une_erreur": DEPOT + "/issues",
        "versions_sources": "Ressources produites par une étape relevée dans pipeline/lignee.json ("
                            + ", ".join(sorted(versions)) + ") : champ `versions_sources` de la ressource, avec "
                            "pour chaque fichier d'entrée lu (data/lake) son sha256, sa taille, sa source du catalogue "
                            "et sa date de collecte quand elles sont connues, et la date de production de l'étape "
                            "(`date_sources`). Autres ressources : version des entrées non relevée, voir le champ "
                            "source et le millésime de chaque fichier." if versions else
                            "Aucune étape relevée dans pipeline/lignee.json : version des entrées non publiée.",
        "resources": ressources,
    }
    if package["couverture_temporelle"] is None:
        del package["couverture_temporelle"]

    out = {
        "datapackage.json": json.dumps(package, ensure_ascii=False, indent=1) + "\n",
        "fichiers.csv": _csv(["chemin", "ressource", "schema", "url"],
                             [[f, nom, sch, (PAGES_DATA if f.endswith(".json") else BRUT + "site/data/") + f]
                              for f, nom, sch in sorted(inventaire)]),
        "sources.csv": _csv(COLONNES_SOURCES, [[li[c] for c in COLONNES_SOURCES] for li in lignes]),
        "dcat.jsonld": json.dumps(_dcat(package, date), ensure_ascii=False, indent=1) + "\n",
        "schemaorg.jsonld": json.dumps(_schemaorg(package, lignes, date), ensure_ascii=False, indent=1) + "\n",
    }
    return out


def _csv(entete: list[str], lignes: list[list[str]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(entete)
    w.writerows(lignes)
    return buf.getvalue()


def _date() -> str:
    """Date de la dernière collecte ; sans entrepôt ni SOURCE_DATE_EPOCH, celle déjà écrite (sinon maintenant)."""
    if reproductible.MANIFESTE.exists() or os.environ.get("SOURCE_DATE_EPOCH"):
        return reproductible.date_sources(avec_heure=True)
    try:
        return json.loads((SORTIE / "datapackage.json").read_text(encoding="utf-8"))["created"]
    except (OSError, ValueError, KeyError):
        return reproductible.date_sources(avec_heure=True)


def _version_contrat() -> str:
    texte = (ROOT / "docs" / "contrat_interface.md").read_text(encoding="utf-8")
    m = re.search(r"Version du contrat : \*\*([0-9.]+)\*\*", texte)
    v = m.group(1) if m else "0"
    return v if v.count(".") >= 2 else v + ".0"


def _distribution(r: dict) -> dict:
    url = r["path"] if r["path"].startswith("http") else BRUT + "docs/datapackage/" + r["path"]
    d = {"@type": "dcat:Distribution", "dct:title": r["title"], "dct:description": r["description"],
         "dcat:accessURL": {"@id": url}, "dcat:downloadURL": {"@id": url},
         "dct:format": r["format"].upper(), "dcat:mediaType": r["mediatype"],
         "dct:license": {"@id": r["licenses"][0]["path"]}}
    if r.get("jsonSchema"):
        d["dct:conformsTo"] = {"@id": r["jsonSchema"]}
    return d


def _dcat(p: dict, date: str) -> dict:
    """DCAT-AP 2 (JSON-LD) : le jeu, une distribution par ressource, le descripteur Frictionless en distribution."""
    sources = sorted({s["path"] for r in p["resources"] for s in r.get("sources", []) if s.get("path", "").startswith("http")})
    dp = BRUT + "docs/datapackage/datapackage.json"
    return {
        "@context": {"dcat": "http://www.w3.org/ns/dcat#", "dct": "http://purl.org/dc/terms/",
                     "foaf": "http://xmlns.com/foaf/0.1/", "vcard": "http://www.w3.org/2006/vcard/ns#",
                     "xsd": "http://www.w3.org/2001/XMLSchema#"},
        "@id": DEPOT + "#jeu",
        "@type": "dcat:Dataset",
        "dct:identifier": DEPOT,
        "dct:title": p["title"],
        "dct:description": p["description"],
        "dcat:keyword": p["keywords"],
        "dct:language": {"@id": "http://publications.europa.eu/resource/authority/language/FRA"},
        "dct:spatial": {"@id": "http://publications.europa.eu/resource/authority/country/FRA"},
        "dct:accrualPeriodicity": {"@id": "http://publications.europa.eu/resource/authority/frequency/WEEKLY"},
        "dct:modified": {"@value": date, "@type": "xsd:dateTime"},
        "dct:temporal": ({"@type": "dct:PeriodOfTime",
                          "dcat:startDate": {"@value": p["couverture_temporelle"].split("/")[0], "@type": "xsd:gYear"},
                          "dcat:endDate": {"@value": p["couverture_temporelle"].split("/")[1], "@type": "xsd:gYear"}}
                         if p.get("couverture_temporelle") else None),
        "dcat:landingPage": {"@id": SITE_WEB},
        "dct:publisher": {"@type": "foaf:Agent", "foaf:name": PROJET, "foaf:homepage": {"@id": DEPOT}},
        "dcat:contactPoint": {"@type": "vcard:Kind", "vcard:fn": PROJET,
                              "vcard:hasURL": {"@id": p["signaler_une_erreur"]}},
        "dct:license": {"@id": LICENCES["etalab-2.0"]["path"]},
        "dct:rights": p["licence_donnees"],
        "dct:conformsTo": {"@id": "https://datapackage.org/standard/data-package/"},
        "dct:source": [{"@id": u} for u in sources],
        "dcat:distribution": [{"@type": "dcat:Distribution", "dct:title": "Descripteur Frictionless Data Package v2",
                               "dcat:accessURL": {"@id": dp}, "dcat:downloadURL": {"@id": dp},
                               "dct:format": "JSON", "dcat:mediaType": "application/json",
                               "dct:license": {"@id": LICENCES["etalab-2.0"]["path"]}}]
        + [_distribution(r) for r in p["resources"]],
    }


def _schemaorg(p: dict, lignes: list[dict], date: str) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "@id": DEPOT + "#jeu",
        "name": p["title"],
        "description": p["description"],
        "url": SITE_WEB,
        "sameAs": DEPOT,
        "identifier": DEPOT,
        "keywords": p["keywords"],
        "inLanguage": "fr",
        "isAccessibleForFree": True,
        "license": LICENCES["etalab-2.0"]["path"],
        "creator": {"@type": "Organization", "name": PROJET, "url": DEPOT},
        "publisher": {"@type": "Organization", "name": PROJET, "url": DEPOT},
        "version": p["version"],
        "dateModified": date,
        "temporalCoverage": p.get("couverture_temporelle"),
        "spatialCoverage": {"@type": "Place", "name": "France"},
        "isBasedOn": sorted({li["url"] for li in lignes if li["url"].startswith("http")})[:200],
        "distribution": [{"@type": "DataDownload", "name": r["title"],
                          "encodingFormat": r["mediatype"],
                          "contentUrl": r["path"] if r["path"].startswith("http") else BRUT + "docs/datapackage/" + r["path"]}
                         for r in p["resources"]],
    }


# --- Commandes ---------------------------------------------------------------------------------------------------

def ecrire(contenus: dict[str, str]) -> None:
    SORTIE.mkdir(parents=True, exist_ok=True)
    for nom, texte in contenus.items():
        (SORTIE / nom).write_text(texte, encoding="utf-8")


def differences(contenus: dict[str, str]) -> list[str]:
    out = []
    for nom, texte in contenus.items():
        p = SORTIE / nom
        if not p.exists() or p.read_text(encoding="utf-8") != texte:
            out.append(nom)
    return out


def verifier() -> int:
    """Validation Frictionless : descripteur (profil v2) puis tables CSV lues localement (sans réseau)."""
    try:
        from frictionless import Package, Resource, Schema
    except ImportError:
        print("frictionless absent : pip install frictionless (requirements.txt)")
        return 0
    desc = json.loads((SORTIE / "datapackage.json").read_text(encoding="utf-8"))
    erreurs = []
    try:
        rapport = Package.validate_descriptor(desc)
        erreurs += [f"descripteur : {m[0]}" for m in rapport.flatten(["message"])]
    except Exception as exc:  # noqa: BLE001 (versions de frictionless)
        erreurs.append(f"descripteur : {exc}")
    for r in desc["resources"]:
        if r.get("type") != "table" or not r.get("schema"):
            continue
        local = (SORTIE / r["path"]) if not r["path"].startswith("http") else ROOT / r["path"].removeprefix(BRUT)
        res = Resource(path=local.name, basepath=str(local.parent), schema=Schema.from_descriptor(r["schema"]))
        rep = res.validate()
        if not rep.valid:
            erreurs += [f"{r['name']} : {m[0]}" for m in rep.flatten(["message"])[:5]]
    for e in erreurs:
        print("ERREUR", e)
    print(f"Frictionless : {len(desc['resources'])} ressources, {len(erreurs)} erreur(s)")
    return 1 if erreurs else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--controle", action="store_true", help="code 1 si docs/datapackage/ n'est pas à jour")
    ap.add_argument("--verifier", action="store_true", help="validation Frictionless du descripteur et des CSV")
    a = ap.parse_args(argv)
    if a.verifier:
        return verifier()
    contenus = construire()
    if a.controle:
        diff = differences(contenus)
        print("à jour" if not diff else "à régénérer : " + ", ".join(diff))
        return 1 if diff else 0
    ecrire(contenus)
    dp = json.loads(contenus["datapackage.json"])
    print(f"docs/datapackage/ : {len(dp['resources'])} ressources, "
          f"{contenus['fichiers.csv'].count(chr(10)) - 1} fichiers inventoriés, "
          f"{contenus['sources.csv'].count(chr(10)) - 1} jeux d'origine")
    return 0


if __name__ == "__main__":
    sys.exit(main())
