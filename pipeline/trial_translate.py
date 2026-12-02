"""Carry the site's saved maps onto a trial rebuild's units, writing only into the trial folder.

    .venv/bin/python pipeline/trial_translate.py NY [WA ...]

Reads the served maps (web/public/data/<STATE>/optimized_<chamber>.*) and writes translated copies to
data/trial/<STATE>/ (or MANDER_BUILD_OUT). Nothing live is changed: no archive, submissions or served files.

Each trial unit takes the district of the live unit it came from: the live unit with the same geoid, else the live
precinct it was split from (geoid before "~": populated pieces "~p<k>", enacted-line splits "~<k>"). Each map is then
checked against the trial graph (every district present, contiguous, within the population tolerance); a map that
fails is repaired with as few single-unit moves as possible (optimize.repair_plan). Metrics are recomputed on the
trial units; the settings each map is served for stay as they were (re-selection waits until the rebuild is live).
"""
import gzip
import json
import os
import sys
from pathlib import Path

import networkx as nx
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def unit_map(old, new):
    """new unit -> old unit, by geoid."""
    idx = {g: i for i, g in enumerate(old["geoid"])}
    by_base = {}
    for i, g in enumerate(old["geoid"]):
        b = g.split("~")[0]
        if b not in by_base or old["pop"][i] > old["pop"][by_base[b]]:
            by_base[b] = i  # the precinct itself, or its most populous piece
    m = np.empty(new["n"], dtype=np.int64)
    for i, g in enumerate(new["geoid"]):
        j = idx.get(g)
        if j is None:
            j = idx.get(g.split("~")[0], by_base.get(g.split("~")[0]))
        if j is None:
            raise SystemExit(f"unit {g} has no live unit")
        m[i] = j
    return m


def translate(code, trial, ensembles_only=False):
    from metrics import PlanContext, plan_metrics
    from optimize import repair_plan, valid_plans
    web = ROOT / "web/public/data" / code
    out_dir = trial / code
    old = json.loads((web / "precincts.json").read_text())
    new = json.loads((out_dir / "precincts.json").read_text())
    edges = json.loads((out_dir / "graph.json").read_text())
    m = unit_map(old, new)
    pop = np.asarray(new["pop"], dtype=float)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": new["pop"][i]}) for i in range(new["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    ctx = PlanContext({k: v for k, v in new.items() if k != "state"}, edges)  # (no live water-edge file)
    report = {}
    for ch, c in (() if ensembles_only else STATES[code]["chambers"].items()):
        mf = web / f"optimized_{ch}.json"
        if not mf.exists():
            continue
        seats, tol = c["seats"], c["pop_tolerance"]
        meta = json.loads(mf.read_text())
        plans = np.frombuffer(gzip.open(web / f"optimized_{ch}.bin.gz").read(), dtype=np.uint8)
        plans = plans.reshape(-1, old["n"])[:, m].astype(np.int64)
        out, repaired, failed = [], [], []
        for k, pl in enumerate(plans):
            if valid_plans([pl], edges, pop, seats, tol):
                out.append(pl)
                continue
            try:
                fixed = repair_plan(pl, g, seats, tol, seed=k, label=f"{code} {ch} map {k}")
                moved = int((fixed != pl).sum())
                out.append(fixed)
                repaired.append((k, moved))
            except SystemExit as e:
                out.append(pl)
                failed.append(k)
                print(f"[{code} {ch}] map {k}: could not repair ({e})")
        arr = np.stack(out)
        still_bad = [k for k, pl in enumerate(arr) if not valid_plans([pl], edges, pop, seats, tol)]
        mets = plan_metrics(arr, seats, ctx)
        changed = {}
        for k, e in enumerate(meta["plans"]):
            for key, v in mets.items():
                if key in e:
                    nv = int(v[k]) if key in ("dem_seats", "competitive", "county_splits") else round(float(v[k]), 5)
                    if key in ("dem_seats",) and nv != e[key]:
                        changed[k] = (e[key], nv)
                    e[key] = nv
            if k in still_bad:
                e["trial_invalid"] = True
        meta["n_precincts"] = new["n"]
        meta["translated_from_live"] = True
        (out_dir / f"optimized_{ch}.json").write_text(json.dumps(meta))
        with gzip.open(out_dir / f"optimized_{ch}.bin.gz", "wb", compresslevel=9) as f:
            f.write(arr.astype(np.uint8).tobytes())
        report[ch] = {"maps": len(arr), "valid_as_is": len(arr) - len(repaired) - len(failed),
                      "repaired": len(repaired), "units_moved_max": max((x for _, x in repaired), default=0),
                      "invalid_after": still_bad, "dem_seats_changed": {str(k): v for k, v in changed.items()}}
        print(f"[{code} {ch}] {report[ch]}", flush=True)
    # random maps (ensembles): carried over the same way, unrepaired (a handful of plans may lose a split-off piece's
    # contiguity -- they serve as a baseline: the compactness scale's 0% and the site's comparisons); per-plan stats
    # recomputed on the trial units
    from metrics import metrics_json
    for ch, c in STATES[code]["chambers"].items():
        ef = web / f"ensemble_{ch}.bin.gz"
        if not ef.exists():
            continue
        stats = json.loads((web / f"ensemble_{ch}_stats.json").read_text())
        plans = np.frombuffer(gzip.open(ef).read(), dtype=np.uint8).reshape(-1, old["n"])[:, m]
        mets = metrics_json(plan_metrics(plans.astype(np.int64), c["seats"], ctx))
        stats.update(mets, n_precincts=new["n"], translated_from_live=True)
        with gzip.open(out_dir / f"ensemble_{ch}.bin.gz", "wb", compresslevel=9) as f:
            f.write(np.ascontiguousarray(plans).tobytes())
        (out_dir / f"ensemble_{ch}_stats.json").write_text(json.dumps(stats, separators=(",", ":")))
        report[f"ensemble_{ch}"] = {"plans": len(plans)}
        print(f"[{code} {ch}] {len(plans)} random maps carried over", flush=True)
    rp = out_dir / "translate_report.json"
    if ensembles_only and rp.exists():
        report = {**json.loads(rp.read_text()), **report}
    rp.write_text(json.dumps(report, indent=1))
    return report


if __name__ == "__main__":
    trial = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "data/trial")).resolve()
    if trial == (ROOT / "web/public/data").resolve():
        raise SystemExit("refusing to write into the live data folder")
    for code in sys.argv[1:]:
        translate(code, trial, ensembles_only=os.environ.get("ENSEMBLES_ONLY") == "1")
