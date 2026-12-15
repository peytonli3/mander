"""Close every enclosed gap in a built state's map, without a rebuild (user, 2026-12-15: close ALL gaps, only lakes over
the open-lake limit stay open). The unit numbering stays, so saved maps stay valid.

    .venv/bin/python pipeline/close_gaps.py NC --dir data/trial/NC [--check]

A gap: a hole in the state's shape as the state outline draws it (slits under 2 m closed first, so a hole joined to the
outside by a hairline counts too). A hole over OPEN_AREA and wider than OPEN_WIDTH (a big lake) stays open; every other
one is split among the precincts around it by equal distance, as in a build. --check only counts the gaps left
(exit code 1 if any): builds and add_plan.py run the same check (assert_closed).

Then, for the units that grew: area, shared borders and outer perimeter (each changed by what the filling added, so the
build's own measurements stay); a link between two units that share a border now (>= MIN_SHARED) that had none, unless it
is a corner contact under the state's rule. In a state that tracks water borders, a new border counts as one (the gaps
left there are water the build missed). Border lines, outline, tiles, unit points and zoomed-out shapes are redrawn.
Metrics must be recomputed after (ensemble.py --restats, optimize.py --merge).
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from states import STATES  # noqa: E402  (first: the memory cap)

import geopandas as gpd  # noqa: E402
import numpy as np  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import mapping, shape  # noqa: E402

from build_state import MIN_SHARED, OPEN_AREA, OPEN_WIDTH, SNAP_TOL, _polygonal, _wider_than  # noqa: E402

MIN_GAP_M2 = 1.0  # (the build's own speck size: zero-area noise)


def closed_shape(geoms):
    """The state's shape as the outline layer draws it: hairline slits between units closed (build_state.write_tiles)."""
    return shapely.buffer(shapely.union_all(shapely.buffer(geoms, 1.0, quad_segs=2)), -1.0, quad_segs=2)


def outline_of(closed):
    return shapely.MultiLineString([r for p in shapely.get_parts(closed) for r in [p.exterior, *p.interiors]])


def holes(closed):
    """Every hole of the closed shape that must be filled (all but the open lakes)."""
    out = [shapely.Polygon(r) for p in shapely.get_parts(closed) for r in p.interiors]
    return [h for h in out if h.area > MIN_GAP_M2 and not (h.area > OPEN_AREA and _wider_than(h, OPEN_WIDTH))]


def fill(geoms, rounds=3):
    """Split every gap among the units around it. geoms: array of unit shapes (modified in place). Returns
    (gaps filled, area, closed shape after)."""
    from water_display import voronoi_pieces
    n = area = 0
    closed = closed_shape(geoms)
    for _ in range(rounds):  # (a second pass only for crumbs the first split left)
        hs = holes(closed)
        if not hs:
            break
        tree = shapely.STRtree(geoms)
        adds = {}
        for h in hs:
            reach = shapely.buffer(h, 2.0, quad_segs=2)  # (the rim the closing hid, up to the units' own edges)
            near = tree.query(reach, predicate="intersects")
            gap = _polygonal(shapely.make_valid(shapely.difference(reach, shapely.union_all(geoms[near]))))
            for piece in shapely.get_parts(gap):
                if piece.is_empty or piece.area <= 0:
                    continue
                around = tree.query(piece, predicate="dwithin", distance=1.0).tolist()
                if not around:
                    continue
                for i, w in voronoi_pieces(piece, geoms, around, 100.0).items():
                    adds.setdefault(i, []).append(w)
            n += 1
            area += h.area
        for i, ws in adds.items():
            # (joined through a hair's width, so a piece meeting its unit at rounding distance leaves no new slit)
            g = shapely.union_all([geoms[i], *[shapely.buffer(w, 0.01, join_style="mitre") for w in ws]])
            geoms[i] = _polygonal(shapely.make_valid(g))
        closed = closed_shape(geoms)
    return n, area, closed


def assert_closed(geoms, what):
    """Stops a build or an add_plan run that leaves any gap under the open-lake limit."""
    left = holes(closed_shape(np.asarray(geoms, dtype=object)))
    if left:
        raise SystemExit(f"{what}: {len(left)} enclosed gaps left (largest {max(h.area for h in left):,.0f} m²); every gap "
                         f"under the open-lake limit must be closed (pipeline/close_gaps.py)")


def load(d, crs, n):
    geom = np.full(n, None, dtype=object)
    for line in open(d / "tiles_precincts.geojsonl"):
        f = json.loads(line)
        geom[f["properties"]["pid"]] = shape(f["geometry"])
    return gpd.GeoSeries(geom, crs=4326).to_crs(crs).values.to_numpy().copy()


def shared_len(ga, gb):
    """Shared border length, measured as build_state.build_adjacency does."""
    return float((shapely.length(shapely.intersection(shapely.boundary(ga), shapely.buffer(gb, SNAP_TOL)))
                  + shapely.length(shapely.intersection(shapely.boundary(gb), shapely.buffer(ga, SNAP_TOL)))) / 2)


