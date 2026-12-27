"""Age, urban/rural, education and income per precinct, for display only -- never used by the optimizer (user,
2026-12-21: map views like the exit polls' breakdowns).

    .venv/bin/python pipeline/sources/census_extra.py GA        # needs data/raw/GA/dhc_blocks.csv.gz (pipeline/sources/dhc_extract.py)
                                                        # and data/raw/_acs2023/acsdt5y2023-b15003.dat, -b19001.dat

Writes <data root>/<STATE>/census_extra.json, per precinct (precincts.json order):
    pop, upop, aland          2020 Census population, of it in urban blocks (Census 2020 urban areas), land area (m2)
    adults, a18_29, a30_44, a45_64, a65    adults (18+) and by age (2020 Census DHC, table P12)
    age_sum                   the sum of adults' ages (bin middles, 85+ as 90): age_sum / adults = average adult age
    ed25, bach                adults 25+ and those with a bachelor's degree or more (ACS 2019-2023, table B15003)
    ed_nohs, ed_hs, ed_some, ed_ba, ed_grad   adults 25+ by schooling (user, 2026-12-22: the hover's breakdown): no high
                              school diploma (B15003 cells 2-16), high school or GED (17-18), some college or an
                              associate's degree (19-21), bachelor's (22), graduate or professional degree (23-25)
    hh, inc                   households, and households in each of the 16 income brackets (ACS 2019-2023, B19001)
The Census counts are exact, by block. The ACS values are estimates for block groups (~1,500 people), shared out to
their blocks by adults (DHC) and rounded to 0.1; small precincts are noisy. Blocks go to precincts as the race data
does (elections.block_units). Connecticut: the ACS uses the 2022 planning-region county codes, so its block groups are
matched by tract + block group number (unique statewide except empty water tracts 9900/9901).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json

import numpy as np
import pandas as pd

from elections import block_units  # noqa: E402
from paths import WEB_ROOT  # noqa: E402
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ACS = ROOT / "data/raw/_acs2023"
INCOME_BRACKETS = [0, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 75, 100, 125, 150, 200]  # $1,000s, lower edges


def acs_table(table, fips, cells):
    """{block group key: [estimates of the given cells]} for one state's block groups."""
    out = {}
    with open(ACS / f"acsdt5y2023-{table}.dat") as f:
        head = f.readline().rstrip("\n").split("|")
        idx = [head.index(f"{table.upper()}_E{c:03d}") for c in cells]
        pre = "1500000US" + fips
        for line in f:
            if not line.startswith(pre):
                continue
            r = line.rstrip("\n").split("|")
            out[r[0][9:]] = [float(r[i]) if r[i] not in ("", "null") else 0.0 for i in idx]
    return out


def bg_key(geoid, ct):
    """Block group key of a block or block group GEOID (Connecticut: tract + group only)."""
    return geoid[5:12] if ct else geoid[:12]


def main():
    code = sys.argv[1]
    fips = STATES[code]["fips"]
    ct = code == "CT"
    b = pd.read_csv(ROOT / "data/raw" / code / "dhc_blocks.csv.gz", dtype={"GEOID20": str, "ur": str})
    bu = block_units(code).set_index("GEOID20")
    n = json.loads((WEB_ROOT / code / "precincts.json").read_text())["n"]
    b = b.join(bu[["pid"]], on="GEOID20", how="left")
    if b.pid.isna().any():
        sys.exit(f"{code}: {int(b.pid.isna().sum())} DHC blocks not among the TIGER blocks")
    pid = b.pid.astype(int).to_numpy()
    add = lambda w: np.bincount(pid, weights=np.asarray(w, dtype=float), minlength=n)  # noqa: E731
    res = {"pop": add(b["pop"]), "upop": add(np.where(b.ur == "U", b["pop"], 0)), "aland": add(b.aland)}
    for c in ("adults", "a18_29", "a30_44", "a45_64", "a65", "age_sum"):
        res[c] = add(b[c])
    # ACS block groups -> blocks by adults
    b["bg"] = b.GEOID20.map(lambda g: bg_key(g, ct))
    bg_adults = b.groupby("bg").adults.sum()
    w = (b.adults / b.bg.map(bg_adults).replace(0, np.nan)).fillna(0).to_numpy()
    ed = acs_table("b15003", fips, list(range(1, 26)))
    inc = acs_table("b19001", fips, list(range(1, 18)))
    if ct:
        ed = {k[5:12]: v for k, v in ed.items() if k[5:9] not in ("9900", "9901")}
        inc = {k[5:12]: v for k, v in inc.items() if k[5:9] not in ("9900", "9901")}
    lost = {t: sum(v[0] for k, v in tab.items() if bg_adults.get(k, 0) <= 0) for t, tab in (("ed25", ed), ("hh", inc))}
    E = np.array([ed.get(k, [0] * 25) for k in b.bg]) * w[:, None]
    I = np.array([inc.get(k, [0] * 17) for k in b.bg]) * w[:, None]
    res["ed25"], res["bach"] = add(E[:, 0]), add(E[:, 21:25].sum(axis=1))  # (cell c is column c - 1)
    for name, c0, c1 in (("ed_nohs", 2, 16), ("ed_hs", 17, 18), ("ed_some", 19, 21), ("ed_ba", 22, 22), ("ed_grad", 23, 25)):
        res[name] = add(E[:, c0 - 1:c1].sum(axis=1))
    res["hh"] = add(I[:, 0])
    res["inc"] = [add(I[:, 1 + j]) for j in range(16)]
    st_ed = sum(v[0] for v in ed.values())
    st_hh = sum(v[0] for v in inc.values())
    r1 = lambda a: np.round(a, 1).tolist()  # noqa: E731
    out = {"source": "U.S. Census Bureau: 2020 Census DHC (table P12, urban/rural, land area); American Community "
                     "Survey 2019-2023 5-year (B15003, B19001), block groups shared out to blocks by adults",
           "income_brackets_k": INCOME_BRACKETS,
           **{k: (np.round(v).astype(int).tolist() if k in ("pop", "upop", "aland", "adults", "a18_29", "a30_44", "a45_64", "a65", "age_sum")
                  else r1(v)) for k, v in res.items() if k != "inc"},
           "inc": [r1(a) for a in res["inc"]]}
    path = WEB_ROOT / code / "census_extra.json"
    path.write_text(json.dumps(out, separators=(",", ":")))
    tot = lambda k: float(np.sum(res[k]))  # noqa: E731
    print(f"{code}: 65+ {100 * tot('a65') / tot('adults'):.0f}% of adults, average adult age {tot('age_sum') / tot('adults'):.1f}, urban {100 * tot('upop') / tot('pop'):.0f}%, "
          f"bachelor's+ {100 * tot('bach') / tot('ed25'):.0f}% of 25+ (kept {100 * tot('ed25') / st_ed:.2f}% of the ACS total), "
          f"households {tot('hh'):,.0f} (kept {100 * tot('hh') / st_hh:.2f}%); block groups with no 2020 adults dropped: "
          f"{lost['ed25']:,.0f} adults 25+, {lost['hh']:,.0f} households; wrote {path}")


if __name__ == "__main__":
    main()
