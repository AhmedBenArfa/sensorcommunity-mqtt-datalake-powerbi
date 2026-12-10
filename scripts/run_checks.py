"""Contrôles transverses du projet : à lancer avant chaque commit touchant au pipeline.

Chaque contrôle rend OK, ÉCHEC ou SANS DONNÉES (rien à vérifier pour l'instant, jamais
compté comme réussi). Le code de sortie est non nul dès qu'un contrôle échoue.

Contrôles :
  1. table horaire : lignes = emplacements du registre x heures, clé unique ;
  2. clé (emplacement, heure) unique dans Silver et Gold (par run_id) et dans les exports ;
  3. registre identique à celui des modèles (empreintes stockées dans `models/`) ;
  4. aucun jour partagé entre deux périodes ;
  5. Gold : score vide si et seulement si l'heure n'est pas évaluée ;
  6. export principal : aucune ligne injectée ni directe, un seul run_id, un seul modèle ;
  7. une observation du direct a les mêmes colonnes et types qu'une observation rejouée ;
  8. `thresholds.json` antérieur à tout résultat portant sur le test ;
puis les valeurs de référence des mesures Power BI, recalculées depuis l'export.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\run_checks.py --config config\\config.json
Essai (configuration et table d'essai) :
    .\\env\\Scripts\\python.exe scripts\\run_checks.py --config work\\essai_mois\\config_essai.json --table work\\essai_mois\\observations_split.parquet
"""

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import detectors, exports, lake_io  # noqa: E402
from common.config import PROJECT_ROOT, load_config  # noqa: E402

LOGGER = logging.getLogger("run_checks")

REGISTRY_FILE = "sensors_registry.csv"
OK, FAILED, NO_DATA = "OK", "ÉCHEC", "SANS DONNÉES"
MODEL_FILES_WITH_REGISTRY = ["manifest_periodes.json", "stat_rule.json", "features.json", "thresholds.json"]
TEST_RESULT_FILES = ["evaluation.json", "cas_examines.csv"]
KEY = ["location_id", "hour_utc"]
METHOD_NAMES = ["regle_statistique", "isolation_forest"]
# Valeur par défaut du curseur « Seuil capteur à vérifier » du rapport (mesure « Seuil choisi »)
DEFAULT_REVIEW_THRESHOLD = 0.10


class Report:
    """Liste des contrôles et de leur résultat."""

    def __init__(self):
        """Démarre une liste vide."""
        self.items = []

    def add(self, name, status, detail=""):
        """Ajoute un contrôle et l'affiche aussitôt."""
        self.items.append((name, status, detail))
        LOGGER.info("%-13s %-52s %s", status, name, detail)

    def verdict(self, name, passed, detail=""):
        """Ajoute un contrôle vrai / faux."""
        self.add(name, OK if passed else FAILED, detail)


def partitions(lake_root, layer):
    """Toutes les partitions d'une couche : liste de (scenario, run_id, dossier)."""
    found = []
    for folder in sorted((lake_root / layer).glob("scenario=*/run_id=*")):
        found.append((folder.parent.name.split("=", 1)[1], folder.name.split("=", 1)[1], folder))
    return found


def check_table(report, table_path, registry):
    """Contrôles 1 et 4 : calendrier complet, clé unique, périodes sans jour partagé."""
    if not table_path.is_file():
        report.add("table horaire : calendrier complet", NO_DATA, f"{table_path.name} absent")
        report.add("périodes : aucun jour partagé", NO_DATA)
        return
    table = pd.read_parquet(table_path)
    hours = pd.date_range(table["hour_utc"].min(), table["hour_utc"].max(), freq="h")
    report.verdict("table horaire : calendrier complet", len(table) == len(registry) * len(hours),
                   f"{len(table)} lignes = {len(registry)} x {len(hours)} heures ?")
    report.verdict("table horaire : clé unique", not table.duplicated(KEY).any())
    if "periode" not in table.columns:
        report.add("périodes : aucun jour partagé", NO_DATA, "table non découpée")
        return
    days = table.assign(day=table["hour_utc"].dt.date).groupby("day")["periode"].nunique()
    report.verdict("périodes : aucun jour partagé", bool((days == 1).all()), f"{int((days > 1).sum())} jour(s) partagé(s)")


