# Étape 0 — Mise en place du projet

*Projet « Réseau de capteurs de qualité de l'air en direct » · 2026-12-07*

> Depuis le 2026-12-11, les messages passent par **Kafka** et non plus par Mosquitto (voir l'étape 15) :
> cette fiche décrit l'étape telle qu'elle a été réalisée et vérifiée à l'époque.

## Objectif

Préparer un dépôt et un poste prêts pour tout le projet : gestion de versions, environnement
Python isolé, configuration centralisée et broker MQTT qui **ne gêne pas le projet Olist**.

## Ce qui a été fait

| Élément | Résultat |
| --- | --- |
| Dépôt Git | Branche `main`, dépôt GitHub `sensorcommunity-kafka-datalake-powerbi`, commits au nom d'Ahmed Ben Arfa |
| Garde-fou des messages de commit | Script `commit-msg` qui refuse les messages non conformes aux règles du projet |
| Arborescence | `config/`, `registry/`, `source/`, `work/`, `scripts/common/`, `datalake/`, `models/`, `quality/`, `reference/`, `samples/`, `results/`, `docs/`, `powerbi/` |
| Configuration | `config/config.example.json` (versionné) copié en `config/config.json` (local) |
| Environnement Python | Dossier `env/` + versions figées dans `requirements.txt` |
| Broker MQTT | Port 1885, topic de test `capteurs/test` |

## 1. Ce qui est versionné, ce qui ne l'est pas

| Exclu du dépôt | Raison |
| --- | --- |
| `env/` | Se recrée avec `requirements.txt` |
| `source/` | Archive et météo téléchargées : volumineuses, retéléchargeables par les scripts 02 et 03 |
| `work/`, `datalake/` | Produits par les scripts : se reconstruisent |
| `config/config.json` | Copie locale de la configuration |

Le registre des capteurs (`registry/`), les modèles, les contrôles de qualité, les résultats
et les échantillons **sont** versionnés : ce sont les preuves du projet.

## 2. Un seul fichier de configuration

Aucun chemin, port, topic, graine, seuil, zone ou cadence n'est écrit dans le code : tout est
lu dans `config/config.json` par `scripts/common/config.py`, qui vérifie que toutes les clés
sont présentes et refuse un intervalle d'appel de l'API inférieur à 5 minutes.

Les points encore ouverts (zone, période, seuils…) valent `null`. Un script qui en a besoin
s'arrête avec un message clair au lieu de supposer une valeur.

## 3. Deux projets sur le même poste : ports et canaux séparés

Un broker Mosquitto écoute sur **un port**. Deux brokers ne peuvent pas partager le même port,
et deux clients avec le même identifiant se déconnectent mutuellement. Pour que ce projet et
celui d'Olist tournent en même temps :

| | Service Windows | Olist | Ce projet |
| --- | --- | --- | --- |
| Port | 1883 | 1884 | **1885** |
| Topics | — | `business/livraisons` | `capteurs/horaire`, `capteurs/brut` |
| Topic de test | — | `business/test` | `capteurs/test` |
| Client subscriber | — | `subscriber_livraisons` | `subscriber_capteurs` |
| Clients publieurs | — | — | `publisher_capteurs`, `collector_capteurs` |

Chaque projet a donc son propre broker, sur son propre port : un message de l'un ne peut
jamais arriver chez l'autre.

## 4. Test du broker (trois terminaux)

```powershell
cd "C:\Program Files\mosquitto"
.\mosquitto.exe -p 1885 -v                                               # terminal 1 : broker
.\mosquitto_sub.exe -h 127.0.0.1 -p 1885 -t capteurs/test -v             # terminal 2 : réception
.\mosquitto_pub.exe -h 127.0.0.1 -p 1885 -t capteurs/test -m "bonjour"   # terminal 3 : publication
```

Résultat attendu : le terminal 2 affiche `capteurs/test bonjour`.

## 5. L'environnement Python

| Bibliothèque | Usage |
| --- | --- |
| paho-mqtt 2.2.0 | Client MQTT (constructeur avec `CallbackAPIVersion.VERSION2`) |
| pandas 3.1.1, numpy 2.5.5 | Lecture, agrégation horaire, jointures |
| pyarrow 26.0.1 | Parquet |
| scikit-learn 1.9.1, joblib 1.6.0 | Isolation Forest |
| requests 2.34.2 | Appels à l'archive, à l'API et à Open-Meteo |

## Points clés

- **Configuration centralisée** : changer de port ou de zone se fait en un seul endroit.
- **Ports et identifiants distincts** : les deux projets cohabitent sans interférence.
- **Points ouverts explicites** : une valeur non décidée reste vide, jamais supposée.
