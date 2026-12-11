# Étape 4 — Découpage chronologique des périodes

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-08*

## Objectif

Partager la table horaire en trois périodes, **dans l'ordre du temps** : apprentissage
(60 %), validation (20 %), test (20 %). Chaque période a un seul rôle :

| Période | Sert à | Ne sert jamais à |
| --- | --- | --- |
| Apprentissage | Références par capteur (règle statistique), entraînement d'Isolation Forest | Fixer un seuil, juger le résultat |
| Validation | Fixer le seuil de chaque méthode (environ 2 % d'heures signalées) | Apprendre une référence |
| Test | Bilan final, une seule fois, seuils déjà figés | Ajuster quoi que ce soit |

## Règles retenues

- **Chronologique, jamais aléatoire.** En exploitation, le gestionnaire juge l'heure qui vient
  avec ce qu'il a appris du passé. Un tirage au hasard mélangerait des heures voisines entre
  apprentissage et test : le modèle « reconnaîtrait » des situations déjà vues et le bilan
  serait trop flatteur.
- **Un jour UTC reste entier.** Aucune heure d'un même jour ne sert à la fois à apprendre et à
  juger.
- **Parts calculées sur les lignes de la table.** Le calendrier étant complet (chaque
  emplacement a 24 lignes par jour), chaque jour pèse le même poids : la coupure revient à
  partager les jours. La part d'**heures évaluables** de chaque période est publiée à côté,
  parce que c'est sur elles que les modèles apprennent et que les seuils se fixent.
- **Empreinte du registre** (SHA-256) écrite dans le manifeste : on pourra prouver que les
  modèles ont été appris sur le même registre que celui de l'export.

## Script

`scripts/05_split_periods.py` : lit `work/observations_prepared.parquet`, écrit
`work/observations_split.parquet` (la même table + colonne `periode`) et
`models/manifest_periodes.json`. Option `--essai DOSSIER` pour une table d'essai.

Contrôles bloquants : lignes conservées ; chaque ligne a une période ; aucun jour partagé ;
périodes dans l'ordre ; parts à au plus un jour de la cible.

## Essai sur décembre 2025 (2026-12-08)

Le mois de décembre 2025 était entièrement téléchargé : la table horaire a d'abord été
construite sur le mois (script 04), puis découpée.

**Table horaire du mois (script 04, `--essai 2025-12-01 2025-12-31`)** — 10 contrôles OK, en 80 s :

| Effectif | Valeur |
| --- | --- |
| Lignes | 69 936 = 94 emplacements × 744 heures |
| Relevés de particules conservés | 1 479 483 (2 451 fichiers) |
| Relevés de climat conservés | 1 425 065 (2 348 fichiers) |
| Heures silencieuses gardées | 12 063 |
| Heures évaluables | 55 225 |
| Emplacements éligibles par heure | 67 au minimum, 74 en médiane : jamais sous le seuil de 10 |

**Découpage (script 05, `--essai work\essai_mois`)** — 5 contrôles OK, idempotent :

| Période | Jours | Lignes | Heures évaluables |
| --- | --- | --- | --- |
| Apprentissage | 1er au 19 décembre (19 jours) | 42 864 (61,3 %) | 33 647 (60,9 %) |
| Validation | 20 au 25 décembre (6 jours) | 13 536 (19,4 %) | 10 951 (19,8 %) |
| Test | 26 au 31 décembre (6 jours) | 13 536 (19,4 %) | 10 627 (19,2 %) |

Sur un mois, un jour pèse 3,2 % : les parts ne peuvent pas tomber exactement sur 60 / 20 / 20.
Sur 12 mois, un jour pèsera 0,27 %.

## Ce que l'essai du mois apprend déjà

| Constat | Effectif | Conséquence |
| --- | --- | --- |
| Emplacements muets tout le mois | 8 sur 94 | Actifs aujourd'hui (registre construit sur le direct) mais sans historique en décembre 2025 : probablement installés plus tard. À trancher avec Ahmed une fois l'année complète téléchargée |
| Emplacements qui commencent en cours de mois | 9 | Même question, à l'échelle de l'année |
| Capteur bloqué à zéro (emplacement 65) | 687 heures sur 744 en `pm10_nul` | Jamais évalué par les détecteurs (PM10 nul) : il apparaîtra dans les effectifs de contrôle, pas dans les alertes |
| Valeurs hors plage | 2 emplacements, jusqu'à 1 999,9 µg/m³ | Valeur de saturation du SDS011 : gardée en Silver avec le motif `valeur_hors_plage` |

## Exécution sur les 12 mois (2026-12-11)

823 440 lignes, 365 jours. Contrôles OK : lignes conservées, une période par ligne, aucun jour
partagé, périodes dans l'ordre, parts égales à la cible.

| Période | Dates (UTC) | Jours | Lignes | Heures évaluables |
| --- | --- | --- | --- | --- |
| Apprentissage | 2025-12-01 → 2026-07-07 | 219 | 494 064 (60,0 %) | 420 254 (59,6 %) |
| Validation | 2026-07-08 → 2026-09-18 | 73 | 164 688 (20,0 %) | 137 701 (19,5 %) |
| Test | 2026-09-19 → 2026-11-30 | 73 | 164 688 (20,0 %) | 147 372 (20,9 %) |

Conséquence à garder en tête : l'apprentissage couvre l'hiver et le printemps, la validation
l'été, le test l'automne. Les seuils sont donc calibrés sur une saison calme en particules.

## Points clés

- **On apprend sur le passé, on juge sur l'avenir.**
- **Le test reste fermé** jusqu'au bilan final : les seuils sont figés avant de l'ouvrir.
- Le découpage définitif sera fait sur les 12 mois, dès la fin du téléchargement.
