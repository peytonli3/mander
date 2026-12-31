"""Searches for more seats, from the maps on file. Each writes an optimized-format folder for `optimize.py --merge`.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seats.py COMMAND ...

push     the unrestricted map wins seats one at a time; the +5..+20 maps follow from it
add      one more seat over even for a setting, its seats past the line kept
past     one more seat past the line at +5..+20
levels   seats at the compactness levels, from the lowest level up
"""
import argparse
import ctypes
import multiprocessing as mp
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from pipeline.optimize import climb
from pipeline.core import limits
from pipeline.optimize import refine
from pipeline.optimize.burst_polish import Burst
from pipeline.optimize.hull_polish import F64, I32, U8, compactness
from pipeline.core.maps import load_optimized, save_optimized
from pipeline.core.metrics import expected_count, reach_count

G = climb.G


# ---------------------------------------------------------------------- push

PUSH_HELP = """Seat push for gerrymanders (user, 2026-12-17): the unrestricted map pushes seats; safer and more compact maps follow from it.

    .venv/bin/python pipeline/optimize/seats.py push TX congress --target dem --out DIR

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
    level = 0.0  # a compactness level to hold while pushing (the add command)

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


def push_main():
    ap = argparse.ArgumentParser(prog="seats.py push", description=PUSH_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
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
    save_optimized(x.out, x.chamber, G["meta"], oute, outp)
    say(f"done, {len(outp)} maps")


# ----------------------------------------------------------------------- add

ADD_HELP = """One more seat over even for +5..+20 (user, 2026-12-28): the seats past the line stay, their spare votes win another.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seats.py add IA congress dem:0.05:0 --out DIR

