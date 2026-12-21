"""Union européenne : tant que la résolution des noms et des SIREN est incomplète, `ue produire` n'écrit rien et sort
avec le code 3 ; l'étape `ue` de pipeline/tout.py garde alors la dernière version publiée. Refs #3 (run 50727592998 :
2417 noms résolus par passage, 9292 restants, bénéficiaires nommés 5905 contre 10314 publiés)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import tout  # noqa: E402
import ue  # noqa: E402


def test_produire_refuse_d_ecrire_sur_un_cache_incomplet(monkeypatch):
    ecrit = []
    monkeypatch.setattr(ue, "restants_resolution", lambda: 9292)
    monkeypatch.setattr(ue, "produire", lambda: ecrit.append(1))
    with pytest.raises(SystemExit) as e:
        ue.main(["produire"])
    assert e.value.code == ue.CODE_INCOMPLET == 3
    assert ecrit == []


def test_produire_ecrit_quand_la_resolution_est_complete(monkeypatch):
    ecrit = []
    monkeypatch.setattr(ue, "restants_resolution", lambda: 0)
    monkeypatch.setattr(ue, "produire", lambda: ecrit.append(1))
    ue.main(["produire"])
    assert ecrit == [1]


def test_restants_resolution_compte_noms_et_siren(monkeypatch):
    monkeypatch.setattr(ue, "noms_non_resolus", lambda: 7)
    monkeypatch.setattr(ue, "siren_non_resolus", lambda: 5)
    assert ue.restants_resolution() == 12


def test_etape_ue_declare_le_code_incomplet():
    e = next(x for x in tout.ETAPES if x.id == "ue")
    assert e.code_incomplet == ue.CODE_INCOMPLET and e.a_relancer is None


def test_orchestrateur_garde_la_version_publiee_sans_relancer(monkeypatch):
    appels = []

    def faux(cmd, duree_max_s, prefixe, trace=None):
        appels.append(cmd)
        return tout.Resultat(3, 1.0, fin=["noms Kohesio : 2417 résolus, 9292 restants"])

    monkeypatch.setattr(tout, "executer", faux)
    e = tout.Etape("x", "x", (), (), produire=(("pipeline/x.py", "produire"),), code_incomplet=3)
    r = tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 10 ** 6, None)
    assert r["statut"] == "conserve" and "incomplète" in r["motif"] and "publiée conservée" in r["motif"]
    assert len(appels) == 1                                    # pas de relance en boucle sans progrès


def test_autre_code_non_nul_reste_un_echec(monkeypatch):
    monkeypatch.setattr(tout, "executer", lambda *a, **k: tout.Resultat(1, 1.0, fin=["boum"]))
    e = tout.Etape("x", "x", (), (), produire=(("pipeline/x.py", "produire"),), code_incomplet=3)
    r = tout.lancer_etape(e, argparse.Namespace(sans_reseau=False), time.monotonic() + 10 ** 6, None)
    assert r["statut"] == "echec"
