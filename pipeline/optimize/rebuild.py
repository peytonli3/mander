"""Keeping the saved optimized maps when precincts or limits change (user, 2026-12-24: port and nudge them, no full search).

    pipeline/limited.sh .venv/bin/python pipeline/optimize/rebuild.py COMMAND ...

port      carry every saved map of a rebuilt state onto its new units
nudge     bring maps that fall just under a moved compactness level back over it
repolish  one quick polish of every map in a set
lost      search again only the settings that lost their map
"""
import argparse
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

from pipeline.optimize import climb
from pipeline.sources import elections
from pipeline.core import limits
from pipeline.optimize import optimize
from pipeline.optimize import power
from pipeline.optimize import refine
from pipeline.core.maps import load_optimized, load_random, save_optimized
from pipeline.core.metrics import pop_off, tidy_from_meta, tidy_terms
from pipeline.core.paths import WEB_ROOT
from pipeline.core.states import STATES

G = climb.G
strict = climb.Burst.key
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


# ---------------------------------------------------------------------- port

PORT_HELP = """Carry every saved optimized map of a rebuilt state onto its new units (user, 2026-12-24: always, before any search).

    python pipeline/optimize/rebuild.py port STATE OLD_FOLDER [--keep-current]

Each new unit takes the district holding most of its residents (Census blocks: OLD_FOLDER/blocks.csv.gz -> old unit, block
points -> new unit). Maps are kept as they are; one that breaks (a district in pieces, or out of the population limit) gets the
fewest moves that mend it (optimize.repair_plan), or is left out and listed. The settings are then re-picked among the ported
maps (and with --keep-current the maps on file); no searches. Lists every setting with fewer seats than on the old units.
"""

def best_seats(meta):
    """{setting: seats}; the setting's compactness level by its place on the scale (the level itself can move)."""
    out = {}
    for e in meta["plans"]:
        if e["kind"] not in ("gerrymander", "power") or e.get("rank") or e.get("wins") is None:
            continue
        lv = meta["pp_floor_levels"]["county" if e["county"] else "off"]
        out[(e["kind"], e["target"], e.get("margin"), bool(e["county"]), lv.index(e["pp_floor"]) if e["pp_floor"] in lv else -1)] = e["wins"]
    return out


def port(code, old, keep):
    old, web = Path(old), WEB_ROOT / code
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    bf = web / "piece_land_edges.json"
    skip = set(json.loads(bf.read_text())) if bf.exists() else set()
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for k, (a, b, _) in enumerate(edges) if k not in skip)
    pop = np.array(p["pop"], float)
    b = elections.block_units(code)
    unit = pd.read_csv(old / "blocks.csv.gz", dtype={"GEOID20": str}).set_index("GEOID20").unit
    b["old"] = b.GEOID20.map(unit)
    b = b.dropna(subset=["old"])
    bn, bo, bp = b.pid.to_numpy(), b.old.astype(int).to_numpy(), b["pop"].to_numpy(float) + 1e-6
    for ch in STATES[code]["chambers"]:
        f = old / f"optimized_{ch}.json"
        if not f.exists():
            continue
        meta, P = load_optimized(old, ch)
        k, tol = meta["seats"], STATES[code]["chambers"][ch]["pop_tolerance"]
        done, plans, entries, count = {}, [], [], {"as is": 0, "mended": 0, "left out": 0}
        for e, a in zip(meta["plans"], P):
            key = a.tobytes()
            if key not in done:
                v = np.zeros((p["n"], k + 1))
                np.add.at(v, (bn, a[bo]), bp)
                q = v[:, 1:].argmax(1) + 1
                for u in np.flatnonzero(v.sum(1) == 0):  # (a unit without blocks: with its neighbors)
                    near = [q[w] for w in g[u] if v[w].sum() > 0]
                    q[u] = max(set(near), key=near.count) if near else q[u]
                how = "as is"
                D = np.bincount(q, pop, k + 1)[1:]
                if abs(D / D.mean() - 1).max() > tol or any(not nx.is_connected(g.subgraph(np.flatnonzero(q == d).tolist())) for d in range(1, k + 1)):
                    try:
                        q, how = np.asarray(optimize.repair_plan(q, g, k, tol, seed=1, label=f"{code} {ch}")), "mended"
                    except (SystemExit, Exception):  # noqa: B014
                        q, how = None, "left out"
                count[how] += 1
                done[key] = q
            if done[key] is not None:
                plans.append(done[key].astype(P.dtype))
                entries.append(e)
        print(f"{code} {ch}: {len(done)} different maps ported: {count}", flush=True)
        tmp = Path(tempfile.mkdtemp(prefix="mander-port-"))
        save_optimized(tmp, ch, {**meta, "n_precincts": p["n"]}, entries, plans)
        cur = web / f"optimized_{ch}.json"
        optimize.merge(code, ch, ([web] if keep and cur.exists() else []) + [tmp], web)
        shutil.rmtree(tmp)
        A, Z = best_seats(meta), best_seats(json.loads(cur.read_text()))
        lost = {s: (A[s], Z.get(s)) for s in A if Z.get(s, 0) < A[s] - 0.05}
        print(f"{code} {ch}: {len(A)} settings, fewer seats than on the old units: {len(lost)}", *(f"\n   {s}: {x} -> {y}" for s, (x, y) in lost.items()), flush=True)


