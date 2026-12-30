"""One quick polish of every map in a set on its own setting's score (user, 2026-12-30: even population joined the tie-breaker).

    pipeline/limited.sh .venv/bin/python pipeline/optimize/repolish.py GA house --src DIR --seconds 20 --out DIR [--limit N]

Single-precinct border moves only (hull_polish.c anneal): the whole map, then each district with its neighbors, until a round gains
nothing or --seconds are over. A map only changes if its score rises, and keeps its seats, compactness level and county limit. The
most compact and fewest-splits maps have no tie-breaker and are left alone. The result is an optimized-format folder for
`optimize.py --merge`.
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
import optimize  # noqa: E402
import refine  # noqa: E402
from metrics import pop_off, tidy_from_meta, tidy_terms  # noqa: E402

G = climb.G
SKIP = ("compact", "compact_county", "fewest_splits")
strict = climb.Burst.key


def key(self, a):
    """The polish's own key; minority maps (scored on the plan, not the shares): the minority score takes the place of 0."""
    k = strict(self, a)
    return k if k is None or not G.get("is_minority") else (k[0] + optimize.minority_value(a + 1, G["minority"], self.k),)


climb.Burst.key = key


def score_of(e):
    if e["kind"].startswith("minority"):
        return lambda s, pp, off: tidy_terms(pp, G["tidy"], 0, G["ch"]["seats"], off)
    if e["kind"].startswith("typical"):
        return None
    return climb.fair_score(e)


def one(job):
    i, seconds = job
    e, meta, t0 = G["meta"]["plans"][i], G["meta"], time.time()
    G["is_minority"] = e["kind"].startswith("minority")
    gerry = e["kind"] == "gerrymander"
    score = None if gerry else score_of(e)
    if not gerry and score is None:
        return i, None, "no score for this kind"
    county = bool(e.get("county")) or e["kind"].endswith("_county")
    P = climb.Burst(G["B"][i], G["ch"]["seats"], e["target"] if gerry else None, (e.get("margin") or 0.0) if gerry else 0.0,
                    e.get("pp_floor") or 0.0, meta["county_split_cap"] if county else -1, G["ch"]["pop_tolerance"], G["tidy"], G["data"],
                    G["xy"], refine.rule_breaks, G["flagged"], 7919 * i + 1, score)
    if P.cur is None:
        return i, None, "breaks a rule as served; left alone"
    off = lambda: pop_off(P.a + 1, G["ctx"].pop, P.k, P.tol)  # noqa: E731
    o0, c0, k0, everyone = off(), P.compact(P.a), P.cur, np.ones(P.k, np.uint8)
    while time.time() - t0 < seconds:
        before = P.cur
        for T in (1e-4, 3e-5, 1e-5):
            P.stage()
            P.take(P.anneal(P.a.copy(), everyone, 20_000 * P.k, T, 1e-6), "even")
        for d in P.rng.permutation(P.k):
            if time.time() - t0 >= seconds:
                break
            act = P.around(P.a, [int(d)])
            P.stage()
            P.take(P.anneal(P.a.copy(), act, 10_000 * int(act.sum()), 3e-5, 1e-6), "even")
        one_sum = len(P.cur) == 1 or P.margin < 0  # (else: seats past the line, seats won, tie-breaker)
        if P.cur[0] - before[0] < 1e-4 if one_sum else P.cur[:2] == before[:2] and P.cur[2] - before[2] < 1e-4:
            break
    if P.cur == k0:
        return i, None, "no gain"
    return i, (P.a + 1).astype(np.uint8), (f"deviation {o0 * P.tol:.2%} -> {off() * P.tol:.2%}, compactness {c0:.4f} -> {P.compact(P.a):.4f}, "
                                           f"score +{P.cur[0 if P.margin < 0 else -1] - k0[0 if P.margin < 0 else -1]:.4f} ({time.time() - t0:.0f} s)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=20, help="per map, at most")
    ap.add_argument("--limit", type=int, default=0, help="(tests) only this many maps, spread over the set")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    climb.setup(x.state, x.chamber)
    G["meta"] = json.loads((x.src / f"optimized_{x.chamber}.json").read_text())
    with gzip.open(x.src / f"optimized_{x.chamber}.bin.gz") as f:
        G["B"] = np.frombuffer(f.read(), np.uint8).reshape(len(G["meta"]["plans"]), -1)
    G["tidy"] = {**tidy_from_meta(G["st"]["optimize"], G["meta"], G["B"], G["ctx"]), "water": 0.0}
    G["minority"] = optimize.minority_profile(x.state, x.chamber, G["ch"]["seats"])
    todo, seen = [], set()
    for i, e in enumerate(G["meta"]["plans"]):
        # (a map in several settings: once per party, margin, level and county setting)
        k = (G["B"][i].tobytes(), e["kind"], e.get("target"), e.get("margin"), bool(e.get("county")), e.get("pp_floor"))
        if e["kind"] in SKIP or k in seen:
            continue
        seen.add(k)
        todo.append((i, x.seconds))
    if x.limit:
        todo = todo[:: max(1, len(todo) // x.limit)][:x.limit]
    t0, plans, entries = time.time(), [], []
    print(f"[{x.state} {x.chamber}] {len(todo)} maps to polish", flush=True)
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, out, msg in pool.imap_unordered(one, todo, chunksize=1):
            e = G["meta"]["plans"][i]
            print(f"[{x.state} {x.chamber}] {i} {e['kind']} {e.get('target') or ''} {e.get('margin', '')} level {e.get('pp_floor')}: {msg}", flush=True)
            if out is not None:
                plans.append(out)
                entries.append(e)
    if plans:
        x.out.mkdir(parents=True, exist_ok=True)
        (x.out / f"optimized_{x.chamber}.json").write_text(json.dumps({**G["meta"], "plans": entries}))
        with gzip.open(x.out / f"optimized_{x.chamber}.bin.gz", "wb") as f:
            f.write(np.stack(plans).tobytes())
    print(f"[{x.state} {x.chamber}] done in {(time.time() - t0) / 60:.1f} min, {len(plans)} maps changed", flush=True)


if __name__ == "__main__":
    main()
