"""A stronger polish for gerrymanders (2026-12-16, user: "it should try harder to increase compactness").

The gaps between a district and its convex hull (a rubber band around it) show where its bays and arms are, however wide.
The hull is only used to choose what to try; it isn't part of the ranking. Over and over:
 1. Candidates: for each district and each bay, (a) the bay filled in slices from its deepest end, (b) the arms beside it:
    the parts of the district beyond a straight line through the bay's deepest point, in 12 directions, given to each
    neighbor they touch, and (c) the counties at the hull's corners, where arms end, shaved off the same way. Slices holding more people than a whole district are dropped.
 2. Order: most compactness gained per person moved first (so the huge fills of a U-shaped district come last).
 3. One candidate is applied whole. The districts involved and their neighbors are then repaired and smoothed together
    (hull_polish.c): populations evened out, through a chain of districts if needed, lost seats won back, borders
    shortened. Districts may break the population limits or lose a seat on the way.
 4. Kept only if the finished map meets every rule, has no fewer seats, ranks higher (metrics.gerry_key) and is more compact:
    a polish never trades compactness for safer seats.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import ctypes
import math
import subprocess
import time

import numpy as np

from metrics import compactness, gerry_key, pop_share  # noqa: E402

_lib = None
I32, F64, U8 = (np.ctypeslib.ndpointer(t, flags="C") for t in (np.int32, np.float64, np.uint8))


def lib():
    global _lib
    if _lib is None:
        src = Path(__file__).parent / "native/hull_polish.c"
        out = src.with_suffix(".so")
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            tmp = out.with_suffix(f".{time.time_ns()}.so")
            subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-o", str(tmp), str(src), "-lm"], check=True)
            tmp.replace(out)
        _lib = ctypes.CDLL(str(out))
        i, d, l, u = ctypes.c_int32, ctypes.c_double, ctypes.c_int64, ctypes.c_uint64
        _lib.pieces.argtypes = [i, I32, I32, I32, i]
        _lib.anneal.restype = d
        _lib.set_zero.argtypes = [d]
        _lib.set_line.argtypes = [d]
        _lib.set_cushion.argtypes = [d, d]
        _lib.set_pop.argtypes = [d, d]
        _lib.anneal.argtypes = [i, i, I32, I32, F64, I32, I32, I32, I32, F64, F64, F64, F64, F64, I32, i, i, d, d, F64, F64, d, d, d, d,
                                d, d, U8, I32, l, d, d, u, d, d]
    return _lib


def csr(lists):
    return (np.r_[0, np.cumsum([len(x) for x in lists])].astype(np.int32),
            np.array([v for x in lists for v in x], dtype=np.int32))


class Polish:
    def __init__(self, a, seats, target, margin, floor, cap, tol, tidy, data, xy, rule_breaks, flagged=(), seed=0, score=None):
        """target "dem"/"rep": a gerrymander. score (a function of the districts' Dem shares and Polsby-Popper scores): a fair
        map, kept only while its own score plus tie-breakers rises. Neither: a most compact map."""
        self.score, self.tol = score, tol
        nbrs, elen_of, area, outer, pop, dem, tp, county, n_counties, land = data
        self.k, self.n, self.target, self.margin, self.floor, self.cap = seats, len(a), target, margin, floor, cap
        self.tidy, self.xy, self.rules, self.seed = tidy, xy, rule_breaks, seed
        f = lambda v: np.ascontiguousarray(v, dtype=np.float64)  # noqa: E731
        self.area, self.outer, self.pop, self.dem, self.tp = f(area), f(outer), f(pop), f(dem), f(tp)
        self.own = self.dem if target == "dem" else self.tp - self.dem
        self.county, self.nc = np.ascontiguousarray(county, dtype=np.int32), n_counties
        self.nx, self.nadj = csr(nbrs)
        self.nlen = f([x for r in elen_of for x in r])
        bad = {tuple(sorted(p)) for p in flagged}
        ok = lambda u, v: (min(u, v), max(u, v)) not in bad  # noqa: E731  (links no district may rely on)
        self.lx, self.ladj = csr([[v for v in land[u] if ok(u, v)] for u in range(self.n)])
        self.jx, self.jadj = csr([[v for v in nbrs[u] if ok(u, v)] for u in range(self.n)])
        self.land = [self.ladj[self.lx[u]:self.lx[u + 1]].tolist() for u in range(self.n)]
        self.src = np.repeat(np.arange(self.n), np.diff(self.nx))
        self.ideal = self.pop.sum() / seats
        self.lo, self.hi = self.ideal * (1 - tol), self.ideal * (1 + tol)
        self.a = np.ascontiguousarray(np.asarray(a) - 1, dtype=np.int32).copy()
        self.base_rules = rule_breaks(self.a + 1)
        self.cur = self.key(self.a)
        self.tried = self.kept = 0
        self.kept_by, self.tried_by = {}, {}
        self.free = []  # seats given up (see drop_seat)
        self.stage()

    def sums(self, a):
        k = self.k
        cut = a[self.src] != a[self.nadj]
        per = np.bincount(a, self.outer, k) + np.bincount(a[self.src[cut]], self.nlen[cut], k)
        return np.bincount(a, self.area, k), per

    def key(self, a):
        """The site's ranking of a map; None if it breaks a rule."""
        P = np.bincount(a, self.pop, self.k)
        if P.min() < self.lo or P.max() > self.hi:
            return None
        A, per = self.sums(a)
        pp = 4 * math.pi * A / per ** 2
        if self.floor and compactness(pp) + 1e-12 < self.floor:
            return None
        if self.cap >= 0:
            cc = np.zeros((self.k, self.nc), bool)
            cc[a, self.county] = True
            if int(np.maximum(cc.sum(0) - 1, 0).sum()) > self.cap:
                return None
        share = np.bincount(a, self.dem, self.k) / np.bincount(a, self.tp, self.k)
        if self.score is not None:
            return (self.score(share, pp, pop_share(P, self.tol)),)
        if self.target is None:
            return (compactness(pp),)
        return tuple(gerry_key(share, self.target, self.margin, pp, self.tidy, off=pop_share(P, self.tol))[:3])

    def pieces(self, a, d):
        return (lib().pieces(self.n, self.lx, self.ladj, a, int(d)), lib().pieces(self.n, self.jx, self.jadj, a, int(d)))

    per_d = 20_000  # proposals per district in a repair
    BAND = 0.005  # fair maps: how far a district's share may drift in a repair (their score decides in the end)

    def stage(self):
        """The limits a stage of the polish keeps to: each district's lowest (and highest) vote share, and the won seats'
        summed safety."""
        t = self.t = np.bincount(self.a, self.own, self.k) / np.bincount(self.a, self.tp, self.k)
        self.top = np.full(self.k, 2.0)
        if self.target is None:
            self.thr = np.zeros(self.k)
            if self.score is not None:
                self.thr, self.top = t - self.BAND, t + self.BAND
            return
        # seats to keep: won by the setting's margin now -> stay so; won at all -> stay won
        m = max(self.margin, 0.0)
        thr = np.where(t > 0.5 + m, 0.5 + m + 2e-5, np.where(t > 0.5, 0.5 + 2e-5, 0.0))
        if self.margin < 0:  # (In reach: the seat score is smooth there: close districts keep at least the share they have)
            thr = np.where((t > 0.5 + self.margin - 0.04) & (t < 0.5 + self.margin + 0.04), t, thr)
        thr[self.free] = 0.0
        self.thr = thr
        self.zbase = self.safety(self.a)

    def drop_seat(self, seconds=1.5):
        """The polish has stalled: give up the won seat whose release lets the map become most compact (each is tried with
        a short whole-map smoothing). The polish after it shows what it gains: the short smoothing alone is often still less
        compact than the polished map (2026-12-17; climbs used to end there). False if there is none left to give up."""
        # (only seats the map holds to: a district already let go, or lost, frees nothing; each is tried around itself, its
        # neighbors and theirs, 2026-12-18: a whole-map smoothing per seat took 15 minutes a round in Texas)
        won = [d for d in np.flatnonzero((self.t > 0.5 + min(self.margin, 0.0)) & (self.thr > 0)) if d not in self.free]
        start, cur, old = self.a, self.cur, self.thr.copy()
        best = None
        cut = start[self.src] != start[self.nadj]
        pa, pb = start[self.src[cut]], start[self.nadj[cut]]
        for d in won:
            self.thr = old.copy()
            self.thr[d] = 0.0
            self.zbase = 0.0
            act = np.zeros(self.k, np.uint8)
            act[d] = 1
            for _ in range(2):
                act[np.unique(pb[np.isin(pa, np.flatnonzero(act))])] = 1
            b = self.anneal(start.copy(), act, self.per_d * int(act.sum()), 5e-4, 3e-6)
            if self.ok(b) and self.rules(b + 1) <= self.base_rules:
                c = self.compact(b)
                if best is None or c > best[0]:
                    best = (c, d, b)
        self.thr = old
        if best is None:
            self.a, self.cur = start, cur
            return False
        self.free.append(int(best[1]))
        self.a = best[2]
        self.stage()
        self.cur = None  # (from here: judged on compactness, with the seats left)
        return True

    def ok(self, b):
        """b meets every rule and the stage's vote limits."""
        if self.key(b) is None:
            return False
        if self.target is None:
            return True
        t = np.bincount(b, self.own, self.k) / np.bincount(b, self.tp, self.k)
        return bool((t >= self.thr - 1e-9).all())

    def anneal(self, a, active, steps, T0, T1, pen=1.0):
        self.seed += 1
        lib().set_zero(self.tidy.get("pp_zero", 0.0))
        # even population (user, 2026-12-30), as in tidy_terms; the most compact maps and seats given up: shape alone
        lib().set_pop(0.0 if self.free or (not self.target and self.score is None) else self.tidy.get("pop", 0.0) / self.k, self.tol)
        lib().set_line(0.5 + min(self.margin, 0.0) if self.target else 0.5)  # (In reach: safety from its own line)
        if self.target and self.margin != 0:  # metrics.line_safety, written per district (the cushion is averaged over its seats)
            from metrics import CUSHION, seat_safety
            lib().set_cushion(float(seat_safety(0.5 + abs(self.margin))), CUSHION * self.k / max(self.past(), 1))
        else:
            lib().set_cushion(1.0, 1.0)
        lib().anneal(self.n, self.k, self.nx, self.nadj, self.nlen, self.lx, self.ladj, self.jx, self.jadj, self.pop, self.own,
                     self.tp, self.area, self.outer, self.county, self.nc, self.cap, self.lo, self.hi,
                     np.ascontiguousarray(self.thr, dtype=np.float64), np.ascontiguousarray(self.top, dtype=np.float64),
                     *self.seat_term(),
                     self.tidy["pp_mean"], self.tidy.get("pp_cap", 0.0), self.floor,
                     np.ascontiguousarray(active, dtype=np.uint8), a, int(steps), T0, T1, self.seed, pen,
                     0.0 if not self.target or self.margin == 0 or self.free else
                     self.tidy["safety"] / self.k)
        return a

    def seat_term(self):
        """(weight, center, span) of the ranking's seat term for the repair (2026-12-19, user: safer seats count as in the
        ranking): Any (span 0): margin / (margin + 10 points), averaged over won seats, at the ranking's weight; other
        margins: win chances on the seat score's curve (In reach its main term); none once a climb gives seats up."""
        if not self.target or self.free:
            return 0.0, 0.0, 1.0
        if self.margin == 0:
            # (the C code sums over won seats: the weight is divided by their number, so it is the ranking's average)
            return self.tidy["safety"] / max(self.won(), 1), 0.0, 0.0
        from metrics import EXPECTED_SPREAD, REACH_SPREAD
        return 0.95, 0.5 + self.margin, -REACH_SPREAD if self.margin < 0 else -EXPECTED_SPREAD

    def past(self):  # seats past the higher of a tie and the setting's line
        t = np.bincount(self.a, self.own, self.k) / np.bincount(self.a, self.tp, self.k)
        return int((t > 0.5 + max(self.margin, 0.0)).sum())

    def won(self):
        return int((np.bincount(self.a, self.own, self.k) / np.bincount(self.a, self.tp, self.k) > 0.5).sum())

    def safety(self, a):  # summed over won seats, as the C code does (seat_term divides by their number)
        t = np.bincount(a, self.own, self.k) / np.bincount(a, self.tp, self.k)
        from metrics import seat_safety
        return float(seat_safety(t[t > 0.5]).sum())

    def compact(self, a):
        A, per = self.sums(a)
        return compactness(4 * math.pi * A / per ** 2)

    def take(self, b, kind):
        self.tried += 1
        self.tried_by[kind] = self.tried_by.get(kind, 0) + 1
        kb = self.key(b)
        if self.free:
            if kb is None or not self.ok(b) or self.compact(b) <= self.compact(self.a) or self.rules(b + 1) > self.base_rules:
                return False
            self.a = b
            self.kept += 1
            self.kept_by[kind] = self.kept_by.get(kind, 0) + 1
            return True
        # (user, 2026-12-18: the site's ranking decides, safer seats against compactness at its exchange rate; until then a
        # polish also required more compactness and never made a seat safer at any cost to it)
        if kb is None or kb <= self.cur or self.rules(b + 1) > self.base_rules:
            return False
        self.a, self.cur = b, kb
        self.kept += 1
        self.kept_by[kind] = self.kept_by.get(kind, 0) + 1
        return True

    # ------------------------------------------------------------ candidates
    def parts(self, S):
        """Set S in connected parts (over land)."""
        left, out = set(S), []
        while left:
            q = [left.pop()]
            for u in q:
                for v in self.land[u]:
                    if v in left:
                        left.discard(v)
                        q.append(v)
            out.append(q)
        return out

    def gain(self, S, to, A, per):
        """Compactness gained (fall of the summed inverse Polsby-Popper) per person if S goes to district `to`."""
        a = self.a
        inS = np.zeros(self.n, bool)
        inS[S] = True
        dA, dR = {}, {}
        for u in S:
            d = int(a[u])
            dA[d] = dA.get(d, 0) - self.area[u]
            dA[to] = dA.get(to, 0) + self.area[u]
            dR[d] = dR.get(d, 0) - self.outer[u]
            dR[to] = dR.get(to, 0) + self.outer[u]
            for e in range(self.nx[u], self.nx[u + 1]):
                v, ln = self.nadj[e], self.nlen[e]
                w = int(a[v])
                if w != d:
                    dR[d] -= ln
                if inS[v]:
                    continue
                if w == d:
                    dR[d] += ln
                elif w != to:
                    pass
                if w != to:
                    dR[to] += ln
                else:
                    dR[to] -= ln
        g = 0.0
        for d in dA:
            A2, R2 = A[d] + dA[d], per[d] + dR[d]
            if A2 <= 0:
                return -1.0
            g += (per[d] ** 2 / A[d] - R2 ** 2 / A2) / (4 * math.pi)
        return g / max(float(self.pop[S].sum()), 1.0)

    def candidates(self, d, A, per):
        from scipy.spatial import ConvexHull, QhullError
        a, xy = self.a, self.xy
        mine = np.flatnonzero(a == d)
        if len(mine) < 4:
            return []
        try:
            H = ConvexHull(xy[mine])
        except QhullError:
            return []
        depth = -(xy @ H.equations[:, :2].T + H.equations[:, 2]).max(1)  # (distance inside the hull's nearest side)
        gap = np.flatnonzero((depth > 0) & (a != d))
        bays = [b for b in self.parts(gap.tolist())]
        bays = sorted(bays, key=lambda b: -float(self.area[b].sum()))[:6]
        sets = {}
        for bay in bays:
            o = np.array(bay)[np.argsort(-depth[bay])]
            cum = np.cumsum(self.pop[o])
            for fr in (0.125, 0.25, 0.5, 1.0):  # slices from the deepest end
                S0 = o[: max(1, int(np.searchsorted(cum, fr * cum[-1])) + 1)]
                for S in self.parts(S0.tolist()):
                    if self.pop[S].sum() <= self.ideal and any(a[v] == d for u in S for v in self.land[u]):
                        sets[(d, frozenset(S))] = "fill"
            # arms: the district beyond a line through the bay's deepest point that touches the district
            rim = [u for u in o if any(a[v] == d for v in self.land[u])][:1]
            for c in rim:
                for th in np.arange(12) * math.pi / 12:
                    side = (xy[mine] - xy[c]) @ np.array([math.cos(th), math.sin(th)])
                    for half in (mine[side > 0], mine[side <= 0]):
                        if not len(half) or self.pop[half].sum() > self.pop[mine].sum() / 2:
                            continue  # (the smaller part is the arm)
                        for S in self.parts(half.tolist()):
                            for w in {int(a[v]) for u in S for v in self.land[u]} - {d}:
                                sets[(w, frozenset(S))] = "arm"
        # tips (user, 2026-12-16): the counties (the district's part of them) at the hull's corners, i.e. at the ends of arms
        for c in set(self.county[mine[H.vertices]].tolist()):
            part = mine[self.county[mine] == c]
            if self.pop[part].sum() <= self.pop[mine].sum() / 2:
                for S in self.parts(part.tolist()):
                    for w in {int(a[v]) for u in S for v in self.land[u]} - {d}:
                        sets.setdefault((w, frozenset(S)), "county tip")
        out = []
        for (to, S), kind in sets.items():
            S = np.fromiter(S, int)
            g = self.gain(S, to, A, per)
            if g > 0:
                out.append((g, kind, to, tuple(sorted(S.tolist()))))
        return out

    # ------------------------------------------------------------ the search
    def run(self, seconds, say=None, until_stall=False):
        """Polish for up to `seconds`; until_stall: end sooner once every candidate has been tried and a whole-map reshuffle
        after it gains nothing."""
        t0 = time.time()
        end = t0 + seconds
        everyone = np.ones(self.k, np.uint8)
        per_d = self.per_d
        for T in (3e-4, 1e-4):  # smooth the whole map first
            b = self.anneal(self.a.copy(), everyone, per_d * self.k * 2, T, 3e-6)
            self.take(b, "smooth")
        if say:
            say(f"{time.time() - t0:.0f} s after smoothing: {self.describe()}")
        failed, cache = set(), {}
        while time.time() < end:
            A, per = self.sums(self.a)
            cands = []
            for d in range(self.k):
                sig = (self.a == d).tobytes()
                if d not in cache or cache[d][0] != sig:
                    cache[d] = (sig, self.candidates(d, A, per))
                cands += cache[d][1]
            cands = sorted((c for c in set(cands) if c[1:] not in failed), reverse=True)
            if not cands:
                if failed:
                    failed.clear()  # everything was tried: again, with other random repairs
                    b = self.anneal(self.a.copy(), everyone, per_d * self.k * 2, 5e-4, 3e-6)
                    if not self.take(b, "smooth") and until_stall:
                        break
                    continue
                break
            for c in cands:
                if time.time() >= end:
                    break
                g, kind, to, S = c
                S = np.array(S)
                if (self.a[S] == to).any():
                    continue
                failed.add(c[1:])
                b = self.a.copy()
                ds = {to} | set(self.a[S].tolist())
                b[S] = to
                if any(x > y for d in ds for x, y in zip(self.pieces(b, d), self.pieces(self.a, d))) or \
                        any(not (b == d).any() for d in ds):
                    continue
                cut = self.a[self.src] != self.a[self.nadj]
                pa, pb = self.a[self.src[cut]], self.a[self.nadj[cut]]
                act = np.zeros(self.k, np.uint8)
                act[list(ds)] = 1
                for d in ds:
                    act[np.unique(pb[pa == d])] = 1
                b = self.anneal(b, act, per_d * int(act.sum()), 3e-4, 3e-6)
                if self.take(b, kind):
                    if say:
                        say(f"{time.time() - t0:.0f} s {kind} of {len(S)} precincts ({self.pop[S].sum() / self.ideal:.0%} of a district) "
                            f"-> {self.describe()}")
                    break
        return self.a + 1

    DRY = 3  # rounds in a row without a gain before a map counts as stuck (as the web optimizer, hullpolish.ts)
    KICKS = (1e-3, 3e-3, 1e-2)  # starting temperatures of the shake-ups, in turn

    def clean(self, seconds, kicks=3):
        """Clean the map up on shape alone (user, 2026-12-28: part of every seat search): every seat won and every one past the
        margin is kept, and safer seats count for nothing. A round is every bay, arm and county tip tried, then a whole-map
        reshuffle; DRY rounds in a row without any gain, and the best map is shaken up and cleaned again, until `kicks` shake-ups
        in a row gave nothing better or `seconds` are over. The stage and the key are the full formula's again afterwards."""
        end, tidy = time.time() + seconds, self.tidy
        self.tidy = {**tidy, "safety": 0.0}
        self.stage()
        self.cur = self.key(self.a)
        if self.cur is None:
            self.tidy = tidy
            self.stage()
            return self.a + 1
        everyone, dry, idle, kicked = np.ones(self.k, np.uint8), 0, 0, 0
        champ, champ_key = self.a, self.cur
        while time.time() < end:
            before = self.cur
            self.run(end - time.time(), until_stall=True)
            dry = 0 if self.cur > before else dry + 1
            if dry < self.DRY:
                continue
            if self.cur > champ_key:
                champ, champ_key, idle = self.a, self.cur, 0
            elif kicked:
                idle += 1
            shaken = False
            while idle < kicks and time.time() < end and not shaken:
                self.a, self.cur = champ, champ_key
                self.stage()
                b = self.anneal(champ.copy(), everyone, self.per_d * self.k * 4, self.KICKS[kicked % len(self.KICKS)], 1e-5)
                kicked += 1
                kb = self.key(b)
                if kb is None or self.rules(b + 1) > self.base_rules:
                    idle += 1
                    continue
                self.a, self.cur, dry, shaken = b, kb, 0, True
            if not shaken:
                break
        if champ_key >= self.cur:
            self.a = champ
        self.tidy = tidy
        self.stage()
        self.cur = self.key(self.a)
        return self.a + 1

    def describe(self):
        A, per = self.sums(self.a)
        t = np.bincount(self.a, self.own, self.k) / np.bincount(self.a, self.tp, self.k)
        return f"{int((t > 0.5).sum())} seats, compactness {compactness(4 * math.pi * A / per ** 2):.4f}"


def polish(state_dir, a, seats, target, margin, floor, cap, tol, tidy, data, seconds, rule_breaks, flagged=(), seed=0, say=None):
    import json
    xy = np.array(json.loads((Path(state_dir) / "centroids.json").read_text()), dtype=float)
    xy[:, 0] *= math.cos(math.radians(float(xy[:, 1].mean())))
    p = Polish(a, seats, target, margin, floor, cap, tol, tidy, data, xy, rule_breaks, flagged, seed)
    if p.cur is None:
        return np.asarray(a), p
    return p.run(seconds, say), p
