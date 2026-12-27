"""Files behind the Draw tab's Export menu (user, 2026-12-14), per state:

    .venv/bin/python pipeline/build/export_files.py RI [CA ...]        (MANDER_TRIAL=1: the trial folders)

  blocks.csv.gz      every 2020 Census block ("GEOID20,unit"): the unit holding the block's interior point (the rule
                     the enacted plans' splits use); a block in no unit goes to the nearest one. The block assignment
                     export maps each unit to its district through this file.
  shapes.topo.json.gz  the unit shapes as TopoJSON (web/scripts/topo.mjs: about 10 m), merged into districts in the
                     browser for the GeoJSON, shapefile and KML exports.
Live: unit shapes from data/build/<ST>/tiles_precincts.geojsonl, written to web/public/data/<ST>; trial: both in
data/trial/<ST>. Each unit's block population is checked against precincts.json (differences listed)."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import os
import subprocess
import tempfile

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import shape

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def run(code):
    trial = bool(os.environ.get("MANDER_TRIAL"))
    out = ROOT / ("data/trial" if trial else "web/public/data") / code
    src = (out if trial else ROOT / "data/build" / code) / "tiles_precincts.geojsonl"
    p = json.loads((out / "precincts.json").read_text())
    n = p["n"]
    feats, geom = [], [None] * n
    for line in open(src):
        f = json.loads(line)
        k = f["properties"]["pid"]
        g = shape(f["geometry"])
        geom[k] = g if geom[k] is None else shapely.union_all([geom[k], g])
    missing = [k for k in range(n) if geom[k] is None]
    if missing:
        raise SystemExit(f"[{code}] units without a shape: {missing[:10]}")
    # shapes
    for k, g in enumerate(geom):
        g = shapely.set_precision(shapely.make_valid(g), 1e-6)
        polys = [q for q in shapely.get_parts(g) if q.geom_type in ("Polygon", "MultiPolygon") and not q.is_empty]
        g = shapely.union_all(polys) if polys else g
        feats.append({"type": "Feature", "id": k, "properties": {}, "geometry": shapely.geometry.mapping(g)})
    with tempfile.TemporaryDirectory() as td:
        gj, tj = Path(td) / "u.geojson", Path(td) / "u.topo.json"
        gj.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
        subprocess.run(["node", str(ROOT / "web/scripts/topo.mjs"), str(gj), str(tj)], check=True, cwd=ROOT / "web")
        with gzip.open(out / "shapes.topo.json.gz", "wb", compresslevel=9) as fo:
            fo.write(tj.read_bytes())
    # blocks
    crs = STATES[code]["crs"]
    gp = list(gpd.GeoSeries(geom, crs=4326).to_crs(crs).values)
    bl = gpd.read_file(ROOT / "data/raw" / code / "blocks.zip", columns=["GEOID20", "POP20"], engine="pyogrio").to_crs(crs)
    pts = shapely.point_on_surface(bl.geometry.values)
    tree = shapely.STRtree(np.array(gp, dtype=object))
    bi, ui = tree.query(pts, predicate="within")
    unit = np.full(len(bl), -1)
    unit[bi] = ui
    miss = unit < 0
    if miss.any():
        unit[miss] = tree.nearest(pts[miss])
    order = np.argsort(bl.GEOID20.values)
    with gzip.open(out / "blocks.csv.gz", "wt", compresslevel=9) as fo:
        fo.write("GEOID20,unit\n")
        for i in order:
            fo.write(f"{bl.GEOID20.values[i]},{unit[i]}\n")
    pop = np.bincount(unit, weights=bl.POP20.values.astype(float), minlength=n)
    off = [(k, p["geoid"][k], int(p["pop"][k]), int(pop[k])) for k in range(n) if int(pop[k]) != int(p["pop"][k])]
    sz = lambda f: (out / f).stat().st_size / 1e6  # noqa: E731
    print(f"[{code}] {len(bl)} blocks ({int(miss.sum())} by nearest unit); shapes {sz('shapes.topo.json.gz'):.1f} MB, "
          f"blocks {sz('blocks.csv.gz'):.1f} MB; units whose block population differs from precincts.json: {len(off)}"
          + (f" (largest {sorted(off, key=lambda r: -abs(r[2] - r[3]))[:3]})" if off else ""), flush=True)


if __name__ == "__main__":
    for c in sys.argv[1:]:
        run(c)
