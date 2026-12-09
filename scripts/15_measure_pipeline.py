"""Mesures du pipeline : rejeu (latence, débit, bilan), direct (délai), réconciliation avec l'archive.

Trois modes, chacun met à jour sa propre section de résultats :

  --rejeu RUN_ID [--scenario natif]  latence = decided_at - published_at (médiane, 95e centile,
                                     maximum), transport MQTT = received_at - published_at, débit de
                                     publication et de décision, bilan Bronze / rejets / Silver / Gold ;
  --direct RUN_ID                    délai entre la fin de l'heure et received_at (Silver) puis
                                     decided_at (Gold, s'il existe) ; heures publiées / attendues ;
  --reconcilier RUN_ID --jour J      réconciliation d'un jour complet du direct avec l'archive.

Sorties : `results/mesures_pipeline.json` (sections `rejeu` et `direct`, une entrée par run_id),
`results/reconciliation_direct_archive.json`.

Réconciliation : le direct capte-t-il bien les relevés que l'archive publiera le lendemain, et

l'heure qu'il en tire est-elle celle que l'archive donnerait ?

  1. relevés bruts du direct (Bronze `brut`, un `run_id`), capteurs du registre, jour UTC
     demandé, un relevé par identifiant de mesure (Bronze garde aussi les doublons) ;
  2. fichiers de l'archive du même jour, lus avec la fonction du script 04 ;
  3. appariement par (capteur, horodatage) sous plusieurs hypothèses de fuseau de
     l'archive : le décalage qui apparie le plus de relevés est le fuseau constaté ;
  4. par capteur : relevés du direct, de l'archive, communs, propres à chacun, valeurs
     identiques sur les relevés communs ;
  5. par emplacement et par heure : relevés et PM2,5 médian de Silver (direct) comparés
     à l'agrégat horaire de l'archive, calculé avec la fonction commune (invariant 13).

Lecture seule de Bronze et de Silver : rien n'est écrit dans le Data Lake.

Prérequis : l'archive du jour est publiée le lendemain vers 8 h UTC, puis téléchargée par :
    .\\env\\Scripts\\python.exe scripts\\02_download_archive.py --config config\\config.json --dates 2026-12-08 --hors-periode
Lancement :
    .\\env\\Scripts\\python.exe scripts\\15_measure_pipeline.py --config config\\config.json --reconcilier direct_essai_1 --jour 2026-12-08
    .\\env\\Scripts\\python.exe scripts\\15_measure_pipeline.py --config config\\config.json --rejeu natif_v1
    .\\env\\Scripts\\python.exe scripts\\15_measure_pipeline.py --config config\\config.json --direct direct_essai_1
"""

import argparse
import importlib
import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import features, lake_io  # noqa: E402
from common.config import load_config  # noqa: E402

prepare = importlib.import_module("04_prepare_observations")  # lecture de l'archive (script 04)
collector = importlib.import_module("10_collector_live")      # lecture des relevés de l'API (script 10)

LOGGER = logging.getLogger("measure_pipeline")

REGISTRY_FILE = "sensors_registry.csv"
RESULT_FILE = "reconciliation_direct_archive.json"
MEASURES_FILE = "mesures_pipeline.json"
QUANTILES = {"mediane": 0.5, "p95": 0.95}
# Hypothèses de fuseau de l'archive, en heures ajoutées à son horodatage pour obtenir l'UTC
OFFSET_HOURS = [-2, -1, 0, 1, 2]
VALUE_TOLERANCE = 1e-9
FAMILIES = {"particules": ("pm_sensor_id", "pm_type", features.PM_COLUMNS),
            "climat": ("climate_sensor_id", "climate_type", features.CLIMATE_COLUMNS)}


def live_readings(raw_path, sensor_ids, day, value_types):
    """Relevés bruts du direct pour un jour UTC, un par identifiant de mesure.

    Entrée : fichier Bronze brut, capteurs voulus, jour, correspondance `value_type` -> nom.
    Sortie : (DataFrame sensor_id, timestamp UTC, mesures ; lignes Bronze lues ; doublons).
    Règle : Bronze garde chaque réception ; un relevé reçu deux fois ne compte qu'une fois.
    """
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    kept, seen, lines, duplicates = [], set(), 0, 0
    with raw_path.open(encoding="utf-8") as handle:
        for line in handle:
            lines += 1
            reading = json.loads(json.loads(line)["raw"])["reading"]
            if int(reading["sensor"]["id"]) not in sensor_ids:
                continue
            if not start <= collector.api_timestamp(reading["timestamp"]) < end:
                continue
            if reading["id"] in seen:
                duplicates += 1
                continue
            seen.add(reading["id"])
            kept.append(reading)
    return collector.readings_frame(kept, value_types), lines, duplicates


