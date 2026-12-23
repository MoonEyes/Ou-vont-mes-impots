"""Une étape que le passage n'a pas produite garde sa version publiée : on ne peut pas exiger que l'entrepôt la
redonne (issue #3). Seuls les essais de reproductibilité de CETTE étape sont sautés, rien d'autre."""
import json
import sys
from pathlib import Path

import passage_statuts as C

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))


def test_statuts_lus_dans_le_journal(tmp_path):
    f = tmp_path / "journal.json"
    assert C.statuts_du_passage(f) == {}
    f.write_text(json.dumps({"etapes": [{"etape": "recouvrement", "statut": "conserve"}]}), encoding="utf-8")
    assert C.statuts_du_passage(f) == {"recouvrement": "conserve"}


def test_seule_la_reproductibilite_d_une_etape_non_produite_est_sautee():
    statuts = {"recouvrement": "conserve", "logement": "produit", "marches": "conserve", "numerique_etat": "echec"}
    assert C.motif_saut("test_recouvrement", "test_production_reproductible", statuts)
    assert C.motif_saut("test_numerique_etat", "test_production_reproductible_octet_pour_octet", statuts)
    for module, nom in [("test_logement", "test_produire_deux_fois_donne_les_memes_octets"),      # produite
                        ("test_recouvrement", "test_controle_urssaf_egal_a_la_source"),          # autre essai
                        ("test_numerique_etat", "test_meme_nom_deux_fois_dans_une_edition_fait_echouer"),
                        ("test_marches", "test_synthetique_conforme_aux_schemas_et_reproductible"),
                        ("test_formation", "test_produire_deux_fois_donne_les_memes_octets")]:   # absente du journal
        assert C.motif_saut(module, nom, statuts) is None, nom


def test_categorie_inconnue_admise_seulement_si_l_etape_n_est_pas_produite():
    """Établissements de santé conservés : le cache d'entreprises peut ne pas les connaître tous. Une catégorie connue
    de personne physique reste refusée dans tous les cas."""
    import test_sante_etablissements as S
    assert S.categorie_admise(None, produite=False)
    assert not S.categorie_admise({"cj": None, "trouve": False}, produite=False)   # présent au cache, non trouvé
    assert not S.categorie_admise(None, produite=True)
    assert not S.categorie_admise({"cj": "1000"}, produite=False)   # entrepreneur individuel
    assert not S.categorie_admise({"cj": "1000"}, produite=True)
    assert S.categorie_admise({"cj": "7364"}, produite=True)


def test_l_essai_identique_aux_fichiers_publies_est_couvert_et_le_synthetique_ne_l_est_pas():
    statuts = {"sante_etablissements": "conserve", "fraicheur": "conserve"}
    assert C.motif_saut("test_sante_etablissements", "test_production_identique_aux_fichiers_publies", statuts)
    assert C.motif_saut("test_fraicheur", "test_deux_productions_identiques_octet_pour_octet", statuts) is None


def test_un_passage_interrompu_ne_laisse_pas_le_journal_du_precedent(tmp_path, monkeypatch):
    import argparse

    import pytest

    import tout

    def plante(*a, **k):
        raise RuntimeError("interrompu")

    (tmp_path / "journal.json").write_text('{"etapes": [{"etape": "x", "statut": "conserve"}]}', encoding="utf-8")
    monkeypatch.setattr(tout, "ETAT_DIR", tmp_path)
    monkeypatch.setattr(tout, "lancer_etape", plante)
    with pytest.raises(RuntimeError):
        tout.passage(argparse.Namespace(etapes="base", reprendre=False, budget=600, tracer=None, sans_reseau=True))
    assert not (tmp_path / "journal.json").exists()
