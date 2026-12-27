"""Goal-seeking ("optimized") plans: compact, county-respecting, competitive, proportional, and
gerrymanders for each party with a durability margin, a compactness floor and a county option.

    .venv/bin/python pipeline/optimize/optimize.py NC congress          # or senate / house / all
    .venv/bin/python pipeline/optimize/optimize.py NC all --quick       # short runs, for testing

Search: RustReCom short bursts with the `mander` objective (a local patch to RustReCom; see
pipeline/optimize/rustrecom/README.md). Each run is single-threaded; runs execute in parallel.
These are the best plans the search found, not proven optima.

Writes web/public/data/<STATE>/optimized_<chamber>.bin.gz (plans x precincts, uint8, labels
1..seats) and optimized_<chamber>.json (one entry per plan: kind, parameters, metrics).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import argparse
import gzip
import json
import math
import multiprocessing as mp
import os
import shutil
import subprocess
import tempfile
import time

import networkx as nx
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from ensemble import rustrecom_binary  # noqa: E402
from metrics import (EXPECTED_SPREAD, PlanContext, absolute_tidy, gerry_key, tidy_terms, seat_bound, reach_bound, expected_count, hard_wins, shown_wins, metrics_json, plan_difference, plan_metrics,  # noqa: E402
                     compactness, polsby_popper, relabel_like, tidy_from_meta, water_crossings, water_edge_mask)
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
import limits  # noqa: E402
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)



def split_limit(min_splits, cfg, seats):
    """County-mode split limit: the fewest splits found plus 25% (rounded up) or 2 extra splits, whichever is more
    (user, 2026-12-22: states with few splits had no room -- 0 splits left a limit of 0; each extra split frees a whole
    boundary, so a fixed minimum rather than one growing with the number of districts). `seats` is unused."""
    return min_splits + max(math.ceil(min_splits * cfg["county_split_slack"] - 1e-9), cfg["county_split_min_extra"])

def margins_for(cfg, seats):
    """Durability margins to optimize for: fewer settings for maps with few districts."""
    sm = cfg.get("small_margins")
    return sm["margins"] if sm and seats <= sm["max_seats"] else cfg["margins"]


def has_water(cfg, p, edges):
    """Does the state's graph have enough water/synthetic links for the water-crossing term to matter?"""
    links = sum(1 for e in edges if e[2] == 0) + int(water_edge_mask(p, len(edges)).sum())
    return links >= cfg.get("water_min_links", 0)


def coarsen(p, edges, water, seats, tol, per_district):
    """Merge neighboring precincts (over land, within a county) into about per_district x seats units, each
    with population <= tol x ideal, smallest merges first. Returns (coarse precincts dict, coarse edges,
    coarse water mask, fine -> coarse index). Compactness is exact for plans made of whole units: unit
    perimeters and shared boundaries are sums of the precincts'."""
    import heapq
    n = p["n"]
    pop = np.asarray(p["pop"], float)
    cap = tol * pop.sum() / seats
    target = per_district * seats
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    upop = pop.copy()
    nbr = [dict() for _ in range(n)]  # cluster root -> {neighbor root: shared land length}
    for k, (a, b, ln) in enumerate(edges):
        if ln > 0 and not water[k] and p["county"][a] == p["county"][b]:
            nbr[a][b] = nbr[a].get(b, 0.0) + ln
            nbr[b][a] = nbr[b].get(a, 0.0) + ln
    heap = [(upop[a] + upop[b], -ln, a, b) for a in range(n) for b, ln in nbr[a].items() if a < b]
    heapq.heapify(heap)
    units = n
    while heap and units > target:
        tot, _, a, b = heapq.heappop(heap)
        if find(a) != a or find(b) != b or b not in nbr[a] or upop[a] + upop[b] != tot:
            continue  # stale entry
        if tot > cap:
            continue
        # merge b into a
        parent[b] = a
        upop[a] = tot
        for c, ln in nbr[b].items():
            if c == a:
                continue
            nbr[a][c] = nbr[a].get(c, 0.0) + ln
            nbr[c].pop(b, None)
            nbr[c][a] = nbr[a][c]
        nbr[a].pop(b, None)
        nbr[b] = {}
        units -= 1
        for c, ln in nbr[a].items():
            if upop[a] + upop[c] <= cap:
                heapq.heappush(heap, (upop[a] + upop[c], -ln, min(a, c), max(a, c)))
    roots = sorted({find(i) for i in range(n)})
    rid = {r: k for k, r in enumerate(roots)}
    f2c = np.array([rid[find(i)] for i in range(n)], dtype=np.int64)
    m = len(roots)
    agg = lambda key: np.bincount(f2c, weights=np.asarray(p[key], float), minlength=m).tolist()  # noqa: E731
    county = [""] * m
    for i in range(n):
        county[f2c[i]] = p["county"][i]
    cp = {"n": m, "pop": agg("pop"), "dem": agg("dem"), "rep": agg("rep"), "area": agg("area"),
          "outer_len": agg("outer_len"), "county": county}
    shared, land = {}, {}
    for k, (a, b, ln) in enumerate(edges):
        x, y = int(f2c[a]), int(f2c[b])
        if x == y:
            continue
        key = (min(x, y), max(x, y))
        shared[key] = shared.get(key, 0.0) + ln
        land[key] = land.get(key, False) or (ln > 0 and not water[k])
    keys = sorted(shared)
    cedges = [[a, b, shared[(a, b)]] for a, b in keys]
    cwater = np.array([not land[k] and shared[k] > 0 for k in keys], dtype=bool)
    return cp, cedges, cwater, f2c


def graph_dict(p, edges, water=None, skip=()):
    """skip: indices of blocked links (piece_land_edges.json) the search may not use, as in the random maps."""
    water = water_edge_mask(p, len(edges)) if water is None else water
    skip = set(skip)
    counties = sorted(set(p["county"]))
    cid = {c: i for i, c in enumerate(counties)}
    g = nx.Graph()
    for i in range(p["n"]):
        g.add_node(i, pop=p["pop"][i], dem=p["dem"][i], rep=p["rep"][i], area=p["area"][i],
                   outer=p["outer_len"][i], county=cid[p["county"][i]], landmass=0, start=0)
        # (one landmass for all: the engine counts every land piece of a district beyond its first -- parts joined
        # only across a river count; an island costs the same in every plan, so it doesn't change the choice)
    for name, col in p.get("grp", {}).items():  # (minority searches: each group's voting-age population)
        for i in range(p["n"]):
            g.nodes[i][name] = col[i]
    for k, (a, b, length) in enumerate(edges):
        if k not in skip:
            g.add_edge(a, b, shared_perim=length, water=float(water[k]))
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


def kick(job, gpath, plan, steps, seed):
    """Basin hopping: `steps` unscored ReCom moves from `plan` (a random nudge out of a local optimum)."""
    g = json.loads(gpath.read_text())
    for node, label in zip(g["nodes"], plan):
        node["start"] = int(label)
    tmp = Path(job["tmp"])
    kpath, opath = tmp / f"{job['id']}.kick.json", tmp / f"{job['id']}.kick.txt"
    kpath.write_text(json.dumps(g))
    pops = [nd["pop"] for nd in g["nodes"]]
    cmd = [job["binary"], "chain", "--graph-json", str(kpath), "--assignment-col", "start", "--pop-col", "pop",
           "--target-pop", str(round(sum(pops) / job["seats"])), "--tol", str(job["tol"]),
           "--n-steps", str(steps + 1), "--rng-seed", str(seed), "--variant", "district-pairs-mst",
           "--n-threads", "1", "--batch-size", "1", "--writer", "assignments", "--sample-interval", str(steps),
           "-o", str(opath), "--overwrite-output"]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    last = opath.read_text().strip().splitlines()[-1]
    kpath.unlink()
    opath.unlink()
    return np.array(json.loads(last.split(",", 1)[1]), dtype=np.uint8) + 1


def max_deviation(plan, pops, seats):
    dp = np.bincount(np.asarray(plan, dtype=np.int64), weights=pops, minlength=seats + 1)[1:]
    ideal = pops.sum() / seats
    return float(np.abs(dp / ideal - 1).max())