def archive_readings(config, registry, day, id_column, type_column, rename):
    """Relevés de l'archive d'un jour, pour une famille de capteurs du registre.

    Sortie : (DataFrame sensor_id, timestamp lu comme UTC, mesures ; compteurs de lecture).
    Règle : même lecture que la table horaire (script 04) ; aucun filtre d'heure ici, pour
    pouvoir tester les décalages de fuseau.
    """
    counts = {"fichiers_lus": 0, "releves_bruts": 0, "doublons_exacts_retires": 0, "valeurs_illisibles": 0}
    parts = []
    for sensor_id, sensor_type in registry[[id_column, type_column]].itertuples(index=False):
        readings = prepare.read_sensor_files(config["resolved_paths"]["archive"], [day], sensor_id,
                                             sensor_type, rename, counts)
        if readings is not None:
            parts.append(readings)
    columns = ["sensor_id", "timestamp", *rename.values()]
    frame = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=columns)
    return frame, counts


def match_counts_by_offset(live, archive):
    """Nombre de relevés appariés (capteur, horodatage) pour chaque hypothèse de fuseau.

    Sortie : {décalage en heures: relevés appariés}.
    """
    keys = set(zip(live["sensor_id"], live["timestamp"]))
    result = {}
    for hours in OFFSET_HOURS:
        shifted = archive["timestamp"] + pd.Timedelta(hours=hours)
        result[hours] = int(sum((sensor, ts) in keys for sensor, ts in zip(archive["sensor_id"], shifted)))
    return result


def compare_sensors(live, archive, day, values):
    """Comparaison capteur par capteur, sur le jour UTC, fuseau de l'archive = UTC.

    Sortie : (DataFrame par capteur : direct, archive, communs, propres à chacun, valeurs
    identiques sur les communs ; relevés de l'archive du jour ; relevés au même instant écartés).
    Règle : deux valeurs vides comptent comme identiques ; une seule vide, comme différente.
    """
    start = pd.Timestamp(day, tz="UTC")
    archive = archive[(archive["timestamp"] >= start) & (archive["timestamp"] < start + pd.Timedelta(days=1))]
    # Deux relevés d'un capteur au même instant (valeurs différentes) : le premier est gardé, compté
    same_instant = {"direct": int(live.duplicated(["sensor_id", "timestamp"]).sum()),
                    "archive": int(archive.duplicated(["sensor_id", "timestamp"]).sum())}
    live = live.drop_duplicates(["sensor_id", "timestamp"])
    archive = archive.drop_duplicates(["sensor_id", "timestamp"])
    merged = live.merge(archive, on=["sensor_id", "timestamp"], how="outer", suffixes=("_direct", "_archive"),
                        indicator=True, validate="one_to_one")
    same = pd.Series(True, index=merged.index)
    for column in values:
        left, right = merged[f"{column}_direct"], merged[f"{column}_archive"]
        same &= ((left - right).abs() <= VALUE_TOLERANCE) | (left.isna() & right.isna())
    merged["identique"] = same & (merged["_merge"] == "both")
    table = merged.groupby("sensor_id").agg(
        direct=("_merge", lambda s: int((s != "right_only").sum())),
        archive=("_merge", lambda s: int((s != "left_only").sum())),
        communs=("_merge", lambda s: int((s == "both").sum())),
        direct_seul=("_merge", lambda s: int((s == "left_only").sum())),
        archive_seul=("_merge", lambda s: int((s == "right_only").sum())),
        valeurs_identiques=("identique", "sum"),
    ).reset_index()
    table["valeurs_identiques"] = table["valeurs_identiques"].astype("int64")
    return table, archive, same_instant


