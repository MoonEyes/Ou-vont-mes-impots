"""Fichier DREES des comptes de la protection sociale sans la colonne `regime_nom` (vu le 23/12/2026) : la version
publiée de `secu` est gardée et le passage n'est pas en échec (issue #3). Tableau fictif."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
pd = pytest.importorskip("pandas")
import secu  # noqa: E402
import tout  # noqa: E402


def test_colonne_regime_disparue_sort_en_code_incomplet(monkeypatch, capsys):
    nouveau = pd.DataFrame([{"annee": "2024", "ps_niveau": "1", "ps_code": "E11-1", "ps_lib": "Santé",
                             "si_niveau": "1", "si_code": "S12", "si_nom": "Fictif", "val": 1.0}])
    monkeypatch.setattr(pd, "read_parquet", lambda *a, **k: nouveau)
    monkeypatch.setattr(secu, "chemin", lambda cle: Path("fictif.parquet"))
    with pytest.raises(SystemExit) as e:
        secu.lignes_cps()
    assert e.value.code == tout.PAR_ID["secu"].code_incomplet == 3
    assert "regime_nom" in capsys.readouterr().out
