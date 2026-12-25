"""Volets de pipeline/controle.py (contrôle, représentation d'intérêts, aides aux entreprises) : une source absente ne
retient que son volet, qui garde sa version publiée et sa date. Entrées construites à la main, aucun réseau."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import controle  # noqa: E402
import garde_lignes  # noqa: E402

PUBLICATION = "https://www.ccomptes.fr/fr/publications/la-police-nationale"


def _org(ident, nom, categorie="ASSOC", type_id="RNA"):
    return {"typeIdentifiantNational": type_id, "identifiantNational": ident, "denomination": nom,
            "categorieOrganisation": {"code": categorie, "label": "Association"}, "activites": {}, "exercices": []}


class Monde:
    """Entrepôt et site réduits dans un dossier temporaire ; `produire()` y écrit comme en vrai."""

    def __init__(self, tmp: Path, monkeypatch):
        lac, cache, site = tmp / "lac", tmp / "cache", tmp / "site" / "data"
        lac.mkdir(), cache.mkdir(), site.mkdir(parents=True)
        sortie = site / "controle"
        self.sortie = sortie
        chemins = {"ROOT": tmp, "SITE": site, "SORTIE": sortie, "SORTIE_ROD": sortie / "rod_crtc", "CACHE_CC": cache,
                   "PUBS": cache / "publications.jsonl", "SITEMAP": cache / "plan.xml",
                   "ETAT_COLLECTE": cache / "etat.json", "REFUS": cache / "refus.json",
                   "CACHE_ROD_SIREN": cache / "rod_siren.json", "CACHE_SIRENE": cache / "sirene.json",
                   "HATVP_JSON": lac / "repertoire.json", "HCSP_PDF": lac / "hcsp.pdf",
                   "URSSAF_EXOS": lac / "urssaf.parquet", "META_ROD": lac / "rod.xlsx",
                   "PUBS_2011_2016": lac / "publications.csv"}
        for nom, chemin in chemins.items():
            monkeypatch.setattr(controle, nom, chemin)
        monkeypatch.setattr(controle.sirene, "CACHE", cache / "sirene_partage.json")
        preuves = "\n".join(p for e in controle.ESTIMATIONS for p in e["preuve"])
        monkeypatch.setattr(controle, "texte_pdf", lambda f: preuves if f.exists() else "")
        controle.SITEMAP.write_text(f"<urlset><url><loc>{PUBLICATION}</loc><lastmod>2026-03-01</lastmod></url></urlset>",
                                    encoding="utf-8")
        import duckdb
        import openpyxl
        duckdb.sql("copy (select date '2025-01-01' annee, 'Secteur privé' champ, '1_Allègements' "
                   "grande_categorie_de_mesures, 10.0::double montant_des_exonerations) "
                   f"to '{controle.URSSAF_EXOS}' (format parquet)")
        classeur = openpyxl.Workbook()
        classeur.active.append(["cle"])
        classeur.save(controle.META_ROD)
        controle.HCSP_PDF.write_bytes(b"%PDF")
        self.publications(1)
        self.repertoire(_org("W1", "Organisation Alpha"), _org("W2", "Organisation Beta"))

    def publications(self, n: int):
        lignes = ["a;b;c;d;e;f;g;h;i"] + [f"x;Rapport;2015;mars;;;Publication numero {i};;famille" for i in range(n)]
        controle.PUBS_2011_2016.write_bytes("\n".join(lignes).encode("cp1252"))

    def repertoire(self, *orgs):
        controle.HATVP_JSON.write_text(json.dumps({"publications": list(orgs)}), encoding="utf-8")

    def lire(self, chemin: str) -> dict:
        return json.loads((self.sortie / chemin).read_text(encoding="utf-8"))

    def octets(self, *dossiers: str) -> dict:
        return {f.relative_to(self.sortie).as_posix(): f.read_bytes() for d in dossiers
                for f in ([self.sortie / d] if (self.sortie / d).is_file() else sorted((self.sortie / d).rglob("*.json")))}

    def noms(self) -> list[str]:
        return [o[2] for o in self.lire("lobbying/organisations.json")["organisations"]]

    def autres_publications(self) -> int:
        return len(self.lire("publications/autres.json")["publications"])


@pytest.fixture
def monde(tmp_path, monkeypatch):
    m = Monde(tmp_path, monkeypatch)
    controle.produire()
    assert m.noms() == ["Organisation Alpha", "Organisation Beta"] and m.autres_publications() == 1
    return m


def test_collecte_ccomptes_muet_les_autres_volets_sont_collectes(monde, monkeypatch, capsys):
    """Sans plan du site local et ccomptes.fr muet : les SIREN HATVP et ceux des organismes sont tout de même cherchés."""
    controle.SITEMAP.unlink()
    appels = []

    def muet(url, **k):
        raise RuntimeError(f"{url} injoignable : ConnectionError")
    monkeypatch.setattr(controle, "http_get", muet)
    monkeypatch.setattr(controle, "resoudre_hatvp", lambda *a, **k: appels.append("hatvp"))
    monkeypatch.setattr(controle, "resoudre_siren_rod", lambda *a, **k: appels.append("siren_rod"))
    monkeypatch.setattr(sys, "argv", ["controle.py", "collecter", "--budget", "10"])
    controle.main()
    assert appels == ["hatvp", "siren_rod"]
    import tout
    assert any(tout.RESEAU.search(l) and "non contourn" in l for l in capsys.readouterr().err.splitlines())


def test_collecte_sans_repertoire_hatvp(monde, monkeypatch):
    controle.HATVP_JSON.unlink()
    appels = []
    monkeypatch.setattr(controle, "resoudre_siren_rod", lambda *a, **k: appels.append("siren_rod"))
    monkeypatch.setattr(sys, "argv", ["controle.py", "collecter", "--volets", "hatvp,siren_rod"])
    controle.main()
    assert appels == ["siren_rod"]


@pytest.mark.parametrize("source", ["SITEMAP", "META_ROD", "PUBS_2011_2016"])
def test_source_des_rapports_absente_volet_garde(monde, source, capsys):
    avant = monde.octets("publications", "rod_crtc")
    index = monde.lire("index.json")
    getattr(controle, source).unlink()
    monde.repertoire(_org("W1", "Organisation Alpha"), _org("W2", "Organisation Beta"), _org("W3", "Organisation Gamma"))
    controle.produire()
    assert monde.octets("publications", "rod_crtc") == avant
    assert "Organisation Gamma" in monde.noms()
    nouveau = monde.lire("index.json")
    assert nouveau["controle"] == index["controle"] and nouveau["rod_crtc"] == index["rod_crtc"]
    assert nouveau["volets_conserves"]["controle"]["version_publiee"] == index["millesime"]
    assert "GARDÉ : " in capsys.readouterr().out


@pytest.mark.parametrize("panne", ["absent", "illisible"])
def test_repertoire_absent_lobbying_garde(monde, panne, capsys):
    avant = monde.octets("lobbying")
    influence = monde.lire("index.json")["influence"]
    if panne == "absent":
        controle.HATVP_JSON.unlink()
    else:
        controle.HATVP_JSON.write_text('{"publications": [', encoding="utf-8")
    monde.publications(2)
    controle.produire()
    assert monde.octets("lobbying") == avant
    assert monde.autres_publications() == 2
    index = monde.lire("index.json")
    assert index["influence"] == influence
    assert index["volets_conserves"]["influence"]["version_publiee"] == monde.lire(
        "lobbying/organisations.json")["millesime"]
    assert "GARDÉ : " in capsys.readouterr().out


def test_organisation_sortie_du_repertoire_lobbying_garde(monde, capsys):
    """Rien n'est retiré sans décision, même quand le volet des rapports gagne assez de lignes pour masquer la perte."""
    avant = monde.octets("lobbying")
    monde.repertoire(_org("W1", "Organisation Alpha"), _org("W3", "Organisation Gamma"))
    monde.publications(20)
    controle.produire()
    assert monde.octets("lobbying") == avant and monde.autres_publications() == 20
    sortie = capsys.readouterr().out
    assert "1 organisation(s) publiée(s) absente(s) du répertoire" in sortie and "Organisation Beta" not in sortie