def compare_hours(silver, archive_pm, registry):
    """Compare l'heure du direct (Silver) à l'heure recalculée depuis l'archive.

    Entrée : Silver du direct pour le jour, relevés de particules de l'archive (jour UTC), registre.
    Sortie : dictionnaire de bilan (heures comparées, relevés et PM2,5 médian identiques, écarts).
    Règle : agrégat calculé avec `features.aggregate_sensor_hours`, la fonction du direct et
    du script 04 ; une heure sans relevé d'un côté compte 0 relevé.
    """
    hours = features.aggregate_sensor_hours(archive_pm, list(features.PM_COLUMNS.values()))
    hours = hours.merge(registry[["location_id", "pm_sensor_id"]], left_on="sensor_id",
                        right_on="pm_sensor_id", how="left", validate="many_to_one")
    hours = hours[["location_id", "hour_utc", "n_readings", "pm25_median"]]
    live = silver[["location_id", "hour_utc", "n_readings", "pm25_median"]].copy()
    live["hour_utc"] = pd.to_datetime(live["hour_utc"], utc=True)
    both = live.merge(hours, on=["location_id", "hour_utc"], how="left", suffixes=("_direct", "_archive"),
                      validate="one_to_one")
    both["n_readings_archive"] = both["n_readings_archive"].fillna(0).astype("int64")
    gap = both["n_readings_archive"] - both["n_readings_direct"]
    pm_diff = (both["pm25_median_direct"] - both["pm25_median_archive"]).abs()
    pm_same = (pm_diff <= VALUE_TOLERANCE) | (both["pm25_median_direct"].isna() & both["pm25_median_archive"].isna())
    with_readings = both["n_readings_archive"] > 0
    return {
        "heures_comparees": int(len(both)),
        "heures_avec_releves_archive": int(with_readings.sum()),
        "releves_identiques": int((gap == 0).sum()),
        "releves_manquants_au_direct": {"heures_concernees": int((gap > 0).sum()), "total": int(gap.clip(lower=0).sum()),
                                         "maximum_par_heure": int(gap.max()) if len(gap) else 0},
        "releves_en_plus_au_direct": {"heures_concernees": int((gap < 0).sum()), "total": int((-gap).clip(lower=0).sum())},
        "pm25_median_identique": int(pm_same.sum()),
        "pm25_median_ecart_max": float(np.nanmax(pm_diff)) if pm_diff.notna().any() else 0.0,
        "pm25_median_ecart_p95": float(pm_diff.quantile(0.95)) if pm_diff.notna().any() else 0.0,
    }


def reconcile(config, registry, run_id, day):
    """Réconciliation complète d'un jour : fuseau, capteurs, heures.

    Sortie : dictionnaire écrit dans `results/`.
    """
    raw_path = lake_io.bronze_raw_path(config["resolved_paths"]["datalake"], run_id)
    silver_dir = lake_io.partition_dir(config["resolved_paths"]["datalake"], "silver", "direct", run_id)
    if not raw_path.is_file() or not silver_dir.is_dir():
        raise FileNotFoundError(f"Bronze brut ou Silver du direct absent pour {run_id}")
    silver = lake_io.read_partition(silver_dir)
    silver = silver[pd.to_datetime(silver["hour_utc"], utc=True).dt.date == day]
    families, sensor_tables, lines_read = {}, [], 0
    for family, (id_column, type_column, rename) in FAMILIES.items():
        sensor_ids = set(int(x) for x in registry[id_column])
        live, lines_read, duplicates = live_readings(raw_path, sensor_ids, day, rename)
        archive, counts = archive_readings(config, registry, day, id_column, type_column, rename)
        if counts["fichiers_lus"] == 0:
            raise FileNotFoundError(f"Aucun fichier d'archive pour le {day} : le télécharger d'abord (02 --hors-periode)")
        offsets = match_counts_by_offset(live, archive)
        table, archive_day, same_instant = compare_sensors(live, archive, day, list(rename.values()))
        table.insert(0, "famille", family)
        sensor_tables.append(table)
        families[family] = {
            "capteurs_registre": len(sensor_ids), "fichiers_archive": counts["fichiers_lus"],
            "releves_direct": int(len(live)), "doublons_bronze_ignores": duplicates,
            "releves_meme_instant_ecartes": same_instant,
            "releves_archive_fichiers": counts["releves_bruts"],
            "releves_archive_jour_utc": int(len(archive_day)),
            "releves_communs": int(table["communs"].sum()),
            "releves_direct_seul": int(table["direct_seul"].sum()),
            "releves_archive_seul": int(table["archive_seul"].sum()),
            "valeurs_identiques_sur_communs": int(table["valeurs_identiques"].sum()),
            "part_archive_captee_en_direct": round(float(table["communs"].sum() / max(len(archive_day), 1)), 4),
            "appariements_par_decalage_heures": {str(k): v for k, v in offsets.items()},
        }
        if family == "particules":
            hours = compare_hours(silver, archive_day, registry)
    sensors = pd.concat(sensor_tables, ignore_index=True)
    sensors["part_captee"] = (sensors["communs"] / sensors["archive"].where(sensors["archive"] > 0)).round(4)
    best = {f: max(v["appariements_par_decalage_heures"].items(), key=lambda kv: kv[1])[0] for f, v in families.items()}
    return {
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "jour_utc": day.isoformat(), "run_id_direct": run_id, "lignes_bronze_brut_lues": lines_read,
        "fuseau_archive": {"decalage_qui_apparie_le_plus_heures": best,
                           "conclusion": "archive en UTC" if set(best.values()) == {"0"} else "archive décalée : à examiner"},
        "familles": families,
        "heures_silver_vs_archive": hours,
        "capteurs_moins_bien_captes": sensors.sort_values("part_captee").head(10).to_dict("records"),
    }, sensors


