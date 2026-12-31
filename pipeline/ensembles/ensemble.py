"""Generate ReCom ensembles of random plans.

    .venv/bin/python pipeline/ensembles/ensemble.py NC congress                  # or senate / house / all
    .venv/bin/python pipeline/ensembles/ensemble.py NC all --engine rust         # ~30-60x faster
    .venv/bin/python pipeline/ensembles/ensemble.py NC house --chains 16
    .venv/bin/python pipeline/ensembles/ensemble.py WY senate --top-up      # only the maps still missing
    .venv/bin/python pipeline/ensembles/ensemble.py --list-short            # chambers short of maps

Reads the served files from build_state.py (precincts.json, graph.json) and writes
    web/public/data/<STATE>/ensemble_<chamber>.bin.gz        plans x precincts, uint8, plan-major
    web/public/data/<STATE>/ensemble_<chamber>_stats.json    per-plan metrics + chain settings

Sampling: `chains` independent ReCom chains, run in parallel. Each starts from its own random
seed plan (recursive spanning-tree partition), discards `burn_in` steps, then saves every
`thin`-th plan. Constraints: contiguity and population tolerance only -- no partisan or racial
inputs, no county or VRA rules.

Engines:
  gerrychain  GerryChain ReCom (district pairs, random spanning trees, pair reselection).
  rust        RustReCom (github.com/mggg/frcw.rs) variant district-pairs-mst, one
              single-threaded process per chain. Binary: $RUSTRECOM, `rustrecom` on PATH,
              or ~/.local/bin/rustrecom.
"""
from pathlib import Path

import argparse
import gzip
import json
import multiprocessing as mp
import os
import random
import shutil
import subprocess
import tempfile
import time
from datetime import date
from functools import partial

import networkx as nx
import numpy as np
from scipy.optimize import linear_sum_assignment

from pipeline.core.metrics import PlanContext, metrics_json, plan_metrics, relabel_like
from pipeline.core.maps import load_random
from pipeline.core.states import STATES

ROOT = Path(__file__).resolve().parents[2]
from pipeline.core import limits
from pipeline.core.paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: F401  (live or trial)


# ---------------------------------------------------------------- metrics

def matched_diff(a, b, pop, seats):
    """Share of population that changes district, after optimally matching district labels."""
    M = np.zeros((seats + 1, seats + 1))
    np.add.at(M, (a, b), pop)
    r, c = linear_sum_assignment(-M)
    return 1 - M[r, c].sum() / pop.sum()


# ---------------------------------------------------------------- setup

def load_graph(web, with_edges=False):
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    if with_edges:
        return p, edges
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    # (2026-12-20) not the links no district may rely on (corners, overlapping precincts: piece_land_edges.json)
    pf = web / "piece_land_edges.json"
    blocked = set(json.loads(pf.read_text())) if pf.exists() else set()
    g.add_edges_from((a, b) for k, (a, b, _) in enumerate(edges) if k not in blocked)
    return p, g


def seed_plan(g, seats, ideal, tol, rng, label):
    from gerrychain import Graph
    from gerrychain.partition import recursive_tree_part
    graph = Graph.from_networkx(g)
    for attempt in range(10):  # (user, 2026-12-14: 10 tries; no chain that ever succeeded needed more than 7)
        try:
            return recursive_tree_part(graph, range(1, seats + 1), ideal, "pop", tol, rng=rng)
        except RuntimeError:
            print(f"[{label}] seed attempt {attempt} failed; retrying", flush=True)
    return None  # the chain is dropped; the run keeps the chains that started (user, 2026-12-14)


START = {}  # {"plan": districts of every unit}: --start-enacted, the map every chain begins from (else its own random seed plan)


