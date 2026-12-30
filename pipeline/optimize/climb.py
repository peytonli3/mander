"""Polish every map a chamber serves with hull_polish.py, and climb the compactness levels (user, 2026-12-16).

    .venv/bin/python pipeline/optimize/climb.py FL congress --seconds 60 --out DIR [--only compact|gerry|fair]

Every distinct map served (not the alternatives) is polished until it stalls, at most --seconds (user, 2026-12-18: 150, so a round of polish and bursts takes at most
5 minutes; 60 s cut big states off while still improving, no limit at all was too long), then gerrymanders and
compact maps get redraws and bursts (burst_polish.py, at most --seconds more). A gerrymander without a compactness level
(user, 2026-12-17: the unrestricted map leads, the more compact ones follow from it; the others are only polished) that
stalls under the top compactness level gives up the seat that frees the most compactness and is polished again, and so on
until it reaches the top level; the map before each give-up is kept too. All of them are written as an optimized-format
folder for `optimize.py --merge`, which picks the best map per setting as always: a map with fewer seats is only shown
where no map with more seats is compact enough.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import gzip
import json
import multiprocessing as mp
import time

import numpy as np

import limits  # noqa: E402
import refine  # noqa: E402
from burst_polish import Burst  # noqa: E402
from metrics import PlanContext, tidy_from_meta, tidy_terms  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

G = {}


def setup(code, chamber):
    import math
    from water_cross import crossing_pairs, piece_land_edges
    web = WEB_ROOT / code
    p, edges = json.loads((web / "precincts.json").read_text()), json.loads((web / "graph.json").read_text())
    ctx, n = PlanContext(p, edges), p["n"]
    nb, el, land = ([[] for _ in range(n)] for _ in range(3))
    for k, (u, v, ln) in enumerate(edges):
        nb[u].append(v); el[u].append(ln); nb[v].append(u); el[v].append(ln)
        if ctx.land[k]:
            land[u].append(v); land[v].append(u)
    cr, pl = crossing_pairs(code, edges, np.asarray(ctx.land, bool)), piece_land_edges(code)
    refine.data_crosses.clear()
    if cr or pl:
        refine.data_crosses.append((cr, ctx.ea, ctx.eb, np.asarray(ctx.land, bool), pl))
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        B = np.frombuffer(f.read(), np.uint8).reshape(len(meta["plans"]), n)
    xy = np.array(json.loads((web / "centroids.json").read_text()), dtype=float)
    xy[:, 0] *= math.cos(math.radians(float(xy[:, 1].mean())))
    st = STATES[code]
    G.update(ctx=ctx, meta=meta, B=B, xy=xy, st=st, ch=st["chambers"][chamber],
             tidy={**tidy_from_meta(st["optimize"], meta, B, ctx), "water": 0.0},
             data=(nb, el, ctx.area, ctx.outer, np.array(p["pop"], float), ctx.dem, ctx.tp, ctx.county, ctx.n_counties, land),
             flagged=[tuple(edges[k][:2]) for k in pl] if pl else ())


def fair_score(e):
    from optimize import competitive_value, proportional_value, typical_value
    meta, tidy, k = G["meta"], G["tidy"], G["ch"]["seats"]
    kind = e["kind"].removesuffix("_county")
    if kind == "competitive":
        core = lambda s: competitive_value(s, meta.get("symmetric"))  # noqa: E731
    elif kind == "proportional":
        pc, sw = G["st"]["optimize"]["proportional"], float(G["ctx"].dem.sum() / G["ctx"].tp.sum())
        core = lambda s: proportional_value(s, sw, pc["swing_range"], pc["swing_step"])  # noqa: E731
    elif kind == "symmetric" and meta.get("symmetric"):
        core = lambda s: typical_value(s, meta["symmetric"])  # noqa: E731
    elif kind == "power":
        import power
        pc = G["st"]["optimize"]["proportional"]
        core = lambda s: power.seat_units(s, e["target"], G["ch"]["supermajority"], pc["swing_range"])  # noqa: E731
    else:
        return None
    return lambda s, pp, off: core(s) + tidy_terms(pp, tidy, 0, k, off)


def one(job):
    i, seconds, seed = job
    e, meta = G["meta"]["plans"][i], G["meta"]
    t0 = time.time()
    gerry, compact = e["kind"] == "gerrymander", e["kind"] in ("compact", "compact_county")
    county = bool(e.get("county")) or e["kind"].endswith("_county")
    cap = -1
    if county:
        cap = e["county_splits"] if compact else meta["county_split_cap"]
    score = None if gerry or compact else fair_score(e)
    if not gerry and not compact and score is None:
        return i, [], "no score for this kind"
    P = Burst(G["B"][i], G["ch"]["seats"], e["target"] if gerry else None, e.get("margin") or 0.0 if gerry else 0.0,
               0.0 if compact else e.get("pp_floor") or 0.0, cap, G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"],
               refine.rule_breaks, G["flagged"], seed, score)
    if P.cur is None:
        return i, [], "breaks a rule as served; left alone"
    c0, out, path = P.compact(P.a), [], []
    top = max(meta["pp_floor_levels"]["county" if county else "off"]) if gerry else 0
    won = lambda: int((P.t > 0.5 + P.margin).sum())  # noqa: E731
    if gerry and not G.get("quick"):  # (user, 2026-12-28: shape alone first, then the site's formula)
        out.append(P.clean(seconds).astype(np.uint8))
        path.append(f"cleaned {P.compact(P.a):.4f}")
    while True:
        P.run(seconds, until_stall=True)
        if G.get("quick"):  # (one polish round, no redraws or bursts, no seats given up: 2026-12-19, user)
            P.t = np.bincount(P.a, P.own, P.k) / np.bincount(P.a, P.tp, P.k)
            out.append((P.a + 1).astype(np.uint8))
            path.append(f"{won()}@{P.compact(P.a):.4f}" if gerry else f"{P.compact(P.a):.4f}")
            break
        if gerry or compact:  # (fair maps: redrawn districts rarely keep the shares their score needs)
            P.escape(seconds)
        P.t = np.bincount(P.a, P.own, P.k) / np.bincount(P.a, P.tp, P.k)
        c = P.compact(P.a)
        out.append((P.a + 1).astype(np.uint8))
        path.append(f"{won()}@{c:.4f}" if gerry else f"{c:.4f}")
        if not gerry or e.get("pp_floor") or c >= top or won() <= 1 or not P.drop_seat():
            break
    return i, out, f"{c0:.4f} -> {' '.join(path)} ({time.time() - t0:.0f} s)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", choices=("compact", "gerry", "fair"))
    ap.add_argument("--quick", action="store_true", help="one polish round per map, no redraws, bursts or seats given up")
    ap.add_argument("--plans", default=None, help="only these positions (comma-separated)")
    a = ap.parse_args()
    setup(a.state, a.chamber)
    G["quick"] = a.quick
    group = lambda e: "gerry" if e["kind"] == "gerrymander" else "compact" if e["kind"].startswith("compact") else "fair"  # noqa: E731
    jobs, seen = [], set()
    # (Any first: a map shared with other margins is then climbed by plain seats won)
    for i, e in sorted(enumerate(G["meta"]["plans"]), key=lambda x: bool(x[1].get("margin"))):
        if e.get("rank") or (a.only and group(e) != a.only) or (a.plans and str(i) not in a.plans.split(",")):
            continue
        # a map serving several settings is polished once per party, margin and county setting
        # (2026-12-18: the same map under several margins, as Any and In reach often are, is polished once; the pick tries
        # every map in every setting. Maps with a compactness level keep one per margin: their polish keeps the margin's seats)
        k = (G["B"][i].tobytes(), e["kind"], e.get("target"), e.get("margin") if e.get("pp_floor") else None, bool(e.get("county")))
        if k not in seen:
            seen.add(k)
            jobs.append((i, a.seconds, 7919 * i + 1))
    t0, plans, entries = time.time(), [], []
    print(f"[{a.state} {a.chamber}] {len(jobs)} maps", flush=True)
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, out, msg in pool.imap_unordered(one, jobs, chunksize=1):
            e = G["meta"]["plans"][i]
            print(f"[{a.state} {a.chamber}] {i} {e['kind']} {e.get('target') or ''} {e.get('margin') if e.get('margin') is not None else ''}"
                  f"{' county' if e.get('county') else ''} level {e.get('pp_floor')}: {msg}", flush=True)
            for pl in out:
                plans.append(pl)
                entries.append({k: v for k, v in e.items() if k in ("kind", "target", "margin", "county", "pp_floor", "wins", "based_on",
                                                                    "author", "target_seats", "swing_range")})
    if plans:
        a.out.mkdir(parents=True, exist_ok=True)
        meta = {**{k: v for k, v in G["meta"].items() if k != "plans"}, "plans": entries}
        (a.out / f"optimized_{a.chamber}.json").write_text(json.dumps(meta))
        with gzip.open(a.out / f"optimized_{a.chamber}.bin.gz", "wb") as f:
            f.write(np.stack(plans).tobytes())
    print(f"[{a.state} {a.chamber}] done in {(time.time() - t0) / 60:.1f} min, {len(plans)} maps", flush=True)


if __name__ == "__main__":
    main()
