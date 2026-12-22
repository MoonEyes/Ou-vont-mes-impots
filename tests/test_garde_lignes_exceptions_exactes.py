"""Exceptions exactes de la garde anti-perte (pipeline/garde_lignes.py) : fichiers nommés, nombre de lignes perdues
EXACT par fichier, présence avant et après, aucune perte ailleurs dans l'axe (même compensée), échéance incluse.
Décision de Benjamin du 21/12/2026 (issue #3). Refs #3."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import garde_lignes as gl  # noqa: E402

MAINT = datetime(2026, 12, 22, 4, 22, tzinfo=timezone.utc)
DETTE = "site/data/dette/detenteurs.json"
AUTRE = "site/data/dette/encours.json"


def exc(**kw):
    e = {"axe": "dette", "motif": "revision source", "preuve": "issue #3, commentaire du 21/12/2026",
         "jusqu_au": "2026-12-28", "fichiers": {DETTE: 9}}
    e.update(kw)
    return e


def verdict(avant, apres, exceptions=None, maintenant=MAINT):
    valides, _ = gl.exceptions_exactes({"exceptions_exactes": exceptions or [exc()]}, maintenant)
    return gl.controler_exact(avant, apres, valides)


# ---- les cas demandés -------------------------------------------------------------------------------------------

def test_perte_exacte_admise():
    refus, admises, axes = verdict({DETTE: 13, AUTRE: 10}, {DETTE: 4, AUTRE: 10})
    assert not refus and len(admises) == 1 and axes == {"site/data/dette"}
    assert "revision source" in admises[0] and "issue #3" in admises[0]


@pytest.mark.parametrize("apres", [5, 3])      # N-1 = 8 perdues, N+1 = 10 perdues
def test_un_ecart_d_une_ligne_est_refuse(apres):
    refus, admises, _ = verdict({DETTE: 13}, {DETTE: apres})
    assert refus and not admises


def test_mauvais_fichier_refuse():
    """La perte de 9 lignes tombe sur un autre fichier de l'axe : refus, le fichier nommé n'a rien perdu."""
    refus, admises, _ = verdict({DETTE: 13, AUTRE: 10}, {DETTE: 13, AUTRE: 1})
    assert refus and not admises and any("encours.json" in r for r in refus)


def test_perte_compensee_par_une_hausse_refusee():
    avant = {DETTE: 13, AUTRE: 10, "site/data/dette/index.json": 3}
    apres = {DETTE: 4, AUTRE: 9, "site/data/dette/index.json": 7}      # -9 exacts, mais -1 ailleurs compensé par +4
    refus, admises, _ = verdict(avant, apres)
    assert refus and not admises and any("encours.json" in r for r in refus)


def test_perte_ailleurs_meme_quand_le_total_de_l_axe_est_exact():
    refus, _, _ = verdict({DETTE: 13, AUTRE: 10}, {DETTE: 5, AUTRE: 9})   # -8 et -1 : total -9
    assert refus


def test_voisin_vide_disparu_refuse_sans_reveler_son_chemin():
    voisin = "site/data/dette/_restreint/exemple.json"
    refus, admises, _ = verdict({DETTE: 13, voisin: 0}, {DETTE: 4})
    assert len(refus) == 1 and not admises
    assert "absent" in refus[0] and "[chemin restreint, non nommé]" in refus[0]
    assert "exemple.json" not in refus[0]


def test_voisin_vide_toujours_present_admis():
    refus, admises, _ = verdict({DETTE: 13, AUTRE: 0}, {DETTE: 4, AUTRE: 0})
    assert not refus and len(admises) == 1


def test_fichier_nomme_disparu_refuse():
    refus, admises, _ = verdict({DETTE: 13, AUTRE: 10}, {AUTRE: 10})
    assert refus and not admises and any("absent" in r for r in refus)


def test_fichier_nomme_absent_de_la_reference_refuse():
    refus, admises, _ = verdict({AUTRE: 10}, {DETTE: 4, AUTRE: 10})
    assert refus and not admises


def test_fichier_ajoute_dans_l_axe_ne_gene_pas():
    refus, admises, _ = verdict({DETTE: 13}, {DETTE: 4, "site/data/dette/nouveau.json": 50})
    assert not refus and admises


def test_date_depassee_exception_inerte():
    jour = datetime(2026, 12, 29, 0, 0, tzinfo=timezone.utc)
    valides, _ = gl.exceptions_exactes({"exceptions_exactes": [exc()]}, jour)
    assert valides == []
    refus, admises, axes = gl.controler_exact({DETTE: 13}, {DETTE: 4}, valides)
    assert not axes   # axe non couvert : le contrôle général s'applique (voir test de bout en bout)
    refus_g, _ = gl.controler({"site/data/dette": 13}, {"site/data/dette": 4}, {})
    assert refus_g


# ---- échéance : UTC et Paris ------------------------------------------------------------------------------------

@pytest.mark.parametrize("quand,valide", [
    (datetime(2026, 12, 28, 4, 22, tzinfo=timezone.utc), True),      # passage du lundi 28/12 : 05:22 à Paris
    (datetime(2026, 12, 28, 22, 59, 59, tzinfo=timezone.utc), True),  # 23:59:59 à Paris : dernier instant inclus
    (datetime(2026, 12, 28, 23, 0, tzinfo=timezone.utc), False),      # 00:00 le 29/12 à Paris : périmée (encore le 28 en UTC)
    (datetime(2026, 12, 29, 4, 22, tzinfo=timezone.utc), False),
    (datetime(2026, 12, 21, 20, 5, tzinfo=timezone.utc), True),
])
def test_echeance_incluse_utc_et_paris(quand, valide):
    valides, _ = gl.exceptions_exactes({"exceptions_exactes": [exc()]}, quand)
    assert bool(valides) is valide


def test_jour_exception_est_la_date_de_paris():
    assert gl.jour_exception(datetime(2026, 12, 28, 4, 22, tzinfo=timezone.utc)).isoformat() == "2026-12-28"
    assert gl.jour_exception(datetime(2026, 12, 28, 23, 0, tzinfo=timezone.utc)).isoformat() == "2026-12-29"
    with pytest.raises(ValueError):
        gl.jour_exception(datetime(2026, 12, 28, 4, 22))     # une heure sans fuseau est refusée


# ---- format : une entrée incomplète ne vaut rien ----------------------------------------------------------------

@pytest.mark.parametrize("mauvais", [
    {"motif": ""}, {"preuve": ""}, {"axe": ""}, {"jusqu_au": "demain"}, {"jusqu_au": None},
    {"fichiers": {}}, {"fichiers": {DETTE: 0}}, {"fichiers": {DETTE: -1}}, {"fichiers": {DETTE: "9"}},
    {"fichiers": {DETTE: True}}, {"fichiers": {"site/data/prestations/index.json": 6}},
    {"fichiers": {"site/data/dette": 9}}, {"fichiers": [DETTE]},
])
def test_entree_incomplete_ou_incoherente_ignoree_avec_avertissement(mauvais):
    valides, avert = gl.exceptions_exactes({"exceptions_exactes": [exc(**mauvais)]}, MAINT)
    assert valides == [] and avert


def test_champ_inconnu_refuse_comme_un_maximum_deguise():
    valides, avert = gl.exceptions_exactes({"exceptions_exactes": [exc(lignes_max=50)]}, MAINT)
    assert valides == [] and avert


# ---- trois exceptions du 21/12 : plusieurs fichiers, tout ou rien ----------------------------------------------

ADSV = "site/data/subventions/attribuants/subv_culture_adsv.json"
FEST = "site/data/subventions/attribuants/subv_culture_festivals_p131.json"
SUBV = exc(axe="subventions", fichiers={ADSV: 11, FEST: 1})


def test_subventions_les_deux_fichiers_exacts():
    refus, admises, _ = verdict({ADSV: 121, FEST: 223, "site/data/subventions/index.json": 5},
                                {ADSV: 110, FEST: 222, "site/data/subventions/index.json": 5}, [SUBV])
    assert not refus and len(admises) == 1


@pytest.mark.parametrize("a,f", [(110, 223), (121, 222), (111, 222), (110, 221), (109, 222), (110, 224)])
def test_subventions_un_seul_fichier_ou_un_ecart_refuse(a, f):
    refus, _, _ = verdict({ADSV: 121, FEST: 223}, {ADSV: a, FEST: f}, [SUBV])
    assert refus


def test_exception_dormante_une_fois_les_donnees_publiees():
    """Après publication, la référence a déjà les valeurs basses : aucune perte, rien à admettre, pas de refus."""
    refus, admises, axes = verdict({ADSV: 110, FEST: 222}, {ADSV: 110, FEST: 222}, [SUBV])
    assert not refus and not admises and axes == {"site/data/subventions"}


def test_autre_axe_non_couvert_par_l_exception():
    refus, _, axes = verdict({"site/data/ue/a.json": 10}, {"site/data/ue/a.json": 1})
    assert "site/data/ue" not in axes and not any("ue" in r.split(" : ")[0] for r in refus)     # c'est le contrôle général qui jugera cet axe


# ---- de bout en bout, dépôt git temporaire ---------------------------------------------------------------------

def _depot(tmp_path, monkeypatch, fichier_exceptions):
    r = tmp_path / "depot"
    (r / "site/data/dette").mkdir(parents=True)
    (r / "site/data/dette/detenteurs.json").write_text(json.dumps({"l": list(range(13))}), encoding="utf-8")
    (r / "site/data/dette/encours.json").write_text(json.dumps({"l": list(range(10))}), encoding="utf-8")
    (r / "site/data/qui_a_vote").mkdir()
    (r / "site/data/qui_a_vote/a.json").write_text(json.dumps({"l": list(range(20))}), encoding="utf-8")
    g = ["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run([*g, "add", "."], check=True)
    subprocess.run([*g, "commit", "-qm", "i"], check=True)
    f = r / "pertes.json"
    f.write_text(json.dumps(fichier_exceptions), encoding="utf-8")
    monkeypatch.setattr(gl, "ROOT", r)
    monkeypatch.setattr(gl, "AUTORISATIONS", f)
    return r


def _ecrire(r, nom, n):
    (r / "site/data" / nom).write_text(json.dumps({"l": list(range(n))}), encoding="utf-8")


def test_main_admet_la_perte_exacte_mais_garde_les_autres_axes_refuses(tmp_path, monkeypatch, capsys):
    r = _depot(tmp_path, monkeypatch, {"pertes": [], "exceptions_exactes": [exc()]})
    monkeypatch.setattr(gl, "maintenant", lambda: MAINT)
    _ecrire(r, "dette/detenteurs.json", 4)
    assert gl.main([]) == 0
    assert "perte admise" in capsys.readouterr().out
    _ecrire(r, "qui_a_vote/a.json", 19)      # un autre axe perd une ligne : toujours refusé
    assert gl.main([]) == gl.CODE_PERTE
    assert "qui_a_vote" in capsys.readouterr().out


def test_main_refuse_a_une_ligne_pres_et_apres_l_echeance(tmp_path, monkeypatch, capsys):
    r = _depot(tmp_path, monkeypatch, {"pertes": [], "exceptions_exactes": [exc()]})
    monkeypatch.setattr(gl, "maintenant", lambda: MAINT)
    _ecrire(r, "dette/detenteurs.json", 5)
    assert gl.main([]) == gl.CODE_PERTE
    _ecrire(r, "dette/detenteurs.json", 4)
    monkeypatch.setattr(gl, "maintenant", lambda: datetime(2026, 12, 29, 4, 22, tzinfo=timezone.utc))
    assert gl.main([]) == gl.CODE_PERTE
    assert "sans motif compté" in capsys.readouterr().out


def test_garde_sans_exception_inchangee(tmp_path, monkeypatch, capsys):
    r = _depot(tmp_path, monkeypatch, {"pertes": []})
    _ecrire(r, "dette/detenteurs.json", 4)
    assert gl.main([]) == gl.CODE_PERTE
    assert "9 perdues" in capsys.readouterr().out
    _ecrire(r, "dette/detenteurs.json", 13)
    assert gl.main([]) == 0


def test_ancien_format_inchange(tmp_path, monkeypatch):
    r = _depot(tmp_path, monkeypatch, {"pertes": [{"axe": "qui_a_vote", "lignes_max": 3, "motif": "m",
                                                   "jusqu_au": "2099-01-01"}]})
    _ecrire(r, "qui_a_vote/a.json", 17)
    assert gl.main([]) == 0
    _ecrire(r, "qui_a_vote/a.json", 16)
    assert gl.main([]) == gl.CODE_PERTE


def test_fichier_reel_porte_les_trois_exceptions_du_21_12():
    doc = json.loads(gl.AUTORISATIONS.read_text(encoding="utf-8"))
    assert doc["pertes"] == []
    valides, avert = gl.exceptions_exactes(doc, datetime(2026, 12, 22, 4, 22, tzinfo=timezone.utc))
    assert not avert
    par_axe = {e["axe"]: e["fichiers"] for e in valides}
    assert par_axe == {
        "site/data/dette": {"site/data/dette/detenteurs.json": 9},
        "site/data/prestations": {"site/data/prestations/index.json": 6},
        "site/data/subventions": {"site/data/subventions/attribuants/subv_culture_adsv.json": 11,
                                  "site/data/subventions/attribuants/subv_culture_festivals_p131.json": 1}}
    assert all(e["fin"].isoformat() == "2026-12-28" for e in valides)
    assert "qui_a_vote" not in json.dumps(doc["exceptions_exactes"])
    for e in valides:       # les chemins nommés existent dans les données publiées
        for chemin in e["fichiers"]:
            assert (ROOT / chemin).is_file(), chemin
