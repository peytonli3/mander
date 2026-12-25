"""Compact maps from balanced power diagrams (weighted Voronoi cells).

Each district is a center; a precinct goes to the center with the lowest squared distance minus that center's
weight. Weights are adjusted until district populations are equal, and centers move to their district's population
center; repeated, this converges to nearly convex, equal-population cells (a balanced power diagram). The result is
repaired to the chamber's rules (contiguous districts, population tolerance; optimize.repair_plan) and written as plan
files that optimize.py --merge --add-plans can pool: they compete as the most compact maps and as starts for
gerrymanders at high compactness levels.

Also: 8 county-following starts (the same cells built from whole counties, so the repair splits only counties
on district borders; their polish may not add splits), and BDistricting's plan for the chamber if
data/build/<STATE>/bdistricting_<chamber>.npy exists (bdistricting.com, CC BY-SA 3.0; credited on maps derived from
it). Each map is then polished with the peninsula swaps for compactness only (refine.peninsulas), which is where most of
the gain is: the repaired cells have ragged precinct edges.

usage: python pipeline/optimize/voronoi.py STATE CHAMBER N_MAPS OUT_DIR [POLISH_SECONDS]
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import multiprocessing as mp
import os
import random
import time

import geopandas as gpd
import networkx as nx
import numpy as np

from metrics import PlanContext, compactness, polsby_popper  # noqa: E402
from optimize import repair_plan  # noqa: E402
from refine import peninsulas  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)


def power_diagram(xy, pop, k, rng, rounds=15):
    """Labels 1..k: a population-balanced power diagram. Starting centers are spread k-means++ style; then, in each
    round, the weights come from entropic optimal transport (Sinkhorn, log domain): the soft assignment of every
    precinct's population to centers with equal capacities and cost = squared distance; its dual potentials are the
    power-diagram weights, so the hard cells (lowest distance minus weight) are nearly equal in population whatever the
    scale differences between districts (cities vs countryside). Centers then move to their cells' population
    centers, and the next round starts from the current potentials."""
    from scipy.special import logsumexp
    n = len(pop)
    w = pop / pop.sum()
    centers = [xy[rng.choice(n, p=w)]]
    for _ in range(k - 1):  # spread the starting centers (population-weighted k-means++)
        d2 = np.min(((xy[:, None, :] - np.array(centers)[None]) ** 2).sum(-1), axis=1)
        pr = w * d2
        centers.append(xy[rng.choice(n, p=pr / pr.sum())])
    c = np.array(centers, float)
    log_a = np.log(w)
    log_b = np.full(k, -np.log(k))
    g = np.zeros(k)
    for r in range(rounds):
        D = ((xy[:, None, :] - c[None]) ** 2).sum(-1)
        eps = max(1e-3 * np.median(D.min(1)) + 1e-9, np.median(D) * (0.05 * 0.6 ** r))  # tightening entropy
        for _ in range(300 if r < rounds - 1 else 3000):  # the last round converges fully
            f = eps * (log_a - logsumexp((g[None] - D) / eps, axis=1))
            g = eps * (log_b - logsumexp((f[:, None] - D) / eps, axis=0))
        lab = (g[None] - D).argmax(1)
        if r < rounds - 1:
            for d in range(k):
                m = lab == d
                if pop[m].sum() > 0:
                    c[d] = (xy[m] * pop[m, None]).sum(0) / pop[m].sum()
    return lab + 1


def main(code, chamber, n_maps, out, polish=120.0, n_county=8):
    st = STATES[code]
    seats, tol = st["chambers"][chamber]["seats"], st["chambers"][chamber]["pop_tolerance"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    g = gpd.read_file(BUILD_ROOT / code / "tiles_precincts.geojsonl", engine="pyogrio").sort_values("pid").to_crs(st["crs"])
    pts = g.geometry.representative_point()
    xy = np.c_[pts.x.values, pts.y.values] / 1000.0  # km
    pop = np.asarray(p["pop"], float) + 1e-3
    G = nx.Graph()
    G.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    G.add_edges_from((a, b) for a, b, _ in edges)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    raw, caps, kinds = [], [], []

    def splits_of(plan):
        cc = np.zeros((seats + 1, ctx.n_counties), dtype=bool)
        cc[plan, ctx.county] = True
        return int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum())
    # starts are built in parallel (each: transport-balanced cells, then the repair); county-following starts use the
    # same cells built from whole counties (each at its population center), so the repair splits only counties on
    # district borders, and their polish may not add splits
    cid = ctx.county
    cpop = np.bincount(cid, pop, ctx.n_counties)
    cxy = np.c_[np.bincount(cid, pop * xy[:, 0], ctx.n_counties), np.bincount(cid, pop * xy[:, 1], ctx.n_counties)] / cpop[:, None]
    global _GEN
    _GEN = (xy, pop, cxy, cpop, cid, G, seats, tol, chamber)
    # starts (2026-12-05): up to TRY_FACTOR x as many attempts as maps wanted, each in its own process with a time limit
    # (a plan whose repair takes longer than GEN_LIMIT_S is dropped -- in a big state a far-off plan could hold the whole
    # step for hours); the first n_maps plain and n_county county-following plans that work are kept
    want = {"voronoi": n_maps, "voronoi_county": n_county if ctx.n_counties > seats else 0}
    todo = [(kind, k) for kind in want for k in range(TRY_FACTOR * want[kind])]
    got = {kind: 0 for kind in want}
    running = {}  # process -> (kind, k, start time, result pipe)
    ctx_mp = mp.get_context("fork")
    n_slots = os.cpu_count() or 1
    dropped = failed = 0
    while (todo or running) and any(got[k] < want[k] for k in want):
        while todo and len(running) < n_slots:
            kind, k = todo.pop(0)
            if got[kind] >= want[kind]:
                continue
            rd, wr = ctx_mp.Pipe(duplex=False)
            pr = ctx_mp.Process(target=_generate_to_pipe, args=((kind, k), wr), daemon=True)
            pr.start()
            wr.close()
            running[pr] = (kind, k, time.time(), rd)
        time.sleep(0.5)
        for pr, (kind, k, t0, rd) in list(running.items()):
            if rd.poll():
                try:
                    _, _, plan, err = rd.recv()
                except EOFError:
                    plan, err = None, "process ended without a result"
                pr.join(timeout=5)
                del running[pr]
                if plan is None:
                    failed += 1
                    print(f"{kind} start {k} skipped: {err}", flush=True)
                elif got[kind] < want[kind]:
                    got[kind] += 1
                    raw.append(plan); caps.append(splits_of(plan) if kind == "voronoi_county" else -1); kinds.append(kind)
            elif time.time() - t0 > GEN_LIMIT_S or got[kind] >= want[kind]:
                pr.kill()
                pr.join(timeout=5)
                del running[pr]
                if got[kind] < want[kind]:
                    dropped += 1
    for pr in running:
        pr.kill()
    print(f"starts: {got} kept (wanted {want}); {dropped} dropped for taking over {GEN_LIMIT_S:.0f} s, {failed} failed", flush=True)
    # BDistricting's plan for this chamber (bdistricting.com, CC BY-SA 3.0), snapped to precincts, if present
    bd = BUILD_ROOT / code / f"bdistricting_{chamber}.npy"
    if bd.exists():
        try:
            raw.append(np.asarray(repair_plan(np.load(bd), G, seats, tol, seed=7, label=f"{chamber} BDistricting"), dtype=np.int64))
            caps.append(-1); kinds.append("bdistricting")
        except SystemExit as err:
            print(f"BDistricting start skipped: {err}", flush=True)
    n = p["n"]
    nbrs, elen_of = [[] for _ in range(n)], [[] for _ in range(n)]
    for u, v, ln in edges:
        nbrs[u].append(v); elen_of[u].append(ln); nbrs[v].append(u); elen_of[v].append(ln)
    land = [[] for _ in range(n)]
    for k, (u, v, _ln) in enumerate(edges):
        if ctx.land[k]:
            land[u].append(v); land[v].append(u)
    global _JOB
    _JOB = (seats, tol, (nbrs, elen_of, ctx.area, ctx.outer, np.asarray(p["pop"], float), ctx.dem, ctx.tp, ctx.county,
                         ctx.n_counties, land), polish)
    if not raw:
        print("no start worked: none written", flush=True)
        return
    with mp.get_context("fork").Pool(min(len(raw), os.cpu_count() or 1)) as pool:
        plans = pool.map(_polish, list(zip(raw, caps)))
    results = []
    for k, (plan, kind) in enumerate(zip(plans, kinds)):
        pp = polsby_popper(plan, seats, ctx)
        results.append((compactness(pp), float(pp.mean())))
        rec = {"format": "mander-plan", "state": code, "chamber": chamber, "seats": seats, "n_precincts": p["n"],
               "assignment": plan.astype(int).tolist(), "author": None}
        if kind == "bdistricting":
            rec["credit"] = "BDistricting (bdistricting.com, CC BY-SA 3.0)"
        (out / f"{kind}_{chamber}_{k:03d}.json").write_text(json.dumps(rec))
        print(f"{kind} map {k}: compactness {results[-1][0]:.3f}, county splits {splits_of(plan)}", flush=True)
    best = max(results)
    print(f"{n_maps} maps; best compactness {best[0]:.3f} (all districts {best[1]:.3f})")


_JOB = None
_GEN = None


TRY_FACTOR = 2  # attempts per plan wanted (user, 2026-12-05: 32 + 16 attempts for 16 + 8 plans)
GEN_LIMIT_S = 120.0  # one plan's generation and repair: dropped past this (user, 2026-12-05)


def _generate_to_pipe(task, conn):
    try:
        conn.send(_generate(task))
    except Exception as e:  # (any failure: a skipped start, not a stuck step)
        conn.send((task[0], task[1], None, f"{type(e).__name__}: {e}"))
    conn.close()


def _generate(task):
    """One start: (kind, index, repaired plan or None, error)."""
    kind, k = task
    xy, pop, cxy, cpop, cid, G, seats, tol, chamber = _GEN
    rng = np.random.default_rng(12345 + 1000 * (kind == "voronoi_county") + k)
    try:
        lab = power_diagram(xy, pop, seats, rng) if kind == "voronoi" else power_diagram(cxy, cpop, seats, rng)[cid]
        plan = repair_plan(lab, G, seats, tol, seed=k, label=f"{chamber} {kind} {k}")
        return kind, k, np.asarray(plan, dtype=np.int64), None
    except SystemExit as err:  # cells the repair cannot fix: skip this start
        return kind, k, None, str(err)


def _polish(item):
    plan, cap = item
    seats, tol, data, seconds = _JOB
    b, _, _ = peninsulas(plan, seats, None, 0.0, 0.0, cap, tol, {}, data, seconds, random.Random(0))
    return np.asarray(b, dtype=np.int64)


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], float(sys.argv[5]) if len(sys.argv) == 6 else 120.0)