def enacted_start(p, g, district, seats, tol, seed=0):
    """The enacted map as a starting map (user, 2026-12-16: chambers whose units are too coarse for random seed plans), with
    cut-off parts rejoined and every district brought inside the population limit (optimize.repair_plan)."""
    from pipeline.optimize.optimize import repair_plan
    pop, a = np.array(p["pop"], float), np.array(district, dtype=np.int64)
    if len(np.unique(a)) != seats:
        raise SystemExit(f"the enacted map has {len(np.unique(a))} of {seats} districts in these units")
    for k in range(20):  # (its re-splits are random: another seed when one attempt gets stuck)
        try:
            b = np.asarray(repair_plan(a, g, seats, tol, seed=seed + k, label="start"), dtype=np.int64)
            break
        except SystemExit as err:
            if k == 19:
                raise
            print(err, flush=True)
    dev = np.abs(np.bincount(b, pop, seats + 1)[1:] / (pop.sum() / seats) - 1).max()
    if dev > tol or any(not nx.is_connected(g.subgraph(np.flatnonzero(b == d).tolist())) for d in range(1, seats + 1)):
        raise SystemExit("the enacted map can't be made a valid starting map")
    print(f"start: the enacted map with {int((a != b).sum())} units ({pop[a != b].sum() / pop.sum():.1%} of people) moved; "
          f"largest population difference {dev:.2%}", flush=True)
    return {i: int(d) for i, d in enumerate(b)}


# ---------------------------------------------------------------- engines (one chain each)

def chain_gerrychain(job):
    """Run one GerryChain chain; returns (chain index, uint8/uint16 array of saved plans)."""
    import warnings
    warnings.filterwarnings("ignore")
    from gerrychain import Graph, MarkovChain, Partition
    from gerrychain.constraints import contiguous, within_percent_of_ideal_population
    from gerrychain.proposals import recom
    from gerrychain.tree import bipartition_tree
    from gerrychain.updaters import Tally

    g, seed, k, n_plans, burn_in, thin, seats, tol, dtype, label = job
    rng = random.Random(seed)
    ideal = sum(d["pop"] for _, d in g.nodes(data=True)) / seats
    start = START.get("plan") or seed_plan(g, seats, ideal, tol, rng, label)
    if start is None:
        print(f"[{label}] chain {k} dropped: no seed plan in 10 attempts", flush=True)
        return k, None
    graph = Graph.from_networkx(g)
    part = Partition(graph, start, {"population": Tally("pop", alias="population")})
    bipart = partial(bipartition_tree, allow_pair_reselection=True, max_attempts=2000, warn_attempts=10**9)
    proposal = partial(recom, pop_col="pop", pop_target=ideal, epsilon=tol, node_repeats=0,
                       bipartition_tree_fn=bipart, rng=rng)
    total = burn_in + n_plans * thin
    chain = MarkovChain(proposal, [contiguous, within_percent_of_ideal_population(part, tol)],
                        total_steps=total, initial_partition=part, rng=rng)
    plans = np.zeros((n_plans, g.number_of_nodes()), dtype=dtype)
    saved = 0
    for step, pt in enumerate(chain, start=1):
        if step > burn_in and (step - burn_in) % thin == 0:
            for d, nodes in pt.parts.items():
                plans[saved, list(nodes)] = d
            saved += 1
    print(f"[{label}] chain {k} done ({total:,} steps)", flush=True)
    return k, plans


def rustrecom_binary():
    for cand in (os.environ.get("RUSTRECOM"), shutil.which("rustrecom"), str(Path.home() / ".local/bin/rustrecom")):
        if cand and Path(cand).is_file():
            return cand
    raise SystemExit("rustrecom binary not found (set $RUSTRECOM or install to ~/.local/bin/rustrecom)")


