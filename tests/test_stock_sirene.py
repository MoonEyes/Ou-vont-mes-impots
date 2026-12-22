"""Telechargement du stock SIRENE (pipeline/local.py, sirene_cj), sans reseau.

Panne observee : adresse datee devenue 404, page HTML ajoutee au .part a chaque appel, .part garde en cache par la
CI, puis reprise Range qui aurait colle le vrai fichier derriere le HTML.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import entrepot_distant  # noqa: E402
import local  # noqa: E402

duckdb = pytest.importorskip("duckdb")

SIREN = "609849153"
ATTENDU = {SIREN: ("5710", "LILLY FRANCE")}
PAGE_404 = b"<!DOCTYPE html><html><body>Not Found</body></html>"


@pytest.fixture
def stock(tmp_path) -> bytes:
    """Octets d'un petit stock parquet reel."""
    p = tmp_path / "source.parquet"
    duckdb.connect().execute(f"""copy (select '{SIREN}' siren, '5710' categorieJuridiqueUniteLegale,
        'LILLY FRANCE' denominationUniteLegale, cast(null as varchar) denominationUsuelle1UniteLegale)
        to '{p}' (format parquet)""")
    return p.read_bytes()


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "cache"
    d.mkdir()
    monkeypatch.setattr(local, "CACHE", d)
    monkeypatch.setattr(local.time, "sleep", lambda s: None)
    return d


MOIS_1 = "https://static.data.gouv.fr/resources/x/20261101-000000/stock.parquet"
MOIS_2 = "https://static.data.gouv.fr/resources/x/20261201-000000/stock.parquet"


def reponse(statut: int, corps: bytes, url: str = MOIS_1) -> requests.Response:
    r = requests.Response()
    r.status_code, r.raw, r.url = statut, io.BytesIO(corps), url
    r.headers["Content-Length"] = str(len(corps))
    return r


def serveur(monkeypatch, contenu: bytes, range_respecte: bool = True, url: str = MOIS_1) -> list:
    """Faux requests.get : 206 sur une reprise (416 au-dela de la fin), 200 complet sinon. Rend les Range recus."""
    recus = []

    def get(adresse, headers=None, **kw):
        recus.append((headers or {}).get("Range"))
        debut = int((recus[-1] or "bytes=0-").removeprefix("bytes=").split("-")[0])
        if not range_respecte or debut == 0:
            return reponse(200, contenu, url)
        return reponse(206, contenu[debut:], url) if debut < len(contenu) else reponse(416, b"", url)
    monkeypatch.setattr(local.requests, "get", get)
    return recus


def part(cache: Path, contenu: bytes, url: str = MOIS_1) -> None:
    """Telechargement interrompu : le .part et le memo de son adresse d'origine."""
    (cache / "sirene_unite_legale.part").write_bytes(contenu)
    (cache / "sirene_unite_legale.url.part").write_text(url)


@pytest.mark.parametrize("statut", [404, 500, 503])
def test_statut_en_erreur_n_ecrit_rien(cache, monkeypatch, statut):
    monkeypatch.setattr(local.requests, "get", lambda url, **kw: reponse(statut, PAGE_404))
    with pytest.raises((Exception, SystemExit)) as e:
        local.sirene_cj({SIREN})
    part = cache / "sirene_unite_legale.part"
    assert not part.exists() or part.read_bytes() == b"", "corps d'erreur ecrit dans le .part"
    assert not (cache / "sirene_unite_legale.parquet").exists()
    assert str(statut) in str(e.value), "l'echec doit nommer le statut HTTP"


@pytest.mark.parametrize("copies", [1, 40], ids=["part_plus_court", "part_plus_long"])
def test_part_empoisonne_par_du_html(cache, stock, monkeypatch, copies):
    (cache / "sirene_unite_legale.part").write_bytes(PAGE_404 * copies)
    serveur(monkeypatch, stock)
    assert local.sirene_cj({SIREN}) == ATTENDU
    assert (cache / "sirene_unite_legale.parquet").read_bytes() == stock


def test_range_ignore_pas_de_concatenation(cache, stock, monkeypatch):
    part(cache, stock[:100])
    recus = serveur(monkeypatch, stock, range_respecte=False)
    assert local.sirene_cj({SIREN}) == ATTENDU
    assert recus == ["bytes=100-"]
    assert (cache / "sirene_unite_legale.parquet").read_bytes() == stock


def test_reprise_d_un_part_sain(cache, stock, monkeypatch):
    part(cache, stock[:100])
    recus = serveur(monkeypatch, stock)
    assert local.sirene_cj({SIREN}) == ATTENDU
    assert recus == ["bytes=100-"]
    assert (cache / "sirene_unite_legale.parquet").read_bytes() == stock
    assert not (cache / "sirene_unite_legale.url.part").exists()


def test_fichier_du_mois_change_entre_deux_passages(cache, stock, monkeypatch):
    part(cache, b"PAR1" + b"ancien mois" * 9, url=MOIS_1)
    recus = serveur(monkeypatch, stock, url=MOIS_2)
    assert local.sirene_cj({SIREN}) == ATTENDU
    assert recus == ["bytes=103-", None]  # reprise refusee, puis fichier entier
    assert (cache / "sirene_unite_legale.parquet").read_bytes() == stock


def test_reponse_coupee_puis_reprise(cache, stock, monkeypatch):
    # urllib3 2 leve une exception sur un corps plus court qu'annonce : meme passage, reprise par Range.
    recus = serveur(monkeypatch, stock)
    complet = local.requests.get

    def get(adresse, headers=None, **kw):
        r = complet(adresse, headers=headers, **kw)
        if len(recus) == 1:
            def blocs(taille):
                yield stock[:100]
                raise requests.exceptions.ChunkedEncodingError("coupure")
            r.iter_content = blocs
        return r
    monkeypatch.setattr(local.requests, "get", get)
    assert local.sirene_cj({SIREN}) == ATTENDU
    assert recus == [None, "bytes=100-"]
    assert (cache / "sirene_unite_legale.parquet").read_bytes() == stock


def test_telechargement_en_cours_hors_du_bucket(tmp_path, monkeypatch):
    d = tmp_path / "data" / "lake" / "_cache" / "local"
    d.mkdir(parents=True)
    part(d, b"PAR1")
    monkeypatch.setattr(entrepot_distant, "ROOT", tmp_path)
    assert entrepot_distant._fichiers_sous("data/lake/_cache/local") == []


def test_adresse_stable():
    # Identifiant de ressource data.gouv.fr : redirige (302) vers le fichier du mois.
    assert local.SIRENE_URL == "https://www.data.gouv.fr/api/1/datasets/r/350182c9-148a-46e0-8389-76c2ec1374a3"
