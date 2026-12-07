# Guide pratique — Lancer le broker et tester le flux

*Projet « Réseau de capteurs de qualité de l'air en direct » · port 1885*

## Cohabitation avec Olist

Ce projet utilise le port **1885**. Le broker d'Olist (port 1884) peut tourner en même temps
dans un autre terminal : chaque projet parle à son propre broker.

| | Olist | Ce projet |
| --- | --- | --- |
| Broker | `.\mosquitto.exe -p 1884 -v` | `.\mosquitto.exe -p 1885 -v` |
| Topic de test | `business/test` | `capteurs/test` |

## Terminal 1 — Le broker

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1885 -v
```

On doit voir `Opening ipv4 listen socket on port 1885.` Ne pas fermer ce terminal.

Si le message « Only one usage of each socket address » apparaît, un broker tourne déjà sur
1885 :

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

## Observer les canaux du projet

```powershell
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/horaire -v   # observations horaires
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/brut -v      # relevés bruts du direct
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t "capteurs/#" -v       # tous les canaux du projet
```

> Les commandes du subscriber, du publisher et du collecteur seront ajoutées ici au fil de
> l'écriture des scripts 09, 10 et 11.
