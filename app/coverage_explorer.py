"""Abdeckungs-Explorer: Web-App zur Projektarbeit Teil 2 (Data Engineering HS26, ZHAW).

Die App beantwortet: Kann ich den Plattformdaten in diesem 5-km-Quadrat trauen? 

Die App liest nur fertige Tabellen aus dem Datenordner und rechnet nichts neu. Die Logik der
Aufbereitung steht in coverage_data.py und ist getestet (pytest app/).

Start:   marimo run  app/coverage_explorer.py      (nur lesen, wie im Betrieb)
         marimo edit app/coverage_explorer.py      (zum Weiterentwickeln)

Datenordner: Umgebungsvariable BIRDREPORTS_DATA, sonst build_out/. Benoetigt altair
(siehe requirements.txt).

Stand Gerüst, offene Punkte sind mit TODO markiert.
"""
import marimo

app = marimo.App(width="medium", app_title="Abdeckungs-Explorer")


@app.cell
def _():
    import sys as _sys
    from pathlib import Path as _Path

    import altair as alt
    import marimo as mo
    import pandas as pd

    APP_DIR = _Path(__file__).resolve().parent
    _sys.path.insert(0, str(APP_DIR))
    import coverage_data as cd

    return APP_DIR, alt, cd, mo, pd


@app.cell
def _(APP_DIR, cd):
    _data_dir = cd.resolve_data_dir(APP_DIR.parent)
    _cells = cd.load_cells(_data_dir / "analysis_cells.parquet")
    quadrat_plattform = cd.to_quadrat_plattform(_cells)
    effort_breaks = cd.effort_breaks(quadrat_plattform)
    cell_species = cd.load_cell_species(_data_dir / "cell_species.parquet")
    build_log = cd.load_build_log(_data_dir / "build_log.json")
    return build_log, cell_species, effort_breaks, quadrat_plattform


@app.cell
def _(mo):
    # Gewähltes Quadrat: gemeinsamer Zustand fuer Karte und Suche. Er bleibt erhalten, wenn die Karte beim Wechsel der Plattform neu gezeichnet wird.
    get_cell, set_cell = mo.state(None)
    return get_cell, set_cell


@app.cell
def _(cd, mo, quadrat_plattform, set_cell):
    platform = mo.ui.dropdown(
        options={label: key for key, label in cd.PLATFORMS.items()},
        value=cd.PLATFORMS["any"], label="Plattform: ")
    _unique = quadrat_plattform.drop_duplicates("cell_id").sort_values("cell_id")
    quadrat_search = mo.ui.dropdown(
        options={cd.cell_label(r.e_min, r.n_min): int(r.cell_id) for r in _unique.itertuples()},
        label="Quadrat suchen (LV95, Südwest-Ecke): ", searchable=True, on_change=set_cell)
    return platform, quadrat_search


@app.cell
def _(cd, mo, platform, quadrat_plattform, quadrat_search):
    _n_cells = cd.fmt_int(quadrat_plattform.cell_id.nunique())
    mo.vstack([
        mo.md(f"""
        # Abdeckungs-Explorer

        **Wie verlässlich bilden Citizen-Science-Plattformen die Brutverbreitung der Vögel in der Schweiz ab?**
        Der Explorer vergleicht dafür die
        Meldungen von eBird, iNaturalist und Observation.org mit der Schweizerischen
        Brutvogeldatenbank der Vogelwarte Sempach, quadratweise für {_n_cells} Quadrate von
        5 × 5 km.

        **Abdeckungsquote.** Sie gibt an, welcher Anteil der Brutvogelarten eines Quadrats
        (Referenz: Brutnachweise mit letztem Brutjahr ab 2020) auf der gewählten Plattform in der
        Brutzeit (April bis Juli 2020–2024) gemeldet wurde. Die Farbskala reicht von 0 %
        (dunkelviolett) bis 100 % (gelb).

        **Meldeaufwand beachten.** Die Quote hängt stark davon ab, wie intensiv ein Quadrat
        beobachtet wird: Über alle Quadrate und Plattformen zusammen korrelieren Meldungen und
        Quote mit ρ = 0,93 (Spearman). In wenig beobachteten Quadraten zeigt eine tiefe Quote
        daher eher fehlenden Aufwand als eine schwache Plattform. Die Detailansicht weist den
        Aufwand je Quadrat aus.

        **Vorgehen**
        1. Plattform wählen.
        2. Quadrat auf der Karte anklicken oder über die Koordinaten suchen (LV95, Südwest-Ecke).
        3. Unter der Karte erscheinen Kennzahlen, Plattformvergleich, Landnutzung sowie die
           gemeldeten und fehlenden Brutvogelarten.

        """),
        mo.hstack([platform, quadrat_search], justify="start", gap=2),
    ])
    return


