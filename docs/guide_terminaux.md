# Guide pratique — Lancer Kafka et tester le flux

*Projet « Réseau de capteurs de qualité de l'air en direct » · Kafka sur le port 9092*

Depuis le 2026-12-11, les messages passent par **Apache Kafka** (un nœud, dans Docker) au lieu de
Mosquitto. Les messages eux-mêmes n'ont pas changé ; seuls le transport et les noms de canaux
changent (voir `docs/etapes/15_passage_kafka.md`).

## Cohabitation avec Olist

Olist garde son broker Mosquitto sur le port 1884 ; le service Mosquitto de Windows garde le 1883.
Ce projet n'utilise plus aucun port MQTT : Kafka écoute sur **127.0.0.1:9092**, rien n'est exposé
hors du poste. Les deux projets tournent en même temps sans se gêner.

| | Olist | Ce projet |
| --- | --- | --- |
| Transport | Mosquitto, port 1884 | Kafka (Docker), port 9092 |
| Canaux | `business/livraisons`, `business/test` | `capteurs.horaire`, `capteurs.brut`, `capteurs.test` |
| Lecteur | `subscriber_livraisons` | groupe `subscriber_capteurs` |

## Tout démarrer (aussi après un redémarrage du PC)

Après un redémarrage, rien ne repart seul : Docker Desktop ne démarre qu'à l'ouverture de
session, et le subscriber, le collecteur et le téléchargement doivent être relancés. Les
commandes ci-dessous se tapent dans PowerShell ; chaque `Start-Process` ouvre une fenêtre à part,
qui reste ouverte.

**1. Docker Desktop**, puis attendre qu'il réponde (environ 30 s à 1 min) :

```powershell
Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
docker info --format "{{.ServerVersion}}"
```

La seconde commande doit afficher un numéro de version (par exemple `29.10.1`) ; sinon,
attendre quelques secondes et la relancer.

**2. Kafka** :

```powershell
cd "D:\Projet\SensorCommunity datalake"
docker compose up -d
docker ps --filter name=kafka_capteurs
```

Résultat attendu : `kafka_capteurs   Up …   127.0.0.1:9092->9092/tcp`. Les topics et les positions
de lecture sont conservés d'une fois sur l'autre.

**3. Subscriber** (fenêtre « Subscriber capteurs (Kafka) ») :

```powershell
Start-Process powershell.exe -WorkingDirectory "D:\Projet\SensorCommunity datalake" -ArgumentList "-NoExit","-Command","`$host.UI.RawUI.WindowTitle = 'Subscriber capteurs (Kafka)'; .\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json"
```

**4. Collecteur du direct** (fenêtre « Collecteur direct (Kafka) »), une fois le subscriber
lancé :

```powershell
Start-Process powershell.exe -WorkingDirectory "D:\Projet\SensorCommunity datalake" -ArgumentList "-NoExit","-Command","`$host.UI.RawUI.WindowTitle = 'Collecteur direct (Kafka)'; .\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id direct_essai_1"
```

Toujours le même `run_id` (`direct_essai_1`) : la collecte continue dans la même partition et
les heures manquées pendant l'arrêt sont notées dans `hours_not_covered`, jamais inventées.

**5. Téléchargement de l'archive**, seulement s'il n'est pas terminé :

```powershell
Start-Process powershell.exe -WorkingDirectory "D:\Projet\SensorCommunity datalake" -ArgumentList "-NoExit","-Command","`$host.UI.RawUI.WindowTitle = 'Telechargement archive'; .\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json"
```

**6. Rejeu de l'historique (publisher)**, seulement quand on veut rejouer : il s'arrête seul à
la fin (voir « Terminal 2 — Rejeu de l'historique » plus bas).

**7. Vérifier que tout tourne** :

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Select-Object ProcessId, CommandLine
docker exec kafka_capteurs /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group subscriber_capteurs
```

