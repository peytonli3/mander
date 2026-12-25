"""Whether every optimized setting kept its seats after a state's precincts were split. Compactness levels are matched by their order
(the limits move in the fourth decimal). Rows without seats past a line ("wins") are compared on what they have: seats won today."""
import json, sys
from pathlib import Path
a, b = map(Path, sys.argv[1:3])
KEY = ("kind", "target", "margin", "county", "alt")
lost, n = [], 0


def table(f):
    g = {}
    for p in json.loads(f.read_text())["plans"]:
        if p.get("rank"):  # (alternates)
            continue
        g.setdefault(tuple(str(p.get(q)) for q in KEY), []).append(p)
    return {(*k, i): p for k, ps in g.items() for i, p in enumerate(sorted(ps, key=lambda p: p.get("pp_floor") or 0))}


for f in sorted(a.glob("optimized_*.json")):
    x, y = table(f), table(b / f.name)
    for k, p in x.items():
        n += 1
        q, col = y.get(k), "wins" if "wins" in p else "dem_seats"
        if q is None or (abs(q[col] - p[col]) > 0.02 if col == "dem_seats" else q[col] < p[col] - 0.02):
            lost.append((f.stem, k, p[col], q and q[col]))
for l in lost[:20]:
    print("  changed:", *l)
print(f"{n} settings compared, {len(lost)} different")
sys.exit(1 if lost else 0)
