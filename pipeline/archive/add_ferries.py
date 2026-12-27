"""Add the ferries approved by hand (states.py "ferries_added": route segment ids from ferry_candidates.json) to a
state that is already built, without rebuilding it.

    .venv/bin/python pipeline/archive/add_ferries.py NY          # writes into web/public/data/NY (or MANDER_BUILD_OUT/NY)

Each approved route's stretches over open water join the units at their two ends (build_state.ferry_stretches, the
same as the build), as "ferry_added" links: an edge appended to graph.json and its line in links.json. Stretches
with an uninhabited end are skipped, and pairs already connected are left alone. The next full build adds the same
ferries itself, so the two stay in step.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import os

import geopandas as gpd
import numpy as np
import shapely

from build_state import ROOT, ferry_routes, ferry_stretches  # noqa: E402
from states import STATES  # noqa: E402


def main(code):
    st = STATES[code]
    ids = [int(x) for x in st.get("ferries_added", [])]
    out = Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "web/public/data")).resolve() / code
    if not ids:
        raise SystemExit(f"[{code}] no ferries_added in states.py")
    P = json.loads((out / "precincts.json").read_text())
    edges = json.loads((out / "graph.json").read_text())
    links = json.loads((out / "links.json").read_text())
    t = gpd.read_file(out / "tiles_precincts.geojsonl").set_index("pid").sort_index().to_crs(st["crs"])
    geoms = t.geometry.values
    pop = np.asarray(P["pop"])
    tree = shapely.STRtree(geoms)
    have = {(min(a, b), max(a, b)) for a, b, _ in edges}
    # start over: drop the ferries this script added before (always at the end of the edge list), so a route taken
    # off the list goes too
    while edges and links.get(str(len(edges) - 1), {}).get("kind") == "ferry_added":
        links.pop(str(len(edges) - 1))
        edges.pop()
    _, r = ferry_routes(ROOT / "data/raw/US/ferry_routes.geojson", st["crs"],
                        shapely.bounds(shapely.union_all(shapely.envelope(geoms))))
    have = {(min(a, b), max(a, b)) for a, b, _ in edges}
    r = r[r.segment_id.astype(int).isin(ids)]
    added = 0
    for row in r.itertuples():
        for p, q, piece in ferry_stretches(row.geometry, geoms, tree):
            k = (min(p, q), max(p, q))
            if not (pop[p] and pop[q]) or k in have:
                continue
            edges.append([k[0], k[1], 0.0])
            have.add(k)
            seg = gpd.GeoSeries([piece], crs=st["crs"]).to_crs(4326).iloc[0]
            links[str(len(edges) - 1)] = {"seg": [[round(x, 5), round(y, 5)] for x, y in seg.coords], "over": [],
                                          "kind": "ferry_added"}
            added += 1
            print(f"[{code}] ferry {int(row.segment_id)} {row.segment_name if isinstance(row.segment_name, str) else ''}: "
                  f"{P['geoid'][k[0]]} -- {P['geoid'][k[1]]} ({piece.length / 1000:.1f} km)")
    (out / "graph.json").write_text(json.dumps(edges))
    (out / "links.json").write_text(json.dumps(links, separators=(",", ":")))
    # (lake_borders.json is left alone: its offset is where the display-only borders start in the tiles' numbering,
    # which links appended to the graph don't change)
    found = set(r.segment_id.astype(int))
    missing = [i for i in ids if i not in found]
    print(f"[{code}] {added} ferry connections added" + (f"; route ids not found among the area's commuter, "
                                                        f"lifeline or road-connection ferries: {missing}" if missing else ""))


if __name__ == "__main__":
    for c in sys.argv[1:]:
        main(c)
