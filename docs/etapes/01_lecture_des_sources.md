# Étape 1 — Lecture des sources et choix de la zone

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-07*

## Objectif

Avant d'écrire le moindre traitement, **regarder les vraies données** : comment l'archive est
rangée, ce que contient un fichier, à quelle cadence les capteurs émettent, dans quel fuseau
sont les heures, et combien d'emplacements utilisables compte chaque ville candidate.

## Ce qui a été fait

| Élément | Résultat |
| --- | --- |
| `scripts/common/api_client.py` | Client HTTP unique : `User-Agent` avec contact, délai d'attente, tentatives bornées, pause après chaque téléchargement, jamais de fichier retéléchargé |
| Exploration de l'archive | Organisation des dossiers, format des fichiers 2025 et 2026, six fichiers d'échantillon |
| `scripts/outils/profil_archive.py` | Profil chiffré des fichiers : `quality/profil_echantillon_archive.json` |
| `scripts/00_count_zones.py` | Emplacements utilisables par ville candidate : `quality/comptage_zones.json` (Stuttgart 92, Berlin 71, Munich 44, Hambourg 34, Sofia 179) |
| `scripts/01_select_sensors.py` | Script du registre, prêt ; il attend la décision sur la zone |
| `docs/dictionnaire_donnees.md` | Tous les constats, chiffrés |

## 1. Un seul client HTTP, poli avec le service

Sensor.Community est un service **bénévole**. Toutes les requêtes passent par un seul module
qui applique les mêmes règles partout :

| Règle | Pourquoi |
| --- | --- |
| En-tête `User-Agent` avec l'adresse du dépôt | Exigé depuis novembre 2022 : le service doit pouvoir joindre l'auteur |
| Au plus 3 tentatives, 10 s entre deux | Une coupure passagère n'arrête pas le script, une panne ne déclenche pas de rafale |
| Pause de 0,5 s après chaque fichier d'archive | Ne pas surcharger le serveur |
| Fichier déjà présent jamais redemandé | Reprise après coupure sans recharger ce qui est acquis |
| Écriture dans un `.part` puis renommage | Un fichier interrompu ne passe jamais pour complet |
| API en direct : un appel toutes les 5 minutes au plus | Le filtre renvoie déjà 5 minutes de relevés : appeler plus souvent n'apporte rien |

Le premier essai a révélé un cas réel : en listant le contenu d'une journée entière de
l'archive, le serveur a **coupé la connexion en cours de transfert**. Le client ne réessayait
pas ce type d'erreur : il a été corrigé. Surtout, la leçon a changé la méthode. Les noms de
fichiers étant prévisibles, le projet demande directement le fichier de chaque capteur au
lieu de lister des dossiers.

## 2. Ce que l'archive contient vraiment

- 2026 : un dossier par jour à la racine, fichiers `.csv` ; 2025 et avant : un dossier par
  année, fichiers `.csv.gz`. Le téléchargeur devra gérer **les deux formats** si la période
  couvre 12 mois.
- Un fichier par capteur et par jour, séparateur `;`, colonnes propres à chaque modèle.
- Les identifiants de capteur et d'emplacement sont **les mêmes** que dans l'API.
- **Aucun indicateur intérieur / extérieur** dans l'archive : on le prend dans l'API et on le
  fige dans le registre.

## 3. La cadence : mesurée, pas supposée

Un capteur émet en moyenne toutes les **2,5 à 2,8 minutes** (22 à 25 relevés par heure), mais
la valeur varie d'un appareil à l'autre. La cadence attendue servira à calculer la
complétude d'une heure (relevés reçus / relevés attendus) : une cadence fausse fausserait
toute la disponibilité. Elle sera donc **mesurée sur tous les capteurs du registre** une fois
l'archive téléchargée.

## 4. Un exemple qui justifie la couche qualité

L'emplacement 65 de Stuttgart a, depuis au moins un an :

- un capteur de particules qui renvoie **0,00 µg/m³** à chaque relevé ;
- un capteur d'humidité **bloqué à 100 %**.

Il émet pourtant très régulièrement : sa **disponibilité est parfaite** alors que ses mesures
sont inutilisables. C'est exactement pourquoi disponibilité et qualité de la mesure restent
deux indicateurs séparés. Ce n'est pas au registre de l'écarter : il y entre, et c'est Silver
qui posera le motif `pm10_nul`.

## 5. Le fuseau horaire

- API en direct : **UTC, vérifié** (un appel à 21 h 49 heure de Paris renvoie des relevés de 20 h 49).
- Archive : horodatages sans fuseau, **à confirmer** en comparant un même capteur entre le
  direct et l'archive du lendemain.

## Points clés

- **Regarder avant de coder** : format de fichier différent selon l'année, absence
  d'indicateur intérieur dans l'archive, capteur muet à zéro. Aucun de ces points n'était
  dans la documentation.
- **Un client HTTP unique** garantit le respect du service partout dans le projet.
- **Disponibilité ≠ qualité de mesure** : un capteur peut émettre parfaitement des valeurs fausses.
