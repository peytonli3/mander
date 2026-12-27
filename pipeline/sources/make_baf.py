"""Standard block assignment files from the Redistricting Data Hub's plan downloads (used with permission, 2026-12-03).

    .venv/bin/python pipeline/sources/make_baf.py TX OH UT AL TN LA CA

Writes data/raw/<STATE>/baf_congress_rdh.csv (GEOID20,DISTRICT). From the plan's own block file where the download
has one (TX, UT, TN, CA); from the district shapes otherwise (AL, LA, OH -- Ohio's block file is a spreadsheet):
each 2020 Census block goes to the district holding its interior point (its representative point).
"""
import io
import re
import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parents[2]
SRC = {  # state: (zip, block-file member or None, shapefile member, district column)
    "TX": ("TX/rdh/tx_cong_adopted_2025.zip", "PLANC2333.csv", None, None),
    "UT": ("UT/rdh/ut_cong_adopted_2025.zip", "ut_cong_adopted_2025_baf.csv", None, None),
    "TN": ("TN/rdh/tn_cong_adopted_2026.zip", "tn_cong_adopted_2026_baf.csv", None, None),
    "CA": ("CA/rdh/ca_cong_adopted_2025.zip", "ab604.csv", None, None),
    "AL": ("AL/rdh/al_cong_adopted_2026.zip", None, "2026_CONGRESSIONAL_PLAN/2026_CONG_LEGISLATIVE_PLAN.shp", "DISTRICT"),
    "LA": ("LA/rdh/la_cong_adopted_2026.zip", None, "SB_121_Enrolled/SB_121_Enrolled.shp", "DISTRICT_I"),
    "OH": ("OH/rdh/oh_cong_adopted_2025.zip", None, "oh_cong_adopted_2025/oh_cong_adopted_2025.shp", None),
}


def make(code):
    z, member, shp, col = SRC[code]
    z = ROOT / "data/raw" / z
    out = ROOT / "data/raw" / code / "baf_congress_rdh.csv"
    if member:
        raw = zipfile.ZipFile(z).read(member).decode("utf-8-sig")
        df = pd.read_csv(io.StringIO(raw), dtype=str, header=None)
        if not df.iloc[0, 0].strip().strip('"').isdigit():
            df = df.iloc[1:]
        df = df.iloc[:, :2]
        df.columns = ["GEOID20", "DISTRICT"]
        df["GEOID20"] = df.GEOID20.str.strip().str.strip('"')
        df["DISTRICT"] = df.DISTRICT.str.strip().str.strip('"').astype(int)
    else:
        d = gpd.read_file(f"zip://{z}!{shp}", engine="pyogrio")
        if col is None:  # (Ohio: the district number column)
            col = next(c for c in d.columns if re.search(r"dist", c, re.I))
        b = gpd.read_file(ROOT / "data/raw" / code / "blocks.zip", columns=["GEOID20"], engine="pyogrio")
        d = d.to_crs(b.crs)
        pts = shapely.point_on_surface(b.geometry.values)
        tree = shapely.STRtree(d.geometry.values)
        bi, di = tree.query(pts, predicate="within")
        dist = pd.Series(d[col].astype(int).values[di], index=bi)
        dist = dist[~dist.index.duplicated()]
        df = pd.DataFrame({"GEOID20": b.GEOID20.values[dist.index], "DISTRICT": dist.values})
        missing = len(b) - len(df)
        if missing:
            print(f"[{code}] {missing} blocks fall outside every district shape (water at the edge): left out", flush=True)
    df.to_csv(out, index=False)
    print(f"[{code}] {len(df):,} blocks, districts {sorted(df.DISTRICT.unique())} -> {out}", flush=True)


if __name__ == "__main__":
    for c in sys.argv[1:]:
        make(c)
