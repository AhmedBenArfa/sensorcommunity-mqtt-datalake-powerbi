# Guide pratique — Lancer le broker et tester le flux

*Projet « Réseau de capteurs de qualité de l'air en direct » · port 1885*

## Cohabitation avec Olist

Ce projet utilise le port **1885**. Le broker d'Olist (port 1884) peut tourner en même temps
dans un autre terminal : chaque projet parle à son propre broker, avec ses propres topics et
identifiants clients.

| | Olist | Ce projet |
| --- | --- | --- |
| Broker | `.\mosquitto.exe -p 1884 -v` | `.\mosquitto.exe -p 1885 -v` |
| Topics | `business/livraisons`, `business/test` | `capteurs/horaire`, `capteurs/brut`, `capteurs/test` |
| Subscriber | `subscriber_livraisons` | `subscriber_capteurs` |

## Vue d'ensemble des terminaux

| Terminal | Dossier | Rôle | Reste ouvert ? |
| --- | --- | --- | --- |
| 1 — Broker | `C:\Program Files\mosquitto` | Mosquitto sur 1885 | Oui, tout le temps |
| 2 — Subscriber | `D:\Projet\SensorCommunity datalake` | Écrit Bronze et Silver | Oui, jusqu'à Ctrl+C |
| 3 — Publisher ou collecteur | `D:\Projet\SensorCommunity datalake` | Rejeu (s'arrête seul) ou direct (toutes les 5 min) | Rejeu : non ; direct : oui |
| 4 — Observateur (facultatif) | `C:\Program Files\mosquitto` | Affiche les messages | Oui, jusqu'à Ctrl+C |

**Ordre de lancement : 1 → 2 → (4) → 3. Ordre d'arrêt : 3 → 2 → 4 → 1.**

## Ce que fait Mosquitto, ce que fait le subscriber

**Mosquitto ne stocke rien durablement : il transporte.** Il reçoit un message et le remet
aux abonnés. C'est le **subscriber** qui écrit Bronze et Silver sur le disque, dans
`datalake/`. Fermer Mosquitto n'efface donc **rien** de Bronze ni de Silver.

| Si on arrête… | Conséquence | À la relance |
| --- | --- | --- |
| Le publisher (rejeu) | Il s'arrête seul à la fin | Republier le même `run_id` : Silver reconnaît les doublons |
| Le subscriber | Les messages s'accumulent sur le broker (session persistante, 1 000 au plus par défaut) | Il les reçoit et reprend ; les `event_id` déjà en Silver sont reconnus |
| Mosquitto | Plus aucun transport ; le collecteur continue d'appeler l'API et de remplir ses tampons d'heure ; ses relevés bruts restent en file en mémoire | Relancer le broker : le collecteur et le subscriber se reconnectent seuls ; les heures closes non publiées partent au cycle suivant |
| Le collecteur | Plus d'appel à l'API : un trou dans le direct, assumé et mesuré | Même commande, même `run_id` : il reprend son état (relevés vus, tampons, heures publiées) |

Deux précautions :
- **Ne pas redémarrer Mosquitto pendant que le subscriber est arrêté** : lancé sans fichier de
  configuration, le broker ne garde rien sur disque ; les messages en attente seraient perdus.
- **Ordre d'arrêt : collecteur ou publisher → subscriber → Mosquitto.**

## Bronze grandit, il n'est jamais reconstruit

Bronze n'est pas un fichier « complet » qu'on refait : c'est un **journal qu'on prolonge**.
Chaque lot du subscriber **ajoute** des lignes à la fin du fichier de son rejeu, sans jamais
réécrire les précédentes.

| Partition | Comment elle grandit |
| --- | --- |
| `bronze/horaire/scenario=natif/run_id=natif_v1/` | Remplie une fois par le rejeu des 12 mois (en un ou plusieurs lancements du même `run_id`) |
| `bronze/horaire/scenario=direct/run_id=direct_essai_1/` | Une heure de plus (94 lignes) environ 10 minutes après chaque heure complète |
| `bronze/brut/run_id=direct_essai_1/` | Environ 400 relevés de plus toutes les 5 minutes |

- Relancer Mosquitto, le subscriber et le collecteur avec le **même `run_id`** : la collecte
  **continue** dans la même partition.
- Un **nouveau `run_id`** : une nouvelle partition, l'ancienne reste intacte.

## Terminal 1 — Le broker

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1885 -v
```

On doit voir `Opening ipv4 listen socket on port 1885.` Si « Only one usage of each socket
address » apparaît, un broker tourne déjà sur 1885 :

```powershell
Get-NetTCPConnection -LocalPort 1885 -State Listen | Select-Object OwningProcess
Stop-Process -Id <numéro affiché>
```

## Test du broker

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/test -v             # terminal 2
.\mosquitto_pub.exe -h 127.0.0.1 -p 1885 -t capteurs/test -m "bonjour"   # terminal 3
```

Le terminal 2 affiche `capteurs/test bonjour`.

## Terminal 2 — Le subscriber

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json
```

On doit voir l'abonnement à `capteurs/horaire, capteurs/brut en QoS 1`. Dans le terminal 1 :
`New client connected ... as subscriber_capteurs`.

Au démarrage, le subscriber annonce `Gold activé : modèles v1-…` si les modèles et les seuils
figés sont dans `models/`, sinon `Gold désactivé` : Bronze et Silver continuent. Après avoir
figé les modèles, il faut relancer le subscriber pour activer Gold.

## Terminal 3 — Rejeu de l'historique

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id natif_v1
```

### Tests de robustesse (avec un `run_id` de test, distinct du rejeu principal)

```powershell
# Parcours + doublon de transport + messages invalides, sur une journée, lentement
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id test_parcours --from-date 2025-12-01 --to-date 2025-12-01 --rate 50 --duplicate-every 100 --send-invalid

# Coupure : arrêter le subscriber (Ctrl+C), publier, relancer le subscriber
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id test_coupure --from-date 2025-12-01 --to-date 2025-12-01 --limit 300
```

Bilans : `results\publisher_<run_id>.json` et `results\subscriber_<run_id>.json`.
Contrôle attendu : messages émis = reçus ; reçus = écrits en Silver + doublons + rejets.

## Terminal 3 — Collecte en direct

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id direct_v1
```

- Un appel à l'API toutes les 5 minutes ; chaque nouveau relevé part sur `capteurs/brut`.
- Environ 10 minutes après la fin de chaque heure complète, les 94 observations de l'heure
  partent sur `capteurs/horaire` (`scenario = direct`).
- La première heure publiée est la première heure **complète** après le lancement.
- Ctrl+C arrête proprement ; relancer la même commande reprend sans perte ni doublon.

## Terminal 4 — Observer les canaux

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/horaire -v   # observations horaires
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/brut -v      # relevés bruts du direct
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t "capteurs/#" -v       # tous les canaux du projet
```

## Téléchargement de l'archive (fenêtre séparée)

```powershell
cd "D:\Projet\SensorCommunity datalake"
.\env\Scripts\python.exe scripts\02_download_archive.py --config config\config.json
```

Plusieurs dizaines d'heures. Ctrl+C pour arrêter, la même commande pour reprendre. Suivi :
`Get-Content work\logs\02_download_archive.log -Tail 5 -Encoding UTF8`.
