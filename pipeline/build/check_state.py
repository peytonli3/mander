"""The last step after any change to a built state's shapes or maps: checks the finished folder, changes nothing
(user, 2026-12-15: checks go last, after the gaps are filled and everything is rewritten).

    .venv/bin/python pipeline/build/check_state.py NEW_DIR [--old OLD_DIR --old-archive DIR --archive DIR] [--json FILE]

Problems (exit code 1): an enclosed gap under the open-water limits; a precinct's separate piece bordering another unit (a
link within a precinct); a pair of units sharing a border without a line, or a line numbered for other units; a link marked
as a border between units that share none; repeated ids; a graph in more parts than before; any saved map whose district
populations or votes changed; an earlier plan whose populations differ from its Census blocks.
Counted (exit code 2 if a random or optimized map is among them): saved maps with a district not in one piece.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import gzip
import json

from states import earlier_maps  # noqa: E402  (first: the memory cap)

import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
import shapely  # noqa: E402
from scipy.sparse import coo_matrix  # noqa: E402
from scipy.sparse.csgraph import connected_components  # noqa: E402
from shapely.geometry import shape  # noqa: E402

import finish_state as fs  # noqa: E402
from build_state import MIN_SHARED, SNAP_TOL, read_baf  # noqa: E402


def maps_of(d, n):
    out = {}
    for ch, v in json.loads((d / "enacted.json").read_text()).items():
        for nm, e in ((f"enacted {ch}", v), *(x[:2] for x in earlier_maps(d.name, ch, v))):
            if e.get("district"):
                out[nm] = np.array([e["district"]])
    for f in sorted([*d.glob("ensemble_*.bin.gz"), *d.glob("optimized_*.bin.gz")]):
        out[f.name[:-7].replace("ensemble_", "random ").replace("optimized_", "optimized ")] = \
            np.frombuffer(gzip.open(f).read(), np.uint8).reshape(-1, n)
    return out


def in_pieces(M, d, n):
    """Maps with a district not in one piece over the graph, without the links no district may rely on."""
    G = json.loads((d / "graph.json").read_text())
    f = d / "piece_land_edges.json"
    barred = set(json.loads(f.read_text())) if f.exists() else set()
    e = np.array([x[:2] for k, x in enumerate(G) if k not in barred])
    bad = []
    for i, a in enumerate(M):
        s = a[e[:, 0]] == a[e[:, 1]]
        c = connected_components(coo_matrix((np.ones(int(s.sum()), np.int8), (e[s, 0], e[s, 1])), shape=(n, n)), directed=False)[0]
        if c > len(np.unique(a)):
            bad.append(i)
    return bad


def main(new, old=None, arch=None, old_arch=None, out=None, replaced=()):
    code = new.name
    S = fs.State(code, new)
    P, n, geom, bad = S.P, S.n0, S.geom, []
    G = json.loads((new / "graph.json").read_text())
    key = lambda a, b: (min(int(a), int(b)), max(int(a), int(b)))  # noqa: E731
    # shapes
    gaps, open_ = fs.holes(fs.closed_shape(geom), fs.Water(code, S.crs))
    if gaps:
        bad.append(f"{len(gaps)} gaps (largest {max(h.area for h in gaps):,.0f} m²)")
    ex = [(u, q) for u, q, _, _, nb in fs.extra_pieces(geom, S.pts, S.pop, S.unit) if max(x for _, x in nb) >= MIN_SHARED]
    if ex:
        bad.append(f"{len(ex)} separate pieces bordering other units (e.g. {[P['geoid'][u] for u, _ in ex[:3]]})")
    # borders, links and lines
    lb = json.loads((new / "lake_borders.json").read_text())
    nt = P["n_tile_edges"]
    lined, wrong = set(), 0
    feats = [json.loads(x) for x in open(new / "tiles_edges.geojsonl")]
    import geopandas as gpd
    longest = [max(shapely.get_parts(shape(f["geometry"])), key=lambda q: q.length) for f in feats]
    mids = gpd.GeoSeries(longest, crs=4326).to_crs(S.crs).interpolate(0.5, normalized=True).values
    for f, m in zip(feats, mids):
        e = f["properties"]["eid"]
        j = e - lb["offset"]
        q = G[e][:2] if e < nt else lb["pairs"][j] if 0 <= j < len(lb["pairs"]) else None
        if q is None or any(geom[u].distance(m) > 50 for u in q):
            wrong += 1
        else:
            lined.add(key(*q))
    if wrong:
        bad.append(f"{wrong} lines numbered for other units")
    t = shapely.STRtree(geom)
    i, j = t.query(geom, predicate="dwithin", distance=SNAP_TOL)
    touch = {key(a, b) for a, b in zip(i, j) if a < b}
    miss = [k for k in touch - lined if fs.border_len(geom[k[0]], geom[k[1]]) >= 2 * MIN_SHARED]
    if miss:
        bad.append(f"{len(miss)} borders without a line (e.g. {[(P['geoid'][a], P['geoid'][b]) for a, b in miss[:2]]})")
    ghost = [key(a, b) for a, b, ln in G if ln > 0 and key(a, b) not in touch]
    if ghost:
        bad.append(f"{len(ghost)} links marked as borders between units that share none")
    if len(set(P["geoid"])) != n:
        bad.append("repeated unit ids")
    H = nx.Graph()
    H.add_nodes_from(range(n))
    H.add_edges_from((a, b) for a, b, _ in G)
    parts = nx.number_connected_components(H)
    # maps
    M = maps_of(new, n)
    V = {q: np.array(P[q], float) for q in ("pop", "dem", "rep", "total")}
    was, checked = {}, 0
    if old:
        Q = json.loads((old / "precincts.json").read_text())
        n0, W = Q["n"], {q: np.array(Q[q], float) for q in V}
        H0 = nx.Graph()
        H0.add_nodes_from(range(n0))
        H0.add_edges_from((a, b) for a, b, _ in json.loads((old / "graph.json").read_text()))
        if parts > nx.number_connected_components(H0):
            bad.append(f"graph came apart ({parts} parts)")
        M0 = maps_of(old, n0)
        for k, A in M0.items():
            was[k] = len(in_pieces(A, old, n0))
            if k not in M or (not k.startswith("optimized") and len(M[k]) != len(A)):
                bad.append(f"{k}: maps missing")
            elif len(M[k]) == len(A) and not k.startswith("optimized") and k not in {f"enacted {c}" for c in replaced}:
                for r, (x, y) in enumerate(zip(A, M[k])):
                    if any(not np.allclose(np.bincount(x, W[q]), np.bincount(y, V[q])) for q in V):
                        bad.append(f"{k} map {r}: district totals changed")
                        break
                checked += len(A)
        # (optimized maps can be picked anew: every one of them is in the archive, checked row by row)
        for f in sorted(old_arch.glob("*/*.bin.gz")) if old_arch and old_arch.exists() else []:
            x, y = (np.frombuffer(gzip.open(g).read(), np.uint16) for g in (f, arch / f.relative_to(old_arch)))
            if x.size % n0:
                continue
            if y.size % n or y.size // n < x.size // n0:
                bad.append(f"archive {f.name}: maps missing")
                continue
            for a, b in zip(x.reshape(-1, n0), y.reshape(-1, n)):
                if any(not np.allclose(np.bincount(a, W[q]), np.bincount(b, V[q])) for q in V):
                    bad.append(f"archive {f.name}: district totals changed")
                    break
            checked += x.size // n0
    for nm, b4, src in earlier_maps(code, "congress", S.E.get("congress", {})):  # each other plan: its populations by Census block, to the person
        if not src.get("baf"):
            continue
        d = np.array(b4["district"])
        got = np.bincount(d, V["pop"])[1:]
        baf = read_baf(fs.ROOT / src["baf"]).set_index("block")["district"]
        want = S.bl.groupby(S.bl.GEOID20.map(baf).astype("Int64"))["POP20"].sum()
        # (allowed: people in blocks on a precinct line, counted with the precinct on the other side)
        line = np.bincount(d, V["pop"] - np.bincount(S.unit, S.pop, minlength=n), minlength=len(got) + 1)[1:]
        off = max(abs(got[int(k) - 1] - v - line[int(k) - 1]) for k, v in want.items())
        if off > 0:
            bad.append(f"{nm}: district populations off by up to {off:.0f} people")
    cut = {k: (len(in_pieces(A, new, n)), len(A)) for k, A in M.items()}
    split = {k: [b, was.get(k), m] for k, (b, m) in cut.items() if b}
    print(f"[{code}] {n} units, {len(G)} links and borders; open water: {len(open_)}; {checked} maps checked; problems: {'; '.join(map(str, bad[:8])) or 'none'}")
    for k, (b, w, m) in split.items():
        print(f"    {k}: {b} of {m} maps with a district in pieces" + (f" (before: {w})" if w is not None else ""))
    hold = any(k.startswith(("random", "optimized")) for k in split)
    if out:
        out.write_text(json.dumps({"state": code, "units": n, "problems": bad, "maps_in_pieces": split}))
    return 1 if bad else 2 if hold else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir", type=Path)
    ap.add_argument("--old", type=Path)
    ap.add_argument("--archive", type=Path)
    ap.add_argument("--old-archive", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--replaced", nargs="*", default=[], help="chambers whose enacted map was replaced (finish_state.py --plan)")
    a = ap.parse_args()
    sys.exit(main(a.dir.resolve(), a.old, a.archive, a.old_archive, a.json, a.replaced))
