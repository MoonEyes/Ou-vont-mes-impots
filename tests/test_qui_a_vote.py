"""Qui a voté tes impôts (pipeline/qui_a_vote.py, contrat 2.70) : rattachement impôt <-> texte et filtres (sans
réseau, sans entrepôt), puis contrôles des données publiées dans site/data/qui_a_vote/ (neutralité, personnes,
ordre, avertissements, cohérence avec le simulateur)."""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import qui_a_vote as Q  # noqa: E402
sys.path.insert(0, str(ROOT / "tests"))
from test_neutralite import fautes  # noqa: E402

DATA = ROOT / "site" / "data" / "qui_a_vote"


def imp(cits):
    return set(Q.impots_cites(cits))


# --- Textes constants écrits par le pipeline ----------------------------------------------------------------------------


@pytest.mark.parametrize("nom", ["METHODE", "AVERTISSEMENTS", "REGLE_ORDRE_GROUPES", "REGLE_ORDRE_LISTES",
                                 "REGLE_PERSONNES", "NON_COUVERTS"])
def test_textes_constants_de_methode_neutres(nom):
    """Contrôle à la source : sans attendre la régénération de site/data, mêmes règles que tests/test_neutralite.py."""
    v = getattr(Q, nom)
    textes = [v] if isinstance(v, str) else [x["motif"] if isinstance(x, dict) else x for x in v]
    erreurs = [(raison, t) for t in textes for raison in fautes(t)]
    assert not erreurs, erreurs


# --- Citations d'articles de code --------------------------------------------------------------------------------------


def test_citation_explicite_et_listes():
    c = Q.citations(["I. – Au 1 du I de l’article 197 du code général des impôts, le montant est remplacé.",
                     "Les articles L. 136‑1‑1 et L. 136‑8 du code de la sécurité sociale sont ainsi modifiés :"])
    assert ("CGI", "197") in c and ("CSS", "L. 136-1-1") in c and ("CSS", "L. 136-8") in c


def test_citation_dans_un_bloc_le_code_est_ainsi_modifie():
    c = Q.citations(["I. – Le code général des impôts est ainsi modifié :",
                     "A. – À la première phrase du second alinéa de l’article 196 B, le montant est remplacé ;",
                     "B. – L’article 278‑0 bis est complété par un alinéa ;",
                     "II. – L’article 3 de la loi n° 2020-1721 du 29 décembre 2020 est abrogé."])
    assert ("CGI", "196 B") in c and ("CGI", "278-0 bis") in c
    assert not any(a == "3" for _, a in c)  # la section II ferme le bloc : l'article 3 d'une loi n'est pas du code


def test_gage_et_texte_insere_ignores():
    c = Q.citations(["I. – Au b septies de l’article 279 du code général des impôts, la date est remplacée.",
                     "II. – La perte de recettes pour l’État est compensée à due concurrence par la création d’une "
                     "taxe additionnelle aux droits mentionnés aux articles 575 et 575 A du code général des impôts.",
                     "« Art. L. 321-1. – Les articles L. 312-3 et L. 313-2 du code des impositions sur les biens et "
                     "services sont applicables. »"])
    assert c == [("CGI", "279")]
    assert imp(c) == {"tva"}


@pytest.mark.parametrize("cit, attendu", [
    (("CGI", "197"), {"impot_revenu"}), (("CGI", "204 H"), {"impot_revenu"}), (("CGI", "50-0"), {"impot_revenu"}),
    (("CGI", "158"), set()),                        # article large (dividendes...) : pas un paramètre du simulateur
    (("CGI", "278-0 bis"), {"tva"}), (("CGI", "298 sexdecies H"), {"tva"}), (("CGI", "299"), set()),
    (("CSS", "L. 136-8"), {"csg"}), (("CSS", "L. 136-1-1"), {"csg"}),
    (("CSS", "L. 136-7"), set()),                   # revenus de placement : non appliqués par le simulateur
    (("CIBS", "L. 312-35"), {"accises_energie"}), (("CIBS", "L. 314-4"), {"tabac"}), (("CGI", "575 A"), {"tabac"}),
    (("CIBS", "L. 313-28"), {"alcool"}), (("CSS", "L. 245-9"), {"alcool"}), (("CSS", "L. 245-13"), set()),
    (("CGI", "1388 quinquies"), {"taxe_fonciere"}), (("CGI", "1518 bis"), {"taxe_fonciere"}),
    (("CGI", "1522 bis"), {"teom"}), (("CRDS", "14"), {"crds"}), (("CRDS", "4"), set()),
])
def test_bases_legales_des_impots(cit, attendu):
    assert imp([cit]) == attendu


def test_intitule_nomme_l_impot_mais_pas_sa_destination():
    assert Q.impots_intitule("Indexation sur l’inflation du barème de l’impôt sur le revenu") == ["impot_revenu"]
    assert Q.impots_intitule("Adaptation des tarifs d’accise sur l’électricité") == ["accises_energie"]
    assert Q.impots_intitule("Stabilisation des fractions de taxe sur la valeur ajoutée affectées aux "
                             "collectivités") == []
    assert Q.impots_intitule("Modulation du fonds de compensation pour la taxe sur la valeur ajoutée") == []
    assert Q.impots_intitule("Instauration d'une contribution différentielle sur les hauts revenus") == []
    assert Q.impots_intitule(None) == []


def test_rattacher_article_entier_seulement_si_toutes_les_dispositions_relevent_de_l_impot():
    pur = Q.rattacher(None, ["I. – Le code général des impôts est ainsi modifié :", "1° L’article 197 est modifié ;",
                             "2° L’article 204 H est modifié."])
    assert pur["impot_revenu"]["methode"] == "code_cite" and pur["impot_revenu"]["article_entier"]
    mixte = Q.rattacher(None, ["I. – Le code général des impôts est ainsi modifié :", "1° L’article 197 est modifié ;",
                               "2° L’article 39 AH est abrogé ;", "3° L’article 261 A est modifié."])
    assert set(mixte) == {"impot_revenu", "tva"}
    assert not mixte["impot_revenu"]["article_entier"] and not mixte["tva"]["article_entier"]
    nomme = Q.rattacher("Réduction du plafond de l’abattement d’impôt sur le revenu des pensions",
                        ["I. – Le a du 5 de l’article 158 du code général des impôts est modifié."])
    assert nomme["impot_revenu"]["methode"] == "intitule" and nomme["impot_revenu"]["article_entier"]
    # même numéro en nouvelle lecture : l'intitulé du projet déposé n'est jamais une raison de relier...
    assert Q.rattacher(None, ["Le a du 5 de l’article 158 du code général des impôts est modifié."],
                       intitule_projet="Réduction de l’abattement d’impôt sur le revenu") == {}
    # ... mais il écarte un article d'affectation, même s'il cite le code
    assert Q.rattacher(None, ["L’article L. 312-107 du code des impositions sur les biens et services est modifié."],
                       intitule_projet="Dispositions relatives à l’affectation de ressources à des tiers") == {}


# --- Textes, lectures, scrutins -----------------------------------------------------------------------------------------

PROJET = """<p class="TOC">ARTICLE 2 : Indexation du barème de l’impôt sur le revenu</p>
<p class="TOC">ARTICLE 3 : Autre mesure</p>
<h6>ARTICLE<br/> 2 : Indexation du barème de l’impôt sur le revenu</h6>
<p>(1)</p><p>I. – Le code général des impôts est ainsi modifié :</p><p>A. – L’article 197 est ainsi modifié ;</p>
<p>Exposé des motifs</p><p>Le présent article cite l’article 278 du code général des impôts.</p>
<h6>ARTICLE 3 : Autre mesure</h6><p>L’article 3 de la loi n° 2020-1 est abrogé.</p>
<p>Article 3 bis (nouveau)</p><p>Au I de l’article 1388 du code général des impôts, le taux est modifié.</p>"""


def test_articles_du_texte_intitule_dispositif_sans_expose():
    a = Q.articles_du_texte(PROJET)
    assert a["2"]["intitule"] == "Indexation du barème de l’impôt sur le revenu"
    assert any("197" in l for l in a["2"]["alineas"]) and not any("278" in l for l in a["2"]["alineas"])
    assert "(1)" not in a["2"]["alineas"]
    assert a["3 bis"]["intitule"] is None and Q.rattacher(None, a["3 bis"]["alineas"]).keys() == {"taxe_fonciere"}


def test_lectures_et_etiquettes():
    docs = ["PRJLANR5L17B1906", "PRJLANR5L17B2247", "PRJLANR5L17BTC2400"]
    assert Q.lecture_de(docs, "PRJLANR5L17B1906") == "première lecture"
    assert Q.lecture_de(docs, "PRJLANR5L17B2247") == "nouvelle lecture"
    assert Q.lecture_de(docs, "PRJLANR5L17BTC2400") == "texte de la commission mixte paritaire"
    assert Q.etiquette("premier") == "1" and Q.etiquette("8", " QUATER") == "8 quater"
    assert Q.lecture_scrutin("l'article 5 du projet de loi de finances pour 2026 (nouvelle lecture).") == \
        "nouvelle lecture"
    assert Q.classer_texte("projet de loi de financement de la sécurité sociale pour 2026") == "PLFSS 2026"
    assert Q.classer_texte("projet de loi de finances de fin de gestion pour 2025") == "PLFG 2025"


# --- Quel texte financier un scrutin vise-t-il ? (issue #6 : des scrutins PLFSS rangés en « PLF ») --------------------


def _zip_scrutins(chemin, objets: dict) -> None:
    """Zip minimal au format de l'Assemblée : un scrutin par {numero: libellé de l'objet}."""
    import zipfile
    with zipfile.ZipFile(chemin, "w") as z:
        for num, objet in objets.items():
            z.writestr(f"json/VTANR5L17V{num}.json", json.dumps({"scrutin": {
                "numero": str(num), "dateScrutin": "2025-11-06", "objet": {"libelle": objet},
                "sort": {"code": "rejeté"}, "modePublicationDesVotes": "DecompteNominatif",
                "syntheseVote": {"nombreVotants": "10", "suffragesExprimes": "10",
                                 "decompte": {"pour": "4", "contre": "6", "abstentions": "0", "nonVotants": "0"}}}}))


# Titre réel du scrutin 3472 (Assemblée nationale, 06/11/2025), amendement 224 au PLFSS 2026.
TITRE_3472 = ("l'amendement n° 224 de M. Guedj après l'article 8 du projet de loi de financement de la sécurité "
              "sociale pour 2026 (première lecture).")


def test_scrutin_plfss_reel_ne_devient_pas_un_plf(tmp_path, monkeypatch):
    zip_ = tmp_path / "scrutins.zip"
    _zip_scrutins(zip_, {3472: TITRE_3472})
    monkeypatch.setattr(Q.D, "AN_SCRUTINS", zip_)
    (s,) = Q.scrutins_an()
    assert s["texte"] == "PLFSS 2026" and s["amendement_numero"] == "224" and s["lecture"] == "première lecture"


