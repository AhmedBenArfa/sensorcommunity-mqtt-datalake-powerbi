# Étape 9 — Export Gold pour Power BI

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Objectif

Donner à Power BI des tables simples, en étoile, qu'il n'a qu'à relier et compter : **Power
BI ne calcule aucun score**, il lit des décisions déjà prises.

## Les fichiers (`<datalake>/gold/export/`)

| Fichier | Une ligne = | Contenu |
| --- | --- | --- |
| `fact_observations.csv` | un emplacement × une heure du rejeu natif retenu | Mesures, relevés, complétude, disponibilité, drapeaux (colonnes 0/1), statut et motif, score, seuil et décision du **modèle retenu** |
| `fact_zone_heure.csv` | une heure | Médiane de zone, emplacements éligibles, météo de la zone (vent, pluie, humidité, température), moyenne du jour et repère d'épisode (`jour_episode`) |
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

## Deux façons d'écrire les mêmes fichiers

| Qui | Quand | Comment |
| --- | --- | --- |
| Subscriber (11) | À chaque lot, au fil de l'eau | **Ajoute** les nouvelles heures jugées : le direct à `fact_observations_direct.csv`, le rejeu natif retenu (`export.run_id`) à `fact_observations.csv`. Rien pour les injections ni les autres rejeux |
| Script 12 | À la demande | **Reconstruit** tous les exports depuis Gold, à l'identique |

Les deux passent par `common/exports.py` : mêmes colonnes, même format. Test isolé (trois jours
rejoués avec 135 doublons et 3 messages invalides, plus un second rejeu) : 6 768 lignes ajoutées
au fil de l'eau, aucun doublon, aucune ligne du second rejeu, et un contenu **identique** à
celui reconstruit par le script 12. Rien n'est ajouté tant que le modèle retenu (point 9) n'est
pas fixé.

Dans Power BI, il suffit de cliquer sur **Actualiser** pour voir les heures arrivées depuis
la dernière lecture. Ne pas lancer le script 12 pendant un rejeu : il réécrit les fichiers que
le subscriber complète.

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

## Disponibilité et épisodes de zone (points ouverts 5 et 6, décidés le 2026-12-09)

| Indicateur | Règle | Pourquoi |
| --- | --- | --- |
| Heure disponible | Au moins 80 % des relevés attendus | Peu sensible : les heures sont muettes ou presque complètes (75,6 % disponibles en décembre à 0,8 ; 72,5 % à 0,9) |
| Jour en épisode de zone | Moyenne journalière de la médiane de zone > 15 µg/m³ | Niveau-guide OMS 2021 sur 24 h pour les PM2,5 : repère reconnu, indépendant de nos données |

Sur décembre 2025 à février 2026, le repère fait ressortir **un épisode net : 6 jours
consécutifs, du 20 au 25 janvier 2026** (jusqu'à 22,2 µg/m³ en moyenne sur la ville), et aucun
autre jour. C'est un repère de **lecture** : jamais un constat réglementaire, jamais une
étiquette pour les détecteurs.

Reste à décider après l'évaluation : le **modèle retenu** (point 9), choisi en option pour l'essai.

## Export des 12 mois (2026-12-11)

`natif_v1`, règle statistique, modèles `v1-42b062200c2f`. Les 9 contrôles bloquants OK.

| Fichier | Lignes |
| --- | --- |
| `fact_observations.csv` | 823 440 |
| `fact_zone_heure.csv` | 8 760 |
| `comparaison_methodes.csv` | 1 646 880 (2 méthodes × 823 440) |
| `fact_observations_direct.csv` | 94 au moment de l'export (s'allonge d'une heure à chaque heure du direct) |
| `dim_date.csv`, `dim_heure.csv`, `dim_capteur.csv` | 366, 24, 94 |

705 327 heures évaluées, 9 577 signalées par la règle statistique (1,36 % sur l'année entière,
apprentissage compris). 10 jours en épisode de zone : 20 au 25 janvier, 21 mars, 7, 8 et
29 novembre 2026. Le paramètre `DossierExport` du rapport pointe désormais sur
`datalake\gold\export` ; il suffit d'Actualiser.

## Points clés

- **Power BI ne calcule rien de délicat** : il compte des décisions déjà prises.
- **Un modèle en étoile simple** : deux tables de faits, trois dimensions.
- **Reconstruit à l'identique** à chaque lancement, contrôlé avant écriture.
