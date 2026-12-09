# Étape 12 — Contrôles transverses (`run_checks.py`)

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-09*

## Objectif

Une seule commande qui vérifie que tout le projet tient debout, à lancer avant chaque commit
touchant au pipeline et pendant la démonstration :

```powershell
.\env\Scripts\python.exe scripts\run_checks.py --config config\config.json
```

Chaque contrôle rend **OK**, **ÉCHEC** ou **SANS DONNÉES**. « Sans données » veut dire qu'il n'y a
encore rien à vérifier (par exemple la table des 12 mois avant la fin du téléchargement) : ce
n'est **jamais** compté comme réussi. Le script sort avec un code non nul dès qu'un contrôle
échoue.

## Les contrôles

| Contrôle | Ce qu'il protège |
| --- | --- |
| Table horaire : lignes = emplacements × heures, clé unique | Calendrier complet, heures silencieuses gardées |
| Périodes : aucun jour partagé | Découpage chronologique propre |
| Silver et Gold : clé unique par `run_id` | Une heure = une ligne, doublons écartés |
| Gold : score vide si et seulement si l'heure n'est pas évaluée | Non évaluée ≠ normale |
| Direct : mêmes colonnes et types qu'un rejeu | Le direct et l'historique sont comparables |
| Modèles : même registre (empreintes) | Les modèles jugent bien les emplacements du registre |
| Seuils figés avant tout résultat sur le test | Rien n'est ajusté sur le test |
| Export : clés uniques, un seul modèle, un seul `run_id` natif, ni injecté ni direct, capteurs connus | Ce que lit Power BI est propre |

Puis le script affiche les **valeurs de référence des mesures Power BI**, recalculées en Python
depuis l'export : Ahmed les compare aux cartes du rapport.

## Résultats (2026-12-09)

**Essai de décembre** (`--config work\essai_mois\config_essai.json --table work\essai_mois\observations_split.parquet`) :
14 OK, 0 échec, 1 sans données (pas de direct dans le Data Lake d'essai).

| Mesure Power BI | Valeur de référence (décembre, essai) |
| --- | --- |
| Heures attendues | 69 936 |
| Taux de disponibilité | 75,62 % |
| Capteurs silencieux sur la période | 8 |
| PM2,5 médian de zone (moyenne horaire) | 6,174 µg/m³ |
| Jours en épisode de zone | 0 |
| Heures évaluées / signalées | 55 225 / 1 135 |
| Taux d'alertes | 2,06 % |
| Emplacements avec au moins une alerte | 22 |
| Heures non évaluées par motif | heure silencieuse 12 063, PM10 nul 1 333, valeur hors plage 746, trop peu de relevés 569 |

**Projet réel** : 2 OK, dont « direct : mêmes colonnes et types qu'un rejeu », vérifié sur les
vraies données ; les autres attendent les 12 mois.

**Test du contrôle lui-même** : une ligne dupliquée volontairement dans une copie de l'export
déclenche « ÉCHEC export : clé unique » et le code de sortie 1.
