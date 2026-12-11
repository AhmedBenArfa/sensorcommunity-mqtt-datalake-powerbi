"""Prépare le scénario injecté : une copie du test où environ 1 % des heures sont altérées.

Pourquoi : aucune panne réelle n'est connue d'avance, on ne peut donc pas mesurer ce que
les détecteurs retrouvent sur les seules données réelles. On cache dans de vraies heures
des défaillances connues, puis on regarde si les détecteurs les signalent (script 14).

Règles :
  - copie de la période de **test** uniquement ; les vraies données ne sont jamais modifiées ;
  - tirage reproductible (graine `seed`) d'environ `injection.share` des heures évaluables ;
  - une altération par heure tirée, au hasard : particules x `high_factor` (capteur qui
    surestime) OU particules / `low_divisor` (capteur qui s'encrasse ou décroche) ; PM2,5 et
    PM10 sont multipliés par le même facteur ;
  - `pm_ratio` et `log_ratio_area` recalculés avec les fonctions communes ; la médiane de
    zone reste celle d'origine (un seul capteur dérive, pas la ville) ;
  - la copie publiée ne contient **aucune colonne** signalant l'injection : la liste des
    heures altérées est rangée à part (référence), jamais lue par le subscriber.

Contrôles bloquants : seules des heures de test ; part injectée proche de la cible ; aucune
colonne révélatrice dans la copie ; heures non tirées strictement identiques à l'original ;
deux tirages identiques (reproductible).

Sorties : `work/observations_injectees.parquet` (copie à rejouer avec le scénario `injecte`),
`reference/injections_reference.parquet` (heures altérées, type, valeurs avant et après).

Lancement :
    .\\env\\Scripts\\python.exe scripts\\13_inject_alterations.py --config config\\config.json
Essai sur un dossier découpé avec `05 --essai` (sorties dans ce dossier) :
    .\\env\\Scripts\\python.exe scripts\\13_inject_alterations.py --config config\\config.json --essai work\\essai_mois
Puis rejouer la copie (scénario injecté, run_id distinct) :
    .\\env\\Scripts\\python.exe scripts\\09_publisher.py --config config\\config.json --scenario injecte --run-id <run_id> --input work\\observations_injectees.parquet
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import features, quality  # noqa: E402
from common.config import PROJECT_ROOT, load_config, require  # noqa: E402

LOGGER = logging.getLogger("inject_alterations")

INPUT_FILE = "observations_split.parquet"
COPY_FILE = "observations_injectees.parquet"
REFERENCE_FILE = "injections_reference.parquet"
TEST_PERIOD = "test"
HIGH, LOW = "hausse", "baisse"
# Colonnes de la copie : celles du message horaire et les deux variables recalculées
COPY_COLUMNS = ["location_id", "hour_utc", "pm25_median", "pm10_median", "n_readings", "max_gap_min",
                "humidity_median", "temperature_median", "area_pm25_median", "area_n_sensors",
                "pm_ratio", "log_ratio_area"]
REVEALING_WORDS = ["inject", "alter", "hausse", "baisse", "facteur"]


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def draw_alterations(test, share, seed):
    """Tire les heures à altérer et le type d'altération de chacune.

    Entrée : lignes du test, part visée, graine.
    Sortie : DataFrame (index des lignes tirées, `type_alteration`), trié par index.
    Règle : tirage parmi les heures évaluables seulement (une heure non évaluable ne
    serait pas jugée, l'altérer ne mesurerait rien) ; même graine = même tirage.
    """
    rng = np.random.default_rng(seed)
    evaluable = test.index[test["quality_status"] == quality.STATUS_OK]
    count = int(round(share * len(evaluable)))
    chosen = np.sort(rng.choice(evaluable.to_numpy(), size=count, replace=False))
    kinds = rng.choice([HIGH, LOW], size=count)
    return pd.DataFrame({"type_alteration": kinds}, index=chosen)


def apply_alterations(test, draws, high_factor, low_divisor):
    """Applique les altérations à une copie du test.

    Sortie : (copie aux colonnes `COPY_COLUMNS`, table de référence des heures altérées).
    """
    copy = test.copy()
    factors = pd.Series(1.0, index=copy.index)
    factors[draws.index[draws["type_alteration"] == HIGH]] = float(high_factor)
    factors[draws.index[draws["type_alteration"] == LOW]] = 1.0 / float(low_divisor)
    for column in ("pm25_median", "pm10_median"):
        copy[column] = copy[column] * factors
    copy["pm_ratio"] = features.pm_ratio(copy["pm25_median"], copy["pm10_median"]).to_numpy()
    copy["log_ratio_area"] = features.log_ratio_area(copy["pm25_median"], copy["area_pm25_median"]).to_numpy()

    reference = test.loc[draws.index, ["location_id", "hour_utc", "pm25_median", "pm10_median",
                                       "area_pm25_median", "log_ratio_area"]].copy()
    reference = reference.rename(columns={"pm25_median": "pm25_avant", "pm10_median": "pm10_avant",
                                          "log_ratio_area": "log_ratio_area_avant"})
    reference["type_alteration"] = draws["type_alteration"]
    reference["facteur"] = factors[draws.index]
    reference["pm25_apres"] = copy.loc[draws.index, "pm25_median"]
    reference["pm10_apres"] = copy.loc[draws.index, "pm10_median"]
    reference["log_ratio_area_apres"] = copy.loc[draws.index, "log_ratio_area"]
    return copy[COPY_COLUMNS].reset_index(drop=True), reference.reset_index(drop=True)


def main():
    """Point d'entrée : tirage, altération, contrôles, écriture de la copie et de la référence."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", help="Dossier d'une table d'essai découpée ; sorties dans ce dossier")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    share = require(config, "injection.share")
    high_factor = require(config, "injection.high_factor")
    low_divisor = require(config, "injection.low_divisor")
    seed = require(config, "seed")

    if args.essai:
        work_dir = Path(args.essai) if Path(args.essai).is_absolute() else PROJECT_ROOT / args.essai
        reference_dir = work_dir
    else:
        work_dir = config["resolved_paths"]["work"]
        reference_dir = config["resolved_paths"]["reference"]

    table = pd.read_parquet(work_dir / INPUT_FILE)
    test = table[table["periode"] == TEST_PERIOD]
    n_evaluable = int((test["quality_status"] == quality.STATUS_OK).sum())
    draws = draw_alterations(test, share, seed)
    copy, reference = apply_alterations(test, draws, high_factor, low_divisor)
    LOGGER.info("Test : %d lignes, %d heures évaluables ; %d heures altérées (%s)", len(test), n_evaluable,
                len(reference), reference["type_alteration"].value_counts().to_dict())

    checks = {}
    check(checks, "seulement_des_heures_de_test",
          set(table.loc[draws.index, "periode"]) == {TEST_PERIOD} and len(copy) == len(test))
    check(checks, "part_injectee_proche_de_la_cible", abs(len(reference) - share * n_evaluable) <= 1,
          part=round(len(reference) / max(n_evaluable, 1), 5), cible=share)
    revealing = [c for c in copy.columns if any(word in c.lower() for word in REVEALING_WORDS)]
    check(checks, "aucune_colonne_revelatrice", not revealing and "periode" not in copy.columns, colonnes=revealing)
    untouched = ~test.index.isin(draws.index)
    original = test.loc[untouched, ["pm25_median", "pm10_median"]].reset_index(drop=True)
    kept = copy.loc[untouched, ["pm25_median", "pm10_median"]].reset_index(drop=True)
    check(checks, "heures_non_tirees_identiques", original.equals(kept))
    check(checks, "tirage_reproductible", draw_alterations(test, share, seed).equals(draws))
    if not all(item["ok"] for item in checks.values()):
        LOGGER.error("Contrôles échoués : rien n'est écrit")
        return 1

    reference_dir.mkdir(parents=True, exist_ok=True)
    copy.to_parquet(work_dir / COPY_FILE, index=False)
    reference.to_parquet(reference_dir / REFERENCE_FILE, index=False)
    summary = {"heures_test": len(test), "heures_evaluables_test": n_evaluable, "heures_alterees": len(reference),
               "par_type": reference["type_alteration"].value_counts().to_dict(),
               "facteurs": {HIGH: high_factor, LOW: f"1/{low_divisor}"}, "graine": seed, "controles": checks}
    (reference_dir / "injections_bilan.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                         encoding="utf-8")
    LOGGER.info("Écrit : %s et %s", work_dir / COPY_FILE, reference_dir / REFERENCE_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