@pytest.mark.parametrize("titre,attendu", [
    ("projet de loi de finances pour 2026", "PLF 2026"),
    ("Projet de loi de finances pour 2026", "PLF 2026"),
    ("projet de loi de financement de la sécurité sociale pour 2026", "PLFSS 2026"),
    ("PROJET DE LOI DE FINANCEMENT DE LA SÉCURITÉ SOCIALE POUR 2026", "PLFSS 2026"),
    ("projet de loi de financement de la securite sociale pour 2026", "PLFSS 2026"),
    ("projet de loi de financement de la sécurité  sociale pour 2026", "PLFSS 2026"),
    ("projet de loi du financement de la sécurité sociale pour 2026", "PLFSS 2026"),
    ("projet de loi de finances rectificative pour 2025", "PLFR 2025"),
    ("projet de loi de finances de fin de gestion pour 2025", "PLFG 2025"),
    ("projet de loi de financement rectificative de la sécurité sociale pour 2022", "PLFRSS 2022"),
    ("projet de loi de financement de la sécurité sociale rectificative pour 2022", "PLFRSS 2022"),
])
def test_classer_texte_reconnait_chaque_loi_financiere(titre, attendu):
    assert Q.classer_texte(titre) == attendu


@pytest.mark.parametrize("titre", [
    "projet de loi portant approbation des comptes de la sécurité sociale de l'année 2025",
    "projet de loi d'approbation des comptes de la sécurité sociale de l'année 2023",
    "projet de loi relatif aux résultats de la gestion et portant approbation des comptes de l'année 2025",
    "projet de loi de finances de fin des gestion pour 2024",
    "projet de loi de fin de gestion pour 2025",
    "projet de loi spéciale prévue par l'article 45 de la loi organique du 1er août 2001 relative aux lois de finances",
    "projet de loi de finances ou de financement pour 2026",
    "projet de loi de programmation des finances publiques pour 2026",
    "projet de loi de financement des retraites pour 2026",
    "l'article 5 du texte pour 2026",
    "",
])
def test_classer_texte_ecarte_ce_qu_il_ne_sait_pas_nommer(titre):
    assert Q.classer_texte(titre) is None


def test_classer_texte_ne_range_jamais_un_inconnu_en_plf():
    # défaut d'origine : tout ce qui n'était pas « financement… » tombait dans « PLF »
    assert Q.classer_texte("projet de loi de financement de la sécurité sociale pour 2026") == "PLFSS 2026"
    assert Q.classer_texte("projet de loi de financement de la sécurité sociale rectificative pour 2022") == "PLFRSS 2022"
    assert Q.classer_texte("Projet de loi de Financement de la Sécurité sociale pour 2026") == "PLFSS 2026"
    assert Q.classer_texte("projet de loi de finances pour 2026") == "PLF 2026"
    assert Q.classer_texte("projet de loi d'approbation des comptes de la sécurité sociale de l'année 2025") is None


@pytest.mark.parametrize("titre,attendu", [
    # un amendement sur un premier projet non reconnu qui mentionne ensuite un PLF : jamais classé d'après la 2e mention
    ("l'amendement n° 5 du projet de loi relatif à la résilience, modifiant le projet de loi de finances pour 2026 "
     "(première lecture)", None),
    ("l'amendement n° 5 du projet de loi organique relatif aux lois de finances et du projet de loi de finances pour "
     "2026", None),
    # deux mentions de lois financières distinctes : ambigu, rejet
    ("l'amendement n° 5 du projet de loi de finances pour 2026 et du projet de loi de financement de la sécurité "
     "sociale pour 2026", None),
    ("l'amendement n° 5 du projet de loi de finances pour 2025 et du projet de loi de finances pour 2026", None),
    # la même loi nommée deux fois : pas d'ambiguïté
    ("le sous-amendement n° 9 à l'amendement n° 5 du projet de loi de finances pour 2026 (première lecture), "
     "projet de loi de finances pour 2026", "PLF 2026"),
    # espaces multiples, insécables, tabulation, retours à la ligne
    ("l'amendement n° 5 du  projet   de\u00a0loi de\tfinancement\nde la sécurité sociale pour 2026", "PLFSS 2026"),
])
def test_classer_texte_vise_le_premier_projet_de_loi(titre, attendu):
    assert Q.classer_texte(titre) == attendu


@pytest.mark.parametrize("titre,attendu", [
    ("Projet de loi de finances pour 2026", "PLF 2026"),
    ("Projet de loi de financement de la sécurité sociale pour 2026", "PLFSS 2026"),
    ("Projet de loi de financement  de la sécurité   sociale pour 2026", "PLFSS 2026"),
    ("Projet de loi de financement rectificative de la sécurité sociale pour 2022", "PLFRSS 2022"),
    ("Projet de loi de financement de la sécurité sociale rectificative pour 2022", "PLFRSS 2022"),
    ("Projet de loi de finances rectificative pour 2025", "PLFR 2025"),
    ("Projet de loi de finances de fin de gestion pour 2024", "PLFG 2024"),
    # intitulé exact : rien avant, rien après
    ("Projet de loi de finances pour 2026 relatif à autre chose", None),
    ("Rapport sur le projet de loi de finances pour 2026", None),
    ("Projet de loi de finances ou de financement pour 2026", None),
    ("Projet de loi portant approbation des comptes de la sécurité sociale pour 2025", None),
    ("", None),
])
def test_classer_texte_intitule_exact(titre, attendu):
    assert Q.classer_texte(titre, exact=True) == attendu


def _zip_dossiers(chemin, titres: dict) -> None:
    import zipfile
    with zipfile.ZipFile(chemin, "w") as z:
        for uid, titre in titres.items():
            z.writestr(f"json/dossierParlementaire/{uid}.json", json.dumps(
                {"dossierParlementaire": {"uid": uid, "titreDossier": {"titre": titre}}}))
        z.writestr("json/autre/x.json", "{}")


def test_dossiers_classe_comme_les_scrutins_y_compris_la_forme_rectificative(tmp_path, monkeypatch):
    zip_ = tmp_path / "dossiers.zip"
    _zip_dossiers(zip_, {
        "DLR1": "Projet de loi de finances pour 2026",
        "DLR2": "Projet de loi de financement de la sécurité sociale pour 2026",
        "DLR3": "Projet de loi de financement rectificative de la sécurité sociale pour 2027",
        "DLR4": "Projet de loi de financement de la sécurité sociale rectificative pour 2028",
        "DLR5": "Projet  de loi de finances  de fin de gestion pour 2024",
        "DLR6": "Projet de loi portant approbation des comptes de la sécurité sociale pour 2025",
        "DLR7": "Projet de loi relatif à la résilience, et projet de loi de finances pour 2026",
        "DLR8": "Projet de loi de finances pour 2026 et diverses dispositions",
    })
    monkeypatch.setattr(Q.D, "AN_DOSSIERS", zip_)
    assert Q.dossiers() == {"DLR1": "PLF 2026", "DLR2": "PLFSS 2026", "DLR3": "PLFRSS 2027", "DLR4": "PLFRSS 2028",
                            "DLR5": "PLFG 2024"}


@pytest.mark.parametrize("intitule,attendu", [
    ("Projet de loi de finances pour 2025", "PLF 2025"),
    ("Projet de loi de financement de la sécurité sociale pour 2026", "PLFSS 2026"),
    ("Projet de loi de financement rectificative de la sécurité sociale pour 2025", "PLFRSS 2025"),
    ("Projet de loi de finances de fin de gestion pour 2024", "PLFG 2024"),   # fin de gestion 2024 : dans la période
    ("Projet de loi de finances rectificative pour 2024", "PLFR 2024"),
    ("Projet de loi de finances pour 2024", None),                            # avant la période du Sénat repris
    ("Projet de loi de financement de la sécurité sociale pour 2024", None),
    ("Projet de loi de finances pour 2025 (nouvelle lecture)", None),
    ("Projet de loi portant approbation des comptes de la sécurité sociale pour 2025", None),
    (None, None),
])
def test_texte_du_senat_aligne_sur_la_classification_commune(intitule, attendu):
    assert Q.texte_senat_retenu(intitule) == attendu


def test_scrutins_ecartes_sont_comptes_pas_avales(tmp_path, monkeypatch):
    zip_ = tmp_path / "scrutins.zip"
    _zip_scrutins(zip_, {
        1: TITRE_3472,
        2: "l'amendement n° 3 du projet de loi de fin de gestion pour 2025 (texte de la commission mixte paritaire).",
        3: "l'amendement n° 4 du projet de loi de finances de fin des gestion pour 2024 (première lecture).",
        4: "l'amendement n° 5 du projet de loi relatif à la résilience des infrastructures critiques (première lecture).",
    })
    monkeypatch.setattr(Q.D, "AN_SCRUTINS", zip_)
    retenus, ecartes = Q.lire_scrutins()
    assert [s["numero"] for s in retenus] == [1]
    # financier mais non reconnu : écarté et compté ; sans rapport avec les lois financières : ni l'un ni l'autre
    assert sorted(e["numero"] for e in ecartes) == [2, 3]
    assert all(e["motif"] for e in ecartes)


def test_scrutin_au_libelle_a_espaces_multiples_est_lu_et_l_ambigu_ecarte(tmp_path, monkeypatch):
    zip_ = tmp_path / "scrutins.zip"
    _zip_scrutins(zip_, {
        1: "l'amendement n° 224 de M. Guedj après l'article 8 du  projet   de\u00a0loi de financement  de la sécurité "
           "sociale pour 2026 (première lecture).",
        2: "l'amendement n° 5 du projet de loi relatif à la résilience, modifiant le projet de loi de finances pour "
           "2026 (première lecture).",
        3: "l'amendement n° 6 du projet de loi de finances pour 2026 et du projet de loi de financement de la sécurité "
           "sociale pour 2026 (première lecture).",
    })
    monkeypatch.setattr(Q.D, "AN_SCRUTINS", zip_)
    retenus, ecartes = Q.lire_scrutins()
    assert [(s["numero"], s["texte"], s["amendement_numero"]) for s in retenus] == [(1, "PLFSS 2026", "224")]
    assert sorted(e["numero"] for e in ecartes) == [2, 3]


# --- Un vote n'est présenté comme un vote sur un impôt que si le texte voté porte d'abord sur lui (issue #6) ----------

