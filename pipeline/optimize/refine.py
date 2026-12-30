"""Precinct-level refinement of optimized gerrymanders (simulated annealing over single-precinct moves).

    .venv/bin/python pipeline/optimize/refine.py NC congress --seconds 120 --out DIR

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
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import argparse
from collections import deque
import gzip
import json
import math
import multiprocessing as mp
import os
import random
import time

import numpy as np

from metrics import PlanContext, first_level, gerry_key, compactness, line_safety, pop_off, pop_share, reach_count, search_score, seat_safety, second_level, tidy_from_meta  # noqa: E402
from water_cross import crossing_pairs, violations  # noqa: E402

data_crosses = []  # [(crossing pairs, edge ends a/b and land mask in graph.json order, piece land edges)], set in main


def rule_breaks(plan):
    """Hard-rule breaks of a plan: districts relying on crossing water connections or on a precinct's separate
    land piece (water_cross.py, precinct_pieces.py). Edge indices are graph.json's."""
    if not data_crosses:
        return 0
    crosses, ea_g, eb_g, land_g, piece_land = data_crosses[0]
    from precinct_pieces import piece_land_violations
    return violations(plan, ea_g, eb_g, land_g, crosses) + piece_land_violations(plan, ea_g, eb_g, piece_land)
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
import limits  # noqa: E402
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)
CHECKPOINTS = (15, 30, 60, 120, 240, 480)


