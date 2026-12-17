"""hull_polish.Polish plus two ways out of a stall (user, 2026-12-17: "yes" to both):

 - Redraws: two neighboring districts (sometimes a chain of three, pair by pair) are drawn from scratch (recut.c), then
   repaired and smoothed with their neighbors like any other candidate.
 - Long bursts: once nothing more helps step by step, a walk of `length` steps. Each step is a redraw or a candidate
   applied and repaired; a less compact map is accepted too, less often the worse it is. The best map met is kept, and the
   next burst starts from it. (Like the search's 10-step bursts, on finished maps; 10 steps did best in tests, 2026-12-17.)
"""
import ctypes
import math
import subprocess
import time
from pathlib import Path

import numpy as np

from hull_polish import F64, I32, Polish

_rc = None


def rlib():
    global _rc
    if _rc is None:
        src = Path(__file__).with_name("recut.c")
        out = Path(__file__).resolve().parents[1] / "data" / "recut.so"
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            tmp = out.with_suffix(f".{time.time_ns()}.so")
            subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-o", str(tmp), str(src), "-lm"], check=True)
            tmp.replace(out)
        _rc = ctypes.CDLL(str(out))
        i, d, u = ctypes.c_int32, ctypes.c_double, ctypes.c_uint64
        _rc.recut.argtypes = [i, I32, I32, F64, I32, I32, F64, F64, F64, F64, F64, F64, I32, d, d, d, d, d, I32, i, i, i, u]
    return _rc


class Burst(Polish):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.rng = np.random.default_rng(self.seed + 5)
        self.repair = 200_000  # proposals per district after a redraw
        land = [set(x) for x in self.land]
        self.jw = np.array([0.0 if v in land[u] else 5.0 for u in range(self.n) for v in self.jadj[self.jx[u]:self.jx[u + 1]]])
        self.stats = {"redraw": [0, 0], "bursts": 0, "burst gains": 0}

    def pairs(self, a):
        cut = a[self.src] != a[self.nadj]
        s = np.unique(np.sort(np.c_[a[self.src[cut]], a[self.nadj[cut]]], axis=1), axis=0)
        return [tuple(int(x) for x in r) for r in s]

    def recut(self, b, p, q, tries=40):
        self.seed += 1
        return rlib().recut(self.n, self.jx, self.jadj, self.jw, self.nx, self.nadj, self.nlen, self.pop, self.own, self.tp, self.area,
                            self.outer, self.county, self.lo, self.hi, float(self.thr[p]), float(self.thr[q]),
                            1.0 if self.cap >= 0 else 0.0, b, p, q, tries, self.seed)

    def around(self, b, ds):
        act = np.zeros(self.k, np.uint8)
        act[list(ds)] = 1
        cut = b[self.src] != b[self.nadj]
        pa, pb = b[self.src[cut]], b[self.nadj[cut]]
        for d in ds:
            act[np.unique(pb[pa == d])] = 1
        return act

    def more_pieces(self, before, b, ds):
        """The two together have more parts over land than before (parts of a district joined only across water)."""
        now = [self.pieces(b, d) for d in ds]
        return any(x[1] != 1 for x in now) or sum(x[0] for x in now) > sum(x[0] for x in before)

    def redraw(self, a, three=False):
        """A copy of a with a random pair (or chain of three) redrawn and repaired; None if it can't be."""
        P = self.pairs(a)
        p, q = P[self.rng.integers(len(P))]
        b, ds = a.copy(), {p, q}
        before = [self.pieces(a, d) for d in (p, q)]
        if any(x[1] != 1 for x in before) or not self.recut(b, p, q) or self.more_pieces(before, b, (p, q)):
            return None
        if three:
            near = [x if y in ds else y for x, y in self.pairs(b) if (x in ds) != (y in ds)]
            if near:
                r = int(self.rng.choice(near))
                s = [d for d in ds if tuple(sorted((d, r))) in set(self.pairs(b))]
                if s:
                    s, b2 = int(self.rng.choice(s)), b.copy()
                    before = [self.pieces(b, d) for d in (s, r)]
                    if all(x[1] == 1 for x in before) and self.recut(b2, s, r) and not self.more_pieces(before, b2, (s, r)):
                        b = b2
                        ds.add(r)
        act = self.around(b, ds)
        return self.anneal(b, act, self.repair * int(act.sum()), 3e-4, 3e-6)

    def valid(self, b):
        return self.ok(b) and self.rules(b + 1) <= self.base_rules

    def redraws(self, seconds, misses):
        """Redraws from the current map until `misses` in a row gain nothing."""
        end, miss = time.time() + seconds, 0
        while time.time() < end and miss < misses:
            b = self.redraw(self.a, three=self.rng.random() < 0.3)
            self.stats["redraw"][0] += 1
            if b is not None and self.take(b, "redraw"):
                self.stats["redraw"][1] += 1
                miss = 0
            else:
                miss += 1

    def escape(self, seconds):
        """Out of a stall: redraws until 30 in a row gain nothing, then 10-step bursts until 3 in a row gain nothing."""
        end, miss = time.time() + seconds, 0
        self.redraws(seconds, 30)
        while time.time() < end and miss < 3:
            miss = 0 if self.burst(10, end, 0.005) else miss + 1

    def burst(self, length, end, T=0.01):
        """One long burst; T: how much worse a step may be (share of the compactness) to be accepted 1 time in e."""
        x, cx = self.a, self.compact(self.a)
        c0, best, cb = cx, None, cx
        self.stats["bursts"] += 1
        for s in range(length):
            if time.time() > end:
                break
            b = self.redraw(x, three=self.rng.random() < 0.3)
            if b is None or not self.valid(b):
                continue
            c = self.compact(b)
            if c >= cx or self.rng.random() < math.exp((c - cx) / (T * c0)):
                x, cx = b, c
                if c > cb:
                    b2 = self.anneal(b.copy(), np.ones(self.k, np.uint8), 20_000 * self.k, 1e-4, 3e-6)
                    if self.valid(b2) and self.compact(b2) > c:
                        x, cx = b2, self.compact(b2)
                    best, cb = x, cx
        if best is not None and self.take(best, "burst"):
            self.stats["burst gains"] += 1
            return True
        return False
