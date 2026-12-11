"""Lecture et validation du fichier de configuration JSON du projet."""

import json
from pathlib import Path

# Racine du projet : deux niveaux au-dessus de scripts/common/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Clés obligatoires, par section, pour que tous les scripts trouvent leurs paramètres
REQUIRED_KEYS = {
    "paths": ["registry", "source", "archive", "meteo", "work", "datalake", "models",
              "quality", "reference", "results", "samples"],
    "zone": ["name", "box", "center"],
    "sensors": ["pm_types", "climate_types", "target_locations"],
    "registry": ["selection_calls"],
    "period": ["start", "end"],
    "weather": ["variables"],
    "http": ["user_agent", "timeout_seconds", "max_attempts", "retry_pause_seconds", "outage_pause_seconds",
             "archive_pause_seconds", "archive_base_url", "live_filter_url",
             "weather_archive_url"],
    "live": ["poll_seconds", "close_grace_minutes"],
    "aggregation": ["expected_interval_seconds", "min_readings", "min_area_sensors"],
    "indicators": ["availability_threshold", "episode_reference"],
    "quality": ["pm_min", "pm_max", "humidity_flag"],
    "kafka": ["bootstrap_servers", "topic_hourly", "topic_raw", "topic_test", "partitions",
              "retention_hours", "subscriber_group_id", "publisher_client_id", "collector_client_id"],
    "replay": ["rate_per_second"],
    "lake": ["batch_seconds"],
    "split": ["train", "validation", "test"],
    "detection": ["alert_budget", "min_sensor_hours", "retained_model"],
    "export": ["run_id"],
    "injection": ["share", "high_factor", "low_divisor"],
}

# Le service Sensor.Community ne doit jamais être interrogé plus d'une fois
# toutes les 5 minutes (règle d'usage du service, invariant 17).
MIN_POLL_SECONDS = 300


def load_config(config_path):
    """Lit le fichier de configuration et vérifie qu'il est complet.

    Entrée : chemin du fichier JSON (absolu ou relatif au dossier courant).
    Sortie : dictionnaire de configuration, avec une clé supplémentaire
    `resolved_paths` qui donne chaque dossier de `paths` en chemin absolu.
    Règle : aucun paramètre n'est codé en dur dans les scripts ; une clé
    manquante arrête le script avec un message explicite.
    """
    config_path = Path(config_path)
    if not config_path.is_file():
        raise FileNotFoundError(
            f"Configuration introuvable : {config_path}. "
            "Copier config/config.example.json en config/config.json."
        )
    with config_path.open(encoding="utf-8") as handle:
        config = json.load(handle)

    missing = []
    for section, keys in REQUIRED_KEYS.items():
        if section not in config:
            missing.append(section)
            continue
        missing.extend(f"{section}.{key}" for key in keys if key not in config[section])
    if "seed" not in config:
        missing.append("seed")
    if missing:
        raise KeyError(f"Clés absentes de la configuration : {', '.join(missing)}")

    if config["live"]["poll_seconds"] < MIN_POLL_SECONDS:
        raise ValueError(
            f"live.poll_seconds = {config['live']['poll_seconds']} : "
            f"jamais moins de {MIN_POLL_SECONDS} secondes entre deux appels de l'API."
        )
    if not config["http"]["user_agent"]:
        raise ValueError("http.user_agent est vide : le service exige un contact.")

    # Les chemins relatifs sont lus depuis la racine du projet, quel que soit
    # le dossier d'où le script est lancé.
    config["resolved_paths"] = {
        name: (PROJECT_ROOT / value).resolve() for name, value in config["paths"].items()
    }
    return config


def require(config, dotted_key):
    """Renvoie une valeur de configuration qui ne doit pas être vide.

    Entrée : configuration chargée, clé pointée (ex. `zone.box`).
    Sortie : la valeur.
    Règle : une clé encore à `null` correspond à un point ouvert non tranché ;
    le script s'arrête au lieu de supposer une valeur.
    """
    value = config
    for part in dotted_key.split("."):
        value = value[part]
    if value is None or value == "":
        raise ValueError(
            f"{dotted_key} n'est pas encore renseigné dans la configuration "
            "(point ouvert à trancher avant de lancer ce script)."
        )
    return value
