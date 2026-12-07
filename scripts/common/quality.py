"""Règles de qualité : éligibilité d'une heure aux détecteurs, motifs et drapeaux.

Partagé par la préparation hors ligne (script 04, pour la médiane de zone et
l'apprentissage) et par le subscriber (Silver) : une heure est jugée de la même façon
qu'elle vienne de l'archive, du rejeu ou du direct.

Une heure non éligible n'est jamais supprimée : elle garde un motif et un score vide
(« non évaluée » n'est pas « normale »). Un drapeau n'empêche jamais l'évaluation.
"""

import json
import math
import re
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from common import features

# Motifs normalisés, dans l'ordre où ils sont testés : le premier qui s'applique est retenu
REASON_SILENT = "heure_silencieuse"
REASON_FEW_READINGS = "trop_peu_de_releves"
REASON_NOT_FINITE = "valeur_non_finie"
REASON_OUT_OF_RANGE = "valeur_hors_plage"
REASON_PM10_ZERO = "pm10_nul"
REASON_FEW_NEIGHBOURS = "voisinage_insuffisant"

STATUS_OK = "ok"
STATUS_NOT_EVALUATED = "non_evaluee"

# Drapeaux d'aide à la lecture
FLAG_HUMIDITY = "humidite_elevee"
FLAG_NO_CLIMATE = "climat_absent"
FLAG_INCOMPLETE = "releves_incomplets"


def base_reason(hours, min_readings, pm_min, pm_max):
    """Motif de non-éligibilité propre à l'emplacement, sans regarder ses voisins.

    Entrée : table emplacement-heure (`n_readings`, `pm25_median`, `pm10_median`),
    relevés minimaux, plage physique du capteur de particules.
    Sortie : série de motifs (vide = éligible de base).
    Règle : l'ordre des tests est fixe ; un niveau très élevé mais dans la plage
    physique reste éligible (c'est un signal, pas une erreur).
    """
    n_readings = hours["n_readings"]
    pm25 = hours["pm25_median"].astype("float64")
    pm10 = hours["pm10_median"].astype("float64")
    finite = np.isfinite(pm25) & np.isfinite(pm10)
    in_range = pm25.between(pm_min, pm_max) & pm10.between(pm_min, pm_max)
    conditions = [
        n_readings == 0,
        n_readings < min_readings,
        ~finite,
        ~in_range,
        pm10 <= 0,
    ]
    reasons = [REASON_SILENT, REASON_FEW_READINGS, REASON_NOT_FINITE, REASON_OUT_OF_RANGE,
               REASON_PM10_ZERO]
    return pd.Series(np.select(conditions, reasons, default=""), index=hours.index, dtype="object")


def final_reason(base, area_n_sensors, min_area_sensors):
    """Motif final : motif de base, sinon voisinage insuffisant.

    Entrée : motifs de base, effectif des emplacements éligibles de l'heure, minimum requis.
    Sortie : série de motifs (vide = heure évaluée par les détecteurs).
    Règle : sans assez de voisins, la médiane de zone n'est pas fiable et l'écart
    au voisinage n'a pas de sens.
    """
    few_neighbours = (base == "") & (area_n_sensors < min_area_sensors)
    return base.where(~few_neighbours, REASON_FEW_NEIGHBOURS)


def quality_status(reason):
    """Statut de qualité déduit du motif : `ok` si éligible, `non_evaluee` sinon."""
    return pd.Series(np.where(reason == "", STATUS_OK, STATUS_NOT_EVALUATED), index=reason.index)


def flags(hours, humidity_threshold, availability_threshold):
    """Drapeaux d'aide à la lecture, séparés par `|` (vide si aucun).

    Entrée : table avec `humidity_median`, `completeness`, `n_readings` ; seuils.
    Sortie : série de textes.
    Règle : un drapeau ne modifie jamais un score ni l'éligibilité (invariant 6).
    """
    humidity = hours["humidity_median"].astype("float64")
    parts = pd.DataFrame({
        FLAG_HUMIDITY: humidity > humidity_threshold,
        FLAG_NO_CLIMATE: humidity.isna() & hours["temperature_median"].isna(),
        FLAG_INCOMPLETE: (hours["n_readings"] > 0) & (hours["completeness"] < availability_threshold),
    }, index=hours.index)
    return parts.apply(lambda row: "|".join(name for name, on in row.items() if on), axis=1)


