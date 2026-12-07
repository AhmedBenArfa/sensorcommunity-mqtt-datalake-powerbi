"""Profil de fichiers de l'archive Sensor.Community déjà téléchargés (lecture seule).

Pour chaque fichier `.csv` ou `.csv.gz` d'un dossier : colonnes, nombre de lignes,
premier et dernier horodatage, écart entre relevés (médiane, 90e centile, maximum),
horodatages en double, ordre chronologique, et pour chaque mesure : minimum, médiane,
maximum, valeurs vides, part de zéros.

Sert à vérifier la structure réelle de l'archive et à mesurer la cadence d'émission
(point ouvert n° 4) au lieu de la supposer. Aucun appel réseau.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\outils\\profil_archive.py --dossier source\\exploration\\archive --sortie quality\\profil_echantillon_archive.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

LOGGER = logging.getLogger("profil_archive")

ARCHIVE_SEPARATOR = ";"
ARCHIVE_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"
MEASURE_COLUMNS = ["P1", "P2", "temperature", "humidity"]


def profile_file(path):
    """Profile un fichier de l'archive.

    Entrée : chemin d'un fichier quotidien d'un capteur.
    Sortie : dictionnaire de constats chiffrés.
    Règle : lecture en texte puis conversion explicite ; un horodatage illisible
    arrête le profil (format à revoir), rien n'est deviné.
    """
    frame = pd.read_csv(path, sep=ARCHIVE_SEPARATOR, dtype=str, keep_default_na=False, na_values=[""])
    times = pd.to_datetime(frame["timestamp"], format=ARCHIVE_TIME_FORMAT, errors="raise")
    gaps = times.diff().dt.total_seconds().dropna()
    measures = {}
    for column in MEASURE_COLUMNS:
        if column not in frame.columns:
            continue
        values = pd.to_numeric(frame[column], errors="coerce")
        measures[column] = {
            "min": float(values.min()),
            "mediane": float(values.median()),
            "max": float(values.max()),
            "vides": int(values.isna().sum()),
            "part_zeros": round(float((values == 0).mean()), 4),
        }
    return {
        "colonnes": list(frame.columns),
        "type": frame["sensor_type"].iloc[0] if len(frame) else None,
        "lignes": int(len(frame)),
        "premier": times.min().isoformat(),
        "dernier": times.max().isoformat(),
        "ecart_median_s": float(gaps.median()),
        "ecart_p90_s": float(gaps.quantile(0.9)),
        "ecart_max_s": float(gaps.max()),
        "horodatages_en_double": int(times.duplicated().sum()),
        "ordre_chronologique": bool(times.is_monotonic_increasing),
        "mesures": measures,
    }


def main():
    """Point d'entrée : profil de chaque fichier du dossier, bilan JSON."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dossier", required=True, help="Dossier des fichiers à profiler")
    parser.add_argument("--sortie", required=True, help="Fichier JSON du bilan")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    files = sorted(p for p in Path(args.dossier).iterdir() if p.name.endswith((".csv", ".csv.gz")))
    report = {}
    for path in files:
        report[path.name] = profile_file(path)
        item = report[path.name]
        LOGGER.info("%s : %d lignes, écart médian %.0f s, max %.0f s", path.name, item["lignes"],
                    item["ecart_median_s"], item["ecart_max_s"])
    out = Path(args.sortie)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s (%d fichiers)", out, len(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
