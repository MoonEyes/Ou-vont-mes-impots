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
