"""Data and drawings for the site's text pages. Run again after the live maps, a state or an enacted map change.

findings: Numbers for the charts on the site's Findings and Detecting pages: web/public/data/US/findings.json, from the live
U.S. House maps (2024 presidential votes). Run it again after the live maps change, then check the numbers typed in
docs/pages/*.md against it.

    .venv/bin/python pipeline/site/pages.py findings

Totals cover all 435 seats (user, 2026-12-25): the six one-district states count the same on every map. "Best" = the best map the site has, not a proven maximum.

home: The main page's drawings (user, 2026-12-25): web/src/pages/home-maps.json, small enough to ship with the page.

    MANDER_TRIAL=1 .venv/bin/python pipeline/site/pages.py home

North Carolina's U.S. House districts in three maps of the site (most Republican seats, proportional, most Democratic seats; no
compactness limit), a patch of its precincts, and the random maps' Democratic seats. Run again when those maps change.

sources: The state table on the site's Sources page: web/public/data/US/sources.json, from each live state's enacted.json.
Run it again after a state or an enacted plan is added or changed.

    .venv/bin/python pipeline/site/pages.py sources

art: The faint line drawings behind the text pages' banners (user, 2026-12-29): web/public/art/<page>.svg, white lines on nothing.

    .venv/bin/python pipeline/site/pages.py art [home findings ...]

home: precincts of central North Carolina; findings: Texas's U.S. House districts and counties; methodology: Iowa's precincts, mostly township
squares; sources: rivers and coast of eastern North Carolina (Census area water); detecting: Pennsylvania's precincts. Drawings only: nothing is measured from them.
"""
from pipeline.core import limits  # noqa: F401  (memory cap: first, before anything heavy loads)
import json
import os
import re
import sys
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import shape

from pipeline.core.maps import load_optimized, read_plans
from pipeline.core.states import STATES

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "web/public/data"
WEB = ROOT / "data/trial" if os.environ.get("MANDER_TRIAL") else LIVE  # (MANDER_TRIAL=1: the trial maps)


# ------------------------------------------------------------------ findings

LEVELS = ["0", "40", "60", "80"]  # compactness levels, % of the state's scale
EXAMPLES = ["TX", "FL", "NC", "CA", "IL", "TN", "PA", "MA"]  # the small charts (web/src/pages/charts.ts picks from these)


def findings_main():
    tot = {"seats": 0, "enacted_d": 0, "random_d": 0.0, "enacted_close": 0, "random_close": 0.0, "competitive_close": 0}
    fair = {k: 0 for k in ("compact", "proportional", "symmetric", "competitive")}
    best = {}    # rule -> {"rep": seats, "dem": seats}
    margin = {}  # line -> {"rep": seats past it, "dem": ...}
    won = {t: {"own": [], "other": []} for t in ("rep", "dem")}  # winners' two-party shares in the unrestricted maps
    won_random = {"rep": [], "dem": []}
    examples, missing, states = {}, [], 0
    for f in sorted(WEB.glob("*/optimized_congress.json")):
        d, st = f.parent, f.parent.name
        m = json.loads(f.read_text())
        K = m["seats"]
        p = json.loads((d / "precincts.json").read_text())
        dem, rep = np.array(p["dem"], float), np.array(p["rep"], float)
        read = lambda g: read_plans(d / g, p["n"])  # noqa: E731,B023

        def shares(plan):
            a, b = np.bincount(plan, dem, K + 1)[1:], np.bincount(plan, rep, K + 1)[1:]  # noqa: B023
            return a / np.maximum(a + b, 1e-9)
        close = lambda s: int(((s >= 0.45) & (s <= 0.55)).sum())  # noqa: E731
        en = json.loads((d / "enacted.json").read_text())["congress"]
        es = shares(np.array(en["district"]))
        rs = json.loads((d / "ensemble_congress_stats.json").read_text())
        r_seats = np.array(rs["dem_seats"])
        states += 1
        tot["seats"] += K
        tot["enacted_d"] += int((es > 0.5).sum())
        tot["random_d"] += float(r_seats.mean())
        tot["enacted_close"] += close(es)
        tot["random_close"] += float(np.mean(rs["competitive"]))
        first = {k: next((e for e in m["plans"] if e["kind"] == k and not e.get("rank")), None) for k in fair}
        for k, e in first.items():
            fair[k] += e["dem_seats"]
        tot["competitive_close"] += first["competitive"]["competitive"]
        plans = read("optimized_congress.bin.gz")
        for t in ("rep", "dem"):
            for county in (False, True):
                for lv, fl in zip(LEVELS, m["pp_floor_levels"]["county" if county else "off"]):
                    for mg in (0.0, 0.05, 0.1):
                        hit = [(i, e) for i, e in enumerate(m["plans"]) if e["kind"] == "gerrymander" and not e.get("rank")
                               and e["target"] == t and e["county"] == county and abs(e["margin"] - mg) < 1e-9
                               and abs(e["pp_floor"] - fl) < 1e-6]
                        if not hit:
                            missing.append(f"{st} {t} {county} {lv} {mg}")
                            continue
                        i, e = hit[0]
                        if mg == 0:
                            key = ("county " if county else "") + lv
                            best.setdefault(key, {"rep": 0, "dem": 0})[t] += e["wins"]
                        if lv == "0" and not county:
                            s = shares(plans[i])
                            s = s if t == "dem" else 1 - s
                            margin.setdefault(str(int(round(mg * 200))), {"rep": 0, "dem": 0})[t] += int((s > 0.5 + mg).sum())
                            if mg == 0:
                                won[t]["own"] += s[s > 0.5].tolist()
                                won[t]["other"] += (1 - s[s <= 0.5]).tolist()
        ens = read("ensemble_congress.bin.gz")[::20]
        for pl in ens:
            s = shares(pl)
            won_random["dem"] += s[s > 0.5].tolist()
            won_random["rep"] += (1 - s[s <= 0.5]).tolist()
        if st in EXAMPLES:
            lo, hi = int(min(r_seats.min(), (es > 0.5).sum())), int(max(r_seats.max(), (es > 0.5).sum()))
            examples[st] = {"name": p.get("name"), "seats": K, "enacted": int((es > 0.5).sum()), "plan": en["plan"],
                            "vote": round(float(dem.sum() / (dem.sum() + rep.sum())), 4), "maps": len(r_seats),
                            "counts": {str(k): int((r_seats == k).sum()) for k in range(lo, hi + 1)}}
    single = 0  # the one-district states: the same seat on every map
    for d in sorted(WEB.glob("??")):
        if d.name in ("US", "DC") or (d / "optimized_congress.json").exists():
            continue
        p = json.loads((d / "precincts.json").read_text())
        s = sum(p["dem"]) / (sum(p["dem"]) + sum(p["rep"]))
        t, top, is_close = ("dem" if s > 0.5 else "rep"), max(s, 1 - s), int(0.45 <= s <= 0.55)
        single += 1
        tot["seats"] += 1
        for k in ("enacted_d", "random_d"):
            tot[k] += int(s > 0.5)
        for k in ("enacted_close", "random_close", "competitive_close"):
            tot[k] += is_close
        for k in fair:
            fair[k] += int(s > 0.5)
        for x in best.values():
            x[t] += 1
        for mg, x in margin.items():
            x[t] += int(top > 0.5 + int(mg) / 200)
        won[t]["own"].append(top)
        won["rep" if t == "dem" else "dem"]["other"].append(top)
        won_random[t] += [top] * 50  # (as many copies as sampled random maps)
    assert tot["seats"] == 435, f"{tot['seats']} seats, {single} one-district states"
    avg = lambda v: round(100 * float(np.mean(v)), 1)  # noqa: E731
    out = {"generated": time.strftime("%Y-%m-%d"), "states": states,
           **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in tot.items()}, "fair": fair, "best": best,
           "margin": margin, "winners": {"gerrymander": {t: {w: avg(v) for w, v in x.items()} for t, x in won.items()},
                                         "random": {t: avg(v) for t, v in won_random.items()}},
           "examples": {s: examples[s] for s in EXAMPLES if s in examples}, "missing": missing}
    (WEB / "US").mkdir(exist_ok=True)
    (WEB / "US/findings.json").write_text(json.dumps(out, indent=1))
    print(f"wrote US/findings.json: {states} states, {tot['seats']} seats; {len(missing)} settings without a map")