def test_categorie_juridique_non_verifiee_lobbying_garde(monde):
    """Cache SIRENE perdu : une organisation publiée qui ne peut plus être vérifiée n'est pas retirée."""
    siren = _org("123456789", "Organisation Delta", type_id="SIREN")
    controle.CACHE_SIRENE.write_text(json.dumps({"123456789": {"cj": "5710"}}), encoding="utf-8")
    monde.repertoire(_org("W1", "Organisation Alpha"), _org("W2", "Organisation Beta"), siren)
    controle.produire()
    avant = monde.octets("lobbying")
    controle.CACHE_SIRENE.unlink()
    controle.produire()
    assert monde.octets("lobbying") == avant


def test_exclusion_de_confidentialite_toujours_appliquee(monde):
    """Une organisation encore au répertoire mais désormais non nommable (indépendant) ne reste pas publiée."""
    monde.repertoire(_org("W1", "Organisation Alpha"), _org("W2", "Organisation Beta", categorie="AVIND"))
    controle.produire()
    assert monde.noms() == ["Organisation Alpha"]


@pytest.mark.parametrize("source", ["HCSP_PDF", "URSSAF_EXOS"])
def test_source_des_aides_absente_volet_garde(monde, source):
    avant = monde.octets("aides_entreprises.json")
    getattr(controle, source).unlink()
    monde.publications(2)
    controle.produire()
    assert monde.octets("aides_entreprises.json") == avant and monde.autres_publications() == 2