def run_chunk(job, gpath, plan, objective, steps, seed, tag, tol=None):
    """One short-bursts run from `plan` on the job's graph file. Returns (best plan, initial score,
    best score). The graph file is written once per job; each chunk passes only its starting plan."""
    tmp = Path(job["tmp"])
    spath0, bpath, spath = (tmp / f"{job['id']}.{tag}.{ext}" for ext in ("start.json", "best.json", "scores.csv"))
    spath0.write_text(json.dumps([int(x) for x in plan]))
    cmd = [job["binary"], "short-bursts", "--graph-json", str(gpath), "--assignment-col", "start",
           "--start-file", str(spath0),
           "--pop-col", "pop", "--tol", str(tol or job["tol"]), "--n-steps", str(steps),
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


def _min_gain(job, start_score):
    """The smallest chunk gain that counts as progress: job["min_improvement"], or with job["min_improvement_rel"] that
    share of the score (base maps, 2026-12-04: 0.1% -- an absolute 0.001 stopped compact searches far too early, a
    compactness around 0.2 gains under 0.001 per chunk while still climbing)."""
    rel = job.get("min_improvement_rel")
    if rel and start_score is not None:
        return rel * max(abs(start_score), 1e-9)
    return job["min_improvement"]


def run_job(job):
    """A search job: for each compactness floor in job["levels"] (or once, if None), run chunks of
    short bursts from the current best plan until a chunk improves the score by less than
    `min_improvement` or the step budget is used, then move on to the next (higher) floor starting
    from that plan. Returns (job id, [(floor, plan, score)], steps used)."""
    coarse = job.get("coarse")
    if coarse:
        # search on merged precincts: map the start to units (each unit takes the district holding most of its
        # residents), repair population balance, and expand every result back to precincts
        f2c = coarse["f2c"]
        start = np.asarray(job["start"], dtype=np.int64)
        m = coarse["p"]["n"]
        votes = np.zeros((m, job["seats"] + 1))
        np.add.at(votes, (f2c, start), np.asarray(job["p"]["pop"], float) + 1e-6)
        cstart = votes[:, 1:].argmax(axis=1) + 1
        cg = nx.Graph()
        cg.add_nodes_from((i, {"pop": coarse["p"]["pop"][i]}) for i in range(m))
        cg.add_edges_from((a, b) for a, b, _ in coarse["edges"])
        job = {**job, "start": repair_plan(cstart, cg, job["seats"], job["tol"], seed=job["seed"], label=job["id"])}
        gdata = graph_dict(coarse["p"], coarse["edges"], coarse["water"])
    else:
        gdata = graph_dict(job["p"], job["edges"], job.get("water"), job.get("blocked", ()))  # water: for a sub-graph, its own edge mask
        # a start with a district in pieces (e.g. an archived map from before precincts were split) can't load:
        # reattach the pieces and rebalance first
        s = np.asarray(job["start"], dtype=np.int64)
        fg = nx.Graph()
        fg.add_nodes_from((i, {"pop": job["p"]["pop"][i]}) for i in range(len(s)))
        skip = set(job.get("blocked", ()))
        fg.add_edges_from((a, b) for k, (a, b, _) in enumerate(job["edges"]) if k not in skip)
        if any(not nx.is_connected(fg.subgraph(np.flatnonzero(s == d).tolist())) for d in range(1, job["seats"] + 1)):
            try:
                job = {**job, "start": repair_plan(s, fg, job["seats"], job["tol"], seed=job["seed"], label=job["id"])}
            except SystemExit:
                # an old map too far off to repair: the try starts from its fallback (the setting's current map)
                # instead -- a SystemExit here would end the worker and leave the whole round waiting on it
                if job.get("fallback_start") is None:
                    raise RuntimeError(f"{job['id']}: start could not be repaired")
                print(f"[{job['id']}] start could not be repaired; using the fallback start", flush=True)
                job = {**job, "start": np.asarray(job["fallback_start"], dtype=np.int64)}
    plan = np.asarray(job["start"], dtype=np.uint8)
    for node, label in zip(gdata["nodes"], plan):  # the graph needs a valid "start" column to load
        node["start"] = int(label)
    gpath = Path(job["tmp"]) / f"{job['id']}.graph.json"
    gpath.write_text(json.dumps(gdata))
    results, used_total, chunk_no = [], 0, 0
    if job.get("seconds"):
        job = {**job, "deadline": time.time() + job["seconds"]}
    # the engine's graph leaves out the links no district may rely on, and with them their length in the perimeters: it
    # sees a map as slightly more compact than selection does (2026-12-24: California's best fair maps ended just under
    # their level and were dropped). Its level is raised by the largest overstatement seen on this job's maps.
    skip_ = set() if coarse else {k for k in job.get("blocked", ()) if job["edges"][k][2] > 0}
    if skip_:
        true_ctx = PlanContext(job["p"], job["edges"])
        engine_ctx = PlanContext(job["p"], [e for k, e in enumerate(job["edges"]) if k not in skip_])
    over_ = [1.0]

    def engine_obj(o, pl):
        if not skip_ or not o.get("pp_floor"):
            return o
        a_ = np.asarray(pl, dtype=np.int64)
        over_[0] = max(over_[0], compactness(polsby_popper(a_, job["seats"], engine_ctx)) /
                       compactness(polsby_popper(a_, job["seats"], true_ctx)))
        return {**o, "pp_floor": o["pp_floor"] * over_[0]}
    trace = []  # one record per chunk, for measuring what each phase and step budget contributes
    levels = job.get("levels") or [None]
    for li, floor in enumerate(levels):
        objective = dict(job["objective"])
        objective.setdefault("water_weight", job.get("water_weight", 0.0))  # fewer water crossings
        objective.setdefault("water_cap", job.get("water_cap", 1.0))
        objective.setdefault("water_cap_min", job.get("water_cap_min", 0.0))
        objective.setdefault("water_col", "water")  # boundaries through water don't join land pieces
        objective.setdefault("landmass_col", "landmass")  # (one landmass for all: every extra land piece counts)
        if floor is not None:
            objective["pp_floor"] = floor
        budget = job["max_steps"] if li == 0 else job["level_max_steps"]
        used, score = 0, None
        phases = [(objective, budget)]
        if li == 0 and job.get("pre_phase"):
            # scheduler push tries: a first phase with other weights (e.g. pulling toward the next seat and
            # unpacking conceded districts, ignoring safety); seats can't drop (integer part of the score)
            ov, steps_pre = job["pre_phase"]
            phases.insert(0, ({**objective, **ov}, steps_pre))
        if li == 0 and job.get("pack_first_steps"):
            # pack first: before cracking, fill the conceded districts with opposing voters (seats can't
            # drop: they are the integer part of the score)
            phases.insert(0, ({**objective, "progress_weight": 0.0, "safety_weight": 0.0, "packing_weight": 0.74},
                              job["pack_first_steps"]))
        if floor is not None and objective.get("goal") == "seats":
            # climb to the floor first without losing a seat (Rust floor_climb: seats first, then closeness to the
            # floor); the regular phase after it only matters if the climb fell short
            phases.insert(0, ({**objective, "floor_climb": True}, budget // 2))
        if job.get("polish_steps"):
            # polish: same seat count is guaranteed (seats are the integer part of the score), but the
            # tie-breaker is only the safety of won seats -- no pull toward the next seat, which
            # otherwise leaves a pointless near-50-50 losing district
            phases.append(({**objective, "progress_weight": 0.0, "safety_weight": 0.74, "packing_weight": 0.0},
                           job["polish_steps"]))
        for phase_no, (obj, cap) in enumerate(phases):
            phase = ("pack" if obj.get("packing_weight") == 0.74 else
                     "polish" if obj.get("safety_weight") == 0.74 else "main")
            first_main = phase == "main" and li == 0
            # experiments (main search of the first floor only): staged population tolerance (search with a loose
            # ReCom tolerance, then tighten the objective's target step by step to the real one), and basin hopping
            loose = job.get("loose_tol") if first_main else None
            stages = [(None, None, cap)]
            if loose:
                targets = [t for t in (loose, loose / 2, loose / 4, 0.02) if t > job["tol"]] + [job["tol"]]
                stages = [(loose, t, cap // len(targets)) for t in targets]
            spent = 0
            best = None
            hops_left = job.get("hops", 0) if first_main else 0
            for rtol, target, scap in stages:
                sobj = obj if target is None else {**obj, "pop_target_tol": target}
                stage_spent, stale = 0, 0
                phase_start = None  # (the phase's first score: its gain so far, for min_gain_phase_rel)
                while stage_spent < scap:
                    if job.get("deadline") is not None and chunk_no > 0 and time.time() > job["deadline"]:
                        break  # (a time-limited round, e.g. submission follow-ups: keep what was found so far)
                    n = min(job["chunk_steps"], scap - stage_spent)
                    seed = job["seed"] + job.get("seed_offset", 0) + chunk_no
                    t0 = time.time()
                    plan, start_score, score = run_chunk(job, gpath, plan, engine_obj(sobj, plan), n, seed, chunk_no, tol=rtol)
                    trace.append({"job": job["id"], "floor": floor, "phase": phase, "chunk": chunk_no, "steps": n,
                                  "seconds": round(time.time() - t0, 2), "start": start_score, "score": score,
                                  "pop_target": target})
                    stage_spent += n
                    chunk_no += 1
                    if best is None or score > best[1]:
                        best = (plan.copy(), score)
                    # stop after `patience` consecutive chunks that improve less than min_improvement
                    if phase_start is None:
                        phase_start = start_score
                    need = _min_gain(job, start_score)
                    if job.get("min_gain_phase_rel"):
                        # gerrymander tries (2026-12-05): flat = a gain under this share of what the phase has gained so far
                        need = max(need, job["min_gain_phase_rel"] * max(0.0, start_score - phase_start))
                    stale = stale + 1 if score - start_score < need else 0
                    if stale and job.get("border") and phase == "main" and not coarse:
                        # a stalled chunk of a scheduler try: border refinement of the districts near the line
                        # (border_refine.py); an accepted swap counts as progress
                        import border_refine
                        bd = job["border"]
                        o = sobj
                        refined, n_sw = border_refine.refine(
                            plan, border_refine.setup(bd["code"], job["p"], job["edges"]), job["seats"], o["target"],
                            o["margin"], o.get("pp_floor", 0.0), o.get("max_splits", -1), job["tol"], bd["tidy"])
                        if n_sw:
                            plan = refined.astype(np.uint8)
                            stale = 0
                            trace.append({"job": job["id"], "phase": "border", "chunk": chunk_no, "swaps": n_sw})
                    if stale >= job["patience"]:
                        if hops_left > 0 and stage_spent < scap:
                            # basin hopping: nudge the best plan with a few random moves and search again
                            hops_left -= 1
                            plan = kick(job, gpath, best[0], max(3, job["seats"] // 4), seed + 7_919)
                            stale = 0
                            continue
                        break
                spent += stage_spent
            if job.get("hops") and first_main and not loose:
                plan, score = best  # keep the best plan seen across hops
            if loose:
                pops = np.array([nd["pop"] for nd in json.loads(gpath.read_text())["nodes"]], dtype=float)
                if max_deviation(plan, pops, job["seats"]) > job["tol"]:  # last stage fell short: repair
                    g = nx.Graph()
                    g.add_nodes_from((i, {"pop": pops[i]}) for i in range(len(pops)))
                    g.add_edges_from((nd, e["id"]) for nd, nbrs in enumerate(json.loads(gpath.read_text())["adjacency"])
                                     for e in nbrs)
                    plan = np.asarray(repair_plan(plan, g, job["seats"], job["tol"], seed=job["seed"], label=job["id"]),
                                      dtype=np.uint8)
                    score = None
            used += spent
        if job.get("hard_finish") and objective.get("soft_floor"):
            # the search ran with the softened level (fair maps): if it ended below the level or over the split cap,
            # climb on with the strict rule until the map meets them (or the stopping rule ends it)
            ctx_ = PlanContext(job["p"], job["edges"])
            m_ = plan_metrics([np.asarray(plan, dtype=np.int64)], job["seats"], ctx_)
            below = objective.get("pp_floor", 0) and m_["pp_mean"][0] + 1e-9 < objective["pp_floor"]
            over = objective.get("max_splits", -1) >= 0 and m_["county_splits"][0] > objective["max_splits"]
            if below or over:
                hard = {**objective, "soft_floor": False}
                spent, stale = 0, 0
                while spent < job["max_steps"]:
                    if job.get("deadline") is not None and time.time() > job["deadline"]:
                        break
                    n = min(job["chunk_steps"], job["max_steps"] - spent)
                    seed = job["seed"] + job.get("seed_offset", 0) + chunk_no
                    plan, start_score, score = run_chunk(job, gpath, plan, engine_obj(hard, plan), n, seed, chunk_no)
                    trace.append({"job": job["id"], "floor": floor, "phase": "strict", "chunk": chunk_no, "steps": n,
                                  "start": start_score, "score": score})
                    spent += n
                    chunk_no += 1
                    stale = stale + 1 if score - start_score < _min_gain(job, start_score) else 0
                    if stale >= job["patience"] and score > -500:
                        break
                used += spent
        results.append((floor, plan.copy(), score))
        used_total += used
    gpath.unlink()
    with open(Path(job["tmp"]) / f"trace_{os.getpid()}.jsonl", "a") as f:  # per-run folder
        for rec in trace:
            f.write(json.dumps(rec) + "\n")
    if coarse:
        results = [(fl, np.asarray(pl)[coarse["f2c"]].astype(np.uint8), sc) for fl, pl, sc in results]
    return job["id"], results, used_total


def run_all(jobs, label):
    t0 = time.time()
    run_all.steps = {}
    out = {}
    steps = [0]
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, (jid, results, used) in enumerate(pool.imap_unordered(run_job, jobs), 1):
            out[jid] = results
            run_all.steps[jid] = used
            steps[0] += used
            if i % 4 == 0 or i == len(jobs):
                print(f"[{label}] {i}/{len(jobs)} jobs done ({(time.time() - t0) / 60:.1f} min)", flush=True)
    print(f"[{label}] {steps[0]:,} steps in {(time.time() - t0) / 60:.1f} min", flush=True)
    return out


def plan_key(plan):
    return np.asarray(plan, dtype=np.uint8).tobytes()


def add_existing(cands, folder, chamber, n, prov=None):
    """Add the plans in an existing optimized_<chamber> output to the candidate pools. prov (optional dict):
    plan -> name of the user whose submitted map it was drawn from (kept across merges)."""
    meta = json.loads((folder / f"optimized_{chamber}.json").read_text())
    with gzip.open(folder / f"optimized_{chamber}.bin.gz") as f:
        plans = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n)
    for e, plan in zip(meta["plans"], plans):
        if prov is not None and (e.get("author") or e.get("based_on")):
            prov.setdefault(plan_key(plan), e.get("author") or e.get("based_on"))
        if e["kind"] in ("compact", "compact_county", "fewest_splits") + FAIR_KINDS:
            cands.setdefault(e["kind"], []).append(plan.copy())
        if not e["kind"].startswith("proportional"):
            cands["gerry"].append(plan.copy())  # any valid plan can be a gerrymander candidate
    return meta


# (the Average random map, kind "typical", was dropped on 2026-12-12 (user): it matched the Symmetric random map's seats in
# 36 of 44 states; its target is still computed, the Symmetric target is built from it, and its maps stay in the pools)
FAIR_KINDS = ("competitive", "competitive_county", "proportional", "proportional_county", "symmetric", "symmetric_county",
              "minority", "minority_county")

# Proportional minority representation (user, 2026-12-21; statehouses too since 2026-12-25; states with "minority": True in states.py): minus
# the sum over groups of |the group's credit - its share of the state's adults x seats|; a district's credit per group is
# its share of the voting-age population cubed, over the sum of the cubes across groups (each district adds up to 1;
# 51-49 and 49-47-4 score alike, a 70% district counts 0.93). (Before, same day: majority districts on a curve 0.2
# points wide around 50%, rounded targets -- no credit short of 50%, and districts with no majority at all.)
GROUP_COLS = ("hisp", "black", "asian", "native", "pacific", "white")
GROUP_POWER = 3.0
GROUP_SQUARED = os.environ.get("MANDER_GROUP_LOSS") != "plain"  # (user, 2026-12-21: squared gaps to the targets)
MINORITY_START_DIFF = 0.15  # (user, 2026-12-22) minority search starts: at least 15% of residents different from each other
_MINORITY = {}


def minority_on(code, chamber):
    return bool(STATES[code].get("minority")) and STATES[code]["chambers"][chamber]["seats"] > 1 and (WEB_ROOT / code / "demographics.json").exists()


def minority_profile(code, chamber, seats):
    """{'vap': array, 'g': groups x precincts, 'targets': [share of adults x seats per group]} or None."""
    if not minority_on(code, chamber):
        return None
    key = (code, chamber)
    if key not in _MINORITY:
        d = json.loads((WEB_ROOT / code / "demographics.json").read_text())
        vap = np.asarray(d["vap"], dtype=float)
        g = np.asarray([d[c] for c in GROUP_COLS], dtype=float)
        share = [float(x.sum() / vap.sum() * seats) for x in g]
        _MINORITY[key] = {"vap": vap, "g": g, "share": [round(x, 4) for x in share], "targets": share}
    return _MINORITY[key]


def minority_counts(plan, mp, seats):
    """Per group, its credit summed over districts (share cubed over the district's sum of cubes)."""
    pl = np.asarray(plan, dtype=np.int64)
    vap = np.bincount(pl, weights=mp["vap"], minlength=seats + 1)[1:]
    sh = np.asarray([np.bincount(pl, weights=x, minlength=seats + 1)[1:] for x in mp["g"]]) / np.maximum(vap, 1e-9)
    w = np.maximum(sh, 0) ** GROUP_POWER
    w = w / np.maximum(w.sum(axis=0), 1e-300)
    return [float(x) for x in w[:, vap > 0].sum(axis=1)]


def minority_value(plan, mp, seats):
    return -sum((n - t) ** 2 if GROUP_SQUARED else abs(n - t) for n, t in zip(minority_counts(plan, mp, seats), mp["targets"]))
# fair kinds scored by distance to a sorted-share profile (Average random map, Symmetric random map)
PROFILE_KINDS = ("typical", "symmetric")


def profile_base(kind):
    """'typical' / 'symmetric' for the profile kinds (plain or county), else None."""
    b = kind.replace("_county", "")
    return b if b in PROFILE_KINDS else None


def typical_target(code, chamber, seats, ctx, n_max=2000):
    """The "Typical" map's target (2026-12-05): the random maps' mean sorted district Dem shares, and the per-state
    weight w = 1 / (the random maps' average squared distance to it), so an average random map scores -1 and a perfect
    match 0 (user's choice). None if the chamber has no random maps."""
    key = (code, chamber)
    if key in _TYPICAL:
        return _TYPICAL[key]
    path = WEB_ROOT / code / f"ensemble_{chamber}.bin.gz"
    if not path.exists():
        _TYPICAL[key] = None
        return None
    plans = np.frombuffer(gzip.open(path).read(), dtype=np.uint8).reshape(-1, len(ctx.dem))
    plans = plans[np.linspace(0, len(plans) - 1, min(n_max, len(plans))).astype(int)].astype(np.int64)
    S = np.array([np.sort(np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] /
                          np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)) for pl in plans])
    mu = S.mean(0)
    d2 = float(((S - mu) ** 2).sum(1).mean())
    _TYPICAL[key] = {"target": [round(float(x), 6) for x in mu], "weight": round(1.0 / max(d2, 1e-12), 4)}
    # Symmetric random map (internally "symmetric"; 2026-12-11, user's choice; replaced the Vote-matched random map of
    # 2026-12-10): the random maps' shape made symmetric between the parties, t_k = (mu_k + 2m - mu_{n+1-k}) / 2
    # (m = their average district share, which no map can change), so both parties get the same winner's bonus
    # (partisan symmetry: King & Browning 1987, Gelman & King 1994); clipped to the hard bounds (share_bounds)
    # w = 1 / the random maps' average squared distance to the target, so a typical random map scores -1
    m = float(mu.mean())
    t = 0.5 * (mu + (2 * m - mu[::-1]))
    sigma = STATES[code]["optimize"]["proportional"]["swing_range"]
    statewide = float(ctx.dem.sum() / ctx.tp.sum())

    def exp_seats(prof):  # expected Dem seats over uniform swings ~ Student t (4 df, scale sigma)
        return float(sum(1 - _t4_cdf((0.5 - x) / sigma) for x in prof))

    lo_s, hi_s = share_bounds(code, seats, ctx)
    tb = np.clip(t, lo_s, hi_s)
    d2s = float(((S - tb) ** 2).sum(1).mean())
    # seat term (user, 2026-12-10): minus c x |map's expected seats - the target's|, c = 1 (a 1-seat gap costs as much
    # as a typical random map's whole-profile distance): the profile distance alone can't tell a district at 49% from
    # one at 51% (Tennessee: the map matched the shape but won 1 seat for the target's 3)
    # since 2026-12-15 (user) the term is the mean of two gaps, SYMMETRIC_SEAT_WEIGHT each: over swings, and at the 2024
    # vote itself (PA House met the swing average exactly, 99.7 seats, but won 105 for the target's 100 at the 2024 vote)
    _SYMMETRIC[key] = {"target": [round(float(x), 6) for x in tb], "weight": round(1.0 / max(d2s, 1e-12), 4),
                       "seat_target": round(exp_seats(tb), 4), "seat_weight": SYMMETRIC_SEAT_WEIGHT, "seat_sigma": sigma,
                       "now_target": round(competitive_seat_target({"target": tb}), 4), "now_weight": SYMMETRIC_SEAT_WEIGHT,
                       "now_sigma": EXPECTED_SPREAD,
                       "rule": "symmetric shape", "clip": [round(lo_s, 4), round(hi_s, 4)],
                       "clipped": int(((t < lo_s) | (t > hi_s)).sum()),
                       "expected_seats": {"target": round(exp_seats(tb), 3), "proportional": round(statewide * seats, 3)}}
    return _TYPICAL[key]


def share_bounds(code, seats, ctx):
    """(lowest, highest) Dem two-party share any district can have: one district's ideal population filled with the
    precincts with votes in order of Dem share from either end (the last one in part), contiguity ignored."""
    pop = np.asarray(json.loads((WEB_ROOT / code / "precincts.json").read_text())["pop"], float)
    ok = ctx.tp > 0
    dem, tp, pp = ctx.dem[ok], ctx.tp[ok], pop[ok]
    ideal = pop.sum() / seats
    share = dem / tp
    out = []
    for order in (np.argsort(share, kind="stable"), np.argsort(-share, kind="stable")):
        c = np.cumsum(pp[order])
        k = min(int(np.searchsorted(c, ideal)), len(order) - 1)
        frac = np.zeros(len(order))
        frac[:k] = 1
        frac[k] = min(1.0, (ideal - (c[k - 1] if k else 0.0)) / max(pp[order][k], 1e-9))
        out.append(float((dem[order] * frac).sum() / (tp[order] * frac).sum()))
    return out[0], out[1]


def symmetric_target(code, chamber, seats, ctx, n_max=2000):
    """The "Symmetric random map" target (kind "symmetric"; see typical_target); None if the chamber has no random maps."""
    if typical_target(code, chamber, seats, ctx, n_max) is None:
        return None
    return _SYMMETRIC[(code, chamber)]


def profile_targets(code, chamber, seats, ctx):
    """{'typical': target or None, 'symmetric': target or None}."""
    return {"typical": typical_target(code, chamber, seats, ctx), "symmetric": symmetric_target(code, chamber, seats, ctx),
            "minority": minority_profile(code, chamber, seats)}


_TYPICAL = {}
_SYMMETRIC = {}


def typical_value(s, typ):
    """The Rust `typical` score: minus w x the squared distance between the sorted shares and the target; with a seat
    term (Symmetric random maps; since 2026-12-10) also minus seat_weight x |expected Dem seats - seat_target|, expected over
    uniform swings seat_sigma x T, T ~ Student t (4 df); since 2026-12-15 also minus now_weight x |Dem seats at the 2024 vote
    - now_target|, seats on the narrow curve now_sigma."""
    s = np.asarray(s, dtype=float)
    v = -typ["weight"] * float(((np.sort(s) - np.asarray(typ["target"])) ** 2).sum())
    if typ.get("seat_weight", 0) > 0:
        e = sum(1 - _t4_cdf((0.5 - x) / typ["seat_sigma"]) for x in s)
        v -= typ["seat_weight"] * abs(e - typ["seat_target"])
    if typ.get("now_weight", 0) > 0:
        e = sum(1 - _t4_cdf((0.5 - x) / typ["now_sigma"]) for x in s)
        v -= typ["now_weight"] * abs(e - typ["now_target"])
    return v


def fair_value(kind, s, statewide, pc, typ=None, plan=None):
    """A fair map's own score (the tie-breakers come on top): competitive, proportional, or a profile kind (typical,
    symmetric: `typ` is that kind's target); minority: `typ` its profile, `plan` the map."""
    if kind.startswith("minority"):
        return minority_value(plan, typ, len(s))
    if kind.startswith("competitive"):
        return competitive_value(s, typ)
    if profile_base(kind):
        return typical_value(s, typ)
    return proportional_value(s, statewide, pc["swing_range"], pc["swing_step"])


def fair_goal(kind, pc, typ=None):
    """The Rust objective's goal fields for a fair kind."""
    if kind.startswith("minority"):
        return {"goal": "minority", "group_cols": ["g_" + c for c in GROUP_COLS], "group_vap_col": "g_vap",
                "group_targets": typ["targets"], "group_power": GROUP_POWER,
                "group_squared": GROUP_SQUARED}
    if kind.startswith("competitive"):
        g = {"goal": "competitive", "band": [0.45, 0.55], "flat_band": COMPETITIVE_FLAT}
        if typ and typ.get("seat_target") is not None:  # (the Symmetric random map's seat target)
            g.update(typical_seat_target=competitive_seat_target(typ), typical_seat_weight=COMPETITIVE_SEAT_WEIGHT,
                     typical_seat_sigma=EXPECTED_SPREAD)
        return g
    if profile_base(kind):  # (Symmetric reuses the engine's typical goal with its own target)
        return {"goal": "typical", "typical_target": typ["target"], "typical_weight": typ["weight"],
                **({"typical_seat_target": typ["seat_target"], "typical_seat_weight": typ["seat_weight"],
                    "typical_seat_sigma": typ["seat_sigma"]} if typ.get("seat_weight", 0) > 0 else {}),
                **({"typical_now_target": typ["now_target"], "typical_now_weight": typ["now_weight"],
                    "typical_now_sigma": typ["now_sigma"]} if typ.get("now_weight", 0) > 0 else {})}
    return {"goal": "proportional", "swing_range": pc["swing_range"], "swing_step": pc["swing_step"]}


def fair_fraction(pc, kind):
    """A fair map's compactness level on the site's scale: "divided according to votes" pc["pp_fraction"] and
    competitive pc["competitive_pp_fraction"] (both 40% since 2026-12-05, were 60%)."""
    if kind.startswith("proportional") and os.environ.get("MANDER_PROP_FRACTION"):  # (tests: "none" = no level)
        v = os.environ["MANDER_PROP_FRACTION"]
        return None if v == "none" else float(v)
    if profile_base(kind):
        return pc.get("typical_pp_fraction", pc["pp_fraction"])
    return pc["pp_fraction"] if kind.startswith(("proportional", "minority")) else pc.get("competitive_pp_fraction", pc["pp_fraction"])


COMPETITIVE_FLAT = 0.005  # (user, 2026-12-12) full credit under a 1-point margin: the search doesn't chase exact ties
SYMMETRIC_SEAT_WEIGHT = 0.5  # (user, 2026-12-15) each of the two seat gaps, over swings and at the 2024 vote: one seat off on both costs 1
COMPETITIVE_SEAT_WEIGHT = 1.0  # (user, 2026-12-12: 0.5, then 2, then 1) a seat off the target costs one whole competitive district


def competitive_value(s, sym=None):
    """The Rust `competitive` score (band 45-55%, edge weight 0.5, full credit within COMPETITIVE_FLAT of 50%); with
    the Symmetric random map's target `sym` also minus COMPETITIVE_SEAT_WEIGHT x |expected Dem seats - its seat
    target| (2026-12-12). The shared tie-breakers come on top (tidy_terms)."""
    s = np.asarray(s, dtype=float)
    inside = np.abs(s - 0.5) <= 0.05
    d = np.maximum(np.abs(s[inside] - 0.5) - COMPETITIVE_FLAT, 0) / (0.05 - COMPETITIVE_FLAT)
    value = (1 - 0.5 * np.minimum(d, 1)).sum()
    out = np.where(s < 0.45, 0.45 - s, s - 0.55)[~inside]
    frac = 1 - min(out.min() / 0.5, 1) if out.size else 1.0
    v = value + 0.25 * frac
    if sym and sym.get("seat_target") is not None:
        e = sum(1 - _t4_cdf((0.5 - x) / EXPECTED_SPREAD) for x in s)
        v -= COMPETITIVE_SEAT_WEIGHT * abs(e - competitive_seat_target(sym))
    return v


def competitive_seat_target(sym):
    """Seats the competitive maps aim for (2026-12-12, user: "everything is optimized based on 2024"): the Symmetric
    random map's target district shares counted at the 2024 vote, with the site's seat curve (EXPECTED_SPREAD, 0.2
    points; the engine's Student-t curve, as the score here). Was the Symmetric map's seat target over its swing range."""
    return float(sum(1 - _t4_cdf((0.5 - x) / EXPECTED_SPREAD) for x in sym["target"]))


def fair_target(kind, profs):
    """The random-map target a fair kind is scored with: its own profile (typical / symmetric), or for competitive
    maps the Symmetric random map's (its seat target, 2026-12-12); None otherwise or without random maps."""
    if kind.startswith("competitive"):
        return profs.get("symmetric")
    if kind.startswith("minority"):
        return profs.get("minority")
    return profs.get(profile_base(kind) or "")


def proportional_value(s, statewide, swing_range, swing_step):
    """The Rust `proportional` score; the shared tie-breakers come on top (tidy_terms).

    swing_step > 0 (the old score): minus the mean gap between Dem seats and the proportional number over uniform
    swings -swing_range..+swing_range in steps of swing_step.
    swing_step == 0 (2026-12-04): minus the area between Dem seats and the proportional number k x (statewide + s)
    (clipped to 0..k) over every uniform swing s, each weighted by a normal density with sigma = swing_range -- no
    window edge. Exact: seats change only where a district crosses 50% (s = 0.5 - share), the proportional line only
    bends where it reaches 0 or k, so between those points the gap is linear: closed form with the normal CDF/density."""
    k = len(s)
    if swing_step > 0:
        n_steps = round(swing_range / swing_step)
        gap = sum(abs(int((s + i * swing_step > 0.5).sum()) - k * (statewide + i * swing_step)) for i in range(-n_steps, n_steps + 1))
        return -gap / (2 * n_steps + 1)
    return -weighted_seat_gap(np.asarray(s, dtype=float), statewide, swing_range)


def _phi(x):
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def _Phi(x):
    return float(_norm_cdf_scalar(x))


def _norm_cdf_scalar(x):
    # (the same Abramowitz-Stegun formula as metrics._norm_cdf and the Rust engine)
    z = abs(x) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * z)
    erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * math.exp(-z * z)
    return 0.5 * (1 + erf) if x >= 0 else 0.5 * (1 - erf)


def _t4_cdf(x):
    """CDF of Student's t with 4 degrees of freedom (closed form)."""
    q = 1 + x * x / 4
    return 0.5 + 0.375 * (x / math.sqrt(q)) * (1 - x * x / (12 * q))


def _t4_partial(x):
    """Integral of t f(t) from -inf to x for Student's t with 4 degrees of freedom: -(4 + x^2) / 3 * f(x)."""
    return -(4 + x * x) / 3 * 0.375 * (1 + x * x / 4) ** -2.5


def weighted_seat_gap(s, statewide, sigma):
    """E over swings S = sigma x T, T ~ Student's t with 4 degrees of freedom, of |seats(S) - k * clip(statewide + S, 0, 1)|
    (see proportional_value). The t replaced a normal of the same scale on 2026-12-05 (user's choice, following
    election-forecasting practice: fatter tails for big swings)."""
    k = len(s)
    flips = sorted(0.5 - x for x in s)
    pts = sorted(set(flips + [-statewide, 1 - statewide]))
    edges = [-math.inf] + pts + [math.inf]
    total = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        mid = (a + b) / 2 if math.isfinite(a) and math.isfinite(b) else (b - 1 if not math.isfinite(a) else a + 1)
        seats = sum(1 for f in flips if f < mid)
        v = statewide + mid
        # gap = c + m * s on this interval
        if v <= 0:
            c, m = float(seats), 0.0
        elif v >= 1:
            c, m = float(seats - k), 0.0
        else:
            c, m = seats - k * statewide, -float(k)
        cuts = [a, b]
        if m != 0:
            z0 = -c / m
            if a < z0 < b:
                cuts = [a, z0, b]
        for lo, hi in zip(cuts[:-1], cuts[1:]):
            lo_, hi_ = lo / sigma, hi / sigma
            P = (_t4_cdf(hi_) if math.isfinite(hi_) else 1.0) - (_t4_cdf(lo_) if math.isfinite(lo_) else 0.0)
            D = (_t4_partial(hi_) if math.isfinite(hi_) else 0.0) - (_t4_partial(lo_) if math.isfinite(lo_) else 0.0)
            part = c * P + m * sigma * D
            mid2 = (lo + hi) / 2 if math.isfinite(lo) and math.isfinite(hi) else (hi - 1 if not math.isfinite(lo) else lo + 1)
            total += part if c + m * mid2 >= 0 else -part
    return total


ARCHIVE = ARCHIVE_ROOT


def _canonical(plan):
    """A plan's partition independent of district numbers (labels renumbered by first appearance)."""
    a = np.asarray(plan, dtype=np.int64)
    _, first = np.unique(a, return_index=True)
    order = np.argsort(first)
    relabel = np.zeros(a.max() + 1, dtype=np.int64)
    relabel[np.unique(a)[order]] = np.arange(1, len(order) + 1)
    return relabel[a].astype(np.uint16).tobytes()


def load_archive(code, chamber, n, credits=None):
    """Every map ever served for this chamber (data/archive/<STATE>/<chamber>/*.bin.gz, one file per selection
    with only the maps new to the archive). credits: a list to extend with each map's credit (the "author" or
    "based_on" it was served with, or None; stored beside each file as <name>.credits.json)."""
    d = ARCHIVE / code / chamber
    out = []
    for f in sorted(d.glob("*.bin.gz")) if d.exists() else []:
        raw = gzip.open(f).read()
        arr = np.frombuffer(raw, dtype=np.uint16).reshape(-1, n)
        out.extend(arr.astype(np.int64))
        if credits is not None:
            side = f.with_name(f.name.replace(".bin.gz", ".credits.json"))
            cr = json.loads(side.read_text()) if side.exists() else []
            credits.extend(cr + [None] * (len(arr) - len(cr)))
    return out


def archive_plans(code, chamber, plans, credits=None):
    """Add served plans not yet in the archive (a new file holding only those), with their credits."""
    n = plans.shape[1]
    have = {_canonical(pl) for pl in load_archive(code, chamber, n)}
    credits = credits or [None] * len(plans)
    new, new_credits, seen = [], [], set()
    for pl, cr in zip(plans, credits):
        k = _canonical(pl)
        if k not in have and k not in seen:
            seen.add(k)
            new.append(np.asarray(pl, dtype=np.uint16))
            new_credits.append(cr)
    if new:
        d = ARCHIVE / code / chamber
        d.mkdir(parents=True, exist_ok=True)
        stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{len(new)}"
        with gzip.open(d / f"{stem}.bin.gz", "wb", compresslevel=9) as f:
            f.write(np.stack(new).tobytes())
        if any(new_credits):
            (d / f"{stem}.credits.json").write_text(json.dumps(new_credits))
    return len(new)


def first_seen(code, chamber):
    """{map hash: ISO time the map was first served} (data/archive/<STATE>/<chamber>/first_seen.json)."""
    f = ARCHIVE / code / chamber / "first_seen.json"
    return json.loads(f.read_text()) if f.exists() else {}


def map_hash(plan):
    import hashlib
    return hashlib.sha1(_canonical(plan)).hexdigest()


def valid_plans(plans, edges, pop, seats, tol):
    """Plans that meet the current rules: every district present, contiguous in the graph, within tolerance."""
    ea = np.array([e[0] for e in edges], dtype=np.int64)
    eb = np.array([e[1] for e in edges], dtype=np.int64)
    n, ideal = len(pop), pop.sum() / seats
    out = []
    for a in plans:
        a = np.asarray(a, dtype=np.int64)
        if a.min() < 1 or a.max() > seats:
            continue
        if np.abs(np.bincount(a, pop, seats + 1)[1:] / ideal - 1).max() > tol + 1e-9:
            continue
        same = a[ea] == a[eb]
        ncomp, _ = connected_components(coo_matrix((np.ones(same.sum()), (ea[same], eb[same])), shape=(n, n)), directed=False)
        if ncomp == seats:
            out.append(a)
    return out


_LOCK_DEPTH = {}


def chamber_lock(code, chamber):
    """Exclusive lock on a chamber's served maps (data/build/<STATE>/select_<chamber>.lock): selections from the
    scheduler, merges, the dev server's submissions and refine merges run one at a time per chamber. Re-entrant
    within a process."""
    import contextlib
    import fcntl

    @contextlib.contextmanager
    def _lock():
        key = (code, chamber)
        if _LOCK_DEPTH.get(key):
            _LOCK_DEPTH[key] += 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] -= 1
            return
        path = BUILD_ROOT / code / f"select_{chamber}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            _LOCK_DEPTH[key] = 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] = 0
                fcntl.flock(fh, fcntl.LOCK_UN)
    return _lock()


def assemble(code, chamber, cands, prop, out_dir, meta_extra, prov=None):
    """assemble_unlocked under the chamber's lock."""
    with chamber_lock(code, chamber):
        return assemble_unlocked(code, chamber, cands, prop, out_dir, meta_extra, prov)


def random_baseline(code, chamber, seats, ctx, n_max=2000):
    """0% on the compactness scale: the mean compactness (as the site scores a plan) of the least compact 5% of the
    chamber's random maps (ensemble_<chamber>.bin.gz, up to n_max of them, evenly spaced). 0 if the chamber has no random maps yet (the
    levels are then shares of the most compact map, as before)."""
    path = WEB_ROOT / code / f"ensemble_{chamber}.bin.gz"
    if not path.exists():
        print(f"[{chamber}] no random maps: compactness levels as shares of the most compact map", flush=True)
        return 0.0
    plans = np.frombuffer(gzip.open(path).read(), dtype=np.uint8).reshape(-1, len(ctx.dem))
    plans = plans[np.linspace(0, len(plans) - 1, min(n_max, len(plans))).astype(int)]
    pp = np.sort(np.asarray(plan_metrics(plans.astype(np.int64), seats, ctx)["pp_mean"], dtype=float))
    base = float(np.mean(pp[: max(1, int(np.ceil(0.05 * len(pp))))]))  # the least compact 5%
    print(f"[{chamber}] least compact 5% of random maps: mean compactness {base:.4f} (0% on the compactness scale)",
          flush=True)
    return round(base, 4)


def assemble_unlocked(code, chamber, cands, prop, out_dir, meta_extra, prov=None):
    """Select the final plans from candidate pools, validate them, and write the output files.

    cands: {"compact": [...], "compact_county": [...], "competitive": [...], "proportional": [...], "gerry": [...]}
    (1-based plans). prop: (plan or None, info) for "match seats to the vote": info = target_seats, swing_range
    and pp_floor of the run; the plan, if given, joins the proportional pool.
    Each kind keeps its best map plus near-optimal, clearly different alternatives (see states.py "alternatives").
    """
    st = STATES[code]
    cfg = st["optimize"]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    cands.setdefault("proportional", [])
    # every map served before (the archive) competes again, if it still meets the rules
    arch_credits = []
    arch = load_archive(code, chamber, p["n"], arch_credits)
    ok = {id(x) for x in valid_plans(arch, edges, np.asarray(p["pop"], float), seats, tol)}
    past = [x for x in arch if id(x) in ok]
    if past:
        cands["gerry"] = list(cands["gerry"]) + past
        if prov is not None:  # archived maps keep the credit they were served with
            for x, cr in zip(arch, arch_credits):
                if cr and id(x) in ok:
                    prov.setdefault(plan_key(x), cr)
        print(f"[{chamber}] {len(past)} archived maps pooled", flush=True)
    if prop[0] is not None:
        cands["proportional"].insert(0, prop[0])
    prop_info = prop[1]
    # no two districts may rely on crossing water links (water_cross.py)
    from water_cross import crossing_pairs, piece_land_edges, violations
    from precinct_pieces import piece_land_violations
    crosses = crossing_pairs(code, edges, np.asarray(ctx.land, bool))
    piece_land = piece_land_edges(code)  # districts may not rely on a precinct's separate land piece
    for name, pool in cands.items():  # only valid plans compete; identical plans count once
        seen, keep = set(), []
        for pl in pool:
            h = np.asarray(pl, dtype=np.uint16).tobytes()
            if h not in seen and _valid(pl, g, seats, tol) and \
                    not violations(np.asarray(pl, dtype=np.int64), ctx.ea, ctx.eb, np.asarray(ctx.land, bool), crosses) and \
                    not piece_land_violations(pl, ctx.ea, ctx.eb, piece_land):
                seen.add(h)
                keep.append(pl)
        pool[:] = keep
    alt = cfg.get("alternatives", {"max": 1, "value_slack": 0.0, "min_difference": 1.0})
    base_slack = alt.get("base_slack", {"compact": 0.0, "competitive": 0.0, "proportional": 0.0})
    for kind in FAIR_KINDS:
        cands.setdefault(kind, [])
    pop_arr = np.asarray(p["pop"], dtype=float)

    def choose(pool, keys, near, pp=None):
        """Best plan plus near-optimal alternatives clearly different from every plan kept:
        [(plan, rank, share of residents in a different district than the best)]."""
        order = sorted(range(len(pool)), key=lambda k: keys[k], reverse=True)
        b = order[0]
        kept = [b]
        for k in order[1:]:
            if len(kept) >= alt["max"]:
                break
            if pp is not None and pp[k] < alt.get("min_pp_ratio", 0) * pp[b]:
                continue  # alternatives must be nearly as compact as the best
            if near(keys[k], keys[b]) and all(plan_difference(pool[j], pool[k], pop_arr, seats) >= alt["min_difference"]
                                              for j in kept):
                kept.append(k)
        return [(pool[k], r, 0.0 if r == 0 else round(plan_difference(pool[b], pool[k], pop_arr, seats), 3))
                for r, k in enumerate(kept)]

    def shares(pl):
        return np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:]

    chosen = {}
    # the most compact maps compete with every map found (a polished gerrymander can be more compact than the
    # Compact search's best), so no map is ever more compact than "the most compact" and the levels come from it
    every = cands["compact"] + cands["compact_county"] + cands.get("fewest_splits", []) + cands["gerry"] + \
        [pl for kd in FAIR_KINDS for pl in cands.get(kd, [])]
    m = plan_metrics(every, seats, ctx)
    chosen["compact"] = choose(every, list(m["pp_mean"]),
                               lambda k, b: k >= b * (1 - base_slack["compact"]))
    # (user, 2026-12-18) two county maps: the fewest county splits (then most compact), which sets the split limit; and the
    # most compact map within that limit (until then "most compact, counties" was the fewest-splits map)
    chosen["fewest_splits"] = choose(every, list(zip(-m["county_splits"], m["pp_mean"])),
                                     lambda k, b: k[0] == b[0] and k[1] >= b[1] * (1 - base_slack["compact"]))
    min_splits = int(plan_metrics([chosen["fewest_splits"][0][0]], seats, ctx)["county_splits"][0])
    split_cap = split_limit(min_splits, cfg, seats)
    chosen["compact_county"] = choose(every, [p if s <= split_cap else p - 1000 for p, s in zip(m["pp_mean"], m["county_splits"])],
                                      lambda k, b: k > -500 and k >= b * (1 - base_slack["compact"]))
    best = {kind: chosen[kind][0][0] for kind in chosen}

    m_best = plan_metrics([best["compact"], best["compact_county"]], seats, ctx)
    max_pp_plain, max_pp_county = (float(x) for x in m_best["pp_mean"])
    max_pp = max(max_pp_plain, max_pp_county)
    # (the tie-breaker weights on this chamber's scale: tw_abs below)

    base_pp = random_baseline(code, chamber, seats, ctx)

    def floors(top):  # no floor, plus levels on the scale from the mean random map (0%) to the most compact (100%)
        return [0.0] + [round(base_pp + fr * (top - base_pp), 4) for fr in cfg["pp_floor_fractions"]]

    levels = {False: floors(max_pp), True: floors(max_pp_county)}
    tw_abs = absolute_tidy(cfg["tidy_weights"], max_pp, base_pp)
    # match seats to the vote and highly competitive, plain and county-following: their own score plus the tie-breakers
    # every setting shares (compactness, detached pieces), at the fair settings' compactness level (cfg proportional
    # pp_fraction on the same scale as the levels); the county versions within the county-split cap
    pc = cfg["proportional"]
    statewide = ctx.dem.sum() / ctx.tp.sum()
    fair_floor = {}
    profs = profile_targets(code, chamber, seats, ctx)
    typ = profs["typical"]
    # every fair setting selects from every valid map found (user, 2026-12-10; was: its own searches' maps only), as
    # the most compact maps do: a gerrymander or another fair map can score better for a fair setting
    every_u, seen_e = [], set()
    for pl in every:
        h = np.asarray(pl, dtype=np.uint16).tobytes()
        if h not in seen_e:
            seen_e.add(h)
            every_u.append(pl)
    m_every = plan_metrics(every_u, seats, ctx) if every_u else None
    # (shares and the shared tie-breakers once per map, reused by every fair kind)
    sh_every = [shares(pl) for pl in every_u]
    tie_every = [tidy_terms(polsby_popper(np.asarray(pl, dtype=np.int64), seats, ctx), tw_abs,
                            water_crossings(pl, seats, ctx), seats) for pl in every_u]
    for kind in FAIR_KINDS:
        pool_k = every_u
        tgt_k = fair_target(kind, profs)
        if (profile_base(kind) or kind.startswith("minority")) and tgt_k is None:
            chosen[kind] = []
            continue
        county = kind.endswith("_county")
        ff = fair_fraction(pc, kind)
        fair_floor[kind] = 0.0 if ff is None else round(base_pp + ff * ((max_pp_county if county else max_pp) - base_pp), 4)
        if not pool_k:
            chosen[kind] = []
            continue
        mk = m_every
        keys = []
        for j, pl in enumerate(pool_k):
            core = fair_value(kind, sh_every[j], statewide, pc, tgt_k, plan=pl)
            tie = tie_every[j]
            bad = mk["pp_mean"][j] + 1e-9 < fair_floor[kind] or (county and mk["county_splits"][j] > split_cap)
            keys.append(core + tie - (1000 if bad else 0))
        # up to alternatives "max" (5) maps per fair setting with no closeness limit on the fair score (user,
        # 2026-12-09): the best clearly different maps (>= min_difference of residents moved, >= min_pp_ratio as
        # compact), each at the setting's compactness level and county-split cap
        # fair alternatives within a score gap of #1 (user, 2026-12-10): competitive 0.5, proportional 0.1 (the
        # limits before 2026-12-09), average and symmetric random map 0.25 (average random map scores about -1)
        gap = base_slack.get(kind.removesuffix("_county"), 0.0)
        chosen[kind] = choose(pool_k, keys, lambda k, b, g=gap: k > -500 and k >= b - g, list(mk["pp_mean"]))
    pool = cands["gerry"] + [best["compact"], best["compact_county"], best["fewest_splits"]] + [chosen[kd][0][0] for kd in FAIR_KINDS if chosen[kd]]
    pm = plan_metrics(pool, seats, ctx)
    share_all = [np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] /
                 np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:] for pl in pool]
    pp_all = [polsby_popper(np.asarray(pl, dtype=np.int64), seats, ctx) for pl in pool]
    cross_all = [water_crossings(pl, seats, ctx) for pl in pool]
    seen, uniq = set(), []  # identical candidates (common across pooled runs) count once
    for k, pl in enumerate(pool):
        h = np.asarray(pl, dtype=np.uint16).tobytes()
        if h not in seen:
            seen.add(h)
            uniq.append(k)

    entries, plans = [], []

    def add(kind, plan, **params):
        entries.append({"kind": kind, **params})
        plans.append(plan)

    for kind in ("compact", "compact_county", "fewest_splits") + FAIR_KINDS:
        for plan, rank, differs in chosen.get(kind, []):
            extra = {} if rank == 0 else {"rank": rank, "differs": differs}
            if kind in fair_floor:
                extra["pp_floor"] = fair_floor[kind]
            add(kind, plan, **({k: v for k, v in prop_info.items() if k != "pp_floor"} if kind.startswith("proportional") else {}),
                **extra)
    # (2026-12-15, user: "yes"): a chamber whose gerrymanders were never searched (a fair-only run, e.g. the trial
    # statehouses) serves no gerrymander settings, rather than the most lopsided random maps on file; the flag turns on
    # with the first gerrymander search and stays on (files from before the flag: on)
    gerry_on = meta_extra.get("gerrymanders", True)
    # (user, 2026-12-20) statehouses get power gerrymanders only: the seat-count gerrymander settings are U.S. House only
    for target in (("rep", "dem") if gerry_on and chamber == "congress" else ()):
        for margin in margins_for(cfg, seats):
            for county in (False, True):
                for floor in levels[county]:
                    keys = {}
                    for k in uniq:
                        if pm["pp_mean"][k] + 1e-9 < floor:
                            continue
                        if county and pm["county_splits"][k] > split_cap:
                            continue
                        # most seats; then the tidy value (safety of won seats traded against mean and
                        # least-district compactness, as in the final tidy-up); then safety alone
                        keys[k] = gerry_key(share_all[k], target, margin, pp_all[k], tw_abs, cross_all[k])
                    best_k = max(keys, key=keys.get)
                    best_key = keys[best_k]
                    # near-optimal alternatives: at least as many districts past the setting's line ("Any": seats won) and a
                    # score within the slack, clearly different from every map already kept. One rule for every setting (user,
                    # 2026-12-25; the others had to match the best score exactly, so they had almost none)
                    past = {k: hard_wins(share_all[k], target, margin) for k in keys}
                    level = 2 if margin == 0 else 0  # ("Any": the tie-breaker; the others: one sum, seat score and tie-breaker)
                    near = sorted((k for k, key in keys.items() if k != best_k and past[k] >= past[best_k]
                                   and key[level] >= best_key[level] - alt["value_slack"]
                                   # nearly as compact on average over all districts (the least compact ones
                                   # are already weighed by the tidy value)
                                   and pp_all[k].mean() >= alt.get("min_pp_ratio", 0) * pp_all[best_k].mean()),
                                  key=lambda k: keys[k], reverse=True)
                    kept = [best_k]
                    for k in near:
                        if len(kept) >= alt["max"]:
                            break
                        if all(plan_difference(pool[j], pool[k], pop_arr, seats) >= alt["min_difference"] for j in kept):
                            kept.append(k)
                    # the map with the most expected seats in the best map's level (settings other than "Any"), when
                    # the tie-breaker preferred a more compact one: always kept as an alternative, however much less
                    # compact (e.g. a map that sits just under 50% in many districts)
                    fullest = None
                    if margin != 0:
                        t_of = (lambda k: share_all[k]) if target == "dem" else (lambda k: 1 - share_all[k])
                        ex = {k: expected_count(t_of(k), margin) for k in keys}
                        kx = max(ex, key=ex.get)
                        # (In reach: the map with the most seats in the better year, whatever it holds today, is
                        # always shown, as the first alternative, however similar to the best)
                        if kx not in kept and ex[kx] > ex[best_k] + 0.005 and (margin < 0 or
                                all(plan_difference(pool[j], pool[kx], pop_arr, seats) >= alt["min_difference"] for j in kept)):
                            if margin < 0:
                                kept.insert(1, kx)
                            else:
                                kept.append(kx)
                            fullest = kx
                    # +5..+20: the map with the most districts actually over the setting's line (the old hard-count
                    # ranking), if no map kept so far has that many -- a map that wins everywhere by a hair beside the
                    # expected-seat choice (ties: the most expected seats)
                    most_over = None
                    if margin > 0:
                        t_of = (lambda k: share_all[k]) if target == "dem" else (lambda k: 1 - share_all[k])
                        over_n = {k: int((t_of(k) > 0.5 + margin).sum()) for k in keys}
                        top = max(over_n.values())
                        if all(over_n[j] < top for j in kept):
                            most_over = max((k for k in keys if over_n[k] == top), key=lambda k: expected_count(t_of(k), margin))
                            kept.insert(1, most_over)  # the first alternative
                    # safer maps, listed last: the same seats, safer won seats than the best, average compactness
                    # (all districts) at least a fraction of the best map's, and the setting's floor (only maps that
                    # meet it are in `keys`); e.g. In reach style maps under Any
                    sf = alt.get("safer", {"max": 2, "min_pp_ratio": 0.3})
                    n_regular = len(kept)
                    safer = sorted((k for k, key in keys.items() if k not in kept and past[k] >= past[best_k]
                                    and key[3] > best_key[3] + 0.01
                                    and pp_all[k].mean() >= sf["min_pp_ratio"] * pp_all[best_k].mean()),
                                   key=lambda k: (keys[k][3], keys[k][2]), reverse=True)
                    for k in safer:
                        if len(kept) >= n_regular + sf["max"]:
                            break
                        if all(plan_difference(pool[j], pool[k], pop_arr, seats) >= alt["min_difference"] for j in kept):
                            kept.append(k)
                    for rank, k in enumerate(kept):
                        extra = {} if rank == 0 else {"rank": rank, "differs": round(plan_difference(pool[best_k], pool[k], pop_arr, seats), 3)}
                        if rank >= n_regular:
                            extra["safer"] = True
                        if k == fullest:
                            extra["most_expected"] = True
                        if k == most_over:
                            extra["most_over"] = True
                        add("gerrymander", pool[k], target=target, margin=margin, county=county,
                            pp_floor=floor, wins=shown_wins(share_all[k], target, margin), **extra)
    # power gerrymanders (trial; chambers with a "supermajority" in states.py): per party, county setting and compactness
    # level, ranked like +5..+20 (user, 2026-12-14): the power score in seat units (power.py) plus the tie-breakers every
    # setting shares, one straight sum, among every map found; alternatives by the same rule as the seat settings
    sup = ch.get("supermajority") if gerry_on else None
    if sup:
        import power
        tie_all = {k: tidy_terms(pp_all[k], tw_abs, cross_all[k], seats) for k in uniq}
        for target in ("rep", "dem"):
            score = {k: round(power.seat_units(share_all[k], target, sup, pc["swing_range"]) + tie_all[k], 9) for k in uniq}
            for county in (False, True):
                for floor in levels[county]:
                    ok_k = [k for k in uniq if pm["pp_mean"][k] + 1e-9 >= floor
                            and not (county and pm["county_splits"][k] > split_cap)]
                    if not ok_k:
                        continue
                    best_k = max(ok_k, key=lambda k: score[k])
                    near = sorted((k for k in ok_k if k != best_k and score[k] >= score[best_k] - alt["value_slack"]
                                   and pp_all[k].mean() >= alt.get("min_pp_ratio", 0) * pp_all[best_k].mean()),
                                  key=lambda k: score[k], reverse=True)
                    kept = [best_k]
                    for k in near:
                        if len(kept) >= alt["max"]:
                            break
                        if all(plan_difference(pool[j], pool[k], pop_arr, seats) >= alt["min_difference"] for j in kept):
                            kept.append(k)
                    for rank, k in enumerate(kept):
                        extra = {} if rank == 0 else {"rank": rank, "differs": round(plan_difference(pool[best_k], pool[k], pop_arr, seats), 3)}
                        add("power", pool[k], target=target, county=county, pp_floor=floor, **extra,
                            **power.power_exact(share_all[k], target, sup, pc["swing_range"]))
    plans = np.stack(plans).astype(np.uint8)
    attribute(code, chamber, entries, plans, np.asarray(p["pop"], float), seats, prov or {})
    # number districts like the most similar enacted district (labels only)
    enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
    if enacted is not None:  # (no enacted plan: numbering as found)
        plans = relabel_like(plans, enacted, p["pop"], seats).astype(np.uint8)
    validate(plans, g, seats, tol, chamber)
    added = archive_plans(code, chamber, plans, [e.get("author") or e.get("based_on") for e in entries])
    # when each served map first went on the site (shown in the viewer's developer mode)
    seen = first_seen(code, chamber)
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for e, pl in zip(entries, plans):
        e["served_since"] = seen.setdefault(map_hash(pl), now)
    (ARCHIVE / code / chamber).mkdir(parents=True, exist_ok=True)
    (ARCHIVE / code / chamber / "first_seen.json").write_text(json.dumps(seen))
    if added:
        print(f"[{chamber}] archived {added} new maps", flush=True)
    m = metrics_json(plan_metrics(plans, seats, ctx))
    for i, e in enumerate(entries):
        e.update({k: v[i] for k, v in m.items()})
    meta = {
        "state": code, "chamber": chamber, "seats": seats, "n_precincts": p["n"], "dtype": "uint8",
        **meta_extra,
        "pp_floor_levels": {"off": levels[False], "county": levels[True]},
        "random_pp": base_pp,  # 0% on the compactness scale (the mean of the chamber's random maps)
        "tidy_weights": tw_abs,  # absolute; the viewer ranks drawn maps against served ones with these
        "max_pp": max_pp_plain, "max_pp_county": max_pp_county, "min_county_splits": min_splits,
        "county_split_cap": split_cap, "proportional_target_seats": prop[1].get("target_seats"),
        # Typical maps' target: the random maps' mean sorted Dem shares, and the per-state weight
        **({"typical": typ} if typ else {}),
        **({"symmetric": profs["symmetric"]} if profs["symmetric"] else {}),
        "vote_bound": {  # most seats each party could win at each margin from precinct votes alone (seat_bound;
            # In reach: the bound of its win-chance count, reach_bound)
            t: {str(mg): (reach_bound(v, ctx.tp, p["pop"], seats, tol, mg) if mg != 0
                          else seat_bound(v, ctx.tp, p["pop"], seats, tol, mg)) for mg in margins_for(cfg, seats)}
            for t, v in (("dem", ctx.dem), ("rep", ctx.tp - ctx.dem))
        },
        "plans": entries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    record_fallen(code, chamber, out_dir, levels, ctx, seats)
    record_lost(code, chamber, out_dir, entries, plans, ctx, seats, profs, pc, split_cap, levels, fair_floor)
    # written to temporary files and renamed, so a reader never sees half a file or a mismatched pair
    tmp_bin, tmp_json = out_dir / f".optimized_{chamber}.bin.gz.tmp", out_dir / f".optimized_{chamber}.json.tmp"
    with gzip.open(tmp_bin, "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    tmp_json.write_text(json.dumps(meta, separators=(",", ":")))
    os.replace(tmp_bin, out_dir / f"optimized_{chamber}.bin.gz")
    os.replace(tmp_json, out_dir / f"optimized_{chamber}.json")
    print(f"[{chamber}] wrote {len(entries)} plans to {out_dir}")
    # whole-district shapes for the zoomed-out maps: made for every new best map, removed for maps no longer best
    try:
        from coarse_shapes import update as update_coarse
        update_coarse(out_dir, code, chamber)
    except Exception as e:  # (display only: never fails a selection)
        print(f"[{chamber}] district shapes not updated: {e}", flush=True)
    for e in entries[:4]:
        print(f"   {e['kind']:15s} D {e['dem_seats']:3d}  competitive {e['competitive']:3d}  "
              f"PP {e['pp_mean']:.3f}  county splits {e['county_splits']}")
    for t in ("rep", "dem"):
        for mg in margins_for(cfg, seats):
            for county in (False, True):
                row = [e for e in entries if e["kind"] == "gerrymander" and e["target"] == t
                       and e["margin"] == mg and e["county"] == county]
                print(f"   {t} gerrymander, margin {mg}, county {county}: wins by floor " +
                      " ".join(f"{e['pp_floor']:.3f}:{e['wins']}" for e in row))


def record_fallen(code, chamber, out_dir, levels, ctx, seats):
    """When the levels rise (the most compact map improved), the maps served at a level that no longer meet it are
    listed in data/build/<STATE>/fallen_<chamber>.npz with the setting they fell out of (at its new floor); the
    scheduler climbs and polishes every one of them first, to see if they get back up."""
    mf, bf = out_dir / f"optimized_{chamber}.json", out_dir / f"optimized_{chamber}.bin.gz"
    if not mf.exists() or not bf.exists():
        return
    old = json.loads(mf.read_text())
    old_lv = old.get("pp_floor_levels")
    if not old_lv or old.get("n_precincts") != len(ctx.dem):
        return
    if old_lv.get("off") == levels[False] and old_lv.get("county") == levels[True]:
        return
    with gzip.open(bf) as f:
        old_plans = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(old["plans"]), len(ctx.dem))
    pp = plan_metrics(list(old_plans), seats, ctx)["pp_mean"]
    out_f = BUILD_ROOT / code / f"fallen_{chamber}.npz"
    have = dict(np.load(out_f, allow_pickle=True)) if out_f.exists() else {"plans": np.zeros((0, len(ctx.dem)), np.uint8), "keys": np.array([])}
    plans_l, keys_l = list(have["plans"]), list(have["keys"])
    seen = {(k, np.asarray(pl, np.uint8).tobytes()) for k, pl in zip(keys_l, plans_l)}
    added = 0
    for e, pl, v in zip(old["plans"], old_plans, pp):
        if e["kind"] != "gerrymander" or not e.get("pp_floor"):
            continue
        lv_old = old_lv["county" if e["county"] else "off"]
        if e["pp_floor"] not in lv_old:
            continue
        new_floor = levels[bool(e["county"])][lv_old.index(e["pp_floor"])]
        if v + 1e-9 >= new_floor:
            continue
        key = f"{e['target']}|{e['margin']}|{int(e['county'])}|{new_floor}"
        if (key, pl.tobytes()) in seen:
            continue
        seen.add((key, pl.tobytes()))
        plans_l.append(pl.copy()); keys_l.append(key); added += 1
    if added:
        np.savez_compressed(out_f, plans=np.asarray(plans_l, np.uint8).reshape(-1, len(ctx.dem)), keys=np.asarray(keys_l))
        print(f"[{chamber}] levels rose: {added} served maps fell below their level; listed for climbing back", flush=True)


def record_lost(code, chamber, out_dir, entries, plans, ctx, seats, profs, pc, split_cap, levels, fair_floor):
    """(user, 2026-12-24) A limit moved (a compactness level rose, or the county-split limit fell): every fair map and power
    gerrymander whose best map no longer meets its setting's limit, and whose replacement scores lower, is listed in
    data/build/<STATE>/lost_<chamber>.json; pipeline/optimize/search_lost.py searches just those settings again. (U.S. House seat
    gerrymanders: record_fallen, the scheduler and refine.)"""
    mf, bf = out_dir / f"optimized_{chamber}.json", out_dir / f"optimized_{chamber}.bin.gz"
    if not mf.exists() or not bf.exists():
        return
    old = json.loads(mf.read_text())
    if old.get("n_precincts") != len(ctx.dem) or old.get("seats") != seats:
        return
    with gzip.open(bf) as f:
        old_plans = np.frombuffer(f.read(), dtype=old.get("dtype", "uint8")).reshape(len(old["plans"]), len(ctx.dem))
    sup, sw = STATES[code]["chambers"][chamber].get("supermajority"), ctx.dem.sum() / ctx.tp.sum()

    def best_maps(es, pls, lv):  # {setting: (map, its limit's place on the scale)}
        out = {}
        for e, pl in zip(es, pls):
            if e.get("rank"):
                continue
            if e["kind"] in FAIR_KINDS:
                out[(e["kind"],)] = pl
            elif e["kind"] == "power":
                row = (lv or {}).get("county" if e["county"] else "off", [])
                if e.get("pp_floor") in row:
                    out[("power", e["target"], bool(e["county"]), row.index(e["pp_floor"]))] = pl
        return out

    def score(key, pl):
        s = np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)
        if key[0] == "power":
            import power
            return power.seat_units(s, key[1], sup, pc["swing_range"])
        return fair_value(key[0], s, sw, pc, fair_target(key[0], profs), plan=pl)

    before = best_maps(old["plans"], old_plans, old.get("pp_floor_levels"))
    after = best_maps(entries, plans, {"off": levels[False], "county": levels[True]})
    lost = []
    for key, pl in before.items():
        if key not in after or np.array_equal(pl, after[key]):
            continue
        pl = pl.astype(np.int64)
        m = plan_metrics([pl], seats, ctx)
        county = key[2] if key[0] == "power" else key[0].endswith("_county")
        floor = levels[county][key[3]] if key[0] == "power" else fair_floor.get(key[0], 0.0)
        if m["pp_mean"][0] + 1e-9 >= floor and not (county and m["county_splits"][0] > split_cap):
            continue  # (still allowed: replaced by a better map)
        was, now = score(key, pl), score(key, after[key].astype(np.int64))
        if now < was - 1e-6:
            lost.append({"setting": list(key), "was": round(float(was), 3), "now": round(float(now), 3)})
    if not lost:
        return
    f = BUILD_ROOT / code / f"lost_{chamber}.json"
    have = {json.dumps(x["setting"]): x for x in (json.loads(f.read_text()) if f.exists() else [])}
    for x in lost:
        have.setdefault(json.dumps(x["setting"]), x)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(list(have.values())))
    print(f"[{chamber}] a limit moved: {len(lost)} settings lost their map; listed for a new search (search_lost.py)", flush=True)


