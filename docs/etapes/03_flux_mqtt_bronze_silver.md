# Étape 3 — Flux MQTT jusqu'à Bronze et Silver

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-07*

> Depuis le 2026-12-11, les messages passent par **Kafka** et non plus par Mosquitto (voir l'étape 15) :
> cette fiche décrit l'étape telle qu'elle a été réalisée et vérifiée à l'époque.

## Objectif

Faire passer les observations **réellement par Mosquitto** (port 1885) et les ranger dans le
Data Lake : Bronze garde tout, Silver garde une ligne contrôlée par observation. Deux
sources alimentent le même canal : le **rejeu** de l'historique et la **collecte en direct**.

## Ce qui a été fait

| Élément | Rôle |
| --- | --- |
| `common/quality.py` | Contrat du message, validation à la réception, éligibilité, motifs, drapeaux |
| `common/lake_io.py` | Chemins et écritures par lots du Data Lake |
| `09_publisher.py` | Rejeu de la table horaire, dans l'ordre des heures |
| `10_collector_live.py` | Appel de l'API toutes les 5 minutes, relevés bruts et heures closes publiés |
| `11_subscriber.py` | Bronze (deux canaux), rejets, Silver |

## 1. Deux canaux

| Canal | Émetteur | Contenu | Va jusqu'à |
| --- | --- | --- | --- |
| `capteurs/horaire` | Publisher (rejeu) et collecteur (direct) | Une heure close d'un emplacement | Bronze → Silver (→ Gold à l'étape suivante) |
| `capteurs/brut` | Collecteur | Le relevé de l'API inchangé, enveloppé avec `run_id` et `published_at` | Bronze seulement |

Le subscriber ne fait **aucune différence** entre une heure rejouée et une heure du direct :
même contrat, mêmes contrôles, même calcul.

## 2. Le contrat du message horaire

`event_id`, `run_id`, `scenario`, `location_id`, `hour_utc`, `published_at`, `pm25_median`,
`pm10_median`, `n_readings`, `max_gap_min`, `humidity_median`, `temperature_median`,
`area_pm25_median`, `area_n_sensors`.

- `event_id = run_id:location_id:hour_utc` : déterministe, la même heure republiée garde le
  même identifiant, ce qui permet de reconnaître un doublon.
- Une mesure absente est envoyée `null`, jamais `NaN` ni 0.
- Jamais dans un message : variable dérivée, statut de qualité, score, indicateur d'injection.

## 3. Rejet, non évaluée, évaluée

| Niveau | Cas | Destination |
| --- | --- | --- |
| **Rejet** | Texte non JSON, champ obligatoire absent, type illisible, `event_id` incohérent, emplacement hors registre | `bronze/rejets/` avec motif ; le flux continue |
| **Non évaluée** | Message lisible mais heure inutilisable (silencieuse, trop peu de relevés, hors plage, PM10 nul, voisinage insuffisant) | Silver, `quality_status = non_evaluee`, motif |
| **Évaluée** | Tout le reste | Silver, `quality_status = ok` |

## 4. Une seule façon de juger une heure

Le jugement d'une heure (complétude, rapport PM2,5/PM10, écart à la zone, motif, drapeaux)
est fait par **une seule fonction**, `quality.assess_hours`, appelée par la préparation hors
ligne et par Silver. De même, le collecteur calcule ses heures avec les fonctions du script 04
(agrégation par capteur, calendrier, jointures, médiane de zone).

## 5. Tests réalisés hors broker (2026-12-07)

| Test | Résultat |
| --- | --- |
| Parcours d'une journée (2 256 observations) + 22 doublons + 3 messages invalides | 2 281 reçus = 2 256 + 22 + 3 ; 2 256 lignes en Silver, `event_id` uniques ; 3 rejets motivés |
| Reprise : messages renvoyés après redémarrage | Tous reconnus comme doublons, rien n'est réécrit |
| Silver comparé à la table hors ligne, heure par heure | Motifs, statuts, drapeaux, complétude, rapports : **identiques** |
| Collecteur sur trois vraies réponses de l'API | 423, 406 puis 404 nouveaux relevés ; une réponse renvoyée donne 0 nouveau |
| Heure du direct comparée à une heure rejouée | Mêmes champs, acceptée par le subscriber |

## 6. Tests à travers Mosquitto, port 1885 (2026-12-07)

Broker lancé à la main ; le broker d'Olist peut tourner en même temps sur 1884.

| Test | Commande (résumé) | Résultat |
| --- | --- | --- |
| Broker | `mosquitto_pub` / `mosquitto_sub` sur `capteurs/test` | `capteurs/test bonjour` reçu |
| Parcours + doublon + rejet | `09_publisher.py --run-id test_parcours --rate 200 --duplicate-every 100 --send-invalid` sur la journée du 2025-12-01 | 2 281 émis, 2 281 confirmés par le broker ; 2 281 reçus = 2 256 en Silver + 22 doublons + 3 rejets ; Bronze 2 280 lignes + 1 message illisible rangé sous `run_id=inconnu` ; 1 740 heures évaluables, comme hors ligne |
| Coupure | 300 observations publiées subscriber arrêté, puis subscriber relancé | Session retrouvée sur le broker ; 300 reçus, 300 en Silver |
| Reprise | Les mêmes 300 republiées | « 300 event_id déjà présents » ; 300 doublons, rien de réécrit |
| Direct | `10_collector_live.py --run-id direct_essai_1` | 1er cycle : 563 relevés reçus de l'API, 425 du registre publiés sur `capteurs/brut` et écrits en Bronze en quelques secondes |

Suivi d'un emplacement de Bronze à Silver : l'emplacement 65 (SDS011 bloqué à zéro, humidité
saturée) arrive en Silver avec `quality_status = non_evaluee`, motif `pm10_nul`, drapeau
`humidite_elevee`.

Bilans : `results/publisher_test_parcours.json`, `results/subscriber_test_parcours.json`,
`results/publisher_test_coupure.json`, `results/subscriber_test_coupure.json`.

## 7. Bronze se prolonge, Mosquitto transporte

- Mosquitto ne garde rien durablement ; c'est le subscriber qui écrit le Data Lake sur le
  disque. Fermer le broker n'efface ni Bronze ni Silver.
- Bronze est un journal en **ajout seul** : chaque lot ajoute ses lignes à la fin du fichier
  de son rejeu. Relancer avec le même `run_id` prolonge la même partition ; un nouveau
  `run_id` en ouvre une autre.
- Le rejeu historique remplit sa partition une fois ; le direct allonge la sienne d'une heure
  (94 lignes) à chaque heure complète, et la partition brute d'environ 400 relevés toutes
  les 5 minutes.
- Si Mosquitto s'arrête, le collecteur ne s'arrête pas : il continue de remplir ses tampons,
  garde les relevés bruts en file et publie les heures closes dès que le broker revient.

## 8. Décision : heures de collecte en direct

En continu pendant le téléchargement de l'archive (au moins la journée complète du
2026-12-08, à comparer avec l'archive publiée le 2026-12-09), puis par sessions d'au moins
2 heures pour la démonstration. Pendant la collecte continue, la mise en veille du poste
est désactivée.

## Points clés

- **Bronze garde tout**, doublons et messages illisibles compris : on peut toujours rejouer.
- **Silver garde une ligne par `event_id`** : une heure n'est jamais comptée deux fois.
- **Le direct et le rejeu suivent le même chemin**, avec le même calcul : le modèle verra les
  mêmes variables dans les deux cas.
- **Le collecteur n'écrit jamais dans le Data Lake** : seul le subscriber le fait.
