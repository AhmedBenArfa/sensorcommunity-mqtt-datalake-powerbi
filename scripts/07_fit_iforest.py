"""Entraîne Isolation Forest sur les heures évaluables de la période d'apprentissage.

Idée : un arbre coupe les heures au hasard, variable par variable ; une heure inhabituelle
se retrouve isolée en peu de coupes. Le score moyen sur la forêt mesure ce caractère
inhabituel, sans étiquette (aucune panne n'est connue d'avance).

Variables (calcul dans `common/detectors.py`, partagé avec Gold) : PM2,5 et PM10 en
logarithme, rapport PM2,5 / PM10, écart à la zone, complétude. Aucun identifiant ; pas
d'humidité (point ouvert n° 7b, décidé le 2026-12-09). Graine = `seed`.

Aucune heure de validation ni de test n'est utilisée ici (invariant 8). Le seuil sera fixé
sur la validation (script 08).

Sorties : `models/iforest.joblib` (modèle), `models/features.json` (variables et leurs
définitions, réglages, période, effectifs, quantiles du score, contrôles, empreinte du registre).

Lancement :
    .\\env\\Scripts\\python.exe scripts\\07_fit_iforest.py --config config\\config.json
Essai sur une table découpée avec `05 --essai` (sortie dans le même dossier) :
    .\\env\\Scripts\\python.exe scripts\\07_fit_iforest.py --config config\\config.json --essai work\\essai_mois
"""

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import detectors, quality  # noqa: E402
from common.config import PROJECT_ROOT, load_config, require  # noqa: E402

LOGGER = logging.getLogger("fit_iforest")

REGISTRY_FILE = "sensors_registry.csv"
INPUT_FILE = "observations_split.parquet"
MODEL_FILE = "iforest.joblib"
FEATURES_FILE = "features.json"
TRAIN_PERIOD = "apprentissage"
SCORE_QUANTILES = [0.5, 0.9, 0.98, 0.99]
# Part des heures les plus inhabituelles comparée entre deux graines (stabilité, information)
TOP_SHARE = 0.02


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def top_overlap(scores_a, scores_b, share):
    """Part des heures du haut du classement communes à deux séries de scores.

    Règle : information sur la stabilité du classement quand la graine change ; ne bloque rien.
    """
    count = max(1, int(round(share * len(scores_a))))
    top_a = set(scores_a.nlargest(count).index)
    top_b = set(scores_b.nlargest(count).index)
    return round(len(top_a & top_b) / count, 4)


def main():
    """Point d'entrée : lecture, entraînement, contrôles, écriture du modèle."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", help="Dossier d'une table d'essai découpée ; sortie dans ce dossier")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    n_estimators = require(config, "detection.iforest_n_estimators")
    max_samples = require(config, "detection.iforest_max_samples")
    seed = require(config, "seed")

    if args.essai:
        work_dir = Path(args.essai) if Path(args.essai).is_absolute() else PROJECT_ROOT / args.essai
        model_dir = work_dir
    else:
        work_dir = config["resolved_paths"]["work"]
        model_dir = config["resolved_paths"]["models"]

    table = pd.read_parquet(work_dir / INPUT_FILE)
    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    train_rows = table[table["periode"] == TRAIN_PERIOD]
    evaluable = train_rows["quality_status"] == quality.STATUS_OK
    train = train_rows[evaluable]
    LOGGER.info("Apprentissage : %d heures évaluables sur %d lignes de la période, %d emplacements",
                len(train), len(train_rows), train["location_id"].nunique())

    checks = {}
    features = detectors.iforest_features(train)
    check(checks, "variables_finies_sur_apprentissage", bool(np.isfinite(features.to_numpy()).all()),
          heures=int(len(features)))
    if not checks["variables_finies_sur_apprentissage"]["ok"]:
        LOGGER.error("Variable vide ou infinie sur une heure évaluable : modèle non entraîné")
        return 1

    model = detectors.fit_iforest(train, n_estimators, max_samples, seed)
    scores = detectors.score_iforest(train_rows, model)
    check(checks, "score_present_si_evaluable", scores[evaluable].notna().all())
    check(checks, "score_vide_si_non_evaluable", scores[~evaluable].isna().all())
    check(checks, "score_entre_0_et_1", bool(scores.dropna().between(0, 1).all()))
    again = detectors.score_iforest(train_rows, detectors.fit_iforest(train, n_estimators, max_samples, seed))
    check(checks, "entrainement_reproductible", scores.equals(again))

    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_dir / MODEL_FILE)
    reloaded = detectors.score_iforest(train_rows, joblib.load(model_dir / MODEL_FILE))
    check(checks, "modele_relu_identique", scores.equals(reloaded))

    other_seed = detectors.score_iforest(train_rows, detectors.fit_iforest(train, n_estimators, max_samples, seed + 1))
    overlap = top_overlap(scores.dropna(), other_seed.dropna(), TOP_SHARE)
    quantiles = scores.dropna().quantile(SCORE_QUANTILES).round(4)
    LOGGER.info("Score sur l'apprentissage (quantiles) : %s", quantiles.to_dict())
    LOGGER.info("Heures du haut du classement (%.0f %%) communes avec la graine %d : %.1f %%",
                100 * TOP_SHARE, seed + 1, 100 * overlap)

    all_ok = all(item["ok"] for item in checks.values())
    output = {
        "methode": "isolation_forest",
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "variables": detectors.IFOREST_FEATURES,
        "humidite": "non utilisee (point ouvert 7b) ; lisible par le drapeau humidite_elevee",
        "score": "score d'anomalie entre 0 et 1, plus haut = plus inhabituel (oppose de score_samples)",
        "reglages": {"n_estimators": n_estimators, "max_samples": min(max_samples, len(train)),
                     "random_state": seed, "scikit_learn": sklearn.__version__},
        "periode_apprentissage": [str(train_rows["hour_utc"].min()), str(train_rows["hour_utc"].max())],
        "heures_apprentissage_evaluables": int(len(train)),
        "emplacements_apprentissage": int(train["location_id"].nunique()),
        "quantiles_score_apprentissage": {str(k): float(v) for k, v in quantiles.items()},
        "stabilite_graine": {"graine_comparee": seed + 1, "part_haut_classement": TOP_SHARE,
                             "heures_communes": overlap},
        "empreinte_registre_sha256": hashlib.sha256(registry_path.read_bytes()).hexdigest(),
        "essai": bool(args.essai),
        "tous_controles_ok": all_ok,
        "controles": checks,
    }
    if not all_ok:
        (model_dir / MODEL_FILE).unlink(missing_ok=True)
        LOGGER.error("Contrôles échoués : modèle retiré, rien d'écrit")
        return 1
    (model_dir / FEATURES_FILE).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s et %s", model_dir / MODEL_FILE, model_dir / FEATURES_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
