# Réseau de capteurs de qualité de l'air en direct

**Sensor.Community · Apache Kafka · Data Lake Bronze / Silver / Gold · Power BI**

Projet de portfolio d'Ahmed Ben Arfa, deuxième version du pipeline construit sur Olist
([olist-mqtt-datalake-powerbi](https://github.com/AhmedBenArfa/olist-mqtt-datalake-powerbi)),
cette fois sur un flux **réellement en direct** : de vrais capteurs citoyens de particules fines.
Là où Olist transporte ses messages avec MQTT (Mosquitto), ce projet les fait passer par
**Apache Kafka**, qui garde les messages sur disque et la position de lecture du subscriber.

---

## 1. Le problème métier

Le rôle joué est celui du **gestionnaire d'un réseau de capteurs** de qualité de l'air dans une
ville. Trois questions :

- **quels capteurs vérifier en priorité ?** (capteurs silencieux, capteurs qui lisent
  durablement autrement que leurs voisins) ;
- **quelles zones surveiller ?** (secteurs sans capteur fiable) ;
- **quels créneaux surveiller ?** (heures et jours où le niveau de la zone est le plus élevé).

La chaîne **reçoit** les relevés des capteurs (historique rejoué puis direct), **conserve** leur
historique dans un Data Lake local et **signale les heures atypiques** d'un capteur, puis
restitue le tout dans Power BI.

> **Ce que fait le modèle — et ce qu'il ne fait pas.**
> Il réalise un **diagnostic d'une heure écoulée** : il repère un capteur qui, pendant une
> heure, lit autrement que ses voisins et que lui-même d'habitude. Il **ne prévoit pas** la
> pollution, ne conclut à **aucune panne avérée** et ne constate **aucun dépassement de
> norme** : ce sont des capteurs à bas coût, non validés. Une alerte signifie « capteur à
> vérifier », rien de plus.

### Trois règles qui traversent tout le projet

1. **Un emplacement et une heure = une ligne = un événement.** Les relevés de chaque capteur
   sont agrégés par heure **avant** de joindre particules et climat (voir § 4).
2. **Disponibilité, épisode de zone et anomalie restent séparés.** Un pic qui touche toute la
   ville est un épisode de zone, pas une alerte de capteur ; un capteur silencieux est un
   problème de disponibilité, pas une anomalie.
3. **Un capteur se juge par rapport à ses voisins.** L'écart à la médiane de la zone
   neutralise l'heure, la saison et la météo.

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph HL["Hors ligne, une seule fois (scripts 01 à 08)"]
        REG["01 Registre<br/>capteurs figés"] --> ARC["02 Archive<br/>1 CSV / capteur / jour"]
        MET["03 Météo<br/>Open-Meteo"]
        ARC --> TAB["04 Table horaire<br/>1 ligne emplacement-heure"]
        TAB --> SPL["05 Découpage<br/>60 / 20 / 20"]
        SPL --> MOD[("06-08 Modèles<br/>et seuils figés")]
    end

    subgraph FLUX["Flux (scripts 09, 10, 11)"]
        PUB["09 Publisher<br/>rejeu historique"] -- "capteurs.horaire" --> BRK(("Kafka<br/>port 9092"))
        COL["10 Collecteur<br/>API toutes les 5 min"] -- "capteurs.horaire<br/>capteurs.brut" --> BRK
        BRK --> SUB["11 Subscriber<br/>par lots de 5 s"]
        SUB --> BR["Bronze<br/>JSONL brut"]
        SUB --> SI["Silver<br/>Parquet contrôlé"]
        SUB --> GO["Gold<br/>scores + décisions"]
    end

    SPL --> PUB
    MOD --> SUB
    GO --> EXP["12 Export Gold<br/>CSV en étoile"]
    MET --> EXP
    EXP --> PBI["Power BI Desktop"]
```

- Le **rejeu historique** et le **collecteur en direct** publient la même observation horaire
  sur le même canal : le subscriber ne fait aucune différence entre les deux.
- Le collecteur publie en plus chaque **relevé brut** sur `capteurs.brut`, qui s'arrête à Bronze.
- Kafka range les heures d'un même emplacement dans la même partition (clé de message =
  emplacement) : elles restent dans l'ordre. Le subscriber n'enregistre sa position de lecture
  qu'après avoir écrit un lot : un arrêt, même brutal, ne perd aucun message.
- Le subscriber ne lit **jamais** l'archive, l'API ni les tables intermédiaires : il ne connaît
  que les messages reçus et les artefacts de `models/`.

### Le Data Lake local

| Couche | Format | Contenu |
| --- | --- | --- |
| **Bronze** | JSONL | Messages tels que reçus + métadonnées de réception ; doublons conservés ; rejets motivés à part |
| **Silver** | Parquet | Une ligne contrôlée et typée par `event_id` ; variables, statut de qualité, motif, drapeaux |
| **Gold** | Parquet + CSV | Scores, seuils et décisions des deux méthodes ; exports en étoile pour Power BI |

Chaque couche est partitionnée par `scenario` (`natif`, `injecte`, `direct`) et par `run_id`.
Bronze est un journal en ajout seul : relancer avec le même `run_id` le prolonge, il n'est
jamais reconstruit. Kafka garde les messages 30 jours, mais c'est le subscriber qui écrit le lac ;
chaque ligne de Bronze note le topic, la partition et l'offset de son message.

---

## 3. Données

| Source | Contenu | Licence |
| --- | --- | --- |
| [Archive Sensor.Community](https://archive.sensor.community/) | Un CSV par capteur et par jour | Database Contents License (DbCL) |
| [API en direct Sensor.Community](https://data.sensor.community/airrohr/v1/filter/) | Relevés des 5 dernières minutes d'une zone | DbCL |
| [Open-Meteo, archive historique](https://open-meteo.com/en/docs/historical-weather-api) | Météo horaire du centre de la zone (vent, pluie, humidité, température) | CC BY 4.0 |

- **Périmètre** : **Stuttgart**, ville d'origine du réseau (rectangle `48.69,9.04,48.87,9.32`).
  **94 emplacements** extérieurs, chacun portant un capteur de particules SDS011 et un capteur de
  climat BME280 ou DHT22, figés dans `registry/sensors_registry.csv`.
- **Historique** : **12 mois**, du 1er décembre 2025 au 30 novembre 2026 (UTC), soit
  94 × 8 760 = 823 440 lignes emplacement-heure et 68 620 fichiers d'archive au plus
  (2 capteurs × 94 emplacements × 365 jours).
- **Respect du service** : chaque requête porte un en-tête `User-Agent` avec un contact ;
  au plus un appel à l'API en direct toutes les 5 minutes ; téléchargement de l'archive limité
  aux capteurs du registre, avec pauses et reprise.
- Les données téléchargées ne sont **pas versionnées** (`source/`) : les scripts 02 et 03 les
  retéléchargent.
- La météo sert de **contexte de lecture**, jamais d'entrée du modèle.

Le détail des champs, fuseaux, cadences et effectifs est consigné dans
[`docs/dictionnaire_donnees.md`](docs/dictionnaire_donnees.md).

---

## 4. Construire une table horaire juste : les jointures

C'est le point délicat du projet, hérité de la leçon d'Olist : dans Olist, joindre directement
les articles aux commandes aurait donné 113 425 lignes pour 99 441 commandes ; les articles
étaient donc agrégés par commande **avant** toute jointure, et chaque jointure était contrôlée.

Ici, particules et climat sont mesurés par **deux capteurs différents**, à des instants qui ne
coïncident pas. Les joindre relevé par relevé multiplierait ou perdrait des lignes. D'où :

1. **Agréger chaque capteur par heure** (médianes, nombre de relevés, plus long silence), avec
   la même fonction hors ligne et en direct (`scripts/common/features.py`).
2. **Contrôler l'unicité** de la clé (capteur, heure) dans chaque table agrégée.
3. **Joindre** particules et climat sur (emplacement, heure) avec `validate="one_to_one"` :
   pandas s'arrête si une clé est en double.
4. **Compléter le calendrier** à partir du registre : chaque emplacement a une ligne pour chaque
   heure de la période, même sans relevé (`n_readings = 0`). Sans cela, un capteur muet
   paraîtrait parfaitement disponible.
5. **Contrôles bloquants** : nombre de lignes = emplacements × heures ; clé unique ; aucun
   relevé perdu ni ajouté par la jointure. Le bilan est écrit dans
   `quality/controles_jointures.json`.

Aucune mesure absente n'est inventée ni interpolée ; toute exclusion porte un motif.

---

## 5. Détection

| | Règle statistique | Isolation Forest |
| --- | --- | --- |
| Variables | `log_ratio_area` (écart à la médiane de zone), `pm_ratio` (PM2,5 / PM10) | Niveaux PM2,5 et PM10 en log, `pm_ratio`, `log_ratio_area`, complétude (sans humidité : capteurs saturés en hiver, drapeau explicatif à la place) |
| Contexte | Référence par capteur, repli global si trop peu d'heures | Profil multivarié des heures éligibles |
| Ajustement | Apprentissage | Apprentissage, 500 arbres, graine fixée |
| Seuil | Validation, ~2 % d'heures signalées | Validation, ~2 % d'heures signalées |

- Découpage **chronologique** 60 / 20 / 20, un même jour toujours du même côté.
- Seuils **figés** avant toute lecture du test.
- Une heure **non éligible** garde un score vide et un motif : non évaluée ne veut pas dire normale.
- **Aucune étiquette** de panne : évaluation par altérations injectées, charge d'examen, accord
  des méthodes et examen de cas. Pas de F1-score.

---

## 6. Rapport Power BI

Le rapport est un projet Power BI (`powerbi/CapteursQualiteAir.pbip`). Le modèle et les mesures
y sont écrits en texte (TMDL), les pages aussi (PBIR) : tout est lisible et versionné. Il lit
les CSV d'export désignés par le paramètre `DossierExport`.

| Page | Question du gestionnaire | Contenu |
| --- | --- | --- |
| **État du réseau** | Quels capteurs se taisent, et quand ? | Disponibilité, heures et capteurs silencieux, positions des emplacements, disponibilité par jour et par heure |
| **Qualité de l'air et capteurs à examiner** | Quel niveau dans la zone, quels capteurs vérifier ? | Niveau de zone par jour avec le repère OMS, jours en épisode, taux d'alertes par emplacement, seuil « à vérifier » réglable, liste des capteurs à examiner avec leurs drapeaux |
| **Créneaux et météo** | Quels créneaux surveiller ? | Niveau de la zone par jour de la semaine et heure UTC, par mois, selon le vent ; météo de la zone |
| **Méthodes et contrôles** | Que signale chaque méthode, et que n'a-t-on pas pu juger ? | Taux d'alertes des deux méthodes, accord, heures non évaluées par motif, drapeaux |
| **En direct** | Que se passe-t-il depuis le début de la collecte ? | Dernière heure reçue, disponibilité et alertes du direct, dernières heures reçues |
| **Fiche capteur** | Ce capteur est-il à vérifier, et pourquoi ? | Ouverte par clic droit sur un emplacement > Extraire : PM2,5 du capteur face à la zone, heures signalées, disponibilité, motifs de non-évaluation |

- **Modèle en étoile** : faits des observations, faits de la zone, comparaison des méthodes et
  faits du direct, reliés aux dimensions date, heure et capteur.
- **Mesures documentées** : les 49 mesures DAX sont décrites une à une dans
  [`docs/mesures_dax.md`](docs/mesures_dax.md), avec leur dénominateur. Leur valeur de
  référence est recalculée en Python par `run_checks.py`.
- **Médiane de zone** : elle se lit uniquement dans les faits de la zone ; la moyenner depuis
  les observations la pondérerait par le nombre de capteurs.
- **Power BI ne calcule aucun score** : il lit les décisions écrites dans Gold.
- **Thème et fond de page** : ils sont générés depuis un seul fichier de couleurs
  (`powerbi/theme/theme_capteurs.json`) par `scripts/outils/generer_fond_powerbi.py`.

---

## 7. Outils

| Besoin | Outil |
| --- | --- |
| Développement, communication | Python 3, confluent-kafka, requests |
| Transport des messages | Apache Kafka 4.3 (un nœud, mode KRaft), dans Docker, port **9092** |
| Préparation et stockage | pandas, NumPy, PyArrow ; JSONL et Parquet |
| Détection | scikit-learn, joblib |
| Business Intelligence | Power BI Desktop (Windows) |

Aucun service cloud, aucune base de données. Versions figées dans
[`requirements.txt`](requirements.txt) et [`docker-compose.yml`](docker-compose.yml).

### Ports et canaux : cohabitation avec le projet Olist

Les deux projets peuvent tourner **en même temps** sur le même poste sans interférence :

| | Service Windows Mosquitto | Projet Olist | **Ce projet** |
| --- | --- | --- | --- |
| Transport | Mosquitto | Mosquitto | **Kafka (Docker)** |
| Port | 1883 | 1884 | **9092**, sur 127.0.0.1 seulement |
| Topics | — | `business/livraisons` | `capteurs.horaire`, `capteurs.brut` |
| Topic de test | — | `business/test` | `capteurs.test` |
| Lecteur | — | `subscriber_livraisons` | groupe `subscriber_capteurs` |

Adresse, topics, partitions, rétention et identifiants sont lus dans `config/config.json` ;
aucun n'est écrit dans le code.

---

## 8. Installation

Prérequis :
- **Windows**, pour Power BI Desktop ;
- **Python 3**, testé avec Python 3.13 ;
- [**Docker Desktop**](https://www.docker.com/products/docker-desktop/), pour faire tourner Kafka ;
- **Power BI Desktop**, testé avec la version 2.160.

```powershell
# 1. Environnement Python isolé (pas besoin de l'activer)
python -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configuration locale : copier l'exemple, qui contient déjà les choix du projet
Copy-Item config\config.example.json config\config.json
```

Dans `config.json`, deux valeurs restent vides jusqu'à la fin du projet :
- `detection.retained_model`, le modèle retenu ;
- `export.run_id`, le rejeu natif de l'export principal.

> Sous Linux ou macOS : `python3 -m venv env` puis remplacer `.\env\Scripts\python.exe`
> par `env/bin/python`.

### Durées à prévoir

| Étape | Durée |
| --- | --- |
| Téléchargement de l'archive, 12 mois (script 02) | Plusieurs jours : 20 à 40 minutes par jour d'archive, au rythme mesuré en décembre 2026. Le script reprend où il s'est arrêté. |
| Rejeu natif de 12 mois à travers Kafka (scripts 09 et 11) | Environ 30 minutes (estimation : 823 440 messages au débit de 500 messages/s mesuré sur décembre) |
| Collecte en direct (script 10) | En continu tant que le poste est allumé ; chaque heure est publiée 10 à 15 minutes après sa fin |

### Premier essai de Kafka

Docker Desktop lancé, depuis le dossier du projet :

```powershell
docker compose up -d                       # démarre Kafka (arrêt : docker compose stop)
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json --duration 5   # crée les topics
"bonjour" | docker exec -i kafka_capteurs /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic capteurs.test
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.test --from-beginning --max-messages 1
```

La dernière commande doit afficher `bonjour`. Les topics (3 partitions, rétention 30 jours) sont
créés par le premier script du flux lancé, ici le subscriber pendant 5 secondes. Le broker Mosquitto d'Olist
(port 1884) peut rester ouvert pendant ce temps.

---

## 9. Ordre de lancement

Tous les scripts lisent `config/config.json`.

```powershell
# Exploration (aide au choix de la zone, ~20 min : un appel toutes les 5 minutes)
.\env\Scripts\python.exe scripts\00_count_zones.py --config config\config.json
.\env\Scripts\python.exe scripts\outils\profil_archive.py --dossier source\exploration\archive --sortie quality\profil_echantillon_archive.json

# Hors ligne, une seule fois
.\env\Scripts\python.exe scripts\01_select_sensors.py --config config\config.json
.\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json
.\env\Scripts\python.exe scripts\03_fetch_weather.py --config config\config.json
.\env\Scripts\python.exe scripts\04_prepare_observations.py --config config\config.json
.\env\Scripts\python.exe scripts\05_split_periods.py --config config\config.json
.\env\Scripts\python.exe scripts\06_fit_stat_rule.py --config config\config.json
.\env\Scripts\python.exe scripts\07_fit_iforest.py --config config\config.json
.\env\Scripts\python.exe scripts\08_calibrate_thresholds.py --config config\config.json

# Flux : Kafka démarré (docker compose up -d), terminal 1 = subscriber, terminal 2 = publisher ou collecteur
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id <run_id>
.\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id <run_id_direct>

# Exports Power BI et contrôles
.\env\Scripts\python.exe scripts\12_export_gold.py --config config\config.json --run-id <run_id>
.\env\Scripts\python.exe scripts\run_checks.py --config config\config.json

# Évaluation sans étiquette : altérations du test, rejeu injecté, bilan
.\env\Scripts\python.exe scripts\13_inject_alterations.py --config config\config.json
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario injecte --run-id <run_id_injecte> --input work\observations_injectees.parquet
.\env\Scripts\python.exe scripts\14_evaluate.py --config config\config.json --injecte <run_id_injecte>

# Rapport : ouvrir powerbi\CapteursQualiteAir.pbip dans Power BI Desktop, puis Actualiser
# (dossier lu : paramètre DossierExport, Transformer les données > Gérer les paramètres)

# Mesures du pipeline : latence et débit d'un rejeu, délai du direct
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --rejeu <run_id>
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --direct <run_id_direct>

# Montée en cadence : même rejeu, 4 fois plus vite, sous un autre run_id, puis mesure
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id <run_id_cadence> --rate 2000
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --rejeu <run_id_cadence>

# Réconciliation d'un jour complet du direct avec l'archive (publiée le lendemain vers 8 h UTC)
.\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json --dates <jour> --hors-periode
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --reconcilier <run_id_direct> --jour <jour>
```

> Cette section est tenue à jour au fil de l'écriture des scripts (voir l'état d'avancement).

Lire une couche du Data Lake (lecture seule), par exemple pour suivre un emplacement de
Bronze à Silver :

```powershell
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id <run_id> --location-id 347
```

Démonstration pas à pas, avec toutes les commandes et les résultats attendus :
`docs/scenario_demonstration.md` (et `docs/pdf/scenario_demonstration.pdf`).
Tout démarrer, y compris après un redémarrage du poste : `docs/guide_terminaux.md`, section
« Tout démarrer ». Préparer un autre ordinateur pour la démonstration (installation, copie,
vérifications) : `docs/guide_laptop.md`.

Documentation PDF (une fiche par étape + dossier complet dans `docs/pdf/`) :

```powershell
.\env\Scripts\python.exe scripts\outils\docs_vers_pdf.py
```

---

## 10. Organisation du dépôt

```
.
├── README.md
├── requirements.txt               versions figées
├── docker-compose.yml             Kafka, un nœud, port 9092
├── config/config.example.json     paramètres (copier en config.json, non versionné)
├── registry/sensors_registry.csv  emplacements suivis, figés
├── source/                        archive et météo téléchargées (non versionné)
├── work/                          tables intermédiaires, état du collecteur (non versionné)
├── scripts/
│   ├── 01 à 08                    préparation hors ligne et modèles
│   ├── 09_publisher.py            rejeu des heures closes dans Kafka
│   ├── 10_collector_live.py       collecte en direct, toutes les 5 minutes
│   ├── 11_subscriber.py           Bronze → Silver → détection → Gold
│   ├── 12 à 15                    export, injections, évaluation, mesures du pipeline
│   ├── run_checks.py              contrôles transverses
│   ├── common/                    config, api_client, bus (Kafka), features, quality, detectors, lake_io
│   └── outils/                    docs_vers_pdf.py, lire_couche.py, profil_archive.py
├── datalake/                      bronze/ silver/ gold/ (non versionné)
├── models/                        références, modèle, seuils, manifeste des périodes
├── quality/                       emplacements écartés, contrôles de jointure, jours manquants
├── reference/                     référence séparée des injections
├── samples/                       petit échantillon de chaque couche
├── results/                       évaluation, cas examinés, mesures du pipeline
├── docs/                          dictionnaire, conventions de calcul, journal, guide des terminaux,
│                                  scénario de démonstration, mesures DAX
│   ├── etapes/                    une fiche par étape réalisée
│   └── pdf/                       les mêmes documents en PDF
└── powerbi/                       projet du rapport
```

---

## 11. État d'avancement

| Phase | Tâche | État |
| --- | --- | --- |
| 1 | Mise en place du dépôt, arborescence, configuration, README | ✅ |
| 1 | Test Mosquitto `capteurs/test` sur le port 1885 (transport remplacé par Kafka le 2026-12-11) | ✅ |
| 1 | `common/api_client.py`, exploration de l'archive et de l'API, dictionnaire des données | ✅ |
| 1 | `00_count_zones.py` : emplacements utilisables par ville candidate | ✅ |
| 1 | `01_select_sensors.py`, zone Stuttgart, registre figé (94 emplacements) | ✅ |
| 1 | `02_download_archive.py` : archive des 12 mois terminée le 2026-12-11 (61 757 fichiers sur 68 620 attendus, 6 863 jours sans donnée tracés, aucun échec) | ✅ |
| 1 | `03_fetch_weather.py` : météo horaire des 12 mois (8 760 heures, aucune valeur absente) | ✅ |
| 1 | `common/features.py`, `common/quality.py`, `04_prepare_observations.py`, conventions de calcul : table des 12 mois, 823 440 lignes (94 × 8 760), 705 327 heures évaluables, tous contrôles OK | ✅ |
| 1 | `05_split_periods.py` : 219 / 73 / 73 jours (apprentissage jusqu'au 2026-07-07, validation jusqu'au 2026-09-18, test jusqu'au 2026-11-30) | ✅ |
| 2 | `common/quality.py`, publisher, subscriber jusqu'à Silver | ✅ |
| 2 | Tests parcours, doublon, message invalide, coupure, reprise à travers Mosquitto | ✅ |
| 2 | `10_collector_live.py` : direct jusqu'à Bronze et Silver (94 lignes par heure, environ 12 min après la fin de l'heure) | ✅ |
| 2 | `common/detectors.py`, `06_fit_stat_rule.py` : apprentissage définitif sur 420 254 heures (170 références par capteur, 8 globales) | ✅ |
| 2 | Journée complète du direct (2026-12-08 UTC, 24 heures en Silver) ; `15_measure_pipeline.py` : réconciliation direct / archive du 2026-12-08 : archive en UTC, 99,6 % des relevés captés en direct, aucun inventé | ✅ |
| 3 | `07_fit_iforest.py` : entraînement définitif sur 420 254 heures, reproductible | ✅ |
| 3 | `08_calibrate_thresholds.py` : seuils figés le 2026-12-11 sur la validation (2,00 % signalé par chaque méthode, modèles `v1-42b062200c2f`) | ✅ |
| 3 | Gold dans le subscriber : scores et décisions au fil de l'eau, garde-fous sur les modèles ; rejeu des 12 mois à travers Kafka (823 440 messages confirmés, 823 440 lignes en Silver et en Gold) ; première heure du direct en Gold le 2026-12-11 | ✅ |
| 3 | `12_export_gold.py` : exports en étoile pour Power BI, 9 contrôles, idempotent ; export des 12 mois (`natif_v1`, règle statistique, 823 440 lignes) | ✅ |
| 3 | `13_inject_alterations.py`, rejeu injecté `injecte_v1` à travers Kafka, `14_evaluate.py` sur les 12 mois : altérations retrouvées (règle 23,3 %, Isolation Forest 10,0 %), charge, accord, concentration, 20 cas à examiner | ✅ |
| 3 | `15_measure_pipeline.py` : latence (médiane 2,6 s, 95e centile 4,9 s), débit, bilan des messages ; montée en cadence à 2 000 msg/s sans perte ni changement de décision ; délai du direct (10 à 15 min, attente volontaire comprise) | ✅ |
| 3 | Passage de MQTT à Kafka (Docker, 3 partitions par topic, position de lecture enregistrée après écriture) : décembre rejoué trois fois, décisions identiques ligne à ligne au rejeu MQTT ; doublons, messages invalides, coupure brutale du subscriber (20 000 / 20 000, aucune perte) ; direct basculé sans appel manqué à l'API | ✅ |
| 3 | `run_checks.py` : contrôles transverses et valeurs de référence des mesures Power BI (14 OK sur l'essai, échec vérifié sur une erreur volontaire) | ✅ |
| 4 | Rapport Power BI `powerbi/CapteursQualiteAir.pbip` : thème, fond signé, modèle en étoile, 49 mesures documentées (`docs/mesures_dax.md`) ; 3 pages ouvertes et vérifiées sur décembre 2025 (cartes identiques aux valeurs de référence) ; ajoutées : Créneaux et météo, Méthodes et contrôles, Fiche capteur (extraction), couleur d'état et info-bulle des positions | 🔶 |
| 4 | README : problème, sources et citations, installation, durées, ordre de lancement complet, limites | ✅ |
| 4 | Rapport sur les 12 mois, recommandations, échantillons de chaque couche (`samples/`) | ⬜ |

### Décisions en attente

| Point ouvert | Clé de configuration |
| --- | --- |
| Modèle retenu pour l'export principal | `detection.retained_model` |
| Emplacements du registre sans historique en début de période | — (après le téléchargement complet) |

Déjà tranchés : zone (Stuttgart), période (12 mois), capteurs (SDS011 + BME280/DHT22),
transport (Kafka, à la place de MQTT), paramètres d'agrégation, seuil d'humidité, règle statistique, variables d'Isolation Forest
(sans humidité), heures de collecte en direct, disponibilité (0,8), épisode de zone (15 µg/m³,
niveau-guide OMS sur 24 h).

Chaque décision est consignée dans [`docs/journal.md`](docs/journal.md).

---

## 12. Limites connues

- Capteurs à bas coût non validés : les mesures servent à **comparer et prioriser**, pas à
  certifier un niveau de pollution.
- Un capteur signalé peut refléter une vraie source locale (cheminée, chantier) et non un défaut.
- Une heure non signalée n'est pas une mesure certifiée correcte.
- Aucune étiquette de panne : la cible de 2 % est une **charge d'examen**.
- La météo vient d'un modèle à maille large, identique pour toute la zone.
- Le direct dépend du poste allumé : ses trous sont assumés et mesurés ; le rejeu historique
  reste la base. Une heure que les appels à l'API n'ont pas couverte n'est pas publiée, pour ne
  pas la faire passer pour une heure silencieuse.
- L'API en direct ne sert que les 5 dernières minutes : quelques relevés arrivés trop tard pour
  un appel en sortent avant le suivant. Sur la journée réconciliée du 2026-12-08, le direct a capté
  99,6 % des relevés de l'archive.
- La médiane de zone est une **référence commune** : un capteur seul dans un quartier très
  différent du reste de la ville peut paraître atypique sans défaut.
- Un capteur qui lit autrement que ses voisins **en permanence** pèse lourd dans le budget de 2 %.
  Sur l'essai d'un mois, une dizaine d'emplacements portaient l'essentiel des alertes. Le bilan
  des 12 mois dira ce qu'il en est sur l'année.
- Les seuils sont figés sur la validation : si le réseau change (nouveaux capteurs, capteurs
  déplacés), registre, modèles et seuils sont à reconstruire.
- Power BI importe des fichiers CSV : le rapport ne se met pas à jour seul. Le flux arrive en
  continu jusqu'aux CSV, puis **Actualiser** recharge le rapport. Un tableau de bord en streaming
  passerait par un service en ligne, exclu ici.
- Les positions des emplacements sont un nuage de points latitude / longitude, sans fond de
  carte : les visuels de carte de Power BI dépendent d'un service en ligne.
- Kafka tourne sur **un seul nœud** : pas de copie des messages sur une autre machine. Le Data
  Lake (Bronze) reste la trace de référence ; Kafka sert au transport et à la reprise.

---

## 13. Sources et citations

- Données : **Sensor.Community**, données ouvertes sous *Database Contents License (DbCL)* —
  <https://sensor.community/> ; documentation des API : wiki « EN-APIs » du dépôt
  `opendata-stuttgart/meta`.
- Météo : Zippenfenig, P. (2023). *Open-Meteo.com Weather API*. Zenodo,
  doi:10.5281/ZENODO.7970649 — licence CC BY 4.0, avec la mention Copernicus indiquée sur la
  page de l'API.
- Repère des épisodes de zone : Organisation mondiale de la santé (2021). *WHO global air quality
  guidelines: particulate matter (PM2.5 and PM10), ozone, nitrogen dioxide, sulfur dioxide and
  carbon monoxide*. Genève, OMS. Niveau-guide de 15 µg/m³ en moyenne sur 24 h pour les PM2,5 —
  <https://www.who.int/publications/i/item/9789240034228>. Utilisé comme repère de lecture,
  jamais comme constat réglementaire.
- Apache Kafka : <https://kafka.apache.org/documentation/> ; image Docker officielle `apache/kafka` :
  <https://hub.docker.com/r/apache/kafka>
- Client Python confluent-kafka : <https://docs.confluent.io/kafka-clients/python/current/overview.html>
- Isolation Forest : <https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html>
- Power BI Desktop : <https://learn.microsoft.com/fr-fr/power-bi/fundamentals/desktop-get-the-desktop>
- Format projet Power BI (PBIP) : <https://learn.microsoft.com/fr-fr/power-bi/developer/projects/projects-overview>
