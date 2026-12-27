"""BDistricting's 2020 compact plan for a chamber, snapped to the map's precincts (a starting point for compact maps).

    .venv/bin/python pipeline/optimize/bdistricting.py MI congress

Downloads https://bdistricting.com/2020/<ST>_<Chamber>/solution.zip (Brian Olson, CC BY-SA 3.0; a CSV of Census
block, district from 0) to data/raw/<ST>/bdistricting_<chamber>.zip, gives each precinct the district holding most
of its residents, and writes data/build/<ST>/bdistricting_<chamber>.npy (districts 1..k), which voronoi.py polishes
and pools with credit.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import io
import subprocess
import zipfile

import numpy as np
import pandas as pd

from elections import block_units  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
from paths import ARCHIVE_ROOT, BUILD_ROOT, SUBMISSIONS_ROOT, WEB_ROOT  # noqa: E402,F401  (live or trial)
NAMES = {"congress": "Congress", "senate": "Senate", "house": "House", "assembly": "Assembly"}


def main(code, chamber):
    seats = STATES[code]["chambers"][chamber]["seats"]
    zf = ROOT / "data/raw" / code / f"bdistricting_{chamber}.zip"
    if not zf.exists():
        url = f"https://bdistricting.com/2020/{code}_{NAMES.get(chamber, chamber.title())}/solution.zip"
        subprocess.run(["curl", "-sfL", "-o", str(zf), url], check=True)
    with zipfile.ZipFile(zf) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        df = pd.read_csv(io.BytesIO(z.read(name)), header=None, names=["GEOID20", "district"], dtype={"GEOID20": str})
    if df.district.nunique() != seats:
        raise SystemExit(f"{name}: {df.district.nunique()} districts, expected {seats}")
    b = block_units(code)[["GEOID20", "pop", "pid"]]
    j = b.merge(df, on="GEOID20", how="left")
    miss = j.district.isna()
    j = j[~miss]
    import json
    n = json.loads((WEB_ROOT / code / "precincts.json").read_text())["n"]
    votes = np.zeros((n, seats))
    np.add.at(votes, (j.pid.values.astype(int), j.district.values.astype(int)), j["pop"].values + 1e-6)
    plan = votes.argmax(axis=1) + 1
    empty = votes.sum(axis=1) == 0  # no block matched (rare): a neighbor's district
    if empty.any():
        edges = json.loads((WEB_ROOT / code / "graph.json").read_text())
        plan[empty] = 0
        for _ in range(50):
            todo = plan == 0
            if not todo.any():
                break
            for u, v, _ln in edges:
                if plan[u] == 0 and plan[v]:
                    plan[u] = plan[v]
                elif plan[v] == 0 and plan[u]:
                    plan[v] = plan[u]
    out = BUILD_ROOT / code / f"bdistricting_{chamber}.npy"
    np.save(out, plan.astype(np.int64))
    print(f"[{code} {chamber}] BDistricting plan: {len(df):,} blocks ({int(miss.sum())} not matched), {n} precincts "
          f"({int(empty.sum())} without a block) -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in STATES:
        raise SystemExit("usage: bdistricting.py <STATE> <chamber>")
    main(sys.argv[1], sys.argv[2])
