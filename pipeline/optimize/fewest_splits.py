"""The map with the fewest county splits for every chamber (user, 2026-12-17: "make a new fewest counties possible map for
every chamber in every state").

    MANDER_TRIAL=1 .venv/bin/python pipeline/optimize/fewest_splits.py --out DIR [--seconds 30] [--polish 60] [ST[:chamber] ...]

A county divided among n districts counts as n - 1 splits. If counties are put in groups that each hold a whole number of
districts (within the population limit) and every district stays inside its group, the splits come to districts - groups.
 1. Groups: random spanning trees over the counties, cut wherever both sides hold a whole number of districts, until no
    part can be cut further; then, for --seconds, two to four neighboring groups are put together and cut again, kept if
    there are at least as many groups as before.
    (A county in separate pieces that only meet through a neighboring county is tied to that neighbor.)
 2. Every group is cut into its districts along random trees that join each county before crossing a county line, so a cut
    divides at most one county. A group whose precincts can't be divided evenly enough is ruled out and step 1 goes on.
 3. The map is polished for compactness with its number of splits as the limit (burst_polish.py).
Writes <DIR>/<ST>_<chamber>.npy (districts from 1) and a line per chamber in results.jsonl.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import json
import math
import multiprocessing as mp
import os
import time

import numpy as np

import limits  # noqa: E402
import refine  # noqa: E402

GIVE_UP = 300.0  # seconds after the grouping without a map (--give-up; 2026-12-22 retries of the timed-out chambers: 1800)
from burst_polish import Burst  # noqa: E402
from county_groups import cutter  # noqa: E402
from metrics import PlanContext  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402


def cut(nodes, L, pop, m, lo, hi, tries, rng):
    """One cut of `nodes` (sorted ids) into two parts with whole numbers of districts: (part, t, rest, m - t) or None."""
    if m < 2 or len(nodes) < 2:
        return None
    at = np.full(len(pop), -1, np.int32)
    at[nodes] = np.arange(len(nodes))
    u, v = at[L[0]], at[L[1]]
    k = (u >= 0) & (v >= 0)
    side = np.zeros(len(nodes), np.int32)
    t = cutter().treecut(len(nodes), int(k.sum()), u[k].copy(), v[k].copy(), L[2][k].copy(), pop[nodes], m, lo, hi, tries,
                         int(rng.integers(1 << 62)), side)
    return (nodes[side == 1], t, nodes[side == 0], m - t) if t else None


def split_all(nodes, L, pop, m, lo, hi, tries, rng):
    """Cut until nothing can be cut further: [(nodes, districts), ...]."""
    out, todo = [], [(nodes, m)]
    while todo:
        x, k = todo.pop()
        c = cut(x, L, pop, k, lo, hi, tries, rng)
        if c:
            todo += [c[:2], c[2:]]
        else:
            out.append((x, k))
    return out


def chamber(job):
    code, ch, seconds, polish, out = job
    t0, rng = time.time(), np.random.default_rng(1)
    c, web = STATES[code]["chambers"][ch], WEB_ROOT / code
    K, tol = c["seats"], c["pop_tolerance"]
    p, edges = json.loads((web / "precincts.json").read_text()), json.loads((web / "graph.json").read_text())
    ctx, n = PlanContext(p, edges), p["n"]
    from water_cross import crossing_pairs, piece_land_edges
    cr, pl = crossing_pairs(code, edges, np.asarray(ctx.land, bool)), piece_land_edges(code)
    refine.data_crosses.clear()
    if cr or pl:
        refine.data_crosses.append((cr, ctx.ea, ctx.eb, np.asarray(ctx.land, bool), pl))
    flagged = [tuple(edges[k][:2]) for k in pl] if pl else []
    bad = {tuple(sorted(x)) for x in flagged}
    pop, county, nc = np.array(p["pop"], float), np.asarray(ctx.county), ctx.n_counties
    lo, hi = pop.sum() / K * (1 - tol), pop.sum() / K * (1 + tol)
    E = [(u, v, 0.0 if ctx.land[k] else 20.0) for k, (u, v, _) in enumerate(edges) if (min(u, v), max(u, v)) not in bad]
    U, V, W = (np.array(x) for x in zip(*E))
    def parts_of(nodes):
        """How many pieces the units are in (over any link a district may rely on)."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        at = np.full(n, -1)
        at[nodes] = np.arange(len(nodes))
        k = (at[U] >= 0) & (at[V] >= 0)
        return connected_components(coo_matrix((np.ones(k.sum()), (at[U[k]], at[V[k]])), shape=(len(nodes),) * 2))[0]

    def joined(nodes):
        return parts_of(nodes) == 1

    node = np.arange(nc)  # counties tied together, see step 1
    while True:
        loose = [c for c in np.unique(node) if not joined(np.flatnonzero(node[county] == c))]
        tied = False
        for c in loose:
            near = np.r_[node[county[V[node[county[U]] == c]]], node[county[U[node[county[V]] == c]]]]
            near = near[near != c]
            if not len(near):
                continue
            x, times = np.unique(near, return_counts=True)
            x = x[np.argsort(-times)]
            good = [y for y in x if joined(np.flatnonzero(np.isin(node[county], (c, y))))]
            if not good:  # no single neighbor joins all pieces: the one joining most of them, then look again
                good = sorted(x, key=lambda y: parts_of(np.flatnonzero(np.isin(node[county], (c, y)))))
            node[node == good[0]] = c
            tied = True
            break
        if not tied:
            break
    node = np.unique(node, return_inverse=True)[1]
    cty, nn = node[county], int(node.max()) + 1  # cty: each precinct's county or tied counties
    other = county[U] != county[V]
    cross = cty[U] != cty[V]
    LP = (U, V, W + 5.0 * other)  # water last, county lines before that
    pairs = {}
    for a, b, w in zip(cty[U[cross]], cty[V[cross]], W[cross]):
        k = (int(min(a, b)), int(max(a, b)))
        pairs[k] = min(pairs.get(k, 99.0), w)
    LC = (np.array([k[0] for k in pairs], int), np.array([k[1] for k in pairs], int), np.array(list(pairs.values()), float))
    cpop = np.bincount(cty, pop, nn)
    ids = np.arange(nn)
    forced = int(sum(max(0, math.ceil(x / hi) - 1) for x in np.bincount(county, pop, nc)))  # splits no map can avoid: counties over one district
    ban = set()
    name = lambda g: (g[0].tobytes(), g[1])  # noqa: E731

    def divide(nodes, m, tries=200):
        if time.time() - t0 > seconds + GIVE_UP:
            raise TimeoutError(f"no map within {GIVE_UP / 60:.0f} minutes after the grouping")
        if m == 1:
            return [nodes] if joined(nodes) else None
        for _ in range(6):
            x = cut(nodes, LP, pop, m, lo, hi, tries, rng)
            if not x:
                return None
            a = divide(x[0], x[1], tries)
            b = divide(x[2], x[3], tries) if a else None
            if a and b:
                return a + b
        return None

    def improve(G, until):
        while time.time() < until:
            where = np.empty(nn, int)
            for i, (x, _) in enumerate(G):
                where[x] = i
            a, b = where[LC[0]], where[LC[1]]
            k = a != b
            if not k.any():
                break
            links = np.unique(np.c_[np.r_[a[k], b[k]], np.r_[b[k], a[k]]], axis=0)
            pick = [int(rng.choice(links[:, 0]))]
            for _ in range(int(rng.integers(1, 4))):
                near = links[np.isin(links[:, 0], pick) & ~np.isin(links[:, 1], pick), 1]
                if len(near):
                    pick.append(int(rng.choice(near)))
            x = np.sort(np.concatenate([G[i][0] for i in pick]))
            m = sum(G[i][1] for i in pick)
            if m < 2:
                continue
            new = split_all(x, LC, cpop, m, lo, hi, 40, rng)
            if any(name(g) in ban for g in new):
                continue
            # a group ruled out may be joined up with its neighbors even if that costs a group
            if len(new) >= len(pick) or any(name(G[i]) in ban for i in pick):
                G = [g for i, g in enumerate(G) if i not in pick] + new
        return G

    G = max((split_all(ids, LC, cpop, K, lo, hi, 200, rng) for _ in range(10)), key=len)
    G = improve(G, time.time() + seconds)
    for _ in range(30):
        parts = {}
        for g in G:
            units = np.flatnonzero(np.isin(cty, g[0]))
            best = None
            for _ in range(8):
                x = divide(units, g[1])
                if x:
                    q = sum(len(np.unique(county[y])) for y in x) - len(np.unique(county[units]))
                    if best is None or q < best[0]:
                        best = (q, x)
                    if q <= g[1] - 1:
                        break
            if best is None:
                ban.add(name(g))
            parts[name(g)] = best
        if not any(x is None for x in parts.values()):
            break
        G = improve(G, time.time() + max(3, seconds / 6))
    else:
        return f"{code} {ch}: no map ({len(ban)} groups ruled out)"
    plan, d = np.zeros(n, np.int64), 0
    for _, x in parts.values():
        for y in x:
            d += 1
            plan[y] = d

    def splits(a):
        cc = np.zeros((K, nc), bool)
        cc[a, county] = True
        return int((cc.sum(0) - 1).sum())
    s, t1 = splits(plan - 1), time.time()
    nb, el, land = ([[] for _ in range(n)] for _ in range(3))
    for k, (u, v, ln) in enumerate(edges):
        nb[u].append(v); el[u].append(ln); nb[v].append(u); el[v].append(ln)
        if ctx.land[k]:
            land[u].append(v); land[v].append(u)
    xy = np.array(json.loads((web / "centroids.json").read_text()), dtype=float)
    xy[:, 0] *= math.cos(math.radians(float(xy[:, 1].mean())))
    P = Burst(plan, K, None, 0.0, 0.0, s, tol, {"safety": 0.0, "pp_mean": 3.0, "pp_cap": 0.0},
              (nb, el, ctx.area, ctx.outer, pop, ctx.dem, ctx.tp, county, nc, land), xy, refine.rule_breaks, flagged, 3)
    if P.cur is None:
        return f"{code} {ch}: the map breaks a limit"
    c0 = P.compact(P.a)
    P.run(polish, until_stall=True)
    P.escape(polish)
    apart = sum(P.pieces(P.a, d)[1] != 1 for d in range(K))
    s1, old = splits(P.a), None
    opt = web / f"optimized_{ch}.json"
    r = {"state": code, "chamber": ch, "seats": K, "splits": s1, "forced": forced, "groups": len(G), "pp0": round(c0, 4),
         "pp": round(P.compact(P.a), 4), "rules": int(P.base_rules), "apart": int(apart), "grouping_s": round(t1 - t0), "s": round(time.time() - t0)}
    if opt.exists():
        m = json.loads(opt.read_text())
        old = next((e for e in m["plans"] if e["kind"] == "compact_county" and not e.get("rank")), None)
        r.update(served_splits=old and old["county_splits"], served_pp=old and old["pp_mean"], cap=m.get("county_split_cap"))
    try:
        e = np.asarray(json.loads((web / "enacted.json").read_text())[ch]["district"])
        r["enacted_splits"] = splits(np.unique(e, return_inverse=True)[1])
    except Exception:  # noqa: BLE001  (no enacted map on file)
        pass
    np.save(out / f"{code}_{ch}.npy", (P.a + 1).astype(np.uint16))
    with open(out / "results.jsonl", "a") as f:
        f.write(json.dumps(r) + "\n")
    return json.dumps(r)


def safe(job):
    try:
        return chamber(job)
    except Exception as e:  # noqa: BLE001
        return f"{job[0]} {job[1]}: PROBLEM {e!r}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("only", nargs="*")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--give-up", type=float, default=300, help="seconds after the grouping without a map before giving up")
    ap.add_argument("--polish", type=float, default=60)
    a = ap.parse_args()
    global GIVE_UP
    GIVE_UP = a.give_up  # (the workers are forked: they see it)
    a.out.mkdir(parents=True, exist_ok=True)
    jobs = [(s, ch, a.seconds, a.polish, a.out) for s, v in STATES.items() for ch, c in v["chambers"].items()
            if c["seats"] > 1 and os.path.exists(WEB_ROOT / s / "graph.json") and (not a.only or s in a.only or f"{s}:{ch}" in a.only)
            and not (a.out / f"{s}_{ch}.npy").exists()]
    jobs.sort(key=lambda j: j[1] != "congress")
    print(len(jobs), "chambers", flush=True)
    with mp.get_context("fork").Pool(limits.workers(), maxtasksperchild=1) as pool:
        for x in pool.imap_unordered(safe, jobs, chunksize=1):
            print(time.strftime("%H:%M"), x, flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
