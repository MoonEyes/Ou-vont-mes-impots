"""Workflow de mise à jour : un refus de « Valider » laisse un résumé sans aucune donnée, que « publier » ne prend pas."""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
JOBS = yaml.safe_load((WORKFLOWS / "data.yml").read_text(encoding="utf-8"))["jobs"]
PRODUIRE = JOBS["produire"]["steps"]
SCRIPT = ROOT / ".github" / "scripts" / "resume_refus.py"
spec = importlib.util.spec_from_file_location("resume_refus", SCRIPT)
resume = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resume)
REFUS = next(s for s in PRODUIRE if s.get("id") == "refus")


def _envois():
    return [s for s in PRODUIRE if s.get("uses", "").startswith("actions/upload-artifact@")]


def _publier_ne_prend_que_les_donnees(steps: list[dict]) -> None:
    """Seules actions admises : checkout et download-artifact du seul artifact « donnees » (ni « tous », ni motif,
    ni identifiant), et aucun téléchargement par une commande."""
    for s in steps:
        if "uses" in s:
            action = s["uses"].split("@")[0]
            assert action in ("actions/checkout", "actions/download-artifact"), action
            if action == "actions/download-artifact":
                assert s.get("with") == {"name": "donnees", "path": "${{ runner.temp }}/donnees"}, s.get("with")
        for interdit in ("gh run download", "gh api", "artifact", "/zip"):
            assert interdit not in s.get("run", ""), interdit


def test_publier_ne_peut_pas_prendre_les_donnees_refusees():
    _publier_ne_prend_que_les_donnees(JOBS["publier"]["steps"])
    assert any(s.get("uses", "").startswith("actions/download-artifact@") for s in JOBS["publier"]["steps"])


@pytest.mark.parametrize("avec", [
    None,                                                  # sans « name » : tous les artifacts
    {"pattern": "donnees*"},
    {"pattern": "*", "merge-multiple": True},
    {"name": "refus-noms-seulement"},
    {"artifact-ids": "12"},
])
def test_un_telechargement_qui_prendrait_les_refusees_est_detecte(avec):
    etape = {"uses": "actions/download-artifact@0"} | ({"with": avec} if avec else {})
    with pytest.raises(AssertionError):
        _publier_ne_prend_que_les_donnees([etape])


def test_aucun_autre_job_ni_workflow_ne_telecharge_d_artifact():
    for f in WORKFLOWS.glob("*.yml"):
        for nom, job in yaml.safe_load(f.read_text(encoding="utf-8"))["jobs"].items():
            if (f.name, nom) != ("data.yml", "publier"):
                for s in job.get("steps", []):
                    assert "download-artifact" not in s.get("uses", ""), (f.name, nom)


def test_seuls_le_resume_le_journal_et_le_correctif_valide_sont_joints():
    """Toute nouvelle pièce jointe, ou tout autre chemin, fait rougir : le dépôt est public."""
    assert {s["with"]["name"]: (s["with"]["path"].split(), s.get("if")) for s in _envois()} == {
        "journal": (["data/lake/_cache/tout/journal.json", "site/data/mise_a_jour.json", "schema_drift.md"], "always()"),
        "refus-noms-seulement": (["${{", "runner.temp", "}}/refus.txt"],
                                 "failure() && steps.refus.outcome == 'success'"),
        "donnees": (["donnees.bundle"], "steps.correctif.outputs.publiable == 'oui'"),
    }
    refus = next(s for s in _envois() if s["with"]["name"] == "refus-noms-seulement")
    assert refus["with"]["retention-days"] == 3
    assert REFUS["if"] == "failure() && steps.tests.outcome == 'failure'"
    assert len({s["uses"] for s in _envois()}) == 1 and len(_envois()[0]["uses"].split("@")[1]) == 40


def test_chaque_controle_de_valider_est_nomme():
    run = next(s for s in PRODUIRE if s.get("id") == "tests")["run"]
    assert [l.split('"')[1].removeprefix("controle=") for l in run.splitlines() if 'echo "controle=' in l] \
        == list(resume.CONTROLES)
    assert '--junitxml="$RUNNER_TEMP/essais.xml"' in run


NOM = "Zebulon-Quintefeuille"   # nom fictif injecté partout où les données peuvent en porter un


@pytest.mark.skipif(not shutil.which("bash"), reason="bash absent")
def test_le_resume_d_un_refus_ne_reprend_rien_des_donnees(tmp_path):
    depot, temp = tmp_path / "depot", tmp_path / "temp"
    temp.mkdir()
    for rel in ("site/data/a.json", "site/data/b.json", "data/processed/p.csv"):
        (depot / rel).parent.mkdir(parents=True, exist_ok=True)
        (depot / rel).write_text("1\n", encoding="utf-8")
    (depot / ".github" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, depot / ".github" / "scripts")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-qm", "t"]):
        subprocess.run(["git", *args], cwd=depot, check=True)
    (depot / "site/data/b.json").unlink()
    for rel in ("site/data/a.json", f"site/data/{NOM}.json", f"site/data/{NOM}/x.json",
                f"data/processed/_restreint/{NOM}.csv", f"data/lake/{NOM}.csv"):
        (depot / rel).parent.mkdir(parents=True, exist_ok=True)
        (depot / rel).write_text(NOM + "\n", encoding="utf-8")
    (temp / "essais.xml").write_text(
        f'<testsuites><testsuite><testcase classname="tests.test_x" name="test_nom[{NOM}]">'
        f'<failure message="{NOM}">{NOM}</failure><system-out>{NOM}</system-out></testcase>'
        f'<testcase classname="" name="tests.test_y"><error message="{NOM}"/></testcase>'
        f'<testcase classname="tests.test_x" name="test_{NOM}"><failure/></testcase>'
        '<testcase classname="tests.test_x" name="test_vert"/></testsuite></testsuites>', encoding="utf-8")
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
           "RUNNER_TEMP": str(temp), "CONTROLE": "pytest"}
    r = subprocess.run(["bash", "-e", "-c", REFUS["run"]], cwd=depot, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    texte = (temp / "refus.txt").read_text(encoding="utf-8")
    assert NOM not in texte and "_restreint" not in texte and "data/lake" not in texte
    for attendu in ("Contrôle en échec : pytest", "tests.test_x.test_nom\n", "tests.test_y", "(nom non repris)",
                    "modifié : site/data/a.json", "supprimé : site/data/b.json", "nouveaux fichiers sous site/data : 2"):
        assert attendu in texte, attendu
    assert "test_vert" not in texte
