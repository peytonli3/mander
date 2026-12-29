"""Seats at the compactness levels (user, 2026-12-28): each +5..+20 setting from its lowest level up.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seat_levels.py KS congress --out DIR [--only dem:0.05:0 ...]

No level can beat the one below it, so a level is searched only when its best map has fewer seats past the line, or fewer won,
than the best map one level down (none when that map already meets the level, or another one with as many seats does). The search is
seat_add.py's push with the level held: one more seat past the line at a time, then one more won, up to the level below. What gains is
polished at its level and joins the start maps of the levels above. Output: an optimized-format folder for `optimize.py --merge`.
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

import climb  # noqa: E402
import limits  # noqa: E402
from seat_add import counts, job  # noqa: E402
from seat_push import lib  # noqa: E402

G = climb.G
EPS = 1e-9


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--only", nargs="+", help="these settings (party:margin:counties 0/1)")
    ap.add_argument("--stall", type=float, default=30, help="seconds without progress that end a try (seat_push.py's)")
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

    from hull_polish import compactness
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
                    rs = [r for r in pool.map(job, xs, chunksize=1) if r is not None]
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
                x.out.mkdir(parents=True, exist_ok=True)
                (x.out / f"optimized_{x.chamber}.json").write_text(json.dumps({**meta, "plans": oute}))
                with gzip.open(x.out / f"optimized_{x.chamber}.bin.gz", "wb") as f:
                    f.write(np.stack(outp).tobytes())
    say(f"done, {len(outp)} maps")


if __name__ == "__main__":
    main()
