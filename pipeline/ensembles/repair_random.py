"""Random maps with a district in pieces, made whole with as few moves as possible (2026-12-27).

    .venv/bin/python pipeline/ensembles/repair_random.py ST [...] [--root data/stage-borders/web]

Later changes to the shapes and links (precincts cut along enacted lines, corner contacts barred) left some random maps with
districts the connections no longer join. Each stray part goes to the district it touches most; then single border precincts move
until every district is within the chamber's population tolerance (optimize.repair_plan). Whole maps are not touched. Metrics are recomputed.
"""
import argparse
import contextlib
import gzip
import io
import json
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
from scipy.sparse import coo_matrix  # noqa: E402
from scipy.sparse.csgraph import connected_components  # noqa: E402

import limits  # noqa: E402,F401
import representative  # noqa: E402
from ensemble import metrics_json  # noqa: E402
from metrics import PlanContext, plan_metrics  # noqa: E402
from optimize import repair_plan  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

TRIES = 8  # starts per map


def main(code, web):
    p, G = json.loads((web / "precincts.json").read_text()), json.loads((web / "graph.json").read_text())
    f = web / "piece_land_edges.json"
    barred = set(json.loads(f.read_text())) if f.exists() else set()
    n, pop, E = p["n"], np.asarray(p["pop"], float), np.array([e[:2] for i, e in enumerate(G) if i not in barred], dtype=np.int64)
    g = nx.Graph()
    g.add_nodes_from((i, {"pop": p["pop"][i]}) for i in range(n))
    g.add_edges_from(E.tolist())

    def whole(a):
        e = E[a[E[:, 0]] == a[E[:, 1]]]
        return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)), directed=False)[0] == len(np.unique(a))

    def shifted(a, rng):
        """The map with its stray parts given to a random district they touch."""
        a = np.array(a, dtype=np.int64)
        for d in np.unique(a):
            cs = sorted(nx.connected_components(g.subgraph(np.flatnonzero(a == d).tolist())), key=lambda c: pop[list(c)].sum(), reverse=True)
            for c in cs[1:]:
                near = sorted({int(a[v]) for u in c for v in g.neighbors(u)} - {int(d)})
                a[list(c)] = rng.choice(near)
        return a

    for sp in sorted(web.glob("ensemble_*_stats.json")):
        s = json.loads(sp.read_text())
        ch, seats, tol = s["chamber"], s["seats"], s["pop_tolerance"]
        bp = web / f"ensemble_{ch}.bin.gz"
        A = np.frombuffer(gzip.open(bp).read(), dtype=s["dtype"]).reshape(s["n_plans"], n).copy()
        bad = [r for r, a in enumerate(A) if not whole(a)]
        if not bad:
            continue
        moved, left = [], []
        for r in bad:
            b = None
            for t in range(TRIES):
                with contextlib.redirect_stdout(io.StringIO()):
                    try:
                        b = np.asarray(repair_plan(A[r] if t == 0 else shifted(A[r], np.random.default_rng([r, t])), g, seats, tol, seed=r + 1000 * t, label=ch))
                    except (SystemExit, Exception):  # (this start can't be balanced: the stray part to another neighbor)
                        continue
                if whole(b) and len(np.unique(b)) == seats and np.abs(np.bincount(b, pop, seats + 1)[1:] / (pop.sum() / seats) - 1).max() <= tol + 1e-9:
                    break
                b = None
            if b is not None:
                moved.append(float(pop[b != A[r]].sum() / pop.sum()))
                A[r] = b
            else:
                left.append(r)
        s["diagnostics"]["max_pop_deviation"] = round(max(float(np.abs(np.bincount(a, pop, seats + 1)[1:] / (pop.sum() / seats) - 1).max()) for a in A), 4)
        s.update(metrics_json(plan_metrics(A, seats, PlanContext(p, G))))
        with gzip.open(bp, "wb", compresslevel=9) as fo:
            fo.write(A.tobytes())
        sp.write_text(json.dumps(s, separators=(",", ":")))
        if ch == "congress":
            representative.write(web)
        print(f"[{code} {ch}] {len(moved)} of {len(bad)} maps in pieces made whole, moving {100 * np.mean(moved or [0]):.2f}% of residents on average "
              f"(most {100 * max(moved or [0]):.2f}%); still in pieces: {left or 'none'}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("states", nargs="+")
    ap.add_argument("--root", type=Path, default=WEB_ROOT)
    a = ap.parse_args()
    for st in a.states:
        assert st in STATES
        main(st, a.root / st)
