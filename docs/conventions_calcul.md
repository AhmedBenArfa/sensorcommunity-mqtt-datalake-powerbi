# Conventions de calcul

Toutes les variables sont calculées par `scripts/common/features.py`, utilisé à la fois hors
ligne (script 04) et en direct (script 10) : une heure de l'archive et une heure du direct
sont calculées exactement de la même façon. Les règles de qualité sont dans
`scripts/common/quality.py`, partagé par le script 04 et le subscriber.

## Temps

- Tout horodatage est en **UTC**. L'API en direct est en UTC (vérifié). L'archive n'indique
  pas de fuseau : elle est traitée comme UTC, à confirmer par la réconciliation direct / archive.
- Une heure est l'intervalle **[HH:00:00, HH+1:00:00[** ; `hour_utc` porte son début.
- La période est du `period.start` 00:00 au `period.end` 23:59:59 UTC, bornes incluses :
  8 760 heures pour décembre 2025 à novembre 2026.

## Agrégation horaire d'un capteur

| Variable | Définition |
| --- | --- |
| `pm25_median`, `pm10_median` | Médiane des relevés `P2` et `P1` de l'heure, en µg/m³ |
| `humidity_median`, `temperature_median` | Médiane des relevés du capteur de climat de l'heure |
| `n_readings` | Nombre de relevés **reçus** du capteur de particules dans l'heure (même si une valeur y est vide) |
| `climate_n_readings` | Idem pour le capteur de climat (table de travail uniquement) |
| `max_gap_min` | Plus long silence de l'heure, en minutes, **bords compris** : début de l'heure → 1er relevé, écarts entre relevés, dernier relevé → fin de l'heure. Heure sans relevé : 60 |

- La **médiane** plutôt que la moyenne : un relevé aberrant isolé ne déplace pas la valeur de
  l'heure.
- Une valeur vide est ignorée par la médiane, jamais remplacée. Une valeur illisible devient
  vide et est comptée. Un doublon exact (même capteur, même instant, mêmes valeurs) est retiré
  et compté.

## Jointure particules / climat

1. Agréger **chaque capteur** par heure.
2. Contrôler l'unicité de (capteur, heure) dans chaque agrégat.
3. Construire le **calendrier** : chaque emplacement du registre × chaque heure de la période.
4. Joindre au calendrier l'agrégat des particules puis celui du climat sur (emplacement,
   heure), jointures **gauches** avec `validate="one_to_one"`.
5. Contrôler : lignes = emplacements × heures ; somme des `n_readings` identique avant et
   après chaque jointure.

Mesure sur la journée du 2025-12-01 (46 650 relevés de particules) :

| Méthode | Lignes | Effet |
| --- | --- | --- |
| Jointure relevé par relevé, à l'instant exact | 30 881 | 34 % des relevés perdus |
| Jointure sur l'heure sans agréger | 1 458 745 | Lignes multipliées par 31 |
| **Agréger puis joindre au calendrier** | **2 256** | 94 × 24, aucun relevé perdu |

## Variables dérivées

| Variable | Définition |
| --- | --- |
| `completeness` | `n_readings` / (3600 / `aggregation.expected_interval_seconds`), plafonnée à 1 |
| `is_available` | 1 si `completeness` ≥ `indicators.availability_threshold`, 0 sinon |
| `pm_ratio` | `pm25_median / pm10_median` ; vide si PM10 nul ou absent |
| `area_pm25_median` | Médiane de `pm25_median` des emplacements **éligibles de base** de la même heure |
| `area_n_sensors` | Nombre de ces emplacements éligibles |
| `log_ratio_area` | ln((`pm25_median` + 1) / (`area_pm25_median` + 1)) : 0 = comme les voisins, > 0 plus haut, < 0 plus bas |

La médiane de zone est calculée **une fois par heure** et rangée dans sa propre table
(`work/zone_hour.parquet`, puis `FactZoneHeure`) : la moyenner depuis la table des capteurs
la pondérerait par le nombre de capteurs.

## Éligibilité et motifs

Tests dans cet ordre ; le premier qui s'applique donne le motif :