@app.cell
def _(alt, cd, mo, platform, quadrat_plattform):
    _data = quadrat_plattform[quadrat_plattform.platform == platform.value].copy()
    _data["label"] = [cd.cell_label(e, n) for e, n in zip(_data.e_min, _data.n_min)]
    _data["e_max"] = _data.e_min + cd.GRID_SIZE
    _data["n_max"] = _data.n_min + cd.GRID_SIZE
    # Seitenverhältnis wie in der Schweiz, damit die Quadrate quadratisch bleiben
    _width = 720
    _height = round(_width * (_data.n_max.max() - _data.n_min.min())
                    / (_data.e_max.max() - _data.e_min.min()))
    _pick = alt.selection_point(fields=["cell_id"], name="quadrat")
    _chart = (
        alt.Chart(_data[["cell_id", "label", "e_min", "e_max", "n_min", "n_max", "coverage",
                         "reference_species", "records", "effort_class"]])
        .mark_rect(stroke="white", strokeWidth=0.2)
        .encode(
            x=alt.X("e_min:Q", scale=alt.Scale(zero=False), axis=None),
            x2="e_max",
            y=alt.Y("n_min:Q", scale=alt.Scale(zero=False), axis=None),
            y2="n_max",
            color=alt.Color("coverage:Q", scale=alt.Scale(scheme="viridis", domain=[0, 1]),
                            legend=alt.Legend(title="Abdeckungsquote", format="%")),
            opacity=alt.condition(_pick, alt.value(1.0), alt.value(0.7)),
            tooltip=[alt.Tooltip("label:N", title="Quadrat (LV95)"),
                     alt.Tooltip("coverage:Q", title="Abdeckungsquote", format=".0%"),
                     alt.Tooltip("reference_species:Q", title="Brutvogelarten"),
                     alt.Tooltip("records:Q", title="Meldungen"),
                     alt.Tooltip("effort_class:N", title="Aufwand")],
        )
        .add_params(_pick)
        .properties(width=_width, height=_height)
    )
    map_chart = mo.ui.altair_chart(_chart, chart_selection=False, legend_selection=False)
    map_chart
    return (map_chart,)


@app.cell
def _(map_chart, set_cell):
    # Klick auf ein Quadrat übernimmt es in den gemeinsamen Zustand.
    # TODO: ungetestet. Liefert map_chart.value je nach marimo-Version bei leerer Auswahl alle
    # Zeilen, deshalb zaehlt nur eine Auswahl mit genau einem Quadrat.
    _picked = map_chart.value
    if len(_picked) == 1:
        set_cell(int(_picked.cell_id.iloc[0]))
    return