def main(code, d, check=False):
    st, crs = STATES[code], STATES[code]["crs"]
    P = json.loads((d / "precincts.json").read_text())
    n = P["n"]
    geom = load(d, crs, n)
    if check:
        hs = holes(closed_shape(geom))
        print(f"[{code}] {len(hs)} enclosed gaps under the open-lake limit, {sum(h.area for h in hs) / 1e6:.3f} km²")
        return 1 if hs else 0
    old = geom.copy()
    k, area, closed = fill(geom)
    left = holes(closed)
    print(f"[{code}] {k} gaps ({area / 1e6:.3f} km²) split among the units around them; left: {len(left)}", flush=True)
    if left:
        raise SystemExit(f"[{code}] gaps left (largest {max(h.area for h in left):,.0f} m²): nothing written")
    # (units that only met a hairline keep their shape: changed = more than rounding)
    changed = {i for i in range(n) if geom[i] is not None and geom[i] is not old[i]
               and abs(shapely.area(geom[i]) - shapely.area(old[i])) + abs(shapely.length(geom[i]) - shapely.length(old[i])) > 0.01}
    if not changed:
        print(f"[{code}] nothing to do")
        return 0
    # no filling over a neighbor
    tree = shapely.STRtree(geom)
    G = json.loads((d / "graph.json").read_text())
    index = {(min(a, b), max(a, b)): e for e, (a, b, _) in enumerate(G)}
    wf = d / "water_edges.json"
    water = json.loads(wf.read_text()) if wf.exists() else []
    lf = d / "links.json"
    links = json.loads(lf.read_text()) if lf.exists() else {}
    delta = {i: 0.0 for i in range(n)}
    over, n_len, n_new, n_corner, n_real = 0.0, 0, 0, 0, 0
    done = set()
    for a in sorted(changed):
        for b in tree.query(geom[a], predicate="dwithin", distance=SNAP_TOL).tolist():
            key = (min(a, b), max(a, b))
            if a == b or key in done:
                continue
            done.add(key)
            x, y = key
            over += max(0.0, shapely.area(shapely.intersection(geom[x], geom[y])) - shapely.area(shapely.intersection(old[x], old[y])))
            before, after = shared_len(old[x], old[y]), shared_len(geom[x], geom[y])
            e = index.get(key)
            if e is not None and G[e][2] > 0:
                new = round(max(0.1, G[e][2] + after - before), 1)
                delta[x] += new - G[e][2]
                delta[y] += new - G[e][2]
                n_len += new != G[e][2]
                G[e][2] = new
                continue
            if after < MIN_SHARED or after - before <= 0:
                continue
            cf = st.get("corner_fraction", 0.0)
            if cf and after < min(cf * min(shapely.length(geom[x]), shapely.length(geom[y])), st.get("corner_max_m", 200.0)):
                n_corner += 1
                continue
            if e is not None:  # (a link across the gap: a real border now)
                G[e][2] = round(after, 1)
                links.pop(str(e), None)
                n_real += 1
            else:
                e = len(G)
                G.append([int(x), int(y), round(after, 1)])
                index[key] = e
                n_new += 1
            if water and e not in water:
                water.append(e)
            delta[x] += after
            delta[y] += after
    for i in range(n):
        if i in changed or delta[i]:
            dp = shapely.length(geom[i]) - shapely.length(old[i]) if i in changed else 0.0
            if i in changed:
                P["area"][i] = round(P["area"][i] + float(shapely.area(geom[i]) - shapely.area(old[i])), 1)
            P["outer_len"][i] = round(max(0.0, P["outer_len"][i] + dp - delta[i]), 1)
    if any(x != x for x in P["area"] + P["outer_len"] + [e[2] for e in G]):
        raise SystemExit(f"[{code}] a NaN length or area: nothing written")
    print(f"[{code}] {len(changed)} units grew (overlap added: {over:.0f} m²); {n_len} border lengths updated; {n_new} new "
          f"neighbor links, {n_real} water links now real borders, {n_corner} corner contacts not linked", flush=True)
    (d / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    (d / "graph.json").write_text(json.dumps(G))
    if wf.exists():
        wf.write_text(json.dumps(water))
    if lf.exists():
        lf.write_text(json.dumps(links, separators=(",", ":")))
    g4326 = gpd.GeoSeries(geom, crs=crs).to_crs(4326).values
    tmp = d / "tiles_precincts.tmp"
    with open(tmp, "w") as fo:
        for line in open(d / "tiles_precincts.geojsonl"):
            f = json.loads(line)
            i = f["properties"]["pid"]
            if i in changed:
                f["geometry"] = mapping(g4326[i])
                line = json.dumps(f) + "\n"
            fo.write(line if line.endswith("\n") else line + "\n")
    tmp.replace(d / "tiles_precincts.geojsonl")
    (d / "tiles_outline.geojsonl").write_text(json.dumps({"type": "Feature", "properties": {"part": 0}, "geometry": mapping(
        gpd.GeoSeries([outline_of(closed)], crs=crs).to_crs(4326).values[0])}) + "\n")
    from add_plan import _tippecanoe, redraw_edges
    redraw_edges(d, crs, list(geom), changed, run_tiles=False)
    _tippecanoe(d)
    from centroids import make
    make(d)
    if (d / "coarse").exists():
        os.environ["COARSE_FORCE"] = "1"
        (d / "coarse" / "units.wkb").unlink(missing_ok=True)
        from coarse_shapes import update
        update(d)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state", choices=list(STATES))
    ap.add_argument("--dir", type=Path, required=True, help="the state's folder (with its tiles_*.geojsonl)")
    ap.add_argument("--check", action="store_true", help="only count the gaps left; exit code 1 if any")
    a = ap.parse_args()
    sys.exit(main(a.state, a.dir, a.check))
