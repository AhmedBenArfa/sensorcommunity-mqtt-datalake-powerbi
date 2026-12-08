"""Apprend la règle statistique : une référence par capteur, sur la période d'apprentissage.

Pour chaque emplacement : médiane et écart absolu médian (MAD) de `log_ratio_area` et de
`pm_ratio`, sur ses heures évaluables d'apprentissage ; référence globale si moins de
`detection.min_sensor_hours` heures ou si la dispersion est nulle. Le score d'une heure est
le plus grand des deux écarts (calcul dans `common/detectors.py`, partagé avec Gold).

Aucune heure de validation ni de test n'est utilisée ici (invariant 8). Le seuil de décision
sera fixé plus tard, sur la validation (script 08).

Sortie : `models/stat_rule.json` (formule en clair, références, effectifs, empreinte du
registre, période d'apprentissage).

Lancement :
    .\\env\\Scripts\\python.exe scripts\\06_fit_stat_rule.py --config config\\config.json
Essai sur une table découpée avec `05 --essai` (sortie dans le même dossier) :
    .\\env\\Scripts\\python.exe scripts\\06_fit_stat_rule.py --config config\\config.json --essai work\\essai_mois
"""

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import detectors, quality  # noqa: E402
from common.config import PROJECT_ROOT, load_config, require  # noqa: E402

LOGGER = logging.getLogger("fit_stat_rule")

REGISTRY_FILE = "sensors_registry.csv"
INPUT_FILE = "observations_split.parquet"
RULE_FILE = "stat_rule.json"
TRAIN_PERIOD = "apprentissage"
SCORE_QUANTILES = [0.5, 0.9, 0.98, 0.99]


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def main():
    """Point d'entrée : lecture, apprentissage, contrôles, écriture de la règle."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", help="Dossier d'une table d'essai découpée ; sortie dans ce dossier")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    min_hours = require(config, "detection.min_sensor_hours")

    if args.essai:
        work_dir = Path(args.essai) if Path(args.essai).is_absolute() else PROJECT_ROOT / args.essai
        model_dir = work_dir
    else:
        work_dir = config["resolved_paths"]["work"]
        model_dir = config["resolved_paths"]["models"]

    table = pd.read_parquet(work_dir / INPUT_FILE)
    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    registry = pd.read_csv(registry_path, dtype={"location_id": "int64"})
    train = table[(table["periode"] == TRAIN_PERIOD) & (table["quality_status"] == quality.STATUS_OK)]
    LOGGER.info("Apprentissage : %d heures évaluables sur %d lignes de la période, %d emplacements",
                len(train), int((table["periode"] == TRAIN_PERIOD).sum()), train["location_id"].nunique())

    rule = detectors.fit_stat_rule(train, min_hours)
    sources = pd.Series([entry[v]["source"] for entry in rule["capteurs"].values() for v in detectors.STAT_VARIABLES])
    fallbacks = pd.Series([entry[v].get("motif_repli") for entry in rule["capteurs"].values()
                           for v in detectors.STAT_VARIABLES]).dropna()
    without_train = sorted(set(registry["location_id"]) - set(rule["capteurs"]))

    # Contrôles : chaque emplacement est couvert, aucune dispersion nulle, score conforme
    checks = {}
    check(checks, "reference_pour_chaque_emplacement",
          all(detectors.reference_for(rule, int(loc)) for loc in registry["location_id"]),
          emplacements=int(len(registry)), sans_heure_apprentissage=len(without_train))
    all_mads = [entry[v]["mad"] for entry in rule["capteurs"].values() for v in detectors.STAT_VARIABLES]
    check(checks, "aucune_dispersion_nulle", min(all_mads) > 0)
    train_scores = detectors.score_stat_rule(table[table["periode"] == TRAIN_PERIOD], rule)
    train_rows = table[table["periode"] == TRAIN_PERIOD]
    evaluable = train_rows["quality_status"] == quality.STATUS_OK
    check(checks, "score_present_si_evaluable", train_scores.loc[evaluable[evaluable].index, "score_stat"].notna().all())
    check(checks, "score_vide_si_non_evaluable", train_scores.loc[evaluable[~evaluable].index, "score_stat"].isna().all())
    check(checks, "score_positif_et_fini", detectors.is_finite_or_empty(train_scores["score_stat"])
          and bool((train_scores["score_stat"].dropna() >= 0).all()))
    again = detectors.fit_stat_rule(train, min_hours)
    check(checks, "apprentissage_reproductible", again == rule)

    quantiles = train_scores["score_stat"].dropna().quantile(SCORE_QUANTILES).round(3)
    LOGGER.info("Références propres au capteur : %d ; globales : %d ; motifs de repli : %s",
                int((sources == detectors.SOURCE_SENSOR).sum()), int((sources == detectors.SOURCE_GLOBAL).sum()),
                fallbacks.value_counts().to_dict())
    LOGGER.info("Score sur l'apprentissage (quantiles) : %s", quantiles.to_dict())

    all_ok = all(item["ok"] for item in checks.values())
    train_hours = table.loc[table["periode"] == TRAIN_PERIOD, "hour_utc"]
    output = {
        "methode": "regle_statistique",
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "formule": detectors.formula_text(),
        "variables": detectors.STAT_VARIABLES,
        "facteur_mad_ecart_type": detectors.MAD_TO_STD,
        "min_sensor_hours": min_hours,
        "periode_apprentissage": [str(train_hours.min()), str(train_hours.max())],
        "heures_apprentissage_evaluables": int(len(train)),
        "references_par_source": {"capteur": int((sources == detectors.SOURCE_SENSOR).sum()),
                                  "global": int((sources == detectors.SOURCE_GLOBAL).sum())},
        "motifs_de_repli": fallbacks.value_counts().to_dict(),
        "emplacements_sans_heure_apprentissage": [int(x) for x in without_train],
        "quantiles_score_apprentissage": {str(k): float(v) for k, v in quantiles.items()},
        "empreinte_registre_sha256": hashlib.sha256(registry_path.read_bytes()).hexdigest(),
        "essai": bool(args.essai),
        "tous_controles_ok": all_ok,
        "controles": checks,
        "global": rule[detectors.GLOBAL_KEY],
        "capteurs": {str(k): v for k, v in sorted(rule["capteurs"].items())},
    }
    if not all_ok:
        LOGGER.error("Contrôles échoués : règle non écrite")
        return 1
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / RULE_FILE).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s", model_dir / RULE_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
