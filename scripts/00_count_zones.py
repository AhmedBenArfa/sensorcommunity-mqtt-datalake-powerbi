"""Compte les emplacements utilisables dans chaque zone candidate (aide au choix de la zone).

Pour chaque zone de `exploration.candidate_zones` :
  1. un seul appel au filtre en direct `box=lat1,lon1,lat2,lon2` (relevés des 5 dernières minutes) ;
  2. réponse brute gardée dans `source/exploration/` (jamais d'appel si le fichier existe) ;
  3. comptage des emplacements extérieurs portant à la fois un capteur de particules
     et un capteur de climat des types retenus.

Deux appels sont toujours espacés d'au moins `live.poll_seconds` (5 minutes) : règle
d'usage du service. Avec cinq zones, compter environ 20 minutes.

Sortie : `quality/comptage_zones.json`. Ce script ne décide rien : la zone est un
point ouvert tranché par Ahmed.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\00_count_zones.py --config config\\config.json
"""

import argparse
import collections
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.api_client import ApiClient  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("count_zones")


def fetch_zone(api, config, zone, cache_dir):
    """Renvoie les relevés en direct d'une zone, depuis le cache ou l'API.

    Entrée : client HTTP, configuration, zone candidate, dossier du cache brut.
    Sortie : (liste des relevés, True si un appel réel a été fait).
    Règle : une réponse déjà en cache n'est jamais redemandée.
    """
    cache = cache_dir / f"filtre_{zone['name'].lower()}.json"
    if cache.is_file():
        LOGGER.info("[%s] réponse en cache : %s", zone["name"], cache)
        return json.loads(cache.read_text(encoding="utf-8")), False
    url = f"{config['http']['live_filter_url']}/box={zone['box']}"
    LOGGER.info("[%s] appel : %s", zone["name"], url)
    readings = api.get_json(url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(readings, ensure_ascii=False), encoding="utf-8")
    return readings, True


def count_locations(readings, pm_types, climate_types):
    """Compte les emplacements d'une réponse du filtre.

    Entrée : relevés bruts, types de particules et de climat retenus.
    Sortie : dictionnaire d'effectifs.
    Règle : un emplacement est retenu s'il est extérieur et porte au moins un
    capteur de chaque famille ; si le champ `indoor` est absent, il est compté
    à part (« inconnu ») au lieu d'être supposé extérieur.
    """
    locations = collections.defaultdict(lambda: {"types": set(), "indoor": set()})
    type_counts = collections.Counter()
    for reading in readings:
        location = reading.get("location", {})
        sensor = reading.get("sensor", {})
        sensor_type = sensor.get("sensor_type", {}).get("name")
        entry = locations[location.get("id")]
        entry["types"].add(sensor_type)
        entry["indoor"].add(location.get("indoor", "absent"))
        type_counts[sensor_type] += 1

    counts = collections.Counter()
    for entry in locations.values():
        has_pm = bool(entry["types"] & set(pm_types))
        has_climate = bool(entry["types"] & set(climate_types))
        indoor_values = entry["indoor"]
        if indoor_values == {0}:
            place = "exterieur"
        elif 1 in indoor_values:
            place = "interieur"
        else:
            place = "inconnu"
        counts[f"emplacements_{place}"] += 1
        if has_pm and has_climate:
            counts[f"particules_et_climat_{place}"] += 1
        elif has_pm:
            counts[f"particules_seules_{place}"] += 1
    return {
        "releves": len(readings),
        "emplacements": len(locations),
        "effectifs": dict(sorted(counts.items())),
        "releves_par_type": dict(type_counts.most_common()),
    }


def main():
    """Point d'entrée : un appel par zone candidate, espacés, puis bilan écrit."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    zones = require(config, "exploration.candidate_zones")
    pm_types = config["sensors"]["pm_types"]
    climate_types = config["sensors"]["climate_types"]
    pause = config["live"]["poll_seconds"]
    cache_dir = config["resolved_paths"]["source"] / "exploration"
    api = ApiClient(config)

    report = {"cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "types_particules": pm_types, "types_climat": climate_types, "zones": {}}
    last_call = None
    for zone in zones:
        cache = cache_dir / f"filtre_{zone['name'].lower()}.json"
        if not cache.is_file() and last_call is not None:
            wait = pause - (time.monotonic() - last_call)
            if wait > 0:
                LOGGER.info("Pause de %.0f s avant l'appel suivant (règle des 5 minutes)", wait)
                time.sleep(wait)
        readings, called = fetch_zone(api, config, zone, cache_dir)
        if called:
            last_call = time.monotonic()
        result = count_locations(readings, pm_types, climate_types)
        result["box"] = zone["box"]
        report["zones"][zone["name"]] = result
        LOGGER.info("[%s] %d relevés, %d emplacements, %s", zone["name"], result["releves"],
                    result["emplacements"], result["effectifs"])

    out = config["resolved_paths"]["quality"] / "comptage_zones.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
