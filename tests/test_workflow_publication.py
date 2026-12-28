"""Transport des données de « produire » à « publier » (.github/workflows/data.yml), joué avec les vraies commandes
des étapes dans des dépôts jetables (clones superficiels, comme sur le runner). Données inventées, sans réseau.

L'essai de plus de 1 Gio (limite de `git apply` : 1023 Mio, apply.c, MAX_APPLY_SIZE) est trop lourd pour la suite
courante (environ 3,5 Gio de disque) ; il se lance à la demande :

    OVMI_GROS_CORRECTIF=1 pytest -q tests/test_workflow_publication.py
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="bash ou git absent")

ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / ".github/workflows/data.yml").read_text(encoding="utf-8"))["jobs"]
PRODUIRE = next(s for s in JOBS["produire"]["steps"] if s.get("id") == "correctif")["run"]
VERIFIER, COMMITTER = (next(s["run"] for s in JOBS["publier"]["steps"] if s.get("name", "").startswith(n))
                       for n in ("Verifier le correctif", "Committer et pousser"))
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "essai", "GIT_AUTHOR_EMAIL": "essai@invalid",
       "GIT_COMMITTER_NAME": "essai", "GIT_COMMITTER_EMAIL": "essai@invalid"}
DOSSIERS = ("data/raw", "data/processed", "site/data", "docs/datapackage")


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def etape(script: str, cwd: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in ENV.items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}   # comme le runner
    return subprocess.run(["bash", "-e", "-c", script], cwd=cwd, capture_output=True, text=True,
                          env={**env, "GITHUB_OUTPUT": str(cwd.parent / "sortie.txt"),
                               "RUNNER_TEMP": str(temporaire(cwd))})


def temporaire(depot: Path) -> Path:
    return depot.parent / f"temp-{depot.name}"


def artefact(publier: Path) -> Path:
    """Là où « publier » dépose l'artifact (hors de son dossier de travail)."""
    return temporaire(publier) / "donnees" / "donnees.bundle"


def transmettre(produire: Path, publier: Path) -> None:
    artefact(publier).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(produire / "donnees.bundle", artefact(publier))


def ecrire(depot: Path, chemin: str, contenu: str) -> None:
    f = depot / chemin
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(contenu, encoding="utf-8")


def monter(tmp: Path, fichiers: dict[str, str]) -> tuple[Path, Path, Path]:
    """(origine, clone de « produire », clone de « publier ») sur le même commit."""
    source, origine = tmp / "source", tmp / "origine.git"
    source.mkdir(parents=True)
    git(source, "init", "-q", "-b", "main")
    for chemin, contenu in fichiers.items():
        ecrire(source, chemin, contenu)
    for d in DOSSIERS:   # `git add` de l'étape exige que les quatre dossiers existent
        ecrire(source, f"{d}/present.txt", "1\n")
    ecrire(source, ".github/x.yml", "a: 1\n")
    # doublure de `pipeline/tout.py changements` : « des données ont changé »
    ecrire(source, "pipeline/tout.py", "print('donnees')\n")
    git(source, "add", "-A")
    git(source, "commit", "-qm", "base")
    git(tmp, "clone", "-q", "--bare", str(source), str(origine))
    clones = []
    for nom in ("produire", "publier"):
        git(tmp, "clone", "-q", "--depth", "1", origine.as_uri(), str(tmp / nom))
        clones.append(tmp / nom)
    return origine, *clones


def produire_et_transmettre(produire: Path, publier: Path) -> None:
    r = etape(PRODUIRE, produire)
    assert r.returncode == 0, r.stderr
    transmettre(produire, publier)


def refuse(origine: Path, publier: Path) -> str:
    avant = git(origine, "rev-parse", "main")
    r = etape(VERIFIER, publier)
    assert r.returncode != 0, r.stdout
    assert git(origine, "rev-parse", "main") == avant and git(publier, "rev-parse", "HEAD") == avant
    return r.stdout + r.stderr


