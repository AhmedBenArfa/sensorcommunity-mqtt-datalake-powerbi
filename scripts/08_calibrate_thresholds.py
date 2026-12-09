"""Fixe le seuil de chaque méthode sur la période de validation, puis le fige.

Règle : pour chaque méthode, le seuil est le score au-dessus duquel tombent environ
`detection.alert_budget` (2 %) des heures évaluables de validation ; une heure est signalée
si son score est STRICTEMENT supérieur au seuil. Le budget traduit une charge d'examen
réaliste pour le gestionnaire : environ 2 heures sur 100 à regarder.

Pourquoi la validation : les références et le modèle ont été appris sur l'apprentissage ;
fixer le seuil sur ces mêmes heures le rendrait trop optimiste. Le test n'est jamais lu ici
(invariant 8) : il servira une seule fois, au bilan final, seuils déjà figés.

Gel : une fois `models/thresholds.json` écrit (et committé), le script refuse de le
remplacer. Un nouveau seuil n'est légitime qu'avec un nouveau registre, de nouveaux modèles,
donc une nouvelle version complète.

Sortie : `models/thresholds.json` (seuils, part réellement signalée sur la validation,
`model_version`, date, empreintes du registre et des modèles).

Lancement :
    .\\env\\Scripts\\python.exe scripts\\08_calibrate_thresholds.py --config config\\config.json
Essai sur un dossier où 05, 06 et 07 ont tourné avec `--essai` (sortie dans le même dossier,
remplaçable) :
    .\\env\\Scripts\\python.exe scripts\\08_calibrate_thresholds.py --config config\\config.json --essai work\\essai_mois
"""

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import detectors, quality  # noqa: E402
from common.config import PROJECT_ROOT, load_config, require  # noqa: E402

LOGGER = logging.getLogger("calibrate_thresholds")

REGISTRY_FILE = "sensors_registry.csv"
INPUT_FILE = "observations_split.parquet"
STAT_RULE_FILE = "stat_rule.json"
IFOREST_FILE = "iforest.joblib"
FEATURES_FILE = "features.json"
THRESHOLDS_FILE = "thresholds.json"
VALIDATION_PERIOD = "validation"
TEST_PERIOD = "test"
# Écart admis entre la part signalée et le budget, en part du budget (égalités de scores)
BUDGET_TOLERANCE = 0.25


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def sha256_of(path):
    """Empreinte SHA-256 d'un fichier."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def calibrate(scores, budget):
    """Seuil d'une méthode : quantile (1 - budget) des scores de validation.

    Entrée : scores des heures évaluables de validation, budget d'alertes.
    Sortie : (seuil, part des heures signalées avec ce seuil).
    """
    threshold = float(scores.quantile(1 - budget))
    return threshold, float((scores > threshold).mean())


def main():
    """Point d'entrée : scores de validation, seuils, contrôles, gel."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", help="Dossier d'essai (05, 06, 07 lancés avec --essai) ; sortie dans ce dossier")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    budget = require(config, "detection.alert_budget")

    if args.essai:
        work_dir = Path(args.essai) if Path(args.essai).is_absolute() else PROJECT_ROOT / args.essai
        model_dir = work_dir
    else:
        work_dir = config["resolved_paths"]["work"]
        model_dir = config["resolved_paths"]["models"]
    output_path = model_dir / THRESHOLDS_FILE
    if output_path.is_file() and not args.essai:
        LOGGER.error("%s existe déjà : les seuils sont figés. Nouvelle version complète requise pour les changer.",
                     output_path)
        return 1

    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    rule_path, model_path, features_path = (model_dir / name for name in (STAT_RULE_FILE, IFOREST_FILE, FEATURES_FILE))
    rule = json.loads(rule_path.read_text(encoding="utf-8"))
    features_info = json.loads(features_path.read_text(encoding="utf-8"))
    model = joblib.load(model_path)

    table = pd.read_parquet(work_dir / INPUT_FILE)
    # Seule la validation est lue : le test reste fermé jusqu'au bilan final
    validation = table[table["periode"] == VALIDATION_PERIOD].copy()
    evaluable = validation["quality_status"] == quality.STATUS_OK
    validation["score_stat"] = detectors.score_stat_rule(validation, rule)["score_stat"]
    validation["score_iforest"] = detectors.score_iforest(validation, model)
    LOGGER.info("Validation : %d lignes, %d heures évaluables, du %s au %s", len(validation), int(evaluable.sum()),
                validation["hour_utc"].min(), validation["hour_utc"].max())

    checks = {}
    registry_hash = sha256_of(registry_path)
    check(checks, "meme_registre_que_les_modeles",
          rule["empreinte_registre_sha256"] == registry_hash == features_info["empreinte_registre_sha256"])
    check(checks, "test_non_lu", bool((validation["periode"] != TEST_PERIOD).all()))
    methods = {}
    for method, column in (("regle_statistique", "score_stat"), ("isolation_forest", "score_iforest")):
        scores = validation.loc[evaluable, column]
        check(checks, f"scores_complets_{method}", bool(scores.notna().all()), heures=int(len(scores)))
        threshold, share = calibrate(scores.dropna(), budget)
        check(checks, f"part_signalee_proche_du_budget_{method}",
              abs(share - budget) <= BUDGET_TOLERANCE * budget, part=round(share, 5), budget=budget)
        flags = detectors.decide(validation[column], threshold)
        validation[f"flag_{column}"] = flags
        methods[method] = {"colonne_score": column, "seuil": threshold, "decision": "score > seuil",
                           "heures_evaluables_validation": int(len(scores)),
                           "heures_signalees_validation": int(flags.sum()),
                           "part_signalee_validation": round(share, 5)}
        LOGGER.info("%s : seuil %.4f, %d heures signalées sur %d (%.2f %%)", method, threshold,
                    int(flags.sum()), int(len(scores)), 100 * share)

    # Information (validation) : les deux méthodes signalent-elles les mêmes heures ?
    both = validation.loc[evaluable, ["flag_score_stat", "flag_score_iforest"]].astype(bool)
    agreement = {"les_deux": int((both.iloc[:, 0] & both.iloc[:, 1]).sum()),
                 "regle_seule": int((both.iloc[:, 0] & ~both.iloc[:, 1]).sum()),
                 "iforest_seul": int((~both.iloc[:, 0] & both.iloc[:, 1]).sum())}
    LOGGER.info("Accord sur la validation : %s", agreement)

    model_hash = hashlib.sha256(rule_path.read_bytes() + model_path.read_bytes()).hexdigest()
    all_ok = all(item["ok"] for item in checks.values())
    output = {
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_version": f"v1-{model_hash[:12]}",
        "budget_alertes": budget,
        "regle_seuil": "quantile (1 - budget) des scores des heures evaluables de validation ; signalee si score > seuil",
        "periode_validation": [str(validation["hour_utc"].min()), str(validation["hour_utc"].max())],
        "methodes": methods,
        "accord_validation": agreement,
        "empreinte_registre_sha256": registry_hash,
        "empreinte_regle_sha256": sha256_of(rule_path),
        "empreinte_iforest_sha256": sha256_of(model_path),
        "essai": bool(args.essai),
        "tous_controles_ok": all_ok,
        "controles": checks,
    }
    if not all_ok:
        LOGGER.error("Contrôles échoués : seuils non écrits")
        return 1
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("Écrit : %s (model_version %s)", output_path, output["model_version"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
