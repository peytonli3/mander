"""Drop the random maps that rely on a link no district may rely on (piece_land_edges.json: corners and overlapping
precincts, 2026-12-19), so the top-up (topup_random.py) can replace them with maps drawn on the corrected links.

    MANDER_TRIAL=1 .venv/bin/python pipeline/archive/drop_broken_random.py CA congress
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import json

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from paths import WEB_ROOT  # noqa: E402

code, chamber = sys.argv[1], sys.argv[2]
web = WEB_ROOT / code
sp, bp = web / f"ensemble_{chamber}_stats.json", web / f"ensemble_{chamber}.bin.gz"
s = json.loads(sp.read_text())
plans = np.frombuffer(gzip.open(bp).read(), dtype=s["dtype"]).reshape(s["n_plans"], s["n_precincts"])
E = np.array([e[:2] for e in json.loads((web / "graph.json").read_text())])
pf = web / "piece_land_edges.json"
blocked = set(json.loads(pf.read_text())) if pf.exists() else set()
ok = np.array([k not in blocked for k in range(len(E))])
n = s["n_precincts"]
keep = []
for i, a in enumerate(plans):
    q = (a[E[:, 0]] == a[E[:, 1]]) & ok
    keep.append(connected_components(coo_matrix((np.ones(q.sum()), (E[q, 0], E[q, 1])), shape=(n, n)))[0] == int(a.max()))
keep = np.array(keep)
if keep.all():
    sys.exit(print(f"[{code} {chamber}] no random map relies on a blocked link"))
bk = Path("data/backup/before-drop") / code
bk.mkdir(parents=True, exist_ok=True)
for f in (sp, bp):
    if not (bk / f.name).exists():
        (bk / f.name).write_bytes(f.read_bytes())
s["chain"] = [c for c, k in zip(s["chain"], keep) if k]
s["n_plans"] = int(keep.sum())
with gzip.open(bp, "wb") as f:
    f.write(plans[keep].tobytes())
sp.write_text(json.dumps(s))
import ensemble as en  # noqa: E402
en.restats(code, chamber, web)  # (the per-map statistics match the maps kept, also if the top-up fails)
print(f"[{code} {chamber}] dropped {int((~keep).sum())} of {len(keep)} random maps; {int(keep.sum())} kept")