def assess_hours(hours, config):
    """Variables dérivées, motif, statut et drapeaux d'heures dont la zone est connue.

    Entrée : table avec les champs du contrat de message (`n_readings`, médianes,
    `area_pm25_median`, `area_n_sensors`) ; configuration.
    Sortie : la même table complétée de `completeness`, `pm_ratio`, `log_ratio_area`,
    `is_available`, `quality_reason`, `quality_status`, `flags`.
    Règle : fonction unique utilisée par la préparation hors ligne (script 04) et par
    Silver (subscriber) : une heure est jugée pareil, qu'elle vienne de l'archive,
    du rejeu ou du direct. Les paramètres encore à décider arrêtent le calcul.
    """
    aggregation, quality_cfg = config["aggregation"], config["quality"]
    for section, key in (("aggregation", "min_readings"), ("aggregation", "expected_interval_seconds"),
                         ("quality", "pm_min"), ("quality", "pm_max"), ("quality", "humidity_flag")):
        if config[section][key] is None:
            raise ValueError(f"{section}.{key} n'est pas encore renseigné (point ouvert).")
    availability = config["indicators"]["availability_threshold"]

    result = hours.copy()
    base = base_reason(result, aggregation["min_readings"], quality_cfg["pm_min"], quality_cfg["pm_max"])
    reason = final_reason(base, result["area_n_sensors"], aggregation["min_area_sensors"])
    result["completeness"] = np.asarray(features.completeness(result["n_readings"],
                                                              aggregation["expected_interval_seconds"]))
    result["pm_ratio"] = features.pm_ratio(result["pm25_median"], result["pm10_median"]).to_numpy()
    result["log_ratio_area"] = features.log_ratio_area(result["pm25_median"],
                                                       result["area_pm25_median"]).to_numpy()
    result["is_available"] = (result["completeness"] >= availability).astype("int64")
    result["quality_reason"] = reason
    result["quality_status"] = quality_status(reason)
    result["flags"] = flags(result, quality_cfg["humidity_flag"], availability)
    return result

# ---------------------------------------------------------------------------
# Contrat du message `capteurs/horaire` et validation à la réception
#
# Trois niveaux à ne jamais confondre :
#   - rejet        : message illisible ou structure invalide -> bronze/rejets, motif ;
#   - non évaluée  : message valide mais heure inutilisable -> gardée en Silver avec
#                    quality_status = non_evaluee, motif, score vide ;
#   - évaluée      : tout le reste -> quality_status = ok.
# ---------------------------------------------------------------------------

# Ordre des champs du message (contrat partagé par le publisher, le collecteur et le subscriber)
MESSAGE_FIELDS = [
    "event_id", "run_id", "scenario", "location_id", "hour_utc", "published_at",
    "pm25_median", "pm10_median", "n_readings", "max_gap_min",
    "humidity_median", "temperature_median", "area_pm25_median", "area_n_sensors",
]
REQUIRED_FIELDS = ["event_id", "run_id", "scenario", "location_id", "hour_utc", "n_readings",
                   "area_n_sensors"]
MEASURE_FIELDS = ["pm25_median", "pm10_median", "max_gap_min", "humidity_median",
                  "temperature_median", "area_pm25_median"]
COUNT_FIELDS = ["n_readings", "area_n_sensors"]
SCENARIOS = ["natif", "injecte", "direct"]
HOUR_FORMAT = "%Y-%m-%dT%H:00:00Z"
# run_id sert de nom de dossier : lettres, chiffres, tiret et souligné uniquement
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def format_hour(hour):
    """Écrit une heure UTC au format du contrat : `AAAA-MM-JJTHH:00:00Z`."""
    return hour.strftime(HOUR_FORMAT)


def make_event_id(run_id, location_id, hour_text):
    """Identifiant d'une observation horaire dans un rejeu.

    Sortie : texte `run_id:location_id:AAAA-MM-JJTHH:00:00Z`.
    Règle : déterministe ; la même heure republiée dans le même rejeu a le même
    event_id, ce qui permet de reconnaître un doublon de transport.
    """
    return f"{run_id}:{location_id}:{hour_text}"