def test_volet_garde_deux_fois_date_inchangee_puis_reprise(monde):
    premiere = monde.lire("index.json")["millesime"]
    controle.SITEMAP.rename(controle.SITEMAP.with_suffix(".x"))
    controle.produire()
    index = monde.lire("index.json")
    index["millesime"] = "Sources collectées au 2099-01-01"
    (monde.sortie / "index.json").write_text(json.dumps(index), encoding="utf-8")
    controle.produire()
    assert monde.lire("index.json")["volets_conserves"]["controle"]["version_publiee"] == premiere
    controle.SITEMAP.with_suffix(".x").rename(controle.SITEMAP)
    controle.produire()
    assert "volets_conserves" not in monde.lire("index.json")


def test_aucune_source_rien_ecrit(monde):
    avant = monde.octets(".")
    for source in (controle.SITEMAP, controle.HATVP_JSON, controle.HCSP_PDF):
        source.unlink()
    with pytest.raises(SystemExit) as e:
        controle.produire()
    import tout
    assert e.value.code == tout.PAR_ID["controle"].code_incomplet == 3
    assert monde.octets(".") == avant


def test_rien_de_publie_comportement_inchange(tmp_path, monkeypatch):
    Monde(tmp_path, monkeypatch)
    controle.HATVP_JSON.unlink()
    with pytest.raises(FileNotFoundError):
        controle.produire()


# --- Exclusions pendant que le volet est gardé, et retrait autorisé vu par la vraie garde ------------------------------

@pytest.fixture
def neuf(tmp_path, monkeypatch):
    """Rien de publié : chaque essai publie lui-même son point de départ."""
    return Monde(tmp_path, monkeypatch)


def _actif(ident, nom, ministere="Justice", domaine="Santé", **k):
    """Organisation avec une dépense déclarée, une activité et une action auprès d'un ministère."""
    action = {"reponsablesPublics": [f"{controle.FONCTION_GOUV} - {ministere}"]}
    activite = {"publicationCourante": {"domainesIntervention": [domaine, "Budget"],
                                        "actionsRepresentationInteret": [action]}}
    return {**_org(ident, nom, **k), "exercices": [{"publicationCourante": {
        "dateFin": "31-12-2025", "montantDepense": "> = 10 000 euros et < 25 000 euros", "activites": [activite]}}]}


ALPHA = _actif("W1", "Organisation Alpha")
BETA = _actif("W2", "Organisation Beta", ministere="Logement", domaine="Impôts")
GAMMA = _actif("W3", "Organisation Gamma")
DELTA = _actif("123456789", "Organisation Delta", type_id="SIREN")


def _publier(neuf, *orgs, cj="5710"):
    controle.CACHE_SIRENE.write_text(json.dumps({"123456789": {"cj": cj}}), encoding="utf-8")
    neuf.repertoire(*orgs)
    controle.produire()


def _agregats(neuf):
    o, m = neuf.lire("lobbying/organisations.json"), neuf.lire("lobbying/ministeres.json")
    index = neuf.lire("index.json")["influence"]
    # ordre des ex aequo indifférent
    return (o["organisations"], o["totaux_par_annee"], sorted(m["cibles"], key=str), sorted(m["domaines"], key=str),
            {k: index[k] for k in ("organisations_publiees", "annee_reference", "depenses_annee_reference", "cibles")})


@pytest.mark.parametrize("exclue,cj", [
    ({**BETA, "categorieOrganisation": {"code": "AVIND", "label": "Avocat"}}, "5710"),
    ({**BETA, "denomination": "Cabinet de M. Untel"}, "5710"),
    (DELTA, "1000"),
])
def test_depart_et_exclusion_au_meme_passage(neuf, exclue, cj, capsys):
    """Le volet est gardé pour la sortie de Gamma ; l'organisation exclue en sort quand même, agrégats compris."""
    avant_exclusion = DELTA if cj == "1000" else BETA
    _publier(neuf, ALPHA, GAMMA)
    attendu = _agregats(neuf)   # ce que donne une production sans l'organisation exclue
    millesime = neuf.lire("lobbying/organisations.json")["millesime"]
    _publier(neuf, ALPHA, avant_exclusion, GAMMA)
    capsys.readouterr()
    _publier(neuf, ALPHA, exclue, cj=cj)
    assert _agregats(neuf) == attendu and neuf.noms() == ["Organisation Alpha", "Organisation Gamma"]
    o = neuf.lire("lobbying/organisations.json")
    assert o["exclus"]["organisations"] == 1 and o["exclus"]["actions"] == 1 and o["millesime"] == millesime
    assert o["retraits_depuis_publication"] == {"organisations": 1, "agregats_approches": 0}
    assert neuf.lire("index.json")["influence"]["exclus"] == 1
    assert "1 organisation(s) exclue(s) retirée(s)" in capsys.readouterr().out
    avant = neuf.octets("lobbying")
    _publier(neuf, ALPHA, exclue, cj=cj)
    assert neuf.octets("lobbying") == avant


