"""Add an enacted plan to an existing trial build, without rebuilding (the user's choice, 2026-12-03).

    .venv/bin/python pipeline/add_plan.py UT [congress]          (the chamber's block file from states.py)
    .venv/bin/python pipeline/add_plan.py UT congress --before   (the map before the state's mid-decade redraw,
        states.py BEFORE_REDRAW: kept as "before" in the chamber's entry of enacted.json; user, 2026-12-15)

Each unit goes to the district holding most of its 2020 residents. A unit the plan's lines cut, with residents on
more than one side, is split along the lines: each other side with residents becomes a unit of its own (its shape:
the unit's blocks in that district; votes shared by population, marked estimated), as a build's enacted-line splits
do. Empty parts across a line stay with the unit. Graph edges keep their indices: each is re-pointed to the pieces
that hold the border (or the link's ends); pieces that newly touch get edges appended at the end, drawn as display
borders. Every saved plan (random, optimized, other chambers, submissions, cached starts) gives a new unit its parent's
district, so every map is unchanged on the ground; map hashes (served-since dates, polish records, cached district
shapes) are re-keyed to match. Other elections are shared out by population like the 2024 votes; demographics are
recomputed from the blocks (pipeline/demographics.py). Run with MANDER_TRIAL=1 (2026-12-12: statehouse maps for the
remaining states go to the trial folders).
"""
import gzip
import json
import shutil
import subprocess
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import mapping, shape

sys.path.insert(0, str(Path(__file__).parent))
from states import BEFORE_REDRAW, STATES  # noqa: E402
from build_state import read_baf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MIN_SHARED_M = 10.0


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


def _families(parent, N):
    """fam(u): a unit and every piece cut from it, pieces of pieces included (pieces are the last len(parent) units)."""
    kids = {}
    for j, u in enumerate(parent):
        kids.setdefault(u, []).append(N - len(parent) + j)

    def fam(u):
        out, todo = [], [u]
        while todo:
            x = todo.pop()
            out.append(x)
            todo += kids.get(x, [])
        return out
    return fam


def _ends(fam, a, b, n_old=None):
    """The candidate units for the two ends of a link a-b: each end and its pieces, except that when one end is itself
    a piece of the other (e.g. a Kittery island piece and Kittery), the ancestor's side keeps only itself and the pieces
    cut in this run (index >= n_old; all pieces but the other end's when n_old is not given): its earlier pieces, the
    other end's siblings, keep their own links, so a link to the mainland is never re-pointed between two islands
    (2026-12-15)."""
    fa, fb = fam(a), fam(b)
    if b in fa:
        fa = [x for x in fa if x not in fb and (n_old is None or x == a or x >= n_old)]
    elif a in fb:
        fb = [y for y in fb if y not in fa and (n_old is None or y == b or y >= n_old)]
    return fa, fb


