"""Goal-seeking ("optimized") plans: compact, county-respecting, competitive, proportional, and
gerrymanders for each party with a durability margin, a compactness floor and a county option.

    .venv/bin/python pipeline/optimize.py NC congress          # or senate / house / all
    .venv/bin/python pipeline/optimize.py NC all --quick       # short runs, for testing

Search: RustReCom short bursts with the `mander` objective (a local patch to RustReCom; see
pipeline/rustrecom/README.md). Each run is single-threaded; runs execute in parallel.
These are the best plans the search found, not proven optima.

Writes web/public/data/<STATE>/optimized_<chamber>.bin.gz (plans x precincts, uint8, labels
1..seats) and optimized_<chamber>.json (one entry per plan: kind, parameters, metrics).
"""

import argparse
import gzip
import json
import math
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import networkx as nx
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from ensemble import rustrecom_binary  # noqa: E402
from metrics import PlanContext, metrics_json, plan_metrics  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def graph_dict(p, edges):
    counties = sorted(set(p["county"]))
    cid = {c: i for i, c in enumerate(counties)}
    g = nx.Graph()
    for i in range(p["n"]):
        g.add_node(i, pop=p["pop"][i], dem=p["dem"][i], rep=p["rep"][i], area=p["area"][i],
                   outer=p["outer_len"][i], county=cid[p["county"][i]], start=0)
    for a, b, length in edges:
        g.add_edge(a, b, shared_perim=length)
    return nx.readwrite.json_graph.adjacency_data(g)


def repair_plan(assign, g, seats, tol, seed, label):
    """Bring a plan within population tolerance while changing as little as possible.

    Repeatedly moves single boundary precincts between adjacent districts (keeping both contiguous),
    each move reducing the larger of the two districts' population deviations. Falls back to a
    ReCom move (merge with a neighbor, re-split with a balanced spanning-tree cut) if stuck.
    """
    import random
    from gerrychain import Graph
    from gerrychain.tree import bipartition_tree

    rng = random.Random(seed)
    a = np.array(assign, dtype=np.int64)
    pop = np.array([g.nodes[i]["pop"] for i in range(len(a))], dtype=float)
    ideal = pop.sum() / seats
    # 1. contiguity: each detached fragment of a district joins the neighboring district it touches most
    fragments = 0
    for d in range(1, seats + 1):
        comps = sorted(nx.connected_components(g.subgraph(np.flatnonzero(a == d).tolist())), key=len, reverse=True)
        for comp in comps[1:]:
            touch = [int(a[v]) for u in comp for v in g.neighbors(u) if v not in comp]
            dst = max(set(touch), key=touch.count)
            for u in comp:
                a[u] = dst
            fragments += 1
    P = np.bincount(a, weights=pop, minlength=seats + 1)
    flips = recoms = 0
    tabu = []

    def contiguous_without(d, u):
        rest = [int(v) for v in np.flatnonzero(a == d) if v != u]
        return len(rest) > 0 and nx.is_connected(g.subgraph(rest))

    for _ in range(20_000):
        dev = P[1:] / ideal - 1
        d = int(np.argmax(np.abs(dev))) + 1
        if abs(dev[d - 1]) <= tol:
            break
        best = None  # (resulting max |dev| of the pair, node, from, to)
        members = np.flatnonzero(a == d)
        if dev[d - 1] > 0:  # too big: give away a boundary precinct
            moves = {(int(u), int(a[v])) for u in members for v in g.neighbors(int(u)) if a[v] != d}
            moves = [(u, d, e) for u, e in moves]
        else:  # too small: take a precinct from a neighbor
            moves = {(int(v), int(a[v])) for u in members for v in g.neighbors(int(u)) if a[v] != d}
            moves = [(v, e, d) for v, e in moves]
        # accept the move that most reduces the total squared excess over the tolerance; excess may
        # pass to a neighbor (which then passes it on), so population can diffuse along a chain
        def excess(x):
            return max(0.0, abs(x) - tol) ** 2

        for u, src, dst in moves:
            osrc, odst = P[src] / ideal - 1, P[dst] / ideal - 1
            nsrc, ndst = (P[src] - pop[u]) / ideal - 1, (P[dst] + pop[u]) / ideal - 1
            delta = excess(nsrc) + excess(ndst) - excess(osrc) - excess(odst)
            if u in tabu:
                continue
            if (best is None or delta < best[0]) and contiguous_without(src, u):
                best = (delta, u, src, dst)
        # take the best move even if it is not an improvement (excess then walks outward to a
        # district with room); the tabu list stops recently moved precincts from bouncing back
        if best is not None:
            _, u, src, dst = best
            a[u] = dst
            P[src] -= pop[u]
            P[dst] += pop[u]
            flips += 1
            tabu.append(u)
            if len(tabu) > 60:
                tabu.pop(0)
            continue
        # stuck: ReCom move on the worst district and a neighbor
        nbrs = {int(a[v]) for u in members for v in g.neighbors(int(u))} - {d}
        for other in sorted(nbrs, key=lambda e: dev[d - 1] * dev[e - 1]):
            nodes = [int(u) for u in np.flatnonzero((a == d) | (a == other))]
            try:
                part = bipartition_tree(Graph.from_networkx(g.subgraph(nodes)), "pop", ideal, tol * 0.9,
                                        max_attempts=2000, rng=rng)
            except Exception:
                continue
            for u in nodes:
                a[u] = d if u in part else other
            P = np.bincount(a, weights=pop, minlength=seats + 1)
            recoms += 1
            break
        else:
            raise SystemExit(f"[{label}] could not repair district {d} ({dev[d - 1]:+.2%})")
    dev = P[1:] / ideal - 1
    if np.abs(dev).max() > tol:
        raise SystemExit(f"[{label}] repair did not converge (max deviation {np.abs(dev).max():.2%})")
    changed = int((a != np.asarray(assign)).sum())
    print(f"[{label}] repaired enacted plan: {fragments} detached fragments reattached, {flips} precinct moves, {recoms} ReCom moves, {changed} precincts "
          f"changed (max deviation now {np.abs(dev).max():.2%})", flush=True)
    return a


