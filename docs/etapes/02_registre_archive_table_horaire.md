# Étape 2 — Registre, archive, météo et table horaire

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-07*

## Objectif

Passer des fichiers bruts de l'archive à une **table horaire juste** : une ligne par
emplacement et par heure, sans trou, sans doublon, sans relevé perdu ni multiplié.

## Ce qui a été fait

| Script | Rôle | Résultat |
| --- | --- | --- |
| `01_select_sensors.py` | Registre figé des emplacements de Stuttgart | **94 emplacements** (35 BME280, 59 DHT22), 54 écartés avec motif, 5 contrôles OK |
| `02_download_archive.py` | Téléchargement reprenable de l'archive | 68 620 fichiers attendus ; en cours (plusieurs jours, serveur lent) |
| `03_fetch_weather.py` | Météo horaire de la zone | 8 760 heures sur 8 760, aucune valeur absente |
| `common/features.py` | Agrégation horaire et variables, commune au hors ligne et au direct | — |
| `common/quality.py` | Éligibilité, motifs, drapeaux | — |
| `04_prepare_observations.py` | Table horaire | Essai sur le 2025-12-01 : 10 contrôles OK, sortie identique d'une exécution à l'autre |

## 1. Le registre des capteurs

Trois appels au filtre de zone, espacés de 5 minutes, réunis : un capteur momentanément
silencieux pendant une fenêtre est rattrapé par la suivante (94 emplacements contre 92 sur
un seul appel).

| Motif d'exclusion | Emplacements |
| --- | --- |
| `sans_capteur_climat` | 38 |
| `sans_capteur_particules` | 13 |
| `interieur` | 3 |

Règles : extérieur seulement ; un seul SDS011 ; au moins un capteur de climat, BME280 préféré
à DHT22. Le script refuse d'écraser un registre existant : changer la liste des capteurs
change tous les dénominateurs, donc impose de tout reconstruire.

## 2. L'archive : un téléchargement long et poli

68 620 fichiers (94 emplacements × 2 capteurs × 365 jours). Le serveur, bénévole, répond en
3 à 7 secondes par fichier et coupe parfois les connexions. Le script :

- ne redemande jamais un fichier présent ou déjà constaté absent ;
- note un fichier absent seulement sur une réponse 404, jamais sur une panne ;
- en cas de panne, attend 5 minutes et réessaie le même fichier ;
- tourne dans sa propre fenêtre et écrit son journal dans `work/logs/02_download_archive.log`.

## 3. La table horaire : agréger avant de joindre

Voir `docs/conventions_calcul.md` pour toutes les définitions. Démonstration sur une journée
réelle (2025-12-01) :

| Méthode | Lignes | Effet |
| --- | --- | --- |
| Joindre relevé par relevé, à l'instant exact | 30 881 | 34 % des relevés perdus |
| Joindre sur l'heure sans agréger | 1 458 745 | Lignes multipliées par 31 |
| **Agréger, puis joindre au calendrier** | **2 256** | 94 × 24, aucun relevé perdu |

Contrôles réussis sur l'essai : 46 650 relevés de particules et 45 476 relevés de climat
retrouvés à l'identique après agrégation et après jointure ; clé (emplacement, heure) unique ;
2 256 lignes = 94 × 24.

Ce que l'essai montre déjà (paramètres provisoires, à décider) :

| Motif | Heures |
| --- | --- |
| éligible | 1 740 |
| `heure_silencieuse` | 429 |
| `pm10_nul` | 42 |
| `valeur_hors_plage` | 24 |
| `trop_peu_de_releves` | 21 |

- 17 capteurs de particules n'ont **aucun fichier** le 2025-12-01 : installés plus tard ou en
  panne. Leurs heures sont silencieuses, pas supprimées.
- `valeur_hors_plage` : l'emplacement 7083 est figé à 999,9 / 1 999,9 µg/m³ (capteur saturé).

## Points clés

- **Le calendrier est la colonne vertébrale** : sans lui, un capteur muet disparaîtrait et la
  disponibilité serait surestimée.
- **Les sommes de contrôle** prouvent qu'aucun relevé n'est perdu ni multiplié, comme les
  totaux de prix et de fret dans Olist.
- **Une même fonction** calcule les heures de l'archive et du direct.
