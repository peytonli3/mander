"""Links wrongly barred, given back (2026-12-27: enacted districts shown in pieces whose parts share a real border).

    .venv/bin/python pipeline/build/restore_links.py [--pairs pairs.json] ST [...]

1. The 2026-12-19 fix for corner contacts barred every border whose stored length was the 0.1 m placeholder; many of these are
   really longer than MIN_SHARED. Measured on the final shapes, those leave piece_land_edges.json and get their length.
2. --pairs {"ST": [[geoid, geoid], ...]}: borders with a line but no link, because a precinct they were cut from had a separate
   piece there; added at the end of graph.json (no index changes), if they measure MIN_SHARED and pass the state's corner rule.
outer_len loses what the border gains, so a district's outline measures the same. Shapes in data/build/<ST>.
"""
import argparse
import json
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)

import geopandas as gpd  # noqa: E402
import shapely  # noqa: E402

from build_state import MIN_SHARED  # noqa: E402
from finish_state import ROOT, border_len  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

PLACEHOLDER = 0.1  # m (finish_state.py's length for a border it could not measure)


def main(st, pairs):
    d, conf = WEB_ROOT / st, STATES[st]
    P, G = (json.loads((d / f).read_text()) for f in ("precincts.json", "graph.json"))
    f = d / "piece_land_edges.json"
    barred = json.loads(f.read_text()) if f.exists() else []
    todo = [k for k in barred if 0 < G[k][2] <= PLACEHOLDER]
    if not todo and not pairs:
        return
    g = gpd.read_file(ROOT / "data/build" / st / "tiles_precincts.geojsonl").set_index("pid").sort_index()
    if list(g.index) != list(range(P["n"])):
        raise SystemExit(f"[{st}] shapes and units don't match: nothing written")
    g = g.to_crs(conf["crs"]).geometry.to_numpy()
    cf, cmax = conf.get("corner_fraction", 0.0), conf.get("corner_max_m", 200.0)

    def real(a, b):
        ln = float(border_len(g[a], g[b]))
        return round(ln, 1) if ln >= MIN_SHARED and not (cf and ln < min(cf * min(shapely.length(g[a]), shapely.length(g[b])), cmax)) else 0.0

    def gain(a, b, more):
        for x in (a, b):
            P["outer_len"][x] = round(max(0.0, P["outer_len"][x] - more), 1)
    freed = set()
    for k in todo:
        a, b, was = G[k]
        if ln := real(a, b):
            G[k] = [a, b, ln]
            gain(a, b, ln - was)
            freed.add(k)
    have, at, added = {(min(a, b), max(a, b)) for a, b, _ in G}, {x: i for i, x in enumerate(P["geoid"])}, 0
    for x, y in pairs:
        a, b = sorted((at[x], at[y]))
        if (a, b) not in have and (ln := real(a, b)):
            G.append([a, b, ln])
            gain(a, b, ln)
            have.add((a, b))
            added += 1
    f.write_text(json.dumps([k for k in barred if k not in freed], separators=(",", ":")))
    (d / "graph.json").write_text(json.dumps(G))
    (d / "precincts.json").write_text(json.dumps(P, separators=(",", ":")))
    print(f"[{st}] {len(freed)} of {len(todo)} barred borders given back, {added} of {len(pairs)} pairs linked", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pairs")
    ap.add_argument("states", nargs="+")
    a = ap.parse_args()
    listed = json.loads(Path(a.pairs).read_text()) if a.pairs else {}
    for s in a.states:
        main(s, listed.get(s, []))
