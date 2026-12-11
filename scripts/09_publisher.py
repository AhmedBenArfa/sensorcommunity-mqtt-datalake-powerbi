"""Rejoue l'historique dans Kafka : une heure close d'un emplacement par message.

Le publisher simule le réseau qui annonce, à la fin de chaque heure, l'observation de
chaque emplacement. Il lit la table horaire déjà préparée, la trie par `hour_utc` puis
`location_id`, et publie chaque ligne sur `kafka.topic_hourly`, à la cadence demandée,
avec l'emplacement pour clé de message (toutes les heures d'un emplacement dans la même
partition, donc dans l'ordre). Chaque message est confirmé par Kafka (`acks=all`). Il ne
publie que les champs du contrat de message : aucune variable dérivée, aucun statut de
qualité, aucun indicateur d'injection.

Lancement (Kafka, `docker compose up -d`, et le subscriber doivent déjà tourner) :
    .\\env\\Scripts\\python.exe scripts\\09_publisher.py --config config\\config.json --scenario natif --run-id natif_v1

Options de test : --duplicate-every N (republie un message sur N à l'identique),
--send-invalid (envoie des messages invalides au début du rejeu).
"""

import argparse
import json
import logging
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import bus  # noqa: E402
from common.config import load_config  # noqa: E402
from common.quality import (  # noqa: E402
    MESSAGE_FIELDS,
    RUN_ID_PATTERN,
    SCENARIOS,
    format_hour,
    make_event_id,
)

LOGGER = logging.getLogger("publisher")
DEFAULT_INPUT = "observations_split.parquet"
PUBLISH_TIMEOUT_SECONDS = 60
PROGRESS_EVERY = 20_000


