"""Fill up a chamber's random maps after some runs found no starting map (2026-12-15, user: Wyoming Senate, 876 of 1,000).

    MANDER_TRIAL=1 .venv/bin/python pipeline/ensembles/topup_random.py WY senate

Replacement runs with new random seeds and the chamber's own settings (same burn-in, spacing and maps per run; 10 tries
each for a starting map), four at a time and at most 16 in all, are added to the maps on file in seed order until the
count in states.py is reached. Metrics and diagnostics are recomputed for the whole set.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import gzip
import json
import multiprocessing as mp
import os
import tempfile

import numpy as np

import limits  # noqa: E402
import ensemble as en  # noqa: E402
from metrics import PlanContext, plan_metrics, relabel_like  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402


def main(code, chamber):
    st = STATES[code]
    web, want = WEB_ROOT / code, st["ensemble"]["n_plans"]
    seats, tol = st["chambers"][chamber]["seats"], st["chambers"][chamber]["pop_tolerance"]
    sp, bp = web / f"ensemble_{chamber}_stats.json", web / f"ensemble_{chamber}.bin.gz"
    s = json.loads(sp.read_text())
    plans = np.frombuffer(gzip.open(bp).read(), dtype=s["dtype"]).reshape(s["n_plans"], s["n_precincts"])
    chain = list(s["chain"])
    missing = want - len(plans)
    if missing <= 0:
        return print(f"[{code} {chamber}] already has {len(plans)} maps")
    asked = s["chains"] + s.get("chains_dropped", 0)
    per = -(-want // asked)  # maps per run, as in the first draw
    need = -(-missing // per)
    p, g = en.load_graph(web)
    assert p["n"] == s["n_precincts"], "precincts changed since the maps were drawn"
    new, tried = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        while len(new) < need and tried - len(new) < 16:  # (at most 16 runs without a starting map; 2026-12-20: CA needed 18 runs)
            # (seeds after the first draw's: seed x 1000 + 0..15)
            jobs = [(g, s["seed"] * 1000 + asked + tried + q, tried + q, per, s["burn_in"], s["thin"], seats, tol, np.dtype(s["dtype"]).type,
                     f"{chamber}/rust", en.rustrecom_binary(), tmp) for q in range(4)]
            with mp.get_context("fork").Pool(min(4, limits.workers())) as pool:
                new += [pl for _, pl in pool.map(en.chain_rust, jobs, chunksize=1) if pl is not None]
            tried += 4
    if len(new) < need:
        raise SystemExit(f"[{code} {chamber}] only {len(new)} of {need} replacement runs found a starting map in {tried} tries; nothing changed")
    k0, left = max(chain) + 1, missing
    add = []
    for k, pl in enumerate(new[:need]):
        take = min(per, left)
        add.append(pl[:take]); chain += [k0 + k] * take; left -= take
    add = np.concatenate(add)
    enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
    if enacted is not None:
        add = relabel_like(add, enacted, p["pop"], seats)
    plans = np.concatenate([plans, add.astype(s["dtype"])])
    assert len(plans) == want == len(chain)
    pop = np.asarray(p["pop"], float)
    dev = max(float(np.abs(np.bincount(a, pop, seats + 1)[1:] / (pop.sum() / seats) - 1).max()) for a in plans)
    m = plan_metrics(plans, seats, PlanContext(p, json.loads((web / "graph.json").read_text())))
    cid, dem = np.asarray(chain), np.asarray(m["dem_seats"], float)
    means = [round(float(dem[cid == k].mean()), 3) for k in sorted(set(cid.tolist()))]  # (runs whose maps were all dropped: none)
    sd = float(dem.std())
    d = {**s["diagnostics"], "chain_mean_dem_seats": means, "max_pop_deviation": round(dev, 4),
         "chain_mean_spread_in_sd": round((max(means) - min(means)) / sd, 3) if sd else 0}
    con = [en.matched_diff(plans[i], plans[i + 1], pop, seats) for i in range(want - 1) if cid[i] == cid[i + 1]]
    far = [en.matched_diff(plans[i], plans[j], pop, seats) for i, j in np.random.default_rng(0).choice(want, size=(200, 2)) if i != j]
    d.update(consecutive_matched_diff_mean=round(float(np.mean(con)), 4), consecutive_matched_diff_min=round(float(np.min(con)), 4),
             random_pair_matched_diff_mean=round(float(np.mean(far)), 4))
    s.pop("chains_dropped", None)
    s.update(n_plans=want, chains=len(means), chain=chain, diagnostics=d, replacement_chains=need)
    tmp_b, tmp_s = bp.with_name("." + bp.name + ".tmp"), sp.with_name("." + sp.name + ".tmp")
    with gzip.open(tmp_b, "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    tmp_s.write_text(json.dumps(s, separators=(",", ":")))
    os.replace(tmp_b, bp); os.replace(tmp_s, sp)
    en.restats(code, chamber, web)
    print(f"[{code} {chamber}] {len(plans)} maps: {need} replacement runs added ({tried} started); Dem seats per run {means}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])
