"""Lit les observations dans Kafka et alimente le Data Lake par lots.

Abonné à deux topics :
  - `capteurs.horaire` : Bronze (tel que reçu, doublons compris) -> validation (rejets
    motivés) -> Silver (typage, variables, statut, motif, drapeaux ; une seule
    réception par event_id) -> Gold (scores et décisions des deux méthodes, seuils
    figés, `decided_at`) -> ajout des nouvelles heures aux CSV de Power BI :
    `fact_observations_direct.csv` pour le direct, `fact_observations.csv` pour le rejeu
    natif retenu (`export.run_id`), jugées par le modèle retenu (`detection.retained_model`) ;
  - `capteurs.brut` : relevés bruts du direct, Bronze uniquement.

Fonctionne sans intervention après lancement :
  - la boucle lit les messages au fil de l'eau et les garde en mémoire (aucun traitement lourd) ;
  - toutes les `lake.batch_seconds` secondes, un lot est traité, puis la position de lecture
    (offset) est enregistrée dans Kafka ;
  - Ctrl+C : arrêt propre, le dernier lot est écrit et sa position enregistrée, puis un
    bilan est ajouté à results/subscriber_<run_id>.json.

Le subscriber ne lit jamais source/, work/ ni l'API (invariant 10) : il ne connaît que les
messages reçus, le registre (pour reconnaître un emplacement), la configuration et les
modèles figés de `models/`. Sans modèles (pas encore entraînés), Gold est désactivé et
Bronze / Silver continuent normalement.
Groupe de consommateurs à identifiant fixe (`kafka.subscriber_group_id`) : Kafka garde les
messages et la position de lecture du groupe. Pendant une coupure, même brutale, rien
n'est perdu : au redémarrage, la lecture reprend après le dernier lot écrit ; un message
relu est écarté de Silver par son event_id (Bronze le garde, comme tout doublon).

Lancement (Kafka doit déjà tourner : `docker compose up -d`) :
    .\\env\\Scripts\\python.exe scripts\\11_subscriber.py --config config\\config.json
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from confluent_kafka import KafkaException

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import bus, detectors, exports, lake_io  # noqa: E402
from common.config import load_config  # noqa: E402
from common.quality import (  # noqa: E402
    MESSAGE_FIELDS,
    RUN_ID_PATTERN,
    STATUS_OK,
    assess_hours,
    extract_partition,
    parse_message,
    records_to_frame,
)

LOGGER = logging.getLogger("subscriber")

REGISTRY_FILE = "sensors_registry.csv"
SILVER_COLUMNS = MESSAGE_FIELDS + [
    "received_at", "completeness", "pm_ratio", "log_ratio_area", "is_available",
    "flags", "quality_status", "quality_reason",
]
COUNTER_NAMES = ["recus", "rejetes", "doublons", "ecrits_silver", "evaluables", "non_evaluees",
                 "ecrits_gold", "signalees_stat", "signalees_iforest", "ajoutees_csv", "bruts"]


READ_MAX_MESSAGES = 1000
READ_TIMEOUT_SECONDS = 0.5


def subscribe(consumer, config):
    """Abonne le consommateur aux deux topics du projet.

    Règle : groupe à identifiant fixe, position de lecture enregistrée seulement après
    l'écriture d'un lot (voir `common.bus.make_consumer`). Les topics doivent déjà
    exister : un abonnement à un topic absent ne serait revu qu'au rafraîchissement
    suivant des métadonnées, plusieurs minutes plus tard.
    """
    topics = [config["kafka"]["topic_hourly"], config["kafka"]["topic_raw"]]

    def on_assign(consumer, partitions):
        """Journalise les partitions attribuées au subscriber."""
        LOGGER.info("Partitions attribuées : %s", ", ".join(f"{p.topic}[{p.partition}]" for p in partitions))

    consumer.subscribe(topics, on_assign=on_assign)
    LOGGER.info("Abonné à %s (groupe %s)", ", ".join(topics), config["kafka"]["subscriber_group_id"])


def read_messages(consumer, inbox):
    """Lit les messages disponibles (attente courte) et les ajoute à la liste du lot en cours.

    Règle : chaque message garde son heure de lecture UTC et sa position dans Kafka
    (topic, partition, offset), qui iront dans Bronze.
    """
    messages = consumer.consume(num_messages=READ_MAX_MESSAGES, timeout=READ_TIMEOUT_SECONDS)
    received_at = datetime.now(timezone.utc)
    for message in messages:
        if message.error():
            LOGGER.warning("Erreur de lecture Kafka : %s", message.error())
            continue
        inbox.append((message.value() or b"", message.topic(), message.partition(), message.offset(),
                      received_at))


class RunState:
    """Mémoire du subscriber pour un rejeu : event_id déjà vus et compteurs."""

    def __init__(self, lake_root, scenario, run_id):
        """Recharge les event_id déjà présents dans Silver (reprise après arrêt)."""
        self.scenario = scenario
        self.run_id = run_id
        self.silver_dir = lake_io.partition_dir(lake_root, "silver", scenario, run_id)
        self.gold_dir = lake_io.partition_dir(lake_root, "gold", scenario, run_id)
        self.seen = lake_io.read_event_ids(self.silver_dir)
        self.counters = dict.fromkeys(COUNTER_NAMES, 0)
        if self.seen:
            LOGGER.info("Reprise : %d event_id déjà présents dans Silver pour %s/%s",
                        len(self.seen), scenario, run_id)


def get_state(states, lake_root, scenario, run_id):
    """Renvoie la mémoire d'un rejeu, en la créant à la première rencontre."""
    key = (scenario, run_id)
    if key not in states:
        states[key] = RunState(lake_root, scenario, run_id)
    return states[key]