# ---------------------------------------------------------------------- home

def home_main():
    ST, WIDTH = "NC", 600  # drawing width in px
    src = WEB / ST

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

    m, plans = load_optimized(src, "congress")
    seats = m["seats"]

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


# ------------------------------------------------------------------- sources

def sources_main():
    out = []
    for f in sorted(LIVE.glob("??/enacted.json")):
        if f.parent.name == "US":
            continue
        name = json.loads((f.parent / "precincts.json").read_text())["name"]
        plans = []
        for key, c in json.loads(f.read_text()).items():
            if not isinstance(c, dict) or not c.get("plan"):
                continue
            for e, old in ((c, ""), (c.get("before"), ", before the redraw"), *((o, f", {o['note']}") for o in c.get("others") or [])):
                if not e:
                    continue
                src = re.sub(r" \((NationalCD119|plans as submitted|as submitted|blocks by|district shapes)[^()]*(\([^()]*\)[^()]*)*\)", "", e.get("source") or "")
                plan = re.sub(r"^congressional plan in force", "Congressional plan in force", e["plan"])
                plans.append({"chamber": c.get("label") or key, "plan": plan + old, "source": src})
        if plans:
            out.append({"state": name, "plans": plans})
    out.sort(key=lambda s: s["state"])
    (LIVE / "US/sources.json").write_text(json.dumps(out, indent=1))
    print(f"wrote US/sources.json: {len(out)} states, {sum(len(s['plans']) for s in out)} plans")


# ----------------------------------------------------------------------- art

OUT = ROOT / "web/public/art"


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


def draw_home():
    g, cty = precincts("NC")
    c = at("NC", -79.6, 35.75)
    svg("home", W, 800, [(lines(g, c, 200, W, 800), 1, 0.55), (lines(cty, c, 200, W, 800), 2, 0.8)])


def draw_methodology():
    g, cty = precincts("IA")
    c = at("IA", -93.4, 42.0)
    svg("methodology", W, H, [(lines(g, c, 260, W, H), 1, 0.6), (lines(cty, c, 260, W, H), 2.2, 0.8)])


def draw_findings():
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


def draw_sources():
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


def draw_detecting():
    g, cty = precincts("PA")
    c = at("PA", -76.9, 40.5)
    svg("detecting", W, H, [(lines(g, c, 230, W, H), 1, 0.55), (lines(cty, c, 230, W, H), 2, 0.8)])


def art_main():
    OUT.mkdir(exist_ok=True)
    draw = {"home": draw_home, "findings": draw_findings, "detecting": draw_detecting, "methodology": draw_methodology, "sources": draw_sources}
    for name in sys.argv[1:] or draw:  # (names: those drawings only)
        draw[name]()


COMMANDS = {"findings": findings_main, "home": home_main, "sources": sources_main, "art": art_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv.pop(1)]()
