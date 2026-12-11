"""Collecte en direct : interroge l'API toutes les 5 minutes et publie dans Kafka.

À chaque cycle (`live.poll_seconds`, jamais moins de 300 s) :
  1. un seul appel au filtre de zone `box=...` (relevés des 5 dernières minutes) ;
  2. garder les relevés des capteurs du registre ; écarter ceux déjà vus (identifiant
     du relevé) ;
  3. publier chaque nouveau relevé tel quel sur `kafka.topic_raw`, enveloppé avec
     `run_id` et `published_at` (clé de message : le capteur) ;
  4. l'ajouter au tampon de son heure.
À la fin de chaque heure + `live.close_grace_minutes` : calculer l'observation horaire de
CHAQUE emplacement du registre (y compris `n_readings = 0`) avec les mêmes fonctions que
le script 04, la médiane de zone, puis publier sur `kafka.topic_hourly` avec
`scenario = direct` (clé de message : l'emplacement, comme le rejeu).

État persistant dans `work/collector_state/<run_id>/` (relevés vus, tampons, heures
publiées) : un redémarrage ne perd ni ne double une heure. La première heure publiée est
la première heure complète après le démarrage de la collecte.
API indisponible : on journalise et on attend le cycle suivant, jamais de rafale.
Le collecteur n'écrit jamais dans le Data Lake : seul le subscriber le fait.

Lancement (Kafka, `docker compose up -d`, et subscriber déjà lancés) :
    .\\env\\Scripts\\python.exe scripts\\10_collector_live.py --config config\\config.json --run-id direct_v1
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import bus, features, quality  # noqa: E402
from common.api_client import ApiClient  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("collector_live")

REGISTRY_FILE = "sensors_registry.csv"
API_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
PUBLISH_TIMEOUT_SECONDS = 60
# Les relevés vus sont oubliés après ce délai : le filtre ne renvoie que 5 minutes
SEEN_RETENTION = timedelta(hours=3)
# Un appel manqué (API indisponible) est toléré dans une heure ; au-delà, l'heure n'est pas couverte
MISSED_POLLS_TOLERATED = 1


class CollectorState:
    """État persistant du collecteur : relevés vus, tampons horaires, heures publiées."""

    def __init__(self, state_dir):
        """Relit l'état d'une exécution précédente, s'il existe (reprise sans perte)."""
        self.dir = state_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "state.json"
        content = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
        self.started_at = content.get("started_at") or datetime.now(timezone.utc).isoformat()
        self.seen = content.get("seen", {})            # identifiant du relevé -> horodatage
        self.published = set(content.get("published_hours", []))
        self.not_covered = set(content.get("hours_not_covered", []))  # collecteur arrêté
        self.polls = content.get("polls", [])

    def buffer_path(self, hour_text):
        """Fichier tampon des relevés d'une heure."""
        return self.dir / f"buffer_{hour_text.replace(':', '')}.jsonl"

    def add_to_buffer(self, hour_text, readings):
        """Ajoute des relevés au tampon de leur heure (mode ajout, écrit aussitôt)."""
        with self.buffer_path(hour_text).open("a", encoding="utf-8") as handle:
            for reading in readings:
                handle.write(json.dumps(reading, ensure_ascii=False) + "\n")

    def read_buffer(self, hour_text):
        """Relit tous les relevés tamponnés d'une heure."""
        path = self.buffer_path(hour_text)
        if not path.is_file():
            return []
        with path.open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def buffered_hours(self):
        """Heures qui ont un tampon sur le disque."""
        hours = []
        for path in self.dir.glob("buffer_*.jsonl"):
            stamp = path.stem.removeprefix("buffer_")
            hours.append(datetime.strptime(stamp, "%Y-%m-%dT%H0000Z").replace(tzinfo=timezone.utc))
        return sorted(hours)

    def save(self):
        """Écrit l'état sur le disque (fichier temporaire puis renommage)."""
        limit = (datetime.now(timezone.utc) - SEEN_RETENTION).isoformat()
        self.seen = {key: stamp for key, stamp in self.seen.items() if stamp >= limit}
        content = {"started_at": self.started_at, "seen": self.seen,
                   "published_hours": sorted(self.published),
                   "hours_not_covered": sorted(self.not_covered), "polls": self.polls[-500:]}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.path)


def api_timestamp(text):
    """Convertit l'horodatage de l'API (UTC, vérifié) en datetime UTC."""
    return datetime.strptime(text, API_TIME_FORMAT).replace(tzinfo=timezone.utc)


