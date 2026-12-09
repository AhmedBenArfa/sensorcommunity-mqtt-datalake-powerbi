"""Détecteurs d'heures atypiques : une seule source pour l'apprentissage et pour Gold.

Règle statistique (point ouvert n° 8, décidé le 2026-12-08) :
  - deux variables qui comparent un capteur à lui-même et à ses voisins :
    `log_ratio_area` (position par rapport à la médiane de zone) et `pm_ratio`
    (rapport PM2,5 / PM10) ;
  - pour chaque capteur et chaque variable : référence = médiane, dispersion = écart
    absolu médian (MAD), apprises sur les heures évaluables d'apprentissage ;
  - repli sur la référence globale (tous capteurs) si le capteur a moins de
    `detection.min_sensor_hours` heures d'apprentissage, ou si sa dispersion est nulle ;
  - écart d'une heure = |valeur - médiane| / (1,4826 x MAD), dans les deux sens ;
  - score = maximum des deux écarts.

Le facteur 1,4826 rend la MAD comparable à un écart-type : un écart de 3 se lit
« environ trois écarts-types habituels de ce capteur ». Il ne change pas le classement des
heures, seulement l'échelle du score.

Isolation Forest (point ouvert n° 7b, décidé le 2026-12-09) :
  - cinq variables, aucun identifiant : PM2,5 et PM10 en échelle logarithmique,
    rapport PM2,5 / PM10, écart à la zone, complétude ; l'humidité n'y entre pas (elle
    reste un drapeau explicatif), si bien que les deux méthodes jugent les mêmes heures ;
  - score = l'anomalie de l'article d'origine (Liu, Ting et Zhou, 2008), entre 0 et 1,
    qui AUGMENTE avec le caractère inhabituel de l'heure.

Une heure non évaluable garde un score vide (invariant 11) ; la météo et les drapeaux ne
touchent jamais le score (invariant 6).
"""

import hashlib
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from common import quality

STAT_VARIABLES = ["log_ratio_area", "pm_ratio"]
MAD_TO_STD = 1.4826  # MAD x 1,4826 = écart-type, pour une distribution normale
GLOBAL_KEY = "global"
SOURCE_SENSOR = "capteur"
SOURCE_GLOBAL = "global"

# Fichiers des modèles figés (dossier `paths.models`)
RULE_FILE = "stat_rule.json"
IFOREST_FILE = "iforest.joblib"
THRESHOLDS_FILE = "thresholds.json"
GOLD_EXTRA_COLUMNS = ["score_stat", "flag_stat", "threshold_stat", "score_iforest", "flag_iforest",
                      "threshold_iforest", "model_version", "evaluated", "decided_at"]

# Variables d'Isolation Forest : nom -> définition (écrite dans models/features.json)
IFOREST_FEATURES = {
    "log_pm25": "ln(1 + pm25_median)",
    "log_pm10": "ln(1 + pm10_median)",
    "pm_ratio": "pm25_median / pm10_median",
    "log_ratio_area": "ln((pm25_median + 1) / (area_pm25_median + 1))",
    "completeness": "n_readings / releves attendus, plafonne a 1",
}


def median_and_mad(values):
    """Médiane et écart absolu médian d'une série (valeurs vides ignorées)."""
    values = pd.Series(values, dtype="float64").dropna()
    median = float(values.median())
    return median, float((values - median).abs().median())


def fit_stat_rule(training, min_sensor_hours):
    """Apprend les références de la règle statistique.

    Entrée : heures évaluables d'apprentissage (`location_id` + variables), nombre
    d'heures minimal pour une référence propre au capteur.
    Sortie : dictionnaire {"global": {...}, "capteurs": {location_id: {...}}} ; pour chaque
    variable : `median`, `mad`, `source` (capteur ou global) et `motif_repli` éventuel.
    """
    global_ref = {}
    for variable in STAT_VARIABLES:
        median, mad = median_and_mad(training[variable])
        if not mad > 0:
            raise ValueError(f"Dispersion globale nulle pour {variable} : règle inutilisable")
        global_ref[variable] = {"median": median, "mad": mad}

    sensors = {}
    for location_id, hours in training.groupby("location_id"):
        entry = {"heures_apprentissage": int(len(hours))}
        for variable in STAT_VARIABLES:
            median, mad = median_and_mad(hours[variable])
            if len(hours) < min_sensor_hours:
                entry[variable] = {**global_ref[variable], "source": SOURCE_GLOBAL,
                                   "motif_repli": "heures_insuffisantes"}
            elif not mad > 0:
                entry[variable] = {**global_ref[variable], "source": SOURCE_GLOBAL,
                                   "motif_repli": "dispersion_nulle"}
            else:
                entry[variable] = {"median": median, "mad": mad, "source": SOURCE_SENSOR}
        sensors[int(location_id)] = entry
    return {GLOBAL_KEY: global_ref, "capteurs": sensors}


