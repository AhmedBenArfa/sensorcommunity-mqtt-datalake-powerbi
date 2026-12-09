"""Évalue les deux méthodes : altérations retrouvées, charge, accord, concentration, cas à examiner.

Aucune étiquette de panne n'existe : pas de F1-score, de précision ni de rappel. On mesure :

| Indicateur | Calcul | Périmètre |
| Part des altérations signalées | signalées / altérées évaluées, par type et méthode | Rejeu injecté |
| Taux de signalement | heures signalées / heures évaluées | Test natif |
| Accord des détecteurs | les deux, la règle seule, Isolation Forest seul, aucun | Test natif |
| Concentration des alertes | part des alertes portée par les 10 emplacements les plus signalés | Test natif |
| Alerte x disponibilité | taux de signalement selon `is_available` (descriptif) | Test natif |
| Alerte x drapeau d'humidité | taux de signalement selon `humidite_elevee` (descriptif) | Test natif |

`cas_examines.csv` : les 10 emplacements les plus signalés et 10 tirés au hasard (graine),
avec une colonne `classement` vide qu'Ahmed remplit lui-même (défaut probable / source
locale plausible / incertain).

Règles : seuils figés AVANT l'évaluation (contrôlé) ; on lit Gold tel qu'écrit par le
subscriber, rien n'est rejugé ici ; le test natif est lu une seule fois pour le bilan.

Sorties : `results/evaluation.json`, `results/cas_examines.csv`.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\14_evaluate.py --config config\\config.json --injecte <run_id_injecte>
Essai (configuration d'essai) :
    .\\env\\Scripts\\python.exe scripts\\14_evaluate.py --config work\\essai_mois\\config_essai.json --natif essai_decembre --injecte essai_injecte
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import detectors, lake_io, quality  # noqa: E402
from common.config import load_config, require  # noqa: E402

LOGGER = logging.getLogger("evaluate")

REGISTRY_FILE = "sensors_registry.csv"
MANIFEST_FILE = "manifest_periodes.json"
REFERENCE_FILE = "injections_reference.parquet"
METHODS = {"regle_statistique": "flag_stat", "isolation_forest": "flag_iforest"}
TOP_LOCATIONS = 10
RANDOM_LOCATIONS = 10


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-38s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def rate(flagged, total):
    """Part arrondie, vide si le dénominateur est nul (jamais 0 inventé)."""
    return round(flagged / total, 4) if total else None


def read_gold(lake_root, scenario, run_id):
    """Relit le Gold d'un rejeu, horodatages en UTC."""
    gold = lake_io.read_partition(lake_io.partition_dir(lake_root, "gold", scenario, run_id))
    if gold.empty:
        raise FileNotFoundError(f"Aucune ligne Gold pour {scenario}/{run_id}")
    gold["hour_utc"] = pd.to_datetime(gold["hour_utc"], utc=True)
    return gold


def test_hours(gold, manifest):
    """Garde les heures de la période de test (bornes du manifeste des périodes)."""
    test = manifest["periodes"]["test"]
    start = pd.Timestamp(test["premier_jour"], tz="UTC")
    end = pd.Timestamp(test["dernier_jour"], tz="UTC") + pd.Timedelta(days=1)
    return gold[(gold["hour_utc"] >= start) & (gold["hour_utc"] < end)].copy()


def alterations_found(injected, reference):
    """Part des altérations signalées, par méthode et par type.

    Sortie : (dictionnaire de résultats, nombre de références sans ligne Gold).
    Règle : dénominateur = altérations dont l'heure a été évaluée ; une altération
    non évaluée (sortie de la plage physique, par exemple) est comptée à part.
    """
    merged = reference.merge(injected, on=["location_id", "hour_utc"], how="left", validate="one_to_one",
                             indicator=True)
    missing = int((merged["_merge"] == "left_only").sum())
    result = {}
    for method, flag in METHODS.items():
        per_type = {}
        for kind, group in [("toutes", merged), *merged.groupby("type_alteration")]:
            evaluated = group[group["evaluated"] == True]  # noqa: E712 (booléen nullable)
            flagged = int(evaluated[flag].sum())
            per_type[kind] = {"alterees": int(len(group)), "evaluees": int(len(evaluated)),
                              "signalees": flagged, "part_signalee": rate(flagged, len(evaluated))}
        result[method] = per_type
    # Heures non altérées du même rejeu : charge de base, à comparer au test natif
    untouched = injected.merge(reference[["location_id", "hour_utc"]], on=["location_id", "hour_utc"],
                               how="left", indicator=True, validate="one_to_one")
    untouched = untouched[(untouched["_merge"] == "left_only") & untouched["evaluated"]]
    result["heures_non_alterees_signalees"] = {m: rate(int(untouched[f].sum()), len(untouched))
                                               for m, f in METHODS.items()}
    return result, missing