La première liste montre les scripts lancés (chacun apparaît deux fois : le lanceur de
l'environnement et le script). Dans la seconde, la colonne `LAG` revient à 0 quelques secondes
après chaque envoi : le subscriber a tout écrit.

**Tout arrêter** : Ctrl+C dans la fenêtre du collecteur, puis dans celle du subscriber (attendre
`Bilan … ajouté`), puis `docker compose stop`. Le téléchargement s'arrête aussi par Ctrl+C et
reprend où il en était.

## Vue d'ensemble des terminaux

| Terminal | Dossier | Rôle | Reste ouvert ? |
| --- | --- | --- | --- |
| — Kafka | `D:\Projet\SensorCommunity datalake` | `docker compose up -d` : Kafka tourne en arrière-plan | Pas de terminal à garder ouvert |
| 1 — Subscriber | `D:\Projet\SensorCommunity datalake` | Écrit Bronze, Silver et Gold | Oui, jusqu'à Ctrl+C |
| 2 — Publisher ou collecteur | `D:\Projet\SensorCommunity datalake` | Rejeu (s'arrête seul) ou direct (toutes les 5 min) | Rejeu : non ; direct : oui |
| 3 — Observateur (facultatif) | `D:\Projet\SensorCommunity datalake` | Affiche les messages | Oui, jusqu'à Ctrl+C |

**Ordre de lancement : Kafka → 1 → (3) → 2. Ordre d'arrêt : 2 → 1 → (3) → Kafka.**

## Ce que fait Kafka, ce que fait le subscriber

**Kafka garde les messages sur disque** (volume Docker `kafka_capteurs_data`, rétention 30 jours,
`kafka.retention_hours`) et retient, pour le groupe du subscriber, la **position de lecture**
(offset) de chaque partition. C'est toujours le **subscriber** qui écrit le Data Lake dans
`datalake/` ; Kafka ne remplace pas Bronze.

| Si on arrête… | Conséquence | À la relance |
| --- | --- | --- |
| Le publisher (rejeu) | Il s'arrête seul à la fin | Republier le même `run_id` : Silver reconnaît les doublons |
| Le subscriber (Ctrl+C ou arrêt brutal) | Les messages restent dans Kafka, sans limite de nombre | Il reprend après le dernier lot écrit ; un message relu est écarté de Silver par son `event_id` |
| Kafka (`docker compose stop`) | Plus aucun transport ; le collecteur continue d'appeler l'API et garde ses relevés bruts dans sa file en mémoire, sans date de péremption, tant qu'il tourne | `docker compose up -d` : le collecteur et le subscriber se reconnectent seuls ; les heures closes non publiées partent au cycle suivant |
| Le collecteur | Plus d'appel à l'API : un trou dans le direct, assumé et mesuré | Même commande, même `run_id` : il reprend son état (relevés vus, tampons, heures publiées) |

À la différence de Mosquitto, **redémarrer Kafka pendant que le subscriber est arrêté ne perd
rien** : les messages sont sur disque. Seul `docker compose down -v` (suppression du volume)
efface les messages ; ne pas l'utiliser.

## Bronze grandit, il n'est jamais reconstruit

Bronze est un **journal qu'on prolonge**. Chaque lot du subscriber **ajoute** des lignes à la fin
du fichier de son rejeu, sans jamais réécrire les précédentes. Chaque ligne garde le topic, la
partition et l'offset du message dans Kafka.

| Partition du lac | Comment elle grandit |
| --- | --- |
| `bronze/horaire/scenario=natif/run_id=natif_v1/` | Remplie une fois par le rejeu des 12 mois (en un ou plusieurs lancements du même `run_id`) |
| `bronze/horaire/scenario=direct/run_id=direct_essai_1/` | Une heure de plus (94 lignes) environ 10 minutes après chaque heure complète |
| `bronze/brut/run_id=direct_essai_1/` | Environ 400 relevés de plus toutes les 5 minutes |

- Relancer le subscriber et le collecteur avec le **même `run_id`** : la collecte **continue**
  dans la même partition.
- Un **nouveau `run_id`** : une nouvelle partition, l'ancienne reste intacte.

## Kafka

```powershell
cd "D:\Projet\SensorCommunity datalake"
docker compose up -d                      # démarrer (Docker Desktop doit être lancé)
docker ps --filter name=kafka_capteurs    # doit afficher « Up » et 127.0.0.1:9092->9092/tcp
docker compose stop                       # arrêter, messages conservés
```

Les topics sont créés par les scripts au premier lancement (3 partitions chacun, rétention
30 jours). Liste des topics :

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
```

## Test de Kafka

```powershell
"bonjour" | docker exec -i kafka_capteurs /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic capteurs.test
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.test --from-beginning --max-messages 1
```

La seconde commande affiche `bonjour` (et tous les messages de test précédents : Kafka les garde).

## Terminal 1 — Le subscriber

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json
```

On doit voir `Abonné à capteurs.horaire, capteurs.brut (groupe subscriber_capteurs)` puis
`Partitions attribuées : …` (6 partitions).

Au démarrage, le subscriber annonce `Gold activé : modèles v1-…` si les modèles et les seuils
figés sont dans `models/`, sinon `Gold désactivé` : Bronze et Silver continuent. Après avoir
figé les modèles, il faut relancer le subscriber pour activer Gold.

**Position de lecture et retard** du subscriber (colonne `LAG` = messages pas encore écrits) :

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group subscriber_capteurs
```

## Terminal 2 — Rejeu de l'historique

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id natif_v1
```

### Tests de robustesse (avec un `run_id` de test, distinct du rejeu principal)

```powershell
# Parcours + doublon + messages invalides, sur une journée, lentement
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id test_parcours --from-date 2025-12-01 --to-date 2025-12-01 --rate 50 --duplicate-every 100 --send-invalid

# Coupure : arrêter le subscriber (Ctrl+C), publier, relancer le subscriber
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id test_coupure --from-date 2025-12-01 --to-date 2025-12-01 --limit 300
```

Bilans : `results\publisher_<run_id>.json` et `results\subscriber_<run_id>.json`.
Contrôle attendu : messages émis = confirmés par Kafka = reçus ; reçus = écrits en Silver +
doublons + rejets.

## Terminal 2 — Collecte en direct

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id direct_essai_1
```

`direct_essai_1` est la collecte continue en place depuis le 2026-12-07 ; un autre `run_id`
ouvre une nouvelle session, dans sa propre partition.

- Un appel à l'API toutes les 5 minutes ; chaque nouveau relevé part sur `capteurs.brut`.
- Environ 10 minutes après la fin de chaque heure complète, les 94 observations de l'heure
  partent sur `capteurs.horaire` (`scenario = direct`).
- La première heure publiée est la première heure **complète** après le lancement.
- Ctrl+C arrête proprement ; relancer la même commande reprend sans perte ni doublon.

## Terminal 3 — Observer les canaux

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.horaire
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.brut
```

L'observateur lit avec son propre groupe, créé pour l'occasion : il ne déplace pas la position de
lecture du subscriber. Ajouter `--from-beginning` pour relire tout ce que Kafka a gardé.

## Téléchargement de l'archive (fenêtre séparée)

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json
```

Plusieurs dizaines d'heures. Ctrl+C pour arrêter, la même commande pour reprendre. Suivi :
`Get-Content work\logs\02_download_archive.log -Tail 5 -Encoding UTF8`.
