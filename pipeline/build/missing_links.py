"""Links over water that the rules call for and a finished state's graph doesn't have (2026-12-15; report only).

    MANDER_TRIAL=1 .venv/bin/python pipeline/build/missing_links.py TX --before data/backup/before-finish/trial/TX/web --json out.json

The build adds water links, bridges and ferries, then finish_state.py gives a unit's separate pieces to their neighbors or
makes them units. Two units that touched only through such a piece no longer do, and the build never looked for a bridge
there because they touched (Mustang Island, Texas). So the links are looked for again on the final shapes, with the build's
own rules (`find`; user, 2026-12-15: "make bridge/ferries the last step of the build process" -- finish_state.py calls it
last, before the checks): water links (up to water_contiguity_m between landmasses, both ends populated), bridges
(water_crossings), ferries (add_ferries); then a link over another unit goes to the first unit it crosses, and an empty
island keeps one connection. Run by itself, this only reports: each finding says whether the two units were connected
before the pass.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import argparse
import json
import re

import geopandas as gpd
import numpy as np
import shapely

import limits  # noqa: E402,F401
from build_state import ROOT, add_ferries, add_water_edges, drop_over_links, water_crossings  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

root = lambda g: re.sub(r"(~[es]\d+)+$", "", g)  # noqa: E731  (the unit a finishing-pass piece came from)


def units(d, crs):
    P = json.loads((d / "precincts.json").read_text())
    t = gpd.read_file(d / "tiles_precincts.geojsonl", engine="pyogrio").set_index("pid").sort_index().to_crs(crs)
    assert len(t) == P["n"], f"{d}: {len(t)} shapes for {P['n']} units"
    return P, t.geometry.values


def masses(n, edges):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    e = np.array([(a, b) for a, b, ln in edges if ln > 0], dtype=np.int64).reshape(-1, 2)
    return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)), directed=False)[1]


def bridges(code, crs, geoms, tree, have):
    """water_crossings on the parts of roads outside every unit, county by county (as add_bridges.py, less memory)."""
    over = []
    files = sorted((ROOT / "data/raw" / code / "roads").glob("tl_*_roads.zip"))
    for f in files:
        roads = shapely.get_parts(gpd.read_file(f, columns=[], engine="pyogrio").to_crs(crs).geometry.values)
        r, u = tree.query(roads, predicate="intersects")
        inside = np.bincount(r, shapely.length(shapely.intersection(roads[r], geoms[u])), len(roads))
        for i in np.flatnonzero(inside < shapely.length(roads) - 1.0):
            near = tree.query(roads[i], predicate="dwithin", distance=1.0)
            g = shapely.difference(roads[i], shapely.union_all(shapely.buffer(geoms[near], 1.0))) if len(near) else roads[i]
            over += [q for q in shapely.get_parts(g) if q.geom_type == "LineString" and not q.is_empty]
    cands = water_crossings(over, geoms, tree, lambda p, q: (min(p, q), max(p, q)) in have) if over else []
    if not cands:
        return [], len(files)
    blobs = shapely.STRtree(shapely.get_parts(shapely.union_all([shapely.buffer(c[2], 150.0) for c in cands])))
    groups, out = {}, []
    for c in cands:
        groups.setdefault(int(blobs.query(c[2], predicate="intersects")[0]), []).append(c)
    for grp in groups.values():  # crossings at one place count once: the longest pair
        by = {}
        for p, q, line in grp:
            by.setdefault((min(p, q), max(p, q)), []).append(line)
        (p, q), ls = max(by.items(), key=lambda kv: sum(x.length for x in kv[1]))
        out.append((p, q, max(ls, key=lambda x: x.length)))
    return out, len(files)


def find(code, geoms, parts, pop, geoid, county, edges):
    """The links the rules call for that `edges` [(a, b, border length; 0: a link)] lacks: ([(kind, a, b, line)], road files
    read). parts: the piece of each unit a link may start from (finish_state.main_parts). States without a water rule (water_contiguity_m) have none."""
    st, n, pop = STATES[code], len(geoms), np.asarray(pop)
    if not st.get("water_contiguity_m"):
        return [], 0
    quiet = lambda *a: None  # noqa: E731
    key = lambda a, b: (min(int(a), int(b)), max(int(a), int(b)))  # noqa: E731
    edges = [(*key(a, b), float(ln)) for a, b, ln in edges]
    have, mass = {e[:2] for e in edges}, masses(n, edges)
    prec = gpd.GeoDataFrame({"pop": pop, "geoid": list(geoid), "county": list(county)}, geometry=geoms, crs=st["crs"])
    new = {}
    _, w = add_water_edges(prec, edges, st["water_contiguity_m"], quiet, land_close=1.0, link_geoms=parts,
                           skip=set(np.flatnonzero(pop == 0).tolist()), mass=mass)
    for a, b, _ in w:
        new[key(a, b)] = ("water", shapely.shortest_line(parts[a], parts[b]))
    br, files = bridges(code, st["crs"], parts, shapely.STRtree(parts), have)
    for a, b, ln in br:  # (a bridge replaces a water link: its road is the line shown)
        new[key(a, b)] = ("bridge", ln)
    e2, gm, kd = [*edges, *((a, b, 0.0) for a, b in new)], {}, {}
    e2 = add_ferries(prec.set_geometry(gpd.GeoSeries(parts, crs=st["crs"])), e2, ROOT / "data/raw/US/ferry_routes.geojson", gm, kd, mass, quiet, added_ids=st.get("ferries_added", ()))
    for k, line in gm.items():
        new[key(*e2[k][:2])] = (kd[k], line)
    if not new:
        return [], files
    # over another unit: to the first unit crossed instead (what is there already stays: passed as borders)
    ks = list(new)
    e3 = [(a, b, 1.0) for a, b, _ in edges] + [(a, b, 0.0) for a, b in ks]
    m = len(edges)
    e3, g3, k3 = drop_over_links(prec, e3, {m + i: new[k][1] for i, k in enumerate(ks)}, {m + i: new[k][0] for i, k in enumerate(ks)}, quiet)
    out = [(k3[i], a, b, g3[i]) for i, (a, b, ln) in enumerate(e3) if ln <= 0]
    # an empty unit without a land border keeps one connection
    bordered, linked = {x for a, b, ln in edges if ln > 0 for x in (a, b)}, {x for a, b, _ in edges for x in (a, b)}
    keep = []
    for kind, a, b, ln in sorted(out, key=lambda t: t[3].length):
        lone = [x for x in (a, b) if pop[x] == 0 and x not in bordered]
        if any(x in linked for x in lone):
            continue
        linked |= {a, b}
        keep.append((kind, a, b, ln))
    return keep, files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("state"); ap.add_argument("--before", type=Path, required=True); ap.add_argument("--json", type=Path)
    x = ap.parse_args()
    code, st, d = x.state, STATES[x.state], WEB_ROOT / x.state
    import finish_state as fs
    S = fs.State(code, d)
    P, geoms = S.P, S.geom
    P0, g0 = units(x.before, st["crs"])
    pop = np.asarray(P["pop"])
    edges = [tuple(e) for e in json.loads((d / "graph.json").read_text())]
    G0 = json.loads((x.before / "graph.json").read_text())
    area0 = dict(zip(P0["geoid"], shapely.area(g0)))
    changed = np.array([abs(area0.get(g, -1e9) - a) > 1.0 for g, a in zip(P["geoid"], shapely.area(geoms))])
    kind0 = {}
    for a, b, ln in G0:
        kind0[frozenset((root(P0["geoid"][a]), root(P0["geoid"][b])))] = "border" if ln > 0 else "link"
    del g0
    found, files = find(code, geoms, fs.main_parts(S), pop, P['geoid'], P['county'], edges)
    inner = shapely.STRtree(shapely.buffer(geoms, -1.0)) if found else None
    hidden = {frozenset(p) for p in json.loads((d / "lake_borders.json").read_text())["pairs"]}
    out = []
    for kind, a, b, ln in found:
        ra, rb = root(P["geoid"][a]), root(P["geoid"][b])
        mid = gpd.GeoSeries([ln.interpolate(0.5, normalized=True)], crs=st["crs"]).to_crs(4326)[0]
        over = [P["geoid"][int(i)] for i in inner.query(ln, predicate="intersects") if i not in (a, b)]
        seg = gpd.GeoSeries([shapely.simplify(ln, 20.0)], crs=st["crs"]).to_crs(4326)[0]
        out.append({"kind": kind, "a": P["geoid"][a], "b": P["geoid"][b], "units": [int(a), int(b)], "pop": [int(pop[a]), int(pop[b])],
                    "county": [P["county_names"].get(P["county"][i], P["county"][i]) for i in (a, b)], "m": round(ln.length),
                    "at": [round(mid.y, 5), round(mid.x, 5)], "seg": [[round(c[0], 5), round(c[1], 5)] for c in seg.coords],
                    "before": "same unit" if ra == rb else kind0.get(frozenset((ra, rb)), "not connected"), "over": over, "changed": bool(changed[a] or changed[b]),
                    "line_without_link": frozenset((a, b)) in hidden})
    print(f"[{code}] {int(changed.sum())} changed units, {files} road files: {len(out)} links missing "
          f"({sum(o['before'] in ('border', 'link', 'same unit') for o in out)} between units connected before)", flush=True)
    for o in out:
        print(f"  {o['kind']:6s} {o['a']} ({o['county'][0]}, {o['pop'][0]:,}) -- {o['b']} ({o['county'][1]}, {o['pop'][1]:,})  {o['m']:,} m  "
              f"at {o['at']}  before: {o['before']}" + ("" if o["changed"] else "  (neither unit changed)") + ("  line shown, no link" if o["line_without_link"] else "")
              + (f"  OVER {o['over'][:3]}" if o["over"] else ""), flush=True)
    if x.json:
        x.json.write_text(json.dumps({"state": code, "missing": out}))


if __name__ == "__main__":
    main()
