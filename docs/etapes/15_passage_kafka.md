# Étape 15 — Passage de MQTT à Kafka

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-11*

## Pourquoi

Le projet Olist transporte ses messages avec MQTT (Mosquitto). Pour que ce second projet s'en
distingue, à la demande du professeur, les messages passent désormais par **Apache Kafka**.
Décision d'Ahmed : Kafka **remplace** Mosquitto (pas de pont MQTT → Kafka) et tourne **dans
Docker**.

Ce qui ne change pas : le contrat des messages (mêmes champs, même `event_id`), le Data Lake
Bronze / Silver / Gold, les modèles, les seuils, les exports et le rapport. Seul le transport
change.

## Ce que Kafka apporte, en clair

| Besoin | Avec Mosquitto | Avec Kafka |
| --- | --- | --- |
| Garder les messages si le subscriber est arrêté | En mémoire du broker, 1 000 au plus par défaut, perdus si le broker redémarre | **Sur disque**, 30 jours (`kafka.retention_hours`), redémarrage de Kafka compris |
| Reprendre après une coupure | Session persistante MQTT | **Position de lecture** (offset) du groupe `subscriber_capteurs`, enregistrée **après** l'écriture de chaque lot |
| Ordre des messages | Ordre d'arrivée | Les heures d'un même emplacement vont dans la même **partition** (clé de message = emplacement) : elles restent dans l'ordre |
| Confirmation d'envoi | QoS 1 | `acks=all` + producteur **idempotent** : un message renvoyé par le réseau n'est écrit qu'une fois |
| Relire l'historique | Impossible | Possible tant que la rétention le permet (un nouveau lecteur peut tout relire) |

Le subscriber enregistre sa position de lecture **seulement après** avoir écrit le lot dans
Bronze, Silver et Gold. Un arrêt, même brutal, fait donc **relire** les derniers messages, jamais
les perdre ; un message relu est écarté de Silver par son `event_id`, comme tout doublon.

## Mise en place

| Élément | Choix |
| --- | --- |
| Broker | Image officielle `apache/kafka:4.3.1`, un nœud en mode KRaft (sans ZooKeeper), `docker-compose.yml` |
| Adresse | `127.0.0.1:9092` : rien n'est exposé hors du poste ; aucun conflit avec Olist (Mosquitto 1884) ni avec le service Windows (1883) |
| Stockage | Volume Docker `kafka_capteurs_data` : arrêt et redémarrage sans perte |
| Topics | `capteurs.horaire`, `capteurs.brut`, `capteurs.test` (le `/` n'est pas permis dans un nom de topic Kafka) ; essai : `capteurs_essai.*` |
| Partitions, rétention | 3 par topic, 720 h ; créés par les scripts (`common/bus.py`), la création automatique est coupée sur le broker |
| Clés de message | Emplacement pour `capteurs.horaire`, capteur pour `capteurs.brut` |
| Client Python | `confluent-kafka` 2.16.2 (remplace `paho-mqtt`) |
| Configuration | Section `kafka` de `config.json` (remplace la section `mqtt`) |
| Bronze | Chaque ligne garde `topic`, `partition` et `offset` du message (à la place du QoS) |

Commandes : voir `docs/guide_terminaux.md`.

```powershell
docker compose up -d       # démarrer Kafka
docker compose stop        # l'arrêter, messages conservés
```

## Vérifications (essai de décembre 2025, configuration d'essai isolée)

| Essai | Résultat |
| --- | --- |
| Rejeu complet avec 69 doublons et 3 messages invalides, subscriber lancé **après** le publisher | 70 008 messages confirmés par Kafka puis lus : 3 rejets, 69 doublons écartés, 69 936 lignes en Silver et en Gold |
| Comparaison avec le rejeu fait à travers Mosquitto | Mêmes 69 936 lignes ; **aucun écart** sur 13 colonnes (mesures, médiane de zone, statut et motif de qualité, scores et décisions des deux méthodes) ; idem pour les rejeux à 500 et 2 000 msg/s |
| Coupure brutale : subscriber arrêté de force pendant un rejeu de 20 000 messages | 6 126 lignes écrites avant l'arrêt ; à la relance, reprise après le dernier lot écrit : 13 874 lignes de plus, **20 000 / 20 000**, aucun doublon en Silver |
| Direct | Collecteur et subscriber MQTT arrêtés juste après un appel à l'API (01:18 UTC), relancés sur Kafka avec le même `run_id` : appel suivant à 01:23 UTC (intervalle de 5 minutes respecté), 404 relevés bruts lus par le subscriber, retard de lecture nul |

Mesures du rejeu (`15_measure_pipeline.py`), comparées à Mosquitto :

| | Mosquitto, 500 msg/s | Kafka, 500 msg/s | Kafka, 2 000 msg/s |
| --- | --- | --- | --- |
| Messages Bronze / Silver / Gold | 69 936 / 69 936 / 69 936 | 69 936 / 69 936 / 69 936 | 69 936 / 69 936 / 69 936 |
| Latence de décision, médiane | 2,6 s | 2,6 s | 2,9 s |
| Latence de décision, 95e centile | 4,9 s | 4,9 s | 5,1 s |
| Transport, médiane | < 0,01 s | 0,26 s | 0,26 s |
| Débit de bout en bout | 485 msg/s | 500 msg/s | 1 783 msg/s |

Lecture : la latence reste dominée par l'écriture par lots de 5 s. Le transport Kafka mesuré
(0,26 s en médiane) est surtout l'attente de lecture par paquets : le subscriber demande jusqu'à
1 000 messages et attend au plus 0,5 s. C'est sans effet sur la latence totale.

## Difficultés

- Un subscriber abonné **avant** la création des topics ne voyait rien : Kafka ne lui signale les
  nouveaux topics qu'au rafraîchissement suivant de ses informations, plusieurs minutes plus
  tard. Les topics sont maintenant créés avant l'abonnement.
- Après un arrêt brutal, Kafka attend l'expiration de la session de l'ancien lecteur avant de
  confier les partitions au nouveau : environ 20 secondes constatées avant la reprise.
- Le bilan de session du subscriber MQTT n'a pas été écrit à la bascule (arrêt forcé) ; ses
  données, elles, étaient déjà écrites.

## Limite

Un seul nœud Kafka : pas de copie des messages sur une autre machine. Le Data Lake (Bronze)
reste la trace de référence ; Kafka sert au transport et à la reprise.
