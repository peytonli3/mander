"""Units with no residents and no votes left (fix_overlaps.py: precincts covered by others) join the district of their one
remaining neighbor in every map of a chamber's optimized file, so no district is in pieces because of one (2026-12-19).

    MANDER_TRIAL=1 .venv/bin/python pipeline/archive/settle_specks.py CA congress
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json
from collections import defaultdict

import numpy as np

from paths import WEB_ROOT  # noqa: E402

st, ch = sys.argv[1], sys.argv[2]
d = WEB_ROOT / st
P = json.loads((d / "precincts.json").read_text())
E = json.loads((d / "graph.json").read_text())
pf = d / "piece_land_edges.json"
blocked = set(json.loads(pf.read_text())) if pf.exists() else set()
nb = defaultdict(list)
for k, (u, v, _) in enumerate(E):
    if k not in blocked:
        nb[u].append(v)
        nb[v].append(u)
specks = [u for u in range(P["n"]) if P["pop"][u] == 0 and P["total"][u] == 0 and len(nb[u]) == 1]
m = json.loads((d / f"optimized_{ch}.json").read_text())
with gzip.open(d / f"optimized_{ch}.bin.gz") as f:
    B = np.frombuffer(f.read(), np.uint8).reshape(len(m["plans"]), P["n"]).copy()
moved = 0
for u in specks:
    w = nb[u][0]
    diff = B[:, u] != B[:, w]
    moved += int(diff.sum())
    B[diff, u] = B[diff, w]
with gzip.open(d / f"optimized_{ch}.bin.gz", "wb") as f:
    f.write(B.tobytes())
print(f"[{st} {ch}] {len(specks)} specks; {moved} assignments moved to the neighbor's district")
