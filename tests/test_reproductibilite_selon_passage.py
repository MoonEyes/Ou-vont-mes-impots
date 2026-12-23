"""Une étape que le passage n'a pas produite garde sa version publiée : on ne peut pas exiger que l'entrepôt la
redonne (issue #3). Seuls les essais de reproductibilité de CETTE étape sont sautés, rien d'autre."""
import json

import conftest as C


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
    assert not S.categorie_admise(None, produite=True)
    assert not S.categorie_admise({"cj": "1000"}, produite=False)   # entrepreneur individuel
    assert not S.categorie_admise({"cj": "1000"}, produite=True)
    assert S.categorie_admise({"cj": "7364"}, produite=True)
