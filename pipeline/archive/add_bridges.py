"""Add bridges and tunnels a build missed (road files that were not downloaded yet when it ran) to a state that is
already built, without rebuilding it.

    MANDER_BUILD_OUT=data/trial .venv/bin/python pipeline/archive/add_bridges.py SC [--dry-run]

Reads every TIGER road file in data/raw/<ST>/roads and applies the build's own bridge rule (build_state.water_crossings):
the parts of roads over open water (in a built state: outside every precinct shape, since the shapes hold their owned
water) whose two ends touch two different units that aren't connected yet, running fairly directly (length at most
1.6 x the straight distance + 50 m, at least 30 m); crossings at one place (decks, directions, ramps) count once, the
longest. Each becomes a "bridge" link: an edge appended to graph.json and its line in links.json, as the build writes
them. The next full build finds the same bridges itself.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import os

import geopandas as gpd
import numpy as np
import shapely

from build_state import ROOT, water_crossings  # noqa: E402
from states import STATES  # noqa: E402


def main(code, dry=False):
    st = STATES[code]
    out = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "web/public/data")).resolve() / code
    P = json.loads((out / "precincts.json").read_text())
    edges = json.loads((out / "graph.json").read_text())
    links = json.loads((out / "links.json").read_text()) if (out / "links.json").exists() else {}  # (older builds: none)
    tiles = out / "tiles_precincts.geojsonl"
    if not tiles.exists():  # (live layout: the shapes are build files, in data/build/<ST>)
        tiles = ROOT / "data/build" / code / "tiles_precincts.geojsonl"
    t = gpd.read_file(tiles).set_index("pid").sort_index().to_crs(st["crs"])
    geoms = t.geometry.values
    tree = shapely.STRtree(geoms)
    have = {(min(a, b), max(a, b)) for a, b, _ in edges}
    files = sorted((ROOT / "data/raw" / code / "roads").glob("tl_*_roads.zip"))
    roads = gpd.GeoSeries(np.concatenate([gpd.read_file(f, columns=[]).geometry.values for f in files]),
                          crs=4269).to_crs(st["crs"]).values
    print(f"[{code}] {len(files)} road files, {len(roads):,} road segments")
    # roads over open water: outside every unit's shape (1 m of slack at the shores, as in the build)
    land = shapely.union_all(shapely.buffer(geoms, 1.0))
    shapely.prepare(land)
    off = roads[~shapely.contains(land, roads)]
    over = [pc for g in off for pc in shapely.get_parts(shapely.difference(g, land))
            if pc.geom_type == "LineString" and not pc.is_empty]
    cands = water_crossings(over, geoms, tree, lambda p, q: (min(p, q), max(p, q)) in have)
    if not cands:
        print(f"[{code}] no missing bridges")
        return
    blobs = shapely.get_parts(shapely.union_all([shapely.buffer(c[2], 150.0) for c in cands]))
    bt = shapely.STRtree(blobs)
    groups = {}
    for c in cands:
        groups.setdefault(int(bt.query(c[2], predicate="intersects")[0]), []).append(c)
    added = 0
    for grp in groups.values():
        by = {}
        for p, q, piece in grp:
            by.setdefault((min(p, q), max(p, q)), []).append(piece)
        (p, q), pieces = max(by.items(), key=lambda kv: sum(x.length for x in kv[1]))
        piece = max(pieces, key=lambda x: x.length)
        print(f"[{code}] bridge: {P['geoid'][p]} (unit {p}) -- {P['geoid'][q]} (unit {q}), {piece.length / 1000:.2f} km "
              f"over water")
        if dry:
            continue
        edges.append([p, q, 0.0])
        have.add((p, q))
        seg = gpd.GeoSeries([piece], crs=st["crs"]).to_crs(4326).iloc[0]
        links[str(len(edges) - 1)] = {"seg": [[round(x, 5), round(y, 5)] for x, y in seg.coords], "over": [],
                                      "kind": "bridge"}
        added += 1
    if dry:
        print(f"[{code}] dry run: {len(groups)} crossings found, nothing written")
        return
    (out / "graph.json").write_text(json.dumps(edges))
    (out / "links.json").write_text(json.dumps(links, separators=(",", ":")))
    # (lake_borders.json is left alone: its offset is where the display-only borders start in the tiles' numbering,
    # which links appended to the graph don't change -- links aren't in the tiles)
    print(f"[{code}] {added} bridge connections added")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for c in args:
        main(c, dry="--dry-run" in sys.argv)
