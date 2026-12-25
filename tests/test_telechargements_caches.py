"""Téléchargements qui ne se refaisaient pas (issue #14) : jaunes des opérateurs, CPF, satellites locaux.

Sans réseau : requests.get est remplacé par un portail de fortune, les entrepôts sont des dossiers temporaires.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import formation  # noqa: E402
import local_satellites  # noqa: E402
import operateurs  # noqa: E402
import tout  # noqa: E402

PDF = b"%PDF-1.7\ncontenu\n%%EOF\n"
TRONQUE = b"%PDF-1.7\ncont"


class Reponse:
    def __init__(self, corps: bytes = b"", status: int = 200, url: str = "https://exemple.invalid/x"):
        self.content, self.status_code, self.url, self.headers, self.text = corps, status, url, {}, ""

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")

    def iter_content(self, n):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def sans_attente(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)


def portail(monkeypatch, repondre):
    appels = []

    def get(url, params=None, **k):
        appels.append(url)
        return repondre(url, params)

    monkeypatch.setattr(requests, "get", get)
    return appels


# --- Opérateurs : jaunes en PDF --------------------------------------------------------------------------------------

@pytest.fixture
def jaunes(tmp_path, monkeypatch):
    monkeypatch.setattr(operateurs, "LAKE", tmp_path)
    return tmp_path


def test_jaune_coupe_en_route_est_repris(jaunes, monkeypatch):
    essais = []

    def repondre(url, params):
        essais.append(url)
        if len(essais) == 1:
            raise requests.exceptions.ChunkedEncodingError("IncompleteRead")
        return Reponse(PDF)

    portail(monkeypatch, repondre)
    operateurs.collecter()
    assert all(operateurs.chemin_pdf(a).read_bytes() == PDF for a in operateurs.JAUNES)


def test_jaune_tronque_en_cache_est_retelecharge(jaunes, monkeypatch):
    p = operateurs.chemin_pdf(2024)
    p.parent.mkdir(parents=True)
    p.write_bytes(TRONQUE)
    portail(monkeypatch, lambda url, params: Reponse(PDF))
    operateurs.collecter()
    assert p.read_bytes() == PDF


def test_jaune_toujours_tronque_est_signale_sans_priver_des_autres(jaunes, monkeypatch):
    portail(monkeypatch, lambda url, params: Reponse(TRONQUE if url == operateurs.JAUNES[2024]["url"] else PDF))
    with pytest.raises(SystemExit) as e:
        operateurs.collecter()
    assert "2024" in str(e.value) and tout.FIN_ENTREE_ABSENTE.search(str(e.value))
    assert not operateurs.chemin_pdf(2024).exists()
    assert operateurs.chemin_pdf(2026).read_bytes() == PDF


def test_jaune_refuse_est_note_comme_source_inaccessible(jaunes, monkeypatch, capsys):
    appels = portail(monkeypatch, lambda url, params: Reponse(status=403))
    with pytest.raises(SystemExit):
        operateurs.collecter()
    assert len(appels) == len(operateurs.JAUNES)   # un refus n'est pas retenté
    assert tout.RESEAU.search(capsys.readouterr().err)


def test_produire_refuse_un_jaune_manquant_ou_tronque(jaunes, monkeypatch):
    for a in (2025, 2026):
        p = operateurs.chemin_pdf(a)
        p.parent.mkdir(parents=True)
        p.write_bytes(PDF if a == 2025 else TRONQUE)
    monkeypatch.setattr(operateurs, "analyser", lambda plf: pytest.fail("production sur des jaunes incomplets"))
    with pytest.raises(SystemExit) as e:
        operateurs.produire()
    assert "2024, 2026" in str(e.value) and tout.FIN_ENTREE_ABSENTE.search(str(e.value))


# --- Formation : CPF -------------------------------------------------------------------------------------------------

@pytest.fixture
def cdc(tmp_path, monkeypatch):
    """Entrepôt temporaire et portail de la Caisse des dépôts : `etat` règle la date et les pannes."""
    brut = tmp_path / "formation"
    monkeypatch.setattr(formation, "ROOT", tmp_path)
    monkeypatch.setattr(formation, "BRUT", brut)
    monkeypatch.setattr(formation, "MANIFESTE", tmp_path / "manifest.json")
    monkeypatch.setattr(formation, "sirens_a_resoudre", lambda: [])
    etat = {"date": "2026-11-01", "panne": lambda url, params: False, "valeur": "1"}

    def repondre(url, params):
        if etat["panne"](url, params):
            return Reponse(status=403)
        if url == formation.RUF_URL:
            return Reponse(PDF)
        if url.endswith("/exports/csv"):
            return Reponse(f"a;b\n{etat['valeur']};2\n".encode())
        return Reponse(json.dumps({"metas": {"default": {"modified": etat["date"]}}}).encode())

    etat["appels"] = portail(monkeypatch, repondre)
    etat["lire"] = lambda sid: (brut / formation.SOURCES[sid]["fichier"]).read_text()
    return etat


def exports(cdc):
    return sum(u.endswith("/exports/csv") for u in cdc["appels"])


def test_cpf_present_est_retelecharge_quand_le_portail_a_change(cdc):
    formation.collecter()
    cdc["appels"].clear()
    formation.collecter()
    assert exports(cdc) == 0                           # rien de neuf : rien n'est retéléchargé
    cdc.update(date="2026-12-01", valeur="9")
    formation.collecter()
    assert exports(cdc) == len(formation.SOURCES)
    assert cdc["lire"]("mcf_usagers") == "a;b\n9;2\n"


def test_cpf_un_export_en_panne_garde_tout_le_jeu(cdc):
    """Les tableaux d'un même jeu se recoupent : jamais deux photographies mêlées."""
    formation.collecter()
    cdc.update(date="2026-12-01", valeur="9",
               panne=lambda url, p: url.endswith("/exports/csv") and "dep_code" in p.get("group_by", ""))
    etat = formation.collecter()
    assert cdc["lire"]("mcf_engagees_mois") == cdc["lire"]("mcf_engagees_dep") == "a;b\n1;2\n"
    assert cdc["lire"]("mcf_usagers") == "a;b\n9;2\n"  # autre jeu : mis à jour
    assert "403" in etat["mcf_engagees_dep"]