def _valid(plan, g, seats, tol):
    try:
        validate([plan], g, seats, tol, "candidate")
        return True
    except SystemExit:
        return False


def merge(code, chamber, folders, out_dir, plan_files=()):
    """Combine existing optimized outputs (no search). The proportional map comes from the first folder.
    plan_files: plans saved from the viewer's Draw tab (JSON); each competes in every gerrymander setting
    it is valid for, so a better drawn map becomes the best (and the old best may stay as an alternative)."""
    n = json.loads((WEB_ROOT / code / "precincts.json").read_text())["n"]
    cands = {"compact": [], "compact_county": [], "gerry": [], **{k: [] for k in FAIR_KINDS}}
    prov = {}
    for pf in plan_files:
        j = json.loads(Path(pf).read_text())
        if j.get("format") != "mander-plan" or j.get("state") != code or j.get("chamber") != chamber:
            raise SystemExit(f"{pf}: not a {code} {chamber} plan saved from the viewer")
        if j["n_precincts"] != n or len(j["assignment"]) != n or min(j["assignment"]) < 1:
            raise SystemExit(f"{pf}: needs every one of the {n} precincts assigned")
        cands["gerry"].append(np.asarray(j["assignment"], dtype=np.uint8))
        if j.get("credit"):  # e.g. maps polished from BDistricting's plans: served as "based on" that source
            prov[plan_key(cands["gerry"][-1])] = j["credit"]
        print(f"[{chamber}] added drawn plan {pf}")
    first = None
    for f in folders:
        meta = add_existing(cands, f, chamber, n, prov)
        if first is None:
            first = (f, meta)
    f, meta = first
    e = next(e for e in meta["plans"] if e["kind"] == "proportional")
    prop = (None, {key: e[key] for key in ("target_seats", "swing_range", "pp_floor") if key in e})
    extra = {key: v for key, v in meta.items() if key not in ("plans", "merged_from")}
    assemble(code, chamber, cands, prop, out_dir, extra, prov)
    if plan_files:
        report_submissions(code, chamber, plan_files, out_dir, n)


