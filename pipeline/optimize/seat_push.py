"""Seat push for gerrymanders (user, 2026-12-17): the unrestricted map pushes seats; safer and more compact maps follow from it.

    .venv/bin/python pipeline/optimize/seat_push.py TX congress --target dem --out DIR

 1. "Any", no limits: from the served map, try to win one more seat, again and again, until a try stalls.
 2. +5: from that map, first keep every seat: pack the given-up districts tighter and lift the weakest winners. Only when that
    stalls (--stall seconds without progress) is a weak seat given up, and the rest tried again, until all are over the
    margin. Then try to win a seat back. +10 starts from the +5 map, and so on.
 3. Each of those maps is polished and climbs the compactness levels (climb.py's steps).
With --reach (user, 2026-12-17), In reach goes the other way from the "Any" map (--start, else the served one): first the
same seats, then one more at a time, each time at the highest share all of them can reach together, until the In reach
score stops rising; the best is polished.
The result is an optimized-format folder for `optimize.py --merge`.

Every step runs in MANDER_WORKERS tries side by side (other random moves; when a seat is given up or added, another one of
the weakest, or nearest, seats each) and goes on with the best.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import ctypes
import gzip
import json
import multiprocessing as mp
import subprocess
import time

import numpy as np

import climb  # noqa: E402
import limits  # noqa: E402
import refine  # noqa: E402
from burst_polish import Burst  # noqa: E402
from hull_polish import F64, I32, U8  # noqa: E402
from metrics import expected_count, reach_count  # noqa: E402

G = climb.G
_lib = None
WLEV = 40.0  # a point of compactness under the level costs as much as a point of votes under the line (seat_push.c's WV)
GIVE_UP = 0.05  # a try still more than 5 points short (summed over the wanted seats) after its first `stall` seconds stops
DONE = mp.get_context("fork").Value("q", 0)  # the last step (its seed) one of the tries has solved: the others stop


def lib():
    global _lib
    if _lib is None:
        here = Path(__file__).parent / "native"
        srcs = [here / "seat_push.c", here / "hull_polish.c"]
        out = here / "seat_push.so"
        if not out.exists() or out.stat().st_mtime < max(s.stat().st_mtime for s in srcs):
            tmp = out.with_suffix(f".{time.time_ns()}.so")
            subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-o", str(tmp), str(srcs[0]), "-lm"], check=True)
            tmp.replace(out)
        _lib = ctypes.CDLL(str(out))
        i, d, l, u = ctypes.c_int32, ctypes.c_double, ctypes.c_int64, ctypes.c_uint64
        _lib.push.restype = d
        _lib.set_level.argtypes = [d, d]
        _lib.push.argtypes = [i, i, I32, I32, F64, I32, I32, I32, I32, F64, F64, F64, F64, F64, I32, i, i, d, d, F64, U8, d, d, d, U8, I32,
                              l, d, d, u]
    return _lib


def line(margin):
    """The share a seat needs to count: just over 50% + the margin (user, 2026-12-28: +5..+20 count the seats past the line);
    In reach: where its win chance in the seat score is 99%."""
    if margin >= 0:
        return 0.5 + margin + 2e-5
    x = 0.5 + margin
    while expected_count(np.array([x]), margin) < 0.99:
        x += 1e-4
    return x


class Push(Burst):
    """Burst's data and redraws, with the push as the repair."""
    level = 0.0  # a compactness level to hold while pushing (seat_add.py)

    def setup_push(self, want, thr):
        self.want = np.zeros(self.k, np.uint8)
        self.want[list(want)] = 1
        self.goal = thr
        self.thr = np.where(self.want > 0, thr, 0.0)

    def shares(self, a):
        return np.bincount(a, self.own, self.k) / np.bincount(a, self.tp, self.k)

    def short(self, a):
        """Share points the wanted districts are short of the line, summed (and how far the map is under the level)."""
        s = float(np.clip(self.goal - self.shares(a), 0, None)[self.want > 0].sum())
        return s + max(0.0, self.level - self.compact(a)) if self.level else s

    def push(self, a, act, steps, T0):
        self.seed += 1
        lib().set_level(self.level, WLEV)
        lib().push(self.n, self.k, self.nx, self.nadj, self.nlen, self.lx, self.ladj, self.jx, self.jadj, self.pop, self.own, self.tp,
                   self.area, self.outer, self.county, self.nc, self.cap, self.lo, self.hi, np.ascontiguousarray(self.thr, dtype=np.float64),
                   self.want, 2.0, 1.0, self.tidy["pp_mean"], np.ascontiguousarray(act, dtype=np.uint8), a, int(steps), T0, 3e-6, self.seed)
        return a

    def splits(self, b):
        cc = np.zeros((self.k, self.nc), bool)
        cc[b, self.county] = True
        return int(np.maximum(cc.sum(0) - 1, 0).sum())

    def legal(self, b):
        P = np.bincount(b, self.pop, self.k)
        return P.min() >= self.lo and P.max() <= self.hi and self.rules(b + 1) <= self.base_rules and \
            (self.cap < 0 or self.splits(b) <= self.cap)

    def hold(self, a, stall, step=None, giveup=None):
        """Push until every wanted district is over the line, or `stall` seconds bring no progress."""
        best, sb = a, self.short(a)
        last, n = time.time(), 0
        t0, self.at_stall = time.time(), None  # (shortfall `stall` seconds in, logged to check a give-up rule, user 2026-12-18)
        while sb > 1e-9 and time.time() - last < stall and (step is None or DONE.value != step):
            r = self.rng.random()
            b = best.copy()
            T0 = 10 ** self.rng.uniform(-3.5, -1.7)
            if r < 0.35:  # the whole map
                act, per = np.ones(self.k, np.uint8), 10_000
            else:  # around a district that is short (or any), after a redraw of two neighbors there half of the time
                t = self.shares(b)
                low = np.flatnonzero((self.want > 0) & (t < self.goal))
                ds = {int(self.rng.choice(low)) if len(low) and r < 0.9 else int(self.rng.integers(self.k))}
                if self.rng.random() < 0.5:
                    near = [p for p in self.pairs(b) if p[0] in ds or p[1] in ds]
                    p, q = near[self.rng.integers(len(near))]
                    before = [self.pieces(b, d) for d in (p, q)]
                    b2 = b.copy()
                    if all(x[1] == 1 for x in before) and self.recut(b2, p, q) and not self.more_pieces(before, b2, (p, q)):
                        b, ds = b2, {p, q}
                act = self.around(b, ds)
                if self.rng.random() < 0.5:
                    act = self.around(b, set(np.flatnonzero(act).tolist()))
                per = 25_000
            b = self.push(b, act, per * int(act.sum()), T0)
            n += 1
            s = self.short(b)
            if self.at_stall is None and time.time() - t0 >= stall:
                self.at_stall = min(sb, s)
                if giveup is not None and self.at_stall > giveup:
                    break  # (clearly hopeless, user 2026-12-18: every try that later won was under 4 points short here)
            if s < sb - 1e-9 and self.legal(b):
                if s < sb * 0.99:
                    last = time.time()
                best, sb = b, s
        if sb <= 1e-9 and step is not None:
            DONE.value = step
        return best, sb, n


