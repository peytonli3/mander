"""Seat push for gerrymanders (user, 2026-12-17): the unrestricted map pushes seats; safer and more compact maps follow from it.

    .venv/bin/python pipeline/seat_push.py TX congress --target dem --stall 60 --out DIR

 1. "Any", no limits: from the served map, try to win one more seat, again and again, until a try stalls.
 2. +5: from that map, first keep every seat: pack the given-up districts tighter and lift the weakest winners. Only when that
    stalls (--stall seconds without progress) is a weak seat given up, and the rest tried again, until all are over the
    margin. Then try to win a seat back. +10 starts from the +5 map, and so on.
 3. Each of those maps is polished and climbs the compactness levels (climb.py's steps).
The result is an optimized-format folder for `optimize.py --merge`.

Every step runs in MANDER_WORKERS tries side by side (other random moves; when a seat is given up or added, another one of
the weakest, or nearest, seats each) and goes on with the best.
"""
import argparse
import ctypes
import gzip
import json
import multiprocessing as mp
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import climb  # noqa: E402
import limits  # noqa: E402
import refine  # noqa: E402
from burst_polish import Burst  # noqa: E402
from hull_polish import F64, I32, U8  # noqa: E402
from metrics import expected_count  # noqa: E402

G = climb.G
_lib = None


def lib():
    global _lib
    if _lib is None:
        here = Path(__file__).parent
        srcs = [here / "seat_push.c", here / "hull_polish.c"]
        out = here.parent / "data" / "seat_push.so"
        if not out.exists() or out.stat().st_mtime < max(s.stat().st_mtime for s in srcs):
            tmp = out.with_suffix(f".{time.time_ns()}.so")
            subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-o", str(tmp), str(srcs[0]), "-lm"], check=True)
            tmp.replace(out)
        _lib = ctypes.CDLL(str(out))
        i, d, l, u = ctypes.c_int32, ctypes.c_double, ctypes.c_int64, ctypes.c_uint64
        _lib.push.restype = d
        _lib.push.argtypes = [i, i, I32, I32, F64, I32, I32, I32, I32, F64, F64, F64, F64, F64, I32, i, d, d, F64, U8, d, d, d, U8, I32,
                              l, d, d, u]
    return _lib


def line(margin):
    """The share a seat needs to count: for "Any" just over 50%; else where its win chance in the seat score is 99%."""
    if margin == 0:
        return 0.5 + 2e-5
    x = 0.5 + margin
    while expected_count(np.array([x]), margin) < 0.99:
        x += 1e-4
    return x


class Push(Burst):
    """Burst's data and redraws, with the push as the repair."""

    def setup_push(self, want, thr):
        self.want = np.zeros(self.k, np.uint8)
        self.want[list(want)] = 1
        self.goal = thr
        self.thr = np.where(self.want > 0, thr, 0.0)

    def shares(self, a):
        return np.bincount(a, self.own, self.k) / np.bincount(a, self.tp, self.k)

    def short(self, a):
        """Share points the wanted districts are short of the line, summed."""
        return float(np.clip(self.goal - self.shares(a), 0, None)[self.want > 0].sum())

    def push(self, a, act, steps, T0):
        self.seed += 1
        lib().push(self.n, self.k, self.nx, self.nadj, self.nlen, self.lx, self.ladj, self.jx, self.jadj, self.pop, self.own, self.tp,
                   self.area, self.outer, self.county, self.nc, self.lo, self.hi, np.ascontiguousarray(self.thr, dtype=np.float64),
                   self.want, 2.0, 1.0, self.tidy["pp_mean"], np.ascontiguousarray(act, dtype=np.uint8), a, int(steps), T0, 3e-6, self.seed)
        return a

    def legal(self, b):
        P = np.bincount(b, self.pop, self.k)
        return P.min() >= self.lo and P.max() <= self.hi and self.rules(b + 1) <= self.base_rules

    def hold(self, a, stall):
        """Push until every wanted district is over the line, or `stall` seconds bring no progress."""
        best, sb = a, self.short(a)
        last, n = time.time(), 0
        while sb > 1e-9 and time.time() - last < stall:
            r = self.rng.random()
            b = best.copy()
            T0 = 10 ** self.rng.uniform(-3.5, -1.7)
            if r < 0.35:  # the whole map
                act, per = np.ones(self.k, np.uint8), 40_000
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
                per = 100_000
            b = self.push(b, act, per * int(act.sum()), T0)
            n += 1
            s = self.short(b)
            if s < sb - 1e-9 and self.legal(b):
                if s < sb * 0.99:
                    last = time.time()
                best, sb = b, s
        return best, sb, n


