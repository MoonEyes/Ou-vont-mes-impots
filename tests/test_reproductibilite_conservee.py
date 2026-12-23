"""Le test de reproductibilité saute une étape qui sort avec SON code « entrée incomplète » (version publiée gardée
par pipeline/tout.py), et aucun autre code (issue #3)."""
import test_reproductibilite as R


def test_seul_le_code_incomplet_de_l_etape_est_admis():
    assert R.etape_conservee(["pipeline/secu.py", "produire"], 3)
    assert not R.etape_conservee(["pipeline/secu.py", "produire"], 1)
    assert not R.etape_conservee(["pipeline/secu.py", "produire"], 0)
    assert not R.etape_conservee(["pipeline/niches.py", "produire"], 3)   # étape sans code incomplet
    assert not R.etape_conservee(["pipeline/local.py", "decisions"], 3)   # 3 y veut dire « à relancer »
