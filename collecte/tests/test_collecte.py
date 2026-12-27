"""Tests hors reseau du collecteur : telechargement, reprise, plans de sources, manifeste."""
import hashlib
import json

import pytest

import collecte as C
from faux_reseau import FauxResp, client

ODS = "https://ods.test"


def _parquet_valide() -> bytes:
    import io
    import pyarrow as pa
    import pyarrow.parquet as pq
    b = io.BytesIO()
    pq.write_table(pa.table({"a": [1, 2]}), b)
    return b.getvalue()


PARQUET_OK = _parquet_valide()
PORTAILS = {"t": ODS}
META = {"has_records": True, "metas": {"default": {"modified": "2025-01-01T00:00:00+00:00",
                                                   "data_processed": "x", "metadata_processed": "y"}}}


def test_telecharger_simple_et_sha(lac):
    corps = b"a;b\n1;2\n3;4\n"
    c = client({"u": FauxResp(200, corps, {"ETag": '"e1"', "Last-Modified": "lm"})})
    res = C.telecharger(c, "u", lac / "x.csv")
    assert res["sha256"] == hashlib.sha256(corps).hexdigest()
    assert res["octets"] == len(corps) and res["etag"] == '"e1"'
    assert (lac / "x.csv").read_bytes() == corps
    assert not (lac / "x.csv.part").exists()


def test_telecharger_conditionnel_304(lac):
    (lac).mkdir(parents=True)
    (lac / "x.csv").write_bytes(b"ancien")
    vu = {}

    def route(h, p):
        vu.update(h)
        return FauxResp(304)
    c = client({"u": route})
    res = C.telecharger(c, "u", lac / "x.csv", ancien={"etag": '"e1"', "last_modified": "lm", "octets": 6,
                                            "sha256": hashlib.sha256(b"ancien").hexdigest()})
    assert res == {"inchange": True}
    assert vu["If-None-Match"] == '"e1"'
    assert (lac / "x.csv").read_bytes() == b"ancien"


def test_telecharger_reprise_range_apres_coupure(lac):
    corps = b"0123456789abcdefghij"
    appels = []

    def route(h, p):
        appels.append(h)
        if "Range" in h:
            debut = int(h["Range"].split("=")[1].rstrip("-"))
            return FauxResp(206, corps[debut:], {"ETag": '"v"'})
        return FauxResp(200, corps, {"ETag": '"v"'}, coupe_apres=8)
    c = client({"u": route})
    res = C.telecharger(c, "u", lac / "f.bin")
    assert (lac / "f.bin").read_bytes() == corps
    assert res["sha256"] == hashlib.sha256(corps).hexdigest()
    assert appels[1]["Range"] == "bytes=8-" and appels[1]["If-Range"] == '"v"'


def test_refus_acces_non_contourne(lac):
    c = client({"u": FauxResp(403, b"interdit")})
    with pytest.raises(RuntimeError, match="acces refuse"):
        C.telecharger(c, "u", lac / "f.bin")
    assert len(c.s.appels) == 1


def test_delai_depasse(lac):
    c = client({"u": FauxResp(200, b"x" * 100)})
    with pytest.raises(C.DelaiDepasse):
        C.telecharger(c, "u", lac / "f.bin", deadline=0.0001)


def test_plan_pieces_jointes_forme_ods_v21():
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    pj = {"links": [], "attachments": [
        {"href": f"{api}/attachments/plr_nomenclature_xls",
         "metas": {"id": "plr_nomenclature_xls", "title": "PLR-Nomenclature.xls", "mimetype": "application/vnd.ms-excel"}}]}
    c = client({api: FauxResp(json_data={**META, "has_records": False}), f"{api}/attachments": FauxResp(json_data=pj)})
    plan = C.plan_source(c, {"id": "s", "type": "ods_pieces_jointes", "portail": "t", "dataset": "ds"}, PORTAILS)
    f = plan["fichiers"][0]
    assert f["url"] == f"{api}/attachments/plr_nomenclature_xls"
    assert f["nom"] == "s/PLR-Nomenclature.xls"
    assert f["signature"].startswith("2025-01-01")


