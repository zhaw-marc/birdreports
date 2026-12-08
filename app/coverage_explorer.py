"""Abdeckungs-Explorer: Web-App zur Projektarbeit Teil 2 (Data Engineering HS26, ZHAW).

Die App beantwortet: Kann ich den Plattformdaten in diesem 5-km-Quadrat trauen? 

Die App liest nur fertige Tabellen aus dem Datenordner und rechnet nichts neu. Die Logik der
Aufbereitung steht in coverage_data.py und ist getestet (pytest app/).

Start:   marimo run  app/coverage_explorer.py      (nur lesen, wie im Betrieb)
         marimo edit app/coverage_explorer.py      (zum Weiterentwickeln)

Datenordner: Umgebungsvariable BIRDREPORTS_DATA, sonst build_out/. Benoetigt altair
(siehe requirements.txt).

"""
import marimo

app = marimo.App(width="medium", app_title="Abdeckungs-Explorer",
                 css_file="coverage_explorer.css")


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
    quadrat_plattform = cd.load_cell_platform(_data_dir / "cell_platform.parquet")
    effort_breaks = cd.effort_breaks(quadrat_plattform)
    cell_species = cd.load_cell_species(_data_dir / "cell_species.parquet")
    new_species = cd.load_new_species(_data_dir / "inat_new_species.parquet")
    inat_log = cd.load_optional_json(_data_dir / "inat_log.json")
    build_log = cd.load_build_log(_data_dir / "build_log.json")
    return build_log, cell_species, effort_breaks, inat_log, new_species, quadrat_plattform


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
    # Dropdown statt Radio-Reihe: Die Radio-Reihe bricht nicht um und wuerde auf dem Handy
    # ueber den Rand laufen.
    view = mo.ui.dropdown(options={"Abdeckungsquote": "coverage", "Meldeaufwand": "records",
                                   "Abweichung von der Erwartung": "residual"},
                          value="Abdeckungsquote", label="Karte: ")
    _unique = quadrat_plattform.drop_duplicates("cell_id").sort_values("cell_id")
    quadrat_search = mo.ui.dropdown(
        options={cd.cell_label(r.e_min, r.n_min): int(r.cell_id) for r in _unique.itertuples()},
        label="Quadrat suchen (LV95, Südwest-Ecke): ", searchable=True, on_change=set_cell)
    return platform, quadrat_search, view


@app.cell
def _(cd, mo, platform, quadrat_plattform, quadrat_search, view):
    _n_cells = cd.fmt_int(quadrat_plattform.cell_id.nunique())
    mo.vstack([
        mo.md(f"""
        # Abdeckungs-Explorer

        ### Wie gut bilden Citizen-Science-Plattformen die Brutvogelverbreitung der Schweiz ab?

        Der Abdeckungs-Explorer vergleicht die Brutvogelmeldungen von eBird, iNaturalist und
        Observation.org mit der Schweizerischen Brutvogeldatenbank der Vogelwarte Sempach.
        Untersucht werden {_n_cells} Quadrate mit einer Fläche von jeweils 5 × 5 km.

        ### Was zeigt die Abdeckung?

        Die Abdeckungsquote gibt an, welcher Anteil der bekannten Brutvogelarten eines Quadrats
        während der Brutzeit (April–Juli 2020–2024) auf der jeweiligen Plattform gemeldet wurde.

        **Wichtig: Der Meldeaufwand beeinflusst die Abdeckung.**

        Eine geringe Abdeckung bedeutet nicht zwangsläufig, dass eine Plattform schlecht
        abschneidet. Weniger Beobachtungen können schlicht auf einen geringeren Meldeaufwand
        zurückzuführen sein. Über alle Quadrate und Plattformen besteht eine starke Korrelation
        zwischen Meldeaufwand und Abdeckung (Spearman ρ = 0,93).

        Über die Detailansicht lassen sich die Beobachtungsintensität und die Ergebnisse
        einzelner Quadrate genauer untersuchen.

        ### Wie funktioniert der Explorer?

        1. Plattform und Darstellung wählen
        2. Quadrat auswählen
        3. Ergebnisse erkunden
        """),
        # wrap=True: Auf schmalen Bildschirmen rutschen die Auswahlfelder untereinander
        mo.hstack([platform, view, quadrat_search], justify="start", gap=1.5, wrap=True),
    ], gap=0.6)
    return


