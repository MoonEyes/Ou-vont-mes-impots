"""Fichier des impayés Urssaf non exploitable (plusieurs lignes par mois, vu au passage du 21/12) : la version publiée
est gardée et le passage n'est pas en échec (issue #3). Lignes fictives."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import recouvrement  # noqa: E402
import tout  # noqa: E402

LIGNE = {"dernier_jour_du_mois": "2026-01-31", "taux_impayes_fin_mois": "1", "taux_impayes_fin_mois_suivant": "1",
         "taux_impayes_echeance_90_jours": "1"}


def test_mois_en_double_sort_en_code_incomplet(capsys):
    with pytest.raises(SystemExit) as e:
        recouvrement._series_taux([LIGNE, LIGNE])
    assert e.value.code == tout.PAR_ID["recouvrement"].code_incomplet == 3
    assert "mois en double" in capsys.readouterr().out
