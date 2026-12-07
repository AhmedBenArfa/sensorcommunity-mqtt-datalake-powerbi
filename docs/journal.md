# Journal du projet

Une entrée par tâche : date, tâche, décision, difficulté.

| Date | Tâche | Décision | Difficulté |
| --- | --- | --- | --- |
| 2026-12-07 | Mise en place du dépôt : Git, garde-fou des messages de commit, arborescence, `.gitignore`, `config.example.json`, environnement Python, `requirements.txt`, README | Port MQTT **1885**, topics `capteurs/horaire`, `capteurs/brut`, `capteurs/test`, identifiants clients `*_capteurs` : le projet Olist garde 1884, `business/*` et `subscriber_livraisons`, le service Windows de Mosquitto garde 1883. Les deux projets peuvent tourner en même temps. Mêmes versions de bibliothèques que pour Olist, plus `requests` pour les appels HTTP. Graine 42. Points ouverts laissés à `null` dans la configuration : un script s'arrête s'il en a besoin. `User-Agent` : nom du projet + adresse du dépôt GitHub comme contact. | La feuille de route prévoyait le port 1884, déjà pris par Olist : corrigé en 1885 partout. |
| 2026-12-07 | Lecture des sources : `common/api_client.py`, exploration de l'archive et de l'API, `profil_archive.py`, `00_count_zones.py`, dictionnaire des données | Archive : `.csv` à la racine pour 2026, `.csv.gz` sous `/AAAA/` pour les années passées ; fichiers demandés directement par leur nom, sans lister les dossiers. API en UTC (vérifié). Cadence observée 146 à 166 s, à mesurer sur tout le registre. Filtre appelé avec `box` seul, types filtrés en Python. `01_select_sensors.py` prêt : 3 appels espacés de 5 minutes réunis, emplacement retenu s'il est extérieur, avec un seul SDS011 et au moins un capteur de climat (BME280 préféré à DHT22) ; le registre n'est écrit que si l'effectif est dans la cible et ne peut plus être écrasé. | Le serveur a coupé la connexion en listant une journée entière : le client réessaie maintenant les transferts interrompus. Fuseau de l'archive non indiqué : à confirmer par comparaison avec le direct. |

## Décisions sur les points ouverts

| N° | Point ouvert | Décision | Date | Justification |
| --- | --- | --- | --- | --- |
| 1 | Zone | à décider | | |
| 2 | Période : 6 ou 12 mois | à décider | | |
| 3 | Modèles de capteurs retenus | à décider | | |
| 4 | Cadence attendue, relevés minimaux par heure, voisins minimaux | à décider | | |
| 5 | Seuil de conformité de la disponibilité | à décider | | |
| 6 | Repère des épisodes de zone | à décider | | |
| 7 | Seuil du drapeau d'humidité ; humidité absente dans Isolation Forest | à décider | | |
| 8 | Dispersion, heures minimales par capteur, combinaison des écarts | à décider | | |
| 9 | Modèle retenu pour l'export principal | à décider | | |
| 10 | Heures de collecte en direct | à décider | | |
| 11 | Extensions | à décider | | |
