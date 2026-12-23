"""Fichier DREES des comptes de la protection sociale sans la colonne `regime_nom` (vu le 23/12/2026) : `secu` et
`prestations`, qui le lisent, gardent leur version publiée et le passage n'est pas en échec (issue #3). Données
fictives."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")
import prestations  # noqa: E402
import secu  # noqa: E402
import tout  # noqa: E402


@pytest.fixture
def nouveau_format(tmp_path, monkeypatch):
    f = tmp_path / "secu_protection_sociale.parquet"
    pd.DataFrame([{"annee": "2024", "ps_niveau": "1", "ps_code": "E11-1", "ps_lib": "Santé", "si_niveau": "1",
                   "si_code": "S12", "si_nom": "Fictif", "val": 1.0}]).to_parquet(f)
    monkeypatch.setattr(secu, "chemin", lambda cle: f)
    monkeypatch.setattr(prestations, "chemin", lambda cle: f)


def test_secu_sort_en_code_incomplet_avant_toute_ecriture(nouveau_format, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(secu, "BRUT", tmp_path)
    for x in secu.SOURCES.values():   # les autres sources sont supposées présentes
        (tmp_path / x["fichier"]).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / x["fichier"]).touch()
    monkeypatch.setattr(secu, "verifier_documents", lambda: pytest.fail("la production a commencé"))
    with pytest.raises(SystemExit) as e:
        secu.produire()
    assert e.value.code == tout.PAR_ID["secu"].code_incomplet == 3
    assert "regime_nom" in capsys.readouterr().out


def test_prestations_sort_en_code_incomplet(nouveau_format, capsys):
    with pytest.raises(SystemExit) as e:
        prestations.lire_cps([2024])
    assert e.value.code == tout.PAR_ID["prestations"].code_incomplet == 3
    assert "regime_nom" in capsys.readouterr().out
