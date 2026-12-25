"""Carry every saved optimized map of a rebuilt state onto its new units (user, 2026-12-24: always, before any search).

    python pipeline/optimize/port_maps.py STATE OLD_FOLDER [--keep-current]

Each new unit takes the district holding most of its residents (Census blocks: OLD_FOLDER/blocks.csv.gz -> old unit, block
points -> new unit). Maps are kept as they are; one that breaks (a district in pieces, or out of the population limit) gets the
fewest moves that mend it (optimize.repair_plan), or is left out and listed. The settings are then re-picked among the ported
maps (and with --keep-current the maps on file); no searches. Lists every setting with fewer seats than on the old units.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import shutil
import tempfile

import networkx as nx
import numpy as np
import pandas as pd

import elections  # noqa: E402
import optimize as opt  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402


def best_seats(meta):
    """{setting: seats}; the setting's compactness level by its place on the scale (the level itself can move)."""
    out = {}
    for e in meta["plans"]:
        if e["kind"] not in ("gerrymander", "power") or e.get("rank") or e.get("wins") is None:
            continue
        lv = meta["pp_floor_levels"]["county" if e["county"] else "off"]
        out[(e["kind"], e["target"], e.get("margin"), bool(e["county"]), lv.index(e["pp_floor"]) if e["pp_floor"] in lv else -1)] = e["wins"]
    return out


def main(code, old, keep):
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
    n_old = json.loads((old / "precincts.json").read_text())["n"]
    for ch in STATES[code]["chambers"]:
        f = old / f"optimized_{ch}.json"
        if not f.exists():
            continue
        meta = json.loads(f.read_text())
        k, tol = meta["seats"], STATES[code]["chambers"][ch]["pop_tolerance"]
        dt = np.dtype(meta.get("dtype", "uint8"))
        P = np.frombuffer(gzip.open(old / f"optimized_{ch}.bin.gz").read(), dt).reshape(len(meta["plans"]), n_old)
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
                        q, how = np.asarray(opt.repair_plan(q, g, k, tol, seed=1, label=f"{code} {ch}")), "mended"
                    except (SystemExit, Exception):  # noqa: B014
                        q, how = None, "left out"
                count[how] += 1
                done[key] = q
            if done[key] is not None:
                plans.append(done[key].astype(dt))
                entries.append(e)
        print(f"{code} {ch}: {len(done)} different maps ported: {count}", flush=True)
        tmp = Path(tempfile.mkdtemp(prefix="mander-port-"))
        (tmp / f"optimized_{ch}.json").write_text(json.dumps({**meta, "plans": entries, "n_precincts": p["n"]}))
        with gzip.open(tmp / f"optimized_{ch}.bin.gz", "wb") as fo:
            fo.write(np.array(plans, dtype=dt).tobytes())
        cur = web / f"optimized_{ch}.json"
        opt.merge(code, ch, ([web] if keep and cur.exists() else []) + [tmp], web)
        shutil.rmtree(tmp)
        A, Z = best_seats(meta), best_seats(json.loads(cur.read_text()))
        lost = {s: (A[s], Z.get(s)) for s in A if Z.get(s, 0) < A[s] - 0.05}
        print(f"{code} {ch}: {len(A)} settings, fewer seats than on the old units: {len(lost)}", *(f"\n   {s}: {x} -> {y}" for s, (x, y) in lost.items()), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], "--keep-current" in sys.argv)
