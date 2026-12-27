"""Carry the site's saved maps onto a trial rebuild's units, writing only into the trial folder.

    .venv/bin/python pipeline/archive/trial_translate.py NY [WA ...]

Reads the served maps (web/public/data/<STATE>/optimized_<chamber>.*) and writes translated copies to
data/trial/<STATE>/ (or MANDER_BUILD_OUT). Nothing live is changed: no archive, submissions or served files.

Each trial unit takes the district of the live unit it came from: the live unit with the same geoid, else the live
precinct it was split from (geoid before "~": populated pieces "~p<k>", enacted-line splits "~<k>"). Each map is then
checked against the trial graph (every district present, contiguous, within the population tolerance); a map that
fails is repaired with as few single-unit moves as possible (optimize.repair_plan). Metrics are recomputed on the
trial units; the settings each map is served for stay as they were (re-selection waits until the rebuild is live).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import os

import networkx as nx
import numpy as np

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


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


_W = {}


def _init(g, seats, tol):
    _W.update(g=g, seats=seats, tol=tol)


def _repair(job):
    from optimize import repair_plan
    k, pl, label = job
    try:
        return repair_plan(pl, _W["g"], _W["seats"], _W["tol"], seed=k, label=label)
    except SystemExit as e:
        return str(e)


def translate(code, trial, ensembles_only=False):
    from metrics import PlanContext, plan_metrics
    from optimize import valid_plans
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
        out, repaired, failed = list(plans), [], []
        bad = [k for k, pl in enumerate(plans) if not valid_plans([pl], edges, pop, seats, tol)]
        # repairs in parallel (one map per process; the graph is sent to each worker once)
        from concurrent.futures import ProcessPoolExecutor
        workers = max(1, min(len(bad), (os.cpu_count() or 2) - 2))
        with ProcessPoolExecutor(workers, initializer=_init, initargs=(g, seats, tol)) as ex:
            for k, res in zip(bad, ex.map(_repair, [(k, plans[k], f"{code} {ch} map {k}") for k in bad])):
                if isinstance(res, str):
                    failed.append(k)
                    print(f"[{code} {ch}] map {k}: could not repair ({res})", flush=True)
                else:
                    out[k] = res
                    repaired.append((k, int((res != plans[k]).sum())))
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


def port_raw(code, trial):
    """The live site's saved maps on the trial units, unrepaired (a district may be in pieces or off balance): starting
    points for the optimizer, which repairs a start before it searches (optimize.run_job). Writes
    <trial>/<STATE>/ported_<chamber>.npz: plans (uint8, maps x units) and tags ("target|margin|county")."""
    web = ROOT / "web/public/data" / code
    old = json.loads((web / "precincts.json").read_text())
    new = json.loads((trial / code / "precincts.json").read_text())
    m = unit_map(old, new)
    for ch in STATES[code]["chambers"]:
        mf = web / f"optimized_{ch}.json"
        if not mf.exists():
            continue
        meta = json.loads(mf.read_text())
        plans = np.frombuffer(gzip.open(web / f"optimized_{ch}.bin.gz").read(), dtype=np.uint8).reshape(-1, old["n"])[:, m]
        # every map: gerrymanders tagged "target|margin|county", the rest by kind ("compact", "proportional_county", ...)
        keep = list(range(len(meta["plans"])))
        tags = [(f"{e['target']}|{e.get('margin', 0)}|{int(bool(e.get('county')))}" if e.get("kind") == "gerrymander"
                 else e.get("kind", "")) for e in meta["plans"]]
        np.savez_compressed(trial / code / f"ported_{ch}.npz", plans=plans[keep], tags=np.array(tags))
        print(f"[{code} {ch}] {len(keep)} saved maps carried over unrepaired (optimizer starts)", flush=True)


if __name__ == "__main__":
    if os.environ.get("PORT_RAW") == "1":
        for code in sys.argv[1:]:
            port_raw(code, Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "data/trial")).resolve())
        raise SystemExit(0)
    trial = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "data/trial")).resolve()
    if trial == (ROOT / "web/public/data").resolve():
        raise SystemExit("refusing to write into the live data folder")
    for code in sys.argv[1:]:
        translate(code, trial, ensembles_only=os.environ.get("ENSEMBLES_ONLY") == "1")
