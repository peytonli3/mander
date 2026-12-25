"""Maps with the fewest county splits (user, 2026-12-17: "yes, do the county grouping step").

    MANDER_TRIAL=1 .venv/bin/python pipeline/optimize/county_groups.py NC house --out DIR

A county divided among n districts counts as n - 1 splits. If the counties are put in connected groups that each hold a
whole number of districts (within the population limit), and every district stays inside its group, the splits come to
the number of districts minus the number of groups, so the most groups give the fewest splits.
 1. Every connected group of up to --size counties whose people fit a whole number of districts is listed; groups that fall
    apart into smaller ones are left out (the smaller ones are always at least as good). An exact solver picks the most
    groups covering every county once.
 2. Each group is cut into its districts along random spanning trees that join each county before crossing a county line
    (treecut.c), so each cut divides at most one county.
 3. The map is polished for compactness with the splits held at that number (burst_polish.py); the best of --maps is kept.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import ctypes
import gzip
import json
import subprocess
import time

import numpy as np

import climb  # noqa: E402  (first: the memory cap)
import refine  # noqa: E402
from burst_polish import Burst  # noqa: E402
from hull_polish import F64, I32  # noqa: E402


def groups(pop, adj, seats, tol, size, say, start=None, max_sets=400_000):
    """The groups (bit mask of counties, number of districts) worth choosing from; start: groups to add (the enacted map's)."""
    N, ideal = len(pop), pop.sum() / seats

    def fits(p):  # the numbers of districts these people can be divided into (a large group can have two)
        return [m for m in range(max(1, int(p / ideal) - 1), int(p / ideal) + 3)
                if m * ideal * (1 - tol) <= p <= m * ideal * (1 + tol)]
    near = [sum(1 << v for v in a) for a in adj]
    level = {1 << i: (float(pop[i]), near[i]) for i in range(N)}
    cover, good = set(), []  # cover: sets that can be divided into fitting groups; good: fitting groups that can't be
    for s in range(1, size + 1):
        if s > 1:
            nxt = {}
            for S, (p, nb) in level.items():
                r = nb & ~S
                while r:
                    b = r & -r
                    r ^= b
                    if S | b not in nxt:
                        v = b.bit_length() - 1
                        nxt[S | b] = (p + float(pop[v]), nb | near[v])
            level = nxt
        new, splitable = [], set()
        for S, (p, nb) in level.items():
            # divided into two parts already covered (the part with the lowest county is tried)
            low, rest = S & -S, S & ~(S & -S)
            sub, hit = rest, False
            while sub:
                sub = (sub - 1) & rest
                if (low | sub) in cover and (S & ~(low | sub)) in cover:
                    hit = True
                    break
                if not sub:
                    break
            if hit:
                splitable.add(S)
            elif fits(p):
                new.append(S)
        cover |= splitable | set(new)
        good += new
        say(f"groups of {s}: {len(level)} connected, {len(new)} fit and can't be divided further")
        if len(level) > max_sets:
            break
    have = set(good)
    good += [S for S in start or [] if S not in have]
    return [(S, m) for S in good for m in fits(sum(float(pop[i]) for i in range(N) if S >> i & 1))]


def choose(good, N, seats, say, seconds=300, ban=()):
    """The most groups that cover every county once and hold exactly `seats` districts; ban: groups that can't be divided."""
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csc_matrix
    good = [g for g in good if g not in ban]
    r = [i for S, _ in good for i in range(N) if S >> i & 1] + [N] * len(good)
    q = [j for j, (S, _) in enumerate(good) for i in range(N) if S >> i & 1] + list(range(len(good)))
    v = [1.0] * (len(r) - len(good)) + [float(m) for _, m in good]
    want = np.append(np.ones(N), seats)
    res = milp(-np.ones(len(good)), constraints=LinearConstraint(csc_matrix((v, (r, q)), shape=(N + 1, len(good))), want, want),
               integrality=np.ones(len(good)), bounds=Bounds(0, 1), options={"time_limit": seconds, "mip_rel_gap": 0})
    out = [g for g, x in zip(good, res.x) if x > 0.5] if res.x is not None else None
    top = f"; at most {-res.mip_dual_bound:.1f}" if res.mip_dual_bound is not None else ""
    say(f"solver: {len(out) if out else 'no'} groups{top}")
    return out


_tc = None


def cutter():
    global _tc
    if _tc is None:
        src = Path(__file__).parent / "native/treecut.c"
        out = src.with_suffix(".so")
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            subprocess.run(["gcc", "-O3", "-shared", "-fPIC", "-o", str(out), str(src)], check=True)
        _tc = ctypes.CDLL(str(out))
        i, d = ctypes.c_int32, ctypes.c_double
        _tc.treecut.argtypes = [i, i, I32, I32, F64, F64, i, d, d, i, ctypes.c_uint64, I32]
    return _tc


def divide(units, m, land, pop, county, lo, hi, rng, tries=300):
    """units into m districts: a list of unit arrays, or None."""
    if m == 1:
        return [units]
    at = {int(u): i for i, u in enumerate(units)}
    L = [(at[u], at[v], 5.0 * (county[u] != county[v])) for u in at for v in land[u] if v > u and v in at]
    if not L:
        return None
    U, V, X = (np.array(x) for x in zip(*L))
    side = np.zeros(len(units), np.int32)
    for _ in range(12):
        t = cutter().treecut(len(units), len(L), U.astype(np.int32), V.astype(np.int32), X.astype(float),
                             pop[units].astype(float), m, lo, hi, tries, int(rng.integers(1 << 60)), side)
        if not t:
            return None
        a = divide(units[side == 1], t, land, pop, county, lo, hi, rng, tries)
        b = divide(units[side == 0], m - t, land, pop, county, lo, hi, rng, tries) if a else None
        if a and b:
            return a + b
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--size", type=int, default=8)
    ap.add_argument("--maps", type=int, default=4)
    ap.add_argument("--seconds", type=float, default=60, help="polish per map")
    ap.add_argument("--solver", type=float, default=300)
    a = ap.parse_args()
    t0 = time.time()
    say = lambda *x: print(f"[{a.state} {a.chamber}] {time.time() - t0:.0f} s", *x, flush=True)  # noqa: E731
    climb.setup(a.state, a.chamber)
    G = climb.G
    nb, el, area, outer, pop, dem, tp, county, nc, land = G["data"]
    seats, tol = G["ch"]["seats"], G["ch"]["pop_tolerance"]
    cpop = np.bincount(county, pop, nc)
    adj = [set() for _ in range(nc)]
    for u in range(len(pop)):
        for v in land[u]:
            if county[u] != county[v]:
                adj[county[u]].add(int(county[v]))
    # the enacted map's groups, where they fit
    start = None
    try:
        e = np.asarray(json.loads((climb.WEB_ROOT / a.state / "enacted.json").read_text())[a.chamber]["district"])
        par = list(range(nc))

        def find(x):
            while par[x] != x:
                x = par[x]
            return x
        for d in np.unique(e):
            c = np.unique(county[e == d])
            for x in c[1:]:
                par[find(int(x))] = find(int(c[0]))
        S = {}
        for c in range(nc):
            S[find(c)] = S.get(find(c), 0) | 1 << c
        ideal = pop.sum() / seats
        P = [sum(cpop[i] for i in range(nc) if s >> i & 1) / ideal for s in S.values()]
        if all(max(1, round(p)) * (1 - tol) <= p <= max(1, round(p)) * (1 + tol) for p in P):
            start = list(S.values())
        say(f"enacted map: {len(S)} groups{'' if start else ' (not all within the limit here)'}")
    except (KeyError, FileNotFoundError):
        pass
    ideal = pop.sum() / seats
    lo, hi = ideal * (1 - tol), ideal * (1 + tol)
    plans, rng = [], np.random.default_rng(1)
    good = groups(cpop, adj, seats, tol, a.size, say, start)

    def cut(g):  # one way to divide a group, or None
        cs = [i for i in range(nc) if g[0] >> i & 1]
        units = np.flatnonzero(np.isin(county, cs))
        for _ in range(20):
            x = divide(units, g[1], land, pop, county, lo, hi, rng)
            if x:
                return x
        say(f"cannot be divided: {len(cs)} counties, {g[1]} districts, {cpop[cs].sum() / ideal / g[1]:.3f} of the ideal population each")
        return None
    ban = set()
    while True:  # groups whose precincts can't be divided evenly enough are left out and the groups chosen again
        gr = choose(good, nc, seats, say, a.solver, ban)
        if not gr:
            sys.exit("no grouping found")
        fail = {g for g in gr if cut(g) is None}
        if not fail:
            break
        ban |= fail
    for k in range(a.maps):
        plan, d = np.zeros(len(pop), np.int64), 0
        parts = [cut(g) for g in gr]
        if any(x is None for x in parts):
            continue
        for x in (y for p in parts for y in p):
            d += 1
            plan[x] = d
        cc = np.zeros((seats + 1, nc), bool)
        cc[plan, county] = True
        splits = int((cc[1:].sum(0) - 1).sum())
        P = Burst(plan, seats, None, 0.0, 0.0, splits, tol, G["tidy"], G["data"], G["xy"], refine.rule_breaks, G["flagged"], 100 + k)
        if P.cur is None or P.base_rules:
            say(f"map {k + 1}: {splits} splits, breaks a rule ({P.base_rules})")
            continue
        c0 = P.compact(P.a)
        P.run(a.seconds, until_stall=True)
        P.escape(a.seconds)
        meta = G["meta"]
        pct = lambda c: round(100 * (c - meta["random_pp"]) / (max(meta["max_pp"], meta["max_pp_county"]) - meta["random_pp"]))  # noqa: E731
        say(f"map {k + 1}: {splits} splits, {pct(c0)}% -> {pct(P.compact(P.a))}% compact")
        plans.append((P.a + 1).astype(np.uint8))
    if not plans:
        sys.exit("no map")
    a.out.mkdir(parents=True, exist_ok=True)
    meta = {**{k: v for k, v in G["meta"].items() if k != "plans"}, "plans": [{"kind": "compact_county"} for _ in plans]}
    (a.out / f"optimized_{a.chamber}.json").write_text(json.dumps(meta))
    with gzip.open(a.out / f"optimized_{a.chamber}.bin.gz", "wb") as f:
        f.write(np.stack(plans).tobytes())


if __name__ == "__main__":
    main()