def validate(plans, g, seats, tol, label):
    """Every plan: all districts present, contiguous, and within population tolerance."""
    pop = np.array([g.nodes[i]["pop"] for i in range(g.number_of_nodes())], dtype=float)
    ideal = pop.sum() / seats
    for k, a in enumerate(plans):
        dev = np.bincount(a, weights=pop, minlength=seats + 1)[1:] / ideal - 1
        if np.abs(dev).max() > tol + 1e-9:
            raise SystemExit(f"[{label}] plan {k}: population deviation {np.abs(dev).max():.2%} > {tol:.0%}")
        for d in range(1, seats + 1):
            nodes = np.flatnonzero(a == d)
            if len(nodes) == 0 or not nx.is_connected(g.subgraph(nodes.tolist())):
                raise SystemExit(f"[{label}] plan {k}: district {d} empty or not contiguous")


def run_chunk(job, gdata, plan, objective, steps, seed, tag):
    """One short-bursts run from `plan`. Returns (best plan, initial score, best score)."""
    tmp = Path(job["tmp"])
    gpath, bpath, spath = (tmp / f"{job['id']}.{tag}.{ext}" for ext in ("graph.json", "best.json", "scores.csv"))
    for node, label in zip(gdata["nodes"], plan):
        node["start"] = int(label)
    gpath.write_text(json.dumps(gdata))
    cmd = [job["binary"], "short-bursts", "--graph-json", str(gpath), "--assignment-col", "start",
           "--pop-col", "pop", "--tol", str(job["tol"]), "--n-steps", str(steps),
           "--burst-length", str(job["burst_length"]), "--rng-seed", str(seed),
           "--n-threads", "1", "--objective", json.dumps(objective),
           "--best-output-file", str(bpath), "--scores-output-file", str(spath),
           "--write-improved-scores-only", "--overwrite-output"]
    if job["region_weight"]:
        cmd += ["--region-weights", json.dumps({"county": job["region_weight"]})]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    best = np.array(json.loads(bpath.read_text()), dtype=np.uint8) + 1
    rows = spath.read_text().strip().splitlines()
    first, last = float(rows[1].split(",")[1]), float(rows[-1].split(",")[1])
    for f in tmp.glob(f"{job['id']}.{tag}.*"):
        f.unlink()
    return best, first, last


