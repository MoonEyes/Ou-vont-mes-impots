"""Bornes d'années : un élément de 2027 n'est pas écarté, une année n'est dite complète que si la suite le montre.

Données inventées, sans réseau ni entrepôt.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import aide_developpement as apd  # noqa: E402
import decisions  # noqa: E402
import formation  # noqa: E402


def test_mouvements_de_2027_gardes(tmp_path, monkeypatch):
    (tmp_path / "textes").mkdir()
    for n, a in ((1, 2020), (2, 2026), (3, 2027), (4, 2028)):
        (tmp_path / "textes" / f"JORFTEXT{n:012d}.xml").write_text(
            f"<TEXTE><CID>JORFTEXT{n:012d}</CID><TITREFULL>Décret du 2 mars {a} portant virement de crédits</TITREFULL>"
            f"<DATE_TEXTE>{a}-03-02</DATE_TEXTE></TEXTE>", encoding="utf-8")
    monkeypatch.setattr(decisions, "CACHE_JORF", tmp_path)
    textes, _ = decisions.mouvements_jorf({})
    assert [t["annee_gestion"] for t in textes] == [2026, 2027, 2028]  # 2021 reste la première gestion


def _produire_decisions(tmp_path, monkeypatch, annees):
    site, sortie = tmp_path / "site", tmp_path / "site" / "decisions"
    (site / "arbre").mkdir(parents=True)
    (site / "arbre" / "racine.json").write_text('{"enfants": []}', encoding="utf-8")
    (tmp_path / "jorf" / "textes").mkdir(parents=True)
    mvts = [{"id": f"JORFTEXT{a:012d}", "titre": "T", "type": "virement", "categorie_plrg": "mouvements_reglementaires",
             "date": f"{a}-03-02", "date_publication": f"{a}-03-03", "nor": None, "annee_gestion": a,
             "rectificatif": False, "url": "u", "lignes_perdues": 0,
             "lignes": [{"programme": "101", "ae": 1.0, "cp": 1.0}]} for a in annees]
    for nom, valeur in {"SITE": site, "SORTIE": sortie, "CACHE_JORF": tmp_path / "jorf",
                        "nomenclature": lambda: {"libelles": {}}, "lire_plrg": lambda: {},
                        "amendements_an": lambda n: [], "amendements_senat": lambda n: [],
                        "scrutins_an": lambda a: [], "ecrire_amendements_et_scrutins": lambda *a: ({}, {}),
                        "mouvements_jorf": lambda n: (mvts, {}),
                        "date_sources": lambda **k: "2027-01-04", "controler_realisations": lambda: 0}.items():
        monkeypatch.setattr(decisions, nom, valeur)
    decisions.produire()
    return (json.loads((sortie / "index.json").read_text(encoding="utf-8")),
            json.loads((sortie / "programme_101.json").read_text(encoding="utf-8")))


def test_fiche_et_millesimes_suivent_les_mouvements(tmp_path, monkeypatch):
    index, fiche = _produire_decisions(tmp_path, monkeypatch, [2026, 2028])
    assert sorted(fiche["annees"]) == ["2026", "2028"]
    assert index["millesime"].endswith("mouvements en gestion 2021 à 2028")
    assert fiche["millesime"].startswith("2021 à 2028 ")


def test_millesimes_inchanges_jusqu_a_2026(tmp_path, monkeypatch):
    index, fiche = _produire_decisions(tmp_path, monkeypatch, [2025, 2026])
    assert index["millesime"].endswith("mouvements en gestion 2021 à 2026")
    assert fiche["millesime"].startswith("2021 à 2027 ")


def _cpf(monkeypatch, mois):
    """Lance produire_cpf sur des mois inventés ; renvoie {année: complète}."""
    ligne = {"statut_dossier": next(iter(formation.STATUTS)), "nb_dossiers": "1", "montant_engage": "100",
             **{c: "0" for _, col, nb, _ in formation.FINANCEURS for c in (col, nb) if c}}
    lignes = [{**ligne, "annee_validation": str(a), "mois_vali2": f"{m:02d}"} for a, m in mois]
    usager = {"nb_dossiers": "1", "montant_engage": "1", "part_france_competences": "0", "part_titulaire": "0",
              "annee_entree_formation": "2026", "region_domiciliation": "", "sexe_titulaire": "", "classe_age": "",
              "situation_titulaire": ""}
    jeux = {"mcf_engagees_mois": lignes, "mcf_usagers": [usager]}
    monkeypatch.setattr(formation, "lire", lambda sid: jeux.get(sid, []))
    monkeypatch.setattr(formation, "dump", lambda p, obj: None)
    res = formation.produire_cpf("2027-01-04")
    return {a: v["complete"] for a, v in res["annees"].items()}


def test_cpf_decembre_possiblement_partiel(monkeypatch):
    # douze mois présents mais rien après décembre 2026 : ce décembre peut être arrêté en cours de mois
    mois = [(a, m) for a in (2025, 2026) for m in range(1, 13)]
    assert _cpf(monkeypatch, mois) == {"2025": True, "2026": False}
    assert _cpf(monkeypatch, mois + [(2027, 1)]) == {"2025": True, "2026": True, "2027": False}


def _afd(transactions):
    a = {"id": "x", "niveau": "2", "instrument": "110", "flux": "10", "devise": "EUR", "pays": [], "secteur": None,
         "transactions": transactions}
    meta = {"genere_le": "2027-01-04", "fichiers": 1, "activites": 1,
            "ecarte": {"activites": 0, "activites_absentes_ailleurs": 0}}
    doc, _ = apd.produire_afd([a], meta, {}, {}, {"apd_afd_iati": "2027-01-04"})
    return doc["annees_partielles"]


def test_afd_annee_sans_versement_posterieur_reste_partielle():
    t = [("3", "2025", 1.0), ("3", "2026", 1.0), ("2", "2027", 1.0)]  # un engagement ne prouve rien
    assert _afd(t[:2]) == [2026]
    assert _afd(t) == [2026, 2027]
    assert _afd(t + [("3", "2027", 1.0)]) == [2027]
