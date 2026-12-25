"""Categorie juridique d'un SIREN via l'API Recherche d'entreprises (recherche-entreprises.api.gouv.fr).

Cache disque : data/lake/_cache/recherche_entreprises.json (non versionne, comme tout data/lake/).
Pour une personne physique (entrepreneur individuel, categorie 1000), le cache ne garde QUE la
categorie : aucun nom ni prenom n'est conserve. Les appels sont espaces (limite de l'API : 7 par seconde)
et bornes en duree (`budget_s`) pour que chaque commande reste courte ; on relance pour continuer.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from pathlib import Path

import requests

from fetch import ATTENTE_MAX_429_S, delai_demande

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "lake" / "_cache" / "recherche_entreprises.json"
API = "https://recherche-entreprises.api.gouv.fr/search"
HEADERS = {"User-Agent": "ou-vont-mes-impots/0.1 (projet citoyen open source)"}
PAUSE_S = 0.2

SIREN_RE = re.compile(r"^\d{9}$")
CJ_RE = re.compile(r"^\d{4}$")


def siren_valide(s) -> bool:
    return bool(s) and bool(SIREN_RE.match(str(s)))


# Groupements sans personnalite morale composes de personnes physiques (nomenclature Insee) :
# indivision (2110), societe creee de fait (2210), societe en participation (2310, 2385).
# Leur denomination est souvent le nom des personnes : jamais publiee (audit C1).
CJ_PERSONNES_PHYSIQUES = {"2110", "2210", "2310", "2385"}


def personne_morale(cj) -> bool:
    """Categories juridiques 2xxx a 9xxx (1000 = entrepreneur individuel, 0/vide = inconnu),
    hors groupements de personnes physiques (CJ_PERSONNES_PHYSIQUES)."""
    s = str(cj) if cj else ""
    return bool(CJ_RE.match(s)) and s[0] in "23456789" and s not in CJ_PERSONNES_PHYSIQUES


def societe(cj) -> bool:
    """Société commerciale (5xxx) ou autre personne morale immatriculée au RCS (6xxx : sociétés civiles, GIE...)."""
    return personne_morale(cj) and str(cj)[0] in "56"


def nom_publiable_personne_morale(siren, cj, denomination, diffusion=None) -> str | None:
    """Dénomination d'une organisation que le filtre de noms de personnes a masquée, rétablie seulement si le
    répertoire SIRENE confirme une personne morale (décision du propriétaire du 19/11/2026, option B).

    Arguments : SIREN porté par la ligne (ou rapproché exactement par le pipeline), et, lus dans le répertoire SIRENE
    pour CE SIREN, la catégorie juridique, la dénomination de l'unité légale (denominationUniteLegale, la raison
    sociale : jamais un nom d'usage, une enseigne ni le nom de la source) et le statut de diffusion.
    Renvoie la raison sociale à publier, ou None (le nom reste masqué) :
    - SIREN invalide, catégorie qui n'est pas une personne morale (1000 entrepreneur individuel, indivision et
      groupements de personnes physiques), raison sociale absente, diffusion partielle ;
    - civilité ou domiciliation chez une personne dans la raison sociale ;
    - organisation qui n'est pas une société (association, fondation, fonds de dotation, organisme public...) dont
      la raison sociale ressemble à un nom de personne seul : règle du 18/11 (associations.denomination_nominative,
      inchangée). Les sociétés au nom de leur fondateur restent nommées, comme dans les marchés et les aides
      (règle de tests/test_noms_de_personnes.py, inchangée).
    Les textes libres (objets, intitulés) ne passent jamais par cette fonction."""
    if not siren_valide(siren) or not personne_morale(cj) or (diffusion or "O") == "P":
        return None
    rs = re.sub(r"\s+", " ", str(denomination or "")).strip()
    if not rs:
        return None
    import associations
    import local
    if local.CIVILITE_RE.search(rs) or associations.DOMICILIATION_RE.search(rs):
        return None
    if not societe(cj) and associations.denomination_nominative(rs):
        return None
    return rs


def charger_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def _fusionner(disque: dict, cache: dict) -> dict:
    """Union des deux caches. Pour un meme SIREN, l'entree en memoire l'emporte, sauf si elle est sans categorie
    juridique alors que le disque en connait une (une collecte concurrente l'a resolue entre-temps)."""
    fusion = dict(disque)
    for s, e in cache.items():
        d = disque.get(s)
        if d and d.get("cj") and not (e or {}).get("cj"):
            continue
        fusion[s] = e
    return fusion


def _sauver(cache: dict) -> None:
    """Ecriture atomique et fusionnante du cache partage (plusieurs collectes concurrentes l'utilisent).

    Sous verrou exclusif (fcntl.flock sur <cache>.lock) : relecture du fichier sur disque, fusion avec `cache`
    (rien de ce qu'une autre collecte a ecrit n'est perdu), ecriture dans un fichier temporaire propre au
    processus, puis os.replace (un lecteur voit toujours un fichier complet). `cache` est complete en place
    par les entrees venues du disque."""
    import fcntl
    import os
    import tempfile

    cible = CACHE
    cible.parent.mkdir(parents=True, exist_ok=True)
    with open(cible.with_name(cible.name + ".lock"), "a") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        try:
            try:
                disque = json.loads(cible.read_text(encoding="utf-8")) if cible.exists() else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                disque = {}
            fusion = _fusionner(disque if isinstance(disque, dict) else {}, cache)
            fd, tmp = tempfile.mkstemp(prefix=cible.name + ".", suffix=".part", dir=cible.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(json.dumps(fusion, ensure_ascii=False, sort_keys=True))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, cible)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
        finally:
            fcntl.flock(verrou, fcntl.LOCK_UN)
    cache.update(fusion)


# Refus 429 : etat partage par tous les fils et tous les appels du processus, donc pour tout le passage.
_frein = {"arret": False, "jusqua": 0.0, "creneau": 0.0}
_verrou_frein = threading.Lock()


def _freiner(secondes: float) -> None:
    with _verrou_frein:
        _frein["jusqua"] = max(_frein["jusqua"], time.monotonic() + secondes)


def _arreter(motif: str) -> None:
    with _verrou_frein:
        deja, _frein["arret"] = _frein["arret"], True
    if not deja:
        print(f"  {API} -> HTTP 429 : {motif}, plus aucune demande pendant ce passage", file=sys.stderr)


def _attendre(limite: float = float("inf")) -> bool:
    """Attend la fin du delai demande ; apres un 429, chaque depart, meme tardif, prend un creneau espace de PAUSE_S.
    False : les demandes sont arretees, ou le depart depasserait `limite` (fin du budget de l'appelant)."""
    while True:
        with _verrou_frein:
            if _frein["arret"]:
                return False
            if not _frein["jusqua"]:   # aucun 429 : l'espacement de resoudre suffit
                return True
            maintenant = time.monotonic()
            depart = max(maintenant, _frein["jusqua"], _frein["creneau"])
            if depart > limite:
                return False
            if depart - maintenant < 1e-6:
                _frein["creneau"] = depart + PAUSE_S
                return True
        time.sleep(depart - maintenant)


def _interroger(siren: str, limite: float = float("inf")) -> dict | None:
    """Renvoie l'entree de cache, ou None si l'API est injoignable ou refuse (on reessaiera plus tard).

    429 : tous les fils attendent le delai de Retry-After ; sans delai, au-dela de ATTENTE_MAX_429_S, ou au cinquieme
    refus, plus aucune demande pendant ce passage."""
    for tentative in range(5):
        if not _attendre(limite):
            return None
        try:
            r = requests.get(API, params={"q": siren, "page": 1, "per_page": 1}, headers=HEADERS, timeout=30)
        except (requests.ConnectionError, requests.Timeout):
            time.sleep(2 ** tentative)
            continue
        if r.status_code == 429:
            delai = delai_demande(r)
            if delai is None or delai > ATTENTE_MAX_429_S:
                _arreter("sans delai donne" if delai is None else f"delai demande {delai} s, trop long")
                return None
            _freiner(max(delai, 2 ** tentative))
            if tentative == 4:
                _arreter("refus repetes")
            continue
        if r.status_code >= 500:
            time.sleep(2 ** tentative)
            continue
        if r.status_code >= 400:
            return {"cj": None, "trouve": False}
        res = [x for x in r.json().get("results", []) if x.get("siren") == siren]
        if not res:
            return {"cj": None, "trouve": False}
        x = res[0]
        cj = x.get("nature_juridique")
        entree = {"cj": cj, "trouve": True}
        if personne_morale(cj):  # jamais de nom pour une personne physique
            entree["nom"] = (x.get("nom_complet") or "").strip()
        return entree
    return None


def resoudre(sirens, budget_s: float = 480, cache: dict | None = None, paralleles: int = 10) -> tuple[dict, int]:
    """Complete le cache pour les SIREN donnes (dans l'ordre fourni). Renvoie (cache, restants).

    L'API repond en 1 a 6 s : appels en parallele, mais jamais plus de 1 / PAUSE_S par seconde au total.
    """
    from concurrent.futures import ThreadPoolExecutor

    cache = charger_cache() if cache is None else cache
    a_faire = [s for s in dict.fromkeys(sirens) if siren_valide(s) and s not in cache]
    debut = time.monotonic()
    verrou = threading.Lock()
    prochain = [time.monotonic()]
    faits = [0]

    def tache(s):
        if _frein["arret"] or time.monotonic() - debut > budget_s:
            return
        with verrou:  # espacement global des appels
            attente = prochain[0] - time.monotonic()
            prochain[0] = max(prochain[0], time.monotonic()) + PAUSE_S
        if attente > 0:
            time.sleep(attente)
        entree = _interroger(s, debut + budget_s)
        if entree is not None:
            with verrou:
                cache[s] = entree
                faits[0] += 1
                if faits[0] % 300 == 0:
                    _sauver(dict(cache))
                    print(f"  {faits[0]}/{len(a_faire)} SIREN resolus", file=sys.stderr)

    with ThreadPoolExecutor(paralleles) as ex:
        list(ex.map(tache, a_faire))
    _sauver(cache)
    restants = len([s for s in a_faire if s not in cache])
    return cache, restants
