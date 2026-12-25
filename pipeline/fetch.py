"""Telecharge les donnees brutes (pattern git scraping).

Chaque source est ecrite dans data/raw/<id>.json, avec son schema declare
dans data/raw/<id>.schema.json (sert a detecter les changements de schema).
Aucune ecriture si le telechargement echoue : le job s'arrete en erreur.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
CONFIG = json.loads((Path(__file__).parent / "sources.json").read_text(encoding="utf-8"))
HEADERS = {"User-Agent": "ou-vont-mes-impots/0.1 (projet citoyen open source)"}


def _integrite():
    """collecte/integrite.py, charge par son chemin (pas de collecte/ dans sys.path ici)."""
    import importlib.util
    mod = sys.modules.get("integrite")
    if mod is None:
        spec = importlib.util.spec_from_file_location("integrite", ROOT / "collecte" / "integrite.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # publié seulement une fois chargé : les fils de `tout.py entrepot` ne voient jamais un module à moitié vide
        mod = sys.modules.setdefault("integrite", mod)
    return mod


def remplacer_si_valide(tmp: Path, dest: Path, *, nom: str | Path | None = None,
                        octets_attendus: int | None = None) -> None:
    """Pour les pipelines qui telechargent eux-memes : controle d'integrite du temporaire, puis renommage
    atomique ; invalide -> temporaire supprime, version deja presente conservee, IntegriteInvalide levee."""
    _integrite().remplacer_si_valide(tmp, dest, nom=nom, octets_attendus=octets_attendus)


def octets_annonces(r) -> int | None:
    """Taille annoncee par Content-Length quand le corps n'est pas compresse en transit (sinon None)."""
    cl = r.headers.get("Content-Length", "")
    return int(cl) if cl.isdigit() and not r.headers.get("Content-Encoding") else None


ATTENTE_MAX_429_S = 300  # au-dela, on n'attend pas : le refus est note et le passage suivant reprend


def delai_demande(r) -> int | None:
    """Secondes demandees par Retry-After (nombre ou date HTTP, comptee depuis l'horloge du serveur quand il la donne).
    None si l'en-tete est absent ou illisible."""
    valeur = r.headers.get("Retry-After", "").strip()
    if valeur.isascii() and valeur.isdigit():
        return int(valeur)

    def date(texte: str) -> datetime | None:
        try:
            d = parsedate_to_datetime(texte)
        except (TypeError, ValueError):
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

    quand = date(valeur)
    if quand is None:
        return None
    maintenant = date(r.headers.get("Date", "")) or datetime.now(timezone.utc)
    return max(0, math.ceil((quand - maintenant).total_seconds()))


def get(url: str, params: dict | None = None, tries: int = 5, *, controle: str | None = None) -> requests.Response:
    """GET avec reprises espacees (les API publiques coupent parfois) et controle d'integrite.

    Une reponse n'est acceptee que si son corps a la taille annoncee par Content-Length (hors
    compression) et, si `controle` donne un format ("json", "csv", "pdf", "zip"...), si elle est
    complete pour ce format (collecte/integrite.py). Sinon nouvel essai, puis echec explicite :
    rien n'est ecrit par l'appelant. 401/403 : arret immediat. 429 : nouvel essai seulement apres le delai demande
    par Retry-After ; sans delai, ou au-dela de ATTENTE_MAX_429_S, arret immediat. Jamais de contournement."""
    integrite = _integrite()
    error = None
    for attempt in range(1, tries + 1):
        wait = min(2 ** attempt, 60)
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=120)
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError,
                requests.exceptions.ContentDecodingError) as exc:
            error = exc
        else:
            if r.status_code in (401, 403):
                raise SystemExit(f"{url} -> HTTP {r.status_code} : acces refuse, aucun contournement")
            if r.status_code < 400:
                attendu = r.headers.get("Content-Length", "")
                try:
                    if attendu.isdigit() and not r.headers.get("Content-Encoding") and len(r.content) != int(attendu):
                        raise integrite.IntegriteInvalide(
                            f"transfert tronque ({len(r.content)} octets sur {attendu} annonces)")
                    if controle:
                        integrite.verifier_octets(r.content, f"reponse.{controle.lstrip('.')}")
                    return r
                except integrite.IntegriteInvalide as exc:
                    error = f"reponse incomplete ou invalide : {exc}"
            elif r.status_code != 429 and r.status_code < 500:
                # Erreur client (requete invalide) : inutile de reessayer.
                raise SystemExit(f"{url} -> HTTP {r.status_code} : {r.text[:300]}")
            else:
                error = f"HTTP {r.status_code}"
                if r.status_code == 429:
                    delai = delai_demande(r)
                    if delai is None or delai > ATTENTE_MAX_429_S:
                        motif = "sans delai donne" if delai is None else f"delai demande {delai} s, trop long"
                        raise SystemExit(f"{url} -> HTTP 429 : {motif}, aucun nouvel essai")
                    wait = max(delai, wait)
        if attempt < tries:
            print(f"  tentative {attempt} echouee ({error}), nouvel essai dans {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit(f"{url} injoignable ou incomplet apres {tries} tentatives : {error}")


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Tri des cles et indentation : diffs git lisibles et stables.
    # Ecriture dans un temporaire puis renommage atomique : jamais de fichier a moitie ecrit.
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def fetch_ods(src: dict) -> None:
    base = f"{CONFIG['ods_base']}/{src['dataset']}"
    meta = get(base, controle="json").json()
    fields = {f["name"]: f["type"] for f in meta["fields"]}
    wanted = [f.strip("`") for f in src["select"].split(",")]
    missing = [f for f in wanted if f not in fields]
    if missing:
        raise SystemExit(f"[{src['id']}] champs disparus a la source : {missing}")

    where = src.get("where")
    if src.get("latest_of"):
        col = src["latest_of"]
        groups = get(f"{base}/records", {"select": col, "group_by": col, "order_by": f"{col} desc", "limit": 1},
                     controle="json").json()
        latest = groups["results"][0][col]
        where = where.format(latest=latest)
        print(f"  {src['id']} : dernier {col} = {latest}")

    params = {"select": src["select"]}
    if where:
        params["where"] = where
    rows = get(f"{base}/exports/json", params, controle="json").json()
    if not rows:
        raise SystemExit(f"[{src['id']}] export vide")
    # Ordre deterministe : un diff git n'apparait que si les donnees changent vraiment.
    rows.sort(key=lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False))

    write_json(RAW / f"{src['id']}.json", rows)
    write_json(RAW / f"{src['id']}.schema.json", {
        "source": f"data.economie.gouv.fr/{src['dataset']}",
        "modified": meta["metas"]["default"].get("modified"),
        "fields": {k: fields[k] for k in wanted},
    })
    print(f"  {src['id']} : {len(rows)} lignes")


