# Étape 14 — Mesures du pipeline (latence, débit, délai du direct)

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

> Depuis le 2026-12-11, les messages passent par **Kafka** et non plus par Mosquitto (voir l'étape 15) :
> cette fiche décrit l'étape telle qu'elle a été réalisée et vérifiée à l'époque.

## Ce qu'on mesure

`scripts/15_measure_pipeline.py` a trois modes ; chacun met à jour sa section de
`results/mesures_pipeline.json` sans toucher aux autres :

| Mode | Mesure | Calcul |
| --- | --- | --- |
| `--rejeu RUN_ID` | Latence de décision | `decided_at − published_at` : de l'émission par le publisher à la décision écrite en Gold |
| | Transport MQTT | `received_at − published_at` : broker et réception par le subscriber |
| | Débit | messages / durée de publication, et messages / durée de bout en bout |
| | Bilan | messages reçus en Bronze, rejetés, retenus en Silver, jugés en Gold, doublons écartés |
| `--direct RUN_ID` | Délai du direct | de la fin de l'heure observée à son arrivée en Silver, puis à sa décision en Gold |
| `--reconcilier RUN_ID --jour J` | Réconciliation avec l'archive | voir l'étape 10 |

```powershell
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --rejeu natif_v1
.\env\Scripts\python.exe scripts\15_measure_pipeline.py --config config\config.json --direct direct_essai_1
```

## Rejeu (essai de décembre 2025, 69 936 messages, à travers Mosquitto)

| | Cadence normale (500 msg/s) | Montée en cadence (2 000 msg/s) |
| --- | --- | --- |
| Messages Bronze / Silver / Gold | 69 936 / 69 936 / 69 936 | 69 936 / 69 936 / 69 936 |
| Pertes, rejets | 0, 0 | 0, 0 |
| Latence de décision, médiane | 2,6 s | 2,9 s |
| Latence de décision, 95e centile | 4,9 s | 5,1 s |
| Transport MQTT, 95e centile | < 0,01 s | 0,17 s |
| Débit de bout en bout | 485 msg/s | 1 801 msg/s |
| Durée totale | 144 s | 39 s |

Lecture :

- **La latence vient presque entièrement de l'écriture par lots** (`lake.batch_seconds` = 5 s) : un
  message attend en moyenne la moitié d'un lot avant d'être écrit, d'où une médiane autour de 2,5 s et
  un maximum juste au-dessus de 5 s. Le transport par Mosquitto est quasi instantané.
- **Le débit suit la cadence demandée au publisher** : à 500 msg/s, le pipeline n'est pas le facteur
  limitant. Quatre fois plus vite, il suit encore (1 800 msg/s de bout en bout) sans perte et sans
  allonger la latence.
- **Montée en cadence sans effet sur les décisions** : scores, décisions et motifs du rejeu à
  2 000 msg/s identiques, ligne à ligne, à ceux du rejeu à 500 msg/s.

## Direct (collecte `direct_essai_1`, au 2026-12-09)

| | Valeur |
| --- | --- |
| Heures publiées | 34 (du 2026-12-07 23 h au 2026-12-09 17 h UTC, hors heures non couvertes) |
| Lignes par heure | 94, toujours (calendrier complet, heures silencieuses comprises) |
| Délai fin de l'heure → Silver, médiane | 710 s (11 min 50 s) |
| Délai fin de l'heure → Silver, 95e centile | 787 s |
| Délai fin de l'heure → Gold | pas encore mesurable : les modèles définitifs viendront avec les 12 mois |

Lecture : le délai est volontaire. Le collecteur attend `close_grace_minutes` (10 min) après la fin
de l'heure pour laisser arriver les derniers relevés, puis publie au cycle d'appel suivant (toutes
les 5 min) : d'où un délai entre 10 et 15 minutes. Le passage par Mosquitto jusqu'à Silver ajoute
quelques secondes.
