"""Shape first, then the formula (user, 2026-12-28): messy served U.S. House gerrymanders cleaned as in the web optimizer.

    pipeline/limited.sh .venv/bin/python pipeline/optimize/clean_first.py AL --since data/backup/before-ranking-20261228 --out DIR

Every served gerrymander that wins more seats, or more past the margin, than the same setting's map in --since is polished on
compactness alone (hull_polish.py, every seat won and every one past the margin kept) until it stalls, then on the site's full formula.
--lift dem:0.05 ... (user, 2026-12-28; no compactness level or county limit): only these settings' maps, with their votes to spare raised first:
every seat won by the margin is pushed a point of margin higher at a time (the other party's districts packed tighter) until a round
fails, so that the cleanup has room; the maps of every step are cleaned.
Both results are written as an optimized-format folder for `optimize.py --merge`, whose ranking decides whether they replace the map.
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
from seat_add import LIFT, counts, make  # noqa: E402
from seat_push import GIVE_UP, line  # noqa: E402

G = climb.G


def one(job):
    i, seconds, seed = job
    e, meta = G["todo"][i], G["meta"]
    a, out, path = e["map"], [], []
    cap = meta["county_split_cap"] if e.get("county") else -1
    for tidy in ({**G["tidy"], "safety": 0.0}, G["tidy"]):
        P = climb.Burst(a, G["ch"]["seats"], e["target"], e["margin"], e.get("pp_floor") or 0.0, cap, G["ch"]["pop_tolerance"], tidy,
                        G["data"], G["xy"], refine.rule_breaks, G["flagged"], seed)
        if P.cur is None:
            return i, out, "breaks a rule; left alone"
        if not path:
            path.append(f"{P.compact(P.a):.4f}")
        P.run(seconds, until_stall=True)
        a = (P.a + 1).astype(np.uint8)
        out.append(a)
        path.append(f"{P.compact(P.a):.4f}")
    return i, out, " -> ".join(path)


def raise_one(x):
    """Every seat past the line now held `up` points of margin past it (the other seats won stay won)."""
    a, target, margin, up, stall, seed, step = x
    P = make(a, target, margin, -1, seed)
    if P.cur is None:
        return None
    t = P.shares(P.a)
    order = np.argsort(-t)
    past, won = int((t > 0.5 + margin).sum()), int((t > 0.5).sum())
    goal = np.zeros(P.k)
    goal[order[:won]] = line(0.0)
    goal[order[:past]] = line(margin) + up * LIFT
    P.setup_push(order[:won], goal)
    b, s, _ = P.hold(P.a, stall, step, GIVE_UP)
    t = P.shares(b)
    return s, int((t > 0.5 + margin).sum()), int((t > 0.5).sum()), P.compact(b), (b + 1).astype(np.uint8)


ROUND = [0]  # (each round's own number, never 0: seat_push.py's others-stop signal)


def raised(pool, w, e, a, say):
    c0, best, out, up, seed = counts(a, e["target"], e["margin"]), [a], [], 0, 1
    while True:
        ROUND[0] += 1
        xs = [(best[j % len(best)], e["target"], e["margin"], up + 1, 45, 100_003 * (seed + j), ROUND[0]) for j in range(2 * w)]
        seed += 2 * w
        ok = [r for r in pool.map(raise_one, xs, chunksize=1) if r is not None and r[0] <= 1e-9 and r[1:3] >= c0]
        if not ok:
            break
        up += 1
        best = [r[4] for r in sorted(ok, key=lambda r: -r[3])[:4]]
        out.append(best[0])
    say(f"{e['target']} +{200 * e['margin']:.0f}: seats raised {up} points past the line")
    return out[-6:] + (best[1:3] if out else [])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("--since", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=120, help="per stage, at most")
    ap.add_argument("--tries", type=int, default=4, help="per map")
    ap.add_argument("--lift", nargs="+", default=[], metavar="PARTY:MARGIN")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    climb.setup(x.state, "congress")
    n, t0 = G["B"].shape[1], time.time()
    was = json.loads((x.since / x.state / "optimized_congress.json").read_text())
    with gzip.open(x.since / x.state / "optimized_congress.bin.gz") as f:
        old = np.frombuffer(f.read(), np.uint8).reshape(len(was["plans"]), n)

    def table(meta, B):
        t = {}
        for e, a in zip(meta["plans"], B):
            if e["kind"] == "gerrymander" and not e.get("rank"):
                lv = meta["pp_floor_levels"]["county" if e["county"] else "off"]
                t[e["target"], e["margin"], bool(e["county"]), min(range(len(lv)), key=lambda j: abs(lv[j] - (e.get("pp_floor") or 0)))] = (e, a)
        return t
    before, todo, seen = table(was, old), [], set()
    for k, (e, a) in table(G["meta"], G["B"]).items():
        if k in before:
            c0, c1 = counts(before[k][1], *k[:2]), counts(a, *k[:2])
            if not (c1[0] > c0[0] or c1[1] > c0[1]):
                continue
        if x.lift and (k[2] or k[3] or f"{k[0]}:{k[1]:g}" not in x.lift):
            continue
        # (without a level first: a map serving several levels is polished once per party, margin and county setting)
        same = (a.tobytes(), *k[:3])
        if same not in seen:
            seen.add(same)
            todo.append({**{q: v for q, v in e.items() if q in ("kind", "target", "margin", "county", "pp_floor", "wins")}, "map": a})
    if not todo:
        print(f"[{x.state}] nothing to clean", flush=True)
        return
    if x.lift:
        with mp.get_context("fork").Pool(limits.workers()) as pool:
            say = lambda m: print(f"[{x.state} {(time.time() - t0) / 60:.1f} min] {m}", flush=True)  # noqa: E731
            todo = [{**e, "map": b} for e in todo for b in raised(pool, limits.workers(), e, e["map"], say)]
        if not todo:
            return
    G["todo"] = todo
    outp, oute = [], []
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, out, msg in pool.imap_unordered(one, [(i, x.seconds, 7919 * i + s + 1) for s in range(x.tries) for i in range(len(todo))], chunksize=1):
            e = {q: v for q, v in todo[i].items() if q != "map"}
            print(f"[{x.state} {(time.time() - t0) / 60:.1f} min] {e['target']} +{200 * e['margin']:.0f}{' counties' if e['county'] else ''}"
                  f"{' level' if e.get('pp_floor') else ''}: {msg}", flush=True)
            outp += out
            oute += [e] * len(out)
    if outp:
        x.out.mkdir(parents=True, exist_ok=True)
        (x.out / "optimized_congress.json").write_text(json.dumps({**G["meta"], "plans": oute}))
        with gzip.open(x.out / "optimized_congress.bin.gz", "wb") as f:
            f.write(np.stack(outp).tobytes())
    print(f"[{x.state}] cleaned {len(todo)} maps", flush=True)


if __name__ == "__main__":
    main()