def test_cpf_export_tronque_ne_remplace_pas_le_bon(cdc, monkeypatch):
    formation.collecter()
    cdc.update(date="2026-12-01", valeur="9")
    bon = requests.get

    def coupe(url, params=None, **k):
        r = bon(url, params, **k)
        if url.endswith("/exports/csv"):
            r.content = b"a;b\n9"
        return r

    monkeypatch.setattr(requests, "get", coupe)
    formation.collecter()
    assert cdc["lire"]("mcf_usagers") == "a;b\n1;2\n"


def test_rapport_pdf_tronque_ne_remplace_rien_et_ne_fait_pas_planter(cdc, monkeypatch):
    formation.collecter()
    bon = requests.get
    monkeypatch.setattr(requests, "get",
                        lambda url, params=None, **k: Reponse(TRONQUE) if url == formation.RUF_URL else bon(url, params))
    etat = formation.collecter(forcer=True)
    assert "tronqu" in etat["ruf_cpf"]
    assert (formation.BRUT / formation.RUF_FICHIER).read_bytes() == PDF


def test_cache_vide_le_budget_siren_couvre_tous_les_organismes():
    # Environ 13 800 organismes au CPF en décembre 2026 (site/data/formation/index.json), au plus 5 appels par seconde.
    assert formation.BUDGET_SIREN_S >= 13_800 * formation.sirene.PAUSE_S
    assert formation.BUDGET_SIREN_S < tout.PAR_ID["formation"].duree_max_s


def test_budget_siren_respecte_et_arret_sans_progres(monkeypatch):
    budgets = []

    def resoudre(sirens, budget_s, cache):
        budgets.append(budget_s)
        return cache, len(sirens)

    monkeypatch.setattr(formation.sirene, "resoudre", resoudre)
    monkeypatch.setattr(formation.sirene, "charger_cache", lambda: {})
    monkeypatch.setattr(formation, "_figes", lambda: {})
    monkeypatch.setattr(formation, "figer_sirene", lambda cache=None: cache)
    formation.resoudre_organismes(["130025265"], budget_s=100)
    assert len(budgets) == 1 and budgets[0] <= 100


# --- Satellites locaux -----------------------------------------------------------------------------------------------