def reference_for(rule, location_id):
    """Référence d'un emplacement ; la globale s'il n'a aucune heure d'apprentissage."""
    sensors = rule["capteurs"]
    key = location_id if location_id in sensors else str(location_id)
    if key in sensors:
        return sensors[key]
    return {variable: {**rule[GLOBAL_KEY][variable], "source": SOURCE_GLOBAL,
                       "motif_repli": "aucune_heure_apprentissage"} for variable in STAT_VARIABLES}


def score_stat_rule(hours, rule):
    """Score de la règle statistique pour chaque heure.

    Entrée : table emplacement-heure (variables, `quality_status`), règle apprise.
    Sortie : DataFrame aligné sur `hours` : un écart par variable (`ecart_<variable>`)
    et `score_stat` = maximum des deux.
    Règle : score vide pour une heure non évaluable, jamais 0 (invariant 11).
    """
    result = pd.DataFrame(index=hours.index)
    medians = {v: hours["location_id"].map(lambda loc, v=v: reference_for(rule, int(loc))[v]["median"])
               for v in STAT_VARIABLES}
    mads = {v: hours["location_id"].map(lambda loc, v=v: reference_for(rule, int(loc))[v]["mad"])
            for v in STAT_VARIABLES}
    evaluable = hours["quality_status"] == quality.STATUS_OK
    for variable in STAT_VARIABLES:
        deviation = (hours[variable] - medians[variable]).abs() / (MAD_TO_STD * mads[variable])
        result[f"ecart_{variable}"] = deviation.where(evaluable).astype("float64")
    result["score_stat"] = result[[f"ecart_{v}" for v in STAT_VARIABLES]].max(axis=1, skipna=False)
    result["score_stat"] = result["score_stat"].where(evaluable).astype("float64")
    return result


def iforest_features(hours):
    """Variables d'Isolation Forest, dans l'ordre de `IFOREST_FEATURES`.

    Entrée : table emplacement-heure (mesures et variables dérivées de Silver).
    Sortie : DataFrame aligné sur `hours`, une colonne par variable.
    Règle : le logarithme ramène les niveaux de particules, très étalés (de 1 à plusieurs
    centaines de µg/m³), à une échelle où un épisode n'écrase pas tout le reste ;
    `ln(1 + x)` garde un PM2,5 nul lisible.
    """
    return pd.DataFrame({
        "log_pm25": np.log1p(hours["pm25_median"].astype("float64")),
        "log_pm10": np.log1p(hours["pm10_median"].astype("float64")),
        "pm_ratio": hours["pm_ratio"].astype("float64"),
        "log_ratio_area": hours["log_ratio_area"].astype("float64"),
        "completeness": hours["completeness"].astype("float64"),
    }, index=hours.index)[list(IFOREST_FEATURES)]


def fit_iforest(training, n_estimators, max_samples, seed):
    """Entraîne Isolation Forest sur les heures évaluables d'apprentissage.

    Entrée : heures d'apprentissage évaluables, nombre d'arbres, taille de l'échantillon
    de chaque arbre, graine.
    Sortie : modèle entraîné.
    Règle : graine fixée (deux entraînements donnent le même modèle) ; aucune heure
    de validation ni de test.
    """
    model = IsolationForest(n_estimators=n_estimators, max_samples=min(max_samples, len(training)),
                            random_state=seed)
    return model.fit(iforest_features(training).to_numpy())


def score_iforest(hours, model):
    """Score d'Isolation Forest pour chaque heure.

    Entrée : table emplacement-heure (variables, `quality_status`), modèle entraîné.
    Sortie : Series `score_iforest` alignée sur `hours`, entre 0 et 1, plus haut = plus
    inhabituel ; vide pour une heure non évaluable (invariant 11).
    """
    result = pd.Series(np.nan, index=hours.index, name="score_iforest", dtype="float64")
    evaluable = hours["quality_status"] == quality.STATUS_OK
    if evaluable.any():
        # score_samples renvoie l'opposé du score d'anomalie de l'article : on le retourne
        result[evaluable] = -model.score_samples(iforest_features(hours[evaluable]).to_numpy())
    return result