| Ordre | Motif | Condition |
| --- | --- | --- |
| 1 | `heure_silencieuse` | `n_readings` = 0 |
| 2 | `trop_peu_de_releves` | `n_readings` < `aggregation.min_readings` |
| 3 | `valeur_non_finie` | PM2,5 ou PM10 vide ou infini |
| 4 | `valeur_hors_plage` | PM2,5 ou PM10 hors de [`quality.pm_min`, `quality.pm_max`] = [0 ; 999,9] µg/m³, plage de mesure de la fiche technique du SDS011 |
| 5 | `pm10_nul` | PM10 ≤ 0 |
| — | *(éligible de base)* | Aucun des motifs ci-dessus : entre dans la médiane de zone |
| 6 | `voisinage_insuffisant` | `area_n_sensors` < `aggregation.min_area_sensors` |

- Une heure non éligible reste dans la table avec son motif : `quality_status = non_evaluee`.
- Un niveau très élevé **dans** la plage physique reste éligible : c'est un signal.

## Drapeaux (aide à la lecture, ne bloquent rien)

| Drapeau | Condition |
| --- | --- |
| `humidite_elevee` | `humidity_median` > `quality.humidity_flag` |
| `climat_absent` | Humidité et température vides |
| `releves_incomplets` | Au moins un relevé, mais `completeness` < seuil de disponibilité |

Plusieurs drapeaux sont séparés par `|`.

## Découpage des périodes

Chronologique, par jours UTC entiers ; deux dates de coupure approchant 60 / 20 / 20 % des
lignes de la table (`split.*`). Apprentissage : références et modèle ; validation : seuils ;
test : bilan final uniquement.

## Règle statistique (`common/detectors.py`)

Pour chaque emplacement et chaque variable (`log_ratio_area`, `pm_ratio`), sur ses heures
évaluables d'apprentissage : médiane et MAD.

```
écart = |valeur - médiane| / (1,4826 × MAD)
score_stat = max(écart log_ratio_area, écart pm_ratio)
```

Référence globale si moins de `detection.min_sensor_hours` (720) heures, dispersion nulle ou
aucune heure d'apprentissage. Score vide pour une heure non évaluable.

## Isolation Forest (`common/detectors.py`)

Variables, aucun identifiant :

| Variable | Définition |
| --- | --- |
| `log_pm25` | ln(1 + `pm25_median`) |
| `log_pm10` | ln(1 + `pm10_median`) |
| `pm_ratio` | `pm25_median / pm10_median` |
| `log_ratio_area` | ln((`pm25_median` + 1) / (`area_pm25_median` + 1)) |
| `completeness` | `n_readings` / relevés attendus, plafonné à 1 |

Humidité non utilisée (point ouvert 7b) : elle reste le drapeau `humidite_elevee`.
500 arbres, 256 heures par arbre, `random_state` = `seed`. Entraînement sur les heures
évaluables d'apprentissage. `score_iforest` = opposé de `score_samples` de scikit-learn,
entre 0 et 1, plus haut = plus inhabituel. Score vide pour une heure non évaluable.

## Seuils et décision (`08_calibrate_thresholds.py`, `common/detectors.py`)

Pour chaque méthode : seuil = quantile (1 − `detection.alert_budget`) des scores des heures
évaluables de **validation**. Décision : `signalee` si score > seuil, `non_signalee` sinon,
vide si l'heure n'est pas évaluée. `models/thresholds.json` n'est jamais remplacé une fois
écrit. `model_version` = `v1-` + 12 premiers caractères de l'empreinte SHA-256 de la règle et
du modèle.

## Gold (`11_subscriber.py`, `common/detectors.py`)

Gold = Silver + `score_stat`, `flag_stat`, `threshold_stat`, `score_iforest`, `flag_iforest`,
`threshold_iforest`, `model_version`, `evaluated`, `decided_at`. `flag_*` : vrai = signalée,
faux = non signalée, vide = non évaluée. Les modèles ne sont chargés que si le registre et les
fichiers de la règle et du modèle sont exactement ceux enregistrés dans `thresholds.json`.

## Indicateurs métier (hors modèle)

- `is_available` = 1 si `completeness` ≥ `indicators.availability_threshold` (0,8), 0 sinon.
- Épisode de zone (`12_export_gold.py`, `fact_zone_heure.csv`) : `zone_pm25_moyenne_jour` =
  moyenne des médianes de zone horaires du jour UTC ; `jour_episode` = 1 si elle dépasse
  `indicators.episode_reference` (15 µg/m³, niveau-guide OMS 2021 sur 24 h pour les PM2,5).
  Repère de lecture, jamais un constat réglementaire ni une étiquette pour les détecteurs.