def peninsulas(a, seats, target, margin, floor, cap, tol, tidy, data, seconds, rng, kind="peninsulas"):
    """Peninsula swaps. Protrusions of each district: peel r = 1..4 layers of precincts; pieces of what is left other
    than the largest are peninsulas (with the peeled precincts nearest them), and precincts not within r of what is
    left are thin tendrils. Most border removed per precinct moved first, each piece is moved wholesale to a neighbor
    it touches most: alone, swapped with a piece of that neighbor on its side (similar population), or in a three-way
    rotation (d -> B -> C -> d). Population is then rebalanced among the districts involved (border precincts that
    shorten the border most first), and the result is kept if the ranking key (seats, then the tidy tie-breaker)
    improves and every constraint holds. Single-precinct moves cannot remove a long tendril (each step alone breaks
    the population balance or costs safety); wholesale moves and exchanges can. Repeats until nothing improves or
    time runs out. Land links only, so no move creates a detached piece."""
    nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data
    n = len(a)
    a = a.copy()
    ideal = pop.sum() / seats
    lo, hi = ideal * (1 - tol), ideal * (1 + tol)
    t_end = time.time() + seconds
    ea = np.array([u for u in range(n) for v in nbrs[u] if u < v], dtype=np.int64)
    eb = np.array([v for u in range(n) for v in nbrs[u] if u < v], dtype=np.int64)
    el = np.array([ln for u in range(n) for v, ln in zip(nbrs[u], elen_of[u]) if u < v], dtype=float)
    land_len = [dict() for _ in range(n)]
    for u in range(n):
        for v, ln in zip(nbrs[u], elen_of[u]):
            land_len[u][v] = ln
    land_len = [{v: land_len[u].get(v, 0.0) for v in land[u]} for u in range(n)]

    def key(b):
        V = np.bincount(b, tp, seats + 1)[1:]
        share = np.bincount(b, dem, seats + 1)[1:] / V
        A = np.bincount(b, area, seats + 1)[1:]
        per = np.bincount(b, outer, seats + 1)[1:]
        cut = b[ea] != b[eb]
        per += np.bincount(b[ea][cut], el[cut], seats + 1)[1:] + np.bincount(b[eb][cut], el[cut], seats + 1)[1:]
        pp = 4 * math.pi * A / per ** 2
        if floor and compactness(pp) + 1e-12 < floor:
            return None
        splits = 0
        if cap >= 0:
            cc = np.zeros((seats + 1, n_counties), dtype=bool)
            cc[b, county] = True
            splits = int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum())
            if splits > cap:
                return None
        if target is None:  # compact maps: fewest county splits (county mode), then compactness
            return (-splits, compactness(pp))
        if isinstance(target, tuple):  # competitive / proportional maps: their own score plus the shared tie-breakers
            from optimize import competitive_value, proportional_value
            from metrics import tidy_terms
            if target[0] == "competitive":
                return (competitive_value(share, target[1] if len(target) > 1 else None) + tidy_terms(pp, tidy, 0, seats, pop_off(b, pop, seats, tol)),)
            if target[0] == "typical":  # ("typical", target shares, weight[, the meta entry with a seat term])
                from optimize import typical_value
                typ = target[3] if len(target) > 3 else {"target": target[1], "weight": target[2]}
                return (typical_value(share, typ) + tidy_terms(pp, tidy, 0, seats, pop_off(b, pop, seats, tol)),)
            _, statewide, swing_range, swing_step, _pp_w = target
            return (proportional_value(share, statewide, swing_range, swing_step) + tidy_terms(pp, tidy, 0, seats, pop_off(b, pop, seats, tol)),)
        return gerry_key(share, target, margin, pp, tidy, off=pop_off(b, pop, seats, tol))[:3]

    def land_pieces(b, d):
        """District d's pieces over land in plan b (0 if empty). A move may not raise it: a district with an island is in
        two pieces over land from the start, so requiring one piece refused every move it was part of (2026-12-05)."""
        members = np.flatnonzero(b == d).tolist()
        left, pcs = set(members), 0
        while left:
            pcs += 1
            q = deque([left.pop()])
            while q:
                u = q.popleft()
                for v in land[u]:
                    if v in left:
                        left.discard(v)
                        q.append(v)
        return pcs

    def linked(b, d):
        """District d in b is one piece over every graph link (water links too), so a move can't cut off a piece that
        hangs off the rest by a bridge or ferry (the land-piece count alone missed that, 2026-12-05)."""
        members = np.flatnonzero(b == d)
        if not len(members):
            return False
        seen = {int(members[0])}
        q = deque(seen)
        while q:
            u = q.popleft()
            for v in nbrs[u]:
                if b[v] == d and v not in seen:
                    seen.add(v)
                    q.append(v)
        return len(seen) == len(members)

    def no_new_piece(b, d):  # d in b has no more land pieces than in the current plan a (and isn't empty), and stays linked
        pb = land_pieces(b, d)
        return 0 < pb <= land_pieces(a, d) and linked(b, d)

    def connected(b, d, members):
        if not members:
            return False
        seen = {members[0]}
        q = deque([members[0]])
        while q:
            u = q.popleft()
            for v in land[u]:
                if b[v] == d and v not in seen:
                    seen.add(v)
                    q.append(v)
        return len(seen) == len(members)

    def protrusions(d, r):
        nodes = np.flatnonzero(a == d).tolist()
        depth, q = {}, deque()
        for u in nodes:
            if outer[u] > 0 or any(a[v] != d for v in nbrs[u]):
                depth[u] = 0
                q.append(u)
        while q:
            u = q.popleft()
            for v in land[u]:
                if a[v] == d and v not in depth:
                    depth[v] = depth[u] + 1
                    q.append(v)
        core = [u for u in nodes if depth.get(u, 0) >= r]
        if not core:
            return []
        back = {u: 0 for u in core}
        q = deque(core)
        while q:
            u = q.popleft()
            if back[u] < r:
                for v in land[u]:
                    if a[v] == d and v not in back:
                        back[v] = back[u] + 1
                        q.append(v)
        thin = {u for u in nodes if u not in back}
        comps, seen = [], set()
        for s0 in thin:
            if s0 in seen:
                continue
            comp, q = [s0], deque([s0])
            seen.add(s0)
            while q:
                u = q.popleft()
                for v in land[u]:
                    if v in thin and v not in seen:
                        seen.add(v)
                        comp.append(v)
                        q.append(v)
            comps.append(comp)
        # bulbs: if peeling r layers splits the core into pieces, every piece but the largest is a peninsula, together
        # with the peeled precincts nearest to it (a wide area joined to the district by a neck narrower than 2r)
        core_set, label, pieces = set(core), {}, []
        for s0 in core:
            if s0 in label:
                continue
            k = len(pieces)
            label[s0] = k
            comp, q = [s0], deque([s0])
            while q:
                u = q.popleft()
                for v in land[u]:
                    if v in core_set and v not in label:
                        label[v] = k
                        comp.append(v)
                        q.append(v)
            pieces.append(comp)
        if len(pieces) > 1:
            q = deque(core)
            while q:  # the rest of the district goes to the nearest core piece
                u = q.popleft()
                for v in land[u]:
                    if a[v] == d and v not in label:
                        label[v] = label[u]
                        q.append(v)
            main = max(range(len(pieces)), key=lambda k: len(pieces[k]))
            regions = {}
            for u, k in label.items():
                if k != main:
                    regions.setdefault(k, []).append(u)
            comps.extend(regions.values())
        return comps

    def gain(S, d):  # perimeter of d removed by moving S out of it
        Ss, g = set(S), 0.0
        for u in S:
            g += outer[u]
            for v, ln in zip(nbrs[u], elen_of[u]):
                if v not in Ss:
                    g += ln if a[v] != d else -ln
        return g

    def rebalance_many(b, ds):
        """Bring districts ds within the population tolerance by moving border precincts among them (the most
        border-shortening first), keeping each contiguous over land."""
        pops = {x: float(pop[b == x].sum()) for x in ds}
        for _ in range(800):
            out = [x for x in ds if not lo <= pops[x] <= hi]
            if not out:
                return True
            x = max(out, key=lambda y: max(pops[y] - hi, lo - pops[y]))
            pairs = ([(x, y) for y in sorted(ds, key=lambda y: pops[y]) if y != x] if pops[x] > hi
                     else [(y, x) for y in sorted(ds, key=lambda y: -pops[y]) if y != x])
            moved = False
            for frm, to in pairs:
                cands = []
                for u in np.flatnonzero(b == frm):
                    c_to = sum(ln for v, ln in land_len[u].items() if b[v] == to)
                    if c_to <= 0 or pops[frm] - pop[u] < lo * 0.97:
                        continue
                    c_fr = sum(ln for v, ln in land_len[u].items() if b[v] == frm)
                    cands.append((c_to - c_fr, u))
                for _, u in sorted(cands, reverse=True)[:8]:
                    b[u] = to
                    if no_new_piece(b, frm):
                        pops[frm] -= pop[u]
                        pops[to] += pop[u]
                        moved = True
                        break
                    b[u] = frm
                if moved:
                    break
            if not moved:
                return False
        return all(lo <= pops[x] <= hi for x in ds)

    def attempt(moves):
        """Apply [(piece, to)] together, check contiguity, rebalance the districts involved; key or None."""
        b = a.copy()
        ds = set()
        for S, to in moves:
            ds.add(int(a[S[0]]))
            ds.add(to)
            b[list(S)] = to
        for x in ds:
            if not no_new_piece(b, x):
                return None, None
        if not rebalance_many(b, sorted(ds)):
            return None, None
        return key(b), b

    def key_wc(b):  # hard rules first: no crossing water connections, no reliance on a precinct's separate land piece
        k0 = key_raw(b)
        if k0 is None or not data_crosses:
            return k0
        return (-rule_breaks(b),) + tuple(k0)
    key_raw, key = key, key_wc
    cur = key(a)
    if cur is None:
        return a, 0, 0
    tried = accepted = 0
    if kind == "votes":
        return vote_moves(a, cur, seats, target, margin, tol, data, t_end, key,
                          lambda b, x, _members: no_new_piece(b, x), attempt, rebalance_many)
    failed = set()  # move tries that failed; skipped until a pass accepts nothing
    improved, retry = True, True
    while (improved or retry) and time.time() < t_end:
        if not improved:  # nothing left but earlier failures: one more pass with them (the map has changed since)
            failed.clear()
            retry = False
        improved = False
        # priority: border removed per precinct moved (cheap pieces first; tested against size / layers peeled, which
        # tries big bulbs first: those rarely move without costing a seat, and cheap-first ended more compact in 8 of 10
        # PA settings). Big bulbs are still tried once the cheap moves run out.
        found = {}
        for d in range(1, seats + 1):
            size = int((a == d).sum())
            for r in (1, 2, 3, 4):
                for S in protrusions(d, r):
                    key_s = (d, tuple(sorted(S)))
                    if key_s not in found and len(S) <= 0.45 * size:
                        g = gain(S, d)
                        if g > 0:
                            found[key_s] = g / len(S)
        # every piece by district, with its population and the districts it touches (for exchanges)
        pieces_of = {}
        for (d, S), _pr in found.items():
            t = {}
            for u in S:
                for v, ln in land_len[u].items():
                    if a[v] != d:
                        t[int(a[v])] = t.get(int(a[v]), 0.0) + ln
            pieces_of.setdefault(d, []).append((S, float(pop[list(S)].sum()), t))
        info = {(d, S): (ps, t) for d, lst in pieces_of.items() for S, ps, t in lst}
        cands = sorted(((pr, d, S) for (d, S), pr in found.items()), reverse=True)
        for g, d, S in cands:
            if time.time() >= t_end:
                break
            if any(a[u] != d for u in S):
                continue
            pS, touch = info[(d, S)]
            Sset = set(S)
            for B, _ in sorted(touch.items(), key=lambda x: -x[1])[:2]:
                # 1. move S alone; 2. swap with a piece of B that touches d (similar population); 3. rotate
                # S: d -> B, T: B -> C, U: C -> d (pieces of similar population)
                options = [("one", ((S, B),))]
                pairs = [(abs(pT - pS), T) for T, pT, tT in pieces_of.get(B, []) if d in tT and not Sset & set(T)
                         and abs(pT - pS) <= 0.6 * pS]
                options += [("pair", ((S, B), (T, d))) for _, T in sorted(pairs)[:3]]
                rots = []
                for T, pT, tT in pieces_of.get(B, []):
                    if abs(pT - pS) > 0.6 * pS or Sset & set(T):
                        continue
                    for C in tT:
                        if C in (d, B):
                            continue
                        for U, pU, tU in pieces_of.get(C, []):
                            if d in tU and abs(pU - pS) <= 0.6 * pS and not (Sset | set(T)) & set(U):
                                rots.append((abs(pT - pS) + abs(pU - pS), ((S, B), (T, C), (U, d))))
                options += [("rot", mv) for _, mv in sorted(rots, key=lambda x: x[0])[:3]]
                for kind, mv in options:
                    fk = tuple((tuple(P), to) for P, to in mv)
                    if fk in failed or time.time() >= t_end:
                        continue
                    tried += 1
                    failed.add(fk)
                    kb, b = attempt(mv)
                    if kb is not None and kb > cur:
                        a, cur = b, kb
                        accepted += 1
                        improved, retry = True, True
                        failed.discard(fk)
                        break
                if improved:
                    break
            if improved:
                break
    return a, tried, accepted


