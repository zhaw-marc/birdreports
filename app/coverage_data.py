"""Datenschicht der App «Abdeckungs-Explorer»"""

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

GRID_SIZE = 5000  # Kantenlaenge der Quadrate in Metern (LV95)

# Schlüssel entsprechen den Spaltennamen der Analysetabelle (coverage_<key>, hits_<key>, ...)
PLATFORMS = {
    "any": "Alle Plattformen",
    "ebird": "eBird",
    "inaturalist": "iNaturalist",
    "observation_org": "Observation.org",
}

# AS_4 der Arealstatistik, Schlüssel wie share_<key> in der Analysetabelle
LAND_CLASSES = {
    "settlement": "Siedlung",
    "agriculture": "Landwirtschaft",
    "wooded": "Bestockte Fläche",
    "unproductive": "Unproduktive Fläche",
}

EFFORT_LABELS = ("keine Meldungen", "gering", "mittel", "hoch")


def resolve_data_dir(root):
    """Datenordner der App: BIRDREPORTS_DATA, sonst build_out/ im Repository.

    Später zeigt die Variable auf den Snapshot (Docker-Volume), den die Pipeline nach
    bestandenen Tests freigibt.
    """
    env = os.environ.get("BIRDREPORTS_DATA")
    return Path(env) if env else Path(root) / "build_out"


def load_cells(path):
    """Analysetabelle laden und auf die Quadrate der Hauptanalyse beschränken."""
    path = Path(path)
    cells = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    return cells[cells.in_main_analysis].reset_index(drop=True)


def load_build_log(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_cell_species(path):
    """Artentabelle laden oder None, solange die Pipeline sie nicht schreibt."""
    path = Path(path)
    if not path.exists():
        return None
    return pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)


def to_quadrat_plattform(cells):
    """Langformat der Analysetabelle: eine Zeile pro Quadrat und Plattform.

    Die Zeile «any» (alle Plattformen) nutzt die Gesamtzahl der Meldungen und Beobachter.
    """
    parts = []
    for key in PLATFORMS:
        parts.append(pd.DataFrame({
            "cell_id": cells.cell_id,
            "platform": key,
            "reference_species": cells.reference_species,
            "hits": cells[f"hits_{key}"],
            "coverage": cells[f"coverage_{key}"],
            "records": cells["records"] if key == "any" else cells[f"records_{key}"],
            "observers": cells["observers"] if key == "any" else cells[f"observers_{key}"],
        }))
    long = pd.concat(parts, ignore_index=True)
    landuse = cells[["cell_id", "e_min", "n_min", "hectares"]
                    + [f"share_{c}" for c in LAND_CLASSES]]
    long = long.merge(landuse, on="cell_id", how="left", validate="many_to_one")
    long["effort_class"] = effort_class(long, effort_breaks(long))
    return long


def effort_breaks(quadrat_plattform):
    """Terzil-Grenzen der Meldungszahl je Plattform, nur Quadrate mit mindestens einer Meldung.

    Platzhalter: Die Schwellen sind noch nicht fachlich begründet.
    """
    breaks = {}
    for key, group in quadrat_plattform.groupby("platform"):
        records = group.records[group.records > 0]
        low, high = records.quantile([1 / 3, 2 / 3]).tolist()
        breaks[key] = (low, high)
    return breaks


def effort_class(quadrat_plattform, breaks):
    """Aufwandsklasse je Zeile: keine Meldungen, gering, mittel, hoch (je Plattform)."""
    result = pd.Series(index=quadrat_plattform.index, dtype="object")
    for key, group in quadrat_plattform.groupby("platform"):
        low, high = breaks[key]
        records = group.records
        result.loc[group.index] = np.select(
            [records == 0, records <= low, records <= high],
            EFFORT_LABELS[:3], default=EFFORT_LABELS[3])
    return pd.Categorical(result, categories=EFFORT_LABELS, ordered=True)


def species_lists(cell_species, cell_id, platform):
    """Brutvogelarten eines Quadrats, aufgeteilt in gemeldet und fehlend (je Plattform)."""
    rows = cell_species[cell_species.cell_id == cell_id]
    reported_flag = rows[f"reported_{platform}"].astype(bool)
    reported = rows[reported_flag].sort_values("species")
    missing = rows[~reported_flag].sort_values("species")
    return reported, missing


def fmt_int(value):
    """Ganzzahl mit Hochkomma als Tausendertrenner (Schweizer Schreibweise)."""
    return f"{int(value):,}".replace(",", "'")


def cell_label(e_min, n_min):
    """Beschriftung eines Quadrats: LV95-Koordinaten der Südwest-Ecke."""
    return f"{fmt_int(e_min)} / {fmt_int(n_min)}"