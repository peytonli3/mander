"""The state table on the site's Sources page: web/public/data/US/sources.json, from each live state's enacted.json.
Run it again after a state or an enacted plan is added or changed.

    .venv/bin/python pipeline/site/site_sources.py
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json
import re

import limits  # noqa: E402,F401  (memory cap)

WEB = Path(__file__).resolve().parents[2] / "web/public/data"


def main():
    out = []
    for f in sorted(WEB.glob("??/enacted.json")):
        if f.parent.name == "US":
            continue
        name = json.loads((f.parent / "precincts.json").read_text())["name"]
        plans = []
        for key, c in json.loads(f.read_text()).items():
            if not isinstance(c, dict) or not c.get("plan"):
                continue
            for e, old in ((c, ""), (c.get("before"), ", before the redraw"), *((o, f", {o['note']}") for o in c.get("others") or [])):
                if not e:
                    continue
                src = re.sub(r" \((NationalCD119|plans as submitted|as submitted|blocks by|district shapes)[^()]*(\([^()]*\)[^()]*)*\)", "", e.get("source") or "")
                plan = re.sub(r"^congressional plan in force", "Congressional plan in force", e["plan"])
                plans.append({"chamber": c.get("label") or key, "plan": plan + old, "source": src})
        if plans:
            out.append({"state": name, "plans": plans})
    out.sort(key=lambda s: s["state"])
    (WEB / "US/sources.json").write_text(json.dumps(out, indent=1))
    print(f"wrote US/sources.json: {len(out)} states, {sum(len(s['plans']) for s in out)} plans")


if __name__ == "__main__":
    main()
