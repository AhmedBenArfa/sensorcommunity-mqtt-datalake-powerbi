"""Construit le registre figé des emplacements suivis dans la zone choisie.

Étapes :
  1. `registry.selection_calls` appels au filtre de zone `box=...`, espacés de
     `live.poll_seconds` (5 minutes) : un capteur qui n'a rien émis pendant une fenêtre
     de 5 minutes est rattrapé par la suivante ; réponses brutes gardées dans
     `source/registre/` ;
  2. regroupement des capteurs par emplacement ;
  3. un emplacement est retenu s'il est extérieur et porte exactement un capteur de
     particules et au moins un capteur de climat des types retenus ; sinon il est
     écarté avec un motif ;
  4. contrôle de l'effectif face à la cible `sensors.target_locations`.

Sorties : `registry/sensors_registry.csv` (seulement si l'effectif est dans la cible),
`quality/emplacements_ecartes.csv`, `quality/bilan_registre.json`.

Le registre est figé (invariant 2) : si le fichier existe déjà, le script refuse de
l'écraser. Une nouvelle version impose de reconstruire table horaire, modèles et seuils.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\01_select_sensors.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.api_client import ApiClient  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("select_sensors")

REGISTRY_FILE = "sensors_registry.csv"
REGISTRY_COLUMNS = ["location_id", "pm_sensor_id", "pm_type", "climate_sensor_id",
                    "climate_type", "lat", "lon", "created_at"]
REJECT_COLUMNS = ["location_id", "lat", "lon", "sensor_types", "sensor_ids", "quality_reason"]

# Motifs d'exclusion d'un emplacement
REASON_INDOOR = "interieur"
REASON_INDOOR_UNKNOWN = "interieur_inconnu"
REASON_NO_PM = "sans_capteur_particules"
REASON_NO_CLIMATE = "sans_capteur_climat"
REASON_SEVERAL_PM = "plusieurs_capteurs_particules"


def collect_readings(api, config, box, cache_dir):
    """Réunit les relevés de plusieurs appels au filtre de zone, espacés.

    Entrée : client HTTP, configuration, rectangle de la zone, dossier des réponses brutes.
    Sortie : liste de tous les relevés reçus.
    Règle : jamais plus d'un appel toutes les `live.poll_seconds` secondes ; une
    réponse déjà gardée n'est pas redemandée (reprise sans nouvel appel).
    """
    calls = config["registry"]["selection_calls"]
    pause = config["live"]["poll_seconds"]
    url = f"{config['http']['live_filter_url']}/box={box}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    readings, last_call = [], None
    for index in range(1, calls + 1):
        cache = cache_dir / f"filtre_{index}.json"
        if not cache.is_file():
            if last_call is not None:
                LOGGER.info("Pause de %d s avant l'appel %d/%d (règle des 5 minutes)", pause, index, calls)
                time.sleep(pause)
            LOGGER.info("Appel %d/%d : %s", index, calls, url)
            cache.write_text(json.dumps(api.get_json(url), ensure_ascii=False), encoding="utf-8")
            last_call = time.monotonic()
        batch = json.loads(cache.read_text(encoding="utf-8"))
        LOGGER.info("Réponse %d : %d relevés", index, len(batch))
        readings.extend(batch)
    return readings


def group_locations(readings):
    """Regroupe les capteurs vus par emplacement.

    Entrée : relevés bruts de l'API.
    Sortie : dictionnaire location_id -> {lat, lon, indoor (ensemble), sensors (id -> type)}.
    Règle : les coordonnées arrivent en texte et sont converties explicitement.
    """
    locations = {}
    for reading in readings:
        location = reading["location"]
        entry = locations.setdefault(int(location["id"]), {
            "lat": float(location["latitude"]),
            "lon": float(location["longitude"]),
            "indoor": set(),
            "sensors": {},
        })
        entry["indoor"].add(location.get("indoor"))
        sensor = reading["sensor"]
        entry["sensors"][int(sensor["id"])] = sensor["sensor_type"]["name"]
    return locations


def classify_location(entry, pm_types, climate_types):
    """Décide si un emplacement entre au registre.

    Entrée : un emplacement regroupé, types de particules et de climat retenus
    (le climat dans l'ordre de préférence de la configuration).
    Sortie : (ligne du registre sans location_id, None) ou (None, motif d'exclusion).
    Règle : extérieur seulement ; un seul capteur de particules (sinon la mesure de
    l'emplacement serait ambiguë) ; s'il y a plusieurs capteurs de climat, le
    premier type de `climate_types`, puis le plus petit identifiant.
    """
    if entry["indoor"] != {0}:
        return None, REASON_INDOOR if 1 in entry["indoor"] else REASON_INDOOR_UNKNOWN
    pm = sorted(sid for sid, kind in entry["sensors"].items() if kind in pm_types)
    climate = sorted(
        (climate_types.index(kind), sid)
        for sid, kind in entry["sensors"].items() if kind in climate_types
    )
    if not pm:
        return None, REASON_NO_PM
    if len(pm) > 1:
        return None, REASON_SEVERAL_PM
    if not climate:
        return None, REASON_NO_CLIMATE
    climate_sensor = climate[0][1]
    return {
        "pm_sensor_id": pm[0],
        "pm_type": entry["sensors"][pm[0]],
        "climate_sensor_id": climate_sensor,
        "climate_type": entry["sensors"][climate_sensor],
        "lat": entry["lat"],
        "lon": entry["lon"],
    }, None


def build_registry(locations, pm_types, climate_types, created_at):
    """Sépare les emplacements retenus et écartés.

    Sortie : (DataFrame du registre, DataFrame des emplacements écartés avec motif).
    Règle : tout emplacement vu apparaît dans l'une des deux tables, jamais dans les deux.
    """
    kept, rejected = [], []
    for location_id, entry in sorted(locations.items()):
        row, reason = classify_location(entry, pm_types, climate_types)
        if row is not None:
            kept.append({"location_id": location_id, **row, "created_at": created_at})
        else:
            rejected.append({
                "location_id": location_id,
                "lat": entry["lat"],
                "lon": entry["lon"],
                "sensor_types": "|".join(sorted(set(entry["sensors"].values()))),
                "sensor_ids": "|".join(str(s) for s in sorted(entry["sensors"])),
                "quality_reason": reason,
            })
    return (pd.DataFrame(kept, columns=REGISTRY_COLUMNS),
            pd.DataFrame(rejected, columns=REJECT_COLUMNS))


def main():
    """Point d'entrée : appels espacés, sélection, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    box = require(config, "zone.box")
    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    if registry_path.is_file():
        LOGGER.error("%s existe déjà : le registre est figé. Toute nouvelle version doit être "
                     "décidée, puis table horaire, modèles et seuils reconstruits.", registry_path)
        return 1

    pm_types = config["sensors"]["pm_types"]
    climate_types = config["sensors"]["climate_types"]
    target = config["sensors"]["target_locations"]
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    api = ApiClient(config)
    readings = collect_readings(api, config, box, config["resolved_paths"]["source"] / "registre")
    locations = group_locations(readings)
    registry, rejected = build_registry(locations, pm_types, climate_types, created_at)

    counts = {
        "releves_recus": len(readings),
        "emplacements_vus": len(locations),
        "emplacements_retenus": int(len(registry)),
        "emplacements_ecartes": int(len(rejected)),
        "ecartes_par_motif": rejected["quality_reason"].value_counts().sort_index().to_dict(),
        "retenus_par_type_climat": registry["climate_type"].value_counts().sort_index().to_dict(),
    }
    checks = {
        "partition_emplacements": counts["emplacements_retenus"] + counts["emplacements_ecartes"]
        == counts["emplacements_vus"],
        "location_id_unique": bool(registry["location_id"].is_unique),
        "capteur_particules_unique": bool(registry["pm_sensor_id"].is_unique),
        "capteur_climat_unique": bool(registry["climate_sensor_id"].is_unique),
        "effectif_dans_la_cible": target["min"] <= len(registry) <= target["max"],
    }
    for name, value in counts.items():
        LOGGER.info("Effectif %-26s %s", name, value)
    for name, ok in checks.items():
        LOGGER.info("Contrôle %-26s %s", name, "OK" if ok else "ÉCHEC")

    quality_dir = config["resolved_paths"]["quality"]
    quality_dir.mkdir(parents=True, exist_ok=True)
    rejected.to_csv(quality_dir / "emplacements_ecartes.csv", index=False, encoding="utf-8")
    report = {"zone": config["zone"]["name"], "box": box, "cree_le": created_at,
              "tous_controles_ok": all(checks.values()), "effectifs": counts, "controles": checks}
    (quality_dir / "bilan_registre.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if not checks["effectif_dans_la_cible"]:
        LOGGER.error("%d emplacements retenus, hors de la cible %d à %d : agrandir ou réduire la "
                     "zone (décision d'Ahmed). Registre non écrit.", len(registry), target["min"], target["max"])
        return 1
    if not all(checks.values()):
        LOGGER.error("Contrôle échoué : registre non écrit.")
        return 1
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry.to_csv(registry_path, index=False, encoding="utf-8")
    LOGGER.info("Écrit : %s (%d emplacements)", registry_path, len(registry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
