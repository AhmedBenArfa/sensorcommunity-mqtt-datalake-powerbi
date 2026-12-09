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
- **Mesures** : table `Mesures`, 8 dossiers, documentées une à une dans `docs/mesures_dax.md` avec
  leur valeur de référence.

### Pages

| Page | Visuels |
| --- | --- |
| État du réseau | Période (segment du bandeau) ; cartes : emplacements suivis, disponibilité, heures silencieuses, capteurs silencieux ; positions des emplacements (taille = heures silencieuses) ; disponibilité par jour ; disponibilité par heure UTC |
| Qualité de l'air et capteurs à examiner | Période ; cartes : PM2,5 médian de zone, jours en épisode, taux d'alertes, capteurs à vérifier ; curseur du seuil « à vérifier » ; niveau de zone par jour avec le repère OMS ; taux d'alertes par emplacement ; tableau des capteurs à examiner avec drapeaux |
| En direct | Cartes : dernière heure reçue, heures reçues, disponibilité et taux d'alertes du direct ; disponibilité heure par heure ; dernières heures reçues |

Les positions sont un nuage de points latitude / longitude et non une carte routière : les visuels
de carte de Power BI dépendent d'un service en ligne et d'une option souvent désactivée.

Grille commune : visuels de 80 à 680 en hauteur, marges de 24, écarts de 16 ; cartes chiffrées
de 80 à 176 ; zone principale en deux colonnes (600 et 616) ou en deux rangées de 236.

### Vérification

Valeurs des cartes sans filtre, essai de décembre : 69 936 heures attendues, 75,6 % de
disponibilité, 2,06 % d'alertes (identiques aux valeurs de référence de `run_checks.py`).
