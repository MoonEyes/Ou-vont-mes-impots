"""Apports par organisation (controle/lobbying/apports/0.json à 3.json) : après une exclusion, ministeres.json et les
totaux par année sont refaits exactement. Organisations, cibles et domaines inventés, aucun réseau."""
import json
import random
import shutil

import pytest

from test_controle_volets import (ALPHA, AXE, BETA, GAMMA, VOLET, _actif, _passage_garde, _publier,  # noqa: F401
                                  controle, garde_lignes, neuf)

FICHIERS = [f"{i}.json" for i in range(4)]
PARTANTE = _actif("W900", "Organisation Partante")   # sa sortie du répertoire fait garder le volet
DOMAINES = [f"Domaine {m}" for m in ("ambre azur beige bistre blanc bleu brun carmin cuivre cyan fauve grenat gris "
                                     "indigo ivoire jade").split()]
CIBLES = ["Justice", "Logement", "Culture", "Autorité Azur", "Autorité Brume", "Agence Cèdre", "Agence Dune",
          "Conseil Écume", "Conseil Falaise"]
FONCTIONS = [controle.FONCTION_GOUV, "Député ou sénateur", "Collaborateur du Président de la République"]
MONTANTS = ["< 10 000 euros", "> = 10 000 euros et < 25 000 euros", "> = 100 000 euros et < 200 000 euros",
            "> = 10 000 000 euros", None]


@pytest.fixture(autouse=True)
def sans_autorisation(tmp_path, monkeypatch):
    """Les essais ne dépendent pas des entrées du vrai pertes_autorisees.json."""
    monkeypatch.setattr(garde_lignes, "AUTORISATIONS", tmp_path / "aucune.json")


def _au_hasard(alea, i):
    """Une organisation : plusieurs exercices (dont certains sans année), des cibles sous plusieurs fonctions."""
    exercices = []
    for an in alea.sample([2021, 2022, 2023, 2024, 2025, None], alea.randint(1, 4)):
        activites = []
        for _ in range(alea.randint(1, 4)):
            actions = []
            for _ in range(alea.randint(1, 3)):
                z = [f if alea.random() < 0.1 else f"{f} - {alea.choice(CIBLES)}"
                     for f in alea.choices(FONCTIONS, k=alea.randint(1, 3))]
                actions.append({"reponsablesPublics": z})
            activites.append({"publicationCourante": {
                "domainesIntervention": alea.sample(DOMAINES, alea.randint(1, 4)),
                "actionsRepresentationInteret": actions}})
        pc = {"montantDepense": alea.choice(MONTANTS), "activites": activites}
        if an:
            pc["dateFin"] = f"31-12-{an}"
        exercices.append({"publicationCourante": pc})
    return {"typeIdentifiantNational": "RNA", "identifiantNational": f"W{100 + i}",
            "denomination": f"Organisation numéro {i:03d}",
            "categorieOrganisation": {"code": "ASSOC", "label": "Association"}, "activites": {},
            "exercices": exercices}


def _exclue(org):
    return {**org, "categorieOrganisation": {"code": "AVIND", "label": "Avocat"}}


def _texte(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=1)   # l'ordre des clés et des listes compte


def _sommes(neuf):
    m = neuf.lire("lobbying/ministeres.json")
    m.pop("retraits_depuis_publication", None)
    return _texte(m), _texte(neuf.lire("lobbying/organisations.json")["totaux_par_annee"])


def _dossier(neuf):
    return neuf.sortie / "lobbying" / "apports"


def _chaines(x):
    """Toutes les chaînes rangées dans des listes, à toute profondeur."""
    if isinstance(x, list):
        for v in x:
            if isinstance(v, str):
                yield v
            else:
                yield from _chaines(v)
    elif isinstance(x, dict):
        for v in x.values():
            yield from _chaines(v)


def _apports(neuf) -> dict:
    assert _dossier(neuf).is_dir(), "controle/lobbying/apports/ n'est pas écrit"
    assert sorted(f.name for f in _dossier(neuf).iterdir()) == FICHIERS
    return {n: sorted(_chaines(neuf.lire(f"lobbying/apports/{n}"))) for n in FICHIERS}