def vote_moves(a, cur, seats, target, margin, tol, data, t_end, key, connected, attempt, rebalance_many):
    """Moves that trade votes, not shape (2026-12-04), for a gerrymander's party (target "dem" / "rep"):

    1. swaps: between two neighboring districts, a border precinct of one that leans toward the opponent goes to the
       other, and a border precinct of the other that leans the party's way comes back (similar population); both
       districts are then rebalanced and kept contiguous;
    2. chains: a close district (share nearest the setting's line) takes a strongly favorable border precinct from a
       neighbor; the population and votes that neighbor loses are passed along a path of districts to the safest one
       (furthest from the line either way), where giving up a little margin costs least -- every district on the path
       is rebalanced (border precincts, most border-shortening first), so votes can move between seats far apart.

    A move is kept only if the ranking key improves and every rule holds. Returns (plan, tried, accepted)."""
    nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data
    n = len(a)
    lean = np.where(tp > 0, dem / np.maximum(tp, 1), 0.5)
    if target == "rep":
        lean = 1 - lean
    thr = 0.5 + margin
    tried = accepted = 0
    failed = set()
    improved = True
    while improved and time.time() < t_end:
        improved = False
        V = np.bincount(a, tp, seats + 1)
        share = np.bincount(a, dem, seats + 1) / np.maximum(V, 1)
        if target == "rep":
            share = 1 - share
        # district adjacency and the border precincts of each pair (land links only)
        border = {}
        adj = {d: set() for d in range(1, seats + 1)}
        for u in range(n):
            du = int(a[u])
            for v in land[u]:
                dv = int(a[v])
                if dv != du:
                    border.setdefault((du, dv), set()).add(u)
                    adj[du].add(dv)
        close = sorted(range(1, seats + 1), key=lambda d: abs(share[d] - thr))
        safest = max(range(1, seats + 1), key=lambda d: abs(share[d] - thr))

        def try_moves(moves, extra=()):
            nonlocal a, cur, tried, accepted, improved
            fk = tuple(sorted((u, to) for S, to in moves for u in S))
            if fk in failed or time.time() >= t_end:
                return False
            failed.add(fk)
            tried += 1
            if extra:  # a chain: apply, keep the giving districts contiguous, rebalance the whole path
                b = a.copy()
                for S, to in moves:
                    b[list(S)] = to
                ds = sorted(set(extra))
                if not all(connected(b, x, np.flatnonzero(b == x).tolist()) for x in ds):
                    return False
                if not rebalance_many(b, ds):
                    return False
                kb = key(b)
            else:
                kb, b = attempt(moves)
            if kb is not None and kb > cur:
                a, cur = b, kb
                accepted += 1
                improved = True
                return True
            return False

        # 1. swaps between neighbors, closest districts first
        for d1 in close[: max(3, seats // 2)]:
            for d2 in adj[d1]:
                give = sorted(border.get((d1, d2), ()), key=lambda u: lean[u])[:4]   # d1's least favorable edge
                take = sorted(border.get((d2, d1), ()), key=lambda v: -lean[v])[:4]  # d2's most favorable edge
                for u in give:
                    for v in take:
                        if lean[v] <= lean[u] or abs(pop[u] - pop[v]) > 0.5 * max(pop[u], pop[v], 1):
                            continue
                        if try_moves((([u], d2), ([v], d1))):
                            break
                    if improved:
                        break
                if improved:
                    break
            if improved:
                break
        if improved:
            continue
        # 2. chains: a close district takes a favorable precinct; the loss travels to the safest district
        for d0 in close[: max(3, seats // 2)]:
            if d0 == safest:
                continue
            for d1 in adj[d0]:
                # the path d1 -> ... -> safest in the district graph (not through d0)
                prev, q = {d1: None}, deque([d1])
                while q:
                    x = q.popleft()
                    if x == safest:
                        break
                    for y in adj[x]:
                        if y not in prev and y != d0:
                            prev[y] = x
                            q.append(y)
                if safest not in prev:
                    continue
                path, x = [], safest
                while x is not None:
                    path.append(x)
                    x = prev[x]
                for v in sorted(border.get((d1, d0), ()), key=lambda v: -lean[v])[:3]:
                    if lean[v] <= share[d0]:
                        continue  # (only precincts that raise d0's share)
                    if try_moves((([v], d0),), extra=[d0] + path):
                        break
                if improved:
                    break
            if improved:
                break
    return a, tried, accepted


def equalize(a, seats, target, margin, floor, cap, tol, tidy, data, eps=0.002, max_moves=3000):
    """Last step: single-precinct border moves that lower the mean absolute population deviation, keeping the seat
    levels, every constraint (contiguity over land, tolerance, floor, county cap) and the tie-breaker within eps of
    where it started (target None: compact maps, compactness within eps). Returns (plan, deviation before, after)."""
    nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data
    n = len(a)
    a = np.array(a, dtype=np.int64)
    ideal = pop.sum() / seats
    lo, hi = ideal * (1 - tol), ideal * (1 + tol)
    ea = np.array([u for u in range(n) for v in nbrs[u] if u < v], dtype=np.int64)
    eb = np.array([v for u in range(n) for v in nbrs[u] if u < v], dtype=np.int64)
    el = np.array([ln for u in range(n) for v, ln in zip(nbrs[u], elen_of[u]) if u < v], dtype=float)

    def key(b):
        A = np.bincount(b, area, seats + 1)[1:]
        per = np.bincount(b, outer, seats + 1)[1:]
        cut = b[ea] != b[eb]
        per += np.bincount(b[ea][cut], el[cut], seats + 1)[1:] + np.bincount(b[eb][cut], el[cut], seats + 1)[1:]
        pp = 4 * math.pi * A / per ** 2
        if floor and compactness(pp) + 1e-12 < floor:
            return None
        if cap >= 0:
            cc = np.zeros((seats + 1, n_counties), dtype=bool)
            cc[b, county] = True
            if int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum()) > cap:
                return None
        if target is None:
            return (0, 0, compactness(pp))
        share = np.bincount(b, dem, seats + 1)[1:] / np.bincount(b, tp, seats + 1)[1:]
        return gerry_key(share, target, margin, pp, tidy, off=pop_off(b, pop, seats, tol))[:3]

    def joined_ok(b, d, u, adj):  # d's neighbors of u over these links still meet without u
        rest = [v for v in adj[u] if b[v] == d]
        if len(rest) <= 1:
            return len(rest) == 1
        seen, q, want = {rest[0], u}, deque([rest[0]]), set(rest[1:])
        while q and want:
            x = q.popleft()
            for y in adj[x]:
                if b[y] == d and y not in seen:
                    seen.add(y); want.discard(y); q.append(y)
        return not want

    def land_ok(b, d, u):
        """d stays connected over land without u, and over every graph link (a piece hanging off u by a bridge or
        ferry link must not be cut off, 2026-12-05)."""
        return joined_ok(b, d, u, land) and joined_ok(b, d, u, nbrs)

    base = key(a)
    if base is None:
        return a, None, None
    P = np.bincount(a, pop, seats + 1).astype(float)
    dev0 = float(np.abs(P[1:] - ideal).mean() / ideal)
    for _ in range(max_moves):
        # the best move overall: lowest total deviation after it, among border precincts on land links
        moves = []
        for d in np.argsort(-np.abs(P[1:] - ideal)) + 1:
            over = P[d] > ideal
            for u in np.flatnonzero(a == d) if over else []:
                for v in land[u]:
                    e = a[v]
                    if e != d and P[e] < P[d]:
                        gain = abs(P[d] - ideal) + abs(P[e] - ideal) - abs(P[d] - pop[u] - ideal) - abs(P[e] + pop[u] - ideal)
                        if gain > 1e-9 and lo <= P[d] - pop[u] and P[e] + pop[u] <= hi:
                            moves.append((gain, u, d, e))
            if not over:
                for u in np.flatnonzero(np.isin(a, [x for x in range(1, seats + 1) if x != d])):
                    if not any(a[v] == d for v in land[u]):
                        continue
                    e = a[u]
                    if P[e] > P[d]:
                        gain = abs(P[d] - ideal) + abs(P[e] - ideal) - abs(P[d] + pop[u] - ideal) - abs(P[e] - pop[u] - ideal)
                        if gain > 1e-9 and lo <= P[e] - pop[u] and P[d] + pop[u] <= hi:
                            moves.append((gain, u, e, d))
        done = False
        for gain, u, frm, to in sorted(moves, reverse=True)[:40]:
            if not land_ok(a, frm, u):
                continue
            a[u] = to
            k = key(a)
            if k is not None and k[:2] == base[:2] and k[2] >= base[2] - eps:
                P[frm] -= pop[u]; P[to] += pop[u]
                done = True
                break
            a[u] = frm
        if not done:
            break
    return a, dev0, float(np.abs(P[1:] - ideal).mean() / ideal)


def refine_one(job):
    """Anneal one plan. Returns (index, best plan, [(seconds, wins, safety)], moves tried, moves accepted)."""
    (idx, plan, target, margin, floor, cap, seats, tol, seconds, weights, tidy, seed, data, tidy_only) = job
    tidy = {**tidy, "water": 0.0}  # crossings can only fall here (moves never add one); not scored per move
    nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data  # land: neighbors over land
    rng = random.Random(seed)
    n = len(plan)
    a = np.array(plan, dtype=np.int64)
    if isinstance(target, tuple):  # competitive / proportional maps: peninsula swaps for their own objective only
        if tidy_only == "equalize":
            return idx, a.astype(np.uint8), [], 0, 0
        a, tried, accepted = peninsulas(a, seats, target, 0.0, floor, cap, tol, tidy, data, seconds, rng)
        return idx, a.astype(np.uint8), [], tried, accepted
    if tidy_only == "equalize":  # only the last step: population equalizing
        a, _, _ = equalize(a, seats, target, margin, floor, cap, tol, tidy, data)
        return idx, a.astype(np.uint8), [], 0, 0
    if target is None:  # a compact map: peninsula swaps for compactness only, then population equalizing
        a, tried, accepted = peninsulas(a, seats, None, 0.0, 0.0, cap, tol, tidy, data, seconds, rng)
        a, _, _ = equalize(a, seats, None, 0.0, 0.0, cap, tol, tidy, data)
        return idx, a.astype(np.uint8), [], tried, accepted
    # vote swaps and chains first (trading votes between districts, near and far), then the usual polish
    if os.environ.get("REFINE_VOTES") == "1":  # (disabled 2026-12-04 pending a redesign; on only when asked)
        a, _, _ = peninsulas(a, seats, target, margin, floor, cap, tol, tidy, data, 0.25 * seconds, rng, kind="votes")
        seconds = 0.75 * seconds
    if tidy_only:  # peninsula swaps first (most of the gain), then single-precinct annealing for the rest
        a, _, _ = peninsulas(a, seats, target, margin, floor, cap, tol, tidy, data, 0.6 * seconds, rng)
        seconds = 0.4 * seconds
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

    def score(Dv, Vv, Av, Pv, w, Q):  # (Q: district populations)
        # levels: (seats won by the margin, total seats won); the score orders them above the tie-breaker
        def total(levels, frac):  # tie-breakers squeezed into (0, 1) below the seat levels (as in the Rust objective)
            wins, any_ = levels
            tie = 0.5 + 0.5 * frac / (1.0 + abs(frac))  # in (0, 1), never saturates (as in the Rust objective)
            return wins + tie
        if w is None:  # tidy: seats, then safety traded against compactness
            wins, any_, value, safety = gerry_key(Dv[1:] / Vv[1:], target, margin, 4 * math.pi * Av[1:] / Pv[1:] ** 2, tidy, off=pop_share(Q[1:], tol))
            one = total((wins, any_), value) if margin == 0 else search_score(Dv[1:] / Vv[1:], target, margin, value)
            return one, (wins, any_), value
        s = Dv[1:] / Vv[1:]
        t = s if target == "dem" else 1 - s
        won = t > thr
        any_won = t > 0.5
        levels = (first_level(t, margin), second_level(t, margin))
        safety = line_safety(t, margin) if margin != 0 else float(seat_safety(t[any_won]).mean()) if any_won.any() else 0.0
        lost = ~won
        progress = float(t[lost].max() / thr) if lost.any() else 0.0
        packing = float(np.clip(((1 - t[lost]) - 0.5) / 0.30, 0, 1).mean()) if lost.any() else 1.0
        one = total(levels, w[0] * progress + w[1] * safety + w[2] * packing) if margin == 0 else reach_count(t, margin)
        return one, levels, safety

    def pp_mean(Av, Pv):
        return compactness(4 * math.pi * Av[1:] / Pv[1:] ** 2)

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

    def tallies(b):
        """District sums (D, V, A, perimeter) for plan b."""
        Db = np.bincount(b, weights=dem, minlength=k).astype(float)
        Vb = np.bincount(b, weights=tp, minlength=k).astype(float)
        Ab = np.bincount(b, weights=area, minlength=k).astype(float)
        pb = np.bincount(b, weights=outer, minlength=k).astype(float)
        for u in range(n):
            for v, ln in zip(nbrs[u], elen_of[u]):
                if b[v] != b[u]:
                    pb[b[u]] += ln
        return Db, Vb, Ab, pb

    def gain_search(b, budget):
        """Best-improvement border moves (Kernighan-Lin / Fiduccia-Mattheyses style, without the uphill run): every
        border precinct move to a neighboring district gets its exact change in the tidy score; the best move that
        keeps contiguity (over land: no new detached piece), population, the compactness floor and the county cap is
        applied; moves touching a changed district are re-scored lazily (district versions); when nothing improves,
        all moves are re-scored once more before stopping."""
        import heapq
        nonlocal a
        a = b
        Db, Vb, Ab, pb = tallies(b)
        Pb = np.bincount(b, weights=pop, minlength=k).astype(float)
        ccb = np.zeros((k, n_counties), dtype=np.int64)
        np.add.at(ccb, (b, county), 1)
        pres = (ccb[1:] > 0).sum(axis=0)
        spl = int(np.maximum(pres - 1, 0).sum())
        cur = score(Db, Vb, Ab, pb, tidy_w, Pb)[0]
        ver = np.zeros(k, dtype=np.int64)
        t_end = time.time() + budget

        def delta(u, dst):
            src = b[u]
            if abs((Pb[src] - pop[u]) / ideal - 1) > tol or abs((Pb[dst] + pop[u]) / ideal - 1) > tol:
                return None
            ds = -outer[u]; dd = outer[u]
            for x, ln in zip(nbrs[u], elen_of[u]):
                if b[x] == src:
                    ds += ln; dd += ln
                elif b[x] == dst:
                    ds -= ln; dd -= ln
                else:
                    ds -= ln; dd += ln
            c = county[u]
            if cap >= 0:
                newp = pres[c] - (ccb[src, c] == 1) + (ccb[dst, c] == 0)
                if spl + max(0, newp - 1) - max(0, pres[c] - 1) > cap:
                    return None
            Db[src] -= dem[u]; Db[dst] += dem[u]; Vb[src] -= tp[u]; Vb[dst] += tp[u]
            Ab[src] -= area[u]; Ab[dst] += area[u]; pb[src] += ds; pb[dst] += dd
            ok = floor <= 0 or pp_mean(Ab, pb) >= floor
            Pb[src] -= pop[u]; Pb[dst] += pop[u]
            new = score(Db, Vb, Ab, pb, tidy_w, Pb)[0] if ok else None
            Pb[src] += pop[u]; Pb[dst] -= pop[u]
            Db[src] += dem[u]; Db[dst] -= dem[u]; Vb[src] += tp[u]; Vb[dst] -= tp[u]
            Ab[src] += area[u]; Ab[dst] -= area[u]
            pb[src] -= ds; pb[dst] -= dd
            return None if new is None else (new - cur, ds, dd)

        def push_moves(heap, us):
            for u in us:
                seen = set()
                for v in land[u]:
                    dst = b[v]
                    if dst != b[u] and dst not in seen:
                        seen.add(dst)
                        r = delta(u, dst)
                        if r is not None and r[0] > 1e-12:
                            heapq.heappush(heap, (-r[0], u, dst, int(ver[b[u]]), int(ver[dst])))

        wc = bool(data_crosses)

        def wc_count(plan, u=None, dst=None):
            if u is None:
                return rule_breaks(plan)
            src = plan[u]
            plan[u] = dst
            v = rule_breaks(plan)
            plan[u] = src
            return v
        wc_now = [wc_count(b) if wc else 0]
        border = [u for u in range(n) if any(b[v] != b[u] for v in land[u])]
        heap = []
        push_moves(heap, border)
        rescanned = False
        while time.time() < t_end:
            if not heap:
                if rescanned:
                    break
                rescanned = True
                push_moves(heap, [u for u in range(n) if any(b[v] != b[u] for v in land[u])])
                continue
            g, u, dst, vs, vd = heapq.heappop(heap)
            src = b[u]
            if src == dst or vs != ver[src] or vd != ver[dst]:  # stale: re-score and requeue
                r = delta(u, dst) if src != dst and any(b[v] == dst for v in land[u]) else None
                if r is not None and r[0] > 1e-12:
                    heapq.heappush(heap, (-r[0], u, dst, int(ver[src]), int(ver[dst])))
                continue
            if not (connected_without(src, u) and land_connected_without(src, u)):
                continue
            if wc and wc_count(b, u, dst) > wc_now[0]:
                continue  # would make two districts rely on crossing water links
            r = delta(u, dst)
            if r is None or r[0] <= 1e-12:
                continue
            _, ds, dd = r
            b[u] = dst
            Db[src] -= dem[u]; Db[dst] += dem[u]; Vb[src] -= tp[u]; Vb[dst] += tp[u]
            Ab[src] -= area[u]; Ab[dst] += area[u]; pb[src] += ds; pb[dst] += dd
            Pb[src] -= pop[u]; Pb[dst] += pop[u]
            c = county[u]
            ccb[src, c] -= 1; ccb[dst, c] += 1
            pres[c] = (ccb[1:, c] > 0).sum()
            spl = int(np.maximum(pres - 1, 0).sum())
            cur = score(Db, Vb, Ab, pb, tidy_w, Pb)[0]
            ver[src] += 1; ver[dst] += 1
            if wc:
                wc_now[0] = wc_count(b)
            rescanned = False
            push_moves(heap, [u] + [v for v in land[u]])
        return b

    full_w = weights
    tidy_w = None  # score() with w=None is the tidy key
    if tidy_only:  # deterministic, gain-driven border moves with the tidy key (see gain_search)
        a = gain_search(a, seconds)
        final, _, _ = equalize(a, seats, target, margin, floor, cap, tol, tidy, data)  # last step
        _, wins, safety = score(*tallies(final), tidy_w, np.bincount(final, weights=pop, minlength=k))
        return idx, final.astype(np.uint8), [(seconds, wins[0], round(safety, 4))], 0, 0
    cur = score(D, V, A, per, full_w, P)[0]
    _, wins, safety = score(D, V, A, per, tidy_w, P)
    best = (wins, safety, a.copy())
    history, tried, accepted = [(0, wins[0], round(safety, 4))], 0, 0
    t0 = time.time()
    cp = list(c for c in CHECKPOINTS if c <= seconds) + [seconds]
    T0, T1 = 0.02, 0.0002
    phase_switch = 0.7 * seconds
    w = tidy_w if tidy_only else full_w  # tidy_only: the tidy key the whole time (seats never drop)
    if tidy_only:
        cur = score(D, V, A, per, w, P)[0]
    while True:
        el = time.time() - t0
        if el >= seconds:
            break
        while cp and el >= cp[0]:
            history.append((cp.pop(0), best[0][0], round(best[1], 4)))
        if w is full_w and el >= phase_switch:
            w = tidy_w
            cur = score(D, V, A, per, w, P)[0]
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
            P[src] -= pop[u]; P[dst] += pop[u]
            new = score(D, V, A, per, w, P)[0] if ok else None
            P[src] += pop[u]; P[dst] -= pop[u]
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
                _, wins, safety = score(D, V, A, per, tidy_w, P)
                if (wins, safety) > best[:2]:
                    best = (wins, safety, a.copy())
            else:
                D[src] += dem[u]; D[dst] -= dem[u]
                V[src] += tp[u]; V[dst] -= tp[u]
                A[src] += area[u]; A[dst] -= area[u]
                per[src] -= dper_src; per[dst] -= dper_dst
    while cp:
        history.append((cp.pop(0), best[0][0], round(best[1], 4)))
    final, _, _ = equalize(best[2], seats, target, margin, floor, cap, tol, tidy, data)  # last step
    return idx, final.astype(np.uint8), history, tried, accepted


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
    ap.add_argument("--only-new", action="store_true",
                    help="skip maps this polish already produced or left unchanged (data/build/<STATE>/polished_<chamber>.json)")
    ap.add_argument("--seed-cache", action="store_true",
                    help="only mark every served map as polished (for --only-new) and exit")
    ap.add_argument("--kinds", default=None,
                    help="only maps of these kinds (comma-separated, e.g. proportional,proportional_county)")
    ap.add_argument("--equalize", action="store_true",
                    help="only the last step on every served map: lower the mean population deviation (refine.equalize)")
    ap.add_argument("--plans", default=None,
                    help="only these positions in the optimized output (comma-separated); polished_<chamber>.json is left alone")
    a = ap.parse_args()
    if a.equalize:
        a.all_ranks, a.tidy_only = True, "equalize"
    st = STATES[a.state]
    ch = st["chambers"][a.chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    sw = st["optimize"]["seat_weights"]
    weights = (sw["progress"], sw["safety"], sw["packing"])
    web = WEB_ROOT / a.state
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
    from water_cross import piece_land_edges
    _cr, _pl = crossing_pairs(a.state, edges, np.asarray(ctx.land, bool)), piece_land_edges(a.state)
    if _cr or _pl:
        data_crosses.append((_cr, ctx.ea, ctx.eb, np.asarray(ctx.land, bool), _pl))
    src = a.src or web
    meta = json.loads((src / f"optimized_{a.chamber}.json").read_text())
    with gzip.open(src / f"optimized_{a.chamber}.bin.gz") as f:
        plans = np.frombuffer(f.read(), dtype=np.uint8).reshape(len(meta["plans"]), n).copy()
    # time per plan scales with the map's complexity, like the optimizer's budgets (at least 15 s)
    sc = st["optimize"].get("scale", {"reference_seats": seats, "min_factor": 1.0})
    seconds = max(15.0, a.seconds * min(1.0, max(sc["min_factor"], seats / sc["reference_seats"])))
    tw = tidy_from_meta(st["optimize"], meta, plans, ctx)
    jobs = []
    only_kinds = set(a.kinds.split(",")) if a.kinds else None
    for i, e in enumerate(meta["plans"]):
        if only_kinds is not None and e["kind"] not in only_kinds:
            continue
        if e["kind"] in ("compact", "compact_county") and not e.get("rank") and not a.margins:
            # the most compact maps get the peninsula swaps too (compactness only; county mode: no more splits)
            cc = np.zeros((seats + 1, ctx.n_counties), dtype=bool)
            cc[plans[i].astype(np.int64), ctx.county] = True
            cap = int(np.maximum(cc[1:].sum(axis=0) - 1, 0).sum()) if e["kind"] == "compact_county" else -1
            jobs.append((i, plans[i], None, 0.0, 0.0, cap, seats, tol, seconds, weights, tw, 1000 + i, data,
                         "equalize" if a.tidy_only == "equalize" else True))
            continue
        if e["kind"].replace("_county", "") in ("competitive", "proportional", "typical", "symmetric") and not a.margins and \
                (not e.get("rank") or a.all_ranks):
            # competitive and proportional maps (plain and county-following) get the peninsula swaps too, scored by
            # their own score plus the shared tie-breakers, kept at their compactness level and the county-split cap
            statewide = float(ctx.dem.sum() / ctx.tp.sum())
            pc = st["optimize"]["proportional"]
            pk = e["kind"].replace("_county", "")
            if pk in ("typical", "symmetric"):  # (profile kinds: the sorted-share target in the meta, same score form)
                if not meta.get(pk):
                    continue
                tgt = ("typical", tuple(meta[pk]["target"]), meta[pk]["weight"], meta[pk])
            else:
                tgt = ("competitive", meta.get("symmetric")) if e["kind"].startswith("competitive") else \
                    ("proportional", statewide, pc["swing_range"], pc["swing_step"], pc["pp_weight"])
            cap = meta.get("county_split_cap", -1) if e["kind"].endswith("_county") else -1
            jobs.append((i, plans[i], tgt, 0.0, e.get("pp_floor", 0.0), cap,
                         seats, tol, seconds, weights, tw, 1000 + i, data, a.tidy_only))
            continue
        if e["kind"] != "gerrymander" or (e.get("rank") and not a.all_ranks):  # alternatives only with --all-ranks
            continue
        if a.margins and not any(abs(e["margin"] - float(m)) < 1e-9 for m in a.margins.split(",")):
            continue
        cap = meta["county_split_cap"] if e["county"] else -1
        # safer maps keep their safety: it counts 10x, so only gains that cost no safety (e.g. free compactness) are taken
        tw_e = {**tw, "safety": 10 * tw["safety"]} if e.get("safer") else tw
        jobs.append((i, plans[i], e["target"], e["margin"], e["pp_floor"], cap, seats, tol, seconds,
                     weights, tw_e, 1000 + i, data, a.tidy_only))
    if a.plans:
        only = {int(x) for x in a.plans.split(",")}
        jobs = [j for j in jobs if j[0] in only]
    import hashlib
    cache_f = BUILD_ROOT / a.state / f"polished_{a.chamber}.json"
    sig = json.dumps([tw, bool(a.tidy_only)], sort_keys=True, default=str)  # a ranking change invalidates the cache
    cache = json.loads(cache_f.read_text()) if cache_f.exists() else {}
    done_h = set(cache.get("hashes", [])) if cache.get("sig") == sig else set()
    hsh = lambda pl: hashlib.sha1(np.asarray(pl, dtype=np.uint8).tobytes()).hexdigest()  # noqa: E731
    if a.seed_cache or (a.only_new and not cache_f.exists()):  # the maps on the site now count as polished
        done_h |= {hsh(j[1]) for j in jobs}
        if a.seed_cache:
            cache_f.write_text(json.dumps({"sig": sig, "hashes": sorted(done_h)}))
            print(f"marked {len(jobs)} served maps as polished")
            return
    if a.only_new:
        before = len(jobs)
        jobs = [j for j in jobs if hsh(j[1]) not in done_h]
        print(f"{before - len(jobs)} maps already polished; skipped", flush=True)
    print(f"refining {len(jobs)} gerrymanders for {seconds:.0f} s each on {limits.workers()} threads", flush=True)
    t0 = time.time()
    report = []
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for idx, plan, history, tried, accepted in pool.imap_unordered(refine_one, jobs):
            e = meta["plans"][idx]
            plans[idx] = plan
            if e["kind"] != "gerrymander":
                continue
            report.append({"target": e["target"], "margin": e["margin"], "county": e["county"],
                           "pp_floor": e["pp_floor"], "wins_before": e["wins"], "history": history,
                           "moves_tried": tried, "moves_accepted": accepted})
    for j in jobs:  # every map this polish produced counts as polished
        done_h.add(hsh(plans[j[0]]))
    if not a.plans:
        cache_f.write_text(json.dumps({"sig": sig, "hashes": sorted(done_h)}))
    a.out.mkdir(parents=True, exist_ok=True)
    with gzip.open(a.out / f"optimized_{a.chamber}.bin.gz", "wb") as f:
        f.write(plans.tobytes())
    (a.out / f"optimized_{a.chamber}.json").write_text(json.dumps(meta))
    (a.out / f"refine_report_{a.chamber}.json").write_text(json.dumps(report, indent=1))
    gained = sum(bool(r["history"]) and r["history"][-1][1] > r["wins_before"] for r in report)
    print(f"done in {(time.time() - t0) / 60:.1f} min; seats gained in {gained} of {len(report)} settings")


if __name__ == "__main__":
    main()
