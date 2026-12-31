"""Every optimized map follows the rules it is served under.

By default the maps the site serves; MAPS=data/staging/... checks another set of the same layout (<STATE>/optimized_<chamber>.json).
"""
import gzip
import json
import os

import numpy as np
import pytest
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from pipeline.optimize import climb, refine
from pipeline.core.maps import load_optimized
from pipeline.core.metrics import plan_metrics
from pipeline.core.paths import ROOT, WEB_ROOT
from pipeline.build.coarse_shapes import plan_hash
from pipeline.build.water_cross import piece_land_edges

MAPS = ROOT / os.environ["MAPS"] if os.environ.get("MAPS") else WEB_ROOT
SETS = sorted((p.parent.name, p.stem.removeprefix("optimized_")) for p in MAPS.glob("??/optimized_*.json"))


def test_there_are_maps():
    assert SETS


@pytest.mark.parametrize(("state", "chamber"), SETS)
def test_optimized_maps(state, chamber):
    climb.setup(state, chamber)
    ctx, rules = climb.G["ctx"], climb.G["ch"]
    k, n = rules["seats"], len(ctx.pop)
    folder = MAPS / state
    meta = json.loads((folder / f"optimized_{chamber}.json").read_text())
    with gzip.open(folder / f"optimized_{chamber}.bin.gz") as f:
        plans = np.frombuffer(f.read(), meta["dtype"]).reshape(len(meta["plans"]), n).astype(np.int64)
    assert meta["seats"] == k and meta["n_precincts"] == n

    usable = np.ones(len(ctx.ea), bool)
    usable[list(piece_land_edges(state) or [])] = False
    m = plan_metrics(list(plans), k, ctx)
    problems, seen = [], {}
    for i, (e, a) in enumerate(zip(meta["plans"], plans)):
        name = f"{i} {e['kind']} {e.get('target', '')} {e.get('margin', '')} level {e.get('pp_floor', '')}"
        key = a.tobytes()
        if key not in seen:
            found = []
            if not np.array_equal(np.unique(a), np.arange(1, k + 1)):
                found.append("a district is missing")
            pop = np.bincount(a, ctx.pop, k + 1)[1:]
            if np.abs(pop / (pop.sum() / k) - 1).max() > rules["pop_tolerance"] + 1e-9:
                found.append("population")
            same = (a[ctx.ea] == a[ctx.eb]) & usable
            graph = coo_matrix((np.ones(same.sum()), (ctx.ea[same], ctx.eb[same])), shape=(n, n))
            if connected_components(graph, directed=False)[0] != k:
                found.append("a district in pieces")
            if refine.rule_breaks(a):
                found.append("crossing water links")
            seen[key] = found
        problems += [f"{name}: {x}" for x in seen[key]]
        if (e.get("county") or e["kind"].endswith("_county")) and m["county_splits"][i] > meta["county_split_cap"]:
            problems.append(f"{name}: {m['county_splits'][i]} county splits, limit {meta['county_split_cap']}")
        if m["pp_mean"][i] < (e.get("pp_floor") or 0) - 1e-4:
            problems.append(f"{name}: compactness {m['pp_mean'][i]:.4f}")
        if e["kind"] == "gerrymander" and e["margin"] >= 0:
            share = np.bincount(a, ctx.dem, k + 1)[1:] / np.bincount(a, ctx.tp, k + 1)[1:]
            won = int(((share if e["target"] == "dem" else 1 - share) > 0.5 + e["margin"]).sum())
            if won != int(e["wins"]):
                problems.append(f"{name}: {won} seats, listed {e['wins']}")
    best = {e["kind"]: m["pp_mean"][i] for i, e in enumerate(meta["plans"]) if e["kind"] in ("compact", "compact_county") and not e.get("rank")}
    for kind, mark in (("compact", "max_pp"), ("compact_county", "max_pp_county")):
        if abs(best[kind] - meta[mark]) > 1e-4:
            problems.append(f"{mark} {meta[mark]:.4f}, but the {kind} map has {best[kind]:.4f}")
    assert not problems, "\n".join(problems[:20])


@pytest.mark.skipif(MAPS != WEB_ROOT, reason="only the served maps have zoomed-out shapes")
@pytest.mark.parametrize("state", sorted(s for s, c in SETS if c == "congress"))
def test_zoomed_out_shapes_match_the_maps(state):
    folder = MAPS / state
    index = json.loads((folder / "coarse/index.json").read_text())
    meta, plans = load_optimized(folder, "congress")
    for i, e in enumerate(meta["plans"]):
        if not e.get("rank"):
            assert index.get(str(i)) == plan_hash(plans[i]), f"map {i}: run pipeline/build/coarse_shapes.py {folder}"
    assert all((folder / f"coarse/{h}.json").exists() for h in index.values())
