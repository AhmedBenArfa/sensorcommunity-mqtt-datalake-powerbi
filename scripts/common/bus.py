"""Échanges avec Kafka : création des topics, producteurs, consommateur.

Toute la configuration vient de la section `kafka` de config.json. Les messages gardent
exactement le contrat de la spécification ; Kafka ajoute seulement une clé de message
(l'emplacement pour le canal horaire, le capteur pour le canal brut), qui envoie toutes les
heures d'un même emplacement dans la même partition, donc dans l'ordre.
"""

import logging

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic

LOGGER = logging.getLogger("bus")

# Délai maximal d'attente d'une réponse de Kafka pour les opérations d'administration
ADMIN_TIMEOUT_SECONDS = 15
MILLISECONDS_PER_HOUR = 3_600_000


def topic_names(config):
    """Les trois topics du projet : horaire, brut, test."""
    kafka = config["kafka"]
    return [kafka["topic_hourly"], kafka["topic_raw"], kafka["topic_test"]]


def ensure_topics(config):
    """Crée les topics du projet s'ils n'existent pas encore (idempotent).

    Règle : la création automatique est coupée sur le broker ; le nombre de partitions et
    la durée de rétention viennent de la configuration, pas des valeurs par défaut.
    Sortie : liste des topics créés par cet appel.
    """
    kafka = config["kafka"]
    admin = AdminClient({"bootstrap.servers": kafka["bootstrap_servers"]})
    existing = set(admin.list_topics(timeout=ADMIN_TIMEOUT_SECONDS).topics)
    retention_ms = str(int(kafka["retention_hours"] * MILLISECONDS_PER_HOUR))
    wanted = [NewTopic(name, num_partitions=kafka["partitions"], replication_factor=1,
                       config={"retention.ms": retention_ms})
              for name in topic_names(config) if name not in existing]
    created = []
    for name, future in (admin.create_topics(wanted).items() if wanted else []):
        try:
            future.result()
            created.append(name)
            LOGGER.info("Topic créé : %s (%d partitions, rétention %s h)", name, kafka["partitions"],
                        kafka["retention_hours"])
        except KafkaException as error:
            if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise
    return created


def make_producer(config, client_id, wait_forever=False):
    """Producteur Kafka fiable.

    Règle : `acks=all` + idempotence = chaque message est écrit une fois par Kafka, même si
    le réseau oblige à le renvoyer (l'équivalent du QoS 1 de MQTT, sans doublon de
    transport). `wait_forever` (collecteur) : un message ne périme jamais dans la file
    locale ; si Kafka est arrêté, il part dès son retour au lieu d'être perdu.
    """
    settings = {"bootstrap.servers": config["kafka"]["bootstrap_servers"], "client.id": client_id,
                "acks": "all", "enable.idempotence": True}
    if wait_forever:
        settings["message.timeout.ms"] = 0
    return Producer(settings)


def make_consumer(config):
    """Consommateur du subscriber, dans un groupe à identifiant fixe.

    Règle : la position de lecture (offset) n'est enregistrée par Kafka qu'après l'écriture
    du lot dans le Data Lake (`enable.auto.commit` coupé). Après un arrêt, même brutal, la
    lecture reprend au premier message non encore écrit : rien n'est perdu ; un message
    relu est écarté de Silver par son event_id. Premier lancement du groupe : lecture
    depuis le début des topics.
    """
    return Consumer({"bootstrap.servers": config["kafka"]["bootstrap_servers"],
                     "group.id": config["kafka"]["subscriber_group_id"],
                     "client.id": config["kafka"]["subscriber_group_id"],
                     "enable.auto.commit": False, "auto.offset.reset": "earliest"})


def broker_reachable(client, timeout=ADMIN_TIMEOUT_SECONDS):
    """Vrai si le broker répond à une demande de métadonnées dans le délai."""
    try:
        client.list_topics(timeout=timeout)
    except KafkaException:
        return False
    return True


class DeliveryReport:
    """Compte les messages confirmés et refusés par Kafka (rappel de livraison)."""

    def __init__(self):
        """Compteurs à zéro."""
        self.confirmed = 0
        self.failed = 0

    def __call__(self, error, message):
        """Rappel appelé par le producteur pour chaque message, une fois son sort connu."""
        if error is None:
            self.confirmed += 1
        else:
            self.failed += 1
            LOGGER.warning("Message refusé par Kafka (%s) : %s", message.topic(), error)


def produce(producer, topic, key, value, report):
    """Dépose un message dans la file du producteur, en attendant si elle est pleine.

    Règle : une file pleine n'est pas une erreur ; on laisse Kafka confirmer des messages
    déjà envoyés puis on réessaie.
    """
    while True:
        try:
            producer.produce(topic, key=key, value=value, on_delivery=report)
            break
        except BufferError:
            producer.poll(0.5)
    producer.poll(0)
