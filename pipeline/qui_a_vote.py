"""Qui a voté tes impôts : chaque impôt que le simulateur montre, relié aux décisions publiques du Parlement qui l'ont
fixé ou modifié pendant la 17e législature (articles des lois de finances et de financement de la sécurité sociale,
amendements adoptés, scrutins publics avec le vote de chaque député).

Entrées (entrepôt local data/lake/, non versionné) :
  decisions/decisions_an_l17_amendements.zip, _scrutins.zip, _dossiers.zip     Assemblée nationale (mêmes fichiers que
  decisions/decisions_senat_ameli.zip                                            pipeline/decisions.py : aucune collecte
                                                                                 en double ; lecteurs repris de ce module)
  qui_a_vote/qui_a_vote_an_l17_acteurs.zip    députés de la législature, mandats et groupes (AMO30, historique) : nom,
                                             circonscription, groupe ; rien d'autre n'est lu
  qui_a_vote/textes/<uid>.html               textes examinés en séance (projets de loi, textes de nouvelle lecture ou
                                             de commission mixte paritaire), format ouvert de l'Assemblée nationale
Sorties (site/data/qui_a_vote/, chaque fichier < 1 Mo) :
  index.json                 impôts couverts, méthode de rattachement, avertissements, départements et circonscriptions
  impot_<id>.json            par impôt : articles rattachés (texte, lecture, intitulé officiel, preuve), scrutins publics
                             (décompte par groupe tel que publié), amendements adoptés nommés (Assemblée, Sénat)
  votes_<id>.json            par impôt : vote nominatif de chaque député à chaque scrutin retenu (chargé à la demande)
  scrutins.json              liste des scrutins retenus (tous impôts) pour l'entrée « Ton député »
  departements/<code>.json   par circonscription : députés de la législature (dates du mandat) et position à chaque
                             scrutin retenu (pour, contre, abstention, non-votant, délégation, mise au point)

Commandes :
  python pipeline/qui_a_vote.py collecter   # réseau : acteurs (AMO30) et textes examinés en séance, contrôle
                                            # d'intégrité (collecte/integrite.py) avant renommage, aucun contournement
  python pipeline/qui_a_vote.py produire    # sans réseau

Rattachement impôt <-> texte (règle 13 : jamais « par déduction ») : un article ou un amendement est relié à un impôt
seulement si (a) son dispositif cite un article de code qui fixe un paramètre que le simulateur applique pour cet impôt
(liste `IMPOTS[].bases`), ou (b) l'intitulé officiel de l'article (projet de loi déposé) nomme l'impôt, ou (c) pour un
amendement, il porte sur un article lui-même rattaché (« article visé »). Les alinéas de gage (« à due concurrence »)
sont ignorés. Un article dont le texte n'est pas retrouvé n'est pas rattaché.

Personnes : élus nommés comme auteurs d'amendements et par leur vote nominatif publié (décision du propriétaire du
19/11/2026, docs/NEUTRALITE.md). Seuls le nom, le groupe, la circonscription, le vote et l'amendement sont écrits. Un
élu qui a été candidat à une élection nationale est nommé comme les autres (décision du 19/11/2026, levée du masquage
de la règle 2.11) ; rien d'autre n'est écrit sur lui.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import sys
import time
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decisions as D  # noqa: E402  (lecteurs AN/Sénat, dump Ameli)

ROOT = Path(__file__).resolve().parent.parent
LAKE = ROOT / "data" / "lake"
ENTREPOT = LAKE / "qui_a_vote"
TEXTES = ENTREPOT / "textes"
ACTEURS = ENTREPOT / "qui_a_vote_an_l17_acteurs.zip"   # entrée qui_a_vote_an_l17_acteurs du catalogue
SITE = ROOT / "site" / "data"
SORTIE = SITE / "qui_a_vote"

URL_ACTEURS = ("https://data.assemblee-nationale.fr/static/openData/repository/17/amo/tous_acteurs_mandats_organes_xi_"
               "legislature/AMO30_tous_acteurs_tous_mandats_tous_organes_historique.json.zip")
URL_TEXTE = "https://www.assemblee-nationale.fr/dyn/opendata/{uid}.html"
URL_SCRUTIN = "https://www.assemblee-nationale.fr/dyn/17/scrutins/{n}"
URL_AMDT = "https://www.assemblee-nationale.fr/dyn/17/amendements/{uid}"

SRC = ("Assemblée nationale (data.assemblee-nationale.fr, 17e législature : scrutins, amendements, dossiers, acteurs ; "
       "textes examinés en séance au format ouvert) ; Sénat (data.senat.fr, base Ameli) ; Licence Ouverte 2.0")
MILLESIME = "17e législature (depuis juillet 2024)"
SEANCE_AN = "PO838901"   # organe « Assemblée nationale » (séance publique)
LIMITE_OCTETS = 1_000_000

# --- Impôts du simulateur et bases légales de leurs paramètres ---------------------------------------------------------
# Liste reprise de web/src/calcul : familles impot_revenu et csg_crds (moteur, baremes-2025.ts), taxes sur la
# consommation (hors-bulletin.ts, LIBELLES_CONSO : tva, ticpe, tabac, alcool, autres = électricité, gaz, assurances),
# impôts locaux (taxe_fonciere, teom). Les cotisations sociales n'ont pas de base unique fixée par la loi (taux fixés
# par décret) : non couvertes, avec ce motif.
CODES = {
    "CGI": "code général des impôts",
    "CSS": "code de la sécurité sociale",
    "CIBS": "code des impositions sur les biens et services",
    "CRDS": "ordonnance n° 96-50 du 24 janvier 1996 relative au remboursement de la dette sociale",
}
SUFFIXES = ("bis|ter|quater|quinquies|sexies|septies|octies|nonies|novies|decies|undecies|duodecies|terdecies|"
            "quaterdecies|quindecies|sexdecies|septdecies|octodecies|novodecies|vicies|tricies")
LATIN = SUFFIXES.split("|")


def _plage(code: str, debut: int, fin: int):
    return lambda c, a: c == code and debut <= base(a) <= fin


def _exact(code: str, *ids: str):
    s = set(ids)
    return lambda c, a: c == code and a in s


def _prefixe(code: str, *prefixes: str):
    return lambda c, a: c == code and any(a == p.rstrip("-") or a.startswith(p) for p in prefixes)


IMPOTS = [
    {"id": "impot_revenu", "libelle": "Impôt sur le revenu",
     "lignes_simulateur": ["impôt sur le revenu du foyer (barème, quotient familial, décote)", "versement libératoire"],
     "bases_texte": ["articles 193 à 197 C du code général des impôts (barème, quotient familial, décote)",
                     "articles 204 A à 204 N (prélèvement à la source)", "article 83 (déduction de 10 %)",
                     "article 157 bis (abattement des plus de 65 ans)",
                     "article 81 bis (salaire des apprentis)", "articles 50-0, 102 ter et 151-0 (micro-entreprise, "
                     "versement libératoire)"],
     "bases": [_plage("CGI", 193, 197), _prefixe("CGI", "204 "), _exact("CGI", "83", "157 bis", "81 bis",
                                                                       "50-0", "102 ter", "151-0")],
     "intitule": r"imp[ôo]t sur le revenu"},
    {"id": "csg", "libelle": "Contribution sociale généralisée (CSG)",
     "lignes_simulateur": ["CSG sur les salaires, traitements, pensions et revenus d'activité"],
     "bases_texte": ["articles L. 136-1 à L. 136-5 et L. 136-8 du code de la sécurité sociale (revenus d'activité et "
                     "de remplacement, taux) ; les articles sur les revenus du patrimoine et des placements (L. 136-6, "
                     "L. 136-7) ne sont pas appliqués par le simulateur"],
     "bases": [lambda c, a: c == "CSS" and a.startswith("L. 136-") and _rang(a, 1) in (1, 2, 3, 4, 5, 8)],
     "intitule": r"contribution sociale g[ée]n[ée]ralis[ée]e"},
    {"id": "crds", "libelle": "Contribution pour le remboursement de la dette sociale (CRDS)",
     "lignes_simulateur": ["CRDS sur les revenus d'activité et de remplacement"],
     "bases_texte": ["articles 14 à 19 de l'ordonnance n° 96-50 du 24 janvier 1996"],
     "bases": [lambda c, a: c == "CRDS" and 14 <= base(a) <= 19],
     "intitule": r"remboursement de la dette sociale"},
    {"id": "tva", "libelle": "Taxe sur la valeur ajoutée (TVA)",
     "lignes_simulateur": ["TVA estimée sur ta consommation"],
     "bases_texte": ["articles 256 à 298 du code général des impôts (champ, taux, exonérations)"],
     "bases": [_plage("CGI", 256, 298)],
     "intitule": r"taxe sur la valeur ajout[ée]e"},
    {"id": "accises_energie", "libelle": "Accises sur les énergies (carburants, électricité, gaz)",
     "lignes_simulateur": ["taxe sur les carburants (accise, ex-TICPE)", "électricité et gaz (partie de « autres taxes "
                                                                          "sur les produits »)"],
     "bases_texte": ["articles L. 312-1 à L. 312-107 du code des impositions sur les biens et services"],
     "bases": [_prefixe("CIBS", "L. 312-")],
     "intitule": r"accises? sur (?:les |l['’])?(?:[ée]nergies?|[ée]lectricit[ée]|gaz|produits [ée]nerg[ée]tiques|"
                 r"carburants)|taxe int[ée]rieure de consommation sur les produits [ée]nerg[ée]tiques"},
    {"id": "tabac", "libelle": "Accise sur les tabacs",
     "lignes_simulateur": ["taxes sur le tabac"],
     "bases_texte": ["articles L. 314-1 à L. 314-35 du code des impositions sur les biens et services",
                     "articles 575 à 575 M du code général des impôts (rédaction antérieure)"],
     "bases": [_prefixe("CIBS", "L. 314-"), lambda c, a: c == "CGI" and base(a) == 575],
     "intitule": r"\btabacs?\b"},
    {"id": "alcool", "libelle": "Taxes sur les alcools",
     "lignes_simulateur": ["taxes sur les alcools"],
     "bases_texte": ["articles L. 313-1 à L. 313-37 du code des impositions sur les biens et services",
                     "articles L. 245-7 à L. 245-12 du code de la sécurité sociale (cotisation sur les boissons "
                     "alcooliques)"],
     "bases": [_prefixe("CIBS", "L. 313-"),
               lambda c, a: c == "CSS" and a.startswith("L. 245-") and 7 <= _rang(a, 1) <= 12],
     "intitule": r"\balcool|boissons alcooliques"},
    {"id": "taxe_fonciere", "libelle": "Taxe foncière sur les propriétés bâties",
     "lignes_simulateur": ["taxe foncière (montant de l'avis ou estimation)"],
     "bases_texte": ["articles 1380 à 1391 E du code général des impôts", "article 1518 bis (revalorisation des "
                                                                         "valeurs locatives)"],
     "bases": [_plage("CGI", 1380, 1391), _exact("CGI", "1518 bis")],
     "intitule": r"taxe fonci[èe]re"},
    {"id": "teom", "libelle": "Taxe d'enlèvement des ordures ménagères",
     "lignes_simulateur": ["taxe d'enlèvement des ordures ménagères (estimée)"],
     "bases_texte": ["articles 1520 à 1526 du code général des impôts"],
     "bases": [_plage("CGI", 1520, 1526)],
     "intitule": r"enl[èe]vement des ordures m[ée]nag[èe]res"},
]
NON_COUVERTS = [
    {"id": "cotisations", "libelle": "Cotisations sociales (salariales et patronales)",
     "motif": "taux fixés pour l'essentiel par décret, sans article de loi unique qui les porte : aucun rattachement "
              "sourcé possible à un article de loi de financement"},
]
LIBELLES_CONSO_SIMULATEUR = {"tva": "tva", "ticpe": "accises_energie", "autres": "accises_energie", "tabac": "tabac",
                             "alcool": "alcool"}

METHODE = (
    "Un article ou un amendement est relié à un impôt seulement si son texte cite un article de code qui fixe un "
    "paramètre appliqué par le simulateur pour cet impôt (liste « bases légales » de chaque impôt), si l'intitulé "
    "officiel de l'article, dans le projet de loi déposé, nomme l'impôt, ou, pour un amendement, s'il porte sur un "
    "article dont toutes les dispositions relèvent de cet impôt (article visé). Les alinéas de gage (« à due "
    "concurrence ») et le texte inséré entre guillemets ne comptent pas ; un article qui porte sur la destination du "
    "produit (affectation, fraction, compensation) n'est pas relié. Un vote n'est présenté comme un vote sur un "
    "impôt que si le texte voté modifie vraiment un article de cet impôt (liste « bases légales ») : une disposition "
    "de code de l'impôt y est créée, complétée ou remplacée (une valeur, une année, un taux, une rédaction de fond), "
    "même si c'est une petite partie du texte ; un simple renvoi ou la coordination d'une référence ne compte pas. Quand le "
    "texte modifie aussi d'autres dispositions de code que celles de l'impôt, le vote porte la mention « touche cet "
    "impôt en partie » avec le passage concerné ; un intitulé officiel de l'article qui nomme l'impôt suffit, sans "
    "cette mention. Un article "
    "dont le texte n'a pas été retrouvé n'est pas relié : rien n'est attribué par déduction.")
AVERTISSEMENTS = [
    "Un vote sur un article n'est pas un vote sur l'impôt entier : l'article ne modifie qu'une partie des règles de "
    "l'impôt, et d'autres dispositions du même article peuvent porter sur autre chose.",
    "Un député non-votant n'est pas forcément absent : la présidente ou le président de séance et les membres du "
    "Gouvernement ne votent pas ; un député peut aussi être présent sans prendre part au vote.",
    "Un député peut voter pour un collègue qui lui a donné délégation (une délégation au plus) : le vote est alors "
    "publié au nom du député qui a délégué, avec la mention « par délégation ».",
    "Une mise au point est la déclaration publiée d'un député qui indique qu'il voulait voter autrement : elle est "
    "affichée à côté du vote, elle ne change pas le résultat du scrutin.",
    "Un député absent d'une liste nominative n'a pas de position enregistrée pour ce scrutin : la source ne dit pas "
    "pourquoi.",
    "Le Sénat ne publie pas ses scrutins nominatifs en données ouvertes : seuls les amendements adoptés au Sénat sont "
    "repris, avec leur auteur.",
]
REGLE_ORDRE_GROUPES = "Groupes politiques classés par ordre alphabétique de leur nom ; députés par ordre alphabétique."
REGLE_ORDRE_LISTES = ("Textes du plus récent au plus ancien ; dans un texte, articles et scrutins dans l'ordre du texte "
                      "et de leur numéro ; amendements par date de décision, quel que soit le groupe de l'auteur.")
REGLE_PERSONNES = ("Les parlementaires sont nommés comme auteurs d'amendements et par leur vote nominatif publié aux "
                   "scrutins publics : nom, groupe, circonscription, vote. Aucune autre donnée personnelle (ni date de "
                   "naissance, ni adresse, ni profession, ni patrimoine, ni photo).")
POSITIONS = {"pours": "pour", "contres": "contre", "abstentions": "abstention", "nonVotants": "non_votant",
             "nonVotantsVolontaires": "non_votant"}

# --- Citations d'articles de code -------------------------------------------------------------------------------------

# Distinguer une référence canonique de ce qui la suit, sans inventer des
# suffixes à partir de mots courts. Les lettres détachées en majuscules et les
# suffixes latins sont la notation historique ; une lettre minuscule détachée
# peut désigner un alinéa (279 b bis a). En cas d'ambiguïté conserver le numéro
# historique de main, pas une attribution nouvelle à un autre article.
_PREFIXE_NUM = r"(?:L\.\s?|L\s|LO\s|R\.\s?)?"
# Une source juridique se compose d'un déterminant et d'un nom de texte,
# éventuellement qualifié (cette même loi, dudit décret, etc.). Le code est
# attribué séparément, uniquement aux sources suivies.
_NOM_SOURCE = r"(?:lois?|ordonnances?|décrets?|règlements?|directives?|codes?|traités?|livres?|arrêtés?|constitutions?|conventions?)"
_QUAL_SOURCE = (r"(?:(?:présent(?:e?s?)|même(?:s)?|dit(?:e?s?)|précité(?:e?s?)|susvisé(?:e?s?)|"
                r"susmentionné(?:e?s?))\s+)*")
_SOURCE_TYPE = "(?:" + _QUAL_SOURCE + _NOM_SOURCE + r"|présent(?:e?s?))"
_ATTACHE = (r"(?:du\s+|de (?:la|ce|cette|ces|ladite)\s+|de l['’]\s*|dudit\s+|desdit(?:e?s?)\s+|de\s+|des\s+)")
# Une coordination sépare les références même si elle est en capitales. ET/OU
# détachés en capitales restent des suffixes possibles uniquement devant une
# fin forte (fin de texte, source explicite, verbe canonique), jamais sur la
# foi d'une virgule ou d'un complément ouvert. Aucun inventaire de suites
# de prose n'est nécessaire.
_LIAISON_NUM = (r"(?i:(?:et|ou)\b(?!\s*(?:$|"
                + _ATTACHE + r"(?:" + _SOURCE_TYPE + r"|(?:même|présent|dit)\s+code)\b|"
                r"(?:est|sont|ainsi)\b|,\s*" + _PREFIXE_NUM + r"\d))|"
                r"a(?:\s*,[^,.;:]{1,60},|\s+(?:ainsi|déjà|également|notamment|depuis|toujours))?\s+(?:été|fait)\b|"
                r"en\s+(?:est|sont|sera|seront|a|ont)\b|au\s+sens\b|al\.\s*\d|"
                + _ATTACHE + r"(?:" + _SOURCE_TYPE + r"|(?:même|présent|dit)\s+code)\b)")
_FIN_ALPHA = (r"(?:\s*(?:$|[,:;.\)»–—-]|\((?:nouveau|\d+)\)|\[\d+\]|\d+°)|\s+(?:" + SUFFIXES + r")\b|\s+(?:"
              r"(?:et|ou|à)\s+" + _PREFIXE_NUM + r"\d|(?:du|de\s+la|de\s+l['’]|de\s+ce)\s+|"
              r"est\b|sont\b|ainsi\b))")
_ALPHA = (r"(?-i:[A-Z])(?![\w-])|"
          r"(?-i:[A-Z]{2})(?=\s+\(?\s*(?-i:[a-zà-öø-ÿ])|" + _FIN_ALPHA + ")|"
          r"(?!(?:et|ou|de|du|en|au|al)\b)(?-i:[A-Z][a-z])(?=" + _FIN_ALPHA + ")")
# Une lettre majuscule compacte et les suffixes latins connus forment la même
# notation canonique que les formes espacées. L'ordinal 1er et les écritures
# historiques de sous-article (tiret ou appel de note) gardent leur base.
# Consommer le token entier avant de décider de son code ou de sa loi :
# aucune suite inconnue n'est tronquée arbitrairement au milieu du numéro.
_LATIN_ALPHA = r"(?i:" + SUFFIXES + r")(?-i:[A-Z])?"
_COMPACT = _LATIN_ALPHA + r"|(?-i:[A-Z])(?!['’])"
# Un point minuscule final après tiret prolonge la subdivision, pas le numéro
# canonique. Exiger une borne de token : ne jamais accepter « -foo » ou « -1x ».
_POINT_FINAL = r"-(?-i:[a-z])(?![\w-])"
_APPENDICE = (r"(?i:-(?:" + SUFFIXES + r"|[IVXLCDM]+)(?:-\d+)*(?:" + _POINT_FINAL + r")?|"
              + _POINT_FINAL + r"|[⁰¹²³⁴⁵⁶⁷⁸⁹]+|(?<=\b1)er)")
# Une série minuscule ambiguë peut se trouver avant la source ou dans une
# liste. La consommer pour attribuer le bon code, mais ne jamais en faire
# un suffixe canonique. ET/OU restent des séparateurs, pas des étiquettes.
_SEPARATEUR = r"(?:\s*,\s*|\s+(?:et|à|ou)\s+)"
_MINUSCULE = r"(?!(?:et|ou)\b)(?-i:[a-z]{1,2})(?![\w-])"
_QUEUE_AMBIGUE = (r"\s+" + _MINUSCULE + r"(?:\s+(?:" + _MINUSCULE + "|" + _LATIN_ALPHA + r")(?![\w-]))*"
                  r"(?=\s+(?:" + _ATTACHE + r"(?:" + _SOURCE_TYPE + r"|(?:même|présent|dit)\s+code)\b|"
                  r"de ce\s+(?:même|présent|dit)\s+code\b)|"
                  + _SEPARATEUR + _PREFIXE_NUM + r"\d)")
NUM = (r"(?>" + _PREFIXE_NUM + r"\d+(?:-\d+)*(?:" + _APPENDICE + "|" + _COMPACT + r")?(?:(?![\w-])|(?=[Ll]['’]articles?\b))(?:\s(?:(?!" + _LIAISON_NUM + r")(?:" +
       _ALPHA + ")|" + _LATIN_ALPHA + r")(?![\w-]))*(?:" + _QUEUE_AMBIGUE + r")?)")
LISTE = r"(?>" + NUM + r"(?:" + _SEPARATEUR + NUM + r")*)"
CODE_RE = (r"(code g[ée]n[ée]ral des imp[ôo]ts?\b|code de (?:la )?s[ée]curit[ée] sociale|code des impositions sur les biens et "
           r"services|ordonnance n°\s?96-50)")
EXPLICITE = re.compile(r"\barticles?\s+(" + LISTE + r")\s+(?:du\s+|de la\s+|de l['’]\s*)" + CODE_RE, re.I)
MEME_CODE = re.compile(r"\barticles?\s+(" + LISTE + r")\s+(?:du|de ce)\s+(?:même|présent|dit)\s+code|\barticles?\s+("
                       + LISTE + r")\s+(?:du\s+code\s+(?:précité|susmentionné|susvisé)|de ce\s+code\b)", re.I)
# Capturer une liste complète avant d'examiner sa source : si la source est
# étrangère, aucun retour arrière sur un numéro ou un suffixe n'est permis.
NU = re.compile(r"\b(?:l['’]|les\s+|aux?\s+|des?\s+|de\s+l['’])?articles?\s+(?=(" + LISTE + r"))\1"
                r"(?!\s*(?!de ce\s+code\b)" + _ATTACHE + _SOURCE_TYPE + r"\b)", re.I)
CONTEXTE = re.compile(CODE_RE + r"[^.;:«]*?\b(?:est|sont) ainsi (?:modifi|compl[ée]t|r[ée]dig)", re.I)
# Alinéa qui CRÉE un article : « le B du I de la section 2 du code général des impôts est complété par un article
# 1382 J ainsi rédigé », « il est inséré un article 1382 J ». La source de destination est lue indépendamment des
# mentions de version ou de renvoi ; à défaut de destination explicite, le bloc donne le code courant.
_CIBLE_CREATION = r"(?:dans\s+(?:le|la|les|ce|cette|ces)\s+|dans l['’]\s*|au\s+|aux\s+|à la\s+|à l['’]\s*)"
# Une destination de création peut nommer un texte autonome OU une division
# numérotée du texte (livre, titre, chapitre, section...). Seul le texte
# autonome change la source ; une division hérite de son texte englobant.
# Le livre des procédures fiscales demeure ainsi un texte autonome, tandis
# qu'un livre III reste une division. Ne pas traiter une préposition "de"
# comme un chiffre romain suivi d'une terminaison ordinale.
_NOM_DIVISION = (r"(?:livres?|titres?|sous-titres?|chapitres?|sous-chapitres?|sections?|sous-sections?|"
                 r"paragraphes?|sous-paragraphes?|parties?|divisions?|subdivisions?)")
_INDEX_DIVISION = (r"(?:\d+(?:[.-]\d+)*(?:er|re|e|ème)?|"
                   r"(?-i:[IVXLCDM]+)(?:er|re|e|ème)?|[ivxlcdm]{2,}(?:er|re|e|ème)?|i(?:er|re)?|v|x|"
                   r"premi(?:er|ère)s?|second(?:e)?s?|(?:deux|trois|quatr|cinqu|six|sept|huit|neuf|dix)ièmes?|"
                   r"unique|préliminaire)(?![\w'’])")
_DIVISION = _QUAL_SOURCE + _NOM_DIVISION + r"\s+" + _INDEX_DIVISION
_CREATION_SOURCE = _CIBLE_CREATION + r"(?:" + _DIVISION + "|" + _SOURCE_TYPE + r")\b"
# Le texte autonome est parfois le sujet de la proposition, sans « du » ou
# « dans le ». Limiter cette reconnaissance au début d'une proposition, après
# son éventuelle numérotation, pour ne pas prendre un mot de prose pour la cible.
_SUJET_SOURCE_CREATION = (r"(?:^|[:;])\s*(?:(?:[IVX]+|[A-Z])\.\s*(?:[-–—]\s*)?|\d+°\s*|[a-z]\)\s*)*"
                          r"(?:le|la|les)\s+|(?:^|[:;])\s*(?:\d+°\s*)?l['’]\s*")
_MENTION_SOURCE_CREATION = re.compile(r"\b(?:" + _CIBLE_CREATION + "|" + _ATTACHE + r")("
                                       + _SOURCE_TYPE + r")\b", re.I)
_SUJET_SOURCE_NOMME = re.compile(r"(?:" + _SUJET_SOURCE_CREATION + r")(" + _QUAL_SOURCE + _NOM_SOURCE
                                 + r")\b", re.I)
_DIVISION_RE = re.compile(_DIVISION, re.I)
_CODE_SOURCE_RE = re.compile(CODE_RE, re.I)
CREATION = re.compile(r"\b(?:compl[ée]t[ée]e?s?\s+par|ins[ée]r[ée]e?s?|r[ée]tabli(?:e|s|es)?|ajout[ée]e?s?|cr[ée][ée]e?s?)\b"
                      r"(?:[^.:;«]|\.(?=\s*\d))*?\b(?:un|une|des|deux|trois)\s+articles?\s+(" + LISTE + r")"
                      r"(?:\s+(" + _CREATION_SOURCE + r"(?:[^.:;«]|\.(?=\s*\d))*?))?"
                      r"(?=\s+ainsi\s+r[ée]dig|\s*[:;.,]|\s*$)", re.I)
SECTION = re.compile(r"^[IVX]+\.\s*[-–—]\s*")
GAGE = re.compile(r"due concurrence|perte de recettes|charge (?:pour|résultant)|compens[ée]+s?\s+(?:à|par)", re.I)


def code_de(libelle: str) -> str:
    x = libelle.lower()
    if "impôt" in x or "impot" in x:
        return "CGI"
    if "sécurité" in x or "securite" in x:
        return "CSS"
    if "impositions" in x:
        return "CIBS"
    return "CRDS"


def norm_article(a: str) -> str:
    """« L.136‑8 », « 278‑0 bis », « 1391 B ter » -> « L. 136-8 », « 278-0 bis », « 1391 B ter »."""
    a = re.sub(r"[‐-–‑]", "-", a)
    a = re.sub(r"\s+", " ", a.replace(" ", " ")).strip()
    a = re.sub(r"^(L|R|LO)\.?\s?", lambda m: f"{m.group(1).upper()}. ", a, flags=re.I) if re.match(r"^(?:L|R|LO)[.\s]", a, re.I) else a
    a = a.replace("LO. ", "LO ")
    a = re.sub(r"(?i)(?<=\d)(" + _COMPACT + r")(?=\s|$)", r" \1", a)
    a = re.sub(r"(?i)(?<=\s)(" + SUFFIXES + r")(?-i:([A-Z]))(?=\s|$)", r"\1 \2", a)
    a = re.sub(r"(?i)(?<=\d)(?:" + _APPENDICE + r").*$", "", a)
    # Les petits mots/lettres minuscules détachés de la queue restent des alinéas.
    a = re.sub(r"\s+(?-i:[a-z]{1,2})(?![\w-]).*$", "", a)
    a = re.sub(r"(?<=\s)(?:[A-Za-z]{1,2})(?=\s|$)", lambda m: m.group(0).upper(), a)
    return re.sub(r"(?i)(?<=\s)(?:" + SUFFIXES + r")(?=\s|$)", lambda m: m.group(0).lower(), a)


def base(a: str) -> int:
    m = re.search(r"(\d+)", a)
    return int(m.group(1)) if m else -1


def _rang(a: str, i: int) -> int:
    n = re.findall(r"\d+", a)
    return int(n[i]) if len(n) > i else -1


def _articles(liste: str) -> list[str]:
    out = []
    for m in re.finditer(NUM, liste, re.I):
        out.append(norm_article(m.group(0)))
    return out


def texte_brut(fragment_html: str) -> list[str]:
    """HTML -> alinéas (une ligne par paragraphe), entités décodées, espaces et tirets insécables normalisés."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment_html or "")
    s = re.sub(r"(?i)<br\s*/?>", " ", s)
    s = re.sub(r"(?i)</(p|li|h\d|div|tr|td|table)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("‑", "-").replace("‐", "-").replace(" ", " ").replace(" ", " ")
    s = re.sub(r"[ \t]+", " ", s)
    return [l.strip() for l in s.split("\n") if l.strip()]


# Une source de version ou de date d'effet est un renseignement sur la
# rédaction, pas le texte DANS lequel on crée l'article. Reconnaître la
# construction juridique qui la gouverne, éventuellement via un article,
# plutôt que rejeter toutes les créations mentionnant une loi ou un décret.
# Les mêmes relations gouvernent une loi, un décret ou un article de code :
# c'est leur fonction grammaticale (version, date, conformité, renvoi) qui
# empêche d'en faire la destination. Le repère « après l'article » n'est pas
# un de ces renvois et reste donc disponible à la lecture.
# Un complément gouverné par une relation de provenance, de temps, de
# conformité ou de description d'un texte n'est pas une destination de
# création. Le critère est la relation (y compris dans une relative), quel
# que soit le type de source qu'elle introduit. Un repère de position
# « après l'article » n'a pas cette relation.
_META_ATTACHE_CREATION = (r"(?:" + _ATTACHE + "|" + _CIBLE_CREATION
                          + r"|par (?:le|la|les)\s+|par l['’]\s*|sur (?:le|la|les)\s+|"
                            r"sur l['’]\s*|(?:le|la|les)\s+|l['’]\s*)")
_META_RELATION_CREATION = (
    r"(?:r[ée]sult(?:ant|e|ent)|issu[e]?s?|d[ée]coul(?:ant|e|ent)|"
    r"entr[ée]e en vigueur|publication|promulgation|date(?: d['’]application)?|application|ex[ée]cution|"
    r"conform[ée]ment|au sens|en vertu|(?:pr[ée]vu|mentionn[ée]|vis[ée]|d[ée]fini|fix[ée])e?s?|"
    r"relati(?:f|fs|ve|ves)|portant(?:\s+(?:modification|adaptation|abrogation|cr[ée]ation|application|r[ée]forme|codification))?|concernant|modifiant)\s+")
_META_SOURCE_CREATION = re.compile(
    r"\b" + _META_RELATION_CREATION + _META_ATTACHE_CREATION
    + r"(?:articles?\s+" + LISTE + r"\s+" + _ATTACHE + r")?" + _SOURCE_TYPE + r"\b", re.I)
_ANAPHORE_CREATION = re.compile(r"\b(?:(?:même|présent|dit|ce|ce même|dudit|audit)\s+code|"
                               r"code\s+(?:précité|susmentionné|susvisé))\b", re.I)
# Une coordination explicite de deux désignations autonomes dans la même
# proposition ne prouve pas une destination unique. Ne choisir ni le dernier
# code ni le bloc ; une destination explicite après le numéro peut cependant
# lever cette ambiguïté. La fin d'un texte reconnu exclut le « et » interne à
# son nom (code des impositions sur les biens et services).
_COORDINATION_SOURCES_CREATION = re.compile(
    r"\b(?:et|ou)\s+(?:(?:le|la|les|du|des|ce|cet|cette|dudit)\s+|de\s+(?:la|ce|cette)\s+|l['’]\s*|de l['’]\s*)?$", re.I)


def _sources_de_creation(texte: str) -> list[tuple[int, int, str, str | None]]:
    """Les désignations de source destinataire, dans leur ordre.

    Une mention explicite autonome peut être un code suivi ou étranger.
    L'anaphore reprend le texte courant ; une division numérotée ou une
    précision de version/date ne désigne pas une autre destination.
    """
    positions = {m.start() for m in re.finditer(r"\bcode\b", texte, re.I)}
    for motif in (_MENTION_SOURCE_CREATION, _SUJET_SOURCE_NOMME):
        for m in motif.finditer(texte):
            debut = m.start(1)
            if not _DIVISION_RE.match(texte, debut):
                positions.add(debut)
    metadata = [m.span() for m in _META_SOURCE_CREATION.finditer(texte)]
    anaphores = [m.span() for m in _ANAPHORE_CREATION.finditer(texte)]
    sources = []
    for debut in sorted(positions):
        if any(s <= debut < e for s, e in metadata):
            continue
        m = _CODE_SOURCE_RE.match(texte, debut)
        if m:
            sources.append((debut, m.end(), "explicite", code_de(m.group(1))))
        elif any(s <= debut < e for s, e in anaphores):
            sources.append((debut, debut, "anaphore", None))
        else:
            sources.append((debut, debut, "explicite", None))  # texte autonome non suivi
    return sources


def _code_de_la_creation(avant: str, ctx: str | None, apres: str | None = None) -> tuple[str | None, bool]:
    """(Code, destination attribuée), y compris le cas d'un texte non suivi.

    Le bloc est le défaut ; les sources explicites et les anaphores sont
    lues dans l'ordre. Une désignation après le numéro prime sur la source
    antérieure, tandis qu'une anaphore conserve celle-ci. Une destination
    explicitement étrangère est attribuée (au contraire d'une indéterminée),
    mais ne produit aucune citation de code suivi.
    """
    code, attribue = ctx, ctx is not None
    for texte in (avant, apres):
        if not texte:
            continue
        fin_precedente = None
        ambigue = False
        for debut, fin, nature, destination in _sources_de_creation(texte):
            if nature != "explicite":
                continue  # anaphore : destination courante, à défaut le bloc
            liaison = texte[fin_precedente:debut] if fin_precedente is not None else ""
            coordonnee = (fin_precedente is not None and not re.search(r"[.;:]", liaison)
                          and bool(_COORDINATION_SOURCES_CREATION.search(liaison)))
            if coordonnee and (ambigue or code != destination):
                code, attribue, ambigue = None, True, True
            elif not coordonnee:
                code, attribue, ambigue = destination, True, False
            fin_precedente = fin
    return code, attribue


def _blanchir(m: re.Match) -> str:
    """Efface un texte cité entre guillemets sans déplacer le reste : les positions restent celles de l'alinéa."""
    return " " * len(m.group(0))


# Amendement qui rétablit ou réécrit un article : tout le texte proposé est cité, chaque alinéa commençant par « « ».
REECRITURE = re.compile(r"^(?:[IVX]+\s*\.\s*[-–—]\s*)?(?:R[ée]tablir|R[ée]diger)(?:\s+ainsi)?\s+cet\s+article\b")
# Une instruction du projet (« Le tableau de l'article L. 423-23 est ainsi rédigé : ») met fin au texte inséré resté ouvert
REPRISE = re.compile(r"\barticles?\s+(?:L\.\s?|LO\s|R\.\s?)?\d[^«]*\b(?:est|sont) ainsi (?:modifi|r[ée]dig|r[ée]tabli|compl[ée]t)"
                     r"[ée]e?s?\s*:$")
CITE_D_ENTREE = re.compile(r"^(?:[IVX]+\s*\.?\s*[-–—]\s*)?«")
ANNONCE_TEXTE = re.compile(r"(?:\bainsi (?:r[ée]dig[ée]|r[ée]tabli)e?s?|\bsuivante?s?)\s*:$")
# Amendement qui ajoute des alinéas au projet (« après l'alinéa 40, insérer les deux alinéas suivants : », scrutin 5063)
AJOUT_ALINEAS = re.compile(r"\b(?:ins[ée]rer|ajouter|compl[ée]ter|substituer)\b[^:«]*\balin[ée]as?\s+"
                           r"(?:suivants?|ainsi r[ée]dig[ée]s?)\s*[:;\s]*$", re.I)
NUMEROTATION = re.compile(r"^(?:(?:(?:[IVXL]+|[A-Z]{1,2})(?:\s(?:bis|ter|quater))?\s*\.\s*(?:[-–—]\s*)?)|\d+°\s*|[a-z]\)\s*)*")
CHANGE_LE_CODE = re.compile(r"\b(?:(?:est|sont) (?:ainsi )?(?:compl[ée]t|modifi|r[ée]dig|r[ée]tabli|abrog|remplac|supprim)|"
                            r"il est (?:ins[ée]r|ajout|r[ée]tabli))")
NOMME = re.compile(r"\barticles?\s+(?:L\.\s?|LO\s|R\.\s?)?\d|" + CODE_RE, re.I)
AVANT_UN_RENVOI = re.compile(r"\b(?:mentionn|pr[ée]vu|vis[ée]|d[ée]fini|fix[ée]|au sens|application|conform|condition|est\b|"
                             r"sont\b)", re.I)


def _est_une_instruction(alinea: str) -> bool:
    """Un alinéa ajouté qui change le code : l'article ou le code y est nommé avant tout renvoi et tout verbe d'état, puis
    vient « est complété », « est ainsi modifié », « il est inséré »… Une phrase qui cite seulement n'en est pas une."""
    t = re.sub(r"«[^»]*»", _blanchir, NUMEROTATION.sub("", alinea))
    m = NOMME.search(t)
    return bool(m and not AVANT_UN_RENVOI.search(t[:m.start()]) and CHANGE_LE_CODE.search(t))


def _instructions(alineas: list[str]) -> list[str]:
    """Les alinéas tels qu'il faut les lire : après « Rétablir cet article » ou « Rédiger ainsi cet article », les
    alinéas cités sont les instructions de l'article proposé, et perdent ce premier guillemet. Cela suppose que le premier
    alinéa proposé soit lui-même cité : sinon les instructions sont en clair et les alinéas cités sont le texte à insérer.
    Le texte à insérer dans
    le code garde le sien (donc reste ignoré), qu'il ait un second niveau ou non : dans ce dernier cas on le reconnaît à
    « Art. » ou à l'annonce qui le précède, et il dure jusqu'au guillemet fermant.

    Après « insérer les alinéas suivants » (ou compléter, ajouter, substituer), seuls les alinéas cités qui changent
    eux-mêmes le code (`_est_une_instruction`) perdent leur guillemet ; le premier alinéa non cité ferme l'ajout."""
    out, ouvert, insere, annonce, premier, ajout = [], False, False, False, False, False
    for l in alineas:
        if premier:  # l'article proposé n'est cité que si son premier alinéa l'est ; sinon seul le texte inséré l'est
            premier, ouvert = False, bool(CITE_D_ENTREE.match(l))
        if ouvert and l.startswith("«"):
            t = l[1:].strip()
            if t and not t.startswith("«"):
                insere = not REPRISE.search(t) and (insere or annonce or t.startswith("Art."))
                ferme = t.count("»") > t.count("«")
                if ferme and t.endswith("»"):
                    t = t[:-1].rstrip()
                annonce = not insere and bool(ANNONCE_TEXTE.search(t))
                if not insere and (not ajout or _est_une_instruction(t)):
                    l = t
                insere = insere and not ferme
            else:
                annonce = False  # texte à deux niveaux, déjà ignoré, ou « « » seul devant un tableau
        elif REECRITURE.match(l):
            premier, ouvert, insere, annonce, ajout = True, False, False, False, False
        elif AJOUT_ALINEAS.search(l):
            premier, ouvert, insere, annonce, ajout = False, True, False, False, True
        else:
            annonce = False  # ligne de tableau : le texte annoncé est là
            insere = insere and l.count("»") <= l.count("«")
            ouvert = ouvert and not ajout and not SECTION.match(l)
        out.append(l)
    return out


def _citations_par_alinea(alineas: list[str]) -> list[tuple[str, str, int, int]]:
    """[(code, article, indice de l'alinéa, position de la citation dans l'alinéa)] dans l'ordre de lecture, une entrée
    par alinéa citant (voir `citations`)."""
    out: list[tuple[str, str, int, int]] = []
    ctx = None
    for k, l in enumerate(_instructions(alineas)):
        l = re.sub(r"[\u2010\u2011]", "-", l).replace("\u00a0", " ").replace("\u202f", " ")
        if SECTION.match(l):
            ctx = None
        if GAGE.search(l) or l.startswith(("«", "\"")):
            continue  # gage, ou texte inséré entre guillemets (ses renvois ne modifient pas les articles cités)
        l = re.sub(r"«[^»]*»", _blanchir, l)
        dernier = ctx
        pris = []
        for m in EXPLICITE.finditer(l):
            c = code_de(m.group(2))
            for a in _articles(m.group(1)):
                out.append((c, a, k, m.start()))
            pris.append(m.span())
            dernier = c
        for m in MEME_CODE.finditer(l):
            if dernier:
                for a in _articles(m.group(1) or m.group(2)):
                    out.append((dernier, a, k, m.start()))
            pris.append(m.span())
        for m in CREATION.finditer(l):
            c, attribue = _code_de_la_creation(l[:m.start(1)], ctx, m.group(2))
            if c:
                for a in _articles(m.group(1)):
                    out.append((c, a, k, m.start(1)))
            # Masquer uniquement la LISTE créée si sa destination est connue,
            # y compris étrangère. Les articles repères de la même phrase
            # doivent toujours rester disponibles à la lecture des citations.
            if attribue:
                pris.append(m.span(1))
        m = CONTEXTE.search(l)
        if m:
            ctx = code_de(m.group(1))
        elif ctx:
            for m in NU.finditer(l):
                if any(s <= m.start(1) < e for s, e in pris):
                    continue
                for a in _articles(m.group(1)):
                    out.append((ctx, a, k, m.start()))
    return out


def citations(alineas: list[str]) -> list[tuple[str, str]]:
    """Articles de code cités par un dispositif : [(code, article)] dans l'ordre, sans doublon.

    Citation explicite (« l'article 197 du code général des impôts »), ou article nu dans un bloc ouvert par « Le code
    X est ainsi modifié » (le bloc se ferme à la section suivante : « II. – »). Les alinéas de gage sont ignorés."""
    return list(dict.fromkeys((c, a) for c, a, *_ in _citations_par_alinea(alineas)))


# Rôle d'un alinéa qui cite un article : il le MODIFIE (verbe de modification, ou en-tête de bloc terminé par « : »),
# il n'en fait qu'une COORDINATION de référence (« la référence : « 73 E » est remplacée par la référence : « 73 F » »)
# ou un simple RENVOI (« le présent article s'applique aux terrains définis à l'article 257 », « mentionné à l'article
# L. 136-1 »). Seule la modification porte sur l'article cité (issue #6, scrutins 4663 et 8999).
VERBE_MODIFICATION = re.compile(r"\b(?:modifi|compl[ée]t|abrog|r[ée]tabli|ins[ée]r|rempla|supprim|r[ée]dig|substitu|"
                                r"port[ée]e?s?\s+à|relev[ée]|major[ée]|minor[ée]|abaiss|cr[ée]é)", re.I)
COORDINATION = re.compile(r"\br[ée]f[ée]rences?\b[^.]*?\b(?:rempla|supprim|ins[ée]r|substitu|compl[ée]t)|"
                          r"\b(?:ins[ée]r|ajout)\w*[\s,]+(?:la|les|une|des)\s+r[ée]f[ée]rences?\b", re.I)
# « après la référence : « 4 », sont insérés les mots : « ou du deuxième alinéa du 5 » » : la référence n'est que le
# repère de l'insertion ; ce qui est inséré, ce sont des mots qui étendent la règle (modification de rédaction, pas la
# mise à jour d'une référence). Le repère est retiré avant de chercher une coordination.
REPERE = re.compile(r"\b(?:apr[èe]s|avant)\s+(?:la|les)\s+r[ée]f[ée]rences?\s*:?\s*« »", re.I)
# Remplacer une année, une date, un taux ou un montant change le fond (une exonération prolongée de 2026 à 2030, un
# taux relevé) : ce n'est jamais la coordination d'une référence, même quand l'alinéa dit « la référence à l'année ».
VALEUR_REFERENCE = re.compile(r"\br[ée]f[ée]rences?\s+(?:à|au|aux|de|des|du)\s+(?:l['’]\s*|la\s+|le\s+|les\s+)?"
                              r"(?:ann[ée]es?|dates?|taux|montants?|pourcentages?|seuils?|plafonds?)\b", re.I)
VALEUR_CITEE = re.compile(r"^\s*(?:20\d{2}|\d{1,2}(?:er)?\s+[a-zéû]+\s+(?:19|20)\d{2}|"
                          r"\d+(?:[ ,.]\d+)*\s*(?:%|€|euros?|pour cent|points?))\s*$", re.I)


def remplace_une_valeur(alinea: str) -> bool:
    """L'alinéa remplace une année, une date, un taux ou un montant (dit ou cité entre guillemets)."""
    hors = re.sub(r"«[^»]*»", " ", alinea)
    return bool(VALEUR_REFERENCE.search(hors) or any(VALEUR_CITEE.match(q) for q in re.findall(r"«([^»]*)»", alinea)))


def role_alinea(alinea: str) -> str:
    """« modifie », « coordination » ou « renvoi » : ce que fait un alinéa des articles de code qu'il cite."""
    l = re.sub(r"[\u2010\u2011]", "-", alinea).replace("\u00a0", " ").replace("\u202f", " ")
    hors_guillemets = re.sub(r"«[^»]*»", " ", l)
    sans_citation = hors_guillemets.replace("«", " ")
    if COORDINATION.search(REPERE.sub(" ", re.sub(r"«[^»]*»", "« »", l))) and not remplace_une_valeur(l):
        return "coordination"
    if VERBE_MODIFICATION.search(sans_citation) or hors_guillemets.rstrip().endswith(":"):
        return "modifie"
    return "renvoi"


# Un alinéa peut modifier un article et n'en citer un autre qu'en passant. Le doute profite au rattachement : une citation
# garde le rôle de son alinéa, et n'est écartée que si sa proposition (jusqu'au « ; » ou au point) suit mot pour mot l'un
# des patrons fermés ci-dessous. Au moindre mot inattendu, rien n'est écarté. Dans la proposition lue, les textes entre
# guillemets deviennent « «» » et chaque mention d'article (avec son code ou sa loi) un jeton : « ¤ » pour la citation
# jugée, « § » pour les autres.
FIN_PROPOSITION = re.compile(r";|(?<=[a-zé0-9)»])\.(?=\s+[A-ZÀÉ])")
_CODES_NOMMES = (CODE_RE[1:-1] + r"|(?:même|présent|dit) code|code (?:précité|susmentionné|susvisé|de commerce|du travail|du tourisme|"
                 r"monétaire et financier|de la santé publique|de l['’]action sociale et des familles)")
_LOI = (r"(?:présente loi|(?:même )?(?:loi|ordonnance|décret)(?: n° ?\d+(?:-\d+)*)?(?: du \d{1,2}(?:er)? [a-zéû]+ \d{4})?"
        r"(?: de (?:finances|financement de la sécurité sociale)(?: rectificative)? pour \d{4})?(?: précitée?)?)")
MENTION = re.compile(r"\b[Aa]rticles? " + LISTE + r"(?: (?:du |de ce |de la |de l['’])(?:" + _CODES_NOMMES + "|" + _LOI + "))?")
# « au II de l' », « à la dernière colonne du tableau du second alinéa de l' »
_SUB = (r"(?:(?:à|au|aux|de|du|des|la|le|les|et|même|mêmes|premi(?:er|ère)s?|derni(?:er|ère)s?|seconde?s?|\w+ièmes?|"
        r"avant-derni(?:er|ère)|alinéas?|phrases?|paragraphes?|tableaux?|colonnes?|lignes?|fin|[IVX]+|[A-Za-z]|\d+°?|"
        + SUFFIXES + r") |[ld]['’])*")
_REF = r"[§¤](?:(?:,| et| ou)(?: à| aux)? " + _SUB + r"[§¤])*"
_RENVOI = (r"(?:(?:prévu|mentionné|visé|défini|fixé)e?s? (?:à|au|aux|par)|au sens (?:de|des|du)|"
           r"selon les modalités (?:de|des|du)|à compter de la date fixée par) ?")
_NUMERO = (r"(?:(?:(?:[IVX]+|[A-Z])(?: bis| ter| quater)?(?: \(nouveau\))?\. ?(?:[-–—] ?)?|"
           r"\d+°(?: bis| ter| quater)?(?: \(nouveau\))? |[a-z]\) ))*")
_POUR = (r"(?:Pour les \w+ mentionnée?s (?:à|au|aux|par) (?P<a>" + _SUB + _REF + r")"
         r"(?:,? (?:perçue?s|versée?s|réalisée?s) en \d{4})?, )")
_REDACTION = r"(?:, dans sa rédaction (?:en vigueur|(?:résultant|issue) (?:de|du) [^,;:«]*|antérieure à [^,;:«]*),)?"
_CITE = r"«¤?»"
_MOTS = r"(?:les mots|le mot|le montant|le taux|le nombre|l['’]année|la date)(?: ?:)? " + _CITE
# Verbe unique de P4, et rien d'autre après lui que ce qu'il écrit
_CHANGE = (r"(?:est|sont) (?:ainsi )?(?:abrogée?s?|modifiée?s?|complétée?s?|rétablie?s?|rédigée?s?|remplacée?s?)"
           r"(?: ainsi rédigée?s?| par les dispositions suivantes| par les mots ?: " + _CITE + r")?(?: ?:)?")
_B = r"(?:[Ll]['’]|[Ll]es )§" + _REDACTION
# P2 : « … l'article A est applicable / s'applique », en fin de proposition ou avant « et l'article »
SANS_CHANGEMENT = re.compile(
    r"(?:(?:^" + _NUMERO + r"|: « )(?:En cas de [^,§¤:;]*, )?|\bet |" + _RENVOI + _SUB + r")(?:[Ll]['’]|[Ll]es |aux? )?¤ "
    r"(?:est applicable|sont applicables|s['’]applique(?:nt)?)(?=[ .;»]*$|,? et l['’]§)")
# P3 et P4 : la proposition entière ; la citation n'est écartée que dans un groupe « a » (référence) ou « corps »
SEULEMENT_CITE = tuple(re.compile(_NUMERO + motif + r" ?[.;]?") for motif in (
    # P3 : « À l'article B, … » suppression, ou mots entre guillemets remplacés, insérés ou supprimés
    _POUR + r"?(?:À|Au|Aux|à|au|aux) " + _SUB + r"§" + _REDACTION + r",? (?P<corps>"
    r"(?:(?:après|avant) " + _MOTS + r", (?:sont insérés|est inséré) " + _MOTS + r"|"
    + _MOTS + r" (?:est|sont) (?:remplacée?s? par " + _MOTS + r"|supprimée?s?)|"
    r"(?:le|la|les) \w+ " + _RENVOI + _SUB + _REF + r" (?:est|sont) supprimée?s?))",
    # P4 : « Par dérogation à A, B est abrogé », « Pour les … mentionnés à A, B est abrogé »
    r"Par dérogation (?:à|au|aux) (?P<a>" + _SUB + _REF + r"), " + _B + " " + _CHANGE,
    _POUR + _B + " " + _CHANGE,
    # « B est abrogé pour les … mentionnés à A »
    _B + r" (?:est|sont) abrogée?s? pour les \w+ mentionnée?s (?:à|au|aux|par) (?P<a>" + _SUB + _REF + r")",
    # « B est complété par les mots : « … » au sens de A »
    _B + r" (?:est|sont) complétée?s? par les mots ?: " + _CITE + r" (?:dans les conditions )?" + _RENVOI
    + r"(?P<a>" + _SUB + _REF + r")",
))

# Une proposition qui ne fait que mettre à jour une référence, dans un alinéa qui modifie par ailleurs
COORDINATION_SEULE = re.compile(_NUMERO + r"(?:À|Au|Aux|à|au|aux) " + _SUB + r"¤" + _REDACTION + r",? la référence(?: ?:)? "
                                + _CITE + r" est remplacée par la référence(?: ?:)? " + _CITE + r" ?[.;]?")


def _guillemets(l: str) -> list[tuple[int, int]]:
    """Portées (début, fin) des textes entre guillemets de premier niveau, guillemets imbriqués compris. Un « jamais
    refermé n'ouvre aucune portée."""
    ouverts, portees = [], []
    for m in re.finditer(r"[«»]", l):
        if m.group(0) == "«":
            ouverts.append(m.start())
        elif ouverts:
            debut = ouverts.pop()
            portees = [p for p in portees if p[0] < debut] + [(debut, m.end())]
    return portees


def _proposition(l: str, position: int) -> tuple[str, str]:
    """La proposition qui porte la citation à cette position : telle qu'écrite, et avec ses jetons."""
    portees = _guillemets(l)
    masque = l
    for d, f in portees:
        masque = masque[:d] + "«" + " " * (f - d - 2) + "»" + masque[f:]
    debut, fin = 0, len(l)
    for m in FIN_PROPOSITION.finditer(masque):
        if m.end() <= position:
            debut = m.end()
        else:
            fin = m.end()
            break
    dans = next(((d, f) for d, f in portees if d < position < f), None)
    # la position peut précéder le mot « article » (« l'article », « aux articles ») : première mention qui la suit
    vise = None if dans else next((m.start() for m in MENTION.finditer(masque) if m.end() > position), None)
    texte, fait = "", debut
    jetons = [(m.start(), m.end(), "¤" if m.start() == vise else "§") for m in MENTION.finditer(masque, debut, fin)]
    jetons += [(d, f, "«¤»" if (d, f) == dans else "«»") for d, f in portees if debut <= d and f <= fin]
    for d, f, jeton in sorted(jetons):
        texte, fait = texte + l[fait:d] + jeton, f
    texte = re.sub(r"\s+", " ", texte + l[fait:fin]).strip()
    return l[debut:fin], texte


# P1 : « dans sa rédaction résultant du 11° du I de l'article 21 de la loi n° … » ne fait que dire quelle version est
# modifiée. L'extraction lit cet article de loi comme un article de code (« 21 de la » passe pour un numéro) ; elle n'est
# pas changée, car d'autres rattachements en dépendent : la citation est seulement écartée des articles modifiés.
VERSION_DE_LOI = re.compile(r"\br[ée]daction\s+(?:r[ée]sultant|issue)\s+(?:de|du)\s[^,;:«]*?"
                            r"(?=articles?\s+\d+(?:-\d+)*\s+de\s+la\s+loi\s+n°)", re.I)


# Une proposition d'affectation du produit peut nommer l'article qui définit
# la composante de l'impôt, sans modifier cette définition. Reconnaître la
# proposition entière : le produit (ou une fraction) prévu à la référence
# jugée est réparti. Les autres citations du début gardent leur rôle.
_REPARTITION_PRODUIT = re.compile(
    _NUMERO + r"(?:Par dérogation (?:à|au|aux) " + _SUB + _REF + r", )?"
    r"(?:[Ll]e produit|[Ll]a fraction du produit)\s+[^§¤;:]*?"
    + _RENVOI + _SUB + r"¤(?:, [^§¤;:]+?)? (?:est|sont) réparti(?:e?s?)\b[^§¤;:]*[:.]?")


def _seulement_citee(texte: str) -> bool:
    """La proposition (avec ses jetons) suit-elle l'un des patrons fermés P2 à P4 ?"""
    if SANS_CHANGEMENT.search(texte):
        return True
    if _REPARTITION_PRODUIT.fullmatch(texte) and not VERBE_MODIFICATION.search(texte):
        return True
    for motif in SEULEMENT_CITE:
        m = motif.fullmatch(texte)
        if m and any("¤" in (v or "") for v in m.groupdict().values()):
            return True
    return False


def role_citation(alinea: str, position: int) -> str:
    """« modifie », « coordination » ou « renvoi » : ce que fait l'alinéa de l'article cité à cette position (celle que
    donne `_citations_par_alinea`).

    C'est le rôle de l'alinéa entier (`role_alinea`), sauf pour l'article de loi qui ne date qu'une rédaction (`VERSION_DE_LOI`) et
    dans deux cas lus dans la proposition (« ; » ou point) de la citation : une proposition qui ne fait que remplacer une référence (`COORDINATION_SEULE`) dit « coordination », et un
    article que les patrons fermés P2 à P4 montrent seulement cité dit « renvoi ». Rien n'est ajouté par rapport au rôle
    de l'alinéa."""
    l = re.sub(r"[\u2010\u2011]", "-", alinea).replace("\u00a0", " ").replace("\u202f", " ")
    role = role_alinea(l)
    if role != "modifie":
        return role
    if any(m.start() < position <= m.end() for m in VERSION_DE_LOI.finditer(l)):
        return "renvoi"
    proposition, texte = _proposition(l, position)
    if COORDINATION_SEULE.fullmatch(texte) and not remplace_une_valeur(proposition):
        return "coordination"
    return "renvoi" if _seulement_citee(texte) else "modifie"


def _citations_qui_modifient(alineas: list[str]) -> list[tuple[str, str, int]]:
    """[(code, article, indice de l'alinéa)] des seules citations dont l'article est modifié (`role_citation`)."""
    lus = _instructions(alineas)
    return [(c, a, k) for c, a, k, pos in _citations_par_alinea(alineas) if role_citation(lus[k], pos) == "modifie"]


def citations_modifiees(alineas: list[str]) -> list[tuple[str, str]]:
    """Articles de code que le dispositif MODIFIE (au sens de `role_citation`), sans doublon : une citation de renvoi ou
    de coordination de référence n'en fait pas partie. Un article à la fois modifié et simplement cité reste modifié."""
    return list(dict.fromkeys((c, a) for c, a, _ in _citations_qui_modifient(alineas)))


def _modifications_de_l_impot(impot: str, alineas: list[str]) -> tuple[list, list, list[int]]:
    """(dispositions de code modifiées par le texte, celles de l'impôt, indices des alinéas qui modifient l'impôt)."""
    bases = next(x["bases"] for x in IMPOTS if x["id"] == impot)
    cits = _citations_qui_modifient(alineas)
    mod = list(dict.fromkeys((c, a) for c, a, _ in cits))
    pert = [(c, a) for c, a in mod if any(f(c, a) for f in bases)]
    ks = sorted({k for c, a, k in cits if (c, a) in pert})
    return mod, pert, ks


def objet_de_l_impot(impot: str, alineas: list[str]) -> tuple[bool, str]:
    """Le texte voté modifie-t-il vraiment un article de cet impôt ? (bool, motif).

    Oui dès qu'au moins une disposition de code de l'impôt est modifiée (créée, complétée, remplacée : valeur, année,
    taux ou rédaction de fond), si peu qu'elle pèse dans le texte (décision du propriétaire du 21/12/2026 : plus de
    seuil). Non si l'impôt n'apparaît que dans un renvoi ou dans la coordination d'une référence, ou n'apparaît pas.
    Quand le texte modifie aussi d'autres dispositions de code, `en_partie_de_l_impot` donne le passage concerné."""
    mod, pert, _ = _modifications_de_l_impot(impot, alineas)
    if not pert:
        bases = next(x["bases"] for x in IMPOTS if x["id"] == impot)
        cite = any(any(f(c, a) for f in bases) for c, a in citations(alineas))
        return False, ("l'impôt n'apparaît que dans un renvoi ou une coordination de référence" if cite
                       else "aucune disposition de code de cet impôt n'est modifiée")
    return True, f"{len(pert)} sur {len(mod)} dispositions de code modifiées"


LONGUEUR_PASSAGE = 400
# Rang des subdivisions d'un dispositif (« I. – », « A. – », « 1° », « a) », « i) » ou tiret) : un bloc ouvert par
# « est ainsi modifié : » contient les alinéas de rang plus profond et le texte entre guillemets qui le suivent.
_NOUVEAU = r"(?:\s+(?:" + SUFFIXES + r"))*(?:\s*\(nouveau\))?"
RANGS = tuple(re.compile(r) for r in (r"^[IVX]+" + _NOUVEAU + r"\s*\.", r"^[A-Z]" + _NOUVEAU + r"\s*\.",
                                      r"^\d+(?:°|\s?\.)", r"^[a-z]" + _NOUVEAU + r"\s*\)", r"^(?:[ivx]+\)|[-–—•])"))


def _rang_alinea(alinea: str) -> int | None:
    return next((i for i, r in enumerate(RANGS) if r.match(alinea)), None)


def _bloc(alineas: list[str], k: int) -> list[int]:
    """Indices des alinéas que l'alinéa k ouvre (« … est complété par un 9° ainsi rédigé : ») : lui-même, le texte entre
    guillemets qui suit et ses subdivisions, jusqu'à la subdivision suivante de même rang ou au gage. Un alinéa qui ne
    finit pas par « : » porte déjà tout son changement."""
    out = [k]
    if not alineas[k].rstrip().endswith(":"):
        return out
    rang = _rang_alinea(alineas[k])
    for j in range(k + 1, len(alineas)):
        l = alineas[j]
        if not l.startswith(("«", "\"")):
            r = _rang_alinea(l)
            if GAGE.search(l) or r == 0 or (r is None and rang is None) or (None not in (r, rang) and r <= rang):
                break
        out.append(j)
    return out


def _montrer(texte: str, place: int) -> str:
    """Le texte borné à `place` caractères sans perdre le changement : s'il est annoncé trop loin (longue liste
    d'articles visés), le milieu est remplacé par « […] »."""
    if len(texte) <= place:
        return texte
    hors = re.sub(r"«[^»]*»", _blanchir, texte)
    reperes = [m.start() for m in (VERBE_MODIFICATION.search(hors), re.search("«", texte)) if m]
    debut = texte.rfind(", ", 0, min(reperes)) + 2 if reperes else 0
    if debut > place // 2:
        tete = texte[:place // 3].rsplit(" ", 1)[0].rstrip(" ,")
        return tete + " […] " + _montrer(texte[debut:], place - len(tete) - 5)
    return texte[:place].rsplit(" ", 1)[0] + " […]"


def en_partie_de_l_impot(impot: str, alineas: list[str]) -> str | None:
    """Passage du texte qui modifie l'impôt, quand le texte modifie aussi d'autres dispositions de code (l'impôt n'en
    est qu'une partie) ; None si toutes les dispositions modifiées sont celles de l'impôt, ou si aucune ne l'est.
    Le passage est celui des alinéas officiels qui modifient une disposition de l'impôt, avec le texte qu'ils insèrent ou
    les subdivisions qu'ils ouvrent (le changement lui-même, pas seulement son introduction), borné en longueur."""
    mod, pert, ks = _modifications_de_l_impot(impot, alineas)
    if not pert or len(pert) == len(mod):
        return None
    lus = _instructions(alineas)
    pris = sorted({j for k in ks for j in _bloc(lus, k)})
    return _montrer(" ".join(re.sub(r"\s+", " ", lus[j]).strip() for j in pris), LONGUEUR_PASSAGE)


def impots_cites(cits: list[tuple[str, str]]) -> dict[str, list[str]]:
    """{impôt: [preuves]} : articles de code cités qui fixent un paramètre appliqué par le simulateur."""
    out: dict[str, list[str]] = {}
    for c, a in cits:
        for imp in IMPOTS:
            if any(f(c, a) for f in imp["bases"]):
                out.setdefault(imp["id"], []).append(f"article {a} du {CODES[c]}" if c != "CRDS" else
                                                     f"article {a} de l'{CODES[c]}")
    return out


def impots_du_vote(cible: dict[str, dict], alineas: list[str], article: dict | None = None
                   ) -> tuple[dict[str, dict], dict[str, str]]:
    """Filtre un rattachement candidat : ne garde que les impôts dont le texte voté modifie vraiment un article.

    `cible` : {impôt: rattachement} candidat ; `alineas` : alinéas du texte voté (article, ou dispositif de
    l'amendement) ; `article` : pour un amendement rattaché par l'article qu'il vise, {"alineas", "rattachement"} de
    cet article. Un intitulé officiel qui nomme l'impôt suffit (c'est l'objet déclaré de l'article) ; sinon voir
    `objet_de_l_impot`. Un impôt retenu dont le texte ne fait qu'une partie reçoit la clé `en_partie` (le passage,
    voir `en_partie_de_l_impot`) dans une COPIE du rattachement. Renvoie (retenus, {impôt écarté: motif})."""
    gardes, refus = {}, {}
    for i, r in cible.items():
        lus = alineas
        if r["methode"] == "article_vise":
            ra = (article or {}).get("rattachement", {}).get(i, {})
            if "intitule" in ra.get("methode", ""):
                ok, motif, lus = True, "intitulé officiel de l'article visé", None
            else:
                lus = (article or {}).get("alineas", [])
                ok, motif = objet_de_l_impot(i, lus)
        elif "intitule" in r["methode"]:
            ok, motif, lus = True, "intitulé officiel", None
        else:
            ok, motif = objet_de_l_impot(i, alineas)
        if ok:
            passage = en_partie_de_l_impot(i, lus) if lus is not None else None
            gardes[i] = {**r, "en_partie": passage} if passage else r
        else:
            refus[i] = motif
    return gardes, refus


EXCLUS_INTITULE = re.compile(r"fonds de compensation|fractions?\b|affect[ée]e?s?\b|affectation|r[ée]partition|"
                             r"compensation|dotation", re.I)


def impots_intitule(intitule: str | None) -> list[str]:
    """Impôts nommés par l'intitulé officiel ; un intitulé qui porte sur la destination du produit (affectation,
    fraction versée, compensation, dotation) ne modifie pas les règles de l'impôt : non retenu."""
    if not intitule or EXCLUS_INTITULE.search(intitule):
        return []
    return [imp["id"] for imp in IMPOTS if re.search(imp["intitule"], intitule, re.I)]


def rattacher(intitule: str | None, alineas: list[str], intitule_projet: str | None = None) -> dict[str, dict]:
    """{impôt: {methode, preuves, article_entier}} pour un article d'un texte examiné.

    `intitule` : intitulé officiel porté par ce texte (projet déposé) ; `intitule_projet` : intitulé du même article
    dans le projet déposé, quand ce texte (nouvelle lecture) n'en porte pas : il sert seulement à écarter un article
    qui porte sur la destination du produit (affectation, fraction, compensation), jamais à relier.
    `article_entier` : toutes les dispositions de code citées relèvent de cet impôt (ou l'intitulé ne nomme que lui) ;
    seul un tel article transmet son rattachement aux amendements qui le visent."""
    if any(x and EXCLUS_INTITULE.search(x) for x in (intitule, intitule_projet)):
        return {}
    cits = citations(alineas)
    nommes = impots_intitule(intitule)
    out = {}
    for i in nommes:
        out[i] = {"methode": "intitule", "preuves": [f"intitulé officiel : « {intitule} »"]}
    for i, p in impots_cites(cits).items():
        if i in out:
            out[i]["preuves"] += p
            out[i]["methode"] = "intitule_et_code_cite"
        else:
            out[i] = {"methode": "code_cite", "preuves": p}
    for i, r in out.items():
        bases_i = next(x["bases"] for x in IMPOTS if x["id"] == i)
        r["article_entier"] = (nommes == [i]) or (bool(cits) and all(any(f(c, a) for f in bases_i) for c, a in cits))
    return out


# --- Textes examinés en séance (format ouvert de l'Assemblée) ---------------------------------------------------------

TETE = re.compile(r"^(?:ARTICLE|Article)\s+(premier|1er|liminaire|\d+)((?:\s+(?:" + SUFFIXES + r"|[A-Z]))*)"
                  r"(?:\s*\((?:nouveau|supprimé|Supprimé|pour coordination)\))?\s*(?::\s*(.+))?$")


def etiquette(num: str, suffixe: str = "") -> str:
    n = "1" if num.lower() in ("premier", "1er") else num.lower()
    return (n + " " + " ".join(suffixe.lower().split())).strip()


def articles_du_texte(page_html: str) -> dict[str, dict]:
    """{étiquette: {intitule, alineas}} : pour chaque article, l'intitulé officiel quand le texte en porte un (table des
    matières des projets déposés) et le dispositif le plus long trouvé sous son titre (exposé des motifs exclu)."""
    lignes = texte_brut(page_html)
    tetes = []
    for i, l in enumerate(lignes):
        m = TETE.match(l)
        if m and len(l) < 400:
            tetes.append((i, etiquette(m.group(1), m.group(2) or ""), (m.group(3) or "").strip() or None))
    out: dict[str, dict] = {}
    for k, (i, et, intit) in enumerate(tetes):
        fin = tetes[k + 1][0] if k + 1 < len(tetes) else len(lignes)
        corps = []
        for l in lignes[i + 1:fin]:
            if re.match(r"^(Exposé des motifs|EXPOSÉ DES MOTIFS|Évaluation préalable|ÉVALUATIONS? PRÉALABLES?)\b", l):
                break
            if re.fullmatch(r"\(\d+\)", l):
                continue
            corps.append(l)
        e = out.setdefault(et, {"intitule": None, "alineas": []})
        if intit and not e["intitule"]:
            e["intitule"] = intit
        if sum(map(len, corps)) > sum(map(len, e["alineas"])):
            e["alineas"] = corps
    return out


# --- Lecture des sources de l'Assemblée -------------------------------------------------------------------------------

def _normal(texte) -> str:
    """Minuscules, sans accents, apostrophes droites, espaces simples : une seule graphie à comparer."""
    t = unicodedata.normalize("NFKD", str(texte or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", t).strip()


# Lois financières reconnues dans un libellé (forme normalisée). Plus spécifique d'abord ; un libellé qui en nomme
# deux différentes, ou aucune exactement, n'est pas classé.
LOIS_FINANCIERES = (
    ("PLFRSS", r"financement rectificative de la securite sociale"),
    ("PLFRSS", r"financement de la securite sociale rectificative"),
    ("PLFSS", r"financement de la securite sociale"),
    ("PLFG", r"finances de fin de gestion"),
    ("PLFR", r"finances rectificative"),
    ("PLF", r"finances"),
)
_LOIS_RE = [(k, re.compile(rf"\bprojet de loi (?:de|du) {m} pour (\d{{4}})\b")) for k, m in LOIS_FINANCIERES]
SEMBLE_FINANCIER = re.compile(r"\bprojet de loi\b[^()]*?(?:\bfinances\b|\bfinancement\b|fin de gestion|approbation des "
                              r"comptes|resultats de la gestion|securite sociale)")


def classer_texte(titre: str | None, exact: bool = False) -> str | None:
    """Clé du texte financier nommé dans le libellé d'un scrutin ou d'un texte, ou None s'il n'en nomme pas
    exactement un (on n'attribue pas un vote à un texte par approximation).

    Le texte visé est le PREMIER « projet de loi » du libellé : un libellé dont le premier projet n'est pas une loi
    financière reconnue (« projet de loi relatif à … », puis une mention d'un PLF plus loin) n'est pas classé d'après la
    seconde mention. `exact` : le libellé tout entier doit être le titre d'un projet de loi financière (dossier
    législatif, texte du Sénat), sans rien avant ni après."""
    n = _normal(titre)
    if exact:
        cles = {f"{k} {m.group(1)}" for k, r in _LOIS_RE for m in [r.fullmatch(n)] if m}
        return cles.pop() if len(cles) == 1 else None
    cles: dict[str, int] = {}
    for k, r in _LOIS_RE:
        for m in r.finditer(n):
            cles.setdefault(f"{k} {m.group(1)}", m.start())
    premier = n.find("projet de loi")
    if len(cles) != 1 or premier < 0 or next(iter(cles.values())) != premier:
        return None
    return next(iter(cles))


LIBELLE_TEXTE = {"PLF": "projet de loi de finances pour {a}", "PLFSS": "projet de loi de financement de la sécurité "
                 "sociale pour {a}", "PLFG": "projet de loi de finances de fin de gestion pour {a}",
                 "PLFR": "projet de loi de finances rectificative pour {a}",
                 "PLFRSS": "projet de loi de financement rectificative de la sécurité sociale pour {a}"}


def libelle_texte(cle: str) -> str:
    t, a = cle.split()
    return LIBELLE_TEXTE[t].format(a=a)


def dossiers() -> dict[str, str]:
    """{uid du dossier: clé du texte (« PLF 2026 », « PLFSS 2026 »…)} pour les lois financières de la législature."""
    out = {}
    with zipfile.ZipFile(D.AN_DOSSIERS) as z:
        for n in sorted(z.namelist()):
            if "dossierParlementaire" not in n:
                continue
            d = json.loads(z.read(n))["dossierParlementaire"]
            cle = classer_texte(D.propre(d["titreDossier"]["titre"]), exact=True)
            if cle:
                out[d["uid"]] = cle
    return out


def ordre_document(uid: str) -> tuple[int, int]:
    m = re.search(r"B(TC)?(\d+)$", uid)
    return (1 if m and m.group(1) else 0, int(m.group(2)) if m else 0)


def lecture_de(docs: list[str], uid: str) -> str:
    """Lecture d'un texte examiné en séance : premier projet = première lecture, suivant = nouvelle lecture, texte de
    commission mixte paritaire (« TC ») ; ordre des numéros de dépôt."""
    if ordre_document(uid)[0]:
        return "texte de la commission mixte paritaire"
    simples = [d for d in docs if not ordre_document(d)[0]]
    i = simples.index(uid)
    return ["première lecture", "nouvelle lecture", "lecture définitive"][min(i, 2)]


def amendements_an(dos: dict[str, str], noms: dict, groupes: dict) -> tuple[list[dict], dict[str, list[str]]]:
    """Amendements de séance publique des lois financières : numéro, texte, article visé, sort, auteur (élu nommé),
    dispositif. Renvoie aussi {clé du texte: [documents examinés en séance, ordre de dépôt]}."""
    out, docs = [], defaultdict(set)
    with zipfile.ZipFile(D.AN_AMDTS) as z:
        for n in sorted(z.namelist()):
            p = n.split("/")
            if len(p) < 4 or p[1] not in dos or SEANCE_AN not in p[3]:
                continue
            a = json.loads(z.read(n))["amendement"]
            if a["identification"].get("prefixeOrganeExamen") != "AN":
                continue
            cle, doc = dos[p[1]], a["texteLegislatifRef"]
            docs[cle].add(doc)
            div = (a.get("pointeurFragmentTexte") or {}).get("division") or {}
            vise = None
            if not D.nil(div) and propre_div(div.get("avant_A_Apres")) == "A" and div.get("type") == "ARTICLE":
                m = re.match(r"^ARTICLE\s+(PREMIER|1ER|\d+)((?:\s+[A-Z]+)*)", D.propre(div.get("articleDesignation"))
                             .upper())
                if m:
                    vise = etiquette(m.group(1), " ".join(w for w in (m.group(2) or "").split()
                                                          if w.lower() in LATIN or len(w) <= 2))
            corps = (a.get("corps") or {}).get("contenuAuteur") or {}
            disp = corps.get("dispositif")
            disp = "" if D.nil(disp) or not isinstance(disp, str) else disp
            sig = a["signataires"]
            aut = sig["auteur"]
            typ = D.propre(aut.get("typeAuteur"))
            if typ == "Gouvernement":
                auteur = {"type": "gouvernement", "nom": "Gouvernement", "groupe": None, "id": None}
            else:
                ref = aut.get("acteurRef") if isinstance(aut.get("acteurRef"), str) else None
                auteur = {"type": "député" if typ == "Député" else (typ.lower() or "autre"),
                          "nom": noms.get(ref), "groupe": groupes.get(_chaine(aut.get("groupePolitiqueRef"))), "id": ref}
            cv = a["cycleDeVie"]
            out.append({
                "uid": a["uid"], "texte": cle, "document": doc,
                "numero": re.sub(r"^[IVX]+-", "", D.propre(a["identification"].get("numeroLong"))),
                "numero_long": D.propre(a["identification"].get("numeroLong")),
                "article_vise": vise, "sort": D.sort_an(a),
                "date": (cv.get("dateSort") or "")[:10] if isinstance(cv.get("dateSort"), str) else None,
                "date_depot": cv.get("dateDepot") if isinstance(cv.get("dateDepot"), str) else None,
                "auteur": auteur, "cosignataires": len(D.listify((sig.get("cosignataires") or {}).get("acteurRef"))),
                "dispositif": disp})
    return out, {k: sorted(v, key=ordre_document) for k, v in docs.items()}


def _chaine(v) -> str | None:
    return v if isinstance(v, str) and v else None


def propre_div(v) -> str:
    return D.propre(v) if isinstance(v, str) else ""


def acteurs() -> tuple[dict, dict, dict, dict]:
    """Depuis l'historique des acteurs (AMO30) : noms ({PA: « Prénom Nom »}), groupes ({PO: libellé}), mandats de
    député de la 17e législature ({PM: {acteur, departement, num_departement, circonscription, debut, fin}}) et
    départements ({numéro: nom}). Rien d'autre n'est lu (ni état civil hors nom, ni adresse, ni profession)."""
    noms, groupes, mandats, deps = {}, {}, {}, {}
    with zipfile.ZipFile(ACTEURS) as z:
        for n in sorted(z.namelist()):
            if "/organe/" in n:
                o = json.loads(z.read(n))["organe"]
                if o.get("codeType") == "GP":
                    groupes[o["uid"]] = D.propre(o.get("libelle"))
                continue
            if "/acteur/" not in n:
                continue
            a = json.loads(z.read(n))["acteur"]
            uid = a["uid"]["#text"] if isinstance(a["uid"], dict) else a["uid"]
            i = a["etatCivil"]["ident"]
            noms[uid] = D.propre(f"{i.get('prenom') or ''} {i.get('nom') or ''}")
            for m in D.listify((a.get("mandats") or {}).get("mandat")):
                if m.get("typeOrgane") != "ASSEMBLEE" or str(m.get("legislature")) != "17":
                    continue
                lieu = ((m.get("election") or {}).get("lieu") or {})
                if not lieu.get("numDepartement"):
                    continue
                mandats[m["uid"]] = {"acteur": uid, "num_departement": D.propre(lieu["numDepartement"]),
                                     "circonscription": int(lieu.get("numCirco") or 0),
                                     # début d'exercice : prise de fonction (reprise après le Gouvernement,
                                     # suppléance), à défaut début du mandat
                                     "debut": (((m.get("mandature") or {}).get("datePriseFonction")
                                                if isinstance(m.get("mandature"), dict) else None)
                                               or m.get("dateDebut") or "")[:10] or None,
                                     "fin": (m.get("dateFin") or "")[:10] or None}
                deps[D.propre(lieu["numDepartement"])] = D.propre(lieu.get("departement"))
    return noms, groupes, mandats, deps


def lecture_scrutin(titre: str) -> str | None:
    m = re.search(r"\(([^()]*(?:lecture|commission mixte paritaire)[^()]*)\)\.?\s*$", titre)
    if not m:
        return None
    x = m.group(1).lower()
    for k in ("première lecture", "nouvelle lecture", "lecture définitive"):
        if k in x:
            return k
    return "texte de la commission mixte paritaire" if "mixte" in x else None


def votants(bloc) -> list[tuple[str, str | None, bool]]:
    """[(acteur, mandat, par délégation)] d'une liste nominative de la source."""
    if D.nil(bloc) or not bloc:
        return []
    out = []
    for v in D.listify(bloc.get("votant") if isinstance(bloc, dict) else None):
        if isinstance(v, dict) and v.get("acteurRef"):
            out.append((v["acteurRef"], v.get("mandatRef"), str(v.get("parDelegation")).lower() == "true"))
    return out


def scrutins_an() -> list[dict]:
    """Scrutins retenus de `lire_scrutins` (sans la liste des écartés)."""
    return lire_scrutins()[0]


def lire_scrutins() -> tuple[list[dict], list[dict]]:
    """Scrutins publics sur les lois financières : objet, lecture, article ou amendement visé, décomptes publiés,
    listes nominatives par groupe, mises au point. Renvoie aussi les scrutins dont le libellé parle d'une loi
    financière sans que le texte puisse être nommé sans doute (écartés, avec le motif) : un vote attribué au mauvais
    texte est pire qu'un vote absent."""
    out, ecartes = [], []
    with zipfile.ZipFile(D.AN_SCRUTINS) as z:
        for n in sorted(z.namelist()):
            s = json.loads(z.read(n))["scrutin"]
            titre = D.propre((s.get("objet") or {}).get("libelle") or s.get("titre"))
            cle = classer_texte(titre)
            if cle is None:
                if SEMBLE_FINANCIER.search(_normal(titre)):
                    ecartes.append({"numero": int(s["numero"]), "date": s["dateScrutin"], "objet": titre.rstrip("."),
                                    "motif": "texte financier non reconnu sans ambiguïté dans le libellé"})
                continue
            mp = re.search(r"projet de loi", titre, re.I)
            if mp is None:   # graphie qui n'a pu être normalisée qu'en partie : doute, on écarte
                ecartes.append({"numero": int(s["numero"]), "date": s["dateScrutin"], "objet": titre.rstrip("."),
                                "motif": "position du texte introuvable dans le libellé"})
                continue
            debut = titre[:mp.start()]
            article = amdt = None
            ma = re.search(r"(?:sous-)?amen[a-z]*ment n[°o]\s*([A-Z]*-?\d+)", debut, re.I)
            if ma:
                amdt = re.sub(r"^[IVX]+-", "", ma.group(1))
            else:
                mt = re.match(r"^l['’]article\s+(premier|liminaire|\d+)((?:\s+(?:" + SUFFIXES + r"))*)\b", debut, re.I)
                if mt:
                    article = etiquette(mt.group(1), mt.group(2) or "")
            if not (article or amdt):
                continue
            synth = s["syntheseVote"]
            dec = synth["decompte"]
            groupes = []
            for g in D.listify(((s.get("ventilationVotes") or {}).get("organe") or {}).get("groupes", {}).get("groupe")):
                v = g.get("vote") or {}
                dv = v.get("decompteVoix") or {}
                dn = v.get("decompteNominatif") or {}
                pos = {}
                for cle_src, p in POSITIONS.items():
                    for acteur, mandat, deleg in votants(dn.get(cle_src)):
                        pos[acteur] = (p, mandat, deleg)
                groupes.append({"organe": g["organeRef"], "membres": int(g.get("nombreMembresGroupe") or 0),
                                "decompte": {"pour": int(dv.get("pour") or 0), "contre": int(dv.get("contre") or 0),
                                             "abstentions": int(dv.get("abstentions") or 0),
                                             "non_votants": int(dv.get("nonVotants") or 0)
                                             + int(dv.get("nonVotantsVolontaires") or 0)},
                                "positions": pos})
            mises = {}
            mp = s.get("miseAuPoint") or {}
            if isinstance(mp, dict):
                for cle_src, p in POSITIONS.items():
                    for acteur, _, _ in votants(mp.get(cle_src)):
                        mises[acteur] = p
            out.append({"numero": int(s["numero"]), "date": s["dateScrutin"], "texte": cle,
                        "lecture": lecture_scrutin(titre), "objet": titre.rstrip("."), "article": article,
                        "amendement_numero": amdt, "resultat": D.propre(s["sort"]["code"]),
                        "decompte": {"votants": int(synth.get("nombreVotants") or 0),
                                     "exprimes": int(synth.get("suffragesExprimes") or 0),
                                     "pour": int(dec.get("pour") or 0), "contre": int(dec.get("contre") or 0),
                                     "abstentions": int(dec.get("abstentions") or 0),
                                     "non_votants": int(dec.get("nonVotants") or 0)
                                     + int(dec.get("nonVotantsVolontaires") or 0)},
                        "nominatif": s.get("modePublicationDesVotes") == "DecompteNominatif",
                        "groupes": groupes, "mises_au_point": mises,
                        "url": URL_SCRUTIN.format(n=s["numero"])})
    return sorted(out, key=lambda x: x["numero"]), sorted(ecartes, key=lambda x: x["numero"])


# --- Sénat (Ameli) ----------------------------------------------------------------------------------------------------


def texte_senat_retenu(intitule: str | None) -> str | None:
    """Clé du texte d'un intitulé du Sénat si c'est une loi financière de la période (PLF 2025 et suivants, fin de
    gestion ou rectificative 2024 et suivantes), classée comme à l'Assemblée (`classer_texte`, intitulé exact)."""
    cle = classer_texte(intitule, exact=True)
    if not cle:
        return None
    nature, an = cle.split()
    if int(an) < 2025 and not (nature in ("PLFG", "PLFR", "PLFRSS") and int(an) == 2024):
        return None
    return cle


def amendements_senat() -> list[dict]:
    """Amendements adoptés en séance au Sénat sur les lois financières de la période (PLF 2025 et suivants, fin de
    gestion 2024 et suivantes, PLFSS 2025 et suivants). Auteur : premier signataire (nom, groupe)."""
    with zipfile.ZipFile(D.SENAT_AMELI) as z:
        nom = next(n for n in z.namelist() if n.endswith(".sql"))
        with z.open(nom) as fb:
            data = D.lire_copy(io.TextIOWrapper(fb, encoding="latin-1"),
                               {"txt_ameli", "ses", "sor", "amd", "amdsen", "grppol_ameli", "gvt", "com_ameli", "ent"},
                               filtre=lambda t, l: t != "amd" or "code" in l)
    ses = {s["id"]: s for s in data["ses"]}
    sor = {s["id"]: s for s in data["sor"]}
    grp = {g["entid"]: D.propre(g["libcou"]) for g in data["grppol_ameli"]}
    gvt = {g["entid"] for g in data["gvt"]} | {e["id"] for e in data["ent"] if e.get("typ") == "B"}
    com = {c["entid"]: D.propre(c["lib"]) for c in data["com_ameli"]}
    textes = {}
    for t in data["txt_ameli"]:
        cle = texte_senat_retenu(D.propre(t.get("int")))
        if not cle:
            continue
        textes[t["id"]] = {"texte": cle, "num": t.get("num"),
                           "session": (ses.get(t.get("sesinsid")) or {}).get("lil"),
                           "date": (t.get("datado") or t.get("datdep") or "")[:10] or None}
    auteurs = defaultdict(list)
    for r in data["amdsen"]:
        auteurs[r["amdid"]].append(r)
    out = []
    for a in data["amd"]:
        tx = textes.get(a["txtid"])
        so = sor.get(a.get("sorid")) or {}
        if not tx or not a.get("dis") or so.get("typ") != "S" or not D.propre(so.get("lib")).startswith("Adopté"):
            continue
        aus = sorted(auteurs.get(a["id"], []), key=lambda r: int(r.get("rng") or 99))
        if aus:
            r = aus[0]
            auteur = {"type": "sénateur", "nom": D.propre(f"{r.get('prenomuse') or ''} {r.get('nomuse') or ''}"),
                      "groupe": grp.get(r.get("grpid")), "id": None}
        elif a.get("nomentid") in gvt:
            auteur = {"type": "gouvernement", "nom": "Gouvernement", "groupe": None, "id": None}
        elif a.get("nomentid") in com:
            auteur = {"type": "commission", "nom": com[a["nomentid"]], "groupe": None, "id": None}
        else:
            auteur = {"type": "autre", "nom": None, "groupe": None, "id": None}
        url = (f"https://www.senat.fr/amendements/{tx['session']}/{tx['num']}/Amdt_{a['num']}.html"
               if tx["session"] and tx["num"] else None)
        out.append({"uid": f"SENAT-{a['id']}", "chambre": "Sénat", "texte": tx["texte"], "document": None,
                    "numero": D.propre(a.get("num")), "numero_long": D.propre(a.get("num")), "article_vise": None,
                    "sort": "Adopté", "date": (a.get("datdep") or "")[:10] or None, "auteur": auteur,
                    "cosignataires": max(len(aus) - 1, 0), "dispositif": a["dis"], "url": url,
                    "texte_ref": f"Sénat, texte n° {tx['num']} ({tx['session']})"})
    return out


def retenir_scrutins(scr: list[dict], docs: dict, textes: dict, rattach_articles: dict, index_amdt: dict
                     ) -> tuple[list[dict], list[dict], list[dict]]:
    """Scrutins retenus : sur un article rattaché ou un amendement rattaché, pour les impôts dont un article est
    vraiment modifié par le texte voté (`impots_du_vote`). Renvoie (retenus, écartés pour objet, rattachements scrutin-impôt retirés).
    Complète chaque scrutin retenu de `impots` (triés), de `en_partie` ({impôt: passage}, seulement si le texte ne
    touche l'impôt qu'en partie) et, selon le cas, de `document` et `amendement`. L'amendement d'un scrutin retenu reçoit
    `scrutins_par_impot` ({impôt retenu: numéro}) : un impôt retiré de ce vote n'y figure pas."""
    retenus, ecartes_objet, retraits = [], [], []
    for s in scr:
        uid_docs = docs.get(s["texte"], [])
        cible = alineas = article = None
        if s["article"] is not None:
            uid = next((u for u in uid_docs if s["lecture"] and lecture_de(uid_docs, u) == s["lecture"]), None)
            if uid and (uid, s["article"]) in rattach_articles:
                s["document"] = uid
                cible = rattach_articles[(uid, s["article"])]
                alineas = textes[uid]["articles"][s["article"]]["alineas"]
        else:
            cands = index_amdt.get((s["texte"], s["amendement_numero"]), [])
            memes = [a for a in cands if a["date"] == s["date"]] or [
                a for a in cands if s["lecture"] and lecture_de(uid_docs, a["document"]) == s["lecture"]]
            if len(memes) == 1 and memes[0]["rattachement"]:
                s["amendement"] = memes[0]
                s["document"] = memes[0]["document"]
                cible = memes[0]["rattachement"]
                alineas = texte_brut(memes[0]["dispositif"])
                vise = (memes[0]["document"], memes[0]["article_vise"])
                if vise in rattach_articles:
                    article = {"rattachement": rattach_articles[vise],
                               "alineas": textes[vise[0]]["articles"][vise[1]]["alineas"]}
        if not cible:
            continue
        gardes, refus = impots_du_vote(cible, alineas, article)
        retraits += [{"numero": s["numero"], "impot": i, "motif": m} for i, m in sorted(refus.items())]
        if gardes:
            s["impots"] = sorted(gardes, key=[i["id"] for i in IMPOTS].index)
            if any(g.get("en_partie") for g in gardes.values()):
                s["en_partie"] = {i: g["en_partie"] for i, g in gardes.items() if g.get("en_partie")}
            retenus.append(s)
            if "amendement" in s:
                s["amendement"].setdefault("scrutins_par_impot", {}).update({i: s["numero"] for i in s["impots"]})
        else:
            s.pop("amendement", None)
            ecartes_objet.append({"numero": s["numero"], "date": s["date"], "objet": s["objet"],
                                  "motif": "; ".join(f"{i} : {m}" for i, m in sorted(refus.items()))})
    return retenus, ecartes_objet, retraits


# --- Production -------------------------------------------------------------------------------------------------------


def auteur_publie(a: dict) -> dict:
    return {"type": a["auteur"]["type"], "nom": a["auteur"]["nom"], "groupe": a["auteur"]["groupe"]}


def amendements_publies(impot: str, amendements: list[dict], docs: dict) -> list[dict]:
    """`amendements_adoptes[]` d'un impôt : amendements adoptés qui lui sont rattachés, du plus récent au plus ancien.
    `scrutin` n'est donné que si ce vote est retenu pour CET impôt (issue #6), sinon None."""
    ams = []
    for a in sorted((a for a in amendements if a["sort"] == "Adopté" and impot in a.get("rattachement", {})),
                    key=lambda a: (a["date"] or "", a["chambre"] if "chambre" in a else "AN", a["numero"]),
                    reverse=True):
        ams.append({"chambre": a.get("chambre", "Assemblée nationale").replace("AN", "Assemblée nationale"),
                    "texte": a["texte"], "lecture": (lecture_de(docs[a["texte"]], a["document"])
                                                     if a.get("document") else None),
                    "numero": a["numero_long"], "article_vise": a["article_vise"], "date": a["date"],
                    "sort": a["sort"], "auteur": auteur_publie(a), "cosignataires": a["cosignataires"],
                    "dispositif": extrait(texte_brut(a["dispositif"]), 700), "rattachement": a["rattachement"][impot],
                    "scrutin": a.get("scrutins_par_impot", {}).get(impot),
                    "url": a.get("url") or URL_AMDT.format(uid=a["uid"])})
    return ams


def extrait(alineas: list[str], n: int = 600) -> str:
    t = " ".join(alineas)
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " […]"


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if len(texte.encode("utf-8")) > LIMITE_OCTETS:
        raise SystemExit(f"{path} dépasse 1 Mo ({len(texte.encode('utf-8'))} octets) : découper")
    path.write_text(texte + "\n", encoding="utf-8")


def cle_tri_texte(cle: str) -> tuple:
    t, a = cle.split()
    return (-int(a), ["PLF", "PLFSS", "PLFG", "PLFR", "PLFRSS"].index(t))


def tri_article(et: str) -> tuple:
    p = et.split()
    n = int(p[0]) if p[0].isdigit() else 0
    return (n, LATIN.index(p[1]) + 1 if len(p) > 1 and p[1] in LATIN else 0, et)


def nom_fr(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def journal_archives(fichiers=None) -> list[dict]:
    """Journal de production : pour chaque archive lue, son nom, sa taille, son sha256 et la date de sa collecte
    (manifeste de l'entrepôt, sinon date de dernière modification du fichier, dite « fichier »). Sert à expliquer un
    écart entre deux passages : la même archive donne le même résultat (issue #6). Rien n'est écrit dans site/data."""
    fichiers = fichiers or (D.AN_SCRUTINS, D.AN_AMDTS, D.AN_DOSSIERS, ACTEURS, D.SENAT_AMELI)
    try:
        manifeste = json.loads((LAKE / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifeste = {}
    collectes = {Path(f["chemin"]).name: (ent or {}).get("collecte_le") for ent in manifeste.values()
                 if isinstance(ent, dict) for f in ent.get("fichiers", []) if isinstance(f, dict) and f.get("chemin")}
    out = []
    for f in fichiers:
        f = Path(f)
        h = hashlib.sha256()
        with f.open("rb") as fh:
            for bloc in iter(lambda: fh.read(1 << 20), b""):
                h.update(bloc)
        mtime = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append({"archive": f.name, "octets": f.stat().st_size, "sha256": h.hexdigest(),
                    "collecte_le": collectes.get(f.name) or mtime, "date_selon": "manifeste" if collectes.get(f.name)
                    else "fichier"})
    return out


def produire(sortie: Path = SORTIE) -> dict:
    for f in (D.AN_AMDTS, D.AN_SCRUTINS, D.AN_DOSSIERS, D.SENAT_AMELI, ACTEURS):
        if not f.exists():
            raise SystemExit(f"sources absentes de data/lake : {f.relative_to(ROOT)} (absente : lancer collecter, "
                             "python pipeline/qui_a_vote.py collecter ; zips de l'étape decisions)")
    t0 = time.time()
    for j in journal_archives():
        print(f"  journal : archive {j['archive']} lue, collectée le {j['collecte_le']} (selon {j['date_selon']}), "
              f"{j['octets']} octets, sha256 {j['sha256']}", flush=True)
    noms, groupes, mandats, deps = acteurs()

    def nom_publie(pa: str | None) -> str | None:
        return None if pa is None else noms.get(pa)

    dos = dossiers()
    amdts, docs = amendements_an(dos, noms, groupes)
    print(f"  {len(amdts)} amendements de séance lus ({time.time() - t0:.0f} s)", flush=True)
    scr, ecartes = lire_scrutins()
    print(f"  {len(scr)} scrutins sur des articles ou amendements des lois financières, {len(ecartes)} écartés "
          "(texte financier non reconnu sans ambiguïté)", flush=True)
    for e in ecartes:
        print(f"  écarté : scrutin {e['numero']} du {e['date']} ({e['motif']}) : {e['objet'][:140]}", flush=True)

    # 1. articles des textes examinés en séance, rattachés aux impôts
    textes = {}
    manquants = []
    for cle, uids in sorted(docs.items()):
        for uid in uids:
            f = TEXTES / f"{uid}.html"
            if not f.exists():
                manquants.append(uid)
                continue
            textes[uid] = {"cle": cle, "lecture": lecture_de(uids, uid),
                           "articles": articles_du_texte(f.read_text(encoding="utf-8"))}
    # L'intitulé officiel n'est porté que par le projet déposé (premier texte du dossier). Les articles gardent leur
    # numéro d'une lecture à l'autre : en nouvelle lecture, l'intitulé du projet est affiché (« projet déposé ») et
    # sert à écarter un article d'affectation, jamais à relier (le dispositif a pu changer : seul le code cité relie).
    rattach_articles: dict[tuple[str, str], dict] = {}
    for uid, t in textes.items():
        projet = textes.get(docs[t["cle"]][0], {}).get("articles", {}) if docs[t["cle"]][0] != uid else {}
        for et, a in t["articles"].items():
            ip = (projet.get(et) or {}).get("intitule") if not a["intitule"] else None
            a["intitule_projet"] = ip
            r = rattacher(a["intitule"], a["alineas"], ip)
            if r:
                rattach_articles[(uid, et)] = r

    # 2. amendements de séance : rattachement par code cité ou par article visé
    for a in amdts:
        r = {i: {"methode": "code_cite", "preuves": p} for i, p in
             impots_cites(citations(texte_brut(a["dispositif"]))).items()}
        if a["article_vise"] and (a["document"], a["article_vise"]) in rattach_articles:
            for i, ra in rattach_articles[(a["document"], a["article_vise"])].items():
                if i not in r and ra["article_entier"]:
                    r[i] = {"methode": "article_vise",
                            "preuves": [f"amendement à l'article {a['article_vise']}, dont toutes les dispositions "
                                        "relèvent de cet impôt"]}
        a["rattachement"] = r
    index_amdt = defaultdict(list)
    for a in amdts:
        index_amdt[(a["texte"], a["numero"])].append(a)

    # 3. scrutins retenus : sur un article ou un amendement rattaché, dont un article de l'impôt est vraiment modifié
    retenus, ecartes_objet, retraits = retenir_scrutins(scr, docs, textes, rattach_articles, index_amdt)
    print(f"  {len(retenus)} scrutins retenus, {len(ecartes_objet)} écartés parce qu'aucun article de l'impôt "
          f"n'y est vraiment modifié ({len(retraits)} rattachements scrutin-impôt retirés)", flush=True)
    for e in ecartes_objet:
        print(f"  écarté (objet) : scrutin {e['numero']} du {e['date']} ({e['motif']}) : {e['objet'][:140]}",
              flush=True)

    # 4. amendements du Sénat adoptés, rattachés par code cité
    senat = amendements_senat()
    for a in senat:
        a["rattachement"] = {i: {"methode": "code_cite", "preuves": p} for i, p in
                             impots_cites(citations(texte_brut(a["dispositif"]))).items()}

    def cle_nom(kv) -> tuple:
        """Ordre alphabétique du nom publié ; un identifiant sans nom dans la source passe en fin de liste."""
        return (nom_fr(nom_publie(kv[0]) or "~"), kv[0])

    sortie.mkdir(parents=True, exist_ok=True)
    for f in sortie.rglob("*.json"):
        f.unlink()
    ordre_groupes = lambda g: nom_fr(groupes.get(g, g))  # noqa: E731
    donnees_au = max((s["date"] for s in scr), default=None)
    entete = {"millesime": MILLESIME, "source": SRC, "donnees_au": donnees_au}
    comptes_impots = []
    tous_deputes_votants: set[str] = set()
    for imp in IMPOTS:
        iid = imp["id"]
        arts = []
        for (uid, et), r in sorted(rattach_articles.items(), key=lambda kv: (cle_tri_texte(textes[kv[0][0]]["cle"]),
                                                                           ordre_document(kv[0][0]),
                                                                           tri_article(kv[0][1]))):
            if iid not in r:
                continue
            t = textes[uid]
            a = t["articles"][et]
            arts.append({"texte": t["cle"], "texte_libelle": libelle_texte(t["cle"]), "lecture": t["lecture"],
                         "document": uid, "url_document": URL_TEXTE.format(uid=uid), "article": et,
                         "intitule": a["intitule"] or a.get("intitule_projet"),
                         "intitule_source": ("texte examiné" if a["intitule"] else
                                             "projet déposé" if a.get("intitule_projet") else None),
                         "extrait": extrait(a["alineas"]),
                         "rattachement": r[iid],
                         "scrutins": [s["numero"] for s in retenus if s.get("document") == uid
                                      and s["article"] == et and iid in s["impots"]]})
        scs, votes = [], {}
        for s in sorted((s for s in retenus if iid in s["impots"]),
                        key=lambda s: (cle_tri_texte(s["texte"]), s["numero"])):
            gs, vg = [], []
            for g in sorted(s["groupes"], key=lambda g: ordre_groupes(g["organe"])):
                gs.append({"groupe": groupes.get(g["organe"], g["organe"]), "membres": g["membres"],
                           **g["decompte"]})
                par_pos = {"pour": [], "contre": [], "abstention": [], "non_votant": []}
                deleg = []
                for pa, (p, _, d) in sorted(g["positions"].items(), key=cle_nom):
                    par_pos[p].append(pa)
                    tous_deputes_votants.add(pa)
                    if d:
                        deleg.append(pa)
                vg.append({"groupe": groupes.get(g["organe"], g["organe"]), **par_pos, "par_delegation": deleg})
            am = s.get("amendement")
            scs.append({"numero": s["numero"], "date": s["date"], "texte": s["texte"], "lecture": s["lecture"],
                        "objet": s["objet"], "type": "article" if s["article"] is not None else
                        "amendement", "article": s["article"], "amendement": am["numero_long"] if am else None,
                        "rattachement": (am["rattachement"][iid] if am else
                                         rattach_articles[(s["document"], s["article"])][iid]),
                        **({"en_partie": s["en_partie"][iid]} if iid in s.get("en_partie", {}) else {}),
                        "resultat": s["resultat"], **s["decompte"], "nominatif": s["nominatif"],
                        "groupes": gs, "url": s["url"]})
            votes[str(s["numero"])] = {"groupes": vg, "mises_au_point": [
                {"depute": pa, "position_souhaitee": p}
                for pa, p in sorted(s["mises_au_point"].items(), key=cle_nom)]}
        ams = amendements_publies(iid, amdts + senat, docs)
        deputes = sorted({pa for v in votes.values() for g in v["groupes"] for k in
                          ("pour", "contre", "abstention", "non_votant") for pa in g[k]}
                         | {m["depute"] for v in votes.values() for m in v["mises_au_point"]})
        dump(sortie / f"impot_{iid}.json", {
            **entete, "impot": {k: imp[k] for k in ("id", "libelle", "lignes_simulateur", "bases_texte")},
            "methode": METHODE, "avertissements": AVERTISSEMENTS, "regle_ordre": REGLE_ORDRE_LISTES,
            "regle_ordre_groupes": REGLE_ORDRE_GROUPES, "regle_personnes": REGLE_PERSONNES,
            "articles": arts, "scrutins": scs, "amendements_adoptes": ams, "fichier_votes": f"votes_{iid}.json"})
        dump(sortie / f"votes_{iid}.json", {
            **entete, "impot": iid, "regle_ordre_groupes": REGLE_ORDRE_GROUPES,
            "deputes": {pa: nom_publie(pa) for pa in deputes}, "votes": votes})
        comptes_impots.append({"id": iid, "libelle": imp["libelle"], "articles": len(arts), "scrutins": len(scs),
                               "amendements_adoptes": len(ams),
                               "amendements_adoptes_assemblee": sum(a["chambre"] == "Assemblée nationale" for a in ams),
                               "amendements_adoptes_senat": sum(a["chambre"] == "Sénat" for a in ams),
                               "fichier": f"impot_{iid}.json", "fichier_votes": f"votes_{iid}.json"})

    # 5. scrutins retenus (tous impôts) et votes par circonscription
    liste = [{"numero": s["numero"], "date": s["date"], "texte": s["texte"], "lecture": s["lecture"],
              "objet": s["objet"], "impots": s["impots"],
              **({"impots_en_partie": sorted(s["en_partie"], key=s["impots"].index)} if s.get("en_partie") else {}),
              "resultat": s["resultat"], "url": s["url"]}
             for s in sorted(retenus, key=lambda s: s["numero"])]
    dump(sortie / "scrutins.json", {**entete, "regle_ordre": "Scrutins par numéro (ordre chronologique).",
                                    "scrutins": liste})
    par_mandat = defaultdict(list)
    for s in sorted(retenus, key=lambda s: s["numero"]):
        for g in s["groupes"]:
            for pa, (p, mandat, d) in g["positions"].items():
                par_mandat[mandat or pa].append([s["numero"], p, 1 if d else 0, groupes.get(g["organe"], g["organe"]),
                                                 s["mises_au_point"].get(pa)])
        for pa, p in s["mises_au_point"].items():
            if not any(pa in g["positions"] for g in s["groupes"]):
                mandat = next((k for k, m in mandats.items() if m["acteur"] == pa and (m["debut"] or "") <= s["date"]
                               and (m["fin"] is None or s["date"] <= m["fin"])), pa)
                par_mandat[mandat].append([s["numero"], None, 0, None, p])
    departements = []
    par_dep = defaultdict(lambda: defaultdict(list))
    for pm, m in mandats.items():
        par_dep[m["num_departement"]][m["circonscription"]].append((pm, m))
    deputes_couverts = set()
    for dep in sorted(par_dep, key=lambda d: (len(d.lstrip("0")) > 2, d.zfill(3))):
        circos = []
        for c in sorted(par_dep[dep]):
            ds = []
            for pm, m in sorted(par_dep[dep][c], key=lambda x: (x[1]["debut"] or "", x[0])):
                deputes_couverts.add(m["acteur"])
                ds.append({"depute": m["acteur"], "nom": nom_publie(m["acteur"]),
                           "debut": m["debut"], "fin": m["fin"], "votes": par_mandat.get(pm, [])})
            circos.append({"numero": c, "deputes": ds})
        code = dep.lstrip("0").zfill(2) if dep.isdigit() and len(dep.lstrip("0")) <= 2 else dep.lstrip("0") or dep
        dump(sortie / "departements" / f"{code}.json", {
            **entete, "departement": {"code": code, "nom": deps[dep]}, "colonnes_votes":
                ["scrutin", "position", "par_delegation", "groupe", "mise_au_point"],
            "positions": {"pour": "pour", "contre": "contre", "abstention": "abstention", "non_votant": "non-votant",
                          "null": "aucune position enregistrée (mise au point seule)"},
            "circonscriptions": circos})
        departements.append({"code": code, "nom": deps[dep], "circonscriptions": [c["numero"] for c in circos],
                             "fichier": f"departements/{code}.json"})

    idx = {**entete,
           "presentation": ("Pour chaque impôt que le simulateur te montre : les articles des lois de finances et de "
                            "financement de la sécurité sociale qui l'ont fixé ou modifié pendant la 17e législature, "
                            "les scrutins publics correspondants avec le vote de chaque député, et les amendements "
                            "adoptés avec leur auteur. La page ne dit pas si une décision était bonne ou mauvaise."),
           "methode": METHODE, "avertissements": AVERTISSEMENTS, "regle_ordre": REGLE_ORDRE_LISTES,
           "regle_ordre_groupes": REGLE_ORDRE_GROUPES, "regle_personnes": REGLE_PERSONNES,
           "confidentialite": ("Le choix du département et de la circonscription se fait dans ton navigateur : rien "
                               "n'est envoyé ni conservé."),
           "impots": comptes_impots, "non_couverts": NON_COUVERTS,
           "correspondance_simulateur": LIBELLES_CONSO_SIMULATEUR,
           "textes_examines": [{"texte": cle, "texte_libelle": libelle_texte(cle), "documents": [
               {"document": u, "lecture": lecture_de(docs[cle], u), "url": URL_TEXTE.format(uid=u),
                "lu": u in textes} for u in docs[cle]]} for cle in sorted(docs, key=cle_tri_texte)],
           "departements": departements,
           "comptes": {"impots_couverts": sum(1 for c in comptes_impots if c["articles"] or c["scrutins"]
                                              or c["amendements_adoptes"]),
                       "scrutins_retenus": len(retenus),
                       "amendements_adoptes_nommes": len({(a["texte"], a.get("chambre", "AN"), a["numero"])
                                                           for a in amdts + senat if a["sort"] == "Adopté"
                                                           and a.get("rattachement") and a["auteur"]["type"]
                                                           not in ("gouvernement", "commission", "autre")
                                                           and a["auteur"]["nom"]}),
                       "deputes_votants": len(tous_deputes_votants), "deputes_circonscriptions": len(deputes_couverts),
                       "textes_non_retrouves": manquants},
           "limites": [
               "Scrutins publics de l'Assemblée nationale seulement : les votes à main levée ne sont pas nominatifs.",
               "Le Sénat ne publie pas ses scrutins nominatifs en données ouvertes (data.senat.fr, relevé du "
               "19/11/2026) : non repris.",
               "Amendements de séance publique seulement (les amendements adoptés en commission ne modifient pas le "
               "texte examiné en séance pour les lois financières).",
               "Les cotisations sociales ne sont pas couvertes : leurs taux sont fixés par décret.",
               f"{len(ecartes)} scrutins dont le libellé parle d'une loi financière sans que le texte puisse être "
               "nommé sans doute (loi spéciale, approbation des comptes, fin de gestion sous une autre graphie) sont "
               "écartés : un vote n'est jamais rangé sous un texte par approximation.",
               f"{len(ecartes_objet)} scrutins sur une loi financière sont écartés parce qu'aucun impôt couvert n'y est "
               f"vraiment modifié, et {len(retraits)} rattachements d'un scrutin à un impôt sont retirés pour la même "
               "raison (l'impôt n'apparaît que dans un renvoi ou une coordination de référence, ou aucune de ses "
               "dispositions n'est modifiée). "
               f"{sum(bool(s.get('en_partie')) for s in retenus)} scrutins retenus ne touchent l'impôt qu'en partie : "
               "ils portent la mention « touche cet impôt en partie » et le passage concerné. Un texte dont le fond "
               "est un article hors des bases légales (le foyer fiscal, article 6 du code général des impôts, par "
               "exemple) n'est relié que par les dispositions de ces bases qu'il modifie, en partie.",
               "Un sous-amendement n'est rattaché à un impôt que par son propre dispositif ou par l'article qu'il vise, "
               "jamais par l'amendement qu'il modifie : s'il ne cite aucun article de code d'un impôt couvert, son vote "
               "est absent (absence prudente : ni pour ni contre un rattachement)."],
           "recherche_publique": {"date": "2026-11-19", "trouvailles": [
               {"nom": "pipeline/decisions.py (ce dépôt)", "verdict": "réutilisable tel quel",
                "detail": "lecteurs des zips de l'Assemblée et du dump Ameli"},
               {"nom": "NosDéputés.fr / Regards Citoyens (cpc-api)", "verdict": "inspiration seulement",
                "detail": "votes par député, licence ODbL ; pas de rattachement aux impôts ; données de l'Assemblée "
                          "lues directement ici"},
               {"nom": "LexImpact (Assemblée nationale)", "verdict": "inspiration seulement",
                "detail": "simulateur de réformes de l'impôt sur le revenu (AGPL-3.0) ; ne relie pas les votes"}]}}
    dump(sortie / "index.json", idx)
    print(json.dumps(idx["comptes"], ensure_ascii=False))
    return idx


# --- Collecte ---------------------------------------------------------------------------------------------------------


def _telecharger(url: str, dest: Path) -> None:
    import fetch
    r = fetch.get(url)
    tmp = dest.with_name(dest.name + ".part")
    tmp.write_bytes(r.content)
    fetch.remplacer_si_valide(tmp, dest, nom=dest.name, octets_attendus=fetch.octets_annonces(r))


def collecter() -> int:
    """Acteurs (AMO30) puis textes examinés en séance (liste tirée des amendements de séance). Refus 401/403/429 :
    arrêt sans contournement (fetch.get)."""
    ENTREPOT.mkdir(parents=True, exist_ok=True)
    TEXTES.mkdir(parents=True, exist_ok=True)
    _telecharger(URL_ACTEURS, ACTEURS)
    dos = dossiers()
    uids = set()
    with zipfile.ZipFile(D.AN_AMDTS) as z:
        for n in z.namelist():
            p = n.split("/")
            if len(p) >= 4 and p[1] in dos and SEANCE_AN in p[3]:
                uids.add(p[2])
    for uid in sorted(uids):
        dest = TEXTES / f"{uid}.html"
        if dest.exists():
            continue
        _telecharger(URL_TEXTE.format(uid=uid), dest)
        time.sleep(1)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sous = ap.add_subparsers(dest="commande", required=True)
    sous.add_parser("collecter")
    p = sous.add_parser("produire")
    p.add_argument("--sortie", type=Path, default=SORTIE)
    a = ap.parse_args(argv)
    if a.commande == "collecter":
        return collecter()
    produire(a.sortie)
    return 0


if __name__ == "__main__":
    sys.exit(main())