def attribute(code, chamber, entries, plans, pop, seats, prov, close=0.05):
    """Credit served maps to the people who drew them (web/public/data/<STATE>/submissions.json): a map identical
    to a submission gets "author"; a map derived from one (searched, tidied or refined from it: `prov`) or within
    `close` of one (share of residents in a different district) gets "based_on"."""
    for e, pl in zip(entries, plans):
        if plan_key(pl) in prov:
            e["based_on"] = prov[plan_key(pl)]
    data = WEB_ROOT
    index = data / "submissions.json"  # all states
    if not index.exists():
        return
    subs = []
    for r in json.loads(index.read_text()):
        if r.get("state") == code and r.get("chamber") == chamber and (data / r["plan"]).exists():
            a_ = np.asarray(json.loads((data / r["plan"]).read_text())["assignment"], dtype=np.int64)
            if len(a_) == len(pop):  # (a submission drawn before the units changed: not comparable)
                subs.append((r["author"], a_))
    if not subs:
        return
    for e, pl in zip(entries, plans):
        best = min(((plan_difference(sub, pl, pop, seats), who) for who, sub in subs), key=lambda x: x[0])
        if best[0] < 1e-9:
            e["author"] = best[1]
            e.pop("based_on", None)
        elif best[0] < close and "based_on" not in e:
            e["based_on"] = best[1]


