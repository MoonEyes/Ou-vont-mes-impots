"""Rejouer une étape et la comparer aux fichiers publiés, avec la date de collecte qu'ils portent.

La date écrite dans une sortie est celle de la dernière collecte des domaines lus (pipeline/reproductible.py). Des
domaines sont partagés entre étapes : une étape plus tardive du même passage qui recollecte une de ces sources après
minuit UTC avance la date, sans qu'aucun chiffre ne change. On rejoue donc avec la date publiée ; tout le reste est
comparé octet pour octet. Une date publiée postérieure à la dernière collecte reste refusée.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import reproductible  # noqa: E402


def env_publie(fichier: Path, *domaines: str) -> dict[str, str]:
    """Environnement du processus avec SOURCE_DATE_EPOCH = `collecte_le` du fichier publié."""
    publiee = json.loads(fichier.read_text(encoding="utf-8"))["collecte_le"]
    env = {k: v for k, v in os.environ.items() if k != "SOURCE_DATE_EPOCH"}
    with mock.patch.dict(os.environ, env, clear=True):
        derniere = reproductible.date_sources(*domaines)
    assert publiee <= derniere, f"{fichier.name} : collecte_le {publiee} postérieure à la dernière collecte {derniere}"
    midi = datetime.fromisoformat(publiee).replace(hour=12, tzinfo=timezone.utc)
    return {**env, "SOURCE_DATE_EPOCH": str(int(midi.timestamp()))}
