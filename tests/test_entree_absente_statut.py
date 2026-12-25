"""Une entrée absente de data/lake garde la version publiée (« conserve ») ; une erreur de code reste un « echec »."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import tout  # noqa: E402


def lancer(code: str) -> dict:
    prelude = f"import sys; sys.path.insert(0, {str(ROOT / 'pipeline')!r}); from pathlib import Path; "
    e = tout.Etape(id="essai", titre="essai", deps=(), sorties=(), collecter=(),
                   produire=(("-c", prelude + code),), duree_estimee_s=1, duree_max_s=120)
    a = argparse.Namespace(sans_reseau=True)
    return tout.lancer_etape(e, a, time.monotonic() + 3600, None)


ABSENT = "Path('/nulle/part/data/lake/x')"


@pytest.mark.parametrize("code", [
    f"import sport; sport.PDF_JOP = {ABSENT}; sport.produire()",
    f"import sport; sport.lire_xlsx({ABSENT}, ())",
    f"import sport; sport.PDF_JOP = {ABSENT}; sport.lire_pdf_jop()",
    f"import pouvoirs_publics as p; p.DOCS = {ABSENT}; p.chemin = lambda k: {ABSENT}; p.produire()",
], ids=["sport", "sport_xlsx", "sport_pdf", "pouvoirs_publics"])
def test_entree_absente_garde_la_version_publiee(code):
    r = lancer(code)
    assert r["statut"] == "conserve", r["motif"]
    assert r["motif"].startswith("entrée absente de l'entrepôt data/lake")


@pytest.mark.parametrize("code", ["import sport; sport.budget_inexistant()",
                                  "raise SystemExit('x.xlsx : colonnes absentes (format de la source changé)')",
                                  "{}['source absente']"])
def test_erreur_de_code_ou_de_format_reste_un_echec(code):
    assert lancer(code)["statut"] == "echec"
