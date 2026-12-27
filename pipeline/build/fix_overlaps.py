"""Overlapping precincts, fixed in place (user, 2026-12-19: "as targeted as possible, without redoing everything").

    MANDER_TRIAL=1 .venv/bin/python pipeline/build/fix_overlaps.py CA [--dry]

Precincts with no Census land block keep their own (source) shape, laid over neighbors rebuilt from blocks, so the two
overlap (CA: 344 such precincts). Here, for every pair of units overlapping by more than OVERLAP_M2:
 1. the unit without residents (both or neither: the smaller) loses the overlap: its shape becomes the land no other unit
    covers;
 2. a unit left with no shape gives its votes to the unit it overlapped most and keeps one link, to that unit;
 3. only the links touching changed units are measured again (build_state's rule: 10 m of shared border): lengths are
    updated, links now shorter join piece_land_edges.json (links no district may rely on), so no index changes;
 4. the changed units' area, outer border, centroid, tile shape and border lines are rewritten, the tiles rebuilt
    (display_borders.py) and shapes.topo.json.gz / blocks.csv.gz again (export_files.py).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import argparse
import json
import subprocess
from collections import defaultdict

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import mapping, shape

from build_state import MIN_SHARED  # noqa: E402
from finish_state import border_len, border_line  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

OVERLAP_M2 = 1.0  # (numeric noise below this: shapes that merely touch)


def poly(g):
    """The polygonal part of a shape (a difference can leave stray lines and points in a collection)."""
    if g is None:
        return shapely.Polygon()
    try:
        g = shapely.make_valid(g)
    except Exception:  # (GEOS: "mixed-dimension" on some shapes)
        g = shapely.make_valid(g, method="structure")
    ps = [q for q in shapely.get_parts(g) if q.geom_type in ("Polygon", "MultiPolygon") and not q.is_empty]
    return shapely.union_all(ps) if ps else shapely.Polygon()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("state")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    d, crs = WEB_ROOT / a.state, STATES[a.state]["crs"]
    P = json.loads((d / "precincts.json").read_text())
    n, pop = P["n"], np.asarray(P["pop"], float)
    feats = defaultdict(list)
    for ln in open(d / "tiles_precincts.geojsonl"):
        f = json.loads(ln)
        feats[f["properties"]["pid"]].append(shape(f["geometry"]))
    # (each part made valid first: TX has shapes the union rejects, 2026-12-19)
    geo = gpd.GeoSeries([shapely.union_all([poly(g) for g in feats[k]]) if feats[k] else shapely.Polygon() for k in range(n)],
                        crs=4326).to_crs(crs)
    G = np.array([poly(g) for g in geo.values], dtype=object)
    tree = shapely.STRtree(G)
    i, j = tree.query(G, predicate="intersects")
    m = i < j
    i, j = i[m], j[m]
    ov = shapely.area(shapely.intersection(G[i], G[j]))
    keep = ov > OVERLAP_M2
    i, j, ov = i[keep], j[keep], ov[keep]
    area0 = shapely.area(G)
    changed, most = set(), {}
    for x, y, z in sorted(zip(i, j, ov), key=lambda r: -r[2]):
        # the victim: the one without residents; both or neither: the smaller
        if (pop[x] == 0) != (pop[y] == 0):
            v, w = (x, y) if pop[x] == 0 else (y, x)
        else:
            v, w = (x, y) if area0[x] <= area0[y] else (y, x)
        g = shapely.difference(G[v], G[w])
        if shapely.area(shapely.intersection(G[v], G[w])) <= OVERLAP_M2:
            continue
        G[v] = poly(g)
        changed.add(int(v))
        if z > most.get(int(v), (0, None))[0]:
            most[int(v)] = (z, int(w))
    empty = [v for v in changed if shapely.area(G[v]) <= OVERLAP_M2]
    for v in empty:  # (a dot at its old center, so every unit keeps a shape for the tiles and the export)
        G[v] = shapely.make_valid(geo.values[v]).representative_point().buffer(0.5)
    print(f"[{a.state}] {len(i)} overlapping pairs; {len(changed)} units cut back, {len(empty)} left with no shape "
          f"({sum(int(P['total'][v]) for v in empty)} votes moved)", flush=True)
    if a.dry or not changed:
        return
    # votes of units left with no shape
    for v in empty:
        w = most[v][1]
        for c in ("dem", "rep", "total"):
            P[c][w] += P[c][v]
            P[c][v] = 0
    # links touching changed units
    edges = json.loads((d / "graph.json").read_text())
    pf = d / "piece_land_edges.json"
    blocked = set(json.loads(pf.read_text())) if pf.exists() else set()
    lines = {}
    nb = defaultdict(list)
    for k, (u, v, ln) in enumerate(edges):
        nb[u].append(k)
        nb[v].append(k)
    nblock = 0
    for u in changed:
        for k in nb[u]:
            x, y, ln = edges[k]
            if ln == 0:  # (water and island links: no shared border to measure)
                continue
            if u in empty or (x in empty or y in empty) or G[x] is None or G[y] is None or G[x].is_empty or G[y].is_empty:
                s = 0.0
            else:
                s = border_len(G[x], G[y])
            if s < MIN_SHARED:
                if k not in blocked:
                    blocked.add(k)
                    nblock += 1
            else:
                edges[k][2] = round(s, 1)
                lines[k] = border_line(G[x], G[y])
    for v in empty:  # one link to the unit it overlapped most (a unit no district can do without)
        w = most[v][1]
        ks = [k for k in nb[v] if w in edges[k][:2]] or [k for k in nb[v]]
        if ks:
            blocked.discard(max(ks, key=lambda k: edges[k][2]))
    print(f"[{a.state}] {nblock} links blocked, {len(lines)} re-measured", flush=True)
    # area, outer border, centroids
    per = shapely.length(shapely.boundary(G))
    shared = defaultdict(float)
    for k, (x, y, ln) in enumerate(edges):
        if k not in blocked:
            shared[x] += ln
            shared[y] += ln
    cen = json.loads((d / "centroids.json").read_text())
    wgs = gpd.GeoSeries([G[v] for v in sorted(changed)], crs=crs).to_crs(4326).values
    for v, g4 in zip(sorted(changed), wgs):
        P["area"][v] = float(shapely.area(G[v]))
        P["outer_len"][v] = max(0.0, float(per[v]) - shared[v]) if v not in empty else 0.0
        if not g4.is_empty:
            pt = g4.representative_point()
            cen[v] = [round(pt.x, 5), round(pt.y, 5)]
    (d / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    (d / "graph.json").write_text(json.dumps(edges, separators=(",", ":")))
    pf.write_text(json.dumps(sorted(blocked)))
    (d / "centroids.json").write_text(json.dumps(cen, separators=(",", ":")))
    # tiles: the changed units' shapes and border lines
    newg = dict(zip(sorted(changed), [poly(g) for g in wgs]))  # (valid again after the change of projection)
    tp, tmp = d / "tiles_precincts.geojsonl", d / "tiles_precincts.tmp"
    with open(tp) as fi, open(tmp, "w") as fo:
        done = set()
        for ln in fi:
            k = json.loads(ln)["properties"]["pid"]
            if k in newg:
                if k not in done and not newg[k].is_empty:
                    fo.write(json.dumps({"type": "Feature", "properties": {"pid": k}, "geometry": mapping(newg[k])}) + "\n")
                done.add(k)
            else:
                fo.write(ln)
    tmp.replace(tp)
    lw = dict(zip(lines, gpd.GeoSeries(list(lines.values()), crs=crs).to_crs(4326).values)) if lines else {}
    te, tmp = d / "tiles_edges.geojsonl", d / "tiles_edges.tmp"
    with open(te) as fi, open(tmp, "w") as fo:
        for ln in fi:
            e = json.loads(ln)["properties"]["eid"]
            if e in lw and not lw[e].is_empty:
                fo.write(json.dumps({"type": "Feature", "properties": {"eid": e}, "geometry": mapping(lw[e])}) + "\n")
            else:
                fo.write(ln)
    tmp.replace(te)
    # (every tile shape valid: the export's union fails on an invalid one; CA had 386, 2026-12-19)
    with open(tp) as fi, open(tmp, "w") as fo:
        for ln in fi:
            f = json.loads(ln)
            g = shape(f["geometry"])
            if not g.is_valid:
                try:
                    h = poly(g)
                except Exception:
                    h = g.buffer(0)
                if h is None or h.is_empty or not h.is_valid:
                    h = g.buffer(0)
                f["geometry"] = mapping(h)
                ln = json.dumps(f) + "\n"
            fo.write(ln)
    tmp.replace(tp)
    here = Path(__file__).parent
    subprocess.run([sys.executable, "-W", "ignore", str(here / "display_borders.py"), str(d)], check=True)
    subprocess.run([sys.executable, "-W", "ignore", str(here / "export_files.py"), a.state], check=True)
    print(f"[{a.state}] done", flush=True)


if __name__ == "__main__":
    main()
