"""Numbers for the charts on the site's Findings and Detecting pages: web/public/data/US/findings.json, from the live
U.S. House maps (2024 presidential votes). Run it again after the live maps change, then check the numbers typed in
docs/pages/*.md against it.

    .venv/bin/python pipeline/site/site_findings.py

Totals cover all 435 seats (user, 2026-12-25): the six one-district states count the same on every map. "Best" = the best map the site has, not a proven maximum.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import time

import limits  # noqa: E402,F401  (memory cap)

import numpy as np  # noqa: E402

import os  # noqa: E402
# (2026-12-20) MANDER_TRIAL=1: the trial maps, written to data/trial/US/findings.json (the trial page reads that copy)
WEB = Path(__file__).resolve().parents[2] / ("data/trial" if os.environ.get("MANDER_TRIAL") else "web/public/data")
LEVELS = ["0", "40", "60", "80"]  # compactness levels, % of the state's scale
EXAMPLES = ["TX", "FL", "NC", "CA", "IL", "TN", "PA", "MA"]  # the small charts (web/src/pages/charts.ts picks from these)


def main():
    tot = {"seats": 0, "enacted_d": 0, "random_d": 0.0, "enacted_close": 0, "random_close": 0.0, "competitive_close": 0}
    fair = {k: 0 for k in ("compact", "proportional", "symmetric", "competitive")}
    best = {}    # rule -> {"rep": seats, "dem": seats}
    margin = {}  # line -> {"rep": seats past it, "dem": ...}
    won = {t: {"own": [], "other": []} for t in ("rep", "dem")}  # winners' two-party shares in the unrestricted maps
    won_random = {"rep": [], "dem": []}
    examples, missing, states = {}, [], 0
    for f in sorted(WEB.glob("*/optimized_congress.json")):
        d, st = f.parent, f.parent.name
        m = json.loads(f.read_text())
        K = m["seats"]
        p = json.loads((d / "precincts.json").read_text())
        dem, rep = np.array(p["dem"], float), np.array(p["rep"], float)
        read = lambda g: np.frombuffer(gzip.open(d / g).read(), np.uint8).reshape(-1, p["n"])  # noqa: E731,B023

        def shares(plan):
            a, b = np.bincount(plan, dem, K + 1)[1:], np.bincount(plan, rep, K + 1)[1:]  # noqa: B023
            return a / np.maximum(a + b, 1e-9)
        close = lambda s: int(((s >= 0.45) & (s <= 0.55)).sum())  # noqa: E731
        en = json.loads((d / "enacted.json").read_text())["congress"]
        es = shares(np.array(en["district"]))
        rs = json.loads((d / "ensemble_congress_stats.json").read_text())
        r_seats = np.array(rs["dem_seats"])
        states += 1
        tot["seats"] += K
        tot["enacted_d"] += int((es > 0.5).sum())
        tot["random_d"] += float(r_seats.mean())
        tot["enacted_close"] += close(es)
        tot["random_close"] += float(np.mean(rs["competitive"]))
        first = {k: next((e for e in m["plans"] if e["kind"] == k and not e.get("rank")), None) for k in fair}
        for k, e in first.items():
            fair[k] += e["dem_seats"]
        tot["competitive_close"] += first["competitive"]["competitive"]
        plans = read("optimized_congress.bin.gz")
        for t in ("rep", "dem"):
            for county in (False, True):
                for lv, fl in zip(LEVELS, m["pp_floor_levels"]["county" if county else "off"]):
                    for mg in (0.0, 0.05, 0.1):
                        hit = [(i, e) for i, e in enumerate(m["plans"]) if e["kind"] == "gerrymander" and not e.get("rank")
                               and e["target"] == t and e["county"] == county and abs(e["margin"] - mg) < 1e-9
                               and abs(e["pp_floor"] - fl) < 1e-6]
                        if not hit:
                            missing.append(f"{st} {t} {county} {lv} {mg}")
                            continue
                        i, e = hit[0]
                        if mg == 0:
                            key = ("county " if county else "") + lv
                            best.setdefault(key, {"rep": 0, "dem": 0})[t] += e["wins"]
                        if lv == "0" and not county:
                            s = shares(plans[i])
                            s = s if t == "dem" else 1 - s
                            margin.setdefault(str(int(round(mg * 200))), {"rep": 0, "dem": 0})[t] += int((s > 0.5 + mg).sum())
                            if mg == 0:
                                won[t]["own"] += s[s > 0.5].tolist()
                                won[t]["other"] += (1 - s[s <= 0.5]).tolist()
        ens = read("ensemble_congress.bin.gz")[::20]
        for pl in ens:
            s = shares(pl)
            won_random["dem"] += s[s > 0.5].tolist()
            won_random["rep"] += (1 - s[s <= 0.5]).tolist()
        if st in EXAMPLES:
            lo, hi = int(min(r_seats.min(), (es > 0.5).sum())), int(max(r_seats.max(), (es > 0.5).sum()))
            examples[st] = {"name": p.get("name"), "seats": K, "enacted": int((es > 0.5).sum()), "plan": en["plan"],
                            "vote": round(float(dem.sum() / (dem.sum() + rep.sum())), 4), "maps": len(r_seats),
                            "counts": {str(k): int((r_seats == k).sum()) for k in range(lo, hi + 1)}}
    single = 0  # the one-district states: the same seat on every map
    for d in sorted(WEB.glob("??")):
        if d.name in ("US", "DC") or (d / "optimized_congress.json").exists():
            continue
        p = json.loads((d / "precincts.json").read_text())
        s = sum(p["dem"]) / (sum(p["dem"]) + sum(p["rep"]))
        t, top, is_close = ("dem" if s > 0.5 else "rep"), max(s, 1 - s), int(0.45 <= s <= 0.55)
        single += 1
        tot["seats"] += 1
        for k in ("enacted_d", "random_d"):
            tot[k] += int(s > 0.5)
        for k in ("enacted_close", "random_close", "competitive_close"):
            tot[k] += is_close
        for k in fair:
            fair[k] += int(s > 0.5)
        for x in best.values():
            x[t] += 1
        for mg, x in margin.items():
            x[t] += int(top > 0.5 + int(mg) / 200)
        won[t]["own"].append(top)
        won["rep" if t == "dem" else "dem"]["other"].append(top)
        won_random[t] += [top] * 50  # (as many copies as sampled random maps)
    assert tot["seats"] == 435, f"{tot['seats']} seats, {single} one-district states"
    avg = lambda v: round(100 * float(np.mean(v)), 1)  # noqa: E731
    out = {"generated": time.strftime("%Y-%m-%d"), "states": states,
           **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in tot.items()}, "fair": fair, "best": best,
           "margin": margin, "winners": {"gerrymander": {t: {w: avg(v) for w, v in x.items()} for t, x in won.items()},
                                         "random": {t: avg(v) for t, v in won_random.items()}},
           "examples": {s: examples[s] for s in EXAMPLES if s in examples}, "missing": missing}
    (WEB / "US").mkdir(exist_ok=True)
    (WEB / "US/findings.json").write_text(json.dumps(out, indent=1))
    print(f"wrote US/findings.json: {states} states, {tot['seats']} seats; {len(missing)} settings without a map")


if __name__ == "__main__":
    main()
