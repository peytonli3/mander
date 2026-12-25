"""Display-only district lines through inland water.

Precinct shapes in states built from Census blocks stop at the shore of open water (lakes larger than the
inland-water limit, the Great Lakes, the ocean), so district lines run along both shores of a lake. For the map
only, this gives every inland water body (any size; not the ocean or tidal water joined to it, nor the large
lakes in OPEN_LAKES) to the precincts on its shores, split by nearest shore (Voronoi), and draws district lines down the middle.
Compactness, contiguity and every other number keep using the land shapes in precincts.json and graph.json, which
this does not touch.

Reads data/build/<STATE>/tiles_precincts.geojsonl and tiles_edges.geojsonl (written by build_state.py) and the
Census water blocks; writes web/public/data/<STATE>/precincts.pmtiles (precinct shapes with their water, graph
edges plus water borders, outline) and lake_borders.json ({"offset": first water border id, "pairs": [[a, b], ...]}:
the two precincts each water border separates, so the viewer can draw it when they are in different districts).
Ocean: open water within 30 m of a Census coastline segment other than the Great Lakes, with everything joined to it.

usage: python pipeline/build/water_display.py STATE
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import shutil
import subprocess

import geopandas as gpd
import numpy as np
import shapely

from build_state import _polygonal, _write_geojsonl, stage  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MAX_POINTS = 6000  # shore points per water body above which the shore-point split works in tiles (TILE_M)
TILE_M = 5000.0  # m: tile size for that (computation only; the split is the same)
SHORE_TILE_MIN = 50  # shore precincts above which shores are cut against tiles of the water (computation only)
# Large lakes left open like the ocean (district lines stop at the shore): the Great Lakes (by the Census coastline,
# which labels their shores) and this list, each found by points inside it (lat, lon): an open-water body larger than
# OPEN_LAKE_MIN_KM2 within OPEN_LAKE_NEAR_M of one of its points.
OPEN_LAKES = {
    "Lake Superior": [(47.6, -87.5), (46.9, -90.5)], "Lake Michigan": [(43.8, -87.0), (45.3, -87.8), (42.3, -87.3)],
    "Lake Huron": [(44.8, -82.4), (45.6, -83.5)], "Lake Erie": [(42.2, -81.2), (42.0, -80.5), (41.7, -82.6)],
    "Lake Ontario": [(43.6, -77.9), (43.4, -76.8)], "Lake St. Clair": [(42.45, -82.70)],
    "Lake Champlain": [(44.53, -73.33), (44.20, -73.37), (44.85, -73.30), (43.85, -73.40)],
    "Lake Pontchartrain": [(30.18, -90.10)],
    "Lake Winnebago": [(44.00, -88.42), (43.86, -88.42), (44.14, -88.40), (43.93, -88.48), (44.07, -88.37)],
    "Great Salt Lake": [(41.10, -112.50), (41.30, -112.60)], "Lake Okeechobee": [(26.95, -80.83)],
}
OPEN_LAKE_NEAR_M, OPEN_LAKE_MIN_KM2 = 5000.0, 20.0
OPEN_LAKE_IN_M = 500.0  # a water body this close to one of a lake's points is part of it, whatever its size


def _tiles(geom, size):
    """geom cut into pieces at most `size` across, by halving: each cut handles only the piece it splits, so a huge
    shape (a sea with ~200,000 vertices) is cut in about log2(extent / size) rounds, not once per tile."""
    out, todo = [], [geom]
    while todo:
        g = todo.pop()
        if g.is_empty:
            continue
        x0, y0, x1, y1 = shapely.bounds(g)
        if max(x1 - x0, y1 - y0) <= size:
            out.append(g)
            continue
        if x1 - x0 >= y1 - y0:
            xm = (x0 + x1) / 2
            halves = [shapely.box(x0, y0, xm, y1), shapely.box(xm, y0, x1, y1)]
        else:
            ym = (y0 + y1) / 2
            halves = [shapely.box(x0, y0, x1, ym), shapely.box(x0, ym, x1, y1)]
        todo += [shapely.intersection(g, b) for b in halves]
    return [t for t in out if not t.is_empty]


def voronoi_pieces(part, geoms, near, spacing, rough=False):
    """{precinct: polygon} splitting `part` among the precincts `near` by nearest shore: exactly (equal distance to
    each precinct's shoreline, exact_pieces), or with rough=True (open sea, big lakes: build_state.split_by_type) by
    shore points every `spacing` m (sampled_pieces) -- also the fallback if the exact split fails."""
    if rough:
        return sampled_pieces(part, geoms, near, spacing)
    try:
        out = exact_pieces(part, geoms, near)
        if out is not None:
            return out
    except Exception as e:  # (a shoreline the exact method can't take: fall back)
        print(f"  exact water split failed ({type(e).__name__}: {e}); using shore points")
    return sampled_pieces(part, geoms, near, spacing)


def exact_pieces(part, geoms, near, curve_step=5.0, node=True):
    """Exact split: each point of `part` goes to the precinct whose shoreline is nearest (Voronoi diagram of the
    shoreline segments, Boost via pyvoronoi). The shoreline is split exactly where precinct boundaries reach it; each
    piece belongs to the precinct whose land it borders. Borders between precincts are the equal-distance lines
    (straight, or parabolic arcs drawn every `curve_step` m); the water is cut by them and each face goes to the
    precinct of its nearest shoreline. Returns None if the result doesn't cover the water (caller falls back)."""
    import pyvoronoi
    if len(near) == 1:
        return {int(near[0]): part}
    shore = shapely.boundary(part)
    x0, y0, x1, y1 = shapely.bounds(part)
    # each nearby precinct's outline, only where it is near this water (a pond: a small box of a town's outline)
    outl = {int(i): shapely.clip_by_rect(shapely.boundary(geoms[i]), x0 - 6, y0 - 6, x1 + 6, y1 + 6) for i in near}
    outl = {i: g for i, g in outl.items() if not g.is_empty}
    # the shoreline split exactly where precinct lines reach it (cut with the outlines; node=False: its own vertices)
    stage(f"exact split: merging the shore with {len(outl)} precinct outlines ({sum(len(shapely.get_coordinates(g)) for g in outl.values()):,} outline vertices)")
    # (merged on the 1 cm grid the Voronoi library works on: pieces closer than that, rounded separately, could
    # cross each other -- input it doesn't allow, which can leave it running indefinitely)
    if node:
        # only the outline pieces within 6 m of this shore can cut it: keep just those (merging whole outlines of a
        # thousand precincts along a big river with its shore took 6 GB)
        # (each precinct keeps its own pieces, for the owner lookup below: a shore piece lies on its precinct's
        # outline, or within 5 m of it, so pieces farther than 6 m never matter)
        shapely.prepare(shore)
        near_outl = {}
        for i, g in outl.items():
            cs = [shapely.get_coordinates(ln) for ln in shapely.get_parts(g)]
            segs_i = [np.stack([c[:-1], c[1:]], axis=1) for c in cs if len(c) > 1]
            if not segs_i:
                continue
            sl = shapely.linestrings(np.concatenate(segs_i))
            close = shapely.dwithin(shore, sl, 6.0)
            if close.any():
                near_outl[i] = shapely.MultiLineString(list(sl[close]))
        outl = near_outl
    lines = shapely.get_parts(shapely.union_all([shore] + list(outl.values()), grid_size=0.01)) if node \
        else shapely.get_parts(shapely.set_precision(shore, 0.01))
    coords = [shapely.get_coordinates(x) for x in lines]
    segs = np.concatenate([np.stack([c[:-1], c[1:]], axis=1) for c in coords if len(c) > 1])
    shapely.prepare(shore)
    mids = shapely.points(segs.mean(axis=1))
    keep = shapely.dwithin(shore, mids, 0.01) & (np.linalg.norm(segs[:, 1] - segs[:, 0], axis=1) > 0.02)
    segs, mids = segs[keep], mids[keep]  # (shoreline pieces only)
    # each piece belongs to the precinct whose outline it lies on (else the nearest within 5 m)
    keys = list(outl)
    otree = shapely.STRtree([outl[i] for i in keys])
    owner = np.full(len(segs), -1)
    hit = otree.query(mids, predicate="dwithin", distance=0.01)
    owner[hit[0]] = np.asarray(keys)[hit[1]]
    rest = np.flatnonzero(owner < 0)
    if len(rest):
        h2 = otree.query_nearest(mids[rest], max_distance=5.0, all_matches=False)
        owner[rest[h2[0]]] = np.asarray(keys)[h2[1]]
    segs, owner = segs[owner >= 0], owner[owner >= 0]
    if len(set(owner.tolist())) < 2:
        return {int(owner[0]): part} if len(owner) else {}
    m = round(max(x1 - x0, y1 - y0))
    origin = np.round(np.array([x0 - m, y0 - m]), 2)  # (on the 1 cm grid too)
    fr = np.round(np.array([[x0 - m, y0 - m], [x1 + m, y0 - m], [x1 + m, y1 + m], [x0 - m, y1 + m]]), 2)
    allsegs = np.concatenate([segs, np.stack([fr, np.roll(fr, -1, axis=0)], axis=1)]) - origin  # (a frame: no open cells)
    allown = np.concatenate([owner, [-1] * 4])
    stage(f"exact split: Voronoi of {len(segs):,} shore segments")
    pv = pyvoronoi.Pyvoronoi(100)  # (centimetres)
    for a, b in allsegs:
        pv.AddSegment([[float(a[0]), float(a[1])], [float(b[0]), float(b[1])]])
    pv.Construct()
    edges, verts, cells = pv.GetEdges(), pv.GetVertices(), pv.GetCells()
    own = np.array([allown[c.site] for c in cells])
    stage(f"exact split: tracing borders ({len(edges):,} Voronoi edges)")
    borders = []
    for k, e in enumerate(edges):
        # (secondary edges too: a border starts at the shore point two precincts share)
        if e.start < 0 or e.end < 0 or k > e.twin or own[e.cell] == own[edges[e.twin].cell]:
            continue
        if e.is_linear:
            pts = [[verts[e.start].X, verts[e.start].Y], [verts[e.end].X, verts[e.end].Y]]
        else:
            pts = [list(q) for q in pv.DiscretizeCurvedEdge(k, curve_step)]
        pts = np.asarray(pts, dtype=float) + origin
        if len(pts) >= 2 and np.abs(np.diff(pts, axis=0)).max() > 1e-6:  # (no zero-length borders)
            borders.append(shapely.LineString(pts))
    stage(f"exact split: cutting the water by {len(borders):,} border lines")
    faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(shapely.union_all(
        shapely.get_parts(shapely.intersection(shapely.MultiLineString(borders), shapely.buffer(part, 1.0)))
        .tolist() + [shore]))))
    shapely.prepare(part)
    reps = shapely.point_on_surface(faces)
    faces, reps = faces[shapely.contains(part, reps)], reps[shapely.contains(part, reps)]
    nearest = shapely.STRtree(shapely.linestrings(segs)).query_nearest(reps, all_matches=False)[1]
    by = {}
    for f, j in zip(faces, nearest):
        by.setdefault(int(owner[j]), []).append(f)
    out = {i: _polygonal(shapely.make_valid(shapely.union_all(fs))) for i, fs in by.items()}
    if abs(sum(g.area for g in out.values()) - part.area) > 1e-4 * part.area + 1.0:
        return None
    return out


