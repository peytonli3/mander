"""Repair broken best maps with as few changes as possible (2026-12-15, user's design).

    MANDER_TRIAL=1 .venv/bin/python pipeline/optimize/repair_maps.py AL congress --src data/trial_stage/AL --out DIR [--seconds 30]
    MANDER_TRIAL=1 .venv/bin/python pipeline/optimize/repair_maps.py AL congress --harder --src DIR --out DIR2

A map breaks when its state's precincts or links are corrected: a district that was joined only through a link that
isn't there comes apart. For every setting whose best map in --src has a district in pieces:

1. reconnect: each loose part either goes to the district it borders most, or is joined back by the lightest chain of
   precincts, whichever moves fewer people;
2. rebalance: border precincts move until every district is inside its population limit (optimize.repair_plan);
3. a search of at most --seconds: single border precincts and swaps of two, for the setting's own score, at the
   compactness level, county-split cap and water rules in force now. It aims at the broken map's score, not above it;
   among maps equally close to that score, the one that moved the fewest people wins.

Writes the repaired maps as an optimized-format folder for `optimize.py --merge` (they compete with every saved map
under the setting's ranking) and repair_<chamber>.json. --harder: for the settings whose seats the repair didn't win
back and no saved map has either, the normal full search, from the repaired map and from the best map served now.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import argparse
import gzip
import heapq
import json
import math
import multiprocessing as mp
import random
import tempfile
import time

import numpy as np

import limits  # noqa: E402
import optimize as opt  # noqa: E402
import power  # noqa: E402
import refine  # noqa: E402
from metrics import (PlanContext, compactness, gerry_key, pop_share, hard_wins, tidy_from_meta, tidy_terms)  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

W = {}  # the chamber's data, shared with the worker processes


def setting(e):
    return "|".join(str(e.get(k, "")) for k in ("kind", "target", "margin", "county")) + f"|{W['level'](e)}"


def load_maps(folder, chamber, n):
    meta = json.loads((folder / f"optimized_{chamber}.json").read_text())
    with gzip.open(folder / f"optimized_{chamber}.bin.gz") as f:
        return meta, np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n).astype(np.int64)


def setup(code, chamber, src_meta=None):
    st = STATES[code]
    cfg, ch = st["optimize"], st["chambers"][chamber]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx, n = PlanContext(p, edges), p["n"]
    from water_cross import crossing_pairs, piece_land_edges
    cr, pl = crossing_pairs(code, edges, np.asarray(ctx.land, bool)), piece_land_edges(code)
    blocked = set(int(k) for k in pl)  # (links no district may rely on: not links for the repair either, 2026-12-19)
    nbrs, elen = [[] for _ in range(n)], [[] for _ in range(n)]
    land = [[] for _ in range(n)]
    for k, (u, v, ln) in enumerate(edges):
        if k in blocked:
            continue
        nbrs[u].append(v); elen[u].append(ln); nbrs[v].append(u); elen[v].append(ln)
        if ctx.land[k]:
            land[u].append(v); land[v].append(u)
    if cr or pl:
        refine.data_crosses.append((cr, ctx.ea, ctx.eb, np.asarray(ctx.land, bool), pl))
    meta, plans = load_maps(web, chamber, n)
    old = (src_meta or meta)["pp_floor_levels"]

    def level(e):
        """Which compactness level a gerrymander belongs to (its position in its own file's list)."""
        if e["kind"] not in ("gerrymander", "power"):
            return ""
        lv = (meta if e.get("_served") else {"pp_floor_levels": old})["pp_floor_levels"]["county" if e["county"] else "off"]
        return int(np.argmin([abs(x - e["pp_floor"]) for x in lv]))

    W.update(code=code, chamber=chamber, cfg=cfg, ch=ch, p=p, edges=edges, ctx=ctx, n=n, nbrs=nbrs, elen=elen, land=land,
             seats=ch["seats"], tol=ch["pop_tolerance"], pop=np.asarray(p["pop"], float), meta=meta, plans=plans, level=level,
             tidy={**tidy_from_meta(cfg, meta, plans, ctx), "water": 0.0}, profs=opt.profile_targets(code, chamber, ch["seats"], ctx),
             statewide=float(ctx.dem.sum() / ctx.tp.sum()), border_len=sum(x[2] for x in edges),
             usable=np.array([k not in blocked for k in range(len(edges))]))


def rules(e):
    """(compactness floor, county-split cap or -1) a map of this setting must meet today."""
    m = W["meta"]
    if e["kind"] in ("compact", "compact_county"):
        return 0.0, -1
    if e["kind"] in ("gerrymander", "power"):
        c = bool(e["county"])
        return m["pp_floor_levels"]["county" if c else "off"][W["level"](e)], (m["county_split_cap"] if c else -1)
    now = next((x for x in m["plans"] if x["kind"] == e["kind"] and not x.get("rank")), e)
    return now.get("pp_floor", 0.0), (m["county_split_cap"] if e["kind"].endswith("_county") else -1)


def value_fn(e):
    """The setting's ranking as one number: f(shares, Polsby-Popper per district, county splits)."""
    k, kind, tidy, pc = W["seats"], e["kind"], W["tidy"], W["cfg"]["proportional"]
    if kind == "compact":
        return lambda s, pp, sp, off: compactness(pp)
    if kind == "compact_county":
        return lambda s, pp, sp, off: compactness(pp) - sp
    if kind == "power":
        sup = W["ch"]["supermajority"]
        return lambda s, pp, sp, off: power.seat_units(s, e["target"], sup, pc["swing_range"]) + tidy_terms(pp, tidy, 0, k, off)
    if kind == "gerrymander":
        def f(s, pp, sp, off):
            key = gerry_key(s, e["target"], e["margin"], pp, tidy, off=off)
            tie = 0.5 + 0.5 * key[2] / (1 + abs(key[2]))
            return key[0] if e["margin"] < 0 else key[0] + tie if e["margin"] == 0 else key[0] + (key[1] + tie) / (k + 2)
        return f
    tgt = opt.fair_target(kind, W["profs"])
    return lambda s, pp, sp, off: opt.fair_value(kind, s, W["statewide"], pc, tgt) + tidy_terms(pp, tidy, 0, k, off)


def goal_seats(e, s):
    """Seats toward the setting's goal at the 2024 vote (None: the setting has no seat goal)."""
    d = int((s > 0.5).sum())
    if e["kind"] == "gerrymander":
        return hard_wins(s, e["target"], e["margin"])
    if e["kind"] == "power":
        return d if e["target"] == "dem" else len(s) - d
    if e["kind"].startswith("competitive"):
        return int((np.abs(s - 0.5) <= 0.05).sum())
    if e["kind"].startswith("proportional"):
        return -abs(d - e["target_seats"])
    if e["kind"].startswith("symmetric"):
        return -abs(d - round(W["profs"]["symmetric"]["now_target"]))
    return None


def parts(a, d):
    """Connected parts of district d, the one with the most residents first."""
    left, out = set(np.flatnonzero(a == d).tolist()), []
    while left:
        s = left.pop()
        comp, stack = [s], [s]
        while stack:
            for v in W["nbrs"][stack.pop()]:
                if v in left:
                    left.discard(v); comp.append(v); stack.append(v)
        out.append(comp)
    return sorted(out, key=lambda c: (W["pop"][c].sum(), len(c)), reverse=True)


def broken(a):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    ea, eb, n = W["ctx"].ea, W["ctx"].eb, W["n"]
    q = (a[ea] == a[eb]) & W["usable"]
    return connected_components(coo_matrix((np.ones(q.sum()), (ea[q], eb[q])), shape=(n, n)), directed=False)[0] > W["seats"]


def chain_back(a, part, main, d, adj):
    """The lightest chain of other districts' precincts joining `part` to `main` over `adj`, if those districts stay whole."""
    pop, goal, dist, prev = W["pop"], set(main), {u: 0.0 for u in part}, {}
    heap = [(0.0, u) for u in part]
    while heap:
        c, u = heapq.heappop(heap)
        if c > dist[u]:
            continue
        if u in goal:
            path, x = [], prev.get(u)
            while x is not None and a[x] != d:
                path.append(x); x = prev.get(x)
            b = a.copy(); b[path] = d
            gave = {int(a[x]) for x in path}
            return (path, b) if all(len(parts(b, e)) == len(parts(a, e)) for e in gave) else None
        for v in adj[u]:
            c2 = c + (0.0 if a[v] == d else pop[v] + 1e-3)
            if c2 < dist.get(v, math.inf):
                dist[v], prev[v] = c2, u
                heapq.heappush(heap, (c2, v))
    return None


def reconnect(a):
    a, notes = a.copy(), []
    for _ in range(10_000):
        todo = [(d, ps) for d in range(1, W["seats"] + 1) for ps in [parts(a, d)] if len(ps) > 1]
        if not todo:
            return a, notes
        d, ps = min(todo, key=lambda x: W["pop"][x[1][-1]].sum())
        part, inside = ps[-1], set(ps[-1])
        touch = {}
        for adj_only in (W["land"], W["nbrs"]):  # a neighbor over land first
            for u in part:
                for v, ln in zip(W["nbrs"][u], W["elen"][u]):
                    if v not in inside and v in adj_only[u]:
                        touch[int(a[v])] = touch.get(int(a[v]), 0.0) + ln
            if touch:
                break
        people = float(W["pop"][part].sum())
        back = (chain_back(a, part, ps[0], d, W["land"]) or chain_back(a, part, ps[0], d, W["nbrs"])) if people > 0 else None
        if back and W["pop"][back[0]].sum() < people:
            a = back[1]; notes.append(("joined back", int(W["pop"][back[0]].sum())))
        else:
            a[part] = max(touch, key=touch.get); notes.append(("given away", int(people)))
    raise RuntimeError("could not reconnect")


class Tally:
    """District sums of a plan, updated one precinct at a time."""

    def __init__(self, a):
        c, k = W["ctx"], W["seats"] + 1
        self.a = a
        self.P, self.D, self.V, self.A = (np.bincount(a, w, k).astype(float) for w in (W["pop"], c.dem, c.tp, c.area))
        self.per = np.bincount(a, c.outer, k).astype(float)
        el = np.asarray([x[2] for x in W["edges"]], float)
        cut = a[c.ea] != a[c.eb]
        self.per += np.bincount(a[c.ea][cut], el[cut], k) + np.bincount(a[c.eb][cut], el[cut], k)
        self.cc = np.zeros((k, c.n_counties), dtype=np.int64)
        np.add.at(self.cc, (a, c.county), 1)
        self.splits = int(np.maximum((self.cc[1:] > 0).sum(0) - 1, 0).sum())

    def move(self, u, dst):
        a, c = self.a, W["ctx"]
        src = a[u]
        ds, dd = -c.outer[u], c.outer[u]
        for x, ln in zip(W["nbrs"][u], W["elen"][u]):
            ds += ln if a[x] == src else -ln
            dd += -ln if a[x] == dst else ln
        for arr, w in ((self.P, W["pop"][u]), (self.D, c.dem[u]), (self.V, c.tp[u]), (self.A, c.area[u])):
            arr[src] -= w; arr[dst] += w
        self.per[src] += ds; self.per[dst] += dd
        co = c.county[u]
        self.cc[src, co] -= 1; self.cc[dst, co] += 1
        # (a district leaving a county it isn't alone in: one split fewer; entering one: one more)
        self.splits += int(self.cc[dst, co] == 1) - int(self.cc[src, co] == 0)
        a[u] = dst

    def shares(self):
        return self.D[1:] / np.maximum(self.V[1:], 1e-9)

    def pp(self):
        return 4 * math.pi * self.A[1:] / self.per[1:] ** 2


def stays_whole(a, d, u, adj, alone_ok):
    """u's neighbors in d still meet without u, over `adj`."""
    want = [v for v in adj[u] if a[v] == d]
    if len(want) <= 1:
        return alone_ok or len(want) == 1
    seen, stack, left = {want[0], u}, [want[0]], set(want[1:])
    while stack and left:
        for y in adj[stack.pop()]:
            if a[y] == d and y not in seen:
                seen.add(y); left.discard(y); stack.append(y)
    return not left


def search(orig, start, e, seconds, seed):
    """Step 3. Returns (plan, its value, the broken map's value, rule problems left)."""
    rng, f = random.Random(seed), value_fn(e)
    floor, cap = rules(e)
    pop, tol, k, land, nbrs = W["pop"], W["tol"], W["seats"], W["land"], W["nbrs"]
    ideal = pop.sum() / k
    t0 = Tally(orig.copy())
    aim = f(t0.shares(), t0.pp(), t0.splits, pop_share(t0.P[1:], tol))
    T = Tally(start.copy())
    a = T.a
    rb = [refine.rule_breaks(a)]

    def state():
        pp = T.pp()
        bad = (np.maximum(np.abs(T.P[1:] / ideal - 1) - tol, 0).sum() + max(0.0, floor - compactness(pp))
               + (0.01 * max(0, T.splits - cap) if cap >= 0 else 0.0))
        return bad, f(T.shares(), pp, T.splits, pop_share(T.P[1:], tol))

    def energy(bad, v, moved):  # the rules, then the lost score, then (a hair) the people moved
        return 1000 * bad + max(0.0, aim - v) + 1e-3 * moved / ideal

    def rank(bad, v, moved, r):
        return (-r, -round(bad, 9), round(min(v, aim), 4), -moved)
    moved = float(pop[a != orig].sum())
    bad, v = state()
    cur = energy(bad, v, moved)
    best, best_a, best_v = rank(bad, v, moved, rb[0]), a.copy(), v
    changed = np.unique(np.concatenate([a[a != orig], orig[a != orig]]))
    near = set(changed.tolist()) | {int(a[y]) for x in np.flatnonzero(np.isin(a, changed)) for y in nbrs[x]}
    region = np.flatnonzero(np.isin(a, list(near))).tolist()
    end = time.time() + seconds
    last = time.time()
    while time.time() < end and time.time() - last < seconds / 3:
        heat = 0.02 * (0.01 ** (1 - (end - time.time()) / seconds))
        off = np.flatnonzero(a != orig)
        for _ in range(100):
            if len(off) and rng.random() < 0.25:  # put a changed precinct back
                u = int(off[rng.randrange(len(off))]); dst = int(orig[u])
                if a[u] == dst or not any(a[x] == dst for x in land[u]):
                    continue
            else:
                u = region[rng.randrange(len(region))]
                out = [int(a[x]) for x in land[u] if a[x] != a[u]]
                if not out:
                    continue
                dst = out[rng.randrange(len(out))]
            src = int(a[u])
            if not (stays_whole(a, src, u, nbrs, False) and stays_whole(a, src, u, land, True)):
                continue
            undo, m2 = [(u, src)], moved + pop[u] * (int(dst != orig[u]) - int(src != orig[u]))
            T.move(u, dst)
            if rng.random() < 0.5:  # a swap: a precinct of dst beside src comes back
                w = u
                for _hop in range(12):
                    w = land[w][rng.randrange(len(land[w]))]
                    if w != u and a[w] == dst and any(a[x] == src for x in land[w]):
                        if stays_whole(a, dst, w, nbrs, False) and stays_whole(a, dst, w, land, True):
                            m2 += pop[w] * (int(src != orig[w]) - int(dst != orig[w]))
                            T.move(w, src); undo.append((w, dst))
                        break
            b2, v2 = state()
            e2 = energy(b2, v2, m2)
            ok = e2 <= cur or rng.random() < math.exp(-(e2 - cur) / heat)
            if ok and refine.data_crosses:
                r2 = refine.rule_breaks(a)
                ok = r2 <= rb[0]
            else:
                r2 = rb[0]
            if not ok:
                for x, back in reversed(undo):
                    T.move(x, back)
                continue
            cur, moved, rb[0] = e2, m2, r2
            rk = rank(b2, v2, m2, r2)
            if rk > best:
                best, best_a, best_v, last = rk, a.copy(), v2, time.time()
        if time.time() - last > seconds / 6 and not np.array_equal(a, best_a):  # back to the best and try again
            T = Tally(best_a.copy()); a = T.a
            rb[0], moved = -best[0], -best[3]
            cur = energy(*state(), moved)
    return best_a, best_v, aim, (-best[0], -best[1])


def repair_one(job):
    idx, plan, e, seconds = job
    t0, out = time.time(), {"i": idx, "setting": setting(e)}
    try:
        a, notes = reconnect(plan)
        g = W["nx"]
        a = np.asarray(opt.repair_plan(a, g, W["seats"], W["tol"], seed=idx, label=out["setting"]), dtype=np.int64)
        b, v, aim, left = search(plan, a, e, seconds, idx)
    except (SystemExit, RuntimeError) as x:
        return idx, None, {**out, "failed": str(x)}
    to, tb = Tally(plan.copy()), Tally(b.copy())
    pop = W["pop"]
    out.update(steps=notes, start_moved=int(pop[a != plan].sum()), moved=int(pop[b != plan].sum()), share=round(float(pop[b != plan].sum() / pop.sum()), 5),
               value_before=round(float(aim), 5), value=round(float(v), 5), seats_before=goal_seats(e, to.shares()), seats=goal_seats(e, tb.shares()),
               seconds=round(time.time() - t0, 1))
    ok = not broken(b) and opt._valid(b, g, W["seats"], W["tol"]) and left[0] == 0 and left[1] <= 1e-9
    if not ok:
        out["failed"] = f"rules not met (water {left[0]}, other {left[1]:.5f})"
    return idx, (b if ok else None), out


def write(out_dir, chamber, rows):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"optimized_{chamber}.json").write_text(json.dumps({"plans": [e for e, _ in rows]}))
    with gzip.open(out_dir / f"optimized_{chamber}.bin.gz", "wb") as f:
        f.write(np.stack([b for _, b in rows]).astype(np.uint8).tobytes() if rows else b"")