def chain_rust(job):
    g, seed, k, n_plans, burn_in, thin, seats, tol, dtype, label, binary, tmp = job
    rng = random.Random(seed)
    total_pop = sum(d["pop"] for _, d in g.nodes(data=True))
    ideal = total_pop / seats
    start = START.get("plan") or seed_plan(g, seats, ideal, tol, rng, label)
    if start is None:
        print(f"[{label}] chain {k} dropped: no seed plan in 10 attempts", flush=True)
        return k, None
    h = g.copy()
    nx.set_node_attributes(h, {i: int(start[i]) for i in h}, "seed")
    gpath, opath = Path(tmp) / f"graph_{k}.json", Path(tmp) / f"out_{k}.txt"
    gpath.write_text(json.dumps(nx.readwrite.json_graph.adjacency_data(h)))
    n_steps = burn_in + n_plans * thin + 1  # writer emits positions 0, thin, 2*thin, ... < n_steps
    cmd = [binary, "chain", "--graph-json", str(gpath), "--assignment-col", "seed", "--pop-col", "pop",
           "--target-pop", str(round(ideal)), "--tol", str(tol), "--n-steps", str(n_steps),
           "--rng-seed", str(rng.randrange(2**63)), "--variant", "district-pairs-mst",
           "--n-threads", "1", "--batch-size", "1", "--writer", "assignments",
           "--sample-interval", str(thin), "-o", str(opath), "--overwrite-output"]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    plans = []
    with open(opath) as f:
        for line in f:
            step, vec = line.split(",", 1)
            if burn_in < int(step) <= burn_in + n_plans * thin:
                plans.append(np.array(json.loads(vec), dtype=dtype) + 1)  # 0-based -> 1-based
    if len(plans) != n_plans:
        raise RuntimeError(f"[{label}] chain {k}: expected {n_plans} plans, got {len(plans)}")
    print(f"[{label}] chain {k} done ({n_steps - 1:,} steps)", flush=True)
    return k, np.stack(plans)


# ---------------------------------------------------------------- driver