def test_plan_ods_export_refuse_jeu_sans_enregistrements():
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    c = client({api: FauxResp(json_data={**META, "has_records": False})})
    with pytest.raises(RuntimeError, match="sans enregistrements"):
        C.plan_source(c, {"id": "s", "type": "ods_export", "portail": "t", "dataset": "ds"}, PORTAILS)


def test_plan_datagouv_ignore_lourd_et_html():
    ds = {"last_update": "d", "resources": [
        {"id": "aaaaaaaa1", "title": "gros.csv", "format": "csv", "url": "https://x/gros.csv", "filesize": 5 * 10**8, "type": "main"},
        {"id": "bbbbbbbb2", "title": "petit.csv", "format": "csv", "url": "https://x/petit.csv", "filesize": 10, "type": "main"},
        {"id": "cccccccc3", "title": "page", "format": "html", "url": "https://x/page", "type": "main"}]}
    c = client({f"{C.DATAGOUV_API}/datasets/abc/": FauxResp(json_data=ds)})
    plan = C.plan_source(c, {"id": "s", "type": "datagouv", "dataset": "abc", "toutes": True}, {}, max_octets=10**8)
    assert [f["url"] for f in plan["fichiers"]] == ["https://x/petit.csv"]
    assert plan["ignores"][0]["motif"] == "lourd"


def test_collecter_puis_reprise_sans_retelechargement(lac):
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    routes = {api: FauxResp(json_data=META), f"{api}/exports/parquet": FauxResp(200, PARQUET_OK)}
    src = {"id": "s", "type": "ods_export", "portail": "t", "dataset": "ds", "domaine": "etat", "titre": "T"}
    c = client(routes)
    e1 = C.collecter(c, src, {}, PORTAILS, timeout_s=60)
    assert e1["statut"] == "ok" and e1["fichiers"][0]["change"] is True
    assert e1["zone"] == "publique" and (lac / "etat" / "s.parquet").exists()
    C.maj_manifeste("s", e1)
    c2 = client(routes)
    e2 = C.collecter(c2, src, C.lire_manifeste()["s"], PORTAILS, timeout_s=60)
    assert e2["statut"] == "ok" and e2["inchange"] is True
    assert [u for u, _, _ in c2.s.appels] == [api]  # seulement la metadonnee, pas l'export
    # changement amont : nouvelle signature -> retelechargement
    routes[api] = FauxResp(json_data={**META, "metas": {"default": {"modified": "2026"}}})
    c3 = client(routes)
    e3 = C.collecter(c3, src, e2, PORTAILS, timeout_s=60)
    assert f"{api}/exports/parquet" in [u for u, _, _ in c3.s.appels]
    assert e3["fichiers"][0]["change"] is False  # meme contenu


def test_collecter_personnes_physiques_zone_restreinte(lac):
    src = {"id": "p", "type": "url", "url": "https://x/p.csv", "format": "csv", "domaine": "politique",
           "titre": "T", "personnes_physiques": True}
    e = C.collecter(client({"https://x/p.csv": FauxResp(200, b"nom;prenom\na;b\n")}), src, {}, {}, timeout_s=60)
    assert e["zone"] == "restreinte" and e["personnes_physiques"] is True
    assert e["fichiers"][0]["chemin"] == "data/lake/_restreint/politique/p.csv"
    assert e["fichiers"][0]["lignes"] == 1 and e["fichiers"][0]["colonnes"] == ["nom", "prenom"]


def test_erreur_conserve_trace_des_fichiers_anterieurs(lac):
    ancien = {"statut": "ok", "fichiers": [{"chemin": "data/lake/etat/s.csv", "octets": 3, "sha256": "h"}]}
    src = {"id": "s", "type": "url", "url": "https://x/s.csv", "format": "csv", "domaine": "etat", "titre": "T"}
    e = C.collecter(client({"https://x/s.csv": FauxResp(404, b"absent")}), src, ancien, {}, timeout_s=60)
    assert e["statut"] == "erreur" and e["fichiers"][0]["donnees_anterieures"] is True


def test_manifeste_maj_conserve_les_autres_entrees(lac):
    C.maj_manifeste("a", {"statut": "ok"})
    C.maj_manifeste("b", {"statut": "erreur"})
    m = json.loads((lac / "manifest.json").read_text())
    assert set(m) == {"a", "b"}
    assert not (lac / "manifest.json.tmp").exists()


