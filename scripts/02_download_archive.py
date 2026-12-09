"""Télécharge l'archive quotidienne des capteurs du registre, sur la période choisie.

Pour chaque jour de la période et chaque capteur du registre (particules et climat), le
fichier est demandé directement par son nom, sans lister les dossiers de l'archive :
  - année en cours : `<base>/AAAA-MM-JJ/AAAA-MM-JJ_<type>_sensor_<id>.csv`
  - années passées : `<base>/AAAA/AAAA-MM-JJ/AAAA-MM-JJ_<type>_sensor_<id>.csv.gz`
(organisation constatée le 2026-12-07, voir docs/dictionnaire_donnees.md).

Respect du service : seuls les capteurs du registre ; pause après chaque appel ;
`User-Agent` avec contact ; un fichier présent n'est jamais redemandé ; un fichier absent
(404) est noté dans `work/archive_absents.csv` et n'est pas redemandé à la reprise.

Reprenable : on peut l'arrêter (Ctrl+C) et le relancer, il reprend là où il en était.

Sorties : `source/archive/AAAA-MM-JJ/…`, `quality/jours_manquants.csv`,
`quality/bilan_archive.json` (fichiers attendus, obtenus, absents).

Lancement (long : environ 15 h pour 12 mois et ~90 emplacements, à lancer dans un terminal) :
    .\\env\\Scripts\\python.exe scripts\\02_download_archive.py --config config\\config.json
Essai sur quelques jours de la période :
    .\\env\\Scripts\\python.exe scripts\\02_download_archive.py --config config\\config.json --dates 2025-12-01 2025-12-02
Jour hors période, pour la réconciliation direct / archive (aucun bilan de période écrit) :
    .\\env\\Scripts\\python.exe scripts\\02_download_archive.py --config config\\config.json --dates 2026-12-08 --hors-periode
"""

import argparse
import csv
import json
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.api_client import ApiClient  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("download_archive")

REGISTRY_FILE = "sensors_registry.csv"
ABSENT_FILE = "archive_absents.csv"
ABSENT_COLUMNS = ["date", "location_id", "sensor_id", "sensor_type", "file_name"]
PROGRESS_EVERY = 200


def period_days(config):
    """Liste les jours de la période, bornes comprises.

    Sortie : liste d'objets `date`.
    Règle : `period.start` et `period.end` sont des jours UTC inclus.
    """
    start = date.fromisoformat(require(config, "period.start"))
    end = date.fromisoformat(require(config, "period.end"))
    if end < start:
        raise ValueError("period.end est antérieur à period.start")
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def archive_location(base_url, day, sensor_type, sensor_id, current_year):
    """Construit l'adresse et le nom d'un fichier de l'archive.

    Entrée : adresse de base, jour, modèle, identifiant, année en cours.
    Sortie : (adresse, nom du fichier).
    Règle : l'année en cours est à la racine en `.csv` ; les années passées sont
    rangées par année et compressées en `.csv.gz`.
    """
    stem = f"{day.isoformat()}_{sensor_type.lower()}_sensor_{sensor_id}"
    if day.year == current_year:
        name = f"{stem}.csv"
        return f"{base_url}/{day.isoformat()}/{name}", name
    name = f"{stem}.csv.gz"
    return f"{base_url}/{day.year}/{day.isoformat()}/{name}", name


def expected_files(registry, days, base_url, current_year):
    """Liste tous les fichiers attendus : un par capteur du registre et par jour.

    Sortie : liste de dictionnaires (date, location_id, sensor_id, sensor_type, url, file_name).
    """
    sensors = []
    for row in registry.itertuples(index=False):
        sensors.append((row.location_id, row.pm_sensor_id, row.pm_type))
        sensors.append((row.location_id, row.climate_sensor_id, row.climate_type))
    files = []
    for day in days:
        for location_id, sensor_id, sensor_type in sensors:
            url, name = archive_location(base_url, day, sensor_type, sensor_id, current_year)
            files.append({"date": day.isoformat(), "location_id": int(location_id),
                          "sensor_id": int(sensor_id), "sensor_type": sensor_type,
                          "url": url, "file_name": name})
    return files


def load_absents(path):
    """Relit les fichiers déjà constatés absents lors d'une exécution précédente.

    Sortie : ensemble des noms de fichiers absents.
    """
    if not path.is_file():
        return set()
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["file_name"] for row in csv.DictReader(handle)}


def append_absent(path, item):
    """Ajoute un fichier absent au journal des absents, aussitôt écrit sur le disque.

    Règle : écrit au fil de l'eau pour qu'une coupure ne fasse rien redemander.
    """
    is_new = not path.is_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ABSENT_COLUMNS, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        writer.writerow(item)


def download_with_patience(api, item, target, outage_pause):
    """Télécharge un fichier en patientant si le service est indisponible.

    Entrée : client HTTP, fichier attendu, chemin cible, pause en cas de panne (secondes).
    Sortie : statut du téléchargement ("present", "telecharge" ou "absent").
    Règle : quand les tentatives du client sont épuisées, le service est considéré
    comme indisponible : on attend `outage_pause` secondes puis on réessaie le même
    fichier. Un fichier n'est jamais noté absent sur une panne, seulement sur un 404.
    Arrêt possible à tout moment par Ctrl+C.
    """
    while True:
        try:
            return api.download(item["url"], target)
        except requests.RequestException as error:
            LOGGER.warning("Service indisponible (%s) ; nouvel essai de %s dans %d s",
                           error.__class__.__name__, item["file_name"], outage_pause)
            time.sleep(outage_pause)


