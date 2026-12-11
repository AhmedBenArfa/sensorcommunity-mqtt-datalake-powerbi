"""Affiche de façon lisible le contenu d'une couche du Data Lake pour un rejeu.

Sert à vérifier la collecte et, pendant la démonstration, à suivre une même observation
(un emplacement, une heure) de Bronze à Silver. Lecture seule : ne modifie rien.

Exemples :
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche bronze --run-id demo_prof
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche silver --run-id demo_prof --location-id 65
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche rejets --run-id demo_doublon -n 2
    .\\env\\Scripts\\python.exe scripts\\outils\\lire_couche.py --config config\\config.json --couche brut --run-id direct_essai_1
"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import lake_io  # noqa: E402
from common.config import load_config  # noqa: E402


def message_location(raw):
    """Emplacement d'un message reçu, horaire ou brut ; None si illisible.

    Règle : un message horaire porte `location_id` ; un relevé brut du direct porte
    `reading.location.id` dans l'enveloppe du collecteur.
    """
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    if "location_id" in payload:
        return payload["location_id"]
    reading = payload.get("reading")
    if isinstance(reading, dict) and isinstance(reading.get("location"), dict):
        return reading["location"].get("id")
    return None


def show_jsonl(path, location_id, count):
    """Affiche des lignes Bronze ou de rejets, avec le message reçu mis en forme.

    Entrée : fichier JSONL, emplacement recherché (ou None), nombre de lignes à montrer.
    Sortie : aucune (affichage) ; le texte `raw` est décodé s'il s'agit de JSON.
    """
    if not path.is_file():
        print(f"Fichier absent : {path}")
        return
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    print(f"{path}\n{len(lines)} ligne(s) au total")
    if location_id is not None:
        lines = [line for line in lines if message_location(line["raw"]) == location_id]
        print(f"{len(lines)} réception(s) pour l'emplacement {location_id}")
    for number, line in enumerate(lines[:count], start=1):
        print(f"\n--- Réception {number}")
        for key in ("received_at", "topic", "partition", "offset", "qos", "reason"):
            if key in line:
                print(f"{key:12s}: {line[key]}")
        print("raw (message tel que reçu) :")
        try:
            print(json.dumps(json.loads(line["raw"]), indent=2, ensure_ascii=False))
        except json.JSONDecodeError:
            print(f"  {line['raw']}")


def show_parquet(directory, location_id, count):
    """Affiche des lignes Silver ou Gold, une colonne par ligne d'écran.

    Entrée : dossier de la partition, emplacement recherché (ou None), nombre de lignes.
    """
    table = lake_io.read_partition(directory)
    if table.empty:
        print(f"Aucune donnée dans : {directory}")
        return
    print(f"{directory}\n{len(table)} ligne(s), {table['event_id'].nunique()} event_id distinct(s)")
    if "quality_status" in table:
        print("Statuts de qualité :", table["quality_status"].value_counts().to_dict())
        print("Motifs :", table["quality_reason"].replace("", "eligible").value_counts().to_dict())
    if location_id is not None:
        table = table[table["location_id"] == location_id]
        print(f"{len(table)} ligne(s) pour l'emplacement {location_id}")
    with pd.option_context("display.max_colwidth", 80):
        for number, (_, row) in enumerate(table.head(count).iterrows(), start=1):
            print(f"\n--- Ligne {number}")
            print(row.to_string())


def main():
    """Point d'entrée : choisit le fichier de la couche demandée et l'affiche."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--couche", required=True, choices=["bronze", "brut", "rejets", "silver", "gold"])
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--scenario", default="natif", choices=["natif", "injecte", "direct", lake_io.UNKNOWN])
    parser.add_argument("--location-id", type=int, help="Ne montrer que cet emplacement")
    parser.add_argument("-n", type=int, default=1, help="Nombre de lignes à afficher (défaut 1)")
    args = parser.parse_args()
    lake_root = load_config(args.config)["resolved_paths"]["datalake"]

    if args.couche == "bronze":
        show_jsonl(lake_io.bronze_hourly_path(lake_root, args.scenario, args.run_id), args.location_id, args.n)
    elif args.couche == "brut":
        show_jsonl(lake_io.bronze_raw_path(lake_root, args.run_id), args.location_id, args.n)
    elif args.couche == "rejets":
        show_jsonl(lake_io.rejects_path(lake_root, args.run_id), args.location_id, args.n)
    else:
        show_parquet(lake_io.partition_dir(lake_root, args.couche, args.scenario, args.run_id),
                     args.location_id, args.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
