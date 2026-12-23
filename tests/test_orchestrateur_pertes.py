"""Une étape qui perdrait des lignes garde sa version publiée (issue #3) : les autres axes sont publiés et le
passage le signale. Fichiers fictifs, aucun réseau ; la garde globale (pipeline/garde_lignes.py) n'est pas modifiée."""
import argparse
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import garde_lignes  # noqa: E402
import tout  # noqa: E402


@pytest.fixture
def depot(tmp_path, monkeypatch):
    (tmp_path / "site" / "data" / "axe").mkdir(parents=True)
    (tmp_path / "site" / "data" / "axe" / "a.json").write_text("[1, 2, 3, 4]", encoding="utf-8")
    (tmp_path / "site" / "data" / "axe" / "b.json").write_text("[1, 2]", encoding="utf-8")
    monkeypatch.setattr(tout, "ROOT", tmp_path)
    monkeypatch.setattr(garde_lignes, "AUTORISATIONS", tmp_path / "pertes.json")
    return tmp_path


def lancer(depot, code: str, statut_code: int = 0) -> dict:
    script = f"from pathlib import Path\nP = Path('site/data/axe')\n{code}\nraise SystemExit({statut_code})"
    e = tout.Etape("axe", "Axe fictif", (), ("site/data/axe",), produire=(("-c", script),), duree_estimee_s=1)
    return tout.lancer_etape(e, argparse.Namespace(sans_reseau=True), time.monotonic() + 600, None)


def contenu(depot) -> dict:
    return {f.name: f.read_text(encoding="utf-8") for f in (depot / "site" / "data" / "axe").iterdir()}


PUBLIE = {"a.json": "[1, 2, 3, 4]", "b.json": "[1, 2]"}


@pytest.mark.parametrize("code", [
    "(P / 'a.json').write_text('[1, 2, 3]')",                                    # lecture à moitié
    "(P / 'b.json').unlink()",                                                   # fichier disparu
    "(P / 'a.json').write_text('pas du json')",                                  # fichier illisible
    "(P / 'a.json').write_text('[1]'); (P / 'c.json').write_text('[1]')",        # perte mal compensée
])
def test_perte_garde_la_version_publiee_et_le_dit(depot, code, capsys):
    r = lancer(depot, code)
    assert r["statut"] == "conserve"
    assert "perte" in r["motif"] and "dernière version publiée conservée" in r["motif"]
    assert contenu(depot) == PUBLIE
    assert "::warning::" in capsys.readouterr().out


def test_sans_perte_l_etape_est_produite(depot):
    r = lancer(depot, "(P / 'a.json').write_text('[5, 6, 7, 8, 9]')")
    assert r["statut"] == "produit" and r["motif"] is None
    assert contenu(depot)["a.json"] == "[5, 6, 7, 8, 9]"


def _exception(depot, nombre: int):
    (depot / "pertes.json").write_text(json.dumps({"exceptions_exactes": [
        {"axe": "axe", "motif": "fictif", "preuve": "fictive", "jusqu_au": "2999-01-01",
         "fichiers": {"site/data/axe/a.json": nombre}}]}), encoding="utf-8")


def test_perte_admise_exactement_est_publiee(depot):
    _exception(depot, 1)
    assert lancer(depot, "(P / 'a.json').write_text('[1, 2, 3]')")["statut"] == "produit"
    assert contenu(depot)["a.json"] == "[1, 2, 3]"


def test_perte_differente_de_l_exception_est_conservee(depot):
    _exception(depot, 1)
    assert lancer(depot, "(P / 'a.json').write_text('[1, 2]')")["statut"] == "conserve"
    assert contenu(depot) == PUBLIE


def test_une_erreur_de_code_reste_un_echec(depot):
    r = lancer(depot, "(P / 'a.json').write_text('[]')", statut_code=1)
    assert r["statut"] == "echec"
    assert contenu(depot) == PUBLIE