def test_sources_depuis_decouvertes_filtre_et_types():
    dec = [
        {"id": "economie__a", "portail": "economie", "dataset": "a", "score": 6, "nb_lignes": 10},
        {"id": "economie__b", "portail": "economie", "dataset": "b", "score": 6, "nb_lignes": 0, "nb_pieces_jointes": 2},
        {"id": "economie__c", "portail": "economie", "dataset": "c", "score": 1, "nb_lignes": 10},
        {"id": "economie__deja", "portail": "economie", "dataset": "deja", "score": 9, "nb_lignes": 10},
        {"id": "datagouv__d", "portail": "datagouv", "dataset": "d", "score": 7, "personnes_physiques": True},
        {"id": "datagouv__e", "portail": "datagouv", "dataset": "e", "score": 7, "doublon_de": "economie__a"},
    ]
    cat = [{"id": "x", "type": "ods_export", "portail": "economie", "dataset": "deja"}]
    s = {x["id"]: x for x in C.sources_depuis_decouvertes(dec, cat, 4)}
    assert set(s) == {"economie__a", "economie__b", "datagouv__d"}
    assert s["economie__a"]["type"] == "ods_export"
    assert s["economie__b"]["type"] == "ods_pieces_jointes"
    assert s["datagouv__d"]["type"] == "datagouv" and s["datagouv__d"]["personnes_physiques"] is True


def test_catalogue_reel_coherent():
    cat = C.charger_catalogue()
    ids = [s["id"] for s in cat["sources"]]
    assert len(ids) == len(set(ids))
    for s in cat["sources"]:
        assert s["type"] in {"ods_export", "ods_pieces_jointes", "datagouv", "datagouv_ressources", "eurostat", "url", "urls", "index_http", "ted_recherche"}
        if s["type"].startswith("ods"):
            assert s["portail"] in cat["portails"]
        assert "—" not in json.dumps(s, ensure_ascii=False)


def test_ressource_en_echec_donne_statut_partiel(lac):
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.pdf", "nom": "b.pdf"}]}
    e = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n"), "https://x/b.pdf": FauxResp(403, b"non")}),
                    src, {}, {}, timeout_s=60)
    assert e["statut"] == "partiel" and len(e["fichiers"]) == 1
    assert "acces refuse" in e["erreurs_fichiers"][0]["erreur"]



@pytest.mark.parametrize("statut", [403, 404, 429])
def test_toutes_ressources_en_echec_avec_cache_restent_partielles(lac, statut, monkeypatch):
    monkeypatch.setattr(C.time, "sleep", lambda _s: None)  # refus 429 simulés, aucune attente réelle
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n"),
                                 "https://x/b.csv": FauxResp(200, b"b\n2\n")}), src, {}, {}, timeout_s=60)
    assert premier["statut"] == "ok"
    corps = {f["chemin"]: (C.ROOT / f["chemin"]).read_bytes() for f in premier["fichiers"]}
    e = C.collecter(client({u["url"]: FauxResp(statut) for u in src["urls"]}), src, premier, {}, timeout_s=60)
    assert e["statut"] == "partiel"  # protège le code de sortie et les producteurs existants
    assert len(e["erreurs_fichiers"]) == 2 and len(e["fichiers"]) == 2
    assert all(f["donnees_anterieures"] and not f["change"] for f in e["fichiers"])
    assert [f["sha256"] for f in e["fichiers"]] == [f["sha256"] for f in premier["fichiers"]]
    assert all((C.ROOT / chemin).read_bytes() == contenu for chemin, contenu in corps.items())


@pytest.mark.parametrize("second_statut, attendu", [(403, "partiel"), (304, "ok")])
def test_verification_http_304_compte_meme_sans_changement(lac, second_statut, attendu):
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n", {"ETag": '"a"'}),
                                 "https://x/b.csv": FauxResp(200, b"b\n2\n", {"ETag": '"b"'})}),
                          src, {}, {}, timeout_s=60)
    assert premier["statut"] == "ok"
    c = client({"https://x/a.csv": FauxResp(304), "https://x/b.csv": FauxResp(second_statut)})
    e = C.collecter(c, src, premier, {}, timeout_s=60)
    assert e["statut"] == attendu
    assert len(e["fichiers"]) == 2 and e["inchange"] is (second_statut == 304)
    assert not e["fichiers"][0].get("donnees_anterieures") and "verifie_le" in e["fichiers"][0]
    assert (e["fichiers"][1].get("donnees_anterieures") is True) is (second_statut == 403)
    assert all(not f["change"] for f in e["fichiers"])



