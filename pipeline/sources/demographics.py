"""Voting-age population by race and Hispanic origin per precinct, from the Census 2020 redistricting file
(P.L. 94-171, table P4: population 18 and over), for display only -- never used by the optimizer (user, 2026-12-10).

    .venv/bin/python pipeline/sources/demographics.py NC        # needs data/raw/NC/pl94171.zip

Writes web/public/data/<STATE>/demographics.json: per precinct (precincts.json order) the voting-age population
"vap" and its groups:
    hisp      Hispanic or Latino (any race)
    white     not Hispanic, white alone
    black     not Hispanic, Black alone or Black and white
    native    not Hispanic, American Indian / Alaska Native alone or with white
    asian     not Hispanic, Asian alone or Asian and white
    pacific   not Hispanic, Native Hawaiian / Pacific Islander alone or with white
Multiracial people follow the Justice Department's rule for Voting Rights Act work (OMB Bulletin 00-02): a minority
race reported with white counts as that minority; other combinations count in none of the groups above (they are
part of "vap" and of the combined minority share, vap - white). Blocks go to precincts the way the 2020 election
results do (elections.block_units: each block's interior point). The precinct totals must equal the Census state
total exactly.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import io
import json
import zipfile

import numpy as np
import pandas as pd

from elections import block_units  # noqa: E402
from paths import WEB_ROOT  # noqa: E402  (live, or trial with MANDER_TRIAL=1)

ROOT = Path(__file__).resolve().parents[2]
P3_FIELDS = 71  # segment 2: FILEID|STUSAB|CHARITER|CIFSN|LOGRECNO, then P3 (71 cells), P4 (73), H1 (3)


def p4(k):
    """Column index (0-based) of P004000k in segment 2."""
    return 5 + P3_FIELDS + k - 1


# P4 cells (not Hispanic): 5 white alone, 6 Black alone, 7 AIAN alone, 8 Asian alone, 9 NHPI alone,
# 13 white; Black, 14 white; AIAN, 15 white; Asian, 16 white; NHPI
GROUPS = {"vap": [1], "hisp": [2], "white": [5], "black": [6, 13], "native": [7, 14], "asian": [8, 15],
          "pacific": [9, 16]}


def read_pl(code):
    """Per-block counts (GEOID20 index) and the state row, from data/raw/<code>/pl94171.zip."""
    z = zipfile.ZipFile(ROOT / "data/raw" / code / "pl94171.zip")
    lc = code.lower()
    geo = pd.read_csv(io.TextIOWrapper(z.open(f"{lc}geo2020.pl"), encoding="latin-1"), sep="|", header=None,
                      usecols=[2, 7, 9], names=["sumlev", "logrecno", "geocode"], dtype=str)
    cols = sorted({p4(k) for ks in GROUPS.values() for k in ks})
    seg = pd.read_csv(z.open(f"{lc}000022020.pl"), sep="|", header=None, usecols=[4] + cols, dtype={4: str})
    seg = seg.rename(columns={4: "logrecno"}).set_index("logrecno")
    out = {}
    for g, ks in GROUPS.items():
        out[g] = seg[[p4(k) for k in ks]].sum(axis=1)
    df = pd.DataFrame(out)
    blocks = geo[geo.sumlev == "750"].set_index("logrecno").join(df).set_index("geocode")
    state = df.loc[geo[geo.sumlev == "040"].logrecno.iloc[0]]
    return blocks[list(GROUPS)], state


MINORITY = ("hisp", "black", "native", "asian", "pacific")


def majority_minority(plan, seats, res):
    """{"single": districts where one minority group is over half the voting-age population, "coalition": where
    everyone but non-Hispanic whites is, "<group>": districts where that group is} for one plan (districts 1..seats)."""
    k = seats + 1
    vap = np.bincount(plan, weights=res["vap"], minlength=k)[1:]
    vap = np.maximum(vap, 1)
    share = {g: np.bincount(plan, weights=res[g], minlength=k)[1:] / vap for g in MINORITY + ("white",)}
    out = {g: int((share[g] > 0.5).sum()) for g in MINORITY}
    out["single"] = int(np.any([share[g] > 0.5 for g in MINORITY], axis=0).sum())
    out["coalition"] = int((1 - share["white"] > 0.5).sum())
    return out


def ensemble_counts(code, res):
    """Majority-minority counts of every random plan, added to ensemble_<chamber>_stats.json as mm_<key> lists."""
    import gzip
    web = WEB_ROOT / code
    arr = {g: np.asarray(v, dtype=float) for g, v in res.items()}
    for sf in sorted(web.glob("ensemble_*_stats.json")):
        s = json.loads(sf.read_text())
        bf = web / f"ensemble_{s['chamber']}.bin.gz"
        if not bf.exists():
            continue
        P = np.frombuffer(gzip.open(bf).read(), dtype=s.get("dtype", "uint8")).reshape(s["n_plans"], s["n_precincts"])
        counts = [majority_minority(pl.astype(np.int64), s["seats"], arr) for pl in P]
        for key in counts[0]:
            s[f"mm_{key}"] = [c[key] for c in counts]
        sf.write_text(json.dumps(s, separators=(",", ":")))
        print(f"{code} {s['chamber']}: random plans' majority-minority districts (single group) "
              f"{min(s['mm_single'])}-{max(s['mm_single'])}, median {int(np.median(s['mm_single']))}")


def main():
    code = sys.argv[1]
    blocks, state = read_pl(code)
    for g in GROUPS:  # the blocks add up to the state row
        if int(blocks[g].sum()) != int(state[g]):
            sys.exit(f"{code}: blocks' {g} {int(blocks[g].sum()):,} != state {int(state[g]):,}")
    bu = block_units(code).set_index("GEOID20")
    n = json.loads((WEB_ROOT / code / "precincts.json").read_text())["n"]
    j = blocks.join(bu[["pid"]], how="left")
    if j.pid.isna().any():
        sys.exit(f"{code}: {int(j.pid.isna().sum())} P.L. blocks not among the TIGER blocks")
    pid = j.pid.astype(int).to_numpy()
    res = {g: np.bincount(pid, weights=j[g].to_numpy(dtype=float), minlength=n).round().astype(int).tolist()
           for g in GROUPS}
    for g in GROUPS:
        if sum(res[g]) != int(state[g]):
            sys.exit(f"{code}: precincts' {g} {sum(res[g]):,} != state {int(state[g]):,}")
    meta = {"source": "U.S. Census Bureau, 2020 Census Redistricting Data (P.L. 94-171), table P4 (18 and over)",
            "url": "https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/",
            "rule": "Justice Department rule (OMB Bulletin 00-02): a minority race reported with white counts as that "
                    "minority; groups other than hisp are not Hispanic"}
    out = WEB_ROOT / code / "demographics.json"
    out.write_text(json.dumps({**meta, **res}, separators=(",", ":")))
    ensemble_counts(code, res)
    v = state["vap"]
    print(f"{code}: voting-age {int(v):,}; " + ", ".join(f"{g} {100 * state[g] / v:.1f}%" for g in GROUPS if g != "vap")
          + f"; minority combined {100 * (v - state['white']) / v:.1f}%; wrote {out}")


if __name__ == "__main__":
    main()