def publie(origine: Path, produire: Path, publier: Path) -> None:
    base = git(origine, "rev-parse", "main")
    r = etape(VERIFIER, publier)
    assert r.returncode == 0, r.stdout + r.stderr
    r = etape(COMMITTER, publier)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(origine, "rev-list", "--count", f"{base}..main") == "1"   # un seul commit de données
    assert git(origine, "log", "-1", "--format=%an %s", "main").startswith("data-bot data: mise a jour automatique ")
    assert git(origine, "rev-parse", "main^{tree}") == git(produire, "rev-parse", "HEAD^{tree}")


BASE = {"site/data/a.json": '{"v": 1}\n', "site/data/b.json": "[" + "1, " * 200 + "1]\n",
        "data/processed/p.csv": "a\n1\n"}


def test_publication_avec_ajout_modification_et_suppression(tmp_path):
    origine, produire, publier = monter(tmp_path, BASE)
    ecrire(produire, "site/data/a.json", '{"v": 2}\n')
    ecrire(produire, "data/raw/nouveau.csv", "x\n")
    (produire / "site/data/b.json").unlink()
    produire_et_transmettre(produire, publier)
    publie(origine, produire, publier)
    assert "site/data/b.json" not in git(origine, "ls-tree", "-r", "--name-only", "main").split()


def lien(d):
    (d / "site/data/lien.json").symlink_to("../../.github/x.yml")


def fichier_devenu_lien(d):
    (d / "site/data/a.json").unlink()
    (d / "site/data/a.json").symlink_to("b.json")


def renommage(d):
    (d / "site/data/b.json").rename(d / "site/data/c.json")


def droits(d):
    (d / "site/data/a.json").chmod(0o755)


@pytest.mark.parametrize("abimer", [lien, fichier_devenu_lien, renommage, droits])
def test_lien_renommage_et_changement_de_droits_refuses(tmp_path, abimer):
    origine, produire, publier = monter(tmp_path, BASE)
    abimer(produire)
    produire_et_transmettre(produire, publier)
    assert "lien symbolique ou renommage" in refuse(origine, publier)


def artefact_hostile(produire: Path, publier: Path) -> None:
    """Un bundle que l'étape honnête ne fabriquerait pas : commit de tout ce qui est dans l'index."""
    git(produire, "commit", "-qm", "h")
    git(produire, "bundle", "create", "-q", "donnees.bundle", "HEAD", "^HEAD^")
    transmettre(produire, publier)


@pytest.mark.parametrize("chemin", [".github/x.yml", "pipeline/tout.py", "site/index.html", "site/data-bis/a",
                                    "racine.txt", "site/data/é.json"])   # nom accentué, cité par git : comme avant
def test_chemin_hors_donnees_refuse(tmp_path, chemin):
    origine, produire, publier = monter(tmp_path, BASE)
    ecrire(produire, chemin, "intrus\n")
    ecrire(produire, "site/data/a.json", '{"v": 2}\n')   # un changement admis à côté ne sauve rien
    git(produire, "add", "-A", "--", chemin, "site/data")
    artefact_hostile(produire, publier)
    assert "hors donnees" in refuse(origine, publier)


@pytest.mark.parametrize("noms", [(".git",), ("..",), ("a.json", "a.json")], ids=["point_git", "point_point", "double"])
def test_arbre_mal_forme_refuse(tmp_path, noms):
    """Arbre fabriqué à la main sous site/data : les chemins restent « de données », seul fsck le voit."""
    version = tuple(int(x) for x in git(tmp_path, "--version").split()[2].split(".")[:2])
    if version < (2, 46):
        pytest.skip("git < 2.46 : fetch.fsckObjects ignoré sur un bundle (le runner a une version plus récente)")
    origine, produire, publier = monter(tmp_path, BASE)

    def arbre(lignes):
        brut = b"".join(f"{m} {n}".encode() + b"\0" + bytes.fromhex(o) for m, n, o in lignes)
        return subprocess.run(["git", "hash-object", "-t", "tree", "-w", "--stdin", "--literally"], cwd=produire,
                              env=ENV, input=brut, check=True, capture_output=True).stdout.decode().strip()

    def lire(rev):
        return [(m.lstrip("0"), n, o) for m, _, o, n in (l.split(None, 3) for l in git(produire, "ls-tree", rev).splitlines())]

    blob = git(produire, "rev-parse", "HEAD:site/data/a.json")
    data = arbre(lire("HEAD:site/data") + [("100644", n, blob) for n in noms])
    site = arbre([(m, n, data if n == "data" else o) for m, n, o in lire("HEAD:site")])
    racine = arbre([(m, n, site if n == "site" else o) for m, n, o in lire("HEAD")])
    git(produire, "reset", "-q", "--soft", git(produire, "commit-tree", racine, "-p", "HEAD", "-m", "h"))
    git(produire, "bundle", "create", "-q", "donnees.bundle", "HEAD", "^HEAD^")
    transmettre(produire, publier)
    refuse(origine, publier)


