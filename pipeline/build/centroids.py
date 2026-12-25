"""A point inside each unit (its representative point), for the circle display of a district's precincts.

    .venv/bin/python pipeline/build/centroids.py <state folder> [...]      -> <folder>/centroids.json: [[lon, lat], ...]
"""
import json
import sys
from pathlib import Path

import shapely
from shapely.geometry import shape


def make(d):
    d = Path(d)
    n = json.loads((d / "precincts.json").read_text())["n"]
    geom = {}
    with open(d / "tiles_precincts.geojsonl") as f:
        for line in f:
            ft = json.loads(line)
            k = ft["properties"]["pid"]
            g = shape(ft["geometry"])
            # (the largest piece: the point lands where the unit's main body is)
            big = max(shapely.get_parts(g), key=lambda q: q.area)
            if k not in geom or big.area > geom[k].area:
                geom[k] = big
    pts = [None] * n
    for k, g in geom.items():
        if k < n:
            p = shapely.point_on_surface(g)
            pts[k] = [round(p.x, 5), round(p.y, 5)]
    (d / "centroids.json").write_text(json.dumps(pts, separators=(",", ":")))
    print(f"[{d.name}] {sum(p is not None for p in pts)} of {n} unit points", flush=True)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        make(a)
