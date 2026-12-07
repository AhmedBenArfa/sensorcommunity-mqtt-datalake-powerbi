"""Calcul des variables du projet : une seule source, hors ligne (script 04) et en direct (script 10).

Garantie : le modèle voit exactement les mêmes variables, calculées de la même façon,
que l'heure vienne de l'archive ou du direct (invariant 13).

Règles communes :
- tout horodatage est en UTC ;
- une heure est l'intervalle [HH:00:00, HH+1:00:00) ;
- aucune valeur n'est inventée ni interpolée : une mesure absente reste vide.
"""

import numpy as np
import pandas as pd

SECONDS_PER_HOUR = 3600
MINUTES_PER_HOUR = 60

# Colonnes de mesure par famille de capteur, après renommage commun
PM_COLUMNS = {"P1": "pm10", "P2": "pm25"}
CLIMATE_COLUMNS = {"temperature": "temperature", "humidity": "humidity"}


def floor_hour(timestamps):
    """Ramène des horodatages UTC au début de leur heure.

    Entrée : série d'horodatages UTC.
    Sortie : série d'horodatages UTC à HH:00:00.
    """
    return timestamps.dt.floor("h")


def max_gap_minutes(times, hour_start):
    """Plus long silence d'une heure, en minutes.

    Entrée : horodatages triés des relevés d'un capteur dans une heure, début de l'heure.
    Sortie : plus grand écart parmi (début de l'heure -> 1er relevé), écarts entre
    relevés successifs, (dernier relevé -> fin de l'heure).
    Règle : les deux bords comptent, sinon un capteur qui se tait à HH:10 aurait un
    silence nul ; une heure sans relevé vaut 60 minutes de silence.
    """
    if len(times) == 0:
        return float(MINUTES_PER_HOUR)
    hour_end = hour_start + pd.Timedelta(hours=1)
    edges = pd.concat([pd.Series([hour_start]), times, pd.Series([hour_end])], ignore_index=True)
    return float(edges.diff().dt.total_seconds().max() / 60)


def aggregate_sensor_hours(readings, value_columns):
    """Agrège les relevés d'un ou plusieurs capteurs par capteur et par heure.

    Entrée : DataFrame avec `sensor_id`, `timestamp` (UTC) et les colonnes de mesure
    déjà converties en nombres ; liste des colonnes de mesure.
    Sortie : une ligne par (sensor_id, hour_utc) : `<mesure>_median`, `n_readings`,
    `max_gap_min`.
    Règle : la médiane résiste aux relevés aberrants isolés ; `n_readings` compte
    les relevés reçus (même si une valeur y est vide) ; une valeur vide est ignorée
    par la médiane, jamais remplacée.
    """
    frame = readings.sort_values(["sensor_id", "timestamp"]).copy()
    frame["hour_utc"] = floor_hour(frame["timestamp"])
    grouped = frame.groupby(["sensor_id", "hour_utc"], sort=True)
    medians = grouped[value_columns].median()
    medians.columns = [f"{column}_median" for column in value_columns]
    result = medians.join(grouped.size().rename("n_readings"))
    gaps = grouped["timestamp"].apply(
        lambda times: max_gap_minutes(times.reset_index(drop=True), times.iloc[0].floor("h"))
    )
    result = result.join(gaps.rename("max_gap_min")).reset_index()
    result["n_readings"] = result["n_readings"].astype("int64")
    return result


def completeness(n_readings, expected_interval_seconds):
    """Part des relevés attendus effectivement reçus dans l'heure, plafonnée à 1.

    Entrée : nombre de relevés, cadence attendue en secondes.
    Sortie : valeur entre 0 et 1.
    Règle : relevés attendus = 3600 / cadence ; un capteur un peu plus rapide que la
    cadence attendue ne dépasse pas 1.
    """
    expected = SECONDS_PER_HOUR / expected_interval_seconds
    return np.minimum(n_readings / expected, 1.0)


def pm_ratio(pm25, pm10):
    """Rapport PM2,5 / PM10.

    Règle : vide si PM10 est nul ou absent (division impossible, jamais 0 inventé).
    """
    pm10 = pd.Series(pm10, dtype="float64")
    pm25 = pd.Series(pm25, dtype="float64")
    return (pm25 / pm10.where(pm10 > 0)).astype("float64")