def check_lake(report, lake_root):
    """Contrôles 2, 5 et 7 : clés de Silver et Gold, scores vides, colonnes du direct."""
    silver_parts, gold_parts = partitions(lake_root, "silver"), partitions(lake_root, "gold")
    if not silver_parts:
        report.add("Silver : clé unique par run_id", NO_DATA)
    duplicated_runs = []
    reference_frame, direct_frame = None, None
    for scenario, run_id, folder in silver_parts:
        frame = lake_io.read_partition(folder)
        if frame.duplicated(["event_id"]).any() or frame.duplicated(KEY).any():
            duplicated_runs.append(f"{scenario}/{run_id}")
        if scenario == "direct" and direct_frame is None:
            direct_frame = frame
        if scenario == "natif" and reference_frame is None:
            reference_frame = frame
    if silver_parts:
        report.verdict("Silver : clé unique par run_id", not duplicated_runs,
                       f"{len(silver_parts)} rejeux" + (f", doublons : {duplicated_runs}" if duplicated_runs else ""))
    if direct_frame is None or reference_frame is None:
        report.add("direct : mêmes colonnes et types qu'un rejeu", NO_DATA, "il faut un Silver direct et un Silver natif")
    else:
        same = list(direct_frame.columns) == list(reference_frame.columns) and \
            (direct_frame.dtypes.astype(str) == reference_frame.dtypes.astype(str)).all()
        report.verdict("direct : mêmes colonnes et types qu'un rejeu", bool(same))

    if not gold_parts:
        report.add("Gold : clé unique par run_id", NO_DATA)
        report.add("Gold : score vide si et seulement si non évaluée", NO_DATA)
        return
    bad_keys, bad_scores = [], []
    for scenario, run_id, folder in gold_parts:
        gold = lake_io.read_partition(folder)
        if gold.duplicated(KEY).any():
            bad_keys.append(f"{scenario}/{run_id}")
        empty_iff = all((gold[c].isna() == ~gold["evaluated"]).all()
                        for c in ("score_stat", "score_iforest", "flag_stat", "flag_iforest"))
        if not empty_iff:
            bad_scores.append(f"{scenario}/{run_id}")
    report.verdict("Gold : clé unique par run_id", not bad_keys, f"{len(gold_parts)} rejeux {bad_keys or ''}")
    report.verdict("Gold : score vide si et seulement si non évaluée", not bad_scores, str(bad_scores or ""))


def check_models(report, model_dir, registry_path):
    """Contrôles 3 et 8 : même registre que les modèles ; seuils antérieurs aux résultats."""
    registry_hash = hashlib.sha256(registry_path.read_bytes()).hexdigest()
    present = [name for name in MODEL_FILES_WITH_REGISTRY if (model_dir / name).is_file()]
    if not present:
        report.add("modèles : même registre", NO_DATA, f"aucun modèle dans {model_dir}")
    else:
        different = [name for name in present
                     if json.loads((model_dir / name).read_text(encoding="utf-8"))["empreinte_registre_sha256"] != registry_hash]
        report.verdict("modèles : même registre", not different, f"{len(present)} fichiers {different or ''}")


def check_results_after_thresholds(report, model_dir, results_dir):
    """Contrôle 8 : le bilan du test est postérieur au gel des seuils."""
    thresholds_path = model_dir / detectors.THRESHOLDS_FILE
    results = [results_dir / name for name in TEST_RESULT_FILES if (results_dir / name).is_file()]
    if not thresholds_path.is_file() or not results:
        report.add("seuils figés avant tout résultat sur le test", NO_DATA)
        return
    frozen = pd.Timestamp(json.loads(thresholds_path.read_text(encoding="utf-8"))["cree_le"])
    evaluation = results_dir / "evaluation.json"
    evaluated_at = pd.Timestamp(json.loads(evaluation.read_text(encoding="utf-8"))["cree_le"]) if evaluation.is_file() else None
    older = [p.name for p in results if pd.Timestamp(p.stat().st_mtime, unit="s", tz="UTC") < frozen]
    passed = not older and (evaluated_at is None or frozen < evaluated_at)
    report.verdict("seuils figés avant tout résultat sur le test", passed, f"seuils du {frozen.isoformat()}")


def check_export(report, export_dir, registry):
    """Contrôles 2 et 6 sur l'export, puis valeurs de référence des mesures Power BI."""
    facts_path = export_dir / exports.MAIN_FACT_FILE
    if not facts_path.is_file():
        report.add("export : clé unique, un seul modèle", NO_DATA, f"{facts_path.name} absent")
        return None
    facts = pd.read_csv(facts_path, dtype={"quality_reason": str, "decision": str})
    zone = pd.read_csv(export_dir / "fact_zone_heure.csv")
    direct = pd.read_csv(export_dir / exports.DIRECT_FACT_FILE)
    report.verdict("export : clé unique (observations)", not facts.duplicated(KEY).any())
    report.verdict("export : clé unique (zone)", not zone.duplicated(["hour_utc"]).any())
    report.verdict("export : clé unique (direct)", not direct.duplicated(KEY).any(), f"{len(direct)} lignes")
    report.verdict("export : un seul modèle et une seule version", facts["model_name"].nunique() == 1
                   and facts["model_version"].nunique() == 1, f"{facts['model_name'].iloc[0]} {facts['model_version'].iloc[0]}")
    bilan = json.loads((export_dir / "export_bilan.json").read_text(encoding="utf-8"))
    report.verdict("export : un seul run_id natif, ni injecté ni direct",
                   bilan["controles"]["un_seul_run_id_un_seul_modele"]["ok"], f"run_id {bilan['run_id']}")
    report.verdict("export : capteurs connus du registre", set(facts["location_id"]) <= set(registry["location_id"]))
    comparison = pd.read_csv(export_dir / "comparaison_methodes.csv", dtype={"decision": str})
    return reference_values(facts, zone) | method_values(comparison) | location_states(facts)


