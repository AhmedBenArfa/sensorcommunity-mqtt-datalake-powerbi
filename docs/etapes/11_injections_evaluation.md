# Étape 11 — Injections et évaluation

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

> Depuis le 2026-12-11, les messages passent par **Kafka** et non plus par Mosquitto (voir l'étape 15) :
> cette fiche décrit l'étape telle qu'elle a été réalisée et vérifiée à l'époque.

## Pourquoi injecter

Aucune liste de pannes réelles n'existe : on ne peut pas calculer un taux de bonnes réponses
sur les seules données réelles. On cache donc dans de **vraies heures** des défaillances
**connues**, puis on regarde si les détecteurs les retrouvent. Pas de F1-score, de précision
ni de rappel : il n'y a pas d'étiquette.

| | Réel ou fictif |
| --- | --- |
| Heures de départ (période de test) | Réelles |
| Environ 1 % des heures évaluables | Altérées volontairement |
| Bilan « en conditions normales » (charge, accord, capteurs à vérifier) | 100 % réel : rejeu natif, sans altération |
| Power BI | 100 % réel : le scénario injecté n'entre dans aucun export |

## Script 13 — les altérations

- Copie de la période de **test** ; les vraies données ne sont jamais modifiées.
- Tirage reproductible (graine) de 1 % des heures évaluables ; une altération par heure :
  **hausse** (particules × 5, capteur qui surestime) ou **baisse** (particules ÷ 10, capteur qui
  s'encrasse ou décroche).
- PM2,5 et PM10 multipliés par le même facteur : le rapport PM2,5/PM10 ne change pas, c'est la
  **position par rapport à la ville** qui bouge. La médiane de zone reste celle d'origine.
- La copie publiée ne contient **aucune colonne** révélant l'altération ; la liste des heures
  altérées est rangée à part (`reference/injections_reference.parquet`), jamais lue par le
  subscriber.
- La copie est rejouée à travers Mosquitto avec le scénario `injecte` et son propre `run_id` :
  le subscriber la juge comme n'importe quelle heure, avec les modèles et seuils figés.

Contrôles : seules des heures de test ; part injectée à une heure près de la cible ; aucune
colonne révélatrice ; heures non tirées identiques à l'original ; tirage reproductible.

## Script 14 — l'évaluation

| Indicateur | Périmètre |
| --- | --- |
| Part des altérations signalées, par type et par méthode | Rejeu injecté |
| Taux de signalement, accord des détecteurs, concentration des alertes | Test natif |
| Taux de signalement selon la disponibilité et selon le drapeau d'humidité (descriptif) | Test natif |

Contrôles : seuils figés **avant** l'évaluation ; même version de modèle partout ; le rejeu
injecté couvre tout le test ; chaque altération a sa ligne Gold.

`results/cas_examines.csv` : les 10 emplacements les plus signalés et 10 tirés au hasard, avec
les colonnes `classement` et `commentaire` **vides** : c'est à Ahmed de les remplir (défaut
probable / source locale plausible / incertain).

## Essai sur décembre 2025 (test du 26 au 31 décembre)

106 heures altérées sur 10 627 évaluables (59 hausses, 47 baisses), rejouées à travers
Mosquitto (13 536 messages). Tous les contrôles OK.

| | Règle statistique | Isolation Forest |
| --- | --- | --- |
| Hausses (× 5) retrouvées | 11 / 59 (19 %) | 13 / 59 (22 %) |
| Baisses (÷ 10) retrouvées | 6 / 47 (13 %) | 1 / 47 (2 %) |
| Taux de signalement, test natif | 2,9 % | 2,3 % |
| Emplacements signalés | 13 | 12 |
| Part des alertes portée par 10 emplacements | 94 % | 99 % |
| Taux si l'heure est incomplète / complète | 0 % / 3,2 % | 12,4 % / 1,5 % |

Accord sur le test natif : 51 heures signalées par les deux, 261 par la règle seule, 193 par
Isolation Forest seul.

### Pourquoi si peu d'altérations retrouvées dans cet essai

1. **Un mois ne suffit pas à la règle.** Aucun capteur n'a 720 heures d'apprentissage : tous
   sont jugés avec la référence de la ville. Avec la dispersion globale et le seuil fixé, il
   faut s'écarter de la ville d'un facteur 6,7 pour être signalé ; un « × 5 » ne déplace le
   capteur que d'un facteur 4,3 environ (médiane). Sur 12 mois, chaque capteur aura sa propre
   référence.
2. **Le budget de 2 % est pris par quelques capteurs anormaux en permanence.** L'emplacement
   5712 mesure environ cinq fois la ville (PM2,5 médian 37, zone 8) ; plusieurs capteurs restent
   collés près de zéro (7778, 5201, 460, 11220, 6026). Ils portent 94 à 99 % des alertes et
   poussent le seuil vers le haut : une nouvelle panne sur un capteur sain doit être forte
   pour passer devant eux.
3. **Isolation Forest ne voit presque pas les baisses** : une heure très basse ressemble à une
   heure d'air propre, très fréquente. La règle, qui compare chaque capteur à la ville, en
   retrouve davantage.

Ces constats sont ceux d'un essai d'un mois. Le bilan définitif sera fait **une seule fois**,
sur le test des 12 mois, seuils figés avant.

### Ce que l'essai montre déjà de bon

- **Les capteurs à vérifier ressortent nettement** : quelques emplacements concentrent
  presque toutes les alertes, tandis que les 10 tirés au hasard n'en ont aucune ou presque.
- **Les deux méthodes se complètent** : la règle repère les capteurs trop bas, Isolation
  Forest les capteurs trop hauts et les heures incomplètes.

## Évaluation sur les 12 mois (2026-12-11)

Test : 2026-09-19 → 2026-11-30, 164 688 lignes, 147 372 heures évaluables. Seuils figés le
2026-12-11 à 18:57 UTC, avant toute lecture du test (contrôle OK). Rejeux à travers Kafka :
`natif_v1` (export) et `injecte_v1` (164 688 messages confirmés, 164 688 lignes en Gold).

**Injections** (script 13) : 1 474 heures altérées (1,0 % des heures évaluables du test), 760 en
hausse (× 5) et 714 en baisse (÷ 10) ; aucune colonne révélatrice ; tirage reproductible.

**Altérations retrouvées** (part des heures altérées signalées) :

| Méthode | Toutes | Hausse × 5 | Baisse ÷ 10 |
| --- | --- | --- | --- |
| Règle statistique | 23,3 % (344 / 1 474) | 28,3 % (215 / 760) | 18,1 % (129 / 714) |
| Isolation Forest | 10,0 % (147 / 1 474) | 15,0 % (114 / 760) | 4,6 % (33 / 714) |

**Test natif** :

| Indicateur | Règle statistique | Isolation Forest |
| --- | --- | --- |
| Heures signalées / évaluées | 3 769 (2,56 %) | 2 432 (1,65 %) |
| Emplacements signalés au moins une fois | 23 | 23 |
| Part des alertes portée par les 10 emplacements les plus signalés | 98,9 % | 98,5 % |
| Taux si l'heure est disponible / non disponible | 2,76 % / 0,21 % | 0,61 % / 13,89 % |
| Taux avec / sans drapeau d'humidité élevée | 3,46 % / 0,82 % | 1,96 % / 1,06 % |

Accord sur le test natif : 91 heures signalées par les deux méthodes, 3 678 par la règle seule,
2 341 par l'Isolation Forest seule, 141 262 par aucune.

Lecture (descriptive, sans étiquette) :

- La charge réelle de la règle (2,56 %) dépasse le budget de 2 % fixé sur la validation : la
  validation couvre l'été, le test l'automne. Les seuils ne sont pas réajustés.
- Les alertes sont très concentrées : une dizaine d'emplacements portent presque toutes les
  alertes de chaque méthode, ce qui oriente vers quelques capteurs à vérifier plutôt qu'un
  bruit diffus.
- L'Isolation Forest signale surtout des heures non disponibles (13,89 %) : elle réagit à la
  complétude, que la règle statistique ne regarde pas.
- Les deux méthodes ne désignent presque jamais les mêmes heures (91 en commun).

`results/cas_examines.csv` : les 10 emplacements les plus signalés et 10 tirés au hasard
(graine 42), colonnes `classement` et `commentaire` à remplir après examen des séries.
`run_checks.py` : 15 OK, 0 échec, 0 sans données.

## Ensuite

Le **modèle retenu** pour l'export principal (point ouvert 9) sera choisi par Ahmed au vu du
bilan des 12 mois.