def test_recuperation_apres_echec_total_304_efface_seulement_le_marqueur_ancien(lac):
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n", {"ETag": '"a"'}),
                                 "https://x/b.csv": FauxResp(200, b"b\n2\n", {"ETag": '"b"'})}),
                          src, {}, {}, timeout_s=60)
    ancien = C.collecter(client({u["url"]: FauxResp(403) for u in src["urls"]}), src, premier, {}, timeout_s=60)
    assert ancien["statut"] == "partiel" and all(f["donnees_anterieures"] for f in ancien["fichiers"])
    e = C.collecter(client({u["url"]: FauxResp(304) for u in src["urls"]}), src, ancien, {}, timeout_s=60)
    assert e["statut"] == "ok" and e["inchange"] is True
    assert all("donnees_anterieures" not in f and "verifie_le" in f for f in e["fichiers"])
    assert all(f["donnees_anterieures"] for f in ancien["fichiers"])  # pas de mutation du manifeste ancien
    assert [f["sha256"] for f in e["fichiers"]] == [f["sha256"] for f in ancien["fichiers"]]


def test_recuperation_apres_echec_signature_confirmee_efface_le_marqueur_ancien(lac):
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    src = {"id": "s", "type": "ods_export", "portail": "t", "dataset": "ds", "domaine": "etat",
           "titre": "T", "format_export": "csv"}
    premier = C.collecter(client({api: FauxResp(json_data=META), f"{api}/exports/csv": FauxResp(200, b"a\n1\n")}),
                          src, {}, PORTAILS, timeout_s=60)
    ancien = C.collecter(client({api: FauxResp(403)}), src, premier, PORTAILS, timeout_s=60)
    assert ancien["statut"] == "erreur" and ancien["fichiers"][0]["donnees_anterieures"]
    c = client({api: FauxResp(json_data=META)})  # l'export ne doit pas être redemandé
    e = C.collecter(c, src, ancien, PORTAILS, timeout_s=60)
    assert e["statut"] == "ok" and e["inchange"] is True
    assert [u for u, _, _ in c.s.appels] == [api]
    assert "donnees_anterieures" not in e["fichiers"][0] and "verifie_le" in e["fichiers"][0]
    assert ancien["fichiers"][0]["donnees_anterieures"]
    assert e["fichiers"][0]["sha256"] == ancien["fichiers"][0]["sha256"]


def test_jeu_sans_ressource_neutre_et_lourd_differe(lac):
    url = f"{C.DATAGOUV_API}/datasets/v/"
    src = {"id": "v", "type": "datagouv", "dataset": "v", "domaine": "etat", "titre": "T", "toutes": True}
    e = C.collecter(client({url: FauxResp(json_data={"resources": []})}), src, {}, {}, timeout_s=60)
    assert e["statut"] == "sans_ressource"
    gros = {"resources": [{"id": "r1234567", "title": "g", "format": "csv", "url": "https://x/g", "filesize": 10**9}]}
    e = C.collecter(client({url: FauxResp(json_data=gros)}), src, {}, {}, timeout_s=60, max_octets=10**8)
    assert e["statut"] == "lourd_ignore" and e["ignores"][0]["octets"] == 10**9


def test_tests_ne_touchent_pas_le_vrai_manifeste(lac):
    assert C.MANIFEST == lac / "manifest.json"
    C.maj_manifeste("z", {"statut": "ok", "domaine": "etat"})
    assert (lac / "manifest.json").exists()


def test_fichier_trop_lourd_interrompu_et_differe(lac):
    src = {"id": "g", "type": "url", "url": "https://x/g.bin", "domaine": "etat", "titre": "T"}
    e = C.collecter(client({"https://x/g.bin": FauxResp(200, b"x" * 40)}), src, {}, {}, timeout_s=60, max_octets=10)
    assert e["statut"] == "lourd_ignore"
    assert not list(lac.rglob("*.part"))