def _is_number(value):
    """Vrai pour un nombre JSON (entier ou réel), faux pour un booléen ou un texte."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_message(raw, known_locations):
    """Valide un message brut du canal horaire et le convertit en enregistrement typé.

    Entrée : charge utile reçue (bytes), ensemble des emplacements du registre.
    Sortie : (enregistrement, None) si le message est lisible, (None, motif) sinon.
    Règle : on rejette seulement ce qui empêche de lire ou de ranger le message
    (encodage, JSON, champ obligatoire, type, clé incohérente, emplacement inconnu).
    Une mesure absente mais lisible n'est PAS un rejet : elle donnera une heure non évaluée.
    """
    try:
        payload = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return None, "encodage_illisible"
    except json.JSONDecodeError:
        return None, "json_illisible"
    if not isinstance(payload, dict):
        return None, "structure_invalide"
    for field in REQUIRED_FIELDS:
        if payload.get(field) is None or payload.get(field) == "":
            return None, f"champ_obligatoire_absent:{field}"

    for field in ("event_id", "run_id", "scenario", "hour_utc"):
        if not isinstance(payload[field], str):
            return None, f"type_illisible:{field}"
    if not RUN_ID_PATTERN.match(payload["run_id"]):
        return None, "run_id_invalide"
    if payload["scenario"] not in SCENARIOS:
        return None, "scenario_inconnu"
    location_id = payload["location_id"]
    if not _is_number(location_id) or not float(location_id).is_integer():
        return None, "type_illisible:location_id"
    location_id = int(location_id)
    if location_id not in known_locations:
        return None, "emplacement_inconnu"
    try:
        hour = datetime.strptime(payload["hour_utc"], HOUR_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None, "type_illisible:hour_utc"
    if payload["event_id"] != make_event_id(payload["run_id"], location_id, payload["hour_utc"]):
        return None, "event_id_incoherent"

    record = {"event_id": payload["event_id"], "run_id": payload["run_id"],
              "scenario": payload["scenario"], "location_id": location_id, "hour_utc": hour}
    published = payload.get("published_at")
    try:
        record["published_at"] = datetime.fromisoformat(published) if published else None
    except (TypeError, ValueError):
        return None, "type_illisible:published_at"
    for field in COUNT_FIELDS:
        value = payload[field]
        if not _is_number(value) or not math.isfinite(value) or not float(value).is_integer() or value < 0:
            return None, f"type_illisible:{field}"
        record[field] = int(value)
    for field in MEASURE_FIELDS:
        value = payload.get(field)
        if value is not None and not _is_number(value):
            return None, f"type_illisible:{field}"
        record[field] = None if value is None else float(value)
    return record, None


def extract_partition(raw, unknown):
    """Scénario et run_id d'un message, même invalide, pour ranger Bronze et les rejets.

    Règle : un message illisible est rangé sous `unknown` au lieu d'être perdu ; un
    run_id qui ne peut pas servir de nom de dossier est aussi remplacé par `unknown`.
    """
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return unknown, unknown
    if not isinstance(payload, dict):
        return unknown, unknown
    scenario = payload.get("scenario") if payload.get("scenario") in SCENARIOS else unknown
    run_id = payload.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID_PATTERN.match(run_id):
        run_id = unknown
    return scenario, run_id


def records_to_frame(records):
    """Assemble des enregistrements validés en table typée (une ligne par message)."""
    frame = pd.DataFrame.from_records(records, columns=["event_id", "run_id", "scenario", "location_id",
                                                        "hour_utc", "published_at", *COUNT_FIELDS,
                                                        *MEASURE_FIELDS, "received_at"])
    frame["location_id"] = frame["location_id"].astype("int64")
    for field in COUNT_FIELDS:
        frame[field] = frame[field].astype("int64")
    for field in MEASURE_FIELDS:
        frame[field] = frame[field].astype("float64")
    for field in ("hour_utc", "published_at", "received_at"):
        frame[field] = pd.to_datetime(frame[field], utc=True)
    return frame
