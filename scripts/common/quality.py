"""Règles de qualité : éligibilité d'une heure aux détecteurs, motifs et drapeaux.

Partagé par la préparation hors ligne (script 04, pour la médiane de zone et
l'apprentissage) et par le subscriber (Silver) : une heure est jugée de la même façon
qu'elle vienne de l'archive, du rejeu ou du direct.

Une heure non éligible n'est jamais supprimée : elle garde un motif et un score vide
(« non évaluée » n'est pas « normale »). Un drapeau n'empêche jamais l'évaluation.
"""

import numpy as np
import pandas as pd

# Motifs normalisés, dans l'ordre où ils sont testés : le premier qui s'applique est retenu
REASON_SILENT = "heure_silencieuse"
REASON_FEW_READINGS = "trop_peu_de_releves"
REASON_NOT_FINITE = "valeur_non_finie"
REASON_OUT_OF_RANGE = "valeur_hors_plage"
REASON_PM10_ZERO = "pm10_nul"
REASON_FEW_NEIGHBOURS = "voisinage_insuffisant"

STATUS_OK = "ok"
STATUS_NOT_EVALUATED = "non_evaluee"

# Drapeaux d'aide à la lecture
FLAG_HUMIDITY = "humidite_elevee"
FLAG_NO_CLIMATE = "climat_absent"
FLAG_INCOMPLETE = "releves_incomplets"


def base_reason(hours, min_readings, pm_min, pm_max):
    """Motif de non-éligibilité propre à l'emplacement, sans regarder ses voisins.

    Entrée : table emplacement-heure (`n_readings`, `pm25_median`, `pm10_median`),
    relevés minimaux, plage physique du capteur de particules.
    Sortie : série de motifs (vide = éligible de base).
    Règle : l'ordre des tests est fixe ; un niveau très élevé mais dans la plage
    physique reste éligible (c'est un signal, pas une erreur).
    """
    n_readings = hours["n_readings"]
    pm25 = hours["pm25_median"].astype("float64")
    pm10 = hours["pm10_median"].astype("float64")
    finite = np.isfinite(pm25) & np.isfinite(pm10)
    in_range = pm25.between(pm_min, pm_max) & pm10.between(pm_min, pm_max)
    conditions = [
        n_readings == 0,
        n_readings < min_readings,
        ~finite,
        ~in_range,
        pm10 <= 0,
    ]
    reasons = [REASON_SILENT, REASON_FEW_READINGS, REASON_NOT_FINITE, REASON_OUT_OF_RANGE,
               REASON_PM10_ZERO]
    return pd.Series(np.select(conditions, reasons, default=""), index=hours.index, dtype="object")


def final_reason(base, area_n_sensors, min_area_sensors):
    """Motif final : motif de base, sinon voisinage insuffisant.

    Entrée : motifs de base, effectif des emplacements éligibles de l'heure, minimum requis.
    Sortie : série de motifs (vide = heure évaluée par les détecteurs).
    Règle : sans assez de voisins, la médiane de zone n'est pas fiable et l'écart
    au voisinage n'a pas de sens.
    """
    few_neighbours = (base == "") & (area_n_sensors < min_area_sensors)
    return base.where(~few_neighbours, REASON_FEW_NEIGHBOURS)


def quality_status(reason):
    """Statut de qualité déduit du motif : `ok` si éligible, `non_evaluee` sinon."""
    return pd.Series(np.where(reason == "", STATUS_OK, STATUS_NOT_EVALUATED), index=reason.index)


def flags(hours, humidity_threshold, availability_threshold):
    """Drapeaux d'aide à la lecture, séparés par `|` (vide si aucun).

    Entrée : table avec `humidity_median`, `completeness`, `n_readings` ; seuils.
    Sortie : série de textes.
    Règle : un drapeau ne modifie jamais un score ni l'éligibilité (invariant 6).
    """
    humidity = hours["humidity_median"].astype("float64")
    parts = pd.DataFrame({
        FLAG_HUMIDITY: humidity > humidity_threshold,
        FLAG_NO_CLIMATE: humidity.isna() & hours["temperature_median"].isna(),
        FLAG_INCOMPLETE: (hours["n_readings"] > 0) & (hours["completeness"] < availability_threshold),
    }, index=hours.index)
    return parts.apply(lambda row: "|".join(name for name, on in row.items() if on), axis=1)