def job(x):
    """One try: hold `want` at the line from map a."""
    a, want, target, margin, stall, seed = x
    P = Push(a + 1, G["ch"]["seats"], target, margin, 0.0, -1, G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"], refine.rule_breaks,
             G["flagged"], seed)
    P.setup_push(want, line(margin))
    b, s, n = P.hold(P.a, stall)
    t = P.shares(b)
    return s, b, list(want), P.compact(b), t, n


def ladder(pool, w, a, target, margins, stall, say):
    """Yields (margin, map) for "Any" and then every margin, each from the one before."""
    seed = 1
    D, V = G["ctx"].dem, G["ctx"].tp
    own, k = np.asarray(D if target == "dem" else V - D, float), G["ch"]["seats"]
    share = lambda b: np.bincount(b, own, k) / np.bincount(b, V, k)  # noqa: E731

    def tries(a, wants, m):
        nonlocal seed
        t0 = time.time()
        xs = [(a, wants[j % len(wants)], target, m, stall, 100_003 * (seed + j)) for j in range(w)]
        seed += w
        r = min(pool.map(job, xs, chunksize=1), key=lambda r: (r[0], -r[3]))
        say(f"  +{200 * m:.0f}: {len(r[2])} seats, short by {100 * r[0]:.2f} points in all; compactness {r[3]:.4f} ({time.time() - t0:.0f} s, {r[5]} moves)")
        return r

    def add(a, want, m):
        while len(want) < k:
            t = share(a)
            out = sorted(set(range(k)) - set(want), key=lambda d: -t[d])[:w]
            r = tries(a, [want + [d] for d in out], m)
            if r[0] > 1e-9:
                return a, want
            a, want = r[1], r[2]
        return a, want

    want = np.flatnonzero(share(a) > line(0.0)).tolist()
    say(f"start: {len(want)} seats")
    a, want = add(a, want, 0.0)
    yield 0.0, a
    for m in margins:
        r = tries(a, [want], m)
        dropped = False
        while r[0] > 1e-9:
            a, want, dropped = r[1], r[2], True
            t = share(a)
            weak = sorted(want, key=lambda d: t[d])[:w]
            r = tries(a, [[d for d in want if d != x] for x in weak], m)
        a, want = r[1], r[2]
        if dropped:
            a, want = add(a, want, m)
        say(f"+{200 * m:.0f}: {len(want)} seats")
        yield m, a


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--target", choices=("dem", "rep"), required=True)
    ap.add_argument("--stall", type=float, default=60)
    ap.add_argument("--polish", type=float, default=60, help="seconds per polishing step (climb.py --seconds)")
    ap.add_argument("--margins", default="0.025,0.05,0.075,0.1")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    t0 = time.time()
    say = lambda *s: print(f"[{x.state} {x.chamber} {x.target} {(time.time() - t0) / 60:.1f} min]", *s, flush=True)  # noqa: E731
    climb.setup(x.state, x.chamber)
    lib()
    plans = G["meta"]["plans"]
    pick = {e["margin"]: i for i, e in reversed(list(enumerate(plans))) if e["kind"] == "gerrymander" and e["target"] == x.target
            and not e.get("county") and not e.get("rank") and not e.get("pp_floor")}
    a0 = np.ascontiguousarray(G["B"][pick[0.0]].astype(np.int32) - 1)
    w = limits.workers()
    x.out.mkdir(parents=True, exist_ok=True)
    maps, ents = [], []
    with mp.get_context("fork").Pool(w) as pool:
        for m, a in ladder(pool, w, a0, x.target, [float(v) for v in x.margins.split(",")], x.stall, say):
            maps.append((a + 1).astype(np.uint8))
            ents.append({**{k: v for k, v in plans[pick[m]].items() if k in ("kind", "target", "margin", "county", "pp_floor", "wins")}})
            np.save(x.out / "pushed.npy", np.stack(maps))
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
