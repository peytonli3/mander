"""Cut the open ocean out of a built state's precinct shapes, without rebuilding it (North Carolina, 2026-12-05: its
precinct file reaches into the Atlantic). The unit numbering stays, so saved maps stay valid.

    MANDER_BUILD_OUT=data/trial .venv/bin/python pipeline/archive/clip_ocean_post.py NC [--dry-run]

The ocean: the Census water areas of type ocean/sea (TIGER AREAWATER, MTFCC H2053) in data/raw/<ST>/areawater. Each
unit touching it loses that water. Then, for the units that changed and their neighbors: area, and outer perimeter
(perimeter minus the borders shared with neighbors, at least 0); each changed border's shared length. A border left
under 10 m long (the build's own minimum) ran only through the ocean: it becomes a water link (two shores facing
each other across an inlet), with its line in links.json. Tile sources and precincts.pmtiles, centroids and the
zoomed-out shapes are remade. Old files go to <state>/_before_ocean_clip/.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import glob
import json
import os
import shutil
import subprocess

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import mapping, shape

from build_state import ROOT, _polygonal  # noqa: E402
from states import STATES  # noqa: E402

MIN_SHARED_M = 10.0  # the build's rook-adjacency minimum (shared border >= 10 m)
FILES = ["precincts.json", "graph.json", "links.json", "tiles_precincts.geojsonl", "tiles_edges.geojsonl",
         "tiles_outline.geojsonl", "precincts.pmtiles", "centroids.json"]


def main(code, dry=False):
    st = STATES[code]
    crs = st["crs"]
    out = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "web/public/data")).resolve() / code
    fs = sorted(glob.glob(str(ROOT / "data/raw" / code / "areawater" / "*.zip")))
    a = pd.concat([gpd.read_file(f, columns=["MTFCC"]) for f in fs])
    ocean = shapely.union_all(a[a.MTFCC == "H2053"].to_crs(crs).geometry.values)
    shapely.prepare(ocean)
    P = json.loads((out / "precincts.json").read_text())
    E = json.loads((out / "graph.json").read_text())
    links = json.loads((out / "links.json").read_text()) if (out / "links.json").exists() else {}
    feats = [json.loads(line) for line in open(out / "tiles_precincts.geojsonl")]
    t = gpd.GeoDataFrame({"pid": [f["properties"]["pid"] for f in feats]},
                         geometry=[shape(f["geometry"]) for f in feats], crs=4326).set_index("pid").sort_index().to_crs(crs)
    g = t.geometry.values.copy()
    hit = [int(i) for i in np.flatnonzero(shapely.intersects(g, ocean))]
    # land, for telling the shore's pieces from offshore slivers: the state's Census blocks with any land
    b = gpd.read_file(f"zip://{ROOT / 'data/raw' / code / 'blocks.zip'}", columns=["ALAND20"], engine="pyogrio")
    ltree = shapely.STRtree(b[b.ALAND20 > 0].to_crs(crs).geometry.values)
    near_ocean = shapely.buffer(ocean, 1.0)
    shapely.prepare(near_ocean)
    n_sliver = 0
    for i in hit:
        cut = _polygonal(shapely.make_valid(shapely.difference(g[i], ocean)))  # (polygons only: no stray lines or points)
        # offshore slivers: pieces left between the Census ocean and the unit's old offshore edge -- touching no land and
        # bordering the ocean -- go with the ocean (water pieces in the sounds don't border it, and stay)
        keep = [p for p in shapely.get_parts(cut)
                if len(ltree.query(p, predicate="intersects")) or not shapely.intersects(near_ocean, p)]
        n_sliver += len(shapely.get_parts(cut)) - len(keep)
        g[i] = _polygonal(shapely.union_all(keep)) if keep else cut
    print(f"[{code}] offshore slivers dropped: {n_sliver}")
    changed = set(hit)
    print(f"[{code}] ocean {ocean.area / 1e6:,.0f} km²; {len(hit)} units cut "
          f"({sum(t.geometry.values[i].area - g[i].area for i in hit) / 1e6:,.0f} km² removed)")
    # changed borders: new shared length; under the minimum -> a water link
    to_link, new_len = [], {}
    for k, (u, v, ln) in enumerate(E):
        if ln <= 0 or (u not in changed and v not in changed):
            continue
        s = float(shapely.length(shapely.intersection(shapely.buffer(g[u], 1.0, quad_segs=2), shapely.boundary(g[v]))))
        if s < MIN_SHARED_M:
            to_link.append(k)
        else:
            new_len[k] = round(s, 1)
    for k in to_link:
        print(f"[{code}] border {P['geoid'][E[k][0]]} -- {P['geoid'][E[k][1]]} ran only through the ocean: now a water link")
    if dry:
        print(f"[{code}] dry run: {len(new_len)} borders shortened, {len(to_link)} become water links; nothing written")
        return
    bak = out / "_before_ocean_clip"
    if not bak.exists():  # (a re-run must never overwrite the originals with already-clipped files)
        bak.mkdir()
        for f in FILES:
            if (out / f).exists():
                shutil.copy2(out / f, bak / f)
    for k, s in new_len.items():
        E[k][2] = s
    for k in to_link:
        u, v = E[k][0], E[k][1]
        E[k][2] = 0.0
        seg = gpd.GeoSeries([shapely.shortest_line(g[u], g[v])], crs=crs).to_crs(4326).iloc[0]
        links[str(k)] = {"seg": [[round(x, 5), round(y, 5)] for x, y in seg.coords], "over": [], "kind": "water"}
    # area and outer perimeter: the changed units and everyone bordering them
    touched = set(changed) | {w for u, v, _ in E for w in (u, v) if u in changed or v in changed}
    shared = {i: 0.0 for i in touched}
    for u, v, ln in E:
        if ln > 0:
            if u in shared:
                shared[u] += ln
            if v in shared:
                shared[v] += ln
    for i in touched:
        P["area"][i] = round(float(g[i].area), 1)
        P["outer_len"][i] = round(max(0.0, float(g[i].length) - shared[i]), 1)
    if any(isinstance(x, float) and x != x for x in P["area"] + P["outer_len"] + [e[2] for e in E]):
        raise SystemExit(f"[{code}] a NaN length or area: nothing written")  # (NaN is not valid JSON)
    (out / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    (out / "graph.json").write_text(json.dumps(E))
    (out / "links.json").write_text(json.dumps(links, separators=(",", ":")))
    # tile sources: the cut units' shapes; the changed borders' lines (a water link has none in the tiles)
    g4326 = gpd.GeoSeries(g, crs=crs).to_crs(4326).values
    for f in feats:
        p = f["properties"]["pid"]
        if p in changed:
            f["geometry"] = mapping(g4326[p])
    (out / "tiles_precincts.geojsonl").write_text("\n".join(json.dumps(f) for f in feats) + "\n")
    lines = []
    for line in open(out / "tiles_edges.geojsonl"):
        ft = json.loads(line)
        e = ft["properties"]["eid"]
        if e in to_link:
            continue
        if e in new_len:
            u, v = E[e][0], E[e][1]
            ln_ = shapely.intersection(shapely.buffer(g[u], 1.0, quad_segs=2), shapely.boundary(g[v]))
            ln_ = shapely.line_merge(shapely.union_all([x for x in shapely.get_parts(ln_)
                                                         if x.geom_type in ("LineString", "MultiLineString")]))
            w = gpd.GeoSeries([ln_], crs=crs).to_crs(4326).values[0] if not ln_.is_empty else None
            if w is not None and not w.is_empty:
                ft["geometry"] = mapping(w)  # (else the old line stays: a border shortened to points only)
        lines.append(json.dumps(ft))
    (out / "tiles_edges.geojsonl").write_text("\n".join(lines) + "\n")
    outline = shapely.MultiLineString([r for p in shapely.get_parts(shapely.buffer(shapely.union_all(
        shapely.buffer(g, 1.0, quad_segs=2)), -1.0, quad_segs=2)) for r in [p.exterior, *p.interiors]])
    (out / "tiles_outline.geojsonl").write_text(json.dumps(
        {"type": "Feature", "properties": {"part": 0},
         "geometry": mapping(gpd.GeoSeries([outline], crs=crs).to_crs(4326).values[0])}) + "\n")
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    tmp_pm = out / "precincts.tmp.pmtiles"
    subprocess.run([tippecanoe, "-o", str(tmp_pm), "--force", "-Z", "1", "-z", "12", "--detect-shared-borders",
                    "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction", "-P", "--quiet"]
                   + [x for name in ("precincts", "edges", "outline") for x in ("-L", f"{name}:{out / f'tiles_{name}.geojsonl'}")],
                   check=True)
    tmp_pm.replace(out / "precincts.pmtiles")  # (swapped in whole: never a half-written file served)
    env = {**os.environ, "COARSE_FORCE": "1"}
    subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "pipeline/build/centroids.py"), str(out)], check=True, env=env)
    (out / "coarse" / "units.wkb").unlink(missing_ok=True)
    subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "pipeline/build/coarse_shapes.py"), str(out)],
                   check=True, env=env)
    print(f"[{code}] done: {len(changed)} units cut, {len(new_len)} borders shortened, {len(to_link)} water links "
          f"(old files in {bak})")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0], dry="--dry-run" in sys.argv)
