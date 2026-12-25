"""Download each state's RDH "<State> 2024 General Election Results Disaggregated to the 2020 Block" (CSV when RDH has
one) into data/raw/<ST>/rdh/ (user: RDH 2024 vote switch, designed 2026-12-10, started 2026-12-14). A state with no
such dataset, or a refused file, is skipped and reported; that state keeps its current votes."""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import sys
import rdh
R = Path(__file__).resolve().parents[2]
codes = sys.argv[1:] or sorted(p.name for p in (R / "web/public/data").iterdir() if (p / "precincts.json").exists())
for code in codes:
    try:
        rows, _ = rdh.list_(code, "2024 General Election Results Disaggregated")
    except (SystemExit, OSError) as e:  # (OSError: network down -- reported, rerun later)
        print(f"{code} LIST FAILED {e}", flush=True); continue
    hits = [r for r in rows if "2024 General Election Results Disaggregated to the 2020 Block" in r.get("Title", "")
            and "_2024_gen_2020_blocks" in r.get("URL", "")]
    hits.sort(key=lambda r: r.get("Format") != "CSV")
    if not hits:
        print(f"{code} NONE: {[r.get('Title') for r in rows][:5]}", flush=True); continue
    url = hits[0]["URL"]
    fname = url.split("?")[0].split("%2F")[-1]
    dest = R / "data/raw" / code / "rdh" / fname
    if dest.exists() and dest.stat().st_size > 0:
        print(f"{code} have {fname}", flush=True); continue
    try:
        rdh.get(url, dest)
        print(f"{code} ok {hits[0]['Format']} -> {fname}", flush=True)
    except (SystemExit, OSError) as e:
        print(f"{code} GET FAILED {e}", flush=True)
