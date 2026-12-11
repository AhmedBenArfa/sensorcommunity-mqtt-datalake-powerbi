# Étape 5 — Règle statistique

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-08*

## Objectif

Premier détecteur : pour chaque capteur, apprendre son **comportement habituel** sur la
période d'apprentissage, puis mesurer combien une heure s'en écarte. Un capteur se juge par
rapport à lui-même et à ses voisins, jamais sur son niveau absolu : un pic qui touche toute
la ville n'est pas une alerte de capteur.

## Les deux variables

| Variable | Ce qu'elle mesure | Exemple d'écart |
| --- | --- | --- |
| `log_ratio_area` = ln((PM2,5 + 1) / (médiane de zone + 1)) | Position du capteur par rapport à la ville à la même heure | Un capteur habituellement au niveau de la ville qui mesure soudain 3 fois plus |
| `pm_ratio` = PM2,5 / PM10 | Signature des particules vues par le capteur | Un capteur dont le rapport, très stable, tombe brutalement |

## Décisions (point ouvert n° 8, 2026-12-08)

| Question | Choix | Pourquoi |
| --- | --- | --- |
| Référence et dispersion | Médiane et écart absolu médian (MAD) | Robustes : les pics et les capteurs bloqués qu'on cherche ne déforment pas la référence |
| Heures minimales pour une référence propre | 720 heures évaluables (environ 30 jours) | Un mois couvre jours, nuits, semaine et week-end |
| Combinaison des deux écarts | Le maximum | Une heure est atypique dès qu'un critère l'est ; on sait lequel a déclenché |

## La formule

Pour une heure évaluable d'un emplacement, et pour chaque variable :

```
écart = |valeur - médiane du capteur| / (1,4826 × MAD du capteur)
score_stat = max(écart log_ratio_area, écart pm_ratio)
```

- Le facteur 1,4826 rend la MAD comparable à un écart-type : un score de 3 se lit « environ
  trois écarts habituels de ce capteur ».
- Écart pris **dans les deux sens** (valeur absolue) : un capteur qui sous-estime est aussi
  suspect qu'un capteur qui surestime.
- **Repli sur la référence globale** (tous capteurs) si le capteur a moins de 720 heures
  d'apprentissage, si sa dispersion est nulle, ou s'il n'a aucune heure d'apprentissage.
- Heure non évaluable : **score vide**, jamais 0.
- Le calcul est dans `common/detectors.py`, la même fonction servira à Gold.

Le **seuil** de décision n'est pas fixé ici : il le sera sur la validation (script 08).

## Script

`scripts/06_fit_stat_rule.py` → `models/stat_rule.json` : formule en clair, référence globale,
référence de chaque emplacement avec sa source et son motif de repli, effectifs, quantiles
du score d'apprentissage, empreinte du registre.

Contrôles bloquants : une référence pour chaque emplacement du registre ; aucune dispersion
nulle ; score présent pour toute heure évaluable et vide pour toute autre ; score positif et
fini ; deux apprentissages donnent exactement la même règle.

## Essai sur décembre 2025 (apprentissage du 1er au 19 décembre)

33 647 heures évaluables d'apprentissage, 81 emplacements. 6 contrôles OK dans les deux cas.

| Variante | Références propres | Références globales | Score : médiane / 98e centile |
| --- | --- | --- | --- |
| 720 h (valeur décidée) | 0 | 162 (19 jours ne font que 456 h) | 0,95 / 3,63 |
| 168 h (configuration d'essai, pour tester les deux chemins) | 149 | 13 (8 heures insuffisantes, 5 dispersion nulle) | 1,08 / 4,84 |

Référence globale : `log_ratio_area` médiane 0, MAD 0,36 ; `pm_ratio` médiane 0,66, MAD 0,16.

Heures en tête (variante 168 h) : l'emplacement 156, dont le rapport PM2,5/PM10 est d'ordinaire
très stable, tombe à 0,17 le 15 décembre vers 3 h (PM10 à 93 µg/m³ pour un PM2,5 de 16) ;
l'emplacement 7778 affiche un PM2,5 nul avec un PM10 presque nul. Ce sont des **heures
atypiques** à examiner, pas des pannes constatées.

**Observation** : 6 emplacements (5201, 5256, 5689, 6026, 41125, 59977) ont un PM2,5 égal au
PM10 sur plus de 90 % de leurs heures. Leur rapport ne varie pas, d'où une dispersion nulle et
le repli global sur ce critère : avec une référence globale large, leur écart reste modéré
(1,4) et aucune de leurs heures ne dépasse le 98e centile. Le critère de position par rapport
à la zone reste, lui, propre au capteur quand il a assez d'heures.

## Apprentissage définitif sur les 12 mois (2026-12-11)

420 254 heures évaluables d'apprentissage, 89 emplacements. Contrôles OK : une référence pour
chacun des 94 emplacements, aucune dispersion nulle, score présent si et seulement si l'heure est
évaluable, score positif et fini, apprentissage reproductible.

- Références : **170 propres au capteur**, 8 globales (repli : 6 dispersions nulles, 2 heures
  d'apprentissage insuffisantes).
- 5 emplacements n'ont aucune heure évaluable sur l'apprentissage : ils sont jugés avec la
  référence globale.
- Score sur l'apprentissage : médiane 1,08 ; 90e centile 2,15 ; 98e 4,43 ; 99e 7,36.

## Points clés

- **Robuste** : médiane et MAD ne se laissent pas tirer par les heures qu'on cherche.
- **Relatif** : chaque capteur est comparé à son propre passé et à sa zone.
- **Lisible** : on sait quelle variable a fait monter le score.
- Règle définitive apprise sur les 12 mois, dès la fin du téléchargement.
