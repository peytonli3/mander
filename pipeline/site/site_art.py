"""The faint line drawings behind the text pages' banners (user, 2026-12-29): web/public/art/<page>.svg, white lines on nothing.

    .venv/bin/python pipeline/site/site_art.py [home findings ...]

home: precincts of central North Carolina; findings: Texas's U.S. House districts and counties; methodology: Iowa's precincts, mostly township
squares; sources: rivers and coast of eastern North Carolina (Census area water); detecting: Pennsylvania's precincts. Drawings only: nothing is measured from them.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]
import json

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import shape

from states import STATES

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "web/public/art"
OUT.mkdir(exist_ok=True)


def lines(geoms, center, width, W, H, simplify=0.8, least=0.0):
    """The polygons' borders in a W x H drawing of `width` km around `center` (projected), each border once."""
    k = W / (width * 1000)
    x0, y1 = center[0] - W / k / 2, center[1] + H / k / 2
    box = shapely.box(x0, y1 - H / k, x0 + W / k, y1)
    geoms = np.array([g for g in geoms if g.intersects(box) and g.area * k * k > least])
    b = shapely.line_merge(shapely.union_all(shapely.boundary(geoms), grid_size=20)) if len(geoms) else None
    b = shapely.simplify(shapely.intersection(b, box.buffer(2 / k)), simplify / k)
    d = ""
    for g in shapely.get_parts(b):
        if g.geom_type != "LineString":
            continue
        c = [(round((x - x0) * k), round((y1 - y) * k)) for x, y in g.coords]
        c = [a for i, a in enumerate(c) if not i or a != c[i - 1]]
        if len(c) < 2:
            continue
        d += f"M{c[0][0]} {c[0][1]}l" + " ".join(f"{q[0] - p[0]} {q[1] - p[1]}" for p, q in zip(c, c[1:])).replace(" -", "-")
    return d


def svg(name, W, H, paths):
    body = "".join(f'<path d="{d}" stroke-width="{w}" stroke-opacity="{o}"/>' for d, w, o in paths)
    f = OUT / f"{name}.svg"
    f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" fill="none" stroke="#fff" stroke-linejoin="round">{body}</svg>')
    print(f.name, f.stat().st_size, "bytes")


def precincts(st):
    parts = {}
    for line in open(ROOT / "data/build" / st / "tiles_precincts.geojsonl"):
        f = json.loads(line)
        parts.setdefault(f["properties"]["pid"], []).append(shape(f["geometry"]))
    ids = sorted(parts)
    g = gpd.GeoSeries([shapely.union_all(parts[i]) for i in ids], crs=4326).to_crs(STATES[st]["crs"]).values
    county = np.array(json.loads((ROOT / "web/public/data" / st / "precincts.json").read_text())["county"])[ids]
    g = np.array([shapely.make_valid(x) for x in g])
    return g, [shapely.union_all(g[county == c], grid_size=1) for c in np.unique(county)]


def at(st, lon, lat):
    p = gpd.GeoSeries([shapely.Point(lon, lat)], crs=4326).to_crs(STATES[st]["crs"]).iloc[0]
    return p.x, p.y


W, H = 1800, 500


def home():
    g, cty = precincts("NC")
    c = at("NC", -79.6, 35.75)
    svg("home", W, 800, [(lines(g, c, 200, W, 800), 1, 0.55), (lines(cty, c, 200, W, 800), 2, 0.8)])


def methodology():
    g, cty = precincts("IA")
    c = at("IA", -93.4, 42.0)
    svg("methodology", W, H, [(lines(g, c, 260, W, H), 1, 0.6), (lines(cty, c, 260, W, H), 2.2, 0.8)])


def findings():
    cd = json.loads((ROOT / "web/public/data/TX/enacted.json").read_text())["congress"]["district"]
    parts = {}
    for line in open(ROOT / "data/build/TX/tiles_precincts.geojsonl"):
        f = json.loads(line)
        parts.setdefault(cd[f["properties"]["pid"]], []).append(shape(f["geometry"]))
    g = [shapely.union_all([shapely.make_valid(q) for q in v]) for v in parts.values()]
    g = gpd.GeoSeries(g, crs=4326).to_crs(STATES["TX"]["crs"]).values
    # (without the specks between precincts)
    g = [shapely.union_all([shapely.Polygon(q.exterior) for q in shapely.get_parts(x) if q.geom_type == "Polygon" and q.area > 5e6]) for x in g]
    c, cty = at("TX", -96.4, 31.2), precincts("TX")[1]
    cty = [shapely.union_all([shapely.Polygon(q.exterior) for q in shapely.get_parts(x) if q.geom_type == "Polygon" and q.area > 5e6]) for x in cty]
    svg("findings", W, H, [(lines(cty, c, 480, W, H, 1.0), 1, 0.55), (lines(np.array(g), c, 480, W, H, 1.0), 2.2, 0.9)])


def sources():
    c, near, w = at("NC", -76.7, 35.35), (-78.6, 34.6, -75.0, 36.1), []
    for f in sorted((ROOT / "data/raw/NC/areawater").glob("*.zip")):  # (one county at a time, the bigger waters: little memory)
        q = gpd.read_file(f, bbox=near, columns=["AWATER"])
        if len(q := q[q["AWATER"] > 150_000]):
            w += list(shapely.simplify(q.geometry.to_crs(STATES["NC"]["crs"]).values, 60))
    sea = shapely.union_all(shapely.make_valid(np.array(w)), grid_size=20)
    big = [q for q in shapely.get_parts(sea) if q.geom_type == "Polygon"]
    shore = shapely.union_all([q for q in big if q.area > 5e7])
    # depth lines: the shore again, further and further out, fainter each time
    rings = [([q for q in shapely.get_parts(shore.buffer(-m)) if q.area > 3e6], o) for m, o in ((900, .45), (2000, .32), (3400, .22), (5200, .15))]
    svg("sources", W, H, [(lines(big, c, 250, W, H, 0.7, 6), 1.3, 0.85)] + [(lines(r, c, 250, W, H, 1.0), 1, o) for r, o in rings])


def detecting():
    g, cty = precincts("PA")
    c = at("PA", -76.9, 40.5)
    svg("detecting", W, H, [(lines(g, c, 230, W, H), 1, 0.55), (lines(cty, c, 230, W, H), 2, 0.8)])


for f in (home, findings, detecting, methodology, sources):
    if not sys.argv[1:] or f.__name__ in sys.argv[1:]:  # (names: those drawings only)
        f()
