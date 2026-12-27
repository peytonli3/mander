"""Per-block age, urban/rural and land area from the Census 2020 Demographic and Housing Characteristics file (DHC),
for display only (user, 2026-12-21: age and urban/rural map views).

    .venv/bin/python pipeline/sources/dhc_extract.py GA data/raw/_dhc2020/ga2020.dhc.zip

Reads the state's DHC zip (geographic header + segment 6, which holds table P12, sex by age) and writes
data/raw/<STATE>/dhc_blocks.csv.gz: per block (summary level 100) its GEOID20, urban/rural flag (U/R), land area (m2),
total population, the adults (18+) in four age bins as in exit polls (18-29, 30-44, 45-64, 65+) and the sum of
adults' ages (bin middles; 85+ as 90) for their average age. The blocks must add
up to the state row exactly. The zip itself can be deleted afterwards (15 GB for all states; user asked).
"""
import io
import sys
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
# geographic header (0-based): SUMLEV 2, LOGRECNO 7, GEOCODE 9, UR 61, AREALAND 84, POP100 90
GEO_COLS = {2: "sumlev", 7: "logrecno", 9: "geocode", 61: "ur", 84: "aland", 90: "pop"}
P12_AT = 5 + 71 + 73  # segment 6: FILEID|STUSAB|CHARITER|CIFSN|LOGRECNO, P10 (71 cells), P11 (73), then P12 (49)


def p12(k):
    return P12_AT + k - 1


# P12 cells: male 7-25 and female 31-49 are 18-19, 20, 21, 22-24, 25-29, 30-34, 35-39, 40-44, 45-49, 50-54, 55-59,
# 60-61, 62-64, 65-66, 67-69, 70-74, 75-79, 80-84, 85+
MALE = {"a18_29": range(7, 12), "a30_44": range(12, 15), "a45_64": range(15, 20), "a65": range(20, 26)}
BINS = {b: [p12(k) for k in ks] + [p12(k + 24) for k in ks] for b, ks in MALE.items()}
# average adult age (user, 2026-12-21): each cell's mean age taken as its middle (ages in whole years: 22-24 -> 23.5),
# 85+ as 90
MIDS = dict(zip(range(7, 26), [19, 20.5, 21.5, 23.5, 27.5, 32.5, 37.5, 42.5, 47.5, 52.5, 57.5, 61, 63.5, 66, 68.5, 72.5,
                                77.5, 82.5, 90]))


def main():
    code, zpath = sys.argv[1], Path(sys.argv[2])
    lc = code.lower()
    z = zipfile.ZipFile(zpath)
    geo = pd.read_csv(io.TextIOWrapper(z.open(f"{lc}geo2020.dhc"), encoding="latin-1"), sep="|", header=None,
                      usecols=list(GEO_COLS), dtype=str).rename(columns=GEO_COLS)
    cols = sorted({c for v in BINS.values() for c in v})
    seg = pd.read_csv(z.open(f"{lc}000062020.dhc"), sep="|", header=None, usecols=[4] + cols, dtype={4: str})
    seg = seg.rename(columns={4: "logrecno"}).set_index("logrecno")
    age = pd.DataFrame({b: seg[c].sum(axis=1) for b, c in BINS.items()})
    age["age_sum"] = sum((seg[p12(k)] + seg[p12(k + 24)]) * m for k, m in MIDS.items())
    g = geo.set_index("logrecno").join(age)
    blocks = g[g.sumlev == "100"].copy()
    state = g[g.sumlev == "040"].iloc[0]
    for b in list(BINS) + ["pop"]:
        tot = pd.to_numeric(blocks[b]).sum()
        if int(tot) != int(pd.to_numeric(state[b])):
            sys.exit(f"{code}: blocks' {b} {int(tot):,} != state {int(pd.to_numeric(state[b])):,}")
    blocks["adults"] = blocks[list(BINS)].sum(axis=1)
    out = ROOT / "data/raw" / code / "dhc_blocks.csv.gz"
    blocks[["geocode", "ur", "aland", "pop", "adults", *BINS, "age_sum"]].rename(columns={"geocode": "GEOID20"}).to_csv(out, index=False)
    a = blocks[list(BINS)].sum()
    print(f"{code}: {len(blocks):,} blocks, adults {int(a.sum()):,} (" +
          ", ".join(f"{b[1:]} {100 * a[b] / a.sum():.0f}%" for b in BINS) +
          f"), average adult age {pd.to_numeric(blocks.age_sum).sum() / a.sum():.1f}, urban {100 * pd.to_numeric(blocks['pop'][blocks.ur == 'U']).sum() / pd.to_numeric(blocks['pop']).sum():.0f}%; wrote {out}")


if __name__ == "__main__":
    main()