def run_job(job):
    """A search job: for each compactness floor in job["levels"] (or once, if None), run chunks of
    short bursts from the current best plan until a chunk improves the score by less than
    `min_improvement` or the step budget is used, then move on to the next (higher) floor starting
    from that plan. Returns (job id, [(floor, plan, score)], steps used)."""
    gdata = graph_dict(job["p"], job["edges"])
    plan = np.asarray(job["start"], dtype=np.uint8)
    results, used_total, chunk_no = [], 0, 0
    levels = job.get("levels") or [None]
    for li, floor in enumerate(levels):
        objective = dict(job["objective"])
        if floor is not None:
            objective["pp_floor"] = floor
        budget = job["max_steps"] if li == 0 else job["level_max_steps"]
        used, score = 0, None
        phases = [(objective, budget)]
        if job.get("polish_steps"):
            # polish: same seat count is guaranteed (seats are the integer part of the score), but the
            # tie-breaker is only the safety of won seats -- no pull toward the next seat, which
            # otherwise leaves a pointless near-50-50 losing district
            phases.append(({**objective, "progress_weight": 0.0, "safety_weight": 0.99}, job["polish_steps"]))
        for obj, cap in phases:
            spent, stale = 0, 0
            while spent < cap:
                n = min(job["chunk_steps"], cap - spent)
                plan, start_score, score = run_chunk(job, gdata, plan, obj, n, job["seed"] + chunk_no, chunk_no)
                spent += n
                chunk_no += 1
                # stop after `patience` consecutive chunks that improve less than min_improvement
                stale = stale + 1 if score - start_score < job["min_improvement"] else 0
                if stale >= job["patience"]:
                    break
            used += spent
        results.append((floor, plan.copy(), score))
        used_total += used
    return job["id"], results, used_total


def run_all(jobs, label):
    t0 = time.time()
    out = {}
    steps = [0]
    with mp.get_context("fork").Pool(os.cpu_count() or 1) as pool:
        for i, (jid, results, used) in enumerate(pool.imap_unordered(run_job, jobs), 1):
            out[jid] = results
            steps[0] += used
            if i % 4 == 0 or i == len(jobs):
                print(f"[{label}] {i}/{len(jobs)} jobs done ({(time.time() - t0) / 60:.1f} min)", flush=True)
    print(f"[{label}] {steps[0]:,} steps in {(time.time() - t0) / 60:.1f} min", flush=True)
    return out