def download_all(api, files, archive_dir, absent_path, outage_pause):
    """Télécharge les fichiers manquants, en sautant ceux déjà présents ou déjà absents.

    Entrée : `absent_path` = journal des absents, ou None pour ne rien mémoriser (jour
    hors période : un fichier pas encore publié doit pouvoir être redemandé plus tard).
    Sortie : compteurs (present, telecharge, absent, deja_absent).
    """
    known_absent = load_absents(absent_path) if absent_path else set()
    counts = {"present": 0, "telecharge": 0, "absent": 0, "deja_absent": 0}
    started = time.monotonic()
    calls = 0
    for index, item in enumerate(files, start=1):
        target = archive_dir / item["date"] / item["file_name"]
        if item["file_name"] in known_absent:
            counts["deja_absent"] += 1
        else:
            status = download_with_patience(api, item, target, outage_pause)
            counts[status] += 1
            if status != "present":
                calls += 1
            if status == "absent" and absent_path:
                append_absent(absent_path, item)
        if index % PROGRESS_EVERY == 0 or index == len(files):
            elapsed = time.monotonic() - started
            remaining = len(files) - index
            per_call = elapsed / calls if calls else 0.0
            LOGGER.info("%d/%d fichiers (%s) ; reste estimé %.1f h", index, len(files), counts,
                        remaining * per_call / 3600)
    return counts


def write_report(config, registry, files, counts, absent_path):
    """Écrit le bilan attendus / obtenus et la liste des jours manquants.

    Règle : tout fichier attendu est soit sur le disque, soit dans la liste des absents.
    """
    archive_dir = config["resolved_paths"]["archive"]
    quality_dir = config["resolved_paths"]["quality"]
    quality_dir.mkdir(parents=True, exist_ok=True)
    expected_names = {item["file_name"] for item in files}
    absents = load_absents(absent_path) & expected_names
    on_disk = sum(1 for item in files if (archive_dir / item["date"] / item["file_name"]).is_file())

    missing = pd.read_csv(absent_path, dtype=str) if absent_path.is_file() else pd.DataFrame(columns=ABSENT_COLUMNS)
    missing = missing[missing["file_name"].isin(expected_names)].sort_values(["date", "sensor_id"])
    missing[ABSENT_COLUMNS].to_csv(quality_dir / "jours_manquants.csv", index=False, encoding="utf-8")

    by_type = missing.groupby("sensor_type").size().to_dict() if len(missing) else {}
    report = {
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "periode": [config["period"]["start"], config["period"]["end"]],
        "emplacements": int(len(registry)),
        "fichiers_attendus": len(files),
        "fichiers_obtenus": on_disk,
        "fichiers_absents": len(absents),
        "absents_par_type": {key: int(value) for key, value in by_type.items()},
        "execution": counts,
        "tous_fichiers_expliques": on_disk + len(absents) == len(files),
    }
    (quality_dir / "bilan_archive.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                     encoding="utf-8")
    LOGGER.info("Bilan : %d attendus, %d obtenus, %d absents -> %s", len(files), on_disk, len(absents),
                "OK" if report["tous_fichiers_expliques"] else "INCOMPLET")
    return report


def main():
    """Point d'entrée : liste des fichiers attendus, téléchargement reprenable, bilan."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--dates", nargs="+", help="Limiter à ces jours de la période (essai)")
    parser.add_argument("--hors-periode", action="store_true",
                        help="Accepter des jours hors période (réconciliation) ; aucun bilan de période écrit")
    args = parser.parse_args()
    if args.hors_periode and not args.dates:
        parser.error("--hors-periode demande --dates")
    config = load_config(args.config)
    # Journal à l'écran et dans un fichier : le téléchargement dure plusieurs jours
    log_path = config["resolved_paths"]["work"] / "logs" / "02_download_archive.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")])

    registry = pd.read_csv(config["resolved_paths"]["registry"] / REGISTRY_FILE,
                           dtype={"location_id": "int64", "pm_sensor_id": "int64",
                                  "climate_sensor_id": "int64", "pm_type": str, "climate_type": str})
    days = period_days(config)
    if args.dates:
        wanted = {date.fromisoformat(value) for value in args.dates}
        outside = wanted - set(days)
        if outside and not args.hors_periode:
            raise ValueError(f"Jours hors de la période : {sorted(str(day) for day in outside)}")
        days = sorted(wanted) if args.hors_periode else [day for day in days if day in wanted]
    current_year = datetime.now(timezone.utc).year
    files = expected_files(registry, days, config["http"]["archive_base_url"], current_year)
    LOGGER.info("%d emplacements, %d jours, %d fichiers attendus", len(registry), len(days), len(files))

    absent_path = config["resolved_paths"]["work"] / ABSENT_FILE
    api = ApiClient(config)
    try:
        counts = download_all(api, files, config["resolved_paths"]["archive"],
                              None if args.hors_periode else absent_path,
                              config["http"]["outage_pause_seconds"])
    except KeyboardInterrupt:
        LOGGER.warning("Interrompu : relancer la même commande pour reprendre.")
        return 1
    if args.hors_periode:
        # Le bilan décrit la période du projet : un jour de réconciliation n'y entre pas
        LOGGER.info("Jours hors période : %s", counts)
        return 0
    report = write_report(config, registry, files, counts, absent_path)
    return 0 if report["tous_fichiers_expliques"] else 1


if __name__ == "__main__":
    sys.exit(main())