def test_reclasser_deplace_les_fichiers(lac):
    (lac / "politique").mkdir(parents=True)
    (lac / "politique" / "economie__x.parquet").write_bytes(b"abc")
    C.maj_manifeste("economie__x", {"statut": "ok", "domaine": "politique", "origine": "decouverte",
                                    "fichiers": [{"chemin": "data/lake/politique/economie__x.parquet", "octets": 3}]})
    assert C.reclasser([{"id": "economie__x", "domaine": "fiscalite"}]) == 1
    e = C.lire_manifeste()["economie__x"]
    assert e["domaine"] == "fiscalite" and e["fichiers"][0]["chemin"] == "data/lake/fiscalite/economie__x.parquet"
    assert (lac / "fiscalite" / "economie__x.parquet").read_bytes() == b"abc"


def test_parquet_tronque_refuse(lac):
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    src = {"id": "s", "type": "ods_export", "portail": "t", "dataset": "ds", "domaine": "etat", "titre": "T"}
    e = C.collecter(client({api: FauxResp(json_data=META), f"{api}/exports/parquet": FauxResp(200, b"PAR1-coupe")}),
                    src, {}, PORTAILS, timeout_s=60)
    assert e["statut"] == "erreur" and "incomplet" in e["erreur"]
    assert not (lac / "etat" / "s.parquet").exists()


def test_hote_injoignable_abandonne_apres_seuil(lac):
    import requests as rq

    def coupe(h, p):
        raise rq.ConnectionError("reset")
    c = client({f"https://mort/{i}": coupe for i in range(5)})
    c.essais = 1
    for i in range(3):
        with pytest.raises(RuntimeError):
            c.get(f"https://mort/{i}")
    n = len(c.s.appels)
    with pytest.raises(RuntimeError, match="reportee"):
        c.get("https://mort/4")
    assert len(c.s.appels) == n


def test_exclusions_pac_et_patrimoine():
    dec = [{"id": "a", "portail": "datagouv", "dataset": "a", "score": 9, "titre": "Registre parcellaire graphique 2010"},
           {"id": "b", "portail": "datagouv", "dataset": "b", "score": 9, "titre": "Declarations de patrimoine des elus"},
           {"id": "c", "portail": "datagouv", "dataset": "c", "score": 9, "titre": "Budget primitif 2020"}]
    assert [s["id"] for s in C.sources_depuis_decouvertes(dec, [], 1)] == ["c"]


def test_index_http_apache():
    html = b'''<pre><a href="?C=N;O=D">Name</a> <a href="/OPENDATA/">Parent Directory</a>
<a href="Freemium_jorf_global_20261108-140000.tar.gz">Freemium_jorf_global_20261108-140000.tar.gz</a>  2026-11-08 13:48  1.6G
<a href="JORF_20261109-212854.tar.gz">JORF_20261109-212854.tar.gz</a>   2026-11-09 21:33  3.7M
<a href="JORF_20261110-002231.tar.gz">JORF_20261110-002231.tar.gz</a>   2026-11-10 00:22   89K
<a href="notice.pdf">notice.pdf</a>   2018-12-12 10:00  120K'''
    c = client({"https://d/JORF/": FauxResp(200, html)})
    plan = C.plan_source(c, {"id": "j", "type": "index_http", "url": "https://d/JORF/", "motif": r"^JORF_.*tar\.gz$"}, {})
    assert [f["url"] for f in plan["fichiers"]] == ["https://d/JORF/JORF_20261109-212854.tar.gz", "https://d/JORF/JORF_20261110-002231.tar.gz"]
    assert plan["fichiers"][0]["taille"] == 3_700_000


def test_ted_pagination_par_jeton(lac):
    pages = [{"notices": [{"publication-number": "1-2026", "links": {}}], "iterationNextToken": "t1"},
             {"notices": [{"publication-number": "2-2026"}], "iterationNextToken": None}]
    corps = []

    class S:
        headers = {}

        def post(self, url, json=None, timeout=None):
            corps.append(json)
            return FauxResp(200, b"", json_data=pages[len(corps) - 1])
    c = C.Client(pause=0, session=S())
    res = C.telecharger_ted(c, {"requete": "q", "champs": ["publication-number"]}, lac / "t.ndjson")
    assert res["lignes"] == 2 and corps[1]["iterationNextToken"] == "t1"
    assert "links" not in (lac / "t.ndjson").read_text()