def sampled_pieces(part, geoms, near, spacing):
    """{precinct: polygon} splitting `part` by nearest shore point of the precincts `near` (points every `spacing` m)."""
    shores = {}
    if len(near) > SHORE_TILE_MIN:  # (a sea with thousands of shore precincts: cut each shore against nearby tiles of the zone only)
        # each tile of the water widened on its own (not the whole sea at once: a copy of millions of points)
        tiles = [shapely.buffer(t, 5.0) for t in _tiles(part, TILE_M)]
        ztree = shapely.STRtree(tiles)
    else:
        zone = shapely.buffer(part, 5.0)
    for i in near:
        bnd = shapely.boundary(geoms[i])
        if len(near) > SHORE_TILE_MIN:
            ks = ztree.query(bnd, predicate="intersects")
            s = shapely.line_merge(shapely.union_all([shapely.intersection(bnd, tiles[k]) for k in ks.tolist()])) \
                if len(ks) else shapely.LineString()
        else:
            s = shapely.intersection(bnd, zone)
        if not s.is_empty and s.length > 0:
            shores[i] = s
    if not shores:
        return {}
    if len(shores) == 1:
        return {next(iter(shores)): part}
    total = sum(s.length for s in shores.values())
    big = total / spacing > MAX_POINTS  # (a sea with thousands of km of shore: keep the spacing, cut in tiles below)
    step = spacing
    pts, owner, seen = [], [], set()
    for i, s in shores.items():
        for line in shapely.get_parts(s):
            if line.geom_type not in ("LineString", "LinearRing") or line.length == 0:
                continue
            for t in np.linspace(0, line.length, max(2, int(line.length / step) + 1)):
                pt = line.interpolate(t)
                k = (round(pt.x, 1), round(pt.y, 1))
                if k not in seen:
                    seen.add(k)
                    pts.append(pt)
                    owner.append(i)
    if len(set(owner)) < 2:
        return {owner[0]: part}
    cells = shapely.get_parts(shapely.voronoi_polygons(shapely.MultiPoint(pts), extend_to=part, ordered=True))
    by = {}
    for c, i in zip(cells, owner):
        by.setdefault(i, []).append(c)
    out = {}
    if not big:
        for i, cs in by.items():
            piece = _polygonal(shapely.make_valid(shapely.intersection(part, shapely.union_all(cs))))
            if not piece.is_empty:
                out[i] = piece
        return out
    # the water cut into tiles once, so each precinct's share is cut from the few tiles under it, not the whole sea
    tiles = _tiles(part, TILE_M)
    ttree = shapely.STRtree(tiles)
    for i, cs in by.items():
        u = shapely.union_all(cs)
        ks = ttree.query(u, predicate="intersects")
        if not len(ks):
            continue
        piece = _polygonal(shapely.make_valid(shapely.union_all(
            [shapely.intersection(u, tiles[k]) for k in ks.tolist()])))
        if not piece.is_empty:
            out[i] = piece
    return out


