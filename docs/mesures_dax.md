# Mesures DAX du rapport

*Projet « Réseau de capteurs de qualité de l'air en direct »*

Toutes les mesures sont dans la table `Mesures` du projet Power BI (`powerbi/CapteursQualiteAir.SemanticModel`), rangées par dossier. Power BI ne calcule aucun score : il compte et rapporte les décisions écrites par le subscriber.

Trois dénominateurs à ne jamais confondre : **heures attendues** (disponibilité), **heures avec mesure de particules** (niveaux), **heures évaluées** (alertes). Le niveau de zone se lit uniquement dans `FactZoneHeure`.

La **valeur de référence** est recalculée en Python sur l'export d'essai de décembre 2025 (`scripts/run_checks.py` affiche les principales) : la carte du rapport doit afficher la même valeur, sans filtre.

## Modèle

| Table | Contenu |
| --- | --- |
| `FactObservations` | Une ligne par emplacement et par heure UTC du rejeu natif retenu (calendrier complet, heures silencieuses comprises) (`fact_observations.csv`) |
| `FactZoneHeure` | Une ligne par heure UTC : médiane de zone, emplacements éligibles, météo de la zone, repère d'épisode. Seule source du niveau de zone (`fact_zone_heure.csv`) |
| `DimDate` | Calendrier de la période (jours UTC), table de dates du modèle (`dim_date.csv`) |
| `DimHeure` | Les 24 heures de la journée, en UTC, avec leur tranche (`dim_heure.csv`) |
| `DimCapteur` | Les emplacements du registre figé : capteurs de particules et de climat, position (`dim_capteur.csv`) |
| `ComparaisonMethodes` | Les décisions des deux méthodes pour chaque emplacement et chaque heure du rejeu natif retenu (deux lignes par heure) (`comparaison_methodes.csv`) |
| `FactObservationsDirect` | Heures captées en direct par l'API, jugées avec les mêmes modèles et seuils figés (export séparé, jamais mélangé au rejeu) (`fact_observations_direct.csv`) |
| `Mesures` | Les mesures ci-dessous |
| `Seuil capteur à vérifier` | Curseur du seuil de taux d'alertes (1 % à 50 %, 10 % par défaut) |

Relations, toutes plusieurs-à-un, filtre dans un seul sens (de la dimension vers le fait) :

- `FactObservations.date` → `DimDate.date`
- `FactObservations.hour_of_day` → `DimHeure.hour_of_day`
- `FactObservations.location_id` → `DimCapteur.location_id`
- `FactZoneHeure.date` → `DimDate.date`
- `FactZoneHeure.hour_of_day` → `DimHeure.hour_of_day`
- `ComparaisonMethodes.date` → `DimDate.date`
- `ComparaisonMethodes.hour_of_day` → `DimHeure.hour_of_day`
- `ComparaisonMethodes.location_id` → `DimCapteur.location_id`
- `FactObservationsDirect.hour_of_day` → `DimHeure.hour_of_day`
- `FactObservationsDirect.location_id` → `DimCapteur.location_id`

`FactObservationsDirect` n'est pas reliée à `DimDate` : le calendrier couvre la période historique, le direct a ses propres dates.

Le dossier lu est le paramètre `DossierExport` (Transformer les données > Gérer les paramètres).

## 1. Réseau

### Emplacements suivis

Emplacements du registre figé.

```dax
COUNTROWS ( DimCapteur )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 94

### Heures attendues

Lignes de FactObservations : une par emplacement et par heure, heures silencieuses comprises.

```dax
COUNTROWS ( FactObservations )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 69 936

### Heures conformes

Heures dont la complétude atteint le seuil de disponibilité (0,8).

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[is_available] = 1 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 52 884

### Taux de disponibilité

Heures conformes / heures attendues. `+ 0` : un jour sans aucune heure conforme vaut 0 % et reste sur la courbe (sinon elle s'arrêtait au dernier jour actif d'un capteur devenu muet).

```dax
DIVIDE ( [Heures conformes] + 0, [Heures attendues] )
```