# Alinéas réels (textes publics de l'Assemblée) du scrutin 8999 : l'amendement 690 crée une provision fiscale
# (article 73 F du CGI) ; la CSG n'y figure que par un renvoi, la mise à jour d'une référence.
AMDT_690 = [
    "I. – Après l’article 73 E du code général des impôts, il est inséré un article 73 F ainsi rédigé :",
    "« Art. 73 F. – En cas d’affection de longue durée, les exploitants agricoles peuvent pratiquer une provision. »",
    "II. – Au premier alinéa du A du I de l’article L. 136-4 du code de la sécurité sociale, la référence : « 73 E » "
    "est remplacée par la référence : « 73 F ».",
    "III. – La perte de recettes pour l’État est compensée à due concurrence par la création d’une taxe additionnelle.",
]
# Scrutin 4663 : l'article 42 (congé de naissance) ne touche L. 136-8 que par un alinéa, parmi 12 dispositions de code.
ARTICLE_42 = (["V. – Le code de la sécurité sociale est ainsi modifié :",
               "1° Au b du 1° du II de l’article L. 136-8, les mots : « de l’enfant » sont remplacés par les mots : "
               "« et du congé supplémentaire de naissance » ;"]
              + [f"{n}° L’article L. {c} est ainsi modifié : le mot « x » est remplacé par le mot « y » ;"
                 for n, c in enumerate(("168-7", "168-10", "223-1", "330-1", "331-9", "333-3", "351-3", "531-9",
                                        "532-2", "544-9", "623-2"), start=2)])


def test_role_alinea_distingue_modification_coordination_et_renvoi():
    assert Q.role_alinea(AMDT_690[2]) == "coordination"
    assert Q.role_alinea(ARTICLE_42[1]) == "modifie"
    assert Q.role_alinea("L’article 197 du code général des impôts est ainsi modifié :") == "modifie"
    assert Q.role_alinea("II. – Le présent article s’applique aux cessions de terrains à bâtir définis au 1° du 2 de "
                         "l’article 257 du code général des impôts à compter du 1er janvier 2026.") == "renvoi"
    assert Q.role_alinea("Pour l’assiette de la contribution prévue à l’article L. 136-1 du code de la sécurité "
                         "sociale, la déduction est réintégrée.") == "renvoi"
    # un verbe de modification dans un texte inséré entre guillemets n'est pas une modification de l'article cité
    assert Q.role_alinea("Le montant visé à l’article 197 du code général des impôts est « supprimé ».") == "renvoi"
    # remplacer un taux n'est pas une coordination de référence
    assert Q.role_alinea("Au I de l’article 197, le taux : « 11 % » est remplacé par le taux : « 12 % ».") == "modifie"


def test_scrutin_8999_une_coordination_de_reference_ne_fait_pas_un_vote_sur_la_csg():
    assert ("CSS", "L. 136-4") in Q.citations(AMDT_690)          # la citation existe : c'est son rôle qui compte
    assert ("CSS", "L. 136-4") not in Q.citations_modifiees(AMDT_690)
    ok, motif = Q.objet_de_l_impot("csg", AMDT_690)
    assert not ok and "renvoi ou une coordination" in motif
    cible = {"csg": {"methode": "code_cite", "preuves": ["article L. 136-4 du code de la sécurité sociale"]}}
    assert Q.impots_du_vote(cible, AMDT_690) == ({}, {"csg": motif})


# Alinéas réels du scrutin 4997 (article 27 septies du PLF 2026, nouvelle lecture) : l'article CRÉE l'article 1382 J
# (exonération de taxe foncière des serres). L'alinéa d'introduction ne dit pas « l'article 1382 J du code » : le code
# est nommé plus tôt dans la phrase.
ARTICLE_27_SEPTIES = [
    "I. – Le B du I de la section 2 du chapitre Ier du titre Ier de la deuxième partie du livre Ier du code général "
    "des impôts est complété par un article 1382 J ainsi rédigé :",
    "« Art. 1382 J. – Les communes peuvent, par délibération prise dans les conditions définies à l’article 1639 A bis, "
    "exonérer de taxe foncière sur les propriétés bâties les bâtiments mentionnés au a du 6° de l’article 1382. »",
    "II. – Par dérogation au I de l’article 1639 A bis du code général des impôts, pour les impositions établies au "
    "titre de 2026, les communes peuvent délibérer jusqu’au 28 février 2026, pour instituer l’exonération mentionnée à "
    "l’article 1382 J du même code, dans sa rédaction résultant du I du présent article.",
]
# Scrutin 9373 (article 8 du PLF 2027) : prolonge de 2026 à 2030 des exonérations de taxe foncière. L'alinéa dit « la
# référence à l'année : « 2026 » est remplacée par la référence à l'année : « 2030 » » : c'est un changement de fond.
ARTICLE_8_PLF_2027 = [
    "I. – Le code général des impôts est ainsi modifié :",
    "1° La section V du chapitre II bis est complétée par un article 223 WF ter ainsi rédigé :",
    "« Art. 223 WF ter. – Par dérogation aux II et III de l’article 223 WF, sont exclus du calcul du résultat : »",
    "2° A la fin des premier et second alinéas du I ter de l’article 1384 A, au II de l’article 1384 C bis et à la fin "
    "de la seconde phrase du premier alinéa de l’article 1384 D, la référence à l’année : « 2026 » est remplacée par "
    "la référence à l’année : « 2030 ».",
    "II. – A la première phrase du troisième alinéa de l’article L. 2335-3 du code général des collectivités "
    "territoriales, la référence à l’année : « 2026 » est remplacée par la référence à l’année : « 2030 ».",
]


def test_scrutin_4997_un_alinea_qui_cree_un_article_modifie_cet_article():
    assert ("CGI", "1382 J") in Q.citations_modifiees(ARTICLE_27_SEPTIES)
    ok, motif = Q.objet_de_l_impot("taxe_fonciere", ARTICLE_27_SEPTIES)
    assert ok, motif
    # le renvoi du II (article 1639 A bis) reste un renvoi : il ne compte pas dans les dispositions modifiées
    assert ("CGI", "1639 A bis") not in Q.citations_modifiees(ARTICLE_27_SEPTIES)


@pytest.mark.parametrize("alinea", [
    "Il est inséré, dans le code général des impôts, un article 1382 J ainsi rédigé :",
    "Le chapitre Ier du code général des impôts est complété par un article 1382 J.",
    "Le code général des impôts est complété par un article 1382 J ainsi rédigé :",
])
def test_creation_d_un_article_formulations(alinea):
    assert Q.citations_modifiees([alinea]) == [("CGI", "1382 J")]


def test_creation_d_un_article_d_un_autre_code_ou_d_une_loi_n_est_pas_du_code_de_l_impot():
    assert Q.citations_modifiees(["Le code de la construction et de l’habitation est complété par un article "
                                  "1382 J ainsi rédigé :"]) == []
    assert Q.citations_modifiees(["La loi n° 2020-1721 est complétée par un article 12 de la présente loi."]) == []
    # sans code nommé, ni dans la phrase ni dans le bloc : rien n'est attribué par déduction
    assert Q.citations_modifiees(["Il est inséré un article 1382 J ainsi rédigé :"]) == []


def test_scrutin_9373_remplacer_une_annee_est_une_modification_de_fond_pas_une_coordination():
    assert Q.role_alinea(ARTICLE_8_PLF_2027[3]) == "modifie"
    mod = Q.citations_modifiees(ARTICLE_8_PLF_2027)
    assert {("CGI", "1384 A"), ("CGI", "1384 C bis"), ("CGI", "1384 D")} <= set(mod)
    ok, motif = Q.objet_de_l_impot("taxe_fonciere", ARTICLE_8_PLF_2027)
    assert ok, motif


@pytest.mark.parametrize("alinea", [
    "Au II de l’article 1384 C bis, la référence à l’année : « 2026 » est remplacée par la référence à l’année : « 2030 ».",
    "Au II de l’article 1384 C bis, la référence : « 2026 » est remplacée par la référence : « 2030 ».",
    "Au II de l’article 1384 C bis, la référence à la date : « 31 décembre 2026 » est remplacée par la référence à la "
    "date : « 31 décembre 2028 ».",
    "Au I de l’article 197, la référence au taux : « 11 % » est remplacée par la référence au taux : « 12 % ».",
    "Au I de l’article 197, la référence : « 11 % » est remplacée par la référence : « 12 % ».",
    "Au 2 de l’article 197, la référence au montant : « 1 000 € » est remplacée par la référence au montant : « 1 200 € ».",
])
def test_remplacer_une_annee_une_date_un_taux_ou_un_montant_n_est_jamais_une_coordination(alinea):
    assert Q.role_alinea(alinea) == "modifie"


@pytest.mark.parametrize("alinea", [
    "Au premier alinéa du A du I de l’article L. 136-4 du code de la sécurité sociale, la référence : « 73 E » est "
    "remplacée par la référence : « 73 F ».",
    "Au II de l’article 1384 C bis, la référence : « 1383 » est remplacée par la référence : « 1384 ».",
    "Au II de l’article 1384 C bis, après la référence : « 1383 », est insérée la référence : « 1383 A ».",
    "Au II de l’article 1384 C bis, les références : « 1383 et 1383 A » sont supprimées.",
])
def test_une_vraie_coordination_de_reference_reste_ecartee(alinea):
    assert Q.role_alinea(alinea) == "coordination"
    assert Q.citations_modifiees([alinea]) == []


def test_inserer_des_mots_apres_une_reference_est_une_modification_de_redaction():
    """La référence n'est ici que le repère (« après la référence : « 4 »,») : ce qui est inséré, ce sont des mots qui
    étendent la règle à un nouveau cas (scrutin 8740, article 194). Ce n'est pas la mise à jour d'une référence."""
    alinea = ("À la première phrase du quatrième alinéa du I de l’article 194, après la référence : « 4 », sont "
              "insérés les mots : « ou du deuxième alinéa du 5 ».")
    assert Q.role_alinea(alinea) == "modifie"
    assert Q.citations_modifiees(["I. – Le code général des impôts est ainsi modifié :", alinea]) == [("CGI", "194")]