def drain(inbox):
    """Vide la liste des messages lus et renvoie son contenu."""
    messages = inbox[:]
    inbox.clear()
    return messages


def bronze_row(raw, topic, partition, offset, received_at):
    """Ligne Bronze : le message tel que reçu et sa position dans Kafka.

    Règle : un octet non UTF-8 est noté \\xNN au lieu d'être perdu ; topic, partition et
    offset permettent de retrouver le message exact dans Kafka.
    """
    return {"received_at": received_at.isoformat(), "topic": topic, "partition": partition,
            "offset": offset, "raw": raw.decode("utf-8", errors="backslashreplace")}


def raw_run_id(raw, unknown):
    """run_id d'un relevé brut du direct (enveloppe du collecteur), ou `unknown`."""
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return unknown
    run_id = payload.get("run_id") if isinstance(payload, dict) else None
    return run_id if isinstance(run_id, str) and RUN_ID_PATTERN.match(run_id) else unknown


def process_batch(messages, states, context, batch_number):
    """Traite un lot : Bronze, rejets, Silver, Gold.

    Entrée : messages reçus depuis le dernier lot, mémoire des rejeux, contexte
    (racine du lac, canaux, emplacements connus, configuration), numéro du lot.
    Sortie : compteurs du lot.
    Règle : Bronze reçoit tout ; Silver une seule réception par event_id ; un
    message rejeté n'arrête pas le traitement des autres.
    """
    lake_root, config = context["lake_root"], context["config"]
    batch = dict.fromkeys(COUNTER_NAMES, 0)
    hourly_rows, raw_rows, reject_rows, new_records = {}, {}, {}, {}

    for raw, topic, partition, offset, received_at in messages:
        row = bronze_row(raw, topic, partition, offset, received_at)
        if topic == context["topic_raw"]:
            run_id = raw_run_id(raw, lake_io.UNKNOWN)
            raw_rows.setdefault(run_id, []).append(row)
            batch["bruts"] += 1
            get_state(states, lake_root, "direct", run_id).counters["bruts"] += 1
            continue

        scenario, run_id = extract_partition(raw, lake_io.UNKNOWN)
        state = get_state(states, lake_root, scenario, run_id)
        state.counters["recus"] += 1
        batch["recus"] += 1
        hourly_rows.setdefault((scenario, run_id), []).append(row)

        record, reason = parse_message(raw, context["locations"])
        if reason:
            reject_rows.setdefault(run_id, []).append({**row, "reason": reason})
            state.counters["rejetes"] += 1
            batch["rejetes"] += 1
            continue
        if record["event_id"] in state.seen:
            state.counters["doublons"] += 1
            batch["doublons"] += 1
            continue
        state.seen.add(record["event_id"])
        record["received_at"] = received_at
        new_records.setdefault((scenario, run_id), []).append(record)

    for (scenario, run_id), rows in hourly_rows.items():
        lake_io.append_jsonl(lake_io.bronze_hourly_path(lake_root, scenario, run_id), rows)
    for run_id, rows in raw_rows.items():
        lake_io.append_jsonl(lake_io.bronze_raw_path(lake_root, run_id), rows)
    for run_id, rows in reject_rows.items():
        lake_io.append_jsonl(lake_io.rejects_path(lake_root, run_id), rows)

    for (scenario, run_id), records in new_records.items():
        silver = assess_hours(records_to_frame(records), config)[SILVER_COLUMNS]
        state = states[(scenario, run_id)]
        lake_io.write_part(state.silver_dir, silver, batch_number)
        evaluable = int((silver["quality_status"] == STATUS_OK).sum())
        counts = [("ecrits_silver", len(silver)), ("evaluables", evaluable), ("non_evaluees", len(silver) - evaluable)]
        if context["models"]:
            gold = detectors.judge(silver, context["models"], datetime.now(timezone.utc))
            lake_io.write_part(state.gold_dir, gold, batch_number)
            counts += [("ecrits_gold", len(gold)), ("signalees_stat", int(gold["flag_stat"].sum())),
                       ("signalees_iforest", int(gold["flag_iforest"].sum())),
                       ("ajoutees_csv", append_to_export(gold, scenario, run_id, context))]
        for name, value in counts:
            state.counters[name] += value
            batch[name] += value
    return batch


