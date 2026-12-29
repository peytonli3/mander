"""Who won each U.S. House district in November 2026 (user, 2026-12-29), for the current maps' tooltips: web/src/map/house2026.json,
{state: [[name, party], ...] by district}. From Call the Map's races.csv (CC BY 4.0; data/raw/US/callthemap2026/, some rows civicAPI's or Wikipedia's).

    .venv/bin/python pipeline/site/house_winners.py
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "web/src/map/house2026.json"
# names as the offices print them, where the rules below don't give the usual one
NAMES = {"HENRY “HANK” JOHNSON JR.": "Hank Johnson", "JOHN “JOHNNY O” OLSZEWSKI, JR.": "Johnny Olszewski", "JAMES E JIM CLYBURN": "Jim Clyburn",
         "DONALD S. BEYER, JR.": "Don Beyer", "TROY A. CARTER, SR.": "Troy Carter", "GABRIEL AMO": "Gabe Amo", "JOSEPH MORELLE": "Joe Morelle",
         "JAMES P. MCGOVERN": "Jim McGovern", "CHRISTIAN DASHAUN MENEFEE": "Christian Menefee"}


def clean(s):
    if s.upper() in NAMES:
        return NAMES[s.upper()]
    s = re.sub(r"^\S+(?: [A-Z]\.?)? “([^”]+)” ", r"\1 ", s)  # (a nickname in quotes is the name used)
    return re.sub(r"(?<=\w) [A-Z]\.?(?= )", "", s)  # (middle initials)


def main():
    r = pd.read_csv(ROOT / "data/raw/US/callthemap2026/races.csv")
    h = r[r.office == "House"]
    out, far = {}, []
    for st, g in h[h.outcome == "won"].groupby("state"):
        w = {(1 if x.race_id.endswith("-AL") else int(x.race_id[3:])): [clean(x.candidate), x.party] for x in g.itertuples()}
        assert sorted(w) == list(range(1, len(w) + 1)), st
        out[st] = [w[d] for d in sorted(w)]
        # the numbers must be those of the map on the site: 2026 shares follow the districts' 2024 ones
        e = json.loads((ROOT / f"web/public/data/{st}/enacted.json").read_text()).get("congress") if (ROOT / f"web/public/data/{st}/enacted.json").exists() else None
        if not e or not e.get("district"):
            continue
        assert e["seats"] == len(w), st
        p = json.loads((ROOT / f"web/public/data/{st}/precincts.json").read_text())
        a = np.array(e["district"])
        dem, rep = (np.bincount(a, p[k], e["seats"] + 1)[1:] for k in ("dem", "rep"))
        diff = {}
        for d in range(1, e["seats"] + 1):
            v = h[(h.state == st) & (h.race_id == f"{st}-{d:02d}")].groupby("party").votes.sum()
            if v.get("D", 0) > 0 and v.get("R", 0) > 0:
                diff[d] = v["D"] / (v["D"] + v["R"]) - dem[d - 1] / (dem[d - 1] + rep[d - 1])
        m = np.median(list(diff.values())) if diff else 0
        far += [(st, d, round(100 * float(x - m), 1)) for d, x in diff.items() if abs(x - m) > 0.08]
    assert sum(map(len, out.values())) == 435
    OUT.write_text("{\n" + ",\n".join(f'  "{s}": {json.dumps(v, ensure_ascii=False)}' for s, v in sorted(out.items())) + "\n}\n")
    print("435 winners;", {p: sum(x[1] == p for v in out.values() for x in v) for p in "DRI"})
    print("districts over 8 points off their state's 2024-26 shift:", far)


if __name__ == "__main__":
    main()