def seconds_summary(delays):
    """Résumé d'une série de durées en secondes : effectif, médiane, 95e centile, maximum."""
    delays = delays.dropna()
    if delays.empty:
        return {"n": 0}
    summary = {"n": int(len(delays))}
    summary.update({name: round(float(delays.quantile(q)), 3) for name, q in QUANTILES.items()})
    summary["max"] = round(float(delays.max()), 3)
    return summary


def count_lines(path):
    """Nombre de lignes d'un fichier JSONL (0 s'il n'existe pas)."""
    if not path.is_file():
        return 0
    with path.open(encoding="utf-8") as handle:
        return sum(1 for _ in handle)


def replay_measures(lake_root, scenario, run_id):
    """Latence, débit et bilan des messages d'un rejeu.

    Règle : latence = decided_at - published_at (de l'émission par le publisher à la décision
    écrite en Gold) ; transport = received_at - published_at (broker et file du subscriber).
    """
    gold_dir = lake_io.partition_dir(lake_root, "gold", scenario, run_id)
    gold = lake_io.read_partition(gold_dir) if gold_dir.is_dir() else pd.DataFrame()
    if gold.empty:
        raise FileNotFoundError(f"Aucune ligne Gold pour {scenario}/{run_id}")
    for column in ("published_at", "received_at", "decided_at"):
        gold[column] = pd.to_datetime(gold[column], utc=True)
    latency = (gold["decided_at"] - gold["published_at"]).dt.total_seconds()
    transport = (gold["received_at"] - gold["published_at"]).dt.total_seconds()
    publish_span = (gold["published_at"].max() - gold["published_at"].min()).total_seconds()
    total_span = (gold["decided_at"].max() - gold["published_at"].min()).total_seconds()
    silver = lake_io.read_partition(lake_io.partition_dir(lake_root, "silver", scenario, run_id))
    return {
        "mesure_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scenario": scenario,
        "messages": {
            "bronze_recus": count_lines(lake_io.bronze_hourly_path(lake_root, scenario, run_id)),
            "rejets": count_lines(lake_io.rejects_path(lake_root, run_id)),
            "silver": int(len(silver)), "gold": int(len(gold)),
            "doublons_ecartes": count_lines(lake_io.bronze_hourly_path(lake_root, scenario, run_id))
                                - count_lines(lake_io.rejects_path(lake_root, run_id)) - int(len(silver)),
        },
        "latence_decision_s": seconds_summary(latency),
        "transport_mqtt_s": seconds_summary(transport),
        "debit_publication_msg_s": round(len(gold) / publish_span, 1) if publish_span > 0 else None,
        "debit_bout_en_bout_msg_s": round(len(gold) / total_span, 1) if total_span > 0 else None,
        "duree_totale_s": round(total_span, 1),
    }