def append_to_export(gold, scenario, run_id, context):
    """Ajoute les heures jugées au CSV de Power BI qui les concerne.

    Règle : direct -> `fact_observations_direct.csv` ; natif du rejeu retenu ->
    `fact_observations.csv` ; injecté ou autre rejeu -> aucun export (invariant 7). Rien
    n'est ajouté tant que le modèle retenu n'est pas fixé. Le script 12 reconstruit ces
    fichiers à l'identique à partir de Gold.
    Sortie : nombre de lignes ajoutées.
    """
    model_name = context["retained_model"]
    if model_name is None:
        return 0
    if scenario == "direct":
        name = exports.DIRECT_FACT_FILE
    elif scenario == "natif" and run_id == context["export_run_id"]:
        name = exports.MAIN_FACT_FILE
    else:
        return 0
    return exports.append_csv(exports.observations(gold, model_name), context["export_dir"] / name)


def write_summaries(states, results_dir, session_start):
    """Ajoute le bilan de cette session au fichier de chaque rejeu rencontré (rien n'est écrasé)."""
    results_dir.mkdir(parents=True, exist_ok=True)
    for (scenario, run_id), state in states.items():
        path = results_dir / f"subscriber_{run_id}.json"
        content = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"sessions": []}
        content["sessions"].append({
            "scenario": scenario,
            "debut_utc": session_start.isoformat(),
            "fin_utc": datetime.now(timezone.utc).isoformat(),
            **state.counters,
            "event_id_distincts_en_silver": len(state.seen),
        })
        path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        LOGGER.info("Bilan %s/%s ajouté à %s", scenario, run_id, path)


