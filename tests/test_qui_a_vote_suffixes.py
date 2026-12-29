"""Références juridiques : les mots de liaison ne sont pas des suffixes d'article (#6).

Fixtures inventées exclusivement : aucun accès à un entrepôt ou aux données publiées.
"""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import qui_a_vote as Q  # noqa: E402


@pytest.mark.parametrize("motif,texte,attendu", [
    ("NU", "article 21 de la loi", None),
    ("NU", "article 19 de la loi", None),
    ("NU", "article 20 du code", None),
    ("NU", "article 12 et 13", "12 et 13"),
    ("NU", "article 1391 B ter", "1391 B ter"),
    ("NU", "article L. 136-8", "L. 136-8"),
    ("NU", "article 200 bis", "200 bis"),
    ("NU", "article 198 au sens", "198"),
    ("NU", "article 145-2 du règlement", None),
    ("NU", "article 200 quaterdecies", "200 quaterdecies"),
    ("NU", "article 21 de la loi 99", None),
    ("NU", "articles 12, 13 et 14", "12, 13 et 14"),
    ("NU", "article 12 A", "12 A"),
    ("NU", "article 12 AB", "12 AB"),
    ("NU", "article 12 ter du code", None),
    ("NU", "article 200-1 ter du code", None),
    ("NU", "articles 12 et 13 du décret", None),
    ("NU", "article 198 de ce code", "198"),
    ("NU", "article 200 BIS", "200 BIS"),
    ("EXPLICITE", "les articles 12 et 13 du code général des impôts", "12 et 13"),
    ("EXPLICITE", "l'article L. 136-8 du code de la sécurité sociale", "L. 136-8"),
    ("EXPLICITE", "l'article 1391 B ter du code général des impôts", "1391 B ter"),
    ("MEME_CODE", "l'article 200 bis du même code", "200 bis"),
    ("MEME_CODE", "les articles 12 et 13 du code précité", "12 et 13"),
])
def test_numero_sans_mots_de_liaison(motif, texte, attendu):
    m = getattr(Q, motif).search(texte)
    resultat = next((v for v in m.groups() if v is not None), None) if m else None
    assert resultat == attendu


# Contrôle du parseur complet, pas seulement des captures de la grammaire.
# Les exemples sont inventés : aucun scrutin, aucun corpus réel.
CONTEXTE_CGI = "I. – Le code général des impôts est ainsi modifié :"


@pytest.mark.parametrize("alineas,attendu", [
    ([CONTEXTE_CGI, "L'article 21 de la loi est modifié."], []),
    ([CONTEXTE_CGI, "L'ARTICLE 21 DE LA LOI EST MODIFIÉ."], []),
    ([CONTEXTE_CGI, "L'ARTICLE 20 DU CODE DU TRAVAIL EST MODIFIÉ."], []),
    # V7 : lettres détachées minuscules ambiguës (article ou point). Préserver le numéro de main.
    (["L'article 1391 b ter du code général des impôts est modifié."], [("CGI", "1391")]),
    (["L'article 1391 B ter du code général des impôts est modifié."], [("CGI", "1391 B ter")]),
    (["L'article 12 a du code général des impôts est modifié."], [("CGI", "12")]),
    ([CONTEXTE_CGI, "LES ARTICLES 12 ET 13 SONT MODIFIÉS."], [("CGI", "12"), ("CGI", "13")]),
    (["LES ARTICLES 12 ET 13 DU CODE GÉNÉRAL DES IMPÔTS SONT MODIFIÉS."], [("CGI", "12"), ("CGI", "13")]),
    (["L'ARTICLE 200 BIS DU CODE GÉNÉRAL DES IMPÔTS EST MODIFIÉ."], [("CGI", "200 bis")]),
    ([CONTEXTE_CGI, "Les articles 12 et 13 sont modifiés."], [("CGI", "12"), ("CGI", "13")]),
    (["L'article 200 bis du code général des impôts est modifié."], [("CGI", "200 bis")]),
    ([CONTEXTE_CGI, "L'article 1391 b ter du code de la sécurité sociale est modifié."], [("CSS", "1391")]),
    ([CONTEXTE_CGI, "L'article 12 ter du décret est modifié."], []),
    (["L'article L.136-8 du code de la sécurité sociale est modifié."], [("CSS", "L. 136-8")]),
    (["L'ARTICLE 1518 BIS DU CODE GÉNÉRAL DES IMPÔTS EST MODIFIÉ."], [("CGI", "1518 bis")]),
    # DE et ET synthétiques restent possibles en majuscules devant une fin forte ;
    # « de » minuscule ne prouve pas l'identité d'un suffixe.
    (["L'article 12 DE du code général des impôts est modifié."], [("CGI", "12 DE")]),
    (["L'article 12 ET du code général des impôts est modifié."], [("CGI", "12 ET")]),
    (["L'article 12 de du code général des impôts est modifié."], [("CGI", "12")]),
])
def test_citations_avec_casse_et_contexte(alineas, attendu):
    assert Q.citations(alineas) == attendu


@pytest.mark.parametrize("texte,impot", [
    ("L'ARTICLE 1518 BIS DU CODE GÉNÉRAL DES IMPÔTS EST MODIFIÉ.", "taxe_fonciere"),
    ("L'article 278-0 BIS du code général des impôts est modifié.", "tva"),
    ("L'article l.136-8 du code de la sécurité sociale est modifié.", "csg"),
])
def test_suffixe_canonique_conserve_le_rattachement(texte, impot):
    assert set(Q.impots_cites(Q.citations([texte]))) == {impot}


