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

Une heure non évaluable garde un score vide (invariant 11) ; la météo et les drapeaux ne
touchent jamais le score (invariant 6).
"""

import numpy as np
import pandas as pd

from common import quality

STAT_VARIABLES = ["log_ratio_area", "pm_ratio"]
MAD_TO_STD = 1.4826  # MAD x 1,4826 = écart-type, pour une distribution normale
GLOBAL_KEY = "global"
SOURCE_SENSOR = "capteur"
SOURCE_GLOBAL = "global"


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


def formula_text():
    """Formule de la règle, en clair, écrite dans le fichier du modèle."""
    return ("score = max( |log_ratio_area - mediane_capteur| / (1,4826 x MAD_capteur), "
            "|pm_ratio - mediane_capteur| / (1,4826 x MAD_capteur) ) ; "
            "references apprises sur les heures evaluables d'apprentissage ; reference globale "
            "si moins de min_sensor_hours heures ou dispersion nulle ; score vide si heure non evaluable")


def is_finite_or_empty(series):
    """Vrai si chaque valeur est finie ou vide (aucun infini)."""
    return bool(np.isfinite(series.dropna()).all())
