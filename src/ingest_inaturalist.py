"""Ingestion Teil 2: Live-Ebene aus der iNaturalist-API (getrennt von der Analyse 2020-2024).

Holt Vogelmeldungen in Forschungsqualität aus der Schweiz in der Brutzeit (April bis Juli) seit
2025 und leitet daraus inat_new_species.parquet für die App ab: Arten mit Brutnachweis in einem
Quadrat der Hauptanalyse, die iNaturalist dort 2020-2024 nicht gemeldet hatte und die seit 2025
gemeldet wurden. Die eingefrorene Analyse und die Hypothesentests bleiben unberührt.

Betrieb (Vorschlag Serving, Abschnitt «Robuster Betrieb»):
  inkrementell  Standard. Nur Meldungen, die seit dem letzten Lauf geändert wurden
                (updated_since), Upsert über die Beobachtungs-ID. Ein doppelter oder
                abgebrochener Lauf richtet keinen Schaden an.
  --full        Vollabgleich: alles neu laden und den Bestand ersetzen. Fängt gelöschte oder
                umbestimmte Meldungen auf; periodisch laufen lassen.
  Drosselung    höchstens eine Anfrage pro Sekunde (iNaturalist bittet um <= 60 pro Minute),
                bei 429 und 5xx Wiederholung mit wachsendem Abstand. Schlägt der Abruf ganz
                fehl, bleibt der bisherige Bestand und damit der letzte Stand der App erhalten.

Bereinigung wie in Teil 1 für iNaturalist: Ungenauigkeit höchstens 2'500 m (fehlende Angabe
bleibt), LV95-Raster, Artnamen über mappings/taxon_mapping.csv, Unterarten auf die Art
gekürzt, Beobachterkennung gehasht (gleicher Salt wie build_analysis_table.py).

Ausgaben:
  ingest_out/inat_live.parquet      Bestand der Live-Meldungen (nicht versioniert)
  build_out/inat_new_species.parquet  Tabelle der App (cell_id, species, first_observed,
                                      observations)
  build_out/inat_log.json           Protokoll des letzten Laufs (Modus, Dauer, Anfragen, Stand)

Aufruf:
  python src/ingest_inaturalist.py [--full] [--since 2025-01-01] [--max-pages N]

Quellen:
  iNaturalist API v1, https://api.inaturalist.org/v1/docs/ (Endpunkt /observations,
    Parameter updated_since, id_above, order_by=id)
  iNaturalist API Recommended Practices, https://www.inaturalist.org/pages/api+recommended+practices
    (höchstens 100, besser 60 Anfragen pro Minute)
"""
import argparse
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer

API = "https://api.inaturalist.org/v1/observations"
USER_AGENT = "birdreports/1.0 (Studienprojekt Data Engineering)"
PLACE_SWITZERLAND = 7236
TAXON_AVES = 3
BREEDING_MONTHS = (4, 7)
MAX_UNCERTAINTY = 2500
GRID_SIZE = 5000
BBOX = (2485000, 2834000, 1075000, 1296000)
SALT = b"birdreports-hs26"
PER_PAGE = 200
MIN_INTERVAL = 1.0      # Sekunden zwischen zwei Anfragen
RETRIES = 5
TO_LV95 = Transformer.from_crs("EPSG:4326", "EPSG:2056", always_xy=True)
COLUMNS = ["id", "species", "observed_on", "lat", "lon", "uncertainty_m", "license",
           "updated_at", "observer_hash"]


class Client:
    """HTTP-Client mit Drosselung und Wiederholung bei 429/5xx (exponentieller Abstand)."""

    def __init__(self, opener=urllib.request.urlopen, sleep=time.sleep, clock=time.monotonic):
        self.opener, self.sleep, self.clock = opener, sleep, clock
        self.last = None
        self.requests = 0
        self.retries = 0

    def get(self, params):
        url = f"{API}?{urllib.parse.urlencode(params)}"
        for attempt in range(RETRIES + 1):
            if self.last is not None:
                wait = MIN_INTERVAL - (self.clock() - self.last)
                if wait > 0:
                    self.sleep(wait)
            self.last = self.clock()
            self.requests += 1
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with self.opener(request, timeout=60) as response:
                    return json.loads(response.read())
            except urllib.error.HTTPError as error:
                if error.code != 429 and error.code < 500 or attempt == RETRIES:
                    raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == RETRIES:
                    raise
            self.retries += 1
            self.sleep(2 ** attempt * 5)     # 5, 10, 20, 40, 80 Sekunden
        raise RuntimeError("unerreichbar")


def hash_observer(login):
    if not login:
        return None
    return hashlib.sha256(SALT + login.encode("utf-8")).hexdigest()[:16]


def parse(result):
    """Eine API-Meldung in eine Zeile übersetzen (None, wenn ohne Art oder Koordinate)."""
    taxon = result.get("taxon") or {}
    if taxon.get("rank") not in ("species", "subspecies") or not result.get("location"):
        return None
    lat, lon = (float(v) for v in result["location"].split(","))
    return {"id": int(result["id"]), "species": " ".join(taxon["name"].split()[:2]),
            "observed_on": result.get("observed_on"), "lat": lat, "lon": lon,
            "uncertainty_m": result.get("positional_accuracy"),
            "license": result.get("license_code"), "updated_at": result.get("updated_at"),
            "observer_hash": hash_observer((result.get("user") or {}).get("login"))}


