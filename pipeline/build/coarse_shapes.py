"""Whole-district and whole-county shapes for the zoomed-out maps (zoom 5 and below), so they draw districts and
counties instead of thousands of precincts (2026-12-04).

    .venv/bin/python pipeline/build/coarse_shapes.py <state folder> [...]

For every map a page can show first in a setting -- the enacted plan, the 50th percentile random map and each setting's best optimized map (rank 0) --
the precincts of each district are merged into one shape (they fit together exactly: a coverage union), and all of a
map's districts are simplified together so neighboring districts keep a shared border (coverage simplification).
Files are named by the map's content (coarse/<hash>.json), so only new best maps are computed, and files no longer
used by any best map are deleted. coarse/index.json: {"enacted": hash, "random": hash, "<plan index>": hash, ...};
coarse/counties.json: the counties, once. Called after every optimizer selection (optimize.assemble).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import hashlib
import json

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import mapping, shape

import representative  # noqa: E402
from states import STATES  # noqa: E402
from paths import BUILD_ROOT  # noqa: E402


def _tiles(d):
    """The precinct tiles source: beside the served files (trial builds), else in the working folder
    (BUILD_ROOT/<STATE>; the live site since the trial build became the live data, 2026-12-10)."""
    f = d / "tiles_precincts.geojsonl"
    return f if f.exists() else BUILD_ROOT / d.name / "tiles_precincts.geojsonl"

TOLERANCE_M = 500.0  # simplification: well under a pixel at zoom 5 (~5 km per pixel)
HOLE_M2 = 1e6  # holes under 1 km² are filled


def plan_hash(assign):
    return hashlib.sha1(np.asarray(assign, dtype=np.uint16).tobytes()).hexdigest()[:16]


def _units(d, crs):
    geom = {}
    with open(_tiles(d)) as f:
        for line in f:
            ft = json.loads(line)
            k = ft["properties"]["pid"]
            g = shape(ft["geometry"])
            geom[k] = g if k not in geom else shapely.union_all([geom[k], g])
    n = max(geom) + 1
    arr = np.array([geom.get(i) for i in range(n)], dtype=object)
    return gpd.GeoSeries(arr, crs=4326).to_crs(crs).values


def _simplified_units(d, crs):
    """The units simplified once, together (so neighbors keep a shared border), cached beside the shapes
    (coarse/units.wkb, remade when the precinct tiles change): a map's districts are then a quick merge of them."""
    cache = d / "coarse" / "units.wkb"
    src = _tiles(d)
    import os
    if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime and os.environ.get("COARSE_FORCE") != "1":
        return np.array([shapely.from_wkb(bytes.fromhex(h)) if h else None for h in json.loads(cache.read_text())], dtype=object)
    units = _units(d, crs)
    ok = np.array([u is not None and not u.is_empty for u in units])
    simp = units.copy()
    try:
        # a clean coverage first: no overlaps, gaps under 200 m wide merged into a neighbor, shared edges identical --
        # so districts merged from these units meet exactly (no slits between them)
        polys = np.array([shapely.union_all(_polys(shapely.make_valid(g))) if g is not None else None for g in units],
                         dtype=object)
        ok &= np.array([q is not None and not q.is_empty and q.geom_type in ("Polygon", "MultiPolygon") for q in polys])
        simp[~ok] = None  # (a unit with no area left: drawn by no district)
        simp[ok] = shapely.coverage_clean(polys[ok], gap_width=200.0)
    except Exception as e:
        print(f"[{d.name}] coverage cleaning failed ({e}); unit shapes as they are", flush=True)
    try:
        simp[ok] = shapely.coverage_simplify(simp[ok], TOLERANCE_M)
    except shapely.errors.GEOSException:
        simp[ok] = shapely.simplify(simp[ok], TOLERANCE_M, preserve_topology=True)
    # a unit the cleaning or simplification emptied (e.g. drawn over by a neighbor): its own shape again, less what
    # the others now cover -- it fills the hole it would otherwise leave
    lost = [i for i in np.flatnonzero(ok) if simp[i] is None or simp[i].is_empty]
    if lost:
        tree = shapely.STRtree(np.array([x if x is not None else shapely.Polygon() for x in simp], dtype=object))
        for i in lost:
            orig = shapely.simplify(polys[i], TOLERANCE_M / 5, preserve_topology=True)
            nb = [j for j in tree.query(orig, predicate="intersects") if j != i and simp[j] is not None]
            rest = shapely.difference(orig, shapely.union_all(simp[nb])) if nb else orig
            simp[i] = shapely.union_all(_polys(shapely.make_valid(rest)))
        print(f"[{d.name}] {len(lost)} units emptied by the cleaning: restored from their own shapes", flush=True)
    cache.write_text(json.dumps([shapely.to_wkb(u).hex() if u is not None else "" for u in simp]))
    return simp


