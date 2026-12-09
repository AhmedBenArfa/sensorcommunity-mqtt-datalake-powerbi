# Dictionnaire des données

Constats faits **sur les vraies données** le 2026-12-07 : rien n'est supposé. Les chiffres
viennent de `quality/profil_echantillon_archive.json` et `quality/comptage_zones.json`.

## 1. Archive Sensor.Community

Adresse : <https://archive.sensor.community/> · licence Database Contents License (DbCL).

### Organisation des dossiers

| Période | Dossier | Nom d'un fichier | Format |
| --- | --- | --- | --- |
| Année en cours (2026) | `/AAAA-MM-JJ/` à la racine | `AAAA-MM-JJ_<type>_sensor_<sensor_id>.csv` | CSV non compressé |
| Années passées (2015 à 2025) | `/AAAA/AAAA-MM-JJ/` | `AAAA-MM-JJ_<type>_sensor_<sensor_id>.csv.gz` | CSV compressé gzip |

- `<type>` est le modèle de capteur **en minuscules** (`sds011`, `bme280`, `dht22`).
- 2026 : 340 dossiers quotidiens présents, du 2026-01-01 au 2026-12-06 (export de la veille
  disponible vers 8 h) ; 2025 : 365 dossiers.
- Les noms étant prévisibles, le téléchargement demande directement le fichier de chaque
  capteur du registre : **aucune liste de dossier n'est nécessaire**. La liste d'une journée
  entière est très lourde ; le serveur a coupé la connexion lors d'un essai.
- Un fichier absent (réponse 404) est un jour sans donnée pour ce capteur, pas une erreur.
- Autres contenus de la racine, non utilisés : `csv_per_month/` (un dossier par mois,
  2015-10 à 2026-11), `measurements.txt`, `sensors_per_country_per_day.json`.

### Structure d'un fichier

Séparateur `;`, point décimal, une ligne d'en-tête, une ligne par relevé.

| Modèle | Colonnes |
| --- | --- |
| SDS011 (particules) | `sensor_id;sensor_type;location;lat;lon;timestamp;P1;durP1;ratioP1;P2;durP2;ratioP2` |
| BME280 (climat) | `sensor_id;sensor_type;location;lat;lon;timestamp;pressure;altitude;pressure_sealevel;temperature;humidity` |
| DHT22 (climat) | `sensor_id;sensor_type;location;lat;lon;timestamp;temperature;humidity` |

| Champ | Sens | Constat |
| --- | --- | --- |
| `sensor_id` | Identifiant du capteur | Le même que `sensor.id` de l'API |
| `location` | Identifiant de l'emplacement | Le même que `location.id` de l'API : le capteur 140 (SDS011) est à l'emplacement 65 dans les deux sources |
| `lat`, `lon` | Coordonnées | Arrondies à 3 décimales (environ 100 m) |
| `timestamp` | Heure du relevé | Format `AAAA-MM-JJTHH:MM:SS`, **sans fuseau** |
| `P1` | PM10 en µg/m³ | |
| `P2` | PM2,5 en µg/m³ | |
| `durP1`, `ratioP1`, `durP2`, `ratioP2` | Champs techniques de capteurs plus anciens | Vides sur l'échantillon ; non utilisés |
| `temperature` | °C | |
| `humidity` | % d'humidité relative | |
| `pressure` | Pa (BME280 seulement) | Non utilisé |

- **Aucun indicateur intérieur / extérieur** dans l'archive : il vient de l'API en direct
  (`location.indoor`) et est fixé une fois pour toutes dans le registre.
- Particules et climat sont dans **deux fichiers distincts** (deux capteurs du même
  emplacement), à des instants qui coïncident souvent mais pas toujours : d'où l'agrégation
  par heure avant de joindre.

### Cadence et constats sur l'échantillon

Six fichiers de deux emplacements de Stuttgart (65 et 68), le 2026-12-06 et le 2025-12-15 :

| Fichier | Lignes | Écart médian | Plus long silence | Constat |
| --- | --- | --- | --- | --- |
| `2026-12-06_sds011_sensor_140` | 522 | 166 s | 171 s | PM10 et PM2,5 **toujours à 0** |
| `2026-12-06_bme280_sensor_141` | 521 | 166 s | 171 s | Humidité **bloquée à 100 %** |
| `2026-12-06_sds011_sensor_151` | 572 | 153 s | 164 s | PM2,5 de 8 à 74 µg/m³ |
| `2026-12-06_dht22_sensor_152` | 391 | 147 s | 12 867 s | Silence de 3 h 34, dernier relevé à 21:43 |
| `2025-12-15_sds011_sensor_140` | 516 | 146 s | 1 859 s | Déjà à 0 un an plus tôt |
| `2025-12-15_bme280_sensor_141` | 503 | 146 s | 2 347 s | Déjà à 100 % |

