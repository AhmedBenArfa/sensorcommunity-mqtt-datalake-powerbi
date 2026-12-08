"""Découpe la table horaire en trois périodes chronologiques : apprentissage, validation, test.

Règles :
  - découpage chronologique, jamais aléatoire (invariant 9) : on apprend sur le passé et on
    juge sur l'avenir, comme en exploitation réelle ;
  - un même jour UTC reste entièrement du même côté : aucune heure d'un jour ne sert à la
    fois à apprendre et à juger ;
  - deux dates de coupure choisies pour approcher les parts `split.train`,
    `split.validation`, `split.test` (0,6 / 0,2 / 0,2) du nombre de lignes de la table.
    Le calendrier étant complet, chaque jour a le même nombre de lignes : la coupure revient
    à partager les jours. Les heures évaluables de chaque période sont publiées à côté,
    parce que c'est sur elles que les modèles apprennent et que les seuils se fixent.

Rôle des périodes (invariant 8) : références et modèle sur l'apprentissage ; seuils sur la
validation ; test réservé au bilan final, jamais regardé pour ajuster quoi que ce soit.

Sorties : `work/observations_split.parquet` (table + colonne `periode`) et
`models/manifest_periodes.json` (dates de coupure, effectifs, empreinte du registre).

Lancement :
    .\\env\\Scripts\\python.exe scripts\\05_split_periods.py --config config\\config.json
Essai sur une table préparée avec `04 --essai` (sorties dans le même dossier) :
    .\\env\\Scripts\\python.exe scripts\\05_split_periods.py --config config\\config.json --essai work\\essai_mois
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
from common import quality  # noqa: E402
from common.config import PROJECT_ROOT, load_config  # noqa: E402

LOGGER = logging.getLogger("split_periods")

REGISTRY_FILE = "sensors_registry.csv"
INPUT_FILE = "observations_prepared.parquet"
OUTPUT_FILE = "observations_split.parquet"
MANIFEST_FILE = "manifest_periodes.json"
PERIODS = ["apprentissage", "validation", "test"]
SHARE_TOLERANCE_DAYS = 1  # écart toléré à la part visée : au plus un jour de données


def file_fingerprint(path):
    """Empreinte SHA-256 d'un fichier (sert à prouver que le registre n'a pas changé)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def closest_cut(cumulative_share, target):
    """Indice du dernier jour d'une période : celui dont la part cumulée est la plus proche.

    Entrée : parts cumulées des lignes jour après jour (croissantes), part visée.
    Sortie : position (0 = premier jour) du dernier jour avant la coupure.
    """
    return int((cumulative_share - target).abs().to_numpy().argmin())


def cut_days(rows_per_day, shares):
    """Attribue une période à chaque jour UTC.

    Entrée : nombre de lignes par jour (index = jour, trié), parts visées
    (apprentissage, validation, test).
    Sortie : série jour -> période.
    Règle : les jours restent entiers ; la 1re coupure approche la part d'apprentissage,
    la 2e la part cumulée apprentissage + validation.
    """
    cumulative = rows_per_day.cumsum() / rows_per_day.sum()
    end_train = closest_cut(cumulative, shares[0])
    end_validation = closest_cut(cumulative, shares[0] + shares[1])
    if not 0 <= end_train < end_validation < len(rows_per_day) - 1:
        raise ValueError("Période trop courte pour trois périodes non vides")
    labels = [PERIODS[0]] * (end_train + 1) + [PERIODS[1]] * (end_validation - end_train) \
        + [PERIODS[2]] * (len(rows_per_day) - end_validation - 1)
    return pd.Series(labels, index=rows_per_day.index, name="periode")


def check(checks, name, passed, **details):
    """Enregistre un contrôle et l'affiche."""
    checks[name] = {"ok": bool(passed), **details}
    LOGGER.info("Contrôle %-34s %s %s", name, "OK" if passed else "ÉCHEC", details or "")


def summarize(table, day_period):
    """Effectifs de chaque période : jours, dates, lignes, heures évaluables, parts."""
    total_rows = len(table)
    total_evaluable = int((table["quality_status"] == quality.STATUS_OK).sum())
    summary = {}
    for period in PERIODS:
        part = table[table["periode"] == period]
        days = day_period[day_period == period].index
        evaluable = int((part["quality_status"] == quality.STATUS_OK).sum())
        summary[period] = {
            "premier_jour": str(days.min()), "dernier_jour": str(days.max()), "jours": int(len(days)),
            "lignes": int(len(part)), "part_lignes": round(len(part) / total_rows, 4),
            "heures_evaluables": evaluable, "part_heures_evaluables": round(evaluable / total_evaluable, 4),
        }
    return summary


