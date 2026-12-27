"""Finish a built state's precinct shapes in one pass, without a rebuild: cuts, then gaps, then separate pieces; borders,
links, lines, tiles and every saved map rewritten once at the end (user, 2026-12-15: "streamline fills and splits so that no
redundant work is done"; the checks are a step of their own, after everything: pipeline/build/check_state.py).

    .venv/bin/python pipeline/build/finish_state.py FL --dir STAGE --archive STAGE/_archive --subs STAGE/_submissions [--before congress | --other ID]

Shapes, in this order:
 1. Specks (parts without area, under HAIR) are dropped from every unit, before anything can grow them.
 2. --before / --plan CHAMBER, --other ID (states.py OTHER_MAPS: one more U.S. House map of the decade): units the pre-redraw (or enacted) map's lines cut are split along them (add_plan.py's rules).
 3. Gaps: every hole in the state's shape is split among the units around it by equal distance. Open stay: a hole over
    OPEN_AREA and wider than OPEN_WIDTH, and a hole wider than OPEN_WIDTH that is part of a body of water passing both
    limits (USGS NHD: the mouth of Tampa Bay, cut off by precincts that cross the bay; user, 2026-12-15).
 4. Separate pieces (user, 2026-11-30 and 2026-12-15: no two parts of a district may hang together only through a
    precinct's separate pieces): a piece without residents that borders other units goes to the one in its own enacted
    districts (a tie: the longest border); a piece with residents becomes a unit of its own (votes shared by population,
    marked estimated). A piece bordering nobody (an island) stays, and no link runs through it.
 5. Enacted districts in pieces (user, 2026-12-16: Washoe County 7563): a district's empty blocks inside another district's
    unit are normally left there; where a district is in pieces without them, the ones joining it (fewest units, then least
    area) become units of their own, without residents or votes. Saved maps keep the old unit's district there.
Then the graph, from the final shapes: untouched pairs keep their measured borders, touched ones are measured again, borders
first (all drawn), then links over water. Last, bridges, ferries and water links are looked for on the final shapes with the
build's own rules (missing_links.py; user, 2026-12-15), and a unit left without any connection gets a link to the nearest unit.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import gzip
import json
import re
from collections import defaultdict

from states import BEFORE_REDRAW, OTHER_MAPS, STATES, earlier_maps  # noqa: E402  (first: the memory cap)

import geopandas as gpd  # noqa: E402
import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import mapping, shape  # noqa: E402

from add_plan import _areal, _overlap, _tippecanoe, map_hashes, piece_names, plan_blocks, plan_cuts  # noqa: E402
from missing_links import find as find_links  # noqa: E402
from build_state import MIN_SHARED, OPEN_AREA, OPEN_WIDTH, SNAP_TOL, _polygonal, _wider_than  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
KEEP_LINKS = False  # --keep-links: old links between units a little apart stay (saved maps rely on them)
HAIR = 0.01 ** 2  # m2 (no area at the 0.01 m grid shapes are repaired on)
MIN_GAP_M2 = 1.0  # (the build's own speck size: zero-area noise)
EMPTY = shapely.Polygon()


# ---------------------------------------------------------------- reading and measuring
def load(d, crs, n):
    geom = np.full(n, None, dtype=object)
    for line in open(Path(d) / "tiles_precincts.geojsonl"):
        f = json.loads(line)
        k, g = f["properties"]["pid"], shape(f["geometry"])
        geom[k] = g if geom[k] is None else shapely.union_all([geom[k], g])
    geom[[g is None for g in geom]] = EMPTY
    geom = gpd.GeoSeries(geom, crs=4326).to_crs(crs).values.to_numpy().copy()
    # (broken outlines repaired first: a pinhole without area would look like a gap no filling can close)
    for i in np.flatnonzero(~shapely.is_valid(geom)):
        geom[i] = _areal(geom[i])
    return geom


def _near(a, b, pad=2.0):
    """The boundaries of a and b inside their common box (whole outlines of big coastal units take seconds per pair)."""
    x0, y0, x1, y1 = shapely.bounds(a)
    u0, v0, u1, v1 = shapely.bounds(b)
    box = max(x0, u0) - pad, max(y0, v0) - pad, min(x1, u1) + pad, min(y1, v1) + pad
    if not (box[0] < box[2] and box[1] < box[3]):
        return None, None
    return tuple(shapely.clip_by_rect(shapely.boundary(g), *box) for g in (a, b))


def _sides(a, b):
    la, lb = _near(a, b)
    if la is None or la.is_empty or lb.is_empty:
        return EMPTY, EMPTY
    return (shapely.intersection(la, shapely.buffer(lb, SNAP_TOL)), shapely.intersection(lb, shapely.buffer(la, SNAP_TOL)))


def border_len(a, b):
    """Shared border length, both sides averaged (as build_state.build_adjacency measures it)."""
    x, y = _sides(a, b)
    return float(shapely.length(x) + shapely.length(y)) / 2


def border_line(a, b):
    """The border as a line to draw: the longer of the two sides, merged."""
    x, y = _sides(a, b)
    s = x if shapely.length(x) >= shapely.length(y) else y
    ls = [q for q in shapely.get_parts(s) if q.geom_type == "LineString" and not q.is_empty]
    return shapely.line_merge(shapely.MultiLineString(ls)) if ls else shapely.LineString()


# ---------------------------------------------------------------- gaps
def closed_shape(geoms):
    """The state's shape as the outline layer draws it: hairline slits between units closed (build_state.write_tiles)."""
    return shapely.buffer(shapely.union_all(shapely.buffer(geoms, 1.0, quad_segs=2)), -1.0, quad_segs=2)


def outline_of(closed):
    return shapely.MultiLineString([r for p in shapely.get_parts(closed) for r in [p.exterior, *p.interiors]])


class Water:
    """The USGS water bodies of a state, read only if a hole needs them."""

    def __init__(self, code, crs):
        self.code, self.crs, self.known = code, crs, {}

    def features(self, box):
        import zipfile
        from build_state import NHD_WATER_FTYPES, fetch
        nm = STATES[self.code]["name"].replace(" ", "_")
        z = fetch(f"https://prd-tnm.s3.amazonaws.com/StagedProducts/Hydrography/NHD/State/Shape/NHD_H_{nm}_State_Shape.zip",
                  ROOT / "data/raw" / self.code / "nhd" / f"NHD_H_{nm}_State_Shape.zip")
        with zipfile.ZipFile(z) as zz:
            layers = sorted(x for x in zz.namelist() if re.match(r"Shape/(NHDWaterbody|NHDArea)(_\d+)?\.shp$", x))
        bb = tuple(gpd.GeoSeries([box], crs=self.crs).to_crs(4269).total_bounds)
        out, typ = [], []
        for lyr in layers:
            g = gpd.read_file(f"zip://{z}!{lyr}", columns=["ftype"], engine="pyogrio", bbox=bb)
            g = g[g.ftype.isin(NHD_WATER_FTYPES)]
            out += shapely.make_valid(shapely.force_2d(g.to_crs(self.crs).geometry.values)).tolist()
            typ += g.ftype.tolist()
        return np.array(out, dtype=object), np.array(typ)

    def open_body(self, hole):
        """Is this hole part of a body of water over OPEN_AREA and wider than OPEN_WIDTH? A lake: the one feature it
        lies in. Sea, bay and estuary features: all that touch one another (the sea has no edge between them)."""
        from build_state import NHD_SEA_FTYPES
        key = tuple(round(v, -2) for v in hole.bounds)
        if key not in self.known:
            geo, typ = self.features(hole)
            a = np.array([_overlap(g, hole) for g in geo]) if len(geo) else np.zeros(0)
            ok = False
            if len(a) and a.max() > 0:
                k = int(a.argmax())
                sea = np.isin(typ, NHD_SEA_FTYPES)
                body = geo[k]
                if sea[k]:
                    g = geo[sea & (a > 0)]
                    body = max(shapely.get_parts(shapely.union_all(shapely.buffer(g, 1.0))), key=lambda q: _overlap(q, hole))
                ok = bool(shapely.area(body) > OPEN_AREA and _wider_than(body, OPEN_WIDTH))
            self.known[key] = ok
        return self.known[key]


