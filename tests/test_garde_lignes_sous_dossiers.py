"""Contrôle par sous-dossier de la garde anti-perte : des hausses ailleurs dans l'axe ne cachent plus des fichiers
disparus. Il s'ajoute au contrôle par axe. Fichiers fictifs, aucun réseau."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import garde_lignes as gl  # noqa: E402
import tout  # noqa: E402

B = "site/data/local/budgets/fonctions"
AUTRE = "site/data/local/taux/01.json"


def _juger(avant, apres, exceptions=(), permis=None):
    return gl.controler_dossiers(avant, apres, list(exceptions), permis or {})


def test_fichiers_disparus_vus_malgre_une_hausse_ailleurs():
    avant = {f"{B}/1.json": 5, f"{B}/2.json": 5, "site/data/local/decisions/9/index.json": 3, AUTRE: 10}
    apres = {f"{B}/1.json": 5, AUTRE: 100}
    assert gl.controler(gl.par_axe(avant), gl.par_axe(apres), {}) == ([], [])   # l'axe ne voit rien
    refus, _ = _juger(avant, apres)
    assert [r.split(" : ")[0] for r in refus] == [B, "site/data/local/decisions/9"]


def test_seuil_des_lignes_a_la_moitie():
    assert _juger({f"{B}/1.json": 10}, {f"{B}/1.json": 5}) == ([], [])
    assert _juger({f"{B}/1.json": 10}, {f"{B}/1.json": 4})[0]


def test_fichier_remplace_par_un_autre_accepte():
    assert _juger({f"{B}/2023.json": 10}, {f"{B}/2026.json": 9}) == ([], [])


def test_autorisation_par_dossier_ou_par_axe_bornee_en_lignes():
    avant, apres = {f"{B}/1.json": 5, f"{B}/2.json": 5}, {f"{B}/1.json": 5}
    for cle in (B, "site/data/local"):
        assert _juger(avant, apres, permis={cle: {"lignes_max": 5, "motif": "m"}})[0] == []
        assert _juger(avant, apres, permis={cle: {"lignes_max": 4, "motif": "m"}})[0]


def test_exception_exacte_admise_seulement_au_nombre_exact():
    c = f"{B}/1.json"
    e = [{"fichiers": {c: 9}}]
    assert _juger({c: 10}, {c: 1}, e) == ([], [])
    assert _juger({c: 10}, {c: 0}, e)[0]
    assert _juger({c: 10}, {}, e)[0]


def test_main_refuse_un_fichier_disparu_compense(tmp_path, monkeypatch, capsys):
    r = tmp_path / "depot"
    d = r / "site/data/axe"
    (d / "sous").mkdir(parents=True)
    (d / "sous/a.json").write_text(json.dumps([1]), encoding="utf-8")
    (d / "gros.json").write_text(json.dumps([1]), encoding="utf-8")
    g = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run([*g, "add", "."], check=True)
    subprocess.run([*g, "commit", "-qm", "i"], check=True)
    monkeypatch.setattr(gl, "ROOT", r)
    monkeypatch.setattr(gl, "AUTORISATIONS", r / "absent.json")
    (d / "sous/a.json").unlink()
    (d / "gros.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    assert gl.main([]) == gl.CODE_PERTE
    sortie = capsys.readouterr().out
    assert "site/data/axe/sous : 1 -> 0 fichiers" in sortie
    assert "disparu : site/data/axe/sous/a.json" in sortie


def test_fichiers_disparus_versionnes_seulement_et_vingt_au_plus():
    avant = {f"{B}/{i:02}.json": 1 for i in range(25)}
    avant[f"{B}/nouveau.json"] = 1
    connus = {c for c in avant if not c.endswith("nouveau.json")}
    noms = gl.fichiers_disparus(B, avant, {}, connus)
    assert noms == [f"{B}/{i:02}.json" for i in range(20)] + ["... et 5 autre(s)"]
    assert gl.fichiers_disparus("site/data/local", avant, {}, connus) == []   # fichiers directs seulement


def test_etape_nomme_les_disparus_versionnes(tmp_path, monkeypatch, capsys):
    d = tmp_path / "site/data/axe/sous"
    d.mkdir(parents=True)
    (d / "publie.json").write_text("[1]", encoding="utf-8")
    g = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run([*g, "add", "site"], check=True)
    subprocess.run([*g, "commit", "-qm", "i"], check=True)
    (d / "jamais_versionne.json").write_text("[1]", encoding="utf-8")
    monkeypatch.setattr(tout, "ROOT", tmp_path)
    monkeypatch.setattr(gl, "ROOT", tmp_path)
    monkeypatch.setattr(gl, "AUTORISATIONS", tmp_path / "absent.json")
    e = tout.Etape("axe", "Axe fictif", (), ("site/data/axe",), produire=(), duree_estimee_s=1)
    copie = tmp_path / "copie"
    tout.sauvegarder(e, copie)
    for f in d.iterdir():
        f.unlink()
    assert tout.pertes(e, copie)
    sortie = capsys.readouterr().out
    assert "disparu : site/data/axe/sous/publie.json" in sortie
    assert [l.strip() for l in sortie.splitlines() if "disparu :" in l] == ["disparu : site/data/axe/sous/publie.json"]


IDX = "site/data/local/decisions/212901151/index.json"


def _index(**annees) -> bytes:
    """Index de décisions : `annees` = {a2023: nombre de délibérations listées} ; les comptes gardent toutes les années."""
    listes = {a[1:]: [["d", "r", "objet", "u"]] * n for a, n in annees.items()}
    return json.dumps({"deliberations_subventions": listes,
                       "deliberations_par_annee": {str(a): 10 for a in range(2021, 2027)}}).encode()


def _glisse(avant: bytes, apres: bytes):
    n = lambda o: gl.compter(o, IDX)
    return gl.controler_dossiers({IDX: n(avant)}, {IDX: n(apres)}, [], {}, lambda c: (avant, apres))[0]


AVANT = _index(a2023=12, a2024=4, a2025=3)   # 95 lignes, le cas de la commune 212901151


def test_annee_qui_sort_de_la_fenetre_n_est_pas_une_perte():
    apres = _index(a2024=4, a2025=3, a2026=1)   # 40 lignes
    assert (gl.compter(AVANT, IDX), gl.compter(apres, IDX)) == (95, 40)
    assert gl.fenetre_glissee(AVANT, apres) == (60, 5)
    assert _glisse(AVANT, apres) == []


def test_vraie_chute_du_meme_dossier_refusee():
    for apres in (_index(a2023=1, a2024=4, a2025=3),     # rien n'a glissé
                  _index(a2024=1, a2025=1, a2026=1),     # la fenêtre glisse, mais les années restées s'effondrent
                  _index(a2024=4, a2025=3),              # l'année sort sans qu'une autre entre
                  _index(a2026=1)):                      # fenêtre incomplète
        assert _glisse(AVANT, apres), apres


def test_annee_sortie_sans_compte_n_est_pas_un_glissement():
    doc = json.loads(_index(a2024=4, a2025=3, a2026=1))
    del doc["deliberations_par_annee"]["2023"]
    assert _glisse(AVANT, json.dumps(doc).encode())


def test_index_disparu_reste_refuse():
    assert gl.controler_dossiers({IDX: 95}, {}, [], {}, lambda c: (AVANT, b""))[0]


def test_etape_et_main_admettent_le_glissement(tmp_path, monkeypatch):
    f = tmp_path / IDX
    f.parent.mkdir(parents=True)
    f.write_bytes(AVANT)
    g = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run([*g, "add", "site"], check=True)
    subprocess.run([*g, "commit", "-qm", "i"], check=True)
    monkeypatch.setattr(tout, "ROOT", tmp_path)
    monkeypatch.setattr(gl, "ROOT", tmp_path)
    monkeypatch.setattr(gl, "AUTORISATIONS", tmp_path / "absent.json")
    e = tout.Etape("local", "Local fictif", (), ("site/data/local",), produire=(), duree_estimee_s=1)
    copie = tmp_path / "copie"
    tout.sauvegarder(e, copie)
    # une autre hausse dans l'axe : la garde par axe, inchangée, reste verte
    (tmp_path / "site/data/local/autre.json").write_text(json.dumps(list(range(100))), encoding="utf-8")
    f.write_bytes(_index(a2024=4, a2025=3, a2026=1))
    assert tout.pertes(e, copie) == []
    assert gl.main([]) == 0
    f.write_bytes(_index(a2024=1, a2025=1, a2026=1))
    assert tout.pertes(e, copie)
    assert gl.main([]) == gl.CODE_PERTE
