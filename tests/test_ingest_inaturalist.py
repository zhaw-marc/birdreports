"""Tests der iNaturalist-Ingestion ohne Netz (simulierte API)."""

import io
import json
import sys
import urllib.error
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ingest_inaturalist as ing  # noqa: E402


def observation(obs_id, name="Parus major", rank="species", lat=47.37, lon=8.54,
                accuracy=10, observed="2025-05-02", login="someone"):
    return {"id": obs_id, "taxon": {"name": name, "rank": rank}, "location": f"{lat},{lon}",
            "positional_accuracy": accuracy, "observed_on": observed, "license_code": "cc-by",
            "updated_at": f"2025-06-01T00:00:{obs_id % 60:02d}+00:00", "user": {"login": login}}


class FakeApi:
    """Liefert Seiten nach id_above; optional zuerst Fehler."""

    def __init__(self, observations, failures=()):
        self.observations = sorted(observations, key=lambda o: o["id"])
        self.failures = list(failures)
        self.calls = []

    def __call__(self, request, timeout):
        url = request.full_url
        self.calls.append(url)
        if self.failures:
            raise urllib.error.HTTPError(url, self.failures.pop(0), "fail", {}, None)
        params = dict(p.split("=", 1) for p in url.split("?", 1)[1].split("&"))
        above, per_page = int(params["id_above"]), int(params["per_page"])
        page = [o for o in self.observations if o["id"] > above][:per_page]
        return io.BytesIO(json.dumps({"results": page}).encode())


def client(api):
    return ing.Client(opener=api, sleep=lambda s: None, clock=lambda: 0.0)


def test_paging_over_id_above(monkeypatch):
    monkeypatch.setattr(ing, "PER_PAGE", 2)
    api = FakeApi([observation(i) for i in range(1, 6)])
    table = ing.fetch(client(api), "2025-01-01")
    assert list(table.id) == [1, 2, 3, 4, 5]
    assert len(api.calls) == 3


def test_retry_on_429_and_5xx():
    api = FakeApi([observation(1)], failures=[429, 503])
    c = client(api)
    assert len(ing.fetch(c, "2025-01-01")) == 1
    assert c.retries == 2


def test_no_retry_on_client_error():
    api = FakeApi([observation(1)], failures=[400])
    with pytest.raises(urllib.error.HTTPError):
        ing.fetch(client(api), "2025-01-01")


def test_parse_hashes_observer_and_trims_subspecies():
    row = ing.parse(observation(7, name="Motacilla alba yarrellii", rank="subspecies"))
    assert row["species"] == "Motacilla alba"
    assert row["observer_hash"] != "someone" and len(row["observer_hash"]) == 16
    assert ing.parse(observation(8, rank="genus")) is None


def test_upsert_is_idempotent():
    old = pd.DataFrame([ing.parse(observation(i)) for i in (1, 2)])
    newer = pd.DataFrame([ing.parse(observation(2, name="Cyanistes caeruleus")),
                          ing.parse(observation(3))])
    once = ing.upsert(old, newer)
    assert list(once.id) == [1, 2, 3]
    assert once.set_index("id").loc[2, "species"] == "Cyanistes caeruleus"
    assert ing.upsert(once, newer).equals(once)


def test_clean_and_new_species():
    live = pd.DataFrame([ing.parse(observation(1, observed="2025-05-02")),
                         ing.parse(observation(2, observed="2026-04-20")),
                         ing.parse(observation(3, accuracy=9000)),           # zu ungenau
                         ing.parse(observation(4, name="Sylvia atricapilla"))])
    cleaned = ing.clean(live, mapping={})
    assert 3 not in set(cleaned.id)
    cell = int(cleaned.cell_id.iloc[0])
    cell_species = pd.DataFrame({"cell_id": [cell, cell], "species": ["Parus major", "Sylvia atricapilla"],
                                 "reported_inaturalist": [False, True]})
    table = ing.new_species(cleaned, cell_species)
    assert list(table.species) == ["Parus major"]       # Sylvia war 2020-2024 schon gemeldet
    assert table.observations.iloc[0] == 2
    assert table.first_observed.iloc[0] == pd.Timestamp("2025-05-02")
