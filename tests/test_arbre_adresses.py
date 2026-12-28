"""Adresses de l'arbre : aucun fichier ni donnée réelle (faux dossier mémoire)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import arbre


class Dossier:
    name = "arbre"

    def __init__(self):
        self.fichiers = {"ancienne.json": "ancienne"}
        self.operations = []

    def mkdir(self, **kwargs):
        self.operations.append("mkdir")

    def glob(self, _motif):
        return [Fichier(self, nom) for nom in list(self.fichiers)]

    def __truediv__(self, nom):
        return Fichier(self, nom)


class Fichier:
    def __init__(self, dossier, nom):
        self.dossier, self.nom = dossier, nom

    def unlink(self):
        self.dossier.operations.append(("unlink", self.nom))
        del self.dossier.fichiers[self.nom]

    def write_text(self, texte, **kwargs):
        self.dossier.operations.append(("write", self.nom))
        self.dossier.fichiers[self.nom] = texte


def ligne(a, b, c, eur=1e9):
    return {"a": a, "b": b, "c": c, "eur": eur}


def ecrire(lignes, dossier, coupe="b"):
    niveaux = [{"id": k, "cle": k, "libelle": k} for k in "abc"]
    return arbre.ecrire(arbre.construire(lignes, niveaux, "eur"), "Budget", coupe, dossier)


class TestAdressesArbre(unittest.TestCase):
    def test_collisions_avant_toute_ecriture(self):
        cas = [
            ([ligne("A B", "123", "x"), ligne("A-B", "123", "y", 2e9)], "b", "A-B_123.json"),
            ([ligne("A_B", "C", "x"), ligne("A", "B_C", "y")], "b", "A_B_C.json"),
            ([ligne("A/B", "C", "x"), ligne("A", "B/C", "y")], "b", "A/B/C"),
            ([ligne("racine", "x", "y")], "a", "racine"),
            ([ligne("Racine", "x", "y")], "a", "Racine.json"),
            ([ligne("A", "123", "x"), ligne("a", "123", "y")], "b", "a_123.json"),
        ]
        for lignes, coupe, adresse in cas:
            with self.subTest(adresse=adresse):
                dossier = Dossier()
                with self.assertRaisesRegex(ValueError, adresse):
                    ecrire(lignes, dossier, coupe)
                self.assertEqual(dossier.fichiers, {"ancienne.json": "ancienne"})
                self.assertEqual(dossier.operations, [])

    def test_sortie_historique_unique(self):
        dossier = Dossier()
        stats = ecrire([ligne("A B", "123", "x"), ligne("C", "123", "y", 2e9)], dossier)
        racine = json.loads(dossier.fichiers["racine.json"])
        self.assertEqual(stats, {"noeuds": 7, "feuilles": 2, "profondeur": 3, "fichiers": 3})
        self.assertEqual(racine["md"], 3.0)
        self.assertEqual(set(dossier.fichiers), {"racine.json", "A-B_123.json", "C_123.json"})
        for mission in racine["enfants"]:
            programme = mission["enfants"][0]
            fichier = programme["fichier"].split("/")[-1]
            detail = json.loads(dossier.fichiers[fichier])
            self.assertEqual(detail["id"], programme["id"])
            self.assertEqual(detail["md"], programme["md"])

    def test_sans_decoupe_les_slugs_nentrent_pas_en_jeu(self):
        dossier = Dossier()
        stats = ecrire([ligne("A B", "123", "x"), ligne("A-B", "123", "y")], dossier, "absent")
        self.assertEqual(stats["fichiers"], 1)
        self.assertEqual(set(dossier.fichiers), {"racine.json"})


if __name__ == "__main__":
    unittest.main()
