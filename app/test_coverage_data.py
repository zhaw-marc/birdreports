"""Tests der Datenschicht der App (pytest app/).

Prüfen, dass die Werte, die die App aus cell_platform.parquet liest, mit der Analysetabelle aus
Teil 1 übereinstimmen (Nachweis «Richtigkeit»). Die Analysetabelle wird als CSV gelesen, also
unabhängig von der Parquet-Kette."""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
sys.path.insert(0, str(APP_DIR))

import coverage_data as cd  # noqa: E402


@pytest.fixture(scope="module")
def cells():
    cells = pd.read_csv(ROOT / "build_out" / "analysis_cells.csv")
    return cells[cells.in_main_analysis].reset_index(drop=True)


@pytest.fixture(scope="module")
def qp():
    path = ROOT / "build_out" / "cell_platform.parquet"
    if not path.exists():
        pytest.skip("cell_platform.parquet fehlt: python src/build_serving_tables.py")
    return cd.load_cell_platform(path)


def test_only_main_analysis_cells(cells):
    log = json.loads((ROOT / "build_out" / "build_log.json").read_text(encoding="utf-8"))
    assert len(cells) == log["analysis_cells_main"]
    assert cells.in_main_analysis.all()
    assert cells.coverage_any.notna().all()


def test_one_row_per_cell_and_platform(cells, qp):
    assert len(qp) == len(cells) * len(cd.PLATFORMS)
    assert not qp.duplicated(["cell_id", "platform"]).any()
    assert set(qp.platform) == set(cd.PLATFORMS)


@pytest.mark.parametrize("key", list(cd.PLATFORMS))
def test_values_match_analysis_table(cells, qp, key):
    """Quote, Treffer und Aufwand je Plattform sind dieselben Zahlen wie in Teil 1."""
    part = qp[qp.platform == key].set_index("cell_id").loc[cells.cell_id]
    assert part.coverage.to_numpy() == pytest.approx(cells[f"coverage_{key}"].to_numpy())
    assert (part.hits.to_numpy() == cells[f"hits_{key}"].to_numpy()).all()
    records = "records" if key == "any" else f"records_{key}"
    assert (part.records.to_numpy() == cells[records].to_numpy()).all()
    assert (part.reference_species.to_numpy() == cells.reference_species.to_numpy()).all()


def test_expected_coverage(qp):
    assert qp.expected_coverage.between(0, 1).all()
    assert qp.residual.notna().all()
    # «deutlich unter Erwartung» nur mit Meldungen und negativem Rest
    flagged = qp[qp.below_expectation]
    assert (flagged.records > 0).all() and (flagged.residual < -2).all()


def test_effort_breaks(qp):
    breaks = cd.effort_breaks(qp)
    assert set(breaks) == set(cd.PLATFORMS)
    for low, high in breaks.values():
        assert 0 < low < high


def test_landuse_shares_sum_to_one(qp):
    shares = qp[[f"share_{c}" for c in cd.LAND_CLASSES]].sum(axis=1)
    assert shares.between(0.999, 1.001).all()


def test_effort_classes(qp):
    assert set(qp.effort_class.unique()) <= set(cd.EFFORT_LABELS)
    # keine Meldungen genau dann, wenn die Meldungszahl 0 ist
    assert ((qp.records == 0) == (qp.effort_class == "keine Meldungen")).all()
    # die Klassen überlappen nicht: je Plattform ist die Meldungszahl nach Klasse geordnet
    for _, group in qp.groupby("platform"):
        top = group.groupby("effort_class", observed=True).records.agg(["min", "max"])
        order = [c for c in cd.EFFORT_LABELS if c in top.index]
        for lower, upper in zip(order, order[1:]):
            assert top.loc[lower, "max"] < top.loc[upper, "min"]


def test_species_lists_partition_the_cell():
    cell_species = pd.DataFrame({
        "cell_id": [1, 1, 1, 2],
        "species": ["Parus major", "Aegithalos caudatus", "Cyanistes caeruleus", "Parus major"],
        "last_breeding_year": [2023, 2022, 2021, 2023],
        "reported_ebird": [True, False, True, True],
    })
    reported, missing = cd.species_lists(cell_species, 1, "ebird")
    assert list(reported.species) == ["Cyanistes caeruleus", "Parus major"]
    assert list(missing.species) == ["Aegithalos caudatus"]
    assert len(reported) + len(missing) == 3


def test_load_cell_species_missing_file(tmp_path):
    assert cd.load_cell_species(tmp_path / "cell_species.parquet") is None


def test_formatting():
    assert cd.fmt_int(2485000) == "2'485'000"
    assert cd.cell_label(2485000, 1110000) == "2'485'000 / 1'110'000"