def optimize(code, chamber, quick=False, out_dir=None):
    st = STATES[code]
    cfg = st["optimize"]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = ROOT / "web/public/data" / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    with gzip.open(web / f"ensemble_{chamber}.bin.gz") as f:
        ens = np.frombuffer(f.read(), dtype=np.uint8).reshape(-1, p["n"])
    steps = 4_000 if quick else cfg["steps"][chamber]
    restarts = 2 if quick else cfg["restarts"]
    gerry_restarts = 1 if quick else cfg["gerry_restarts"]
    search = dict(max_steps=steps, chunk_steps=2_000 if quick else cfg["chunk_steps"],
                  level_max_steps=2_000 if quick else cfg["level_max_steps"],
                  min_improvement=cfg["min_improvement"], patience=1 if quick else cfg["patience"])
    polish_steps = 2_000 if quick else cfg["polish_steps"]
    binary = rustrecom_binary()
    dem_share = ctx.dem.sum() / ctx.tp.sum()
    prop_seats = round(dem_share * seats)
    tmp = tempfile.mkdtemp(prefix="mander-opt-")
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    enacted = json.loads((web / "enacted.json").read_text())[chamber]["district"]
    enacted_start = repair_plan(enacted, g, seats, tol, seed=7, label=chamber)
    base = dict(p=p, edges=edges, tol=tol, burst_length=cfg["burst_length"], binary=binary, tmp=tmp, **search)
    county_obj = {"county_col": "county"}
    rw = cfg["county_region_weight"]

    # ---------------- stage 1: base maps
    kinds = {
        "compact": ({"goal": "compact"}, 0),
        "compact_county": ({"goal": "compact", **county_obj, "split_penalty": 1.0}, rw),
        "competitive": ({"goal": "competitive", "band": [0.45, 0.55], "pp_weight": 0.3}, 0),
    }
    jobs = []
    for kind, (obj, region) in kinds.items():
        for r in range(restarts):
            jobs.append({**base, "id": f"{kind}#{r}", "objective": {"objective": "mander", **obj},
                         "region_weight": region, "start": ens[r * 97 % len(ens)], "seed": 1000 * r + 17})
    res = run_all(jobs, f"{chamber}/base")
    best = {}
    for kind in kinds:
        jid = max((j for j in res if j.startswith(kind + "#")), key=lambda j: res[j][0][2])
        best[kind] = res[jid][0][1]

    m_compact = plan_metrics([best["compact"], best["compact_county"]], seats, ctx)
    max_pp_plain, max_pp_county = m_compact["pp_mean"]
    # a county-respecting plan is also a valid unconstrained plan, so the unconstrained
    # floor range and starting plan use whichever compact map is more compact
    max_pp = max(max_pp_plain, max_pp_county)
    compact_start = best["compact"] if max_pp_plain >= max_pp_county else best["compact_county"]
    min_splits = int(m_compact["county_splits"][1])
    split_cap = math.ceil(min_splits * (1 + cfg["county_split_slack"]))
    print(f"[{chamber}] most compact PP {max_pp:.3f}; county-following PP {max_pp_county:.3f} "
          f"with {min_splits} splits (county-mode cap {split_cap})", flush=True)

    # ---------------- stage 2: gerrymanders
    def floors(top):
        lv = [0.0]
        f = cfg["pp_floor_min"]
        while f <= 0.95 * top + 1e-9:
            lv.append(round(f, 4))
            f += cfg["pp_floor_step"]
        return lv

    levels = {False: floors(max_pp), True: floors(max_pp_county)}
    jobs = []
    for target in ("rep", "dem"):
        for margin in cfg["margins"]:
            for county in (False, True):
                obj = {"objective": "mander", "goal": "seats", "target": target, "margin": margin}
                if county:
                    obj.update(county_obj, max_splits=split_cap)
                # one job per starting point (the compact map, the repaired enacted map), each
                # sweeping the compactness floor upward
                starts = [best["compact_county"] if county else compact_start, enacted_start]
                for r in range(gerry_restarts):
                    jobs.append({**base, "id": f"gerry|{target}|{margin}|{int(county)}#{r}", "objective": obj,
                                 "polish_steps": polish_steps,
                                 "levels": levels[county], "region_weight": rw if county else 0,
                                 "start": starts[r % len(starts)], "seed": 5000 + 1000 * len(jobs)})
    # "match seats to the vote": proportional across uniform swings, with a compactness floor at a
    # fraction of the most compact map found (a recommended map should be compact by design)
    pc = cfg["proportional"]
    prop_floor = round(pc["pp_fraction"] * max_pp, 4)
    prop_obj = {"objective": "mander", "goal": "proportional", "swing_range": pc["swing_range"],
                "swing_step": pc["swing_step"], "pp_floor": prop_floor, "pp_weight": pc["pp_weight"]}
    for r in range(restarts):
        jobs.append({**base, "id": f"proportional#{r}", "objective": prop_obj, "region_weight": 0,
                     "start": [compact_start, enacted_start][r % 2], "seed": 9000 + 1000 * r})
    gres = run_all(jobs, f"{chamber}/gerrymanders+proportional")
    jid = max((j for j in gres if j.startswith("proportional#")), key=lambda j: gres[j][0][2])
    best["proportional"] = gres.pop(jid)[0][1]
    for j in [j for j in gres if j.startswith("proportional#")]:
        gres.pop(j)

    # ---------------- collect: for each setting and floor, the best plan feasible at that floor
    all_plans = [plan for results in gres.values() for _, plan, _ in results]
    all_m = plan_metrics(all_plans, seats, ctx)
    entries, plans = [], []

    def add(kind, plan, **params):
        entries.append({"kind": kind, **params})
        plans.append(plan)

    for kind in kinds:
        add(kind, best[kind])
    add("proportional", best["proportional"], target_seats=prop_seats, swing_range=pc["swing_range"],
        pp_floor=prop_floor)
    for target in ("rep", "dem"):
        for margin in cfg["margins"]:
            thr = 0.5 + margin
            for county in (False, True):
                for floor in levels[county]:
                    best_k, best_key = None, None
                    for k, plan in enumerate(all_plans):
                        if all_m["pp_mean"][k] + 1e-9 < floor:
                            continue
                        if county and all_m["county_splits"][k] > split_cap:
                            continue
                        D, V = np.bincount(plan, weights=ctx.dem, minlength=seats + 1)[1:], \
                            np.bincount(plan, weights=ctx.tp, minlength=seats + 1)[1:]
                        t = D / V if target == "dem" else 1 - D / V
                        won = t > thr
                        # most seats; then safest seats (mean of sqrt(margin above the threshold / 10
                        # points), capped at 1, as in the Rust objective); then closest to an extra seat
                        safety = np.sqrt(np.minimum((t[won] - thr) / 0.10, 1)).mean() if won.any() else 0.0
                        key = (int(won.sum()), float(safety), float(t[~won].max()) if (~won).any() else 0.0)
                        if best_key is None or key > best_key:
                            best_k, best_key = k, key
                    add("gerrymander", all_plans[best_k], target=target, margin=margin, county=county,
                        pp_floor=floor, wins=int(best_key[0]))
    plans = np.stack(plans).astype(np.uint8)
    validate(plans, g, seats, tol, chamber)
    m = metrics_json(plan_metrics(plans, seats, ctx))
    for i, e in enumerate(entries):
        e.update({k: v[i] for k, v in m.items()})
    meta = {
        "state": code, "chamber": chamber, "seats": seats, "n_precincts": p["n"], "dtype": "uint8",
        "method": "RustReCom short bursts with the mander objective (best plan found, not a proven optimum)",
        "search": "chunked short bursts with early stopping; gerrymanders sweep the compactness floor upward",
        **search, "burst_length": cfg["burst_length"], "restarts": restarts,
        "gerry_restarts": gerry_restarts, "pp_floor_levels": {"off": levels[False], "county": levels[True]},
        "max_pp": max_pp, "max_pp_county": max_pp_county, "min_county_splits": min_splits,
        "county_split_cap": split_cap, "proportional_target_seats": prop_seats,
        "vote_bound": {  # most seats each party could win at each margin ignoring geography
            t: {str(mg): min(seats, math.floor((share * seats) / (0.5 + mg) + 1e-9)) for mg in cfg["margins"]}
            for t, share in (("dem", dem_share), ("rep", 1 - dem_share))
        },
        "plans": entries,
    }
    out_dir = out_dir or web
    out_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_dir / f"optimized_{chamber}.bin.gz", "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    (out_dir / f"optimized_{chamber}.json").write_text(json.dumps(meta, separators=(",", ":")))
    shutil.rmtree(tmp)
    print(f"[{chamber}] wrote {len(entries)} plans")
    for e in entries[:4]:
        print(f"   {e['kind']:15s} D {e['dem_seats']:3d}  competitive {e['competitive']:3d}  "
              f"PP {e['pp_mean']:.3f}  county splits {e['county_splits']}")
    for t in ("rep", "dem"):
        for mg in cfg["margins"]:
            for county in (False, True):
                row = [e for e in entries if e["kind"] == "gerrymander" and e["target"] == t
                       and e["margin"] == mg and e["county"] == county]
                print(f"   {t} gerrymander, margin {mg}, county {county}: wins by floor " +
                      " ".join(f"{e['pp_floor']:.3f}:{e['wins']}" for e in row))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("chamber", help="chamber key or 'all'")
    ap.add_argument("--quick", action="store_true", help="short runs for testing")
    ap.add_argument("--out", type=Path, default=None, help="output dir (default web/public/data/<STATE>)")
    a = ap.parse_args()
    chambers = list(STATES[a.state]["chambers"]) if a.chamber == "all" else [a.chamber]
    for c in chambers:
        optimize(a.state, c, a.quick, a.out)
