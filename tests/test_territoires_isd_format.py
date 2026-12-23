"""Jeu DREES « indicateurs financiers » sans les colonnes par département (vu le 23/12/2026) : la version publiée de
`territoires` est gardée et le passage n'est pas en échec (issue #3). Données fictives."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")
import territoires  # noqa: E402
import tout  # noqa: E402


def test_colonnes_disparues_sortent_en_code_incomplet(tmp_path, monkeypatch, capsys):
    f = tmp_path / "isd.parquet"
    pd.DataFrame([{"annee": "2024", "libelle_indicateur": "x", "source": "x", "code_isd": "x",
                   "libelle_isd": "x"}]).to_parquet(f)
    monkeypatch.setattr(territoires, "ISD_PARQUET", f)
    with pytest.raises(SystemExit) as e:
        territoires.lire_isd()
    assert e.value.code == tout.PAR_ID["territoires"].code_incomplet == 3
    assert "code_dep" in capsys.readouterr().out
