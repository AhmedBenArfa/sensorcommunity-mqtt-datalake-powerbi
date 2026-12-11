# Étape 7 — Seuils de décision

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Objectif

Transformer chaque score en **décision** : une heure est « signalée » ou « non signalée ».
Un score seul ne dit pas où s'arrête l'ordinaire ; le seuil le dit, une fois pour toutes.

## La règle

| Élément | Choix | Pourquoi |
| --- | --- | --- |
| Période | **Validation** uniquement | Références et modèle viennent de l'apprentissage : y fixer le seuil serait trop flatteur. Le test reste fermé |
| Budget | `detection.alert_budget` = 2 % des heures évaluables | Charge d'examen réaliste : environ 2 heures sur 100 à regarder |
| Seuil | 98e centile des scores de validation | Par construction, environ 2 % des heures le dépassent |
| Décision | Signalée si **score > seuil** | Strictement supérieur : une égalité ne déclenche pas d'alerte |
| Heure non évaluable | Décision **vide** | Non évaluée ne veut pas dire normale (invariant 11) |

Le même budget pour les deux méthodes rend leur comparaison juste : à charge égale, laquelle
signale les heures les plus utiles ?

## Gel des seuils

`models/thresholds.json` n'est écrit **qu'une fois**. Si le fichier existe, le script refuse
de le remplacer (vérifié). Changer un seuil après avoir vu le test ou les injections
reviendrait à ajuster le résultat sur ce qu'on veut mesurer. Un nouveau seuil n'est
légitime qu'avec un nouveau registre et de nouveaux modèles, donc une nouvelle version
complète.

`model_version` = empreinte de la règle et du modèle : chaque ligne de Gold dira avec quelle
version elle a été jugée.

## Script

`scripts/08_calibrate_thresholds.py` → `models/thresholds.json` (seuils, part réellement
signalée, heures de validation, `model_version`, date, empreintes du registre, de la règle et
du modèle). La décision est calculée par `common/detectors.py`, la même fonction servira à Gold.

Contrôles bloquants : registre identique à celui des modèles ; aucune heure de test lue ;
score présent pour chaque heure évaluable de validation ; part signalée à moins de 25 % du
budget (soit entre 1,5 et 2,5 %).

## Essai sur décembre 2025 (validation du 20 au 25 décembre)

10 951 heures évaluables, tous les contrôles OK.

| Méthode | Seuil | Heures signalées | Part |
| --- | --- | --- | --- |
| Règle statistique | 3,567 | 219 | 2,00 % |
| Isolation Forest | 0,651 | 219 | 2,00 % |

**Accord des deux méthodes** (information, sur la validation) : 47 heures signalées par les
deux, 172 par la règle seule, 172 par Isolation Forest seul. Elles se complètent :

| | Règle statistique | Isolation Forest |
| --- | --- | --- |
| Emplacements signalés | 12 | 5 |
| PM2,5 médian des heures signalées | 0,5 µg/m³ | 38,4 µg/m³ |
| Écart à la zone (`log_ratio_area`, médiane) | −1,99 (très en dessous de la ville) | +1,48 (très au-dessus) |
| Heures avec au moins 5 capteurs signalés en même temps | 12 | 0 |

- La règle repère surtout des capteurs qui mesurent **trop bas** ou dont le rapport PM2,5/PM10
  ne bouge plus ; Isolation Forest, des capteurs qui mesurent **trop haut** par rapport à la ville.
- Emplacement 5712 : signalé par Isolation Forest à chacune de ses 144 heures de validation,
  capteur à vérifier en priorité.
- **Limite de l'essai** : la validation de décembre ne contient aucun épisode de zone
  (médiane de zone au plus 12,5 µg/m³). Le contrôle « un pic de toute la ville ne devient pas
  une alerte de capteur » sera refait sur les 12 mois, hiver compris.
- Sur un mois, la règle statistique utilise la référence globale pour tous les capteurs
  (moins de 720 heures d'apprentissage) : ses seuils définitifs viendront des 12 mois.

## Seuils définitifs (2026-12-11) — figés

Validation : 137 701 heures évaluables (2026-07-08 → 2026-09-18). Contrôles OK : même registre
que les modèles, test non lu, scores complets, part signalée égale au budget.

| Méthode | Seuil | Heures signalées sur la validation |
| --- | --- | --- |
| Règle statistique | 9,0319 | 2 754 (2,00 %) |
| Isolation Forest | 0,6355 | 2 754 (2,00 %) |

Accord sur la validation : 537 heures signalées par les deux méthodes, 2 217 par la règle
seule, 2 217 par l'Isolation Forest seule. Version des modèles : `v1-42b062200c2f`. Le fichier
`models/thresholds.json` est committé et n'est plus modifié.

## Points clés

- **Seuils fixés sur la validation, figés avant le test.**
- **Même charge** pour les deux méthodes : 2 % des heures évaluables.
- Seuils définitifs calculés une seule fois, sur les 12 mois.