def repair_graph(d, geom):
    """Re-point every graph link between split units or pieces whose two units no longer share a border to the pair
    of their pieces (any generation) sharing the longest one (2026-12-14). geom: unit shapes in the state's CRS.
    Returns the number of links re-pointed."""
    p = json.loads((d / "precincts.json").read_text())
    graph = json.loads((d / "graph.json").read_text())
    sp = p.get("split_pieces") or {"parent": []}
    N = p["n"]
    fam = _families(sp["parent"], N)
    units = set(sp["parent"]) | set(range(N - len(sp["parent"]), N))
    fixed, tree = 0, None
    for k, (a, b, ln) in enumerate(graph):
        if ln <= 0 or (a not in units and b not in units) or shared_line(geom[a], geom[b]).length >= MIN_SHARED_M:
            continue
        fa, fb = _ends(fam, a, b)
        x, y = max(((x, y) for x in fa for y in fb if x != y),
                   key=lambda t: shared_line(geom[t[0]], geom[t[1]]).length)
        s_ = shared_line(geom[x], geom[y]).length
        if s_ < MIN_SHARED_M:
            # (the part that held the border went to another unit under the leftover-part rule: the link becomes a
            # copy of its unit's longest real border, so no link joins units that don't touch; borders get their
            # lines from redraw_edges)
            if tree is None:
                tree = shapely.STRtree(np.array(geom, dtype=object))
            cand = [(x, int(y)) for x in fam(a) + fam(b) for y in tree.query(geom[x], predicate="intersects")
                    if int(y) != x]
            if cand:
                x, y = max(cand, key=lambda t: shared_line(geom[t[0]], geom[t[1]]).length)
                s_ = shared_line(geom[x], geom[y]).length
        if s_ >= MIN_SHARED_M:
            graph[k] = [int(min(x, y)), int(max(x, y)), round(float(s_), 1)]
            fixed += 1
    # every pair of split units or pieces sharing a border (>= MIN_SHARED_M, measured as the build and main() measure
    # new links) gets a link, appended as main() appends them (2026-12-15: links overwritten by the one-sided check
    # above left random maps in pieces, e.g. every Kansas Senate map)
    have = {(min(a, b), max(a, b)) for a, b, _ in graph}
    if tree is None:
        tree = shapely.STRtree(np.array(geom, dtype=object))
    added = 0
    for a in sorted(units):
        for b in tree.query(geom[a], predicate="intersects"):
            b = int(b)
            key = (min(a, b), max(a, b))
            if b == a or key in have:
                continue
            s_ = shared(geom[a], geom[b])
            if s_ >= MIN_SHARED_M:
                graph.append([key[0], key[1], round(float(s_), 1)])
                have.add(key)
                added += 1
    if fixed or added:
        (d / "graph.json").write_text(json.dumps(graph))
    if added:
        print(f"[{d.name}] {added} missing graph links added")
    return fixed