def job(x):
    """One try: hold `want` at the line from map a."""
    a, want, target, margin, stall, seed, step = x
    P = Push(a + 1, G["ch"]["seats"], target, margin, 0.0, G.get("cap", -1), G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"], refine.rule_breaks,
             G["flagged"], seed)
    P.setup_push(want, line(margin))
    b, s, n = P.hold(P.a, stall, step, GIVE_UP)
    t = P.shares(b)
    return s, b, list(want), P.compact(b), t, n, P.at_stall


def reach_job(x):
    """One try for In reach: `want` at the highest common share found from map a; scored by the In reach score."""
    a, want, target, margin, stall, seed = x
    P = Push(a + 1, G["ch"]["seats"], target, margin, 0.0, G.get("cap", -1), G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"], refine.rule_breaks,
             G["flagged"], seed)
    b, n, best = P.a, 0, None
    d = list(want)
    # rounds: push to a line, then halfway down to the lowest share the push reached (which the map already meets),
    # until a round no longer raises the In reach score
    v = np.bincount(b, P.own, P.k)[d].sum() / np.bincount(b, P.tp, P.k)[d].sum()
    goal = float(v)  # (the line if the wanted districts' votes were spread evenly)
    while True:
        P.setup_push(want, goal)
        b, s, m = P.hold(b, stall)
        n += m
        t = P.shares(b)
        sc = reach_count(t, margin)
        if best is not None and sc <= best[0]:
            break
        best = (sc, b, t, goal)
        if s <= 1e-9:
            break
        goal = (goal + float(t[d].min())) / 2
    sc, b, t, goal = best
    return sc, b, d, P.compact(b), t, n, goal