@app.cell
def _(alt, cd, get_cell, mo, platform, quadrat_plattform, view):
    # Kartengrösse: True = die Karte passt sich der Bildschirmbreite an (Handy, iPad, Laptop).
    # Zeigt die Karte nur eine leere Fläche oder verzerrte Quadrate, hier auf False setzen:
    # Dann gilt wieder die feste Breite von 720 Pixeln (auf dem Handy seitlich scrollbar).
    _responsive_map = True
    _selected = get_cell()
    _data = quadrat_plattform[quadrat_plattform.platform == platform.value].copy()
    # Gewähltes Quadrat zuletzt zeichnen, damit sein Rahmen nicht verdeckt wird
    _data["selected"] = _data.cell_id == _selected
    _data = _data.sort_values("selected", kind="stable")
    _data["label"] = [cd.cell_label(e, n) for e, n in zip(_data.e_min, _data.n_min)]
    _data["e_max"] = _data.e_min + cd.GRID_SIZE
    _data["n_max"] = _data.n_min + cd.GRID_SIZE
    # Ausdehnung der Quadrate (LV95, in Metern)
    _e0, _e1 = float(_data.e_min.min()), float(_data.e_max.max())
    _n0, _n1 = float(_data.n_min.min()), float(_data.n_max.max())
    _width = 720   # Entwurfsbreite: bei dieser Breite ist die Karte genau so hoch wie unten berechnet
    if _responsive_map:
        # Die Breite folgt dem Bildschirm (width="container"). Damit die 5-km-Quadrate trotzdem
        # quadratisch bleiben, berechnet der Browser den Kartenausschnitt aus der aktuellen Breite
        # und Höhe (Vega-Variablen width und height): gleicher Massstab in x und y, Karte
        # waagrecht zentriert und oben ausgerichtet.
        _pad = cd.GRID_SIZE / 2
        _de, _dn = (_e1 - _e0) + 2 * _pad, (_n1 - _n0) + 2 * _pad
        _ce, _n_top = (_e0 + _e1) / 2, _n1 + _pad
        _half_x = f"max({_de / 2:.1f}, width / max(height, 1) * {_dn / 2:.1f})"
        _two_half_y = f"max({_dn:.1f}, height / max(width, 1) * {_de:.1f})"
        _x_scale = alt.Scale(domain=[{"expr": f"{_ce:.1f} - {_half_x}"},
                                     {"expr": f"{_ce:.1f} + {_half_x}"}], nice=False, zero=False)
        _y_scale = alt.Scale(domain=[{"expr": f"{_n_top:.1f} - {_two_half_y}"},
                                     {"expr": f"{_n_top:.1f}"}], nice=False, zero=False)
        _height = round(_width * _dn / _de)
        # fit-x: Nur die Breite passt sich an. Die Höhe bleibt, wie berechnet, und die Legende
        # kommt darunter dazu.
        _size = {"width": "container", "height": _height,
                 "autosize": {"type": "fit-x", "contains": "padding"}}
        # Legende unten: Rechts nimmt sie auf dem Handy zu viel Breite weg.
        _legend = {"orient": "bottom", "direction": "horizontal"}
    else:
        # Seitenverhältnis wie in der Schweiz, damit die Quadrate quadratisch bleiben
        _x_scale = alt.Scale(zero=False)
        _y_scale = alt.Scale(zero=False)
        _height = round(_width * (_n1 - _n0) / (_e1 - _e0))
        _size = {"width": _width, "height": _height}
        _legend = {}
    if view.value == "coverage":
        _color = alt.Color("coverage:Q", scale=alt.Scale(scheme="viridis", domain=[0, 1]),
                           legend=alt.Legend(title="Abdeckungsquote", format="%", **_legend))
    elif view.value == "records":
        # symlog statt log, weil Quadrate ohne Meldungen (0) vorkommen
        _color = alt.Color("records:Q", scale=alt.Scale(type="symlog", scheme="viridis"),
                           legend=alt.Legend(title="Meldungen", **_legend))
    else:
        # standardisierter Rest aus dem Aufwandsmodell (src/build_serving_tables.py)
        _color = alt.Color("residual:Q",
                           scale=alt.Scale(scheme="redblue", domain=[-4, 4], clamp=True),
                           legend=alt.Legend(title="Abweichung (σ)", **_legend))
    _highlight = alt.when(alt.datum.selected)
    _chart = (
        alt.Chart(_data[["cell_id", "label", "e_min", "e_max", "n_min", "n_max", "coverage",
                         "expected_coverage", "residual", "reference_species", "records",
                         "effort_class", "selected"]])
        .mark_rect()
        .encode(
            x=alt.X("e_min:Q", scale=_x_scale, axis=None),
            x2="e_max",
            y=alt.Y("n_min:Q", scale=_y_scale, axis=None),
            y2="n_max",
            color=_color,
            stroke=_highlight.then(alt.value("#e4002b")).otherwise(alt.value("white")),
            strokeWidth=_highlight.then(alt.value(2.5)).otherwise(alt.value(0.2)),
            tooltip=[alt.Tooltip("label:N", title="Quadrat (LV95)"),
                     alt.Tooltip("coverage:Q", title="Abdeckungsquote", format=".0%"),
                     alt.Tooltip("expected_coverage:Q", title="Erwartet bei diesem Aufwand",
                                 format=".0%"),
                     alt.Tooltip("reference_species:Q", title="Brutvogelarten"),
                     alt.Tooltip("records:Q", title="Meldungen"),
                     alt.Tooltip("effort_class:N", title="Aufwand")],
        )
        .properties(**_size)
    )
    # Die Auswahl macht marimo selbst (chart_selection="point"). Ein eigener
    # alt.selection_point im Chart wuerde das abschalten: mo.ui.altair_chart setzt
    # chart_selection auf False, sobald das Diagramm schon einen Auswahlparameter hat,
    # und dann kommt kein Klick mehr im Python-Code an.
    map_chart = mo.ui.altair_chart(_chart, chart_selection="point", legend_selection=False)
    # Bei fester Breite (Fallback) seitlich scrollbar, statt die ganze Seite zu verbreitern
    _shown = map_chart if _responsive_map else map_chart.style(
        {"max-width": "100%", "overflow-x": "auto"})
    _shown
    return (map_chart,)


