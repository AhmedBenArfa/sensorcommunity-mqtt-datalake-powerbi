"""Construit la table horaire : une ligne par emplacement du registre et par heure de la période.

Étapes (le point délicat est l'ordre : agréger AVANT de joindre) :
  1. lire les relevés bruts de l'archive (capteurs du registre, période), typer, UTC ;
  2. agréger CHAQUE capteur par heure avec `common/features.py` (médianes, nombre de
     relevés, plus long silence) ;
  3. contrôler l'unicité (capteur, heure) dans chaque table agrégée ;
  4. construire le calendrier complet : emplacements du registre x heures de la période ;
  5. y joindre particules puis climat sur (emplacement, heure), `validate="one_to_one"` ;
     une heure sans relevé reste dans la table avec `n_readings = 0` ;
  6. éligibilité de base, puis médiane de zone et effectif des éligibles pour chaque heure ;
  7. variables dérivées (complétude, rapport PM2,5/PM10, écart à la zone), motifs, drapeaux.

Pourquoi : particules et climat viennent de deux capteurs dont les instants ne
coïncident pas ; les joindre relevé par relevé multiplierait ou perdrait des lignes.

Contrôles bloquants : lignes = emplacements x heures ; clé unique ; aucun relevé perdu
ni ajouté par les jointures (sommes de `n_readings` identiques avant et après).

Sorties : `work/observations_prepared.parquet`, `work/zone_hour.parquet`,
`quality/controles_jointures.json`.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\04_prepare_observations.py --config config\\config.json
Essai sur quelques jours déjà téléchargés (sorties dans work/essai/) :
    .\\env\\Scripts\\python.exe scripts\\04_prepare_observations.py --config config\\config.json --essai 2025-12-01 2025-12-02
"""

import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import features, quality  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("prepare_observations")

REGISTRY_FILE = "sensors_registry.csv"
ARCHIVE_SEPARATOR = ";"
ARCHIVE_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"
PM_VALUES = list(features.PM_COLUMNS.values())            # pm10, pm25
CLIMATE_VALUES = list(features.CLIMATE_COLUMNS.values())  # temperature, humidity

OUTPUT_COLUMNS = [
    "location_id", "hour_utc", "pm25_median", "pm10_median", "n_readings", "max_gap_min",
    "humidity_median", "temperature_median", "climate_n_readings",
    "area_pm25_median", "area_n_sensors",
    "completeness", "pm_ratio", "log_ratio_area", "is_available",
    "quality_status", "quality_reason", "flags",
]


def read_sensor_files(archive_dir, days, sensor_id, sensor_type, rename, counts):
    """Lit tous les fichiers quotidiens d'un capteur sur la période.

    Entrée : dossier de l'archive, jours, identifiant et modèle du capteur, colonnes à
    garder (nom de l'archive -> nom commun), compteurs à compléter.
    Sortie : DataFrame (sensor_id, timestamp UTC, mesures en nombres), ou None si
    aucun fichier n'existe pour ce capteur sur la période.
    Règle : texte lu tel quel puis converti explicitement ; une valeur illisible devient
    vide et est comptée (jamais devinée) ; un doublon exact (même capteur, même instant,
    mêmes valeurs) est retiré et compté.
    """
    frames = []
    stem = f"_{sensor_type.lower()}_sensor_{sensor_id}"
    for day in days:
        folder = archive_dir / day.isoformat()
        for suffix in (".csv", ".csv.gz"):
            path = folder / f"{day.isoformat()}{stem}{suffix}"
            if path.is_file():
                frames.append(pd.read_csv(path, sep=ARCHIVE_SEPARATOR, dtype=str,
                                          usecols=["sensor_id", "timestamp", *rename],
                                          keep_default_na=False, na_values=[""]))
                counts["fichiers_lus"] += 1
    if not frames:
        return None
    raw = pd.concat(frames, ignore_index=True)
    counts["releves_bruts"] += len(raw)
    duplicated = raw.duplicated()
    counts["doublons_exacts_retires"] += int(duplicated.sum())
    raw = raw[~duplicated]

    readings = pd.DataFrame({
        "sensor_id": raw["sensor_id"].astype("int64"),
        # Fuseau de l'archive : traité comme UTC (celui de l'API) ; à confirmer par la
        # réconciliation direct / archive (voir docs/dictionnaire_donnees.md)
        "timestamp": pd.to_datetime(raw["timestamp"], format=ARCHIVE_TIME_FORMAT, errors="raise").dt.tz_localize("UTC"),
    })
    for source_name, common_name in rename.items():
        values = pd.to_numeric(raw[source_name], errors="coerce")
        counts["valeurs_illisibles"] += int((values.isna() & raw[source_name].notna()).sum())
        readings[common_name] = values.astype("float64")
    return readings


