"""No crossing water connections: two districts may not each rely on water links that cross each other.

Districts may connect across water (a state's water contiguity rule). A district's water connection between two of
its land pieces is *necessary* if the district would fall apart without it: removing every water link between those
two pieces disconnects the district's pieces. A map breaks the rule if, for some district's necessary connection,
every link that could provide it crosses a necessary link of another district (e.g. two districts leapfrogging each
other across the Hudson).

Each water link is drawn as the shortest segment between its two precincts' shapes; which pairs cross is computed once
per state and cached in data/build/<STATE>/water_cross.json.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
from collections import defaultdict

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

ROOT = Path(__file__).resolve().parents[2]
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)


def _detour_ok(ln, other, part):
    """Can `ln`'s two ends be joined through the open water `part` without crossing `other`, by a route no longer
    than max(1.5 x its length, its length + 2 km)? Shortest path over a grid of the water near `ln` (the window only
    reaches as far as that limit, so a long way round, e.g. around Long Island, never counts)."""
    import shapely
    L = ln.length
    limit = max(1.5 * L, L + 2000.0)
    (x0, y0), (x1, y1) = shapely.get_coordinates(ln)[[0, -1]]
    r = max(40.0, min(250.0, limit / 60.0))
    reach = (limit - L) / 2 + 2 * r
    xmin, xmax = min(x0, x1) - reach, max(x0, x1) + reach
    ymin, ymax = min(y0, y1) - reach, max(y0, y1) + reach
    xs, ys = np.arange(xmin, xmax, r), np.arange(ymin, ymax, r)
    gx, gy = np.meshgrid(xs, ys)
    zone = shapely.difference(shapely.buffer(part, 2 * r), shapely.buffer(other, r))
    shapely.prepare(zone)
    ok = shapely.contains_xy(zone, gx, gy)
    # ends: the grid cells nearest each end (they sit on the shore, inside the 2r halo around the water)
    def cell(px, py):
        return int(round((py - ymin) / r)), int(round((px - xmin) / r))
    c0, c1 = cell(x0, y0), cell(x1, y1)
    for c in (c0, c1):
        if not (0 <= c[0] < ok.shape[0] and 0 <= c[1] < ok.shape[1]):
            return False
        ok[c] = True
    # shortest distances (8 neighbors, diagonal ~sqrt 2; a cell is revisited whenever a shorter way reaches it)
    # from c0, bounded by the limit
    from collections import deque
    dist = np.full(ok.shape, np.inf)
    dist[c0] = 0.0
    q = deque([c0])
    steps = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0), (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]
    while q:
        i, j = q.popleft()
        d = dist[i, j]
        for di, dj, w in steps:
            a_, b_ = i + di, j + dj
            if 0 <= a_ < ok.shape[0] and 0 <= b_ < ok.shape[1] and ok[a_, b_]:
                nd = d + w * r
                if nd < dist[a_, b_] and nd <= limit:
                    dist[a_, b_] = nd
                    q.append((a_, b_))
    return bool(np.isfinite(dist[c1]))


def crossing_pairs_from(edges, lines, parts):
    """Pairs of water links that cross ([k1, k2], graph edge indices). `lines`: {edge: its line (road, ferry route,
    shortest line)}, `parts`: the open-water polygons (projected). Topology, not straight lines: two links across
    one body of water are forced to cross only when their four ends alternate around its shore (a1, a2, b1, b2);
    otherwise a route through the water avoids the crossing -- if it's not much longer (_detour_ok). Ends on an
    island inside the body can be routed around, so links touching one never count as crossing."""
    import shapely
    pairs = []
    lines = {k: ln for k, ln in lines.items() if ln is not None and ln.length > 0}
    for k, ln in list(lines.items()):  # (a link drawn in several pieces: merged, else its longest piece)
        if ln.geom_type != "LineString":
            m = shapely.line_merge(shapely.union_all([q for q in shapely.get_parts(ln) if q.geom_type in ("LineString", "LinearRing")]))
            parts_ = [q for q in shapely.get_parts(m) if q.geom_type in ("LineString", "LinearRing")]
            if parts_:
                lines[k] = max(parts_, key=lambda q: q.length)
            else:
                del lines[k]
    if not lines or not parts:
        return pairs
    tree = shapely.STRtree(parts)
    pos = {}
    for k, ln in lines.items():
        mid = ln.interpolate(0.5, normalized=True)
        hit = tree.query(mid, predicate="dwithin", distance=200.0)
        if not len(hit):
            continue
        pi = int(hit[np.argmin(shapely.distance(np.asarray(parts, dtype=object)[hit], mid))])
        ring = shapely.LinearRing(parts[pi].exterior.coords)
        ends = [shapely.Point(c) for c in shapely.get_coordinates(ln)[[0, -1]]]
        holes = [shapely.LinearRing(h.coords) for h in parts[pi].interiors]
        if any(min((shapely.distance(e, h) for h in holes), default=1e18) < shapely.distance(e, ring) for e in ends):
            continue  # an end on an island inside the body
        t = sorted(ring.project(e) / ring.length for e in ends)
        pos[k] = (pi, t[0], t[1])
    items = list(pos.items())
    for x in range(len(items)):
        k, (pi, a0, a1) = items[x]
        for y in range(x + 1, len(items)):
            k2, (pj, b0, b1) = items[y]
            if pi != pj or {edges[k][0], edges[k][1]} & {edges[k2][0], edges[k2][1]}:
                continue  # other bodies of water, or links meeting at a precinct
            if (a0 < b0 < a1 < b1) or (b0 < a0 < b1 < a1):
                pairs.append([int(k), int(k2)])  # forced to cross
            elif lines[k].intersects(lines[k2]) and not (_detour_ok(lines[k], lines[k2], parts[pi]) or
                                                         _detour_ok(lines[k2], lines[k], parts[pi])):
                pairs.append([int(k), int(k2)])  # avoidable only by a long way round
    return pairs


def crossing_pairs(code, edges, land):
    """{water edge index: set of water edge indices it crosses} (cached)."""
    cache = BUILD_ROOT / code / "water_cross.json"
    water = [k for k in range(len(edges)) if not land[k]]
    lf = WEB_ROOT / code / "links.json"
    links_sig = int(lf.stat().st_mtime) if lf.exists() else 0
    if cache.exists():
        c = json.loads(cache.read_text())
        if c.get("n_edges") == len(edges) and c.get("water") == water and c.get("links_sig", 0) == links_sig:
            out = defaultdict(set)
            for a, b in c["pairs"]:
                out[a].add(b); out[b].add(a)
            return out
    import geopandas as gpd
    import shapely
    from states import STATES
    pairs = []
    if water:
        crs = STATES[code]["crs"]
        g = gpd.read_file(BUILD_ROOT / code / "tiles_precincts.geojsonl", engine="pyogrio").sort_values("pid")
        geoms = g.to_crs(crs).geometry.values
        plf = WEB_ROOT / code / "piece_links.json"
        piece_links = json.loads(plf.read_text()) if plf.exists() else {}
        links = json.loads(lf.read_text()) if lf.exists() else {}
        def line_of(k):
            if str(k) in piece_links:
                return shapely.LineString(piece_links[str(k)])
            if str(k) in links and len(links[str(k)]["seg"]) >= 2:
                return gpd.GeoSeries([shapely.LineString(links[str(k)]["seg"])], crs=4326).to_crs(crs).values[0]
            return shapely.shortest_line(geoms[edges[k][0]], geoms[edges[k][1]])
        lines = {k: line_of(k) for k in water}
        lines = {k: ln for k, ln in lines.items() if ln.length > 0}  # (water through owned water: no crossing)
        # open water: Census water blocks outside every precinct (with its owned water)
        b = gpd.read_file(f"zip://{ROOT / 'data/raw' / code / 'blocks.zip'}", columns=["ALAND20"], engine="pyogrio")
        b = b[b.ALAND20.astype(float) == 0].to_crs(crs)
        open_w = shapely.difference(shapely.union_all(shapely.buffer(b.geometry.values, 5.0)),
                                    shapely.union_all(shapely.buffer(shapely.make_valid(geoms), 0.0)))
        parts = [pt for pt in shapely.get_parts(open_w) if pt.area > 1e4]
        pairs = crossing_pairs_from(edges, lines, parts)
    cache.write_text(json.dumps({"n_edges": len(edges), "water": water, "links_sig": links_sig, "pairs": pairs}))
    out = defaultdict(set)
    for a, b in pairs:
        out[a].add(b); out[b].add(a)
    return out


class Flagged(set):
    """Edges no district may rely on (a set), plus `over`: {water link: precincts it passes over} -- a district may
    not rely on a link that passes over another district's land or water (build: links.json)."""
    over = {}


def piece_land_edges(code):
    """Graph edges that run through a separate land piece of a precinct (build: piece_land_edges.json), with the
    water links' passed-over precincts (links.json) for the "not over another district" rule."""
    f = WEB_ROOT / code / "piece_land_edges.json"
    out = Flagged(json.loads(f.read_text()) if f.exists() else [])
    lf = WEB_ROOT / code / "links.json"
    if lf.exists():
        out.over = {int(k): v["over"] for k, v in json.loads(lf.read_text()).items() if v.get("over")}
    return out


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
