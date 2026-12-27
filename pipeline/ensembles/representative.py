"""The 50th percentile random map of each state's U.S. House ensemble, for the national view (user, 2026-12-15).

    .venv/bin/python pipeline/ensembles/representative.py [<state folder> ...]     (default: every live state)

Same order as the browser's percentile slider (web/src/map/districtorder.ts orderPlans): Democratic seats, then the Democratic
seat score (each district the square root of its winning margin over 20 points, at most 1, minus for a Republican
district), then the sum of the districts' Democratic shares (2024 votes).
Writes <state>/representative_congress.json: {"plan": index in the ensemble, "district": [per precinct]}.
Called by ensemble.py (new or re-scored random maps) and coarse_shapes.py (its zoomed-out shape, index key "random").
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import limits  # noqa: F401  (memory cap: first, before anything heavy loads)
import gzip
import json

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def pick(plans, dem, rep, seats, dem_seats):
    """Index of the 50th percentile plan (plans: plans x precincts)."""
    dem, rep = np.asarray(dem, float), np.asarray(rep, float)
    m = np.zeros((len(plans), seats))  # each district's Democratic share - 50% (0: a map with a district without votes)
    for k, a in enumerate(plans):
        d = np.bincount(a, dem, seats + 1)[1:seats + 1]
        t = d + np.bincount(a, rep, seats + 1)[1:seats + 1]
        if (t > 0).all():
            m[k] = np.sort(d / t) - 0.5
    score = (np.sign(m) * np.sqrt(np.minimum(np.abs(m) / 0.1, 1))).sum(axis=1)
    order = np.lexsort((np.round(m.sum(axis=1) * 1e9), np.round(score * 1e9), np.asarray(dem_seats)))
    return int(order[len(order) // 2])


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