def _polys(g):
    """The polygons of a geometry, however nested (a repaired shape can be a collection holding a MultiPolygon)."""
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [q for part in shapely.get_parts(g) for q in _polys(part)] if g.geom_type in ("MultiPolygon", "GeometryCollection") else []


def _real_hole(ring):
    """A hole worth keeping at this scale: a lake or an enclave -- at least HOLE_M2 and at least 200 m wide."""
    h = shapely.Polygon(ring)
    return h.area >= HOLE_M2 and h.area / max(1.0, h.length / 2) >= 200.0


def _dissolve(units, groups, crs, key):
    """One shape per group value from the (already simplified) units; a GeoJSON FeatureCollection (WGS84)."""
    keys = sorted(set(groups))
    groups = np.asarray(groups, dtype=object)
    parts = []
    for g in keys:
        idx = np.flatnonzero(groups[: len(units)] == g)
        polys = [p for i in idx if units[i] is not None for p in shapely.get_parts(units[i]) if not p.is_empty]
        try:
            u = shapely.coverage_union_all(polys)
        except shapely.errors.GEOSException:
            try:
                u = shapely.union_all(shapely.make_valid(np.array(polys, dtype=object)), grid_size=1.0)
            except shapely.errors.GEOSException:  # (last resort: a 1 m buffer closes what the merge can't)
                u = shapely.buffer(shapely.union_all(shapely.buffer(np.array(polys, dtype=object), 1.0)), -1.0)
        # fill holes that aren't real at this scale (only lakes and enclaves are; see _real_hole)
        u = shapely.make_valid(u)
        u = shapely.union_all([shapely.Polygon(q.exterior, [r for r in q.interiors if _real_hole(r)])
                               for q in _polys(u)])
        parts.append(u)
    # specks: a detached piece of a district under HOLE_M2 (a sliver left where a plan's line cut a precinct) goes to
    # the neighboring district it borders most (real exclaves -- islands, bigger pieces -- stay)
    for _ in range(2):
        moved = False
        tree = shapely.STRtree(np.array(parts, dtype=object))
        for j in range(len(parts)):
            ps = sorted(shapely.get_parts(parts[j]), key=lambda q: -q.area)
            keep, give = ps[:1], []
            for q in ps[1:]:
                (give if q.area < HOLE_M2 else keep).append(q)
            for q in give:
                nb = [k for k in tree.query(shapely.buffer(q, 1.0), predicate="intersects") if k != j]
                if not nb:
                    keep.append(q)
                    continue
                k = max(nb, key=lambda k: shapely.length(shapely.intersection(shapely.boundary(q), shapely.buffer(parts[k], 1.0))))
                parts[k] = shapely.union_all([parts[k], q])
                moved = True
            parts[j] = shapely.union_all(keep)
        if not moved:
            break
    # gaps between districts (where the precincts on either side don't quite meet): each thin or small one goes to
    # the district it borders most
    whole = shapely.union_all(parts)
    gaps = [shapely.Polygon(r) for q in _polys(whole)
            for r in q.interiors if not _real_hole(r)]
    if gaps:
        tree = shapely.STRtree(np.array(parts, dtype=object))
        add = {}
        for gp in gaps:
            cand = tree.query(shapely.buffer(gp, 1.0), predicate="intersects")
            if len(cand):
                j = max(cand, key=lambda j: shapely.length(shapely.intersection(shapely.boundary(gp), shapely.buffer(parts[j], 1.0))))
                add.setdefault(int(j), []).append(gp)
        for j, gs in add.items():
            parts[j] = shapely.union_all([parts[j], *gs])
    # the merged outlines simplified once more, together (the precincts' tiny border steps add up to thousands of
    # vertices a district at this scale doesn't need)
    arr = np.array(parts, dtype=object)
    try:
        arr = shapely.coverage_simplify(arr, TOLERANCE_M)
    except shapely.errors.GEOSException:
        arr = shapely.simplify(arr, TOLERANCE_M, preserve_topology=True)
    # what's left under HOLE_M2 and detached (slivers of the simplification, islets): not drawn at this scale
    arr = np.array([shapely.union_all([q for q in sorted(shapely.get_parts(x), key=lambda q: -q.area)[:1]] +
                                      [q for q in sorted(shapely.get_parts(x), key=lambda q: -q.area)[1:] if q.area >= HOLE_M2])
                    for x in arr], dtype=object)
    wgs = gpd.GeoSeries(arr, crs=crs).to_crs(4326).values
    feats = []
    for j, (g, geom) in enumerate(zip(keys, wgs)):
        geom = shapely.set_precision(geom, 1e-5)
        feats.append({"type": "Feature", "id": j + 1 if key == "county" else int(g),
                      "properties": {key: g if key == "county" else int(g)}, "geometry": mapping(geom)})
    return {"type": "FeatureCollection", "features": feats}