def redraw_edges(d, crs, geom=None, units=None, run_tiles=True):
    """Redraw the border lines of every drawn edge touching a split unit or piece (2026-12-14: the user saw dashed and
    stray district lines in Illinois). Display only: the graph, plans and scores are untouched. Water-border lines
    between units that share no land border keep their shapes."""
    p = json.loads((d / "precincts.json").read_text())
    N = p["n"]
    if geom is None:
        geom = [None] * N
        for line in open(d / "tiles_precincts.geojsonl"):
            f = json.loads(line)
            geom[f["properties"]["pid"]] = shape(f["geometry"])
        geom = list(gpd.GeoSeries(geom, crs=4326).to_crs(crs).values)
    if units is None:
        sp = p.get("split_pieces") or {"n_before": N, "parent": []}
        units = set(sp["parent"]) | set(range(N - len(sp["parent"]), N))
    relinked = repair_graph(d, geom)  # (links left between units that no longer touch: re-pointed first)
    graph = json.loads((d / "graph.json").read_text())
    lb = json.loads((d / "lake_borders.json").read_text())
    off = lb["offset"]
    nt = p.get("n_tile_edges", off)  # (NC, the pilot: no links, every graph edge is a tile edge, as display_borders.py)
    # drawn graph edges touching a split unit; every display-only pair that shares a land border (pairs this script
    # appended, in this or an earlier run; the build's water borders share none and keep their lines)
    bak = ROOT / "data/trial_archive" / f"{d.name}_before_plan" / "lake_borders.json"
    # (live folders, staged through MANDER_PLAN_DIR: every display border so far is the build's)
    n_lake0 = (len(json.loads(bak.read_text())["pairs"]) if bak.exists() and "data/trial" in str(d.resolve())
               else len(lb["pairs"]))
    have0 = {json.loads(x)["properties"]["eid"] for x in open(d / "tiles_edges.geojsonl")}
    # drawn graph edges touching a split unit, and any graph edge whose line is missing (2026-12-14: the build left
    # some borders without a line, e.g. 31 in California, up to 2.8 km)
    todo = {k: graph[k][:2] for k in range(nt) if graph[k][0] in units or graph[k][1] in units or k not in have0}
    lines = {e: shared_line(geom[a], geom[b]) for e, (a, b) in todo.items()}
    kids = {}
    par = (p.get("split_pieces") or {}).get("parent", [])
    for j, u in enumerate(par):  # (pieces are the last len(parent) units: n_before is off in CT, ME, NH, RI)
        kids.setdefault(u, []).append(N - len(par) + j)

    def family(u):  # (a unit and every piece cut from it, pieces of pieces included)
        out, todo_ = [], [u]
        while todo_:
            x = todo_.pop()
            out.append(x)
            todo_ += kids.get(x, [])
        return out
    repointed = 0
    # existing lines of the build's water borders (in the state's CRS), for re-pointing them after cuts
    want = {off + j for j, (a, b) in enumerate(lb["pairs"]) if j < n_lake0 and (a in units or b in units)}
    old_line = {}
    for x in open(d / "tiles_edges.geojsonl"):
        f_ = json.loads(x)
        if f_["properties"]["eid"] in want:
            old_line[f_["properties"]["eid"]] = shape(f_["geometry"])
    if old_line:
        old_line = dict(zip(old_line, gpd.GeoSeries(list(old_line.values()), crs=4326).to_crs(crs).values))
    for j, (a, b) in enumerate(lb["pairs"]):
        ln = shared_line(geom[a], geom[b])
        if ln.length < MIN_SHARED_M and (a in units or b in units):
            # (a border from before a cut: re-pointed to the pieces that hold it now, as graph edges are)
            best = max(((x, y) for x in family(a) for y in family(b)),
                       key=lambda t: shared_line(geom[t[0]], geom[t[1]]).length)
            ln2 = shared_line(geom[best[0]], geom[best[1]])
            if ln2.length >= MIN_SHARED_M:
                lb["pairs"][j] = [int(best[0]), int(best[1])]
                ln = ln2
                repointed += 1
        if ln.length < MIN_SHARED_M and j < n_lake0 and (a in units or b in units) and old_line.get(off + j) is not None:
            # (a build water border, a line across water, whose units were cut since: the line keeps its shape and is
            # re-pointed to the pieces along it, the pair nearest the line on both sides)
            L = old_line[off + j]
            x, y = min(((x, y) for x in family(a) for y in family(b) if x != y),
                       key=lambda t: max(geom[t[0]].distance(L), geom[t[1]].distance(L)))
            from build_state import SNAP_TOL
            if max(geom[x].distance(L), geom[y].distance(L)) > SNAP_TOL:
                lines[off + j] = shapely.LineString()  # (no piece across the water any more: no border; dropped)
                continue
            if [x, y] != [a, b]:
                lb["pairs"][j] = [int(x), int(y)]
                repointed += 1
        if ln.length >= MIN_SHARED_M:
            lines[off + j] = ln
        elif j >= n_lake0:  # (a border this script added whose units no longer touch, after a later chamber's cut
            lines[off + j] = shapely.LineString()  # moved a part: no line; build's water borders keep theirs)
    # every pair of touching units around a cut must have a line (2026-12-14: borders between new pieces and their
    # neighbors that the graph holds only as undrawn links left gaps of up to 17 km in Illinois): drawn pairs so far
    # (tile edges with a line, display borders), then a display border added for each touching pair without one
    have_line = {json.loads(x)["properties"]["eid"] for x in open(d / "tiles_edges.geojsonl")}
    ok = lambda e: (not lines[e].is_empty) if e in lines else e in have_line  # noqa: E731  (a line exists)
    drawn = {(min(graph[k][0], graph[k][1]), max(graph[k][0], graph[k][1])) for k in range(nt) if ok(k)}
    drawn |= {(min(a, b), max(a, b)) for j, (a, b) in enumerate(lb["pairs"]) if ok(off + j)}
    tree = shapely.STRtree(np.array(geom, dtype=object))
    added = 0
    for a in sorted(units):
        for b in tree.query(geom[a], predicate="intersects"):
            b = int(b)
            key = (min(a, b), max(a, b))
            if b == a or key in drawn:
                continue
            ln = shared_line(geom[key[0]], geom[key[1]])
            if ln.length >= MIN_SHARED_M:
                lb["pairs"].append([key[0], key[1]])
                lines[off + len(lb["pairs"]) - 1] = ln
                drawn.add(key)
                added += 1
    to4326 = lambda gs: gpd.GeoSeries(gs, crs=crs).to_crs(4326).values  # noqa: E731
    new = dict(zip(lines, to4326(list(lines.values()))))
    src = d / "tiles_edges.geojsonl"
    out, seen = [], set()
    for line in open(src):
        f = json.loads(line)
        e = f["properties"]["eid"]
        seen.add(e)
        if e in new:
            if new[e].is_empty:
                continue
            f["geometry"] = mapping(new[e])
            line = json.dumps(f) + "\n"
        out.append(line)
    for e, g_ in new.items():  # (a border whose line an earlier run dropped, now holding a border again)
        if e not in seen and not g_.is_empty:
            out.append(json.dumps({"type": "Feature", "properties": {"eid": int(e)}, "geometry": mapping(g_)}) + "\n")
    src.write_text("".join(out))
    (d / "lake_borders.json").write_text(json.dumps(lb))
    print(f"[{d.name}] redrew {len(new)} border lines; {relinked} graph links and {repointed} display borders "
          f"re-pointed to the pieces holding them; {added} missing borders added")
    if run_tiles:
        _tippecanoe(d)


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


