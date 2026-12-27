"""Each 2020 Census block's population, for importing block assignment files on the site (user, 2026-12-26).

blockpop.bin.gz: one little-endian uint16 per line of blocks.csv.gz, in its order.
Usage: python pipeline/build/block_pops.py [ST ...]   (default: every state with blocks.csv.gz)
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pyogrio

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "web/public/data"

for out in sorted(p.parent for p in DATA.glob("??/blocks.csv.gz")):
    st = out.name
    if sys.argv[1:] and st not in sys.argv[1:]:
        continue
    with gzip.open(out / "blocks.csv.gz", "rt") as f:
        next(f)
        rows = [line.rstrip("\n").split(",") for line in f]
    raw = pyogrio.read_dataframe(ROOT / "data/raw" / st / "blocks.zip", columns=["GEOID20", "POP20"], read_geometry=False)
    pop_of = dict(zip(raw.GEOID20.astype(str), raw.POP20.astype(int)))
    pop = np.array([pop_of[g] for g, _ in rows])
    assert pop.max() < 65536, st
    (out / "blockpop.bin.gz").write_bytes(gzip.compress(pop.astype("<u2").tobytes(), 9, mtime=0))
    total = sum(json.loads((out / "precincts.json").read_text())["pop"])
    print(f"[{st}] {len(rows)} blocks, {pop.sum()} people (precincts: {total}), "
          f"{(out / 'blockpop.bin.gz').stat().st_size / 1e3:.0f} KB", flush=True)
