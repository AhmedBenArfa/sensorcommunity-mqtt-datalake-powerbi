# Étape 9 — Export Gold pour Power BI

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Objectif

Donner à Power BI des tables simples, en étoile, qu'il n'a qu'à relier et compter : **Power
BI ne calcule aucun score**, il lit des décisions déjà prises.

## Les fichiers (`<datalake>/gold/export/`)

| Fichier | Une ligne = | Contenu |
| --- | --- | --- |
| `fact_observations.csv` | un emplacement × une heure du rejeu natif retenu | Mesures, relevés, complétude, disponibilité, drapeaux (colonnes 0/1), statut et motif, score, seuil et décision du **modèle retenu** |
| `fact_zone_heure.csv` | une heure | Médiane de zone, emplacements éligibles, météo de la zone (vent, pluie, humidité, température) |
| `comparaison_methodes.csv` | un emplacement × une heure × une méthode | Score, seuil et décision des **deux** méthodes, pour la page de comparaison |
| `fact_observations_direct.csv` | un emplacement × une heure du direct | Mêmes colonnes que `fact_observations` |
| `dim_date.csv` | un jour | Année, mois (nom en français), jour de la semaine, week-end |
| `dim_heure.csv` | une heure de 0 à 23 (UTC) | Libellé, tranche (nuit, matin, après-midi, soir) |
| `dim_capteur.csv` | un emplacement | Capteurs, modèles, latitude, longitude (carte) |
| `export_bilan.json` | — | Effectifs et contrôles de l'export |

Modèle Power BI : `FactObservations` et `FactZoneHeure` reliées à `DimDate` et `DimHeure` ;
`FactObservations` reliée à `DimCapteur`.

## Règles

- **Un seul rejeu, un seul modèle** dans l'export principal ; aucune ligne injectée ni
  directe (invariant 7). Le direct a son propre fichier.
- **La médiane de zone ne se lit que dans `fact_zone_heure`** : la moyenner depuis les
  observations la pondérerait par le nombre de capteurs présents.
- `decision` : `signalee`, `non_signalee`, ou **vide** si l'heure n'est pas évaluée.
- CSV : UTF-8, virgule, point décimal, dates `AAAA-MM-JJ`, horodatages
  `AAAA-MM-JJ HH:MM:SS` en **UTC**, valeur absente = champ vide, 6 chiffres significatifs.
- **Reconstruit entièrement** à chaque lancement (idempotent) ; écriture dans un fichier
  temporaire puis renommage.

## Contrôles bloquants

Clé (emplacement, heure) unique dans les observations et dans le direct ; calendrier complet
(emplacements × heures) ; un seul `run_id`, une seule version de modèle, scénario natif
uniquement ; décision vide si et seulement si l'heure n'est pas évaluée ; intégrité avec
`dim_capteur` et `dim_date` ; médiane de zone unique pour chaque heure ; météo présente pour
chaque heure.

## Essai sur décembre 2025

Gold du rejeu d'essai `essai_decembre`, modèle choisi en option (Isolation Forest) tant que
le point ouvert 9 n'est pas tranché. 9 contrôles OK, 3 secondes, deux exports successifs
donnent des fichiers identiques.

| Fichier | Lignes |
| --- | --- |
| `fact_observations.csv` | 69 936 = 94 emplacements × 744 heures |
| `fact_zone_heure.csv` | 744 |
| `comparaison_methodes.csv` | 139 872 = 2 méthodes × 69 936 |
| `dim_date.csv` / `dim_heure.csv` / `dim_capteur.csv` | 31 / 24 / 94 |
| `fact_observations_direct.csv` | 0 (le direct n'est pas encore en Gold) |

55 225 heures évaluées, 1 135 signalées par Isolation Forest sur le mois.

## Ce qui attend une décision

| Point ouvert | Effet sur l'export |
| --- | --- |
| 5 — Seuil de disponibilité | `is_available` calculé avec 0,8 (valeur de départ) |
| 6 — Repère des épisodes de zone | Pas encore de colonne épisode dans `fact_zone_heure` |
| 9 — Modèle retenu | Choisi en option pour l'essai ; à fixer après l'évaluation |

## Points clés

- **Power BI ne calcule rien de délicat** : il compte des décisions déjà prises.
- **Un modèle en étoile simple** : deux tables de faits, trois dimensions.
- **Reconstruit à l'identique** à chaque lancement, contrôlé avant écriture.