@app.cell
def _(alt, cd, cell_species, effort_breaks, get_cell, mo, pd, platform, quadrat_plattform):
    _cell_id = get_cell()
    mo.stop(_cell_id is None, mo.callout(
        mo.md("Noch kein Quadrat gewählt. Quadrat auf der Karte anklicken oder über die Suche wählen."),
        kind="info"))

    _rows = quadrat_plattform[quadrat_plattform.cell_id == _cell_id].set_index("platform")
    _row = _rows.loc[platform.value]
    _name = cd.PLATFORMS[platform.value]
    _low, _high = effort_breaks[platform.value]

    # --- Übersicht: Kennzahlen, Verlaesslichkeit, Plattformvergleich, Landnutzung
    _stats = mo.hstack([
        mo.stat(value=f"{_row.coverage:.0%}", label=f"Abdeckungsquote {_name}",
                caption=f"{cd.fmt_int(_row.hits)} von {cd.fmt_int(_row.reference_species)} Brutvogelarten gemeldet",
                bordered=True),
        mo.stat(value=cd.fmt_int(_row.records), label="Meldungen (April–Juli 2020–2024)",
                caption=f"{cd.fmt_int(_row.observers)} Beobachter, Aufwand: {_row.effort_class}",
                bordered=True),
    ], justify="start", gap=1)

    # TODO: VerlÄsslichkeit begrÜnden. Heute nur der Aufwand in Terzilen je Plattform; die Schwellen sind Platzhalter. SpÄter: erwartete gegen beobachtete Quote bei gegebenem Aufwand (binomiales Modell aus Transformation Teil 2).
    if _row.effort_class == "keine Meldungen":
        _reliability = mo.callout(mo.md(
            f"**Keine Meldungen.** Von {_name} liegen in diesem Quadrat keine Daten vor. Die Quote "
            f"von 0 % heisst nur, dass niemand gemeldet hat."), kind="warn")
    elif _row.effort_class == "gering":
        _reliability = mo.callout(mo.md(
            f"**Wenig beobachtet.** {_name} hat hier {cd.fmt_int(_row.records)} Meldungen (Klasse "
            f"«gering»: bis {_low:.0f}). Eine tiefe Quote zeigt in diesem Quadrat eher fehlenden "
            f"Aufwand als eine schwache Plattform."), kind="warn")
    else:
        _range = (f"mehr als {_low:.0f} bis {_high:.0f} Meldungen" if _row.effort_class == "mittel"
                  else f"mehr als {_high:.0f} Meldungen")
        _reliability = mo.callout(mo.md(
            f"**Aufwand {_row.effort_class}** ({_range}). Die Quote ist hier besser einzuordnen; "
            f"sie sagt aber nichts über die tatsächliche Verbreitung."), kind="neutral")

    _compare = _rows.loc[list(cd.PLATFORMS)].reset_index()
    _compare = pd.DataFrame({
        "Plattform": _compare.platform.map(cd.PLATFORMS),
        "Quote": (_compare.coverage * 100).round(0).astype(int).astype(str) + " %",
        "Treffer": _compare.hits,
        "Meldungen": _compare.records,
        "Beobachter": _compare.observers,
        "Aufwand": _compare.effort_class.astype(str),
    })

    _land = pd.DataFrame({
        "Klasse": list(cd.LAND_CLASSES.values()),
        "Anteil": [_row[f"share_{c}"] for c in cd.LAND_CLASSES],
    })
    _land_chart = (
        alt.Chart(_land).mark_bar()
        .encode(x=alt.X("Anteil:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
                y=alt.Y("Klasse:N", sort=None, title=None))
        .properties(width=360, height=120))

    _overview = mo.vstack([
        _stats, _reliability,
        mo.md("**Plattformen im Vergleich**"), mo.ui.table(_compare, selection=None),
        mo.md("**Landnutzung (Arealstatistik, 4 Klassen)**"), _land_chart,
    ])

    # --- Arten: gemeldete und fehlende Brutvogelarten
    if cell_species is None:
        _species = mo.callout(mo.md(
            "Die Artenliste folgt, sobald die Pipeline `cell_species.parquet` schreibt "
            "(Transformation Teil 2)."), kind="info")
    else:
        _reported, _missing = cd.species_lists(cell_species, _cell_id, platform.value)
        _columns = {"species": "Art", "last_breeding_year": "Letztes Brutjahr"}
        _species = mo.hstack([
            mo.vstack([mo.md(f"**Fehlen auf {_name} ({len(_missing)})**"),
                       mo.ui.table(_missing[list(_columns)].rename(columns=_columns),
                                   selection=None, page_size=10)]),
            mo.vstack([mo.md(f"**Gemeldet auf {_name} ({len(_reported)})**"),
                       mo.ui.table(_reported[list(_columns)].rename(columns=_columns),
                                   selection=None, page_size=10)]),
        ], justify="start", align="start", gap=2)

    # --- Neu seit 2025
    # TODO: folgt mit der iNaturalist-Ingestion. Vorschlag zur Definition: Art mit Brutnachweis, die 2020-2024 auf iNaturalist in diesem Quadrat fehlte und ab 2025 gemeldet wurde.
    _new = mo.callout(mo.md(
        "Folgt mit der iNaturalist-Ingestion: Arten mit Brutnachweis, die 2020–2024 auf "
        "iNaturalist in diesem Quadrat fehlten und seit 2025 gemeldet wurden. Getrennt von der "
        "Analyse ausgewiesen."), kind="info")

    mo.vstack([
        mo.md(f"## Quadrat {cd.cell_label(_row.e_min, _row.n_min)} (LV95, Südwest-Ecke)"),
        mo.ui.tabs({"Übersicht": _overview, "Arten": _species, "Neu seit 2025": _new}),
    ])
    return


@app.cell
def _(build_log, cd, mo):
    _params = build_log["parameters"]
    mo.accordion({
        "Hinweise zu Datenstand, Lizenzen und Grenzen": mo.md(f"""
        **Datenstand.** Bereinigung vom {build_log["started"][:10]}. Plattformdaten: GBIF-Download
        vom 13. Oktober 2026 ([doi:10.15468/dl.9qfxn7](https://doi.org/10.15468/dl.9qfxn7)),
        Meldungen {_params["years"][0]}–{_params["years"][1]}, April bis Juli. Bei iNaturalist
        zählen nur Meldungen mit höchstens {cd.fmt_int(_params["max_uncertainty_inaturalist_m"])} m
        Ungenauigkeit. Referenz: nur Brutnachweise mit letztem Brutjahr ab
        {_params["min_breeding_year"]}.

        | Quelle | DOI | Lizenz |
        |---|---|---|
        | eBird Observation Dataset (EOD) | [10.15468/aomfnb](https://doi.org/10.15468/aomfnb) | CC BY 4.0 |
        | Observation.org | [10.15468/5nilie](https://doi.org/10.15468/5nilie) | CC BY-NC 4.0 |
        | iNaturalist Research-grade Observations | [10.15468/ab3s5x](https://doi.org/10.15468/ab3s5x) | CC BY-NC 4.0, einzelne Meldungen CC0 oder CC BY |
        | Swiss National Breeding Bird Databank (Vogelwarte Sempach) | [10.15468/jujcgr](https://doi.org/10.15468/jujcgr) | CC BY 4.0 |
        | Arealstatistik Schweiz (BFS) | [bfs.admin.ch](https://www.bfs.admin.ch/bfs/de/home/statistiken/raum-umwelt/erhebungen/area.html) | Quellenangabe, kommerzielle Nutzung nur mit Zustimmung |

        Wegen der CC-BY-NC-Daten ist die App nur für nichtkommerzielle Nutzung gedacht.

        **Grenzen.**

        - Eine Meldung ist kein Brutnachweis: Sie kann einen Durchzügler oder Gast betreffen.
        - Die Referenz stützt sich auch auf ornitho.ch und ist keine unabhängige Erhebung.
        - Die Quote gilt relativ zur Referenz, nicht zur tatsächlichen Verbreitung.
        - Der Aufwand ist ein Ersatzmass (Meldungen und Beobachter, keine Checklisten).
        - Die Referenz liegt nur auf 5 km vor; innerhalb eines Quadrats ist keine Aussage möglich.
        - Die Landnutzung stammt aus den Erhebungen 2013–2020.
        """),
    })
    return


if __name__ == "__main__":
    app.run()