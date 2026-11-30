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

usage: python pipeline/water_display.py STATE
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).parent))
from build_state import _polygonal, _write_geojsonl  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MAX_POINTS = 6000  # shore points per water body (spacing grows for very long shores)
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


def voronoi_pieces(part, geoms, near, spacing):
    """{precinct: polygon} splitting `part` by nearest shore point of the precincts `near`."""
    zone = shapely.buffer(part, 5.0)
    shores = {}
    for i in near:
        s = shapely.intersection(shapely.boundary(geoms[i]), zone)
        if not s.is_empty and s.length > 0:
            shores[i] = s
    if not shores:
        return {}
    if len(shores) == 1:
        return {next(iter(shores)): part}
    total = sum(s.length for s in shores.values())
    step = max(spacing, total / MAX_POINTS)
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
    for i, cs in by.items():
        piece = _polygonal(shapely.make_valid(shapely.intersection(part, shapely.union_all(cs))))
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