def keep_new_readings(readings, sensor_ids, state):
    """Garde les relevés des capteurs du registre jamais vus.

    Sortie : liste des nouveaux relevés.
    Règle : le filtre renvoie 5 minutes de relevés et deux appels se recouvrent :
    l'identifiant du relevé évite de compter deux fois la même mesure.
    """
    new = []
    for reading in readings:
        if int(reading["sensor"]["id"]) not in sensor_ids:
            continue
        key = str(reading["id"])
        if key in state.seen:
            continue
        state.seen[key] = api_timestamp(reading["timestamp"]).isoformat()
        new.append(reading)
    return new


def readings_frame(readings, value_types):
    """Met des relevés de l'API au même format que l'archive.

    Entrée : relevés bruts de l'API, correspondance `value_type` -> nom commun.
    Sortie : DataFrame (sensor_id, timestamp UTC, mesures en nombres).
    Règle : valeurs en texte converties explicitement ; une valeur illisible devient vide.
    """
    rows = []
    for reading in readings:
        row = {"sensor_id": int(reading["sensor"]["id"]), "timestamp": api_timestamp(reading["timestamp"])}
        for item in reading.get("sensordatavalues", []):
            if item.get("value_type") in value_types:
                row[value_types[item["value_type"]]] = pd.to_numeric(item.get("value"), errors="coerce")
        rows.append(row)
    frame = pd.DataFrame(rows, columns=["sensor_id", "timestamp", *value_types.values()])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    for column in value_types.values():
        frame[column] = frame[column].astype("float64")
    return frame


def hourly_observations(registry, hour, readings, config):
    """Observation horaire de chaque emplacement du registre pour une heure close.

    Entrée : registre, début de l'heure (UTC), relevés tamponnés de l'heure, configuration.
    Sortie : DataFrame avec les champs mesurés du contrat de message.
    Règle : mêmes fonctions que le script 04 (agrégation par capteur, calendrier,
    jointures, éligibilité de base, médiane de zone) : une heure du direct a exactement
    les mêmes colonnes et le même calcul qu'une heure rejouée (invariant 13).
    """
    pm_ids = set(registry["pm_sensor_id"])
    climate_ids = set(registry["climate_sensor_id"])
    pm_readings = [r for r in readings if int(r["sensor"]["id"]) in pm_ids]
    climate_readings = [r for r in readings if int(r["sensor"]["id"]) in climate_ids]
    pm_hours = features.aggregate_sensor_hours(readings_frame(pm_readings, features.PM_COLUMNS),
                                               list(features.PM_COLUMNS.values()))
    climate_hours = features.aggregate_sensor_hours(readings_frame(climate_readings, features.CLIMATE_COLUMNS),
                                                    list(features.CLIMATE_COLUMNS.values()))
    hour_index = pd.DatetimeIndex([pd.Timestamp(hour)])
    calendar = features.location_calendar(registry["location_id"], hour_index)
    table, _, _ = features.join_location_hours(calendar, registry, pm_hours, climate_hours)
    base = quality.base_reason(table, require(config, "aggregation.min_readings"),
                               require(config, "quality.pm_min"), require(config, "quality.pm_max"))
    table["base_eligible"] = base == ""
    zone = features.area_median(table)
    return table.merge(zone, on="hour_utc", how="left", validate="many_to_one")


def build_hourly_message(row, run_id):
    """Message du canal horaire pour une observation du direct (même contrat que le rejeu)."""
    hour_text = quality.format_hour(row["hour_utc"])
    message = {"event_id": quality.make_event_id(run_id, int(row["location_id"]), hour_text),
               "run_id": run_id, "scenario": "direct", "location_id": int(row["location_id"]),
               "hour_utc": hour_text, "published_at": datetime.now(timezone.utc).isoformat()}
    for field in quality.MESSAGE_FIELDS:
        if field not in message:
            value = row[field]
            message[field] = None if pd.isna(value) else (value.item() if hasattr(value, "item") else value)
    return {field: message[field] for field in quality.MESSAGE_FIELDS}