def fetch(client, since, updated_since=None, max_pages=None):
    """Alle passenden Meldungen, seitenweise über id_above (stabil, ohne Seitenlimit)."""
    params = {"taxon_id": TAXON_AVES, "place_id": PLACE_SWITZERLAND,
              "quality_grade": "research", "d1": since, "geo": "true",
              "month": ",".join(str(m) for m in range(BREEDING_MONTHS[0], BREEDING_MONTHS[1] + 1)),
              "order_by": "id", "order": "asc", "per_page": PER_PAGE, "id_above": 0}
    if updated_since:
        params["updated_since"] = updated_since
    rows, pages = [], 0
    while True:
        results = client.get(params)["results"]
        pages += 1
        rows += [row for row in map(parse, results) if row]
        print(f"Seite {pages}: {len(rows)} Meldungen, {client.requests} Anfragen", flush=True)
        if len(results) < PER_PAGE or (max_pages and pages >= max_pages):
            break
        params["id_above"] = results[-1]["id"]
    return pd.DataFrame(rows, columns=COLUMNS)


def upsert(existing, fresh):
    """Neue Fassung je Beobachtungs-ID gewinnt; doppelte Läufe ändern nichts."""
    combined = pd.concat([existing, fresh], ignore_index=True)
    return (combined.drop_duplicates("id", keep="last").sort_values("id")
            .reset_index(drop=True))


def clean(live, mapping):
    """Bereinigung wie Teil 1: Ungenauigkeit, Bbox, Raster, Artnamen."""
    live = live[~(live.uncertainty_m > MAX_UNCERTAINTY)].copy()
    east, north = TO_LV95.transform(live.lon.to_numpy(float), live.lat.to_numpy(float))
    inside = ((east >= BBOX[0]) & (east <= BBOX[1]) & (north >= BBOX[2]) & (north <= BBOX[3]))
    live = live[inside].copy()
    live["cell_id"] = ((np.floor(east[inside] / GRID_SIZE) * 1000
                        + np.floor(north[inside] / GRID_SIZE)).astype("int64"))
    live["species"] = live.species.map(lambda s: mapping.get(s, s))
    return live


def new_species(live, cell_species):
    """Referenzpaare ohne iNaturalist-Meldung 2020-2024, die seit 2025 gemeldet wurden."""
    gaps = cell_species.loc[~cell_species.reported_inaturalist, ["cell_id", "species"]]
    hits = live.merge(gaps, on=["cell_id", "species"])
    table = (hits.groupby(["cell_id", "species"])
             .agg(first_observed=("observed_on", "min"), observations=("id", "size"))
             .reset_index())
    table["first_observed"] = pd.to_datetime(table.first_observed)
    return table.sort_values(["cell_id", "species"]).reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description="iNaturalist-Live-Ebene")
    parser.add_argument("--full", action="store_true", help="Vollabgleich statt inkrementell")
    parser.add_argument("--since", default="2025-01-01", help="frühestes Beobachtungsdatum")
    parser.add_argument("--max-pages", type=int, default=None, help="nur zum Testen")
    parser.add_argument("--build-dir", default="build_out")
    parser.add_argument("--store", default="ingest_out/inat_live.parquet")
    args = parser.parse_args()
    build_dir, store = Path(args.build_dir), Path(args.store)
    log_path = build_dir / "inat_log.json"
    previous = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}

    incremental = store.exists() and not args.full and "max_updated_at" in previous
    started, t0 = time.strftime("%Y-%m-%dT%H:%M:%S%z"), time.perf_counter()
    client = Client()
    fresh = fetch(client, args.since, previous["max_updated_at"] if incremental else None,
                  args.max_pages)
    live = upsert(pd.read_parquet(store), fresh) if incremental else fresh
    fetch_seconds = time.perf_counter() - t0

    mapping_table = pd.read_csv("mappings/taxon_mapping.csv")
    mapping = {a: b for a, b in zip(mapping_table.vogelwarte_name, mapping_table.col_name)
               if isinstance(b, str) and b}
    cleaned = clean(live, mapping)
    table = new_species(cleaned, pd.read_parquet(build_dir / "cell_species.parquet"))

    store.parent.mkdir(parents=True, exist_ok=True)
    tmp = store.with_suffix(".tmp")
    live.to_parquet(tmp, index=False)
    tmp.replace(store)                       # erst nach Erfolg den Bestand ersetzen
    table.to_parquet(build_dir / "inat_new_species.parquet", index=False)
    log = {"started": started, "mode": "incremental" if incremental else "full",
           "since": args.since, "requests": client.requests, "retries": client.retries,
           "fetched": len(fresh), "stored": len(live), "after_cleaning": len(cleaned),
           "new_pairs": len(table), "cells_with_new_species": int(table.cell_id.nunique()),
           "max_updated_at": live.updated_at.max() if len(live) else previous.get("max_updated_at"),
           "latest_observation": live.observed_on.max() if len(live) else None,
           "fetch_seconds": round(fetch_seconds, 1),
           "total_seconds": round(time.perf_counter() - t0, 1)}
    log_path.write_text(json.dumps(log, indent=1, ensure_ascii=False))
    print(json.dumps(log, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
