"""Récupère la météo horaire du centre de la zone (Open-Meteo, archive historique).

Étapes :
  1. un appel par année civile de la période (deux pour décembre 2025 à novembre 2026) ;
  2. réponse brute gardée dans `source/meteo/` : l'API n'est jamais rappelée si le
     fichier existe ;
  3. table `work/weather_zone_hour.parquet` : une ligne par heure UTC de la période.

La météo sert de contexte de lecture des alertes, jamais d'entrée d'un détecteur.
Une valeur absente reste absente (aucune interpolation).

Citation : Zippenfenig, P. (2023). Open-Meteo.com Weather API. Zenodo,
doi:10.5281/ZENODO.7970649 — CC BY 4.0, avec la mention Copernicus.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\03_fetch_weather.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.api_client import ApiClient  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("fetch_weather")

OUTPUT_FILE = "weather_zone_hour.parquet"


def year_chunks(start, end):
    """Découpe la période en morceaux d'une année civile au plus.

    Entrée : premier et dernier jour (inclus).
    Sortie : liste de couples (début, fin) inclus.
    """
    chunks, current = [], start
    while current <= end:
        chunk_end = min(date(current.year, 12, 31), end)
        chunks.append((current, chunk_end))
        current = date(current.year + 1, 1, 1)
    return chunks


def fetch_chunk(api, config, center, variables, chunk, meteo_dir):
    """Renvoie la réponse brute d'Open-Meteo pour un morceau, depuis le cache ou l'API.

    Règle : jamais d'appel si le fichier brut existe déjà.
    """
    start, end = chunk
    cache = meteo_dir / f"open_meteo_{start.isoformat()}_{end.isoformat()}.json"
    if cache.is_file():
        LOGGER.info("En cache : %s", cache)
        return json.loads(cache.read_text(encoding="utf-8"))
    latitude, longitude = (value.strip() for value in center.split(","))
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(variables),
        "timeformat": "unixtime",
        "timezone": "GMT",
    }
    LOGGER.info("Appel Open-Meteo du %s au %s", start, end)
    payload = api.get_json(config["http"]["weather_archive_url"], params=params)
    meteo_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def to_frame(payload, variables):
    """Convertit une réponse brute en table horaire.

    Sortie : DataFrame (hour_utc + une colonne par variable).
    Règle : `timeformat=unixtime` donne des secondes UTC, converties explicitement.
    """
    hourly = payload["hourly"]
    frame = pd.DataFrame({"hour_utc": pd.to_datetime(hourly["time"], unit="s", utc=True)})
    for variable in variables:
        frame[variable] = pd.to_numeric(pd.Series(hourly[variable]), errors="raise").astype("float64")
    return frame


def main():
    """Point d'entrée : appels par année, assemblage, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config(args.config)
    center = require(config, "zone.center")
    start = date.fromisoformat(require(config, "period.start"))
    end = date.fromisoformat(require(config, "period.end"))
    variables = config["weather"]["variables"]
    api = ApiClient(config)

    frames = [to_frame(fetch_chunk(api, config, center, variables, chunk, config["resolved_paths"]["meteo"]),
                       variables) for chunk in year_chunks(start, end)]
    weather = pd.concat(frames, ignore_index=True).sort_values("hour_utc").reset_index(drop=True)

    expected = pd.date_range(pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC") + pd.Timedelta(hours=23),
                             freq="h")
    checks = {
        "une_ligne_par_heure": bool(weather["hour_utc"].is_unique),
        "nombre_heures": len(weather) == len(expected),
        "calendrier_complet": bool(weather["hour_utc"].reset_index(drop=True).equals(pd.Series(expected, name="hour_utc"))),
    }
    LOGGER.info("%d heures obtenues, %d attendues", len(weather), len(expected))
    for variable in variables:
        LOGGER.info("Valeurs absentes %-22s %d", variable, int(weather[variable].isna().sum()))
    for name, ok in checks.items():
        LOGGER.info("Contrôle %-20s %s", name, "OK" if ok else "ÉCHEC")
    if not all(checks.values()):
        return 1

    out = config["resolved_paths"]["work"] / OUTPUT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    weather.to_parquet(out, index=False)
    LOGGER.info("Écrit : %s (%d lignes)", out, len(weather))
    return 0


if __name__ == "__main__":
    sys.exit(main())
