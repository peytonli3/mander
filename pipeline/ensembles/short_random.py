"""Chambers with fewer random maps than states.py asks for, fewest districts first: "<state> <chamber>" per line."""
import json
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402
out = []
for f in WEB_ROOT.glob("[A-Z][A-Z]/ensemble_*_stats.json"):
    st, c = f.parent.name, f.name[9:-11]
    s = json.loads(f.read_text())
    if c in STATES[st]["chambers"] and s["n_plans"] < STATES[st]["ensemble"]["n_plans"]:
        out.append((s["seats"], st, c, s["n_plans"])); print(st, c, s["n_plans"], file=sys.stderr)
print("\n".join(f"{x[1]} {x[2]}" for x in sorted(out)))
