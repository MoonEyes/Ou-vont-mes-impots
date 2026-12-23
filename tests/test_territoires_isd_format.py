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


def test_la_reproductibilite_saute_une_etape_au_code_incomplet(monkeypatch, tmp_path):
    """pytest tourne sur l'entrepôt après la mise à jour : un fichier au nouveau format ne doit pas bloquer tout."""
    import subprocess

    import test_territoires as T

    monkeypatch.setattr(T.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3, "", ""))
    with pytest.raises(pytest.skip.Exception):
        T.test_produire_deux_fois_donne_les_memes_octets(tmp_path)
    monkeypatch.setattr(T.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "erreur"))
    with pytest.raises(AssertionError):
        T.test_produire_deux_fois_donne_les_memes_octets(tmp_path)
