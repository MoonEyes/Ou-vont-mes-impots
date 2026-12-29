"""Métadonnées des licences : préserver la version déclarée, sans pilotage du pipeline ni données réelles."""
from pathlib import Path
import csv
import io
import json
import re
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import datapackage as D  # noqa: E402


@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte 1.0", "etalab-1.0"),  # libellé présent dans le catalogue
    ("Licence Ouverte v1.0", "etalab-1.0"),
    ("Licence Ouverte (Etalab) 1.0", "etalab-1.0"),
    ("Open License 1.0", "etalab-1.0"),
    ("Open Licence v1.0", "etalab-1.0"),
    ("fr-lo-1.0", "etalab-1.0"),
    ("Etalab 1.0", "etalab-1.0"),
    ("Licence Ouverte 2.0", "etalab-2.0"),
    ("Licence Ouverte 2.0 (document version 1.0)", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; ODbL 1.0", "ODbL-1.0"),  # priorité historique
    ("Eurostat", "eurostat"),
    ("Réutilisation autorisée (décision 2011/833/UE)", "ue-2011-833"),
    ("CC0", "CC0-1.0"),
    ("Licence inconnue", "non-precisee"),
    (None, "non-precisee"),
    ("Licence Ouverte 1.0.1", "non-precisee"),
    ("Licence Ouverte 1.0-beta", "non-precisee"),
    ("Licence Ouverte 1.0rc1", "non-precisee"),
    ("Licence Ouverte 2.0 (document v1.0)", "etalab-2.0"),
    ("Licence Ouverte 2.0 (ancienne v1.0)", "etalab-2.0"),
    ("Licence Ouverte 3.0", "non-precisee"),
    ("Licence Ouverte 3.0 (ancienne v1.0)", "non-precisee"),
    ("Licence Ouverte 2.1", "non-precisee"),
    ("Licence Ouverte 2.0+local", "non-precisee"),
    ("Licence Ouverte 1.0 ; Licence Ouverte 2.0", "non-precisee"),
    ("Licence Ouverte 2.0 ; Etalab 2.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 ; Etalab 3.0", "non-precisee"),
    ("Licence Ouverte v 1.0", "etalab-1.0"),
    ("Licence Ouverte (document v1.0)", "non-precisee"),
    ("Licence Ouverte 1.0 (date 2026)", "etalab-1.0"),
    ("Licence Ouverte (Etalab) 2.0", "etalab-2.0"),
    ("Etalab-3.0", "non-precisee"),
    ("fr-lo-1.0-beta", "non-precisee"),
    ("Licence Ouverte 1.0 beta", "non-precisee"),
    ("Licence Ouverte 1.0 / 2.0", "non-precisee"),
])
def test_version_de_licence_non_substituee(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


@pytest.mark.parametrize("code", list(D.LIBELLES_LICENCE))
def test_licence_canonique_et_libelle_idempotents(code):
    assert D.normaliser_licence(code) == code
    assert D.normaliser_licence(D.LIBELLES_LICENCE[code]) == code


# Fonction de référence exacte à c8f0c0d6, figée pour le contrôle de non-régression, pas une définition juridique.
def _main(brut):
    t = (brut or "").lower()
    if "odbl" in t or "open database" in t:
        return "ODbL-1.0"
    if "eurostat" in t:
        return "eurostat"
    if "2011/833" in t:
        return "ue-2011-833"
    if "cc0" in t or "other-pd" in t or "domaine public" in t:
        return "CC0-1.0"
    if "v1.0" in t and ("ouverte" in t or "open license" in t):
        return "etalab-1.0"
    if any(k in t for k in ("ouverte", "fr-lo", "lov2", "open license", "etalab")):
        return "etalab-2.0"
    if "document" in t and "administratif" in t:
        return "document-administratif"
    return "non-precisee"


@pytest.mark.parametrize("brut", ["Licence Ouverte", "Licence Ouverte (Etalab)", "fr-lo", "lov2", "Licence Ouverte - 2 jeux",
                                   "Licence Ouverte, millésime 2026", "Licence Ouverte (date 2026)"])
def test_absence_de_version_ne_change_pas_le_comportement_de_main(brut):
    assert D.normaliser_licence(brut) == _main(brut)


@pytest.mark.parametrize("alias", ["Licence Ouverte", "Open Licence", "Open License", "Licence Ouverte / Open Licence", "Etalab", "fr-lo"])
@pytest.mark.parametrize("forme", [" version 1.0", " (version 1.0)", " (Etalab) version 1.0", " , version 1.0", " – 1.0", "_1.0", " v 1,0", " 1.0."])
def test_version_unique_apres_normalisation_typographique(alias, forme):
    assert D.normaliser_licence(alias + forme) == "etalab-1.0"


@pytest.mark.parametrize("forme", [" 2.0.", " v2.0.", " (Etalab) 2.0.", " 2.0- Etalab", " 2", " v2", " 2,0"])
def test_version_deux_declaree_sans_recul(forme):
    brut = "Licence Ouverte" + forme
    assert _main(brut) == D.normaliser_licence(brut) == "etalab-2.0"


@pytest.mark.parametrize("version", ["3.0", "version 3.0", "(version 3.0)", "v3", "1.0 / 2.0", "1.0 ou 2.0", "1.0 et 2.0", "1.0, 2.0", "v1.0 or v2.0", "1.0 ; Etalab version 2.0", "1.0-beta", "2.0+local", "1.0.1"])
def test_version_inconnue_ou_contradictoire_pas_de_substitution(version):
    assert D.normaliser_licence("Licence Ouverte " + version) == "non-precisee"


@pytest.mark.parametrize("brut", ["Licence Ouverte - 1 jeu", "Licence Ouverte - 2 jeux", "Licence Ouverte - 2026 exercices", "Licence Ouverte (millésime 2025)"])
def test_un_nombre_de_jeux_ou_date_n_est_pas_une_version(brut):
    assert D.normaliser_licence(brut) == _main(brut)


def test_licences_versionnees_seule_la_version_un_declaree_change():
    racine = Path(__file__).resolve().parents[1]
    # git grep inspecte tous les JSON suivis en code natif ; ne parser que les fichiers qui portent ces clés.
    r = subprocess.run(["git", "grep", "-l", "-z", "-E", r'"(licence|license)"[[:space:]]*:', "--", "*.json", ":!docs/datapackage/**"],
                       cwd=racine, capture_output=True, check=True)
    motif = re.compile(r'(?<!\\)"(?:licence|license)"\s*:\s*("(?:\\.|[^"\\])*")')
    libelles = set()
    for nom in r.stdout.decode().split("\0"):
        if not nom or nom.startswith("docs/datapackage/"):
            continue
        libelles.update(json.loads(m.group(1)) for m in motif.finditer((racine / nom).read_text(encoding="utf-8")))
    assert len(libelles) >= 100, "le contrôle doit couvrir le corpus de licences, pas seulement la fixture"
    ecarts = {(t, _main(t), D.normaliser_licence(t)) for t in libelles if _main(t) != D.normaliser_licence(t)}
    assert ecarts == {("Licence Ouverte 1.0", "etalab-2.0", "etalab-1.0")}


def test_lignee_recalcule_trois_jeux_fictifs_sans_republier(monkeypatch, tmp_path):
    # Trois jeux fictifs, aucun portail et aucune sortie versionnée : construire() ne fait que rendre les textes.
    noms = ["fixture-a", "fixture-b", "fixture-c"]
    versions = ["Licence Ouverte version 1.0", "Open Licence (version 1,0)", "Licence Ouverte – v1.0"]
    sources = [{"id": sid, "titre": sid, "producteur": "éditeur de test", "licence": licence}
               for sid, licence in zip(noms, versions)]
    def ecrire(rel, doc):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path
    ecrire("collecte/catalogue.json", {"sources": sources})
    ecrire("pipeline/sources.json", {})
    ecrire("pipeline/entrees_lac.json", {"etapes": {"fictive": {"sources": dict.fromkeys(noms, {})}}})
    ecrire("datapackage.json", {"resources": []})
    contrat = tmp_path / "docs/contrat_interface.md"
    contrat.parent.mkdir(parents=True, exist_ok=True)
    contrat.write_text("Version du contrat : **1.0**", encoding="utf-8")
    sortie = tmp_path / "sortie"
    sortie.mkdir()
    champs = D.COLONNES_SOURCES
    anciennes = [dict(etape="fictive", source_id=sid, editeur="éditeur de test", titre=sid, url="",
                      licence_source=licence, licence_normalisee="etalab-2.0") for sid, licence in zip(noms, versions)]
    with (sortie / "sources.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=champs); w.writeheader(); w.writerows(anciennes)
    original_csv = (sortie / "sources.csv").read_bytes()
    manifeste = tmp_path / "manifest.json"
    monkeypatch.setattr(D, "ROOT", tmp_path)
    monkeypatch.setattr(D, "SORTIE", sortie)
    monkeypatch.setattr(D, "SITE", tmp_path / "site/data")
    monkeypatch.setattr(D, "SCHEMAS", tmp_path / "schemas")
    monkeypatch.setattr(D, "LIGNEE", tmp_path / "pipeline/lignee.json")
    monkeypatch.setattr(D.reproductible, "MANIFESTE", manifeste)
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767225600")
    # Sans entrepôt, on ne prétend pas renormaliser un CSV déjà produit.
    assert D.lignee() == anciennes
    ecrire("manifest.json", {})
    assert [s["licence_normalisee"] for s in D.lignee()] == ["etalab-1.0"] * 3
    # La famille synthétique existe uniquement dans le dossier temporaire ; le générateur réel groupe les jeux.
    ecrire("site/data/fictive.json", {"millesime": "2026", "source": "fixture"})
    monkeypatch.setattr(D, "fichiers_versionnes", lambda: ["fictive.json"])
    monkeypatch.setattr(D, "familles", lambda f: ([{"nom": "fictive", "motif": "fictive.json", "schema": "fictive.json", "fichiers": f}], []))
    monkeypatch.setattr(D, "etape_de", lambda f: "fictive")
    rendu = D.construire()
    relues = list(csv.DictReader(io.StringIO(rendu["sources.csv"])))
    assert [(s["source_id"], s["licence_source"], s["licence_normalisee"]) for s in relues] == list(zip(noms, versions, ["etalab-1.0"] * 3))
    ressource = next(r for r in json.loads(rendu["datapackage.json"])["resources"] if r["name"] == "fictive")
    assert ressource["sources"][0]["licence_normalisee"] == "etalab-1.0"
    assert [l["name"] for l in ressource["licenses"]] == ["etalab-2.0"]
    assert D.construire() == rendu
    assert (sortie / "sources.csv").read_bytes() == original_csv


@pytest.mark.parametrize("brut", ["Document administratif public, § 1.0", "Notice juridique § 1.0", "Notice juridique § version 2.0"])
def test_un_symbole_original_n_est_pas_un_nom_de_licence(brut):
    assert D.normaliser_licence(brut) == _main(brut)


@pytest.mark.parametrize("version", ["v1.0+", "v1.0..1", "2.0_foo", "1.0_", "1.0.beta", "2.0+", "1.0-", "1.0-beta"])
def test_jeton_version_mal_forme_ne_devient_pas_un_prefixe(version):
    assert D.normaliser_licence("Licence Ouverte " + version) == "non-precisee"


# Le lexer distingue les versions des dates, des noms de fichiers et des notices documentaires.
# Les versions contradictoires sont recherchées dans tout le libellé, pas uniquement après une liaison connue.
@pytest.mark.parametrize("brut,attendu", [
    ("https://www.etalab.gouv.fr/wp-content/uploads/2017/04/ETALAB-Licence-Ouverte-v2.0.pdf", "etalab-2.0"),
    ("https://spdx.org/licenses/etalab-2.0.html", "etalab-2.0"),
    ("Licence Ouverte 2.0 1er janvier 2019", "etalab-2.0"),
    ("Licence Ouverte 1er janvier 2019", "etalab-2.0"),
    ("Licence Ouverte 18/10/2011", "etalab-2.0"),
    ("licence_ouverte_2_0", "etalab-2.0"),
    ("Licence-Ouverte-v2.0.pdf", "etalab-2.0"),
    ("Licence Ouverte 2.0.pdf", "etalab-2.0"),
    ("https://spdx.org/licenses/etalab-2.0.json", "etalab-2.0"),
    ("etalab_2_0", "etalab-2.0"),
    ("Licence Ouverte (Etalab) 1er trimestre 2024", "etalab-2.0"),
    ("Licence Ouverte 1.0 (10/2011)", "etalab-1.0"),
    ("Licence_Ouverte_1_0", "etalab-1.0"),
    ("https://www.data.gouv.fr/Licence-Ouverte-1.0.pdf", "etalab-1.0"),
    ("Licence Ouverte 1.0 puis 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 & 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 + 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 | 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 (puis 2.0)", "non-precisee"),
    ("Licence Ouverte 1.0 à 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 ou la 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 remplacée par la version 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 mise à jour en 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 (2024-12-31)", "etalab-1.0"),
    ("Licence Ouverte 25.12.2018, version 1.0", "etalab-1.0"),
    ("Licence Ouverte 31/01/2022, version 1,0", "etalab-1.0"),
    ("Licence Ouverte 2e semestre 2021, 1_0", "etalab-1.0"),
    ("Licence Ouverte v1.0 en date du 5 février 2015", "etalab-1.0"),
    ("https://example.invalid/2014/10/Etalab-1.0.html?lang=fr", "etalab-1.0"),
    ("https://example.invalid/2020-05-04/licence_ouverte_1_0.json", "etalab-1.0"),
    ("Licence Ouverte 1.0.pdf (2011/10)", "etalab-1.0"),
    ("Licence Ouverte 1.0 (document v2.0)", "etalab-1.0"),
    ("Licence Ouverte 1.0 (ancienne v2.0)", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; Etalab 1_0", "etalab-1.0"),
    ("Licence Ouverte 2.0 au 2e trimestre 2018", "etalab-2.0"),
    ("Licence Ouverte 01.01.2019", "etalab-2.0"),
    ("Licence Ouverte 2019-12-31", "etalab-2.0"),
    ("Licence Ouverte 2.0 (version du document 1.0)", "etalab-2.0"),
    ("Licence Ouverte - 1 jeu", "etalab-2.0"),
    ("Licence Ouverte 2.0 avec 3 documents", "etalab-2.0"),
    ("Licence Ouverte 31/01/2018", "etalab-2.0"),
    ("Licence Ouverte (date 2026)", "etalab-2.0"),
    ("Licence Ouverte 1_0 ;; 2_0", "non-precisee"),
    ("Licence Ouverte v1.0, remplacée ensuite par une version 3.0", "non-precisee"),
    ("Licence Ouverte 2.0 (puis v1.0)", "non-precisee"),
    ("Licence Ouverte 2.0 → 1.0", "non-precisee"),
    ("Licence Ouverte 1.0 + 3.0", "non-precisee"),
    ("Licence Ouverte 2.0.pdf.local", "non-precisee"),
    ("Licence Ouverte 1_0_1", "non-precisee"),
    ("Licence Ouverte v1.0_", "non-precisee"),
    ("Licence Ouverte 2.0-beta", "non-precisee"),
    ("Licence Ouverte 1.0+build", "non-precisee"),
    ("Licence Ouverte (document version 1.0)", "non-precisee"),
    ("Licence Ouverte v1.0 (puis Etalab v3.0)", "non-precisee"),
    ("Licence Ouverte 1.0 puis 1.1 en décembre 2020", "non-precisee"),
])
def test_lexer_version_date_document_et_contradiction(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


def test_licences_versionnees_csv_et_codes_normalises():
    """Contrôler aussi les licences d'origine des CSV et les codes déjà normalisés, sans nouvelle collecte."""
    racine = Path(__file__).resolve().parents[1]
    chemins = subprocess.run(["git", "ls-files", "-z", "*.csv"], cwd=racine, check=True, capture_output=True)
    libelles, codes = set(), set()
    for nom in filter(None, chemins.stdout.decode().split("\0")):
        with (racine / nom).open(encoding="utf-8-sig", newline="") as fichier:
            lecteur = csv.DictReader(fichier)
            if not {"licence_source", "licence_normalisee"} & set(lecteur.fieldnames or []):
                continue
            for ligne in lecteur:
                if "licence_source" in ligne:
                    libelles.add(ligne["licence_source"] or "")
                if "licence_normalisee" in ligne:
                    codes.add(ligne["licence_normalisee"])
    assert "Licence Ouverte 1.0" in libelles
    assert {(s, _main(s), D.normaliser_licence(s)) for s in libelles if _main(s) != D.normaliser_licence(s)} == {
        ("Licence Ouverte 1.0", "etalab-2.0", "etalab-1.0")
    }
    # Les codes historiques restent idempotents, y compris les codes présents sur disque.
    assert codes
    assert all(code in D.LIBELLES_LICENCE and D.normaliser_licence(code) == code for code in codes)


# Le rôle documentaire/historique n'est pas limité aux parenthèses :
# seule une déclaration de version de licence peut provoquer un conflit.
@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte document version 1.0", "non-precisee"),
    ("Licence Ouverte, version du document 1.0", "etalab-2.0"),
    ("Licence Ouverte ancienne v1.0", "non-precisee"),
    ("Licence Ouverte 2.0, document version 1.0", "etalab-2.0"),
    ("Licence Ouverte 2.0, ancienne v1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 remplacée par la version 2.0", "non-precisee"),
    ("Licence Ouverte 1.0, version du document 2.0", "etalab-1.0"),
    ("Licence Ouverte 1.0, document v2.0", "etalab-1.0"),
    ("Licence Ouverte 2.0, notice version : 1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0, précédente notice v2.0", "etalab-1.0"),
    # Complément explicite du document : aucune version de licence déclarée, repli historique.
    ("Licence Ouverte version 1.0 du document", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; version 1.0 de la notice", "etalab-2.0"),
    ("Licence Ouverte 1.0 ; version 2.0 du fichier", "etalab-1.0"),
    ("Licence Ouverte, version : 1.0", "etalab-1.0"),
    ("Licence Ouverte, v=1.0", "etalab-1.0"),
    ("Licence Ouverte version_1_0", "etalab-1.0"),
    ("Licence Ouverte 1.0; document version 2.0; Licence Ouverte 2.0", "non-precisee"),
    ("Licence Ouverte ancienne version 1.0, Licence Ouverte 2.0", "etalab-2.0"),
    ("Licence Ouverte 2.0 (document v1.0), version 1.0 de la notice", "etalab-2.0"),
    ("Licence Ouverte version 1.0 de la licence, version 2.0", "non-precisee"),
    ("Licence Ouverte 1.0, ancienne édition v2.0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; version 2.0 (document)", "non-precisee"),
    ("Licence Ouverte version 1.0 de la licence", "etalab-1.0"),
    ("Licence Ouverte 2.0, notice 2024-12-19", "etalab-2.0"),
    ("Licence Ouverte v-1.0", "non-precisee"),
    ("Licence Ouverte v+2.0", "non-precisee"),
    ("Licence Ouverte version_3_0", "non-precisee"),
    ("Licence Ouverte version : 1.0 puis version : 2.0", "non-precisee"),
])
def test_lexer_role_documentaire_hors_parentheses(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


# Le complément nominal explicite indique l'objet dont on numérote la version.
# Les composantes techniques d'une URL sont de simples métadonnées de localisation.
@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte 1.0 ; version du jeu de données : 2.0", "etalab-1.0"),
    ("Licence Ouverte, version du jeu de données : 3.0", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; version de la source 1.0", "etalab-2.0"),
    ("Etalab 2.0 — version de l'archive : 1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 ; version du catalogue 2.0", "etalab-1.0"),
    ("Licence Ouverte 1.0, version de l'annexe 2.0", "etalab-1.0"),
    ("Licence Ouverte, version 1.0 des données", "etalab-2.0"),
    ("Licence Ouverte, version 1.0 du jeu de données", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; version 1.0 de la source", "etalab-2.0"),
    ("Licence Ouverte 2.0, version de la source 1.0, version de la licence 2.0", "etalab-2.0"),
    ("https://example.invalid/licence-ouverte-1.0.pdf?dataset_version=2.0&download=1", "etalab-1.0"),
    ("Licence Ouverte — ancienne version 1.0", "non-precisee"),
    ("Licence Ouverte 2.0, version 1.0 précédente", "etalab-2.0"),
    ("Licence Ouverte 2.0, version du référentiel : 1.0, version de la licence 2.0", "etalab-2.0"),
    ("Licence Ouverte 1.0, version de l'inventaire communal : 2.0", "etalab-1.0"),
    ("Licence Ouverte 1.0, version de la licence 2.0", "non-precisee"),
    ("Licence Ouverte, version 1.0 de la licence", "etalab-1.0"),
    ("Version 1.0 de la Licence Ouverte", "etalab-1.0"),
    ("Version de la Licence Ouverte 1.0", "etalab-1.0"),
    ("Licence Ouverte version de la licence 1", "etalab-1.0"),
    ("Licence Ouverte 1.0, version du référentiel 2.0, Etalab 2.0", "non-precisee"),
    ("https://etalab.gouv.fr/2017/04/Etalab-1.0.pdf#dataset-version-2.0", "etalab-1.0"),
    ("https://example.invalid/2017/04/Licence-Ouverte-2.0.html?version=1.0", "etalab-2.0"),
    ("https://example.invalid/documents/2024/03/licence-ouverte-v1.0.pdf?download=1", "etalab-1.0"),
    ("Licence Ouverte (version 1.0 des données)", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; version de l'édition 1.0 de la licence", "non-precisee"),
    ("Licence Ouverte 2.0, version de la licence 1.0 de la source", "non-precisee"),
    ("Licence Ouverte version de la licence 2.0 ; version de la source 1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 remplacée par version de la licence 2.0", "non-precisee"),
    ("Licence Ouverte 1.0, version du document : 2.0; version 2.0 de la licence", "non-precisee"),
    ("Licence Ouverte 2.0, version du jeu de données v1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0, version du jeu-de-données v2.0", "etalab-1.0"),
    ("Licence Ouverte 2.0, version de la source version 1.0", "etalab-2.0"),
    ("Licence Ouverte version de la licence v1.0", "etalab-1.0"),
])
def test_lexer_attribution_nominale_version_et_url(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


# Grammaire fermée : seules les versions directement jointes à une déclaration de licence
# ou une liste/provenance explicitement reconnue comptent. Les nombres de la prose ne comptent pas.
@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte compatible avec ODC-BY 1.0", "etalab-2.0"),
    ("Licence Ouverte compatible ODC-BY 1.0", "etalab-2.0"),
    ("Licence Ouverte 2.0 compatible CC-BY 4.0", "etalab-2.0"),
    ("Licence Ouverte 2.0, compatible avec ODC-BY 1.0", "etalab-2.0"),
    ("Licence Ouverte 2.0, compatible OGL 3.0", "etalab-2.0"),
    ("Licence Ouverte (version 1.0 d’octobre 2011)", "etalab-1.0"),
    ("Licence Ouverte version 1.0 de la mission Etalab", "etalab-1.0"),
    ("Licence Ouverte version 1.0 de la DILA", "etalab-1.0"),
    ("Licence Ouverte version 3.0 de la mission Etalab", "non-precisee"),
    ("licence-ouverte-v1-0", "etalab-1.0"),
    ("licence-ouverte-1-0", "etalab-1.0"),
    ("etalab-1-0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ou 2", "non-precisee"),
    ("Licence Ouverte 1 ou 2", "non-precisee"),
    ("Licence Ouverte 1 et 2", "non-precisee"),
    ("Licence Ouverte version 1.0 ou version 2.0 de la mission Etalab", "non-precisee"),
    ("Licence Ouverte 2.0, article 1.1", "etalab-2.0"),
    ("Licence Ouverte 2.0 ; API v3.0", "etalab-2.0"),
    ("Licence Ouverte - API v2.1", "etalab-2.0"),
    ("Licence Ouverte 2.0 (WFS 1.1.0)", "etalab-2.0"),
    ("Licence Ouverte 2.0 - 1.5 Mo", "etalab-2.0"),
    ("Licence Ouverte - 2,5 millions de lignes", "etalab-2.0"),
    ("https://example.org/api/v1/licence-ouverte", "etalab-2.0"),
    ("https://data.gouv.fr/api/1/datasets/licence-ouverte", "etalab-2.0"),
    ("Licence Ouverte 1.0 compatible CC-BY 4.0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; API v3.0", "etalab-1.0"),
    ("Licence Ouverte 2.0 ; format JSON 1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0, article 5.2", "etalab-1.0"),
    ("Licence Ouverte 2.0 - 5,2 Go", "etalab-2.0"),
    ("Licence Ouverte - 3.5 millions de fichiers", "etalab-2.0"),
    ("Licence Ouverte 1.0 — 500 dossiers", "etalab-1.0"),
    ("Licence Ouverte - 1.5 kg", "etalab-2.0"),
    ("Licence Ouverte - version d'API 1.0", "etalab-2.0"),
    ("https://example.invalid/api/3.0/datasets/licence-ouverte", "etalab-2.0"),
    ("https://example.invalid/api/v2.0/etalab-1-0.pdf?version=3.0", "etalab-1.0"),
    ("https://etalab.gouv.fr/api/1.0/document.pdf", "etalab-2.0"),
    ("Licence_Ouverte_v1-0.pdf", "etalab-1.0"),
    ("Etalab-2-0.html", "etalab-2.0"),
    ("Licence Ouverte 1-0 ou 2-0", "non-precisee"),
    ("Licence Ouverte 3-0", "non-precisee"),
    ("Licence Ouverte v1-0-rc", "non-precisee"),
    ("Licence Ouverte 1-0.1", "non-precisee"),
    ("Licence Ouverte 1.0 et v2", "non-precisee"),
    ("Licence Ouverte 1 ou v2.0", "non-precisee"),
    ("Licence Ouverte version 1.0 d’avril 2011", "etalab-1.0"),
    ("Licence Ouverte 1.0 de la mission Etalab", "etalab-1.0"),
    ("Licence Ouverte 1.0 compatible ODC-BY 1.0 ; Licence Ouverte 2.0", "non-precisee"),
    ("Licence Ouverte 2.0 ; version de la licence 1.0", "non-precisee"),
    ("Licence Ouverte 1.0 ; protocole v2.0 ; version 1.0 de la licence", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; version de l'annexe 2.0 ; Etalab 3.0", "non-precisee"),
    ("Licence Ouverte - 1.0 Mo", "etalab-2.0"),
    ("Licence Ouverte 2.0 - 1.0 Mo", "etalab-2.0"),
    ("Licence Ouverte 2.0, document Etalab 1.0", "etalab-2.0"),
    ("Licence Ouverte compatible avec Etalab 1.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 compatible CC-BY version de la licence 4.0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; version de la licence 2.0", "non-precisee"),
    ("La Licence Ouverte 1.0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ; Etalab 2.0", "non-precisee"),
    ("Licence Ouverte - 1.0 documents", "etalab-2.0"),
    ("Licence Ouverte 1.0 compatible ODC-BY 1.0", "etalab-1.0"),
])
def test_licence_version_grammaire_fermee(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


@pytest.mark.parametrize("alias", ["Licence Ouverte", "Open Licence", "Etalab", "fr-lo"])
@pytest.mark.parametrize("separateur", [" ", ":", "=", "-", "_", "/"])
@pytest.mark.parametrize("version,attendu", [
    ("1.0", "etalab-1.0"),
    ("1,0", "etalab-1.0"),
    ("1-0", "etalab-1.0"),
    ("1_0", "etalab-1.0"),
    ("v1.0", "etalab-1.0"),
    ("version 1.0", "etalab-1.0"),
    ("2.0", "etalab-2.0"),
    ("version 2.0", "etalab-2.0"),
])
def test_format_de_version_declaree(alias, separateur, version, attendu):
    assert D.normaliser_licence(f"{alias}{separateur}{version}") == attendu


@pytest.mark.parametrize("brut,attendu", [
    ("Licence Ouverte 1.0 -> 2.0", "non-precisee"),
    ("Licence Ouverte 2.0 -> 1.0", "non-precisee"),
    ("Licence Ouverte 1.0 => 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 remplace 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 -> 1.0", "etalab-1.0"),
    ("Licence Ouverte 1.0->1.0", "etalab-1.0"),
    ("Licence Ouverte 2.0 => 2.0", "etalab-2.0"),
    ("Licence Ouverte 1.0 remplace 1.0", "etalab-1.0"),
    ("Licence Ouverte 1.0 ⇒ 2.0", "non-precisee"),
    ("Licence Ouverte 1.0 <-> 2.0", "non-precisee"),
    ("Licence Ouverte 2.0 ⇔ 2.0", "etalab-2.0"),
    ("Licence Ouverte 3.0 -> 3.0", "non-precisee"),
])
def test_licence_operateurs_transition_equivalents(brut, attendu):
    assert D.normaliser_licence(brut) == attendu


def test_licence_liste_versions_invariante_sur_forme_transition():
    # Même relation syntaxique sous différentes graphies : conflit/valeur inconnue
    # ou version unique, jamais priorité arbitraire au premier ou dernier numéro.
    operateurs = [" -> ", " => ", " → ", " ⇒ ", " <-> ", " ⇔ ", "->", "=>", " remplace ", " remplacée par "]
    for a in ("1.0", "2.0", "3.0"):
        for b in ("1.0", "2.0", "3.0"):
            attendu = "etalab-" + a if a == b and a in ("1.0", "2.0") else "non-precisee"
            for operateur in operateurs:
                assert D.normaliser_licence("Licence Ouverte " + a + operateur + b) == attendu