# Alinéas réels (textes publics de l'Assemblée). Scrutin 8740 (amendement Rixain, imposition distincte des couples) :
# le fond est l'article 6 du CGI (foyer fiscal), hors des bases de l'impôt sur le revenu, mais le texte modifie aussi
# l'article 194 (quotient familial), qui en fait partie : le vote touche l'impôt en partie.
AMDT_RIXAIN = [
    "I. – Le code général des impôts est ainsi modifié :",
    "1° L’article 6 est ainsi modifié :",
    "a) Le 1 est complété par un alinéa ainsi rédigé :",
    "« Les personnes mariées peuvent choisir, sur option, d’être soumises à une imposition distincte. » ;",
    "2° À la première phrase du quatrième alinéa du I de l’article 194, après la référence : « 4 », sont insérés les "
    "mots : « ou du deuxième alinéa du 5 ».",
]
# Scrutin 4071 (article 27 du PLF 2026) : le fond est la neutralisation des valeurs locatives (1518 A quinquies,
# 1518 A quinquies A, 1518 A sexies) ; les articles 1382-0 et 1388-0 des bases de la taxe foncière y sont modifiés
# (mention de rédaction) : le vote touche la taxe foncière en partie.
ARTICLE_27_PLF_2026 = [
    "I. – Le code général des impôts est ainsi modifié :",
    "A. – Le 2° du II de l’article 1382-0 est complété par les mots : « dans sa rédaction résultant de l’article 63 de "
    "la loi de finances pour 2025 » ;",
    "B. – Le 2° du II de l’article 1388-0 est complété par les mots : « dans sa rédaction résultant de l’article 63 de "
    "la loi de finances pour 2025 » ;",
    "C. – Au 3° du II de l’article 1468 bis, les mots : « du III » sont remplacés par les mots : « de l’article »;",
    "D. – Au 2° du II de l’article 1516, le mot : « annuelle » est supprimé ;",
    "E. – L’article 1518 A quinquies est ainsi modifié :",
    "F. – Après l’article 1518 A quinquies, il est inséré un article 1518 A quinquies A ainsi rédigé :",
    "G. – Le III de l’article 1518 A sexies est remplacé par les dispositions suivantes :",
    "H. – La section VI bis est abrogée.",
]
# Scrutin 3462 (amendement Wauquiez) : exclut les heures supplémentaires de l'assiette de la CSG (III de l'article
# L. 136-1-1) et coordonne trois articles hors de la CSG (L. 241-17, L. 241-18, L. 241-18-1).
AMDT_878 = [
    "I. – Le code de la sécurité sociale est ainsi modifié :",
    "1° Le III de l’article L. 136-1-1 est complété par un 9° ainsi rédigé :",
    "« 9° a) Les rémunérations versées aux salariés au titre des heures supplémentaires de travail ; »",
    "2° L’article L. 241-17 est ainsi modifié :",
    "a) Le premier alinéa du I est complété par les mots : « les rémunérations mentionnées aux a à j du 9° du III de "
    "l’article L. 136-1-1 » ;",
    "3° À la fin du second alinéa du I de l’article L. 241-18 et au second alinéa du I de l’article L. 241-18-1, les "
    "mots : « aux 1° à 3° du I de l’article L. 241-17 » sont remplacés par les mots : « aux a à c du 9° du III de "
    "l’article L. 136-1-1 ».",
    "II. – La perte de recettes pour les organismes de sécurité sociale est compensée à due concurrence par la "
    "majoration de l’accise sur les tabacs prévue au chapitre IV du titre Ier du livre III du code des impositions "
    "sur les biens et services.",
]


def test_decision_du_21_12_un_vote_qui_modifie_vraiment_un_article_de_l_impot_est_rattache():
    """Décision de Benjamin (21/12/2026) : plus de seuil du tiers. 3462, 8740, 4071 et 4663 sont rattachés."""
    for impot, alineas in (("csg", AMDT_878), ("impot_revenu", AMDT_RIXAIN), ("taxe_fonciere", ARTICLE_27_PLF_2026),
                           ("csg", ARTICLE_42)):
        ok, motif = Q.objet_de_l_impot(impot, alineas)
        assert ok, (impot, motif)


def test_en_partie_donne_le_passage_qui_modifie_l_impot_et_se_tait_quand_le_texte_ne_porte_que_sur_lui():
    p = Q.en_partie_de_l_impot("csg", AMDT_878)
    assert p and "L. 136-1-1" in p and "L. 241-17" not in p
    p = Q.en_partie_de_l_impot("impot_revenu", AMDT_RIXAIN)
    assert p and "article 194" in p and "article 6" not in p
    p = Q.en_partie_de_l_impot("taxe_fonciere", ARTICLE_27_PLF_2026)
    assert p and "1382-0" in p and "1388-0" in p and "1516" not in p
    p = Q.en_partie_de_l_impot("csg", ARTICLE_42)
    assert p and "L. 136-8" in p and "168-7" not in p
    # tout le texte porte sur l'impôt : pas de mention
    assert Q.en_partie_de_l_impot("csg", ["I. – L’article L. 136-8 du code de la sécurité sociale est ainsi modifié :",
                                          "1° Le II est complété par un 3° ainsi rédigé :"]) is None
    # aucune disposition de l'impôt modifiée : pas de rattachement, donc pas de passage
    assert Q.en_partie_de_l_impot("csg", AMDT_690) is None


def test_le_passage_est_borne_et_ne_contient_que_du_texte_officiel():
    long = ["I. – Le code général des impôts est ainsi modifié :"] + [
        f"{n}° À l’article 197, le mot : « a » est remplacé par le mot : « b », {'x' * 120} ;" for n in range(1, 6)
    ] + ["II. – L’article 1 du code général des impôts est abrogé."]
    p = Q.en_partie_de_l_impot("impot_revenu", long)
    assert p and len(p) <= 420 and "\u2014" not in p


def test_les_vraies_coordinations_et_les_renvois_restent_ecartes_quel_que_soit_le_reste_du_texte():
    ok, motif = Q.objet_de_l_impot("impot_revenu", ["I. – Le code général des impôts est ainsi modifié :",
                                                    "1° L’article 6 est abrogé ;",
                                                    "2° À l’article 194, la référence : « 4 » est remplacée par la "
                                                    "référence : « 5 »."])
    assert not ok and "renvoi ou une coordination" in motif


def test_un_texte_qui_porte_sur_l_impot_reste_retenu_et_sans_mention():
    amdt = ["I. – L’article L. 136-8 du code de la sécurité sociale est ainsi modifié :",
            "1° Le II est complété par un 3° ainsi rédigé :", "« 3° Un taux de 0,25 % s’applique. »",
            "II. – La perte de recettes est compensée à due concurrence par une taxe additionnelle."]
    assert Q.objet_de_l_impot("csg", amdt)[0] and Q.en_partie_de_l_impot("csg", amdt) is None
    # aucun article de code de l'impôt modifié : pas un vote sur lui, même sans renvoi
    ok, motif = Q.objet_de_l_impot("csg", ["L’article L. 241-1 du code de la sécurité sociale est abrogé."])
    assert not ok and "aucune disposition" in motif


def test_aucune_regle_du_tiers_ni_disposition_accessoire():
    """Un seul article de l'impôt parmi beaucoup d'autres suffit : le vote est rattaché, jamais écarté pour accessoire."""
    beaucoup = ["I. – Le code de la sécurité sociale est ainsi modifié :", "1° L’article L. 136-1 est abrogé ;"] + [
        f"{n}° L’article L. 241-{n} est abrogé ;" for n in range(2, 40)]
    ok, motif = Q.objet_de_l_impot("csg", beaucoup)
    assert ok and "accessoire" not in motif
    assert Q.en_partie_de_l_impot("csg", beaucoup)
    assert "tiers" not in Q.METHODE and "accessoire" not in Q.METHODE


def test_intitule_officiel_qui_nomme_l_impot_suffit():
    cible = {"impot_revenu": {"methode": "intitule", "preuves": ["intitulé officiel : « Indexation du barème »"]}}
    assert Q.impots_du_vote(cible, ["Le barème est indexé."]) == (cible, {})
    # amendement qui vise un article dont l'intitulé nomme l'impôt : l'objet déclaré de l'article suffit
    vise = {"impot_revenu": {"methode": "article_vise", "preuves": ["amendement à l'article 2"]}}
    art = {"rattachement": {"impot_revenu": {"methode": "intitule_et_code_cite"}}, "alineas": ["I. – L'article 197 est."]}
    assert Q.impots_du_vote(vise, ["Supprimer cet article."], art) == (vise, {})
    # sans intitulé : l'objet de l'article visé est jugé comme celui d'un texte voté
    art_div = {"rattachement": {"impot_revenu": {"methode": "code_cite"}}, "alineas": ARTICLE_42}
    gardes, refus = Q.impots_du_vote({"csg": {"methode": "article_vise", "preuves": []}}, ["Supprimer cet article."],
                                     art_div)
    assert refus == {} and "L. 136-8" in gardes["csg"]["en_partie"]          # l'article ne touche la CSG qu'en partie


def _scrutin(num, **kw):
    return {"numero": num, "date": "2025-12-05", "texte": "PLFSS 2026", "lecture": "nouvelle lecture",
            "objet": f"scrutin {num}", "article": None, "amendement_numero": None, **kw}


def test_retenir_scrutins_ecarte_les_renvois_et_marque_les_votes_en_partie():
    uid = "PRJLANR5L17B2141"
    textes = {uid: {"cle": "PLFSS 2026", "lecture": "nouvelle lecture", "articles": {
        "42": {"intitule": None, "alineas": ARTICLE_42}, "6": {"intitule": None, "alineas": [
            "I. – L’article L. 136-8 du code de la sécurité sociale est ainsi modifié :"]}}}}
    ratt = {(uid, "42"): Q.rattacher(None, ARTICLE_42), (uid, "6"): Q.rattacher(None, textes[uid]["articles"]["6"]["alineas"])}
    assert ratt[(uid, "42")]["csg"]["methode"] == "code_cite"          # le rattachement candidat existe bien
    amdt = {"uid": "A1", "texte": "PLFSS 2027", "document": uid, "numero": "690", "date": "2025-12-05", "sort": "Adopté",
            "article_vise": None, "dispositif": "<p>" + "</p><p>".join(AMDT_690) + "</p>"}
    amdt["rattachement"] = {i: {"methode": "code_cite", "preuves": p} for i, p in
                            Q.impots_cites(Q.citations(Q.texte_brut(amdt["dispositif"]))).items()}
    assert "csg" in amdt["rattachement"]
    scr = [_scrutin(4663, article="42"), _scrutin(4500, article="6"),
           _scrutin(8999, texte="PLFSS 2027", amendement_numero="690")]
    retenus, ecartes, retraits = Q.retenir_scrutins(
        scr, {"PLFSS 2026": ["PRJLANR5L17B0325", uid], "PLFSS 2027": [uid]}, textes, ratt, {("PLFSS 2027", "690"): [amdt]})
    assert [(s["numero"], s["impots"]) for s in retenus] == [(4663, ["csg"]), (4500, ["csg"])]
    en_partie = {s["numero"]: s.get("en_partie") for s in retenus}
    assert en_partie[4663] and "L. 136-8" in en_partie[4663]["csg"]     # 1 disposition sur 12 : en partie
    assert en_partie[4500] is None                                       # le texte ne porte que sur la CSG
    assert [e["numero"] for e in ecartes] == [8999] and all(e["motif"] for e in ecartes)
    assert [(r["numero"], r["impot"]) for r in retraits] == [(8999, "csg")]
    assert "scrutins_par_impot" not in amdt  # l'amendement d'un scrutin écarté n'est pas rattaché à un scrutin publié


# --- Suite de la relecture du 21/12/2026 (issue #6) : la citation, pas l'alinéa ; le scrutin par impôt ; le passage -----


