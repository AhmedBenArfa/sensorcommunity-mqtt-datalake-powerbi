# Guide — Faire tourner le projet sur un autre ordinateur

*Projet « Réseau de capteurs de qualité de l'air en direct » · Kafka (Docker), port 9092*

Ce guide sert à préparer un second poste Windows (par exemple un ordinateur portable) pour la
démonstration. Il ne dépend pas de l'emplacement du dossier sur ce poste : toutes les commandes
se tapent **depuis le dossier du projet**, avec des chemins relatifs.

## Ce que le dépôt GitHub ne contient pas

Le dépôt contient le code, le registre des capteurs, la configuration d'exemple et la
documentation. Il ne contient volontairement ni les données, ni l'environnement Python :

| Élément | Taille sur le poste principal (2026-12-11) | Sur le second poste |
| --- | --- | --- |
| `env/` (environnement Python) | 414 Mo | À **recréer**, jamais à copier (il dépend du poste) |
| `config/config.json` | quelques Ko | À copier, ou à recréer depuis `config.example.json` |
| `work/` (tables préparées, dont la journée d'essai de la démonstration) | 335 Mo | À copier |
| `datalake/` (Bronze, Silver, Gold des 12 mois, injections, direct, export Power BI) | 1 186 Mo | À copier pour montrer l'existant |
| `source/` (archive téléchargée) | 2,2 Go | Inutile pour la démonstration |
| Messages Kafka | — | Kafka repart vide ; les scripts recréent les topics seuls |

## 1. Installer (une fois)

1. **Python 3.13** (version utilisée : 3.13.17) depuis python.org, en cochant « Add python.exe
   to PATH ».
2. **Docker Desktop** pour Windows, puis le démarrer une première fois et accepter ses
   conditions.
3. Vérifier, dans un nouveau PowerShell :

```powershell
python --version
docker --version
```

## 2. Copier le projet (sur le poste principal)

Copier tout le dossier du projet sur une clé USB **sauf `env` et `source`**. Depuis PowerShell,
dans le dossier du projet du poste principal, en remplaçant `E:` par la lettre de la clé :

```powershell
robocopy . "E:\SensorCommunity datalake" /E /XD env source
```

La copie pèse environ 1,6 Go (relevé du 2026-12-11). Elle emporte aussi `config\config.json`,
`work\`, `datalake\`, `models\` et l'historique Git. Sur le
second poste, copier ce dossier où l'on veut (bureau, `Documents`, autre disque).

**Avant la copie**, arrêter le collecteur puis le subscriber du poste principal (Ctrl+C dans
chaque fenêtre, attendre `Bilan … ajouté` pour le subscriber) pour que les fichiers du Data Lake
soient complets ; les relancer ensuite si l'on veut que le direct continue sur ce poste.

Le second poste doit aussi avoir **Power BI Desktop** et une connexion internet au premier
lancement (installation des paquets Python et téléchargement de l'image Kafka).

## 3. Ouvrir PowerShell dans le dossier du projet (second poste)

Dans l'Explorateur, ouvrir le dossier copié, puis clic droit dans le vide → **Ouvrir dans le
Terminal**. Vérifier qu'on est au bon endroit :

```powershell
Test-Path docker-compose.yml
```

Résultat attendu : `True`. **Toutes les commandes suivantes se tapent depuis ce dossier.**

## 4. Recréer l'environnement Python (une fois)

```powershell
python -m venv env
.\env\Scripts\python.exe -m pip install -r requirements.txt
```

Si `config\config.json` n'a pas été copié :

```powershell
copy config\config.example.json config\config.json
```

## 5. Tout démarrer

**Docker Desktop** : l'ouvrir depuis le menu Démarrer, puis attendre qu'il réponde :

```powershell
docker info --format "{{.ServerVersion}}"
```

La commande doit afficher un numéro de version ; sinon, attendre quelques secondes et la relancer.

**Kafka** :

```powershell
docker compose up -d
docker ps --filter name=kafka_capteurs
```

Résultat attendu : `kafka_capteurs   Up …   127.0.0.1:9092->9092/tcp`. Au premier lancement,
Docker télécharge l'image `apache/kafka:4.3.1` (quelques minutes, connexion internet requise).

**Subscriber** (nouvelle fenêtre) :

```powershell
Start-Process powershell.exe -WorkingDirectory (Get-Location) -ArgumentList "-NoExit","-Command","`$host.UI.RawUI.WindowTitle = 'Subscriber capteurs (Kafka)'; .\env\Scripts\python.exe scripts\11_subscriber.py --config config\config.json"
```

**Collecteur du direct** (nouvelle fenêtre), avec un `run_id` **propre au second poste** :

```powershell
Start-Process powershell.exe -WorkingDirectory (Get-Location) -ArgumentList "-NoExit","-Command","`$host.UI.RawUI.WindowTitle = 'Collecteur direct (Kafka)'; .\env\Scripts\python.exe scripts\10_collector_live.py --config config\config.json --run-id demo_laptop"
```

Pourquoi un autre `run_id` : le poste principal continue sa collecte `direct_essai_1`. Deux
collecteurs sur le même `run_id` tiendraient deux états différents de la même session. Les
heures de `direct_essai_1` copiées dans `datalake\` restent lisibles sur le second poste.

Deux collecteurs (un par poste) font chacun un appel toutes les 5 minutes : pour respecter le
service, ne laisser tourner celui du second poste que le temps de la démonstration.

## 6. Vérifier que tout marche (avant de passer devant le professeur)

**Test de Kafka** :

```powershell
"bonjour" | docker exec -i kafka_capteurs /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic capteurs.test
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.test --from-beginning --max-messages 1
```

Résultat attendu : `bonjour`. Le topic `capteurs.test` est créé au premier lancement du
subscriber : lancer celui-ci avant ce test.

**Publication courte, sur un `run_id` de répétition** :

```powershell
.\env\Scripts\python.exe scripts\09_publisher.py --config config\config.json --scenario natif --run-id repet_laptop --input work\essai\observations_prepared.parquet --limit 30 --rate 2
.\env\Scripts\python.exe scripts\outils\lire_couche.py --config config\config.json --couche silver --run-id repet_laptop --location-id 347
```

Résultat attendu : `confirmés : 30/30`, puis 30 lignes en Silver.

**Relevés du direct** : après 5 minutes au plus, des relevés défilent ici (Ctrl+C pour arrêter) :

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic capteurs.brut
```

**Retard du subscriber** (colonne `LAG` à 0 quelques secondes après chaque envoi) :

```powershell
docker exec kafka_capteurs /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group subscriber_capteurs
```

## 7. La démonstration

Suivre `docs/scenario_demonstration.md` (ou son PDF) à partir de « Préparation : ouvrir les
terminaux », en sautant les `cd` (on est déjà dans le dossier). Les `run_id` `demo_prof`,
`demo_doublon` et `demo_coupure` sont libres. Pour la partie « direct » :

- étape 11 (relevés bruts qui défilent) : le collecteur `demo_laptop` les produit en direct ;
- étapes 12 et 13 : garder `direct_essai_1`, dont les heures ont été copiées avec `datalake\`.

## 7 bis. Power BI sur le second poste

Le rapport lit les CSV d'un dossier fixé par le paramètre `DossierExport`, qui contient le
chemin du poste principal. Sur le second poste : ouvrir `powerbi\CapteursQualiteAir.pbip`,
**Accueil → Transformer les données → Modifier les paramètres**, remplacer la valeur par le
chemin complet du dossier `datalake\gold\export` de la copie (dans l'Explorateur : clic dans la
barre d'adresse de ce dossier, puis copier), valider, puis **Actualiser**. Les cartes doivent
afficher les valeurs de référence de `run_checks.py` (par exemple 823 440 heures attendues).

## 8. Tout arrêter

Ctrl+C dans la fenêtre du collecteur, puis dans celle du subscriber (attendre `Bilan … ajouté`),
puis :

```powershell
docker compose stop
```

Les messages et les fichiers du Data Lake restent sur le disque. Ne jamais utiliser
`docker compose down -v`, qui efface les messages de Kafka.
