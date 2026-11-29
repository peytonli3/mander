"""Precinct-level refinement of optimized gerrymanders (simulated annealing over single-precinct moves).

    .venv/bin/python pipeline/refine.py NC congress --seconds 120 --out DIR

ReCom moves (merge two districts, re-split along a random spanning tree) rarely produce long, thin
districts. This refinement moves one boundary precinct at a time instead, keeping every constraint:
the losing district stays contiguous, populations stay within tolerance, and the plan's compactness
floor and county-split cap still hold. The score is the same as the RustReCom `mander` seats
objective (seats + progress / safety / packing tie-breakers); the last part of the time budget
uses the tidy tie-breaker (safety of won seats, mean PP, PP of the least compact district), the
same key optimize.py selects with.

Reads the served optimized_<chamber> file, refines every gerrymander in parallel, and writes an
optimized-format folder containing the refined plans (merge it with `optimize.py --merge`), plus a
JSON report of gains over time.
"""

import argparse
import gzip
import json
import math
import multiprocessing as mp
import os
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from metrics import PlanContext, first_level, gerry_key, low_quarter_mean, second_level, tidy_from_meta  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHECKPOINTS = (15, 30, 60, 120, 240, 480)


def refine_one(job):
    """Anneal one plan. Returns (index, best plan, [(seconds, wins, safety)], moves tried, moves accepted)."""
    (idx, plan, target, margin, floor, cap, seats, tol, seconds, weights, tidy, seed, data, tidy_only) = job
    tidy = {**tidy, "water": 0.0}  # crossings can only fall here (moves never add one); not scored per move
    nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data  # land: neighbors over land
    rng = random.Random(seed)
    n = len(plan)
    a = np.array(plan, dtype=np.int64)
    k = seats + 1
    P = np.bincount(a, weights=pop, minlength=k).astype(float)
    D = np.bincount(a, weights=dem, minlength=k).astype(float)
    V = np.bincount(a, weights=tp, minlength=k).astype(float)
    A = np.bincount(a, weights=area, minlength=k).astype(float)
    per = np.bincount(a, weights=outer, minlength=k).astype(float)
    for u in range(n):
        for v, ln in zip(nbrs[u], elen_of[u]):
            if a[v] != a[u]:
                per[a[u]] += ln
    cc = np.zeros((k, n_counties), dtype=np.int64)
    np.add.at(cc, (a, county), 1)
    present = (cc[1:] > 0).sum(axis=0)
    splits = int(np.maximum(present - 1, 0).sum())
    ideal = pop.sum() / seats
    thr = 0.5 + margin
    edges = [(u, v) for u in range(n) for v in nbrs[u] if u < v]

    def score(Dv, Vv, Av, Pv, w):
        # levels: (seats won by the margin, total seats won); the score orders them above the tie-breaker
        def total(levels, frac):
            wins, any_ = levels
            return wins + (any_ + frac) / (k + 1) if margin != 0 else wins + frac
        if w is None:  # tidy: seats, then safety traded against compactness
            wins, any_, value, safety = gerry_key(Dv[1:] / Vv[1:], target, margin, 4 * math.pi * Av[1:] / Pv[1:] ** 2, tidy)
            return total((wins, any_), value), (wins, any_), value
        s = Dv[1:] / Vv[1:]
        t = s if target == "dem" else 1 - s
        won = t > thr
        any_won = t > 0.5
        levels = (first_level(t, margin), second_level(t, margin))
        safety = float(np.sqrt(np.minimum((t[any_won] - 0.5) / (margin + 0.10), 1)).mean()) if any_won.any() else 0.0
        lost = ~won
        progress = float(t[lost].max() / thr) if lost.any() else 0.0
        packing = float(np.clip(((1 - t[lost]) - 0.5) / 0.30, 0, 1).mean()) if lost.any() else 1.0
        return total(levels, w[0] * progress + w[1] * safety + w[2] * packing), levels, safety

    def pp_mean(Av, Pv):
        return low_quarter_mean(4 * math.pi * Av[1:] / Pv[1:] ** 2)

    def land_connected_without(d, u):
        """u's land neighbors in d stay connected over land without u (else the move splits a piece)."""
        targets = [v for v in land[u] if a[v] == d]
        if len(targets) <= 1:
            return True
        seen = {targets[0]}
        stack = [targets[0]]
        need = set(targets[1:])
        while stack and need:
            x = stack.pop()
            for y in land[x]:
                if y != u and a[y] == d and y not in seen:
                    seen.add(y)
                    need.discard(y)
                    stack.append(y)
        return not need

    def connected_without(d, u):
        targets = [v for v in nbrs[u] if a[v] == d]
        if len(targets) == 0:
            return False  # u is the district's only precinct (or detached): never move it
        if len(targets) == 1:
            return True
        seen = {targets[0]}
        stack = [targets[0]]
        need = set(targets[1:])
        while stack and need:
            x = stack.pop()
            for y in nbrs[x]:
                if y != u and a[y] == d and y not in seen:
                    seen.add(y)
                    need.discard(y)
                    stack.append(y)
        return not need

    full_w = weights
    tidy_w = None  # score() with w=None is the tidy key
    cur = score(D, V, A, per, full_w)[0]
    _, wins, safety = score(D, V, A, per, tidy_w)
    best = (wins, safety, a.copy())
    history, tried, accepted = [(0, wins[0], round(safety, 4))], 0, 0
    t0 = time.time()
    cp = list(c for c in CHECKPOINTS if c <= seconds) + [seconds]
    T0, T1 = 0.02, 0.0002
    phase_switch = 0.7 * seconds
    w = tidy_w if tidy_only else full_w  # tidy_only: the tidy key the whole time (seats never drop)
    if tidy_only:
        cur = score(D, V, A, per, w)[0]
    while True:
        el = time.time() - t0
        if el >= seconds:
            break
        while cp and el >= cp[0]:
            history.append((cp.pop(0), best[0][0], round(best[1], 4)))
        if w is full_w and el >= phase_switch:
            w = tidy_w
            cur = score(D, V, A, per, w)[0]
        T = T0 * (T1 / T0) ** (el / seconds)
        for _ in range(200):
            u, v = edges[rng.randrange(len(edges))]
            if a[u] == a[v]:
                continue
            if rng.random() < 0.5:
                u, v = v, u
            src, dst = a[u], a[v]
            tried += 1
            # population
            if abs((P[src] - pop[u]) / ideal - 1) > tol or abs((P[dst] + pop[u]) / ideal - 1) > tol:
                continue
            # perimeter / area change
            dper_src = -outer[u]
            dper_dst = outer[u]
            for x, ln in zip(nbrs[u], elen_of[u]):
                if a[x] == src:
                    dper_src += ln
                    dper_dst += ln
                elif a[x] == dst:
                    dper_src -= ln
                    dper_dst -= ln
                else:
                    dper_src -= ln
                    dper_dst += ln
            D[src] -= dem[u]; D[dst] += dem[u]
            V[src] -= tp[u]; V[dst] += tp[u]
            A[src] -= area[u]; A[dst] += area[u]
            per[src] += dper_src; per[dst] += dper_dst
            ok = floor <= 0 or pp_mean(A, per) >= floor
            c = county[u]
            if ok and cap >= 0:
                new_present = present[c] - (cc[src, c] == 1) + (cc[dst, c] == 0)
                new_splits = splits + max(0, new_present - 1) - max(0, present[c] - 1)
                ok = new_splits <= cap
            new = score(D, V, A, per, w)[0] if ok else None
            # never add a water crossing: u must touch dst over land, and src's land pieces must not split
            if ok and (new >= cur or rng.random() < math.exp((new - cur) / T)) and connected_without(src, u) \
                    and any(a[x] == dst for x in land[u]) and land_connected_without(src, u):
                # accept
                a[u] = dst
                P[src] -= pop[u]; P[dst] += pop[u]
                cc[src, c] -= 1; cc[dst, c] += 1
                present[c] = (cc[1:, c] > 0).sum()
                splits = int(np.maximum(present - 1, 0).sum())
                cur = new
                accepted += 1
                _, wins, safety = score(D, V, A, per, tidy_w)
                if (wins, safety) > best[:2]:
                    best = (wins, safety, a.copy())
            else:
                D[src] += dem[u]; D[dst] -= dem[u]
                V[src] += tp[u]; V[dst] -= tp[u]
                A[src] += area[u]; A[dst] -= area[u]
                per[src] -= dper_src; per[dst] -= dper_dst
    while cp:
        history.append((cp.pop(0), best[0][0], round(best[1], 4)))
    return idx, best[2].astype(np.uint8), history, tried, accepted


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("chamber")
    ap.add_argument("--seconds", type=float, default=120)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--src", type=Path, default=None, help="optimized output to refine (default: served)")
    ap.add_argument("--all-ranks", action="store_true", help="also refine the near-optimal alternatives")
    ap.add_argument("--margins", default=None, help="only gerrymanders with these margins (comma-separated)")
    ap.add_argument("--tidy-only", action="store_true",
                    help="score with the tidy key throughout (compactness and safety at the same seat count)")
    a = ap.parse_args()
    st = STATES[a.state]
    ch = st["chambers"][a.chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    sw = st["optimize"]["seat_weights"]
    weights = (sw["progress"], sw["safety"], sw["packing"])
    web = ROOT / "web/public/data" / a.state
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    n = p["n"]
    nbrs = [[] for _ in range(n)]
    elen_of = [[] for _ in range(n)]
    for u, v, ln in edges:
        nbrs[u].append(v); elen_of[u].append(ln)
        nbrs[v].append(u); elen_of[v].append(ln)
    land = [[] for _ in range(n)]  # neighbors over land (not through water, not a water/synthetic link)
    for k, (u, v, ln) in enumerate(edges):
        if ctx.land[k]:
            land[u].append(v)
            land[v].append(u)
    data = (nbrs, elen_of, ctx.area, ctx.outer, np.array(p["pop"], float), ctx.dem, ctx.tp, ctx.county, ctx.n_counties, land)
    src = a.src or web
    meta = json.loads((src / f"optimized_{a.chamber}.json").read_text())
    with gzip.open(src / f"optimized_{a.chamber}.bin.gz") as f:
        plans = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n).copy()
    # time per plan scales with the map's complexity, like the optimizer's budgets (at least 15 s)
    sc = st["optimize"].get("scale", {"reference_seats": seats, "min_factor": 1.0})
    seconds = max(15.0, a.seconds * min(1.0, max(sc["min_factor"], seats / sc["reference_seats"])))
    tw = tidy_from_meta(st["optimize"], meta, plans, ctx)
    jobs = []
    for i, e in enumerate(meta["plans"]):
        if e["kind"] != "gerrymander" or (e.get("rank") and not a.all_ranks):  # alternatives only with --all-ranks
            continue
        if a.margins and not any(abs(e["margin"] - float(m)) < 1e-9 for m in a.margins.split(",")):
            continue
        cap = meta["county_split_cap"] if e["county"] else -1
        jobs.append((i, plans[i], e["target"], e["margin"], e["pp_floor"], cap, seats, tol, seconds,
                     weights, tw, 1000 + i, data, a.tidy_only))
    print(f"refining {len(jobs)} gerrymanders for {seconds:.0f} s each on {os.cpu_count()} threads", flush=True)
    t0 = time.time()
    report = []
    with mp.get_context("fork").Pool(os.cpu_count() or 1) as pool:
        for idx, plan, history, tried, accepted in pool.imap_unordered(refine_one, jobs):
            e = meta["plans"][idx]
            plans[idx] = plan
            report.append({"target": e["target"], "margin": e["margin"], "county": e["county"],
                           "pp_floor": e["pp_floor"], "wins_before": e["wins"], "history": history,
                           "moves_tried": tried, "moves_accepted": accepted})
    a.out.mkdir(parents=True, exist_ok=True)
    with gzip.open(a.out / f"optimized_{a.chamber}.bin.gz", "wb") as f:
        f.write(plans.tobytes())
    (a.out / f"optimized_{a.chamber}.json").write_text(json.dumps(meta))
    (a.out / f"refine_report_{a.chamber}.json").write_text(json.dumps(report, indent=1))
    gained = sum(r["history"][-1][1] > r["wins_before"] for r in report)
    print(f"done in {(time.time() - t0) / 60:.1f} min; seats gained in {gained} of {len(report)} settings")


if __name__ == "__main__":
    main()