def main(code, spacing=100.0):
    st = STATES[code]
    crs = st["crs"]
    build, web = ROOT / "data/build" / code, ROOT / "web/public/data" / code
    log = lambda m: print(f"[{code} water display] {m}", flush=True)  # noqa: E731
    prec = gpd.read_file(build / "tiles_precincts.geojsonl", engine="pyogrio").sort_values("pid").to_crs(crs)
    pids = prec.pid.values.astype(int)
    geoms = prec.geometry.values
    n_graph = len(json.loads((web / "graph.json").read_text()))
    b = gpd.read_file(f"zip://{ROOT / 'data/raw' / code / 'blocks.zip'}", columns=["ALAND20"], engine="pyogrio")
    b = b[b.ALAND20.astype(float) == 0].to_crs(crs)
    land = shapely.union_all(geoms)
    water = _polygonal(shapely.make_valid(shapely.difference(shapely.union_all(b.geometry.values), land)))
    parts = [g for g in shapely.get_parts(water) if g.area > 1e3]
    coast = gpd.read_file(f"zip://{ROOT / 'data/raw/US/coastline.zip'}", engine="pyogrio")
    coast = coast.to_crs(crs)  # every shore, the Great Lakes included
    xmin, ymin, xmax, ymax = shapely.bounds(land)
    coast = coast.cx[xmin - 5e4:xmax + 5e4, ymin - 5e4:ymax + 5e4]
    ocean_line = shapely.buffer(shapely.union_all(coast.geometry.values), 30.0) if len(coast) else shapely.Polygon()
    lake_pts = gpd.GeoSeries(gpd.points_from_xy([lon for pts in OPEN_LAKES.values() for _, lon in pts],
                                                [lat for pts in OPEN_LAKES.values() for lat, _ in pts]), crs=4326).to_crs(crs)
    open_lakes = shapely.buffer(shapely.union_all(lake_pts.values), OPEN_LAKE_NEAR_M)
    in_lakes = shapely.buffer(shapely.union_all(lake_pts.values), OPEN_LAKE_IN_M)
    inland = [g for g in parts if not g.intersects(ocean_line) and not g.intersects(in_lakes)
              and not (g.area > OPEN_LAKE_MIN_KM2 * 1e6 and g.intersects(open_lakes))]
    log(f"open water {water.area / 1e6:,.0f} km² in {len(parts)} bodies; inland {sum(g.area for g in inland) / 1e6:,.0f} km² "
        f"in {len(inland)} (the rest is ocean, the Great Lakes or the large lakes left open)")
    tree = shapely.STRtree(geoms)
    gained = {}
    borders = {}
    for part in inland:
        near = tree.query(part, predicate="dwithin", distance=5.0).tolist()
        if not near:
            continue
        pieces = voronoi_pieces(part, geoms, near, spacing)
        for i, g in pieces.items():
            gained.setdefault(i, []).append(g)
        keys = list(pieces)
        if len(keys) < 2:
            continue
        ptree = shapely.STRtree([pieces[k] for k in keys])
        bnd = {k: shapely.boundary(pieces[k]) for k in keys}
        for x, y in zip(*ptree.query([pieces[k] for k in keys], predicate="intersects")):
            if x >= y:
                continue
            i, j = keys[x], keys[y]
            line = shapely.line_merge(shapely.intersection(bnd[i], bnd[j]))
            line = shapely.union_all([g for g in shapely.get_parts(line) if g.geom_type in ("LineString", "MultiLineString")])
            if not line.is_empty and line.length > 1.0:
                borders.setdefault((min(pids[i], pids[j]), max(pids[i], pids[j])), []).append(line)
    disp = geoms.copy()
    for i, gs in gained.items():
        disp[i] = _polygonal(shapely.make_valid(shapely.union_all([geoms[i], *gs])))
    pairs = sorted(borders)
    log(f"{len(gained)} shore precincts take their share of inland water; {len(pairs)} water borders between precincts")
    # tiles: display precincts; graph edges + water borders (eid offset by the graph length); outline
    to4326 = lambda g: gpd.GeoSeries(g, crs=crs).to_crs(4326).values  # noqa: E731
    _write_geojsonl(build / "tiles_precincts_display.geojsonl", "pid", pids, to4326(disp))
    water_lines = [shapely.union_all(borders[k]) for k in pairs]
    _write_geojsonl(build / "tiles_water_edges.geojsonl", "eid", n_graph + np.arange(len(pairs)), to4326(water_lines))
    edges_all = build / "tiles_edges_display.geojsonl"
    with open(edges_all, "w") as out:
        for f in (build / "tiles_edges.geojsonl", build / "tiles_water_edges.geojsonl"):
            out.write(f.read_text())
    outline = shapely.MultiLineString([p.exterior for p in shapely.get_parts(shapely.union_all(disp))])
    _write_geojsonl(build / "tiles_outline_display.geojsonl", "part", [0], to4326([outline]))
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    out = web / "precincts.pmtiles"
    tmp = web / "precincts.tmp.pmtiles"  # tippecanoe picks the format from the extension: keep .pmtiles last
    subprocess.run([tippecanoe, "-o", str(tmp), "--force", "-Z", "1", "-z", "12", "--detect-shared-borders",
                    "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction", "-P", "--quiet",
                    "-L", f"precincts:{build / 'tiles_precincts_display.geojsonl'}", "-L", f"edges:{edges_all}",
                    "-L", f"outline:{build / 'tiles_outline_display.geojsonl'}"], check=True)
    tmp.replace(out)
    (web / "lake_borders.json").write_text(json.dumps({"offset": n_graph, "pairs": [[int(a), int(b)] for a, b in pairs]}))
    log(f"wrote {out.name} ({out.stat().st_size / 1e6:.1f} MB) and lake_borders.json")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STATES:
        raise SystemExit(__doc__)
    main(sys.argv[1])