def holes(closed, water):
    """(holes to fill, holes left open)."""
    fill_, open_ = [], []
    for p in shapely.get_parts(closed):
        for r in p.interiors:
            h = shapely.Polygon(r)
            if h.area <= MIN_GAP_M2:
                continue
            wide = h.area > np.pi * (OPEN_WIDTH / 2) ** 2 and _wider_than(h, OPEN_WIDTH)
            (open_ if wide and (h.area > OPEN_AREA or water.open_body(h)) else fill_).append(h)
    return fill_, open_


def fill_gaps(geom, water, rounds=3):
    """Splits every gap among the units around it; geom is changed in place. Returns (gaps, area, open holes, closed shape)."""
    from water_display import voronoi_pieces
    n = area = 0
    closed = closed_shape(geom)
    hs, open_ = holes(closed, water)
    for k in range(rounds + 1):  # (later passes only for crumbs the first split left)
        if not hs:
            break
        last = k == rounds  # (what three splits leave: given whole)
        tree, adds = shapely.STRtree(geom), {}
        for h in hs:
            reach = shapely.buffer(h, 2.0, quad_segs=2)  # (the rim the closing hid, up to the units' own edges)
            near = tree.query(reach, predicate="intersects")
            gap = _polygonal(shapely.make_valid(shapely.difference(reach, shapely.union_all(geom[near]))))
            for piece in shapely.get_parts(gap):
                if piece.is_empty or piece.area <= 0:
                    continue
                around = tree.query(piece, predicate="dwithin", distance=1.0).tolist()
                if not around:
                    continue
                split = voronoi_pieces(piece, geom, around, 100.0)
                if last or not split:  # (too small or thin to split: whole, to the unit it borders most)
                    rim = shapely.buffer(piece, 1.0)
                    split = {max(around, key=lambda i: shapely.length(shapely.intersection(shapely.boundary(geom[i]), rim))): piece}
                for i, w in split.items():
                    adds.setdefault(i, []).append(w)
            n += 1
            area += h.area
        for i, ws in adds.items():
            # (joined through a hair's width, so a piece meeting its unit at rounding distance leaves no new slit)
            geom[i] = _polygonal(shapely.make_valid(shapely.union_all(
                [geom[i], *[shapely.buffer(w, 0.01, join_style="mitre") for w in ws]])))
        closed = closed_shape(geom)
        hs, open_ = holes(closed, water)
    return n, area, open_, closed, hs


# ---------------------------------------------------------------- separate pieces
def pieces_of(g):
    """A unit's pieces: parts sharing a real border (>= MIN_SHARED, a hairline slit between them) count as one."""
    ps = [q for q in shapely.get_parts(g) if q.geom_type == "Polygon" and q.area >= HAIR]
    if len(ps) < 2:
        return ps
    H = nx.Graph()
    H.add_nodes_from(range(len(ps)))
    t = shapely.STRtree(ps)
    i, j = t.query(ps, predicate="dwithin", distance=SNAP_TOL)
    H.add_edges_from((int(a), int(b)) for a, b in zip(i, j) if a < b and border_len(ps[a], ps[b]) >= MIN_SHARED)
    return [shapely.union_all([ps[k] for k in c]) if len(c) > 1 else ps[next(iter(c))] for c in nx.connected_components(H)]


def extra_pieces(geom, pts, pop, unit, only=None):
    """[(unit, piece, its residents, blocks, [(neighbor, border length)...])] for every piece beside a unit's main one (where
    most residents live; none: the largest) that touches another unit."""
    tree, out = shapely.STRtree(geom), []
    multi = [i for i in range(len(geom)) if shapely.get_num_geometries(geom[i]) > 1 and (only is None or i in only)]
    order = np.argsort(unit, kind="stable")
    at = np.searchsorted(unit[order], np.arange(len(geom) + 1))
    for u in multi:
        ps = pieces_of(geom[u])
        if len(ps) < 2:
            continue
        mine = [t for t in order[at[u]:at[u + 1]]]
        hold = [[] for _ in ps]
        arr = np.array(ps, dtype=object)
        for t in mine:
            hold[int(np.argmin(shapely.distance(arr, pts[t])))].append(t)
        res = [int(pop[h].sum()) if h else 0 for h in hold]
        m = max(range(len(ps)), key=lambda k: (res[k], ps[k].area))
        for k, q in enumerate(ps):
            if k == m:
                continue
            nb = [(int(x), border_len(q, geom[x])) for x in tree.query(q, predicate="dwithin", distance=SNAP_TOL) if x != u]
            if nb:
                out.append((u, q, res[k], hold[k], nb))
    return out


def main_parts(S):
    """Each unit's main piece (where most residents live; none: the largest): the only one a link may start from, so none
    runs through a separate island of a unit."""
    out = S.geom.copy()
    order = np.argsort(S.unit, kind="stable")
    at = np.searchsorted(S.unit[order], np.arange(len(out) + 1))
    for u in np.flatnonzero(shapely.get_num_geometries(out) > 1):
        ps = pieces_of(out[u])
        if len(ps) < 2:
            continue
        arr, res = np.array(ps, dtype=object), np.zeros(len(ps))
        for t in order[at[u]:at[u + 1]]:
            res[int(np.argmin(shapely.distance(arr, S.pts[t])))] += S.pop[t]
        out[u] = ps[max(range(len(ps)), key=lambda k: (res[k], ps[k].area))]
    return out


def settle_pieces(S, rounds=12):
    """Step 4 (see the top). Returns (pieces moved, their area, new units)."""
    moved, area, fresh = 0, 0.0, 0
    btree = shapely.STRtree(S.bgeom)
    only, stuck = None, set()
    for _ in range(rounds):  # (a piece can border its neighbor only through another piece)
        todo = sorted(extra_pieces(S.geom, S.pts, S.pop, S.unit, only), key=lambda x: -x[1].area)
        take, give, only, went = defaultdict(list), defaultdict(list), set(), set()
        for u, q, res, blocks, nb in todo:
            key = (u, tuple(round(v, 1) for v in q.bounds))
            if max(ln for _, ln in nb) < MIN_SHARED and (res or key in stuck):
                continue  # (a corner or less: no link and no line runs through it)
            if res:  # residents: a unit of its own
                take[u].append(q)
                S.new_unit(u, q, float(res), blocks)
                fresh += 1
                continue
            over = [(_overlap(q, S.bgeom[t]), int(t)) for t in btree.query(q, predicate="intersects")]
            h = int(S.unit[max(over)[1]]) if over and max(over)[0] > 0 else None
            score = (lambda x: int((S.plans[:, S.root(x)] == S.plans[:, S.root(h)]).sum())) if h is not None and len(S.plans) else (lambda x: 0)
            real = [x for x in nb if x[1] >= MIN_SHARED] or nb
            best = max(real, key=lambda x: (score(x[0]), x[1]))[0]
            if (best, u) in went:  # (two units swapping pieces of one island: the larger piece moves, the other waits)
                only.add(u)
                continue
            went.add((u, best))
            take[u].append(q)
            give[best].append(q)
            S.unit[blocks] = best
            moved += 1
            area += q.area
            stuck.add((best, key[1]))
        if not take:
            break
        for u, qs in take.items():
            left = [p for p in pieces_of(S.geom[u]) if not any(p is q or p.equals(q) for q in qs)]
            S.geom[u] = shapely.union_all(left)
            only.add(u)
        S.geom = np.array(S.geom, dtype=object)
        for x, qs in give.items():
            # (a hair's width into the neighbor, so no slit is left along the shared edge)
            S.geom[x] = _polygonal(shapely.make_valid(shapely.union_all([S.geom[x], *[shapely.buffer(q, 0.01, join_style="mitre") for q in qs]])))
            only.add(x)
        only |= set(range(S.n0, len(S.geom)))
    return moved, area, fresh


