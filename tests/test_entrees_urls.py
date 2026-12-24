"""Adresses de pipeline/entrees_lac.json : un permalien partout où il existe (une adresse datée meurt à la
republication : DECP, 24/12)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import tout  # noqa: E402


def test_aucune_adresse_datee_de_data_gouv():
    urls = json.loads(tout.ENTREES.read_text(encoding="utf-8"))["urls"]
    assert [c for c, u in urls.items() if u.startswith(tout.ADRESSE_DATEE)] == []


def test_inventorier_ne_remet_pas_d_adresse_datee():
    stable, datee = tout.PERMALIEN + "abc", tout.ADRESSE_DATEE + "resources/x/20261117-051110/x.parquet"
    assert tout.url_stable(datee, stable) == stable
    assert tout.url_stable(stable, datee) == stable
    assert tout.url_stable("https://exemple.fr/a", stable) == "https://exemple.fr/a"


def test_un_fichier_jamais_obtenu_est_une_entree_absente_pour_duckdb():
    ligne = ('_duckdb.IOException: IO Error: No files found that match the pattern '
             '"/depot/data/lake/_restreint/beneficiaires/benef_decp/decp_11cea8e8.parquet"')
    assert tout.FIN_ENTREE_ABSENTE.search(ligne)


def test_credits_plf_2021_et_2022_ont_une_adresse():
    """Sans adresse, `tout.py entrepot` ne les obtient pas (« aucune URL relevée ») : pouvoirs_publics en dépend."""
    d = json.loads(tout.ENTREES.read_text(encoding="utf-8"))
    chemins = [c for v in d["etapes"]["pouvoirs_publics"]["sources"].values() for c in v if "/PLF_202" in c]
    assert chemins and all(c in d["urls"] for c in chemins)