- Dénominateur : heures attendues
- Valeur de référence (décembre 2025, essai) : 75,6 %

### Heures silencieuses

Heures sans aucun relevé.

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[n_readings] = 0 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 12 063

### Capteurs silencieux

Emplacements sans aucun relevé sur toute la période filtrée.

```dax
COUNTROWS (
    FILTER (
        VALUES ( DimCapteur[location_id] ),
        [Heures attendues] > 0
            && CALCULATE ( SUM ( FactObservations[n_readings] ) ) = 0
    )
)
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 8

## 2. Qualité de l'air

### PM2,5 médian de zone

Moyenne de la médiane horaire de zone, lue dans FactZoneHeure uniquement (jamais depuis FactObservations : elle serait pondérée par le nombre de capteurs). Par jour : la moyenne journalière qui définit l'épisode.

```dax
AVERAGE ( FactZoneHeure[area_pm25_median] )
```

- Dénominateur : heures de la zone
- Valeur de référence (décembre 2025, essai) : 6,17

### Repère épisode (µg/m³)

Repère de lecture des épisodes de zone : niveau-guide journalier de l'OMS (2021), jamais un constat réglementaire.

```dax
MAX ( FactZoneHeure[repere_episode] )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 15

### Jours en épisode

Jours dont la moyenne journalière de la médiane de zone dépasse le repère. `+ 0` : la carte affiche 0 et non un tiret quand aucun jour n'est en épisode.

```dax
CALCULATE ( DISTINCTCOUNT ( FactZoneHeure[date] ), FactZoneHeure[jour_episode] = 1 ) + 0
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 0

### Jours observés

Jours de la période filtrée.

```dax
DISTINCTCOUNT ( FactZoneHeure[date] )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 31

### Emplacements éligibles par heure

Nombre moyen d'emplacements éligibles qui forment la médiane de zone.

```dax
AVERAGE ( FactZoneHeure[area_n_sensors] )
```

- Dénominateur : heures de la zone
- Valeur de référence (décembre 2025, essai) : 74,2

### PM2,5 médian du capteur

Médiane des PM2,5 horaires d'un capteur (heures avec mesure) : descriptif, un capteur ne se juge pas sur son niveau absolu.

```dax
MEDIAN ( FactObservations[pm25_median] )
```

- Dénominateur : heures avec mesure de particules
- Valeur de référence (décembre 2025, essai) : —

### Vent moyen (km/h)

Météo de la zone : explique, ne détecte pas.

```dax
AVERAGE ( FactZoneHeure[wind_speed_10m] )
```

- Dénominateur : heures de la zone
- Valeur de référence (décembre 2025, essai) : 8,6

### Précipitations (mm)

Cumul des précipitations de la zone.

```dax
SUM ( FactZoneHeure[precipitation] )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 16,1

### Humidité de l'air moyenne

Humidité relative moyenne de la zone (Open-Meteo), en %.

```dax
AVERAGE ( FactZoneHeure[relative_humidity_2m] )
```

- Dénominateur : heures de la zone
- Valeur de référence (décembre 2025, essai) : 87

### Température moyenne (°C)

Température moyenne de la zone (Open-Meteo).

```dax
AVERAGE ( FactZoneHeure[temperature_2m] )
```

- Dénominateur : heures de la zone
- Valeur de référence (décembre 2025, essai) : 3,1

## 3. Alertes

### Heures évaluées

Heures éligibles, jugées par le modèle retenu.

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[evaluated] = 1 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 55 225

### Heures signalées

Heures atypiques signalées par le modèle retenu. `+ 0` : un jour ou un emplacement sans alerte affiche 0 ; le taux d'alertes vaut alors 0 % s'il y a des heures évaluées, et reste vide s'il n'y en a aucune (division par un vide).

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[decision] = "signalee" ) + 0
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 1 135

### Taux d'alertes

Heures signalées / heures évaluées.

```dax
DIVIDE ( [Heures signalées], [Heures évaluées] )
```

- Dénominateur : heures évaluées
- Valeur de référence (décembre 2025, essai) : 2,06 %

### Emplacements avec alerte

Emplacements ayant au moins une heure signalée.

```dax
CALCULATE ( DISTINCTCOUNT ( FactObservations[location_id] ), FactObservations[decision] = "signalee" )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 22