def reach(pool, w, a, target, margin, stall, say, keep):
    """The map for In reach, from the "Any" map."""
    D, V = G["ctx"].dem, G["ctx"].tp
    own, k = np.asarray(D if target == "dem" else V - D, float), G["ch"]["seats"]
    share = lambda b: np.bincount(b, own, k) / np.bincount(b, V, k)  # noqa: E731
    t = share(a)
    want, best, seed = np.flatnonzero(t > 0.5).tolist(), (reach_count(t, margin), a), 1
    say(f"In reach from {len(want)} seats: score {best[0]:.3f}, {expected_count(t, margin):.2f} expected in a better year")
    cur, wants = a, [want]
    while True:
        t0 = time.time()
        xs = [(cur, wants[j % len(wants)], target, margin, stall, 100_003 * (seed + j)) for j in range(w)]
        seed += w
        r = max(pool.map(reach_job, xs, chunksize=1), key=lambda r: r[0])
        up = r[0] > best[0] + 1e-9
        say(f"  {len(r[2])} seats, lowest at {100 * r[4][r[2]].min():.2f}% (line {100 * r[6]:.2f}%): score {r[0]:.3f}, {expected_count(r[4], margin):.2f} expected, "
            f"{int((r[4] > 0.5).sum())} won today; compactness {r[3]:.4f} ({time.time() - t0:.0f} s, {r[5]} moves){'' if up else ' -- no better'}")
        np.save(keep / f"reach_{len(r[2])}.npy", (r[1] + 1).astype(np.uint8))
        if up:
            best = (r[0], r[1])
        if (not up and len(r[2]) > len(want)) or len(r[2]) == k:
            return best[1]
        cur, t = r[1], r[4]
        out = sorted(set(range(k)) - set(r[2]), key=lambda d: -t[d])[:w]
        wants = [r[2] + [d] for d in out]


def clean_job(x):
    """The cleanup between pushes (user, 2026-12-28: on shape alone, hull_polish.py clean), keeping every seat won and past the margin."""
    a, target, margin, seconds, seed = x
    P = Burst(a + 1, G["ch"]["seats"], target, margin, 0.0, G.get("cap", -1), G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"],
              refine.rule_breaks, G["flagged"], seed)
    if P.cur is None:
        return P.compact(P.a), P.a
    P.clean(seconds)
    return P.compact(P.a), P.a


