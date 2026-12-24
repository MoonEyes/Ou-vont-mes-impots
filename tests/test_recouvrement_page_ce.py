"""Page de la Commission européenne non obtenue ou méconnaissable (issue #14) : l'entrepôt ne remplace pas la copie
déjà collectée, et sans copie l'échec est noté au journal, ce qui dispense l'essai des citations de la relire.
Réponses inventées, sans réseau ni entrepôt."""
import io
import json
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "tests"))
import passage_statuts  # noqa: E402
import recouvrement  # noqa: E402
import tout  # noqa: E402

PAGE = "data/lake/recouvrement/recouvrement_ce_ecart_tva/vat_gap_en.html"
ANCIENNE = "ancienne page"
CITATION = next(e["citation"] for e in recouvrement.ESTIMATIONS if e["document"].endswith(".html"))
REPONSES = {  # nom : (statut HTTP, corps) ; None : délai dépassé
    "403": (403, "<!DOCTYPE html><p>Forbidden</p>"),
    "404": (404, "<!DOCTYPE html><p>Not found</p>"),
    "503": (503, "<!DOCTYPE html><p>Service unavailable</p>"),
    "delai": None,
    "verification_200": (200, "<!DOCTYPE html><title>Just a moment...</title><p>Verifying you are human.</p>"),
    "verification_202": (202, "<!DOCTYPE html><p>challenge</p>"),
    "contenu_change": (200, "<!DOCTYPE html><h1>VAT gap</h1><p>This page has moved.</p>"),
}


def amont(tmp_path, monkeypatch, reponse):
    """Entrepôt de tmp_path réduit à la page de la Commission ; `requests.get` rend la réponse inventée."""
    entrees = tmp_path / "entrees.json"
    entrees.write_text(json.dumps({"etapes": {"recouvrement": {"sources": {"recouvrement_ce_ecart_tva": [PAGE]}}},
                                   "urls": {PAGE: "https://exemple.invalid/vat"}}), encoding="utf-8")

    def get(url, **kw):
        if reponse is None:
            raise requests.ReadTimeout("Read timed out.")
        r = requests.Response()
        r.status_code, r.raw, r.url = reponse[0], io.BytesIO(reponse[1].encode()), url
        return r

    monkeypatch.setattr(tout, "ROOT", tmp_path)
    monkeypatch.setattr(tout, "LAKE", tmp_path / "data" / "lake")
    monkeypatch.setattr(tout, "ETAT_DIR", tmp_path / "data" / "lake" / "_cache" / "tout")
    monkeypatch.setattr(tout, "ENTREES", entrees)
    monkeypatch.setattr(tout.time, "sleep", lambda s: None)
    monkeypatch.setattr(requests, "get", get)
    return ["entrepot", "--etapes", "recouvrement", "--rafraichir"]


@pytest.mark.parametrize("copie", [True, False], ids=["avec_copie", "sans_copie"])
@pytest.mark.parametrize("cas", REPONSES)
def test_page_non_obtenue(tmp_path, monkeypatch, cas, copie):
    page = tmp_path / PAGE
    if copie:
        page.parent.mkdir(parents=True)
        page.write_text(ANCIENNE, encoding="utf-8")
    assert tout.main(amont(tmp_path, monkeypatch, REPONSES[cas])) == 0
    # ni écrasée, ni créée à partir d'une réponse qui n'est pas la page
    assert (page.read_text(encoding="utf-8") if page.exists() else None) == (ANCIENNE if copie else None)
    assert not list(tmp_path.rglob("*.part"))
    # le rapport de passage le nomme ; une étape non produite dispense alors de relire la page absente
    r = {"etape": "recouvrement", "statut": "conserve", "motif": "entrée absente", "sources_inaccessibles": []}
    tout.nommer_refus(tout.PAR_ID["recouvrement"], r)
    journal = tmp_path / "journal.json"
    journal.write_text(json.dumps({"etapes": [r]}), encoding="utf-8")
    assert passage_statuts.page_refusee(journal, "recouvrement", "vat_gap_en.html")


def test_la_page_qui_porte_la_citation_remplace_la_copie(tmp_path, monkeypatch):
    page = tmp_path / PAGE
    page.parent.mkdir(parents=True)
    page.write_text(ANCIENNE, encoding="utf-8")
    nouvelle = f"<!DOCTYPE html><p>{CITATION}</p>"
    assert tout.main(amont(tmp_path, monkeypatch, (200, nouvelle))) == 0
    assert page.read_text(encoding="utf-8") == nouvelle
