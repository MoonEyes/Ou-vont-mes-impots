"""Jeu DREES « indicateurs financiers » sans les colonnes par département (vu le 23/12/2026) : la version publiée de
`territoires` est gardée et le passage n'est pas en échec (issue #3). Données fictives."""
import json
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


# --- Reprise des valeurs publiées quand le jeu n'a plus ni département ni valeur (issue #14) ------------------------

HAB, BENEF = "Indicateur fictif par habitant", "Indicateur fictif par bénéficiaire"


def publier(dossier, date="2026-01-15"):
    """Version publiée fictive : un département, deux indicateurs, deux années."""
    dossier.mkdir()
    index = {"departements": [{"code": "01"}], "sources": {"drees_isd": {"collecte_le": date}},
             "couverture": {"aide_sociale": {"isd_indicateurs": {
                 "a_hab": {"code_isd": "FI01", "libelle": HAB}, "b_benef": {"code_isd": "FI02", "libelle": BENEF}}}}}
    dep = {"aide_sociale": {"collectivites": [{"code": "01", "isd": {
        "a_hab": {"2023": 12.5, "2024": None}, "b_benef": {"2023": 100.0, "2024": 110.0}}}]}}
    (dossier / "index.json").write_text(json.dumps(index), encoding="utf-8")
    (dossier / "01.json").write_text(json.dumps(dep), encoding="utf-8")


def sans_valeurs(annees=("2023", "2024"), libelles=(HAB, BENEF)):
    """Même forme que le jeu vu le 23/12/2026 : cinq colonnes, ni département ni valeur."""
    return pd.DataFrame([{"annee": a, "libelle_indicateur": x, "source": "x", "code_isd": "FI99",
                          "libelle_isd": "FI99-" + x} for x in libelles for a in annees],
                        columns=["annee", "libelle_indicateur", "source", "code_isd", "libelle_isd"])


@pytest.fixture
def fichiers(tmp_path, monkeypatch):
    f = tmp_path / "isd.parquet"
    monkeypatch.setattr(territoires, "ISD_PARQUET", f)
    monkeypatch.setattr(territoires, "SORTIE_DEFAUT", tmp_path / "publie")
    return f, tmp_path / "publie"


def test_jeu_sans_valeurs_reprend_la_version_publiee_avec_sa_date(fichiers, capsys):
    f, publie = fichiers
    publier(publie)
    sans_valeurs().to_parquet(f)
    isd, libelles, reprise_du = territoires.lire_isd()
    assert isd["01"] == {"a_hab": {"2023": 12.5, "2024": None}, "b_benef": {"2023": 100.0, "2024": 110.0}}
    assert libelles["a_hab"] == {"code_isd": "FI01", "libelle": HAB}
    assert reprise_du == "2026-01-15"
    assert capsys.readouterr().out.startswith(tout.GARDE)


@pytest.mark.parametrize("cas", ["vide", "tronque", "indicateur_manquant", "colonne_en_moins",
                                 "colonne_en_plus", "illisible", "rien_de_publie", "publie_sans_date"])
def test_toute_autre_forme_reste_en_code_incomplet(fichiers, cas):
    f, publie = fichiers
    if cas != "rien_de_publie":
        publier(publie, date=None if cas == "publie_sans_date" else "2026-01-15")
    cadre = {"vide": sans_valeurs().iloc[:0], "tronque": sans_valeurs().iloc[:3],
             "indicateur_manquant": sans_valeurs(libelles=(HAB,)),
             "colonne_en_moins": sans_valeurs().drop(columns="source"),
             "colonne_en_plus": sans_valeurs().assign(dep="01")}.get(cas, sans_valeurs())
    cadre.to_parquet(f)
    if cas == "illisible":
        f.write_bytes(f.read_bytes()[:40])
    with pytest.raises(SystemExit) as e:
        territoires.lire_isd()
    assert e.value.code == 3


def test_un_format_lisible_fait_foi(fichiers, capsys):
    f, publie = fichiers
    publier(publie)
    pd.DataFrame([{"code_dep": "01", "id_indicateur": "a_hab", "code_isd": "FI01", "libelle_indicateur": HAB,
                   "annee": "2025", "value": 13.0}]).to_parquet(f)
    isd, _libelles, reprise_du = territoires.lire_isd()
    assert isd["01"] == {"a_hab": {"2025": 13.0}} and reprise_du is None
    assert tout.GARDE not in capsys.readouterr().out
