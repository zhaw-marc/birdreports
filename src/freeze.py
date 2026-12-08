"""Eingefrorener Datenstand 2020-2024: Pruefsummen festhalten und pruefen.

Der Datenstand der Hauptanalyse ist eingefroren. Dieses Skript haelt fest, welche Rohdaten
(Eingaben) und welche Ergebnisse (Ausgaben) dazugehoeren, jeweils mit SHA-256, und prueft
spaeter, ob ein Neuaufbau genau diesen Stand ergibt.

Aufruf aus dem Repository-Wurzelverzeichnis:
  python src/freeze.py write-inputs    # Pruefsummen der Rohdaten in data/ festhalten
  python src/freeze.py write-outputs   # Pruefsummen der eingefrorenen Ergebnisse festhalten
  python src/freeze.py check-inputs    # Rohdaten gegen freeze/inputs.json pruefen
  python src/freeze.py check-outputs   # Ergebnisse gegen freeze/outputs.json pruefen

check-* bricht mit Exit-Code 1 ab, sobald eine Datei fehlt oder abweicht.
"""
import hashlib
import json
import sys
from pathlib import Path

FREEZE_DIR = Path("freeze")
VERSION = "daten-2020-2024-v1"

INPUTS = [
    "data/0024005-260928105237408.csv",
    "data/dwca-soi_aves-v1/occurrence.txt",
    "data/ag-b-00/ag-b-00.03-37-area-current-csv.csv",
    "mappings/taxon_mapping.csv",
]

# Die DuckDB-Datei fehlt absichtlich: Sie ist nicht byte-stabil, ihr Inhalt steckt in den
# Parquet-Dateien.
OUTPUTS = [
    "build_out/platform_clean.parquet",
    "build_out/reference_clean.parquet",
    "build_out/landuse_cells.parquet",
    "build_out/analysis_cells.parquet",
    "build_out/analysis_cells.csv",
    "build_out/cell_platform.parquet",
    "build_out/cell_species.parquet",
    "analysis_out/hypothesis_tests.json",
]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def write(kind, paths):
    missing = [p for p in paths if not Path(p).exists()]
    if missing:
        sys.exit(f"FEHLER: Dateien fehlen: {', '.join(missing)}")
    manifest = {
        "version": VERSION,
        "files": {p: {"bytes": Path(p).stat().st_size, "sha256": sha256(p)} for p in paths},
    }
    if kind == "outputs":
        manifest["parameters"] = json.loads(
            Path("build_out/build_log.json").read_text(encoding="utf-8"))["parameters"]
    FREEZE_DIR.mkdir(exist_ok=True)
    target = FREEZE_DIR / f"{kind}.json"
    target.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{target}: {len(paths)} Dateien festgehalten")


def check(kind):
    manifest = json.loads((FREEZE_DIR / f"{kind}.json").read_text(encoding="utf-8"))
    problems = []
    for path, expected in manifest["files"].items():
        if not Path(path).exists():
            problems.append(f"fehlt: {path}")
        elif sha256(path) != expected["sha256"]:
            problems.append(f"weicht ab: {path}")
        else:
            print(f"  ok  {path}")
    if problems:
        for problem in problems:
            print(f"FEHLER: {problem}", file=sys.stderr)
        sys.exit(1)
    print(f"{kind}: alle {len(manifest['files'])} Dateien entsprechen {manifest['version']}")


def main():
    commands = {"write-inputs": lambda: write("inputs", INPUTS),
                "write-outputs": lambda: write("outputs", OUTPUTS),
                "check-inputs": lambda: check("inputs"),
                "check-outputs": lambda: check("outputs")}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(f"Aufruf: python src/freeze.py {'|'.join(commands)}")
    commands[sys.argv[1]]()


if __name__ == "__main__":
    main()