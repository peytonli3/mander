"""Search again the settings that lost their map when a limit moved (user, 2026-12-24).

A compactness level is relative to the most compact map known and the county limit to the fewest splits known, so a better
map of either kind can push another setting's map out. optimize.py lists those settings in data/build/<STATE>/
lost_<chamber>.json (record_lost). This rescues them (user, 2026-12-24): for each, the best map ever served for it is nudged back
under the limits, by one short search from that map (MANDER_FAIR_NEAR=only), then polished. A setting that never had a better
map is skipped. Only a setting still worse than its best random map gets the full search. Old maps stay pooled, so a setting
never gets worse. Each setting listed is handled once.

    MANDER_TRIAL=1 pipeline/limited.sh .venv/bin/python pipeline/optimize/search_lost.py            (everything listed)
    ... search_lost.py NV:assembly:competitive_county UT:house:power-rep-0,power-rep-1      (these; 1 = counties mostly whole)
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import os
import subprocess
import tempfile
import time
from collections import defaultdict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
import numpy as np  # noqa: E402

import optimize as O  # noqa: E402


def run(*args, log, env=None):
    with open(log, "a") as f:
        return subprocess.run([sys.executable, "-W", "ignore", *map(str, args)], cwd=ROOT, stdout=f, stderr=f,
                              env={**os.environ, **(env or {})}).returncode == 0


def standing(code, chamber):
    """{setting: (score of the map shown, best ever served, best random map)}; settings: a fair kind, or (party, county) for
    the power gerrymanders (the map shown: at no compactness level)."""
    import power
    d = O.WEB_ROOT / code
    m, p = json.loads((d / f"optimized_{chamber}.json").read_text()), json.loads((d / "precincts.json").read_text())
    ctx, k, n = O.PlanContext(p, json.loads((d / "graph.json").read_text())), m["seats"], p["n"]
    read = lambda f, t: np.frombuffer(gzip.open(d / f).read(), dtype=t).reshape(-1, n).astype(np.int64)  # noqa: E731
    shown = read(f"optimized_{chamber}.bin.gz", m["dtype"])
    ens = read(f"ensemble_{chamber}.bin.gz", json.loads((d / f"ensemble_{chamber}_stats.json").read_text()).get("dtype", "uint8"))
    ever = [x for x in O.load_archive(code, chamber, n) if x.min() >= 1 and x.max() == k]
    sh = lambda x: np.bincount(x, ctx.dem, k + 1)[1:] / np.maximum(np.bincount(x, ctx.tp, k + 1)[1:], 1e-9)  # noqa: E731
    s_ever, s_ens = [sh(x) for x in ever], [sh(x) for x in ens]
    ch, pc = O.STATES[code]["chambers"][chamber], O.STATES[code]["optimize"]["proportional"]
    profs, sw, out = O.profile_targets(code, chamber, k, ctx), ctx.dem.sum() / ctx.tp.sum(), {}
    for e, x in zip(m["plans"], shown):
        if e.get("rank"):
            continue
        if e["kind"] in O.FAIR_KINDS and not e["kind"].startswith("minority"):
            t = O.fair_target(e["kind"], profs)
            key, f = e["kind"], (lambda s, kd=e["kind"], t=t: O.fair_value(kd, s, sw, pc, t))
        elif e["kind"] == "power" and not e["pp_floor"]:
            key, f = (e["target"], bool(e["county"])), (lambda s, t=e["target"]: power.seat_units(s, t, ch["supermajority"], pc["swing_range"]))
        else:
            continue
        out[key] = (f(sh(x)), max(map(f, s_ever), default=-1e18), max(map(f, s_ens)))
    return out


def search(code, chamber, kinds, powers):
    d, t0 = O.WEB_ROOT / code, time.time()
    log = O.WEB_ROOT / "_logs" / f"lost_{code}_{chamber}.log"
    log.parent.mkdir(exist_ok=True)
    opt, ok = HERE / "optimize.py", True
    bak = ROOT / "data/backup/lost" / code
    bak.mkdir(parents=True, exist_ok=True)
    for ext in ("json", "bin.gz"):
        (bak / f"optimized_{chamber}.{ext}").write_bytes((d / f"optimized_{chamber}.{ext}").read_bytes())
    at = standing(code, chamber)
    # (nothing to rescue: no better map was ever served; the minority kinds have their own search)
    skip = {x for x in kinds if x in at and at[x][1] <= at[x][0] + 1e-6 and at[x][0] >= at[x][2]}
    kinds = kinds - skip
    full_k, full_p = set(), set()
    if kinds:
        k = ",".join(sorted(kinds))
        ok &= run(opt, code, chamber, "--reuse-base", "--only-base", log=log, env={"MANDER_FAIR_ONLY": k, "MANDER_FAIR_NEAR": "only"})
        after = standing(code, chamber)
        full_k = {x for x in kinds if x in after and after[x][0] < after[x][2]}
        if full_k:  # (still worse than a random map: the full search)
            ok &= run(opt, code, chamber, "--reuse-base", "--only-base", log=log,
                      env={"MANDER_FAIR_ONLY": ",".join(sorted(full_k)), "MANDER_FAIR_NEAR": "1"})
        with tempfile.TemporaryDirectory(dir=log.parent) as tmp:
            for name, how in (("p", ["--seconds", 90, "--all-ranks", "--tidy-only"]), ("e", ["--equalize"])):
                ok &= run(HERE / "refine.py", code, chamber, *how, "--kinds", k, "--out", f"{tmp}/{name}", log=log) and \
                    run(opt, code, chamber, "--merge", d, f"{tmp}/{name}", "--out", d, log=log)
    def power_runs(which, near):
        by_party, good = defaultdict(set), True
        for target, county in which:
            by_party[target].add(str(int(county)))
        for target, modes in by_party.items():
            good &= run(opt, code, chamber, "--power-only", "--targets", target, "--county-modes", ",".join(sorted(modes)), log=log,
                        env={"MANDER_FAIR_NEAR": near})
        return good

    if powers:
        ok &= power_runs(powers, "only")
        after = standing(code, chamber)
        full_p = {x for x in powers if x in after and after[x][0] < after[x][2]}
        ok &= power_runs(full_p, "1")
    print(f"{time.strftime('%m-%d %H:%M')} {code}:{chamber} {'done' if ok else 'FAILED, see ' + log.name} "
          f"({len(kinds)} fair, {len(powers)} power settings rescued, {len(skip)} had nothing to rescue, "
          f"{len(full_k) + len(full_p)} searched in full; {(time.time() - t0) / 60:.0f} min)", flush=True)


def main():
    jobs = []
    for a in sys.argv[1:]:
        code, chamber, what = a.split(":")
        ks = what.split(",")
        jobs.append((code, chamber, {k for k in ks if k in O.FAIR_KINDS},
                     {(k.split("-")[1], k.split("-")[2] == "1") for k in ks if k.startswith("power-")}, None))
    if not sys.argv[1:]:
        for f in sorted(O.BUILD_ROOT.glob("[A-Z][A-Z]/lost_*.json")):
            st = [x["setting"] for x in json.loads(f.read_text())]
            jobs.append((f.parent.name, f.stem.split("_", 1)[1], {s[0] for s in st if s[0] != "power"},
                         {(s[1], s[2]) for s in st if s[0] == "power"}, f))
    for code, chamber, kinds, powers, f in jobs:
        if f is not None:
            f.unlink()  # (listed anew only if a limit moves again)
        if kinds or powers:
            search(code, chamber, kinds, powers)


if __name__ == "__main__":
    main()