# ---------------------------------------------------------------- the state
class State:
    def __init__(self, code, d):
        self.code, self.d, self.crs = code, Path(d), STATES[code]["crs"]
        self.P = json.loads((self.d / "precincts.json").read_text())
        self.n0 = self.P["n"]
        self.geom = load(self.d, self.crs, self.n0)
        self.old = self.geom.copy()
        self.parents = []      # of the new units, in order (a unit, or an earlier new one)
        self.share = []        # their residents by block
        self.new_district = {}  # only for units cut along the plan added now
        self.tag_e = set()      # units of empty blocks cut along an enacted line (step 5)
        bl = gpd.read_file(ROOT / "data/raw" / code / "blocks.zip", columns=["GEOID20", "POP20"], engine="pyogrio").to_crs(self.crs)
        self.bl, self.bgeom, self.pop = bl, bl.geometry.values.to_numpy(), bl.POP20.values.astype(float)
        self.pts = shapely.point_on_surface(self.bgeom)
        t = shapely.STRtree(self.geom)
        self.unit = np.full(len(bl), -1)
        bi, ui = t.query(self.pts, predicate="within")
        self.unit[bi] = ui
        miss = self.unit < 0
        self.unit[miss] = t.nearest(self.pts[miss])  # (a point on a border or outside every shape)
        self.E = json.loads((self.d / "enacted.json").read_text())
        self.plans = np.array([e["district"] for ch, c in self.E.items() for e in (c, *(x[1] for x in earlier_maps(code, ch, c))) if e.get("district")])

    def root(self, x):
        while x >= self.n0:
            x = self.parents[x - self.n0]
        return x

    def new_unit(self, parent, shape_, residents, blocks, district=None):
        k = len(self.geom)
        self.geom = np.append(self.geom, np.array([None], dtype=object))
        self.geom[k] = shape_
        self.parents.append(int(parent))
        self.share.append(residents)
        self.unit[blocks] = k
        if district is not None:
            self.new_district[k] = district
        return k


# ---------------------------------------------------------------- enacted districts in pieces
def live_pairs(S):
    """The connections a district may use on the shapes as they are now: the files' own between untouched units (and every
    link over water), measured again for the others."""
    rd = lambda f, e: json.loads((S.d / f).read_text()) if (S.d / f).exists() else e  # noqa: E731
    G, barred, n0 = rd("graph.json", []), set(rd("piece_land_edges.json", [])), S.n0
    hidden = {(min(p), max(p)) for p in rd("lake_borders.json", {"pairs": []})["pairs"]} - {(min(a, b), max(a, b)) for a, b, _ in G}
    off = {(min(G[e][:2]), max(G[e][:2])) for e in barred}
    touched = {i for i in range(n0) if S.old[i] is not S.geom[i]} | set(range(n0, len(S.geom)))
    out = {(min(a, b), max(a, b)) for a, b, ln in G if ln <= 0 or not (a in touched or b in touched)} - off
    tree = shapely.STRtree(S.geom)
    for a in touched:
        if S.geom[a].is_empty:
            continue
        for b in tree.query(S.geom[a], predicate="dwithin", distance=SNAP_TOL):
            k = (min(a, int(b)), max(a, int(b)))
            if k[0] != k[1] and k not in out and k not in off and joins(S, S.geom[k[0]], S.geom[k[1]], S.root(k[0]), S.root(k[1]), hidden):
                out.add(k)
    return out, hidden


def joins(S, g, h, u, v, hidden):
    """Whether two shapes (of the units u and v) get a connection: a shared border, under the rules rebuild_graph follows."""
    if (min(u, v), max(u, v)) in hidden:
        return False
    st, ln = STATES[S.code], border_len(g, h)
    cf = st.get("corner_fraction", 0.0)
    return ln >= MIN_SHARED and not (cf and ln < min(cf * min(shapely.length(g), shapely.length(h)), st.get("corner_max_m", 200.0)))


def own_districts(S, plans, units):
    """New units with residents: the district most of their own residents are in, in every map that doesn't have them yet
    (plans: (district of each block, {unit: district}))."""
    for x in units:
        mine = np.flatnonzero((S.unit == x) & (S.pop > 0))
        for block, dist in plans:
            in_ = mine[np.asarray(block)[mine] > 0]
            if x not in dist and len(in_):
                dist[x] = int(np.bincount(np.asarray(block)[in_], S.pop[in_]).argmax())


