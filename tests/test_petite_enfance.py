"""Accueil du jeune enfant (pipeline/petite_enfance.py) : cohérence des fichiers publiés, sans réseau."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "data"
DOSSIER = SITE / "petite_enfance"
sys.path.insert(0, str(ROOT / "pipeline"))
import petite_enfance as pe  # noqa: E402

if not (DOSSIER / "index.json").exists():
    pytest.skip("site/data/petite_enfance absent : lancer `python pipeline/petite_enfance.py produire`",
                allow_module_level=True)

INDEX = json.loads((DOSSIER / "index.json").read_text(encoding="utf-8"))
NAT = json.loads((DOSSIER / "nationales.json").read_text(encoding="utf-8"))
DEPS = {an: json.loads((SITE / rel).read_text(encoding="utf-8")) for an, rel in INDEX["fichiers"]["departements"].items()}


def test_rattachement_des_caisses_aux_departements():
    assert pe.dep_de_caisse("011") == "01"
    assert pe.dep_de_caisse("598") == "59"
    assert pe.dep_de_caisse("201") == "2A" and pe.dep_de_caisse("202") == "2B"
    assert pe.dep_de_caisse("974") == "974" and pe.dep_de_caisse("976") == "976"


def test_annees_et_fichiers():
    assert INDEX["annees"] == list(range(2017, 2026))
    assert set(DEPS) == {str(a) for a in INDEX["annees"]}
    for an, d in DEPS.items():
        assert d["annee"] == int(an) and d["millesime"] and d["source"]
        assert len(d["departements"]) == 101
        assert {"75", "2A", "2B", "976", "974"} <= set(d["departements"])
        assert not set(d["departements"]) & {"20", "69D", "69M", "977", "978", "XXX"}


def test_cmg_postes_egaux_au_total_de_la_source():
    total = NAT["cmg"]["montant_eur"]
    for an, v in total.items():
        if v is None:
            continue
        somme = sum(p["montant_eur"][an] for p in NAT["cmg"]["postes"]) + NAT["cmg"]["non_ventile_eur"][an]
        assert somme == v, an
        assert abs(NAT["cmg"]["non_ventile_eur"][an]) <= 0.0001 * v, an


def test_cmg_departements_retrouvent_la_somme_nationale_des_versements():
    nat = NAT["cmg"]["montants_mensuels_caf_eur"]["valeurs"]
    for an in [str(a) for a in pe.ANNEES_CMG]:
        d = DEPS[an]
        somme = sum(x["cmg"]["montant_annuel_eur"] or 0 for x in d["departements"].values() if x["cmg"])
        somme += sum(h.get("cmg_montant_annuel_eur") or 0 for h in d["hors_departements"].values())
        manque = [c for c, x in d["departements"].items() if x["cmg"] and x["cmg"]["montant_annuel_eur"] is None]
        if not manque:
            assert abs(somme - nat[an]) <= len(d["departements"]) + 10, an
        else:   # un département incomplet à la source (Mayotte) : la somme reste en dessous
            assert somme <= nat[an]
    assert all(x["cmg"] is None for x in DEPS["2025"]["departements"].values())


def test_action_sociale_somme_des_caisses_egale_au_national():
    nat = NAT["action_sociale"]["petite_enfance_eur"]
    for an, v in nat.items():
        somme = sum(x["action_sociale_eur"]["petite_enfance"] for x in DEPS[an]["departements"].values()
                    if x["action_sociale_eur"])
        assert abs(somme - v) <= 0.0001 * v, an
    psu = next(p for p in NAT["action_sociale"]["postes"] if p["id"] == "fonctionnement_partenaires_fonds_nationaux")
    for an, v in psu["montant_eur"].items():
        assert 0 < v < nat[an]


def _annees_versionnees() -> dict:
    """Années des séries de places dans le dernier commit ; vide hors dépôt git."""
    r = subprocess.run(["git", "show", "HEAD:site/data/petite_enfance/nationales.json"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        return {}
    return {s["id"]: s["annees"] for s in json.loads(r.stdout)["places_cnaf"]["series"]}


def test_series_cnaf_distinctes_et_ecart_2022_publie():
    ids = [s["id"] for s in NAT["places_cnaf"]["series"]]
    assert ids == ["depuis_2022", "historique_2017_2022"]
    annees = {s["id"]: s["annees"] for s in NAT["places_cnaf"]["series"]}
    assert annees["historique_2017_2022"] == list(range(2017, 2023))   # série close par la CNAF
    nouvelle = annees["depuis_2022"]   # s'allonge quand la CNAF publie une année, sans trou
    assert nouvelle == list(range(2022, nouvelle[-1] + 1)) and nouvelle[-1] >= 2023
    # une année déjà publiée (version versionnée, HEAD) ne disparaît pas
    assert set(_annees_versionnees().get("depuis_2022", [])) <= set(nouvelle)
    # par département : exactement les séries qui publient l'année, jamais raccordées (2022 figure dans les deux)
    for an in INDEX["annees"]:
        p = DEPS[str(an)]["departements"]["01"]["places_cnaf"]
        assert [x["serie"] for x in p] == [i for i in ids if an in annees[i]], an
    paires = {(e["sujet"], e["annee"], e["source"], e["autre_source"]) for e in INDEX["ecarts"]}
    assert ("ensemble des places offertes", 2022, "cnaf_places", "cnaf_places_historique") in paires
    assert ("places en crèche", 2023, "cnaf_places", "drees_offre_accueil") in paires


def test_ecarts_recalculables():
    assert INDEX["ecarts"]
    for e in INDEX["ecarts"]:
        assert abs(e["valeur"] - e["autre_valeur"] - e["ecart"]) <= 0.01
        if e["autre_valeur"]:
            assert abs(e["ecart_pct"] - (e["valeur"] - e["autre_valeur"]) / e["autre_valeur"] * 100) < 0.06
        assert e["source"] in INDEX["sources"] and e["autre_source"] in INDEX["sources"]


def test_places_total_departements_coherent_avec_le_national():
    for serie, cle in (("depuis_2022", "cnaf_places"), ("historique_2017_2022", "cnaf_places_historique")):
        s = next(x for x in NAT["places_cnaf"]["series"] if x["id"] == serie)
        for an in s["annees"]:
            d = DEPS[str(an)]
            somme = sum(p["total"] for x in d["departements"].values() for p in x["places_cnaf"] if p["serie"] == serie)
            somme += sum(p["total"] for h in d["hors_departements"].values() for p in h.get("places_cnaf", [])
                         if p["serie"] == serie)
            nat = s["modes"]["total"][str(an)]
            assert abs(somme - nat) <= 0.002 * nat, (serie, an, somme, nat)


def test_liens_existent_et_ne_sont_pas_additionnes():
    for l in INDEX["liens"]:
        cible = SITE / l["fichier"]
        if not cible.exists():
            pytest.skip(f"{l['fichier']} absent")
        txt = cible.read_text(encoding="utf-8")
        assert f'"{l["id"]}"' in txt, l
        assert "ne s" in l["lecture"]


def test_corse_et_rhone_drees_dans_les_autres_territoires():
    d = DEPS["2024"]
    assert set(d["drees_autres_territoires"]) == {"20", "69D", "69M"}
    assert d["departements"]["2A"]["drees"]["agrements_assistants_maternels"] is None
    assert all(x["motif"] for x in d["non_disponibles"])
    total = NAT["places_drees"]["places"]["total"]["2024"]
    assert 500_000 <= total <= 505_000


def test_aucune_valeur_negative_hors_corrections_comptables():
    for d in DEPS.values():
        for x in d["departements"].values():
            for p in x["places_cnaf"] + x["couverture_cnaf"]:
                assert all(v is None or v >= 0 for k, v in p.items() if k != "serie")
            if x["cmg"]:
                assert (x["cmg"]["montant_annuel_eur"] or 0) >= 0


def test_sources_et_recherche_publique():
    for cle, s in INDEX["sources"].items():
        assert s["url"].startswith("https://") and s["licence"] and s["verdict"], cle
    assert INDEX["recherche_publique"]["trouvailles"]
    assert len(INDEX["sources_inaccessibles"]) >= 2


def test_millesimes_des_sources_suivent_les_donnees():
    assert [pe.periode(a) for a in ([2022], [2023, 2022], [2022, 2023, 2024])] == ["2022", "2022 et 2023",
                                                                                   "2022 à 2024"]
    for cle, bloc, i in (("cnaf_places", "places_cnaf", 0), ("cnaf_places_historique", "places_cnaf", 1),
                         ("cnaf_couverture", "couverture_cnaf", 0), ("cnaf_couverture_historique", "couverture_cnaf", 1)):
        assert INDEX["sources"][cle]["millesime"] == pe.periode(NAT[bloc]["series"][i]["annees"]), cle
    assert INDEX["sources"]["drees_offre_accueil"]["millesime"].startswith(
        pe.periode(NAT["places_drees"]["annees"]) + " (France)")


def test_drees_annees_deja_publiees_identiques_a_la_reference():
    ref = json.loads(pe.FIGE.read_text(encoding="utf-8"))
    for bloc, cle in (("places", "nat_places"), ("assistants_maternels", "nat_assmat")):
        for c, serie in ref[cle].items():
            assert {a: NAT["places_drees"][bloc][c][a] for a in serie} == serie, c
    for code, annees in ref["dep"].items():
        for an, v in annees.items():
            d = DEPS[an]
            publie = d["drees_autres_territoires"].get(code) or d["departements"][code]["drees"]
            assert {**publie["places_agreees"], "agrements": publie["agrements_assistants_maternels"]} == v, (code, an)


def _classeur_edition_2025(chemin: Path) -> None:
    """Classeur au format de l'édition 2025, avec des valeurs volontairement différentes des valeurs publiées."""
    import openpyxl
    wb = openpyxl.Workbook()
    for _, _, feuille in pe.DREES_CATEGORIES + [("agrements", "", "Tab33-PMI")]:
        ws = wb.create_sheet(feuille)
        ws.append(["Code région", "Code département", "Département", "2023", "2024", "2025"])
        for code in ("01", "976"):
            ws.append(["84", code, "Autre nom", 1, 2, 3])
    ws = wb.create_sheet("Tab17-PMI")
    ws.append(["Tableau 17 - Nombre de places en établissements agréés, au 31 décembre 2025"])
    ws.append(["Code région", "Code département", "Département", "Total établissements"])
    ws.append(["84", "01", "Ain", 15])
    ws = wb.create_sheet("Tab2-SL-Places-Nat")
    ws.append([None, "2023", "2024", "2025"])
    for libelle in pe.DREES_NAT_PLACES:
        ws.append([libelle, 1, 2, 3])
    ws = wb.create_sheet("Tab3-SL-Assmat-Nat")
    ws.append([None, "2023", "2024", "2025", "Taux d'évolution 2025/2024 (%)"])
    for libelle in ("Assistantes maternelles agréées au 31 décembre",
                    "Capacités totales d'accueil autorisées par les agréments",
                    "Assistantes maternelles agréées en activité au 2ème trim.",
                    "Estimation du nombre de places potentiellement offertes"):
        ws.append([libelle, 1, 2, "ND2", -1.5])
    wb.save(chemin)


def test_drees_edition_2025_ne_change_pas_les_annees_publiees(tmp_path, monkeypatch):
    classeur = tmp_path / "edition_2025.xlsx"
    _classeur_edition_2025(classeur)
    monkeypatch.setattr(pe, "chemin", lambda cle, i=0: classeur)
    d = pe.lire_drees()
    ref = json.loads(pe.FIGE.read_text(encoding="utf-8"))
    ain = ref["dep"]["01"]["2024"]
    assert d["dep"][("01", 2024)] == ain and d["totaux"][("01", 2024)] == ref["total_2024"]["01"]
    assert d["nat_places"]["total"][2024] == ref["nat_places"]["total"]["2024"]
    assert d["nat_assmat"]["agrements"][2024] == ref["nat_assmat"]["agrements"]["2024"]
    assert ("976", 2024) not in d["dep"] and d["noms"]["01"] == ref["noms"]["01"]
    # l'année nouvelle vient du classeur
    assert set(d["dep"][("01", 2025)].values()) == {3} and d["totaux"][("01", 2025)] == 15
    assert d["nat_places"]["total"][2025] == 3 and d["nat_assmat"]["agrements"][2025] is None
    assert [x for x in d["non_disponibles"] if x["annee"] > 2024] == []
