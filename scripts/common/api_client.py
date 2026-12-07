"""Client HTTP unique du projet : archive, API en direct et Open-Meteo.

Toutes les requêtes du projet passent par ce module, pour garantir partout :
- l'en-tête `User-Agent` avec un contact, exigé par Sensor.Community ;
- un délai d'attente ;
- un nombre de tentatives borné, avec pause entre deux essais ;
- une pause après chaque téléchargement de l'archive (service bénévole).
"""

import logging
import time
from pathlib import Path

import requests

LOGGER = logging.getLogger("api_client")

# Erreurs de transport passagères : connexion refusée ou coupée, délai dépassé,
# réponse interrompue en cours de transfert
TRANSIENT_ERRORS = (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError)

# Codes HTTP pour lesquels un nouvel essai a un sens (surcharge, indisponibilité passagère)
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ApiClient:
    """Session HTTP configurée une fois, réutilisée par tous les appels d'un script."""

    def __init__(self, config):
        """Prépare la session.

        Entrée : configuration chargée (section `http`).
        Règle : le User-Agent vient de la configuration, jamais du code.
        """
        http = config["http"]
        self.timeout = http["timeout_seconds"]
        self.max_attempts = http["max_attempts"]
        self.retry_pause = http["retry_pause_seconds"]
        self.archive_pause = http["archive_pause_seconds"]
        self.session = requests.Session()
        self.session.headers["User-Agent"] = http["user_agent"]

    def _get(self, url, params=None):
        """Envoie une requête GET avec tentatives bornées.

        Entrée : adresse, paramètres éventuels.
        Sortie : réponse `requests` (statut 200 ou 404).
        Règle : 404 est renvoyé tel quel (pour l'archive, c'est un jour sans
        donnée, pas une erreur) ; les erreurs passagères sont réessayées au plus
        `max_attempts` fois ; au-delà, l'exception remonte : jamais de boucle en rafale.
        """
        last_error = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
            except TRANSIENT_ERRORS as error:
                last_error = error
                LOGGER.warning("Essai %d/%d échoué pour %s : %s", attempt, self.max_attempts, url, error)
            else:
                if response.status_code in (200, 404):
                    return response
                last_error = requests.HTTPError(f"HTTP {response.status_code} pour {url}")
                if response.status_code not in RETRYABLE_STATUS:
                    raise last_error
                LOGGER.warning("Essai %d/%d : HTTP %d pour %s", attempt, self.max_attempts,
                               response.status_code, url)
            if attempt < self.max_attempts:
                time.sleep(self.retry_pause)
        raise last_error

    def get_json(self, url, params=None):
        """Renvoie le JSON d'une adresse.

        Entrée : adresse, paramètres éventuels.
        Sortie : objet Python décodé.
        Règle : une réponse 404 ou non JSON lève une erreur explicite.
        """
        response = self._get(url, params=params)
        if response.status_code == 404:
            raise FileNotFoundError(f"404 pour {url}")
        return response.json()

    def get_text(self, url):
        """Renvoie le texte d'une page (ex. liste de fichiers d'un dossier de l'archive).

        Sortie : texte, ou None si la page n'existe pas (404).
        """
        response = self._get(url)
        if response.status_code == 404:
            return None
        response.encoding = response.encoding or "utf-8"
        return response.text

    def download(self, url, target):
        """Télécharge un fichier de l'archive, sans jamais retélécharger un fichier présent.

        Entrée : adresse, chemin cible.
        Sortie : "present" (déjà là, aucun appel), "telecharge" ou "absent" (404).
        Règle : écriture dans un fichier `.part` puis renommage, pour qu'une
        coupure ne laisse jamais un fichier tronqué passer pour complet ; pause
        `archive_pause_seconds` après chaque appel réel au service.
        """
        target = Path(target)
        if target.is_file():
            return "present"
        response = self._get(url)
        time.sleep(self.archive_pause)
        if response.status_code == 404:
            return "absent"
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(response.content)
        partial.replace(target)
        return "telecharge"