def main():
    """Point d'entrée : lecture, coupures, contrôles, écriture de la table et du manifeste."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Chemin de config.json")
    parser.add_argument("--essai", help="Dossier d'une table d'essai (ex. work\\essai_mois) ; sorties dans ce dossier")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)

    if args.essai:
        work_dir = Path(args.essai) if Path(args.essai).is_absolute() else PROJECT_ROOT / args.essai
        manifest_dir = work_dir
    else:
        work_dir = config["resolved_paths"]["work"]
        manifest_dir = config["resolved_paths"]["models"]
    shares = [config["split"]["train"], config["split"]["validation"], config["split"]["test"]]
    if abs(sum(shares) - 1) > 1e-9:
        LOGGER.error("Les parts du découpage doivent faire 1 : %s", shares)
        return 1

    table = pd.read_parquet(work_dir / INPUT_FILE)
    table = table.sort_values(["hour_utc", "location_id"], kind="stable").reset_index(drop=True)
    table["day_utc"] = table["hour_utc"].dt.tz_convert("UTC").dt.date
    rows_per_day = table.groupby("day_utc").size().sort_index()
    LOGGER.info("%d lignes, %d jours (%s au %s)", len(table), len(rows_per_day),
                rows_per_day.index.min(), rows_per_day.index.max())

    day_period = cut_days(rows_per_day, shares)
    split = table.merge(day_period.rename_axis("day_utc").reset_index(), on="day_utc",
                        how="left", validate="many_to_one")

    checks = {}
    check(checks, "lignes_conservees", len(split) == len(table), lignes=int(len(split)))
    check(checks, "chaque_ligne_a_une_periode", split["periode"].notna().all())
    check(checks, "aucun_jour_partage", int(split.groupby("day_utc")["periode"].nunique().max()) == 1)
    bounds = split.groupby("periode")["hour_utc"].agg(["min", "max"]).reindex(PERIODS)
    ordered = all(bounds["max"].iloc[i] < bounds["min"].iloc[i + 1] for i in range(len(PERIODS) - 1))
    check(checks, "periodes_dans_l_ordre", ordered)
    day_share = 1 / len(rows_per_day)
    summary = summarize(split, day_period)
    gaps = {p: round(abs(summary[p]["part_lignes"] - s), 4) for p, s in zip(PERIODS, shares)}
    check(checks, "parts_proches_de_la_cible", max(gaps.values()) <= SHARE_TOLERANCE_DAYS * day_share + 1e-9,
          ecarts=gaps, tolerance=round(SHARE_TOLERANCE_DAYS * day_share, 4))
    for period, values in summary.items():
        LOGGER.info("%-13s %s -> %s : %3d jours, %7d lignes (%.1f %%), %7d heures évaluables (%.1f %%)",
                    period, values["premier_jour"], values["dernier_jour"], values["jours"], values["lignes"],
                    100 * values["part_lignes"], values["heures_evaluables"], 100 * values["part_heures_evaluables"])

    all_ok = all(item["ok"] for item in checks.values())
    registry_path = config["resolved_paths"]["registry"] / REGISTRY_FILE
    manifest = {
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "regle": "decoupage chronologique par jour UTC entier ; parts visees sur les lignes de la table",
        "parts_visees": dict(zip(PERIODS, shares)),
        "coupures": {"debut_validation": summary["validation"]["premier_jour"],
                     "debut_test": summary["test"]["premier_jour"]},
        "periodes": summary,
        "empreinte_registre_sha256": file_fingerprint(registry_path),
        "essai": bool(args.essai),
        "tous_controles_ok": all_ok,
        "controles": checks,
    }
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / MANIFEST_FILE).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if not all_ok:
        LOGGER.error("Contrôles échoués : table non écrite")
        return 1
    split.drop(columns="day_utc").to_parquet(work_dir / OUTPUT_FILE, index=False)
    LOGGER.info("Écrit : %s et %s", work_dir / OUTPUT_FILE, manifest_dir / MANIFEST_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