def publish_all(producer, topic, messages, require_connection):
    """Publie des messages et attend la confirmation de Kafka.

    Entrée : producteur, topic, liste de (clé, message), et s'il faut un broker joignable
    pour publier.
    Sortie : True si tous sont confirmés.
    Règle : si Kafka est arrêté, le collecteur ne s'arrête pas. Les relevés bruts restent
    dans la file du producteur, sans date de péremption, et partent au retour de Kafka
    (`require_connection` faux) ; une heure close n'est publiée que Kafka joignable,
    sinon elle est réessayée au cycle suivant. Si une heure est malgré tout envoyée deux
    fois, Silver écarte la seconde par son event_id.
    """
    if require_connection and not bus.broker_reachable(producer):
        LOGGER.warning("Kafka injoignable : publication sur %s reportée au cycle suivant", topic)
        return False
    report = bus.DeliveryReport()
    for key, payload in messages:
        bus.produce(producer, topic, key, payload, report)
    producer.flush(PUBLISH_TIMEOUT_SECONDS)
    if report.confirmed < len(messages):
        LOGGER.warning("Kafka injoignable : %d messages sur %d en attente, envoyés à son retour",
                       len(messages) - report.confirmed, len(messages))
    return report.confirmed == len(messages)


def poll_once(api, url, registry_sensors, state, producer, config, run_id):
    """Un cycle de collecte : appel, tri, publication brute, mise en tampon.

    Sortie : nombre de nouveaux relevés.
    Règle : API indisponible ou réponse invalide -> journal et attente du cycle suivant.
    """
    try:
        readings = api.get_json(url)
    except (requests.RequestException, ValueError, FileNotFoundError) as error:
        LOGGER.warning("API indisponible ou réponse invalide (%s) : attente du cycle suivant", error)
        state.polls.append({"at": datetime.now(timezone.utc).isoformat(), "ok": False})
        return 0
    new = keep_new_readings(readings, registry_sensors, state)
    published_at = datetime.now(timezone.utc).isoformat()
    messages = [(str(r["sensor"]["id"]).encode("utf-8"),
                 json.dumps({"run_id": run_id, "published_at": published_at, "reading": r},
                            ensure_ascii=False).encode("utf-8")) for r in new]
    if messages and not publish_all(producer, config["kafka"]["topic_raw"], messages, require_connection=False):
        LOGGER.warning("Relevés bruts non tous confirmés par Kafka")
    by_hour = {}
    for reading in new:
        hour = quality.format_hour(api_timestamp(reading["timestamp"]).replace(minute=0, second=0))
        by_hour.setdefault(hour, []).append(reading)
    for hour, items in by_hour.items():
        state.add_to_buffer(hour, items)
    state.polls.append({"at": published_at, "ok": True, "recus": len(readings), "nouveaux": len(new)})
    LOGGER.info("Cycle : %d relevés reçus, %d nouveaux du registre publiés sur %s",
                len(readings), len(new), config["kafka"]["topic_raw"])
    return len(new)


def hour_covered(polls, hour, poll_seconds):
    """Vrai si les appels réussis du collecteur couvrent toute l'heure.

    Entrée : appels enregistrés dans l'état, début de l'heure (UTC), intervalle des appels.
    Règle : un appel renvoie les 5 dernières minutes ; l'heure est couverte si un appel
    réussi tombe dans son début, un autre après sa fin, et si deux appels réussis ne sont
    jamais séparés de plus de `MISSED_POLLS_TOLERATED` + 1 intervalles. Sans cette règle,
    une heure où le collecteur était arrêté serait publiée comme si tous les capteurs
    s'étaient tus : une fausse heure silencieuse.
    """
    max_gap = timedelta(seconds=(MISSED_POLLS_TOLERATED + 1) * poll_seconds)
    end = hour + timedelta(hours=1)
    times = sorted(datetime.fromisoformat(item["at"]) for item in polls if item.get("ok"))
    window = [t for t in times if hour <= t <= end + max_gap]
    if not window or window[0] > hour + max_gap or window[-1] < end:
        return False
    return all(later - earlier <= max_gap for earlier, later in zip(window, window[1:]))