@pytest.mark.parametrize("alinea, modifies", [
    # exemple de la relecture : le second article n'est que cité, dans un alinéa qui en modifie un autre
    ("L’article L. 241-1 du code de la sécurité sociale est modifié : le montant prévu à l’article L. 136-8 du même code "
     "est applicable.", ["L. 241-1"]),
    ("Au I de l’article L. 241-1 du code de la sécurité sociale, le montant prévu au II de l’article L. 136-8 du même "
     "code est supprimé.", ["L. 241-1"]),
    ("L’article L. 241-1 du code de la sécurité sociale est complété par un alinéa ; l’article L. 136-8 du même code "
     "s’applique.", ["L. 241-1"]),
    ("L’article L. 241-1 du code de la sécurité sociale est abrogé et l’article L. 136-8 du même code est applicable.",
     ["L. 241-1"]),
    ("Par dérogation à l’article L. 136-8 du code de la sécurité sociale, l’article L. 241-1 du même code est abrogé.",
     ["L. 241-1"]),
    ("L’article L. 241-1 du code de la sécurité sociale est abrogé pour les revenus mentionnés aux articles L. 136-1 et "
     "L. 136-2 du même code ou à l’article L. 136-8 du même code.", ["L. 241-1"]),
    ("À l’article L. 241-1 du code de la sécurité sociale, la contribution prévue à l’article L. 136-1 du même code est "
     "supprimée.", ["L. 241-1"]),
    # l'ordre inverse : l'article de l'impôt est bien celui qui est modifié
    ("L’article L. 136-8 du code de la sécurité sociale est modifié : le montant prévu à l’article L. 241-1 du même code "
     "est applicable.", ["L. 136-8"]),
    # plusieurs articles modifiés par la même phrase : tous comptent
    ("Aux articles L. 136-1 et L. 136-8 du code de la sécurité sociale, le taux : « 1 % » est remplacé par le taux : "
     "« 2 % ».", ["L. 136-1", "L. 136-8"]),
    ("Le 2° de l’article L. 241-1 du code de la sécurité sociale et le 4° de l’article L. 136-8 du même code sont "
     "complétés par les mots : « en vigueur ».", ["L. 241-1", "L. 136-8"]),
    # une coordination et une modification de fond dans le même alinéa : chacune son article
    ("À l’article L. 136-4 du code de la sécurité sociale, la référence : « 73 E » est remplacée par la référence : "
     "« 73 F » ; à l’article L. 136-8 du même code, le taux : « 1 % » est remplacé par le taux : « 2 % ».", ["L. 136-8"]),
])
def test_le_role_est_celui_de_la_citation_pas_de_l_alinea_entier(alinea, modifies):
    assert [a for _, a in Q.citations_modifiees([alinea])] == modifies


def test_renvoi_dans_un_alinea_qui_modifie_un_autre_article_ne_rattache_pas_l_impot():
    bloc = ["Le code de la sécurité sociale est ainsi modifié :",
            "1° L’article L. 241-1 est modifié : le montant prévu à l’article L. 136-8 est applicable ;"]
    assert ("CSS", "L. 136-8") in Q.citations(bloc)
    assert Q.citations_modifiees(bloc) == [("CSS", "L. 241-1")]
    ok, motif = Q.objet_de_l_impot("csg", bloc)
    assert not ok and "renvoi ou une coordination" in motif


@pytest.mark.parametrize("alinea, article", [
    # Scrutin 9538 (texte réel) : le seul article cité dit quel impôt est changé, la phrase en change le tarif
    ("I. – Pour l’année 2027, les tarifs normaux de l’accise sur les énergies mentionnée à l’article L. 312-1 du code des "
     "impositions sur les biens et services applicables aux gazoles et aux essences sont minorés de 10 euros par "
     "mégawattheure.", ("CIBS", "L. 312-1")),
    # Scrutin 9561 (texte réel) : dérogation qui fixe d'autres tarifs, sans autre article modifié
    ("I. – Par dérogation à l’article L. 312-35 du code des impositions sur les biens et services, les tarifs normaux des "
     "catégories fiscales des gazoles et des essences sont les suivants :", ("CIBS", "L. 312-35")),
    ("5° À l’article 197 du code général des impôts, dans sa rédaction résultant de la loi n° 2025-127 du 14 février 2025 "
     "de finances pour 2025, le taux : « 11 % » est remplacé par le taux : « 12 % ».", ("CGI", "197")),
])
def test_un_changement_qui_ne_cite_que_l_article_de_l_impot_reste_une_modification(alinea, article):
    assert Q.citations_modifiees([alinea]) == [article]


@pytest.mark.parametrize("impot, article, alinea", [
    # Phrases fictives : l'autre article nommé est celui d'une loi, d'une ordonnance ou d'un décret. Il ne porte pas le
    # changement, l'article de l'impôt reste modifié.
    ("accises_energie", ("CIBS", "L. 312-1"),
     "Pour l’année 2027, les tarifs normaux de l’accise sur les énergies mentionnée à l’article L. 312-1 du code des "
     "impositions sur les biens et services sont minorés de 10 euros par mégawattheure dans les conditions définies par "
     "l’article 12 de la présente loi."),
    ("csg", ("CSS", "L. 136-8"),
     "Le taux prévu à l’article L. 136-8 du code de la sécurité sociale est porté à 10 % à compter de la date fixée par "
     "l’article 5 de la loi n° 2025-1 du 2 janvier 2025."),
    ("csg", ("CSS", "L. 136-8"),
     "Le taux prévu à l’article L. 136-8 du code de la sécurité sociale est porté à 10 % dans les conditions définies "
     "par l’article 3 de l’ordonnance n° 2025-2 du 3 mars 2025."),
    ("csg", ("CSS", "L. 136-8"),
     "Le taux prévu à l’article L. 136-8 du code de la sécurité sociale est porté à 10 % à compter de la date fixée par "
     "l’article 2 du décret n° 2025-3 du 4 avril 2025."),
    # ordre inverse : l'article de la loi est nommé avant celui de l'impôt
    ("csg", ("CSS", "L. 136-8"),
     "À compter de la date fixée par l’article 5 de la loi n° 2025-1 du 2 janvier 2025, le taux prévu à l’article "
     "L. 136-8 du code de la sécurité sociale est porté à 10 %."),
    # Phrases fictives : l'autre article est modifié par un second verbe, qui ne retire rien au premier changement
    ("impot_revenu", ("CGI", "197"),
     "Pour 2027, les limites mentionnées à l’article 197 du code général des impôts sont majorées de 2 % et l’article "
     "60 du même code est abrogé."),
    ("impot_revenu", ("CGI", "197"),
     "L’article 60 du code général des impôts est abrogé et les limites mentionnées à l’article 197 du même code sont "
     "majorées de 2 %."),
    # le second membre ouvre par « à / au … article …, », « il est inséré » ou « un article … est inséré »
    ("impot_revenu", ("CGI", "197"),
     "Les limites mentionnées à l’article 197 du code général des impôts sont majorées de 2 % et au premier alinéa de "
     "l’article 60 du même code, les mots : « a » sont remplacés par les mots : « b »."),
    ("impot_revenu", ("CGI", "197"),
     "Les limites mentionnées à l’article 197 du code général des impôts sont majorées de 2 % et il est inséré un "
     "article 60 bis dans le même code."),
    ("impot_revenu", ("CGI", "197"),
     "Les limites mentionnées à l’article 197 du code général des impôts sont majorées de 2 % et un article 60 bis est "
     "inséré dans le même code."),
])
def test_un_article_de_loi_ou_un_second_verbe_ne_fait_pas_de_l_article_de_l_impot_un_renvoi(impot, article, alinea):
    assert article in Q.citations_modifiees([alinea])
    ok, motif = Q.objet_de_l_impot(impot, [alinea])
    assert ok, motif


@pytest.mark.parametrize("impot, alinea", [
    # seul l'article de la loi est modifié : l'article de l'impôt n'est que cité
    ("csg", "L’article 12 de la loi n° 2025-1 du 2 janvier 2025 est abrogé pour les revenus mentionnés à l’article "
            "L. 136-8 du code de la sécurité sociale."),
    # le second verbe modifie un autre article, et l'article de l'impôt ne fait que s'appliquer
    ("impot_revenu", "Les limites mentionnées à l’article 197 du code général des impôts s’appliquent et l’article 60 "
                     "du même code est abrogé."),
    # la loi est modifiée en milieu de phrase, après une virgule : remplacement, ou titre qui contient des virgules
    ("csg", "Pour les revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale, l’article 5 de la loi "
            "n° 2025-1 du 2 janvier 2025 est remplacé par les dispositions suivantes :"),
    ("csg", "Pour les revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale perçus en 2027, au I de "
            "l’article 5 de la loi n° 2025-1, le montant : « 1 € » est remplacé par le montant : « 2 € »."),
    ("csg", "Pour les revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale, l’article 5 de la loi "
            "n° 2025-1 du 2 janvier 2025, dans sa rédaction en vigueur, est abrogé."),
])
def test_temoin_l_article_de_l_impot_seulement_cite_reste_un_renvoi(impot, alinea):
    ok, motif = Q.objet_de_l_impot(impot, [alinea])
    assert not ok and "renvoi ou une coordination" in motif


@pytest.mark.parametrize("suite", [
    # Phrases fictives : l'autre article est introduit par « … par » ou « selon les modalités de ». Il n'est que cité,
    # l'article de l'impôt reste modifié.
    "dans les conditions prévues par l’article L. 225-1 du code de commerce.",
    "dans les conditions définies par l’article L. 225-1 du code de commerce.",
    "à compter de la date fixée par l’article L. 241-1 du même code.",
    "dans les conditions définies par l’article 3 du règlement (UE) n° 1408/2013.",
    "à compter de la date fixée par l’article 2 de l’arrêté du 3 mars 2025.",
    "dans les conditions définies par l’article 72-2 de la Constitution.",
    "selon les modalités de l’article L. 225-1 du code de commerce.",
])
def test_un_article_cite_par_un_renvoi_en_par_ne_fait_pas_de_l_article_de_l_impot_un_renvoi(suite):
    alinea = "Le taux prévu à l’article L. 136-8 du code de la sécurité sociale est porté à 10 % " + suite
    assert ("CSS", "L. 136-8") in Q.citations_modifiees([alinea])
    ok, motif = Q.objet_de_l_impot("csg", [alinea])
    assert ok, motif


@pytest.mark.parametrize("renvoi", [
    # témoins déjà reconnus aujourd'hui
    "dans les conditions prévues à",
    "au sens de",
    # formes en « par » et « selon les modalités de »
    "dans les conditions prévues par",
    "dans les conditions définies par",
    "à compter de la date fixée par",
    "selon les modalités de",
])
def test_temoin_l_article_de_l_impot_cite_par_un_renvoi_en_par_reste_un_renvoi(renvoi):
    # un autre article est vraiment modifié : celui de l'impôt n'est que cité
    alinea = ("L’article L. 241-1 du code de la sécurité sociale est complété par les mots : « et de la branche » "
              + renvoi + " l’article L. 136-8 du même code.")
    assert Q.citations_modifiees([alinea]) == [("CSS", "L. 241-1")]
    ok, motif = Q.objet_de_l_impot("csg", [alinea])
    assert not ok and "renvoi ou une coordination" in motif