def _octets_apports(neuf) -> str:
    """Contenu des quatre fichiers, chaînes décodées (un échappement JSON ne cache pas un nom)."""
    _apports(neuf)
    return "\n".join(c for n in FICHIERS for doc in [neuf.lire(f"lobbying/apports/{n}")]
                     for c in [json.dumps(doc, ensure_ascii=False), *_chaines(doc)])


# --- Essai principal : production sans X == production avec X puis retrait de X ---------------------------------------

@pytest.mark.parametrize("graine", [1, 2, 3, 4, 5])
def test_retrait_egal_production_sans_l_exclue(neuf, graine):
    alea = random.Random(graine)
    orgs = [_au_hasard(alea, i) for i in range(40)]
    premiere, seconde = alea.sample(orgs, 2), alea.sample(orgs, 3)
    seconde = [o for o in seconde if o not in premiere][:1]

    def melange(liste):
        return alea.sample(liste, len(liste))

    attendus = []
    for exclues in (premiere, premiere + seconde):
        shutil.rmtree(neuf.sortie, ignore_errors=True)   # référence neuve : sinon le volet serait gardé
        _publier(neuf, *melange([o for o in orgs if o not in exclues] + [PARTANTE]))
        assert "volets_conserves" not in neuf.lire("index.json")
        m = neuf.lire("lobbying/ministeres.json")
        # Le cas tiré dépasse bien les coupes : plus de 5 cibles, plus de 10 domaines, plusieurs années.
        assert len(m["cibles"]) > 5 and len(m["domaines"]) > 10
        assert any(len(c["domaines"]) == 10 for c in m["cibles"]) and any(len(c["par_annee"]) > 2 for c in m["cibles"])
        nombres = [c["actions"] for c in m["cibles"]]
        assert len(set(nombres)) < len(nombres), "aucun ex aequo tiré"
        attendus.append((_sommes(neuf), neuf.lire("lobbying/organisations.json")["organisations"]))

    _publier(neuf, *melange(orgs + [PARTANTE]))
    exclues = []
    for (sommes, lignes), nouvelles in zip(attendus, (premiere, seconde)):
        exclues += nouvelles
        _publier(neuf, *melange([_exclue(o) if o in exclues else o for o in orgs]))
        assert "influence" in neuf.lire("index.json")["volets_conserves"]
        obtenu = _sommes(neuf)
        assert obtenu[0] == sommes[0], "ministeres.json"
        assert obtenu[1] == sommes[1], "totaux_par_annee"
        trace = neuf.lire("lobbying/organisations.json")["retraits_depuis_publication"]
        assert neuf.lire("lobbying/organisations.json")["organisations"] == lignes
        assert trace == {"organisations": len(exclues), "agregats_approches": 0}
        assert neuf.lire("index.json")["influence"]["cibles"] == len(json.loads(sommes[0])["cibles"])


def test_ordre_du_repertoire_indifferent(neuf):
    """Ex aequo départagés de façon fixe : mêmes fichiers quel que soit l'ordre du répertoire."""
    alea = random.Random(6)
    orgs = [_au_hasard(alea, i) for i in range(40)]
    _publier(neuf, *orgs)
    avant = _sommes(neuf)
    _publier(neuf, *reversed(orgs))
    assert _sommes(neuf) == avant
    apports = _apports(neuf)
    _publier(neuf, *alea.sample(orgs, len(orgs)))
    assert _apports(neuf) == apports


def test_une_chaine_par_organisation_publiee(neuf):
    alea = random.Random(7)
    orgs = [_au_hasard(alea, i) for i in range(200)]
    _publier(neuf, *orgs)
    apports = _apports(neuf)
    for o in orgs:
        ident = o["identifiantNational"]
        assert sum(ident in c for chaines in apports.values() for c in chaines) == 1, ident
    assert all(apports.values()), "répartition dans les quatre fichiers"
    lignes = sum(garde_lignes.compter((_dossier(neuf) / n).read_bytes(), n) for n in FICHIERS)
    assert len(orgs) <= lignes <= len(orgs) + 100


def test_quatre_fichiers_ecrits_meme_presque_vides(neuf):
    _publier(neuf, ALPHA)
    _apports(neuf)


# --- Confidentialité : l'organisation exclue disparaît des apports ----------------------------------------------------

SECRETE = _actif("W777", "Organisation Secrète", ministere="Autorité Introuvable", domaine="Domaine introuvable")
TRACES = ("W777", "Organisation Secrète", "Autorité Introuvable", "Domaine introuvable")