def close_hours(registry, state, producer, config, run_id, now):
    """Publie les heures closes depuis plus de `close_grace_minutes`.

    Règle : une heure est publiée une seule fois (liste persistante) ; l'heure en cours
    au démarrage est partielle et n'est pas publiée ; une heure que le collecteur n'a pas
    couverte (arrêt, redémarrage du poste) n'est jamais publiée, elle est notée à part.
    """
    grace = timedelta(minutes=config["live"]["close_grace_minutes"])
    started = datetime.fromisoformat(state.started_at)
    first_full_hour = started.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    last_closable = (now - grace).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    hour = first_full_hour
    while hour <= last_closable:
        hour_text = quality.format_hour(hour)
        if hour_text not in state.published and hour_text not in state.not_covered                 and not hour_covered(state.polls, hour, config["live"]["poll_seconds"]):
            state.not_covered.add(hour_text)
            state.buffer_path(hour_text).unlink(missing_ok=True)
            LOGGER.warning("Heure %s non couverte par la collecte (collecteur arrêté) : non publiée", hour_text)
        elif hour_text not in state.published and hour_text not in state.not_covered:
            table = hourly_observations(registry, hour, state.read_buffer(hour_text), config)
            messages = [(str(int(row["location_id"])).encode("utf-8"),
                         json.dumps(build_hourly_message(row, run_id), ensure_ascii=False,
                                    allow_nan=False).encode("utf-8")) for row in table.to_dict("records")]
            if publish_all(producer, config["kafka"]["topic_hourly"], messages, require_connection=True):
                state.published.add(hour_text)
                state.save()
                state.buffer_path(hour_text).unlink(missing_ok=True)
                LOGGER.info("Heure %s publiée : %d emplacements, %d avec relevés", hour_text,
                            len(table), int((table["n_readings"] > 0).sum()))
            else:
                LOGGER.warning("Heure %s non confirmée par Kafka : nouvel essai au cycle suivant", hour_text)
        hour += timedelta(hours=1)
    # Tampons d'heures antérieures au démarrage (partielles) : retirés, jamais publiés
    for old in state.buffered_hours():
        if old < first_full_hour:
            state.buffer_path(quality.format_hour(old)).unlink(missing_ok=True)


def seconds_before_first_poll(state, poll_seconds, now):
    """Attente nécessaire avant le premier appel après un redémarrage.

    Entrée : état persistant, intervalle minimal entre deux appels, instant présent.
    Sortie : secondes à attendre (0 si le dernier appel date de plus d'un intervalle).
    Règle : au plus un appel toutes les `poll_seconds`, redémarrage compris (respect du
    service) ; le dernier appel connu est celui de l'état sauvegardé.
    """
    if not state.polls:
        return 0.0
    last_call = datetime.fromisoformat(state.polls[-1]["at"])
    return max(0.0, poll_seconds - (now - last_call).total_seconds())


def main():
    """Point d'entrée : boucle de collecte cadencée, arrêt propre sur Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--run-id", required=True, help="Identifiant de la collecte (ex. direct_v1)")
    parser.add_argument("--cycles", type=int, help="Arrêt après N cycles (tests) ; sans option : Ctrl+C")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    if not quality.RUN_ID_PATTERN.match(args.run_id):
        LOGGER.error("run_id invalide : lettres, chiffres, - et _ uniquement")
        return 1
    for key in ("aggregation.min_readings", "quality.pm_min", "quality.pm_max"):
        require(config, key)

    registry = pd.read_csv(config["resolved_paths"]["registry"] / REGISTRY_FILE,
                           dtype={"location_id": "int64", "pm_sensor_id": "int64", "climate_sensor_id": "int64"})
    sensors = set(registry["pm_sensor_id"]) | set(registry["climate_sensor_id"])
    url = f"{config['http']['live_filter_url']}/box={require(config, 'zone.box')}"
    state = CollectorState(config["resolved_paths"]["work"] / "collector_state" / args.run_id)
    LOGGER.info("Collecte %s démarrée le %s ; %d heures déjà publiées", args.run_id, state.started_at,
                len(state.published))

    producer = bus.make_producer(config, config["kafka"]["collector_client_id"], wait_forever=True)
    if bus.broker_reachable(producer):
        bus.ensure_topics(config)
    else:
        LOGGER.warning("Kafka ne répond pas : la collecte démarre quand même, les messages attendront son retour")
    api = ApiClient(config)
    poll_seconds = config["live"]["poll_seconds"]
    cycles = 0
    try:
        wait = seconds_before_first_poll(state, poll_seconds, datetime.now(timezone.utc))
        if wait > 0:
            LOGGER.info("Dernier appel il y a moins de %d s : premier appel dans %.0f s", poll_seconds, wait)
            time.sleep(wait)
        while args.cycles is None or cycles < args.cycles:
            cycle_start = time.monotonic()
            poll_once(api, url, sensors, state, producer, config, args.run_id)
            close_hours(registry, state, producer, config, args.run_id, datetime.now(timezone.utc))
            state.save()
            cycles += 1
            if args.cycles is not None and cycles >= args.cycles:
                break
            time.sleep(max(0.0, poll_seconds - (time.monotonic() - cycle_start)))
    except KeyboardInterrupt:
        LOGGER.info("Arrêt demandé")
    finally:
        state.save()
        remaining = producer.flush(PUBLISH_TIMEOUT_SECONDS)
        if remaining:
            LOGGER.warning("%d messages non confirmés par Kafka à l'arrêt", remaining)
        LOGGER.info("État sauvegardé dans %s", state.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