def join_enacted(S, plans, say):
    """Step 5 (see the top). plans: {name: (district of each block (-1: none), {unit: district})}, the second one complete for
    the units there are and extended here. Returns (units cut, empty units given to the district, districts still in pieces)."""
    cut, given, left = 0, 0, []
    # (2026-12-27; new units took their parent's district, which left North Carolina's District 12 in two parts)
    own_districts(S, plans.values(), range(S.n0, len(S.geom)))
    for name, (bd, dist) in plans.items():
        tried = set()
        while True:
            for x in range(len(S.geom)):
                if x not in dist:
                    dist[x] = dist[S.parents[x - S.n0]]
            pairs, hidden = live_pairs(S)
            H = nx.Graph()
            H.add_nodes_from(x for x in range(len(S.geom)) if not S.geom[x].is_empty)
            H.add_edges_from(k for k in pairs if dist[k[0]] == dist[k[1]])
            comp = defaultdict(list)
            for c in nx.connected_components(H):
                comp[dist[next(iter(c))]].append(c)
            todo = [x for x in sorted(comp) if x > 0 and len(comp[x]) > 1 and x not in tried]
            if not todo:
                left += [(name, int(x), len(c)) for x, c in sorted(comp.items()) if x > 0 and len(c) > 1]
                break
            x = todo[0]
            tried.add(x)
            people = np.bincount(S.unit, S.pop, minlength=len(S.geom))
            parts = sorted(comp[x], key=lambda c: -sum(people[list(c)]))
            # its empty blocks inside other districts' units, by connected area
            cand = []  # (unit, shape, blocks)
            free = (bd == x) & (S.pop == 0) & np.array([dist[int(u)] != x for u in S.unit])
            for u in np.unique(S.unit[free]):
                bs = np.flatnonzero(free & (S.unit == u))
                try:
                    g = shapely.intersection(S.geom[u], shapely.union_all(S.bgeom[bs]))
                except shapely.errors.GEOSException:
                    g = shapely.intersection(_areal(S.geom[u]), _areal(shapely.union_all(S.bgeom[bs])), grid_size=0.01)
                ps = pieces_of(g)
                if ps:
                    own = np.array([int(np.argmin(shapely.distance(np.array(ps, dtype=object), S.pts[b]))) for b in bs])
                    cand += [(int(u), q, bs[own == j]) for j, q in enumerate(ps)]
            # connections among the parts and the empty areas
            F, m = nx.Graph(), len(parts)
            F.add_nodes_from(range(m + len(cand)))
            shapes = np.array([c[1] for c in cand], dtype=object)
            tree, part_of = shapely.STRtree(S.geom), {u: j for j, c in enumerate(parts) for u in c}
            for j, (u, q, _) in enumerate(cand):
                for v in tree.query(q, predicate="dwithin", distance=SNAP_TOL):
                    v = int(v)
                    if v in part_of and not F.has_edge(part_of[v], m + j) and joins(S, q, S.geom[v], S.root(u), S.root(v), hidden):
                        F.add_edge(part_of[v], m + j)
                for k in shapely.STRtree(shapes).query(q, predicate="dwithin", distance=SNAP_TOL):
                    if k > j and (cand[k][0] == u and border_len(q, shapes[k]) >= MIN_SHARED
                                  or cand[k][0] != u and joins(S, q, shapes[k], S.root(u), S.root(cand[k][0]), hidden)):
                        F.add_edge(m + j, m + int(k))
            # the parts joined one after another to the main one, each by the fewest units, then the least area
            whole = float(sum(shapely.area(shapes))) + 1.0
            use, done = set(), {0}
            cost = lambda a, b, _: 0.0 if b < m or b - m in use else 1.0 + shapely.area(shapes[b - m]) / whole  # noqa: E731
            while len(done) < m:
                far, path = nx.multi_source_dijkstra(F, done | {m + j for j in use}, weight=cost)
                near = [p for p in range(m) if p not in done and p in far]
                if not near:
                    break
                p = min(near, key=far.get)
                done |= {v for v in path[p] if v < m}
                use |= {v - m for v in path[p] if v >= m}
            for j in sorted(use):
                u, q, bs = cand[j]
                try:
                    rest = shapely.difference(S.geom[u], q)
                except shapely.errors.GEOSException:
                    rest = shapely.difference(_areal(S.geom[u]), _areal(q), grid_size=0.01)
                if people[u] == 0 and shapely.area(shapely.buffer(rest, -0.02, join_style="mitre")) < MIN_GAP_M2:
                    dist[u] = x  # (the whole unit is the district's empty land)
                    given += 1
                    say(f"{name} {x}: {S.P['geoid'][u] if u < S.n0 else 'new unit ' + str(u)} (no residents) given to it whole")
                    continue
                S.geom[u] = _polygonal(shapely.make_valid(rest))
                k = S.new_unit(u, q, 0.0, bs)
                S.tag_e.add(k)
                dist[k] = x
                cut += 1
                say(f"{name} {x}: {len(bs)} empty blocks ({q.area / 1e6:.3f} km²) of {S.P['geoid'][S.root(u)]} now a unit of their own")
    return cut, given, left