@pytest.fixture
def satellites(tmp_path, monkeypatch):
    brut = tmp_path / "local_satellites"
    monkeypatch.setattr(local_satellites, "BRUT", brut)
    monkeypatch.setattr(local_satellites, "EXTRAITS", brut / "extraits")
    etat = {"date": "2026-11-01", "valeur": b"1", "refus": lambda url: False}

    def repondre(url, params):
        if etat["refus"](url):
            return Reponse(status=403)
        if url.startswith(local_satellites.OFGL) and not url.endswith("/exports/parquet"):
            return Reponse(json.dumps({"metas": {"default": {"modified": etat["date"]}}}).encode())
        magie = b"PAR1" if "parquet" in url else b"7z\xbc\xaf" if url.endswith(".7z") else b"PK\x03\x04"
        return Reponse(magie + etat["valeur"] + (b"PAR1" if "parquet" in url else b""))

    etat["appels"] = portail(monkeypatch, repondre)
    # Contrôle de format hors sujet ici (contenus factices) ; il a ses propres essais.
    import fetch
    monkeypatch.setattr(fetch, "remplacer_si_valide", lambda tmp, dest, **k: tmp.replace(dest))
    lus = lambda nom: {"lu": (brut / nom).read_bytes()[4:5].decode()}
    monkeypatch.setattr(local_satellites, "extraire_banatic", lambda s: {**lus("banatic_france.xlsx"),
                                                                        "groupements": {}})
    monkeypatch.setattr(local_satellites, "extraire_aom", lambda s: {**lus("aom_base_rt_2026.ods"),
                                                                    "aom": {}, "communes": {}})
    monkeypatch.setattr(local_satellites, "extraire_sispea", lambda d: {**lus("sispea_2024_AEP.7z"),
                                                                       "services": {}})

    class Duck:
        def execute(self, *a):
            return self

        def fetchall(self):
            return []

    monkeypatch.setattr(local_satellites, "_duck", Duck)
    monkeypatch.setattr(local_satellites, "collecter_sieges", lambda sirens: {})
    monkeypatch.setattr(local_satellites, "collecter_categories", lambda sirens: {})
    etat["brut"] = brut
    return etat


def extrait(satellites, nom="sispea"):
    return local_satellites.lire_extrait(nom)["lu"]


def test_extrait_recalcule_quand_la_source_change(satellites):
    local_satellites.collecter()
    assert extrait(satellites) == "1"
    (satellites["brut"] / "sispea_2024_AEP.7z").write_bytes(b"7z\xbc\xaf2")   # tout.py entrepot --rafraichir
    etat = local_satellites.collecter()
    assert extrait(satellites) == "2" and etat["extrait_sispea"] == "ok"
    assert local_satellites.collecter()["extrait_sispea"] == "présent"


def test_extrait_garde_si_la_source_est_absente(satellites):
    local_satellites.collecter()
    (satellites["brut"] / "sispea_2024_AEP.7z").unlink()
    satellites["refus"] = lambda url: "ofb.fr" in url
    etat = local_satellites.collecter()
    assert extrait(satellites) == "1" and "403" in etat["sispea_AEP"]


def test_ofgl_retelecharge_quand_le_portail_a_change(satellites):
    local_satellites.collecter()
    p = satellites["brut"] / "ofgl_ccas_2025.parquet"
    satellites["appels"].clear()
    local_satellites.collecter()
    assert not [u for u in satellites["appels"] if u.endswith("/exports/parquet")]
    satellites.update(date="2026-12-01", valeur=b"2")
    local_satellites.collecter()
    assert p.read_bytes() == b"PAR12PAR1"


def test_ofgl_en_panne_garde_le_fichier_et_reessaie(satellites):
    local_satellites.collecter()
    p = satellites["brut"] / "ofgl_ccas_2025.parquet"
    satellites.update(date="2026-12-01", valeur=b"2", refus=lambda url: url.endswith("/exports/parquet"))
    local_satellites.collecter()
    assert p.read_bytes() == b"PAR11PAR1"
    satellites["refus"] = lambda url: False
    local_satellites.collecter()                       # la nouvelle date n'avait pas été retenue
    assert p.read_bytes() == b"PAR12PAR1"


def test_ofgl_429_plus_aucune_demande_et_fichiers_gardes(satellites, monkeypatch, capsys):
    local_satellites.collecter()
    satellites.update(date="2026-12-01", valeur=b"2")
    bon, demandes = requests.get, []

    def freine(url, params=None, **k):
        if url.startswith(local_satellites.OFGL):
            demandes.append(url)
            if url.endswith(freine.sur):
                return Reponse(status=429)
        return bon(url, params)

    monkeypatch.setattr(requests, "get", freine)
    for sur, attendu in (("ofgl-base-syndicats", 1), ("/exports/parquet", 2)):   # sur la date, puis sur un export
        freine.sur, demandes[:] = sur, []
        local_satellites.collecter()
        assert len(demandes) == attendu, demandes
        assert (satellites["brut"] / "ofgl_ccas_2025.parquet").read_bytes() == b"PAR11PAR1"
        assert tout.RESEAU.search(capsys.readouterr().out)


def test_cpf_429_garde_les_fichiers(cdc, monkeypatch):
    formation.collecter()
    cdc.update(date="2026-12-01", valeur="9")
    monkeypatch.setattr(requests, "get", lambda url, params=None, **k: Reponse(status=429))
    etat = formation.collecter()
    assert all(cdc["lire"](sid) == "a;b\n1;2\n" for sid in formation.SOURCES)
    assert all("429" in etat[sid] for sid in formation.SOURCES)