def read_family(config, registry, days, id_column, type_column, rename, counts):
    """Lit et agrège par heure tous les capteurs d'une famille (particules ou climat).

    Sortie : (agrégat capteur-heure, nombre de relevés lus dans la période).
    Règle : les relevés hors période (bord de journée) sont écartés avant agrégation.
    """
    period_start = pd.Timestamp(days[0], tz="UTC")
    period_end = pd.Timestamp(days[-1] + timedelta(days=1), tz="UTC")
    parts = []
    for sensor_id, sensor_type in registry[[id_column, type_column]].itertuples(index=False):
        readings = read_sensor_files(config["resolved_paths"]["archive"], days, sensor_id,
                                     sensor_type, rename, counts)
        if readings is None:
            counts["capteurs_sans_fichier"] += 1
            continue
        in_period = readings["timestamp"].ge(period_start) & readings["timestamp"].lt(period_end)
        counts["releves_hors_periode"] += int((~in_period).sum())
        parts.append(readings[in_period])
    readings = pd.concat(parts, ignore_index=True)
    aggregated = features.aggregate_sensor_hours(readings, list(rename.values()))
    return aggregated, int(len(readings))


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def join_families(registry, days, pm_hours, climate_hours, checks):
    """Calendrier complet puis jointure des deux familles, avec contrôles de conservation.

    Règle : le calcul est fait par `features.join_location_hours`, la même fonction que
    le collecteur en direct ; ici on vérifie en plus qu'aucun relevé n'est perdu ni ajouté.
    """
    hours = pd.date_range(pd.Timestamp(days[0], tz="UTC"),
                          pd.Timestamp(days[-1], tz="UTC") + pd.Timedelta(hours=23), freq="h")
    calendar = features.location_calendar(registry["location_id"], hours)
    table, pm, climate = features.join_location_hours(calendar, registry, pm_hours, climate_hours)
    check(checks, "releves_particules_conserves", int(pm["n_readings"].sum()) == int(table["n_readings"].sum()),
          agregat=int(pm["n_readings"].sum()), table=int(table["n_readings"].sum()))
    check(checks, "releves_climat_conserves",
          int(climate["climate_n_readings"].sum()) == int(table["climate_n_readings"].sum()),
          agregat=int(climate["climate_n_readings"].sum()), table=int(table["climate_n_readings"].sum()))
    check(checks, "heures_particules_toutes_dans_calendrier",
          len(pm) == int((table["n_readings"] > 0).sum()),
          agregat=int(len(pm)), table=int((table["n_readings"] > 0).sum()))
    return table


def add_zone_and_quality(table, config):
    """Éligibilité de base, médiane de zone, puis variables, motifs et drapeaux.

    Sortie : (table emplacement-heure complète, table zone-heure).
    Règle : la médiane de zone ne compte que les emplacements éligibles de base ;
    le reste du jugement est fait par `quality.assess_hours`, la même fonction que Silver.
    """
    base = quality.base_reason(table, require(config, "aggregation.min_readings"),
                               require(config, "quality.pm_min"), require(config, "quality.pm_max"))
    table["base_eligible"] = base == ""
    zone = features.area_median(table)
    table = table.merge(zone, on="hour_utc", how="left", validate="many_to_one")
    table = quality.assess_hours(table, config)
    return table[OUTPUT_COLUMNS], zone


