# Étape 8 — Gold : scores et décisions dans le flux

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

> Depuis le 2026-12-11, les messages passent par **Kafka** et non plus par Mosquitto (voir l'étape 15) :
> cette fiche décrit l'étape telle qu'elle a été réalisée et vérifiée à l'époque.

## Objectif

Chaque heure reçue par MQTT est jugée **au fil de l'eau** : le subscriber ajoute à la ligne
Silver les scores des deux méthodes, leurs seuils figés et leurs décisions, puis l'écrit en
Gold avec l'instant de la décision. C'est la couche que liront les exports Power BI.

```
capteurs/horaire → Bronze → validation → Silver → Gold (scores, seuils, décisions, decided_at)
```

## Colonnes ajoutées à Silver

| Colonne | Contenu |
| --- | --- |
| `score_stat`, `threshold_stat`, `flag_stat` | Règle statistique : score, seuil figé, décision (vrai = signalée) |
| `score_iforest`, `threshold_iforest`, `flag_iforest` | Isolation Forest : idem |
| `model_version` | Version des modèles qui ont jugé l'heure (empreinte de la règle et du modèle) |
| `evaluated` | Vrai si l'heure est évaluable ; sinon scores et décisions **vides** |
| `decided_at` | Instant UTC de la décision |

## Garde-fous au démarrage du subscriber

| Situation | Comportement |
| --- | --- |
| Modèles absents (pas encore entraînés) | Gold désactivé, annoncé à l'écran ; Bronze et Silver continuent |
| Registre différent de celui des modèles | Arrêt : juger avec les modèles d'un autre registre serait faux |
| Règle ou modèle modifiés depuis la fixation des seuils | Arrêt : les seuils ne valent que pour la règle et le modèle exacts sur lesquels ils ont été fixés |

Les trois cas ont été vérifiés. Le calcul est celui de `common/detectors.py`, déjà utilisé
par les scripts 06, 07 et 08 : aucune seconde version du calcul n'existe.

## Essai : décembre 2025 rejoué à travers Mosquitto

Rejeu **isolé** du direct en cours : configuration d'essai (`work/essai_mois/config_essai.json`)
avec ses propres topics (`capteurs_essai/...`), identifiants clients, Data Lake
(`work/essai_mois/datalake/`) et modèles d'essai. Le subscriber du direct n'a rien reçu.

| Contrôle | Résultat |
| --- | --- |
| Messages publiés et confirmés par le broker | 69 936 / 69 936 en 140 s |
| Lignes Gold | 69 936 = Silver, un `event_id` par ligne |
| Score et décision vides ⇔ heure non évaluée | Oui, sans exception |
| Scores Gold comparés au calcul hors ligne | Écart maximal 0,0 pour les deux méthodes |
| Heures signalées sur la validation | 219 et 219, exactement l'annonce du script 08 |
| Latence publication → décision | 2,6 s en médiane, 4,9 s au 95e centile |

Le passage par MQTT ne change rien au jugement : une heure rejouée reçoit exactement le
score qu'elle aurait hors ligne.

## Le direct

Le subscriber du direct tourne sans modèles définitifs : ses heures vont en Silver, pas
encore en Gold. Une fois les modèles et les seuils définitifs figés (après les 12 mois), il
suffit de **relancer le subscriber** : chaque nouvelle heure du direct sera jugée.
Les heures du direct déjà en Silver seront jugées en reprenant Silver, avec un `decided_at`
honnête (le moment réel de la décision).

## Rejeu des 12 mois à travers Kafka (2026-12-11)

Modèles `v1-42b062200c2f`, modèle retenu pour l'export : règle statistique (point 9).

- Publisher `natif_v1` : 823 440 observations émises, **823 440 confirmées par Kafka**, aucune
  refusée, en 1 647 s (environ 500 par seconde).
- Subscriber : aucun retard restant (`LAG` 0 sur les trois partitions) ; Silver et Gold
  contiennent chacun **823 440 lignes**, 823 440 `event_id` distincts.
- Direct : première heure arrivée en Gold le 2026-12-11 à 19:10 UTC (heure 18:00 UTC, 94 lignes,
  5 non évaluées, 89 non signalées). Les heures du direct reçues avant le gel des modèles
  restent en Silver.

## Points clés

- **Une seule fonction de jugement**, hors ligne comme dans le flux.
- **Seuils figés** et vérifiés à chaque démarrage.
- **Non évaluée ≠ normale** : score et décision vides, jamais 0 ni « non signalée ».
