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
    (["L'article 1391 b ter du code général des impôts est modifié."], [("CGI", "1391 B ter")]),
    (["L'article 1391 B ter du code général des impôts est modifié."], [("CGI", "1391 B ter")]),
    (["L'article 12 a du code général des impôts est modifié."], [("CGI", "12 A")]),
    ([CONTEXTE_CGI, "LES ARTICLES 12 ET 13 SONT MODIFIÉS."], [("CGI", "12"), ("CGI", "13")]),
    (["LES ARTICLES 12 ET 13 DU CODE GÉNÉRAL DES IMPÔTS SONT MODIFIÉS."], [("CGI", "12"), ("CGI", "13")]),
    (["L'ARTICLE 200 BIS DU CODE GÉNÉRAL DES IMPÔTS EST MODIFIÉ."], [("CGI", "200 bis")]),
    ([CONTEXTE_CGI, "Les articles 12 et 13 sont modifiés."], [("CGI", "12"), ("CGI", "13")]),
    (["L'article 200 bis du code général des impôts est modifié."], [("CGI", "200 bis")]),
    ([CONTEXTE_CGI, "L'article 1391 b ter du code de la sécurité sociale est modifié."], [("CSS", "1391 B ter")]),
    ([CONTEXTE_CGI, "L'article 12 ter du décret est modifié."], []),
    (["L'article L.136-8 du code de la sécurité sociale est modifié."], [("CSS", "L. 136-8")]),
    (["L'ARTICLE 1518 BIS DU CODE GÉNÉRAL DES IMPÔTS EST MODIFIÉ."], [("CGI", "1518 bis")]),
    # Suffixes alphabétiques synthétiques DE et ET : leur seul nom ne doit pas les exclure.
    (["L'article 12 DE du code général des impôts est modifié."], [("CGI", "12 DE")]),
    (["L'article 12 ET du code général des impôts est modifié."], [("CGI", "12 ET")]),
    (["L'article 12 de du code général des impôts est modifié."], [("CGI", "12 DE")]),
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
    ("L'article 12 a est modifié.", [("CGI", "12 A")]),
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
