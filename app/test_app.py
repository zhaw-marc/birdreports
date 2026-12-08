"""Tests der App selbst und der Serving-Tabellen (pytest app/).

- cell_platform.parquet und cell_species.parquet stimmen mit der Analysetabelle überein.
- Das Notebook läuft ohne Fehler durch, ein Klick auf die Karte wählt genau ein Quadrat, und die
  Detailansicht baut sich für jede Plattform auf.

Die Notebook-Tests nutzen interne Schnittstellen von marimo (Version in requirements.txt).
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

pytest.importorskip("pyarrow")
marimo = pytest.importorskip("marimo")

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
sys.path.insert(0, str(APP_DIR))
sys.path.insert(0, str(ROOT / "src"))

import build_serving_tables as bst  # noqa: E402
import coverage_data as cd  # noqa: E402

BUILD = ROOT / "build_out"


@pytest.fixture(scope="module")
def cells():
    return pd.read_parquet(BUILD / "analysis_cells.parquet")


@pytest.fixture(scope="module")
def cell_species():
    path = BUILD / "cell_species.parquet"
    if not path.exists():
        pytest.skip("cell_species.parquet fehlt: python src/build_serving_tables.py")
    return pd.read_parquet(path)


def test_serving_tables_match_analysis_table(cell_species, cells):
    cell_platform = pd.read_parquet(BUILD / "cell_platform.parquet")
    assert bst.check_tables(cell_platform, cell_species, cells) == []
    assert not cell_species.duplicated(["cell_id", "species"]).any()


def test_cell_species_flags_follow_counts(cell_species):
    for name in bst.PLATFORMS + ["any"]:
        assert (cell_species[f"reported_{name}"] == (cell_species[f"records_{name}"] > 0)).all()
    total = cell_species[[f"records_{p}" for p in bst.PLATFORMS]].sum(axis=1)
    assert (cell_species.records_any == total).all()


def test_build_cell_species_rules():
    """10-km-Nachweise, alte Brutjahre und Quadrate ausserhalb der Hauptanalyse fallen weg."""
    reference = pd.DataFrame({
        "species": ["A a", "B b", "C c", "D d", "A a"],
        "cell_id": [1, 1, 1, 1, 2],
        "last_breeding_year": [2021, 2015, 2022, 2023, 2023],
        "ten_km": [False, False, True, False, False],
    })
    platform = pd.DataFrame({"cell_id": [1, 1, 1], "species": ["A a", "A a", "D d"],
                             "platform": ["ebird", "inaturalist", "ebird"]})
    cells = pd.DataFrame({"cell_id": [1, 2], "in_main_analysis": [True, False]})
    table = bst.build_cell_species(reference, platform, cells, {"min_breeding_year": 2020})
    assert list(table.species) == ["A a", "D d"]
    assert list(table.records_any) == [2, 1]
    assert list(table.reported_inaturalist) == [True, False]
    assert not table.reported_observation_org.any()
    # Sensitivitätslauf --include-10km: der 10-km-Nachweis zählt mit
    with_10km = bst.build_cell_species(reference, platform, cells,
                                       {"min_breeding_year": 2020, "include_10km": True})
    assert list(with_10km.species) == ["A a", "C c", "D d"]


def test_new_species_in_cell():
    new = pd.DataFrame({"cell_id": [1, 1, 2], "species": ["A a", "B b", "C c"],
                        "first_observed": pd.to_datetime(["2025-05-01", "2026-06-10", "2025-04-02"]),
                        "observations": [1, 3, 2]})
    assert list(cd.new_species_in_cell(new, 1).species) == ["B b", "A a"]


@pytest.fixture(scope="module")
def notebook(cell_species):
    from coverage_explorer import app
    _, defs = app.run()
    detail = next(c.cell for c in app._cell_manager.cell_data()
                  if "Noch kein Quadrat" in c.cell._cell.code)
    return defs, detail


def test_map_selection_is_handled_by_marimo(notebook):
    """Die Karte muss marimos eigene Punktauswahl benutzen.

    Mit einem eigenen alt.selection_point im Chart setzt mo.ui.altair_chart
    chart_selection auf False, und ein Klick kommt nie im Python-Code an (im Browser
    nur die Meldung «Failed update value»).
    """
    defs, _ = notebook
    chart = defs["map_chart"]
    assert chart._args.args["chart-selection"] == "point"
    assert not [p for p in chart._spec.get("params", []) if "select" in str(p)]


def test_map_click_selects_one_cell(notebook):
    defs, _ = notebook
    chart = defs["map_chart"]
    assert len(chart.value) == 0  # ohne Klick keine Auswahl
    # So sendet marimo einen Klick: Zeilennummer der Chartdaten, 1-basiert.
    expected = int(chart.dataframe.cell_id.iloc[10])
    picked = chart._convert_value(
        {"select_point": {"vlPoint": {"or": [{"_vgsid_": 11}]}, "_vgsid_": [11]}})
    assert picked.cell_id.tolist() == [expected]


@pytest.mark.parametrize("view", ["coverage", "records", "residual"])
def test_map_views(notebook, view):
    defs, _ = notebook
    from coverage_explorer import app
    map_cell = next(c.cell for c in app._cell_manager.cell_data()
                    if "map_chart = mo.ui.altair_chart" in c.cell._cell.code)
    kwargs = {k: defs[k] for k in map_cell.refs if k in defs}
    kwargs["view"] = type("Radio", (), {"value": view})()
    _, out_defs = map_cell.run(**kwargs)
    assert out_defs["map_chart"]._spec["encoding"]["color"]["field"] == view


def test_detail_view_below_expectation(notebook):
    defs, detail = notebook
    qp = defs["quadrat_plattform"]
    cell_id = int(qp[(qp.platform == "ebird") & qp.below_expectation].cell_id.iloc[0])
    kwargs = {k: defs[k] for k in detail.refs if k in defs}
    kwargs.update(get_cell=lambda: cell_id, platform=type("Dropdown", (), {"value": "ebird"})())
    output, _ = detail.run(**kwargs)
    assert "Deutlich weniger Arten als erwartet" in output.text


@pytest.mark.parametrize("platform", list(cd.PLATFORMS))
def test_detail_view_builds(notebook, platform):
    defs, detail = notebook
    qp = defs["quadrat_plattform"]
    # ein Quadrat ohne Meldungen der Plattform und das mit den meisten Meldungen
    rows = qp[qp.platform == platform].sort_values("records")
    new = pd.DataFrame({"cell_id": [int(rows.cell_id.iloc[-1])], "species": ["Parus major"],
                        "first_observed": pd.to_datetime(["2026-05-01"]), "observations": [2]})
    for cell_id in (int(rows.cell_id.iloc[0]), int(rows.cell_id.iloc[-1])):
        kwargs = {k: defs[k] for k in detail.refs if k in defs}
        kwargs.update(get_cell=lambda c=cell_id: c, new_species=new,
                      platform=type("Dropdown", (), {"value": platform})())
        output, _ = detail.run(**kwargs)
        assert "Fehlen auf" in output.text
        assert "Einordnung" in output.text
