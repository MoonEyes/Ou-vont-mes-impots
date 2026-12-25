"""La ligne d'erreur de collecte.py garde la cause (code HTTP, coupure) quelle que soit la longueur de l'adresse :
tout.py reconnaît la panne, l'étape produit sur l'ancienne copie et le dit. Un 404 reste un échec. Sans réseau."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import tout  # noqa: E402

LONGUE = "https://portail-au-nom-assez-long.example.gouv.fr/api/explore/v2.1/" + "repertoire/" * 20 + "donnees.csv"

# Le vrai collecte.main sur une source à un fichier, ancienne copie présente ; seuls le réseau et les chemins changent.
SCRIPT = f"""
import sys; sys.path.insert(0, {str(ROOT / "collecte")!r})
from pathlib import Path
import requests
import collecte as C
base, panne, url = Path(sys.argv[1]), sys.argv[2], {LONGUE!r}
C.ROOT, C.LAKE, C.MANIFEST = base, base / "data" / "lake", base / "data" / "lake" / "manifest.json"
C.time.sleep = lambda s: None
src = {{"id": "m", "type": "urls", "domaine": "etat", "titre": "T", "urls": [{{"url": url, "nom": "a.csv"}}]}}
C.charger_catalogue = lambda: {{"portails": {{}}, "sources": [src]}}

class Reponse:
    def __init__(self, code, corps=b""):
        self.status_code, self.corps, self.headers, self.text = code, corps, {{}}, "introuvable"
    def iter_content(self, n):
        if panne == "coupure_transfert":
            raise requests.exceptions.ChunkedEncodingError("x" * 300)
        yield self.corps
    def close(self): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False

class Session:
    headers = {{}}
    def get(self, u, **kw):
        if panne == "ok":
            return Reponse(200, b"a\\n1\\n")
        if panne == "coupure":
            raise requests.ConnectionError("x" * 300)
        return Reponse(200 if panne == "coupure_transfert" else int(panne))

Client = C.Client
C.Client = lambda **kw: Client(pause=0, session=Session())
sys.exit(C.main(["m"]))
"""


def lancer(tmp_path, panne):
    script = tmp_path / "collecter.py"
    script.write_text(SCRIPT, encoding="utf-8")
    cmd = (str(script), str(tmp_path), panne)
    assert tout.executer((str(script), str(tmp_path), "ok"), 120, "").code == 0
    copie = tmp_path / "data" / "lake" / "etat" / "m" / "a.csv"
    e = tout.Etape(id="essai", titre="essai", deps=(), sorties=(), collecter=(cmd,),
                   produire=(("-c", f"print(open({str(copie)!r}).read())"),), duree_estimee_s=1, duree_max_s=120)
    r = tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 3600, None)
    assert copie.read_bytes() == b"a\n1\n"
    return r


@pytest.mark.parametrize("panne, cause", [("503", "HTTP 503"), ("429", "HTTP 429"), ("coupure", "ConnectionError"),
                                          ("coupure_transfert", "ChunkedEncodingError")])
def test_panne_passagere_garde_l_ancienne_copie_et_le_dit(tmp_path, panne, cause):
    r = lancer(tmp_path, panne)
    assert r["statut"] == "produit", r["motif"]
    assert len(r["sources_inaccessibles"]) == 1 and cause in r["sources_inaccessibles"][0]["constat"]


def test_404_reste_un_echec_visible(tmp_path, capsys):
    r = lancer(tmp_path, "404")
    assert r["statut"] == "echec" and not r["sources_inaccessibles"] and "HTTP 404 sur" in capsys.readouterr().out


@pytest.mark.parametrize("panne, cause", [(503, "HTTP 503"), (None, "ConnectionError")])
def test_ted_dit_la_cause(tmp_path, monkeypatch, panne, cause):
    import requests
    sys.path.insert(0, str(ROOT / "collecte"))
    import collecte as C

    class Session:
        headers = {}

        def post(self, *a, **kw):
            if panne is None:
                raise requests.ConnectionError("x")
            return type("R", (), {"status_code": panne})()

    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError) as e:
        C.telecharger_ted(C.Client(pause=0, session=Session()), {"requete": "q", "champs": []}, tmp_path / "t")
    assert str(e.value).startswith(cause) and tout.RESEAU.search(str(e.value))


@pytest.mark.parametrize("statut", ["404", "410"])
def test_lien_mort_non_masque_par_une_panne_de_la_meme_commande(statut):
    """Deux sources en erreur, l'une en panne (503), l'autre au lien mort : l'échec reste visible."""
    lignes = [f"ERREUR   a    HTTP 503 ; injoignable apres 6 tentatives : https://x", f"ERREUR   b    HTTP {statut} sur https://y : absent",
              "0/2 sources collectees"]
    code = f"print({chr(10).join(lignes)!r}); raise SystemExit(1)"
    e = tout.Etape(id="essai", titre="essai", deps=(), sorties=(), collecter=(("-c", code),), produire=(),
                   duree_estimee_s=1, duree_max_s=120)
    r = tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 3600, None)
    assert r["statut"] == "echec", r["motif"]


@pytest.mark.parametrize("statut", ["408", "425"])
def test_code_passager_ne_fait_pas_echouer_quand_une_autre_source_est_en_panne(statut):
    lignes = ["ERREUR   a    HTTP 503 ; injoignable apres 6 tentatives : https://x", f"ERREUR   b    HTTP {statut} sur https://y : attendre",
              "0/2 sources collectees"]
    code = f"print({chr(10).join(lignes)!r}); raise SystemExit(1)"
    e = tout.Etape(id="essai", titre="essai", deps=(), sorties=(), collecter=(("-c", code),), produire=(),
                   duree_estimee_s=1, duree_max_s=120)
    r = tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 3600, None)
    assert r["statut"] == "produit", r["motif"]
