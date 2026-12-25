"""Cutting units along an enacted plan's lines (a plan added to a built state without rebuilding it: the user's choice,
2026-12-03). Used by finish_state.py, which does everything else (links, lines, saved maps) once, after the cuts:

    finish_state.py UT --plan house --dir ...        (the chamber's block file from states.py)
    finish_state.py UT --before congress --dir ...   (the map before the state's mid-decade redraw, states.py BEFORE_REDRAW:
                                                      kept as "before" in the chamber's entry of enacted.json; 2026-12-15)

Each unit goes to the district holding most of its 2020 residents. A unit the plan's lines cut, with residents on
more than one side, is split along the lines: each other side with residents becomes a unit of its own (its shape:
the unit's blocks in that district; votes shared by population, marked estimated), as a build's enacted-line splits do.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import shutil
import subprocess

import numpy as np
import pandas as pd
import shapely

import limits  # noqa: E402,F401  (memory cap)
from build_state import read_baf  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _areal(g):
    """A valid shape of polygons only (make_valid can leave lines or points beside them)."""
    g = shapely.make_valid(g)
    return shapely.union_all([q for q in shapely.get_parts(g) if q.geom_type in ("Polygon", "MultiPolygon")])


def map_hashes(plan):
    """Every hash a map is stored under: optimize.py (archive, served-since dates: sha1 of the relabeled uint16 plan),
    refine.py / scheduler.py (sha1 of the uint8 plan), coarse_shapes.py (first 16 hex of sha1 of the uint16 plan)."""
    import hashlib
    from optimize import _canonical
    a = np.asarray(plan)
    return (hashlib.sha1(_canonical(a)).hexdigest(), hashlib.sha1(a.astype(np.uint8).tobytes()).hexdigest(),
            hashlib.sha1(a.astype(np.uint16).tobytes()).hexdigest()[:16])


def shared(a, b):
    if a is None or b is None or a.is_empty or b.is_empty or not shapely.intersects(a, b):
        return 0.0
    x0, y0, x1, y1 = shapely.bounds(shapely.intersection(shapely.envelope(a), shapely.envelope(b)))
    ca, cb = (shapely.clip_by_rect(shapely.boundary(g), x0 - 1, y0 - 1, x1 + 1, y1 + 1) for g in (a, b))
    if ca is None or cb is None:
        return 0.0
    try:
        return float(shapely.intersection(ca, cb).length)
    except shapely.errors.GEOSException:
        return float(shapely.intersection(ca, cb, grid_size=0.01).length)


def piece_names(names, parents):
    """Names extended for new pieces: the parent's town name (without any "(part ...)") and "(part k)", k counting
    every piece of that town so far (user, 2026-12-14: pieces had no names, so hovers showed another unit's name)."""
    import re
    names = list(names)
    base = lambda s: re.sub(r" \(part [^)]*\)$", "", s)  # noqa: E731
    count = {}
    for nm in names:
        if nm != base(nm):
            count[base(nm)] = count.get(base(nm), 0) + 1
    for i in parents:
        b = base(names[i])
        count[b] = count.get(b, 0) + 1
        names.append(f"{b} (part {count[b]})")
    return names


def edge_line(a, b):
    """A shared border as a line, as the build draws it (A's boundary within SNAP_TOL of B, merged): an exact
    boundary-boundary intersection leaves dashes and points where the two shapes' vertices differ slightly."""
    from build_state import SNAP_TOL
    if a is None or b is None or a.is_empty or b.is_empty:
        return shapely.LineString()
    seg = shapely.intersection(shapely.boundary(a), shapely.buffer(b, SNAP_TOL))
    lines = [q for q in shapely.get_parts(seg) if q.geom_type == "LineString" and not q.is_empty]
    return shapely.line_merge(shapely.MultiLineString(lines)) if lines else shapely.LineString()


def shared_line(a, b):
    """The shared border of two units measured from both sides (edge_line is one-sided: a small unit inside a bigger one
    can share 400 m measured from its own boundary and nothing from the other's, 2026-12-15, KS): the longer line."""
    x, y = edge_line(a, b), edge_line(b, a)
    return x if x.length >= y.length else y


def _tippecanoe(d):
    tip = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    subprocess.run([tip, "-o", str(d / "precincts.pmtiles"), "--force", "-Z", "1", "-z", "12", "--detect-shared-borders",
                    "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction", "-P", "--quiet",
                    "-L", f"precincts:{d / 'tiles_precincts.geojsonl'}", "-L", f"edges:{d / 'tiles_edges.geojsonl'}",
                    "-L", f"outline:{d / 'tiles_outline.geojsonl'}"], check=True)


def _overlap(a, b):
    try:
        return float(shapely.area(shapely.intersection(a, b)))
    except shapely.errors.GEOSException:
        return float(shapely.area(shapely.intersection(_areal(a), _areal(b), grid_size=0.01)))


def settle_parts(geom, parent_of, new_units, n, district, bl, pts):
    from build_state import SNAP_TOL
    """Every leftover part of a cut unit goes to the district it lies in (user, 2026-12-14: cutting pieces out of a
    unit left slivers where block and unit shapes don't quite meet, and empty areas across a line, scattered through
    the other district). Each connected part of a cut unit or its pieces holding residents' block points stays with
    the unit's part (parent or piece) of those residents' district, so no resident changes unit; a part without
    residents goes to the unit's part of the district whose blocks it overlaps most; a part in a district where the unit has no residents goes to the
    touching unit of that district with the longest shared border (kept if none touches); a part overlapping no
    block goes to the part of the unit it shares the longest border with. Populations and votes are unchanged (the
    parts moved hold no block points of their own unit's other districts). Returns the units whose shapes changed."""
    kids = {}
    for k, i in parent_of.items():
        kids.setdefault(i, []).append(k)
    dist_of = {k: new_units[k - n][1] for k in parent_of}
    bunit = bl.unit.values
    order = np.argsort(bunit, kind="stable")
    starts = np.searchsorted(bunit[order], np.arange(n + 1))
    bgeom, bdist, bpop = bl.geometry.values, bl.district.values, bl.POP20.values
    outside, changed = [], set()
    for u, ks in kids.items():
        cell = {int(district[u]): u, **{dist_of[k]: k for k in ks}}
        idx = order[starts[u]:starts[u + 1]]
        bt = shapely.STRtree(bgeom[idx])
        parts = []  # (part, current unit)
        for x in [u] + ks:
            # (zero-width slivers -- no area at the 0.01 m grid this script repairs shapes on -- are dropped)
            parts += [(q, x) for q in shapely.get_parts(geom[x]) if not q.is_empty and q.area >= 0.01 ** 2]
        dest, loose = [None] * len(parts), []
        live = [t for t in idx if bpop[t] > 0]
        for j, (q, x) in enumerate(parts):
            res = {}
            for t in live:
                if shapely.contains(q, pts[t]):
                    res[int(bdist[t])] = res.get(int(bdist[t]), 0.0) + bpop[t]
            if res:  # (residents: their district's part of the unit, where they already are)
                dd = max(res, key=res.get)
                dest[j] = cell.get(dd, x)
                continue
            area = {}
            for t in bt.query(q, predicate="intersects"):
                a = _overlap(q, bgeom[idx[t]])
                if a > 0:
                    area[int(bdist[idx[t]])] = area.get(int(bdist[idx[t]]), 0.0) + a
            if not area:
                loose.append(j)
                continue
            dd = max(area, key=area.get)
            if dd in cell:
                dest[j] = cell[dd]
            else:
                outside.append((q, dd, x))
                dest[j] = -1
        for j in loose:  # (no block under it: the part of the unit it borders most)
            q, x = parts[j]
            best, bl_ = x, 0.0
            for jj, (q2, _) in enumerate(parts):
                if jj != j and dest[jj] not in (None, -1):
                    sh = edge_line(q, q2).length  # (within SNAP_TOL, as the build measures borders: slivers
                    # barely touch the part they came from)
                    if sh > bl_:
                        best, bl_ = dest[jj], sh
            dest[j] = best
        for x in [u] + ks:
            mine = [parts[j][0] for j in range(len(parts)) if dest[j] == x]
            g = shapely.union_all(mine) if mine else shapely.Polygon()
            if not mine or not g.equals(geom[x]):
                changed.add(x)
            geom[x] = g
    if outside:
        dist_all = {i: int(district[i]) for i in range(n)} | dist_of
        tree = shapely.STRtree(np.array(geom, dtype=object))
        for q, dd, x in outside:
            best, bl_ = x, 0.0
            for y in tree.query(q, predicate="dwithin", distance=SNAP_TOL):
                y = int(y)
                if dist_all.get(y) == dd:
                    sh = edge_line(q, geom[y]).length
                    if sh > bl_:
                        best, bl_ = y, sh
            geom[best] = shapely.union_all([geom[best], q])
            changed.add(best)
    return changed


def plan_blocks(S, c):
    """The plan's district of every block (-1: none), from the chamber's block file."""
    code = S.code
    bp = ROOT / c["baf"] if not c["baf"].startswith("local:") and (ROOT / c["baf"]).exists() else \
        ROOT / c["baf"][len("local:"):] if c["baf"].startswith("local:") else \
        next((ROOT / "data/raw" / code).glob(f"baf_{c['chamber']}.*"))  # (a downloaded file: as the build saved it)
    baf = read_baf(bp, c.get("baf_member") if bp != ROOT / c["baf"] else None).set_index("block")["district"]
    return S.bl.GEOID20.map(baf).fillna(-1).astype(int).values


def plan_cuts(S, c, label):
    """Splits the units a plan's lines cut, with residents on more than one side: each other side with residents becomes a
    unit (its blocks in that district); empty parts follow settle_parts. S: finish_state.State (shapes, blocks; changed in
    place). Returns the plan's entry for enacted.json, its districts for the units there were (0: no block of the plan)."""
    n = len(S.geom)
    bl = S.bl
    bl["district"] = plan_blocks(S, c)
    bl["unit"] = S.unit
    tab = pd.DataFrame({"u": S.unit, "d": bl.district.values, "pop": S.pop, "area": shapely.area(S.bgeom)})
    by = tab[tab.d > 0].groupby(["u", "d"]).agg(pop=("pop", "sum"), area=("area", "sum")).reset_index()
    district = np.zeros(n, dtype=np.int64)
    cuts = []  # (parent, district, shape, residents)
    geom = list(S.geom)
    for u, grp in by.groupby("u"):
        grp = grp.sort_values(["pop", "area"], ascending=False)
        district[u] = int(grp.iloc[0].d)
        for _, r in grp.iloc[1:].iterrows():
            if r["pop"] <= 0:
                continue
            blocks = shapely.union_all(S.bgeom[(S.unit == u) & (bl.district.values == int(r.d))])
            try:
                piece = shapely.intersection(geom[u], blocks)
            except shapely.errors.GEOSException:
                piece = shapely.intersection(_areal(geom[u]), _areal(blocks), grid_size=0.01)
            piece = shapely.union_all([q for q in shapely.get_parts(piece) if q.geom_type == "Polygon"])
            if not piece.is_empty:
                cuts.append((int(u), int(r.d), piece, float(r["pop"])))
    # residents but no block point inside (a small piece of an earlier split): the district of the block it overlaps most
    # (2026-12-15; a neighbor's district put 4 people of Eastview, Tennessee, in the wrong district)
    lone = [int(u) for u in np.flatnonzero(district == 0) if S.P["pop"][u] > 0]
    btree = shapely.STRtree(S.bgeom) if lone else None
    for u in lone:
        over = {int(t): _overlap(geom[u], S.bgeom[t]) for t in btree.query(geom[u], predicate="intersects")
                if bl.district.values[t] > 0}
        if over and max(over.values()) > 0:
            district[u] = int(bl.district.values[max(over, key=over.get)])
    for u, _, q, _ in cuts:
        try:
            geom[u] = shapely.difference(geom[u], q)
        except shapely.errors.GEOSException:  # (a shape cut before, slightly invalid: repaired, then cut)
            geom[u] = shapely.difference(_areal(geom[u]), _areal(q), grid_size=0.01)
        geom.append(q)
    parent_of = {n + j: x[0] for j, x in enumerate(cuts)}
    for x in {*parent_of, *parent_of.values()}:  # (cuts can leave slivers of lines or points: polygons only)
        if geom[x].geom_type not in ("Polygon", "MultiPolygon"):
            geom[x] = _areal(geom[x])
    if cuts:
        settle_parts(geom, parent_of, cuts, n, district, bl, S.pts)
    old_unit = S.unit.copy()
    for j, (u, dd, _, pp) in enumerate(cuts):
        S.new_unit(u, geom[n + j], pp, (old_unit == u) & (bl.district.values == dd), district=dd)
    for x in range(n):
        S.geom[x] = geom[x]
    print(f"[{label}] {len(cuts)} pieces split off along the plan's lines, from {len({x[0] for x in cuts})} units"
          + (f"; {len(lone)} units with residents but no block point: the district of the block they overlap most" if lone else ""), flush=True)
    return {"plan": c["plan"], "enacted": c["enacted"], "source": c["source"], "district": district}