def rebuild_graph(S, g_cut, g_fill, pop):
    """The graph from the final shapes. Returns (edges, number of borders, lines, old edge -> new, water, display pairs)."""
    st, d, P, geom, n0, n = STATES[S.code], S.d, S.P, S.geom, S.n0, len(S.geom)
    rd = lambda f, e: json.loads((d / f).read_text()) if (d / f).exists() else e  # noqa: E731
    G = rd("graph.json", [])
    lb = rd("lake_borders.json", {"offset": len(G), "pairs": []})
    nt = P.get("n_tile_edges", lb["offset"])
    water, links = set(rd("water_edges.json", [])), {int(k): v for k, v in rd("links.json", {}).items()}
    key = lambda a, b: (min(int(a), int(b)), max(int(a), int(b)))  # noqa: E731
    size = lambda a, b: (shapely.area(a), shapely.length(a)) != (shapely.area(b), shapely.length(b))  # noqa: E731
    changed = {i for i in range(n0) if S.old[i] is not geom[i] and size(S.old[i], geom[i])} | set(range(n0, n))
    old_ln, was_water, first = {}, set(), {}
    for e, (a, b, ln) in enumerate(G):
        k = key(a, b)
        first.setdefault(k, e)
        if ln > 0:
            old_ln.setdefault(k, ln)  # (a pair listed twice counts once)
        if e in water:
            was_water.add(k)
    hidden = {key(a, b) for a, b in lb["pairs"]} - set(first)  # (borders the build gave a line but no link)
    line_of = {}  # old drawn lines by pair
    for x in open(d / "tiles_edges.geojsonl"):
        f = json.loads(x)
        e = f["properties"]["eid"]
        j = e - lb["offset"]
        k = key(*G[e][:2]) if e < nt else key(*lb["pairs"][j]) if 0 <= j < len(lb["pairs"]) else None
        if k is not None:
            line_of.setdefault(k, f["geometry"])
    # an old line with a part away from its two units (left by an earlier cut): drawn again
    ks = [k for k in line_of if (k in old_ln or k in hidden) and k[0] not in changed and k[1] not in changed]
    own, mid = [], []
    for j, L in enumerate(gpd.GeoSeries([shape(line_of[k]) for k in ks], crs=4326).to_crs(S.crs).values if ks else []):
        for q in shapely.get_parts(L):
            own.append(j)
            mid.append(q.interpolate(0.5, normalized=True))
    stray = set()
    if mid:
        own, mid = np.array(own), np.array(mid, dtype=object)
        for side in (0, 1):
            away = shapely.distance(geom[[ks[j][side] for j in own]], mid) > 2 * SNAP_TOL
            stray |= {ks[j] for j in own[away]}
    shp = lambda A, i: A[i] if i < len(A) else EMPTY  # noqa: E731
    tree = shapely.STRtree(geom)
    cf, cmax = st.get("corner_fraction", 0.0), st.get("corner_max_m", 200.0)
    border, shown, wet, redraw, stats = {}, set(), set(), {}, defaultdict(int)
    barred = {key(*G[e][:2]) for e in rd("piece_land_edges.json", [])}
    cut = {S.root(x) for x in range(n0, n)} | set(range(n0, n))  # (units with a new piece: their links are measured again)
    stats["stray lines drawn again"] = len(stray)
    for k, ln in old_ln.items():  # borders between untouched units: as they were
        if not (k[0] in changed or k[1] in changed):
            if not (KEEP_LINKS and k not in barred) and geom[k[0]].distance(geom[k[1]]) > SNAP_TOL:
                stats["borders between units apart dropped"] += 1
                continue
            border[k] = ln
            if k in stray:
                redraw[k] = True
            if k in was_water:
                wet.add(k)
    for k in hidden:
        if not (k[0] in changed or k[1] in changed):
            if k in stray:
                if border_len(geom[k[0]], geom[k[1]]) < MIN_SHARED:
                    continue  # (a line left from an earlier cut, between units that meet at a corner: dropped)
                redraw[k] = True
            shown.add(k)
    for a in sorted(changed):
        if geom[a].is_empty:
            continue
        for b in tree.query(geom[a], predicate="dwithin", distance=SNAP_TOL):
            k = key(a, b)
            if int(b) == a or k in border or k in redraw:
                continue
            after = border_len(geom[k[0]], geom[k[1]])
            was = old_ln.get(k)
            if was is not None:
                before = border_len(S.old[k[0]], S.old[k[1]])
                # (2026-12-19, user: a piece cut along a line keeps a link only where it still shares a real border;
                # water and island links (no shared border) keep theirs. Corner links had kept 0.1 m and let districts cross)
                if after >= MIN_SHARED or k in was_water or not was or KEEP_LINKS and k not in barred and not cut & set(k):
                    border[k] = round(max(0.1, was + after - before), 1)
                    redraw[k] = True
                    if k in was_water:
                        wet.add(k)
                continue
            if after < MIN_SHARED:
                continue
            redraw[k] = True
            up = key(S.root(k[0]), S.root(k[1]))
            if up in hidden or (cf and after < min(cf * min(shapely.length(geom[k[0]]), shapely.length(geom[k[1]])), cmax)):
                shown.add(k)  # (a line, no link: as the build left this pair out, or a corner under the state's rule)
                stats["lines without a link"] += 1
                continue
            border[k] = round(after, 1)
            stats["new borders"] += 1
            # water border? cut from one; or made by filling water, in a state that tracks water borders
            if up in was_water or (water and k[1] < len(g_fill) and border_len(shp(g_fill, k[0]), shp(g_fill, k[1])) >= MIN_SHARED
                                   and border_len(shp(g_cut, k[0]), shp(g_cut, k[1])) < MIN_SHARED):
                wet.add(k)
    # pairs sharing a border the files never had: a line without a link (a link over water between them: a border, below)
    linked = {key(a, b) for a, b, ln in G if ln <= 0}
    i, j = tree.query(geom, predicate="dwithin", distance=SNAP_TOL)
    for a, b in zip(i[i < j].tolist(), j[i < j].tolist()):
        k = (a, b)
        if k in border or k in shown or k in redraw or a in changed or b in changed:
            continue
        ln = border_len(geom[a], geom[b])
        if ln >= MIN_SHARED:
            redraw[k] = True
            if k in linked:
                border[k] = round(ln, 1)
            else:
                shown.add(k)
                stats["missing lines added"] += 1
    # links over water: between the pieces at their ends
    kids = defaultdict(list)
    for x in range(n0, n):
        kids[S.root(x)].append(x)
    link, to4 = {}, None
    for e, (a, b, ln) in enumerate(G):
        if ln > 0:
            continue
        fa, fb = [a, *kids[a]], [b, *kids[b]]
        if (a in changed or b in changed) and len(fa) + len(fb) > 2:
            seg = links.get(e, {}).get("seg")
            if seg and len(seg) > 1:
                to4 = gpd.GeoSeries([shapely.Point(seg[0]), shapely.Point(seg[-1])], crs=4326).to_crs(S.crs).values
                pa, pb = to4[0], to4[1]
                if geom[a].distance(pa) + geom[b].distance(pb) > geom[a].distance(pb) + geom[b].distance(pa):
                    pa, pb = pb, pa
                a, b = min(fa, key=lambda x: geom[x].distance(pa)), min(fb, key=lambda x: geom[x].distance(pb))
            else:
                a, b = min(((x, y) for x in fa for y in fb if x != y), key=lambda t: geom[t[0]].distance(geom[t[1]]))
        k = key(a, b)
        if k in border:
            stats["links now real borders"] += 1
            if e in water:
                wet.add(k)
        elif k not in link:
            link[k] = e
    # bridges, ferries and water links, looked for on the final shapes (user, 2026-12-15): two units that touched only through
    # a piece that has gone to a neighbor no longer do, and the build had no reason to look for a bridge between them
    near_link, near_kind = {}, {}
    found, _ = find_links(S.code, geom, main_parts(S), pop, P["geoid"] + [""] * (n - n0), list(P["county"]) + [P["county"][S.root(x)] for x in range(n0, n)],
                          [[*k, v] for k, v in border.items()] + [[*k, 0.0] for k in link])
    for kind, a, b, line in found:
        k = key(a, b)
        if k not in border and k not in link:
            near_link[k], near_kind[k] = line, kind
            stats[f"{kind} links added"] += 1
    # a unit (an island whose shore pieces went to their neighbors) without any connection: over the water to the nearest
    seen = {x for k in [*border, *link, *near_link] for x in k}
    for u in range(n):
        if u not in seen and not geom[u].is_empty:
            others = [int(x) for x in tree.query_nearest(geom[u], exclusive=True)]
            k = key(u, others[0])
            near_link[k] = shapely.shortest_line(geom[k[0]], geom[k[1]])
            stats["islands linked to the nearest unit"] += 1
    # a group of units cut off the same way (Hilton Head: its link to the mainland ran through a separate piece): the same
    H0, H = nx.Graph(), nx.Graph()
    H0.add_nodes_from(range(n0))
    H0.add_edges_from((a, b) for a, b, _ in G)
    H.add_nodes_from(x for x in range(n) if not geom[x].is_empty)
    H.add_edges_from([*border, *link, *near_link])
    whole = sum(1 for c in nx.connected_components(H0) if any(not geom[x].is_empty for x in c))
    groups = sorted(nx.connected_components(H), key=len)
    while len(groups) > whole:
        g_ = np.array(sorted(groups[0]))
        rest = np.array(sorted(set(H) - groups[0]))
        (i, j), dist = shapely.STRtree(geom[rest]).query_nearest(geom[g_], return_distance=True)
        m = int(np.argmin(dist))
        k = key(g_[i[m]], rest[j[m]])
        near_link[k] = shapely.shortest_line(geom[k[0]], geom[k[1]])
        stats["island groups linked to the nearest unit"] += 1
        H.add_edge(*k)
        groups = sorted(nx.connected_components(H), key=len)
    # numbering: borders first (the old order, then the new ones), then links
    order = sorted((k for k in border if k in first), key=lambda k: first[k]) + sorted(k for k in border if k not in first)
    drawn, undrawn = [], []
    feats = {}
    need = [k for k in [*order, *sorted(shown)] if k in redraw or k not in line_of]
    ls = [border_line(geom[a], geom[b]) for a, b in need]
    wgs = gpd.GeoSeries(ls, crs=S.crs).to_crs(4326).values if ls else []
    fresh = {k: mapping(g) for k, g in zip(need, wgs) if not g.is_empty}
    for k in order:
        f = fresh.get(k) or (line_of.get(k) if k not in redraw else None)
        (drawn if f else undrawn).append(k)
        feats[k] = f
    pairs = [k for k in sorted(shown) if fresh.get(k) or (k not in redraw and line_of.get(k))]
    # (a line across an open lake between units that don't touch: kept, at the pieces along it)
    for k in sorted(hidden | set(line_of)):
        if k in border or k in shown or k in stray or (k[0] not in changed and k[1] not in changed and k in first):
            continue
        if border_len(S.old[k[0]], S.old[k[1]]) >= MIN_SHARED:
            continue  # (a land border that is gone)
        L = gpd.GeoSeries([shape(line_of[k])], crs=4326).to_crs(S.crs).values[0] if k in line_of else None
        if L is None:
            continue
        x, y = min(((x, y) for x in [k[0], *kids[k[0]]] for y in [k[1], *kids[k[1]]]), key=lambda t: max(geom[t[0]].distance(L), geom[t[1]].distance(L)))
        k2 = key(x, y)
        mids = [q.interpolate(0.5, normalized=True) for q in shapely.get_parts(L)]
        if max(geom[u].distance(m) for u in (x, y) for m in mids) <= 2 * SNAP_TOL and k2 not in border and k2 not in pairs:
            pairs.append(k2)
            fresh[k2] = line_of[k]
    edges = [[k[0], k[1], border[k]] for k in drawn] + [[k[0], k[1], border[k]] for k in undrawn]
    edges += [[k[0], k[1], G[e][2]] for k, e in link.items()] + [[k[0], k[1], 0] for k in near_link]
    at = {key(a, b): i for i, (a, b, _) in enumerate(edges)}
    emap = {}
    for e, (a, b, _) in enumerate(G):
        if key(a, b) in at:
            emap[e] = at[key(a, b)]
    for k, e in link.items():
        emap[e] = at[k]
    new_water = sorted({at[k] for k in wet} | {at[k] for k, e in link.items() if e in water} | {at[k] for k in near_link})
    lines = [json.dumps({"type": "Feature", "properties": {"eid": i}, "geometry": feats[k]}) for i, k in enumerate(drawn)]
    off = len(edges)
    lines += [json.dumps({"type": "Feature", "properties": {"eid": off + j}, "geometry": fresh.get(k) or line_of[k]}) for j, k in enumerate(pairs)]
    # files numbered by edge
    new_links = {str(emap[e]): dict(v) for e, v in links.items() if e in emap and edges[emap[e]][2] <= 0}
    for v in new_links.values():
        if any(kids[x] for x in v.get("over", [])):  # (a unit passed over, cut since: the pieces under the line)
            L = gpd.GeoSeries([shapely.LineString(v["seg"])], crs=4326).to_crs(S.crs).values[0]
            v["over"] = sorted({y for x in v["over"] for y in [x, *kids[x]] if not kids[x] or shapely.intersects(geom[y], L)})
    if near_link:
        segs = gpd.GeoSeries([shapely.simplify(x, 20.0) for x in near_link.values()], crs=S.crs).to_crs(4326).values
        for k, s in zip(near_link, segs):
            new_links[str(at[k])] = {"seg": [[round(c[0], 5), round(c[1], 5)] for c in s.coords], "over": [], "kind": near_kind.get(k, "line")}
    files = {"links.json": new_links,
             "water_edges.json": new_water,
             # (a link through a separate piece no longer exists; what is left here are links the build barred for other reasons)
             "piece_land_edges.json": sorted({emap[e] for e in rd("piece_land_edges.json", []) if e in emap and key(*G[e][:2]) not in redraw}),
             "piece_links.json": {str(emap[int(e)]): v for e, v in rd("piece_links.json", {}).items()
                                  if int(e) in emap and key(*G[int(e)][:2]) not in redraw},
             "crossings.json": [[emap[a], emap[b]] for a, b in rd("crossings.json", []) if a in emap and b in emap],
             "lake_borders.json": {"offset": off, "pairs": [list(k) for k in pairs]}}
    deg0, deg1 = np.zeros(n), np.zeros(n)
    for (a, b), ln in old_ln.items():
        deg0[[a, b]] += ln
    for a, b, ln in edges:
        if ln > 0:
            deg1[[a, b]] += ln
    return edges, len(drawn), lines, files, changed, deg0, deg1, dict(stats)