- Cadence : un relevé toutes les **2,5 à 2,8 minutes**, soit 22 à 25 relevés par heure. Elle
  varie d'un capteur à l'autre (réglage de l'appareil). La valeur de
  `aggregation.expected_interval_seconds` sera **mesurée sur tous les capteurs du registre**,
  pas fixée sur cet échantillon.
- Aucun horodatage en double, fichiers triés dans l'ordre chronologique.
- L'emplacement 65 illustre le besoin de la couche qualité : capteur de particules muet à
  zéro (motif `pm10_nul`) et capteur d'humidité saturé, depuis plus d'un an.

### Fuseau horaire

- **API en direct : UTC, vérifié.** Un appel fait à 21 h 49, heure de Paris (UTC+1), renvoie
  des relevés horodatés `20:44` à `20:49`.
- **Archive : UTC, vérifié le 2026-12-09.** L'horodatage n'indique pas de fuseau ; la
  réconciliation du 2026-12-08 (`15_measure_pipeline.py`) apparie 58 456 relevés de particules
  sans décalage, contre au plus 1 581 avec un décalage d'une ou deux heures. Voir
  `docs/etapes/10_reconciliation_direct_archive.md`.

## 2. API en direct — filtre de zone

Adresse : `https://data.sensor.community/airrohr/v1/filter/box=lat1,lon1,lat2,lon2` ·
documentation : wiki « EN-APIs » du dépôt `opendata-stuttgart/meta`.

- Renvoie **tous les relevés des 5 dernières minutes** de la zone : un seul appel toutes les
  5 minutes suffit et ne perd rien.
- En-tête `User-Agent` avec un contact **obligatoire** depuis le 2022-11-04.
- La documentation ne précise pas comment combiner deux filtres (`box` et `type`) dans une
  même adresse : le projet appelle `box` seul et filtre les types de capteurs en Python.

Structure d'un relevé (exemple réel, Stuttgart) :

| Champ | Exemple | Sens |
| --- | --- | --- |
| `id` | `31622312895` | Identifiant du relevé : sert à écarter un relevé déjà vu |
| `timestamp` | `2026-12-07 20:49:03` | Heure du relevé, UTC, séparateur espace |
| `location.id` | `2267` | Emplacement |
| `location.latitude`, `location.longitude` | `"48.816"`, `"9.23"` | Coordonnées, en **texte** |
| `location.indoor` | `0` | 0 = extérieur, 1 = intérieur |
| `location.exact_location` | `0` | Coordonnées arrondies |
| `location.country`, `location.altitude` | `DE`, `"228.5"` | Non utilisés |
| `sensor.id` | `4508` | Capteur |
| `sensor.sensor_type.name` | `SDS011` | Modèle |
| `sensordatavalues[].value_type` | `P1`, `P2`, `temperature`, `humidity`, `pressure` | Grandeur |
| `sensordatavalues[].value` | `"42.47"` | Valeur, en **texte** à convertir |
| `sampling_rate` | `null` | Non utilisé |

## 3. Open-Meteo

Adresse : `https://archive-api.open-meteo.com/v1/archive` · sans clé · CC BY 4.0.

- Paramètres envoyés : `latitude=48.78`, `longitude=9.18` (centre de la zone),
  `start_date`, `end_date`, `hourly=wind_speed_10m,precipitation,relative_humidity_2m,temperature_2m`,
  `timeformat=unixtime`, `timezone=GMT`. Un appel par année civile de la période (deux).
- Point de grille réellement utilisé par l'API : **48,8225 / 9,1525**, altitude 255 m, à
  environ 5 km du centre demandé. La même météo vaut pour toute la zone (maille large).
- `time` : secondes depuis 1970 en UTC (`utc_offset_seconds = 0`).
- Bilan du 2026-12-07 : **8 760 heures** obtenues pour 8 760 attendues (365 jours × 24), aucune
  valeur absente.

| Variable | Unité | Sens |
| --- | --- | --- |
| `wind_speed_10m` | km/h | Vent à 10 m : un vent faible favorise l'accumulation des particules |
| `precipitation` | mm | Pluie de l'heure : lessive l'air |
| `relative_humidity_2m` | % | Humidité de la zone, à comparer à celle du capteur |
| `temperature_2m` | °C | Température de la zone |

## 4. Zones candidates

Bilan de `00_count_zones.py` le 2026-12-07 entre 20:49 et 21:09 UTC : un appel au filtre par
ville, espacés de 5 minutes. « Utilisables » = emplacements extérieurs portant un SDS011 et un
BME280 ou DHT22. Cible : 50 à 150.

| Ville | Rectangle `box` | Relevés | Emplacements | Utilisables | Particules seules | Intérieurs |
| --- | --- | --- | --- | --- | --- | --- |
| Stuttgart | `48.69,9.04,48.87,9.32` | 550 | 145 | **92** | 37 | 3 |
| Berlin (centre) | `52.44,13.24,52.58,13.52` | 600 | 119 | **71** | 36 | 3 |
| Munich | `48.07,11.44,48.21,11.70` | 278 | 85 | **44** | 29 | 2 |
| Hambourg | `53.50,9.85,53.65,10.15` | 239 | 70 | **34** | 27 | 3 |
| Sofia | `42.62,23.20,42.76,23.42` | 938 | 237 | **179** | 49 | 3 |

- Ce sont des comptes sur **une seule fenêtre de 5 minutes** : le registre, lui, réunira trois
  fenêtres pour rattraper les capteurs momentanément silencieux.
- Le champ `indoor` est renseigné partout (aucun emplacement « inconnu »).
- À Stuttgart, SDS011 représente 130 des 133 capteurs de particules distincts (les autres :
  2 SPS30, 1 PMS5003) ; côté climat, 65 DHT22 et 40 BME280.