@pytest.mark.parametrize("volet_garde", [False, True])
def test_exclue_disparait_des_apports_au_meme_passage(neuf, volet_garde):
    _publier(neuf, ALPHA, BETA, SECRETE, GAMMA)
    contenu = _octets_apports(neuf)
    assert "W777" in contenu and "Autorité Introuvable" in contenu
    reste = [ALPHA, BETA] if volet_garde else [ALPHA, BETA, GAMMA]
    _publier(neuf, *reste, _exclue(SECRETE))
    assert ("volets_conserves" in neuf.lire("index.json")) == volet_garde
    contenu = _octets_apports(neuf)
    for trace in TRACES:
        assert trace not in contenu
    assert "W1" in contenu and "W2" in contenu


def test_jamais_publiee_absente_des_apports(neuf):
    _publier(neuf, ALPHA, _exclue(SECRETE))
    contenu = _octets_apports(neuf)
    for trace in TRACES:
        assert trace not in contenu


# --- Contrôle de somme ------------------------------------------------------------------------------------------------

def test_production_refuse_d_ecrire_si_la_somme_differe(neuf, monkeypatch):
    """Interface demandée : `controle.chaine_apport(...)` rend la chaîne d'une organisation. Ici, elle répète la
    première pour toutes : la somme ne redonne plus les totaux, rien du volet ne doit être écrit."""
    _publier(neuf, ALPHA, BETA)
    vraie, premiere = controle.chaine_apport, []

    def fausse(*a, **k):
        premiere.append(vraie(*a, **k))
        return premiere[0]
    monkeypatch.setattr(controle, "chaine_apport", fausse)
    avant = neuf.octets("lobbying")
    with pytest.raises((SystemExit, Exception)):
        _publier(neuf, ALPHA, BETA, GAMMA)
    assert premiere and neuf.octets("lobbying") == avant


def _sans_une_chaine(neuf):
    """Retire la chaîne de Gamma (restante) : JSON valide, somme incomplète."""
    def filtre(x):
        if isinstance(x, list):
            return [filtre(v) for v in x if not (isinstance(v, str) and "W3" in v)]
        return {k: filtre(v) for k, v in x.items()} if isinstance(x, dict) else x
    for n in FICHIERS:
        f = _dossier(neuf) / n
        f.write_text(json.dumps(filtre(neuf.lire(f"lobbying/apports/{n}")), ensure_ascii=False), encoding="utf-8")


