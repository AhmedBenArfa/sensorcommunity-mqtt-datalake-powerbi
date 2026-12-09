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
