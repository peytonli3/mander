"""Anytime optimizer: many short tries, spread over the settings where they can gain the most.

    .venv/bin/python pipeline/optimize/scheduler.py NC congress --minutes 30
    .venv/bin/python pipeline/optimize/scheduler.py --all --hours 8          # every optimized chamber, round-robin

Each round, for one chamber:

1. Pick tries. A setting (party, margin, whole counties or not, compactness level) is picked with probability
   rising with its headroom (seats short of the theoretical maximum) and recent gains, falling with rounds
   without a gain. Each try starts from one of:
   - warm: the setting's own map or one of its alternatives;
   - neighbor: the best map of a neighboring setting (the next lower compactness level, the next margin, or the
     county version of the setting); the search climbs to the setting's level without losing a seat;
   - variety: a map from the variety pool (below) -- maps a seat or two short of the best but very different from
     it, kept so the search does not get stuck in one basin;
   - cold: one of the party's most favorable random plans.
   Every try (rescues aside) first tries to crack: an explicit move that merges an opponent
   district with one or two neighboring won districts (opponent districts the party comes closest to winning
   first, safest won neighbors first) and draws many balanced re-splits of that area, keeping one that wins every
   new district (one more seat). Then a short push phase (pull toward the next seat, conceded districts unpacked,
   safety ignored), then a short regular search (optimize.run_job; RustReCom short bursts with the site's ranking).
2. Select: every try's map competes with the served maps and the archive (optimize.assemble).
3. Variety pool: maps within two seats of the party's best, at least 25% of residents different from every pool
   map and every best map, up to 16 per party and county mode (data/pool/<STATE>/<chamber>.npz).
4. Polish the maps that are new on the site (refine.py --only-new), then select again.

Rescue tries come first each round: when the most compact map improves, the compactness levels rise and a map can
fall just below its level; archived maps within 5% below a level with more seats than the level's map climb back to
it without losing a seat (Rust floor_climb, the first phase of every search at a level).

Tries are deliberately short (a quarter of a full search's budget): many varied tries beat a few long ones.
"""
import sys
from pathlib import Path
import argparse
import gzip
import hashlib
import json
import math
import multiprocessing as mp
import os
import subprocess
import tempfile
import time
from collections import deque

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import breadth_first_order, minimum_spanning_tree

from pipeline.core import limits
from pipeline.core.metrics import PlanContext, plan_difference
from pipeline.optimize.optimize import add_existing, assemble, plan_key, run_job, rustrecom_binary
from pipeline.core.states import STATES

ROOT = Path(__file__).resolve().parents[2]
from pipeline.core.paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: F401  (live or trial)
PY = [str(ROOT / ".venv/bin/python"), "-W", "ignore"]
POOL_MAX, POOL_SEATS, POOL_DIFF = 16, 2, 0.25
START_MIX = (("warm", 0.45), ("neighbor", 0.2), ("variety", 0.2), ("cold", 0.15))
YOUNG_MIX = (("warm", 0.3), ("neighbor", 0.2), ("variety", 0.0), ("cold", 0.5))  # first rounds of a new chamber
YOUNG_ROUNDS = 4
KINDS = ("rescue", "submission") + tuple(x for x, _ in START_MIX)
PUSH = {"progress_weight": 0.5, "safety_weight": 0.0, "packing_weight": -0.3}  # unpack conceded districts


# ---------------------------------------------------------------- cracking

class Region:
    """Precinct graph arrays for the cracking move (built once per worker)."""
    def __init__(self, p, edges, target):
        self.n = p["n"]
        self.pop = np.asarray(p["pop"], float)
        dem, rep = np.asarray(p["dem"], float), np.asarray(p["rep"], float)
        self.good = dem if target == "dem" else rep  # target party's votes
        self.tp = dem + rep
        e = np.asarray([(a, b) for a, b, _ in edges], dtype=np.int64)
        self.ea, self.eb = e[:, 0], e[:, 1]


def _share(R, nodes):
    tp = R.tp[nodes].sum()
    return R.good[nodes].sum() / tp if tp > 0 else 0.5


