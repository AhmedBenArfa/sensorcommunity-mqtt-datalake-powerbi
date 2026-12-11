# Étape 6 — Isolation Forest

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Objectif

Second détecteur, complémentaire de la règle statistique : au lieu de regarder deux
variables séparément, il juge **la combinaison** des mesures d'une heure. Une heure peut
être banale sur chaque variable prise seule et pourtant inhabituelle dans son ensemble
(par exemple un niveau très élevé avec un rapport PM2,5/PM10 que l'on ne voit jamais à ce
niveau).

## Le principe, en simple

Un arbre coupe l'ensemble des heures au hasard, une variable et une valeur à la fois,
jusqu'à isoler chaque heure. Une heure ordinaire, entourée de beaucoup d'autres
semblables, demande beaucoup de coupes ; une heure **inhabituelle** est isolée en
quelques coupes. La forêt répète l'opération sur 500 arbres et fait la moyenne.

- **Sans étiquette** : aucune panne n'est connue d'avance, le modèle apprend seulement à
  quoi ressemble une heure ordinaire.
- **Score entre 0 et 1, plus haut = plus inhabituel** (score d'anomalie de l'article
  d'origine, Liu, Ting et Zhou, 2008). Autour de 0,5 : rien de particulier.

## Les cinq variables

| Variable | Définition | Pourquoi |
| --- | --- | --- |
| `log_pm25`, `log_pm10` | ln(1 + médiane horaire) | Les niveaux vont de 1 à plusieurs centaines de µg/m³ : en logarithme, un épisode n'écrase pas tout le reste |
| `pm_ratio` | PM2,5 / PM10 | Signature des particules vues par le capteur |
| `log_ratio_area` | ln((PM2,5 + 1) / (médiane de zone + 1)) | Position du capteur par rapport à la ville à la même heure |
| `completeness` | relevés reçus / relevés attendus | Un capteur qui émet mal mesure souvent mal |

Aucun identifiant de capteur : le modèle juge une heure sur ses mesures, pas sur le nom du
capteur.

## Décision : pas d'humidité (point ouvert n° 7b, 2026-12-09)

| Constat sur décembre 2025 | Valeur |
| --- | --- |
| Heures à 99 % d'humidité ou plus, capteurs BME280 (27 emplacements) | 50 % |
| Heures à 99 % d'humidité ou plus, capteurs DHT22 (55 emplacements) | 66 % |
| Heures évaluables sans humidité | 3 042 sur 55 225 (5,5 %) ; emplacement 83350 : toutes |

- Les capteurs bon marché **saturent** par temps humide : la variable vaut presque toujours
  « 100 » et n'apprend presque rien au modèle.
- La garder aurait obligé à ne pas juger 5,5 % des heures par cette méthode seulement : deux
  périmètres différents pour les deux détecteurs.
- Sans elle, **les deux méthodes jugent exactement les mêmes heures** : un seul dénominateur
  pour le taux d'alertes, l'accord des détecteurs et les pages Power BI.
- L'humidité n'est pas perdue : le drapeau `humidite_elevee` reste dans Silver, Gold et
  l'export, et sera croisé avec les alertes. Elle **explique** une alerte, elle ne la
  déclenche pas (invariant 6).
- À revérifier sur les 12 mois : l'été est moins humide.

## Réglages

| Réglage | Valeur | Pourquoi |
| --- | --- | --- |
| Taille de l'échantillon de chaque arbre | 256 heures | Valeur de l'article d'origine : au-delà, isoler les heures inhabituelles ne devient pas plus facile |
| Nombre d'arbres | **500** | Mesuré ci-dessous : le classement ne doit pas dépendre du hasard |
| Graine | `seed` = 42 | Deux entraînements donnent exactement le même modèle |

**Stabilité du classement selon le nombre d'arbres** (essai de décembre : part des 2 % d'heures
les plus inhabituelles communes à deux graines différentes) :

| Arbres | Graines 42 et 43 | Graines 42 et 44 | Temps (un entraînement + scores) |
| --- | --- | --- | --- |
| 100 (réglage par défaut) | 71,6 % | 72,1 % | 0,2 s |
| 200 | 89,6 % | 90,8 % | 0,4 s |
| 300 | 93,6 % | 93,2 % | 0,6 s |
| **500** | **94,2 %** | **97,5 %** | 1,0 s |
| 1 000 | 98,1 % | 97,3 % | 1,9 s |

Avec 100 arbres, plus d'une heure signalée sur quatre changerait en changeant seulement la
graine : une alerte ne doit pas dépendre d'un tirage. À 500, le classement est stable pour un
coût négligeable ; au-delà, le gain est faible.

## Script

`scripts/07_fit_iforest.py` → `models/iforest.joblib` (le modèle) et `models/features.json`
(variables et définitions, réglages, version de scikit-learn, période, effectifs, quantiles,
stabilité, contrôles, empreinte du registre). Le calcul est dans `common/detectors.py`,
la même fonction servira à Gold.

Contrôles bloquants : variables finies sur toute heure d'apprentissage ; score présent pour
toute heure évaluable et vide pour toute autre ; score entre 0 et 1 ; deux entraînements
donnent exactement les mêmes scores ; le modèle relu depuis le disque donne les mêmes scores.

Le **seuil** n'est pas fixé ici : il le sera sur la validation (script 08).

## Essai sur décembre 2025 (apprentissage du 1er au 19 décembre)

33 647 heures évaluables, 81 emplacements, 6 contrôles OK, environ 3 secondes.

| Période | Heures notées | Score médian | Score maximal |
| --- | --- | --- | --- |
| Apprentissage | 33 647 | 0,436 | 0,747 |
| Validation | 10 951 | 0,427 | 0,719 |
| Test | 10 627 | 0,445 | 0,720 |

Le score se comporte de la même façon sur les périodes jamais vues : le modèle n'a pas
« appris par cœur » l'apprentissage.

**Heures en tête** : l'emplacement 132, d'ordinaire autour de 10 µg/m³ de PM2,5 (médiane), affiche
35 heures au-dessus de 200 µg/m³ (jusqu'à 951), **toutes entre 11 h et 14 h UTC**, alors que la
médiane de zone reste basse. Une répétition à heure fixe évoque une source locale régulière
ou un comportement du capteur : c'est une **heure atypique à examiner**, pas une panne
constatée.

## Entraînement définitif sur les 12 mois (2026-12-11)

420 254 heures évaluables d'apprentissage, 89 emplacements. Contrôles OK : variables finies,
score présent si et seulement si l'heure est évaluable, score entre 0 et 1, deux entraînements
identiques, modèle relu identique.

- Score sur l'apprentissage : médiane 0,431 ; 90e centile 0,547 ; 98e 0,646 ; 99e 0,664.
- Stabilité : avec une autre graine (43), 95,5 % des heures du haut du classement (2 %) restent
  les mêmes.

## Points clés

- **Complémentaire** de la règle : il juge la combinaison des mesures, pas chaque variable seule.
- **Reproductible et stable** : graine fixée, 500 arbres, classement quasi indépendant du hasard.
- **Même périmètre que la règle** : les deux méthodes notent exactement les mêmes heures.
- Modèle définitif entraîné sur les 12 mois, dès la fin du téléchargement.