def _chaine_coupee(neuf):
    def coupe(x):
        if isinstance(x, list):
            return [v[:len(v) // 2] if isinstance(v, str) and "W3" in v else coupe(v) for v in x]
        return {k: coupe(v) for k, v in x.items()} if isinstance(x, dict) else x
    for n in FICHIERS:
        f = _dossier(neuf) / n
        f.write_text(json.dumps(coupe(neuf.lire(f"lobbying/apports/{n}")), ensure_ascii=False), encoding="utf-8")


def _fichiers_coupes(neuf):
    for n in FICHIERS:
        f = _dossier(neuf) / n
        f.write_bytes(f.read_bytes()[:f.stat().st_size // 2])


def _fichier_manquant(neuf):
    for n in FICHIERS:
        if any("W3" in c for c in _chaines(neuf.lire(f"lobbying/apports/{n}"))):
            (_dossier(neuf) / n).unlink()


def _version_publiee_differente(neuf):
    """Apports périmés : ministeres.json publié compte une action de plus qu'eux."""
    m = neuf.lire("lobbying/ministeres.json")
    m["cibles"][0]["actions"] += 1
    (neuf.sortie / "lobbying" / "ministeres.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("abimer", [_sans_une_chaine, _chaine_coupee, _fichiers_coupes, _fichier_manquant,
                                    _version_publiee_differente])
def test_apports_faux_methode_actuelle_et_exclusion_appliquee(neuf, tmp_path, abimer, capsys):
    """Rien n'est tiré d'apports dont la somme diffère : même résultat que sans eux, avec un avertissement."""
    _publier(neuf, ALPHA, BETA, SECRETE, GAMMA)
    _apports(neuf)
    abimer(neuf)
    copie = tmp_path / "copie"
    shutil.copytree(neuf.sortie, copie)
    shutil.rmtree(_dossier(neuf))   # référence : la même version publiée, sans apports
    _publier(neuf, ALPHA, _exclue(SECRETE), GAMMA)
    attendu = _sommes(neuf), neuf.lire("lobbying/organisations.json")["retraits_depuis_publication"]
    shutil.rmtree(neuf.sortie)
    shutil.copytree(copie, neuf.sortie)
    capsys.readouterr()
    _publier(neuf, ALPHA, _exclue(SECRETE), GAMMA)
    assert (_sommes(neuf), neuf.lire("lobbying/organisations.json")["retraits_depuis_publication"]) == attendu
    assert "Organisation Secrète" not in neuf.noms()
    assert "apports" in capsys.readouterr().out.lower()
    for f in _dossier(neuf).glob("*.json"):
        for trace in TRACES:
            assert trace not in f.read_text(encoding="utf-8")


# --- Premier passage après la fusion : la version publiée n'a pas d'apports -------------------------------------------

def _version_ancienne(neuf, *orgs):
    _publier(neuf, *orgs)
    shutil.rmtree(_dossier(neuf), ignore_errors=True)


@pytest.mark.parametrize("apres", [[ALPHA, BETA, GAMMA], [ALPHA, BETA]], ids=["meme_repertoire", "volet_garde"])
def test_premier_passage_sans_apports_la_garde_ne_dit_rien(neuf, tmp_path, monkeypatch, apres):
    _version_ancienne(neuf, ALPHA, BETA, GAMMA)
    assert _passage_garde(neuf, tmp_path, monkeypatch, {}, *apres) == []
    if len(apres) == 3:
        _apports(neuf)


def test_premier_passage_puis_passage_suivant_la_garde_ne_dit_rien(neuf, tmp_path, monkeypatch):
    _version_ancienne(neuf, ALPHA, BETA)
    controle.produire()
    _apports(neuf)
    assert _passage_garde(neuf, tmp_path, monkeypatch, {}, ALPHA, BETA, GAMMA) == []
    _apports(neuf)


def test_exclusion_sur_version_sans_apports_methode_actuelle(neuf):
    _version_ancienne(neuf, ALPHA, BETA, GAMMA)
    _publier(neuf, ALPHA, _exclue(BETA))
    assert neuf.noms() == ["Organisation Alpha", "Organisation Gamma"]
    assert neuf.lire("lobbying/organisations.json")["retraits_depuis_publication"]["organisations"] == 1


def test_apports_perimes_ne_gardent_que_les_organisations_publiees(neuf, tmp_path):
    """Apports d'une version plus ancienne : une organisation qui n'est plus publiée n'y est pas réécrite."""
    _publier(neuf, ALPHA, BETA, SECRETE, GAMMA)
    vieux = tmp_path / "vieux"
    shutil.copytree(_dossier(neuf), vieux)
    shutil.rmtree(neuf.sortie)
    _publier(neuf, ALPHA, BETA, GAMMA)
    shutil.rmtree(_dossier(neuf))
    shutil.copytree(vieux, _dossier(neuf))
    _publier(neuf, ALPHA, _exclue(BETA))
    contenu = _octets_apports(neuf)
    for trace in TRACES:
        assert trace not in contenu


def test_premier_passage_les_apports_neufs_ne_cachent_pas_une_perte(neuf, tmp_path, monkeypatch):
    """Les fichiers d'apports qui n'existaient pas ne sont pas un gain face aux entrées `pertes`."""
    nombreuses = [_actif(f"W{400 + i}", f"Organisation numéro {i:03d}") for i in range(60)]
    _version_ancienne(neuf, *nombreuses, GAMMA)
    permis = tmp_path / "pertes.json"
    permis.write_text(json.dumps({"pertes": [{"axe": a, "lignes_max": 1, "motif": "essai"} for a in
                                             ("site/data/controle/lobbying", "site/data/controle")]}),
                      encoding="utf-8")
    monkeypatch.setattr(garde_lignes, "AUTORISATIONS", permis)
    _publier(neuf, *nombreuses)   # sans Gamma : plus d'une ligne perdue, moins que les apports neufs
    assert "influence" in neuf.lire("index.json")["volets_conserves"]
    assert "Organisation Gamma" in neuf.noms()