def parse_args():
    """Lit les arguments de la ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--run-id", required=True, help="Identifiant du rejeu (lettres, chiffres, - et _)")
    parser.add_argument("--input", help=f"Table à rejouer (défaut : work/{DEFAULT_INPUT})")
    parser.add_argument("--from-date", help="Premier jour UTC rejoué, AAAA-MM-JJ (inclus)")
    parser.add_argument("--to-date", help="Dernier jour UTC rejoué, AAAA-MM-JJ (inclus)")
    parser.add_argument("--limit", type=int, help="Nombre maximal d'observations publiées")
    parser.add_argument("--rate", type=float, help="Messages par seconde (défaut : replay.rate_per_second)")
    parser.add_argument("--duplicate-every", type=int, help="Republier un message sur N (test de doublon)")
    parser.add_argument("--send-invalid", action="store_true", help="Envoyer des messages invalides (test de rejet)")
    return parser.parse_args()


def select_hours(table, from_date, to_date, limit):
    """Trie et filtre les observations à rejouer.

    Sortie : DataFrame trié par hour_utc puis location_id (l'ordre réel des heures).
    """
    ordered = table.sort_values(["hour_utc", "location_id"])
    day = ordered["hour_utc"].dt.tz_convert("UTC").dt.normalize()
    if from_date:
        ordered = ordered[day >= pd.Timestamp(from_date, tz="UTC")]
        day = day[ordered.index]
    if to_date:
        ordered = ordered[day <= pd.Timestamp(to_date, tz="UTC")]
    if limit is not None:
        ordered = ordered.head(limit)
    return ordered.reset_index(drop=True)


def _json_number(value):
    """Convertit une valeur pandas en nombre JSON ; une valeur vide devient null (jamais NaN)."""
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value.item() if hasattr(value, "item") else value


def build_message(row, run_id, scenario):
    """Construit le message d'une observation horaire selon le contrat.

    Règle : published_at = heure réelle d'émission en UTC, distincte de l'heure
    historique observée (`hour_utc`).
    """
    hour_text = format_hour(row["hour_utc"])
    message = {
        "event_id": make_event_id(run_id, int(row["location_id"]), hour_text),
        "run_id": run_id,
        "scenario": scenario,
        "location_id": int(row["location_id"]),
        "hour_utc": hour_text,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    for field in MESSAGE_FIELDS:
        if field not in message:
            message[field] = _json_number(row[field])
    return {field: message[field] for field in MESSAGE_FIELDS}


def invalid_messages(run_id, scenario, location_id):
    """Messages volontairement invalides pour tester les rejets.

    Entrée : run_id, scénario, un emplacement réel du rejeu.
    Sortie : liste de (description, charge utile en bytes).
    Règle : le message « mesure en texte » porte un emplacement réel, pour que le rejet
    vienne bien de la mesure et non de l'emplacement.
    """
    hour = "2026-01-01T00:00:00Z"
    return [
        ("texte non JSON", b"ceci n'est pas un message JSON"),
        ("location_id absent", json.dumps({"event_id": f"{run_id}:x:{hour}", "run_id": run_id,
                                           "scenario": scenario, "hour_utc": hour, "n_readings": 1,
                                           "area_n_sensors": 1}).encode("utf-8")),
        ("mesure en texte", json.dumps({"event_id": make_event_id(run_id, location_id, hour),
                                        "run_id": run_id, "scenario": scenario,
                                        "location_id": location_id, "hour_utc": hour,
                                        "n_readings": 1, "area_n_sensors": 1,
                                        "pm25_median": "beaucoup"}).encode("utf-8")),
    ]


def connect(config):
    """Vérifie que Kafka répond, crée les topics au besoin et renvoie le producteur.

    Sortie : producteur, ou None si Kafka ne répond pas.
    """
    LOGGER.info("Connexion à Kafka %s", config["kafka"]["bootstrap_servers"])
    producer = bus.make_producer(config, config["kafka"]["publisher_client_id"])
    if not bus.broker_reachable(producer):
        LOGGER.error("Kafka ne répond pas : lancer d'abord `docker compose up -d`")
        return None
    bus.ensure_topics(config)
    return producer


def append_summary(path, summary):
    """Ajoute le résumé de cette exécution au fichier du rejeu (rien n'est écrasé)."""
    content = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"lots": []}
    content["lots"].append(summary)
    content["total_observations_emises"] = sum(lot["observations_emises"] for lot in content["lots"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    """Point d'entrée : sélection, connexion, publication cadencée, résumé."""
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    if not RUN_ID_PATTERN.match(args.run_id):
        LOGGER.error("run_id invalide : lettres, chiffres, - et _ uniquement (64 caractères au plus)")
        return 1
    rate = args.rate if args.rate is not None else config["replay"]["rate_per_second"]
    if rate <= 0:
        LOGGER.error("La cadence doit être strictement positive")
        return 1

    input_path = Path(args.input) if args.input else config["resolved_paths"]["work"] / DEFAULT_INPUT
    LOGGER.info("Lecture de %s", input_path)
    hours = select_hours(pd.read_parquet(input_path), args.from_date, args.to_date, args.limit)
    if hours.empty:
        LOGGER.error("Aucune observation à publier avec ces filtres")
        return 1
    LOGGER.info("%d observations à publier, scénario %s, run_id %s, %.1f messages/s",
                len(hours), args.scenario, args.run_id, rate)

    topic = config["kafka"]["topic_hourly"]
    producer = connect(config)
    if producer is None:
        return 1
    report = bus.DeliveryReport()
    sent, duplicates, invalid = 0, 0, 0
    started_at = datetime.now(timezone.utc)
    clock_start = time.monotonic()

    if args.send_invalid:
        for description, payload in invalid_messages(args.run_id, args.scenario,
                                                     int(hours["location_id"].iloc[0])):
            bus.produce(producer, topic, None, payload, report)
            sent += 1
            invalid += 1
            LOGGER.info("Message invalide envoyé : %s", description)

    for position, row in enumerate(hours.to_dict("records")):
        # Cadence : l'observation n° k part au plus tôt k / rate secondes après le début
        wait = clock_start + position / rate - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        payload = json.dumps(build_message(row, args.run_id, args.scenario), ensure_ascii=False,
                             allow_nan=False).encode("utf-8")
        key = str(int(row["location_id"])).encode("utf-8")
        bus.produce(producer, topic, key, payload, report)
        sent += 1
        if args.duplicate_every and (position + 1) % args.duplicate_every == 0:
            # Doublon applicatif : exactement le même message, même event_id, envoyé deux fois
            bus.produce(producer, topic, key, payload, report)
            sent += 1
            duplicates += 1
        if (position + 1) % PROGRESS_EVERY == 0:
            LOGGER.info("%d observations publiées", position + 1)

    LOGGER.info("Attente de la confirmation de Kafka pour %d messages", sent)
    producer.flush(PUBLISH_TIMEOUT_SECONDS)
    confirmed = report.confirmed
    duration = time.monotonic() - clock_start

    summary = {
        "run_id": args.run_id,
        "scenario": args.scenario,
        "entree": str(input_path),
        "filtres": {"from_date": args.from_date, "to_date": args.to_date, "limit": args.limit},
        "cadence_demandee": rate,
        "observations_emises": int(len(hours)),
        "doublons_emis": duplicates,
        "invalides_emis": invalid,
        "messages_emis": int(len(hours)) + duplicates + invalid,
        "messages_confirmes_par_kafka": int(confirmed),
        "messages_refuses_par_kafka": int(report.failed),
        "premiere_heure_historique": format_hour(hours["hour_utc"].min()),
        "derniere_heure_historique": format_hour(hours["hour_utc"].max()),
        "debut_utc": started_at.isoformat(),
        "fin_utc": datetime.now(timezone.utc).isoformat(),
        "duree_secondes": round(duration, 3),
        "cadence_observee": round(sent / duration, 1) if duration > 0 else None,
    }
    summary_path = config["resolved_paths"]["results"] / f"publisher_{args.run_id}.json"
    append_summary(summary_path, summary)
    LOGGER.info("Émis : %d observations, %d doublons, %d invalides ; confirmés : %d/%d en %.1f s",
                summary["observations_emises"], duplicates, invalid, confirmed, sent, duration)
    LOGGER.info("Résumé ajouté à %s", summary_path)
    return 0 if confirmed == sent else 1


if __name__ == "__main__":
    sys.exit(main())