def closest_settings(code, chamber, plan, target, cfg, ctx, seats, web):
    """{margin: highest floor level to sweep} for the gerrymander settings (party `target`, counties ignored) that
    `plan` holds, or doesn't hold but is close to (cfg "submission_followup"): at most `seats` margin seats short, or
    tied on margin seats but short on total seats, or tied on both with a tie-breaker gap of at most `value`."""
    th = cfg.get("submission_followup", {"seats": 1, "value": 0.05})
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
        served = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(meta["plans"]), -1)
    tw = tidy_from_meta(cfg, meta, served, ctx)
    a = np.asarray(plan, dtype=np.int64)
    share = np.bincount(a, ctx.dem, seats + 1)[1:] / np.bincount(a, ctx.tp, seats + 1)[1:]
    pp = polsby_popper(a, seats, ctx)
    cross = water_crossings(a, seats, ctx)
    levels = meta["pp_floor_levels"]["off"]
    gaps = []
    for e, pl in zip(meta["plans"], served):
        if e["kind"] != "gerrymander" or e.get("rank") or e["target"] != target or e["county"]:
            continue
        b = np.asarray(pl, dtype=np.int64)
        bs = np.bincount(b, ctx.dem, seats + 1)[1:] / np.bincount(b, ctx.tp, seats + 1)[1:]
        best = gerry_key(bs, target, e["margin"], polsby_popper(b, seats, ctx), tw, water_crossings(b, seats, ctx))
        mine = gerry_key(share, target, e["margin"], pp, tw, cross)
        if mine[:3] >= best[:3]:
            # it holds (or ties) this setting: search from it too, a quick run can often still improve a winner
            level = levels.index(e["pp_floor"]) if e["pp_floor"] in levels else 0
            gaps.append((e["margin"], level))
            continue
        seat_gap, total_gap, value_gap = best[0] - mine[0], best[1] - mine[1], best[2] - mine[2]
        close = (seat_gap > 0 and seat_gap <= th["seats"]) or (seat_gap == 0 and total_gap > 0) or \
            (seat_gap == 0 and total_gap == 0 and value_gap <= th["value"])
        if close:
            level = levels.index(e["pp_floor"]) if e["pp_floor"] in levels else 0
            gaps.append((e["margin"], level))
    focus = {}
    for margin, level in gaps:
        focus[margin] = max(focus.get(margin, 0), level)
    return focus


def report_submissions(code, chamber, plan_files, out_dir, n):
    """Print one line per submitted plan: the served settings now using it (best map or alternative), as
    SUBMISSION_RESULT <json> (read by the viewer's dev server to tell the user)."""
    meta = json.loads((out_dir / f"optimized_{chamber}.json").read_text())
    with gzip.open(out_dir / f"optimized_{chamber}.bin.gz") as fh:
        plans = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(meta["plans"]), n)
    pop = np.asarray(json.loads((WEB_ROOT / code / "precincts.json").read_text())["pop"], float)
    seats = meta["seats"]
    for pf in plan_files:
        sub = np.asarray(json.loads(Path(pf).read_text())["assignment"], dtype=np.int64)
        used = []
        for e, pl in zip(meta["plans"], plans):
            if plan_difference(sub, pl, pop, seats) < 1e-9:  # same plan (district numbers may differ)
                used.append({k: e.get(k) for k in ("kind", "target", "margin", "county", "pp_floor", "wins")} |
                            {"rank": e.get("rank", 0)})
        print("SUBMISSION_RESULT " + json.dumps({"file": str(pf), "settings": used}), flush=True)


def served_key(e, plan):
    """A served map in its setting: the same key before and after a run means the setting kept its map."""
    return (e["kind"], e.get("target"), e.get("margin"), e.get("county"), e.get("pp_floor"), plan_key(plan))