def native_indicators(test):
    """Indicateurs du test natif : taux, accord, concentration, croisements descriptifs."""
    evaluated = test[test["evaluated"]].copy()
    for flag in METHODS.values():
        evaluated[flag] = evaluated[flag].astype(bool)
    stat, iforest = evaluated["flag_stat"], evaluated["flag_iforest"]
    humid = evaluated["flags"].str.split("|").apply(lambda parts: quality.FLAG_HUMIDITY in parts)
    result = {"heures_test": int(len(test)), "heures_evaluees": int(len(evaluated)),
              "heures_non_evaluees_par_motif": test.loc[~test["evaluated"], "quality_reason"].value_counts().to_dict()}
    for method, flag in METHODS.items():
        flagged = evaluated[evaluated[flag]]
        per_location = flagged["location_id"].value_counts()
        result[method] = {
            "heures_signalees": int(len(flagged)),
            "taux_signalement": rate(len(flagged), len(evaluated)),
            "emplacements_signales": int(per_location.size),
            "part_alertes_top10_emplacements": rate(int(per_location.head(TOP_LOCATIONS).sum()), len(flagged)),
            "taux_selon_disponibilite": {str(k): rate(int(g[flag].sum()), len(g)) for k, g in evaluated.groupby("is_available")},
            "taux_selon_humidite_elevee": {str(k): rate(int(g[flag].sum()), len(g)) for k, g in evaluated.groupby(humid)},
        }
    result["accord"] = {"les_deux": int((stat & iforest).sum()), "regle_seule": int((stat & ~iforest).sum()),
                        "iforest_seul": int((~stat & iforest).sum()), "aucune": int((~stat & ~iforest).sum())}
    return result


def cases_to_examine(test, registry, seed):
    """Les 10 emplacements les plus signalés et 10 tirés au hasard, à classer par Ahmed.

    Règle : « plus signalés » = heures signalées par au moins une méthode ; tirage au
    hasard parmi les autres emplacements évalués, graine fixée ; colonnes de classement vides.
    """
    evaluated = test[test["evaluated"]].copy()
    evaluated["au_moins_une"] = evaluated["flag_stat"].astype(bool) | evaluated["flag_iforest"].astype(bool)
    evaluated["humide"] = evaluated["flags"].str.split("|").apply(lambda parts: quality.FLAG_HUMIDITY in parts)
    per_location = evaluated.groupby("location_id").agg(
        heures_evaluees=("evaluated", "size"), signalees_stat=("flag_stat", lambda s: int(s.astype(bool).sum())),
        signalees_iforest=("flag_iforest", lambda s: int(s.astype(bool).sum())),
        signalees_au_moins_une=("au_moins_une", "sum"), pm25_median=("pm25_median", "median"),
        zone_pm25_median=("area_pm25_median", "median"), part_humidite_elevee=("humide", "mean"),
    ).reset_index()
    per_location["taux_stat"] = (per_location["signalees_stat"] / per_location["heures_evaluees"]).round(4)
    per_location["taux_iforest"] = (per_location["signalees_iforest"] / per_location["heures_evaluees"]).round(4)
    top = per_location.sort_values(["signalees_au_moins_une", "location_id"], ascending=[False, True]).head(TOP_LOCATIONS)
    others = per_location[~per_location["location_id"].isin(top["location_id"])]
    rng = np.random.default_rng(seed)
    drawn = others.loc[np.sort(rng.choice(others.index.to_numpy(), size=min(RANDOM_LOCATIONS, len(others)), replace=False))]
    cases = pd.concat([top.assign(groupe="plus_signales"), drawn.assign(groupe="tirage_au_hasard")], ignore_index=True)
    cases = cases.merge(registry[["location_id", "lat", "lon"]], on="location_id", how="left", validate="one_to_one")
    cases["classement"] = ""
    cases["commentaire"] = ""
    return cases[["groupe", "location_id", "lat", "lon", "heures_evaluees", "signalees_stat", "taux_stat",
                  "signalees_iforest", "taux_iforest", "signalees_au_moins_une", "pm25_median",
                  "zone_pm25_median", "part_humidite_elevee", "classement", "commentaire"]]