def reference_values(facts, zone):
    """Valeurs de référence des mesures Power BI, à comparer aux cartes du rapport."""
    evaluated = facts[facts["evaluated"] == 1]
    silent = facts.groupby("location_id")["n_readings"].sum()
    return {
        "Heures attendues": len(facts),
        "Taux de disponibilité": round(facts["is_available"].mean(), 4),
        "Capteurs silencieux (aucun relevé sur la période)": int((silent == 0).sum()),
        "PM2,5 médian de zone (moyenne horaire, µg/m³)": round(zone["area_pm25_median"].mean(), 3),
        "PM2,5 moyen du capteur (sans filtre, µg/m³)": round(facts["pm25_median"].mean(), 3),
        "Jours en épisode de zone": int(zone.loc[zone["jour_episode"] == 1, "date"].nunique()),
        "Heures évaluées": len(evaluated),
        "Heures signalées": int((evaluated["decision"] == "signalee").sum()),
        "Taux d'alertes": round((evaluated["decision"] == "signalee").mean(), 4) if len(evaluated) else None,
        "Emplacements avec au moins une alerte": int(evaluated.loc[evaluated["decision"] == "signalee", "location_id"].nunique()),
        "Heures non évaluées par motif": facts.loc[facts["evaluated"] == 0, "quality_reason"].fillna("").value_counts().to_dict(),
    }


def method_values(comparison):
    """Valeurs de référence de la page « Méthodes et contrôles » : accord des deux méthodes."""
    flagged = comparison[comparison["decision"] == "signalee"]
    by_hour = flagged.groupby(KEY)["model_name"].agg(set)
    both = int((by_hour.str.len() == 2).sum())
    only = {name: int((by_hour.apply(lambda models: models == {name})).sum()) for name in METHOD_NAMES}
    return {
        "Heures signalées par les deux méthodes": both,
        "Heures signalées par la règle seule": only["regle_statistique"],
        "Heures signalées par Isolation Forest seul": only["isolation_forest"],
    }


def location_states(facts):
    """État de chaque emplacement au seuil par défaut du curseur, comme la mesure « État de l'emplacement ».

    Ordre : silencieux (aucun relevé), sans heure évaluée, à vérifier (taux d'alertes au-dessus du
    seuil), sous le seuil.
    """
    def state(group):
        if group["n_readings"].sum() == 0:
            return "silencieux"
        evaluated = group[group["evaluated"] == 1]
        if evaluated.empty:
            return "sans heure évaluée"
        rate = (evaluated["decision"] == "signalee").mean()
        return "à vérifier" if rate > DEFAULT_REVIEW_THRESHOLD else "sous le seuil"

    states = facts.groupby("location_id")[["n_readings", "evaluated", "decision"]].apply(state)
    return {f"Emplacements par état (seuil {DEFAULT_REVIEW_THRESHOLD:.0%})": states.value_counts().to_dict()}


def main():
    """Point d'entrée : tous les contrôles, résumé, code de sortie."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--table", help="Table horaire découpée (défaut : work/observations_split.parquet)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = load_config(args.config)
    paths = config["resolved_paths"]
    registry_path = paths["registry"] / REGISTRY_FILE
    registry = pd.read_csv(registry_path, dtype={"location_id": "int64"})
    table_path = Path(args.table) if args.table else paths["work"] / "observations_split.parquet"
    if not table_path.is_absolute():
        table_path = PROJECT_ROOT / table_path

    report = Report()
    check_table(report, table_path, registry)
    check_lake(report, paths["datalake"])
    check_models(report, paths["models"], registry_path)
    check_results_after_thresholds(report, paths["models"], paths["results"])
    values = check_export(report, paths["datalake"] / "gold" / "export", registry)

    if values:
        LOGGER.info("\nValeurs de référence des mesures Power BI (à comparer aux cartes du rapport) :")
        for name, value in values.items():
            LOGGER.info("  %-52s %s", name, value)
    counts = {status: sum(1 for _, s, _ in report.items if s == status) for status in (OK, FAILED, NO_DATA)}
    LOGGER.info("\nRésumé : %s", ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 1 if counts[FAILED] else 0


if __name__ == "__main__":
    sys.exit(main())