def live_delays(config, run_id):
    """Délai du direct entre la fin de l'heure observée et son arrivée en Silver, puis en Gold.

    Règle : une heure est publiée `close_grace_minutes` après sa fin ; le délai mesuré inclut
    donc cette attente volontaire, rappelée dans le résultat.
    """
    lake_root = config["resolved_paths"]["datalake"]
    silver_dir = lake_io.partition_dir(lake_root, "silver", "direct", run_id)
    if not silver_dir.is_dir():
        raise FileNotFoundError(f"Aucun Silver du direct pour {run_id}")
    silver = lake_io.read_partition(silver_dir)
    hour_end = pd.to_datetime(silver["hour_utc"], utc=True) + pd.Timedelta(hours=1)
    to_silver = (pd.to_datetime(silver["received_at"], utc=True) - hour_end).dt.total_seconds()
    per_hour = silver.groupby("hour_utc").size()
    gold_dir = lake_io.partition_dir(lake_root, "gold", "direct", run_id)
    gold = lake_io.read_partition(gold_dir) if gold_dir.is_dir() else pd.DataFrame()
    to_gold = None
    if not gold.empty:
        gold_end = pd.to_datetime(gold["hour_utc"], utc=True) + pd.Timedelta(hours=1)
        to_gold = seconds_summary((pd.to_datetime(gold["decided_at"], utc=True) - gold_end).dt.total_seconds())
    return {
        "mesure_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "attente_volontaire_apres_l_heure_s": 60 * config["live"]["close_grace_minutes"],
        "heures_publiees": int(per_hour.size),
        "premiere_heure_utc": str(silver["hour_utc"].min()), "derniere_heure_utc": str(silver["hour_utc"].max()),
        "lignes_par_heure": sorted(set(int(n) for n in per_hour)),
        "delai_fin_heure_vers_silver_s": seconds_summary(to_silver),
        "delai_fin_heure_vers_gold_s": to_gold if to_gold else "Gold du direct pas encore produit",
    }


def update_measures(results_dir, section, run_id, values):
    """Met à jour une entrée de `mesures_pipeline.json` sans toucher aux autres (idempotent)."""
    path = results_dir / MEASURES_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    data.setdefault(section, {})[run_id] = values
    results_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def main():
    """Point d'entrée : un des trois modes (rejeu, direct, réconciliation)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rejeu", metavar="RUN_ID", help="Latence, débit et bilan d'un rejeu")
    mode.add_argument("--direct", metavar="RUN_ID", help="Délai du direct entre la fin de l'heure et la décision")
    mode.add_argument("--reconcilier", metavar="RUN_ID", help="run_id de la collecte en direct à comparer à l'archive")
    parser.add_argument("--scenario", default="natif", help="Scénario du rejeu (défaut : natif)")
    parser.add_argument("--jour", help="Jour UTC complet à réconcilier (AAAA-MM-JJ)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    results_dir = config["resolved_paths"]["results"]
    if args.rejeu or args.direct:
        try:
            if args.rejeu:
                values = replay_measures(config["resolved_paths"]["datalake"], args.scenario, args.rejeu)
                section, run_id = "rejeu", args.rejeu
            else:
                values = live_delays(config, args.direct)
                section, run_id = "direct", args.direct
        except FileNotFoundError as error:
            LOGGER.error("%s", error)
            return 1
        for key, value in values.items():
            LOGGER.info("%-36s %s", key, value)
        LOGGER.info("Écrit : %s", update_measures(results_dir, section, run_id, values))
        return 0
    if not args.jour:
        parser.error("--reconcilier demande --jour")
    registry = pd.read_csv(config["resolved_paths"]["registry"] / REGISTRY_FILE,
                           dtype={"location_id": "int64", "pm_sensor_id": "int64", "climate_sensor_id": "int64"})
    try:
        result, sensors = reconcile(config, registry, args.reconcilier, date.fromisoformat(args.jour))
    except FileNotFoundError as error:
        LOGGER.error("%s", error)
        return 1
    for family, summary in result["familles"].items():
        LOGGER.info("%s : direct %d, archive %d, communs %d (%.1f %% de l'archive), valeurs identiques %d ; "
                    "appariements par décalage %s", family, summary["releves_direct"],
                    summary["releves_archive_jour_utc"], summary["releves_communs"],
                    100 * summary["part_archive_captee_en_direct"], summary["valeurs_identiques_sur_communs"],
                    summary["appariements_par_decalage_heures"])
    LOGGER.info("Fuseau de l'archive : %s", result["fuseau_archive"])
    LOGGER.info("Heures Silver / archive : %s", result["heures_silver_vs_archive"])
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / RESULT_FILE).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str),
                                           encoding="utf-8")
    LOGGER.info("Écrit : %s", results_dir / RESULT_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
