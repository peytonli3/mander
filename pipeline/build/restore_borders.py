"""Put back the borders the island rule dropped, as real (contiguity) edges, without rebuilding.

    .venv/bin/python pipeline/build/restore_borders.py <built state folder> [...]   (after display_borders.py)

Each display-only border (lake_borders.json pairs: neighbors sharing >= 10 m of border with no drawn graph edge)
becomes a graph edge (appended; earlier edge indices are unchanged); it stays in the display list, which draws its
line. Safe to run again (pairs already in the graph are skipped).
Where a precinct is in several parts and the border touches only some of them, the district crosses from those parts
to the rest of the precinct: the shortest line to its nearest other part is recorded as the edge's link line
(links.json), and
  - the edge is left out (display only) if that line passes over any other precinct;
  - otherwise it is recorded in crossings.json against every other link line it crosses, so two districts can never
    use crossing connections.
The shared border's length leaves both precincts' outer perimeter (outer_len), as for any border.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import shape

from states import STATES  # noqa: E402


def restore(d, code):
    d = Path(d)
    crs = STATES[code]["crs"]
    graph = json.loads((d / "graph.json").read_text())
    prec = json.loads((d / "precincts.json").read_text())
    lake = json.loads((d / "lake_borders.json").read_text())
    links = json.loads((d / "links.json").read_text()) if (d / "links.json").exists() else {}
    cross = json.loads((d / "crossings.json").read_text()) if (d / "crossings.json").exists() else []
    pairs = lake["pairs"]
    if not pairs:
        print(f"[{code}] nothing to restore", flush=True)
        return
    pids, geoms = [], []
    with open(d / "tiles_precincts.geojsonl") as f:
        for line in f:
            ft = json.loads(line)
            pids.append(ft["properties"]["pid"])
            geoms.append(shape(ft["geometry"]))
    proj = gpd.GeoSeries(geoms, crs=4326).to_crs(crs).values
    G = {}
    for p, g in zip(pids, proj):
        G.setdefault(p, []).append(g)
    def _union(v):  # a unit's parts as one multipolygon (no union: GEOS rejects some near-coincident rings)
        return shapely.multipolygons([q for g in v for q in shapely.get_parts(g)])
    G = {p: _union(v) for p, v in G.items()}
    allg = np.asarray([G[p] for p in sorted(G)], dtype=object)
    allp = np.asarray(sorted(G))
    tree = shapely.STRtree(shapely.buffer(allg, -1.0))
    # existing link lines (projected), for the crossing check
    ex = {}
    for k, v in links.items():
        seg = v.get("seg")
        if seg and seg[0] != seg[-1]:
            ex[int(k)] = gpd.GeoSeries([shapely.LineString(seg)], crs=4326).to_crs(crs).values[0]
    added, display, new_jumps = [], [], {}
    have = {(min(x, y), max(x, y)) for x, y, _ in graph}
    for a, b in pairs:
        if (min(a, b), max(a, b)) in have:
            continue
        x0, y0, x1, y1 = shapely.bounds(shapely.intersection(shapely.envelope(G[a]), shapely.envelope(G[b])))
        ca, cb = (shapely.clip_by_rect(shapely.boundary(G[x]), x0 - 1, y0 - 1, x1 + 1, y1 + 1) for x in (a, b))
        try:
            s = shapely.intersection(ca, cb)
        except shapely.errors.GEOSException:  # (nearly coincident segments: intersect on a 1 cm grid)
            s = shapely.intersection(ca, cb, grid_size=0.01)
        jumps, ok = [], True
        for x in (a, b):
            parts = list(shapely.get_parts(G[x]))
            touch = [q for q in parts if q.distance(s) <= 1.0]
            rest = [q for q in parts if q.distance(s) > 1.0]
            if not rest:
                continue
            # the way from the touching part(s) to the rest of the precinct (its nearest other part)
            jl = min((shapely.shortest_line(q, shapely.union_all(rest)) for q in touch), key=lambda q: q.length)
            over = [allp[i] for i in tree.query(jl, predicate="intersects") if allp[i] not in (a, b)]
            if over:
                ok = False
                break
            jumps.append(jl)
        if not ok:
            display.append([a, b])
            continue
        k = len(graph)
        graph.append([a, b, round(float(s.length), 1)])
        prec["outer_len"][a] = round(max(0.0, prec["outer_len"][a] - s.length), 1)
        prec["outer_len"][b] = round(max(0.0, prec["outer_len"][b] - s.length), 1)
        added.append(k)
        if jumps:
            jl = max(jumps, key=lambda q: q.length)
            new_jumps[k] = jl
            ll = gpd.GeoSeries([jl], crs=crs).to_crs(4326).get_coordinates().values
            links[str(k)] = {"seg": [[round(float(x), 5), round(float(y), 5)] for x, y in ll], "over": [],
                             "kind": "piece"}
    # crossings: each new jump line against existing link lines and the other new jumps
    allj = {**ex, **new_jumps}
    keys = list(allj)
    jt = shapely.STRtree([allj[k] for k in keys])
    n_cross = 0
    for k, jl in new_jumps.items():
        for i in jt.query(jl, predicate="crosses"):
            o = keys[i]
            if o != k and not (o in new_jumps and o < k):
                cross.append([min(k, o), max(k, o)])
                n_cross += 1
    (d / "graph.json").write_text(json.dumps(graph))
    (d / "precincts.json").write_text(json.dumps(prec))
    (d / "links.json").write_text(json.dumps(links))
    (d / "crossings.json").write_text(json.dumps(cross))
    print(f"[{code}] {len(added)} borders restored as edges ({len(new_jumps)} through a separate part of a precinct, "
          f"{n_cross} crossing pairs recorded); {len(display)} left display-only (the way across passes over another "
          f"precinct)", flush=True)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        restore(p, Path(p).resolve().name)
