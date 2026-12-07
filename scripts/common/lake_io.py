"""Chemins et écritures du Data Lake local (Bronze, Silver, Gold).

Organisation des dossiers :
  bronze/horaire/scenario=<s>/run_id=<r>/events.jsonl   une ligne par réception (canal horaire)
  bronze/brut/run_id=<r>/readings.jsonl                 relevés bruts du direct (canal brut)
  bronze/rejets/run_id=<r>/rejets.jsonl                 messages rejetés + motif
  silver/scenario=<s>/run_id=<r>/part-*.parquet         une ligne par event_id
  gold/scenario=<s>/run_id=<r>/part-*.parquet           scores et décisions

Écriture par lots : on AJOUTE un fichier (ou des lignes) par lot, on ne réécrit
jamais l'historique existant (invariant 18).
"""

import json
from datetime import datetime, timezone

import pandas as pd

UNKNOWN = "inconnu"


def partition_dir(lake_root, layer, scenario, run_id):
    """Dossier Silver ou Gold d'un scénario et d'un rejeu (non créé)."""
    return lake_root / layer / f"scenario={scenario}" / f"run_id={run_id}"


def bronze_hourly_path(lake_root, scenario, run_id):
    """Fichier JSONL Bronze des observations horaires reçues."""
    return lake_root / "bronze" / "horaire" / f"scenario={scenario}" / f"run_id={run_id}" / "events.jsonl"


def bronze_raw_path(lake_root, run_id):
    """Fichier JSONL Bronze des relevés bruts du direct."""
    return lake_root / "bronze" / "brut" / f"run_id={run_id}" / "readings.jsonl"


def rejects_path(lake_root, run_id):
    """Fichier JSONL des messages rejetés d'un rejeu."""
    return lake_root / "bronze" / "rejets" / f"run_id={run_id}" / "rejets.jsonl"


def append_jsonl(path, rows):
    """Ajoute des lignes JSON à la fin d'un fichier (mode ajout).

    Entrée : chemin du fichier, liste de dictionnaires.
    Sortie : nombre de lignes écrites.
    Règle : les lignes déjà présentes ne sont jamais réécrites.
    """
    if not rows:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        handle.flush()
    return len(rows)


def write_part(directory, frame, batch_number):
    """Écrit un lot dans un nouveau fichier Parquet `part-*.parquet`.

    Règle : le nom contient l'heure UTC et le numéro de lot, il est donc unique ;
    aucun fichier existant n'est modifié.
    """
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = directory / f"part-{stamp}-{batch_number:06d}.parquet"
    frame.to_parquet(path, index=False)
    return path


def read_event_ids(directory):
    """Relit les event_id déjà écrits dans une partition Silver.

    Règle : permet au subscriber relancé de reconnaître les doublons d'une
    exécution précédente (reprise après arrêt).
    """
    seen = set()
    for part in sorted(directory.glob("part-*.parquet")):
        seen.update(pd.read_parquet(part, columns=["event_id"])["event_id"])
    return seen


def read_partition(directory):
    """Relit toutes les parts Parquet d'une partition en une table."""
    parts = sorted(directory.glob("part-*.parquet"))
    if not parts:
        return pd.DataFrame()
    return pd.concat([pd.read_parquet(part) for part in parts], ignore_index=True)
