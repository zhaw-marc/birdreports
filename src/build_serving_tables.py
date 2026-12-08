"""Transformation Teil 2: Serving-Tabellen der App aus den bereinigten Tabellen.

Die App liest nur diese zwei Tabellen (Vorschlag Serving, Abschnitt «Anwendungsfall und App»):

  cell_platform.parquet  (quadrat_plattform) eine Zeile pro Quadrat und Plattform: Quote,
                         Aufwand, Landnutzung und die erwartete Quote bei diesem Aufwand
  cell_species.parquet   (quadrat_art) eine Zeile pro Referenzpaar (Brutvogelart und Quadrat)
                         und je Plattform, ob und wie oft die Art gemeldet wurde

Beide gelten nur für die Quadrate der Hauptanalyse und folgen denselben Regeln wie
src/build_analysis_table.py (Parameter aus build_log.json). Am Ende vergleicht das Skript die
Tabellen mit analysis_cells.parquet und bricht bei einer Abweichung ab.

Erwartete Quote. Je Plattform ein binomiales GLM der Treffer auf den Aufwand
(log(1 + Meldungen) und log(1 + Beobachter)), ohne Landnutzung. Es sagt, welche Quote ein
Quadrat mit diesem Aufwand typischerweise erreicht. Der standardisierte Pearson-Rest
(Rest / sqrt(n p (1 - p) phi), phi = Pearson-Chi2 / df) zeigt, wie weit ein Quadrat darunter
oder darüber liegt; unter -2 gilt es als «deutlich unter Erwartung» (nur Quadrate mit
mindestens einer Meldung der Plattform). Das beantwortet in der App
die Frage, ob eine tiefe Quote am Aufwand liegt oder ob trotz Aufwand Arten fehlen.

Aufwandsklassen. Terzile der Meldungszahl je Plattform unter den Quadraten mit mindestens einer
Meldung; «keine Meldungen» für 0. Die Klassen dienen nur der Beschriftung in der App.

Aufruf:
  python src/build_serving_tables.py [BUILD_DIR]      (Standard: build_out)

Quelle:
  McCullagh, P. & Nelder, J. A. (1989). Generalized Linear Models (2. Aufl.). London: Chapman &
    Hall, Kap. 4 (binomiales GLM, Pearson-Reste, Dispersion).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm

PLATFORMS = ["ebird", "inaturalist", "observation_org"]
ALL = PLATFORMS + ["any"]
LAND_CLASSES = ["settlement", "agriculture", "wooded", "unproductive"]
EFFORT_LABELS = ["keine Meldungen", "gering", "mittel", "hoch"]
BELOW_EXPECTATION = -2.0   # standardisierter Pearson-Rest


def main_reference(reference, parameters):
    """Referenzpaare der Hauptanalyse (gleiche Regeln wie build_analysis_table.py)."""
    keep = reference.last_breeding_year >= parameters.get("min_breeding_year", 2020)
    if not parameters.get("include_10km", False):
        keep &= ~reference.ten_km
    return reference[keep]


def build_cell_species(reference, platform, cells, parameters):
    """Referenzpaare der Hauptanalyse mit Meldeflag und Meldungszahl je Plattform."""
    main_cells = cells.loc[cells.in_main_analysis, "cell_id"]
    pairs = main_reference(reference, parameters)
    pairs = pairs[pairs.cell_id.isin(main_cells)]
    pairs = (pairs[["cell_id", "species", "last_breeding_year"]]
             .drop_duplicates(["cell_id", "species"]).reset_index(drop=True))

    counts = (platform.groupby(["cell_id", "species", "platform"]).size()
              .unstack("platform", fill_value=0)
              .reindex(columns=PLATFORMS, fill_value=0))
    counts["any"] = counts[PLATFORMS].sum(axis=1)
    counts.columns = [f"records_{c}" for c in counts.columns]

    table = pairs.merge(counts.reset_index(), on=["cell_id", "species"], how="left")
    for name in ALL:
        table[f"records_{name}"] = table[f"records_{name}"].fillna(0).astype("int64")
        table[f"reported_{name}"] = table[f"records_{name}"] > 0
    columns = (["cell_id", "species", "last_breeding_year"]
               + [f"reported_{p}" for p in ALL] + [f"records_{p}" for p in ALL])
    return table[columns].sort_values(["cell_id", "species"]).reset_index(drop=True)


def effort_classes(records):
    """Aufwandsklasse aus der Meldungszahl einer Plattform (Terzile ohne die Nullen)."""
    low, high = records[records > 0].quantile([1 / 3, 2 / 3]).tolist()
    labels = np.select([records == 0, records <= low, records <= high],
                       EFFORT_LABELS[:3], default=EFFORT_LABELS[3])
    return pd.Series(labels, index=records.index)


def expected_coverage(part):
    """Erwartete Quote und standardisierter Pearson-Rest aus dem binomialen Aufwandsmodell."""
    n = part.reference_species.to_numpy(float)
    hits = part.hits.to_numpy(float)
    design = sm.add_constant(np.column_stack([np.log1p(part.records), np.log1p(part.observers)]))
    model = sm.GLM(np.column_stack([hits, n - hits]), design,
                   family=sm.families.Binomial()).fit()
    p = model.predict(design)
    dispersion = model.pearson_chi2 / model.df_resid
    residual = (hits - n * p) / np.sqrt(n * p * (1 - p) * dispersion)
    return p, residual, dispersion


def build_cell_platform(cells):
    """Langformat der Analysetabelle mit Aufwandsklasse und erwarteter Quote."""
    main = cells[cells.in_main_analysis].reset_index(drop=True)
    parts, dispersions = [], {}
    for name in ALL:
        part = pd.DataFrame({
            "cell_id": main.cell_id, "platform": name,
            "e_min": main.e_min, "n_min": main.n_min, "hectares": main.hectares,
            **{f"share_{c}": main[f"share_{c}"] for c in LAND_CLASSES},
            "reference_species": main.reference_species,
            "hits": main[f"hits_{name}"], "coverage": main[f"coverage_{name}"],
            "records": main["records"] if name == "any" else main[f"records_{name}"],
            "observers": main["observers"] if name == "any" else main[f"observers_{name}"],
        })
        part["effort_class"] = effort_classes(part.records)
        p, residual, dispersions[name] = expected_coverage(part)
        # Auf 10 Stellen gerundet: Ohne Rundung unterscheiden sich die Werte je nach Rechner
        # um rund 1e-15, und die Datei waere nicht mehr byte-gleich.
        part["expected_coverage"] = np.round(p, 10)
        part["residual"] = np.round(residual, 10)
        # Ohne Meldungen ist die Quote zwangsläufig 0; das ist fehlender Aufwand, kein Befund.
        part["below_expectation"] = (residual < BELOW_EXPECTATION) & (part.records > 0)
        parts.append(part)
    table = pd.concat(parts, ignore_index=True)
    return table.sort_values(["platform", "cell_id"]).reset_index(drop=True), dispersions


def check_tables(cell_platform, cell_species, cells):
    """Abweichungen zur Analysetabelle (leer, wenn alles stimmt)."""
    main = cells[cells.in_main_analysis].set_index("cell_id")
    problems = []

    grouped = cell_species.groupby("cell_id")
    if not (grouped.size().reindex(main.index, fill_value=0) == main.reference_species).all():
        problems.append("cell_species: Anzahl Arten je Quadrat weicht von reference_species ab")
    for name in ALL:
        hits = grouped[f"reported_{name}"].sum().reindex(main.index, fill_value=0)
        if not (hits == main[f"hits_{name}"]).all():
            problems.append(f"cell_species: reported_{name} weicht von hits_{name} ab")

    if cell_platform.duplicated(["cell_id", "platform"]).any():
        problems.append("cell_platform: (cell_id, platform) nicht eindeutig")
    if len(cell_platform) != len(main) * len(ALL):
        problems.append("cell_platform: nicht genau eine Zeile je Quadrat und Plattform")
    for name in ALL:
        part = cell_platform[cell_platform.platform == name].set_index("cell_id").loc[main.index]
        records = main["records"] if name == "any" else main[f"records_{name}"]
        if not ((part.hits == main[f"hits_{name}"]).all()
                and np.allclose(part.coverage, main[f"coverage_{name}"])
                and (part.records == records).all()):
            problems.append(f"cell_platform: Werte von {name} weichen von analysis_cells ab")
        if not part.expected_coverage.between(0, 1).all():
            problems.append(f"cell_platform: expected_coverage von {name} ausserhalb [0, 1]")
    if not ((cell_platform.records == 0) == (cell_platform.effort_class == "keine Meldungen")).all():
        problems.append("cell_platform: «keine Meldungen» passt nicht zu records == 0")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Serving-Tabellen der App")
    parser.add_argument("build_dir", nargs="?", default="build_out")
    build_dir = Path(parser.parse_args().build_dir)

    log = json.loads((build_dir / "build_log.json").read_text(encoding="utf-8"))
    reference = pd.read_parquet(build_dir / "reference_clean.parquet")
    platform = pd.read_parquet(build_dir / "platform_clean.parquet",
                               columns=["cell_id", "species", "platform"])
    cells = pd.read_parquet(build_dir / "analysis_cells.parquet")

    cell_species = build_cell_species(reference, platform, cells, log["parameters"])
    cell_platform, dispersions = build_cell_platform(cells)
    problems = check_tables(cell_platform, cell_species, cells)
    if problems:
        for problem in problems:
            print(f"FEHLER: {problem}", file=sys.stderr)
        sys.exit(1)

    cell_species.to_parquet(build_dir / "cell_species.parquet", index=False)
    cell_platform.to_parquet(build_dir / "cell_platform.parquet", index=False)
    summary = {
        "cell_species_rows": len(cell_species),
        "cell_platform_rows": len(cell_platform),
        "dispersion": {k: round(float(v), 2) for k, v in dispersions.items()},
        "below_expectation": {k: int(v) for k, v in
                              cell_platform.groupby("platform").below_expectation.sum().items()},
    }
    (build_dir / "serving_log.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    print("Serving-Tabellen stimmen mit analysis_cells überein.")


if __name__ == "__main__":
    main()
