# Journal du projet

Une entrée par tâche : date, tâche, décision, difficulté.

| Date | Tâche | Décision | Difficulté |
| --- | --- | --- | --- |
| 2026-12-07 | Mise en place du dépôt : Git, garde-fou des messages de commit, arborescence, `.gitignore`, `config.example.json`, environnement Python, `requirements.txt`, README | Port MQTT **1885**, topics `capteurs/horaire`, `capteurs/brut`, `capteurs/test`, identifiants clients `*_capteurs` : le projet Olist garde 1884, `business/*` et `subscriber_livraisons`, le service Windows de Mosquitto garde 1883. Les deux projets peuvent tourner en même temps. Mêmes versions de bibliothèques que pour Olist, plus `requests` pour les appels HTTP. Graine 42. Points ouverts laissés à `null` dans la configuration : un script s'arrête s'il en a besoin. `User-Agent` : nom du projet + adresse du dépôt GitHub comme contact. | La feuille de route prévoyait le port 1884, déjà pris par Olist : corrigé en 1885 partout. |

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