@pytest.mark.parametrize("texte,classement_attendu", [
    ("L'article 1518 bis en vigueur est modifié.", True),
    ("L'article 1518 bis au titre de la loi est modifié.", True),
    ("L'article 1518 bis en application du décret est modifié.", True),
    ("L'article 1518 bis en ce qui concerne les immeubles est modifié.", True),
    ("L'ARTICLE 1518 BIS EN VIGUEUR EST MODIFIÉ.", None),
    ("L'article 1518 bis ne peut être modifié.", None),
])
def test_suffixe_court_exige_une_fin_de_reference(texte, classement_attendu):
    alineas = [CONTEXTE_CGI, texte]
    assert Q.citations(alineas) == [("CGI", "1518 bis")]
    # CHANGE_LE_CODE n'est pas insensible à la casse ; la grammaire, elle, l'est.
    if classement_attendu is not None:
        assert Q.objet_de_l_impot("taxe_fonciere", alineas)[0] == classement_attendu


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 12 A est modifié.", [("CGI", "12 A")]),
    ("L'article 12 a est modifié.", [("CGI", "12")]),
    ("Les articles 12 A et 13 B sont modifiés.", [("CGI", "12 A"), ("CGI", "13 B")]),
    ("Il est inséré un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    ("L'article 12 a été modifié.", [("CGI", "12")]),
    ("L'article 12 DE est modifié.", [("CGI", "12 DE")]),
])
def test_suffixe_alpha_garde_sa_signification(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


@pytest.mark.parametrize("texte,suffixe", [
    ("L'article 204 A dans sa rédaction en vigueur est modifié.", "A"),
    ("L'article 204 A (dans sa rédaction en vigueur) est modifié.", "A"),
    ("L'article 204 A mentionné au premier alinéa est modifié.", "A"),
    ("L'article 204 A est modifié.", "A"),
    ("L'article 204 AB dans sa rédaction en vigueur est modifié.", "AB"),
    ("L'article 204 AB (dans sa rédaction en vigueur) est modifié.", "AB"),
])
def test_suffixe_majuscule_et_prose_preservent_impot_revenu(texte, suffixe):
    alineas = [CONTEXTE_CGI, texte]
    assert Q.citations(alineas) == [("CGI", "204 " + suffixe)]
    assert set(Q.impots_cites(Q.citations(alineas))) == {"impot_revenu"}
    assert Q.objet_de_l_impot("impot_revenu", alineas)[0]


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 204 A du code général des impôts est modifié.", [("CGI", "204 A")]),
    ("L'article 204 A ne s'applique plus.", [("CGI", "204 A")]),
    ("L'article 204 A du même code est modifié.", [("CGI", "204 A")]),
    ("L'ARTICLE 204 A DANS SA RÉDACTION EN VIGUEUR EST MODIFIÉ.", [("CGI", "204 A")]),
    ("L'ARTICLE 1518 BIS EN VIGUEUR EST MODIFIÉ.", [("CGI", "1518 bis")]),
    ("L'article 1518 bis en vigueur est modifié.", [("CGI", "1518 bis")]),
    ("L'article 204 a été modifié.", [("CGI", "204")]),
])
def test_suffixe_et_prose_selon_casse(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


@pytest.mark.parametrize("texte,attendu,impot", [
    ("À l'article 83 et du II de l'article 158, le montant est remplacé.", [("CGI", "83"), ("CGI", "158")], "impot_revenu"),
    ("À la première phrase de l'article 1518 bis et du II de l'article 1518 ter, l'année est remplacée.", [("CGI", "1518 bis"), ("CGI", "1518 ter")], "taxe_fonciere"),
    ("À la fin du 2° de l'article 83 en est supprimée la dernière phrase.", [("CGI", "83")], "impot_revenu"),
    ("À l'article 279-0 bis A et du II bis de l'article 284, le montant est remplacé.", [("CGI", "279-0 bis A"), ("CGI", "284")], "tva"),
    ("L'article 278-0-bis est complété par un alinéa.", [("CGI", "278-0")], "tva"),
    ("L'article 197-I-3 est abrogé.", [("CGI", "197")], "impot_revenu"),
    ("L'article 197¹ est modifié.", [("CGI", "197")], "impot_revenu"),
    ("L'article 204 AB (Nouveau) est modifié.", [("CGI", "204 AB")], "impot_revenu"),
    ("L'article 204 AB 1°, est modifié.", [("CGI", "204 AB")], "impot_revenu"),
    ("L'article 204 AB – est modifié.", [("CGI", "204 AB")], "impot_revenu"),
    ("L'article 197 du code susvisé est modifié.", [("CGI", "197")], "impot_revenu"),
    ("L'article L. 136-8 du code de sécurité sociale est modifié.", [("CSS", "L. 136-8")], "csg"),
    ("L'article 81 bis ou de la loi est supprimé.", [("CGI", "81 bis")], "impot_revenu"),
    ("L'article 197 de la loi n° 2020-1 est abrogé.", [], None),
    ("L'article 197 du code du travail est abrogé.", [], None),
    ("L'article 12 ET du code général des impôts est modifié.", [("CGI", "12 ET")], None),
])
def test_regressions_du_juge_references_et_classement(texte, attendu, impot):
    alineas = [CONTEXTE_CGI, texte]
    assert Q.citations(alineas) == attendu
    if impot:
        assert impot in Q.impots_cites(Q.citations(alineas))
        assert Q.objet_de_l_impot(impot, alineas)[0]


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 197-I-3 de la loi n° 2020-1 est abrogé.", []),
    ("L'article 197¹ de la loi n° 2020-1 est modifié.", []),
    ("L'article 278-0-bis du code du travail est complété.", []),
    ("L'article 278-0-bis du code général des impôts est complété.", [("CGI", "278-0")]),
    ("L'article 197¹ du code général des impôts est modifié.", [("CGI", "197")]),
    ("L'article 1970 de la loi n° 2020-1 est modifié.", []),
    ("L'article 197-1 de la loi n° 2020-1 est modifié.", []),
])
def test_appendice_ne_masque_pas_un_code_ou_une_loi_explicite(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


@pytest.mark.parametrize("suffixe", ["AZ", "foo", "-foo", "-1x"])
def test_suffixe_inconnu_colle_ne_rend_pas_un_prefixe(suffixe):
    assert Q.citations([CONTEXTE_CGI, f"L'article 197{suffixe} est abrogé."]) == []


@pytest.mark.parametrize("texte,attendu", [
    ("À la fin de l'article 83 et de la première phrase de l'article 158, les mots sont supprimés.", ["83", "158"]),
    ("À l'article 83 ou du premier alinéa de l'article 158, les mots sont supprimés.", ["83", "158"]),
    ("À l'article 83 ou du dernier alinéa de l'article 158, les mots sont supprimés.", ["83", "158"]),
    ("L'article 83 a ainsi été modifié.", ["83"]),
    ("L'article 83 a, depuis, été modifié.", ["83"]),
    ("L'article 204 AB (1) est modifié.", ["204 AB"]),
    ("L'article 204 AB [1] est modifié.", ["204 AB"]),
    ("L'article 204 AB - est modifié.", ["204 AB"]),
    ("L'article 12 ET du code général des impôts est modifié.", ["12 ET"]),
    ("L'article 12 ET est modifié.", ["12 ET"]),
])
def test_groupes_nominaux_de_renvoi_et_auxiliaire(texte, attendu):
    alineas = [CONTEXTE_CGI, texte]
    assert Q.citations(alineas) == [("CGI", a) for a in attendu]



# V7 : distinguer structure (coordination, alinéa, appel de note) et suffixe
# canonique. Les lettres minuscules détachées restent ambiguës ; conserver le
# numéro historique plutôt que transformer le point visé en un autre article.
@pytest.mark.parametrize("texte,attendu,impot", [
    ("À l'article 83 et, à la fin de l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 83 et du a de l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 83 et de la même manière à l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 83 et du début de la première phrase de l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 83 et du même alinéa de l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 83 ou, le cas échéant, à l'article 158, le montant est remplacé.", ["83", "158"], "impot_revenu"),
    ("À l'article 1518 bis et du B de l'article 1518 ter, le montant est remplacé.", ["1518 bis", "1518 ter"], "taxe_fonciere"),
    ("L'article 31 et, au plus tard, est modifié.", ["31"], None),
    ("L'article 83 et des modalités précises est modifié.", ["83"], "impot_revenu"),
    ("L'article 83 ou du dernier passage est modifié.", ["83"], "impot_revenu"),
    ("L'article 83 ou, suivant les circonstances, est modifié.", ["83"], "impot_revenu"),
    ("L'article 83, ou celui-ci, est modifié.", ["83"], "impot_revenu"),
    ("L'article 197 al. 2 est modifié.", ["197"], "impot_revenu"),
    ("L'article 279 a est modifié.", ["279"], "tva"),
    ("L'article 279 b bis est modifié.", ["279"], "tva"),
    ("L'article 279 b bis a du code général des impôts est modifié.", ["279"], "tva"),
    ("L'article 279 B bis A du code général des impôts est modifié.", ["279 B bis A"], "tva"),
    ("L'article 279-0 bis A est modifié.", ["279-0 bis A"], "tva"),
    ("L'article 81A est modifié.", ["81 A"], None),
    ("L'article 1391B est modifié.", ["1391 B"], "taxe_fonciere"),
    ("L'article 1518bis est modifié.", ["1518 bis"], "taxe_fonciere"),
    ("L'article 238bis est modifié.", ["238 bis"], None),
    ("L'article 200ter est modifié.", ["200 ter"], None),
    ("L'article 199undecies B est modifié.", ["199 undecies B"], None),
    ("L'article 278-0bis est modifié.", ["278-0 bis"], "tva"),
    ("L'article 1er est modifié.", ["1"], None),
    ("L'article 12 ET du code général des impôts est modifié.", ["12 ET"], None),
    ("Les articles 12 DE et 13 AB sont modifiés.", ["12 DE", "13 AB"], None),
    ("LES ARTICLES 12 ET 13 SONT MODIFIÉS.", ["12", "13"], None),
    ("L'ARTICLE 83 OU, LE CAS ÉCHÉANT, À L'ARTICLE 158 EST MODIFIÉ.", ["83", "158"], None),
])
def test_grammaire_v7_frontieres_structurales(texte, attendu, impot):
    al = [CONTEXTE_CGI, texte]
    assert Q.citations(al) == [("CGI", n) for n in attendu]
    if impot:
        assert impot in Q.impots_cites(Q.citations(al))
        assert Q.objet_de_l_impot(impot, al)[0]


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 279 b bis a du code de la sécurité sociale est modifié.", [("CSS", "279")]),
    ("L'article 279 b bis a du code du travail est modifié.", []),
    ("L'article 279 b bis a de la loi est modifié.", []),
    ("L'article 1391B du code du travail est modifié.", []),
    ("L'article 1518bis de la loi est modifié.", []),
    ("L'article 278-0bis du code général des impôts est modifié.", [("CGI", "278-0 bis")]),
    ("L'article 1er de l'ordonnance est modifié.", []),
    ("Les articles 1391B et 1400 de la loi sont modifiés.", []),
    ("L'article 197foo du code général des impôts est modifié.", []),
])
def test_grammaire_v7_ne_pas_revenir_avant_la_fin_de_reference(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


def test_grammaire_v7_coordination_css():
    assert Q.citations(["I. – Le code de la sécurité sociale est ainsi modifié :",
                        "À l'article L. 136-8 et, au III de l'article L. 136-6, le taux est modifié."]) == [
                            ("CSS", "L. 136-8"), ("CSS", "L. 136-6")]


@pytest.mark.parametrize("texte,attendu", [
    ("Les articles 12 a, 13 b et 14 C du code général des impôts sont modifiés.", [("CGI", "12"), ("CGI", "13"), ("CGI", "14 C")]),
    ("Les articles 12 a, 13 b et 14 C du code du travail sont modifiés.", []),
    ("Les articles 12 ET, 13 AB du code général des impôts sont modifiés.", [("CGI", "12 ET"), ("CGI", "13 AB")]),
    ("L'article 1391 b ter du même code est modifié.", [("CGI", "1391")]),
    ("L'article 1391 b ter de ce même code est modifié.", [("CGI", "1391")]),
    ("L'article 14 de l'ordonnance n° 96-50 est modifié.", [("CRDS", "14")]),
    ("L'article 197 de l'ordonnance n° 123 est modifié.", []),
])
def test_grammaire_v7_liste_et_source(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 21 de cette loi est ainsi rédigé.", []),
    ("L'ARTICLE 21 DE CETTE LOI EST AINSI RÉDIGÉ.", []),
    ("Les articles 12 et 13 de cette ordonnance sont modifiés.", []),
    ("Il est inséré dans le code des transports un article 87 bis ainsi rédigé :", []),
    ("Il est inséré dans le code de la sécurité sociale un article L. 136-8 ainsi rédigé :", [("CSS", "L. 136-8")]),
    ("Il est inséré dans le code général des impôts un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    ("L'article 204 Ab est ainsi rédigé :", [("CGI", "204 AB")]),
    ("L'article 83 Et, à la fin de l'article 158, est modifié.", [("CGI", "83"), ("CGI", "158")]),
    ("L'article 1382J est modifié.", [("CGI", "1382 J")]),
    ("L'article 199octies A est complété.", [("CGI", "199 octies A")]),
    ("L'article 204 Ab du code du travail est modifié.", []),
    ("L'article 1518bis de cette loi est modifié.", []),
    ("L'article 39 az du code général des impôts est modifié.", [("CGI", "39")]),
])
def test_grammaire_v7_portee_source_et_suffixes_formes_compactes(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


def test_grammaire_v7_renvoi_compact_differe_de_la_modification():
    texte = ("Par dérogation aux articles 1379 et 1586 du code général des impôts, le produit de la "
             "composante prévue à l'article 1519D du même code, afférent aux installations, est réparti, "
             "pour chaque installation, dans les conditions suivantes :")
    assert set(Q.citations([texte])) == {("CGI", "1379"), ("CGI", "1586"), ("CGI", "1519 D")}
    assert set(Q.citations_modifiees([texte])) == {("CGI", "1379"), ("CGI", "1586")}
    direct = [CONTEXTE_CGI, "L'article 1519D est modifié."]
    assert Q.citations_modifiees(direct) == [("CGI", "1519 D")]


@pytest.mark.parametrize("texte,attendu", [
    ("L'article 83 de cette même loi est modifié.", []),
    ("L'article 83 de la même loi est modifié.", []),
    ("L'article 83 de ce décret est modifié.", []),
    ("L'article 83 dudit décret est modifié.", []),
    ("L'article 83 de l'arrêté est modifié.", []),
    ("L'article 83 de ce code est modifié.", [("CGI", "83")]),
    ("L'article 83 de la présente loi est modifié.", []),
    ("Il est inséré dans la loi n° 1 un article 87 bis ainsi rédigé :", []),
    ("Il est inséré un article 87 bis dans le code des transports ainsi rédigé :", []),
    ("Il est ajouté un article 87 bis au code des transports ainsi rédigé :", []),
    ("Il est inséré un article 87 bis dans la loi n° 1 ainsi rédigé :", []),
    ("Il est inséré un article 1382 J dans le code général des impôts ainsi rédigé :", [("CGI", "1382 J")]),
    ("Il est inséré un article L. 136-8 au code de la sécurité sociale ainsi rédigé :", [("CSS", "L. 136-8")]),
    ("Il est inséré dans le code de la sécurité sociale un article L. 136-8 dans le code des transports ainsi rédigé :", []),
    ("Il est inséré dans le code des transports un article 1382 J au code général des impôts ainsi rédigé :", [("CGI", "1382 J")]),
    ("L'article 39 AZ du code général des impôts est modifié.", [("CGI", "39 AZ")]),
])
def test_grammaire_v7_source_juridique_structure(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


@pytest.mark.parametrize("texte,attendu", [
    ("Les articles 83 et 157 bis de ces lois sont complétés.", []),
    ("Les articles 83 et 157 bis de ces règlements sont complétés.", []),
    ("L'article 83 de ces codes est modifié.", []),
    ("L'article 1518bisA est modifié.", [("CGI", "1518 bis A")]),
    ("L'article 1518 bisA est modifié.", [("CGI", "1518 bis A")]),
    ("L'article 1518bisA du code du travail est modifié.", []),
    ("L'article 197fooA est modifié.", []),
])
def test_grammaire_v7_pluriels_et_suffixes_enchaines(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


def test_grammaire_v7_fraction_produit_renvoi_feminin():
    texte = "La fraction du produit définie à l’article 157 bis est répartie entre les collectivités :"
    assert Q.citations([CONTEXTE_CGI, texte]) == [("CGI", "157 bis")]
    assert not Q.objet_de_l_impot("impot_revenu", [CONTEXTE_CGI, texte])[0]
    # En revanche, la modification directe n'est pas un renvoi de répartition.
    assert Q.objet_de_l_impot("impot_revenu", [CONTEXTE_CGI, "L'article 157 bis est modifié."])[0]


@pytest.mark.parametrize("texte,attendu", [
    ("Le 1 du I de la section 2 du code général des impôt est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    ("L'article 1382 J du code général des impôt est modifié.", [("CGI", "1382 J")]),
    ("Article 4L'article 47 est modifié.", [("CGI", "4"), ("CGI", "47")]),
    ("Article 4L’article 47 est modifié.", [("CGI", "4"), ("CGI", "47")]),
])
def test_grammaire_v7_variations_attestees_du_corpus(texte, attendu):
    assert Q.citations([CONTEXTE_CGI, texte]) == attendu


# Une destination de création est soit un texte autonome, soit une subdivision
# de ce texte. Le livre numéroté n'est pas une nouvelle loi ; un ouvrage juridique
# autonome (p. ex. le livre des procédures fiscales) l'est. Ces témoins sont
# exclusivement des formulations inventées, sans données ni noms de personnes.
CONTEXTE_CIBS = "I. – Le code des impositions sur les biens et services est ainsi modifié :"
CONTEXTE_CSS = "I. – Le code de la sécurité sociale est ainsi modifié :"


@pytest.mark.parametrize("contexte,texte,attendu", [
    (None, CONTEXTE_CIBS + " 1° Le paragraphe 3 du chapitre III du titre Ier du livre III est complété par un article L. 313-30-1 ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (CONTEXTE_CIBS, "Le paragraphe 3 de la sous-section 2 du chapitre III du livre III est complété par un article L. 313-30-1 ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (CONTEXTE_CGI, "Le chapitre III du titre Ier du livre III est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CSS, "La section 2 du livre Ier est complétée par un article L. 136-8 ainsi rédigé :", [("CSS", "L. 136-8")]),
    (CONTEXTE_CGI, "Le titre Ier du livre premier est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CIBS, "Le titre 1 du livre 3 est complété par un article L. 313-30-1 ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (CONTEXTE_CGI, "Le chapitre III du livre IV bis est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "Il est inséré dans le livre III un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "Il est inséré un article 1382 J dans le livre III ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "Il est inséré un article 1382 J dans le chapitre III ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "Il est inséré un article 1382 J dans la section 3 du livre III du code des transports ainsi rédigé :", []),
    (CONTEXTE_CGI, "Il est inséré un article L. 313-30-1 dans le livre III du code des impositions sur les biens et services ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (CONTEXTE_CGI, "Le chapitre III du livre II du code des transports est complété par un article 1382 J ainsi rédigé :", []),
    (None, "Le code des impositions sur les biens et services, au livre III, est complété par un article L. 313-30-1 ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (CONTEXTE_CGI, "Le livre des procédures fiscales est complété par un article 1382 J ainsi rédigé :", []),
    (CONTEXTE_CGI, "Le titre Ier du livre des procédures fiscales est complété par un article 1382 J ainsi rédigé :", []),
    (CONTEXTE_CGI, "Il est inséré un article 1382 J dans le livre des procédures fiscales ainsi rédigé :", []),
    (CONTEXTE_CGI, "Il est inséré dans le livre Ier de la loi n° 1 un article 1382 J ainsi rédigé :", []),
    (CONTEXTE_CGI, "Il est inséré dans le code de la sécurité sociale un article L. 136-8 dans le livre Ier ainsi rédigé :", [("CSS", "L. 136-8")]),
    (CONTEXTE_CGI, "Il est inséré dans le code des transports un article 1382 J dans le livre Ier ainsi rédigé :", []),
    (CONTEXTE_CIBS, "Il est inséré dans le chapitre III du code des transports un article 1382 J dans le livre III du code général des impôts ainsi rédigé :", [("CGI", "1382 J")]),
    (None, "Il est inséré dans le livre III un article 1382 J ainsi rédigé :", []),
    (None, "Il est inséré un article L. 313-30-1 dans le chapitre III du livre III du code des impositions sur les biens et services ainsi rédigé :", [("CIBS", "L. 313-30-1")]),
    (None, "Le livre III du code général des impôts est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "Le code des transports est complété par un article L. 136-8 dans le livre III du code de la sécurité sociale ainsi rédigé :", [("CSS", "L. 136-8")]),
    (CONTEXTE_CGI, "Le livre 1 du règlement n° 123 est complété par un article 1382 J ainsi rédigé :", []),
    (CONTEXTE_CGI, "Le chapitre du livre II et du titre IV est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (None, "Les livres Ier et II du code général des impôts sont complétés par deux articles 1382 J et 1382 K ainsi rédigés :", [("CGI", "1382 J"), ("CGI", "1382 K")]),
    (CONTEXTE_CGI, "Le livre des procédures fiscales, au livre III, est complété par un article 1382 J ainsi rédigé :", []),
    (CONTEXTE_CGI, "Le livre premier est complété par un article 1382 J ainsi rédigé :", [("CGI", "1382 J")]),
    (CONTEXTE_CGI, "II. – Le livre III est complété par un article 1382 J ainsi rédigé :", []),
])
def test_creation_destination_texte_ou_subdivision(contexte, texte, attendu):
    alineas = [contexte, texte] if contexte else [texte]
    assert Q.citations(alineas) == attendu
    assert Q.citations_modifiees(alineas) == attendu


def test_creation_subdivision_objet_fiscal():
    alcool = [CONTEXTE_CIBS, "Le chapitre III du livre III est complété par un article L. 313-30-1 ainsi rédigé :"]
    foncier = [CONTEXTE_CGI, "Le chapitre III du livre III est complété par un article 1382 J ainsi rédigé :"]
    assert Q.objet_de_l_impot("alcool", alcool)[0]
    assert Q.objet_de_l_impot("taxe_fonciere", foncier)[0]
    assert not Q.objet_de_l_impot("taxe_fonciere", [CONTEXTE_CGI, "Le livre des procédures fiscales est complété par un article 1382 J ainsi rédigé :"])[0]


# Refus 8124569540 : témoin exact des quatorze créations inventées par le juge.
_CGI_V9 = "Le code général des impôts est ainsi modifié :"
_CIBS_V9 = "Le code des impositions sur les biens et services est ainsi modifié :"

@pytest.mark.parametrize("contexte,texte,attendu,impot", [
(_CGI_V9,"Au chapitre Ier du même code, il est inséré un article 1383 bis ainsi rédigé :",[("CGI","1383 bis")],"taxe_fonciere"),
(_CGI_V9,"Le même code est complété par un article 1520 bis ainsi rédigé :",[("CGI","1520 bis")],"teom"),
(_CGI_V9,"1° La section V du chapitre Ier du titre II de la première partie du livre Ier du même code est complétée par un article 1391 F ainsi rédigé :",[("CGI","1391 F")],"taxe_fonciere"),
(_CGI_V9,"Au livre Ier du code précité, il est inséré un article 1383 bis ainsi rédigé :",[("CGI","1383 bis")],"taxe_fonciere"),
(_CGI_V9,"1° La section II du même code est complétée par un article 278-0 ter ainsi rédigé :",[("CGI","278-0 ter")],"tva"),
(_CGI_V9,"Après l'article 1019 du même code, il est inséré un article 1382 J ainsi rédigé :",[("CGI","1019"),("CGI","1382 J")],"taxe_fonciere"),
(_CGI_V9,"1° Après l'article 278-0 bis du même code, il est inséré un article 278-0 ter ainsi rédigé :",[("CGI","278-0 bis"),("CGI","278-0 ter")],None),
(_CIBS_V9,"Après l'article L. 314-24 du même code, il est inséré un article L. 314-24-1 ainsi rédigé :",[("CIBS","L. 314-24"),("CIBS","L. 314-24-1")],None),
(_CGI_V9,"Dans la même section, dans sa rédaction résultant de la loi n° 2025-127 du 14 février 2025, il est inséré un article 1382 J ainsi rédigé :",[("CGI","1382 J")],"taxe_fonciere"),
(_CGI_V9,"À compter de l'entrée en vigueur du décret prévu au II, il est inséré un article 1382 J ainsi rédigé :",[("CGI","1382 J")],"taxe_fonciere"),
(None,"Le code général des impôts, dans sa rédaction résultant de la loi n° 2025-127, est complété par un article 1382 J ainsi rédigé :",[("CGI","1382 J")],"taxe_fonciere"),
(_CGI_V9,"Il est inséré, après l'article 197, un article 197-1 ainsi rédigé :",[("CGI","197-1"),("CGI","197")],None),
(_CGI_V9,"Est inséré après l'article 1383 un article 1383 bis ainsi rédigé :",[("CGI","1383 bis"),("CGI","1383")],None),
(_CGI_V9,"Sont insérés, à la suite de l'article 1520, deux articles 1520 bis et 1520 ter ainsi rédigé :",[("CGI","1520 bis"),("CGI","1520 ter"),("CGI","1520")],None),
])
def test_creation_v9_refus_exact(contexte, texte, attendu, impot):
    alineas = [contexte, texte] if contexte else [texte]
    assert Q.citations(alineas) == attendu
    if impot:
        assert Q.objet_de_l_impot(impot, alineas)[0]


# Produit cartésien de rôles juridiques : cible, anaphore, contexte, version/date,
# renvoi et repère. Chaque attendu vient de la destination explicitement posée
# par le générateur, jamais de la sortie du parseur. Fixtures fictives.
def _cas_creation_v9():
    import itertools
    codes={'CGI':'code général des impôts','CSS':'code de la sécurité sociale','CIBS':'code des impositions sur les biens et services'}
    ctxs={None:None,**{c:'Le '+n+' est ainsi modifié :' for c,n in codes.items()}}
    created={'CGI':'1382 J','CSS':'L. 136-8 bis','CIBS':'L. 314-24-1',None:'1382 J'}
    cases=[]
    for ctx,meta,ana in itertools.product(ctxs,['','dans sa rédaction résultant de la loi n° 1, ','dans sa version issue de l’article 2 de la loi n° 1, ','à compter de l’entrée en vigueur du décret prévu au II, '],['du même code','du code précité','de ce code']):
     a=created[ctx];cases.append((ctx,f'Au chapitre Ier {ana}, {meta}il est inséré un article {a} ainsi rédigé :',[(ctx,a)] if ctx else []))
    for ctx,target,meta in itertools.product(ctxs,[*codes,'foreign'],['',', dans sa rédaction issue de la loi n° 1,',', conformément à la loi n° 1,',', dans les conditions prévues à l’article 2 du code des transports,']):
     c=codes.get(target,'code des transports');a=created.get(target,'1382 J')
     cases.append((ctx,f'Le {c}{meta} est complété par un article {a} ainsi rédigé :',[(target,a)] if target in codes else []))
    for ctx,target in itertools.product(ctxs,[*codes,'foreign']):
     c=codes.get(target,'code des transports');a=created.get(target,'1382 J')
     cases.append((ctx,f'Il est inséré un article {a} dans le livre III du {c} ainsi rédigé :',[(target,a)] if target in codes else []))
    for ctx in ['CGI','CSS','CIBS']:
     a=created[ctx];rep={'CGI':'197','CSS':'L. 136-7','CIBS':'L. 314-24'}[ctx]
     cases.append((ctx,f'Il est inséré, après l’article {rep}, un article {a} ainsi rédigé :',[(ctx,a),(ctx,rep)]))
     cases.append((ctx,f'Après l’article {rep} du même code, il est inséré un article {a} ainsi rédigé :',[(ctx,rep),(ctx,a)]))
     cases.append((ctx,f'Il est inséré, après l’article {rep}, un article {a} dans le code des transports ainsi rédigé :',[(ctx,rep)]))
     cases.append((ctx,f'Il est inséré, après l’article {rep} du code des transports, un article {a} dans le {codes[ctx]} ainsi rédigé :',[(ctx,a)]))
    for ctx in ctxs:
     a=created[ctx]
     for text in [f"Il est inséré un article {a} dans le même code ainsi rédigé :",f"Il est inséré un article {a} dans ce code ainsi rédigé :",f"Il est inséré un article {a} au chapitre Ier du code susvisé ainsi rédigé :"]:
      cases.append((ctx,text,[(ctx,a)] if ctx else []))
     for target in ['foreign',*codes]:
      n=codes.get(target,'code des transports');num=created.get(target,'1382 J')
      cases.append((ctx,f"Le {n} est complété par un article {num} dans ce code ainsi rédigé :",[(target,num)] if target in codes else []))
      cases.append((ctx,f"Il est inséré un article {num} dans le livre III du {n}, dans sa rédaction résultant de la loi n° 1, ainsi rédigé :",[(target,num)] if target in codes else []))
    return [(ctxs[ctx], texte, attendu) for ctx, texte, attendu in cases]


@pytest.mark.parametrize("contexte,texte,attendu", _cas_creation_v9())
def test_creation_v9_combinations(contexte, texte, attendu):
    alineas = [contexte, texte] if contexte else [texte]
    assert Q.citations(alineas) == attendu


@pytest.mark.parametrize("texte,attendu", [
    ("Le code général des impôts, dans les conditions prévues à l'article L. 136-8 du code de la sécurité sociale, est complété par un article 1382 J ainsi rédigé :", [("CSS", "L. 136-8"), ("CGI", "1382 J")]),
    ("Le code général des impôts, dans sa rédaction résultant de l'article L. 136-8 du code de la sécurité sociale, est complété par un article 1382 J ainsi rédigé :", [("CSS", "L. 136-8"), ("CGI", "1382 J")]),
    ("Il est inséré, après l'article L. 136-8 du code de la sécurité sociale, un article 1382 J dans le code des transports ainsi rédigé :", [("CSS", "L. 136-8")]),
    ("La section V du code des transports, dans sa rédaction résultant de la loi n° 1, est complétée par un article 1382 J ainsi rédigé :", []),
])
def test_creation_v9_renvoi_ne_prend_pas_la_destination(texte, attendu):
    assert Q.citations([_CGI_V9, texte]) == attendu


# Provenance relative, intitulé de loi, coordination de destinations et verbe
# de création : le rôle de la désignation, non sa seule position, fait foi.
@pytest.mark.parametrize("contexte,texte,attendu", [
    ("Le code de la sécurité sociale est ainsi modifié :", "Au chapitre Ier du même code, tel qu'il résulte de la loi n° 2026-9, il est inséré un article L. 136-3-1 ainsi rédigé :", [("CSS", "L. 136-3-1")]),
    (None, "Le code général des impôts et le code de la sécurité sociale sont complétés par un article 1388 bis ainsi rédigé :", []),
    (_CIBS_V9, "Au chapitre IV du code précité, dans sa rédaction en vigueur à la date du décret n° 2026-222, il est inséré un article L. 312-52-1 ainsi rédigé :", [("CIBS", "L. 312-52-1")]),
    (_CGI_V9, "La loi n° 2026-78 relative au code général des impôts est complétée par un article 1388 bis ainsi rédigé :", []),
    ("Le code de la sécurité sociale est ainsi modifié :", "Il est créé un article L. 136-2-9 dans le code du travail ainsi rédigé :", []),
])
def test_creation_v10_sources_coordonnees_et_metadata(contexte, texte, attendu):
    assert Q.citations([contexte, texte] if contexte else [texte]) == attendu


def _cas_creation_v10():
    import itertools
    codes={'CGI':'code général des impôts','CSS':'code de la sécurité sociale','CIBS':'code des impositions sur les biens et services'}
    ctxs={None:None,**{c:'Le '+n+' est ainsi modifié :' for c,n in codes.items()}}
    created={'CGI':'1382 J','CSS':'L. 136-8 bis','CIBS':'L. 314-24-1','foreign':'1382 J'}
    sources={**codes,'foreign':'code des transports'}
    cases=[]
    for ctx,target,relation in itertools.product(ctxs,sources,["tel qu'il résulte de la loi n° 1","tel qu'il est issu de la loi n° 1","dans sa rédaction en vigueur à la date du décret n° 1","relatif au code général des impôts","concernant le code de la sécurité sociale","portant modification du code des impositions sur les biens et services"]):
     n=sources[target];a=created[target];cases.append((ctx,f'Le {n}, {relation}, est complété par un article {a} ainsi rédigé :',[(target,a)] if target in codes else []))
    for ctx,meta in itertools.product(ctxs,["relative au code général des impôts","concernant le code de la sécurité sociale","portant modification du code des impositions sur les biens et services","modifiant le code général des impôts"]):
     cases.append((ctx,f'La loi n° 42 {meta} est complétée par un article 1382 J ainsi rédigé :',[]))
     cases.append((ctx,f'Il est créé un article 1382 J dans la loi n° 42 {meta} ainsi rédigé :',[]))
    for ctx,x,y in itertools.product(ctxs,sources,sources):
     n,m=sources[x],sources[y];a=created[x]
     cases.append((ctx,f'Le {n} et le {m} sont complétés par un article {a} ainsi rédigé :',[(x,a)] if x==y and x in codes else []))
     cases.append((ctx,f'Le {n} ou le {m} est complété par un article {a} ainsi rédigé :',[(x,a)] if x==y and x in codes else []))
     cases.append((ctx,f'Le {n} et le {m} sont complétés par un article L. 136-8 bis dans le code de la sécurité sociale ainsi rédigé :',[("CSS","L. 136-8 bis")]))
    for ctx,target in itertools.product(ctxs,sources):
     n=sources[target];a=created[target]
     cases.append((ctx,f'Il est créé un article {a} dans le {n} ainsi rédigé :',[(target,a)] if target in codes else []))
    return [(ctxs[ctx], texte, attendu) for ctx, texte, attendu in cases]


@pytest.mark.parametrize("contexte,texte,attendu", _cas_creation_v10())
def test_creation_v10_combinations(contexte, texte, attendu):
    assert Q.citations([contexte, texte] if contexte else [texte]) == attendu


# Le point minuscule terminal est une subdivision, jamais un nouveau suffixe
# canonique. Les références étrangères et tokens inconnus restent exclus.
# Fixtures inventées uniquement ; aucun entrepôt ni données publiées.
@pytest.mark.parametrize("alineas,attendu,impots", [
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 726-II-b est modifié."], [("CGI", "726")], []),  # R01
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 200-1-a est modifié."], [("CGI", "200-1")], []),  # R02
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-a est modifié."], [("CGI", "197")], ["impot_revenu"]),  # R03
    (["L'article 278-0-b du code général des impôts est modifié."], [("CGI", "278-0")], ["tva"]),  # R04
    (["L'article L. 136-8-a du code de la sécurité sociale est modifié."], [("CSS", "L. 136-8")], ["csg"]),  # R05
    (["L'article L. 312-52-1-b du code des impositions sur les biens et services est modifié."], [("CIBS", "L. 312-52-1")], ["accises_energie"]),  # R06
    (["I. – Le code des impositions sur les biens et services est ainsi modifié :", "L'article L. 314-24-II-b est modifié."], [("CIBS", "L. 314-24")], ["tabac"]),  # R07
    (["Les articles 197-a et 198-b du code général des impôts sont modifiés."], [("CGI", "197"), ("CGI", "198")], ["impot_revenu"]),  # R08
    (["I. – Le code général des impôts est ainsi modifié :", "Les articles 197-I-3-b, 198-z et 200-1-a sont modifiés."], [("CGI", "197"), ("CGI", "198"), ("CGI", "200-1")], ["impot_revenu"]),  # R09
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 1520-I-b du même code est modifié."], [("CGI", "1520")], ["teom"]),  # R10
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-a du code précité est modifié."], [("CGI", "197")], ["impot_revenu"]),  # R11
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197‑a est modifié."], [("CGI", "197")], ["impot_revenu"]),  # R12
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197‐a est modifié."], [("CGI", "197")], ["impot_revenu"]),  # R13
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 726-II est modifié."], [("CGI", "726")], []),  # C01
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-I-3 est modifié."], [("CGI", "197")], ["impot_revenu"]),  # C02
    (["L'article 278-0-bis du code général des impôts est complété."], [("CGI", "278-0")], ["tva"]),  # C03
    (["L'article 1391 B ter du code général des impôts est modifié."], [("CGI", "1391 B ter")], ["taxe_fonciere"]),  # C04
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-foo est abrogé."], [], []),  # C05
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-1x est abrogé."], [], []),  # C06
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197AZ est abrogé."], [], []),  # C07
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-a de la loi n° 2020-1 est modifié."], [], []),  # C08
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-II-b du code du travail est modifié."], [], []),  # C09
    (["L'article 197-a est modifié."], [], []),  # C10
    (["I. – Le code général des impôts est ainsi modifié :", "Les articles 197 et 198 sont modifiés."], [("CGI", "197"), ("CGI", "198")], ["impot_revenu"]),  # C11
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197 a du code général des impôts est modifié."], [("CGI", "197")], ["impot_revenu"]),  # C12
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197-a est modifié à due concurrence."], [], []),  # C13
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197 de la loi est modifié."], [], []),  # C14
    (["L'article L. 136-8 du code de la sécurité sociale est modifié."], [("CSS", "L. 136-8")], ["csg"]),  # C15
    (["I. – Le code général des impôts est ainsi modifié :", "L'article 197¹ de la loi n° 2020-1 est modifié."], [], []),  # C16
    (["L'article 204 AB du code général des impôts est modifié."], [("CGI", "204 AB")], ["impot_revenu"]),  # C17
])
def test_point_final_minuscule_apres_tiret(alineas, attendu, impots):
    assert Q.citations(alineas) == attendu
    assert Q.citations_modifiees(alineas) == attendu
    assert sorted(Q.impots_cites(Q.citations(alineas))) == sorted(impots)