def decode_csv(contenu: bytes) -> str:
    """Les pieces jointes publiees melangent UTF-8 (avec ou sans BOM) et UTF-16."""
    if contenu[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return contenu.decode("utf-16")
    return contenu.decode("utf-8-sig")


def fetch_ods_attachment(src: dict) -> None:
    """Piece jointe CSV d'un jeu Opendatasoft (annexes PLRG, series SMB), convertie en lignes JSON."""
    base = f"{CONFIG['ods_base']}/{src['dataset']}"
    meta = get(base, controle="json").json()
    texte = decode_csv(get(f"{base}/attachments/{src['piece_jointe']}", controle="csv").content)
    lecteur = csv.DictReader(io.StringIO(texte.replace("\r\n", "\n")), delimiter=";")
    colonnes = [c.strip() for c in (lecteur.fieldnames or [])]
    manquantes = [c for c in src["colonnes"] if c not in colonnes]
    if manquantes:
        raise SystemExit(f"[{src['id']}] colonnes disparues dans la piece jointe : {manquantes}")
    rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in lecteur]
    rows = [r for r in rows if any(r.values())]
    if not rows:
        raise SystemExit(f"[{src['id']}] piece jointe vide")
    rows.sort(key=lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False))
    write_json(RAW / f"{src['id']}.json", rows)
    write_json(RAW / f"{src['id']}.schema.json", {
        "source": f"data.economie.gouv.fr/{src['dataset']}/attachments/{src['piece_jointe']}",
        "modified": meta["metas"]["default"].get("modified"),
        "fields": {c: "csv" for c in colonnes},
    })
    print(f"  {src['id']} : {len(rows)} lignes")


def fetch_eurostat(src: dict) -> None:
    data = get(f"{CONFIG['eurostat_base']}/{src['dataset']}", src["params"], controle="json").json()
    if not data.get("value"):
        raise SystemExit(f"[{src['id']}] reponse Eurostat vide")
    dims = data["id"]
    write_json(RAW / f"{src['id']}.json", data)
    write_json(RAW / f"{src['id']}.schema.json", {
        "source": f"eurostat/{src['dataset']}",
        "modified": data.get("updated"),
        "fields": {d: "dimension" for d in dims},
    })
    print(f"  {src['id']} : {len(data['value'])} valeurs")


def main() -> None:
    only = set(sys.argv[1:])
    for src in CONFIG["ods"]:
        if not only or src["id"] in only:
            fetch_ods(src)
    for src in CONFIG.get("ods_pieces_jointes", []):
        if not only or src["id"] in only:
            fetch_ods_attachment(src)
    for src in CONFIG["eurostat"]:
        if not only or src["id"] in only:
            fetch_eurostat(src)


if __name__ == "__main__":
    main()