@pytest.mark.parametrize("phrase", [
    # Phrases fictives : l'article de l'impôt est dans le groupe sujet du verbe qui change, un autre article est cité.
    "Le taux fixé par {a} est porté à 10 % du plafond de {b}.",
    "Le taux fixé par {a} est remplacé par le taux de {b}.",
    "L’exonération prévue par {a} est abrogée à compter de l’entrée en vigueur de {b}.",
    "Les taux prévus par {a} et celui de {b} sont majorés.",
    "Le taux fixé par {a} peut être porté à 10 % du plafond de {b}.",
])
def test_un_article_de_l_impot_sujet_du_verbe_apres_par_reste_retenu_en_partie(phrase):
    alinea = phrase.format(a="l’article L. 136-8 du code de la sécurité sociale", b="l’article L. 241-1 du même code")
    ok, motif = Q.objet_de_l_impot("csg", [alinea])
    assert ok, motif
    assert Q.en_partie_de_l_impot("csg", [alinea])


@pytest.mark.parametrize("phrase", [
    # Phrases fictives : une incise, un autre temps ou un autre verbe sépare l'article de l'impôt du verbe qui change.
    "Le taux fixé par {a} est, à compter du 1er janvier 2027, porté à 10 % du plafond mentionné à {b}.",
    "Le taux fixé par {a} est, à compter du 1er janvier 2027, porté à 10 % du plafond de {b}.",
    "Le taux prévu par {a}, au titre de l’année 2027, est porté à 10 % du plafond de {b}.",
    "Le taux fixé par {a}, est porté à 10 % du plafond de {b}.",
    "Le taux fixé par {a} sera porté à 10 % du plafond de {b}.",
    "Le taux calculé selon les modalités de {a} est, à compter du 1er janvier 2027, porté à 10 % du plafond de {b}.",
    "Le taux calculé selon les modalités de {a}, au titre de l’année 2027, est porté à 10 % du plafond de {b}.",
])
def test_une_incise_ou_un_autre_verbe_apres_par_garde_l_article_de_l_impot_retenu(phrase):
    alinea = phrase.format(a="l’article L. 136-8 du code de la sécurité sociale", b="l’article L. 225-1 du code de commerce")
    ok, motif = Q.objet_de_l_impot("csg", [alinea])
    assert ok, motif


@pytest.mark.parametrize("phrase", [
    # Témoins : l'article de l'impôt n'est que cité, c'est l'article L. 241-1 qui est abrogé.
    "Pour les revenus mentionnés par {a}, l’article L. 241-1 du même code est abrogé.",
    "Pour les revenus mentionnés par {a}, perçus en 2027, l’article L. 241-1 du même code est abrogé.",
])
def test_temoin_un_renvoi_en_par_avant_l_article_vraiment_modifie_reste_un_renvoi(phrase):
    alinea = phrase.format(a="l’article L. 136-8 du code de la sécurité sociale")
    assert Q.citations_modifiees([alinea]) == [("CSS", "L. 241-1")]
    ok, motif = Q.objet_de_l_impot("csg", [alinea])
    assert not ok and "renvoi ou une coordination" in motif


def test_augmenter_n_est_pas_un_verbe_de_modification_comme_sur_main():
    # Alinéa réel (banc) : un montant « est augmenté de … » et l'accise n'est que la source du versement. Ajouter ce verbe
    # créait un faux rattachement. Le comportement de main est gardé, y compris sur cette phrase fictive.
    alinea = ("Les taux prévus par l’article L. 136-8 du code de la sécurité sociale sont augmentés de 2 points dans la "
              "limite du plafond de l’article L. 225-1 du code de commerce.")
    assert Q.citations_modifiees([alinea]) == []


def test_temoin_augmente_en_participe_seul_ne_fait_pas_une_modification():
    alinea = ("Le présent article s’applique aux revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale "
              "augmentés des avantages en nature.")
    assert not Q.objet_de_l_impot("csg", [alinea])[0]


def _amendement(uid, numero, alineas, **kw):
    a = {"uid": uid, "texte": "PLFSS 2026", "document": "PRJLANR5L17B2141", "numero": numero, "numero_long": numero,
         "date": "2025-12-05", "sort": "Adopté", "article_vise": None, "cosignataires": 0,
         "auteur": {"type": "député", "nom": "Prénom Nom", "groupe": "Groupe", "id": "PA1"},
         "dispositif": "<p>" + "</p><p>".join(alineas) + "</p>", **kw}
    a["rattachement"] = {i: {"methode": "code_cite", "preuves": p} for i, p in
                         Q.impots_cites(Q.citations(Q.texte_brut(a["dispositif"]))).items()}
    return a


def test_amendement_mixte_le_scrutin_n_est_publie_que_sous_les_impots_retenus():
    """L'amendement modifie un article de TVA et ne fait que citer la CSG : son vote paraît sous la TVA seule."""
    doc = "PRJLANR5L17B2141"
    mixte = _amendement("A1", "12", [
        "I. – L’article 279 du code général des impôts est complété par un alinéa ainsi rédigé :",
        "« Le taux réduit s’applique aux livraisons mentionnées au I. »",
        "II. – Le I s’applique aux revenus mentionnés à l’article L. 136-1 du code de la sécurité sociale."])
    assert set(mixte["rattachement"]) == {"tva", "csg"}
    retenus, _, retraits = Q.retenir_scrutins([_scrutin(7001, amendement_numero="12")], {"PLFSS 2026": [doc]}, {}, {},
                                              {("PLFSS 2026", "12"): [mixte]})
    assert [(s["numero"], s["impots"]) for s in retenus] == [(7001, ["tva"])]
    assert [(r["numero"], r["impot"]) for r in retraits] == [(7001, "csg")]
    publies = {i: Q.amendements_publies(i, [mixte], {"PLFSS 2026": [doc]}) for i in ("tva", "csg", "tabac")}
    assert [a["scrutin"] for a in publies["tva"]] == [7001]
    assert [a["scrutin"] for a in publies["csg"]] == [None]      # l'amendement reste cité, sans le vote
    assert publies["tabac"] == []


def test_amendement_sans_scrutin_ou_rejete_dans_la_liste_publiee():
    doc = "PRJLANR5L17B2141"
    adopte = _amendement("A2", "13", ["L’article 279 du code général des impôts est abrogé."])
    rejete = _amendement("A3", "14", ["L’article 279 du code général des impôts est abrogé."], sort="Rejeté")
    (a,) = Q.amendements_publies("tva", [adopte, rejete], {"PLFSS 2026": [doc]})
    assert a["numero"] == "13" and a["scrutin"] is None


def test_passage_du_scrutin_3462_montre_l_exoneration_pas_seulement_l_introduction():
    p = Q.en_partie_de_l_impot("csg", AMDT_878)
    assert p.startswith("1° Le III de l’article L. 136-1-1 est complété par un 9° ainsi rédigé :")
    assert "Les rémunérations versées aux salariés au titre des heures supplémentaires" in p
    assert "L. 241-17" not in p and "perte de recettes" not in p


def test_passage_d_un_bloc_reprend_ses_subdivisions_et_s_arrete_a_la_suivante():
    p = Q.en_partie_de_l_impot("impot_revenu", [
        "I. – Le code général des impôts est ainsi modifié :", "1° L’article 14 est abrogé ;",
        "5° Le 1 de l’article 50-0 est ainsi modifié :", "a) Le 1° bis est abrogé ;",
        "b) Le 2° est complété par les mots : « à l’exclusion de la location ».", "6° L’article 60 est abrogé."])
    assert p == ("5° Le 1 de l’article 50-0 est ainsi modifié : a) Le 1° bis est abrogé ; b) Le 2° est complété par les "
                 "mots : « à l’exclusion de la location ».")
    p = Q.en_partie_de_l_impot("impot_revenu", [
        "L’article 197 du code général des impôts est ainsi rédigé :", "« Art. 197. – Le taux est de 12 %. »",
        "L’article 60 du code général des impôts est abrogé."])
    assert p.endswith("« Art. 197. – Le taux est de 12 %. »")


def test_passage_trop_long_garde_l_article_et_le_changement():
    """Forme du scrutin 9373, allongée : le changement d'année est à la fin d'un alinéa de plus de 400 caractères."""
    p = Q.en_partie_de_l_impot("taxe_fonciere", [
        "I. – Le code général des impôts est ainsi modifié :", "1° L’article 223 WF est abrogé ;",
        "2° A la fin des premier et second alinéas du I ter de l’article 1384 A, à la fin de la deuxième phrase du premier "
        "alinéa et de la dernière phrase du deuxième alinéa du I de l’article 1384 C, au II de l’article 1384 C bis et à la "
        "fin de la seconde phrase du premier alinéa et de la première phrase du second alinéa de l’article 1384 D, la "
        "référence à l’année : « 2026 » est remplacée "
        "par la référence à l’année : « 2030 »."])
    assert len(p) <= 420 and p.startswith("2° A la fin des premier et second alinéas du I ter de l’article 1384 A")
    assert " […] " in p and p.endswith("« 2026 » est remplacée par la référence à l’année : « 2030 ».")


def test_journal_archives_note_empreinte_taille_et_date(tmp_path, monkeypatch):
    import hashlib
    f = tmp_path / "Scrutins.json.zip"
    f.write_bytes(b"archive de test")
    j = Q.journal_archives([f])
    assert j == [{"archive": "Scrutins.json.zip", "octets": 15, "sha256": hashlib.sha256(b"archive de test").hexdigest(),
                  "collecte_le": j[0]["collecte_le"], "date_selon": "fichier"}]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", j[0]["collecte_le"])
    lac = tmp_path / "lac"
    lac.mkdir()
    (lac / "manifest.json").write_text(json.dumps({"decisions_an_l17_scrutins": {
        "collecte_le": "2026-12-21T05:00:00Z", "fichiers": [{"chemin": "data/lake/decisions/Scrutins.json.zip"}]}}),
        encoding="utf-8")
    monkeypatch.setattr(Q, "LAKE", lac)
    (m,) = Q.journal_archives([f])
    assert m["collecte_le"] == "2026-12-21T05:00:00Z" and m["date_selon"] == "manifeste"


def test_liste_des_impots_reprise_du_simulateur():
    hb = (ROOT / "web" / "src" / "calcul" / "hors-bulletin.ts").read_text(encoding="utf-8")
    bloc = re.search(r"LIBELLES_CONSO[^{]*\{(.*?)\}", hb, re.S).group(1)
    conso = set(re.findall(r"^\s*(\w+):", bloc, re.M))
    assert conso == set(Q.LIBELLES_CONSO_SIMULATEUR), "taxe sur la consommation du simulateur non couverte"
    ids = {i["id"] for i in Q.IMPOTS}
    assert set(Q.LIBELLES_CONSO_SIMULATEUR.values()) <= ids
    assert {"impot_revenu", "csg", "crds", "taxe_fonciere", "teom"} <= ids
    for x in ("id: 'taxe_fonciere'", "id: 'teom'", "'impot_revenu'", "'csg_crds'"):
        assert x in (hb + (ROOT / "web" / "src" / "calcul" / "types.ts").read_text(encoding="utf-8")), x


