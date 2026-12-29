"""One more seat past the margin at +5..+20 (user, 2026-12-28), from the party's most even maps, with the cleanup built in.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/seat_past.py PA --out DIR [--party rep] [--margins 0.05,0.1] [--starts FOLDER ...]

For each party and margin (no compactness level or county limit): from the served In reach and Any margin maps and the maps with the
most seats past the line, one more seat is pushed past it (seat_push.py's push). Every map that wins it is cleaned up on shape alone
(hull_polish.py clean) and the search goes on from the cleanest, until --misses rounds in a row fail. The maps found are cleaned,
polished on the site's formula and climb the compactness levels (climb.py), as an optimized-format folder for `optimize.py --merge`.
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
from seat_add import clean, counts, job  # noqa: E402
from seat_push import lib  # noqa: E402

G = climb.G


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
        q = json.loads((f / "optimized_congress.json").read_text())["plans"]
        plans += [{**e, "rank": 1} for e in q]
        with gzip.open(f / "optimized_congress.bin.gz") as h:
            B = np.concatenate([B, np.frombuffer(h.read(), np.uint8).reshape(len(q), -1)])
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
                    rs = [r for r in pool.map(job, xs, chunksize=1) if r is not None]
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
                    done = sorted(pool.map(clean, [(top[j % len(top)][4].astype(np.uint8), t, m, -1, x.clean, 100_003 * (seed + j), 0.0) for j in range(w)], chunksize=1),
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
    (x.out / "optimized_congress.json").write_text(json.dumps({**meta, "plans": oute}))
    with gzip.open(x.out / "optimized_congress.bin.gz", "wb") as f:
        f.write(np.stack(outp).tobytes())
    say(f"done, {len(outp)} maps")


if __name__ == "__main__":
    main()