def test_cache_total_404_ne_bloque_pas_tout_py(lac, monkeypatch, capsys):
    import time
    from argparse import Namespace
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "pipeline"))
    import tout

    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({u["url"]: FauxResp(200, b"a\n1\n") for u in src["urls"]}),
                          src, {}, {}, timeout_s=60)
    C.maj_manifeste("m", premier)
    monkeypatch.setattr(C, "charger_catalogue", lambda: {"sources": [src]})
    monkeypatch.setattr(C, "charger_portails", lambda _cat: {})
    faux = client({u["url"]: FauxResp(404) for u in src["urls"]})
    monkeypatch.setattr(C, "Client", lambda **_kw: faux)
    monkeypatch.setattr(tout, "sauvegarder", lambda *_: None)
    monkeypatch.setattr(tout, "restaurer", lambda *_: None)
    monkeypatch.setattr(tout, "pertes", lambda *_: [])
    production = []

    def executer(cmd, *_args):
        if cmd == ("collecte",):
            code = C.main(["m", "--reserve-go", "0"])
            lignes = capsys.readouterr().out.splitlines()
            return tout.Resultat(code, 0, reseau=[l for l in lignes if tout.RESEAU.search(l)], fin=lignes)
        production.append(cmd)
        return tout.Resultat(0, 0)

    monkeypatch.setattr(tout, "executer", executer)
    e = tout.Etape("fixture", "Fixture", (), (), collecter=(("collecte",),), produire=(("produire",),))
    res = tout.lancer_etape(e, Namespace(sans_reseau=False), time.monotonic() + 1200, None)
    assert res["statut"] == "produit"
    assert [x["code"] for x in res["commandes"]] == [0, 0]
    assert production == [("produire",)]
    assert C.lire_manifeste()["m"]["statut"] == "partiel"


def test_repetition_echec_api_garde_traces(lac, monkeypatch):
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({u["url"]: FauxResp(200, b"a\n1\n", {"ETag": '"etag"'}) for u in src["urls"]}),
                          src, {}, {}, timeout_s=60)
    partiel = C.collecter(client({u["url"]: FauxResp(404) for u in src["urls"]}),
                         src, premier, {}, timeout_s=60)

    def echec(*_args):
        raise RuntimeError("HTTP 403")

    monkeypatch.setattr(C, "plan_source", echec)
    e = C.collecter(client({}), src, partiel, {}, timeout_s=60)
    assert e["statut"] == "erreur"
    assert len(e["fichiers"]) == 2
    second = C.collecter(client({}), src, e, {}, timeout_s=60)
    troisieme = C.collecter(client({}), src, second, {}, timeout_s=60)
    assert second["statut"] == troisieme["statut"] == "erreur"
    assert second["fichiers"] == troisieme["fichiers"] == e["fichiers"]
    for ancien, garde in zip(premier["fichiers"], troisieme["fichiers"]):
        assert garde["sha256"] == ancien["sha256"]
        assert garde.get("etag") == ancien.get("etag")
        assert garde["donnees_anterieures"]


def test_cache_partiel_avec_ressource_absente_reste_incomplet(lac, monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "pipeline"))
    import numerique_etat

    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n"),
                                 "https://x/b.csv": FauxResp(404)}), src, {}, {}, timeout_s=60)
    e = C.collecter(client({u["url"]: FauxResp(404) for u in src["urls"]}), src, premier, {}, timeout_s=60)
    monkeypatch.setattr(numerique_etat, "manifeste", lambda: {"m": e})
    assert numerique_etat.incomplete("m")