# --- Données publiées -------------------------------------------------------------------------------------------------

pytestmark_donnees = pytest.mark.skipif(not (DATA / "index.json").exists(), reason="site/data/qui_a_vote absent")
INTERDITS = re.compile(r"naissance|adresse|profession|patrimoine|hatvp|photo|courriel|email|telephone|sexe|civilite|"
                       r"age$|^age_|^ne_le|lieu_de_naissance", re.I)
QUALIFICATIFS = re.compile(r"taxeur|bon élève|mauvais élève|palmarès|classement des (?:députés|groupes)|meilleur|pire|"
                           r"score|champion", re.I)


def charger(nom):
    return json.loads((DATA / nom).read_text(encoding="utf-8"))


def cles(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from cles(v)
    elif isinstance(x, list):
        for v in x:
            yield from cles(v)


def chaines(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from chaines(v)
    elif isinstance(x, list):
        for v in x:
            yield from chaines(v)
    elif isinstance(x, str):
        yield x


def ordre_fr(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


@pytestmark_donnees
def test_index_impots_fichiers_et_avertissements():
    i = charger("index.json")
    assert [x["id"] for x in i["impots"]] == [x["id"] for x in Q.IMPOTS]
    for x in i["impots"]:
        assert (DATA / x["fichier"]).exists() and (DATA / x["fichier_votes"]).exists()
    texte = " ".join(i["avertissements"])
    for mot in ("n'est pas un vote sur l'impôt entier", "non-votant n'est pas forcément absent", "délégation",
                "mise au point"):
        assert mot in texte, mot
    assert "alphabétique" in i["regle_ordre_groupes"]
    assert i["comptes"]["scrutins_retenus"] > 0 and i["comptes"]["deputes_circonscriptions"] >= 577
    assert {d["code"] for d in i["departements"]} >= {"01", "44", "75", "2A", "2B", "971", "99"}
    assert i["non_couverts"] and i["non_couverts"][0]["motif"]
    for d in i["departements"]:
        assert (DATA / d["fichier"]).exists()


@pytestmark_donnees
def test_aucun_champ_personnel_interdit_ni_qualificatif():
    for f in sorted(DATA.rglob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        mauvais = sorted({k for k in cles(d) if INTERDITS.search(k)})
        assert not mauvais, (f.name, mauvais)
        if f.name.startswith(("index", "impot_")):
            redige = " ".join(v for k, v in ((k, d.get(k)) for k in ("methode", "presentation", "regle_ordre",
                                                                    "regle_personnes", "regle_ordre_groupes"))
                              if isinstance(v, str)) + " ".join(d.get("avertissements", []))
            assert not QUALIFICATIFS.search(redige), f.name
        assert f.stat().st_size < Q.LIMITE_OCTETS, f.name


@pytestmark_donnees
def test_scrutins_rattachement_source_et_groupes_par_ordre_alphabetique():
    for x in charger("index.json")["impots"]:
        d = charger(x["fichier"])
        v = charger(x["fichier_votes"])
        for s in d["scrutins"]:
            assert s["rattachement"]["preuves"] and s["url"].startswith("https://www.assemblee-nationale.fr/")
            noms = [g["groupe"] for g in s["groupes"]]
            assert noms == sorted(noms, key=ordre_fr), s["numero"]
            vg = v["votes"][str(s["numero"])]["groupes"]
            assert [g["groupe"] for g in vg] == noms
            for g, n in zip(s["groupes"], vg):  # listes nominatives = décompte publié par groupe
                assert (len(n["pour"]), len(n["contre"]), len(n["abstention"])) == (g["pour"], g["contre"],
                                                                                    g["abstentions"])
                for pos in ("pour", "contre", "abstention", "non_votant"):
                    assert n[pos] == sorted(n[pos], key=lambda pa: (ordre_fr(v["deputes"].get(pa) or "~"), pa)), pos
                    assert all(pa in v["deputes"] for pa in n[pos])
        for a in d["articles"]:
            assert a["rattachement"]["methode"] in ("intitule", "code_cite", "intitule_et_code_cite")
            if "intitule" in a["rattachement"]["methode"]:
                assert a["intitule_source"] == "texte examiné"


@pytestmark_donnees
def test_amendements_adoptes_nommes_et_ordonnes_par_date():
    for x in charger("index.json")["impots"]:
        d = charger(x["fichier"])
        dates = [a["date"] or "" for a in d["amendements_adoptes"]]
        assert dates == sorted(dates, reverse=True)
        for a in d["amendements_adoptes"]:
            assert a["sort"] == "Adopté" and a["url"].startswith("https://")
            au = a["auteur"]
            if au["type"] in ("député", "sénateur"):
                assert au["nom"] and "masque" not in au, a["numero"]  # décision du 19/11/2026 : tous nommés
            if a["rattachement"]["methode"] == "article_vise":
                assert a["article_vise"]


@pytestmark_donnees
def test_ton_depute_circonscriptions_et_votes():
    i = charger("index.json")
    retenus = {s["numero"] for s in charger("scrutins.json")["scrutins"]}
    d = charger("departements/44.json")
    assert d["departement"] == {"code": "44", "nom": "Loire-Atlantique"}
    assert [c["numero"] for c in d["circonscriptions"]] == list(range(1, 11))
    for c in d["circonscriptions"]:
        assert c["deputes"]
        for x in c["deputes"]:
            assert set(x) <= {"depute", "nom", "debut", "fin", "votes"}
            for v in x["votes"]:
                assert v[0] in retenus and v[1] in ("pour", "contre", "abstention", "non_votant", None)
                assert x["debut"] <= next(s["date"] for s in charger("scrutins.json")["scrutins"] if s["numero"] == v[0])
    assert next(x for x in i["departements"] if x["code"] == "44")["circonscriptions"] == list(range(1, 11))


@pytestmark_donnees
def test_candidats_nationaux_nommes_comme_les_autres():
    """Décision du propriétaire du 19/11/2026 : plus aucun masquage (ni `masque`, ni compteur de non-nommés)."""
    i = charger("index.json")
    assert not any("candidats_nationaux" in k for k in i["comptes"])
    for f in sorted(DATA.rglob("*.json")):
        assert '"masque"' not in f.read_text(encoding="utf-8"), f.name
    for x in i["impots"]:
        v = charger(x["fichier_votes"])
        votants = {pa for s in v["votes"].values() for g in s["groupes"]
                   for k in ("pour", "contre", "abstention", "non_votant") for pa in g[k]}
        assert all(v["deputes"][pa] for pa in votants), x["id"]


# --- Mention « touche cet impôt en partie » : champ `en_partie` du contrat (21/12/2026) ---------------------------------


def test_impots_du_vote_porte_le_passage_dans_le_rattachement_retenu():
    cible = {"csg": {"methode": "code_cite", "preuves": ["article L. 136-1-1 du code de la sécurité sociale"]}}
    gardes, refus = Q.impots_du_vote(cible, AMDT_878)
    assert refus == {} and "L. 136-1-1" in gardes["csg"]["en_partie"]
    assert {k: v for k, v in gardes["csg"].items() if k != "en_partie"} == cible["csg"]
    assert "en_partie" not in cible["csg"]            # le rattachement candidat n'est jamais modifié sur place
    # un intitulé officiel qui nomme l'impôt : l'objet est déclaré, pas de mention
    nomme = {"csg": {"methode": "intitule", "preuves": ["intitulé officiel : « CSG »"]}}
    assert Q.impots_du_vote(nomme, AMDT_878) == (nomme, {})


def test_contrat_declare_en_partie_dans_les_schemas_et_la_doc():
    sch = ROOT / "docs" / "schemas"
    impot = json.loads((sch / "qui_a_vote_impot.schema.json").read_text(encoding="utf-8"))
    sc = impot["properties"]["scrutins"]["items"]
    en_partie = {k: v for k, v in sc["properties"]["en_partie"].items() if k != "description"}
    assert en_partie == {"type": "string", "minLength": 10, "maxLength": 450}
    assert "en_partie" not in sc["required"]                       # optionnel : compatible avec l'existant
    liste = json.loads((sch / "qui_a_vote_scrutins.schema.json").read_text(encoding="utf-8"))
    ip = liste["properties"]["scrutins"]["items"]["properties"]["impots_en_partie"]
    assert ip["type"] == "array" and ip["items"] == {"type": "string"}
    assert "impots_en_partie" not in liste["properties"]["scrutins"]["items"]["required"]
    doc = (ROOT / "docs" / "contrat_interface.md").read_text(encoding="utf-8")
    assert "`en_partie`" in doc and "`impots_en_partie[]`" in doc and "touche cet impôt en partie" in doc.lower()


@pytestmark_donnees
def test_donnees_publiees_en_partie_coherent_si_present():
    """Quand `en_partie` est publié : seulement sur un scrutin retenu pour cet impôt, jamais vide."""
    ids = {s["numero"]: s for s in charger("scrutins.json")["scrutins"]}
    for x in charger("index.json")["impots"]:
        for s in charger(x["fichier"])["scrutins"]:
            if "en_partie" in s:
                assert s["en_partie"].strip() and x["id"] in ids[s["numero"]].get("impots_en_partie", [x["id"]])


# --- Amendements qui rétablissent ou réécrivent un article : tout le texte proposé est entre guillemets ----------------
# Forme de la source : une phrase d'introduction sans guillemet, puis chaque alinéa du texte proposé commence par « « »
# (le guillemet fermant n'est qu'à la fin, et manque parfois). Ce texte proposé est l'article du projet : ses
# instructions modifient le code. Un second niveau (« « ») porte le texte à insérer dans le code. Dispositifs inventés.

RETABLIR = "Rétablir cet article dans la rédaction suivante :"
UNE_LIGNE = ("Au 1° du I de l’article L. 136-8 du code de la sécurité sociale, le taux : « 3,1 % » est remplacé par le "
             "taux : « 3,4 % ».")
PLUSIEURS_LIGNES = [
    "Rédiger ainsi cet article :",
    "« I. – L’article L. 136-8 du code de la sécurité sociale est ainsi modifié :",
    "« 1° Au 1° du I, le taux : « 3,1 % » est remplacé par le taux : « 3,4 % » ;",
    "« 2° Il est ajouté un VII ainsi rédigé :",
    "« VII. – Le produit est suivi chaque année. »",
    "« II. – Le I entre en vigueur le 1er janvier 2031. »",
]


@pytest.mark.parametrize("alineas", [
    [RETABLIR, "« " + UNE_LIGNE + " »"],
    [RETABLIR, "« " + UNE_LIGNE],                                   # guillemet ouvrant jamais refermé
    PLUSIEURS_LIGNES,
    ["Rétablir ainsi cet article :",
     "« I. – Le code de la sécurité sociale est ainsi modifié :",
     "« 1° Au 1° du I de l’article L. 136-8, le taux : « 3,1 % » est remplacé par le taux : « 3,4 % ». »"],
], ids=["une_ligne", "guillemet_non_referme", "plusieurs_alineas", "article_nu_dans_le_bloc_cite"])
def test_un_article_propose_entre_guillemets_modifie_bien_le_code(alineas):
    assert Q.citations_modifiees(alineas) == [("CSS", "L. 136-8")]
    ok, motif = Q.objet_de_l_impot("csg", alineas)
    assert ok, motif


def test_le_scrutin_sur_un_article_retabli_entre_guillemets_est_rattache_a_la_csg():
    amdt = _amendement("A9", "21", [RETABLIR, "« " + UNE_LIGNE + " »"], article_vise="6 bis")
    assert "csg" in amdt["rattachement"]
    retenus, _, _ = Q.retenir_scrutins([_scrutin(7002, amendement_numero="21")],
                                       {"PLFSS 2026": ["PRJLANR5L17B2141"]}, {}, {}, {("PLFSS 2026", "21"): [amdt]})
    assert [(s["numero"], s["impots"]) for s in retenus] == [(7002, ["csg"])]


# Le texte inséré n'a parfois qu'un seul niveau de guillemets, comme les instructions qui le précèdent
RENVOI_DANS_LE_TEXTE_INSERE = [
    RETABLIR,
    "« L’article L. 241-1 du code de la sécurité sociale est ainsi modifié :",
    "« 1° Il est ajouté un IV ainsi rédigé :",
    "« IV. – Sont concernés les revenus mentionnés à l’article L. 136-8 du présent code. »",
]


def test_article_retabli_entre_guillemets_seul_l_article_modifie_est_retenu():
    assert Q.citations_modifiees(RENVOI_DANS_LE_TEXTE_INSERE) == [("CSS", "L. 241-1")]


# Gardes-fous : verts avant la correction, à garder verts

@pytest.mark.parametrize("alineas", [
    RENVOI_DANS_LE_TEXTE_INSERE,
    [RETABLIR, "« II. – Le I s’applique aux revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale. »"],
    [RETABLIR, "« Au I de l’article L. 241-1 du code de la sécurité sociale, le montant prévu au II de l’article "
               "L. 136-8 du même code est supprimé. »"],
    ["Rédiger ainsi cet article :",
     "« Le code de la sécurité sociale est ainsi modifié :",
     "« 1° L’article L. 241-1 est ainsi rédigé :",
     "« « Art. L. 241-1. – La cotisation est due par les personnes mentionnées à l’article L. 136-8. » »"],
    ["L’article L. 241-1 du code de la sécurité sociale est ainsi rédigé :",
     "« Art. L. 241-1. – La cotisation est due sur les revenus mentionnés à l’article L. 136-8 du même code."],
    # alinéas cités d'un article en cours de rédaction : un verbe de modification dans le texte inséré n'en fait pas
    # une modification de l'article qu'il cite
    ["I. – Le code de la sécurité sociale est complété par un article L. 999-1 ainsi rédigé :",
     "« « Art. L. 999-1. – Les taux de l’article L. 136-8 du même code peuvent être modifiés par décret.",
     "« « L’article L. 136-8 du code de la sécurité sociale est complété par les montants publiés chaque année. » »"],
    ["À l’alinéa 3, substituer aux mots : « un an » les mots :",
     "« « deux ans à compter de la date mentionnée à l’article L. 136-8 du code de la sécurité sociale » »."],
], ids=["texte_insere_un_niveau", "renvoi_dans_le_texte_cite", "renvoi_dans_un_alinea_cite_qui_modifie_un_autre",
        "texte_insere_deux_niveaux", "est_ainsi_redige_puis_alinea_cite", "texte_insere_avec_verbe_de_modification",
        "mots_substitues"])
def test_temoin_un_article_seulement_cite_entre_guillemets_n_est_pas_modifie(alineas):
    assert ("CSS", "L. 136-8") not in Q.citations_modifiees(alineas)
    assert not Q.objet_de_l_impot("csg", alineas)[0]


def test_temoin_un_bloc_ouvert_dans_un_texte_insere_ne_deborde_pas_sur_la_suite():
    """Le texte inséré (deux niveaux) nomme un code : l'article nu de la phrase suivante ne lui est pas attribué."""
    alineas = [RETABLIR,
               "« Le titre est complété par les dispositions suivantes :",
               "« « Le code de la sécurité sociale est ainsi modifié : » »",
               "« L’article L. 136-8 est abrogé. »"]
    assert ("CSS", "L. 136-8") not in Q.citations_modifiees(alineas)


def test_temoin_un_texte_retabli_a_un_seul_niveau_reste_un_texte_insere():
    alineas = [RETABLIR,
               "« Le i du 1° du I de l’article 31 du code général des impôts est ainsi rétabli :",
               "« i) Pour les logements loués au sens de l’article 279-0 bis A du même code, la déduction est majorée. »"]
    assert ("CGI", "279-0 bis A") not in Q.citations_modifiees(alineas)
    assert ("CGI", "279-0 bis A") not in Q.citations(alineas)


def test_apres_un_tableau_sans_guillemet_fermant_les_instructions_sont_encore_lues():
    alineas = [RETABLIR,
               "« Le code de la sécurité sociale est ainsi modifié :",
               "« 1° Le tableau de l’article L. 241-1 est ainsi rédigé :",
               "«", "Revenu", "Taux",
               "« 2° L’article L. 136-8 est abrogé. »"]
    assert ("CSS", "L. 136-8") in Q.citations_modifiees(alineas)


def test_temoin_un_article_reecrit_sans_guillemets_garde_son_texte_insere_ignore():
    """« Rédiger ainsi cet article » ne dit pas que le texte proposé est cité : ici ses instructions sont en clair et
    seul le texte à insérer dans le code est entre guillemets, à un seul niveau et sans « Art. »."""
    alineas = ["Rédiger ainsi cet article :",
               "Le code de la sécurité sociale est ainsi modifié :",
               "1° L’article L. 241-1 est ainsi rétabli :",
               "« Le taux prévu à l’article L. 136-8 du code de la sécurité sociale est porté à la connaissance des "
               "cotisants. »",
               "2° L’article L. 241-2 est complété par un alinéa ainsi rédigé :",
               "« Le présent alinéa ne modifie pas l’article L. 136-8 du même code. »"]
    assert Q.citations_modifiees(alineas) == [("CSS", "L. 241-1"), ("CSS", "L. 241-2")]
    assert ("CSS", "L. 136-8") not in Q.citations(alineas)


def test_un_numero_de_section_avant_le_premier_guillemet_n_empeche_pas_la_lecture():
    alineas = ["Rédiger ainsi cet article :", "I- « " + UNE_LIGNE]
    alineas += ["« II. – Au II de l’article L. 136-8 du code de la sécurité sociale, le taux : « 6,2 % » est remplacé "
                "par le taux : « 6,6 % ». »"]
    assert Q.citations_modifiees(alineas) == [("CSS", "L. 136-8")]


# --- Amendements qui ajoutent des alinéas au projet : « insérer les deux alinéas suivants » ---------------------------
# Les alinéas ajoutés sont cités. Un alinéa à un seul niveau de guillemets peut être une instruction du projet, qui
# modifie le code (forme du scrutin 5063). Dispositifs inventés.

def _ajout(annonce: str, *cites: str) -> list[str]:
    return ["I. – À l’alinéa 29, supprimer les mots :", "« inventés ».", annonce, *cites,
            "IV. – Compléter cet article par l’alinéa suivant :",
            "« VII. – La perte de recettes est compensée à due concurrence."]


INSTRUCTION = ("« I bis. – Le A du I de l’article L. 136-8 du code de la sécurité sociale est complété par un 4° ainsi "
               "rédigé :")
TEXTE_AJOUTE = "« « 4° Les sommes mentionnées à l’article 208 octies du code général des impôts. » »"


@pytest.mark.parametrize("annonce", [
    "III. – En conséquence, après l’alinéa 40, insérer les deux alinéas suivants :",
    "Compléter cet article par les deux alinéas suivants : ;",
    "Après l’alinéa 4, insérer l’alinéa suivant :",
    "III. – Compléter l’alinéa 12 par les trois alinéas suivants :",
])
def test_une_instruction_dans_les_alineas_ajoutes_modifie_le_code(annonce):
    alineas = _ajout(annonce, INSTRUCTION, TEXTE_AJOUTE)
    assert Q.citations_modifiees(alineas) == [("CSS", "L. 136-8")]
    assert Q.objet_de_l_impot("csg", alineas)[0]


def test_le_scrutin_sur_des_alineas_ajoutes_est_rattache_a_la_csg():
    alineas = _ajout("Après l’alinéa 40, insérer les deux alinéas suivants :", INSTRUCTION, TEXTE_AJOUTE)
    amdt = _amendement("A10", "22", alineas, article_vise=None)
    assert "csg" in amdt["rattachement"]
    retenus, _, _ = Q.retenir_scrutins([_scrutin(7003, amendement_numero="22")],
                                       {"PLFSS 2026": ["PRJLANR5L17B2141"]}, {}, {}, {("PLFSS 2026", "22"): [amdt]})
    assert [(s["numero"], s["impots"]) for s in retenus] == [(7003, ["csg"])]


@pytest.mark.parametrize("cites", [
    ["« Les revenus mentionnés à l’article L. 136-8 du code de la sécurité sociale sont complétés par décret. »"],
    ["« « " + INSTRUCTION[2:], TEXTE_AJOUTE],
    ["« Art. L. 241-1. – La cotisation est due par les assurés.",
     "« L’article L. 136-8 du code de la sécurité sociale est abrogé. »"],
    ["« I bis. – Le titre est complété par les dispositions suivantes :",
     "« L’article L. 136-8 du code de la sécurité sociale est abrogé. »"],
], ids=["texte_qui_cite", "deux_niveaux", "apres_un_article_insere", "apres_une_annonce_de_texte"])
def test_temoin_un_texte_ajoute_qui_cite_un_article_ne_le_modifie_pas(cites):
    alineas = _ajout("Après l’alinéa 40, insérer les deux alinéas suivants :", *cites)
    assert ("CSS", "L. 136-8") not in Q.citations_modifiees(alineas)
    assert not Q.objet_de_l_impot("csg", alineas)[0]


def test_temoin_des_mots_substitues_ne_sont_pas_des_alineas_ajoutes():
    alineas = ["À l’alinéa 3, substituer aux mots : « un an » les mots :",
               "« L’article L. 136-8 du code de la sécurité sociale est abrogé »."]
    assert ("CSS", "L. 136-8") not in Q.citations_modifiees(alineas)
