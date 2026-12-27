"""The main page's drawings (user, 2026-12-25): web/src/pages/home-maps.json, small enough to ship with the page.

    MANDER_TRIAL=1 .venv/bin/python pipeline/site/site_home.py

North Carolina's U.S. House districts in three maps of the site (most Republican seats, proportional, most Democratic seats; no
compactness limit), a patch of its precincts, and the random maps' Democratic seats. Run again when those maps change.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import os

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import shape

from states import STATES

ROOT = Path(__file__).resolve().parents[2]
ST, WIDTH = "NC", 600  # drawing width in px
src = ROOT / ("data/trial" if os.environ.get("MANDER_TRIAL") else "web/public/data") / ST

p = json.loads((src / "precincts.json").read_text())
n, dem, rep = p["n"], np.array(p["dem"], float), np.array(p["rep"], float)
parts = {}
for line in open((src if os.environ.get("MANDER_TRIAL") else ROOT / "data/build" / ST) / "tiles_precincts.geojsonl"):
    f = json.loads(line)
    parts.setdefault(f["properties"]["pid"], []).append(shape(f["geometry"]))
geo = gpd.GeoSeries([shapely.union_all(parts[i]) for i in range(n)], crs=4326).to_crs(STATES[ST]["crs"]).values
geo = np.array([shapely.make_valid(g) for g in geo])
x0, y0, x1, y1 = shapely.total_bounds(geo)
k = WIDTH / (x1 - x0)


def path(g, ox=x0, oy=y1, s=k, d=1):
    out = ""
    for q in shapely.get_parts(g):
        if q.geom_type != "Polygon":
            continue
        for r in (q.exterior, *q.interiors):
            c = [(round((x - ox) * s, d), round((oy - y) * s, d)) for x, y in r.coords]
            c = [a for i, a in enumerate(c) if not i or a != c[i - 1]]
            if len(c) > 3:
                out += "M" + "L".join(f"{x:g} {y:g}" for x, y in c[:-1]) + "Z"
    return out


m = json.loads((src / "optimized_congress.json").read_text())
seats = m["seats"]
plans = np.frombuffer(gzip.open(src / "optimized_congress.bin.gz").read(), np.uint8).reshape(-1, n)


def pick(kind, target=None):
    return next(i for i, q in enumerate(m["plans"]) if q["kind"] == kind and not q.get("rank") and
                (target is None or (q["target"] == target and not q["margin"] and not q["county"] and not q["pp_floor"])))


maps, index = {}, json.loads((src / "coarse/index.json").read_text())
for name, i in (("rep", pick("gerrymander", "rep")), ("fair", pick("proportional")), ("dem", pick("gerrymander", "dem"))):
    a = plans[i]
    fc = json.loads((src / "coarse" / f"{index[str(i)]}.json").read_text())  # (coarse_shapes.py: neighbors share their borders)
    got = {f["properties"]["district"]: shape(f["geometry"]) for f in fc["features"]}
    ds = gpd.GeoSeries([got[d] for d in range(1, seats + 1)], crs=4326).to_crs(STATES[ST]["crs"]).values
    ds = shapely.coverage_simplify(np.array(ds), 1 / k)
    # (specks the drawing can't show)
    ds = [shapely.multipolygons([shapely.Polygon(q.exterior, [r for r in q.interiors if shapely.Polygon(r).area * k * k > 2]) for q in shapely.get_parts(g) if q.geom_type == "Polygon" and q.area * k * k > 2]) for g in ds]
    v = [dem[a == d].sum() / (dem + rep)[a == d].sum() for d in range(1, seats + 1)]
    assert sum(x > .5 for x in v) == m["plans"][i]["dem_seats"]
    maps[name] = [[round(float(x), 4), path(g)] for x, g in zip(v, ds)]
# precincts east of Charlotte (card)
c = shapely.Point(455500, 158000)
w, h = 35000, 21000
box = shapely.box(c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2)
hit = [i for i in range(n) if geo[i].intersects(box)]
patch = [[round(float(dem[i] / max(dem[i] + rep[i], 1)), 3), path(shapely.simplify(geo[i].intersection(box), 100), c.x - w / 2, c.y + h / 2, 200 / w, 0)] for i in hit]
st = json.loads((src / "ensemble_congress_stats.json").read_text())
hist = np.bincount(st["dem_seats"], minlength=seats + 1).tolist()
E = json.loads((src / "enacted.json").read_text())["congress"]["district"]
won = int(sum(dem[np.array(E) == d].sum() > rep[np.array(E) == d].sum() for d in range(1, seats + 1)))
out = {"state": ST, "seats": seats, "size": [WIDTH, round((y1 - y0) * k)], "share": round(float(dem.sum() / (dem + rep).sum()), 4),
       "maps": maps, "patch": [x for x in patch if x[1]], "hist": hist, "enacted": won}
f = ROOT / "web/src/pages/home-maps.json"
f.write_text(json.dumps(out, separators=(",", ":")))
print(f, f.stat().st_size, "bytes;", {q: sum(v > .5 for v, _ in d) for q, d in maps.items()}, "patch", len(patch), "enacted", won, hist)