def test_cache_incomplet_ne_devient_pas_complet_apres_pannes_api(lac, monkeypatch):
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "pipeline"))
    import numerique_etat
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    premier = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n"),
                                 "https://x/b.csv": FauxResp(404)}), src, {}, {}, timeout_s=60)
    assert premier["statut"] == "partiel"
    assert len(premier["fichiers"]) == 1

    def echec(*_args):
        raise RuntimeError("HTTP 403")

    with monkeypatch.context() as m:
        m.setattr(C, "plan_source", echec)
        for _ in range(3):
            premier = C.collecter(client({}), src, premier, {}, timeout_s=60)
            assert premier["statut"] == "erreur"
            assert len(premier["fichiers"]) == 1 and premier["copie_incomplete"] is True
            monkeypatch.setattr(numerique_etat, "manifeste", lambda: {"m": premier})
            assert numerique_etat.incomplete("m")

    complet = C.collecter(client({u["url"]: FauxResp(200, b"a\n1\n") for u in src["urls"]}),
                         src, premier, {}, timeout_s=60)
    assert complet["statut"] == "ok" and "copie_incomplete" not in complet
    monkeypatch.setattr(numerique_etat, "manifeste", lambda: {"m": complet})
    assert not numerique_etat.incomplete("m")


@pytest.mark.parametrize("cas", ["sans_validateur", "sans_copie", "taille_incorrecte", "sans_manifeste",
                                  "flux_sans_objet", "flux_en_attente", "flux_sha_incorrect"])
def test_304_invalide_ne_confirme_pas_une_copie(lac, monkeypatch, cas):
    lac.mkdir(parents=True, exist_ok=True)
    cible = lac / "x.csv"
    ancien = {"etag": '"e1"', "octets": 6, "sha256": hashlib.sha256(b"ancien").hexdigest()}
    if cas not in ("sans_copie", "flux_sans_objet", "flux_en_attente", "flux_sha_incorrect"):
        cible.write_bytes(b"ancien" if cas != "taille_incorrecte" else b"court")
    if cas == "sans_validateur":
        ancien.pop("etag")
    if cas == "sans_manifeste":
        ancien = None
    if cas.startswith("flux"):
        monkeypatch.setattr(C, "STOCKE_A_DISTANCE", True)
        ancien["stockage"] = {"sha256_brut": ancien["sha256"], "objets": [] if cas == "flux_sans_objet" else [{"url":"fictif"}]}
        if cas == "flux_en_attente":
            ancien["envoi_en_attente"] = True
        if cas == "flux_sha_incorrect":
            ancien["stockage"]["sha256_brut"] = "autre"
    vue = []
    def route(h, _p):
        vue.append(dict(h))
        return FauxResp(304)
    with pytest.raises(RuntimeError, match="HTTP 304"):
        C.telecharger(client({"u": route}), "u", cible, ancien=ancien)
    assert len(vue) == 1 and not ({"If-None-Match", "If-Modified-Since"} & vue[0].keys())


def test_304_flux_reference_validee_sans_copie_locale(lac, monkeypatch):
    monkeypatch.setattr(C, "STOCKE_A_DISTANCE", True)
    sha = hashlib.sha256(b"ancien").hexdigest()
    ancien = {"etag": '"e1"', "octets": 6, "sha256": sha,
              "stockage": {"sha256_brut": sha, "objets": [{"url": "fictif"}]}}
    vue = []
    def route(h, _p):
        vue.append(dict(h))
        return FauxResp(304)
    res = C.telecharger(client({"u": route}), "u", lac / "x.csv", ancien=ancien)
    assert res == {"inchange": True} and vue[0]["If-None-Match"] == '"e1"'
    assert not (lac / "x.csv").exists()


def test_304_apres_disparition_de_copie_ne_confirme_pas(lac):
    lac.mkdir(parents=True, exist_ok=True)
    cible = lac / "x.csv"
    cible.write_bytes(b"ancien")
    ancien = {"etag": '"e1"', "octets": 6, "sha256": hashlib.sha256(b"ancien").hexdigest()}
    def route(h, _p):
        assert h["If-None-Match"] == '"e1"'
        cible.unlink()
        return FauxResp(304)
    with pytest.raises(RuntimeError, match="HTTP 304"):
        C.telecharger(client({"u": route}), "u", cible, ancien=ancien)


def test_304_sur_reprise_range_ne_confirme_pas(lac):
    lac.mkdir(parents=True, exist_ok=True)
    cible = lac / "x.csv"
    cible.write_bytes(b"ancien")
    (lac / "x.csv.part").write_bytes(b"part")
    (lac / "x.csv.part.json").write_text(json.dumps({"validateur": '"e1"'}))
    ancien = {"etag": '"e1"', "octets": 6, "sha256": hashlib.sha256(b"ancien").hexdigest()}
    def route(h, _p):
        assert h.get("Range") == "bytes=4-" and "If-None-Match" not in h
        return FauxResp(304)
    with pytest.raises(RuntimeError, match="HTTP 304"):
        C.telecharger(client({"u": route}), "u", cible, ancien=ancien)
    assert cible.read_bytes() == b"ancien"