def decide(scores, threshold):
    """Décision d'une méthode pour chaque heure : signalée si le score dépasse le seuil.

    Entrée : scores (vides pour les heures non évaluables), seuil figé sur la validation.
    Sortie : Series booléenne nullable : True = signalée, False = non signalée, vide =
    non évaluée (invariant 11 : non évaluée ne veut pas dire normale).
    """
    decision = (scores > threshold).astype("boolean")
    decision[scores.isna()] = pd.NA
    return decision


def load_models(model_dir, registry_path):
    """Charge la règle, le modèle et les seuils figés, pour juger des heures (Gold).

    Entrée : dossier des modèles, chemin du registre en service.
    Sortie : dictionnaire (rule, iforest, thresholds, model_version).
    Règle : refus si un fichier manque (FileNotFoundError), si le registre n'est pas
    celui des modèles, ou si la règle ou le modèle ont changé depuis la fixation des seuils
    (ValueError) : juger avec des pièces qui ne vont pas ensemble serait faux.
    """
    paths = [model_dir / name for name in (RULE_FILE, IFOREST_FILE, THRESHOLDS_FILE)]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Modèles absents : {', '.join(missing)}")
    thresholds = json.loads(paths[2].read_text(encoding="utf-8"))
    registry_hash = hashlib.sha256(registry_path.read_bytes()).hexdigest()
    if thresholds["empreinte_registre_sha256"] != registry_hash:
        raise ValueError("Le registre en service n'est pas celui des modèles : nouvelle version complète requise")
    # Les seuils ne valent que pour la règle et le modèle exacts sur lesquels ils ont été fixés
    for path, key in ((paths[0], "empreinte_regle_sha256"), (paths[1], "empreinte_iforest_sha256")):
        if hashlib.sha256(path.read_bytes()).hexdigest() != thresholds[key]:
            raise ValueError(f"{path.name} a changé depuis la fixation des seuils : nouvelle version complète requise")
    return {"rule": json.loads(paths[0].read_text(encoding="utf-8")), "iforest": joblib.load(paths[1]),
            "thresholds": thresholds, "model_version": thresholds["model_version"]}


def judge(silver, models, decided_at):
    """Ajoute à des lignes Silver les scores et décisions des deux méthodes (Gold).

    Entrée : lignes Silver, modèles chargés par `load_models`, instant de la décision (UTC).
    Sortie : DataFrame = Silver + `GOLD_EXTRA_COLUMNS`.
    Règle : seuils figés lus dans `thresholds.json` ; heure non évaluée -> scores et
    décisions vides, `evaluated` = False (invariant 11).
    """
    gold = silver.copy()
    methods = models["thresholds"]["methodes"]
    stat_threshold = float(methods["regle_statistique"]["seuil"])
    iforest_threshold = float(methods["isolation_forest"]["seuil"])
    gold["score_stat"] = score_stat_rule(silver, models["rule"])["score_stat"]
    gold["threshold_stat"] = stat_threshold
    gold["flag_stat"] = decide(gold["score_stat"], stat_threshold)
    gold["score_iforest"] = score_iforest(silver, models["iforest"])
    gold["threshold_iforest"] = iforest_threshold
    gold["flag_iforest"] = decide(gold["score_iforest"], iforest_threshold)
    gold["model_version"] = models["model_version"]
    gold["evaluated"] = silver["quality_status"] == quality.STATUS_OK
    gold["decided_at"] = decided_at
    return gold[list(silver.columns) + GOLD_EXTRA_COLUMNS]


def formula_text():
    """Formule de la règle, en clair, écrite dans le fichier du modèle."""
    return ("score = max( |log_ratio_area - mediane_capteur| / (1,4826 x MAD_capteur), "
            "|pm_ratio - mediane_capteur| / (1,4826 x MAD_capteur) ) ; "
            "references apprises sur les heures evaluables d'apprentissage ; reference globale "
            "si moins de min_sensor_hours heures ou dispersion nulle ; score vide si heure non evaluable")


def is_finite_or_empty(series):
    """Vrai si chaque valeur est finie ou vide (aucun infini)."""
    return bool(np.isfinite(series.dropna()).all())
