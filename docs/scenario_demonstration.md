# Scénario de démonstration

*Projet « Réseau de capteurs de qualité de l'air en direct » · Flux Kafka, Bronze et Silver · port 9092*

Durée : environ 10 minutes. Les commandes Python sont identiques dans cmd et PowerShell ;
`type` fonctionne dans les deux.

> **Répétitions** : utiliser d'autres `run_id` (`repet_prof`, `repet_doublon`, `repet_coupure`)
> pour garder `demo_prof`, `demo_doublon` et `demo_coupure` libres. Un `run_id` déjà utilisé
> fait compter toutes les observations comme doublons ; dans ce cas, ajouter `_2`.
>
> **Copier-coller** : chaque commande tient sur une seule ligne, même si le PDF l'affiche sur
> deux ; la copier en entier, de « .\env » jusqu'au dernier mot.
>
> **Données rejouées** : tant que l'archive des 12 mois n'est pas entièrement téléchargée, la
> démonstration rejoue la journée réelle du 2025-12-01 (`work\essai\observations_prepared.parquet`).
> Une fois la table complète construite, retirer l'option `--input ...` : le publisher lit
> alors la table des 12 mois.

## La veille ou au moins 1 h 30 avant : le direct

La partie « direct » montre une heure réelle de Stuttgart arrivée en Silver. Une heure n'est
publiée qu'une fois **complète**, 10 minutes après sa fin : le collecteur doit donc tourner
depuis au moins 1 h 30. Deux possibilités :

- laisser tourner la collecte continue `direct_essai_1` (déjà en place) ;
- ou lancer une session dédiée dans un 5e terminal :

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id demo_direct
```

Dans la suite, remplacer `direct_essai_1` par `demo_direct` si l'on a choisi la session dédiée.

## Les terminaux

| Terminal | Dossier | Rôle |
| --- | --- | --- |
| — Kafka | Docker | Garde et distribue les messages (port 9092), sans terminal à garder ouvert |
| 2 — Subscriber | `D:\Projet\SensorCommunity datalake` | Reçoit, écrit Bronze et Silver |
| 3 — Commandes | `D:\Projet\SensorCommunity datalake` | Publisher et lectures |
| 4 — Observateur | `D:\Projet\SensorCommunity datalake` | Affiche le JSON de chaque message |
| 5 — Collecteur | `D:\Projet\SensorCommunity datalake` | Appelle l'API toutes les 5 minutes (déjà lancé) |

Le broker Mosquitto d'Olist peut rester ouvert sur le port 1884 : les deux projets ne se gênent pas.

## Préparation : ouvrir les terminaux

**A. Kafka** — terminal 3 (Docker Desktop lancé ; après un redémarrage du PC, voir
`docs/guide_terminaux.md`, « Tout démarrer »)

```powershell
cd "D:\Projet\SensorCommunity datalake"
docker compose up -d
docker ps --filter name=kafka_capteurs
```

Résultat attendu : `kafka_capteurs Up …  127.0.0.1:9092->9092/tcp`.

**B. Subscriber** — terminal 2

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json
```

Résultat attendu : `Abonné à capteurs.horaire, capteurs.brut (groupe subscriber_capteurs)`, puis
`Partitions attribuées` (6 partitions).

**C. Observateur** — terminal 4

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.horaire
```

**D. Dossier du projet** — terminal 3

```powershell
cd "D:\Projet\SensorCommunity datalake"
```

Toutes les commandes suivantes se tapent dans le terminal 3, sauf indication contraire.

## Partie 1 — Préparation des données

**1. Le registre des capteurs, figé**

```powershell
type quality\bilan_registre.json
```

Résultat attendu : zone Stuttgart ; 148 emplacements vus, **94 retenus** (35 BME280, 59 DHT22),
54 écartés (38 sans capteur de climat, 13 sans capteur de particules, 3 en intérieur) ; 5
contrôles à `true`.

À dire : un emplacement retenu porte un capteur de particules SDS011 **et** un capteur de
climat ; la liste est figée pour toute la suite.

**2. Contrôles de l'agrégation et des jointures**

```powershell
type work\essai\controles_jointures.json
```

Résultat attendu : `"tous_controles_ok": true` ; 94 emplacements × 24 heures = **2 256 lignes** ;
46 650 relevés de particules et 45 476 relevés de climat tous conservés ; 429 heures
silencieuses gardées dans le calendrier ; 1 740 heures évaluables.

À dire : on agrège chaque capteur par heure **avant** de joindre particules et climat. Sur
cette journée, une jointure à l'instant exact aurait perdu 34 % des relevés ; une jointure à
l'heure sans agrégation aurait multiplié les lignes par 31.

## Partie 2 — Flux Kafka

**3. Publication lente (2 observations par seconde, 15 s)**

```powershell
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id demo_prof --input work\essai\observations_prepared.parquet --limit 30 --rate 2
```

Résultat attendu : le JSON dans le terminal 4, `Lot … recus` dans le terminal 2,
`confirmés : 30/30` à la fin (chaque message confirmé par Kafka).

**4. Bronze : le message tel que reçu**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id demo_prof --location-id 347
```

