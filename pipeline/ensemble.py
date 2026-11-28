"""Generate ReCom ensembles of random plans.

    .venv/bin/python pipeline/ensemble.py NC congress                  # or senate / house / all
    .venv/bin/python pipeline/ensemble.py NC all --engine rust         # ~30-60x faster
    .venv/bin/python pipeline/ensemble.py NC house --chains 16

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

import argparse
import gzip
import json
import multiprocessing as mp
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from functools import partial
from pathlib import Path

import networkx as nx
import numpy as np
from scipy.optimize import linear_sum_assignment

sys.path.insert(0, str(Path(__file__).parent))
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- metrics

def plan_metrics(assign, seats, dem, rep):
    """Zero-swing metrics for plans (rows of `assign`, districts 1..seats).

    Conventions (shared with web/src/metrics.ts):
      share_d     = D_d / (D_d + R_d)   (two-party)
      dem_seats   = #districts with share_d > 0.5
      eg          = (wasted_R - wasted_D) / total two-party votes   (> 0 favors Democrats)
      mean_median = median(share_d) - mean(share_d)                 (> 0 favors Democrats)
      lean        = sum_d share_d                                   (tie-breaker for sorting)
    """
    P = assign.shape[0]
    out = {k: np.zeros(P) for k in ("dem_seats", "eg", "mean_median", "lean")}
    for k in range(P):
        D = np.bincount(assign[k], weights=dem, minlength=seats + 1)[1:]
        R = np.bincount(assign[k], weights=rep, minlength=seats + 1)[1:]
        V = D + R
        s = D / V
        dwin = s > 0.5
        wd = np.where(dwin, D - V / 2, D).sum()
        wr = np.where(dwin, R, R - V / 2).sum()
        out["dem_seats"][k] = dwin.sum()
        out["eg"][k] = (wr - wd) / V.sum()
        out["mean_median"][k] = np.median(s) - s.mean()
        out["lean"][k] = s.sum()
    return out


def matched_diff(a, b, pop, seats):
    """Share of population that changes district, after optimally matching district labels."""
    M = np.zeros((seats + 1, seats + 1))
    np.add.at(M, (a, b), pop)
    r, c = linear_sum_assignment(-M)
    return 1 - M[r, c].sum() / pop.sum()


# ---------------------------------------------------------------- setup

def load_graph(web):
    p = json.loads((web / "precincts.json").read_text())
    edges = json.loads((web / "graph.json").read_text())
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(p["n"]))
    g.add_edges_from((a, b) for a, b, _ in edges)
    return p, g


def seed_plan(g, seats, ideal, tol, rng, label):
    from gerrychain import Graph
    from gerrychain.partition import recursive_tree_part
    graph = Graph.from_networkx(g)
    for attempt in range(50):
        try:
            return recursive_tree_part(graph, range(1, seats + 1), ideal, "pop", tol, rng=rng)
        except RuntimeError:
            print(f"[{label}] seed attempt {attempt} failed; retrying", flush=True)
    raise SystemExit(f"[{label}] could not build a seed plan")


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
    start = seed_plan(g, seats, ideal, tol, rng, label)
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
    start = seed_plan(g, seats, ideal, tol, rng, label)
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

def run(code, chamber, engine, chains, out_dir, n_plans=None):
    st = STATES[code]
    ens = st["ensemble"]
    cfg = ens[chamber]
    ch = st["chambers"][chamber]
    seats, tol = ch["seats"], ch["pop_tolerance"]
    n_plans, thin = n_plans or ens["n_plans"], cfg["thin"]
    # round burn-in up to a multiple of thin (the Rust writer samples multiples of thin)
    burn_in = -(-cfg["burn_in"] // thin) * thin
    web = ROOT / "web/public/data" / code
    p, g = load_graph(web)
    n = p["n"]
    pop = np.array(p["pop"], dtype=float)
    dtype = np.uint8 if seats <= 255 else np.uint16
    per_chain = [n_plans // chains + (1 if k < n_plans % chains else 0) for k in range(chains)]
    label = f"{chamber}/{engine}"
    print(f"[{label}] {chains} chains x ~{per_chain[0]} plans; burn-in {burn_in:,}, thin {thin:,} "
          f"({sum(burn_in + m * thin for m in per_chain):,} steps total)", flush=True)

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
        with mp.get_context("fork").Pool(min(chains, os.cpu_count() or 1)) as pool:
            results = dict(pool.imap_unordered(fn, jobs))
    minutes = (time.time() - t0) / 60
    plans = np.concatenate([results[k] for k in range(chains)])
    chain_id = np.repeat(np.arange(chains), per_chain)
    assert plans.shape == (n_plans, n) and (plans > 0).all()

    m = plan_metrics(plans.astype(np.int64), seats, np.array(p["dem"], float), np.array(p["rep"], float))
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
        "seed": cfg["seed"],
        "burn_in": burn_in,
        "thin": thin,
        "generated": date.today().isoformat(),
        "diagnostics": {
            "consecutive_matched_diff_mean": round(float(np.mean(consec)), 4) if consec else None,
            "consecutive_matched_diff_min": round(float(np.min(consec)), 4) if consec else None,
            "random_pair_matched_diff_mean": round(float(np.mean(far)), 4),
            "chain_mean_dem_seats": chain_means,
            "chain_mean_spread_in_sd": round((max(chain_means) - min(chain_means)) / seat_sd, 3) if seat_sd else 0,
            "max_pop_deviation": round(float(dev.max()), 4),
            "minutes": round(minutes, 1),
        },
        "chain": chain_id.tolist(),
        "dem_seats": m["dem_seats"].astype(int).tolist(),
        "eg": [round(float(x), 5) for x in m["eg"]],
        "mean_median": [round(float(x), 5) for x in m["mean_median"]],
        "lean": [round(float(x), 5) for x in m["lean"]],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_dir / f"ensemble_{chamber}.bin.gz", "wb", compresslevel=9) as f:
        f.write(plans.tobytes())
    (out_dir / f"ensemble_{chamber}_stats.json").write_text(json.dumps(stats, separators=(",", ":")))
    hist = np.bincount(m["dem_seats"].astype(int), minlength=seats + 1)
    print(f"[{label}] done in {minutes:.1f} min. diagnostics: {stats['diagnostics']}")
    print(f"[{label}] Dem seats histogram: " + " ".join(f"{s}:{c}" for s, c in enumerate(hist) if c), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("chamber", help="chamber key or 'all'")
    ap.add_argument("--engine", choices=["gerrychain", "rust"], default=None,
                    help="default: states.py ensemble.engine")
    ap.add_argument("--chains", type=int, default=None, help="default: states.py ensemble.chains")
    ap.add_argument("--n-plans", type=int, default=None, help="default: states.py ensemble.n_plans")
    ap.add_argument("--out", type=Path, default=None, help="output dir (default web/public/data/<STATE>)")
    a = ap.parse_args()
    ens = STATES[a.state]["ensemble"]
    chambers = list(STATES[a.state]["chambers"]) if a.chamber == "all" else [a.chamber]
    for c in chambers:
        run(a.state, c, a.engine or ens.get("engine", "gerrychain"), a.chains or ens.get("chains", 1),
            a.out or ROOT / "web/public/data" / a.state, a.n_plans)
