# Étape 13 — Rapport Power BI

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Thème et fond de page

Fichiers dans `powerbi/theme/` :

| Fichier | Rôle |
| --- | --- |
| `theme_capteurs.json` | Thème : couleurs, polices, style des visuels. **Source unique des couleurs** |
| `fond_page.svg`, `fond_page.png` | Fond de page 16:9 (1280 x 720, rendu en 2560 x 1440), généré depuis le thème |
| `theme_capteurs_avec_fond.json` | Le thème avec le fond intégré à chaque page : un seul import suffit |

Le fond est produit par `scripts/outils/generer_fond_powerbi.py` à partir des couleurs du
thème : changer une couleur du thème puis relancer le script met le fond à jour.

```powershell
.\env\Scripts\python.exe scripts\outils\generer_fond_powerbi.py
```

Import : Power BI Desktop > **Affichage > Thèmes > Rechercher des thèmes** >
`theme_capteurs_avec_fond.json`. Si le fond n'apparaît pas sur une page : **Format de la page >
Arrière-plan du canevas > Image** `fond_page.png`, ajustement « Ajuster », transparence 0 %.

### Choix de conception

- **Bandeau bleu nuit** pour le titre de la page (texte blanc, à partir de x = 92), un trait
  d'accent vert d'eau vers bleu en dessous ; la zone des visuels est un gris très clair où les
  visuels se détachent en cartes blanches à coins arrondis.
- **Logo = le vrai réseau** : les 94 emplacements du registre à leurs positions réelles,
  chacun relié à ses deux plus proches voisins.
- **Pied de page** : sources et licences (Sensor.Community DbCL, Open-Meteo CC BY 4.0), rappel
  « Heures en UTC », et la signature « Ahmed Ben Arfa ».
- **Couleurs des séries** : huit teintes dans un ordre vérifié pour rester distinguables par
  les daltoniens (contrôle automatique de la palette : tous les tests passent). Quatre teintes
  claires contrastent peu sur fond blanc : afficher les étiquettes de données sur les
  graphiques qui les utilisent.
- **Couleurs d'état** (`good`, `neutral`, `bad`) distinctes des séries, réservées aux mises en
  forme conditionnelles, toujours accompagnées d'un libellé.
- **Échelle continue** (cartes, matrices) : un seul bleu, du clair au foncé.

Zones de la page (en points, page 1280 x 720) : bandeau 0-64 ; visuels de 80 à 680 ; pied de
page 692-720 à laisser libre.

## Projet Power BI

`powerbi/CapteursQualiteAir.pbip` (format projet : modèle en TMDL, rapport en PBIR, lisibles et
versionnés). Le cache des données n'est pas versionné : à l'ouverture, **Actualiser**.

- **Source** : les CSV du dossier d'export, désigné par le paramètre `DossierExport` (essai de
  décembre 2025 pour l'instant ; Transformer les données > Gérer les paramètres pour passer aux 12 mois).
- **Modèle en étoile** : `FactObservations`, `FactZoneHeure`, `ComparaisonMethodes`,
  `FactObservationsDirect` reliées à `DimDate`, `DimHeure`, `DimCapteur` ; le direct n'est pas relié
  au calendrier historique.
- **Mesures** : table `Mesures`, 49 mesures en 9 dossiers, documentées une à une dans `docs/mesures_dax.md` avec
  leur valeur de référence.

### Pages

