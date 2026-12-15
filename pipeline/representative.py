"""The most representative random map of each state's U.S. House ensemble, for the national view (user, 2026-12-15).

    .venv/bin/python pipeline/representative.py [<state folder> ...]     (default: every live state)

Same rule as the browser (web/src/districtorder.ts representativePlan): among the random maps whose Democratic seats equal
the random maps' average, rounded (or the nearest count any map has), the one whose districts, sorted by Democratic
two-party share, have the least squared distance to the average at each rank (2024 votes).
Writes <state>/representative_congress.json: {"plan": index in the ensemble, "district": [per precinct]}.
Called by ensemble.py (new or re-scored random maps) and coarse_shapes.py (its zoomed-out shape, index key "random").
"""
import limits  # noqa: F401  (memory cap: first, before anything heavy loads)
import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent


def pick(plans, dem, rep, seats, dem_seats):
    """Index of the most representative plan (plans: plans x precincts)."""
    dem, rep = np.asarray(dem, float), np.asarray(rep, float)
    shares = np.full((len(plans), seats), np.nan)
    for k, a in enumerate(plans):
        d = np.bincount(a, dem, seats + 1)[1:seats + 1]
        t = d + np.bincount(a, rep, seats + 1)[1:seats + 1]
        if (t > 0).all():
            shares[k] = np.sort(d / t)
    ok = ~np.isnan(shares[:, 0])
    if not ok.any():
        return 0
    want = int(np.floor(np.mean(dem_seats) + 0.5))
    off = np.where(ok, np.abs(np.asarray(dem_seats) - want), np.inf)
    dist = ((shares - shares[ok].mean(axis=0)) ** 2).sum(axis=1)
    return int(np.where(off == off.min(), dist, np.inf).argmin())


def write(d):
    """Write the state's file; returns the assignment (None: no random maps on file, or not for these precincts)."""
    d = Path(d)
    f, s = d / "ensemble_congress.bin.gz", d / "ensemble_congress_stats.json"
    if not f.exists() or not s.exists():
        return None
    p, st = json.loads((d / "precincts.json").read_text()), json.loads(s.read_text())
    plans = np.frombuffer(gzip.decompress(f.read_bytes()), np.uint8)
    if plans.size != p["n"] * len(st["dem_seats"]):
        print(f"[{d.name}] representative map not written: the random maps don't match the precincts", flush=True)
        return None
    plans = plans.reshape(-1, p["n"])
    k = pick(plans, p["dem"], p["rep"], st["seats"], st["dem_seats"])
    (d / "representative_congress.json").write_text(
        json.dumps({"plan": k, "district": plans[k].tolist()}, separators=(",", ":")))
    return plans[k]


if __name__ == "__main__":
    dirs = [Path(a) for a in sys.argv[1:]] or sorted(
        f.parent for f in (ROOT / "web/public/data").glob("*/ensemble_congress.bin.gz"))
    for d in dirs:
        ok = write(d) is not None
        print(d.name, json.loads((d / "representative_congress.json").read_text())["plan"] if ok else "none", flush=True)
