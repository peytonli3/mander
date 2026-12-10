"""Download the Census files the remaining states need (blocks, county list), one at a time and slowly, ahead of
their builds -- so the long pauses between Census requests overlap with building other states.

    .venv/bin/python pipeline/prefetch.py [pause_s] STATE ...

Uses build_state.fetch (one download at a time across processes, stops for good if the site rejects us).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_state import ROOT, fetch  # noqa: E402
from states import STATES  # noqa: E402

pause = float(sys.argv[1])
for code in sys.argv[2:]:
    raw = ROOT / "data/raw" / code
    for key, name in (("blocks", "blocks.zip"), ("counties", "counties.txt")):
        dest = raw / name
        if dest.exists():
            continue
        url = STATES[code]["sources"][key]
        print(f"[{code}] {key}: {url}", flush=True)
        fetch(url, dest)
        time.sleep(pause)
print("prefetch done", flush=True)
