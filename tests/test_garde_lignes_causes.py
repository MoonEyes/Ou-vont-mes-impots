"""Garde anti-perte (pipeline/garde_lignes.py) : elle refuse toujours une vraie perte inexpliquée, l'autorisation
réelle de pertes_autorisees.json est étroite (motif, nombre exact, péremption), et un refus nomme les fichiers
qui perdent le plus de lignes (diagnostic, sans rien assouplir). Refs #3."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import garde_lignes as gl  # noqa: E402

AXES_BLOQUES = ("prestations", "qui_a_vote", "subventions", "ue", "realisations")


def test_perte_inexpliquee_refusee_avec_les_autorisations_reelles():
    permis = gl.autorisations(date(2026, 12, 22))
    for axe in AXES_BLOQUES:
        refus, admises = gl.controler({f"site/data/{axe}": 1000}, {f"site/data/{axe}": 999}, permis)
        assert refus and not admises, f"{axe} : une perte sans motif doit rester refusée"


def test_autorisation_dette_etroite_motivee_et_perimee():
    permis = gl.autorisations(date(2026, 12, 22))
    assert set(permis) == {"site/data/dette"}
    p = permis["site/data/dette"]
    assert p["lignes_max"] == 9 and "gov_10dd_ggd" in p["motif"] and p["jusqu_au"] <= "2026-12-31"
    refus, admises = gl.controler({"site/data/dette": 56}, {"site/data/dette": 47}, permis)
    assert not refus and len(admises) == 1                  # les 9 écarts Eurostat/BCE disparus
    refus, _ = gl.controler({"site/data/dette": 56}, {"site/data/dette": 46}, permis)
    assert refus and "au-delà des 9 admises" in refus[0]    # une perte de plus reste refusée
    assert gl.autorisations(date(2027, 1, 5)) == {}         # périmée : ne couvre plus rien


def _depot(tmp_path, monkeypatch):
    r = tmp_path / "depot"
    (r / "site/data/axe").mkdir(parents=True)
    (r / "site/data/axe/gros.json").write_text(json.dumps({"l": list(range(50))}), encoding="utf-8")
    (r / "site/data/axe/petit.json").write_text(json.dumps({"l": [1, 2, 3]}), encoding="utf-8")
    (r / "site/data/axe/stable.json").write_text(json.dumps({"l": [1, 2]}), encoding="utf-8")
    g = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run([*g, "add", "."], check=True)
    subprocess.run([*g, "commit", "-qm", "i"], check=True)
    monkeypatch.setattr(gl, "ROOT", r)
    monkeypatch.setattr(gl, "AUTORISATIONS", r / "absent.json")
    return r


def test_refus_nomme_les_fichiers_qui_perdent_le_plus(tmp_path, monkeypatch, capsys):
    r = _depot(tmp_path, monkeypatch)
    (r / "site/data/axe/gros.json").write_text(json.dumps({"l": list(range(30))}), encoding="utf-8")
    (r / "site/data/axe/petit.json").write_text(json.dumps({"l": [1]}), encoding="utf-8")
    assert gl.main([]) == gl.CODE_PERTE                      # le refus lui-même ne change pas
    sortie = capsys.readouterr().out
    assert "site/data/axe/gros.json : 50 -> 30 (-20)" in sortie
    assert "site/data/axe/petit.json : 3 -> 1 (-2)" in sortie
    assert sortie.index("gros.json") < sortie.index("petit.json")   # classés par perte décroissante
    assert "stable.json" not in sortie


def test_detail_limite_a_cinq_fichiers():
    avant = {f"site/data/a/{i}.json": 10 + i for i in range(8)}
    apres = {c: 0 for c in avant}
    lignes = gl.detail_pertes("site/data/a", avant, apres)
    assert len(lignes) == 5 and lignes[0].startswith("site/data/a/7.json : 17 -> 0 (-17)")
