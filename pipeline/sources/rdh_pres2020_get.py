"""Download each state's RDH "<State> 2020 General Election Results Disaggregated to the 2020 Block" (VEST-based) into
data/raw/<ST>/rdh/ (user: RDH for every state's 2020 results, 2026-12-10). A state with no such dataset, or a refused
file, is skipped and reported."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json, sys
import rdh
R = Path(__file__).resolve().parents[2]
codes = sys.argv[1:] or sorted(p.name for p in (R / "web/public/data").iterdir() if (p / "precincts.json").exists())
for code in codes:
    name = json.loads((R / "web/public/data" / code / "precincts.json").read_text())["name"]
    try:
        rows, _ = rdh.list_(code, "2020 General Election Results Disaggregated")
    except SystemExit as e:
        print(f"{code} LIST FAILED {e}"); continue
    hits = [r for r in rows if "2020 General Election Results Disaggregated to the 2020 Block" in r.get("Title", "")
            and "_2020_gen_2020_blocks" in r.get("URL", "")]
    hits.sort(key=lambda r: r.get("Format") != "CSV")  # (a CSV if RDH has one: no shapes, smaller)
    if not hits:
        print(f"{code} NONE: {[r.get('Title') for r in rows][:5]}"); continue
    url = hits[0]["URL"]
    fname = url.split("?")[0].split("%2F")[-1]
    dest = R / "data/raw" / code / "rdh" / fname
    if dest.exists() and dest.stat().st_size > 0:
        print(f"{code} have {fname}"); continue
    try:
        rdh.get(url, dest)
        print(f"{code} ok {hits[0]['Title']} -> {fname}")
    except SystemExit as e:
        print(f"{code} GET FAILED {e}")