def harder(src, out_dir):
    """Step 4: the normal full search for every setting still short of the broken map's seats."""
    ch = W["chamber"]
    report = json.loads((src / f"repair_{ch}.json").read_text())
    meta, plans = load_maps(src, ch, W["n"])
    by = {e["repair_of"]: pl for e, pl in zip(meta["plans"], plans)}
    cfg, m, seats, ctx = W["cfg"], W["meta"], W["seats"], W["ctx"]
    served = {setting({**e, "_served": True}): i for i, e in enumerate(m["plans"]) if not e.get("rank")}
    steps = int(m.get("max_steps") or cfg["steps"][ch])
    factor = steps / cfg["steps"][ch]
    chunk = max(1, int(2_000 * factor)) if factor < 1 else 2_000
    patience = 4 if factor < 1 else int(math.floor(4.5 * factor))
    sw = cfg["seat_weights"]
    base = dict(p=W["p"], edges=W["edges"], tol=W["tol"], seats=seats, coarse=None, burst_length=cfg["burst_length"],
                binary=opt.rustrecom_binary(), tmp=tempfile.mkdtemp(prefix="mander-repair-"), water_weight=sw.get("water", 0.0),
                water_cap=sw.get("water_cap", 1.0), water_cap_min=sw.get("water_cap_min", 0.0), max_steps=steps,
                level_max_steps=steps, chunk_steps=chunk, patience=patience)
    tidy, shown = tidy_from_meta(cfg, m, W["plans"], ctx), []
    jobs, kinds = [], {}
    for r in report:
        now = W["plans"][served[r["setting"]]] if r["setting"] in served else None
        e = r["entry"]
        have = [goal_seats(e, Tally(x.copy()).shares()) for x in (by.get(r["i"]), now) if x is not None]
        if r["seats_before"] is None or (have and max(have) >= r["seats_before"]):
            continue
        floor, cap = rules(e)
        o = {"objective": "mander"}
        j = {**base, "region_weight": cfg["county_region_weight"] if cap >= 0 else 0}
        if e["kind"] == "gerrymander":
            o.update(goal="seats", target=e["target"], margin=e["margin"], progress_weight=sw["progress"], safety_weight=sw["safety"], line_safety=1,
                     packing_weight=sw["packing"], target_first="seats")
            j.update(min_improvement=1e-4, min_gain_phase_rel=0.02, polish_steps=max(1_000, steps // 4),
                     border={"code": W["code"], "tidy": tidy}, levels=[floor])
        elif e["kind"] == "power":
            o.update(power.objective(e["target"], seats, W["ch"]["supermajority"], cfg["proportional"]["swing_range"]))
            j.update(min_improvement=cfg["min_improvement"], levels=[floor])
        else:
            o.update(opt.fair_goal(e["kind"], cfg["proportional"], opt.fair_target(e["kind"], W["profs"])), pp_floor=floor, soft_floor=True,
                     pp_weight=tidy["pp_mean"], pp_cap=tidy["pp_cap"], pp_zero=tidy.get("pp_zero", 0.0), water_weight=tidy.get("water", 0.0),
                     water_cap=tidy.get("water_cap", 1.0), water_cap_min=tidy.get("water_cap_min", 0),
                     even_weight=tidy.get("pop", 0.0), even_tol=W["tol"])
            if not e["kind"].startswith("symmetric"):
                o["target_first"] = e["kind"].split("_")[0]
            j.update(min_improvement=1e-3, min_improvement_rel=1e-3, hard_finish=True)
        if cap >= 0:
            o.update(county_col="county", max_splits=cap)
        shown.append(f"{r['setting']}: had {r['seats_before']}, now {have}")
        for q, start in enumerate((by.get(r["i"]), now)):
            if start is not None:
                jid = f"{r['setting']}#{q}"
                kinds[jid] = e
                jobs.append({**j, "id": jid, "objective": o, "start": start.astype(np.uint8), "seed": 40_000 + 100 * len(jobs)})
    print(f"[{W['code']} {ch}] {len(shown)} settings short of seats, {len(jobs)} full searches\n  " + "\n  ".join(shown), flush=True)
    if not jobs:
        return
    res = opt.run_all(jobs, f"{ch}/repair")
    rows = [(kinds[jid], np.asarray(pl, np.int64)) for jid, rs in res.items() for _, pl, _ in rs]
    for e, pl in rows:
        print(f"  {setting(e)}: seats {goal_seats(e, Tally(pl.copy()).shares())}", flush=True)
    write(out_dir, ch, rows)


def main():
    import networkx as nx
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state"); ap.add_argument("chamber")
    ap.add_argument("--src", type=Path, required=True); ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--limit", type=int, default=0, help="(tests) only the first few maps")
    ap.add_argument("--harder", action="store_true")
    x = ap.parse_args()
    if x.harder:
        setup(x.state, x.chamber)
        return harder(x.src, x.out)
    meta = json.loads((x.src / f"optimized_{x.chamber}.json").read_text())
    setup(x.state, x.chamber, meta)
    _, plans = load_maps(x.src, x.chamber, W["n"])
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": W["p"]["pop"][i]}) for i in range(W["n"]))
    g.add_edges_from((a, b) for a, b, _ in W["edges"])
    W["nx"] = g
    best = [(i, e) for i, e in enumerate(meta["plans"]) if not e.get("rank")]
    jobs = [(i, plans[i], e, x.seconds) for i, e in best if broken(plans[i])]
    if x.limit:
        jobs = jobs[: x.limit]
    print(f"[{x.state} {x.chamber}] {len(jobs)} of {len(best)} best maps in pieces", flush=True)
    rows, report, entry, t0 = [], [], dict(best), time.time()
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, b, r in pool.imap_unordered(repair_one, jobs):
            e = entry[i]
            floor, _ = rules(e)
            e2 = {**{k: v for k, v in e.items() if k in ("kind", "target", "margin", "county", "target_seats", "swing_range", "author", "based_on")},
                  "pp_floor": floor}
            r["entry"] = e2
            if "seats_before" not in r:
                r["seats_before"] = goal_seats(e, Tally(plans[i].copy()).shares())
            report.append(r)
            print("  " + json.dumps({k: v for k, v in r.items() if k not in ("entry", "steps")}), flush=True)
            if b is not None:
                rows.append(({**e2, "repair_of": i}, b))
    write(x.out, x.chamber, rows)
    (x.out / f"repair_{x.chamber}.json").write_text(json.dumps(report))
    lost = sum(r["seats_before"] is not None and r.get("seats", -999) < r["seats_before"] for r in report)
    print(f"[{x.state} {x.chamber}] repaired {len(rows)} of {len(jobs)}, {lost} with fewer seats ({(time.time() - t0) / 60:.1f} min)", flush=True)


if __name__ == "__main__":
    main()
