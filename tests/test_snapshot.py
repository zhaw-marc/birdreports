"""Tests der Snapshot-Freigabe (src/publish_snapshot.py)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import publish_snapshot as ps  # noqa: E402


@pytest.fixture
def build(tmp_path):
    build = tmp_path / "build"
    build.mkdir()
    for name in ps.FILES:
        (build / name).write_text(f"v1 {name}")
    return build


def test_publish_switches_current(build, tmp_path):
    snaps = tmp_path / "snapshots"
    first = ps.publish(build, snaps, now=1_800_000_000)
    assert (snaps / "current").resolve() == first.resolve()
    manifest = json.loads((snaps / "current" / "manifest.json").read_text())
    assert set(manifest["files"]) == set(ps.FILES)

    # unveraendert: kein neuer Snapshot
    assert ps.publish(build, snaps, now=1_800_000_100).resolve() == first.resolve()

    (build / "cell_platform.parquet").write_text("v2")
    second = ps.publish(build, snaps, now=1_800_000_200)
    assert second != first
    assert (snaps / "current" / "cell_platform.parquet").read_text() == "v2"
    assert (first / "cell_platform.parquet").read_text().startswith("v1")  # alter Stand bleibt


def test_missing_file_keeps_old_snapshot(build, tmp_path):
    snaps = tmp_path / "snapshots"
    first = ps.publish(build, snaps, now=1_800_000_000)
    (build / "cell_species.parquet").unlink()
    with pytest.raises(FileNotFoundError):
        ps.publish(build, snaps, now=1_800_000_100)
    assert (snaps / "current").resolve() == first.resolve()


def test_keeps_last_versions(build, tmp_path):
    snaps = tmp_path / "snapshots"
    for i in range(ps.KEEP + 2):
        (build / "cell_platform.parquet").write_text(f"v{i}")
        ps.publish(build, snaps, now=1_800_000_000 + i)
    versions = [p for p in snaps.iterdir() if p.is_dir() and not p.is_symlink()]
    assert len(versions) == ps.KEEP
