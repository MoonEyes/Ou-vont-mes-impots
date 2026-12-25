"""Tests sans reseau de l'axe « Pres de chez moi » (site/data/local/, produit par `python pipeline/local.py tout`)."""
import json
import re
import sys
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import local  # noqa: E402
import sirene  # noqa: E402

LOCAL = ROOT / "site" / "data" / "local"
TOUS = sorted(LOCAL.rglob("*.json"))
pytestmark = pytest.mark.skipif(not (LOCAL / "index.json").exists(), reason="site/data/local absent")


def _json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _sans_accent(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


# --- Fonctions pures --------------------------------------------------------------------------------------------------


def test_par_hab_et_siren():
    assert local.par_hab(1000, 3) == 333.33
    assert local.par_hab(None, 3) is None and local.par_hab(10, 0) is None
    assert local.siren_de("234 400 034") == "234400034"
    assert local.siren_de("22440002800011") == "224400028"
    assert local.siren_de("NR CHORUS") == "" and local.siren_de("12345") == ""
    assert local.dep_de_insee("97411") == "974" and local.dep_de_insee("2A004") == "2A"


def test_objet_publiable_retire_les_noms_de_personnes():
    pr = {"JEAN", "GREGORY", "MARIE"}
    assert local.objet_publiable("Subvention à Mme Durand pour son projet", pr) is None
    assert local.objet_publiable("Aide versée à M. Martin", pr) is None
    assert local.objet_publiable("Documentaire de Gregory Dupont", pr) is None
    assert local.objet_publiable("Non disponible", pr) is None
    assert local.objet_publiable("Ecole Sainte-Marie, subvention 2025", pr) == "Ecole Sainte-Marie, subvention 2025"
    assert local.objet_publiable("Voirie de Saint-Jean-de-Boiseau", pr) == "Voirie de Saint-Jean-de-Boiseau"
    assert local.objet_publiable("Subvention au club de football", pr) == "Subvention au club de football"


def test_colonnes_scdl_normalisees():
    cols = ["nomAttribuant", "idAttribuant", "dateConvention", "idBeneficiaire", "montant", "Date de la convention"]
    assert local.colonne(cols, "idattribuant") == "idAttribuant"
    assert local.colonne(cols, "dateconvention") == "dateConvention"
    assert local.colonne(["Dépense/Recette"], "depensesrecettes", "depenserecette") == "Dépense/Recette"


def test_serie_calcule_les_euros_par_habitant():
    lignes = [{"id": "X", "nom": "N", "annee": 2024, "agregat": "Frais de personnel", "montant": 1000.4, "pop": 7},
              {"id": "X", "nom": "N", "annee": 2024, "agregat": "Agregat ignore", "montant": 5, "pop": 7}]
    s = local.serie(lignes, "id", ["2024"])
    i = local.CLES.index("frais_personnel")
    assert s["X"]["eur"]["2024"][i] == 1000
    assert s["X"]["eur_hab"]["2024"][i] == round(1000 / 7, 2)
    assert sum(v is not None for v in s["X"]["eur"]["2024"]) == 1


# --- Contrat des fichiers ---------------------------------------------------------------------------------------------


def test_millesime_et_source_partout():
    assert TOUS, "aucun fichier produit"
    for p in TOUS:
        d = _json(p)
        assert d.get("millesime"), f"millesime manquant : {p}"
        assert d.get("source"), f"source manquante : {p}"


def test_tailles():
    for p in TOUS:
        assert p.stat().st_size < 5_000_000, f"{p} depasse 5 Mo"
    assert sum(p.stat().st_size for p in LOCAL.rglob("*") if p.is_file()) < 300_000_000


def test_hierarchie_coherente():
    geos = sorted((LOCAL / "geo").glob("*.json"))
    assert len(geos) >= 96
    regions = _json(LOCAL / "budgets" / "regions.json")["collectivites"]
    n = 0
    for p in geos:
        g = _json(p)
        assert g["departement"]["code"] == p.stem
        assert g["region"]["code"] and g["region"]["nom"]
        for insee, c in g["communes"].items():
            assert re.match(r"^([0-9]{2}|2[AB])[0-9]{3}$", insee), insee
            assert c["departement"] == p.stem, f"{insee} : departement incoherent"
            assert c["region"] == g["region"]["code"], f"{insee} : region incoherente"
            assert local.dep_de_insee(insee) == p.stem
            if c.get("epci"):
                assert c["epci"] in g["epci"], f"{insee} : EPCI absent de la table"
            n += 1
    assert n >= 34000
    assert len(regions) >= 13


def _verifier_budget(d: dict, p: Path):
    k = len(d["agregats"])
    for code, c in d["collectivites"].items():
        for a, vals in c["eur"].items():
            assert len(vals) == k
            pop = c["population"].get(a)
            for v, h in zip(vals, c["eur_hab"][a]):
                if v is None or not pop:
                    assert h is None, f"{p} {code} {a}"
                else:
                    assert h == round(v / pop, 2), f"{p} {code} {a} : eur_hab != eur / population"


def test_euros_par_habitant_budgets():
    fichiers = sorted((LOCAL / "budgets" / "communes").glob("*.json")) + [
        LOCAL / "budgets" / "departements.json", LOCAL / "budgets" / "regions.json"]
    for p in fichiers:
        _verifier_budget(_json(p), p)
    for p in sorted((LOCAL / "budgets" / "epci").glob("*.json")):
        d = _json(p)
        _verifier_budget(d, p)
        _verifier_budget({**d, "collectivites": d["bloc_communal_consolide"]}, p)
        assert "flux" in d["methode_bloc_communal"]


def test_euros_par_habitant_fonctions():
    d = _json(LOCAL / "budgets" / "fonctions" / "departements.json")
    for code, x in d["departements"].items():
        for f in x["fonctions"].values():
            for a, vals in f["eur"].items():
                pop = x["population"][a]
                assert f["eur_hab"][a] == [None if v is None else round(v / pop, 2) for v in vals]
    for p in (LOCAL / "budgets" / "fonctions").glob("*.json"):
        if p.name == "departements.json":
            continue
        x = _json(p)
        for f in x["fonctions"].values():
            for a, vals in f["eur"].items():
                assert f["eur_hab"][a] == [local.par_hab(v, x["population"]) for v in vals]


def test_bloc_communal_sans_double_compte():
    """Bloc consolide <= EPCI + communes membres (flux croises retires), quand toutes les communes sont produites."""
    i = local.CLES.index("depenses_fonctionnement")
    vus = 0
    for p in (LOCAL / "budgets" / "communes").glob("*.json"):
        com = _json(p)["collectivites"]
        geo = _json(LOCAL / "geo" / p.name)
        ep = LOCAL / "budgets" / "epci" / p.name
        if not ep.exists():
            continue
        e = _json(ep)
        membres = {}
        for insee, c in geo["communes"].items():
            membres.setdefault(c.get("epci"), []).append(insee)
        for siren, x in e["bloc_communal_consolide"].items():
            if siren not in e["collectivites"] or siren not in membres:
                continue
            a = max(x["eur"])
            ins = membres[siren]
            if not all(a in com.get(c, {}).get("eur", {}) for c in ins):
                continue
            brut = e["collectivites"][siren]["eur"][a][i] + sum(com[c]["eur"][a][i] or 0 for c in ins)
            assert x["eur"][a][i] <= brut * 1.01, f"{siren} {a} : bloc consolide superieur a la somme brute"
            vus += 1
    assert vus >= 5


# --- Personnes physiques (bloquant) ----------------------------------------------------------------------------------


def _aucun_prenom(obj, chemin=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert "prenom" not in _sans_accent(k), f"champ prenom interdit : {chemin}/{k}"
            if k == "categorie_juridique":
                assert sirene.personne_morale(v), f"categorie {v!r} non publiable : {chemin}"
            _aucun_prenom(v, f"{chemin}/{k}")
    elif isinstance(obj, list):
        for v in obj:
            _aucun_prenom(v, chemin)


def test_aucune_personne_physique_nommee():
    dossiers = [p for p in (LOCAL / "decisions").iterdir() if p.is_dir()]
    assert dossiers
    for d in dossiers:
        for p in d.glob("*.json"):
            x = _json(p)
            _aucun_prenom(x, str(p))
            if "lignes" in x:
                c = x["colonnes"]
                i_s, i_cj = c.index("siren"), c.index("categorie_juridique")
                for lg in x["lignes"]:
                    assert sirene.siren_valide(lg[i_s]), f"{p} : SIREN invalide nomme"
                    assert sirene.personne_morale(lg[i_cj]), f"{p} : categorie {lg[i_cj]} nommee"
                    obj = lg[c.index("objet")]
                    assert obj is None or not local.contient_nom_de_personne(obj), f"{p} : nom possible : {obj}"
            for b in x.get("top_beneficiaires", []):
                assert sirene.siren_valide(b["siren"]) and sirene.personne_morale(b["categorie_juridique"])
            for lst in x.get("deliberations_subventions", {}).values():
                for dl in lst:
                    assert not local.contient_nom_de_personne(dl[2]), f"{p} : nom possible : {dl[2]}"


def test_conservation_decisions():
    for p in (LOCAL / "decisions").glob("*/index.json"):
        x = _json(p)
        if "total_source_eur" not in x:
            continue
        publie = sum(a["montant_eur"] for a in x["annees"].values())
        exclus = x["exclus_personnes_physiques_ou_non_identifies"]["montant_eur"]
        assert abs(publie + exclus - x["total_source_eur"]) <= 1 + len(x["annees"]), p
        for a, v in x["annees"].items():
            assert sum(len(_json(p.parent / f)["lignes"]) for f in v["fichiers"]) == v["lignes"]


def test_couverture_decisions_publiee():
    c = _json(LOCAL / "decisions" / "index.json")["couverture"]
    for t in ("commune", "epci", "departement", "region"):
        assert 0 <= c[t]["couvertes_subventions"] <= c[t]["total"]
    assert c["region"]["couvertes_subventions"] >= 2  # Pays de la Loire et Bretagne au moins


def test_region_pdl_vote_et_mandate_et_programmes():
    p = LOCAL / "decisions" / "234400034" / "index.json"
    if not p.exists():
        pytest.skip("Region Pays de la Loire absente de l'entrepot")
    x = _json(p)
    assert x["total_mandate_eur"] > 0 and x["total_source_eur"] > 0
    assert any(v["deliberations"] for v in x["programmes"].values()), "lien programme -> deliberation absent"


# --- Index -----------------------------------------------------------------------------------------------------------


def test_index_coherent():
    ix = _json(LOCAL / "index.json")
    blocs = ix["blocs"]
    assert blocs == local.BLOCS
    for p in sorted((LOCAL / "budgets" / "communes").glob("*.json")):
        b = _json(p)["collectivites"]
        geo = _json(LOCAL / "geo" / p.name)["communes"]
        for insee in geo:
            v = ix["communes"][insee]
            assert v & 1, f"{insee} : geo absent"
            assert bool(v >> blocs.index("budget_commune") & 1) == (insee in b)


def test_exemple_nantes():
    p = LOCAL / "budgets" / "communes" / "44.json"
    if not p.exists():
        pytest.skip("Loire-Atlantique non produite")
    n = _json(p)["collectivites"]["44109"]
    a = max(n["eur"])
    assert n["eur"][a][local.CLES.index("depenses_fonctionnement")] > 3e8
    geo = _json(LOCAL / "geo" / "44.json")["communes"]["44109"]
    assert geo["epci"] == "244400404" and geo["region"] == "52"


# --- Subventions votees : une collectivite sans ligne lue garde sa derniere version publiee (issue #3) ---------------


def test_decisions_collectivite_sans_ligne_lue_garde_sa_version_publiee(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "OUT", tmp_path)
    publie = {"collectivite": {"type": "epci", "code": "243100633", "siren": "243100633", "nom": "SICOVAL"},
              "annees": {"inconnue": {"lignes": 1, "montant_eur": 10.0, "fichiers": ["inconnue.json"]}},
              "lignes_source": 1, "total_source_eur": 10.0, "deliberations_par_annee": {"2024": 5}}
    annee = {"annee": "inconnue", "lignes": [["x"]]}
    ancien = {"243100633": {"index.json": json.dumps(publie).encode(), "inconnue.json": json.dumps(annee).encode()},
              "999999999": {"index.json": json.dumps({"annees": {}}).encode()},        # delibérations seules : rien à garder
              "111111111": {"index.json": json.dumps(publie).encode()}}                 # absente du référentiel : ignorée
    sirens = {"243100633": ("epci", "243100633"), "999999999": ("commune", "1")}
    couverts = {"commune": set(), "epci": set(), "departement": set(), "region": set()}
    resume = {}
    # nouveau passage : seuls des comptes de délibérations pour cette collectivité
    local.dump(tmp_path / "decisions" / "243100633" / "index.json", {"deliberations_par_annee": {"2024": 7}})
    out = local.conserver_publie(ancien, {}, {}, sirens, couverts, resume)
    assert out == ["243100633"] and couverts["epci"] == {"243100633"}
    d = tmp_path / "decisions" / "243100633"
    assert json.loads((d / "inconnue.json").read_text(encoding="utf-8")) == annee
    idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
    assert list(idx["annees"]) == ["inconnue"] and idx["deliberations_par_annee"] == {"2024": 7}   # délibérations du jour
    assert "conservee" in idx and resume["243100633"]["conservee"] is True
    assert resume["243100633"]["annees"] == ["inconnue"] and not (tmp_path / "decisions" / "999999999").exists()
    # une collectivité lue à ce passage n'est jamais touchée
    assert local.conserver_publie(ancien, {}, {"243100633": []}, sirens, couverts, {}) == []


# --- Ce qui manque à l'entrepôt ne retire rien ; ce qui est relu fait foi ---------------------------------------------

MEGALIS_A, MEGALIS_B = "200000001", "200000002"


def _publie(dossier: Path, siren: str, annees: list[str], source: str = "megalis_budgets") -> bytes:
    doc = {"millesime": "Comptes administratifs " + ", ".join(annees), "source": local.SRC[source],
           "fonctions": {"0": {"libelle": "x", "eur": {a: [1, 1] for a in annees},
                               "eur_hab": {a: [None, None] for a in annees}}}}
    local.dump(dossier / f"{siren}.json", doc)
    return (dossier / f"{siren}.json").read_bytes()


def _entrepot_de_poche(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "OUT", tmp_path / "site")
    for nom in ("LAKE", "COLL", "CACHE"):
        monkeypatch.setattr(local, nom, tmp_path / nom)
    (tmp_path / "LAKE").mkdir()
    (tmp_path / "LAKE" / "manifest.json").write_text("{}", encoding="utf-8")


def _fonctions_pilote(tmp_path, budgets: dict[str, list[str]]) -> dict:
    """`budgets` : exercice (un fichier budget-<exercice>.csv chacun) -> SIREN qui y figurent."""
    d = tmp_path / "COLL" / "collectivites_megalis_budgets"
    d.mkdir(parents=True, exist_ok=True)
    for a, sirens in budgets.items():
        lignes = ["BGT_ANNEE,BGT_SIRET,BGT_NOM,BGT_SECTION,BGT_FONCTION,BGT_MTREAL,BGT_NATDEC,BGT_OPBUDG,"
                  "BGT_CODRD,BGT_NATURE"]
        lignes += [f"{a},{s}00012,N,fonctionnement,{f},100,compte administratif,réel,dépense,611"
                   for s in sirens for f in "012"]
        (d / f"budget-{a}.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    sirens = {s: ("epci", s) for s in (MEGALIS_A, MEGALIS_B, "244400404")}
    return local.fonctions_pilote(local.ddb(), ["2025", "2026"], {"communes": [], "epcis": {}}, sirens)


def test_fonctions_source_absente_garde_la_version_publiee(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    d = tmp_path / "site" / "budgets" / "fonctions"
    avant = {MEGALIS_A: _publie(d, MEGALIS_A, ["2024", "2025"]),
             "244400404": _publie(d, "244400404", ["2023", "2024"], "nm_ca")}
    stats = _fonctions_pilote(tmp_path, {})
    assert {s: (d / f"{s}.json").read_bytes() for s in avant} == avant
    assert stats["conservees"] == 2


def test_fonctions_exercice_lu_jamais_ecrase_et_exercice_manquant_repris(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    d = tmp_path / "site" / "budgets" / "fonctions"
    _publie(d, MEGALIS_A, ["2024", "2025"])
    _fonctions_pilote(tmp_path, {"2025": [MEGALIS_A]})   # budget-2024.csv manque
    doc = _json(d / f"{MEGALIS_A}.json")
    assert doc["fonctions"]["0"]["eur"] == {"2024": [1, 1], "2025": [100, 0]}
    assert doc["millesime"] == "Comptes administratifs 2024, 2025"
    assert set(doc["fonctions"]) == {"0", "1", "2"}


def test_fonctions_un_exercice_que_le_fichier_present_ne_donne_plus_sort(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    d = tmp_path / "site" / "budgets" / "fonctions"
    _publie(d, MEGALIS_A, ["2024", "2025"])
    _publie(d, MEGALIS_B, ["2025"])
    stats = _fonctions_pilote(tmp_path, {"2024": [MEGALIS_B], "2025": [MEGALIS_A]})
    assert set(_json(d / f"{MEGALIS_A}.json")["fonctions"]["0"]["eur"]) == {"2025"}
    assert not (d / f"{MEGALIS_B}.json").exists() or "2025" not in _json(d / f"{MEGALIS_B}.json")["fonctions"]["0"]["eur"]
    assert stats["conservees"] == 0


def test_fonctions_fenetre_et_referentiel(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    d = tmp_path / "site" / "budgets" / "fonctions"
    ancien = {f"{s}.json": _publie(d, s, ["2023", "2024"]) for s in (MEGALIS_A, MEGALIS_B)}
    nouveau = _publie(d, MEGALIS_A, ["2024"])
    (d / f"{MEGALIS_B}.json").unlink()
    assert local.conserver_fonctions_publiees(ancien, 2024, {MEGALIS_A: ("epci", MEGALIS_A)}) == []
    assert (d / f"{MEGALIS_A}.json").read_bytes() == nouveau and not (d / f"{MEGALIS_B}.json").exists()


def _delib_publiee(tmp_path, objets=None) -> Path:
    index = tmp_path / "site" / "decisions" / MEGALIS_A / "index.json"
    local.dump(index, {"collectivite": {"type": "epci", "code": MEGALIS_A, "siren": MEGALIS_A}, "annees": {},
                       "deliberations_subventions": objets or {"2025": [["2025-01-15", "a", "Ancien objet", None]]},
                       "deliberations_par_annee": {"2025": 4, "2026": 2}})
    return index


def _delib_lue(tmp_path, annees: list[str], objet="Objet relu"):
    """Un fichier Mégalis par exercice de `annees`, plus les autres fichiers attendus (vides)."""
    for jeu, chemins in local.entrees_locales().items():
        for p in chemins:
            if not jeu.endswith("_deliberations") or (jeu.startswith("decisions_megalis")
                                                      and p.name.split("-")[1][:4] not in annees):
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            vide = ("select '' coll_siret, '' delib_date, '' delib_id, '' delib_matiere_code, '' delib_objet, "
                    "'' delib_url limit 0")
            if p.suffix == ".parquet":
                local.ddb().execute(f"copy ({vide}) to '{p}' (format parquet)")
                continue
            lignes = ["coll_siret,delib_date,delib_id,delib_matiere_code,delib_objet,delib_url"]
            if jeu.startswith("decisions_megalis"):
                lignes.append(f"{MEGALIS_A}00012,{p.name.split('-')[1][:4]}-02-01,b,7.5,{objet},")
            sep = ";" if "pdl" in jeu else ","
            p.write_text("\n".join(l.replace(",", sep) for l in lignes) + "\n", encoding="utf-8")


def _decisions(tmp_path):
    g = {"communes": [], "epcis": {MEGALIS_A: {}}, "departements": {}, "regions": {}}
    local.decisions(local.ddb(), {MEGALIS_A: ("epci", MEGALIS_A)}, g)


def test_deliberations_exercice_lu_jamais_ecrase_et_exercice_manquant_repris(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "sirene_cj", lambda sirens: {})
    index = _delib_publiee(tmp_path)
    _delib_lue(tmp_path, ["2021", "2022", "2023", "2024", "2025"])   # 2026 manque
    _decisions(tmp_path)
    doc = _json(index)
    assert doc["deliberations_par_annee"]["2025"] == 1 and doc["deliberations_par_annee"]["2026"] == 2
    assert [x[2] for x in doc["deliberations_subventions"]["2025"]] == ["Objet relu"]


def test_deliberations_une_collectivite_relue_est_mise_a_jour(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "sirene_cj", lambda sirens: {})
    index = _delib_publiee(tmp_path)
    _delib_lue(tmp_path, ["2021", "2022", "2023", "2024", "2025", "2026"])
    assert local.fichiers_deliberations_manquants() == []
    _decisions(tmp_path)
    doc = _json(index)
    assert doc["deliberations_par_annee"] == {a: 1 for a in ("2021", "2022", "2023", "2024", "2025", "2026")}
    assert "Ancien objet" not in index.read_text(encoding="utf-8")


def test_deliberations_tous_les_fichiers_presents_un_exercice_retire_sort(tmp_path, monkeypatch):
    """Pas de gel : la source a été lue en entier et ne donne plus 2019."""
    _entrepot_de_poche(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "sirene_cj", lambda sirens: {})
    index = _delib_publiee(tmp_path)
    doc = _json(index)
    doc["deliberations_par_annee"]["2019"] = 1
    local.dump(index, doc)
    _delib_lue(tmp_path, ["2021", "2022", "2023", "2024", "2025", "2026"])
    _decisions(tmp_path)
    assert "2019" not in _json(index)["deliberations_par_annee"]


def test_deliberations_reprises_repassent_par_les_filtres(tmp_path, monkeypatch):
    _entrepot_de_poche(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "sirene_cj", lambda sirens: {})
    index = _delib_publiee(tmp_path, {"2026": [["2026-01-01", "1", "Aide à Mme Durand", None],
                                               ["2026-01-02", "2", "Façade au 3 rue des Lilas", None],
                                               ["2026-01-03", "3", "Subvention au club de football", None]]})
    _decisions(tmp_path)   # entrepôt vide : tout est repris
    assert [x[2] for x in _json(index)["deliberations_subventions"]["2026"]] == ["Subvention au club de football"]


def test_index_sans_beneficiaire_nomme_repris_seulement_si_son_jeu_n_est_pas_lu(tmp_path, monkeypatch):
    """Toutes les lignes exclues : `annees` est vide, l'index publié porte pourtant des montants agrégés."""
    monkeypatch.setattr(local, "OUT", tmp_path)
    idx = {"annees": {}, "lignes_source": 82, "total_source_eur": 86719.0, "source": "jeux : un_jeu",
           "deliberations_par_annee": {"2024": 3}}
    ancien = {MEGALIS_A: {"index.json": json.dumps(idx).encode()}}
    sirens = {MEGALIS_A: ("epci", MEGALIS_A)}
    couverts = {"commune": set(), "epci": set(), "departement": set(), "region": set()}
    assert local.conserver_publie(ancien, {}, {}, sirens, couverts, {}, {"un_jeu"}) == []
    assert local.conserver_publie(ancien, {}, {}, sirens, couverts, {}, set()) == [MEGALIS_A]
    doc = _json(tmp_path / "decisions" / MEGALIS_A / "index.json")
    assert doc["total_source_eur"] == 86719.0
    assert doc["deliberations_par_annee"] == {}   # rien de lu ni de repris : pas de recopie à l'aveugle


@pytest.mark.parametrize("suffixe", ["csv", "parquet"])
def test_sources_scdl_d_un_entrepot_sans_colonnes_au_manifeste(tmp_path, monkeypatch, suffixe):
    """`tout.py entrepot` écrit le manifeste sans `colonnes` : les jeux sont reconnus d'après les fichiers."""
    monkeypatch.setattr(local, "LAKE", tmp_path)
    jeu, autre = tmp_path / f"jeu.{suffixe}", tmp_path / f"autre.{suffixe}"
    for p, colonne_cle in ((jeu, "idBeneficiaire"), (autre, "objet")):
        if suffixe == "csv":
            p.write_text(f"idAttribuant;{colonne_cle};montant\n1;2;3\n", encoding="utf-8")
        else:
            local.ddb().execute(f"copy (select '1' idAttribuant, '2' {colonne_cle}, 3 montant) to '{p}' (format parquet)")
    (tmp_path / "manifest.json").write_text(json.dumps(
        {nom: {"fichiers": [{"chemin": str(p)}]} for nom, p in (("un_jeu", jeu), ("un_autre", autre))}), encoding="utf-8")
    assert local.sources_scdl() == [("un_jeu", jeu)]


def test_scdl_annee_d_un_export_parquet_ods(tmp_path):
    """Un portail ODS nomme « ann_e » la colonne « Année » : sans elle, l'année viendrait du nom du fichier."""
    p = tmp_path / "subventions-2018-2020.parquet"
    local.ddb().execute(f"copy (select * from (values (2019, '21180033900882', '52420476500019', 10)) "
                        f"t(ann_e, idattribuant, idbeneficiaire, montant)) to '{p}' (format parquet)")
    assert [r["annee"] for r in local.lire_scdl(local.ddb(), p)] == ["2019"]


# --- Fusion d'intercommunalités servie par l'API géographique avant ses comptes -----------------------------------------


def _geo_publiee(dossier, communes: dict, epcis: dict):
    local.dump(dossier / "geo" / "99.json", {
        "departement": {"code": "99"},
        "communes": {insee: {"nom": insee, "epci": e} for insee, e in communes.items()},
        "epci": {s: {"nom": nom, "population": pop, "departement_siege": "99"} for s, (nom, pop) in epcis.items()}})


def _geo_api(communes: dict, epcis: dict) -> dict:
    return {"communes": [{"code": insee, "nom": insee, "codeDepartement": "99", **({"codeEpci": e} if e else {})}
                         for insee, e in communes.items()],
            "epcis": {s: {"code": s, "nom": s, "population": 1} for s in epcis}}


def _rattachements(g: dict) -> dict:
    assert len(g["communes"]) == len({c["code"] for c in g["communes"]})  # aucune commune comptée deux fois
    return {c["code"]: c.get("codeEpci") for c in g["communes"]}


def test_fusion_sans_comptes_garde_l_ancien_rattachement_puis_le_nouveau(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "OUT", tmp_path)
    _geo_publiee(tmp_path, {"99001": "A", "99002": "B"}, {"A": ("CC A", 10), "B": ("CC B", 20)})
    api = lambda: _geo_api({"99001": "F", "99002": "F", "99003": "F"}, ["F"])

    g = api()
    assert local.garder_anciens_epci(g, {"A", "B"}) == {"F": ["A", "B"]}
    # 99003, absente de la publication (commune nouvelle), n'a pas d'ancien rattachement : celui de l'API
    assert _rattachements(g) == {"99001": "A", "99002": "B", "99003": "F"}
    assert set(g["epcis"]) == {"A", "B", "F"} and g["epcis"]["A"] == {"code": "A", "nom": "CC A", "population": 10}

    g = api()
    g["communes"].pop()
    local.garder_anciens_epci(g, {"A", "B"})
    assert set(g["epcis"]) == {"A", "B"}                  # la nouvelle, sans commune, ne compte pas en plus

    g = api()
    assert local.garder_anciens_epci(g, {"A", "B", "F"}) == {}
    assert _rattachements(g) == {"99001": "F", "99002": "F", "99003": "F"} and set(g["epcis"]) == {"F"}


def test_changement_de_rattachement_hors_fusion_sans_comptes_suit_l_api(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "OUT", tmp_path)
    _geo_publiee(tmp_path, {"99001": "A", "99002": "A", "99003": "SANS"}, {"A": ("CC A", 10), "SANS": ("CC S", 5)})
    # 99001 rejoint une intercommunalité qui a des comptes, 99002 sort de toute intercommunalité, 99003 quitte une
    # intercommunalité qui n'avait pas de comptes non plus
    g = _geo_api({"99001": "C", "99002": None, "99003": "F"}, ["C", "F"])
    assert local.garder_anciens_epci(g, {"A", "C"}) == {}
    assert _rattachements(g) == {"99001": "C", "99002": None, "99003": "F"} and set(g["epcis"]) == {"C", "F"}


def test_premiere_publication_sans_ancien_rattachement(tmp_path, monkeypatch):
    monkeypatch.setattr(local, "OUT", tmp_path)
    g = _geo_api({"99001": "F"}, ["F"])
    assert local.garder_anciens_epci(g, set()) == {} and _rattachements(g) == {"99001": "F"}


@pytest.mark.parametrize("etape", ["index", "decisions"])
def test_commande_locale_applique_les_anciens_rattachements(tmp_path, monkeypatch, etape):
    monkeypatch.setattr(local, "OUT", tmp_path)
    _geo_publiee(tmp_path, {"99001": "A"}, {"A": ("CC A", 10)})
    g = _geo_api({"99001": "F"}, ["F"])
    g["departements"] = {"99": {}}
    vus = []
    monkeypatch.setattr(sys, "argv", ["local.py", etape])
    monkeypatch.setattr(local, "ddb", lambda: None)
    monkeypatch.setattr(local, "annees_ofgl", lambda con: ["2025"])
    monkeypatch.setattr(local, "geo_brut", lambda: g)
    monkeypatch.setattr(local, "epci_siege", lambda con: {"A": "99"})
    monkeypatch.setattr(local, "sirens_collectivites", lambda con, g: vus.append(set(g["epcis"])))
    monkeypatch.setattr(local, "decisions", lambda con, sirens, g: {})
    monkeypatch.setattr(local, "ecrire_index", lambda g, annees: _rattachements(g))
    local.main()
    assert vus == [{"A"}] and _rattachements(g) == {"99001": "A"}