@pytest.mark.parametrize("cas,verification", [("sha_incorrect", False), ("sans_objets", False),
                                              ("en_attente", False), ("valide", True)])
def test_signature_avec_stockage_distant_exige_reference_valide(lac, monkeypatch, cas, verification):
    api = f"{ODS}/api/explore/v2.1/catalog/datasets/ds"
    src = {"id": "s", "type": "ods_export", "portail": "t", "dataset": "ds", "domaine": "etat",
           "titre": "T", "format_export": "csv"}
    premier = C.collecter(client({api: FauxResp(json_data=META), f"{api}/exports/csv": FauxResp(200, b"a\n1\n")}),
                          src, {}, PORTAILS, timeout_s=60)
    ancien = C.collecter(client({api: FauxResp(403)}), src, premier, PORTAILS, timeout_s=60)
    f = ancien["fichiers"][0]
    (C.ROOT / f["chemin"]).unlink()
    f["stockage"] = {"sha256_brut": f["sha256"], "objets": [{"url":"fictif"}]}
    if cas == "sha_incorrect":
        f["stockage"]["sha256_brut"] = "autre"
    if cas == "sans_objets":
        f["stockage"]["objets"] = []
    if cas == "en_attente":
        f["envoi_en_attente"] = True
    monkeypatch.setattr(C, "STOCKE_A_DISTANCE", True)
    transport = client({api: FauxResp(json_data=META), f"{api}/exports/csv": FauxResp(403)})
    e = C.collecter(transport, src, ancien, PORTAILS, timeout_s=60)
    assert e["statut"] == ("ok" if verification else "erreur")
    assert [u for u, _, _ in transport.s.appels] == ([api] if verification else [api, f"{api}/exports/csv"])
    if verification:
        assert not e["fichiers"][0].get("donnees_anterieures")
    else:
        assert not any("verifie_le" in fichier and not fichier.get("donnees_anterieures") for fichier in e["fichiers"])


def test_signature_ne_confirme_pas_le_chemin_d_une_autre_ressource(lac):
    lac.mkdir(parents=True, exist_ok=True)
    a = lac / "a.csv"
    b = lac / "b.csv"
    a.write_bytes(b"ancien")
    b.write_bytes(b"ancien")
    ancien = {"chemin": str(a.relative_to(C.ROOT)), "sha256": hashlib.sha256(b"ancien").hexdigest(),
              "octets": 6, "signature": "sig"}
    assert C._fichier_reutilisable(ancien, "sig", a)
    assert not C._fichier_reutilisable(ancien, "sig", b)
    assert not C._fichier_reutilisable(ancien, "sig-differente", a)


def test_echec_dur_apres_tout_nouveau_fichier_ne_prouve_pas_une_copie_complete(lac, monkeypatch):
    # Limite inchangée : une trace nouvelle d'une collecte arrêtée en cours de route ne prouve pas une ancienne copie.
    src = {"id": "m", "type": "urls", "domaine": "etat", "titre": "T",
           "urls": [{"url": "https://x/a.csv", "nom": "a.csv"}, {"url": "https://x/b.csv", "nom": "b.csv"}]}
    telecharger = C.telecharger
    def echec_second(c, url, cible, **kw):
        if url.endswith("/b.csv"):
            raise C.DelaiDepasse("fixture")
        return telecharger(c, url, cible, **kw)
    monkeypatch.setattr(C, "telecharger", echec_second)
    e = C.collecter(client({"https://x/a.csv": FauxResp(200, b"a\n1\n")}), src, {}, {}, timeout_s=60)
    assert e["statut"] == "delai_depasse" and len(e["fichiers"]) == 1
    assert "donnees_anterieures" not in e["fichiers"][0]
    def echec_plan(*_args):
        raise RuntimeError("HTTP 403")
    monkeypatch.setattr(C, "plan_source", echec_plan)
    suivi = C.collecter(client({}), src, e, {}, timeout_s=60)
    assert suivi["statut"] == "erreur" and suivi["fichiers"] == []