def run(code, chamber, engine, chains, out_dir, n_plans=None, start_enacted=False):
    st = STATES[code]
    ens = st["ensemble"]
    cfg = ens[chamber]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    n_plans, thin = n_plans or ens["n_plans"], cfg["thin"]
    # round burn-in up to a multiple of thin (the Rust writer samples multiples of thin)
    burn_in = -(-cfg["burn_in"] // thin) * thin
    web = WEB_ROOT / code
    p, g = load_graph(web)
    n = p["n"]
    pop = np.array(p["pop"], dtype=float)
    dtype = np.uint8 if seats <= 255 else np.uint16
    per_chain = [n_plans // chains + (1 if k < n_plans % chains else 0) for k in range(chains)]
    label = f"{chamber}/{engine}"
    print(f"[{label}] {chains} chains x ~{per_chain[0]} plans; burn-in {burn_in:,}, thin {thin:,} "
          f"({sum(burn_in + m * thin for m in per_chain):,} steps total)", flush=True)

    START.clear()
    enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
    if start_enacted:
        START["plan"] = enacted_start(p, g, enacted, seats, tol, cfg["seed"])
    t0 = time.time()
    seeds = [cfg["seed"] * 1000 + k for k in range(chains)]
    with tempfile.TemporaryDirectory() as tmp:
        if engine == "rust":
            binary = rustrecom_binary()
            jobs = [(g, seeds[k], k, per_chain[k], burn_in, thin, seats, tol, dtype, label, binary, tmp)
                    for k in range(chains)]
            fn = chain_rust
        else:
            jobs = [(g, seeds[k], k, per_chain[k], burn_in, thin, seats, tol, dtype, label) for k in range(chains)]
            fn = chain_gerrychain
        with mp.get_context("fork").Pool(min(chains, limits.workers())) as pool:
            results = dict(pool.imap_unordered(fn, jobs))
    minutes = (time.time() - t0) / 60
    # a chain that never got a seed plan is dropped; the finished chains are kept (fewer plans, renumbered chains)
    dropped = [k for k in range(chains) if results[k] is None]
    kept = [k for k in range(chains) if results[k] is not None]
    if not kept:
        raise SystemExit(f"[{label}] no chain could build a seed plan")
    if dropped:
        print(f"[{label}] {len(dropped)} of {chains} chains dropped (no seed plan): {dropped}", flush=True)
    plans = np.concatenate([results[k] for k in kept])
    chain_id = np.repeat(np.arange(len(kept)), [per_chain[k] for k in kept])
    chains_requested, chains, n_plans = chains, len(kept), len(plans)
    assert plans.shape == (n_plans, n) and (plans > 0).all()

    _, edges = load_graph(web, with_edges=True)
    m = plan_metrics(plans, seats, PlanContext(p, edges))
    consec = [matched_diff(plans[k], plans[k + 1], pop, seats)
              for k in range(n_plans - 1) if chain_id[k] == chain_id[k + 1]]
    far_idx = np.random.default_rng(0).choice(n_plans, size=(200, 2))
    far = [matched_diff(plans[a], plans[b], pop, seats) for a, b in far_idx if a != b]
    dev = np.array([np.abs(np.bincount(row, weights=pop, minlength=seats + 1)[1:] / (pop.sum() / seats) - 1).max()
                    for row in plans])
    chain_means = [round(float(m["dem_seats"][chain_id == k].mean()), 3) for k in range(chains)]
    seat_sd = float(m["dem_seats"].std())
    stats = {
        "state": code,
        "chamber": chamber,
        "election": p["election"],
        "seats": seats,
        "n_plans": n_plans,
        "n_precincts": n,
        "dtype": np.dtype(dtype).name,
        "pop_tolerance": tol,
        "engine": engine,
        "method": ("GerryChain ReCom" if engine == "gerrychain" else "RustReCom district-pairs-mst")
                  + " (contiguity + population tolerance only)",
        "chains": chains,
        **({"chains_dropped": chains_requested - chains} if chains_requested != chains else {}),
        "seed": cfg["seed"],
        **({"start": "enacted"} if start_enacted else {}),
        "burn_in": burn_in,
        "thin": thin,
        "generated": date.today().isoformat(),
        "diagnostics": {
            "consecutive_matched_diff_mean": round(float(np.mean(consec)), 4) if consec else None,
            "consecutive_matched_diff_min": round(float(np.min(consec)), 4) if consec else None,
            "random_pair_matched_diff_mean": round(float(np.mean(far)), 4),
            **({"enacted_matched_diff_mean": round(float(np.mean([matched_diff(x, np.asarray(enacted), pop, seats) for x in plans])), 4)} if start_enacted else {}),
            "chain_mean_dem_seats": chain_means,
            "chain_mean_spread_in_sd": round((max(chain_means) - min(chain_means)) / seat_sd, 3) if seat_sd else 0,
            "max_pop_deviation": round(float(dev.max()), 4),
            "minutes": round(minutes, 1),
        },
        "chain": chain_id.tolist(),
        **metrics_json(m),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    # number districts like the most similar enacted district (labels only)
    enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
    if enacted is not None:  # (no enacted plan: numbering as drawn)
        plans = relabel_like(plans, enacted, p["pop"], seats).astype(plans.dtype)
    with gzip.open(out_dir / f"ensemble_{chamber}.bin.gz", "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    (out_dir / f"ensemble_{chamber}_stats.json").write_text(json.dumps(stats, separators=(",", ":")))
    if chamber == "congress":
        from pipeline.ensembles import representative  # (the national view's random map)
        representative.write(out_dir)
    hist = np.bincount(m["dem_seats"].astype(int), minlength=seats + 1)
    print(f"[{label}] done in {minutes:.1f} min. diagnostics: {stats['diagnostics']}")
    print(f"[{label}] Dem seats histogram: " + " ".join(f"{s}:{c}" for s, c in enumerate(hist) if c), flush=True)


def restats(code, chamber, out_dir, relabel=False):
    """Recompute the per-plan metrics in an existing stats JSON from its saved plans."""
    web = WEB_ROOT / code
    p, edges = load_graph(web, with_edges=True)
    path = out_dir / f"ensemble_{chamber}_stats.json"
    stats, plans = load_random(out_dir, chamber)
    m = plan_metrics(plans, stats["seats"], PlanContext(p, edges))
    if relabel:
        enacted = json.loads((web / "enacted.json").read_text()).get(chamber, {}).get("district")
        if enacted is not None:
            plans = relabel_like(plans, enacted, p["pop"], stats["seats"]).astype(stats["dtype"])
        with gzip.open(out_dir / f"ensemble_{chamber}.bin.gz", "wb", compresslevel=9) as f:
            f.write(plans.tobytes())
    stats.pop("pp_min", None)  # retired metric
    stats.update(metrics_json(m))
    path.write_text(json.dumps(stats, separators=(",", ":")))
    if chamber == "congress":
        from pipeline.ensembles import representative  # (the national view's random map)
        representative.write(out_dir)
    print(f"[{chamber}] recomputed metrics for {len(plans)} saved plans: {', '.join(m)}")


def top_up(code, chamber):
    """Fill up a chamber's random maps after some runs found no starting map (2026-12-15). Replacement runs with new random
    seeds and the chamber's own settings (same burn-in, spacing and maps per run; 10 tries each for a starting map), four at a time
    and at most 16 in all, are added to the maps on file in seed order until the count in states.py is reached. Metrics and diagnostics are recomputed for the whole set."""
    st = STATES[code]
    web, want = WEB_ROOT / code, st["ensemble"]["n_plans"]
    seats, tol = st["chambers"][chamber]["seats"], st["chambers"][chamber]["pop_tolerance"]
    sp, bp = web / f"ensemble_{chamber}_stats.json", web / f"ensemble_{chamber}.bin.gz"
    s, plans = load_random(web, chamber)
    chain = list(s["chain"])
    missing = want - len(plans)
    if missing <= 0:
        return print(f"[{code} {chamber}] already has {len(plans)} maps")
    asked = s["chains"] + s.get("chains_dropped", 0)
    per = -(-want // asked)  # maps per run, as in the first draw
    need = -(-missing // per)
    p, g = load_graph(web)
    assert p["n"] == s["n_precincts"], "precincts changed since the maps were drawn"
    new, tried = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        while len(new) < need and tried - len(new) < 16:  # (at most 16 runs without a starting map; 2026-12-20: CA needed 18 runs)
            # (seeds after the first draw's: seed x 1000 + 0..15)
            jobs = [(g, s["seed"] * 1000 + asked + tried + q, tried + q, per, s["burn_in"], s["thin"], seats, tol, np.dtype(s["dtype"]).type,
                     f"{chamber}/rust", rustrecom_binary(), tmp) for q in range(4)]
            with mp.get_context("fork").Pool(min(4, limits.workers())) as pool:
                new += [pl for _, pl in pool.map(chain_rust, jobs, chunksize=1) if pl is not None]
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
    con = [matched_diff(plans[i], plans[i + 1], pop, seats) for i in range(want - 1) if cid[i] == cid[i + 1]]
    far = [matched_diff(plans[i], plans[j], pop, seats) for i, j in np.random.default_rng(0).choice(want, size=(200, 2)) if i != j]
    d.update(consecutive_matched_diff_mean=round(float(np.mean(con)), 4), consecutive_matched_diff_min=round(float(np.min(con)), 4),
             random_pair_matched_diff_mean=round(float(np.mean(far)), 4))
    s.pop("chains_dropped", None)
    s.update(n_plans=want, chains=len(means), chain=chain, diagnostics=d, replacement_chains=need)
    tmp_b, tmp_s = bp.with_name("." + bp.name + ".tmp"), sp.with_name("." + sp.name + ".tmp")
    with gzip.open(tmp_b, "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    tmp_s.write_text(json.dumps(s, separators=(",", ":")))
    os.replace(tmp_b, bp); os.replace(tmp_s, sp)
    restats(code, chamber, web)
    print(f"[{code} {chamber}] {len(plans)} maps: {need} replacement runs added ({tried} started); Dem seats per run {means}", flush=True)


def short_chambers():
    """Chambers with fewer random maps than states.py asks for, fewest districts first."""
    out = []
    for f in WEB_ROOT.glob("[A-Z][A-Z]/ensemble_*_stats.json"):
        st, c = f.parent.name, f.name[9:-11]
        s = json.loads(f.read_text())
        if c in STATES[st]["chambers"] and s["n_plans"] < STATES[st]["ensemble"]["n_plans"]:
            out.append((s["seats"], st, c, s["n_plans"]))
    return sorted(out)


def minority_gaps(P, seats, vap, g):
    """Loss per plan (rows of P: district per precinct, 1..seats)."""
    from pipeline.optimize.optimize import GROUP_POWER, GROUP_SQUARED  # (it imports this file)
    share = g.sum(axis=1) / vap.sum() * seats
    out = np.empty(len(P))
    for i, pl in enumerate(P):
        pl = pl.astype(np.int64)
        v = np.bincount(pl, weights=vap, minlength=seats + 1)[1:]
        sh = np.asarray([np.bincount(pl, weights=x, minlength=seats + 1)[1:] for x in g]) / np.maximum(v, 1e-9)
        w = np.maximum(sh, 0) ** GROUP_POWER
        w = w / np.maximum(w.sum(axis=0), 1e-300)
        credit = w[:, v > 0].sum(axis=1)
        d = credit - share
        out[i] = float((d ** 2).sum() if GROUP_SQUARED else np.abs(d).sum())
    return out


def minority_stats(code):
    """Racial representation gap of every random plan (user, 2026-12-22): the minority setting's squared loss (per group, seats
    credited - fair share, squared, summed), added to ensemble_<chamber>_stats.json as "minority_gap" for the metrics table."""
    from pipeline.optimize.optimize import GROUP_COLS
    web = WEB_ROOT / code
    df = web / "demographics.json"
    if not df.exists():
        return
    d = json.loads(df.read_text())
    vap = np.asarray(d["vap"], dtype=float)
    g = np.asarray([d[c] for c in GROUP_COLS], dtype=float)
    for sf in sorted(web.glob("ensemble_*_stats.json")):
        s = json.loads(sf.read_text())
        bf = web / f"ensemble_{s['chamber']}.bin.gz"
        if not bf.exists():
            continue
        if s["n_precincts"] != len(vap):
            print(f"{code} {s['chamber']}: skipped (demographics has {len(vap)} precincts, random plans {s['n_precincts']})")
            continue
        P = load_random(web, s["chamber"])[1]
        x = minority_gaps(P, s["seats"], vap, g)
        s["minority_gap"] = [round(float(v), 4) for v in x]
        tmp = sf.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(s, separators=(",", ":")))
        os.replace(tmp, sf)  # (atomic: a search starting now never reads half a file)
        print(f"{code} {s['chamber']}: {len(x)} random plans, gap median {np.median(x):.2f} ({x.min():.2f}-{x.max():.2f})", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", nargs="?", choices=list(STATES))
    ap.add_argument("chamber", nargs="?", help="chamber key or 'all'")
    ap.add_argument("--engine", choices=["gerrychain", "rust"], default=None,
                    help="default: states.py ensemble.engine")
    ap.add_argument("--chains", type=int, default=None, help="default: states.py ensemble.chains")
    ap.add_argument("--n-plans", type=int, default=None, help="default: states.py ensemble.n_plans")
    ap.add_argument("--relabel", action="store_true",
                    help="with --restats: also renumber saved plans to match the enacted plan")
    ap.add_argument("--restats", action="store_true",
                    help="only recompute metrics for existing ensembles (no new plans)")
    ap.add_argument("--start-enacted", action="store_true",
                    help="every chain starts from the enacted map (units too coarse for random seed plans)")
    ap.add_argument("--out", type=Path, default=None, help="output dir (default web/public/data/<STATE>)")
    ap.add_argument("--top-up", action="store_true", help="draw only the maps a chamber is short of")
    ap.add_argument("--list-short", action="store_true", help="list the chambers short of random maps")
    ap.add_argument("--minority-gaps", action="store_true", help="add each random map's minority gap to the stats (one state, or all)")
    a = ap.parse_args()
    if a.list_short:
        for _, st, c, n in short_chambers():
            print(st, c, n)
        raise SystemExit
    if a.minority_gaps:
        for c in [a.state] if a.state else sorted(p.parent.name for p in WEB_ROOT.glob("*/demographics.json")):
            minority_stats(c)
        raise SystemExit
    if not (a.state and a.chamber):
        ap.error("a state and a chamber are needed")
    ens = STATES[a.state]["ensemble"]
    chambers = list(STATES[a.state]["chambers"]) if a.chamber == "all" else [a.chamber]
    for c in chambers:
        if a.top_up:
            top_up(a.state, c)
            continue
        if a.restats:
            restats(a.state, c, a.out or WEB_ROOT / a.state, a.relabel)
            continue
        run(a.state, c, a.engine or ens.get("engine", "gerrychain"), a.chains or ens.get("chains", 1),
            a.out or WEB_ROOT / a.state, a.n_plans, a.start_enacted)
