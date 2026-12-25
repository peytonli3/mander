"""Add maps as near-optimal alternatives without replacing the maps served (user, 2026-12-19: "more alternatives are almost
never bad"; the safer maps from the quick safety polish go in this way).

    MANDER_TRIAL=1 .venv/bin/python pipeline/optimize/add_alternatives.py CA congress --new DIR [--also KIND,TARGET,MARGIN,COUNTY,FLOOR ...]

DIR is an optimized-format folder (e.g. climb.py --quick output). Each of its maps is added as the next alternative of the
setting its entry names, and of every other setting whose ranking it would win or place in (a scratch pick of the served maps
plus DIR tells which), unless it already is that setting's map or one of its alternatives, or breaks the setting's rules
there. The page details (seats, compactness, splits) come from the scratch pick; "differs" is measured against the setting's
best map. --also: further settings for every map (e.g. gerrymander,rep,0.0,0,0.0).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import gzip
import json
import os
import subprocess
import tempfile

import numpy as np

from metrics import plan_difference  # noqa: E402
from paths import WEB_ROOT  # noqa: E402

K = lambda e: (e["kind"], e.get("target"), e.get("margin"), bool(e.get("county")), e.get("pp_floor"))  # noqa: E731


def load(d, ch, n):
    m = json.loads((Path(d) / f"optimized_{ch}.json").read_text())
    with gzip.open(Path(d) / f"optimized_{ch}.bin.gz") as f:
        return m, np.frombuffer(f.read(), np.uint8).reshape(len(m["plans"]), n).copy()


ALT = {}


def prune(a, web, served, S, pop, seats):
    """Each setting keeps its map and, in rank order, the alternatives clearly different from all kept before (at most max)."""
    keep, groups = [], {}
    for i, e in enumerate(served["plans"]):
        groups.setdefault(K(e), []).append(i)
    for k, ids in groups.items():
        ids = sorted(ids, key=lambda i: served["plans"][i].get("rank", 0))
        kept = [ids[0]]
        for i in ids[1:]:
            if len(kept) <= ALT["max"] and all(plan_difference(S[j], S[i], pop, seats) >= ALT["min_difference"] for j in kept):
                kept.append(i)
        for r, i in enumerate(kept):
            if r:
                served["plans"][i]["rank"] = r
        keep += kept
    keep.sort()
    dropped = len(served["plans"]) - len(keep)
    served["plans"] = [served["plans"][i] for i in keep]
    (web / f"optimized_{a.chamber}.json").write_text(json.dumps(served))
    with gzip.open(web / f"optimized_{a.chamber}.bin.gz", "wb") as f:
        f.write(S[keep].astype(np.uint8).tobytes())
    print(f"[{a.state} {a.chamber}] {dropped} alternatives dropped (too close to the map or another alternative)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--new", type=Path)
    ap.add_argument("--also", nargs="*", default=[])
    ap.add_argument("--any-difference", action="store_true", help="(by hand, user's choice) add even if close to the others")
    ap.add_argument("--only", nargs="*", default=None, help="only these settings (KIND,TARGET,MARGIN,COUNTY,FLOOR)")
    ap.add_argument("--prune", action="store_true", help="only drop alternatives that break the rule (no --new needed)")
    a = ap.parse_args()
    global ALT
    from states import STATES
    ALT = STATES[a.state]["optimize"].get("alternatives", {"max": 1, "min_difference": 1.0})
    web = WEB_ROOT / a.state
    p = json.loads((web / "precincts.json").read_text())
    n, pop = p["n"], np.asarray(p["pop"], float)
    served, S = load(web, a.chamber, n)
    if a.prune:
        return prune(a, web, served, S, pop, served["seats"])
    new, N = load(a.new, a.chamber, n)
    seats = served["seats"]
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[2] / "data") as tmp:
        r = subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).with_name("optimize.py")), a.state, a.chamber,
                            "--merge", str(web), str(a.new), "--out", tmp], capture_output=True, text=True,
                           env={**os.environ, "MANDER_WORKERS": "1"})
        if r.returncode:
            raise SystemExit(f"scratch pick failed: {r.stderr[-500:]}")
        pick, P = load(tmp, a.chamber, n)
    also = []
    for x in a.also:
        kd, tg, mg, ct, fl = x.split(",")
        also.append((kd, tg, float(mg), bool(int(ct)), float(fl)))
    best = {K(e): i for i, e in enumerate(served["plans"]) if not e.get("rank")}
    only = None if a.only is None else {(x.split(",")[0], x.split(",")[1], float(x.split(",")[2]), bool(int(x.split(",")[3])),
                                         float(x.split(",")[4])) for x in a.only}
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    E = np.array([x[:2] for x in json.loads((web / "graph.json").read_text())])
    pf = web / "piece_land_edges.json"
    blocked = set(json.loads(pf.read_text())) if pf.exists() else set()
    usable = np.array([k not in blocked for k in range(len(E))])

    def valid(plan, e):
        """In one piece per district without the links no district may rely on, at its compactness level."""
        s = (plan[E[:, 0]] == plan[E[:, 1]]) & usable
        whole = connected_components(coo_matrix((np.ones(s.sum()), (E[s, 0], E[s, 1])), shape=(n, n)))[0] == int(plan.max())
        return whole and e.get("pp_mean", 0) + 1e-9 >= (e.get("pp_floor") or 0)
    added = 0
    for j, (e, plan) in enumerate(zip(new["plans"], N)):
        # the settings it could join: its own, the ones the scratch pick placed it in, and --also
        details = {K(x): x for x, q in zip(pick["plans"], P) if (q == plan).all()}
        if not details:  # (the pick kept it nowhere: its own entry, if it has the page's details and still meets the rules)
            if "pp_mean" not in e or not valid(plan, e):
                print(f"map {j}: not kept by the scratch pick and no usable entry of its own; skipped")
                continue
            details = {K(e): e}
        some = next(iter(details.values()))
        for k in dict.fromkeys([K(e), *details, *also]):
            if k not in best or (only is not None and k not in only):
                continue
            same = [i for i, x in enumerate(served["plans"]) if K(x) == k]
            # (user, 2026-12-19) the pick's own rule for alternatives: clearly different from the map and every alternative
            # (at least min_difference of residents in another district), at most `max` of them
            if any((S[i] == plan).all() for i in same) or (not a.any_difference and (len(same) > ALT["max"] or any(
                    plan_difference(S[i], plan, pop, seats) < ALT["min_difference"] for i in same))):
                continue
            x = {kk: v for kk, v in (details.get(k) or some).items() if kk not in ("rank", "differs", "author", "based_on")}
            x.update(kind=k[0], target=k[1], margin=k[2], county=k[3], pp_floor=k[4])
            x["rank"] = max(served["plans"][i].get("rank", 0) for i in same) + 1
            x["differs"] = round(plan_difference(S[best[k]], plan, pop, seats), 3)
            served["plans"].append(x)
            S = np.vstack([S, plan[None]])
            added += 1
            print(f"map {j}: alternative {x['rank']} of {k} ({x.get('wins')} seats, compactness {x.get('pp_mean', 0):.4f})")
    if added:
        (web / f"optimized_{a.chamber}.json").write_text(json.dumps(served))
        with gzip.open(web / f"optimized_{a.chamber}.bin.gz", "wb") as f:
            f.write(S.astype(np.uint8).tobytes())
    print(f"[{a.state} {a.chamber}] {added} alternatives added")


if __name__ == "__main__":
    main()
