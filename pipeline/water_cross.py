"""No crossing water connections: two districts may not each rely on water links that cross each other.

Districts may connect across water (a state's water contiguity rule). A district's water connection between two of
its land pieces is *necessary* if the district would fall apart without it: removing every water link between those
two pieces disconnects the district's pieces. A map breaks the rule if, for some district's necessary connection,
every link that could provide it crosses a necessary link of another district (e.g. two districts leapfrogging each
other across the Hudson).

Each water link is drawn as the shortest segment between its two precincts' shapes; which pairs cross is computed once
per state and cached in data/build/<STATE>/water_cross.json.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).parent))
ROOT = Path(__file__).resolve().parents[1]


def crossing_pairs(code, edges, land):
    """{water edge index: set of water edge indices it crosses} (cached)."""
    cache = ROOT / "data/build" / code / "water_cross.json"
    water = [k for k in range(len(edges)) if not land[k]]
    if cache.exists():
        c = json.loads(cache.read_text())
        if c.get("n_edges") == len(edges) and c.get("water") == water:
            out = defaultdict(set)
            for a, b in c["pairs"]:
                out[a].add(b); out[b].add(a)
            return out
    import geopandas as gpd
    import shapely
    from states import STATES
    pairs = []
    if water:
        g = gpd.read_file(ROOT / "data/build" / code / "tiles_precincts.geojsonl", engine="pyogrio").sort_values("pid")
        geoms = g.to_crs(STATES[code]["crs"]).geometry.values
        # links through a precinct's piece across water use the gap between its pieces (build: piece_links.json)
        plf = ROOT / "web/public/data" / code / "piece_links.json"
        piece_links = json.loads(plf.read_text()) if plf.exists() else {}
        segs = [shapely.LineString(piece_links[str(k)]) if str(k) in piece_links
                else shapely.shortest_line(geoms[edges[k][0]], geoms[edges[k][1]]) for k in water]
        tree = shapely.STRtree(segs)
        for i, k in enumerate(water):
            for j in tree.query(segs[i], predicate="intersects"):
                if j <= i:
                    continue
                k2 = water[j]
                if {edges[k][0], edges[k][1]} & {edges[k2][0], edges[k2][1]}:
                    continue  # links sharing a precinct meet at it; that is not a crossing
                inter = shapely.intersection(segs[i], segs[j])
                if not inter.is_empty and segs[i].length > 0 and segs[j].length > 0:
                    pairs.append([int(k), int(k2)])
    cache.write_text(json.dumps({"n_edges": len(edges), "water": water, "pairs": pairs}))
    out = defaultdict(set)
    for a, b in pairs:
        out[a].add(b); out[b].add(a)
    return out


def piece_land_edges(code):
    """Graph edges that run through a separate land piece of a precinct (build: piece_land_edges.json)."""
    f = ROOT / "web/public/data" / code / "piece_land_edges.json"
    return set(json.loads(f.read_text())) if f.exists() else set()


def necessary_links(a, ea, eb, land, water_idx):
    """{district: [[edge indices providing one necessary connection between two of its land pieces], ...]}."""
    n = len(a)
    same = land & (a[ea] == a[eb])
    _, piece = connected_components(coo_matrix((np.ones(int(same.sum())), (ea[same], eb[same])), shape=(n, n)),
                                    directed=False)
    by_d = defaultdict(lambda: defaultdict(list))  # district -> (piece, piece) -> water edges
    for k in water_idx:
        u, v = ea[k], eb[k]
        if a[u] == a[v] and piece[u] != piece[v]:
            key = (min(piece[u], piece[v]), max(piece[u], piece[v]))
            by_d[int(a[u])][key].append(int(k))
    out = {}
    for d, conn in by_d.items():
        nodes = sorted({x for pr in conn for x in pr})
        need = []
        for pr in conn:  # necessary: without this pair's links, the district's pieces are no longer all connected
            parent = {x: x for x in nodes}

            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x
            for q in conn:
                if q != pr:
                    parent[find(q[0])] = find(q[1])
            if find(pr[0]) != find(pr[1]):
                need.append(conn[pr])
        if need:
            out[d] = need
    return out


def violations(a, ea, eb, land, crosses):
    """Number of necessary connections whose every link crosses a necessary link of another district."""
    if not crosses:
        return 0
    a = np.asarray(a, dtype=np.int64)
    water_idx = [k for k in crosses]  # only links that cross something can matter
    need = necessary_links(a, ea, eb, land, [k for k in range(len(land)) if not land[k]])
    owner = {}
    for d, groups in need.items():
        for grp in groups:
            for k in grp:
                owner[k] = d
    bad = 0
    for d, groups in need.items():
        for grp in groups:
            if all(any(owner.get(k2, d) != d for k2 in crosses.get(k, ())) for k in grp) and \
                    all(k in crosses for k in grp):
                bad += 1
    del water_idx
    return bad