@app.cell
def _(map_chart, set_cell):
    # Klick auf ein Quadrat übernimmt es in den gemeinsamen Zustand.
    # marimo 0.25 liefert bei leerer Auswahl eine leere Tabelle. Sicherheitshalber zählt nur
    # eine Auswahl mit genau einem Quadrat (geprüft in app/test_app.py).
    _picked = map_chart.value
    if len(_picked) == 1:
        set_cell(int(_picked.cell_id.iloc[0]))
    return


@app.cell
def _(alt, cd, cell_species, effort_breaks, get_cell, inat_log, mo, new_species, pd, platform,
      quadrat_plattform):
    _cell_id = get_cell()
    mo.stop(_cell_id is None, mo.callout(
        mo.md("Noch kein Quadrat gewählt. Quadrat auf der Karte anklicken oder über die Suche wählen."),
        kind="info"))

    _rows = quadrat_plattform[quadrat_plattform.cell_id == _cell_id].set_index("platform")
    _row = _rows.loc[platform.value]
    _name = cd.PLATFORMS[platform.value]
    _low, _high = effort_breaks[platform.value]

    # --- Layout-Helfer für verschiedene Bildschirmgrössen
    def _grid(*items, min_px=340):
        # Spalten nebeneinander, solange jede mindestens min_px breit sein kann.
        # Auf schmalen Bildschirmen (Handy) stehen sie untereinander.
        _cells = "".join(f'<div style="min-width:0">{_item}</div>' for _item in items)
        return mo.Html(
            '<div style="display:grid; align-items:start; gap:1.5rem; '
            f'grid-template-columns:repeat(auto-fit, minmax(min({min_px}px, 100%), 1fr))">'
            f'{_cells}</div>')

    def _scroll(item):
        # Breite Tabellen scrollen in ihrem Kasten, statt die Seite zu verbreitern.
        return item.style({"max-width": "100%", "overflow-x": "auto"})

    # --- Übersicht: Kennzahlen, Verlaesslichkeit, Plattformvergleich, Landnutzung
    _stats = mo.hstack([
        mo.stat(value=f"{_row.coverage:.0%}", label=f"Abdeckungsquote {_name}",
                caption=f"{cd.fmt_int(_row.hits)} von {cd.fmt_int(_row.reference_species)} Brutvogelarten gemeldet",
                bordered=True),
        mo.stat(value=cd.fmt_int(_row.records), label="Meldungen (April–Juli 2020–2024)",
                caption=f"{cd.fmt_int(_row.observers)} Beobachter, Aufwand: {_row.effort_class}",
                bordered=True),
    ], justify="start", gap=1, wrap=True)

    # Verlässlichkeit: Aufwand und Vergleich mit der Quote, die bei diesem Aufwand zu erwarten ist
    # (binomiales Aufwandsmodell je Plattform, src/build_serving_tables.py)
    _expected = (f"Bei diesem Aufwand wäre eine Quote von rund {_row.expected_coverage:.0%} "
                 f"zu erwarten, gemeldet sind {_row.coverage:.0%}.")
    if _row.effort_class == "keine Meldungen":
        _reliability = mo.callout(mo.md(
            f"**Keine Meldungen.** Von {_name} liegen in diesem Quadrat keine Daten vor. Die Quote "
            f"von 0 % heisst nur, dass niemand gemeldet hat."), kind="warn")
    elif _row.below_expectation:
        _reliability = mo.callout(mo.md(
            f"**Deutlich weniger Arten als erwartet.** {_expected} Das Quadrat liegt "
            f"{abs(_row.residual):.1f} Standardabweichungen unter dem Aufwandsmodell. Hier fehlen "
            f"auf {_name} Arten, obwohl gemeldet wird; den Plattformdaten ist in diesem Quadrat "
            f"besonders wenig zu trauen."), kind="danger")
    elif _row.effort_class == "gering":
        _reliability = mo.callout(mo.md(
            f"**Wenig beobachtet.** {_name} hat hier {cd.fmt_int(_row.records)} Meldungen (Klasse "
            f"«gering»: bis {_low:.0f}). {_expected} Eine tiefe Quote zeigt in diesem Quadrat "
            f"eher fehlenden Aufwand als eine schwache Plattform."), kind="warn")
    else:
        _range = (f"mehr als {_low:.0f} bis {_high:.0f} Meldungen" if _row.effort_class == "mittel"
                  else f"mehr als {_high:.0f} Meldungen")
        _reliability = mo.callout(mo.md(
            f"**Aufwand {_row.effort_class}** ({_range}). {_expected} Die Quote sagt aber nichts "
            f"über die tatsächliche Verbreitung."), kind="neutral")

    _compare = _rows.loc[list(cd.PLATFORMS)].reset_index()
    _compare = pd.DataFrame({
        "Plattform": _compare.platform.map(cd.PLATFORMS),
        "Quote": (_compare.coverage * 100).round(0).astype(int).astype(str) + " %",
        "Erwartet": (_compare.expected_coverage * 100).round(0).astype(int).astype(str) + " %",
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
        .properties(width="container", height=120))

    # Einordnung: Wo liegt das Quadrat unter allen Quadraten (Aufwand gegen Quote)?
    _all = quadrat_plattform[quadrat_plattform.platform == platform.value][
        ["cell_id", "records", "coverage"]].copy()
    _all["Quadrat"] = _all.cell_id == _cell_id
    _all["records_plot"] = _all.records + 1   # +1, damit Quadrate ohne Meldungen auf der Achse liegen
    _base = alt.Chart(_all).encode(
        x=alt.X("records_plot:Q", scale=alt.Scale(type="log"),
                title="Meldungen + 1 (logarithmisch)"),
        y=alt.Y("coverage:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1]),
                title=f"Abdeckungsquote {_name}"))
    _context_chart = (
        _base.transform_filter("!datum.Quadrat").mark_circle(size=12, opacity=0.35, color="#888")
        + _base.transform_filter("datum.Quadrat").mark_point(
            size=160, filled=True, color="#e4002b", stroke="black", strokeWidth=1)
    ).properties(width="container", height=220)

    _overview = mo.vstack([
        _stats, _reliability,
        mo.md("**Plattformen im Vergleich**"), _scroll(mo.ui.table(_compare, selection=None)),
        _grid(
            mo.vstack([mo.md("**Landnutzung (Arealstatistik, 4 Klassen)**"), _land_chart]),
            mo.vstack([mo.md(f"**Einordnung: Aufwand und Quote aller Quadrate ({_name})**"),
                       _context_chart,
                       mo.md("<small>Rot: dieses Quadrat. Liegt es weit unter Quadraten mit "
                             "ähnlich vielen Meldungen, fehlen hier auffallend viele Arten."
                             "</small>")]),
        ),
    ], gap=0.6)

    # --- Arten: gemeldete und fehlende Brutvogelarten
    if cell_species is None:
        _species = mo.callout(mo.md(
            "Die Artenliste folgt, sobald die Pipeline `cell_species.parquet` schreibt "
            "(Transformation Teil 2)."), kind="info")
    else:
        _reported, _missing = cd.species_lists(cell_species, _cell_id, platform.value)
        _columns = {"species": "Art", "last_breeding_year": "Letztes Brutjahr"}
        _reported_columns = {**_columns, f"records_{platform.value}": "Meldungen"}
        _species = mo.vstack([
            mo.md(f"Brutvogelarten mit Nachweis ab {int(cell_species.last_breeding_year.min())} "
                  f"in diesem Quadrat, aufgeteilt nach Meldung auf {_name} in der Brutzeit "
                  f"2020–2024. Wissenschaftliche Namen nach Catalogue of Life."),
            _grid(
                mo.vstack([mo.md(f"**Fehlen auf {_name} ({len(_missing)})**"),
                           _scroll(mo.ui.table(_missing[list(_columns)].rename(columns=_columns),
                                               selection=None, page_size=10))]),
                mo.vstack([mo.md(f"**Gemeldet auf {_name} ({len(_reported)})**"),
                           _scroll(mo.ui.table(_reported[list(_reported_columns)]
                                               .rename(columns=_reported_columns),
                                               selection=None, page_size=10))]),
            ),
        ], gap=0.6)

    # --- Neu seit 2025: eigene Ebene aus der iNaturalist-Ingestion, nicht Teil der Analyse
    if new_species is None:
        _new = mo.callout(mo.md(
            "Folgt mit der iNaturalist-Ingestion (`inat_new_species.parquet`): Arten mit "
            "Brutnachweis, die 2020–2024 auf iNaturalist in diesem Quadrat fehlten und seit "
            "2025 gemeldet wurden. Getrennt von der Analyse ausgewiesen."), kind="info")
    else:
        _new_rows = cd.new_species_in_cell(new_species, _cell_id)
        _new_columns = {"species": "Art", "first_observed": "Erste Meldung",
                        "observations": "Meldungen seit 2025"}
        _new = mo.vstack([
            mo.callout(mo.md(
                "Live-Ebene aus der iNaturalist-API, **nicht** in Quote und Hypothesentests "
                "enthalten. Eine Meldung ist kein Brutnachweis."
                + (f" Stand des Abrufs: {inat_log['started'][:10]}, jüngste Meldung "
                   f"{inat_log['latest_observation']}." if inat_log else "")), kind="neutral"),
            mo.md(f"**Neu auf iNaturalist ({len(_new_rows)})**"),
            _scroll(mo.ui.table(_new_rows[list(_new_columns)].rename(columns=_new_columns),
                                selection=None, page_size=10)),
        ], gap=0.6)

    mo.vstack([
        mo.md(f"## Quadrat {cd.cell_label(_row.e_min, _row.n_min)} (LV95, Südwest-Ecke)"),
        mo.ui.tabs({"Übersicht": _overview, "Arten": _species, "Neu seit 2025": _new}),
    ], gap=0.6)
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
        """).style({"max-width": "100%", "overflow-x": "auto"}),
    })
    return


if __name__ == "__main__":
    app.run()