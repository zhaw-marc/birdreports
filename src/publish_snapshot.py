"""Betrieb Teil 2: geprüfte Serving-Tabellen als versionierten Snapshot freigeben.

Kopiert die Dateien, die die App liest, nach snapshots/<Zeitstempel>/, schreibt dazu ein
Manifest mit SHA-256-Prüfsummen und schaltet erst danach den Zeiger snapshots/current um.
Das Umschalten ist atomar (neuer Symlink, dann os.replace): Eine laufende App sieht entweder den
alten oder den neuen Stand, nie einen halben. run_all.sh ruft das Skript erst auf, wenn
Datenprüfungen und Tests bestanden sind; schlägt vorher etwas fehl, bleibt der alte Stand aktiv.

Ändert sich nichts gegenüber dem aktiven Snapshot (gleiche Prüfsummen), wird kein neuer angelegt.
Behalten werden die letzten KEEP Snapshots.

Aufruf:
  python src/publish_snapshot.py [BUILD_DIR] [SNAPSHOT_DIR]   (Standard: build_out snapshots)

Die App nutzt den Snapshot über BIRDREPORTS_DATA=snapshots/current (siehe docker-compose.yml).
"""
import argparse
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

FILES = ["cell_platform.parquet", "cell_species.parquet", "build_log.json", "serving_log.json"]
OPTIONAL = ["inat_new_species.parquet", "inat_log.json"]
KEEP = 5


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(build_dir, snapshot_dir, now=None):
    """Neuen Snapshot anlegen und current umschalten; gibt den aktiven Ordner zurück."""
    build_dir, snapshot_dir = Path(build_dir), Path(snapshot_dir)
    names = FILES + [f for f in OPTIONAL if (build_dir / f).exists()]
    missing = [f for f in FILES if not (build_dir / f).exists()]
    if missing:
        raise FileNotFoundError(f"fehlt in {build_dir}: {', '.join(missing)}")
    checksums = {name: sha256(build_dir / name) for name in names}

    current = snapshot_dir / "current"
    if current.exists():
        manifest = json.loads((current / "manifest.json").read_text(encoding="utf-8"))
        if manifest["files"] == checksums:
            print(f"Unverändert, aktiv bleibt {current.resolve().name}")
            return current.resolve()

    version = time.strftime("%Y%m%dT%H%M%S", time.localtime(now))
    target = snapshot_dir / version
    target.mkdir(parents=True)
    for name in names:
        shutil.copy2(build_dir / name, target / name)
    (target / "manifest.json").write_text(json.dumps(
        {"version": version, "source": str(build_dir), "files": checksums},
        indent=1, ensure_ascii=False))

    tmp = snapshot_dir / "current.tmp"
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(version, target_is_directory=True)
    os.replace(tmp, current)
    print(f"Freigegeben: {target} -> {current}")

    versions = sorted(p for p in snapshot_dir.iterdir() if p.is_dir() and not p.is_symlink())
    for old in versions[:-KEEP]:
        shutil.rmtree(old)
    return target


def main():
    parser = argparse.ArgumentParser(description="Serving-Tabellen als Snapshot freigeben")
    parser.add_argument("build_dir", nargs="?", default="build_out")
    parser.add_argument("snapshot_dir", nargs="?", default="snapshots")
    args = parser.parse_args()
    publish(args.build_dir, args.snapshot_dir)


if __name__ == "__main__":
    main()