def run_batch(messages, states, context, batch_number, label):
    """Traite un lot s'il y a des messages et l'affiche."""
    if not messages:
        return batch_number
    batch_number += 1
    counts = process_batch(messages, states, context, batch_number)
    LOGGER.info("%s %d : %s", label, batch_number, ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return batch_number


def commit_batch(consumer, inbox, states, context, batch_number, label):
    """Écrit le lot en cours dans le Data Lake, puis enregistre la position de lecture.

    Règle : l'ordre compte. La position n'est enregistrée dans Kafka qu'une fois le lot
    écrit : un arrêt entre les deux fait relire le lot, jamais le perdre.
    """
    messages = drain(inbox)
    batch_number = run_batch(messages, states, context, batch_number, label)
    if messages:
        try:
            consumer.commit(asynchronous=False)
        except KafkaException as error:
            # Le lot est déjà écrit : au pire il sera relu, et Silver l'écartera par event_id
            LOGGER.warning("Position de lecture non enregistrée (%s) : le lot sera relu au redémarrage", error)
    return batch_number


def main():
    """Point d'entrée : connexion, boucle des lots, arrêt propre sur Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--duration", type=float,
                        help="Arrêt propre automatique après N secondes (tests) ; sans option : Ctrl+C")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    registry = pd.read_csv(registry_path, dtype={"location_id": "int64"})
    try:
        models = detectors.load_models(config["resolved_paths"]["models"], registry_path)
        LOGGER.info("Gold activé : modèles %s, seuils figés le %s", models["model_version"],
                    models["thresholds"]["cree_le"])
    except FileNotFoundError as error:
        models = None
        LOGGER.warning("Gold désactivé (%s) : Bronze et Silver seulement", error)
    except ValueError as error:
        LOGGER.error("%s", error)
        return 1
    context = {
        "lake_root": config["resolved_paths"]["datalake"],
        "topic_raw": config["kafka"]["topic_raw"],
        "locations": set(registry["location_id"]),
        "config": config,
        "models": models,
        "retained_model": config["detection"]["retained_model"],
        "export_run_id": config["export"]["run_id"],
        "export_dir": config["resolved_paths"]["datalake"] / "gold" / "export",
    }
    if models and context["retained_model"] is None:
        LOGGER.warning("Modèle retenu non fixé (detection.retained_model) : Gold écrit, CSV de Power BI non alimentés")
    batch_seconds = config["lake"]["batch_seconds"]
    inbox, states = [], {}
    session_start = datetime.now(timezone.utc)

    LOGGER.info("Connexion à Kafka %s", config["kafka"]["bootstrap_servers"])
    consumer = bus.make_consumer(config)
    if not bus.broker_reachable(consumer):
        LOGGER.error("Kafka ne répond pas : lancer d'abord `docker compose up -d`")
        consumer.close()
        return 1
    bus.ensure_topics(config)
    subscribe(consumer, config)
    LOGGER.info("En attente de messages ; écriture par lots toutes les %s s ; Ctrl+C pour arrêter", batch_seconds)

    batch_number = 0
    next_batch = time.monotonic() + batch_seconds
    stop_at = time.monotonic() + args.duration if args.duration else None
    try:
        while stop_at is None or time.monotonic() < stop_at:
            read_messages(consumer, inbox)
            if time.monotonic() < next_batch:
                continue
            next_batch += batch_seconds
            batch_number = commit_batch(consumer, inbox, states, context, batch_number, "Lot")
        LOGGER.info("Durée demandée écoulée : arrêt propre")
    except KeyboardInterrupt:
        LOGGER.info("Arrêt demandé : écriture du dernier lot")
    finally:
        commit_batch(consumer, inbox, states, context, batch_number, "Dernier lot")
        consumer.close()
        write_summaries(states, config["resolved_paths"]["results"], session_start)
    return 0


if __name__ == "__main__":
    sys.exit(main())
