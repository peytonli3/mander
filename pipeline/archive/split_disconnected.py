"""Split precincts whose parts are cut apart by another precinct, without rebuilding (Florida, 2026-12-03).

    .venv/bin/python pipeline/archive/split_disconnected.py FL      (reads the live files, writes data/trial/FL)

A part of a precinct is cut off when the shortest way from it to the precinct's main part (the part with the most
residents, else the largest) passes over another precinct's land; parts separated only by water stay (Florida's water
rule is lenient). A cut-off part with residents becomes a unit of its own (votes shared by 2020 population, marked
estimated); an uninhabited one joins the neighbor it shares the longest border with (else the nearest). Every plan
(enacted, random, optimized) gives a new unit its parent's district, so no map changes; a map whose district is now
in pieces is flagged (trial_invalid). Graph edges of changed precincts are re-pointed to the unit that holds the border
(extra touching units get edges of their own, drawn as display borders); index-based files are re-indexed.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
import shutil
import subprocess

import geopandas as gpd
import networkx as nx
import numpy as np
import shapely
from shapely.geometry import mapping, shape

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIN_SHARED_M = 10.0  # the rook rule's minimum shared border


def read_layer(path, key, crs):
    ids, geoms = [], []
    with open(path) as f:
        for line in f:
            ft = json.loads(line)
            ids.append(ft["properties"][key])
            geoms.append(shape(ft["geometry"]))
    return ids, gpd.GeoSeries(geoms, crs=4326).to_crs(crs).values


def shared(a, b):
    if a is None or b is None or a.is_empty or b.is_empty or not shapely.intersects(a, b):
        return 0.0
    x0, y0, x1, y1 = shapely.bounds(shapely.intersection(shapely.envelope(a), shapely.envelope(b)))
    ca, cb = (shapely.clip_by_rect(shapely.boundary(g), x0 - 1, y0 - 1, x1 + 1, y1 + 1) for g in (a, b))
    try:
        return float(shapely.intersection(ca, cb).length)
    except shapely.errors.GEOSException:
        return float(shapely.intersection(ca, cb, grid_size=0.01).length)


def main(code):
    st = STATES[code]
    crs = st["crs"]
    web, build = ROOT / "web/public/data" / code, ROOT / "data/build" / code
    out = ROOT / "data/trial" / code
    if out.exists():
        shutil.move(str(out), str(ROOT / "data/trial_archive" / f"{code}_before_split"))
    out.mkdir(parents=True)
    p = json.loads((web / "precincts.json").read_text())
    graph = json.loads((web / "graph.json").read_text())
    n = p["n"]
    # land shapes (adjacency) and display shapes (with their water)
    pid_l, land_l = read_layer(build / "tiles_precincts.geojsonl", "pid", crs)
    pid_d, disp_l = read_layer(build / "tiles_precincts_display.geojsonl", "pid", crs)
    land = [None] * n
    disp = [None] * n
    for k, g in zip(pid_l, land_l):
        land[k] = g if land[k] is None else shapely.union_all([land[k], g])
    for k, g in zip(pid_d, disp_l):
        disp[k] = g if disp[k] is None else shapely.union_all([disp[k], g])
    # residents by Census block (2020): points inside the parts
    bl = gpd.read_file(ROOT / "data/raw" / code / "blocks.zip", columns=["POP20"], engine="pyogrio").to_crs(crs)
    bl = bl[bl.POP20 > 0]
    bpts = shapely.point_on_surface(bl.geometry.values)
    bpop = bl.POP20.values.astype(float)
    btree = shapely.STRtree(bpts)
    ltree = shapely.STRtree(shapely.buffer(np.array(land, dtype=object), -1.0))

    def residents(g):
        idx = btree.query(g, predicate="contains")
        return float(bpop[idx].sum())

    new_units = []  # (parent, geom, pop)
    gifts = []  # (parent, neighbor, geom)
    for i in range(n):
        parts = list(shapely.get_parts(land[i])) if land[i] is not None else []
        if len(parts) < 2 or p["pop"][i] == 0:
            continue  # (a precinct with no residents at all is left as it is: its parts carry no one)
        pops = [residents(q) for q in parts]
        mi = max(range(len(parts)), key=lambda k: (pops[k], parts[k].area))
        main_ = parts[mi]
        for k, q in enumerate(parts):
            if k == mi:
                continue
            line = shapely.shortest_line(q, main_)
            over = [j for j in ltree.query(line, predicate="intersects") if j != i]
            if not over:
                continue  # only water (or nothing) between: stays
            if pops[k] > 0:
                new_units.append((i, q, pops[k]))
            else:
                cand = [j for j in ltree.query(shapely.buffer(q, 2.0), predicate="intersects") if j != i]
                if cand:
                    j = max(cand, key=lambda j: shared(q, land[j]))
                    if shared(q, land[j]) <= 0:
                        j = min(cand, key=lambda j: q.distance(land[j]))
                else:
                    j = min((j for j in range(n) if j != i and land[j] is not None), key=lambda j: q.distance(land[j]))
                gifts.append((i, int(j), q))
    print(f"[{code}] cut-off parts: {len(new_units)} with residents (new units), {len(gifts)} uninhabited (joined to "
          f"a neighbor)", flush=True)
    # new geometry
    changed = set()
    for i, j, q in gifts:
        land[i] = shapely.difference(land[i], q)
        disp[i] = shapely.difference(disp[i], q)
        land[j] = shapely.union_all([land[j], q])
        disp[j] = shapely.union_all([disp[j], q])
        changed |= {i, j}
    parent_of = {}
    for i, q, pop in new_units:
        land[i] = shapely.difference(land[i], q)
        disp[i] = shapely.difference(disp[i], q)
        k = len(land)
        land.append(q)
        disp.append(q)
        parent_of[k] = i
        changed |= {i, k}
    N = len(land)
    # votes and residents: shared by population within each split precinct
    for key in ("pop", "dem", "rep", "total"):
        p[key] = list(p[key]) + [0] * (N - n)
    tot_pop = {i: p["pop"][i] for i in range(n)}
    by_parent = {}
    for k, i in parent_of.items():
        by_parent.setdefault(i, []).append(k)
    for i, ks in by_parent.items():
        tot = float(p["pop"][i])
        piece_pop = {k: next(pp for (pi, q, pp) in new_units if pi == i and q is land[k]) for k in ks}
        rem = max(0.0, tot - sum(piece_pop.values()))
        for key in ("dem", "rep", "total"):
            v = p[key][i]
            assigned = 0
            for k in ks:
                share = int(round(v * piece_pop[k] / tot)) if tot > 0 else 0
                p[key][k] = share
                assigned += share
            p[key][i] = v - assigned
        for k in ks:
            p["pop"][k] = int(round(piece_pop[k]))
        p["pop"][i] = int(round(rem)) if tot > 0 else p["pop"][i]
        # (keep the state total exact: rounding goes to the parent)
        p["pop"][i] += int(round(tot)) - (p["pop"][i] + sum(p["pop"][k] for k in ks))
    p["geoid"] = list(p["geoid"]) + [f"{p['geoid'][i]}~d{n_ + 1}" for n_, (k, i) in enumerate(parent_of.items())]
    p["county"] = list(p["county"]) + [p["county"][i] for k, i in parent_of.items()]
    est = set(p.get("estimated", [])) | set(by_parent) | set(parent_of)
    p["estimated"] = sorted(int(x) for x in est)
    p["area"] = [round(float(shapely.area(g)), 1) for g in land] if "area" in p else p.get("area")
    sp = p.get("split_pieces") or {"n_before": n, "parent": []}
    sp["parent"] = list(sp["parent"]) + [int(i) for k, i in parent_of.items()]
    p["split_pieces"] = sp
    p["n"] = N
    # graph: edges of changed units re-pointed (land borders by shared length, links by distance)
    unit_of = {i: [i] + by_parent.get(i, []) for i in range(n)}
    n_drawn = sum(1 for e in graph if e[2] > 0)  # (the drawn edges come first)
    new_graph, remap, extra = [], {}, []
    for k, (a, b, ln) in enumerate(graph):
        if a not in changed and b not in changed:
            remap[k] = len(new_graph)
            new_graph.append([a, b, ln])
            continue
        ca = unit_of.get(a, [a])
        cb = unit_of.get(b, [b])
        pairs = [(x, y) for x in ca for y in cb if x != y]
        if ln > 0:
            sl = sorted(((shared(land[x], land[y]), x, y) for x, y in pairs), reverse=True)
            sl = [t for t in sl if t[0] >= MIN_SHARED_M]
            if not sl:
                continue  # (no longer touching: the border was the part given away)
            remap[k] = len(new_graph)
            new_graph.append([sl[0][1], sl[0][2], round(sl[0][0], 1)])
            extra += [[x, y, round(s, 1)] for s, x, y in sl[1:]]
        else:
            x, y = min(pairs, key=lambda t: land[t[0]].distance(land[t[1]]))
            remap[k] = len(new_graph)
            new_graph.append([x, y, ln])
    # neighbors that touch only now (a part given to a neighbor brings its borders along)
    have = {(min(a, b), max(a, b)) for a, b, _ in new_graph + extra}
    lt = shapely.STRtree(np.array(land, dtype=object))
    for x in sorted(changed):
        for y in lt.query(land[x], predicate="intersects"):
            y = int(y)
            if y == x or (min(x, y), max(x, y)) in have:
                continue
            s = shared(land[x], land[y])
            if s >= MIN_SHARED_M:
                extra.append([min(x, y), max(x, y), round(s, 1)])
                have.add((min(x, y), max(x, y)))
    n_tile = sum(1 for k in range(n_drawn) if k in remap)
    first_link = n_tile
    # order: the drawn edges kept (their tile lines), the old links, then the extra land borders (lines as display
    # borders below)
    final = new_graph + extra
    p["n_tile_edges"] = n_tile
    # outer perimeter: recomputed for changed units (state edge and coast = boundary not shared with a neighbor)
    deg_len = np.zeros(N)
    for a, b, ln in final:
        if ln > 0:
            deg_len[a] += ln
            deg_len[b] += ln
    p["outer_len"] = list(p["outer_len"]) + [0.0] * (N - n)
    for x in changed:
        p["outer_len"][x] = round(max(0.0, float(shapely.length(shapely.boundary(land[x]))) - deg_len[x]), 1)
    (out / "graph.json").write_text(json.dumps(final))
    (out / "precincts.json").write_text(json.dumps(p))
    # index-based files
    wat = [remap[k] for k in json.loads((web / "water_edges.json").read_text()) if k in remap]
    (out / "water_edges.json").write_text(json.dumps(wat))
    for name in ("piece_land_edges.json",):
        if (web / name).exists():
            (out / name).write_text(json.dumps([remap[k] for k in json.loads((web / name).read_text()) if k in remap]))
    if (web / "piece_links.json").exists():
        pl = json.loads((web / "piece_links.json").read_text())
        (out / "piece_links.json").write_text(json.dumps({str(remap[int(k)]): v for k, v in pl.items() if int(k) in remap}))
    # plans: new units take their parent's district
    cols = np.array([parent_of[k] for k in range(n, N)], dtype=np.int64)
    en = json.loads((web / "enacted.json").read_text())
    for ch in en.values():
        d = np.asarray(ch["district"])
        ch["district"] = np.concatenate([d, d[cols]]).tolist()
        if ch.get("before"):  # (the map before a mid-decade redraw)
            d = np.asarray(ch["before"]["district"])
            ch["before"]["district"] = np.concatenate([d, d[cols]]).tolist()
        for o in ch.get("others") or []:  # (the decade's other maps)
            o["district"] = [*o["district"], *np.asarray(o["district"])[cols].tolist()]
    (out / "enacted.json").write_text(json.dumps(en))
    g = nx.Graph()
    g.add_nodes_from(range(N))
    g.add_edges_from((a, b) for a, b, _ in final)
    for f in web.glob("*.bin.gz"):
        arr = np.frombuffer(gzip.open(f).read(), dtype=np.uint8).reshape(-1, n)
        arr = np.concatenate([arr, arr[:, cols]], axis=1)
        with gzip.open(out / f.name, "wb", compresslevel=9) as fo:
            fo.write(arr.tobytes())
        if f.name.startswith("optimized_"):
            mf = web / f.name.replace(".bin.gz", ".json")
            meta = json.loads(mf.read_text())
            bad = 0
            for e, pl in zip(meta["plans"], arr):
                ok = all(nx.is_connected(g.subgraph(np.flatnonzero(pl == dd).tolist())) for dd in np.unique(pl))
                if not ok:
                    e["trial_invalid"] = True
                    bad += 1
            meta["n_precincts"] = N
            (out / mf.name).write_text(json.dumps(meta))
            print(f"[{code}] {f.name}: {len(arr)} maps, {bad} now with a district in pieces (flagged)", flush=True)
        else:
            sf = web / f.name.replace(".bin.gz", "_stats.json")
            if sf.exists():
                s = json.loads(sf.read_text())
                s["n_precincts"] = N
                (out / sf.name).write_text(json.dumps(s, separators=(",", ":")))
    # extra elections: per-precinct lists split the same way (by population share)
    shares = {k: (i, (next(pp for (pi, q, pp) in new_units if pi == i and q is land[k]) / max(1.0, float(tot_pop[i]))))
              for k, i in parent_of.items()}
    for f in web.glob("election*.json"):
        j = json.loads(f.read_text())
        if isinstance(j, dict):
            for key, v in j.items():
                if isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) for x in v[:50]):
                    v = list(v) + [0] * (N - n)
                    for k, (i, fr) in shares.items():
                        moved = int(round(v[i] * fr)) if isinstance(v[i], int) else v[i] * fr
                        v[k] = moved
                    for k, (i, fr) in shares.items():
                        v[i] = v[i] - v[k]
                    j[key] = v
        (out / f.name).write_text(json.dumps(j))
    # tiles: precincts (display shapes), edges (kept drawn edges re-numbered; extra borders and the old water borders
    # as display-only borders), outline
    to4326 = lambda gs: gpd.GeoSeries(gs, crs=crs).to_crs(4326).values  # noqa: E731
    with open(out / "tiles_precincts.geojsonl", "w") as fo:
        for k, gg in enumerate(to4326(disp)):
            if gg is not None and not gg.is_empty:
                fo.write(json.dumps({"type": "Feature", "properties": {"pid": k}, "geometry": mapping(gg)}) + "\n")
    lake = json.loads((web / "lake_borders.json").read_text())
    old_off = lake["offset"]
    off = len(final)
    pairs = []
    with open(out / "tiles_edges.geojsonl", "w") as fo:
        for line in open(build / "tiles_edges.geojsonl"):
            ft = json.loads(line)
            k = ft["properties"]["eid"]
            if k in remap and remap[k] < n_tile:
                ft["properties"]["eid"] = remap[k]
                fo.write(json.dumps(ft) + "\n")
        for line in open(build / "tiles_water_edges.geojsonl"):
            ft = json.loads(line)
            q = ft["properties"]["eid"] - old_off
            a, b = lake["pairs"][q]
            ft["properties"]["eid"] = off + len(pairs)
            pairs.append([a, b])
            fo.write(json.dumps(ft) + "\n")
        for a, b, ln in extra:
            seg = shapely.intersection(shapely.boundary(land[a]), shapely.boundary(land[b]))
            ft = {"type": "Feature", "properties": {"eid": off + len(pairs)}, "geometry": mapping(to4326([seg])[0])}
            pairs.append([a, b])
            fo.write(json.dumps(ft) + "\n")
    (out / "lake_borders.json").write_text(json.dumps({"offset": off, "pairs": pairs}))
    shutil.copy(build / "tiles_outline_display.geojsonl", out / "tiles_outline.geojsonl")
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    subprocess.run([tippecanoe, "-o", str(out / "precincts.pmtiles"), "--force", "-Z", "1", "-z", "12",
                    "--detect-shared-borders", "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction",
                    "-P", "--quiet", "-L", f"precincts:{out / 'tiles_precincts.geojsonl'}",
                    "-L", f"edges:{out / 'tiles_edges.geojsonl'}", "-L", f"outline:{out / 'tiles_outline.geojsonl'}"],
                   check=True)
    print(f"[{code}] {N - n} new units; graph {len(graph)} -> {len(final)} edges ({len(extra)} extra borders); "
          f"written to {out}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