| Page | Visuels |
| --- | --- |
| État du réseau | Période (segment du bandeau) ; cartes : emplacements suivis, disponibilité, heures silencieuses, capteurs silencieux ; positions des emplacements (taille = heures silencieuses, couleur = état, info-bulle : état, disponibilité, taux d'alertes, PM2,5 moyen) ; disponibilité par jour ; disponibilité par heure UTC |
| Qualité de l'air et capteurs à examiner | Période ; cartes : PM2,5 médian de zone, jours en épisode, taux d'alertes, capteurs à vérifier ; curseur du seuil « à vérifier » ; niveau de zone par jour avec le repère OMS ; taux d'alertes par emplacement ; tableau des capteurs à examiner avec drapeaux |
| Créneaux et météo | Période ; cartes : PM2,5 médian de zone, jours en épisode, vent, précipitations, température, humidité de l'air ; tableau jour de la semaine × heure UTC du niveau de zone, coloré du clair au foncé ; niveau de zone selon le vent (un point par jour) ; niveau de zone par mois |
| Méthodes et contrôles | Période ; cartes : part des heures évaluées, taux d'alertes de chaque méthode, heures signalées par les deux, par la règle seule, par Isolation Forest seul ; taux d'alertes des deux méthodes par jour et par emplacement ; heures non évaluées par motif ; heures portant un drapeau |
| En direct | Cartes : dernière heure reçue, heures reçues, disponibilité et taux d'alertes du direct ; disponibilité heure par heure ; dernières heures reçues |
| Fiche capteur (page d'extraction, masquée en lecture) | Bouton Retour ; période ; cartes : emplacement, état, disponibilité, heures évaluées, taux d'alertes, heures en humidité élevée ; PM2,5 du capteur et de la zone par jour ; heures signalées par jour ; disponibilité par jour ; heures non évaluées par motif |

Les positions sont un nuage de points latitude / longitude et non une carte routière : les visuels
de carte de Power BI dépendent d'un service en ligne et d'une option souvent désactivée.

### Pages ajoutées et pourquoi

- **Fiche capteur** : répond à « ce capteur est-il à vérifier, et pourquoi ? ». Elle s'ouvre par un
  clic droit sur un emplacement (positions, barres des taux d'alertes, tableau des capteurs à
  examiner) > Extraire > Fiche capteur ; le filtre porte sur `DimCapteur[emplacement]`. Le PM2,5 du
  capteur y est lu à côté de la médiane de zone, qui n'est pas filtrée par l'emplacement : un
  capteur se juge par rapport à ses voisins. C'est l'outil de lecture des 20 cas de
  `results/cas_examines.csv`. Page masquée en lecture : sans extraction, elle montrerait tout le
  réseau sous le titre d'un capteur.
- **Créneaux et météo** : répond à « quels créneaux surveiller ? ». Le tableau jour × heure lit la
  médiane de zone dans `FactZoneHeure` uniquement ; l'échelle va du bleu clair au bleu moyen du
  thème pour que les valeurs restent lisibles sur les cases foncées. La météo est montrée à côté
  du niveau, jamais comme une cause démontrée : elle explique, elle ne détecte pas.
- **Méthodes et contrôles** : met côte à côte la règle statistique et Isolation Forest sur les mêmes
  heures et avec leurs seuils figés, pour préparer le choix du modèle retenu (point ouvert 9) sans
  le faire ; montre les effectifs de contrôle (heures non évaluées par motif) demandés par la
  spécification, et les drapeaux. Les deux taux partagent un seul axe (ce sont deux pourcentages).
- **Positions** : couleur de chaque point selon l'état de l'emplacement (mesure `Couleur de l'état`,
  mise en forme par valeur de champ) ; l'état est aussi écrit dans l'info-bulle, la couleur n'est
  jamais seule. Le seuil y est celui par défaut du curseur (10 %), le curseur étant sur la page
  « Qualité de l'air ».
- **Volontairement absent** : les résultats des altérations injectées (aucune injection n'entre dans
  un export), les mesures de latence du pipeline (dans `results/mesures_pipeline.json` et la fiche
  14), les recommandations (rédigées par Ahmed).

Pages ajoutées par un script de génération ponctuel, comme les premières : mesures ajoutées à
`Mesures.tmdl`, pages écrites au format PBIR, mêmes positions de grille et mêmes titres de bandeau.

Corrections après la première ouverture :

- **Erreur de rendu et enregistrement impossible** : le dégradé du tableau jour × heure écrivait ses
  couleurs comme des propriétés (`expr`) à l'intérieur d'une règle de remplissage, où Power BI
  attend des littéraux nus ; le tableau restait vide et le rapport refusait de s'enregistrer.
- **Curseur du seuil à 1 %** : en sélection unique, Power BI choisissait la première valeur.
  10 % est désormais sélectionné à l'ouverture, et les valeurs du curseur sont des entiers divisés
  par 100 (10 % = 0,1 exactement).
- **Segments de période repliés en icône** dans le bandeau, faute de hauteur : repli automatique
  désactivé, en-tête retiré.
- **Lisibilité** : libellés de cartes raccourcis (ils étaient tronqués), « Jours en épisode » à 0
  plutôt qu'un tiret, statut vide sur la ligne de total, identifiant seul dans la carte de la fiche,
  heures de 0 à 23 sur l'axe de la disponibilité par heure, bouton Retour sans cadre blanc.
- **Fiche capteur** : état tronqué (« sous le s… ») : cartes en deux groupes, identité (emplacement,
  état) sur une demi-largeur, chiffres sur l'autre. Courbe de disponibilité arrêtée au dernier jour
  actif d'un capteur devenu muet (emplacement 4504 : plus aucun relevé après le 6 décembre) : un jour
  sans heure conforme vaut désormais 0 % au lieu de vide ; idem 0 heure signalée.
- **Ouverture sur la fiche de l'emplacement 4504** : Power BI enregistre la page active et la
  dernière extraction. Remis sur « État du réseau », filtre d'extraction vidé. Avant d'enregistrer,
  revenir sur la première page.
- **Page « En direct » vide sur l'essai** : normal, l'export d'essai n'a pas de direct jugé ; le
  direct passera en Gold avec les modèles des 12 mois.

Grille commune : visuels de 80 à 680 en hauteur, marges de 24, écarts de 16 ; cartes chiffrées
de 80 à 176 ; zone principale en deux colonnes (600 et 616) ou en deux rangées de 236.

### Vérification

Valeurs des cartes sans filtre, essai de décembre : 69 936 heures attendues, 75,6 % de
disponibilité, 2,06 % d'alertes (identiques aux valeurs de référence de `run_checks.py`).

Valeurs de référence des pages ajoutées (`run_checks.py`, essai de décembre, sans filtre) : 355
heures signalées par les deux méthodes, 937 par la règle seule, 780 par Isolation Forest seul ;
au seuil de 10 %, 81 emplacements sous le seuil, 8 silencieux, 3 sans heure évaluée et 2 à
vérifier (couleurs des positions) ; PM2,5 moyen de tous les capteurs 20,1 µg/m³.
