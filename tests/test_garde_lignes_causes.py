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

AXES_BLOQUES = ("dette", "prestations", "qui_a_vote", "subventions", "ue", "realisations")


def test_perte_inexpliquee_refusee_avec_les_autorisations_reelles():
    """L'ancien format (`pertes`, un maximum par axe) reste vide : le contrôle général refuse toujours les six axes du
    run 50727592998. Les trois exceptions exactes du 21/12 sont jugées à part (test_garde_lignes_exceptions_exactes). Refs #3."""
    permis = gl.autorisations(date(2026, 12, 22))
    assert permis == {}
    for axe in AXES_BLOQUES:
        refus, admises = gl.controler({f"site/data/{axe}": 1000}, {f"site/data/{axe}": 999}, permis)
        assert refus and not admises, f"{axe} : une perte sans motif doit rester refusée"
    refus, admises = gl.controler({"site/data/dette": 56}, {"site/data/dette": 47}, permis)
    assert refus and not admises and "9 perdues" in refus[0]


def test_fichier_d_autorisations_livre_n_a_aucun_ancien_format():
    doc = json.loads(gl.AUTORISATIONS.read_text(encoding="utf-8"))
    assert doc["pertes"] == []


def test_mecanisme_d_autorisation_reste_etroit_motive_et_perime(tmp_path, monkeypatch):
    f = tmp_path / "pertes.json"
    f.write_text(json.dumps({"pertes": [{"axe": "dette", "lignes_max": 9, "motif": "m", "jusqu_au": "2026-12-28"}]}),
                 encoding="utf-8")
    monkeypatch.setattr(gl, "AUTORISATIONS", f)
    permis = gl.autorisations(date(2026, 12, 22))
    refus, admises = gl.controler({"site/data/dette": 56}, {"site/data/dette": 47}, permis)
    assert not refus and len(admises) == 1
    refus, _ = gl.controler({"site/data/dette": 56}, {"site/data/dette": 46}, permis)
    assert refus and "au-delà des 9 admises" in refus[0]
    assert gl.autorisations(date(2027, 1, 5)) == {}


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


def test_diagnostic_ne_divulgue_aucun_nom_d_un_chemin_restreint():
    """Les fichiers d'une zone `_restreint` (noms de personnes physiques) ne sont jamais nommés par le diagnostic
    d'un refus ; les autres fichiers le sont toujours. Noms fictifs. Refs #3."""
    avant = {"site/data/axe/public.json": 40,
             "site/data/axe/_restreint/Jeanne_Fictive_Dupont.json": 900,
             "site/data/axe/sous/_restreint/Marc_Imaginaire.csv": 500,
             "site/data/axe/x_restreint_Paul_Faux.json": 300}
    apres = {"site/data/axe/public.json": 10}
    lignes = gl.detail_pertes("site/data/axe", avant, apres)
    texte = "\n".join(lignes)
    for nom in ("Jeanne", "Fictive", "Dupont", "Marc", "Imaginaire", "Paul", "Faux"):
        assert nom not in texte, nom
    assert "site/data/axe/public.json : 40 -> 10 (-30)" in texte
    assert any("restreint" in l and "(-900)" in l for l in lignes)    # la perte est comptée, le nom est masqué


def test_refus_complet_ne_divulgue_aucun_nom_restreint(tmp_path, monkeypatch, capsys):
    r = _depot(tmp_path, monkeypatch)
    (r / "site/data/axe/_restreint").mkdir()
    (r / "site/data/axe/_restreint/Jeanne_Fictive_Dupont.json").write_text(json.dumps({"l": list(range(60))}),
                                                                           encoding="utf-8")
    g = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*g, "add", "-f", "."], check=True)
    subprocess.run([*g, "commit", "-qm", "r"], check=True)
    (r / "site/data/axe/_restreint/Jeanne_Fictive_Dupont.json").unlink()
    assert gl.main([]) == gl.CODE_PERTE
    sortie = capsys.readouterr().out
    assert "Jeanne" not in sortie and "Dupont" not in sortie


def test_axe_restreint_masque_en_sortie_sans_changer_le_verdict(tmp_path, monkeypatch, capsys):
    axe = "site/data/_restreint_AxeFictif"
    chemin = axe + "/DocumentFictif.json"
    monkeypatch.setattr(gl, "fichiers_reference", lambda _: {chemin: 3})
    monkeypatch.setattr(gl, "fichiers_courants", lambda: {chemin: 2})
    monkeypatch.setattr(gl, "ROOT", tmp_path)
    monkeypatch.setattr(gl, "AUTORISATIONS", tmp_path / "absent.json")
    for permis, code, signal in [({}, gl.CODE_PERTE, "perte de lignes refusée"),
                                 ({axe: {"lignes_max": 1, "motif": chemin}}, 0, "perte admise")]:
        monkeypatch.setattr(gl, "autorisations", lambda: permis)
        assert gl.main([]) == code
        sortie = capsys.readouterr().out
        assert signal in sortie and "[détail restreint, non nommé]" in sortie
        assert "AxeFictif" not in sortie and "DocumentFictif" not in sortie
        if code == gl.CODE_PERTE:
            assert "3 -> 2 (-1)" in sortie  # le diagnostic chiffré est conservé