Résultat attendu : 1 réception de l'emplacement 347, heure 2025-12-01T00:00:00Z : heure de
réception, topic `capteurs.horaire`, partition et offset du message dans Kafka, message brut (`pm25_median` 10,1, 24 relevés,
médiane de zone 2,535 sur 71 emplacements).

**5. Silver : la même observation, contrôlée et enrichie**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id demo_prof --location-id 347
```

Résultat attendu : 30 lignes, 27 `ok` et 3 `non_evaluee` ; pour 347 : complétude 0,97,
`is_available` 1, `log_ratio_area` = 1,14, statut `ok`.

À dire : `log_ratio_area` = ln((10,1 + 1) / (2,535 + 1)) : ce capteur mesure environ **3 fois**
le niveau de ses voisins à cette heure. C'est ce que les détecteurs regarderont : un capteur se
juge par rapport à sa zone, pas sur son niveau absolu.

**6. Une heure silencieuse n'est pas effacée**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id demo_prof --location-id 534
```

Résultat attendu : `n_readings` 0, mesures vides, complétude 0, `is_available` 0,
`quality_status` `non_evaluee`, motif `heure_silencieuse`, drapeau `climat_absent`.

À dire : l'heure existe dans le calendrier même sans aucun relevé ; c'est ce qui permet de
mesurer la disponibilité. Elle ne recevra jamais de score : « non évaluée » n'est pas
« normale ».

## Partie 3 — Doublons et messages invalides

**7. Publication avec 4 doublons et 3 messages invalides**

```powershell
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id demo_doublon --input work\essai\observations_prepared.parquet --limit 100 --rate 20 --duplicate-every 25 --send-invalid
```

Résultat attendu : `Émis : 100 observations, 4 doublons, 3 invalides ; confirmés : 107/107`.

**8. Le doublon : 2 réceptions en Bronze**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id demo_doublon --location-id 4477 -n 2
```

Résultat attendu : 106 lignes au total ; 2 réceptions de l'emplacement 4477 avec le **même**
`event_id` `demo_doublon:4477:2025-12-01T00:00:00Z`.

**9. Le doublon : 1 seule ligne en Silver**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id demo_doublon --location-id 4477
```

Résultat attendu : 100 lignes, 100 `event_id` distincts ; 1 ligne pour l'emplacement 4477.

**10. Les messages rejetés et leur motif**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche rejets --run-id demo_doublon -n 2
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche rejets --run-id inconnu -n 1
```

Résultat attendu : `champ_obligatoire_absent:location_id` et `type_illisible:pm25_median`,
puis `json_illisible` (rangé dans « inconnu » : son `run_id` est illisible).

À dire : un message illisible ne bloque pas le flux ; il est gardé avec son motif.

## Partie 4 — Le direct

**11. Les relevés bruts arrivent de l'API** — terminal 4 : Ctrl+C, puis

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.brut
```

Résultat attendu : au prochain cycle du collecteur (5 minutes au plus), environ 400 relevés
réels de Stuttgart défilent, chacun enveloppé avec `run_id` et `published_at`.

**12. Bronze brut : un relevé tel que l'API l'a fourni**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche brut --run-id direct_essai_1 --location-id 41125
```

Résultat attendu : le relevé de l'API inchangé : emplacement 41125 (`indoor` 0), capteur
BME280, horodatage UTC, `sensordatavalues` (température, humidité, pression).

**13. Une heure réelle du direct en Silver**

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --scenario direct --run-id direct_essai_1 --location-id 41125
```