def main():
    """Point d'entrée : lecture, agrégation, calendrier, jointures, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", nargs=2, metavar=("DEBUT", "FIN"),
                        help="Essai sur une sous-période ; sorties dans work/essai/")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    start = date.fromisoformat(args.essai[0] if args.essai else require(config, "period.start"))
    end = date.fromisoformat(args.essai[1] if args.essai else require(config, "period.end"))
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    work_dir = config["resolved_paths"]["work"] / ("essai" if args.essai else "")
    quality_dir = work_dir if args.essai else config["resolved_paths"]["quality"]

    registry = pd.read_csv(config["resolved_paths"]["registry"] / REGISTRY_FILE,
                           dtype={"location_id": "int64", "pm_sensor_id": "int64",
                                  "climate_sensor_id": "int64", "pm_type": str, "climate_type": str})
    LOGGER.info("%d emplacements, %d jours (%s au %s)", len(registry), len(days), start, end)

    checks = {}
    counts_pm = {"fichiers_lus": 0, "releves_bruts": 0, "doublons_exacts_retires": 0,
                 "valeurs_illisibles": 0, "releves_hors_periode": 0, "capteurs_sans_fichier": 0}
    counts_climate = dict.fromkeys(counts_pm, 0)
    pm_hours, pm_read = read_family(config, registry, days, "pm_sensor_id", "pm_type",
                                    features.PM_COLUMNS, counts_pm)
    climate_hours, climate_read = read_family(config, registry, days, "climate_sensor_id", "climate_type",
                                              features.CLIMATE_COLUMNS, counts_climate)
    LOGGER.info("Particules : %s", counts_pm)
    LOGGER.info("Climat     : %s", counts_climate)

    # L'agrégation ne perd ni ne crée de relevé, et la clé capteur-heure est unique
    check(checks, "agregat_particules_conserve_releves", int(pm_hours["n_readings"].sum()) == pm_read,
          releves=pm_read, somme_n_readings=int(pm_hours["n_readings"].sum()))
    check(checks, "agregat_climat_conserve_releves", int(climate_hours["n_readings"].sum()) == climate_read,
          releves=climate_read, somme_n_readings=int(climate_hours["n_readings"].sum()))
    check(checks, "cle_capteur_heure_unique_particules",
          not pm_hours.duplicated(["sensor_id", "hour_utc"]).any())
    check(checks, "cle_capteur_heure_unique_climat",
          not climate_hours.duplicated(["sensor_id", "hour_utc"]).any())

    table = join_families(registry, days, pm_hours, climate_hours, checks)
    expected_rows = len(registry) * len(days) * 24
    check(checks, "lignes_egales_emplacements_x_heures", len(table) == expected_rows,
          lignes=int(len(table)), attendues=expected_rows)
    check(checks, "cle_emplacement_heure_unique", not table.duplicated(["location_id", "hour_utc"]).any())

    table, zone = add_zone_and_quality(table, config)
    check(checks, "lignes_inchangees_apres_zone", len(table) == expected_rows, lignes=int(len(table)))

    counts = {
        "emplacements": int(len(registry)),
        "heures_par_emplacement": len(days) * 24,
        "lignes": int(len(table)),
        "heures_silencieuses": int((table["n_readings"] == 0).sum()),
        "heures_sans_climat": int((table["climate_n_readings"] == 0).sum()),
        "heures_evaluables": int((table["quality_status"] == quality.STATUS_OK).sum()),
        "motifs": table["quality_reason"].replace("", "eligible").value_counts().sort_index().to_dict(),
        "heures_disponibles": int(table["is_available"].sum()),
        "particules": counts_pm,
        "climat": counts_climate,
    }
    for name, value in counts.items():
        LOGGER.info("Effectif %-24s %s", name, value)

    all_ok = all(item["ok"] for item in checks.values())
    report = {"cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "periode": [start.isoformat(), end.isoformat()],
              "fuseau_archive": "UTC suppose, a confirmer par la reconciliation direct / archive",
              "tous_controles_ok": all_ok, "effectifs": counts, "controles": checks}
    work_dir.mkdir(parents=True, exist_ok=True)
    quality_dir.mkdir(parents=True, exist_ok=True)
    (quality_dir / "controles_jointures.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if not all_ok:
        failed = [name for name, item in checks.items() if not item["ok"]]
        LOGGER.error("Contrôles échoués : %s ; tables non écrites.", ", ".join(failed))
        return 1
    table.to_parquet(work_dir / "observations_prepared.parquet", index=False)
    zone.to_parquet(work_dir / "zone_hour.parquet", index=False)
    LOGGER.info("Écrit : %s (%d lignes) et zone_hour.parquet (%d heures)",
                work_dir / "observations_prepared.parquet", len(table), len(zone))
    return 0


if __name__ == "__main__":
    sys.exit(main())