def split_counts(values, S, weights):
    """Shares each parent's count among its new units by residents, in the order they were made (sums stay exact)."""
    v = [int(x) for x in values] + [0] * len(S.parents)
    left = dict(weights)
    for j, (u, w) in enumerate(zip(S.parents, S.share)):
        tot = left[u]
        part = int(round(v[u] * w / tot)) if tot > 0 else 0
        part = min(max(part, 0), v[u]) if v[u] >= 0 else part
        v[S.n0 + j] = part
        v[u] -= part
        left[u] = tot - w
        left[S.n0 + j] = w
    return v


def main(code, d, arch=None, subs=None, before=None, plan=None, other=None):
    d = Path(d)
    S = State(code, d)
    n0, P = S.n0, S.P
    say = lambda *a: print(f"[{code}]", *a, flush=True)  # noqa: E731
    # 1 specks
    specks = 0
    for i in np.flatnonzero(shapely.get_num_geometries(S.geom) > 1):
        ps = shapely.get_parts(S.geom[i])
        ok = [q for q in ps if q.geom_type == "Polygon" and q.area >= HAIR]
        if ok and len(ok) < len(ps):
            specks += len(ps) - len(ok)
            S.geom[i] = shapely.union_all(ok)
    start_blocks = np.bincount(S.unit, S.pop, minlength=n0)  # residents by block of each unit, before any cut
    # 2 the earlier map's lines
    entry = None
    if before or plan:
        c = {**STATES[code]["chambers"][before or plan], "chamber": before or plan, **(BEFORE_REDRAW[code] if before else {})}
        entry = plan_cuts(S, c, f"{code} {before or plan}")
        about = {"label": c["label"], "seats": c["seats"]}
    if other:
        o = next(x for x in OTHER_MAPS[code] if x["id"] == other)
        entry = {**{k: o[k] for k in ("id", "label", "note")}, **plan_cuts(S, {**STATES[code]["chambers"]["congress"], "chamber": "congress", **o}, f"{code} {o['label']}")}
    new_name = f"earlier {before}" if before else f"other congress {other}" if other else plan  # (the map added now: cut and joined as "new")
    g_cut = S.geom.copy()
    # 3 gaps
    water = Water(code, S.crs)
    k, area, open_, closed, left = fill_gaps(S.geom, water)
    if left:
        raise SystemExit(f"[{code}] gaps left (largest {max(h.area for h in left):,.0f} m²): nothing written")
    ll = lambda g: tuple(round(c, 2) for c in gpd.GeoSeries([g.representative_point()], crs=S.crs).to_crs(4326)[0].coords[0])  # noqa: E731
    say(f"{specks} specks dropped; {k} gaps ({area / 1e6:.3f} km²) filled; open water kept: "
        f"{[(round(h.area / 1e6), ll(h)) for h in open_] or 'none'}")
    g_fill = S.geom.copy()
    # 4 separate pieces, 5 enacted districts in pieces (and the pieces its cuts leave)
    moved, marea, fresh, trimmed = 0, 0.0, 0, {}
    maps = {}  # every enacted map: (district of each block, {unit: district})
    for ch, e in S.E.items():
        for nm, w_, c_ in ((ch, e, {}), *earlier_maps(code, ch, e)):
            if w_.get("district") and ch in STATES[code]["chambers"] and not (entry and nm == new_name):
                maps[nm] = (plan_blocks(S, {**STATES[code]["chambers"][ch], "chamber": ch, **c_}), {i: int(x) for i, x in enumerate(w_["district"])})
    if entry:
        maps["new"] = (S.bl.district.values, {**{i: int(x) for i, x in enumerate(entry["district"])}, **{k_: int(v) for k_, v in S.new_district.items()}})
    cuts, given, apart = 0, 0, []
    for again in range(4):
        for _ in range(5):
            m, a_, f = settle_pieces(S)
            moved, marea, fresh = moved + m, marea + a_, fresh + f
            # films left along a neighbor's border where a piece went (thinner than the joins' hair's width on each side): trimmed,
            # or they would count as a shared border. A unit that held together only by one is in pieces then: settled again
            todo = [i for i in range(len(S.geom)) if (i >= n0 or S.geom[i] is not S.old[i]) and trimmed.get(i) is not S.geom[i]]
            if not todo:
                break
            for i in todo:
                g = shapely.buffer(shapely.buffer(S.geom[i], -0.02, join_style="mitre"), 0.02, join_style="mitre")
                if not g.is_empty:
                    S.geom[i] = _polygonal(shapely.make_valid(g))
                trimmed[i] = S.geom[i]
        if again == 3:
            break
        c_, g_, apart = join_enacted(S, maps, say)
        cuts, given = cuts + c_, given + g_
        if not c_:
            break
    say(f"separate pieces: {moved} without residents ({marea / 1e6:.3f} km²) joined to a neighbor, {fresh} with residents now units of their own")
    say(f"enacted districts: {cuts} empty parts of other units split off to join them, {given} empty units given to them; still in pieces: {apart or 'none'}")
    n = len(S.geom)
    edges, nt, lines, files, changed, deg0, deg1, stats = rebuild_graph(S, g_cut, g_fill, split_counts(P["pop"], S, {i: float(start_blocks[i]) for i in range(n0)}))
    say(f"{len(changed)} units changed, {n - n0} new; {nt} borders, {len(edges) - nt} links, {len(files['lake_borders.json']['pairs'])} "
        f"lines without a link; {stats}")
    # (a plan's whole precinct can move to another district without any cut: Lancaster ward 6, 2026-12-25)
    relabeled = bool(plan) and any(maps["new"][1][x] > 0 and maps["new"][1][x] != y for x, y in enumerate(S.E.get(plan, {}).get("district") or [0] * n0))
    if n == n0 and not changed and not given and not relabeled and len(edges) == len(json.loads((d / "graph.json").read_text())):
        say("nothing to do")
        return
    # ---- unit data
    par = S.parents
    cols = np.array([S.root(x) for x in range(n0, n)], dtype=np.int64)
    ext = lambda v: np.concatenate([np.asarray(v), np.asarray(v)[..., cols]], axis=-1) if len(cols) else np.asarray(v)  # noqa: E731
    w = {i: float(start_blocks[i]) for i in range(n0)}
    for q in ("pop", "dem", "rep", "total"):
        P[q] = split_counts(P[q], S, w)
    P["geoid"], P["county"] = list(P["geoid"]), list(P["county"])
    used = set()
    for i, x in enumerate(P["geoid"]):  # (an id an earlier cut gave twice: the later one renamed)
        c = 1
        while P["geoid"][i] in used or (c > 1 and P["geoid"].count(P["geoid"][i]) > 1):
            c += 1
            P["geoid"][i] = f"{x}.{c}"
        used.add(P["geoid"][i])
    for j, u in enumerate(par):  # (~e: cut along an enacted line, ~s: a separate piece; numbered past the ones in use)
        tag, c = "e" if n0 + j in S.new_district or n0 + j in S.tag_e else "s", 1
        while f"{P['geoid'][u]}~{tag}{c}" in used:
            c += 1
        P["geoid"].append(f"{P['geoid'][u]}~{tag}{c}")
        used.add(P["geoid"][-1])
        P["county"].append(P["county"][u])
    if "names" in P:
        P["names"] = piece_names(P["names"], par)
    P["estimated"] = sorted(set(P.get("estimated", [])) | {x for u, (k_, w_) in zip(par, enumerate(S.share, n0)) if w_ > 0 for x in (u, k_)})
    A0, A1 = shapely.area(S.old), shapely.area(S.geom)
    L0, L1 = shapely.length(S.old), shapely.length(S.geom)
    new_area, new_outer = list(P["area"]) + [0.0] * (n - n0), list(P["outer_len"]) + [0.0] * (n - n0)
    for i in range(n):
        if i >= n0:
            new_area[i], new_outer[i] = round(float(A1[i]), 1), round(max(0.0, float(L1[i] - deg1[i])), 1)
        elif i in changed or deg0[i] != deg1[i]:  # (the build's own measurements plus what changed)
            new_area[i] = round(new_area[i] + float(A1[i] - A0[i]), 1)
            new_outer[i] = round(max(0.0, new_outer[i] + float((L1[i] - L0[i]) - (deg1[i] - deg0[i]))), 1)
    P["area"], P["outer_len"] = new_area, new_outer
    sp = P.get("split_pieces") or {"n_before": n0, "parent": []}
    P["split_pieces"] = {**sp, "parent": [*sp["parent"], *par]}
    P["n"], P["n_tile_edges"] = n, nt
    if any(x != x for x in P["area"] + P["outer_len"] + [e[2] for e in edges]):
        raise SystemExit(f"[{code}] a NaN length or area: nothing written")
    (d / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    (d / "graph.json").write_text(json.dumps(edges))
    for f, v in files.items():
        if v or (d / f).exists():
            (d / f).write_text(json.dumps(v, separators=(",", ":")))
    (d / "water_cross.json").unlink(missing_ok=True)  # (which links cross: found again for the new numbers)
    # ---- maps
    own_districts(S, maps.values(), range(n0, n))
    for dist in (v for _, v in maps.values()):
        for x in range(n0, n):
            dist.setdefault(x, dist[par[x - n0]])
    for ch, v in S.E.items():
        for nm, e in ((ch, v), *(x[:2] for x in earlier_maps(code, ch, v))):
            if e.get("district"):
                e["district"] = [maps[nm][1][x] for x in range(n)] if nm in maps else ext(e["district"]).tolist()
    if entry:
        dist = np.array([maps["new"][1][x] for x in range(n)], dtype=np.int64)
        H = nx.Graph((a, b) for a, b, _ in edges)
        for u in np.flatnonzero(dist <= 0):  # (no block of the plan: its neighbors' district)
            nb = [int(dist[v]) for v in H.neighbors(int(u)) if dist[v] > 0] if u in H else []
            dist[u] = max(set(nb), key=nb.count) if nb else 1
        entry = {**entry, "district": dist.tolist()}
        if before:
            S.E[before]["before"] = entry
        elif other:
            order = [x["id"] for x in OTHER_MAPS[code]]
            S.E["congress"]["others"] = sorted([x for x in S.E["congress"].get("others") or [] if x["id"] != other] + [entry], key=lambda x: order.index(x["id"]))
        else:
            S.E[plan] = {**about, **entry, **{k: S.E[plan][k] for k in ("before", "others") if S.E.get(plan, {}).get(k)}}
    (d / "enacted.json").write_text(json.dumps(S.E))
    if n > n0:
        near = {k: [] for k in range(n0, n) if P["pop"][k] == 0 and P["total"][k] == 0}
        cut_off = set(files.get("piece_land_edges.json") or [])
        for e_, (a_, b_, _) in enumerate(edges):
            if e_ not in cut_off:
                for u, v in ((a_, b_), (b_, a_)):
                    if u in near:
                        near[u].append(v)
        ext = map_extender(ext, near, np.array([e_[:2] for i_, e_ in enumerate(edges) if i_ not in cut_off], dtype=np.int64),
                           (np.asarray(P["pop"]) == 0) & (np.asarray(P["total"]) == 0))
        extend_maps(S, d, Path(arch) if arch else None, Path(subs) if subs else None, n0, n, ext, w)
    # ---- drawn files, once
    g4 = gpd.GeoSeries(S.geom, crs=S.crs).to_crs(4326).values
    src = {}
    for line in open(d / "tiles_precincts.geojsonl"):
        k_ = json.loads(line)["properties"]["pid"]
        src[k_] = None if k_ in src else line  # (a unit drawn in two features: written again whole)
    with open(d / "tiles_precincts.tmp", "w") as fo:
        for i in range(n):
            if i not in changed and src.get(i):
                fo.write(src[i] if src[i].endswith("\n") else src[i] + "\n")
            elif not g4[i].is_empty:
                fo.write(json.dumps({"type": "Feature", "properties": {"pid": i}, "geometry": mapping(g4[i])}) + "\n")
    (d / "tiles_precincts.tmp").replace(d / "tiles_precincts.geojsonl")
    (d / "tiles_edges.geojsonl").write_text("\n".join(lines) + "\n")
    (d / "tiles_outline.geojsonl").write_text(json.dumps({"type": "Feature", "properties": {"part": 0}, "geometry": mapping(
        gpd.GeoSeries([outline_of(closed_shape(S.geom))], crs=S.crs).to_crs(4326).values[0])}) + "\n")
    _tippecanoe(d)
    from centroids import make
    make(d)
    say(f"written: {n0} -> {n} units")


def split_people(v, S, w):
    """A Census list by unit (or a list of such lists) with the new units added; anything else as it is. Decimals keep one place."""
    if not isinstance(v, list) or not v:
        return v
    if isinstance(v[0], list):
        return [split_people(x, S, w) for x in v]
    if len(v) != S.n0:
        return v
    if all(isinstance(x, int) for x in v):
        return split_counts(v, S, w)
    return [x / 10 for x in split_counts([round(10 * x) for x in v], S, w)]


def map_extender(ext, near, edges, empty):
    """ext for maps: an empty new unit that touches no unit of its parent's district (the parent's only through a gap or a corner)
    takes the district most of its neighbors have; then so does any other part of a district without residents that the new cuts
    left on its own. near: empty new unit -> the units it is connected to; edges: the connections; empty: units without residents
    or votes."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    def parts(a):
        e = edges[a[edges[:, 0]] == a[edges[:, 1]]]
        return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(a), len(a))), directed=False)

    def go(v):
        x = ext(v)
        rows = x.reshape(-1, x.shape[-1])  # (a view: x is new)
        for k, nb in near.items():
            if nb:
                D = rows[:, nb]
                for r in np.flatnonzero((D != rows[:, [k]]).all(axis=1)):
                    vals, c = np.unique(D[r], return_counts=True)
                    rows[r, k] = vals[c.argmax()]
        for a in rows:
            k, part = parts(a)
            if k == len(np.unique(a)):
                continue
            has = np.bincount(part, ~empty, k) > 0
            for c in np.flatnonzero(~has):
                u = part == c
                d = a[np.argmax(u)]
                if (a == d).sum() == u.sum():
                    continue  # (the whole district)
                out = np.concatenate([edges[u[edges[:, 0]] & ~u[edges[:, 1]], 1], edges[u[edges[:, 1]] & ~u[edges[:, 0]], 0]])
                if len(out):
                    vals, n_ = np.unique(a[out], return_counts=True)
                    a[u] = vals[n_.argmax()]
        return x
    return go


def extend_maps(S, d, arch, subs, n0, n, ext, w):
    """Every saved map gives a new unit its parent's district (see map_extender for the exception); hashes follow."""
    rekey = {}

    def note(rows):
        for row, new in zip(rows, ext(rows)):
            rekey.update(zip(map_hashes(row), map_hashes(new)))
    for f in (*d.glob("ensemble_*.bin.gz"), *d.glob("optimized_*.bin.gz")):  # (blockpop.bin.gz goes by block, not by unit)
        a = np.frombuffer(gzip.open(f).read(), dtype=np.uint8).reshape(-1, n0)
        if f.name.startswith("optimized_"):
            note(a)
        with gzip.open(f, "wb", compresslevel=9) as fo:
            fo.write(ext(a).astype(np.uint8).tobytes())
    for f in arch.glob("*/*.bin.gz") if arch and arch.exists() else []:
        a = np.frombuffer(gzip.open(f).read(), dtype=np.uint16)
        if a.size % n0 == 0:
            a = a.reshape(-1, n0)
            note(a)
            with gzip.open(f, "wb", compresslevel=9) as fo:
                fo.write(ext(a).astype(np.uint16).tobytes())
    for f in [*d.rglob("*.npz"), *d.rglob("*.npy")]:  # (cached maps and starts whose last axis is the units)
        z = np.load(f, allow_pickle=False)
        if f.suffix == ".npz":
            z = dict(z)
            if any(v.ndim and v.shape[-1] == n0 for v in z.values()):
                np.savez(f, **{k: ext(v) if v.ndim and v.shape[-1] == n0 else v for k, v in z.items()})
        elif z.ndim and z.shape[-1] == n0:
            np.save(f, ext(z))
    seen = {}
    for f in [*d.rglob("*.json"), *(subs.rglob("*.json") if subs and subs.exists() else [])]:
        if "coarse" in f.parts or f.resolve() in seen:
            continue
        seen[f.resolve()] = 1
        try:
            j = json.loads(f.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(j, dict):
            continue
        if j.get("format") == "mander-plan" and len(j.get("assignment") or []) == n0:
            f.write_text(json.dumps({**j, "assignment": ext(j["assignment"]).tolist(), "n_precincts": n}))
        elif f.name.startswith("election_"):
            for q in ("dem", "rep", "total"):
                if len(j.get(q) or []) == n0:
                    j[q] = split_counts(j[q], S, w)
            f.write_text(json.dumps(j, separators=(",", ":")))
        elif f.name in ("demographics.json", "census_extra.json"):  # (people by unit: shared like the residents)
            f.write_text(json.dumps({q: split_people(v, S, w) for q, v in j.items()}, separators=(",", ":")))
        elif f.name.startswith("representative_") and len(j.get("district") or []) == n0:
            f.write_text(json.dumps({**j, "district": ext(j["district"]).tolist()}, separators=(",", ":")))
        elif re.match(r"optimized_\w+\.json$|ensemble_\w+_stats\.json$", f.name):
            f.write_text(json.dumps({**j, "n_precincts": n}))
    if rekey:
        pat = re.compile(r"\b[0-9a-f]{16,40}\b")
        for f in [*d.rglob("*.json"), *(arch.rglob("*.json") if arch and arch.exists() else [])]:
            t = f.read_text()
            t2 = pat.sub(lambda m: rekey.get(m.group(), m.group()), t)
            if t2 != t:
                f.write_text(t2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("--dir", type=Path, required=True, help="the state's folder (a staging copy, with its tiles_*.geojsonl)")
    ap.add_argument("--archive", type=Path, help="the saved maps beside it (data/archive/<ST>)")
    ap.add_argument("--subs", type=Path, help="the submissions beside it")
    ap.add_argument("--before", help="add this chamber's pre-redraw map (states.py BEFORE_REDRAW)")
    ap.add_argument("--plan", help="add this chamber's enacted map (states.py chambers)")
    ap.add_argument("--other", help="add another U.S. House map of the decade (its id in states.py OTHER_MAPS)")
    ap.add_argument("--keep-links", action="store_true", help="leave old links between units a little apart as they are")
    a = ap.parse_args()
    KEEP_LINKS = a.keep_links
    if sum(map(bool, (a.before, a.plan, a.other))) > 1:
        ap.error("one map at a time")
    main(a.state, a.dir, a.archive, a.subs, a.before, a.plan, a.other)
