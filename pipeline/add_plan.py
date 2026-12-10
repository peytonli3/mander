"""Add an enacted plan to an existing trial build, without rebuilding (the user's choice, 2026-12-03).

    .venv/bin/python pipeline/add_plan.py UT [congress]          (the chamber's block file from states.py)

Each unit goes to the district holding most of its 2020 residents. A unit the plan's lines cut, with residents on
more than one side, is split along the lines: each other side with residents becomes a unit of its own (its shape:
the unit's blocks in that district; votes shared by population, marked estimated), as a build's enacted-line splits
do. Empty parts across a line stay with the unit. Graph edges keep their indices: each is re-pointed to the pieces
that hold the border (or the link's ends); pieces that newly touch get edges appended at the end, drawn as display
borders. Every saved plan (random, optimized, other chambers) gives a new unit its parent's district.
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
from states import STATES  # noqa: E402
from build_state import read_baf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MIN_SHARED_M = 10.0


def shared(a, b):
    if a is None or b is None or a.is_empty or b.is_empty or not shapely.intersects(a, b):
        return 0.0
    x0, y0, x1, y1 = shapely.bounds(shapely.intersection(shapely.envelope(a), shapely.envelope(b)))
    ca, cb = (shapely.clip_by_rect(shapely.boundary(g), x0 - 1, y0 - 1, x1 + 1, y1 + 1) for g in (a, b))
    try:
        return float(shapely.intersection(ca, cb).length)
    except shapely.errors.GEOSException:
        return float(shapely.intersection(ca, cb, grid_size=0.01).length)


def main(code, chamber="congress"):
    st = STATES[code]
    c = st["chambers"][chamber]
    crs = st["crs"]
    import os
    d = Path(os.environ.get("MANDER_PLAN_DIR") or ROOT / "data/trial" / code)  # (a copy, for tests)
    bak = ROOT / "data/trial_archive" / f"{code}_before_plan"
    if not os.environ.get("MANDER_PLAN_DIR") and not bak.exists():
        shutil.copytree(d, bak)
    p = json.loads((d / "precincts.json").read_text())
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
    bp = ROOT / c["baf"][len("local:"):] if c["baf"].startswith("local:") else \
        next((ROOT / "data/raw" / code).glob(f"baf_{chamber}.*"))  # (a downloaded file: as the build saved it)
    baf = read_baf(bp, c.get("baf_member")).set_index("block")["district"]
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
            piece = shapely.intersection(geom[u], shapely.union_all(blocks))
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
        geom[i] = shapely.difference(geom[i], q)
        k = len(geom)
        geom.append(q)
        parent_of[k] = i
        changed |= {i, k}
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
    p["geoid"] = list(p["geoid"]) + [f"{p['geoid'][i]}~e{j + 1}" for j, (i, _, _, _) in enumerate(new_units)]
    p["county"] = list(p["county"]) + [p["county"][i] for i, _, _, _ in new_units]
    p["estimated"] = sorted(set(p.get("estimated", [])) | set(by_parent) | set(parent_of))
    if "area" in p:
        p["area"] = list(p["area"]) + [0.0] * (N - n)
        for x in changed:
            p["area"][x] = round(float(shapely.area(geom[x])), 1)
    sp = p.get("split_pieces") or {"n_before": n, "parent": []}
    sp["parent"] = list(sp["parent"]) + [int(i) for i, _, _, _ in new_units]
    p["split_pieces"] = sp
    p["n"] = N
    # graph: same indices, re-pointed; new touching pairs appended
    unit_of = {i: [i] + by_parent.get(i, []) for i in range(n)}
    for k, (a, b, ln) in enumerate(graph):
        if a not in changed and b not in changed:
            continue
        pairs = [(x, y) for x in unit_of.get(a, [a]) for y in unit_of.get(b, [b])]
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
    # a split-off piece that touches nothing of its own district (its district's land is only across the parent, or
    # meets it at a point): it keeps the parent's district instead (its residents counted there, as whole-precinct
    # rounding would) -- splits only where they keep a district whole
    for k, i in parent_of.items():
        if not any(district[v] == district[k] for v in g.neighbors(k)):
            district[k] = district[i]
    # any unit cut off from its district (it touches none of it: e.g. a split-off precinct piece whose only neighbor is
    # across the line) takes its neighbors' district instead
    for u in range(N):
        nb = [district[v] for v in g.neighbors(u)]
        if nb and district[u] not in nb:
            district[u] = max(set(nb), key=nb.count)
    # write
    (d / "graph.json").write_text(json.dumps(graph))
    (d / "precincts.json").write_text(json.dumps(p))
    cols = np.array([parent_of[k] for k in range(n, N)], dtype=np.int64)
    en = json.loads((d / "enacted.json").read_text())
    for ch, v in en.items():
        if v.get("district") is not None and ch != chamber:
            dd = np.asarray(v["district"])
            v["district"] = np.concatenate([dd, dd[cols]]).tolist()
    en[chamber] = {"label": c["label"], "seats": c["seats"], "plan": c["plan"], "enacted": c["enacted"],
                   "source": c["source"], "district": district.tolist()}
    (d / "enacted.json").write_text(json.dumps(en))
    for f in d.glob("*.bin.gz"):
        arr = np.frombuffer(gzip.open(f).read(), dtype=np.uint8).reshape(-1, n)
        arr = np.concatenate([arr, arr[:, cols]], axis=1)
        with gzip.open(f, "wb", compresslevel=9) as fo:
            fo.write(arr.tobytes())
    # (the trial archive of every map served before: the same new columns)
    arch = ROOT / "data/trial_archive" / code
    for f in arch.glob("*/*.bin.gz") if arch.exists() else []:
        a = np.frombuffer(gzip.open(f).read(), dtype=np.uint16)
        if a.size % n == 0:
            a = a.reshape(-1, n)
            with gzip.open(f, "wb", compresslevel=9) as fo:
                fo.write(np.concatenate([a, a[:, cols]], axis=1).astype(np.uint16).tobytes())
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
            seg = shapely.intersection(shapely.boundary(geom[a]), shapely.boundary(geom[b]))
            fo.write(json.dumps({"type": "Feature", "properties": {"eid": off + len(pairs)},
                                 "geometry": mapping(to4326([seg])[0])}) + "\n")
            pairs.append([a, b])
    (d / "lake_borders.json").write_text(json.dumps({**lb, "pairs": pairs}))
    tip = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    subprocess.run([tip, "-o", str(d / "precincts.pmtiles"), "--force", "-Z", "1", "-z", "12", "--detect-shared-borders",
                    "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction", "-P", "--quiet",
                    "-L", f"precincts:{d / 'tiles_precincts.geojsonl'}", "-L", f"edges:{d / 'tiles_edges.geojsonl'}",
                    "-L", f"outline:{d / 'tiles_outline.geojsonl'}"], check=True)
    from centroids import make as make_centroids  # (new units: their points for the circle display)
    make_centroids(d)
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
    main(sys.argv[1], *(sys.argv[2:3] or []))
