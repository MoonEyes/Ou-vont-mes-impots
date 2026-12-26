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
