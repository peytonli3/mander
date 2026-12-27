"""Take units out of a built state, without rebuilding it -- only units with no population and no votes (e.g. the
"Voting Districts Not Defined" pieces of a parish that cover open water: Lake Pontchartrain), and only in a state with
no random or optimized maps yet (their plans are indexed by unit).

    MANDER_BUILD_OUT=data/trial .venv/bin/python pipeline/build/drop_units.py LA 2365 2802 2734 3227 [--dry-run]

The water they covered becomes open water (a gap between the units around it, like any open lake). Every file that
refers to units or edges is rewritten with the new numbering: precincts.json (per-unit arrays, estimated units, split
pieces, tile edge count; each neighbor's outer boundary grows by the border it shared with a dropped unit), graph.json,
enacted.json, links / water / piece files, lake_borders.json, the tile sources and precincts.pmtiles, centroids.json and
the zoomed-out shapes. A copy of the old files goes to <state>/_before_drop_units/.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import os
import shutil
import subprocess

import geopandas as gpd
import networkx as nx
import numpy as np
import shapely

from build_state import ROOT  # noqa: E402
from states import STATES  # noqa: E402

FILES = ["precincts.json", "graph.json", "enacted.json", "links.json", "water_edges.json", "piece_land_edges.json",
         "piece_links.json", "crossings.json", "lake_borders.json", "centroids.json", "tiles_precincts.geojsonl",
         "tiles_edges.geojsonl", "tiles_outline.geojsonl", "precincts.pmtiles"]


def main(code, drop, dry=False):
    st = STATES[code]
    out = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "web/public/data")).resolve() / code
    for f in out.glob("*.json"):
        if f.name.startswith(("ensemble_", "optimized_")):
            raise SystemExit(f"[{code}] has maps ({f.name}): unit numbers are fixed now; rebuild instead")
    P = json.loads((out / "precincts.json").read_text())
    n = P["n"]
    drop = sorted(set(drop))
    for i in drop:
        if P["pop"][i] or P["total"][i]:
            raise SystemExit(f"[{code}] unit {i} ({P['geoid'][i]}) has people or votes: not dropped")
    sp = P.get("split_pieces") or {}
    if sp and any(i >= sp["n_before"] for i in drop):
        raise SystemExit(f"[{code}] a split-off piece can't be dropped")
    keep = np.ones(n, bool)
    keep[drop] = False
    umap = -np.ones(n, dtype=np.int64)
    umap[keep] = np.arange(int(keep.sum()))
    edges = json.loads((out / "graph.json").read_text())
    emap = -np.ones(len(edges), dtype=np.int64)
    new_edges = []
    outer_add = np.zeros(n)
    for k, (a, b, ln) in enumerate(edges):
        if keep[a] and keep[b]:
            emap[k] = len(new_edges)
            new_edges.append([int(umap[a]), int(umap[b]), ln])
        elif keep[a] or keep[b]:
            outer_add[a if keep[a] else b] += ln  # (the border with the dropped unit now faces open water)
    # the graph must stay connected
    G = nx.Graph()
    G.add_nodes_from(range(int(keep.sum())))
    G.add_edges_from((a, b) for a, b, _ in new_edges)
    comps = nx.number_connected_components(G)
    print(f"[{code}] dropping {len(drop)} units ({', '.join(P['geoid'][i] for i in drop)}); "
          f"{len(edges) - len(new_edges)} edges go; graph after: {comps} connected part(s)")
    if comps != 1:
        raise SystemExit(f"[{code}] the graph would fall apart: nothing written")
    if dry:
        return
    bak = out / "_before_drop_units"
    bak.mkdir(exist_ok=True)
    for f in FILES:
        if (out / f).exists():
            shutil.copy2(out / f, bak / f)
    if (out / "coarse").exists():
        shutil.copytree(out / "coarse", bak / "coarse", dirs_exist_ok=True)

    # precincts.json
    n_tile = P["n_tile_edges"]
    for key, v in list(P.items()):
        if isinstance(v, list) and len(v) == n:
            P[key] = [x for x, kp in zip(v, keep) if kp]
    P["outer_len"] = [round(o + a, 1) for o, a, kp in zip(json.loads((bak / "precincts.json").read_text())["outer_len"],
                                                          outer_add, keep) if kp]
    P["n"] = int(keep.sum())
    P["estimated"] = [int(umap[i]) for i in P.get("estimated", []) if keep[i]]
    if sp:
        P["split_pieces"] = {"n_before": int(keep[:sp["n_before"]].sum()), "parent": [int(umap[x]) for x in sp["parent"]]}
    P["n_tile_edges"] = int((emap[:n_tile] >= 0).sum())
    (out / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    (out / "graph.json").write_text(json.dumps(new_edges))
    # enacted plans
    E = json.loads((out / "enacted.json").read_text())
    for ch in E.values():
        if isinstance(ch, dict) and isinstance(ch.get("district"), list) and len(ch["district"]) == n:
            ch["district"] = [x for x, kp in zip(ch["district"], keep) if kp]
            if ch.get("before"):  # (the map before a mid-decade redraw)
                ch["before"]["district"] = [x for x, kp in zip(ch["before"]["district"], keep) if kp]
            for o in ch.get("others") or []:  # (the decade's other maps)
                o["district"] = [x for x, kp in zip(o["district"], keep) if kp]
    (out / "enacted.json").write_text(json.dumps(E))
    # edge-indexed files
    def rekey(d):
        return {str(int(emap[int(k)])): v for k, v in d.items() if emap[int(k)] >= 0}
    for f in ("links.json", "piece_links.json"):
        if (out / f).exists():
            (out / f).write_text(json.dumps(rekey(json.loads((out / f).read_text())), separators=(",", ":")))
    for f in ("water_edges.json", "piece_land_edges.json"):
        if (out / f).exists():
            (out / f).write_text(json.dumps([int(emap[k]) for k in json.loads((out / f).read_text()) if emap[k] >= 0]))
    if (out / "crossings.json").exists():
        cr = json.loads((out / "crossings.json").read_text())
        (out / "crossings.json").write_text(json.dumps([[int(emap[a]), int(emap[b])] for a, b in cr
                                                        if emap[a] >= 0 and emap[b] >= 0]))
    # display-only lake borders: numbered after the edges (tile edge ids offset + k)
    L = json.loads((out / "lake_borders.json").read_text())
    old_off = L["offset"]
    kmap, pairs = {}, []
    for k, (a, b) in enumerate(L["pairs"]):
        if keep[a] and keep[b]:
            kmap[k] = len(pairs)
            pairs.append([int(umap[a]), int(umap[b])])
    new_off = int((emap[:old_off] >= 0).sum())
    (out / "lake_borders.json").write_text(json.dumps({"offset": new_off, "pairs": pairs}))
    # tile sources
    lines = []
    for line in open(out / "tiles_edges.geojsonl"):
        ft = json.loads(line)
        e = ft["properties"]["eid"]
        if e < n_tile:
            ne = int(emap[e])
        else:
            k = e - old_off
            ne = new_off + kmap[k] if k in kmap else -1
        if ne >= 0:
            ft["properties"]["eid"] = ne
            lines.append(json.dumps(ft))
    (out / "tiles_edges.geojsonl").write_text("\n".join(lines) + "\n")
    lines, kept_geoms = [], []
    for line in open(out / "tiles_precincts.geojsonl"):
        ft = json.loads(line)
        p = ft["properties"]["pid"]
        if keep[p]:
            ft["properties"]["pid"] = int(umap[p])
            lines.append(json.dumps(ft))
            kept_geoms.append(shapely.geometry.shape(ft["geometry"]))
    (out / "tiles_precincts.geojsonl").write_text("\n".join(lines) + "\n")
    # the state's outline: every ring of the units' union (the build's own rule), now with the open water inside it
    g = gpd.GeoSeries(kept_geoms, crs=4326).to_crs(st["crs"]).values
    outline = shapely.MultiLineString([r for p in shapely.get_parts(shapely.buffer(shapely.union_all(
        shapely.buffer(g, 1.0, quad_segs=2)), -1.0, quad_segs=2)) for r in [p.exterior, *p.interiors]])
    o4326 = gpd.GeoSeries([outline], crs=st["crs"]).to_crs(4326).values[0]
    (out / "tiles_outline.geojsonl").write_text(json.dumps(
        {"type": "Feature", "properties": {"part": 0}, "geometry": shapely.geometry.mapping(o4326)}) + "\n")
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    subprocess.run([tippecanoe, "-o", str(out / "precincts.pmtiles"), "--force", "-Z", "1", "-z", "12",
                    "--detect-shared-borders", "--no-feature-limit", "--no-tile-size-limit", "--no-tiny-polygon-reduction",
                    "-P", "--quiet"] + [a for name in ("precincts", "edges", "outline")
                                        for a in ("-L", f"{name}:{out / f'tiles_{name}.geojsonl'}")], check=True)
    # centroids and zoomed-out shapes, remade
    env = {**os.environ, "COARSE_FORCE": "1"}
    subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).parent / "centroids.py"), str(out)], check=True, env=env)
    (out / "coarse" / "units.wkb").unlink(missing_ok=True)
    subprocess.run([sys.executable, "-W", "ignore", str(Path(__file__).parent / "coarse_shapes.py"), str(out)],
                   check=True, env=env)
    print(f"[{code}] done: {P['n']} units, {len(new_edges)} edges (old files in {bak})")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0], [int(x) for x in args[1:]], dry="--dry-run" in sys.argv)