def tidy_up(code, chamber, folder, out_dir, steps, tmp=None, margins=None, compact=False, power_only=False, seconds=None, only=None,
            unchanged=None):
    """Re-polish every gerrymander in an optimized output under its own constraints with the tidy
    tie-breaker (safety of won seats, mean PP, PP of the least compact district; seats can't drop),
    pool the results with the folder's plans, select again and write to out_dir. compact=True: re-polish the most
    compact maps (plain and county-following) instead, e.g. after a change to the compactness measure; the
    gerrymanders' compactness levels are set from them at the merge. seconds: a quick search instead (user, 2026-12-24: 10 s per
    map after porting a rebuilt state's maps): each setting's own map, that long, with the regular search's weights. only: just these
    settings, "target|margin|county 0/1", without a compactness level (user, 2026-12-24: the settings trade_check.py flags).
    unchanged: served_key of the maps to leave alone (user, 2026-12-24: county-limit reruns touch up only what changed)."""
    st = STATES[code]
    cfg = st["optimize"]
    tol = st["chambers"][chamber]["pop_tolerance"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    meta = json.loads((folder / f"optimized_{chamber}.json").read_text())
    with gzip.open(folder / f"optimized_{chamber}.bin.gz") as f:
        sel = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), p["n"]).copy()
    own_tmp = tmp is None
    tmp = tmp or tempfile.mkdtemp(prefix="mander-tidy-")
    tw = tidy_from_meta(cfg, meta, sel, PlanContext(p, edges))
    bf = web / "piece_land_edges.json"
    base = dict(p=p, edges=edges, blocked=json.loads(bf.read_text()) if bf.exists() else [], tol=tol, seats=meta["seats"], burst_length=cfg["burst_length"], binary=rustrecom_binary(), tmp=tmp,
                chunk_steps=min(cfg["chunk_steps"], steps), level_max_steps=steps,
                min_improvement=cfg["min_improvement"], patience=cfg["patience"])
    if seconds:  # (short chunks: the time is checked between them)
        base.update(seconds=seconds, chunk_steps=500, patience=10**6)
        steps = 10**6
    jobs, rows = [], []
    for i, e in enumerate(meta["plans"]):
        if unchanged and served_key(e, sel[i]) in unchanged:
            continue
        if compact:
            if e["kind"] in ("compact", "compact_county"):
                obj = {"objective": "mander", "goal": "compact"}
                if e["kind"] == "compact_county":
                    obj.update({"county_col": "county", "split_penalty": 1.0})
                jid = f"compact|{e['kind']}|{e.get('rank', 0)}"
                jobs.append({**base, "id": jid, "objective": obj,
                             "region_weight": cfg["county_region_weight"] if e["kind"] == "compact_county" else 0,
                             "start": sel[i].copy(), "max_steps": steps, "seed": 60000 + 100 * len(jobs)})
                rows.append((jid, i))
            continue
        if e["kind"] == "power" and not margins:
            # power gerrymanders (trial): the same re-polish, the power score (seat units) in place of the seat score
            import power
            ch_ = st["chambers"][chamber]
            obj = {"objective": "mander", **power.objective(e["target"], meta["seats"], ch_["supermajority"],
                                                             cfg["proportional"]["swing_range"]),
                   "pp_floor": e["pp_floor"], "pp_weight": tw["pp_mean"], "pp_cap": tw.get("pp_cap", 0.0),
                   "pp_zero": tw.get("pp_zero", 0.0),
                   "water_weight": tw.get("water", 0.0) if has_water(cfg, p, edges) else 0.0,
                   "water_cap": tw.get("water_cap", 1.0), "water_cap_min": tw.get("water_cap_min", 0.0)}
            if e["county"]:
                obj.update({"county_col": "county"}, max_splits=meta["county_split_cap"])
            jid = f"final|power|{e['target']}|{int(e['county'])}|{e['pp_floor']}|{e.get('rank', 0)}"
            jobs.append({**base, "id": jid, "objective": obj,
                         "region_weight": cfg["county_region_weight"] if e["county"] else 0,
                         "start": sel[i].copy(), "max_steps": steps, "seed": 70000 + 100 * len(jobs)})
            rows.append((jid, i))
            continue
        if power_only or e["kind"] != "gerrymander" or (margins and not any(abs(e["margin"] - m) < 1e-9 for m in margins)):
            continue  # (power_only: a power run re-polishes only the power maps)
        obj = {"objective": "mander", "goal": "seats", "target": e["target"], "margin": e["margin"],
               "pp_floor": e["pp_floor"], "progress_weight": 0.0, "packing_weight": 0.0,
               "safety_weight": tw["safety"], "line_safety": 1, "safety_per_seat": 0,
               "pp_weight": tw["pp_mean"], "pp_cap": tw.get("pp_cap", 0.0), "pp_zero": tw.get("pp_zero", 0.0),
               "water_weight": tw.get("water", 0.0) if has_water(cfg, p, edges) else 0.0,
               "water_cap": tw.get("water_cap", 1.0), "water_cap_min": tw.get("water_cap_min", 0.0)}
        if seconds:
            if e.get("rank") or (only and (e["pp_floor"] or f"{e['target']}|{e['margin']}|{int(e['county'])}" not in only)):
                continue
            obj.update({f"{k}_weight": cfg["seat_weights"][k] for k in ("progress", "safety", "packing")})
        if e["county"]:
            obj.update({"county_col": "county"}, max_splits=meta["county_split_cap"])
        jid = f"final|{e['target']}|{e['margin']}|{int(e['county'])}|{e['pp_floor']}|{e.get('rank', 0)}"
        jobs.append({**base, "id": jid, "objective": obj,
                     "region_weight": cfg["county_region_weight"] if e["county"] else 0,
                     "start": sel[i].copy(), "max_steps": steps, "seed": 70000 + 100 * len(jobs)})
        rows.append((jid, i))
    if unchanged is not None:
        print(f"[{chamber}] final tidy-up: {len(jobs)} changed maps", flush=True)
        if not jobs:
            return
    res = run_all(jobs, f"{chamber}/{'compact maps' if compact else 'final'} tidy-up")
    tidied = sel.copy()
    for jid, i in rows:
        tidied[i] = res[jid][0][1]
    tdir = Path(tempfile.mkdtemp(prefix="mander-tidied-"))
    with gzip.open(tdir / f"optimized_{chamber}.bin.gz", "wb") as f:
        f.write(tidied.tobytes())
    (tdir / f"optimized_{chamber}.json").write_text(json.dumps(meta))
    merge(code, chamber, [folder, tdir], out_dir)
    shutil.rmtree(tdir)
    if own_tmp:
        shutil.rmtree(tmp)


