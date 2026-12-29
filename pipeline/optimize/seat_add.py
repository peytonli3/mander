"""One more seat over even for +5..+20 (user, 2026-12-28): the seats past the line stay, their spare votes win another.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seat_add.py IA congress dem:0.05:0 --out DIR

For each setting (party:margin:counties 0/1), without a compactness level: from the party's served maps of any margin, hold as many
districts past the setting's line as the served map has and push one more district over 50%, again and again until a round fails. No
more seats past the line are looked for (user). A fourth part 1..3 (party:margin:counties:level) is a compactness level (user,
2026-12-28): the start maps are the ones served at that level, the levels beside it and without one, and the push holds the level
too (a point under it counts like a point of votes). A round is one try per worker (seat_push.py's push), over the start maps in turn.
Every map that wins its seat is cleaned up on shape alone before the search goes on from it (user, 2026-12-28; hull_polish.py clean).
The maps that gained are polished and climb the compactness levels (climb.py), and all of them are written as an
optimized-format folder for `optimize.py --merge`.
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
import refine  # noqa: E402
from burst_polish import Burst  # noqa: E402
from seat_push import GIVE_UP, Push, lib, line  # noqa: E402

G = climb.G
LIFT = 0.005  # one point of margin


def make(a, target, margin, cap, seed, level=0.0):
    P = Push(a, G["ch"]["seats"], target, margin, 0.0, cap, G["ch"]["pop_tolerance"], G["tidy"], G["data"], G["xy"],
             refine.rule_breaks, G["flagged"], seed)
    P.level = level
    return P


def job(x):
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


def clean(x):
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("settings", nargs="+")
    ap.add_argument("--stall", type=float, default=30, help="seconds without progress that end a try (seat_push.py's)")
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
            done = sorted(pool.map(clean, xs, chunksize=1), key=lambda r: -r[0])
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
                rs = [r for r in pool.map(job, xs, chunksize=1) if r is not None]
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
                ok = [r for r in pool.map(job, xs, chunksize=1) if r is not None and r[0] <= 1e-9 and r[1] >= past and r[2] >= won]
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
        for i, out, msg in pool.imap_unordered(climb_one, [(i, x.polish, 7919 * i + s + 1) for s in range(n) for i in range(len(maps))], chunksize=1):
            say(f"polish {ents[i]['target']} +{200 * ents[i]['margin']:.0f}{' counties' if ents[i]['county'] else ''}: {msg}")
            outp += [maps[i], *out]
            oute += [ents[i]] * (1 + len(out))
    # (the merge reads the proportional map's settings from the first folder, which is the served one)
    (x.out / f"optimized_{x.chamber}.json").write_text(json.dumps({**G["meta"], "plans": oute}))
    with gzip.open(x.out / f"optimized_{x.chamber}.bin.gz", "wb") as f:
        f.write(np.stack(outp).tobytes())
    say(f"done, {len(outp)} maps")


def climb_one(j):
    return climb.one(j)


if __name__ == "__main__":
    main()
