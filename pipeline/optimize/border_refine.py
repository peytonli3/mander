"""Border refinement of a gerrymander (2026-12-04, the user's design): precinct swaps across the borders of the districts
closest to the setting's line, run by a scheduler try whenever a search chunk stalls (optimize.run_job).

For each district D within 5 share points of the line, closest first; for each of its neighbors N, the most extreme
first (share farthest from 50%):

1. Candidates: N's precincts touching D, most favorable to the party first; D's precincts touching N, least favorable
   first.
2. Alternate: add the next N-side precinct to the swap (N -> D), then D-side precincts (D -> N) until the D -> N
   population is at least the N -> D population, and so on. A precinct the swap would strand (cut off from its own
   district) joins the swap -- at most 2 per added precinct; a candidate that would strand more is skipped.
3. Stop when D's share has not risen over the last 10 added precincts, when no candidates are left, or before N's
   distance from 50% would come down to D's.
4. Of the swap sets built along the way, the best valid one is applied if the setting's ranking improves (rules: both
   districts contiguous, population tolerance, compactness level, county-split cap, no new reliance on crossing water
   links or a precinct's separate land piece).
5. Re-check the closest district: if it is still D, go on with D's next neighbor; if not, start over with the new one.
"""
from collections import deque

import numpy as np

from pipeline.core.metrics import compactness, gerry_key, pop_share

NEAR = 0.05  # districts within 5 share points of the line (user, 2026-12-04)
MAX_STRANDED = 2  # stranded precincts carried along per added precinct (user, 2026-12-04)
FLAT = 10  # stop once D's share has not risen over the last 10 added precincts (user, 2026-12-04)

_cache = {}


def setup(code, p, edges):
    """Per-state arrays (cached per process)."""
    if code in _cache:
        return _cache[code]
    from pipeline.core.metrics import PlanContext
    from pipeline.build.precinct_pieces import piece_land_violations
    from pipeline.build.water_cross import crossing_pairs, piece_land_edges, violations
    ctx = PlanContext(p, edges)
    n = p["n"]
    land = [[] for _ in range(n)]
    graph = [[] for _ in range(n)]  # every link the contiguity rule counts (water links included)
    for k, (u, v, _ln) in enumerate(edges):
        graph[u].append(v)
        graph[v].append(u)
        if ctx.land[k]:
            land[u].append(v)
            land[v].append(u)
    ea, eb = np.asarray(ctx.ea), np.asarray(ctx.eb)
    el = np.asarray([ln for _, _, ln in edges], dtype=float)
    landm = np.asarray(ctx.land, bool)
    crosses, plands = crossing_pairs(code, edges, landm), piece_land_edges(code)

    def breaks(plan):
        if not crosses and not plands:
            return 0
        return violations(plan, ea, eb, landm, crosses) + piece_land_violations(plan, ea, eb, plands)
    d = dict(n=n, land=land, graph=graph, ea=ea, eb=eb, el=el, area=np.asarray(ctx.area, float), outer=np.asarray(ctx.outer, float),
             pop=np.asarray(p["pop"], float), dem=np.asarray(ctx.dem, float), tp=np.asarray(ctx.tp, float),
             county=np.asarray(ctx.county), n_counties=ctx.n_counties, breaks=breaks)
    _cache[code] = d
    return d


def _connected(a, d, members, land):
    if not members:
        return False
    seen, q = {members[0]}, deque([members[0]])
    while q:
        x = q.popleft()
        for y in land[x]:
            if a[y] == d and y not in seen:
                seen.add(y)
                q.append(y)
    return len(seen) == len(members)


def _stranded(a, d, removed, land, pop):
    """Precincts of district d cut off from its main part (the most populous piece) once `removed` leave it."""
    rest = [u for u in np.flatnonzero(a == d) if u not in removed]
    left, comps = set(rest), []
    while left:
        s = left.pop()
        comp, q = [s], deque([s])
        while q:
            x = q.popleft()
            for y in land[x]:
                if y in left:
                    left.discard(y)
                    comp.append(y)
                    q.append(y)
        comps.append(comp)
    if len(comps) <= 1:
        return []
    comps.sort(key=lambda c: -pop[c].sum())
    return [u for c in comps[1:] for u in c]


