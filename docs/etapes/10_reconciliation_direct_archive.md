# Étape 10 — Réconciliation du direct avec l'archive

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Question

Le direct capte-t-il bien les relevés que l'archive publiera le lendemain, et l'heure qu'il
en tire est-elle celle que l'archive aurait donnée ? Au passage : dans quel fuseau horaire
l'archive est-elle écrite ?

## Méthode (`scripts/15_measure_pipeline.py`)

Jour comparé : le **2026-12-08**, journée UTC complète de la collecte `direct_essai_1`.
L'archive de ce jour, publiée le lendemain, est téléchargée à part
(`02_download_archive.py --dates 2026-12-08 --hors-periode`) : 188 fichiers, aucun absent.

1. Relevés du direct : Bronze brut, capteurs du registre, un relevé par identifiant de mesure.
2. Relevés de l'archive : lus avec la fonction du script 04.
3. Appariement par (capteur, horodatage) sous cinq hypothèses de fuseau (−2 h à +2 h).
4. Capteur par capteur : relevés communs, propres à chaque source, valeurs identiques.
5. Heure par heure : nombre de relevés et PM2,5 médian de Silver comparés à l'agrégat
   horaire de l'archive, calculé avec la fonction commune.

Lecture seule : rien n'est écrit dans le Data Lake. Résultat dans
`results/reconciliation_direct_archive.json`.

Avant d'utiliser les vraies données, l'outil a été testé sur une archive fabriquée à partir
du direct : 100 % des relevés appariés ; décalée d'une heure, l'archive est bien reconnue
comme décalée.

## Résultats

**L'archive est en UTC.** Seul le décalage nul apparie les relevés :

| Décalage testé | −2 h | −1 h | **0** | +1 h | +2 h |
| --- | --- | --- | --- | --- | --- |
| Relevés de particules appariés | 1 547 | 1 581 | **58 456** | 1 581 | 1 548 |

(Les quelques appariements des autres décalages sont des coïncidences : un capteur émet
toutes les 2 à 3 minutes, certains instants se retrouvent une heure plus tôt ou plus tard.)

**Le direct capte 99,6 % de l'archive et n'invente rien :**

| | Particules | Climat |
| --- | --- | --- |
| Relevés de l'archive du jour | 58 716 | 58 671 |
| Relevés captés en direct | 58 456 | 58 414 |
| Communs | 58 456 (99,6 %) | 58 414 (99,6 %) |
| Présents en direct mais absents de l'archive | **0** | **0** |
| Valeurs identiques sur les communs | 58 456 (toutes) | 58 411 |

- **Les 260 relevés manqués** avaient entre 2 et 110 secondes au moment de l'appel suivant,
  jamais plus de 5 minutes. Explication probable : l'API ne les servait pas encore à cet
  appel, et ils étaient sortis de sa fenêtre de 5 minutes au suivant. Le collecteur appelait
  bien toutes les 300 s ; c'est une limite de l'API en direct, pas une perte du pipeline.
- **Les 3 valeurs de climat différentes** : humidité absente dans la réponse de l'API, présente
  dans l'archive (température identique). Le direct avait moins d'information, il n'en a pas
  inventé.

**L'heure du direct est celle de l'archive, à un relevé près :**

| Contrôle sur 2 256 heures (94 emplacements × 24) | Résultat |
| --- | --- |
| Même nombre de relevés | 2 022 heures |
| 1 à 4 relevés de moins en direct (sur environ 25) | 234 heures |
| Relevés en plus en direct | 0 heure |
| Même PM2,5 médian | 2 086 heures |
| Écart de PM2,5 médian, 95e centile | 0,035 µg/m³ |
| Écart de PM2,5 médian, maximum | 1,1 µg/m³ |

## Ce que ça prouve

- Le direct et l'historique sont **comparables** : même fuseau, mêmes valeurs, même calcul
  horaire. Un modèle appris sur l'archive peut juger les heures du direct.
- Le direct est **légèrement incomplet** (0,4 % des relevés), jamais faux : sa complétude
  est à peine plus basse que celle de l'archive.
- La table horaire de l'archive (script 04) traitait déjà les horodatages comme UTC : ce
  choix est maintenant **vérifié**.