def _split(R, nodes, k, ideal, tol, thr, rng, draws):
    """Best balanced split of `nodes` (connected) into k parts along random spanning trees: the split whose least
    favorable part has the highest target share. Returns (parts, min share) or None."""
    nodes = np.asarray(nodes)
    loc = -np.ones(R.n, dtype=np.int64)
    loc[nodes] = np.arange(len(nodes))
    m = (loc[R.ea] >= 0) & (loc[R.eb] >= 0)
    ia, ib = loc[R.ea[m]], loc[R.eb[m]]
    pop, good, tp = R.pop[nodes], R.good[nodes], R.tp[nodes]
    best = None
    for _ in range(draws):
        w = rng.random(len(ia)) + 1e-9
        t = minimum_spanning_tree(coo_matrix((w, (ia, ib)), shape=(len(nodes), len(nodes))).tocsr())
        order, pred = breadth_first_order(t, 0, directed=False, return_predecessors=True)
        if len(order) < len(nodes):
            return None  # not connected
        sp, sg, st = pop.copy(), good.copy(), tp.copy()
        for v in order[:0:-1]:
            u = pred[v]
            sp[u] += sp[v]; sg[u] += sg[v]; st[u] += st[v]
        tot = sp[0]
        lo, hi = ideal * (1 - tol), ideal * (1 + tol)
        cand = np.flatnonzero((sp >= lo) & (sp <= hi) & (tot - sp >= (k - 1) * lo) & (tot - sp <= (k - 1) * hi))
        cand = cand[cand != 0]
        if not len(cand):
            continue
        share_in = sg[cand] / np.maximum(st[cand], 1e-9)
        if k == 2:
            share_out = (sg[0] - sg[cand]) / np.maximum(st[0] - st[cand], 1e-9)
            score = np.minimum(share_in, share_out)
            j = int(np.argmax(score))
            if best is None or score[j] > best[1]:
                v = cand[j]
                inside = _subtree(order, pred, v, len(nodes))
                best = ([nodes[inside], nodes[~inside]], float(score[j]))
        else:  # peel off one district the party wins, then split the rest
            for j in np.argsort(-share_in)[:3]:
                if share_in[j] <= thr:
                    break
                inside = _subtree(order, pred, cand[j], len(nodes))
                rest = _split(R, nodes[~inside], k - 1, ideal, tol, thr, rng, max(3, draws // 10))
                if rest is None:
                    continue
                sc = min(float(share_in[j]), rest[1])
                if best is None or sc > best[1]:
                    best = ([nodes[inside]] + rest[0], sc)
                break
    return best


def _grow_sorted(R, nodes, ideal, tol, thr, rng, seed, aim=None, size=None):
    """Sorting crack: grow one district inside `nodes` from `seed`, precinct by precinct, keeping its target share
    just above the threshold -- while above thr + slack it takes the least favorable bordering precinct (soaking up
    opponent voters), otherwise the most favorable one -- until it reaches the ideal population. Builds districts a
    random spanning-tree split essentially never draws: a winning district sorted out of an unfavorable area, its
    opponent-heavy rest left to the neighbors. Returns a boolean mask over `nodes`, or None."""
    nodes = np.asarray(nodes)
    loc = -np.ones(R.n, dtype=np.int64)
    loc[nodes] = np.arange(len(nodes))
    m = (loc[R.ea] >= 0) & (loc[R.eb] >= 0)
    ia, ib = loc[R.ea[m]], loc[R.eb[m]]
    nb = [[] for _ in range(len(nodes))]
    for x, y in zip(ia.tolist(), ib.tolist()):
        nb[x].append(y); nb[y].append(x)
    pop, good, tp = R.pop[nodes], R.good[nodes], R.tp[nodes]
    t = np.where(tp > 0, good / np.maximum(tp, 1e-9), thr) + rng.normal(0, 0.02, len(nodes))  # noise: varied tries
    size = ideal if size is None else min(max(size, ideal * (1 - tol / 2)), ideal * (1 + tol / 2))
    lo, hi = max(size - ideal * tol / 4, ideal * (1 - tol)), min(size + ideal * tol / 4, ideal * (1 + tol))
    inside = np.zeros(len(nodes), dtype=bool)
    front = np.zeros(len(nodes), dtype=bool)
    inside[seed] = True
    for v in nb[seed]:
        front[v] = True
    P, G, T = pop[seed], good[seed], tp[seed]
    aim = thr + 0.01 if aim is None else aim

    def cuts(v):
        # would taking v split what is left? its outside neighbors must still meet without v (local search,
        # up to 60 precincts; a precinct that fails is skipped for now)
        out = [w for w in nb[v] if not inside[w]]
        if len(out) <= 1:
            return False
        need, seen, queue = set(out[1:]), {out[0], v}, [out[0]]
        while queue and need and len(seen) < 60:
            u = queue.pop(0)
            for w in nb[u]:
                if w not in seen and not inside[w]:
                    seen.add(w); need.discard(w); queue.append(w)
        return bool(need)

    blocked = np.zeros(len(nodes), dtype=bool)
    while P < lo:
        f = np.flatnonzero(front & ~inside & ~blocked & (pop + P <= hi))
        if not len(f):
            return None
        share = G / T if T > 0 else thr
        v = int(f[np.argmin(t[f])] if share > aim else f[np.argmax(t[f])])
        if cuts(v):
            blocked[v] = True
            continue
        blocked[:] = False
        inside[v] = True
        front[v] = False
        P, G, T = P + pop[v], G + good[v], T + tp[v]
        for w in nb[v]:
            if not inside[w]:
                front[w] = True
    if not (T > 0 and G / T > thr):
        return None
    return inside


def _subtree(order, pred, v, n):
    inside = np.zeros(n, dtype=bool)
    inside[v] = True
    for u in order:  # BFS order: a node's parent comes first
        if u != v and pred[u] >= 0 and inside[pred[u]]:
            inside[u] = True
    return inside


def crack(R, plan, seats, tol, margin, rng, draws=200, max_splits=-1, county=None):
    """One more seat by cracking an opponent district into its won neighbors (see the module doc). Returns the new
    plan or None."""
    a = np.asarray(plan, dtype=np.int64).copy()
    thr = 0.5 + max(margin, 0.0)
    ideal = R.pop.sum() / seats
    sh = {d: _share(R, np.flatnonzero(a == d)) for d in range(1, seats + 1)}
    won = {d for d, t in sh.items() if t > thr}
    adj = {d: set() for d in sh}
    diff = a[R.ea] != a[R.eb]
    for x, y in zip(a[R.ea[diff]], a[R.eb[diff]]):
        adj[int(x)].add(int(y)); adj[int(y)].add(int(x))
    lost = sorted((d for d in sh if d not in won), key=lambda d: -sh[d])  # closest to winnable first
    for c in lost[:3]:
        nb = sorted((w for w in adj[c] if w in won), key=lambda w: -sh[w])[:3]
        groups = [(w,) for w in nb] + [(w1, w2) for i, w1 in enumerate(nb) for w2 in nb[i + 1:]]  # all touch c
        for grp in groups:
            ds = (c,) + grp
            nodes = np.flatnonzero(np.isin(a, ds))
            if _share(R, nodes) <= thr + 0.001:
                continue  # the area as a whole can't elect them all
            res = _split(R, nodes, len(ds), ideal, tol, thr, rng, draws)
            if res is None or res[1] <= thr:
                continue
            b = a.copy()
            for d, part in zip(ds, res[0]):
                b[part] = d
            if max_splits >= 0 and county is not None and _splits(b, county, seats) > max_splits:
                continue
            return b
    return None


def _connected_without(a, nb, v, d, limit=400):
    """Does district d stay connected if precinct v leaves it? (local search among d's precincts around v; a
    district joined only far away counts as cut)"""
    out = [w for w in nb[v] if a[w] == d]
    if len(out) <= 1:
        return len(out) == 1
    need, seen, queue = set(out[1:]), {out[0], v}, deque([out[0]])
    while queue and need and len(seen) < limit:
        u = queue.popleft()
        for w in nb[u]:
            if w not in seen and a[w] == d:
                seen.add(w); need.discard(w); queue.append(w)
    return not need


def equalize(R, nb, plan, seats, tol, thr, region, max_moves=20_000, width=0.02):
    """Single-precinct moves between the districts of `region`: population first (no move may add to a district's
    excess beyond tol, and moves that cut it are preferred), then the sum over districts of a concave score of the
    target share, -exp(-(share - thr) / width), so votes flow from safe districts to marginal and lost ones, also
    through chains of districts. Never loses a won seat; districts stay contiguous. Returns the new plan."""
    a = np.asarray(plan, dtype=np.int64).copy()
    k1 = seats + 1
    P, G, T = np.bincount(a, R.pop, k1), np.bincount(a, R.good, k1), np.bincount(a, R.tp, k1)
    ideal = R.pop.sum() / seats
    inreg = np.zeros(k1, dtype=bool)
    inreg[list(region)] = True
    U, V = np.concatenate([R.ea, R.eb]), np.concatenate([R.eb, R.ea])  # move U to V's district
    m = inreg[a[U]] & inreg[a[V]]
    U, V = U[m], V[m]
    tabu = np.zeros(len(a), dtype=np.int64)

    def phi(x):
        return -np.exp(-(x - thr) / width)

    def vio(x):
        return np.maximum(np.abs(x / ideal - 1) - tol, 0)

    for it in range(max_moves):
        src, dst = a[U], a[V]
        mm = src != dst
        u, s_, d_ = U[mm], src[mm], dst[mm]
        pu, gu, tu = R.pop[u], R.good[u], R.tp[u]
        dv = vio(P[s_] - pu) + vio(P[d_] + pu) - vio(P[s_]) - vio(P[d_])
        s0, d0 = G[s_] / T[s_], G[d_] / T[d_]
        s1, d1 = (G[s_] - gu) / np.maximum(T[s_] - tu, 1e-9), (G[d_] + gu) / (T[d_] + tu)
        gain = phi(s1) + phi(d1) - phi(s0) - phi(d0) - 1e3 * dv
        ok = (dv <= 1e-12) & (tabu[u] <= it) & ~((s0 > thr) & (s1 <= thr)) & ~((d0 > thr) & (d1 <= thr)) & (gain > 1e-9)
        idx = np.flatnonzero(ok)
        if not len(idx):
            break
        tried, moved = set(), False
        for j in idx[np.argsort(-gain[idx])][:200]:
            x = int(u[j])
            if x in tried:
                continue
            tried.add(x)
            if _connected_without(a, nb, x, s_[j]):
                sd, dd = s_[j], d_[j]
                a[x] = dd
                P[sd] -= R.pop[x]; P[dd] += R.pop[x]; G[sd] -= R.good[x]; G[dd] += R.good[x]
                T[sd] -= R.tp[x]; T[dd] += R.tp[x]
                tabu[x] = it + 50  # no moving straight back
                moved = True
                break
        if not moved:
            break
    return a


def sort_crack(R, nb, plan, seats, tol, margin, rng, tries=4):
    """One more seat by sorting (see the module doc): regrow the lost district closest to winning from inside its
    own area, just above the threshold (_grow_sorted, so it collects the favorable precincts scattered through an
    unfavorable area), hand its leftovers to the neighbors, then equalize the area (2-3 districts around it) so the
    neighbors absorb them -- first within a looser population bound, then within the real one. Returns a plan with
    one more seat or None."""
    a = np.asarray(plan, dtype=np.int64)
    thr = 0.5 + max(margin, 0.0)
    ideal = R.pop.sum() / seats
    k1 = seats + 1
    sh = np.bincount(a, R.good, k1)[1:] / np.maximum(np.bincount(a, R.tp, k1)[1:], 1e-9)
    wins = int((sh > thr).sum())
    adj = {d: set() for d in range(1, k1)}
    diff = a[R.ea] != a[R.eb]
    for x, y in zip(a[R.ea[diff]], a[R.eb[diff]]):
        adj[int(x)].add(int(y)); adj[int(y)].add(int(x))
    lost = [int(d) + 1 for d in np.argsort(-sh) if sh[d] <= thr]
    for c in lost[:2]:
        for hops in (2, 3):
            reg, fr = {c}, {c}
            for _ in range(hops):
                fr = {x for d in fr for x in adj[d]} - reg
                reg |= fr
            nodes = np.flatnonzero(np.isin(a, list(reg)))
            if _share(R, nodes) <= thr + 0.005:
                continue
            own = np.flatnonzero(a[nodes] == c)
            for _ in range(tries):
                inside = _grow_sorted(R, nodes, ideal, tol, thr, rng, int(rng.choice(own)))
                if inside is None:
                    continue
                b = a.copy()
                left = np.flatnonzero(b == c)
                b[left] = 0
                b[nodes[inside]] = c
                queue = deque(int(v) for v in left if b[v] == 0 and any(b[w] > 0 and b[w] != c for w in nb[v]))
                while queue:  # leftovers: flood in from the neighboring districts
                    v = queue.popleft()
                    if b[v] != 0:
                        continue
                    t = [b[w] for w in nb[v] if b[w] > 0 and b[w] != c]
                    if t:
                        b[v] = max(set(t), key=t.count)
                        queue.extend(w for w in nb[v] if b[w] == 0)
                b[b == 0] = c  # enclosed by the new district
                b = _reattach(b, nb, R.n, reg)
                b = equalize(R, nb, b, seats, 0.02, thr, reg)
                b = equalize(R, nb, b, seats, tol, thr, reg)
                s2 = np.bincount(b, R.good, k1)[1:] / np.maximum(np.bincount(b, R.tp, k1)[1:], 1e-9)
                dev = np.abs(np.bincount(b, R.pop, k1)[1:] / ideal - 1).max()
                if (s2 > thr).sum() > wins and dev <= tol:
                    return b
    return None


def _reattach(b, nb, n, districts):
    """Each detached piece of these districts joins the neighboring district it touches most."""
    from scipy.sparse.csgraph import connected_components
    ea = np.fromiter((u for u in range(n) for w in nb[u] if w > u), dtype=np.int64)
    eb = np.fromiter((w for u in range(n) for w in nb[u] if w > u), dtype=np.int64)
    for d in districts:
        same = (b[ea] == d) & (b[eb] == d)
        idx = np.flatnonzero(b == d)
        if not len(idx):
            continue
        loc = -np.ones(n, dtype=np.int64)
        loc[idx] = np.arange(len(idx))
        g = coo_matrix((np.ones(int(same.sum())), (loc[ea[same]], loc[eb[same]])), shape=(len(idx), len(idx)))
        k, lab = connected_components(g, directed=False)
        if k <= 1:
            continue
        big = np.argmax(np.bincount(lab, weights=None))
        for comp in range(k):
            if comp == big:
                continue
            piece = idx[lab == comp]
            t = [int(b[w]) for u in piece for w in nb[u] if b[w] != d]
            if t:
                b[piece] = max(set(t), key=t.count)
    return b


def _splits(a, county, seats):
    cc = np.zeros((seats + 1, county.max() + 1), dtype=bool)
    cc[a, county] = True
    return int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum())


# ---------------------------------------------------------------- relay crack (2026-12-04, the user's design)

def _relay_cut(R, nodes, ideal, tol, thr, rng, draws, touch):
    """Best balanced 2-way cut of `nodes` (one connected area: a parent district and one of its donors) along random
    spanning trees. Returns (upper mask, ...) where the upper part (to the parent) has the highest target share among
    cuts where the lower part (the donor) stays above the line and the upper part touches the parent's own parent
    (`touch`: mask over `nodes` of precincts touching it; None for the root). None if no such cut."""
    loc = -np.ones(R.n, dtype=np.int64)
    loc[nodes] = np.arange(len(nodes))
    m = (loc[R.ea] >= 0) & (loc[R.eb] >= 0)
    ia, ib = loc[R.ea[m]], loc[R.eb[m]]
    pop, good, tp = R.pop[nodes], R.good[nodes], R.tp[nodes]
    tch = touch.astype(float) if touch is not None else np.zeros(len(nodes))
    lo, hi = ideal * (1 - tol), ideal * (1 + tol)
    best = None
    for _ in range(draws):
        w = rng.random(len(ia)) + 1e-9
        tr = minimum_spanning_tree(coo_matrix((w, (ia, ib)), shape=(len(nodes), len(nodes))).tocsr())
        order, pred = breadth_first_order(tr, 0, directed=False, return_predecessors=True)
        if len(order) < len(nodes):
            return None  # (not connected)
        sp, sg, st, sc = pop.copy(), good.copy(), tp.copy(), tch.copy()
        for v in order[:0:-1]:
            u = pred[v]
            sp[u] += sp[v]; sg[u] += sg[v]; st[u] += st[v]; sc[u] += sc[v]
        cand = np.flatnonzero((sp >= lo) & (sp <= hi) & (sp[0] - sp >= lo) & (sp[0] - sp <= hi))
        cand = cand[cand != 0]
        for v in cand:
            s_in = sg[v] / max(st[v], 1e-9)
            s_out = (sg[0] - sg[v]) / max(st[0] - st[v], 1e-9)
            t_in, t_out = sc[v] > 0, sc[0] - sc[v] > 0
            for up_is_in, s_up, s_down, t_up in ((True, s_in, s_out, t_in), (False, s_out, s_in, t_out)):
                if s_down <= thr or (touch is not None and not t_up):
                    continue
                if best is None or s_up > best[0]:
                    inside = _subtree(order, pred, v, len(nodes))
                    best = (s_up, inside if up_is_in else ~inside)
    return None if best is None else best[1]


def relay_crack(R, nb, plan, seats, tol, margin, rng, draws=150, max_splits=-1, county=None):
    """One more seat by relaying votes (when the crack and the sorting crack fail). For each of the 2 lost districts
    closest to the line (the root):

    1. Tree: won districts around the root, breadth-first. At the smallest depth where it is possible, add won
       districts (most surplus votes first, each with its path to the root) until the tree's combined target share is
       above the line.
    2. Collapse it from the deepest layer: each district and its parent are merged and re-split along random spanning
       trees (150 draws); the part that goes to the parent has the highest target share among cuts where the donor
       stays above the line and the parent's part still touches its own parent. After each step the rest of the tree
       must still clear the line together.
    3. Success: the root wins, every donor still wins, the county-split cap holds.
    Returns the new plan or None."""
    a = np.asarray(plan, dtype=np.int64).copy()
    thr = 0.5 + max(margin, 0.0)
    ideal = R.pop.sum() / seats
    k1 = seats + 1
    G, T = np.bincount(a, R.good, k1), np.bincount(a, R.tp, k1)
    sh = G / np.maximum(T, 1e-9)
    dadj = {d: set() for d in range(1, k1)}
    cutm = a[R.ea] != a[R.eb]
    for x, y in zip(a[R.ea[cutm]].tolist(), a[R.eb[cutm]].tolist()):
        dadj[x].add(y); dadj[y].add(x)
    lost = [d for d in sorted(range(1, k1), key=lambda d: -sh[d]) if sh[d] <= thr][:2]
    for c in lost:
        parent, depth, q = {c: None}, {c: 0}, deque([c])
        while q:
            x = q.popleft()
            for y in dadj[x]:
                if y not in parent and sh[y] > thr:
                    parent[y], depth[y] = x, depth[x] + 1
                    q.append(y)
        tree = None
        for maxd in range(1, max(depth.values()) + 1):
            cands = sorted((d for d in parent if 0 < depth[d] <= maxd), key=lambda d: -(G[d] - thr * T[d]))
            tr, g, tt = {c}, G[c], T[c]
            for d in cands:
                path = []
                x = d
                while x not in tr:
                    path.append(x)
                    x = parent[x]
                for x in path:
                    tr.add(x); g += G[x]; tt += T[x]
                if g / tt > thr:
                    break
            if g / tt > thr:
                tree = tr
                break
        if tree is None:
            continue
        b = a.copy()
        ok = True
        rest = set(tree)
        for d in sorted(tree - {c}, key=lambda d: -depth[d]):
            P = parent[d]
            gp = parent[P]
            nodes = np.flatnonzero((b == d) | (b == P))
            touch = None
            if gp is not None:
                gmask = np.zeros(R.n, dtype=bool)
                gmask[np.flatnonzero(b == gp)] = True
                touch = np.array([any(gmask[w] for w in nb[u]) for u in nodes], dtype=bool)
            up = _relay_cut(R, nodes, ideal, tol, thr, rng, draws, touch)
            if up is None:
                ok = False
                break
            b[nodes[up]] = P
            b[nodes[~up]] = d
            rest.discard(d)
            idx = np.isin(b, list(rest))
            if R.good[idx].sum() / max(R.tp[idx].sum(), 1e-9) <= thr:
                ok = False  # (the shorter tree no longer clears the line)
                break
        if not ok:
            continue
        s2 = np.bincount(b, R.good, k1) / np.maximum(np.bincount(b, R.tp, k1), 1e-9)
        if s2[c] <= thr or any(s2[d] <= thr for d in tree - {c}):
            continue
        if max_splits >= 0 and county is not None and _splits(b, county, seats) > max_splits:
            continue
        return b
    return None


# ---------------------------------------------------------------- extension kick (redesigned 2026-12-04, the user's design)

EXTEND_DONOR_MARGIN = 0.10  # donors: opponent-held districts won by more than 10 margin points (user, 2026-12-04)
EXTEND_SEEDS = 4  # each donor's most favorable precincts as cluster seeds (user)
EXTEND_CAP = 0.33  # path + cluster at most 33% of a district's population (user)


def _pieces(b, d, land_nb, pop):
    """Connected pieces of district d (largest population first)."""
    left = set(np.flatnonzero(b == d).tolist())
    comps = []
    while left:
        s = left.pop()
        comp, q = [s], deque([s])
        while q:
            x = q.popleft()
            for y in land_nb[x]:
                if y in left:
                    left.discard(y)
                    comp.append(y)
                    q.append(y)
        comps.append(comp)
    comps.sort(key=lambda c: -pop[c].sum())
    return comps


def extend_start(R, nb, plan, seats, tol, margin, rng, seed):
    """A kick for a stuck setting (when the crack, sorting crack and relay crack all failed). Targets: the 2 lost
    districts closest to the line, the first one first (the second only if the first gains nothing).

    1. Donors: opponent-held districts at most 2 steps from the target in the district graph, won by the opponent by
       more than 10 margin points.
    2. Clusters: from each donor's 4 most favorable precincts, grow the connected set of the donor's precincts the
       party wins by more than the setting's line; precincts the cluster would cut off from the donor join it. Up to
       33% of a district. Clusters that meet are one. Each is ranked by its net vote margin.
    3. Order: the best cluster in a donor bordering the target first, then the rest by margin.
    4. For each cluster in turn: join it to the target along the path with the fewest total votes (path + cluster at
       most 33% of a district); a district the path cuts in two is reconnected by a 1-precinct-wide corridor around
       the new arm (or the cluster is skipped); population repair (optimize.repair_plan). Kept if the target's share
       rose; otherwise this target gives up. Stops once the target wins.
    Returns the new plan or None."""
    import heapq
    import networkx as nx
    from pipeline.optimize.optimize import repair_plan
    a = np.asarray(plan, dtype=np.int64).copy()
    n = len(a)
    k1 = seats + 1
    thr = 0.5 + margin
    ideal = R.pop.sum() / seats
    cap_pop = EXTEND_CAP * ideal
    lean = np.where(R.tp > 0, R.good / np.maximum(R.tp, 1), 0.5)
    g_nx = nx.Graph()
    g_nx.add_nodes_from((i, {"pop": float(R.pop[i])}) for i in range(n))
    g_nx.add_edges_from(zip(R.ea.tolist(), R.eb.tolist()))

    def shares(b):
        return np.bincount(b, R.good, k1) / np.maximum(np.bincount(b, R.tp, k1), 1e-9)

    sh = shares(a)
    targets = [d for d in sorted(range(1, k1), key=lambda d: -sh[d]) if sh[d] <= thr][:2]
    for T_ in targets:
        b0 = a.copy()
        dadj = {d: set() for d in range(1, k1)}
        cutm = b0[R.ea] != b0[R.eb]
        for x, y in zip(b0[R.ea[cutm]].tolist(), b0[R.eb[cutm]].tolist()):
            dadj[x].add(y); dadj[y].add(x)
        hop1 = set(dadj[T_])
        hop2 = {y for x in hop1 for y in dadj[x]} - hop1 - {T_}
        sh0 = shares(b0)
        donors = [x for x in hop1 | hop2 if sh0[x] < 0.5 - EXTEND_DONOR_MARGIN / 2]
        clusters = []  # (net margin, donor, precincts)
        seen = set()
        for x in donors:
            mem = np.flatnonzero((b0 == x) & (R.tp > 0))
            for s in mem[np.argsort(-lean[mem])][:EXTEND_SEEDS]:
                s = int(s)
                if s in seen or lean[s] <= thr:
                    continue
                cl, q, budget = [s], deque([s]), cap_pop - R.pop[s]
                inset = {s}
                while q and budget > 0:
                    u = q.popleft()
                    for v in nb[u]:
                        if v not in inset and b0[v] == x and lean[v] > thr and R.pop[v] <= budget:
                            inset.add(v); cl.append(v); q.append(v); budget -= R.pop[v]
                # precincts the cluster cuts off from the donor join it
                tmp = b0.copy()
                tmp[cl] = -1
                for piece in _pieces(tmp, x, nb, R.pop)[1:]:
                    cl.extend(piece)
                seen |= set(cl)
                if R.pop[cl].sum() > cap_pop:
                    continue
                clusters.append((float((2 * R.good[cl] - R.tp[cl]).sum()), x, cl))
        if not clusters:
            continue
        clusters.sort(key=lambda c: -c[0])
        first = next((c for c in clusters if c[1] in hop1), None)
        order = ([first] if first else []) + [c for c in clusters if c is not first]
        cur = b0
        gained = False
        for _m, _x, cl in order:
            # the path with the fewest total votes from the target to the cluster (outside the target)
            clset = set(cl)
            dist, prev, heap = {}, {}, []
            for u in np.flatnonzero(cur == T_):
                for v in nb[u]:
                    if cur[v] != T_:
                        c0 = R.tp[v] + 1.0
                        if c0 < dist.get(v, np.inf):
                            dist[v], prev[v] = c0, None
                            heapq.heappush(heap, (c0, v))
            hit = None
            while heap:
                dv, v = heapq.heappop(heap)
                if dv > dist.get(v, np.inf):
                    continue
                if v in clset:
                    hit = v
                    break
                for w in nb[v]:
                    if cur[w] != T_:
                        nd = dv + R.tp[w] + 1.0
                        if nd < dist.get(w, np.inf):
                            dist[w], prev[w] = nd, v
                            heapq.heappush(heap, (nd, w))
            if hit is None:
                continue
            path, x = [], prev[hit]
            while x is not None:
                path.append(x)
                x = prev[x]
            arm = [u for u in path if u not in clset] + cl
            if R.pop[arm].sum() > cap_pop:
                continue
            b = cur.copy()
            b[arm] = T_
            # a district the path cut in two: a 1-precinct-wide corridor around the arm reconnects it
            okc = True
            for M in {int(cur[u]) for u in path} - {T_}:
                pcs = _pieces(b, M, nb, R.pop)
                while okc and len(pcs) > 1:
                    main = set(pcs[0])
                    tgt = set(pcs[1])
                    # shortest corridor (fewest precincts) from the main piece to the cut-off piece, outside the target
                    pv, q2, found = {u: None for u in main}, deque(main), None
                    while q2 and found is None:
                        u = q2.popleft()
                        for w in nb[u]:
                            if w in pv or b[w] == T_:
                                continue
                            pv[w] = u
                            if w in tgt:
                                found = w
                                break
                            q2.append(w)
                    if found is None:
                        okc = False
                        break
                    y = pv[found]
                    while y is not None and y not in main:
                        b[y] = M
                        y = pv[y]
                    pcs = _pieces(b, M, nb, R.pop)
                if not okc:
                    break
            if not okc:
                continue
            try:
                b = np.asarray(repair_plan(b, g_nx, seats, tol, seed=seed, label="extend"), dtype=np.int64)
            except SystemExit:
                continue
            won = lambda x: int((shares(x)[1:] > thr).sum())  # noqa: E731
            if shares(b)[T_] > shares(cur)[T_] and won(b) >= won(cur):  # (improved: closer, no seat lost)
                cur, gained = b, True
                if shares(cur)[T_] > thr:
                    break
            else:
                break  # (not improved: this target gives up)
        if gained:
            return cur
    return None


def try_job(job):
    """A scheduler try: optional crack, then optimize.run_job (push phase + short regular search)."""
    if job.get("deadline") is not None and time.time() > job["deadline"]:
        return job["id"], [], 0, "late"  # (a time-limited round: tries not started by its end don't run)
    cr = job.pop("crack", None)
    ext = job.pop("extend", None)
    note = ""
    if cr:
        # the crack's own moves (re-splits, sorting, equalizing) never use connections no district may rely on
        # (through a precinct's separate land piece, or across open water with no bridge or ferry)
        nr = WEB_ROOT / job["p"].get("state", "") / "piece_land_edges.json"
        bad = set(json.loads(nr.read_text())) if nr.exists() else set()
        R = Region(job["p"], [e for k, e in enumerate(job["edges"]) if k not in bad], cr["target"])
        rng = np.random.default_rng(job["seed"])
        new = crack(R, job["start"], job["seats"], job["tol"], cr["margin"], rng, draws=cr["draws"],
                    max_splits=cr["max_splits"], county=np.asarray(cr["county"]) if cr["county"] is not None else None)
        if new is None and cr.get("sort", True):
            nb = [[] for _ in range(R.n)]
            for x, y in zip(R.ea.tolist(), R.eb.tolist()):
                nb[x].append(y); nb[y].append(x)
            new = sort_crack(R, nb, job["start"], job["seats"], job["tol"], cr["margin"], rng)
            if new is not None and cr["max_splits"] >= 0 and cr["county"] is not None \
                    and _splits(new, np.asarray(cr["county"]), job["seats"]) > cr["max_splits"]:
                new = None
            note = "sorted" if new is not None else ""
        if new is None:
            # relay crack: votes passed toward the lost district through a tree of won districts
            nb = [[] for _ in range(R.n)]
            for x, y in zip(R.ea.tolist(), R.eb.tolist()):
                nb[x].append(y); nb[y].append(x)
            new = relay_crack(R, nb, job["start"], job["seats"], job["tol"], cr["margin"], rng, draws=cr["draws"],
                              max_splits=cr["max_splits"], county=np.asarray(cr["county"]) if cr["county"] is not None else None)
            note = "relayed" if new is not None else ""
            if new is None and ext:
                # everything else stuck: the extension kick
                new = extend_start(R, nb, job["start"], job["seats"], job["tol"], ext["margin"], rng, job["seed"])
                note = "extended" if new is not None else ""
        if new is not None:
            job["start"] = new.astype(np.uint8)
            note = note or "cracked"
            if note == "extended":  # (the push phase cleans the arm up)
                job["pre_phase"] = (PUSH, max(1_000, job["max_steps"] // 3))
    try:
        jid, results, used = run_job(job)
    except Exception as e:  # one failed try must not end the round
        print(f"try {job['id']} failed: {str(e)[-300:]}", file=sys.stderr, flush=True)
        return job["id"], [], 0, "failed"
    return jid, results, used, note


def park_job(job):
    """Most districts over a +N line, by the old count (the "most over the line" alternative): from a served map of
    this setting or a lower margin, move votes toward the districts just under the line (equalize with the line as
    its target: through chains of districts, population first, never pushing a district over the line back under).
    A map built for a lower margin often has spare votes spread wider, so it can clear more districts at +N."""
    nr = WEB_ROOT / job["p"].get("state", "") / "piece_land_edges.json"
    bad = set(json.loads(nr.read_text())) if nr.exists() else set()
    R = Region(job["p"], [e for k, e in enumerate(job["edges"]) if k not in bad], job["target"])
    nb = [[] for _ in range(R.n)]
    for x, y in zip(R.ea.tolist(), R.eb.tolist()):
        nb[x].append(y); nb[y].append(x)
    try:
        plan = equalize(R, nb, job["start"], job["seats"], job["tol"], job["thr"], set(range(1, job["seats"] + 1)),
                        max_moves=job.get("moves", 20_000))
    except Exception as e:
        print(f"park {job['id']} failed: {str(e)[-200:]}", file=sys.stderr, flush=True)
        return job["id"], None
    return job["id"], plan.astype(np.uint8)


# ---------------------------------------------------------------- scheduling

def _skey(e):
    return f"{e['target']}|{e['margin']}|{int(e['county'])}|{e['pp_floor']}"


def _h(pl):
    return hashlib.sha1(np.asarray(pl, dtype=np.uint8).tobytes()).hexdigest()


BATCH = 8  # rolling rounds: selection after every 8 finished tries (a quarter of the old 32-try round; 2026-12-04)


def _kill_engines(tmps):
    import signal
    for line in subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout.splitlines():
        if "rustrecom" in line and any(str(tp) in line for tp in tmps):
            try:
                os.kill(int(line.split()[0]), signal.SIGKILL)
            except (ProcessLookupError, ValueError):
                pass


def _credit(meta, i):
    """The user credited for served map i (author, or the map it was polished from), or None. Rolling rounds keep this,
    not the index: a later selection can shorten the plan list, and the index then points past its end (2026-12-06)."""
    if i is None:
        return None
    e = meta["plans"][i]
    return e.get("author") or e.get("based_on")


UNIVERSAL = os.environ.get("MANDER_UNIVERSAL") == "1"
STEP_FACTOR = float(os.environ.get("MANDER_STEP_FACTOR", "1"))


def round_once(code, chamber, n_tries, rng, log, focus=None, start_plan=None, credit=None, no_polish=False, deadline=None,
               reach_boost=1.0, expected_boost=1.0, rolling=None, hard_deadline=None, soft_deadline=None):
    """One round (see the module doc). focus: only these setting keys; start_plan: every try starts from this plan
    (a submitted map; credit: its author, given to every map found from it). Returns (settings with a new best map,
    hashes of the tries' maps)."""
    st = STATES[code]
    cfg = st["optimize"]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    n = p["n"]
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n)
    ger = [(i, e) for i, e in enumerate(meta["plans"]) if e["kind"] == "gerrymander"]
    best = {_skey(e): i for i, e in ger if not e.get("rank")}
    alts = {}
    for i, e in ger:
        alts.setdefault(_skey(e), []).append(i)
    # scheduler state: per setting, tries and rounds without a gain
    sf = BUILD_ROOT / code / f"sched_{chamber}.json"
    S = json.loads(sf.read_text()) if sf.exists() else {"round": 0, "settings": {}}
    S["round"] += (BATCH / 32) if rolling is not None else 1  # (rolling: a batch counts as a quarter round)
    bounds = meta.get("vote_bound", {})
    weights, keys = [], [k for k in best if focus is None or k in focus]
    if not keys:
        return 0, set()
    for k in keys:
        e = meta["plans"][best[k]]
        s = S["settings"].setdefault(k, {"tries": 0, "stale": 0, "gains": 0})
        bound = bounds.get(e["target"], {}).get(str(e["margin"]), seats)
        head = max(0, bound - e["wins"]) / max(1, seats)
        w = ((1.0 + 4.0 * head) * (0.7 ** min(s["stale"], 6)) * (1.5 if s.get("last_gain", -9) >= S["round"] - 2 else 1)
             * (reach_boost if e["margin"] < 0 else 1.0) * (expected_boost if e["margin"] != 0 else 1.0))
        if UNIVERSAL:
            # universal run (user, 2026-12-05): settings at the vote bound are skipped; 3x for the focus settings --
            # no compactness level, In reach (re-weighted 90/7.5/2.5, never re-searched), a seat or more below the
            # bound, and the +5/+15 settings new for states of 4 seats or fewer
            if bound - e["wins"] <= 1e-9:
                w = 0.0
                s["stale"] = max(s["stale"], 1)  # (so the "every setting tried again" stop doesn't wait on it)
            elif ((e.get("pp_floor") or 0) == 0 or e["margin"] < 0 or bound - e["wins"] >= 1
                  or (seats <= 4 and abs(e["margin"]) in (0.025, 0.075) and e["margin"] > 0)):
                w *= 3.0
        weights.append(w)
    if sum(weights) <= 0:
        log(f"[{code} {chamber}] every setting is at its vote bound: nothing to search")
        if rolling is not None:
            rolling["nothing"] = True
        return 0, set()
    weights = np.asarray(weights) / sum(weights)
    # variety pool
    pf = ROOT / "data/pool" / code / f"{chamber}.npz"
    pool = dict(np.load(pf, allow_pickle=True)) if pf.exists() else {}
    pool_plans = list(pool.get("plans", []))
    pool_tags = list(pool.get("tags", []))  # "target|county"
    # pool maps saved before precinct pieces were split off: each piece takes its parent's district; any other
    # size mismatch (data rebuilt) is dropped
    sp = p.get("split_pieces") or {}
    fixed = []
    for pl, tg in zip(pool_plans, pool_tags):
        pl = np.asarray(pl)
        if len(pl) == n:
            fixed.append((pl, tg))
        elif sp and len(pl) == sp.get("n_before") and sp["n_before"] + len(sp["parent"]) == n:
            fixed.append((np.concatenate([pl, pl[np.asarray(sp["parent"], dtype=np.int64)]]).astype(np.uint8), tg))
    if len(fixed) != len(pool_plans):
        log(f"[{code} {chamber}] variety pool: dropped {len(pool_plans) - len(fixed)} maps from older data")
    pool_plans, pool_tags = [x for x, _ in fixed], [t for _, t in fixed]
    from pipeline.core.metrics import plan_metrics as _pm
    pool_pp = list(_pm(np.asarray(pool_plans), seats, ctx)["pp_mean"]) if pool_plans else []
    est = json.loads((web / f"ensemble_{chamber}_stats.json").read_text())
    with gzip.open(web / f"ensemble_{chamber}.bin.gz") as f:
        ens = np.frombuffer(f.read(), dtype=np.uint8).reshape(-1, n)
    order = np.lexsort((np.asarray(est.get("expected_seats", est["lean"])), np.asarray(est["dem_seats"])))
    favorable = {"dem": order[::-1][:50], "rep": order[:50]}
    levels = {}
    for k in keys:
        t, m, c, fl = k.split("|")
        levels.setdefault((t, c), set()).add(float(fl))
    levels = {k: sorted(v) for k, v in levels.items()}
    margins = sorted({float(k.split("|")[1]) for k in keys})

    steps = max(2_000, int(int(meta.get("max_steps", 20_000)) // 4 * STEP_FACTOR))  # (universal run: x 0.5)
    # chunks and stopping as for the base maps (2026-12-04): chunks of 2,000 x factor steps (factor < 1) or 2,000;
    # stop after 4 (factor < 1) or floor(4.5 x factor) chunks in a row gaining under 0.0001 (the tie-breakers below a seat
    # gain about 0.001 per chunk at Any: a share of the score, or 0.001, counted most improving chunks as flat)
    factor = int(meta.get("max_steps", 20_000)) / cfg["steps"][chamber]
    search = dict(max_steps=steps, chunk_steps=max(1, int(2_000 * factor)) if factor < 1 else 2_000, level_max_steps=steps,
                  min_improvement=1e-4,  # (gerrymanders: a flat 0.0001 -- a share of the score stopped tries early, 2026-12-05)
                  min_gain_phase_rel=0.02,  # (and under 2% of the phase's gain so far: flat too -- user, 2026-12-05)
                  patience=4 if factor < 1 else int(math.floor(4.5 * factor)))
    if start_plan is not None:
        # submission follow-ups: stop after at most 3 flat chunks in a row (user, 2026-12-05)
        search["patience"] = min(search["patience"], 3)
    sw = cfg["seat_weights"]
    seat_weights = {"progress_weight": sw["progress"], "safety_weight": sw["safety"], "line_safety": 1, "packing_weight": sw["packing"],
                    # targeted first move of every burst (2026-12-04): the farthest-apart pair of neighboring districts
                    # held by different parties whose combined votes clear the line (one of the 3 farthest, at random)
                    "target_first": "seats"}
    tmp = tempfile.mkdtemp(prefix="mander-sched-")
    from pipeline.core.metrics import tidy_from_meta
    border = {"code": code, "tidy": tidy_from_meta(cfg, meta, served, ctx)}  # border refinement on stalled chunks
    base = dict(p=p, edges=edges, tol=tol, seats=seats, coarse=None, burst_length=cfg["burst_length"], border=border,
                binary=rustrecom_binary(), tmp=tmp, water_weight=sw.get("water", 0.0), water_cap=sw.get("water_cap", 1.0),
                water_cap_min=sw.get("water_cap_min", 0.0), seed_offset=0, **search)
    county_arr = np.asarray(ctx.county)
    jobs, origin = [], {}
    def obj_for(target, margin, county):
        o = {"objective": "mander", "goal": "seats", "target": target, "margin": margin, **seat_weights}
        if county:
            o.update({"county_col": "county", "max_splits": meta["county_split_cap"]})
        return o
    # rescue first. (a) Every served map that fell below its level when the levels rose (optimize.record_fallen):
    # climb back without losing a seat, then polish; the rest wait for the next round
    ff = BUILD_ROOT / code / f"fallen_{chamber}.npz"
    if ff.exists() and start_plan is None:
        fz = dict(np.load(ff, allow_pickle=True))
        f_plans, f_keys = list(fz["plans"]), [str(x) for x in fz["keys"]]
        take = [i for i, k in enumerate(f_keys) if k in best][:n_tries]
        for i in take:
            t_, m_, c_, fl_ = f_keys[i].split("|")
            c_ = c_ == "1"
            jobs.append({**base, "id": f"{f_keys[i]}|rescue|{len(jobs)}", "objective": obj_for(t_, float(m_), c_),
                         "levels": [float(fl_)], "region_weight": cfg["county_region_weight"] if c_ else 0,
                         "start": np.asarray(f_plans[i], np.uint8), "seed": int(rng.integers(1 << 30)),
                         "polish_steps": max(1_000, steps // 4)})
            origin[jobs[-1]["id"]] = None
        rest = [i for i in range(len(f_keys)) if i not in set(take) and f_keys[i] in best]
        if rest:
            np.savez_compressed(ff, plans=np.asarray([f_plans[i] for i in rest], np.uint8), keys=np.asarray([f_keys[i] for i in rest]))
        else:
            ff.unlink()
        if take:
            log(f"[{code} {chamber}] climbing {len(take)} maps that fell below their level ({len(rest)} left)")
    # (b) archived maps just below a level with more seats than the level's map
    from pipeline.optimize.optimize import load_archive
    from pipeline.core.metrics import first_level, expected_count
    near_fail = S.setdefault("near_fail", {})  # "setting|map hash" -> rescue tries that ended below the level
    arch = load_archive(code, chamber, n) if len(jobs) < n_tries // 2 and start_plan is None else []
    if arch:
        A = np.asarray(arch, dtype=np.int64)
        D = np.stack([np.bincount(a, ctx.dem, seats + 1)[1:] for a in A])
        T = np.stack([np.bincount(a, ctx.tp, seats + 1)[1:] for a in A])
        from pipeline.core.metrics import plan_metrics
        am = plan_metrics(A, seats, ctx)
        rescue = []
        for k in keys:
            e = meta["plans"][best[k]]
            if not e["pp_floor"] or e["county"]:
                continue
            t = D / T if e["target"] == "dem" else 1 - D / T
            w = np.array([expected_count(row, e["margin"]) if e["margin"] < 0 else first_level(row, e["margin"]) for row in t])
            near = np.flatnonzero((am["pp_mean"] < e["pp_floor"]) & (am["pp_mean"] >= 0.95 * e["pp_floor"]) & (w > e["wins"]))
            # (a map that failed to reach the level twice at this setting is given up, 2026-12-04)
            near = [j for j in near if near_fail.get(f"{k}|{_h(A[j])}", 0) < 2]
            for j in sorted(near, key=lambda j: -am["pp_mean"][j])[:2]:
                rescue.append((float(w[j] - e["wins"]), k, int(j)))
        rescue.sort(reverse=True)
        for gain, k, j in rescue[: max(0, n_tries // 2 - len(jobs))]:
            e = meta["plans"][best[k]]
            obj = {"objective": "mander", "goal": "seats", "target": e["target"], "margin": e["margin"], **seat_weights}
            jobs.append({**base, "id": f"{k}|rescue|{len(jobs)}", "objective": obj, "levels": [e["pp_floor"]],
                         "region_weight": 0, "start": A[j].astype(np.uint8), "seed": int(rng.integers(1 << 30)),
                         "polish_steps": max(1_000, steps // 4), "near": (f"{k}|{_h(A[j])}", e["pp_floor"])})
            origin[jobs[-1]["id"]] = None
    # the live site's saved maps carried over unrepaired after a rebuild (trial_translate.py PORT_RAW=1): each one is
    # a start once, for a try at its own party, margin and county mode, before any random start (the search repairs it)
    pf_ = WEB_ROOT / code / f"ported_{chamber}.npz"
    ported, ported_tags = [], []
    if pf_.exists() and start_plan is None:
        z = np.load(pf_)
        ported, ported_tags = list(z["plans"]), [str(t) for t in z["tags"]]
    p_used = set(S.setdefault("ported_used", []))
    for t_i in range(len(jobs), n_tries):
        k = keys[int(rng.choice(len(keys), p=weights))]
        e = meta["plans"][best[k]]
        target, margin, county, floor = e["target"], e["margin"], bool(e["county"]), e["pp_floor"]
        mix = YOUNG_MIX if S["round"] <= YOUNG_ROUNDS else START_MIX
        kind = "submission" if start_plan is not None else rng.choice([x for x, _ in mix], p=[w for _, w in mix])
        left = [i for i, tg in enumerate(ported_tags) if i not in p_used and tg == f"{target}|{margin}|{int(county)}"]
        if left:
            kind = "ported"
            pi_ = left[0]
            p_used.add(pi_)
        tag = f"{target}|{int(county)}"
        vp = [pl for pl, tg in zip(pool_plans, pool_tags) if tg == tag]
        if kind == "variety" and not vp:
            kind = "cold"
        if kind == "cold" and county:
            kind = "variety" if vp else "warm"  # random plans split far too many counties
        start, src = None, None
        fallback = None
        if kind == "ported":
            start = ported[pi_]
            fallback = served[best[k]]  # (if the old map can't be repaired)
        elif kind == "submission":
            start = start_plan
        elif kind == "warm":
            src = int(rng.choice(alts[k]))
            start = served[src]
        elif kind == "neighbor":
            lv = levels[(target, str(int(county)))]
            opts = []
            li = lv.index(floor) if floor in lv else 0
            if li > 0:
                opts.append(f"{target}|{margin}|{int(county)}|{lv[li - 1]}")
            mi = margins.index(margin) if margin in margins else 0
            for mj in (mi - 1, mi + 1):
                if 0 <= mj < len(margins):
                    opts.append(f"{target}|{margins[mj]}|{int(county)}|{floor}")
            if not county:
                lvc = levels.get((target, "1"), [])
                fr = [x for x in lvc if x <= floor]
                if fr:
                    opts.append(f"{target}|{margin}|1|{fr[-1]}")
            opts = [o for o in opts if o in best]
            if opts:
                src = best[opts[int(rng.integers(len(opts)))]]
                start = served[src]
            else:
                kind, src = "warm", best[k]
                start = served[src]
        elif kind == "variety":
            # for a compactness level, half the time a pool map already near it (if any)
            vpp = [pp for pp, tg in zip(pool_pp, pool_tags) if tg == tag]
            close = [i for i, v in enumerate(vpp) if floor and v >= 0.9 * floor]
            pick = close if close and rng.random() < 0.5 else range(len(vp))
            start = vp[int(rng.choice(list(pick)))]
        else:
            start = ens[int(rng.choice(favorable[target]))]
        obj = {"objective": "mander", "goal": "seats", "target": target, "margin": margin, **seat_weights}
        if county:
            obj.update({"county_col": "county", "max_splits": meta["county_split_cap"]})
        push = kind in ("variety", "cold", "ported") or rng.random() < (0.5 if kind == "submission" else 0.3)
        job = {**base, "id": f"{k}|{kind}|{t_i}", "objective": obj, "levels": [floor] if floor else None,
               "region_weight": cfg["county_region_weight"] if county else 0, "start": np.asarray(start, np.uint8),
               "seed": int(rng.integers(1 << 30)), "polish_steps": max(1_000, steps // 4)}
        if fallback is not None:
            job["fallback_start"] = np.asarray(fallback, np.uint8)
        if push:
            job["pre_phase"] = (PUSH, max(1_000, steps // 3))
        # every try first tries to crack (re-split, then sort): a warm start from the setting's own best map is where
        # the sorting crack finds the seats a regular search can't reach
        job["crack"] = {"target": target, "margin": margin, "draws": 150,
                        "max_splits": meta["county_split_cap"] if county else -1,
                        "county": county_arr.tolist() if county else None}
        # a setting stuck for 2 rounds' worth of tries: its tries may end in the extension kick, if every crack fails
        if S["settings"].get(k, {}).get("stale", 0) >= 2 and not county:
            job["extend"] = {"target": target, "margin": margin}
        jobs.append(job)
        origin[job["id"]] = _credit(meta, src)
    # parking jobs for the +N settings in this round: from the setting's own best map and the best maps of the
    # lower margins (same party, county mode and compactness level)
    park, seen_k = [], set()
    for job in jobs:
        t_, m_, c_, f_ = job["id"].split("|")[:4]
        if float(m_) <= 0 or (t_, m_, c_, f_) in seen_k:
            continue
        seen_k.add((t_, m_, c_, f_))
        for k2, i2 in best.items():
            t2, m2, c2, f2 = k2.split("|")
            if t2 == t_ and c2 == c_ and f2 == f_ and 0 <= float(m2) <= float(m_):
                jid = f"{t_}|{m_}|{c_}|{f_}|park|{len(park)}"
                park.append({"id": jid, "p": base["p"], "edges": base["edges"], "seats": seats, "tol": tol,
                             "target": t_, "thr": 0.5 + float(m_), "start": served[i2]})
                origin[jid] = _credit(meta, i2)
    t0 = time.time()
    out, cracked, failed, sorted_, extended, relayed = [], 0, 0, 0, 0, 0
    cut = 0
    done_ids = []
    near_of = {j["id"]: j["near"] for j in jobs if j.get("near")}

    def count(jid, results, note):
        nonlocal cracked, sorted_, extended, failed, relayed
        done_ids.append(jid)
        cracked += note == "cracked"
        sorted_ += note == "sorted"
        extended += note == "extended"
        relayed += note == "relayed"
        failed += note == "failed"
        for _, plan, _ in results:
            out.append((jid, plan))
    if soft_deadline is not None:
        # a time-limited round (submission follow-ups): at the time, each try stops after its current chunk and keeps
        # the best map it has found; tries not started by then don't run
        for j_ in jobs:
            j_["deadline"] = soft_deadline
    if rolling is not None:
        # rolling rounds: this batch's tries join the ones still running in the shared pool; the batch ends once BATCH
        # tries have finished (any of them), so every thread stays busy. Ids get the batch number (unique across batches)
        R_ = rolling
        R_["batch"] = R_.get("batch", 0) + 1
        for j in jobs + park:
            new_id = f"{j['id']}.{R_['batch']}"
            origin[new_id] = origin.pop(j["id"], None)
            if j["id"] in near_of:
                near_of[new_id] = near_of.pop(j["id"])
            j["id"] = new_id
        R_["tmps"].add(str(tmp))
        R_["near"].update(near_of)
        for j in jobs:
            R_["inflight"][j["id"]] = R_["pool"].apply_async(try_job, (j,))
            R_["origin"][j["id"]] = origin.get(j["id"])
        for pj in park:
            R_["park"].append(R_["pool"].apply_async(park_job, (pj,)))
            R_["origin"][pj["id"]] = origin.get(pj["id"])
        while True:
            for jid in [x for x, ar in R_["inflight"].items() if ar.ready()]:
                try:
                    _, results, used, note = R_["inflight"].pop(jid).get()
                except Exception as ex:  # (one failed try must not end the run)
                    print(f"try {jid} failed: {str(ex)[-300:]}", file=sys.stderr, flush=True)
                    results, note = [], "failed"
                count(jid, results, note)
            past = deadline is not None and time.time() > deadline
            # past the time cap: stop at once, dropping the tries still running (user, 2026-12-06; it waited until under
            # 10% of the workers were busy, and two slow tries held Washington ~20 minutes past its cap)
            if past:
                cut = len(R_["inflight"])
                R_["pool"].terminate()
                _kill_engines(R_["tmps"])
                R_["inflight"].clear()
                R_["dead"] = True
                break
            if not past and (len(done_ids) >= BATCH or not R_["inflight"]):
                break
            time.sleep(1.0)
        for ar in [x for x in R_["park"] if x.ready()]:
            R_["park"].remove(ar)
            try:
                jid, plan = ar.get()
            except Exception:
                continue
            if plan is not None:
                out.append((jid, plan))
        origin = R_["origin"]
        near_of = R_["near"]
    else:
        with mp.get_context("fork").Pool(limits.workers()) as pl:
            it = pl.imap_unordered(try_job, jobs)
            while len(done_ids) < len(jobs):
                if hard_deadline is not None:
                    # a hard time limit (submission follow-ups): at it, the tries still running are dropped
                    try:
                        jid, results, used, note = it.next(timeout=max(1.0, hard_deadline - time.time()))
                    except mp.TimeoutError:
                        cut = len(jobs) - len(done_ids)
                        break
                else:
                    jid, results, used, note = next(it)
                count(jid, results, note)
                # past the time limit (deadline: given from a run's second round on): the round ends here, keeping what
                # the finished tries found (any tries still running are dropped; user, 2026-12-06)
                if deadline is not None and time.time() > deadline:
                    cut = len(jobs) - len(done_ids)
                    break
            if cut:
                pl.terminate()
                _kill_engines({str(tmp)})
            else:
                for jid, plan in pl.imap_unordered(park_job, park):
                    if plan is not None:
                        out.append((jid, plan))
    # archived near-misses: a rescue that ended below the level counts as a failure for that map at that setting
    if near_of:
        from pipeline.core.metrics import plan_metrics as _pm2
        for jid, plan in out:
            if jid in near_of:
                key_, fl_ = near_of[jid]
                if _pm2([np.asarray(plan, dtype=np.int64)], seats, ctx)["pp_mean"][0] + 1e-9 < fl_:
                    near_fail[key_] = near_fail.get(key_, 0) + 1
    if cut:
        log(f"[{code} {chamber}] time limit reached: round ended with {cut} tries unfinished")
    kinds_done = [x.split("|")[4] for x in done_ids]
    log(f"[{code} {chamber}] round {S['round']:g}: {len(done_ids)} tries done, {len(jobs)} started "
        f"({', '.join(f'{x}:{kinds_done.count(x)}' for x in KINDS)}), "
        f"{cracked} cracked, {sorted_} sorted, {relayed} relayed, {extended} extended, {len(park)} parked, "
        f"{f'{failed} FAILED, ' if failed else ''}{(time.time() - t0) / 60:.1f} min")

    # select: the tries' maps compete with the served maps and the archive
    from pipeline.optimize.optimize import FAIR_KINDS
    cands = {"compact": [], "compact_county": [], "gerry": [], **{k: [] for k in FAIR_KINDS}}
    prov = {}
    meta0 = add_existing(cands, web, chamber, n, prov)
    for jid, plan in out:
        cands["gerry"].append(plan)
        if credit:
            prov[plan_key(plan)] = credit
        who = origin.get(jid)  # (the credit of the served map the try started from, kept when it started)
        if who:
            prov.setdefault(plan_key(plan), who)
    e = next(e for e in meta0["plans"] if e["kind"] == "proportional")
    prop = (None, {kk: e[kk] for kk in ("target_seats", "swing_range", "pp_floor") if kk in e})
    extra = {kk: v for kk, v in meta0.items() if kk not in ("plans", "merged_from")}
    before = {k: _h(served[i]) for k, i in best.items()}
    if not (BUILD_ROOT / code / f"polished_{chamber}.json").exists():  # maps on the site now count as polished
        subprocess.run(PY + ["pipeline/optimize/refine.py", code, chamber, "--all-ranks", "--tidy-only", "--seed-cache",
                             "--out", tmp], cwd=ROOT, capture_output=True, text=True)
    assemble(code, chamber, cands, prop, web, extra, prov)
    meta2 = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served2 = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta2["plans"]), n)
    best2 = {_skey(e): i for i, e in enumerate(meta2["plans"]) if e["kind"] == "gerrymander" and not e.get("rank")}
    gains = []
    for k, i in best2.items():
        s = S["settings"].setdefault(k, {"tries": 0, "stale": 0, "gains": 0})
        s["tries"] += sum(1 for x in done_ids if x.startswith(k + "|"))
        if before.get(k) != _h(served2[i]):
            s["stale"], s["gains"], s["last_gain"] = 0, s["gains"] + 1, S["round"]
            old_w = meta["plans"][best[k]]["wins"] if k in best else None
            gains.append(f"{k} ({old_w}->{meta2['plans'][i]['wins']})")
        elif any(x.startswith(k + "|") for x in done_ids):
            s["stale"] += (BATCH / 32) if rolling is not None else 1  # (stale counts in rounds of 32 tries)
    log(f"[{code} {chamber}] new best map in {len(gains)} settings" + (": " + "; ".join(gains[:12]) if gains else ""))

    # variety pool: near-miss maps very different from every pool map and every best map
    pop = np.asarray(p["pop"], float)
    from pipeline.core.metrics import plan_metrics
    for county in (False, True):
        for target in ("dem", "rep"):
            tag = f"{target}|{int(county)}"
            bests = [served2[i] for k, i in best2.items() if k.startswith(f"{target}|") and k.split("|")[2] == str(int(county))]
            if not bests:
                continue
            m0 = [i for k, i in best2.items() if k == f"{target}|0.0|{int(county)}|0.0"]
            top = meta2["plans"][m0[0]]["wins"] if m0 else max(meta2["plans"][i]["wins"] for k, i in best2.items() if k.startswith(f"{target}|"))
            cand = [pl for pl, tg in zip(pool_plans, pool_tags) if tg == tag] + [pl for _, pl in out]
            if not cand:
                continue
            ms = plan_metrics(cand, seats, ctx)
            won = ms["dem_seats"] if target == "dem" else seats - ms["dem_seats"]
            if county:
                ok_c = ms["county_splits"] <= meta2["county_split_cap"]
            else:
                ok_c = np.ones(len(cand), bool)
            order_c = np.lexsort((-ms["pp_mean"], -won))
            keep = []
            for j in order_c:
                if not ok_c[j] or won[j] < top - POOL_SEATS:
                    continue
                if all(plan_difference(cand[j], b, pop, seats) >= POOL_DIFF for b in bests) and \
                        all(plan_difference(cand[j], cand[q], pop, seats) >= POOL_DIFF for q in keep):
                    keep.append(j)
                if len(keep) >= POOL_MAX:
                    break
            others = [(pl, tg) for pl, tg in zip(pool_plans, pool_tags) if tg != tag]
            pool_plans = [pl for pl, _ in others] + [np.asarray(cand[j], np.uint8) for j in keep]
            pool_tags = [tg for _, tg in others] + [tag] * len(keep)
    pf.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(pf, plans=np.asarray(pool_plans, dtype=np.uint8).reshape(-1, n), tags=np.asarray(pool_tags))
    log(f"[{code} {chamber}] variety pool: {len(pool_plans)} maps " +
        ", ".join(f"{tg} {pool_tags.count(tg)}" for tg in sorted(set(pool_tags))))
    if ported:
        S["ported_used"] = sorted(int(x) for x in p_used)
    sf.write_text(json.dumps(S, indent=0))

    # polish the maps new on the site, then select again
    if gains and not no_polish:
        out_dir = Path(tmp) / "polish"
        r = subprocess.run(PY + ["pipeline/optimize/refine.py", code, chamber, "--seconds", "60", "--all-ranks", "--tidy-only",
                                 "--only-new", "--out", str(out_dir)], cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0:
            subprocess.run(PY + ["pipeline/optimize/optimize.py", code, chamber, "--merge", str(web), str(out_dir), "--out", str(web)],
                           cwd=ROOT, capture_output=True, text=True, check=False)
            log(f"[{code} {chamber}] polished: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''}")
        else:
            log(f"[{code} {chamber}] polish failed: {r.stderr[-400:]}")
    if rolling is not None:
        rolling["last_done"] = len(done_ids)
    return len(gains), {_h(pl) for _, pl in out}


def chambers_all():
    out = []
    for code, st in STATES.items():
        for ch, c in st["chambers"].items():
            if c["seats"] >= 2 and (WEB_ROOT / code / f"optimized_{ch}.json").exists():
                out.append((code, ch))
    return out


def _run(log, args, label):
    r = subprocess.run(PY + args, cwd=ROOT, capture_output=True, text=True)
    tail = (r.stdout.strip().splitlines() or [""])[-1]
    log(f"{label}: {'ok' if r.returncode == 0 else 'FAILED'} {tail[:200]}")
    if r.returncode != 0:
        log(r.stderr[-1500:])
    return r.returncode == 0


def bootstrap(code, chamber, minutes, tries, rng, log):
    """A new chamber from start to end: compact, county-following, competitive and proportional base maps
    (optimize.py --only-base), weighted Voronoi starts (voronoi.py, polished for compactness),
    then scheduler rounds for `minutes` (the first rounds mostly from the party's favorable random plans), a full
    polish of every served map, the population equalizing step, and the national map."""
    web = WEB_ROOT / code
    t0 = time.time()
    if not (web / f"optimized_{chamber}.json").exists():
        if not _run(log, ["pipeline/optimize/optimize.py", code, chamber, "--only-base", "--fresh"], f"[{code} {chamber}] base maps"):
            return
    warm = os.environ.get("MANDER_NO_WARMUP") != "1"  # (MANDER_NO_WARMUP=1: straight to the rounds, no extra starts)
    vdir = BUILD_ROOT / code / f"voronoi_{chamber}"
    if warm and _run(log, ["pipeline/optimize/voronoi.py", code, chamber, "16", str(vdir), "120"], f"[{code} {chamber}] Voronoi starts"):
        files = sorted(str(f) for f in vdir.glob("*.json"))
        if files:
            _run(log, ["pipeline/optimize/optimize.py", code, chamber, "--merge", str(web), "--add-plans", *files, "--out", str(web)],
                 f"[{code} {chamber}] compact starts merged")
    # the base maps leave the gerrymander settings off (optimize.py, "gerrymanders"): on, filled from the maps on file, so the
    # rounds have settings to search (without this they idled for the whole time limit: Hawaii, 2026-12-27)
    mf = web / f"optimized_{chamber}.json"
    m0 = json.loads(mf.read_text())
    if chamber == "congress" and not m0.get("gerrymanders", True):
        mf.write_text(json.dumps({**m0, "gerrymanders": True}))
        _run(log, ["pipeline/optimize/optimize.py", code, chamber, "--merge", str(web), "--out", str(web)],
             f"[{code} {chamber}] gerrymander settings")
    log(f"[{code} {chamber}] bootstrap: base and compact maps in {(time.time() - t0) / 60:.0f} min; scheduler rounds "
        f"for {minutes:.0f} min")
    end = time.time() + 60 * minutes  # (a cap: the rounds stop earlier once the search has stopped improving)
    sf = BUILD_ROOT / code / f"sched_{chamber}.json"
    # no progress: ceil(2.5 x sqrt(seats)) rounds in a row without a new best map (1 seat 3 rounds, 4 seats 5, 9 seats 8,
    # 28 seats 14)
    quiet_max = max(1, math.ceil(2.5 * math.sqrt(STATES[code]["chambers"][chamber]["seats"])))
    # rolling rounds (2026-12-04): every thread busy; selection after every BATCH finished tries; the quiet rule counts
    # tries (quiet_max rounds of `tries` tries each, the same work as before)
    n_pool = limits.workers()  # (MANDER_WORKERS, 2026-12-24: one per thread ran out of the 8 GB)
    rolling = {"pool": mp.get_context("fork").Pool(n_pool), "size": n_pool, "inflight": {}, "park": [], "origin": {},
               "near": {}, "tmps": set(), "dead": False}
    quiet = n_rounds = 0
    while time.time() < end and not rolling["dead"]:
        gained, _ = round_once(code, chamber, max(0, n_pool - len(rolling["inflight"])), rng, log,
                               deadline=end if n_rounds else None, rolling=rolling)
        n_rounds += 1
        if rolling.get("nothing"):
            break
        quiet = 0 if gained else quiet + rolling.get("last_done", 0)
        if quiet >= quiet_max * tries:
            log(f"[{code} {chamber}] {quiet} tries in a row without a new best map: rounds stop after "
                f"{(time.time() - t0) / 60:.0f} min")
            break
        # no more progress: every setting has been tried since its last new best map without finding a better one
        st_ = json.loads(sf.read_text())["settings"] if sf.exists() else {}
        if st_ and all(v["stale"] >= 1 for v in st_.values()):
            log(f"[{code} {chamber}] every setting tried again without a better map: rounds stop after "
                f"{(time.time() - t0) / 60:.0f} min")
            break
    if not rolling["dead"]:  # (tries still running when the rounds stop are dropped)
        rolling["pool"].terminate()
        _kill_engines(rolling["tmps"])
    tmp = Path(tempfile.mkdtemp(prefix="mander-boot-"))
    if _run(log, ["pipeline/optimize/refine.py", code, chamber, "--seconds", "90", "--all-ranks", "--tidy-only", "--out", str(tmp / "p")],
            f"[{code} {chamber}] full polish"):
        _run(log, ["pipeline/optimize/optimize.py", code, chamber, "--merge", str(web), str(tmp / "p"), "--out", str(web)],
             f"[{code} {chamber}] polish merged")
    if _run(log, ["pipeline/optimize/refine.py", code, chamber, "--equalize", "--out", str(tmp / "e")], f"[{code} {chamber}] equalize"):
        _run(log, ["pipeline/optimize/optimize.py", code, chamber, "--merge", str(web), str(tmp / "e"), "--out", str(web)],
             f"[{code} {chamber}] equalized maps merged")
    _run(log, ["pipeline/build/build_us.py"], "national map")
    log(f"[{code} {chamber}] bootstrap finished in {(time.time() - t0) / 60:.0f} min")


def followup(code, chamber, path, tries, rng, log):
    """Quick scheduler round from a submitted map, only in the settings it holds or is close to (optimize.closest_
    settings); maps found from it credit its author. Prints SUBMISSION_FOLLOWUP {"ran", "credited"} for the dev
    server (a submission that leads to no served map is dropped)."""
    from pipeline.core.metrics import plan_metrics
    from pipeline.optimize.optimize import closest_settings, repair_plan
    import networkx as nx
    st = STATES[code]
    ch = st["chambers"][chamber]
    web = WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    ctx = PlanContext(p, edges)
    j = json.loads(Path(path).read_text())
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    plan = np.asarray(repair_plan(np.asarray(j["assignment"]), g, ch["seats"], ch["pop_tolerance"], seed=11,
                                  label=f"{chamber} submission"), dtype=np.uint8)
    est = json.loads((web / f"ensemble_{chamber}_stats.json").read_text())
    dem = plan_metrics([plan], ch["seats"], ctx)["dem_seats"][0]
    target = "dem" if dem >= np.median(est["dem_seats"]) else "rep"
    focus = closest_settings(code, chamber, plan, target, st["optimize"], ctx, ch["seats"], web)
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    lv = meta["pp_floor_levels"]["off"]
    keys = {f"{target}|{m}|0|{lv[i]}" for m, top in (focus or {}).items() for i in range(top + 1)}
    # the old count too: +N settings where the map has at least (or one fewer than) the most districts over the line
    # of any map shown there -- it could become, or lead to, the "most districts over the line" alternative
    k1 = ch["seats"] + 1
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served0 = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), p["n"]).astype(np.int64)
    def over(pl, m):
        sh = np.bincount(pl, ctx.dem, k1)[1:] / np.maximum(np.bincount(pl, ctx.tp, k1)[1:], 1e-9)
        return int(((sh if target == "dem" else 1 - sh) > 0.5 + m).sum())
    pp_mine = plan_metrics([plan], ch["seats"], ctx)["pp_mean"][0]
    tops = {}
    for e, pl in zip(meta["plans"], served0):
        if e["kind"] == "gerrymander" and e.get("target") == target and e["margin"] > 0 and not e["county"]:
            key = _skey(e)
            tops[key] = max(tops.get(key, 0), over(pl, e["margin"]))
    for key, top in tops.items():
        m, fl = float(key.split("|")[1]), float(key.split("|")[3])
        if fl <= pp_mine + 1e-9 and over(plan.astype(np.int64), m) >= top - 1:
            keys.add(key)
    if not keys:
        print("SUBMISSION_FOLLOWUP " + json.dumps({"ran": False, "credited": 0}), flush=True)
        return
    log(f"[{code} {chamber}] follow-up from {Path(path).name} ({target}): {len(keys)} settings")
    _, mine = round_once(code, chamber, tries, rng, log, focus=keys, start_plan=plan,
                         credit=j.get("author") or "a user", no_polish=True,
                         soft_deadline=time.time() + 30,  # (30 seconds of search: user, 2026-12-10)
                         hard_deadline=time.time() + 15 * 60)  # (backstop: at most 15 minutes, user 2026-12-05)
    meta = json.loads((web / f"optimized_{chamber}.json").read_text())
    with gzip.open(web / f"optimized_{chamber}.bin.gz") as f:
        served = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), p["n"])
    credited = sum(1 for pl in served if _h(pl) in mine)
    print("SUBMISSION_FOLLOWUP " + json.dumps({"ran": True, "credited": credited}), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", nargs="?")
    ap.add_argument("chamber", nargs="?")
    ap.add_argument("--all", action="store_true", help="every optimized chamber, one round each in turn")
    ap.add_argument("--minutes", type=float, default=None)
    ap.add_argument("--hours", type=float, default=None)
    ap.add_argument("--rounds", type=int, default=None)
    ap.add_argument("--tries", type=int, default=None, help="tries per round (default 2 x CPU threads)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--focus", default=None, help="only these settings, e.g. 'dem|0.0|0|0.0' (comma-separated; tests)")
    ap.add_argument("--reach-boost", type=float, default=1.0,
                    help="pick In reach settings this many times as often (e.g. 3 after its ranking changed)")
    ap.add_argument("--expected-boost", type=float, default=1.0,
                    help="pick every expected-seat setting (all but Any) this many times as often")
    ap.add_argument("--bootstrap", action="store_true", help="a new chamber from start to end (see bootstrap)")
    ap.add_argument("--submission", type=Path, default=None, help="quick follow-up round from a submitted map")
    a = ap.parse_args()
    todo = chambers_all() if a.all else [(a.state, a.chamber)]
    limit = time.time() + 60 * (a.minutes or 0) + 3600 * (a.hours or 0) if (a.minutes or a.hours) else None
    rng = np.random.default_rng(a.seed)
    logf = BUILD_ROOT / "scheduler.log"

    def log(msg):
        line = f"{time.strftime('%m-%d %H:%M')} {msg}"
        print(line, flush=True)
        with open(logf, "a") as f:
            f.write(line + "\n")
    tries = a.tries or 2 * (os.cpu_count() or 4)
    if a.submission:
        return followup(a.state, a.chamber, a.submission, tries, rng, log)
    if a.bootstrap:
        seats = STATES[a.state]["chambers"][a.chamber]["seats"]
        # cap on the rounds: 12 minutes x sqrt(seats) (1 seat 12 min, 4 seats 24, 9 seats 36, 16 seats 48, 52 seats ~87);
        # they stop earlier once every setting has been tried again without a better map
        return bootstrap(a.state, a.chamber, a.minutes or 12.0 * math.sqrt(seats), tries, rng, log)
    r = 0
    while True:
        for code, ch in todo:
            if (limit and time.time() > limit) or (a.rounds and r >= a.rounds):
                return
            round_once(code, ch, tries, rng, log, focus=set(a.focus.split(",")) if a.focus else None,
                       reach_boost=a.reach_boost, expected_boost=a.expected_boost)
        r += 1  # (no build_us.py here since 2026-12-24: a search changes no votes and no enacted map)


if __name__ == "__main__":
    main()