def log_ratio_area(pm25, area_pm25):
    """Écart d'un capteur à la médiane de sa zone, en logarithme.

    Formule : ln((pm25 + 1) / (area_pm25 + 1)).
    Règle : le +1 évite le logarithme de 0 par air très propre ; 0 = comme les
    voisins, positif = plus haut, négatif = plus bas ; vide si l'une des deux manque.
    """
    pm25 = pd.Series(pm25, dtype="float64")
    area_pm25 = pd.Series(area_pm25, dtype="float64")
    return np.log((pm25 + 1) / (area_pm25 + 1))


def area_median(hours, eligible_column="base_eligible"):
    """Médiane de PM2,5 de la zone et nombre d'emplacements éligibles, pour chaque heure.

    Entrée : table emplacement-heure avec `hour_utc`, `pm25_median` et une colonne
    booléenne d'éligibilité de base.
    Sortie : une ligne par heure : `area_pm25_median`, `area_n_sensors`.
    Règle : seuls les emplacements éligibles comptent (un capteur muet ou hors plage
    ne doit pas tirer la médiane) ; une heure sans éligible a un effectif 0 et une
    médiane vide.
    """
    all_hours = pd.Index(hours["hour_utc"].drop_duplicates().sort_values(), name="hour_utc")
    eligible = hours[hours[eligible_column]]
    grouped = eligible.groupby("hour_utc")["pm25_median"]
    result = pd.DataFrame({
        "area_pm25_median": grouped.median(),
        "area_n_sensors": grouped.size(),
    }).reindex(all_hours)
    result["area_n_sensors"] = result["area_n_sensors"].fillna(0).astype("int64")
    return result.reset_index()


def location_calendar(location_ids, hours):
    """Calendrier complet : chaque emplacement x chaque heure.

    Entrée : identifiants d'emplacement, heures UTC (début d'heure).
    Sortie : DataFrame (location_id, hour_utc).
    Règle : c'est la colonne vertébrale de la table horaire ; sans elle, une heure
    silencieuse disparaîtrait et la disponibilité serait surestimée.
    """
    index = pd.MultiIndex.from_product([sorted(location_ids), hours], names=["location_id", "hour_utc"])
    return index.to_frame(index=False)


def join_location_hours(calendar, registry, pm_hours, climate_hours):
    """Joint les agrégats horaires des particules et du climat sur le calendrier.

    Entrée : calendrier, registre, agrégats capteur-heure des particules
    (`pm10_median`, `pm25_median`, `n_readings`, `max_gap_min`) et du climat.
    Sortie : (table emplacement-heure, agrégat particules par emplacement,
    agrégat climat par emplacement) ; les deux derniers servent aux contrôles.
    Règle : on agrège AVANT de joindre ; jointures gauches sur le calendrier (aucune
    heure perdue) ; `validate` arrête tout si une clé censée unique ne l'est pas.
    Une heure sans relevé garde `n_readings = 0` et 60 minutes de silence.
    """
    pm = pm_hours.merge(registry[["location_id", "pm_sensor_id"]], left_on="sensor_id",
                        right_on="pm_sensor_id", how="inner", validate="many_to_one")
    pm = pm.drop(columns=["sensor_id", "pm_sensor_id"])
    climate = climate_hours.merge(registry[["location_id", "climate_sensor_id"]], left_on="sensor_id",
                                  right_on="climate_sensor_id", how="inner", validate="many_to_one")
    climate = climate.drop(columns=["sensor_id", "climate_sensor_id", "max_gap_min"])
    climate = climate.rename(columns={"n_readings": "climate_n_readings"})

    table = calendar.merge(pm, on=["location_id", "hour_utc"], how="left", validate="one_to_one")
    table = table.merge(climate, on=["location_id", "hour_utc"], how="left", validate="one_to_one")
    table["n_readings"] = table["n_readings"].fillna(0).astype("int64")
    table["climate_n_readings"] = table["climate_n_readings"].fillna(0).astype("int64")
    table["max_gap_min"] = table["max_gap_min"].fillna(float(MINUTES_PER_HOUR))
    return table, pm, climate
