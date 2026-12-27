"""Display-only borders: precinct borders that are not graph edges (dropped by the island rule: a border reaching a
precinct only through an uninhabited, not-joined part of it) still get a line, so district lines have no gaps.

    .venv/bin/python pipeline/build/display_borders.py <folder with the state's built files> [...]

Neighbors sharing at least 10 m of border (the rook rule) with no edge in graph.json get a line in the tiles' edges
layer (eid = lake_borders offset + k) and a pair in lake_borders.json; the viewer draws such a border when its two
precincts are in different districts. Contiguity is unchanged (graph.json is not touched). Rewrites tiles_edges.geojsonl,
lake_borders.json and precincts.pmtiles in that folder; safe to run again.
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
from shapely.geometry import mapping, shape

from states import STATES  # noqa: E402

MIN_SHARED_M = 10.0  # the rook rule's minimum shared border (build_state adjacency)


def patch(d, code):
    d = Path(d)
    graph = json.loads((d / "graph.json").read_text())
    lb = d / "lake_borders.json"
    offset = json.loads(lb.read_text())["offset"] if lb.exists() else len(graph)
    n_tile = json.loads((d / "precincts.json").read_text()).get("n_tile_edges", offset)
    have = {(min(a, b), max(a, b)) for a, b, _ in graph[:n_tile]}  # (the drawn edges; restored borders need lines too)
    pids, geoms = [], []
    with open(d / "tiles_precincts.geojsonl") as f:
        for line in f:
            ft = json.loads(line)
            pids.append(ft["properties"]["pid"])
            geoms.append(shape(ft["geometry"]))
    crs = STATES[code]["crs"]
    g = gpd.GeoSeries(geoms, crs=4326).to_crs(crs).values
    pids = np.asarray(pids)
    bnd = shapely.boundary(g)
    tree = shapely.STRtree(g)
    i, j = tree.query(g, predicate="intersects")
    m = (pids[i] < pids[j])
    i, j = i[m], j[m]
    pairs, lines = [], []
    for a, b in zip(i, j):
        key = (int(pids[a]), int(pids[b]))
        if key in have:
            continue
        # (only the boundaries inside the pair's common box: whole outlines of big shapes take minutes per pair)
        x0, y0, x1, y1 = shapely.bounds(shapely.intersection(shapely.envelope(g[a]), shapely.envelope(g[b])))
        cl = lambda q: shapely.clip_by_rect(q, x0 - 1, y0 - 1, x1 + 1, y1 + 1)  # noqa: E731
        try:
            s = shapely.line_merge(shapely.intersection(cl(bnd[a]), cl(bnd[b])))
        except shapely.errors.GEOSException:  # (nearly coincident segments: intersect on a 1 cm grid)
            s = shapely.line_merge(shapely.intersection(cl(bnd[a]), cl(bnd[b]), grid_size=0.01))
        if s.is_empty or s.length < MIN_SHARED_M:
            continue
        pairs.append(list(key))
        lines.append(s)
        have.add(key)
    wgs = gpd.GeoSeries(lines, crs=crs).to_crs(4326).values if lines else []
    te = d / "tiles_edges.geojsonl"
    kept = [ln for ln in te.read_text().splitlines() if json.loads(ln)["properties"]["eid"] < offset]
    with open(te, "w") as f:
        for ln in kept:
            f.write(ln + "\n")
        for k, s in enumerate(wgs):
            f.write(json.dumps({"type": "Feature", "properties": {"eid": offset + k}, "geometry": mapping(s)}) + "\n")
    (d / "lake_borders.json").write_text(json.dumps({"offset": offset, "pairs": pairs}))
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    args = []
    for name in ("precincts", "edges", "outline"):
        args += ["-L", f"{name}:{d / f'tiles_{name}.geojsonl'}"]
    subprocess.run([tippecanoe, "-o", str(d / "precincts.pmtiles"), "--force", "-Z", "1", "-z", "12",
                    "--detect-shared-borders", "--no-feature-limit", "--no-tile-size-limit",
                    "--no-tiny-polygon-reduction", "-P", "--quiet", *args], check=True)
    print(f"[{code}] {len(pairs)} display-only borders (no graph edge) added to the tiles", flush=True)
    return len(pairs)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        patch(p, Path(p).resolve().name)