def ladder(pool, w, a, target, margins, stall, say, keep, clean=0.0, only=None, any_step=True, served=None):
    """Yields (margin, map) for "Any" and then every margin, each from the one before."""
    seed = 1
    D, V = G["ctx"].dem, G["ctx"].tp
    own, k = np.asarray(D if target == "dem" else V - D, float), G["ch"]["seats"]
    share = lambda b: np.bincount(b, own, k) / np.bincount(b, V, k)  # noqa: E731

    def tries(a, wants, m):
        nonlocal seed
        t0 = time.time()
        xs = [(a, wants[j % len(wants)], target, m, stall, 100_003 * (seed + j), seed) for j in range(w)]
        seed += w
        rs = pool.map(job, xs, chunksize=1)
        r = min(rs, key=lambda r: (r[0], -r[3]))
        a30 = [x[6] for x in rs if x[6] is not None]
        if a30:
            say(f"    ({len(r[2])} seats: short by {100 * min(a30):.2f}-{100 * max(a30):.2f} points {stall:.0f} s in; "
                f"{'won' if r[0] <= 1e-9 else 'not won'})")
        say(f"  +{200 * m:.0f}: {len(r[2])} seats, short by {100 * r[0]:.2f} points in all; compactness {r[3]:.4f} ({time.time() - t0:.0f} s, {r[5]} moves)")
        if r[0] <= 1e-9:
            np.save(keep / f"step_{200 * m:.0f}_{len(r[2])}.npy", (r[1] + 1).astype(np.uint8))
        return r

    def tidy(a, m):
        """Every seat found: the map is cleaned up in every worker and the most compact goes on."""
        nonlocal seed
        if clean <= 0:
            return a
        t0 = time.time()
        c, a = max(pool.map(clean_job, [(a, target, m, clean, 100_003 * (seed + j)) for j in range(w)], chunksize=1), key=lambda r: r[0])
        seed += w
        say(f"  cleaned up: compactness {c:.4f} ({time.time() - t0:.0f} s)")
        return a

    def add(a, want, m):
        while len(want) < k:  # push and clean up in turn, until a round adds no seat
            n = len(want)
            a, want = add1(tidy(a, m), want, m)
            if len(want) == n:
                break
        return a, want

    def add1(a, want, m):
        while len(want) < k:
            t = share(a)
            out = sorted(set(range(k)) - set(want), key=lambda d: -t[d])[:w]
            r = tries(a, [want + [d] for d in out], m)
            if r[0] > 1e-9:
                return a, want
            a, want = tidy(r[1], m), r[2]
        return a, want

    if only is not None:  # (tests) one margin from the given map: push for more seats only
        want = np.flatnonzero(share(a) > line(only)).tolist()
        say(f"start at +{200 * only:.0f}: {len(want)} seats")
        a, want = add(a, want, only)
        say(f"+{200 * only:.0f}: {len(want)} seats")
        np.save(keep / f"only_{200 * only:.0f}_{len(want)}.npy", (a + 1).astype(np.uint8))
        return
    want = np.flatnonzero(share(a) > line(0.0)).tolist()
    say(f"start: {len(want)} seats")
    if any_step:
        a, want = add(a, want, 0.0)
        yield 0.0, a
    for m in margins:
        if served is not None:  # (user, 2026-12-18) upward: from the previous map or the one served, whichever holds more
            # seats over the line (a +5 map may hold none over +10), then one seat at a time
            starts = [(np.flatnonzero(share(b) > line(m)).tolist(), b) for b in (a, served[m])]
            want, a = max(starts, key=lambda s: len(s[0]))
            say(f"  +{200 * m:.0f}: start from {'the previous map' if a is starts[0][1] else 'the served map'}, {len(want)} seats over the line")
            a, want = add(a, want, m)
            say(f"+{200 * m:.0f}: {len(want)} seats")
            yield m, a
            continue
        r = tries(a, [want], m)
        dropped = False
        while r[0] > 1e-9:
            a, want, dropped = r[1], r[2], True
            t = share(a)
            weak = sorted(want, key=lambda d: t[d])[:w]
            r = tries(a, [[d for d in want if d != x] for x in weak], m)
        a, want = tidy(r[1], m), r[2]
        if dropped:
            a, want = add(a, want, m)
        say(f"+{200 * m:.0f}: {len(want)} seats")
        yield m, a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--target", choices=("dem", "rep"), required=True)
    ap.add_argument("--stall", type=float, default=30)
    ap.add_argument("--clean", type=float, default=60, help="seconds of cleanup after every seat found, at most (0: none)")
    ap.add_argument("--up", action="store_true", help="each margin upward from the previous map or the served one (user, 2026-12-18)")
    ap.add_argument("--no-any", action="store_true", help="continue from --start with the margins only (no Any step)")
    ap.add_argument("--polish-only", nargs="+", type=Path, help="polish and climb these maps (.npy, districts from 1), one per --margins entry")
    ap.add_argument("--only", type=float, help="(tests) one margin, from --start: push for more seats only")
    ap.add_argument("--polish", type=float, default=150, help="seconds per polishing step (climb.py --seconds)")
    ap.add_argument("--margins", default="0.025,0.05,0.075,0.1")
    ap.add_argument("--county", action="store_true", help="the county-limited maps (within the chamber's split limit)")
    ap.add_argument("--reach", action="store_true", help="In reach only, from the Any map")
    ap.add_argument("--start", type=Path, help="start from the first map in this .npy (districts from 1) instead of the served one")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    t0 = time.time()
    say = lambda *s: print(f"[{x.state} {x.chamber} {x.target} {(time.time() - t0) / 60:.1f} min]", *s, flush=True)  # noqa: E731
    climb.setup(x.state, x.chamber)
    lib()
    plans = G["meta"]["plans"]
    pick = {e["margin"]: i for i, e in reversed(list(enumerate(plans))) if e["kind"] == "gerrymander" and e["target"] == x.target
            and bool(e.get("county")) == x.county and not e.get("rank") and not e.get("pp_floor")}
    if x.county:  # (user, 2026-12-18) county maps: every move within the setting's split limit
        G["cap"] = G["meta"]["county_split_cap"]
    a0 = np.ascontiguousarray(G["B"][pick[0.0]].astype(np.int32) - 1)
    if x.start:
        a0 = np.ascontiguousarray(np.atleast_2d(np.load(x.start))[0].astype(np.int32) - 1)
    w = limits.workers()
    x.out.mkdir(parents=True, exist_ok=True)
    maps, ents = [], []
    with mp.get_context("fork").Pool(w) as pool:
        steps = [(-0.05, reach(pool, w, a0, x.target, -0.05, x.stall, say, x.out))] if x.reach else \
            ladder(pool, w, a0, x.target, [float(v) for v in x.margins.split(",")], x.stall, say, x.out, x.clean, x.only,
                   not x.no_any, {m: np.ascontiguousarray(G["B"][i].astype(np.int32) - 1) for m, i in pick.items()} if x.up else None) \
            if not x.polish_only else \
            [(float(m), np.atleast_2d(np.load(f))[0].astype(np.int32) - 1) for m, f in zip(x.margins.split(","), x.polish_only)]
        for m, a in steps:
            maps.append((a + 1).astype(np.uint8))
            ents.append({**{k: v for k, v in plans[pick[m]].items() if k in ("kind", "target", "margin", "county", "pp_floor", "wins")}})
            np.save(x.out / "pushed.npy", np.stack(maps))
    if not maps:  # (--only tests: the map is saved as only_<margin>_<seats>.npy)
        say("done")
        return
    # polish and climb the levels, as climb.py does for the served maps
    G["B"], G["meta"] = np.stack(maps), {**G["meta"], "plans": ents}
    outp, oute = [], []
    with mp.get_context("fork").Pool(w) as pool:
        for i, out, msg in pool.imap_unordered(climb.one, [(i, x.polish, 7919 * i + 1) for i in range(len(maps))], chunksize=1):
            say(f"polish +{200 * ents[i]['margin']:.0f}: {msg}")
            outp += [maps[i], *out]
            oute += [ents[i]] * (1 + len(out))
    (x.out / f"optimized_{x.chamber}.json").write_text(json.dumps({**G["meta"], "plans": oute}))
    with gzip.open(x.out / f"optimized_{x.chamber}.bin.gz", "wb") as f:
        f.write(np.stack(outp).tobytes())
    say(f"done, {len(outp)} maps")


if __name__ == "__main__":
    main()