def refine(plan, D_, seats, target, margin, floor, cap, tol, tidy):
    """Border refinement of `plan` (labels 1..seats). D_: setup(). Returns (plan, swaps applied)."""
    a = np.asarray(plan, dtype=np.int64).copy()
    land, graph, pop, dem, tp = D_["land"], D_["graph"], D_["pop"], D_["dem"], D_["tp"]
    ideal = pop.sum() / seats
    lo, hi = ideal * (1 - tol), ideal * (1 + tol)
    k1 = seats + 1
    thr = 0.5 + margin
    good = dem if target == "dem" else tp - dem

    def key(b):
        P = np.bincount(b, pop, k1)[1:]
        if P.min() < lo or P.max() > hi:
            return None
        A = np.bincount(b, D_["area"], k1)[1:]
        per = np.bincount(b, D_["outer"], k1).astype(float)
        cut = b[D_["ea"]] != b[D_["eb"]]
        per += np.bincount(b[D_["ea"]][cut], D_["el"][cut], k1) + np.bincount(b[D_["eb"]][cut], D_["el"][cut], k1)
        pp = 4 * np.pi * A / np.maximum(per[1:], 1e-9) ** 2
        if floor and compactness(pp) + 1e-12 < floor:
            return None
        if cap is not None and cap >= 0:
            cc = np.zeros((k1, D_["n_counties"]), dtype=bool)
            cc[b, D_["county"]] = True
            if int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum()) > cap:
                return None
        share = np.bincount(b, dem, k1)[1:] / np.maximum(np.bincount(b, tp, k1)[1:], 1e-9)
        return (-D_["breaks"](b),) + tuple(gerry_key(share, target, margin, pp, tidy, off=pop_share(P, tol))[:3])

    def tshare(b):
        return np.bincount(b, good, k1) / np.maximum(np.bincount(b, tp, k1), 1e-9)

    cur = key(a)
    if cur is None:
        return a, 0
    lean = np.where(tp > 0, good / np.maximum(tp, 1e-9), 0.5)
    applied = 0
    done = set()
    while True:
        t = tshare(a)
        near = sorted((d for d in range(1, k1) if abs(t[d] - thr) < NEAR and d not in done), key=lambda d: abs(t[d] - thr))
        if not near:
            break
        D = near[0]
        nbs = {int(a[v]) for u in np.flatnonzero(a == D) for v in land[u] if a[v] != D}
        restart = False
        for N in sorted(nbs, key=lambda x: -abs(t[x] - 0.5)):
            got = _swap(a, D, N, land, graph, pop, good, tp, lean, key, cur)
            if got is not None:
                a, cur = got
                applied += 1
                t = tshare(a)
                near2 = sorted((d for d in range(1, k1) if abs(t[d] - thr) < NEAR and d not in done),
                               key=lambda d: abs(t[d] - thr))
                if not near2 or near2[0] != D:
                    restart = True
                    break
        if not restart:
            done.add(D)
    return a, applied


def _swap(a, D, N, land, graph, pop, good, tp, lean, key, cur):
    """Build the N <-> D swap (see the module doc); returns (new plan, key) of the best improving valid set, or None."""
    cN = sorted({u for u in np.flatnonzero(a == N) if any(a[v] == D for v in land[u])}, key=lambda u: -lean[u])
    cD = sorted({u for u in np.flatnonzero(a == D) if any(a[v] == N for v in land[u])}, key=lambda u: lean[u])
    S_in, S_out = [], []  # N -> D, D -> N
    in_set, out_set = set(), set()
    iN = iD = 0
    hist = []
    best = None

    def share_of(d_nodes_add, d_nodes_sub, base_d):
        G = good[a == base_d].sum() + good[d_nodes_add].sum() - good[d_nodes_sub].sum()
        T = tp[a == base_d].sum() + tp[d_nodes_add].sum() - tp[d_nodes_sub].sum()
        return G / T if T > 0 else 0.5

    def add(side):
        """Add the next qualifying candidate (plus what it strands) to one side; False if none is left."""
        nonlocal iN, iD
        cands, i, own, members, mset = (cN, iN, N, S_in, in_set) if side == "in" else (cD, iD, D, S_out, out_set)
        while i < len(cands):
            u = cands[i]
            i += 1
            if u in in_set or u in out_set:
                continue
            strand = _stranded(a, own, mset | {u}, graph, pop)
            strand = [x for x in strand if x not in mset]
            if len(strand) > MAX_STRANDED:
                continue  # (non-qualifying: it would strand too many)
            for x in [u] + strand:
                members.append(x)
                mset.add(x)
            if side == "in":
                iN = i
            else:
                iD = i
            return True
        if side == "in":
            iN = i
        else:
            iD = i
        return False

    while True:
        if not add("in"):
            break
        while pop[S_out].sum() < pop[S_in].sum():
            if not add("out"):
                break
        sD = share_of(S_in, S_out, D)
        sN = share_of(S_out, S_in, N)
        if abs(sN - 0.5) <= abs(sD - 0.5):
            break  # (stop before N's distance from 50% comes down to D's)
        n_added = len(S_in) + len(S_out)
        hist.append((n_added, sD))
        b = a.copy()
        b[S_in] = D
        b[S_out] = N
        kb = key(b)
        if kb is not None and kb > cur and (best is None or kb > best[1]):
            dn, nn = np.flatnonzero(b == D).tolist(), np.flatnonzero(b == N).tolist()
            if _connected(b, D, dn, graph) and _connected(b, N, nn, graph):
                best = (b, kb)
        # flat: D's share no higher than it was FLAT added precincts ago -> stop
        back = [s for m, s in hist if m <= n_added - FLAT]
        if back and sD <= back[-1] + 1e-12:
            break
    return best
