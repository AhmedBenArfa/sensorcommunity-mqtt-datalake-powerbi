"""Reconstruit les exports Power BI (CSV, modèle en étoile) à partir de Gold.

Exports (dans `<datalake>/gold/export/`), reconstruits entièrement à chaque lancement
(idempotent) :
  - fact_observations.csv : une ligne par emplacement et par heure du rejeu natif retenu,
    jugée par le modèle retenu (`detection.retained_model`) ;
  - fact_zone_heure.csv : une ligne par heure : médiane de zone, emplacements éligibles,
    météo de la zone (Open-Meteo), moyenne du jour et repère d'épisode de zone. La médiane
    de zone ne se lit qu'ici : la moyenner depuis les observations la pondérerait par le
    nombre de capteurs ;
  - comparaison_methodes.csv : les deux méthodes, une ligne par heure et par méthode ;
  - fact_observations_direct.csv : les heures du direct déjà en Gold, mêmes colonnes ;
  - dim_date.csv, dim_heure.csv, dim_capteur.csv.

Règles : un seul `run_id` natif et un seul modèle dans l'export principal ; jamais de ligne
injectée ni directe dans l'export principal (invariant 7) ; heures en UTC ; valeur absente =
champ vide ; décision vide pour une heure non évaluée (invariant 11).

Contrôles bloquants : clé (emplacement, heure) unique ; calendrier complet ; intégrité
référentielle avec les dimensions ; un seul run_id, une seule version de modèle ; décision
vide si et seulement si l'heure n'est pas évaluée ; médiane de zone unique par heure ;
météo présente pour chaque heure.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\12_export_gold.py --config config\\config.json
Essai (configuration d'essai, modèle choisi en option tant que le point 9 n'est pas tranché) :
    .\\env\\Scripts\\python.exe scripts\\12_export_gold.py --config work\\essai_mois\\config_essai.json --run-id essai_decembre --modele isolation_forest
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import lake_io, quality  # noqa: E402
from common.config import load_config  # noqa: E402

LOGGER = logging.getLogger("export_gold")

REGISTRY_FILE = "sensors_registry.csv"
WEATHER_FILE = "weather_zone_hour.parquet"
CSV_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
# 6 chiffres significatifs : retire les queues de calcul flottant (46.635000000000005)
CSV_FLOAT_FORMAT = "%.6g"
METHODS = {"regle_statistique": "stat", "isolation_forest": "iforest"}
FLAG_NAMES = [quality.FLAG_HUMIDITY, quality.FLAG_NO_CLIMATE, quality.FLAG_INCOMPLETE]
WEATHER_COLUMNS = ["wind_speed_10m", "precipitation", "relative_humidity_2m", "temperature_2m"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
          "octobre", "novembre", "décembre"]
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
FACT_COLUMNS = [
    "location_id", "hour_utc", "date", "hour_of_day", "pm25_median", "pm10_median", "humidity_median",
    "temperature_median", "n_readings", "completeness", "is_available",
    *[f"flag_{name}" for name in FLAG_NAMES], "quality_status", "quality_reason", "evaluated",
    "model_name", "model_version", "score", "threshold", "decision",
]


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def add_time_columns(frame):
    """Ajoute `date` (AAAA-MM-JJ) et `hour_of_day` (0-23, UTC) à partir de `hour_utc`."""
    frame["date"] = frame["hour_utc"].dt.strftime("%Y-%m-%d")
    frame["hour_of_day"] = frame["hour_utc"].dt.hour.astype("int64")
    return frame


def decision_text(flags):
    """Décision en texte : `signalee`, `non_signalee`, ou vide si l'heure n'est pas évaluée."""
    text = flags.map({True: "signalee", False: "non_signalee"})
    return text.where(flags.notna(), None)


def observations(gold, model_name):
    """Table de faits des observations, jugées par une méthode.

    Entrée : lignes Gold, nom de la méthode (`regle_statistique` ou `isolation_forest`).
    Sortie : DataFrame aux colonnes `FACT_COLUMNS`.
    Règle : les drapeaux deviennent des colonnes 0/1 (filtrables dans Power BI) ; la
    médiane de zone n'y figure pas (elle se lit dans fact_zone_heure).
    """
    suffix = METHODS[model_name]
    facts = add_time_columns(gold.copy())
    for name in FLAG_NAMES:
        facts[f"flag_{name}"] = facts["flags"].str.split("|").apply(lambda parts, n=name: int(n in parts))
    facts["evaluated"] = facts["evaluated"].astype("int64")
    facts["model_name"] = model_name
    facts["score"] = facts[f"score_{suffix}"]
    facts["threshold"] = facts[f"threshold_{suffix}"]
    facts["decision"] = decision_text(facts[f"flag_{suffix}"])
    return facts[FACT_COLUMNS].sort_values(["hour_utc", "location_id"]).reset_index(drop=True)


def method_comparison(gold):
    """Les deux méthodes côte à côte : une ligne par emplacement, heure et méthode."""
    parts = []
    for model_name, suffix in METHODS.items():
        part = gold[["location_id", "hour_utc", "evaluated"]].copy()
        part["model_name"] = model_name
        part["score"] = gold[f"score_{suffix}"]
        part["threshold"] = gold[f"threshold_{suffix}"]
        part["decision"] = decision_text(gold[f"flag_{suffix}"])
        parts.append(part)
    result = add_time_columns(pd.concat(parts, ignore_index=True))
    result["evaluated"] = result["evaluated"].astype("int64")
    return result[["location_id", "hour_utc", "date", "hour_of_day", "model_name", "evaluated", "score",
                   "threshold", "decision"]].sort_values(["hour_utc", "location_id", "model_name"])


def zone_hours(gold, weather, episode_reference):
    """Table de faits de la zone : une ligne par heure, médiane de zone, météo, épisode.

    Entrée : lignes Gold, météo horaire de la zone, repère d'épisode (µg/m³).
    Sortie : (DataFrame, nombre d'heures où la médiane de zone n'est pas unique).
    Règles : la médiane de zone est la même pour tous les emplacements d'une heure ; la
    météo explique, elle ne détecte pas (invariant 6). Épisode de zone (point ouvert 6) :
    jour dont la moyenne des médianes de zone horaires dépasse le repère (niveau-guide OMS
    2021 sur 24 h pour les PM2,5) ; repère de lecture, jamais un constat réglementaire, et
    jamais une étiquette pour les détecteurs (invariant 4).
    """
    per_hour = gold.groupby("hour_utc").agg(area_pm25_median=("area_pm25_median", "first"),
                                            area_n_sensors=("area_n_sensors", "first"),
                                            variantes=("area_pm25_median", lambda s: s.nunique(dropna=False)))
    inconsistent = int((per_hour["variantes"] > 1).sum())
    zone = per_hour.drop(columns="variantes").reset_index()
    zone = zone.merge(weather[["hour_utc", *WEATHER_COLUMNS]], on="hour_utc", how="left", validate="one_to_one")
    zone = add_time_columns(zone)
    zone["zone_pm25_moyenne_jour"] = zone.groupby("date")["area_pm25_median"].transform("mean")
    zone["jour_episode"] = (zone["zone_pm25_moyenne_jour"] > episode_reference).astype("int64")
    zone["repere_episode"] = float(episode_reference)
    return zone[["hour_utc", "date", "hour_of_day", "area_pm25_median", "area_n_sensors", *WEATHER_COLUMNS,
                 "zone_pm25_moyenne_jour", "jour_episode", "repere_episode"]], inconsistent


def dim_date(dates):
    """Dimension des dates : une ligne par jour présent dans les faits, libellés en français."""
    days = pd.to_datetime(pd.Series(sorted(set(dates))))
    return pd.DataFrame({
        "date": days.dt.strftime("%Y-%m-%d"), "annee": days.dt.year, "mois": days.dt.month,
        "nom_mois": days.dt.month.map(lambda m: MONTHS[m - 1]), "annee_mois": days.dt.strftime("%Y-%m"),
        "jour": days.dt.day, "jour_semaine": days.dt.day_of_week + 1,
        "nom_jour": days.dt.day_of_week.map(lambda d: DAYS[d]), "est_weekend": (days.dt.day_of_week >= 5).astype(int),
    })


def dim_hour():
    """Dimension des heures UTC : 24 lignes, avec une tranche de la journée."""
    hours = pd.Series(range(24), name="hour_of_day")
    slices = pd.cut(hours, bins=[-1, 5, 11, 17, 23], labels=["nuit", "matin", "après-midi", "soir"])
    return pd.DataFrame({"hour_of_day": hours, "libelle": hours.map(lambda h: f"{h:02d} h UTC"),
                         "tranche": slices.astype(str)})


def write_csv(frame, path):
    """Écrit un CSV UTF-8, virgule, point décimal, horodatages lisibles, vide = absent.

    Règle : fichier temporaire puis renommage, pour qu'une coupure ne laisse jamais un
    export à moitié écrit.
    """
    out = frame.copy()
    for column in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[column]):
            out[column] = out[column].dt.strftime(CSV_TIME_FORMAT)
    temporary = path.with_suffix(".tmp")
    out.to_csv(temporary, index=False, encoding="utf-8", na_rep="", float_format=CSV_FLOAT_FORMAT)
    temporary.replace(path)
    LOGGER.info("Écrit : %s (%d lignes)", path.name, len(out))


def read_direct_gold(lake_root):
    """Relit le Gold de toutes les collectes en direct (vide s'il n'y en a pas encore)."""
    parts = [lake_io.read_partition(folder) for folder in sorted((lake_root / "gold" / "scenario=direct").glob("run_id=*"))]
    parts = [part for part in parts if len(part)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def main():
    """Point d'entrée : lecture de Gold, construction des exports, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", help="Rejeu natif exporté (défaut : export.run_id)")
    parser.add_argument("--modele", choices=list(METHODS), help="Méthode exportée (défaut : detection.retained_model)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    run_id = args.run_id or config["export"]["run_id"]
    model_name = args.modele or config["detection"]["retained_model"]
    if not run_id or not model_name:
        LOGGER.error("run_id natif ou modèle retenu non fixé (export.run_id, detection.retained_model : point ouvert 9)")
        return 1

    lake_root = config["resolved_paths"]["datalake"]
    gold = lake_io.read_partition(lake_io.partition_dir(lake_root, "gold", "natif", run_id))
    if gold.empty:
        LOGGER.error("Aucune ligne Gold pour natif/%s", run_id)
        return 1
    registry = pd.read_csv(config["resolved_paths"]["registry"] / REGISTRY_FILE, dtype={"location_id": "int64"})
    weather = pd.read_parquet(config["resolved_paths"]["work"] / WEATHER_FILE)
    LOGGER.info("Gold natif/%s : %d lignes ; modèle exporté : %s", run_id, len(gold), model_name)

    facts = observations(gold, model_name)
    comparison = method_comparison(gold)
    episode_reference = config["indicators"].get("episode_reference")
    if episode_reference is None:
        LOGGER.error("Repère des épisodes de zone non fixé (indicators.episode_reference)")
        return 1
    zone, inconsistent_zone = zone_hours(gold, weather, episode_reference)
    direct_gold = read_direct_gold(lake_root)
    direct = observations(direct_gold, model_name) if len(direct_gold) else pd.DataFrame(columns=FACT_COLUMNS)
    dates = dim_date(list(facts["date"]) + list(direct["date"]))
    hours, sensors = dim_hour(), registry[["location_id", "pm_sensor_id", "pm_type", "climate_sensor_id",
                                           "climate_type", "lat", "lon"]]

    checks = {}
    n_hours = facts["hour_utc"].nunique()
    check(checks, "cle_unique_observations", not facts.duplicated(["location_id", "hour_utc"]).any())
    check(checks, "cle_unique_direct", not direct.duplicated(["location_id", "hour_utc"]).any(), lignes=len(direct))
    check(checks, "calendrier_complet", len(facts) == len(registry) * n_hours,
          lignes=len(facts), emplacements=len(registry), heures=n_hours)
    check(checks, "un_seul_run_id_un_seul_modele", gold["run_id"].nunique() == 1 and gold["model_version"].nunique() == 1
          and (gold["scenario"] == "natif").all(), model_version=str(gold["model_version"].iloc[0]))
    check(checks, "decision_vide_si_non_evaluee", bool((facts["decision"].isna() == (facts["evaluated"] == 0)).all()))
    check(checks, "integrite_capteurs", set(facts["location_id"]) | set(direct["location_id"]) <= set(sensors["location_id"]))
    check(checks, "integrite_dates", set(facts["date"]) | set(zone["date"]) | set(direct["date"]) <= set(dates["date"]))
    check(checks, "mediane_de_zone_unique_par_heure", inconsistent_zone == 0, heures_incoherentes=inconsistent_zone)
    check(checks, "meteo_pour_chaque_heure", bool(zone[WEATHER_COLUMNS].notna().all(axis=1).all()))
    if not all(item["ok"] for item in checks.values()):
        LOGGER.error("Contrôles échoués : exports non écrits")
        return 1

    export_dir = lake_root / "gold" / "export"
    export_dir.mkdir(parents=True, exist_ok=True)
    for frame, name in [(facts, "fact_observations"), (zone, "fact_zone_heure"), (comparison, "comparaison_methodes"),
                        (direct, "fact_observations_direct"), (dates, "dim_date"), (hours, "dim_heure"),
                        (sensors, "dim_capteur")]:
        write_csv(frame, export_dir / f"{name}.csv")
    summary = {"run_id": run_id, "model_name": model_name, "model_version": str(gold["model_version"].iloc[0]),
               "lignes_observations": len(facts), "heures": n_hours, "lignes_direct": len(direct),
               "heures_evaluees": int(facts["evaluated"].sum()),
               "heures_signalees": int((facts["decision"] == "signalee").sum()),
               "jours_en_episode": sorted(zone.loc[zone["jour_episode"] == 1, "date"].unique().tolist()),
               "controles": checks}
    (export_dir / "export_bilan.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Export terminé : %s", {k: v for k, v in summary.items() if k != "controles"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