def main():
    """Point d'entrée : lecture de Gold et de la référence, indicateurs, contrôles, écriture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--natif", help="Rejeu natif évalué (défaut : export.run_id)")
    parser.add_argument("--injecte", required=True, help="Rejeu injecté évalué")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    seed = require(config, "seed")
    natif_run = args.natif or config["export"]["run_id"]
    if not natif_run:
        LOGGER.error("Rejeu natif non précisé (--natif ou export.run_id)")
        return 1

    paths = config["resolved_paths"]
    lake_root, model_dir = paths["datalake"], paths["models"]
    thresholds = json.loads((model_dir / detectors.THRESHOLDS_FILE).read_text(encoding="utf-8"))
    manifest = json.loads((model_dir / MANIFEST_FILE).read_text(encoding="utf-8"))
    reference = pd.read_parquet(paths["reference"] / REFERENCE_FILE)
    reference["hour_utc"] = pd.to_datetime(reference["hour_utc"], utc=True)
    registry = pd.read_csv(paths["registry"] / REGISTRY_FILE, dtype={"location_id": "int64"})
    try:
        native = test_hours(read_gold(lake_root, "natif", natif_run), manifest)
        injected = read_gold(lake_root, "injecte", args.injecte)
    except FileNotFoundError as error:
        LOGGER.error("%s", error)
        return 1

    now = datetime.now(timezone.utc)
    checks = {}
    check(checks, "seuils_figes_avant_evaluation", datetime.fromisoformat(thresholds["cree_le"]) < now,
          seuils_du=thresholds["cree_le"])
    check(checks, "meme_version_de_modele",
          set(native["model_version"]) == set(injected["model_version"]) == {thresholds["model_version"]},
          model_version=thresholds["model_version"])
    check(checks, "rejeu_injecte_couvre_le_test", len(injected) == len(native), injecte=len(injected), natif=len(native))
    found, missing = alterations_found(injected, reference)
    check(checks, "chaque_alteration_a_sa_ligne_gold", missing == 0, sans_ligne=missing)
    if not all(item["ok"] for item in checks.values()):
        LOGGER.error("Contrôles échoués : évaluation non écrite")
        return 1

    native_result = native_indicators(native)
    cases = cases_to_examine(native, registry, seed)
    for method in METHODS:
        LOGGER.info("%s : altérations signalées %s ; test natif : %s heures signalées (taux %s), top 10 = %s des alertes",
                    method, {k: v["part_signalee"] for k, v in found[method].items()},
                    native_result[method]["heures_signalees"], native_result[method]["taux_signalement"],
                    native_result[method]["part_alertes_top10_emplacements"])
    LOGGER.info("Accord sur le test natif : %s", native_result["accord"])

    results_dir = paths["results"]
    results_dir.mkdir(parents=True, exist_ok=True)
    output = {"cree_le": now.isoformat(timespec="seconds"), "rejeu_natif": natif_run, "rejeu_injecte": args.injecte,
              "model_version": thresholds["model_version"], "seuils_figes_le": thresholds["cree_le"],
              "periode_test": manifest["periodes"]["test"], "alterations": found, "test_natif": native_result,
              "controles": checks}
    (results_dir / "evaluation.json").write_text(json.dumps(output, ensure_ascii=False, indent=2, default=str),
                                                 encoding="utf-8")
    cases.to_csv(results_dir / "cas_examines.csv", index=False, encoding="utf-8", float_format="%.4g")
    LOGGER.info("Écrit : %s et cas_examines.csv (%d emplacements)", results_dir / "evaluation.json", len(cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