def main(code, chamber="congress", before=False):
    import os
    st = STATES[code]
    c = {**st["chambers"][chamber], **(BEFORE_REDRAW[code] if before else {})}
    crs = st["crs"]
    # (the saved maps outside the state's folder: another place for a staged copy of a live state)
    arch = Path(os.environ.get("MANDER_PLAN_ARCHIVE") or ROOT / "data/trial_archive" / code)
    subs = Path(os.environ.get("MANDER_PLAN_SUBS") or ROOT / "data/trial_submissions" / code)
    if os.environ.get("MANDER_PLAN_DIR") and not (os.environ.get("MANDER_PLAN_ARCHIVE") and os.environ.get("MANDER_PLAN_SUBS")):
        raise SystemExit("MANDER_PLAN_DIR needs MANDER_PLAN_ARCHIVE and MANDER_PLAN_SUBS too: without them the trial's "
                         "saved maps would be changed for a copy")
    d = Path(os.environ.get("MANDER_PLAN_DIR") or ROOT / "data/trial" / code)  # (a copy, for tests)
    bak = ROOT / "data/trial_archive" / f"{code}_before_plan"
    if not os.environ.get("MANDER_PLAN_DIR") and not bak.exists():
        shutil.copytree(d, bak)
        for src, name in ((ROOT / "data/trial_archive" / code, "_archive"), (ROOT / "data/trial_submissions" / code,
                                                                            "_submissions")):
            if src.exists():  # (the maps saved elsewhere get the new units too: kept for an undo)
                shutil.copytree(src, bak / name)
    p = json.loads((d / "precincts.json").read_text())
    # (NC, the pilot, has no count of its drawn graph edges: every edge it had before any plan was added, i.e. the display
    # borders' offset. Without it the site guesses the count, and the borders appended here threw that off, 2026-12-15)
    p.setdefault("n_tile_edges", json.loads((d / "lake_borders.json").read_text())["offset"])
    graph = json.loads((d / "graph.json").read_text())
    n = p["n"]
    # unit shapes (with their water), as drawn
    geom = [None] * n
    with open(d / "tiles_precincts.geojsonl") as f:
        for line in f:
            ft = json.loads(line)
            g = shape(ft["geometry"])
            k = ft["properties"]["pid"]
            geom[k] = g if geom[k] is None else shapely.union_all([geom[k], g])
    geom = list(gpd.GeoSeries(geom, crs=4326).to_crs(crs).values)
    # blocks: residents, district, unit
    bl = gpd.read_file(ROOT / "data/raw" / code / "blocks.zip", columns=["GEOID20", "POP20"], engine="pyogrio").to_crs(crs)
    bp = ROOT / c["baf"] if before else ROOT / c["baf"][len("local:"):] if c["baf"].startswith("local:") else \
        next((ROOT / "data/raw" / code).glob(f"baf_{chamber}.*"))  # (a downloaded file: as the build saved it)
    baf = read_baf(bp, None if before else c.get("baf_member")).set_index("block")["district"]
    bl["district"] = bl.GEOID20.map(baf).fillna(-1).astype(int).values
    pts = shapely.point_on_surface(bl.geometry.values)
    tree = shapely.STRtree(np.array(geom, dtype=object))
    bi, ui = tree.query(pts, predicate="within")
    unit = np.full(len(bl), -1)
    unit[bi] = ui
    miss = unit < 0
    if miss.any():  # (a block point on a border or outside every shape: nearest unit)
        unit[miss] = tree.nearest(pts[miss])
    bl["unit"] = unit
    pop = bl.POP20.values.astype(float)
    # per unit: residents by district
    tab = pd.DataFrame({"u": unit, "d": bl.district.values, "pop": pop, "area": shapely.area(bl.geometry.values)})
    tab = tab[tab.d > 0]
    by = tab.groupby(["u", "d"]).agg(pop=("pop", "sum"), area=("area", "sum")).reset_index()
    district = np.zeros(n, dtype=np.int64)
    new_units = []  # (parent, district, geom, pop)
    for u, grp in by.groupby("u"):
        grp = grp.sort_values(["pop", "area"], ascending=False)
        district[u] = int(grp.iloc[0].d)
        for _, r in grp.iloc[1:].iterrows():
            if r["pop"] <= 0:
                continue
            blocks = bl.geometry.values[(bl.unit.values == u) & (bl.district.values == int(r.d))]
            try:
                piece = shapely.intersection(geom[u], shapely.union_all(blocks))
            except shapely.errors.GEOSException:
                piece = shapely.intersection(_areal(geom[u]), _areal(shapely.union_all(blocks)), grid_size=0.01)
            piece = shapely.union_all([q for q in shapely.get_parts(piece) if q.geom_type == "Polygon"])
            if piece.is_empty:
                continue
            new_units.append((int(u), int(r.d), piece, float(r["pop"])))
    for u in np.flatnonzero(district == 0):  # (no block: a neighbor's district, fixed below by the graph)
        district[u] = -1
    print(f"[{code} {chamber}] {len(new_units)} pieces split off along the plan's lines, from "
          f"{len({x[0] for x in new_units})} units", flush=True)
    # new shapes
    parent_of, changed = {}, set()
    for i, dd, q, pp in new_units:
        try:
            geom[i] = shapely.difference(geom[i], q)
        except shapely.errors.GEOSException:  # (a shape already cut once, slightly invalid: repaired, then cut)
            geom[i] = shapely.difference(_areal(geom[i]), _areal(q), grid_size=0.01)
        k = len(geom)
        geom.append(q)
        parent_of[k] = i
        changed |= {i, k}
    for x in changed:  # (cuts can leave slivers of lines or points: polygons only)
        if geom[x] is not None and geom[x].geom_type not in ("Polygon", "MultiPolygon"):
            geom[x] = _areal(geom[x])
    moved = settle_parts(geom, parent_of, new_units, n, district, bl, pts)
    changed |= moved
    print(f"[{code} {chamber}] leftover parts settled; {len(moved - set(parent_of) - set(parent_of.values()))} "
          f"neighboring units took parts lying in their district", flush=True)
    N = len(geom)
    district = np.concatenate([district, np.array([dd for _, dd, _, _ in new_units], dtype=np.int64)]).astype(np.int64)
    tot_pop = {i: p["pop"][i] for i in range(n)}
    for key in ("pop", "dem", "rep", "total"):
        p[key] = list(p[key]) + [0] * (N - n)
    by_parent = {}
    for k, i in parent_of.items():
        by_parent.setdefault(i, []).append(k)
    piece_pop = {n + j: pp for j, (_, _, _, pp) in enumerate(new_units)}
    for i, ks in by_parent.items():
        tot = float(tot_pop[i]) or sum(piece_pop[k] for k in ks)
        for key in ("dem", "rep", "total"):
            v = p[key][i]
            for k in ks:
                p[key][k] = int(round(v * piece_pop[k] / tot)) if tot > 0 else 0
            p[key][i] = v - sum(p[key][k] for k in ks)
        for k in ks:
            p["pop"][k] = int(round(piece_pop[k]))
        p["pop"][i] = int(tot_pop[i]) - sum(p["pop"][k] for k in ks)
    p["geoid"] = list(p["geoid"])
    used = set(p["geoid"])
    for j, (i, _, _, _) in enumerate(new_units):  # (a unit can already have pieces ~e1, ~e2 from an earlier plan)
        k = j + 1
        while f"{p['geoid'][i]}~e{k}" in used:
            k += 1
        p["geoid"].append(f"{p['geoid'][i]}~e{k}")
        used.add(p["geoid"][-1])
    p["county"] = list(p["county"]) + [p["county"][i] for i, _, _, _ in new_units]
    if "names" in p:  # (towns named in the hover, e.g. RI, NH: each piece "<town> (part k)", numbered per town)
        p["names"] = piece_names(p["names"], [i for i, _, _, _ in new_units])
    p["estimated"] = sorted(set(p.get("estimated", [])) | set(by_parent) | set(parent_of))
    if "area" in p:
        p["area"] = list(p["area"]) + [0.0] * (N - n)
        for x in changed:
            p["area"][x] = round(float(shapely.area(geom[x])), 1)
    sp = p.get("split_pieces") or {"n_before": n, "parent": []}
    sp["parent"] = list(sp["parent"]) + [int(i) for i, _, _, _ in new_units]
    p["split_pieces"] = sp
    p["n"] = N
    # graph: same indices, re-pointed; new touching pairs appended. A link is re-pointed among every generation of
    # pieces of its two units (2026-12-14: pieces of pieces from an earlier chamber's run were missed, leaving links
    # between units that no longer touch: gaps and stray bits in the drawn district lines, Illinois)
    fam = _families(sp["parent"], N)
    for k, (a, b, ln) in enumerate(graph):
        if a not in changed and b not in changed:
            continue
        # (2026-12-15: a link from a unit to one of its own earlier pieces, e.g. Kittery's water link to its islands,
        # was re-pointed between two of the island pieces, cutting them off: a piece of one end never stands in for
        # the other end)
        fa, fb = _ends(fam, a, b, n)
        pairs = [(x, y) for x in fa for y in fb if x != y]
        if ln > 0:
            x, y = max(pairs, key=lambda t: shared(geom[t[0]], geom[t[1]]))
        else:
            x, y = min(pairs, key=lambda t: geom[t[0]].distance(geom[t[1]]))
        graph[k] = [x, y, ln]
    have = {(min(a, b), max(a, b)) for a, b, _ in graph}
    gt = shapely.STRtree(np.array(geom, dtype=object))
    extra = []
    for x in sorted(changed):
        for y in gt.query(geom[x], predicate="intersects"):
            y = int(y)
            if y == x or (min(x, y), max(x, y)) in have:
                continue
            s = shared(geom[x], geom[y])
            if s >= MIN_SHARED_M:
                extra.append([min(x, y), max(x, y), round(s, 1)])
                have.add((min(x, y), max(x, y)))
    graph = graph + extra
    deg = np.zeros(N)
    for a, b, ln in graph:
        if ln > 0:
            deg[a] += ln
            deg[b] += ln
    p["outer_len"] = list(p["outer_len"]) + [0.0] * (N - n)
    for x in changed:
        p["outer_len"][x] = round(max(0.0, float(shapely.length(shapely.boundary(geom[x]))) - deg[x]), 1)
    # units with no block of the plan: the district of their best-connected neighbor
    import networkx as nx
    g = nx.Graph()
    g.add_nodes_from(range(N))
    g.add_edges_from((a, b) for a, b, _ in graph)
    for u in np.flatnonzero(district <= 0):
        nb = [district[v] for v in g.neighbors(int(u)) if district[v] > 0]
        district[u] = max(set(nb), key=nb.count) if nb else 1
    # (2026-12-12) no further moves: as in a build, a line with residents on both sides always splits the unit, so the
    # enacted districts' populations are exact, and a district part cut off under the state's contiguity rules stays
    # cut off and is reported below (the earlier rules here -- a cut-off piece back to its unit's district, a cut-off
    # unit to its neighbors' -- moved whole towns: Tiverton, RI, 10,000 residents)
    # write
    (d / "graph.json").write_text(json.dumps(graph))
    (d / "precincts.json").write_text(json.dumps(p))
    cols = np.array([parent_of[k] for k in range(n, N)], dtype=np.int64)
    en = json.loads((d / "enacted.json").read_text())
    for ch, v in en.items():
        for e in (v, v.get("before")):
            if e and e.get("district") is not None and (before or ch != chamber or e is not v):
                dd = np.asarray(e["district"])
                e["district"] = np.concatenate([dd, dd[cols]]).tolist()
    entry = {"plan": c["plan"], "enacted": c["enacted"], "source": c["source"], "district": district.tolist()}
    if before:
        en[chamber]["before"] = entry
    else:
        en[chamber] = {"label": c["label"], "seats": c["seats"], **entry,
                       **({"before": en[chamber]["before"]} if en.get(chamber, {}).get("before") else {})}
    (d / "enacted.json").write_text(json.dumps(en))
    rekey = {}  # old map hash -> new (every hash form in use: optimize/archive, refine/scheduler, coarse shapes)

    def note(arr):
        for row in arr:
            for h_old, h_new in zip(map_hashes(row), map_hashes(np.concatenate([row, row[cols]]))):
                rekey[h_old] = h_new
    for f in d.glob("*.bin.gz"):
        arr = np.frombuffer(gzip.open(f).read(), dtype=np.uint8).reshape(-1, n)
        if f.name.startswith("optimized_"):
            note(arr)
        arr = np.concatenate([arr, arr[:, cols]], axis=1)
        with gzip.open(f, "wb", compresslevel=9) as fo:
            fo.write(arr.tobytes())
    # (the trial archive of every map served before: the same new columns)
    for f in arch.glob("*/*.bin.gz") if arch.exists() else []:
        a = np.frombuffer(gzip.open(f).read(), dtype=np.uint16)
        if a.size % n == 0:
            a = a.reshape(-1, n)
            note(a)
            with gzip.open(f, "wb", compresslevel=9) as fo:
                fo.write(np.concatenate([a, a[:, cols]], axis=1).astype(np.uint16).tobytes())
    # cached plans (.npz / .npy: fallen maps, starts) whose last axis is the units
    for f in list(d.rglob("*.npz")) + list(d.rglob("*.npy")):
        if f.suffix == ".npz":
            z = dict(np.load(f, allow_pickle=False))
            if any(v.ndim and v.shape[-1] == n for v in z.values()):
                np.savez(f, **{k: np.concatenate([v, v[..., cols]], axis=-1) if v.ndim and v.shape[-1] == n else v
                               for k, v in z.items()})
        else:
            v = np.load(f, allow_pickle=False)
            if v.ndim and v.shape[-1] == n:
                np.save(f, np.concatenate([v, v[..., cols]], axis=-1))
    # plan files (site submissions, cached starts): format "mander-plan", one assignment each
    for f in list(d.rglob("*.json")) + (list(subs.rglob("*.json")) if subs.exists() else []):
        try:
            j = json.loads(f.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(j, dict) and j.get("format") == "mander-plan" and len(j.get("assignment") or []) == n:
            a = np.asarray(j["assignment"])
            j["assignment"] = np.concatenate([a, a[cols]]).tolist()
            j["n_precincts"] = N
            f.write_text(json.dumps(j))
    # other elections: each piece's share of its parent's votes by population (as the 2024 votes)
    shares = {}
    for i, ks in by_parent.items():
        w = np.array([p["pop"][x] for x in [i] + ks], dtype=float)
        shares[i] = ([i] + ks, w / w.sum() if w.sum() > 0 else np.full(len(w), 1.0 / len(w)))
    for f in d.glob("election_*.json"):
        j = json.loads(f.read_text())
        for key in ("dem", "rep", "total"):
            if len(j.get(key) or []) != n:
                continue
            v = list(j[key]) + [0] * (N - n)
            for i, (units, w) in shares.items():
                x = w * int(v[i])
                base = np.floor(x).astype(int)
                base[np.argsort(-(x - base))[: int(v[i]) - base.sum()]] += 1
                for u, b in zip(units, base):
                    v[u] = int(b)
            j[key] = v
        f.write_text(json.dumps(j, separators=(",", ":")))
    # map hashes: re-keyed wherever they are stored (file contents; cached district shapes are named by them)
    if rekey:
        import re
        pat = re.compile(r"\b[0-9a-f]{16,40}\b")
        files = list(d.rglob("*.json")) + (list(arch.rglob("*.json")) if arch.exists() else [])
        for f in files:
            t = f.read_text()
            t2 = pat.sub(lambda m: rekey.get(m.group(), m.group()), t)
            if t2 != t:
                f.write_text(t2)
        for f in (d / "coarse").glob("*.json") if (d / "coarse").exists() else []:
            if f.stem in rekey:
                f.rename(f.with_name(rekey[f.stem] + f.suffix))
    for f in list(d.glob("optimized_*.json")) + list(d.glob("ensemble_*_stats.json")):
        j = json.loads(f.read_text())
        j["n_precincts"] = N
        f.write_text(json.dumps(j))
    # tiles: shapes, extra borders (display lines), pmtiles
    to4326 = lambda gs: gpd.GeoSeries(gs, crs=crs).to_crs(4326).values  # noqa: E731
    with open(d / "tiles_precincts.geojsonl", "w") as fo:
        for k, gg in enumerate(to4326(geom)):
            if gg is not None and not gg.is_empty:
                fo.write(json.dumps({"type": "Feature", "properties": {"pid": k}, "geometry": mapping(gg)}) + "\n")
    lb = json.loads((d / "lake_borders.json").read_text())
    off, pairs = lb["offset"], list(lb["pairs"])
    with open(d / "tiles_edges.geojsonl", "a") as fo:
        for a, b, _ in extra:
            fo.write(json.dumps({"type": "Feature", "properties": {"eid": off + len(pairs)},
                                 "geometry": mapping(to4326([edge_line(geom[a], geom[b])])[0])}) + "\n")
            pairs.append([a, b])
    (d / "lake_borders.json").write_text(json.dumps({**lb, "pairs": pairs}))
    # drawn borders of re-pointed edges: only the part the new pair shares (the old line ran the whole parent's border)
    redraw_edges(d, crs, geom, None, run_tiles=False)  # (every split unit and piece, earlier chambers' too)
    _tippecanoe(d)
    from centroids import make as make_centroids  # (new units: their points for the circle display)
    make_centroids(d)
    import os
    if (d / "demographics.json").exists():  # (recomputed from the blocks, on the new units)
        subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).parent / "demographics.py"), code],
                       check=True, env={**os.environ, "MANDER_TRIAL": "1"} if "data/trial" in str(d) else None)
    # check: every district present, contiguous, balanced
    popa = np.asarray(p["pop"], float)
    ideal = popa.sum() / c["seats"]
    dev = [popa[district == k].sum() / ideal - 1 for k in range(1, c["seats"] + 1)]
    broken = [k for k in range(1, c["seats"] + 1) if (district == k).any()
              and not nx.is_connected(g.subgraph(np.flatnonzero(district == k).tolist()))]
    print(f"[{code} {chamber}] {N - n} new units; {len(extra)} new borders; districts {sorted(set(district.tolist()))}; "
          f"population deviation {min(dev):+.2%} .. {max(dev):+.2%}; not contiguous in the graph: {broken or 'none'}",
          flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--redraw":  # add_plan.py --redraw IL [...]: redraw split units' border lines only
        import os
        for code in sys.argv[2:]:
            redraw_edges(Path(os.environ.get("MANDER_PLAN_DIR") or ROOT / "data/trial" / code), STATES[code]["crs"])
    else:
        args = [a for a in sys.argv[1:] if a != "--before"]
        main(args[0], *(args[1:2] or []), before="--before" in sys.argv)
