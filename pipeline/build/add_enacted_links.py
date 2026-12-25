"""Water links an enacted map needs: joins the separate parts of the given enacted districts by their shortest crossings.

    MANDER_TRIAL=1 .venv/bin/python pipeline/build/add_enacted_links.py AK house 5 37

(user, 2026-12-24: Alaska House districts 5 and 37 are coastal communities joined over water wider than the 20 km rule.) Each is an
"enacted" link, as the build's own: an edge at the end of graph.json, its line in links.json. Run again after a rebuild.
--min-share=0.01: only parts holding at least that share of the district's people (smaller ones are left to the start repair).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json

import geopandas as gpd
import networkx as nx
import numpy as np
import shapely

from ensemble import load_graph  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402


def main(code, chamber, districts, min_share=0.0):
    d = WEB_ROOT / code
    p, g = load_graph(d)
    a = np.array(json.loads((d / "enacted.json").read_text())[chamber]["district"])
    pop = np.array(p["pop"], float)
    edges, links = (json.loads((d / f).read_text()) for f in ("graph.json", "links.json"))
    geo = gpd.read_file(d / "tiles_precincts.geojsonl").set_index("pid").sort_index().to_crs(STATES[code]["crs"]).geometry.to_numpy()
    for x in districts:
        parts = [sorted(c) for c in nx.connected_components(g.subgraph(np.flatnonzero(a == x).tolist()))]
        parts = [c for c in parts if pop[c].sum() >= min_share * pop[a == x].sum()]
        T = nx.Graph()
        for i in range(len(parts)):
            for j in range(i):
                D = shapely.distance(geo[parts[i]][:, None], geo[parts[j]][None, :])
                m, n = np.unravel_index(D.argmin(), D.shape)
                T.add_edge(i, j, weight=D[m, n], units=(parts[i][m], parts[j][n]))
        for _, _, w in nx.minimum_spanning_tree(T).edges(data=True):
            u, v = sorted(map(int, w["units"]))
            seg = gpd.GeoSeries([shapely.shortest_line(geo[u], geo[v])], crs=STATES[code]["crs"]).to_crs(4326).iloc[0]
            edges.append([u, v, 0.0])
            links[str(len(edges) - 1)] = {"seg": [[round(s, 5), round(t, 5)] for s, t in seg.coords], "over": [], "kind": "enacted"}
            print(f"[{code}] {chamber} {x}: {p['geoid'][u]} -- {p['geoid'][v]} ({w['weight'] / 1000:.1f} km)", flush=True)
    (d / "graph.json").write_text(json.dumps(edges))
    (d / "links.json").write_text(json.dumps(links, separators=(",", ":")))


if __name__ == "__main__":
    share = next((float(x.split("=")[1]) for x in sys.argv if x.startswith("--min-share=")), 0.0)
    main(sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3:] if not x.startswith("--")], share)