def optimize(code, chamber, quick=False, out_dir=None, keep_existing=True, reuse_base=False, pack_first=False,
             pass_no=0, only_submissions=False, only_base=False, weights=None, targets=("rep", "dem"),
             county_modes=(False, True), coarse_units=0, submission=None, budget_factor=1.0, only_margins=None,
             experiment=None, power_only=False):
    experiment = experiment or {}  # gerrymander search experiments: {"loose_tol": 0.2, "hops": 3}
    st = STATES[code]
    cfg = st["optimize"]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    mprof = minority_profile(code, chamber, seats)
    if mprof is not None:  # (minority searches read each group's voting-age population from the graph)
        p["grp"] = {"g_vap": mprof["vap"].tolist(), **{"g_" + c: x.tolist() for c, x in zip(GROUP_COLS, mprof["g"])}}
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    with gzip.open(web / f"ensemble_{chamber}.bin.gz") as f:
        ens = np.frombuffer(f.read(), dtype=np.uint8).reshape(-1, p["n"])
    if seats < 2:
        print(f"[{chamber}] a single at-large district: nothing to optimize", flush=True)
        return
    # budgets scale with the map's complexity: fewer districts -> fewer steps and restarts (a 2-district
    # state has little to search); the reference is cfg["scale_reference_seats"] (NC's 14 U.S. House seats)
    # search effort grows with the number of districts (more pairs to re-split) and, more slowly, with precincts per
    # district (more ways to draw each one; merged-unit searches count merged units): factor = seats / reference x
    # sqrt(units per district / reference), between min_factor and max_factor; NC's U.S. House is 1
    sc = cfg.get("scale", {"reference_seats": seats, "min_factor": 1.0})
    units = min(p["n"] / seats, coarse_units or p["n"] / seats)
    factor = (seats / sc["reference_seats"]) * math.sqrt(units / sc.get("reference_units", units))
    factor = min(sc.get("max_factor", 1.0), max(sc["min_factor"], factor)) * budget_factor
    print(f"[{chamber}] search effort x{factor:.2f} ({seats} districts, ~{units:.0f} units each)", flush=True)
    scaled = lambda x: max(1_000, int(round(x * factor / 1_000)) * 1_000)  # noqa: E731
    by_seats = lambda r: max(1, min(r, math.ceil(seats / 4)))  # noqa: E731  (1 restart per 4 districts, capped)
    steps = 4_000 if quick else scaled(cfg["steps"][chamber])
    restarts = 2 if quick else by_seats(cfg["restarts"])
    gerry_restarts = 1 if quick else by_seats(cfg["gerry_restarts"])
    county_restarts = 1 if quick else min(gerry_restarts, cfg.get("county_restarts", {}).get(chamber, gerry_restarts))
    search = dict(max_steps=steps, chunk_steps=2_000 if quick else scaled(cfg["chunk_steps"]),
                  level_max_steps=2_000 if quick else scaled(cfg["level_max_steps"]),
                  min_improvement=cfg["min_improvement"], patience=1 if quick else cfg["patience"])
    # base maps (compact, county compact, competitive, proportional), rules of 2026-12-04 (MANDER_BASE_RULES=old: the
    # earlier ones, for comparisons): twice the starts; chunks of 2,000 x factor steps (factor < 1) or 2,000 steps,
    # stopping after floor(4.5) = 4 (factor < 1) or floor(4.5 x factor) chunks in a row that improve the score by
    # under 0.1% (halved chunks, 1.5 x the stopping count; 0.1% of the score, not 0.001: 2026-12-04); the step budget
    # unchanged
    new_base = os.environ.get("MANDER_BASE_RULES", "new") != "old"
    base_restarts = 2 * restarts if new_base else restarts
    base_search = {}
    if new_base and not quick:
        base_search = dict(chunk_steps=max(1, int(2_000 * factor)) if factor < 1 else 2_000,
                           patience=int(math.floor(4.5)) if factor < 1 else int(math.floor(4.5 * factor)),
                           min_improvement=1e-3, min_improvement_rel=1e-3)
    polish_steps = 2_000 if quick else scaled(cfg["polish_steps"])
    final_polish_steps = 2_000 if quick else scaled(cfg["final_polish_steps"])
    # pack_first: True (both parties), False (neither), or an iterable of parties ("dem", "rep")
    pack_parties = {"dem", "rep"} if pack_first is True else set(pack_first or ())
    pack_first_steps = (2_000 if quick else scaled(cfg["pack_first_steps"])) if pack_parties else 0
    print(f"[{chamber}] {seats} districts: budget factor {factor:.2f}, {steps:,} steps per search, restarts "
          f"{restarts} (base) / {gerry_restarts} (gerrymanders) / {county_restarts} (county mode)", flush=True)
    sw = {**cfg["seat_weights"], **(weights or {})}  # --weights overrides (experiments)
    seat_weights = {"progress_weight": sw["progress"], "safety_weight": sw["safety"], "line_safety": 1,
                    "packing_weight": sw["packing"]}
    for k in ("unpack", "spread", "smooth", "soft"):  # experimental terms (off unless given)
        if sw.get(k):
            seat_weights[f"{k}_weight"] = sw[k]
    if sw.get("focus"):  # targeted proposals: skip unpromising district pairs with this probability
        seat_weights["focus"] = sw["focus"]
    water_weight, water_cap, water_cap_min = sw.get("water", 0.0), sw.get("water_cap", 1.0), sw.get("water_cap_min", 0.0)
    if not has_water(cfg, p, edges):
        water_weight = 0.0  # no water links: skip the per-step land-piece count
    # partisan starting points: each party's most favorable random plans (by seats, then expected seats)
    est = json.loads((web / f"ensemble_{chamber}_stats.json").read_text())
    order = np.lexsort((np.array(est.get("expected_seats", est.get("swing_seats", est["lean"]))), np.array(est["dem_seats"])))
    # extra passes (pass_no > 0) take the next most favorable plans and different seeds, so pooled
    # reruns explore differently
    lo, hi = 4 * pass_no, 4 * pass_no + 4
    partisan_starts = {"dem": [ens[k] for k in order[::-1][lo:hi]], "rep": [ens[k] for k in order[lo:hi]]}
    # AI first guesses (pipeline/archive/ai_seed.py), if present, replace each party's 4th start
    ai_path = BUILD_ROOT / code / f"ai_starts_{chamber}.npz"
    ai_used = []
    if ai_path.exists() and not quick:
        ai = np.load(ai_path)
        for t in ("dem", "rep"):
            if t in ai.files and len(partisan_starts[t]) >= 4:
                partisan_starts[t][3] = ai[t].astype(np.uint8)
                ai_used.append(t)
        print(f"[{chamber}] AI starting maps used for: {', '.join(ai_used) or 'none'}", flush=True)
    binary = rustrecom_binary()
    dem_share = ctx.dem.sum() / ctx.tp.sum()
    prop_seats = round(dem_share * seats)
    tmp = tempfile.mkdtemp(prefix="mander-opt-")
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
    # (no enacted plan: a random plan takes its place as a starting point)
    enacted_start = np.asarray(ens[0], dtype=np.int64)
    if enacted is not None:
        try:
            enacted_start = repair_plan(enacted, g, seats, tol, seed=7, label=chamber)
        except SystemExit as err:  # (MA house, 2026-12-21: ~17 units per district, one could not be balanced)
            print(f"{err}: the enacted map is no starting point, a random map takes its place", flush=True)
    # plans submitted from the viewer's Draw tab (data/submissions/<STATE>/<chamber>*.json): extra starting
    # points for gerrymander sweeps of the party they favor (more Democratic seats than the median random
    # plan -> Democratic sweeps), so a good drawn map seeds the searches at every compactness floor
    submissions = []
    sub_dir = SUBMISSIONS_ROOT / code
    sub_paths = [Path(submission)] if submission else (sorted(sub_dir.glob(f"{chamber}*.json")) if sub_dir.exists() else [])
    for path in sub_paths:
        j = json.loads(path.read_text())
        if j.get("format") != "mander-plan" or j.get("chamber") != chamber or len(j["assignment"]) != p["n"] \
                or min(j["assignment"]) < 1:
            print(f"[{chamber}] skipping submission {path.name} (not a complete {chamber} plan)", flush=True)
            continue
        plan = repair_plan(np.asarray(j["assignment"]), g, seats, tol, seed=11, label=f"{chamber} {path.stem}")
        dem_seats = plan_metrics([plan], seats, ctx)["dem_seats"][0]
        favored = "dem" if dem_seats >= np.median(est["dem_seats"]) else "rep"
        submissions.append((path.stem, plan, favored, j.get("author") or "a user"))
        print(f"[{chamber}] submission {path.name}: {int(dem_seats)} D seats; seeds {favored} gerrymander sweeps", flush=True)
    if only_submissions and not submissions:
        raise SystemExit(f"no submissions in {sub_dir} for {chamber}")
    focus = None  # quick run from one submission: only the settings it is closest to winning
    if submission and submissions and (web / f"optimized_{chamber}.json").exists():
        focus = closest_settings(code, chamber, submissions[0][1], submissions[0][2], cfg, ctx, seats, web)
        print(f"[{chamber}] closest settings to win (margin, floor level): {sorted(focus.items())}", flush=True)
        if not focus:  # not close to any of the site's maps: no quick run (the dev server then drops the submission)
            print("SUBMISSION_FOLLOWUP " + json.dumps({"ran": False, "credited": 0}), flush=True)
            return
    bf = web / "piece_land_edges.json"  # links no district may rely on: the search leaves them out, as the random maps do
    blocked = set(json.loads(bf.read_text())) if bf.exists() else set()
    coarse = None
    if coarse_units:
        keep = [k for k in range(len(edges)) if k not in blocked]  # merged units never join across a blocked link
        cp, cedges, cwater, f2c = coarsen(p, [edges[k] for k in keep], water_edge_mask(p, len(edges))[keep], seats, tol,
                                          coarse_units)
        coarse = {"p": cp, "edges": cedges, "water": cwater, "f2c": f2c}
        print(f"[{chamber}] searching on {cp['n']:,} merged units ({p['n']:,} precincts; ~{coarse_units} per district, "
              f"each <= {tol:.0%} of a district's population)", flush=True)
    base = dict(p=p, edges=edges, blocked=sorted(blocked), tol=tol, seats=seats, coarse=coarse, burst_length=cfg["burst_length"], binary=binary, tmp=tmp,
                water_weight=water_weight, water_cap=water_cap, water_cap_min=water_cap_min,
                seed_offset=1_000_003 * pass_no, **search)
    county_obj = {"county_col": "county"}
    rw = cfg["county_region_weight"]

    # ---------------- stage 1: base maps (or reuse them from the existing output)
    out_dir = out_dir or web
    kinds = {
        "compact": ({"goal": "compact"}, 0),
        "compact_county": ({"goal": "compact", **county_obj, "split_penalty": 1.0}, rw),
    }  # (competitive comes with the gerrymanders: its compactness level needs the most compact map)
    best = {}
    # the live site's old maps on a rebuilt state's units, unrepaired (trial_translate.py PORT_RAW=1): each kind's old
    # map is an extra start for that kind's search (the search repairs it first), so the old structure carries over
    ported = {}
    pf_ = web / f"ported_{chamber}.npz"
    if pf_.exists() and os.environ.get("MANDER_NO_PORTED") != "1":  # (MANDER_NO_PORTED=1: tests from scratch)
        z = np.load(pf_)
        for pl, tg in zip(z["plans"], z["tags"]):
            ported.setdefault(str(tg), []).append(pl.astype(np.int64))
        print(f"[{chamber}] old maps as starts: " + ", ".join(f"{k} {len(v)}" for k, v in sorted(ported.items())
                                                             if "|" not in k), flush=True)
    if reuse_base:
        meta0 = json.loads((web / f"optimized_{chamber}.json").read_text())
        with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
            plans0 = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta0["plans"]), p["n"])
        for e, plan in zip(meta0["plans"], plans0):
            if e["kind"] in ("compact", "compact_county", "fewest_splits") + FAIR_KINDS and e["kind"] not in best:
                best[e["kind"]] = plan.copy()
                if e["kind"] == "proportional":
                    reused_prop = (plan.copy(), {k: e[k] for k in ("target_seats", "swing_range", "pp_floor") if k in e})
        print(f"[{chamber}] reusing base maps from {web}", flush=True)
    else:
        jobs = []
        if new_base:
            # compact starts: random maps from the more compact half of the random maps (by the site's compactness)
            ens_pp = plan_metrics(ens.astype(np.int64), seats, ctx)["pp_mean"]
            top_half = np.argsort(-ens_pp)[: max(1, len(ens) // 2)]
            pick = np.random.default_rng(17 + pass_no).choice(top_half, size=min(base_restarts, len(top_half)), replace=False)
            compact_starts = [ens[int(i)] for i in pick]
        for kind, (obj, region) in kinds.items():
            for r in range(base_restarts):
                o = {"objective": "mander", **obj}
                start = ens[r * 97 % len(ens)]
                if new_base:
                    o.update(water_weight=0.0, target_first="compact")  # no water term; least compact district first
                    start = compact_starts[r % len(compact_starts)]
                jobs.append({**base, **base_search, "id": f"{kind}#{r}", "objective": o,
                             "region_weight": region, "start": start, "seed": 1000 * r + 17})
            for q, pl in enumerate(ported.get(kind, [])):
                jobs.append({**base, "id": f"{kind}#old{q}", "objective": {"objective": "mander", **obj},
                             "region_weight": region, "start": pl, "seed": 3000 + 100 * q,
                             "fallback_start": ens[q * 97 % len(ens)]})
        t_base = time.time()
        if os.environ.get("MANDER_REUSE_COMPACT") == "1":
            # (tests) the compact maps the state already serves, no compact search: the fair maps' levels and starts
            # come from them
            meta_s = json.loads((web / f"optimized_{chamber}.json").read_text())
            with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
                plans_s = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(meta_s["plans"]), p["n"])
            res = {}
            for kind in kinds:
                k_ = next(i for i, e in enumerate(meta_s["plans"]) if e["kind"] == kind and not e.get("rank"))
                res[f"{kind}#served"] = [(None, plans_s[k_].copy(), 0.0)]
            run_all.steps = {}
        else:
            res = run_all(jobs, f"{chamber}/base")
        base_seconds = round(time.time() - t_base, 1)
        base_steps = dict(run_all.steps)
        base_ids = {kind: [j for j in res if j.startswith(kind + "#")] for kind in kinds}
        base_results = {kind: [res[j][0][1] for j in base_ids[kind]] for kind in kinds}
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
    # (2026-12-22) the served fewest-splits map sets the limit, as it does when maps are picked (it was the compact county
    # map's splits here, so searches made county maps over the limit the pick then dropped)
    if "fewest_splits" not in best and (web / f"optimized_{chamber}.json").exists():
        meta_f = json.loads((web / f"optimized_{chamber}.json").read_text())
        i_f = next((i for i, e in enumerate(meta_f["plans"]) if e["kind"] == "fewest_splits" and not e.get("rank")), None)
        if i_f is not None:
            with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
                best["fewest_splits"] = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(meta_f["plans"]), p["n"])[i_f].copy()
    if "fewest_splits" in best:
        min_splits = min(min_splits, int(plan_metrics([best["fewest_splits"]], seats, ctx)["county_splits"][0]))
    split_cap = split_limit(min_splits, cfg, seats)
    print(f"[{chamber}] most compact PP {max_pp:.3f}; county-following PP {max_pp_county:.3f} "
          f"with {min_splits} splits (county-mode cap {split_cap})", flush=True)

    # ---------------- stage 2: gerrymanders
    base_pp = random_baseline(code, chamber, seats, ctx)

    def floors(top):  # no floor, plus levels on the scale from the mean random map (0%) to the most compact (100%)
        return [0.0] + [round(base_pp + fr * (top - base_pp), 4) for fr in cfg["pp_floor_fractions"]]

    levels = {False: floors(max_pp), True: floors(max_pp_county)}
    # county mode starts from the best county-following gerrymander on file for the same party and margin (user, 2026-12-24;
    # before: the party-neutral most compact county-following map, now only without one, and for further restarts)
    county_start = {}
    mf = web / f"optimized_{chamber}.json"
    if keep_existing and True in county_modes and mf.exists():
        mj = json.loads(mf.read_text())
        with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
            arr = np.frombuffer(fh.read(), dtype=mj.get("dtype", "uint8"))
        if arr.size == len(mj["plans"]) * p["n"]:
            arr = arr.reshape(len(mj["plans"]), p["n"])
            for i, e in enumerate(mj["plans"]):
                if e["kind"] == "gerrymander" and e["county"] and not e.get("rank") and e["pp_floor"] == 0:
                    county_start[(e["target"], e["margin"])] = arr[i].astype(np.int64)
        print(f"[{chamber}] county mode: {len(county_start)} searches start from the saved county-following gerrymanders", flush=True)
    # county-limit reruns (--reuse-base --county-modes 1; user, 2026-12-24): a setting whose saved maps already win the most
    # seats the votes allow (vote_bound) at every compactness level is not searched, and the final tidy-up below
    # re-polishes only the maps this run changed
    limit_rerun = reuse_base and keep_existing and not power_only and not only_base and not only_submissions \
        and mf.exists() and [bool(c) for c in county_modes] == [True]
    full, before = set(), None
    if limit_rerun:
        with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
            arr_b = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(mj["plans"]), p["n"])
        before = {served_key(e, pl) for e, pl in zip(mj["plans"], arr_b)}
        for t_, bounds in mj.get("vote_bound", {}).items():
            for m_, top_ in bounds.items():
                won = {e["pp_floor"]: e["wins"] for e in mj["plans"] if e["kind"] == "gerrymander" and e["county"]
                       and not e.get("rank") and e["target"] == t_ and abs(e["margin"] - float(m_)) < 1e-9}
                # (wins and bounds are saved to two decimals)
                if set(levels[True]) <= set(won) and all(w >= top_ - 0.005 for w in won.values()):
                    full.add((t_, float(m_)))
        print(f"[{chamber}] {len(full)} county settings already at their seat ceiling, not searched", flush=True)
    jobs = []
    for target in (() if only_base else targets):
        for margin in [m for m in margins_for(cfg, seats) if only_margins is None or m in only_margins]:
            for county in county_modes:
                if (target, float(margin)) in full:
                    continue
                obj = {"objective": "mander", "goal": "seats", "target": target, "margin": margin, **seat_weights}
                if county:
                    obj.update(county_obj, max_splits=split_cap)
                # one job per starting point, each sweeping the compactness floor upward. Ignoring
                # counties: the party's most favorable random plans. County mode: the saved county-following
                # gerrymander (random plans split far more counties than the cap allows).
                saved = county_start.get((target, margin))
                starts = ([saved] if saved is not None else []) + [best["compact_county"]] if county else partisan_starts[target]
                for si, (name, plan, favored, _author) in enumerate(submissions):
                    if county or favored != target:
                        continue  # county mode starts from the county-following map (submissions split many counties)
                    if focus is not None and margin not in focus:
                        continue
                    sweep = levels[False] if focus is None else levels[False][:focus[margin] + 1]
                    jobs.append({**base, "id": f"gerry|{target}|{margin}|0#sub{si}", "objective": obj,
                                 "polish_steps": polish_steps,
                                 "pack_first_steps": pack_first_steps if target in pack_parties else 0,
                                 "levels": sweep, "region_weight": 0,
                                 "start": plan, "seed": 7000 + 1000 * len(jobs), **experiment})
                for r in range(0 if only_submissions else (county_restarts if county else gerry_restarts)):
                    ai_start = (not county) and target in ai_used and r % len(starts) == 3
                    jobs.append({**base, "id": f"gerry|{target}|{margin}|{int(county)}#{r}" + ("ai" if ai_start else ""),
                                 "objective": obj,
                                 "polish_steps": polish_steps,
                                 "pack_first_steps": pack_first_steps if target in pack_parties else 0,
                                 "levels": levels[county], "region_weight": rw if county else 0,
                                 "start": starts[r % len(starts)], "seed": 5000 + 1000 * len(jobs), **experiment})
    # power gerrymanders (trial; chambers with a "supermajority" in states.py): the chance of holding power (power.py), per
    # party and county setting, each search sweeping the compactness levels. Starts: the served gerrymanders of that party
    # and county setting at no compactness level (one per seat setting), plus the party's most favorable random plans
    # (ignoring counties) or the county-following compact map (county mode)
    sup = ch.get("supermajority")
    if power_only and sup:
        import power
        meta_on = json.loads((web / f"optimized_{chamber}.json").read_text())
        with gzip.open(web / f"optimized_{chamber}.bin.gz") as fh:
            plans_on = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(meta_on["plans"]), p["n"])
        # MANDER_POWER_LEVELS="rep|0|3,dem|1|2" (user, 2026-12-26: search only the levels that lost their map): party|county|level;
        # each is searched at that compactness level alone, from the maps ever served closest under it that no other
        # beats on both chance of power and compactness
        only_lv = [x.split("|") for x in os.environ.get("MANDER_POWER_LEVELS", "").split(",") if x]
        if only_lv:
            pw = np.asarray(p["pop"], float)
            ever = [pl for pl in load_archive(code, chamber, p["n"]) if pl.min() >= 1 and pl.max() == seats and
                    np.abs(np.bincount(pl, weights=pw, minlength=seats + 1)[1:] / (pw.sum() / seats) - 1).max() <= tol + 1e-9]
            mt = plan_metrics(ever, seats, ctx)
        for t_, c_, l_ in only_lv:
            county, floor = c_ == "1", levels[c_ == "1"][int(l_)]
            obj = {"objective": "mander", **power.objective(t_, seats, sup, cfg["proportional"]["swing_range"])}
            if county:
                obj.update(county_obj, max_splits=split_cap)
            val = [power.seat_units(np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] /
                                    np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9),
                                    t_, sup, cfg["proportional"]["swing_range"]) for pl in ever]
            front, top = [], -1e18
            for k in np.argsort(-np.asarray(mt["pp_mean"])):  # (most compact first: kept if better than every more compact one)
                if mt["pp_mean"][k] + 1e-9 >= floor or (county and mt["county_splits"][k] > split_cap) or val[k] <= top:
                    continue
                if _valid(ever[k], g, seats, tol):
                    front.append(int(k))
                    top = val[k]
            for r, k in enumerate(front[:3]):
                print(f"[{chamber}] {t_} county {int(county)} level {floor}: from a map at {mt['pp_mean'][k]:.4f}, score {val[k]:.1f}", flush=True)
                jobs.append({**base, "id": f"power|{t_}|{int(county)}#L{l_}-{r}", "objective": obj, "levels": [floor],
                             "region_weight": rw if county else 0, "start": ever[k].astype(np.uint8), "seed": 8000 + 1000 * len(jobs)})
        for target in () if only_lv else targets:
            for county in county_modes:
                obj = {"objective": "mander", **power.objective(target, seats, sup, cfg["proportional"]["swing_range"])}
                if county:
                    obj.update(county_obj, max_splits=split_cap)
                on = [plans_on[i] for i, e in enumerate(meta_on["plans"]) if e["kind"] == "gerrymander"
                      and e["target"] == target and bool(e["county"]) == county and not e.get("rank")
                      and e["pp_floor"] == 0]
                starts = on + ([best["compact_county"]] if county else list(partisan_starts[target]))
                if os.environ.get("MANDER_FAIR_NEAR") in ("1", "only"):  # (search_lost.py: also the best map ever served, at any compactness)
                    pw, over = np.asarray(p["pop"], float), (lambda sp: max(0, sp - split_cap) if county else 0)
                    ever = [pl for pl in load_archive(code, chamber, p["n"]) if pl.min() >= 1 and pl.max() == seats and
                            np.abs(np.bincount(pl, weights=pw, minlength=seats + 1)[1:] / (pw.sum() / seats) - 1).max() <= tol + 1e-9]
                    spl = plan_metrics(ever, seats, ctx)["county_splits"] if ever else []
                    val = [power.seat_units(np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] /
                                            np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9),
                                            target, sup, cfg["proportional"]["swing_range"]) - over(sp) for pl, sp in zip(ever, spl)]
                    top = next((ever[int(k)] for k in np.argsort(-np.asarray(val)) if _valid(ever[int(k)], g, seats, tol)), None) if ever else None
                    if top is not None:
                        starts = [top.astype(np.uint8)] + (starts if os.environ["MANDER_FAIR_NEAR"] == "1" else [])
                for r, st_ in enumerate(starts):
                    jobs.append({**base, "id": f"power|{target}|{int(county)}#{r}", "objective": obj,
                                 "levels": levels[county], "region_weight": rw if county else 0,
                                 "start": st_, "seed": 8000 + 1000 * len(jobs)})
        print(f"[{chamber}] {len(jobs)} power searches", flush=True)
    # match seats to the vote (proportional across uniform swings) and highly competitive, each plain and
    # county-following: searched with the tie-breakers every setting shares (compactness, detached pieces) and the
    # fair settings' compactness level (cfg proportional pp_fraction, on the levels' scale)
    pc = cfg["proportional"]
    t_fair = time.time()
    tw_fair = absolute_tidy(cfg["tidy_weights"], max_pp, base_pp)
    shared = {"pp_weight": tw_fair["pp_mean"], "pp_cap": tw_fair["pp_cap"], "pp_zero": tw_fair.get("pp_zero", 0.0),
              "water_weight": tw_fair.get("water", 0.0),
              "water_cap": tw_fair.get("water_cap", 1.0), "water_cap_min": tw_fair.get("water_cap_min", 0)}
    prop_floor = round(base_pp + pc["pp_fraction"] * (max_pp - base_pp), 4)
    profs_run = profile_targets(code, chamber, seats, ctx)
    _on_file = {}

    def on_file_closest(kind, tgt, floor, cap, k):
        """The k maps in the output file with the best `kind` score (fair_value against `tgt`), distinct, at mean PP
        >= floor and (cap not None) at most cap county splits."""
        if "plans" not in _on_file:
            fj = out_dir / f"optimized_{chamber}.json"
            if not fj.exists():
                _on_file["plans"] = []
            else:
                mj = json.loads(fj.read_text())
                with gzip.open(out_dir / f"optimized_{chamber}.bin.gz") as fb:
                    arr = np.frombuffer(fb.read(), dtype=mj.get("dtype", "uint8")).reshape(len(mj["plans"]), p["n"])
                seen_, uniq_ = set(), []
                for pl in arr:
                    h = pl.tobytes()
                    if h not in seen_:
                        seen_.add(h)
                        uniq_.append(pl.astype(np.int64))
                _on_file["plans"] = uniq_
                _on_file["metrics"] = plan_metrics(uniq_, seats, ctx) if uniq_ else None
        pls = _on_file["plans"]
        if not pls or tgt is None:
            return []
        mf = _on_file["metrics"]
        scored = []
        for j, pl in enumerate(pls):
            if mf["pp_mean"][j] + 1e-9 < floor or (cap is not None and mf["county_splits"][j] > cap):
                continue
            s_ = np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / \
                np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)
            scored.append((fair_value(kind, s_, dem_share, pc, tgt, plan=pl), j))
        scored.sort(reverse=True)
        return [pls[j] for _, j in scored[:k]]

    def near_miss(kind, tgt):
        """MANDER_FAIR_NEAR=1 (user, 2026-12-24: fair maps lost when a compactness minimum or county limit moved): the best
        map ever served for `kind`, at any compactness; county version: each split over the limit costs one point.
        The search starts there and climbs back to the limits (soft_floor). "only": a rescue, that one start and no other
        (user, 2026-12-24: rescue old maps, don't search anew)."""
        if os.environ.get("MANDER_FAIR_NEAR") not in ("1", "only") or kind.startswith("minority"):
            return []
        if "ever" not in _on_file:
            pw = np.asarray(p["pop"], float)
            tot = pw.sum() / seats
            ok = [pl for pl in load_archive(code, chamber, p["n"]) if pl.min() >= 1 and pl.max() == seats
                  and np.abs(np.bincount(pl, weights=pw, minlength=seats + 1)[1:] / tot - 1).max() <= tol + 1e-9]
            _on_file["ever"] = (ok, plan_metrics(ok, seats, ctx)["county_splits"] if ok else [])
        best_v, best_pl = -1e18, None
        for pl, sp in zip(*_on_file["ever"]):
            s_ = np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / \
                np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)
            v = fair_value(kind, s_, dem_share, pc, tgt, plan=pl) - (max(0, sp - split_cap) if kind.endswith("_county") else 0)
            if v > best_v and _valid(pl, g, seats, tol):
                best_v, best_pl = v, pl
        return [] if best_pl is None else [np.asarray(best_pl, dtype=np.int64)]

    def minority_starts(kind, tgt, floor, county, rand_vals):
        """Starts for the minority searches (user, 2026-12-22; the default since 2026-12-24): one pool -- the maps
        on file (any kind; at the setting's compactness level, county version within the split cap), the enacted map
        and the random maps -- ranked by the minority score, best first, each start at least MINORITY_START_DIFF of
        residents different from the starts already taken. Plain version: the best county-respecting map on file
        (within the split cap; at any compactness, the search climbs to the level -- user, 2026-12-24) is one of the
        starts, never the only one."""
        on_file_closest(kind, tgt, floor, None, 0)  # (reads the output file once)
        pls, mf = _on_file.get("plans", []), _on_file.get("metrics")
        pop = np.asarray(p["pop"], dtype=float)

        def score(pl):
            s_ = np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / \
                np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)
            return fair_value(kind, s_, dem_share, pc, tgt, plan=pl)

        cands, county_pick = [], None  # (score, source, plan)
        for j, pl in enumerate(pls):
            low = mf["pp_mean"][j] + 1e-9 < floor
            within = mf["county_splits"][j] <= split_cap
            if (low or not within) if county else (low and not within):
                continue
            c = (score(pl), "on file", pl)
            if not low:
                cands.append(c)
            if not county and within and (county_pick is None or c[0] > county_pick[0]):
                county_pick = c
        cands.append((score(enacted_start), "enacted", enacted_start))
        cands += [(v, "random", pl) for v, pl in zip(rand_vals, ens)]
        cands.sort(key=lambda c: -c[0])
        taken = [county_pick] if county_pick is not None else []
        for c in cands:
            if len(taken) >= base_restarts:
                break
            if all(plan_difference(c[2], t[2], pop, seats) >= MINORITY_START_DIFF for t in taken):
                taken.append(c)
        print(f"[{chamber}] {kind} starts: " + ", ".join(f"{src} {v:.2f}" for v, src, _ in taken)
              + (f" (only {len(taken)} at least {MINORITY_START_DIFF:.0%} apart: repeated)" if len(taken) < base_restarts else ""),
              flush=True)
        return [np.asarray(taken[r % len(taken)][2], dtype=np.int64) for r in range(base_restarts)]
    only_fair = [k for k in os.environ.get("MANDER_FAIR_ONLY", "").split(",") if k]  # (tests: only these fair kinds)
    for kf, kind in enumerate(FAIR_KINDS):
        if reuse_base and not only_fair:  # (MANDER_FAIR_ONLY with --reuse-base: only those fair searches, user 2026-12-21)
            break
        if only_fair and kind not in only_fair:
            continue
        county = kind.endswith("_county")
        ff = fair_fraction(pc, kind)
        floor = 0.0 if ff is None else round(base_pp + ff * ((max_pp_county if county else max_pp) - base_pp), 4)
        typ_run = fair_target(kind, profs_run)
        if (profile_base(kind) or kind.startswith("minority")) and typ_run is None:
            continue  # (no random maps yet; minority: not on for this state)
        goal = fair_goal(kind, pc, typ_run)
        obj = {"objective": "mander", **goal, "pp_floor": floor, **shared}
        if county:
            obj.update(county_obj, max_splits=split_cap)
        if new_base:
            # targeted first move for the kind; below the level the kind's score still counts (soft), then a strict
            # finish. Starts: plain -- the most compact map twice, the rest the random maps best for the kind's score;
            # county -- the county compact map for half, the best random maps for the other half. No enacted plan.
            # (Typical has no targeted first move yet: random first moves)
            obj.update(soft_floor=True)
            if not profile_base(kind) and not kind.startswith("minority"):
                obj.update(target_first="competitive" if kind.startswith("competitive") else "proportional")
            vals = []
            for pl in ens:
                s_ = np.bincount(pl, weights=ctx.dem, minlength=seats + 1)[1:] / \
                    np.maximum(np.bincount(pl, weights=ctx.tp, minlength=seats + 1)[1:], 1e-9)
                vals.append(fair_value(kind, s_, dem_share, pc, typ_run, plan=pl))
            ranked = [ens[int(i)] for i in np.argsort(-np.asarray(vals))]
            if profile_base(kind) == "symmetric":
                # Symmetric random map (user, 2026-12-10): the 1-2 maps on file closest to the target (its own score, at the
                # setting's compactness level and, county version, within the split cap) plus the random maps best
                # for its score -- maps of other kinds may already hold the minority's seats the target asks for
                # (Massachusetts: Republican gerrymanders), which a search from random maps rarely finds
                near = on_file_closest(kind, typ_run, floor, split_cap if county else None, 2)
                near = (near_miss(kind, typ_run) + near)[: max(1, base_restarts - 1)]
                fstarts = near + ranked[: base_restarts - len(near)]
                print(f"[{chamber}] {kind}: {len(near)} start(s) from maps on file", flush=True)
            else:
                # every fair kind (user, 2026-12-10): also the 1-2 maps on file best for its score
                near = on_file_closest(kind, typ_run, floor, split_cap if county else None, 2)
                near = (near_miss(kind, typ_run) + near)[: max(1, base_restarts - 1)]
                n_c = min((base_restarts + 1) // 2 if county else min(2, base_restarts), base_restarts - len(near))
                cstart = best["compact_county"] if county else compact_start
                # minority, plain (user, 2026-12-21): also the enacted map, which often holds majority districts already
                own = [enacted_start] if kind == "minority" and base_restarts - n_c - len(near) > 1 else []
                fstarts = [cstart] * n_c + near + own + ranked[: base_restarts - n_c - len(near) - len(own)]
                print(f"[{chamber}] {kind}: {len(near)} start(s) from maps on file", flush=True)
                if kind.startswith("minority"):
                    fstarts = minority_starts(kind, typ_run, floor, county, vals)
            if os.environ.get("MANDER_FAIR_NEAR") == "only" and near_miss(kind, typ_run):
                fstarts = near_miss(kind, typ_run)
            for r in range(min(base_restarts, len(fstarts))):
                jobs.append({**base, **base_search, "id": f"{kind}#{r}", "objective": obj,
                             "region_weight": rw if county else 0, "start": fstarts[r], "seed": 9000 + 1000 * r + 100 * kf,
                             "hard_finish": True})
            continue
        fstarts = [best["compact_county"]] if county else [compact_start, enacted_start]
        for r in range(restarts):
            jobs.append({**base, "id": f"{kind}#{r}", "objective": obj, "region_weight": rw if county else 0,
                         "start": fstarts[r % len(fstarts)], "seed": 9000 + 1000 * r + 100 * kf})
        for q, pl in enumerate(ported.get(kind, [])):
            jobs.append({**base, "id": f"{kind}#old{q}", "objective": obj, "region_weight": rw if county else 0,
                         "start": pl, "seed": 9500 + 100 * q + kf, "fallback_start": fstarts[0]})
    gres = run_all(jobs, f"{chamber}/gerrymanders" + ("" if reuse_base else "+fair settings"))
    if os.environ.get("MANDER_BASE_TEST"):  # comparisons of base-map rules: every search's result, nothing written
        fair_steps = dict(run_all.steps)
        summary = {"factor": factor, "rules": "new" if new_base else "old", "base_seconds": base_seconds,
                   "fair_seconds": round(time.time() - t_fair, 1), "searches": []}
        for kind in kinds:
            for jid, plan in zip(base_ids[kind], base_results[kind]):
                mm = plan_metrics([np.asarray(plan, dtype=np.int64)], seats, ctx)
                summary["searches"].append({"kind": kind, "id": jid, "steps": base_steps.get(jid),
                                            "pp": float(mm["pp_mean"][0]), "splits": int(mm["county_splits"][0])})
        for jid, res in gres.items():
            kind = jid.split("#")[0]
            plan = np.asarray(res[0][1], dtype=np.int64)
            mm = plan_metrics([plan], seats, ctx)
            s_ = np.bincount(plan, weights=ctx.dem, minlength=seats + 1)[1:] / np.bincount(plan, weights=ctx.tp, minlength=seats + 1)[1:]
            county = kind.endswith("_county")
            ff = fair_fraction(pc, kind)
            fl = 0.0 if ff is None else round(base_pp + ff * ((max_pp_county if county else max_pp) - base_pp), 4)
            summary["searches"].append({
                "kind": kind, "id": jid, "steps": fair_steps.get(jid), "pp": float(mm["pp_mean"][0]),
                "splits": int(mm["county_splits"][0]), "floor": fl, "split_cap": split_cap if county else None,
                "feasible": bool(mm["pp_mean"][0] + 1e-9 >= fl and (not county or mm["county_splits"][0] <= split_cap)),
                "value": float(fair_value(kind, s_, dem_share, pc, fair_target(kind, profs_run), plan=plan)),
                "key": float(fair_value(kind, s_, dem_share, pc, fair_target(kind, profs_run), plan=plan)
                             + tidy_terms(polsby_popper(plan, seats, ctx), tw_fair, water_crossings(plan, seats, ctx), seats))})
        Path(os.environ["MANDER_BASE_TEST"]).write_text(json.dumps(summary, indent=1))
        if os.environ.get("MANDER_BASE_TEST_SAVE"):
            # (tests) the fair maps found, as an optimized-format folder that optimize.py --merge can pool
            sv = Path(os.environ["MANDER_BASE_TEST_SAVE"])
            sv.mkdir(parents=True, exist_ok=True)
            items = [(jid.split("#")[0], np.asarray(res_[0][1], dtype=np.uint8)) for jid, res_ in gres.items()]
            (sv / f"optimized_{chamber}.json").write_text(json.dumps({"plans": [{"kind": k} for k, _ in items]}))
            with gzip.open(sv / f"optimized_{chamber}.bin.gz", "wb") as fh:
                fh.write(np.stack([pl for _, pl in items]).tobytes())
        with open(os.environ["MANDER_BASE_TEST"] + ".trace.jsonl", "w") as out:  # every chunk's start and end score
            for tf in sorted(Path(tmp).glob("trace_*.jsonl")):
                out.write(tf.read_text())
        shutil.rmtree(tmp)
        return
    fair_results = {kind: [] for kind in FAIR_KINDS}
    if not reuse_base or only_fair:
        for kind in FAIR_KINDS:
            fair_results[kind] = [gres.pop(j)[0][1] for j in [j for j in gres if j.startswith(kind + "#")]]

    # ---------------- collect: pool this run's candidates with the plans already in the output file
    # (so reruns never lose a better plan), then select and write
    cands = {kind: (base_results[kind] if not reuse_base else [best[kind]]) for kind in kinds}
    for kind in FAIR_KINDS:
        cands[kind] = fair_results[kind] if (not reuse_base or kind in only_fair) else ([best[kind]] if kind in best else [])
    cands["gerry"] = [plan for results in gres.values() for _, plan, _ in results]
    prov = {}
    for jid, results in gres.items():  # maps found by searches that started from a submitted map
        if "#sub" in jid:
            who = submissions[int(jid.split("#sub")[1])][3]
            for _, plan, _ in results:
                prov[plan_key(plan)] = who
    if keep_existing and (out_dir / f"optimized_{chamber}.json").exists():
        add_existing(cands, out_dir, chamber, p["n"], prov)
        print(f"[{chamber}] pooled with existing plans in {out_dir}", flush=True)
    prop = reused_prop if reuse_base else \
        (None, {"target_seats": prop_seats, "swing_range": pc["swing_range"], "pp_floor": prop_floor})
    meta_extra = {
        "method": "RustReCom short bursts with the mander objective (best plan found, not a proven optimum)",
        "search": "chunked short bursts with early stopping; gerrymanders sweep the compactness floor upward",
        **search, "burst_length": cfg["burst_length"], "restarts": restarts, "gerry_restarts": gerry_restarts,
    }
    # gerrymanders served: once searched (this run or before); a fair-only first run leaves them off
    prior = out_dir / f"optimized_{chamber}.json"
    meta_extra["gerrymanders"] = bool((not only_base and not only_submissions) or
                                      (prior.exists() and json.loads(prior.read_text()).get("gerrymanders", True)))
    meta_extra.update(seat_weights=sw, pack_first_steps=pack_first_steps, pack_first_parties=sorted(pack_parties),
                      starts="partisan random plans" + (f"; AI first guesses for {', '.join(ai_used)}" if ai_used else ""))
    assemble(code, chamber, cands, prop, out_dir, meta_extra, prov)
    if submission and only_submissions:
        # served maps found by this quick run from the submission (the dev server keeps the submission only if > 0)
        mine = {plan_key(pl) for jid, results in gres.items() if "#sub" in jid for _, pl, _ in results}
        served = json.loads((out_dir / f"optimized_{chamber}.json").read_text())
        with gzip.open(out_dir / f"optimized_{chamber}.bin.gz") as fh:
            sp = np.frombuffer(fh.read(), dtype=np.uint8).reshape(len(served["plans"]), -1)
        credited = sum(1 for pl in sp if plan_key(pl) in mine)
        print("SUBMISSION_FOLLOWUP " + json.dumps({"ran": True, "credited": credited}), flush=True)

    # ---------------- final tidy-up of every selected gerrymander (see tidy_up)
    if not only_base and not only_submissions:  # quick submission runs skip the full tidy-up
        tidy_up(code, chamber, out_dir, out_dir, final_polish_steps, tmp=tmp, power_only=power_only, unchanged=before)
    # chunk traces -> data/build/<STATE>/optimize_trace_<chamber>.jsonl (appended; one line per chunk)
    if True:
        dest = BUILD_ROOT / code / f"optimize_trace_{chamber}.jsonl"
        dest.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d %H:%M")
        with open(dest, "a") as out:
            for f in sorted(Path(tmp).glob("trace_*.jsonl")):
                for line in f.read_text().splitlines():
                    rec = json.loads(line)
                    party = rec["job"].split("|")[1] if rec["job"].count("|") >= 1 else ""
                    rec.update(run=stamp, pass_no=pass_no, pack_first=party in pack_parties)
                    out.write(json.dumps(rec) + "\n")
    shutil.rmtree(tmp)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("chamber", help="chamber key or 'all'")
    ap.add_argument("--quick", action="store_true", help="short runs for testing")
    ap.add_argument("--out", type=Path, default=None, help="output dir (default web/public/data/<STATE>)")
    ap.add_argument("--fresh", action="store_true", help="do not pool with plans already in the output file")
    ap.add_argument("--reuse-base", action="store_true",
                    help="take compact/competitive/proportional maps from the served output; search gerrymanders only")
    ap.add_argument("--pack-first", action="store_true", help="open each gerrymander sweep with a packing phase")
    ap.add_argument("--pack-first-parties", default=None,
                    help="comma-separated parties to use pack-first for (e.g. 'dem'); overrides --pack-first")
    ap.add_argument("--pass", dest="pass_no", type=int, default=0,
                    help="extra pass number: different seeds and the next most favorable random starts")
    ap.add_argument("--merge", type=Path, nargs="+", default=None,
                    help="no search: combine existing outputs in these folders (proportional map from the first)")
    ap.add_argument("--weights", type=json.loads, default=None,
                    help='override seat tie-breaker weights, e.g. \'{"safety": 0.15, "unpack": 0.1}\' (experiments)')
    ap.add_argument("--targets", default="rep,dem", help="gerrymander parties to run (comma-separated)")
    ap.add_argument("--county-modes", default="0,1", help="county settings to run: 0 = ignore counties, 1 = keep")
    ap.add_argument("--margins", default=None, help="gerrymander margins to run (comma-separated, e.g. -0.05)")
    ap.add_argument("--loose-tol", type=float, default=0.0,
                    help="experiment: gerrymander searches start with this ReCom population tolerance, tightened in stages")
    ap.add_argument("--hops", type=int, default=0, help="experiment: basin-hopping restarts per gerrymander search")
    ap.add_argument("--coarsen", type=int, default=0, metavar="UNITS_PER_DISTRICT",
                    help="search on merged precincts (about this many units per district), then expand to precincts")
    ap.add_argument("--power-only", action="store_true",
                    help="trial: only power gerrymander searches (chambers with a supermajority; reuses the served maps)")
    ap.add_argument("--only-base", action="store_true",
                    help="run only the compact / competitive / proportional searches (pooled with the output; no gerrymanders)")
    ap.add_argument("--submission", type=Path, default=None, help="with --only-submissions: just this plan file")
    ap.add_argument("--budget-factor", type=float, default=1.0, help="scale every step budget (quick runs: 0.25)")
    ap.add_argument("--only-submissions", action="store_true",
                    help="with --reuse-base: run only the gerrymander sweeps that start from data/submissions plans")
    ap.add_argument("--add-plans", type=Path, nargs="+", default=(), metavar="PLAN_JSON",
                    help="with --merge: also pool plans saved from the viewer's Draw tab")
    ap.add_argument("--tidy", type=int, default=None, metavar="STEPS",
                    help="no search: only the final tidy-up (this many steps per plan) of the output's gerrymanders")
    ap.add_argument("--seconds", type=float, default=None, help="with --tidy: a quick search of this many seconds per setting, from its own map")
    ap.add_argument("--only-settings", default=None, help='with --seconds: only these, e.g. "dem|0.05|1,rep|-0.05|0"')
    ap.add_argument("--tidy-compact", action="store_true",
                    help="with --tidy: re-polish the most compact maps instead of the gerrymanders")
    a = ap.parse_args()
    chambers = list(STATES[a.state]["chambers"]) if a.chamber == "all" else [a.chamber]
    for c in chambers:
        if a.tidy:
            out = a.out or WEB_ROOT / a.state
            tidy_up(a.state, c, WEB_ROOT / a.state, out, a.tidy,
                    margins=[float(x) for x in a.margins.split(",")] if a.margins else None, compact=a.tidy_compact, seconds=a.seconds, only=a.only_settings.split(",") if a.only_settings else None,
                    power_only=a.power_only)
        elif a.merge:
            merge(a.state, c, a.merge, a.out or WEB_ROOT / a.state, a.add_plans)
        else:
            optimize(a.state, c, a.quick, a.out, keep_existing=not a.fresh, reuse_base=a.reuse_base or a.power_only,
                     pack_first=(a.pack_first_parties.split(",") if a.pack_first_parties else a.pack_first),
                     pass_no=a.pass_no, only_submissions=a.only_submissions, only_base=a.only_base,
                     weights=a.weights, targets=tuple(a.targets.split(",")),
                     county_modes=tuple(c == "1" for c in a.county_modes.split(",")), coarse_units=a.coarsen,
                     submission=a.submission, budget_factor=a.budget_factor,
                     only_margins=[] if a.power_only else ([float(x) for x in a.margins.split(",")] if a.margins else None),
                     power_only=a.power_only, experiment={k: v for k, v in (("loose_tol", a.loose_tol), ("hops", a.hops)) if v})