def update(d, code=None, chamber="congress"):
    d = Path(d)
    code = code or d.name
    if chamber != "congress":
        # the zoomed-out (national) maps are U.S. House only, and coarse/index.json is one per state: a legislative
        # selection used to overwrite it with its own plans and delete the House shapes (NC, 2026-12-14)
        return
    if not _tiles(d).exists():
        print(f"[{code} {chamber}] district shapes not updated: no precinct tiles", flush=True)
        return
    crs = STATES[code]["crs"]
    out = d / "coarse"
    out.mkdir(exist_ok=True)
    p = json.loads((d / "precincts.json").read_text())
    n = p["n"]
    wanted = {}  # hash -> assignment
    index = {}
    ch = json.loads((d / "enacted.json").read_text()).get(chamber, {})
    en = ch.get("district")
    if en is not None:
        h = plan_hash(en)
        wanted[h] = np.asarray(en)
        index["enacted"] = h
    if ch.get("before"):  # (the map before a mid-decade redraw)
        h = plan_hash(ch["before"]["district"])
        wanted[h] = np.asarray(ch["before"]["district"])
        index["before"] = h
    rep = representative.write(d)  # (the 50th percentile random map: the national view's "random" choice)
    if rep is not None:
        h = plan_hash(rep)
        wanted.setdefault(h, rep)
        index["random"] = h
    if en is None and code != "DC" and not (d / f"optimized_{chamber}.json").exists():
        # one House seat (no chamber built): the whole state is the district
        allone = np.ones(n, dtype=np.int64)
        h = plan_hash(allone)
        wanted[h] = allone
        index["atlarge"] = h
    mf = d / f"optimized_{chamber}.json"
    if mf.exists():
        meta = json.loads(mf.read_text())
        plans = np.frombuffer(gzip.open(d / f"optimized_{chamber}.bin.gz").read(), dtype=np.uint8).reshape(-1, n)
        for k, e in enumerate(meta["plans"]):
            if e.get("rank"):
                continue  # (alternatives: the precinct tiles draw them)
            h = plan_hash(plans[k])
            wanted.setdefault(h, plans[k])
            index[str(k)] = h
    import os
    force = os.environ.get("COARSE_FORCE") == "1"  # (remake every shape, e.g. after a change in how they're made)
    todo = [h for h in wanted if force or not (out / f"{h}.json").exists()]
    units = _simplified_units(d, crs) if todo or force or not (out / "counties.json").exists() else None
    for h in todo:
        fc = _dissolve(units, [int(x) for x in wanted[h]], crs, "district")
        (out / f"{h}.json").write_text(json.dumps(fc, separators=(",", ":")))
    if force or not (out / "counties.json").exists():
        fc = _dissolve(units, list(p["county"]), crs, "county")
        (out / "counties.json").write_text(json.dumps(fc, separators=(",", ":")))
    gone = 0
    for f in out.glob("*.json"):
        if f.stem not in wanted and f.name not in ("index.json", "counties.json"):
            f.unlink()
            gone += 1
    (out / "index.json").write_text(json.dumps(index))
    print(f"[{code} {chamber}] district shapes: {len(todo)} new, {gone} removed, {len(wanted)} in use", flush=True)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        update(a)