def port_main():
    if len(sys.argv) < 3:
        raise SystemExit(PORT_HELP)
    port(sys.argv[1], sys.argv[2], "--keep-current" in sys.argv)


# --------------------------------------------------------------------- nudge

NUDGE_HELP = """Maps that fall just under a compactness level when the levels move (user, 2026-12-24 and 2026-12-28: nudge them back, never search anew).

    pipeline/limited.sh .venv/bin/python pipeline/optimize/rebuild.py nudge GA house --new data/staging/ranking/GA --out DIR [--list]

--new: a folder with the re-picked set, whose levels are the new ones. Every served map of a setting with a level that is less compact
than the new level is polished (climb.py's step) toward the new level first, then on its own score without going back under it. The result is an
optimized-format folder for `optimize.py --merge`.
"""

def base_key(self, a):
    """The polish's own nudge_key; minority maps (climb.py has no score for them): optimize.py's minority score, then compactness."""
    k = strict(self, a)
    if k is None or self.score is not minority_score:
        return k
    return (optimize.minority_value(a + 1, G["minority"], self.k), self.compact(a))


def minority_score(share, pp, off):
    return 0.0


def nudge_key(self, a):
    """A map under the level counts below every map that reaches it, by compactness alone (None only if another rule is broken)."""
    k = base_key(self, a)
    if k is not None:
        return (1.0, *k)
    level, self.floor = self.floor, 0.0
    try:
        k = strict(self, a)
    finally:
        self.floor = level
    return None if k is None else (0.0, self.compact(a))