def test_la_verification_voit_tous_les_sous_modules(tmp_path):
    """Un réglage du dossier de travail ne doit retirer aucune entrée de l'écart contrôlé."""
    origine, produire, publier = monter(tmp_path, BASE)
    ecrire(produire, "site/data/a.json", '{"v": 2}\n')
    git(produire, "add", "-A", "--", "site/data")
    git(produire, "update-index", "--add", "--cacheinfo", f"160000,{git(produire, 'rev-parse', 'HEAD')},module")
    artefact_hostile(produire, publier)
    ecrire(publier, ".gitmodules", '[submodule "module"]\n\tpath = module\n\turl = ./module\n\tignore = all\n')
    assert "hors donnees" in refuse(origine, publier)


@pytest.mark.parametrize("abimer", [
    lambda f: f.unlink(),                                      # manquant
    lambda f: f.write_bytes(b""),                              # vide
    lambda f: f.write_bytes(f.read_bytes()[:-30]),             # tronqué
    lambda f: f.write_bytes(f.read_bytes()[:f.read_bytes().index(b"PACK")]),   # en-tête sans objets
], ids=["manquant", "vide", "tronque", "sans_objets"])
def test_artefact_incomplet_refuse(tmp_path, abimer):
    origine, produire, publier = monter(tmp_path, BASE)
    ecrire(produire, "site/data/a.json", '{"v": 2}\n')
    produire_et_transmettre(produire, publier)
    abimer(artefact(publier))
    refuse(origine, publier)


def test_artefact_d_une_autre_base_refuse(tmp_path):
    _, produire, _ = monter(tmp_path / "autre", BASE | {"site/data/z.json": "1\n"})
    origine, _, publier = monter(tmp_path / "ici", BASE)
    ecrire(produire, "site/data/a.json", '{"v": 2}\n')
    produire_et_transmettre(produire, publier)
    refuse(origine, publier)


@pytest.mark.skipif(os.environ.get("OVMI_GROS_CORRECTIF") != "1", reason="essai lourd : OVMI_GROS_CORRECTIF=1")
def test_plus_de_1_gio(tmp_path):
    n, taille = 100, 5_600_000   # une ligne par fichier, comme site/data : correctif = 2 x 560 Mo
    origine, produire, publier = monter(tmp_path, {f"site/data/g/{i}.json": f'"{"a" * taille}{i}"\n'
                                                   for i in range(n)})
    for i in range(n):
        ecrire(produire, f"site/data/g/{i}.json", f'"{"b" * taille}{i}"\n')
    # ROUGE : les commandes d'avant (correctif texte, puis git apply)
    git(produire, "add", "--", *DOSSIERS)
    with open(publier / "donnees.patch", "wb") as f:
        subprocess.run(["git", "diff", "--cached", "--binary", "--", *DOSSIERS], cwd=produire, env=ENV,
                       stdout=f, check=True)
    assert (publier / "donnees.patch").stat().st_size > 1024 ** 3
    r = etape("set -euo pipefail\ngit apply --numstat donnees.patch | cut -f3- > chemins.txt", publier)
    assert r.returncode == 128 and "patch too large" in r.stderr, r.stderr
    (publier / "donnees.patch").unlink()
    # VERT : les étapes actuelles
    produire_et_transmettre(produire, publier)
    publie(origine, produire, publier)
