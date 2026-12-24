"""Workflow de mise à jour : les données refusées par « Valider » sont jointes pour diagnostic, jamais publiables."""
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
                assert s.get("with") == {"name": "donnees"}, s.get("with")
        for interdit in ("gh run download", "gh api", "artifact", "/zip"):
            assert interdit not in s.get("run", ""), interdit


def test_publier_ne_peut_pas_prendre_les_donnees_refusees():
    _publier_ne_prend_que_les_donnees(JOBS["publier"]["steps"])
    assert any(s.get("uses", "").startswith("actions/download-artifact@") for s in JOBS["publier"]["steps"])


@pytest.mark.parametrize("avec", [
    None,                                                  # sans « name » : tous les artifacts
    {"pattern": "donnees*"},
    {"pattern": "*", "merge-multiple": True},
    {"name": "donnees-refusees-NON-PUBLIABLES"},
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


def test_la_piece_jointe_refusee_est_distincte_courte_et_seulement_apres_un_refus():
    refusees = [s for s in _envois() if "steps.refus" in s.get("if", "")]
    assert len(refusees) == 1
    assert refusees[0]["with"] == {"name": "donnees-refusees-NON-PUBLIABLES", "path": "donnees-refusees.patch",
                                   "retention-days": 3}
    assert REFUS["if"] == "failure() && steps.tests.outcome == 'failure'"
    assert refusees[0]["if"] == "failure() && steps.refus.outcome == 'success'"
    donnees = [s for s in _envois() if s["with"]["name"] == "donnees"]
    assert len(donnees) == 1 and donnees[0]["if"] == "steps.correctif.outputs.publiable == 'oui'"
    assert len({s["uses"] for s in _envois()}) == 1 and len(_envois()[0]["uses"].split("@")[1]) == 40


def _depot(tmp_path: Path, essai: str) -> Path:
    for rel, texte in {
        "site/data/a.json": "1", "data/raw/r.json": "1", "data/processed/p.csv": "1", "docs/datapackage/d.json": "1",
        "tests/test_confidentialite.py": essai,
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(texte + "\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-qm", "t"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    for rel in ("site/data/a.json", "site/data/neuf.json", "data/processed/_restreint/secret.csv",
                "site/data/_restreint/secret.json", "data/lake/secret.csv"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("2\n", encoding="utf-8")
    return tmp_path


def _jouer(depot: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(["bash", "-e", "-c", REFUS["run"]], cwd=depot, env=env, capture_output=True, text=True)


@pytest.mark.skipif(not shutil.which("bash"), reason="bash absent")
def test_la_piece_jointe_ne_contient_aucune_zone_restreinte(tmp_path):
    depot = _depot(tmp_path, "def test_aucune_personne(): pass")
    r = _jouer(depot)
    assert r.returncode == 0, r.stdout + r.stderr
    patch = (depot / "donnees-refusees.patch").read_text(encoding="utf-8")
    assert "site/data/a.json" in patch and "site/data/neuf.json" in patch
    assert "_restreint" not in patch and "data/lake" not in patch


@pytest.mark.skipif(not shutil.which("bash"), reason="bash absent")
def test_rien_n_est_joint_si_la_confidentialite_echoue(tmp_path):
    depot = _depot(tmp_path, "def test_aucune_personne(): assert False")
    assert _jouer(depot).returncode != 0
    assert not (depot / "donnees-refusees.patch").exists()