def test_exclue_non_verifiee_a_civilite_retiree(neuf):
    """Cache SIRENE perdu et nom désormais refusé : la règle de nom s'applique sans la catégorie juridique."""
    _publier(neuf, ALPHA, DELTA)
    controle.CACHE_SIRENE.unlink()
    neuf.repertoire(ALPHA, {**DELTA, "denomination": "Cabinet de M. Untel"})
    controle.produire()
    assert neuf.noms() == ["Organisation Alpha"]


def test_exclusion_appliquee_meme_sans_aucune_autre_source(neuf):
    """Les trois volets gardés mais une exclusion à appliquer : pas de code 3, qui la ferait annuler par tout.py."""
    _publier(neuf, ALPHA, BETA, GAMMA)
    controle.SITEMAP.unlink(), controle.HCSP_PDF.unlink()
    _publier(neuf, ALPHA, {**BETA, "categorieOrganisation": {"code": "AVIND"}})
    assert neuf.noms() == ["Organisation Alpha", "Organisation Gamma"]


def _passage_garde(neuf, tmp_path, monkeypatch, pertes: dict, *orgs) -> list[str]:
    """Publie, puis rejoue une production jugée par la vraie garde de pipeline/tout.py avec ces entrées `pertes`."""
    import shutil

    import tout
    fichier = tmp_path / "pertes.json"
    fichier.write_text(json.dumps({"pertes": [{"axe": a, "lignes_max": n, "motif": "essai"}
                                              for a, n in pertes.items()]}), encoding="utf-8")
    monkeypatch.setattr(garde_lignes, "AUTORISATIONS", fichier)
    monkeypatch.setattr(tout, "ROOT", tmp_path)
    shutil.copytree(neuf.sortie, tmp_path / "avant" / "site" / "data" / "controle")
    neuf.repertoire(*orgs)
    controle.produire()
    return tout.pertes(tout.PAR_ID["controle"], tmp_path / "avant")


AXE, VOLET = "site/data/controle", "site/data/controle/lobbying"


@pytest.mark.parametrize("pertes", [{}, {VOLET: 1000}, {AXE: 1000}, {VOLET: 1000, AXE: 1}, {VOLET: 1, AXE: 1000}])
def test_autorisation_incomplete_rien_retire_et_la_garde_ne_restaure_pas(neuf, tmp_path, monkeypatch, pertes):
    _publier(neuf, ALPHA, BETA)
    assert _passage_garde(neuf, tmp_path, monkeypatch, pertes, ALPHA) == []
    assert neuf.noms() == ["Organisation Alpha", "Organisation Beta"]


def test_autorisation_documentee_suffit_devant_la_garde(neuf, tmp_path, monkeypatch):
    _publier(neuf, ALPHA, BETA)
    assert _passage_garde(neuf, tmp_path, monkeypatch, {VOLET: 1000, AXE: 1000}, ALPHA) == []
    assert neuf.noms() == ["Organisation Alpha"]


def test_autorisation_ne_couvre_pas_une_categorie_non_verifiee(neuf, tmp_path, monkeypatch):
    _publier(neuf, ALPHA, DELTA)
    controle.CACHE_SIRENE.unlink()
    assert _passage_garde(neuf, tmp_path, monkeypatch, {VOLET: 1000, AXE: 1000}, ALPHA, DELTA) == []
    assert neuf.noms() == ["Organisation Alpha", "Organisation Delta"]


@pytest.mark.parametrize("pertes,refus", [({}, True), ({AXE: 1000}, False)])
def test_exclusion_qui_retire_des_lignes_exige_l_entree_de_l_axe(neuf, tmp_path, monkeypatch, pertes, refus):
    """Sans gain ailleurs, la garde refuse la baisse (toute l'étape est alors restaurée) : la consigne le dit."""
    _publier(neuf, ALPHA, BETA)
    obtenu = _passage_garde(neuf, tmp_path, monkeypatch, pertes, ALPHA,
                            {**BETA, "categorieOrganisation": {"code": "AVIND"}})
    assert bool(obtenu) == refus and all(AXE in r for r in obtenu)
    assert AXE in controle.__doc__ and "restaure" in controle.__doc__