def nudge_main():
    ap = argparse.ArgumentParser(prog="rebuild.py nudge", description=NUDGE_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=60, help="per polishing step")
    ap.add_argument("--kinds", default="", help="only these kinds (comma-separated)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", type=Path)
    x = ap.parse_args()
    fair = climb.fair_score
    climb.fair_score = lambda e: minority_score if e["kind"].startswith("minority") else fair(e)
    climb.Burst.key = nudge_key
    climb.setup(x.state, x.chamber)
    G["minority"] = optimize.minority_profile(x.state, x.chamber, G["ch"]["seats"])
    old = G["meta"]["pp_floor_levels"]
    new = json.loads((x.new / f"optimized_{x.chamber}.json").read_text())["pp_floor_levels"]
    todo, need, seen = [], [], set()
    for i, e in enumerate(G["meta"]["plans"]):
        if e.get("rank") or not e.get("pp_floor") or e["kind"] not in ("power", "gerrymander", "competitive", "competitive_county", "symmetric",
                                                                      "symmetric_county", "proportional", "proportional_county", "minority", "minority_county"):
            continue
        if x.kinds and e["kind"] not in x.kinds.split(","):
            continue
        c = "county" if e.get("county") or e["kind"].endswith("_county") else "off"
        lv = min(range(len(old[c])), key=lambda j: abs(old[c][j] - e["pp_floor"]))
        level = new[c][lv] if abs(old[c][lv] - e["pp_floor"]) < 1e-6 else e["pp_floor"] + new[c][1] - old[c][1]  # (a fair kind's own level moves alike)
        if e["pp_mean"] + 1e-9 >= level:
            continue
        k = (G["B"][i].tobytes(), e["kind"], e.get("target"), e.get("margin"), bool(e.get("county")))
        print(f"[{x.state} {x.chamber}] {e['kind']} {e.get('target') or ''} {e.get('margin') or ''} {c} level {lv}: {e['pp_mean']:.4f} under {level:.4f}", flush=True)
        if k not in seen:
            seen.add(k)
            todo.append((i, {**e, "pp_floor": level}))
            need.append(level)
    if x.list or not todo:
        return
    G["B"], G["meta"] = np.stack([G["B"][i] for i, _ in todo]), {**G["meta"], "plans": [e for _, e in todo]}
    outp, oute = [], []
    w = limits.workers()
    n = max(1, min(3, w // len(todo)))
    with mp.get_context("fork").Pool(w) as pool:
        for i, out, msg in pool.imap_unordered(climb.one, [(i, x.seconds, 7919 * i + s + 1) for s in range(n) for i in range(len(todo))], chunksize=1):
            e = todo[i][1]
            print(f"[{x.state} {x.chamber}] {e['kind']} {e.get('target') or ''} to reach {need[i]:.4f}: {msg}", flush=True)
            outp += out
            oute += [e] * len(out)
    if outp:
        save_optimized(x.out, x.chamber, G["meta"], oute, outp)


# ------------------------------------------------------------------ repolish

REPOLISH_HELP = """One quick polish of every map in a set on its own setting's score (user, 2026-12-30: even population joined the tie-breaker).

    pipeline/limited.sh .venv/bin/python pipeline/optimize/rebuild.py repolish GA house --src DIR --seconds 20 --out DIR [--limit N]

Single-precinct border moves only (hull_polish.c anneal): the whole map, then each district with its neighbors, until a round gains
nothing or --seconds are over. A map only changes if its score rises, and keeps its seats, compactness level and county limit. The
most compact and fewest-splits maps have no tie-breaker and are left alone. --heavy adds larger moves and redrawn districts. The result is an optimized-format folder for
`optimize.py --merge`.
"""

SKIP = ("compact", "compact_county", "fewest_splits")


def repolish_key(self, a):
    """The polish's own key; minority maps (scored on the plan, not the shares): the minority score takes the place of 0."""
    k = strict(self, a)
    return k if k is None or not G.get("is_minority") else (k[0] + optimize.minority_value(a + 1, G["minority"], self.k),)


def score_of(e):
    if e["kind"].startswith("minority"):
        return lambda s, pp, off: tidy_terms(pp, G["tidy"], 0, G["ch"]["seats"], off)
    if e["kind"].startswith("typical"):
        return None
    return climb.fair_score(e)


def repolish_one(job):
    i, seconds = job
    e, meta, t0 = G["meta"]["plans"][i], G["meta"], time.time()
    G["is_minority"] = e["kind"].startswith("minority")
    gerry = e["kind"] == "gerrymander"
    score = None if gerry else score_of(e)
    if not gerry and score is None:
        return i, None, "no score for this kind"
    county = bool(e.get("county")) or e["kind"].endswith("_county")

    def start(a, seed):
        return climb.Burst(a, G["ch"]["seats"], e["target"] if gerry else None, (e.get("margin") or 0.0) if gerry else 0.0,
                           e.get("pp_floor") or 0.0, meta["county_split_cap"] if county else -1, G["ch"]["pop_tolerance"], G["tidy"],
                           G["data"], G["xy"], refine.rule_breaks, G["flagged"], 7919 * i + seed, score)
    P = start(G["B"][i], 1)
    if P.cur is None:
        return i, None, "breaks a rule as served; left alone"
    off = lambda: pop_off(P.a + 1, G["ctx"].pop, P.k, P.tol)  # noqa: E731
    o0, c0, k0, everyone = off(), P.compact(P.a), P.cur, np.ones(P.k, np.uint8)
    if G["heavy"]:  # (user, 2026-12-31: akin to the site's Heavy)
        P.run(seconds, until_stall=True)
        P.stage()
        P.escape(seconds)
        if gerry:  # also from the map cleaned up on shape alone, every seat kept; the better one stays
            Q = start(G["B"][i], 2)
            Q.clean(seconds)
            Q = start((Q.a + 1).astype(np.uint8), 3)
            if Q.cur is not None:
                Q.run(seconds / 2, until_stall=True)
                P = Q if Q.cur > P.cur and Q.rules(Q.a + 1) <= P.base_rules else P
    while not G["heavy"] and time.time() - t0 < seconds:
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


def repolish_main():
    ap = argparse.ArgumentParser(prog="rebuild.py repolish", description=REPOLISH_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("chamber")
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--seconds", type=float, default=20, help="per map, at most")
    ap.add_argument("--heavy", action="store_true", help="akin to the site's Heavy: larger moves and redrawn districts too, --seconds for each step")
    ap.add_argument("--limit", type=int, default=0, help="(tests) only this many maps, spread over the set")
    ap.add_argument("--out", type=Path, required=True)
    x = ap.parse_args()
    climb.Burst.key = repolish_key
    G["heavy"] = x.heavy
    climb.setup(x.state, x.chamber)
    G["meta"], G["B"] = load_optimized(x.src, x.chamber)
    G["tidy"] = {**tidy_from_meta(G["st"]["optimize"], G["meta"], G["B"], G["ctx"]), "water": 0.0}
    G["minority"] = optimize.minority_profile(x.state, x.chamber, G["ch"]["seats"])
    todo, seen = [], {}
    for i, e in enumerate(G["meta"]["plans"]):
        # (a map in several settings: once per party, margin, level and county setting)
        k = (G["B"][i].tobytes(), e["kind"], e.get("target"), e.get("margin"), bool(e.get("county")), e.get("pp_floor"))
        if x.heavy:  # (the maps shown first only, each once: at the highest level it serves, so what it gains counts at every one)
            if e.get("rank"):
                continue
            k = k[:-1]
            if k in seen and e["kind"] not in SKIP:
                j = seen[k]
                if (e.get("pp_floor") or 0) > (G["meta"]["plans"][todo[j][0]].get("pp_floor") or 0):
                    todo[j] = (i, x.seconds)
                continue
        if e["kind"] in SKIP or k in seen:
            continue
        seen[k] = len(todo)
        todo.append((i, x.seconds))
    if x.limit:
        todo = todo[:: max(1, len(todo) // x.limit)][:x.limit]
    t0, plans, entries = time.time(), [], []
    print(f"[{x.state} {x.chamber}] {len(todo)} maps to polish", flush=True)
    with mp.get_context("fork").Pool(limits.workers()) as pool:
        for i, out, msg in pool.imap_unordered(repolish_one, todo, chunksize=1):
            e = G["meta"]["plans"][i]
            print(f"[{x.state} {x.chamber}] {i} {e['kind']} {e.get('target') or ''} {e.get('margin', '')} level {e.get('pp_floor')}: {msg}", flush=True)
            if out is not None:
                plans.append(out)
                entries.append(e)
    if plans:
        save_optimized(x.out, x.chamber, G["meta"], entries, plans)
    print(f"[{x.state} {x.chamber}] done in {(time.time() - t0) / 60:.1f} min, {len(plans)} maps changed", flush=True)


# ---------------------------------------------------------------------- lost

LOST_HELP = """Search again the settings that lost their map when a limit moved (user, 2026-12-24).

A compactness level is relative to the most compact map known and the county limit to the fewest splits known, so a better
map of either kind can push another setting's map out. optimize.py lists those settings in data/build/<STATE>/
lost_<chamber>.json (record_lost). This rescues them (user, 2026-12-24): for each, the best map ever served for it is nudged back
under the limits, by one short search from that map (MANDER_FAIR_NEAR=only), then polished. A setting that never had a better
map is skipped. Only a setting still worse than its best random map gets the full search. Old maps stay pooled, so a setting
never gets worse. Each setting listed is handled once.

    MANDER_TRIAL=1 pipeline/limited.sh .venv/bin/python pipeline/optimize/rebuild.py lost            (everything listed)
    ... rebuild.py lost NV:assembly:competitive_county UT:house:power-rep-0,power-rep-1      (these; 1 = counties mostly whole)
"""

def run_script(*args, log, env=None):
    with open(log, "a") as f:
        return subprocess.run([sys.executable, "-W", "ignore", *map(str, args)], cwd=ROOT, stdout=f, stderr=f,
                              env={**os.environ, **(env or {})}).returncode == 0


def standing(code, chamber):
    """{setting: (score of the map shown, best ever served, best random map)}; settings: a fair kind, or (party, county) for
    the power gerrymanders (the map shown: at no compactness level)."""
    d = WEB_ROOT / code
    (m, shown), ens, p = load_optimized(d, chamber), load_random(d, chamber)[1], json.loads((d / "precincts.json").read_text())
    shown, ens = shown.astype(np.int64), ens.astype(np.int64)
    ctx, k, n = optimize.PlanContext(p, json.loads((d / "graph.json").read_text())), m["seats"], p["n"]
    ever = [x for x in optimize.load_archive(code, chamber, n) if x.min() >= 1 and x.max() == k]
    sh = lambda x: np.bincount(x, ctx.dem, k + 1)[1:] / np.maximum(np.bincount(x, ctx.tp, k + 1)[1:], 1e-9)  # noqa: E731
    s_ever, s_ens = [sh(x) for x in ever], [sh(x) for x in ens]
    ch, pc = STATES[code]["chambers"][chamber], STATES[code]["optimize"]["proportional"]
    profs, sw, out = optimize.profile_targets(code, chamber, k, ctx), ctx.dem.sum() / ctx.tp.sum(), {}
    for e, x in zip(m["plans"], shown):
        if e.get("rank"):
            continue
        if e["kind"] in optimize.FAIR_KINDS and not e["kind"].startswith("minority"):
            t = optimize.fair_target(e["kind"], profs)
            key, f = e["kind"], (lambda s, kd=e["kind"], t=t: optimize.fair_value(kd, s, sw, pc, t))
        elif e["kind"] == "power" and not e["pp_floor"]:
            key, f = (e["target"], bool(e["county"])), (lambda s, t=e["target"]: power.seat_units(s, t, ch["supermajority"], pc["swing_range"]))
        else:
            continue
        out[key] = (f(sh(x)), max(map(f, s_ever), default=-1e18), max(map(f, s_ens)))
    return out


def search(code, chamber, kinds, powers):
    d, t0 = WEB_ROOT / code, time.time()
    log = WEB_ROOT / "_logs" / f"lost_{code}_{chamber}.log"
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
        ok &= run_script(opt, code, chamber, "--reuse-base", "--only-base", log=log, env={"MANDER_FAIR_ONLY": k, "MANDER_FAIR_NEAR": "only"})
        after = standing(code, chamber)
        full_k = {x for x in kinds if x in after and after[x][0] < after[x][2]}
        if full_k:  # (still worse than a random map: the full search)
            ok &= run_script(opt, code, chamber, "--reuse-base", "--only-base", log=log,
                      env={"MANDER_FAIR_ONLY": ",".join(sorted(full_k)), "MANDER_FAIR_NEAR": "1"})
        with tempfile.TemporaryDirectory(dir=log.parent) as tmp:
            for name, how in (("p", ["--seconds", 90, "--all-ranks", "--tidy-only"]), ("e", ["--equalize"])):
                ok &= run_script(HERE / "refine.py", code, chamber, *how, "--kinds", k, "--out", f"{tmp}/{name}", log=log) and \
                    run_script(opt, code, chamber, "--merge", d, f"{tmp}/{name}", "--out", d, log=log)
    def power_runs(which, near):
        by_party, good = defaultdict(set), True
        for target, county in which:
            by_party[target].add(str(int(county)))
        for target, modes in by_party.items():
            good &= run_script(opt, code, chamber, "--power-only", "--targets", target, "--county-modes", ",".join(sorted(modes)), log=log,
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


def lost_main():
    jobs = []
    for a in sys.argv[1:]:
        code, chamber, what = a.split(":")
        ks = what.split(",")
        jobs.append((code, chamber, {k for k in ks if k in optimize.FAIR_KINDS},
                     {(k.split("-")[1], k.split("-")[2] == "1") for k in ks if k.startswith("power-")}, None))
    if not sys.argv[1:]:
        for f in sorted(optimize.BUILD_ROOT.glob("[A-Z][A-Z]/lost_*.json")):
            st = [x["setting"] for x in json.loads(f.read_text())]
            jobs.append((f.parent.name, f.stem.split("_", 1)[1], {s[0] for s in st if s[0] != "power"},
                         {(s[1], s[2]) for s in st if s[0] == "power"}, f))
    for code, chamber, kinds, powers, f in jobs:
        if f is not None:
            f.unlink()  # (listed anew only if a limit moves again)
        if kinds or powers:
            search(code, chamber, kinds, powers)


COMMANDS = {"nudge": nudge_main, "port": port_main, "repolish": repolish_main, "lost": lost_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv.pop(1)]()