### Capteurs à vérifier

Emplacements dont le taux d'alertes dépasse le seuil choisi avec le curseur « Seuil capteur à vérifier ».

```dax
COUNTROWS (
    FILTER ( VALUES ( DimCapteur[location_id] ), [Taux d'alertes] > [Seuil choisi] )
)
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 2 (seuil 10%)

### Statut du capteur

« à vérifier » pour un emplacement au-dessus du seuil, vide sinon (pour les tableaux) ; vide aussi sur la ligne de total, qui n'est pas un emplacement.

```dax
IF ( HASONEVALUE ( DimCapteur[location_id] ) && [Heures évaluées] > 0 && [Taux d'alertes] > [Seuil choisi], "à vérifier" )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : —

### Part des alertes des 10 capteurs les plus signalés

Concentration des alertes : part portée par les 10 emplacements les plus signalés (ex aequo inclus).

```dax
VAR Top10 = TOPN ( 10, VALUES ( DimCapteur[location_id] ), [Heures signalées] )
RETURN
    DIVIDE ( CALCULATE ( [Heures signalées], Top10 ), [Heures signalées] )
```

- Dénominateur : heures signalées
- Valeur de référence (décembre 2025, essai) : 99 %

### Part des alertes en humidité élevée

Descriptif : le drapeau explique, il ne détecte pas.

```dax
DIVIDE ( CALCULATE ( [Heures signalées], FactObservations[flag_humidite_elevee] = 1 ), [Heures signalées] )
```

- Dénominateur : heures signalées
- Valeur de référence (décembre 2025, essai) : 93 %

### État de l'emplacement

État d'un emplacement sur la période filtrée, dans cet ordre : **silencieux** (aucun relevé), **sans heure évaluée** (des relevés, mais aucune heure éligible), **à vérifier** (taux d'alertes au-dessus du seuil choisi), **sous le seuil**. Vide hors d'un emplacement unique. Sert à l'info-bulle et à la couleur des positions, et à la fiche capteur.

```dax
VAR Silencieux =
    [Heures attendues] > 0
        && CALCULATE ( SUM ( FactObservations[n_readings] ) ) = 0
RETURN
    SWITCH (
        TRUE (),
        NOT HASONEVALUE ( DimCapteur[location_id] ), BLANK (),
        ISBLANK ( [Heures attendues] ), BLANK (),
        Silencieux, "silencieux",
        NOT ( [Heures évaluées] > 0 ), "sans heure évaluée",
        [Statut du capteur] = "à vérifier", "à vérifier",
        "sous le seuil"
    )
```

- Dénominateur : heures évaluées (pour le taux d'alertes comparé au seuil)
- Valeur de référence (décembre 2025, essai, seuil 10 %) : 81 emplacements sous le seuil, 8 silencieux, 3 sans heure évaluée, 2 à vérifier

### Couleur de l'état

Couleur du point d'un emplacement dans les positions (mise en forme « valeur de champ ») : rouge du thème pour « à vérifier », jaune du thème pour « silencieux » et « sans heure évaluée », gris-bleu discret pour « sous le seuil ». La couleur n'est jamais seule : l'état est écrit dans l'info-bulle.

```dax
SWITCH (
    [État de l'emplacement],
    "à vérifier", "#DC3C3D",
    "silencieux", "#FBB315",
    "sans heure évaluée", "#FBB315",
    "#8FA3B5"
)
```

- Dénominateur : —
- Valeur de référence : —

## 4. Contrôles

### Heures non évaluées

Effectifs de contrôle : à croiser avec quality_reason (motif).

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[evaluated] = 0 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 14 711

### Part des heures évaluées

Heures évaluées / heures attendues.

```dax
DIVIDE ( [Heures évaluées], [Heures attendues] )
```

- Dénominateur : heures attendues
- Valeur de référence (décembre 2025, essai) : 79,0 %

### Heures en humidité élevée

Drapeau humidite_elevee.

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[flag_humidite_elevee] = 1 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 40 725

### Heures sans climat

Drapeau climat_absent.

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[flag_climat_absent] = 1 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 14 779

### Heures aux relevés incomplets

Drapeau releves_incomplets.

```dax
CALCULATE ( COUNTROWS ( FactObservations ), FactObservations[flag_releves_incomplets] = 1 )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 4 989

## 5. Méthodes

### Heures signalées (règle statistique)

Décisions de la règle statistique.

```dax
CALCULATE (
    COUNTROWS ( ComparaisonMethodes ),
    ComparaisonMethodes[model_name] = "regle_statistique",
    ComparaisonMethodes[decision] = "signalee"
)
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 1 292

### Heures signalées (Isolation Forest)

Décisions d'Isolation Forest.

```dax
CALCULATE (
    COUNTROWS ( ComparaisonMethodes ),
    ComparaisonMethodes[model_name] = "isolation_forest",
    ComparaisonMethodes[decision] = "signalee"
)
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 1 135

### Taux d'alertes (règle statistique)

Signalées / évaluées, règle statistique.

```dax
DIVIDE (
    [Heures signalées (règle statistique)],
    CALCULATE ( COUNTROWS ( ComparaisonMethodes ), ComparaisonMethodes[model_name] = "regle_statistique", ComparaisonMethodes[evaluated] = 1 )
)
```

- Dénominateur : heures évaluées
- Valeur de référence (décembre 2025, essai) : 2,34 %

### Taux d'alertes (Isolation Forest)

Signalées / évaluées, Isolation Forest.

```dax
DIVIDE (
    [Heures signalées (Isolation Forest)],
    CALCULATE ( COUNTROWS ( ComparaisonMethodes ), ComparaisonMethodes[model_name] = "isolation_forest", ComparaisonMethodes[evaluated] = 1 )
)
```

- Dénominateur : heures évaluées
- Valeur de référence (décembre 2025, essai) : 2,06 %

### Heures signalées par les deux méthodes

Accord des détecteurs : heures signalées par la règle ET par Isolation Forest.

```dax
COUNTROWS (
    FILTER (
        GROUPBY (
            CALCULATETABLE ( ComparaisonMethodes, ComparaisonMethodes[decision] = "signalee" ),
            ComparaisonMethodes[location_id],
            ComparaisonMethodes[hour_utc],
            "n", COUNTX ( CURRENTGROUP (), 1 )
        ),
        [n] = 2
    )
)
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 355

### Heures signalées par la règle seule

Heures signalées par la règle statistique et pas par Isolation Forest.

```dax
[Heures signalées (règle statistique)] - [Heures signalées par les deux méthodes]
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 937

### Heures signalées par Isolation Forest seul

Heures signalées par Isolation Forest et pas par la règle statistique.

```dax
[Heures signalées (Isolation Forest)] - [Heures signalées par les deux méthodes]
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : 780

## 6. Direct

### Heures reçues en direct

Heures captées en direct et jugées (export séparé).

```dax
COUNTROWS ( FactObservationsDirect )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : vide (aucune heure du direct dans l'export d'essai)

### Dernière heure reçue (UTC)

Heure UTC la plus récente du direct.

```dax
MAX ( FactObservationsDirect[hour_utc] )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : —

### Taux de disponibilité (direct)

Heures conformes / heures reçues, en direct.

```dax
DIVIDE (
    CALCULATE ( COUNTROWS ( FactObservationsDirect ), FactObservationsDirect[is_available] = 1 ),
    [Heures reçues en direct]
)
```

- Dénominateur : heures reçues en direct
- Valeur de référence (décembre 2025, essai) : —

### Heures signalées (direct)

Heures du direct signalées par le modèle retenu.

```dax
CALCULATE ( COUNTROWS ( FactObservationsDirect ), FactObservationsDirect[decision] = "signalee" )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : —

### Taux d'alertes (direct)

Signalées / évaluées, en direct.

```dax
DIVIDE (
    [Heures signalées (direct)],
    CALCULATE ( COUNTROWS ( FactObservationsDirect ), FactObservationsDirect[evaluated] = 1 )
)
```

- Dénominateur : heures évaluées du direct
- Valeur de référence (décembre 2025, essai) : —

## 7. Libellés

### Période affichée

Texte de la période filtrée, pour l'en-tête des pages.

```dax
VAR Debut = MIN ( FactZoneHeure[date] )
VAR Fin = MAX ( FactZoneHeure[date] )
RETURN
    IF ( NOT ISBLANK ( Debut ), "Du " & FORMAT ( Debut, "dd/mm/yyyy" ) & " au " & FORMAT ( Fin, "dd/mm/yyyy" ) & " · heures en UTC" )
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : —

### Modèle retenu

Méthode et version de modèle de l'export principal.

```dax
VAR Nom = SELECTEDVALUE ( FactObservations[model_name] )
VAR Version = SELECTEDVALUE ( FactObservations[model_version] )
RETURN
    SWITCH ( Nom, "regle_statistique", "Règle statistique", "isolation_forest", "Isolation Forest", Nom ) & " · " & Version
```

- Dénominateur : —
- Valeur de référence (décembre 2025, essai) : —

## 8. Carte

### Latitude

Latitude de l'emplacement, pour le nuage de points des positions (page « État du réseau »).

```dax
MAX ( DimCapteur[lat] )
```

- Dénominateur : —
- Valeur de référence : —

### Longitude

Longitude de l'emplacement, pour le nuage de points des positions.

```dax
MAX ( DimCapteur[lon] )
```

- Dénominateur : —
- Valeur de référence : —

## 9. Fiche capteur

### Emplacement affiché

Identifiant de l'emplacement de la fiche : celui transmis par l'extraction (clic droit sur un emplacement > Extraire > Fiche capteur), ou « Tous » si la page est ouverte sans extraction. L'identifiant seul tient dans la carte.

```dax
IF ( HASONEVALUE ( DimCapteur[location_id] ), FORMAT ( VALUES ( DimCapteur[location_id] ), "0" ), "Tous" )
```

- Dénominateur : —
- Valeur de référence : —

### PM2,5 moyen du capteur

Moyenne des médianes horaires de PM2,5 du capteur, sur les heures qui portent une mesure. Sur la fiche, elle se lit jour par jour à côté de la médiane de zone (`FactZoneHeure`, non filtrée par l'emplacement) : c'est l'écart aux voisins qui compte, pas le niveau absolu. Sans filtre, la moyenne de tous les capteurs est tirée vers le haut par les capteurs qui lisent durablement plus haut que la zone.

```dax
AVERAGE ( FactObservations[pm25_median] )
```

- Dénominateur : heures avec une mesure de particules
- Valeur de référence (décembre 2025, essai, sans filtre) : 20,1 µg/m³ (57 873 heures)

## Seuil capteur à vérifier

Paramètre de simulation (curseur). `Capteurs à vérifier` et `Statut du capteur` comparent le taux d'alertes de chaque emplacement à ce seuil. Le seuil se choisit en lecture du rapport : c'est un repère de tri des emplacements, pas un réglage du modèle (les seuils des détecteurs restent figés).

```dax
SELECTEDVALUE ( 'Seuil capteur à vérifier'[Seuil], 0.1 )
```

Valeurs du curseur, table calculée : des entiers divisés par 100, pour que 10 % vaille exactement 0,1 (une suite 0,01 + 0,01 + … accumule des écarts d'arrondi). Le curseur est en sélection unique avec 10 % sélectionné à l'ouverture : sans cela, la sélection unique prenait la première valeur (1 %).

```dax
SELECTCOLUMNS ( GENERATESERIES ( 1, 50, 1 ), "Value", [Value] / 100 )
```