Résultat attendu : **94 lignes par heure complète** collectée (une par emplacement du registre,
y compris ceux qui n'ont rien envoyé), mêmes colonnes et même calcul qu'une heure rejouée.
Vérifié la première nuit : 3 heures de 94 lignes, 92 emplacements avec relevés, 87 à 88
évalués, médiane de zone entre 14,3 et 15,2 µg/m³ ; chaque heure arrive en Silver environ
12 minutes après sa fin (10 minutes de délai de grâce + attente du cycle suivant).

À dire : le direct et le rejeu suivent exactement le même chemin ; le collecteur n'écrit jamais
dans le Data Lake, seul le subscriber le fait.

## Partie 5 — Coupure et bilans

**14. Arrêter le subscriber** — terminal 2 : Ctrl+C et attendre `Bilan … ajouté`.

**15. Bilans émis / reçus**

```powershell
type results\publisher_demo_doublon.json
type results\subscriber_demo_doublon.json
```

Résultat attendu : 107 émis = 100 écrits en Silver + 4 doublons + 3 rejets (dont 1 compté dans
« inconnu »).

**16. Publier pendant que le subscriber est arrêté**

```powershell
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id demo_coupure --input work\essai\observations_prepared.parquet --limit 200 --rate 50
```

Résultat attendu : `confirmés : 200/200` : Kafka garde les messages sur disque. Le retard du
subscriber se lit dans la colonne `LAG` (200 messages en attente au total sur les trois partitions de `capteurs.horaire`) :

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group subscriber_capteurs
```

**17. Relancer le subscriber** — terminal 2

```powershell
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json
```

Résultat attendu : `Partitions attribuées`, puis les 200 observations arrivent : aucune perte.
La commande de l'étape 16 affiche alors `LAG` 0 partout. Les relevés bruts du collecteur publiés pendant la coupure arrivent
aussi (`bruts …`).

## Fin

Ctrl+C dans le terminal 4 (observateur). Si la collecte continue doit se poursuivre, laisser
ouverts le collecteur et le subscriber, et Kafka démarré ; sinon : Ctrl+C dans le terminal 5
(collecteur), puis le terminal 2 (subscriber), puis `docker compose stop`.

Les fichiers écrits restent sur le disque après la fermeture des terminaux : Kafka garde les
messages, le subscriber écrit le Data Lake.

---

## Annexe — Toutes les commandes du projet

Depuis `D:\Projet\SensorCommunity datalake`. État au 2026-12-11. Pour tout démarrer d'un coup,
notamment après un redémarrage du PC, suivre `docs/guide_terminaux.md`, « Tout démarrer ».

### Installation (une fois)

```powershell
python -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt
copy config\config.example.json config\config.json
```

### Préparation hors ligne

| Ordre | Commande | État |
| --- | --- | --- |
| 0 | `.\env\Scripts\python.exe scripts\00_count_zones.py --config config\config.json` | Fait (choix de Stuttgart) |
| 1 | `.\env\Scripts\python.exe scripts\01_select_sensors.py --config config\config.json` | Fait (registre figé, 94 emplacements) |
| 2 | `.\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json` | En cours (plusieurs dizaines d'heures) |
| 3 | `.\env\Scripts\python.exe scripts\03_fetch_weather.py --config config\config.json` | Fait (8 760 heures de météo) |
| 4 | `.\env\Scripts\python.exe scripts\04_prepare_observations.py --config config\config.json` | Prêt, après le téléchargement |
| 4 bis | `.\env\Scripts\python.exe scripts\04_prepare_observations.py --config config\config.json --essai 2025-12-01 2025-12-01` | Fait (essai sur une journée) |
| 5 à 8 | Découpage, règle statistique, Isolation Forest, seuils | À venir |

### Flux Kafka (Kafka démarré d'abord, puis un terminal par script)

| Rôle | Commande |
| --- | --- |
| Docker Desktop (avant Kafka) | `Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"`, puis `docker info` jusqu'à ce qu'il réponde |
| Kafka | `docker compose up -d` (arrêt : `docker compose stop`) |
| Test de Kafka | voir `docs/guide_terminaux.md`, « Test de Kafka » |
| Subscriber | `.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json` |
| Rejeu complet | `.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id natif_v1` |
| Collecte en direct | `.\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id direct_essai_1` |
| Observer | `docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.horaire` |
| Retard du subscriber | `docker exec kafka_capteurs /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group subscriber_capteurs` |

Options du publisher : `--input`, `--from-date`, `--to-date`, `--limit`, `--rate`,
`--duplicate-every N`, `--send-invalid`. Option de test du subscriber : `--duration N`.
Option de test du collecteur : `--cycles N`.

### Lire le Data Lake

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche bronze --run-id <run_id> [--location-id N] [-n 2]
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id <run_id> [--scenario direct]
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche rejets --run-id <run_id>
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche brut --run-id <run_id_direct>
```

### Suivi et maintenance

| Besoin | Commande |
| --- | --- |
| Avancement du téléchargement | `Get-Content work\logs\02_download_archive.log -Tail 5 -Encoding UTF8` |
| Kafka tourne-t-il ? | `docker ps --filter name=kafka_capteurs` |
| État du collecteur | `type work\collector_state\direct_essai_1\state.json` |
| Régénérer les PDF de la documentation | `.\env\Scripts\python.exe scripts\outils\docs_vers_pdf.py` |