For each setting (party:margin:counties 0/1), without a compactness level: from the party's served maps of any margin, hold as many
districts past the setting's line as the served map has and push one more district over 50%, again and again until a round fails. No
more seats past the line are looked for (user). A fourth part 1..3 (party:margin:counties:level) is a compactness level (user,
2026-12-28): the start maps are the ones served at that level, the levels beside it and without one, and the push holds the level
too (a point under it counts like a point of votes). A round is one try per worker (seats.py push's push), over the start maps in turn.
Every map that wins its seat is cleaned up on shape alone before the search goes on from it (user, 2026-12-28; hull_polish.py clean).
The maps that gained are polished and climb the compactness levels (climb.py), and all of them are written as an
optimized-format folder for `optimize.py --merge`.
"""

LIFT = 0.005  # one point of margin


def make(a, target, margin, cap, seed, level=0.0):
    P = Push(a, G["ch"]["seats"], target, margin, 0.0, cap, G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"],
             refine.rule_breaks, G["flagged"], seed)
    P.level = level
    return P


def add_job(x):
    """One try from map a (from 1): its `past` best districts past the line, the next ones over 50%, `won` in all."""
    a, target, margin, cap, past, won, stall, seed, step, shift, lift, level = x
    P = make(a, target, margin, cap, seed, level)
    if P.cur is None:
        return None
    t = P.shares(P.a)
    order = np.argsort(-t)
    if shift:  # (other tries: another of the nearest districts in place of the last one)
        i, j = won - 1, min(P.k - 1, won - 1 + shift)
        order[[i, j]] = order[[j, i]]
    goal = np.zeros(P.k)
    goal[order[:won]] = line(0.0) + lift
    goal[order[:past]] = line(margin) + min(lift, LIFT)
    P.setup_push(order[:won], goal)
    b, s, _ = P.hold(P.a, stall, step, GIVE_UP)
    t = P.shares(b)
    return s, int((t > 0.5 + margin).sum()), int((t > 0.5).sum()), P.compact(b), b + 1


def clean_seat(x):
    """A map that won its seat, cleaned up on shape alone with every seat kept (user, 2026-12-28)."""
    b, target, margin, cap, seconds, seed, level = x
    P = Burst(b, G["ch"]["seats"], target, margin, level, cap, G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"],
              refine.rule_breaks, G["flagged"], seed)
    if P.cur is not None:
        P.clean(seconds)
    return P.compact(P.a), (P.a + 1).astype(np.uint8)


def counts(b, target, margin):
    D, V, k = G["ctx"].dem, G["ctx"].tp, G["ch"]["seats"]
    t = np.bincount(b, D, k + 1)[1:] / np.bincount(b, V, k + 1)[1:]
    t = t if target == "dem" else 1 - t
    return int((t > 0.5 + margin).sum()), int((t > 0.5).sum())


def add_main():
    ap = argparse.ArgumentParser(prog="seats.py add", description=ADD_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("settings", nargs="+")
    ap.add_argument("--stall", type=float, default=30, help="seconds without progress that end a try (the push command's)")
    ap.add_argument("--clean", type=float, default=60, help="seconds of cleanup after every seat found, at most (0: none)")
    ap.add_argument("--polish", type=float, default=150, help="seconds per polishing step (climb.py's)")
    ap.add_argument("--lift", action="store_true", help="also lift the margins of settings that gain no seat")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    t0 = time.time()
    say = lambda *s: print(f"[{x.state} {(time.time() - t0) / 60:.1f} min]", *s, flush=True)  # noqa: E731
    climb.setup(x.state, x.chamber)
    lib()
    plans, B, k = G["meta"]["plans"], G["B"], G["ch"]["seats"]
    w, seed, step = limits.workers(), 1, 0
    maps, ents = [], []
    with mp.get_context("fork").Pool(w) as pool:
        def cleaned(rs, target, margin, cap, level):
            """The maps of the tries rs that won, cleaned up in every worker, the most compact first (seats before shape)."""
            nonlocal seed
            t1 = time.time()
            top = [r[4].astype(np.uint8) for r in sorted(rs, key=lambda r: r[1:4], reverse=True) if r[1:3] == max(q[1:3] for q in rs)][:4]
            if x.clean <= 0:
                return top
            xs = [(top[j % len(top)], target, margin, cap, x.clean, 100_003 * (seed + j), level) for j in range(w)]
            seed += w
            done = sorted(pool.map(clean_seat, xs, chunksize=1), key=lambda r: -r[0])
            say(f"  cleaned up: compactness {max(r[3] for r in rs):.4f} -> {done[0][0]:.4f} ({time.time() - t1:.0f} s)")
            return [b for _, b in done[:4]]

        for st in x.settings:
            target, margin, county, *lv = st.split(":")
            margin, county, lv = float(margin), county == "1", int(lv[0]) if lv else 0
            cap = G["meta"]["county_split_cap"] if county else -1
            levels = G["meta"]["pp_floor_levels"]["county" if county else "off"]
            level = levels[lv]
            at = lambda e: min(range(len(levels)), key=lambda i: abs(levels[i] - (e.get("pp_floor") or 0)))  # noqa: E731
            mine = [(i, e) for i, e in enumerate(plans) if e["kind"] == "gerrymander" and e["target"] == target and (lv or not e.get("pp_floor"))
                    and (not county or e["county_splits"] <= cap)]
            e0 = next(e for _, e in mine if e["margin"] == margin and bool(e["county"]) == county and at(e) == lv and not e.get("rank"))
            # start maps: this setting's own first, then the others', nearest level and margin first
            starts, seen = [], set()
            for i, e in sorted(mine, key=lambda q: (q[1] is not e0, bool(q[1]["county"]) != county, bool(q[1].get("rank")),
                                                    abs(q[1]["margin"] - margin) + 0.02 * abs(at(q[1]) - lv))):
                h = B[i].tobytes()
                if h not in seen:
                    seen.add(h)
                    starts.append(B[i])
            starts = starts[:8]
            past, won = first = counts(starts[0], target, margin) if lv else max(counts(b, target, margin) for b in starts)
            best = None
            while won < k:
                step += 1
                t1 = time.time()
                xs = [(starts[j % len(starts)], target, margin, cap, past, won + 1, x.stall, 100_003 * (seed + j), step, j // len(starts), 0.0, level)
                      for j in range(w)]
                seed += w
                rs = [r for r in pool.map(add_job, xs, chunksize=1) if r is not None]
                ok = [r for r in rs if r[0] <= 1e-9 and r[1] >= past and r[2] > won]
                near = 200 * min((r[0] for r in rs), default=9)
                say(f"{st} {past} past the line, {won + 1} won: " + (f"yes, by {len(ok)} tries" if ok else f"no, {near:.1f} points short in all")
                    + f" ({time.time() - t1:.0f} s)")
                if not ok:
                    break
                r = max(ok, key=lambda r: r[1:4])
                neat = cleaned(ok, target, margin, cap, level)
                past, won, best = r[1], r[2], neat[0]
                starts = neat + starts[:4]
            say(f"{st}: {first} -> {(past, won)}")
            if best is None and x.lift:
                best = next(b for b in starts if counts(b, target, margin) == (past, won))
            # margins up a point at a time (the extra seats; the ones past the line one point over it), until a round fails: a map
            # with every seat right at its limit leaves the polish nothing to move
            up = 0
            while best is not None:
                step += 1
                from_ = [best] + [b for b in starts if counts(b, target, margin) == (past, won) and b is not best][:3]
                xs = [(from_[j % len(from_)], target, margin, cap, past, won, x.stall, 100_003 * (seed + j), step, 0, (up + 1) * LIFT, level) for j in range(w)]
                seed += w
                ok = [r for r in pool.map(add_job, xs, chunksize=1) if r is not None and r[0] <= 1e-9 and r[1] >= past and r[2] >= won]
                if not ok:
                    break
                up, best = up + 1, cleaned(ok, target, margin, cap, level)[0]
            if best is not None:
                say(f"{st}: margins up {up} points")
            if best is not None:
                maps.append(best)
                ents.append({q: v for q, v in e0.items() if q in ("kind", "target", "margin", "county", "pp_floor", "wins")})
    if not maps:
        say("done, nothing gained")
        return
    x.out.mkdir(parents=True, exist_ok=True)
    np.save(x.out / "pushed.npy", np.stack(maps))
    G["B"], G["meta"] = np.stack(maps), {**G["meta"], "plans": ents}
    outp, oute = [], []
    with mp.get_context("fork").Pool(w) as pool:  # (several polishes per map: other random moves)
        n = max(1, min(4, w // len(maps)))
        for i, out, msg in pool.imap_unordered(climb.one, [(i, x.polish, 7919 * i + s + 1) for s in range(n) for i in range(len(maps))], chunksize=1):
            say(f"polish {ents[i]['target']} +{200 * ents[i]['margin']:.0f}{' counties' if ents[i]['county'] else ''}: {msg}")
            outp += [maps[i], *out]
            oute += [ents[i]] * (1 + len(out))
    # (the merge reads the proportional map's settings from the first folder, which is the served one)
    save_optimized(x.out, x.chamber, G["meta"], oute, outp)
    say(f"done, {len(outp)} maps")


# ---------------------------------------------------------------------- past

PAST_HELP = """One more seat past the margin at +5..+20 (user, 2026-12-28), from the party's most even maps, with the cleanup built in.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seats.py past PA --out DIR [--party rep] [--margins 0.05,0.1] [--starts FOLDER ...]

For each party and margin (no compactness level or county limit): from the served In reach and Any margin maps and the maps with the
most seats past the line, one more seat is pushed past it (seats.py push's push). Every map that wins it is cleaned up on shape alone
(hull_polish.py clean) and the search goes on from the cleanest, until --misses rounds in a row fail. The maps found are cleaned,
polished on the site's formula and climb the compactness levels (climb.py), as an optimized-format folder for `optimize.py --merge`.
"""

def past_main():
    ap = argparse.ArgumentParser(prog="seats.py past", description=PAST_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("--party", default="rep,dem")
    ap.add_argument("--margins", default="0.025,0.05,0.075,0.1")
    ap.add_argument("--starts", type=Path, nargs="+", default=[], help="more start maps (optimized-format folders)")
    ap.add_argument("--stall", type=float, default=45)
    ap.add_argument("--misses", type=int, default=3)
    ap.add_argument("--clean", type=float, default=120, help="seconds of cleanup after every seat found, at most")
    ap.add_argument("--polish", type=float, default=150)
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    t0 = time.time()
    say = lambda s: print(f"[{x.state} {(time.time() - t0) / 60:.1f} min] {s}", flush=True)  # noqa: E731
    climb.setup(x.state, "congress")
    lib()
    plans, B, k, w = list(G["meta"]["plans"]), G["B"], G["ch"]["seats"], limits.workers()
    for f in x.starts:
        q, more = load_optimized(f, "congress")
        plans += [{**e, "rank": 1} for e in q["plans"]]
        B = np.concatenate([B, more])
    maps, ents, seed, step = [], [], 1, 0
    with mp.get_context("fork").Pool(w) as pool:
        for m in map(float, x.margins.split(",")):
            for t in x.party.split(","):
                mine = [(i, e) for i, e in enumerate(plans) if e["kind"] == "gerrymander" and e["target"] == t and not e.get("county") and not e.get("pp_floor")]
                e0 = next(e for _, e in mine if e["margin"] == m and not e.get("rank"))
                even = [B[i] for i, e in mine if e["margin"] <= 0 and not e.get("rank")][:2]
                best_ = sorted((B[i] for i, _ in mine), key=lambda b: counts(b, t, m), reverse=True)[:3]
                own = B[next(i for i, e in mine if e is e0)]
                starts = list({b.tobytes(): b for b in (own, *even, *best_)}.values())
                past, won = first = max(counts(b, t, m) for b in starts)
                best, miss = None, 0
                most = min(k, int(G["meta"]["vote_bound"][t][str(m)] + 1e-9))  # (the most seats the state's votes allow)
                while past < most and miss < x.misses:
                    step += 1
                    t1 = time.time()
                    xs = [(starts[j % len(starts)], t, m, -1, past + 1, past + 1, x.stall, 100_003 * (seed + j), step, j // len(starts), 0.0, 0.0)
                          for j in range(2 * w)]
                    seed += 2 * w
                    rs = [r for r in pool.map(add_job, xs, chunksize=1) if r is not None]
                    ok = [r for r in rs if r[0] <= 1e-9 and r[1] > past]
                    say(f"{t} +{200 * m:.0f} {past + 1} past: " + (f"yes, {len(ok)} tries" if ok else f"no, {200 * min((r[0] for r in rs), default=9):.1f} points short in all")
                        + f" ({time.time() - t1:.0f} s)")
                    if not ok:
                        miss += 1
                        starts = [q[4].astype(np.uint8) for q in sorted(rs, key=lambda r: r[0])[:3]] + starts[:3]  # (on from the nearest)
                        continue
                    miss, t1 = 0, time.time()
                    top = sorted(ok, key=lambda r: r[1:4], reverse=True)
                    top = [r for r in top if r[1:3] == top[0][1:3]][:4]
                    past, won = top[0][1:3]
                    done = sorted(pool.map(clean_seat, [(top[j % len(top)][4].astype(np.uint8), t, m, -1, x.clean, 100_003 * (seed + j), 0.0) for j in range(w)], chunksize=1),
                                  key=lambda r: -r[0])
                    seed += w
                    say(f"  cleaned up: compactness {top[0][3]:.4f} -> {done[0][0]:.4f} ({time.time() - t1:.0f} s)")
                    best = done[0][1]
                    starts = [b for _, b in done[:3]] + starts[:3]
                say(f"{t} +{200 * m:.0f}: {first} -> {(past, won)}")
                if best is not None:
                    maps.append(best)
                    ents.append({q: v for q, v in e0.items() if q in ("kind", "target", "margin", "county", "pp_floor", "wins")})
    if not maps:
        say("done, nothing gained")
        return
    x.out.mkdir(parents=True, exist_ok=True)
    meta, outp, oute = G["meta"], list(maps), list(ents)
    G["B"], G["meta"] = np.stack(maps), {**meta, "plans": ents}
    with mp.get_context("fork").Pool(w) as pool:
        n = max(1, min(4, w // len(maps)))
        for i, out, msg in pool.imap_unordered(climb.one, [(i, x.polish, 7919 * i + s + 1) for s in range(n) for i in range(len(maps))], chunksize=1):
            say(f"polish {ents[i]['target']} +{200 * ents[i]['margin']:.0f}: {msg}")
            outp += out
            oute += [ents[i]] * len(out)
    save_optimized(x.out, "congress", meta, oute, outp)
    say(f"done, {len(outp)} maps")


# -------------------------------------------------------------------- levels

LEVELS_HELP = """Seats at the compactness levels (user, 2026-12-28): each +5..+20 setting from its lowest level up.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seats.py levels KS congress --out DIR [--only dem:0.05:0 ...]

No level can beat the one below it, so a level is searched only when its best map has fewer seats past the line, or fewer won,
than the best map one level down (none when that map already meets the level, or another one with as many seats does). The search is
seats.py add's push with the level held: one more seat past the line at a time, then one more won, up to the level below. What gains is
polished at its level and joins the start maps of the levels above. Output: an optimized-format folder for `optimize.py --merge`.
"""

EPS = 1e-9


def levels_main():
    ap = argparse.ArgumentParser(prog="seats.py levels", description=LEVELS_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--only", nargs="+", help="these settings (party:margin:counties 0/1)")
    ap.add_argument("--stall", type=float, default=30, help="seconds without progress that end a try (the push command's)")
    ap.add_argument("--polish", type=float, default=60, help="seconds per polishing step")
    ap.add_argument("--list", action="store_true", help="only list the levels that would be searched now")
    ap.add_argument("--out", type=Path)
    x = ap.parse_args()
    t0 = time.time()
    say = lambda *s: print(f"[{x.state} {(time.time() - t0) / 60:.1f} min]", *s, flush=True)  # noqa: E731
    climb.setup(x.state, x.chamber)
    lib()
    ctx, meta, k, w = G["ctx"], G["meta"], G["ch"]["seats"], limits.workers()
    county = np.asarray(ctx.county)

    def splits(b):
        c = np.zeros((k + 1, ctx.n_counties), bool)
        c[b, county] = True
        return int(np.maximum(c.sum(0) - 1, 0).sum())

    ea, eb, ln = np.asarray(ctx.ea), np.asarray(ctx.eb), np.asarray(ctx.elen, float)
    area, outer = np.asarray(ctx.area, float), np.asarray(ctx.outer, float)

    def pp(b):
        cut = b[ea] != b[eb]
        per = np.bincount(b, outer, k + 1) + np.bincount(b[ea[cut]], ln[cut], k + 1) + np.bincount(b[eb[cut]], ln[cut], k + 1)
        return float(compactness((4 * np.pi * np.bincount(b, area, k + 1) / np.maximum(per, 1e-9) ** 2)[1:]))

    pool_maps, seen = [], set()  # (map, compactness, county splits)

    def keep(b):
        b = np.asarray(b, np.uint8)
        h = b.tobytes()
        if h not in seen:
            seen.add(h)
            pool_maps.append((b, pp(b), splits(b)))
        return b

    for b in G["B"]:
        keep(b)
    outp, oute, seed, step = [], [], 1, 0
    todo = [tuple(s.split(":")) for s in x.only] if x.only else \
        [(t, str(m), c) for c in "01" for t in ("dem", "rep") for m in (0.025, 0.05, 0.075, 0.1)]
    for target, margin, cty in todo:
        margin, cty = float(margin), cty == "1"
        cap = meta["county_split_cap"] if cty else -1
        levels = meta["pp_floor_levels"]["county" if cty else "off"]
        name = f"{target} +{200 * margin:.0f}{' counties' if cty else ''}"

        def best(level):
            q = [(counts(b, target, margin), c, i) for i, (b, c, s) in enumerate(pool_maps) if c + EPS >= level and (cap < 0 or s <= cap)]
            return max(q) if q else None

        below = best(levels[0])
        for lv in (1, 2, 3):
            level, cur = levels[lv], best(levels[lv])
            if cur is None:
                say(f"{name} level {lv}: no map to start from")
                break
            if cur[0] >= below[0]:
                below = cur
                continue
            if x.list:
                say(f"{name} level {lv}: {cur[0]}, one level down {below[0]}")
                below = cur
                continue
            aim, (past, won), first = below[0], cur[0], cur[0]
            stop = set()
            while True:
                if past < aim[0] and "past" not in stop:
                    kind, want = "past", (past + 1, past + 1)
                elif won < k and (past < aim[0] or won < aim[1]) and "won" not in stop:
                    kind, want = "won", (past, won + 1)
                    # (with fewer past the line than below, no more than the most won there with as many past it)
                    top = max((c[1] for b, q, s in pool_maps if q + EPS >= levels[lv - 1] and (cap < 0 or s <= cap)
                               for c in [counts(b, target, margin)] if c[0] >= past), default=0)
                    if want[1] > top:
                        break
                else:
                    break
                # start maps: the best at this level, then the ones nearest under it with more seats, then others at the level
                near = [(b, c, counts(b, target, margin)) for b, c, s in pool_maps if cap < 0 or s <= cap]
                a1 = sorted((q for q in near if q[1] + EPS >= level), key=lambda q: (q[2], q[1]), reverse=True)[:4]
                a2 = sorted((q for q in near if q[1] + EPS < level and q[2][0] >= want[0] and q[2][1] >= want[1]), key=lambda q: -q[1])[:4]
                starts = [q[0] for pair in zip(a1 + [None] * 4, a2 + [None] * 4) for q in pair if q is not None]
                step, t1 = step + 1, time.time()
                xs = [(starts[j % len(starts)], target, margin, cap, want[0], want[1], x.stall, 100_003 * (seed + j), step, j // len(starts), 0.0, level)
                      for j in range(w)]
                seed += w
                with mp.get_context("fork").Pool(w) as pool:
                    rs = [r for r in pool.map(add_job, xs, chunksize=1) if r is not None]
                ok = [r for r in rs if r[0] <= 1e-9 and r[1] >= want[0] and r[2] >= want[1] and (r[1], r[2]) > (past, won)]
                say(f"{name} level {lv}: {want[0]} past the line, {want[1]} won: "
                    + (f"yes, by {len(ok)} tries" if ok else f"no, {200 * min((r[0] for r in rs), default=9):.1f} points short in all") + f" ({time.time() - t1:.0f} s)")
                if not ok:
                    stop.add(kind)
                    continue
                for r in ok:
                    keep(r[4].astype(np.uint8))
                past, won = best(level)[0]
            if (past, won) > first:  # polish it at the level: the more compact it gets, the fewer levels above are left
                b = pool_maps[best(level)[2]][0]
                e = {"kind": "gerrymander", "target": target, "margin": margin, "county": cty, "pp_floor": level, "wins": past}
                old = G["B"], G["meta"]
                G["B"], G["meta"] = np.stack([b]), {**meta, "plans": [e]}
                n = max(1, min(4, w))
                with mp.get_context("fork").Pool(n) as pool:
                    rs = pool.map(climb.one, [(0, x.polish, 7919 * seed + s) for s in range(n)], chunksize=1)
                G["B"], G["meta"] = old
                new = [b] + [keep(p) for _, out, _ in rs for p in out]
                outp += new
                oute += [e] * len(new)
            now = best(level)
            say(f"{name} level {lv}: {first} -> {now[0]} (one level down {aim}), compactness {now[1]:.4f} (level {level:.4f})")
            below = now
            if outp:
                save_optimized(x.out, x.chamber, meta, oute, outp)
    say(f"done, {len(outp)} maps")


COMMANDS = {"push": push_main, "add": add_main, "past": past_main, "levels": levels_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv.pop(1)]()
