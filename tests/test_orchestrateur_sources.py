"""Source absente ou en panne : l'étape est « conservée », pas en échec (issue #3). Messages réels du passage du
21/12/2026. Aucun réseau."""
import argparse
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import tout  # noqa: E402

PANNES = [
    ("produire", "sources absentes de /home/runner/work/x/x/data/lake/fonction_publique : ['fp_insee_ip2094.xlsx']"),
    ("produire", "source absente de l'entrepôt : numerique_panorama_projets (python collecte/collecte.py x)"),
    ("collecter", "FileNotFoundError: data/lake/sante/sante_finess_et_gel/*.csv absent : lancer `collecter`"),
    ("collecter", "RuntimeError: plan du site ccomptes.fr indisponible (non contourné)"),
]


def lancer(phase: str, message: str) -> dict:
    echoue = ("-c", f"raise SystemExit({message!r})")
    e = tout.Etape("x", "Étape fictive", (), ("site/data/inexistant_essai",),
                   collecter=(echoue,) if phase == "collecter" else (),
                   produire=(("-c", "pass"),) if phase == "collecter" else (echoue,), duree_estimee_s=1)
    return tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 600, None)


@pytest.mark.parametrize("phase,message", PANNES)
def test_source_absente_ou_en_panne_n_est_pas_un_echec(phase, message):
    r = lancer(phase, message)
    assert r["statut"] == "conserve" and "dernière version publiée conservée" in r["motif"]
    if phase == "collecter":   # la production ne tourne pas sur un cache qui peut manquer (chiffres à zéro)
        assert len(r["commandes"]) == 1


@pytest.mark.parametrize("phase", ["collecter", "produire"])
def test_une_erreur_de_code_reste_un_echec(phase):
    assert lancer(phase, "KeyError: 'colonne'")["statut"] == "echec"


@pytest.mark.parametrize("phase,avant", [
    ("collecter", "ccomptes.fr indisponible (non contourné)"),
    ("collecter", "FileNotFoundError: data/lake/x.csv absent (repli)"),
    ("collecter", "sources absentes de /x/data/lake/y : ['z']"),
    ("produire", "ccomptes.fr indisponible (non contourné)"),
    ("produire", "source absente de l'entrepôt : x"),
])
def test_un_avertissement_avant_une_erreur_de_code_reste_un_echec(phase, avant):
    message = avant + "\nKeyError: 'colonne'"
    assert lancer(phase, message)["statut"] == "echec"


def test_fichier_introuvable_hors_entrepot_a_la_collecte_reste_un_echec():
    message = "FileNotFoundError: [Errno 2] No such file or directory: 'pipeline/donnees_ref/x.json'"
    assert lancer("collecter", message)["statut"] == "echec"
