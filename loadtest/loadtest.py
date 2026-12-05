"""Lasttest der App: N gleichzeitige Sitzungen, Zeit bis die App fertig gerechnet hat.

Jede virtuelle Nutzerin öffnet wie der Browser einen Websocket auf /ws mit eigener session_id.
marimo startet dafür einen Kernel und führt das Notebook aus; gemessen wird die Zeit bis zur
Meldung «completed-run» (Seite fertig aufgebaut). Wiederholt in Wellen mit steigender
Nutzerzahl, Ergebnis als JSON.

Aufruf:
  python loadtest/loadtest.py URL [--users 1 5 10 20] [--out loadtest/result.json]
  z. B. python loadtest/loadtest.py http://localhost:8080 --label "1 Replika"

Das ist ein Lasttest der Sitzungserzeugung, der teuersten Operation der App. Klicks in einer
bestehenden Sitzung sind deutlich billiger und werden nicht simuliert.
"""
import argparse
import asyncio
import json
import statistics
import time
import uuid
from pathlib import Path

import websockets


async def one_session(base, timeout):
    url = base.replace("http", "ws", 1).rstrip("/") + f"/ws?session_id=s_{uuid.uuid4().hex[:12]}"
    start = time.perf_counter()
    try:
        async with websockets.connect(url, max_size=None, open_timeout=timeout) as ws:
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), timeout))
                if message.get("op") == "completed-run":
                    return time.perf_counter() - start
    except Exception as error:  # noqa: BLE001 - jeder Fehler zählt als fehlgeschlagene Sitzung
        return error


async def wave(base, users, timeout):
    results = await asyncio.gather(*(one_session(base, timeout) for _ in range(users)))
    times = sorted(r for r in results if isinstance(r, float))
    errors = [repr(r)[:120] for r in results if not isinstance(r, float)]
    summary = {"users": users, "ok": len(times), "failed": len(errors)}
    if times:
        summary |= {"median_s": round(statistics.median(times), 2),
                    "p95_s": round(times[min(len(times) - 1, int(0.95 * len(times)))], 2),
                    "max_s": round(times[-1], 2)}
    if errors:
        summary["errors"] = sorted(set(errors))[:3]
    return summary


async def main():
    parser = argparse.ArgumentParser(description="Lasttest der App")
    parser.add_argument("url")
    parser.add_argument("--users", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--label", default="")
    parser.add_argument("--out", default="loadtest/result.json")
    args = parser.parse_args()
    waves = []
    for users in args.users:
        result = await wave(args.url, users, args.timeout)
        print(result, flush=True)
        waves.append(result)
        await asyncio.sleep(5)   # Sitzungen abbauen lassen
    out = Path(args.out)
    previous = json.loads(out.read_text()) if out.exists() else []
    previous.append({"label": args.label, "url": args.url,
                     "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "waves": waves})
    out.write_text(json.dumps(previous, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
