# Journal du projet

Une entrée par tâche : date, tâche, décision, difficulté.

| Date | Tâche | Décision | Difficulté |
| --- | --- | --- | --- |
| 2026-12-07 | Mise en place du dépôt : Git, garde-fou des messages de commit, arborescence, `.gitignore`, `config.example.json`, environnement Python, `requirements.txt`, README | Port MQTT **1885**, topics `capteurs/horaire`, `capteurs/brut`, `capteurs/test`, identifiants clients `*_capteurs` : le projet Olist garde 1884, `business/*` et `subscriber_livraisons`, le service Windows de Mosquitto garde 1883. Les deux projets peuvent tourner en même temps. Mêmes versions de bibliothèques que pour Olist, plus `requests` pour les appels HTTP. Graine 42. Points ouverts laissés à `null` dans la configuration : un script s'arrête s'il en a besoin. `User-Agent` : nom du projet + adresse du dépôt GitHub comme contact. | La feuille de route prévoyait le port 1884, déjà pris par Olist : corrigé en 1885 partout. |
| 2026-12-07 | Lecture des sources : `common/api_client.py`, exploration de l'archive et de l'API, `profil_archive.py`, `00_count_zones.py`, dictionnaire des données | Archive : `.csv` à la racine pour 2026, `.csv.gz` sous `/AAAA/` pour les années passées ; fichiers demandés directement par leur nom, sans lister les dossiers. API en UTC (vérifié). Cadence observée 146 à 166 s, à mesurer sur tout le registre. Filtre appelé avec `box` seul, types filtrés en Python. `01_select_sensors.py` prêt : 3 appels espacés de 5 minutes réunis, emplacement retenu s'il est extérieur, avec un seul SDS011 et au moins un capteur de climat (BME280 préféré à DHT22) ; le registre n'est écrit que si l'effectif est dans la cible et ne peut plus être écrasé. | Le serveur a coupé la connexion en listant une journée entière : le client réessaie maintenant les transferts interrompus. Fuseau de l'archive non indiqué : à confirmer par comparaison avec le direct. |
| 2026-12-07 | Météo de la zone : `03_fetch_weather.py` | Deux appels (décembre 2025, puis janvier à novembre 2026), réponses brutes gardées, table d'une ligne par heure UTC. 8 760 heures sur 8 760, aucune valeur absente, 3 contrôles OK. Variables listées dans `weather.variables` de la configuration. | Open-Meteo répond pour le point de grille 48,8225 / 9,1525, à environ 5 km du centre demandé : limite à rappeler (même météo pour toute la zone). |
| 2026-12-07 | Registre : `01_select_sensors.py` | 3 appels réunis : 94 emplacements (35 BME280, 59 DHT22), 54 écartés avec motif ; registre figé. Plage physique fixée d'après la fiche technique du SDS011 : 0 à 999,9 µg/m³. | Un appel unique en voyait 92 : deux emplacements silencieux pendant 5 minutes auraient manqué. |
| 2026-12-07 | Archive : `02_download_archive.py` | Téléchargement complet lancé dans sa propre fenêtre, journal dans `work/logs/`. Essai sur le premier et le dernier jour : formats `.csv.gz` (2025) et `.csv` (2026) confirmés. | Serveur lent (3 à 7 s par fichier) et coupures : durée estimée 2,5 à 4 jours. Le script s'arrêtait si le serveur restait injoignable après 3 essais : il attend maintenant 5 minutes et réessaie, sans jamais noter absent un fichier sur une panne. |
| 2026-12-07 | `common/features.py`, `common/quality.py`, `04_prepare_observations.py` | Agrégation par capteur et par heure, calendrier complet, jointures gauches `validate="one_to_one"`, sommes de `n_readings` contrôlées. Essai sur le 2025-12-01 avec paramètres provisoires : 10 contrôles OK, idempotent. Démonstration : jointure à l'instant exact = 34 % des relevés perdus ; jointure horaire sans agréger = 1 458 745 lignes au lieu de 2 256. | 17 SDS011 sans fichier le 2025-12-01 (installés plus tard ou en panne) : à mesurer sur toute la période. Une table vide sans type faisait échouer l'agrégation : corrigé. |

## Décisions sur les points ouverts

| N° | Point ouvert | Décision | Date | Justification |
| --- | --- | --- | --- | --- |
| 1 | Zone | Stuttgart, rectangle `48.69,9.04,48.87,9.32`, centre météo `48.78,9.18` | 2026-12-07 | 92 emplacements utilisables sur une fenêtre de 5 minutes, au milieu de la cible 50-150 ; ville d'origine du réseau, historique le plus ancien |
| 2 | Période : 6 ou 12 mois | 12 mois, du 2025-12-01 au 2026-11-30 inclus (UTC) | 2026-12-07 | Couvre toutes les saisons ; l'hiver porte l'essentiel des épisodes de particules (chauffage) |
| 3 | Modèles de capteurs retenus | Particules : SDS011 ; climat : BME280, sinon DHT22 | 2026-12-07 | SDS011 = 130 des 133 capteurs de particules de Stuttgart, une seule plage physique ; garder DHT22 conserve environ 60 % des emplacements |
| 4 | Cadence attendue, relevés minimaux par heure, voisins minimaux | à décider | | |
| 5 | Seuil de conformité de la disponibilité | à décider | | |
| 6 | Repère des épisodes de zone | à décider | | |
| 7 | Seuil du drapeau d'humidité ; humidité absente dans Isolation Forest | à décider | | |
| 8 | Dispersion, heures minimales par capteur, combinaison des écarts | à décider | | |
| 9 | Modèle retenu pour l'export principal | à décider | | |
| 10 | Heures de collecte en direct | à décider | | |
| 11 | Extensions | à décider | | |
