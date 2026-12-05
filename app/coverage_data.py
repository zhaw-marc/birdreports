"""Datenschicht der App «Abdeckungs-Explorer»"""

import json
import os
from pathlib import Path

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


def load_cell_platform(path):
    """Serving-Tabelle quadrat_plattform (src/build_serving_tables.py) laden.

    Eine Zeile pro Quadrat der Hauptanalyse und Plattform; die App rechnet nichts neu.
    """
    table = pd.read_parquet(path)
    table["effort_class"] = pd.Categorical(table.effort_class, categories=EFFORT_LABELS,
                                           ordered=True)
    return table


def load_build_log(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_optional_json(path):
    """JSON-Protokoll laden oder None, wenn es (noch) fehlt."""
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def load_cell_species(path):
    """Artentabelle laden oder None, solange die Pipeline sie nicht schreibt."""
    path = Path(path)
    if not path.exists():
        return None
    return pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)


def load_new_species(path):
    """Neu gemeldete Arten aus der iNaturalist-Ingestion oder None, solange sie fehlt.

    Erwartete Spalten (Vorschlag für die Ingestion): cell_id, species, first_observed (Datum
    der ersten Meldung seit 2025), observations (Anzahl Meldungen seit 2025). Gemeint sind Arten
    mit Brutnachweis im Quadrat, die 2020–2024 auf iNaturalist dort fehlten.
    """
    return load_cell_species(path)


def new_species_in_cell(new_species, cell_id):
    """Neu gemeldete Arten eines Quadrats, die jüngste Erstmeldung zuerst."""
    rows = new_species[new_species.cell_id == cell_id]
    return rows.sort_values(["first_observed", "species"], ascending=[False, True])


def effort_breaks(cell_platform):
    """Obere Grenze der Meldungszahl für «gering» und «mittel» je Plattform (für Beschriftungen)."""
    top = (cell_platform.groupby(["platform", "effort_class"], observed=True).records.max()
           .unstack("effort_class"))
    return {key: (row["gering"], row["mittel"]) for key, row in top.iterrows()}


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
