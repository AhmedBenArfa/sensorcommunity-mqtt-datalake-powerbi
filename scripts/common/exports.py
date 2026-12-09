"""Lignes des exports Power BI : une seule source pour le subscriber et le script 12.

Le subscriber ajoute les nouvelles heures aux CSV au fil de l'eau ; le script 12 les
reconstruit en entier. Les deux passent par ces fonctions : mêmes colonnes, même format.

Format CSV : UTF-8, virgule, point décimal, horodatages `AAAA-MM-JJ HH:MM:SS` en UTC,
6 chiffres significatifs, valeur absente = champ vide.
"""

import pandas as pd

from common import quality

CSV_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
# 6 chiffres significatifs : retire les queues de calcul flottant (46.635000000000005)
CSV_FLOAT_FORMAT = "%.6g"
METHODS = {"regle_statistique": "stat", "isolation_forest": "iforest"}
FLAG_NAMES = [quality.FLAG_HUMIDITY, quality.FLAG_NO_CLIMATE, quality.FLAG_INCOMPLETE]
FACT_COLUMNS = [
    "location_id", "hour_utc", "date", "hour_of_day", "pm25_median", "pm10_median", "humidity_median",
    "temperature_median", "n_readings", "completeness", "is_available",
    *[f"flag_{name}" for name in FLAG_NAMES], "quality_status", "quality_reason", "evaluated",
    "model_name", "model_version", "score", "threshold", "decision",
]
MAIN_FACT_FILE = "fact_observations.csv"
DIRECT_FACT_FILE = "fact_observations_direct.csv"


def add_time_columns(frame):
    """Ajoute `date` (AAAA-MM-JJ) et `hour_of_day` (0-23, UTC) à partir de `hour_utc`."""
    frame["date"] = frame["hour_utc"].dt.strftime("%Y-%m-%d")
    frame["hour_of_day"] = frame["hour_utc"].dt.hour.astype("int64")
    return frame


def decision_text(flags):
    """Décision en texte : `signalee`, `non_signalee`, ou vide si l'heure n'est pas évaluée."""
    text = flags.map({True: "signalee", False: "non_signalee"})
    return text.where(flags.notna(), None)


def observations(gold, model_name):
    """Table de faits des observations, jugées par une méthode.

    Entrée : lignes Gold, nom de la méthode (`regle_statistique` ou `isolation_forest`).
    Sortie : DataFrame aux colonnes `FACT_COLUMNS`, trié par heure puis emplacement.
    Règle : les drapeaux deviennent des colonnes 0/1 (filtrables dans Power BI) ; la
    médiane de zone n'y figure pas (elle se lit dans fact_zone_heure).
    """
    suffix = METHODS[model_name]
    facts = add_time_columns(gold.copy())
    for name in FLAG_NAMES:
        facts[f"flag_{name}"] = facts["flags"].str.split("|").apply(lambda parts, n=name: int(n in parts))
    facts["evaluated"] = facts["evaluated"].astype("int64")
    facts["model_name"] = model_name
    facts["score"] = facts[f"score_{suffix}"]
    facts["threshold"] = facts[f"threshold_{suffix}"]
    facts["decision"] = decision_text(facts[f"flag_{suffix}"])
    return facts[FACT_COLUMNS].sort_values(["hour_utc", "location_id"]).reset_index(drop=True)


def csv_ready(frame):
    """Copie prête pour l'écriture CSV : horodatages en texte UTC lisible."""
    out = frame.copy()
    for column in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[column]):
            out[column] = out[column].dt.strftime(CSV_TIME_FORMAT)
    return out


def append_csv(frame, path):
    """Ajoute des lignes à la fin d'un CSV d'export ; en-tête écrit seulement à la création.

    Règle : mode ajout, les lignes déjà présentes ne sont jamais réécrites (invariant 18).
    """
    if frame.empty:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.is_file()
    csv_ready(frame).to_csv(path, mode="a", header=is_new, index=False, encoding="utf-8", na_rep="",
                            float_format=CSV_FLOAT_FORMAT)
    return len(frame)
