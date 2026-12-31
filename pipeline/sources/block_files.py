"""Block assignment files (district per 2020 Census block) for enacted and other plans.

rdh: Standard block assignment files from the Redistricting Data Hub's plan downloads (used with permission, 2026-12-03).

    .venv/bin/python pipeline/sources/block_files.py rdh TX OH UT AL TN LA CA

Writes data/raw/<STATE>/baf_congress_rdh.csv (GEOID20,DISTRICT). From the plan's own block file where the download
has one (TX, UT, TN, CA); from the district shapes otherwise (AL, LA, OH -- Ohio's block file is a spreadsheet):
each 2020 Census block goes to the district holding its interior point (its representative point).

plan: A downloaded congressional plan as a block file like the Census Bureau's ("GEOID,CDFP" per 2020 block), for the 2020s
maps (user, 2026-12-23: every map used in the 2020s, and prominent maps never used).

    .venv/bin/python pipeline/sources/block_files.py plan ST ZIP OUT [--member NAME] [--block-col COL --district-col COL]

A zip holding a block assignment table (.csv or .dbf, --member) is converted as it is. A zip holding only district
shapes: each 2020 block goes to the district holding its Census internal point (INTPTLAT20/INTPTLON20 of the state's
TIGER block file, data/raw/ST/blocks.zip; read without the block shapes, so it stays light), a point outside every
district to the nearest one. Prints the districts and the blocks placed by the nearest rule.
"""
import argparse
import io
import re
import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
import shapely

ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------ RDH's plan downloads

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


def rdh_main():
    for c in sys.argv[1:]:
        make(c)


# ------------------------------------------------------- any downloaded plan

def from_table(z, member, bcol, dcol):
    raw = z.read(member)
    if member.lower().endswith(".csv"):
        t = pd.read_csv(io.BytesIO(raw), dtype=str)
    else:
        tmp = ROOT / "data/raw/_tmp_baf.dbf"
        tmp.write_bytes(raw)
        t = pyogrio.read_dataframe(tmp, read_geometry=False)
        tmp.unlink()
    bcol = bcol or next(c for c in t.columns if "GEOID" in c.upper() or "BLOCK" in c.upper())
    dcol = dcol or next(c for c in t.columns if c != bcol)
    return pd.DataFrame({"GEOID": t[bcol].astype(str).str.zfill(15), "CDFP": t[dcol]})


def from_shapes(code, z, dcol):
    shp = next(n for n in z.namelist() if n.lower().endswith(".shp"))
    d = gpd.read_file(f"zip://{z.filename}!{shp}")
    dcol = dcol or next(c for c in d.columns if c.upper() in ("DISTRICT", "DISTRICTN", "CD", "CDFP", "ID", "DISTRICT_N", "DIST"))
    blocks = ROOT / "data/raw" / code / "blocks.zip"
    bshp = next(n for n in zipfile.ZipFile(blocks).namelist() if n.endswith(".shp"))
    b = pyogrio.read_dataframe(f"/vsizip/{blocks}/{bshp}", columns=["GEOID20", "INTPTLAT20", "INTPTLON20"], read_geometry=False)
    pts = gpd.GeoDataFrame({"GEOID": b.GEOID20}, geometry=gpd.points_from_xy(b.INTPTLON20.astype(float), b.INTPTLAT20.astype(float)),
                           crs="EPSG:4269").to_crs(d.crs)
    j = gpd.sjoin(pts, d[[dcol, "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated()]
    miss = j[dcol].isna()
    if miss.any():
        near = gpd.sjoin_nearest(pts.loc[miss], d[[dcol, "geometry"]], how="left")
        j.loc[miss, dcol] = near[~near.index.duplicated()][dcol]
    print(f"{code}: {int(miss.sum())} blocks placed by the nearest district")
    return pd.DataFrame({"GEOID": j.GEOID, "CDFP": j[dcol]})


def plan_main():
    ap = argparse.ArgumentParser(prog="block_files.py plan")
    ap.add_argument("state"), ap.add_argument("zip"), ap.add_argument("out")
    ap.add_argument("--member"), ap.add_argument("--block-col"), ap.add_argument("--district-col")
    a = ap.parse_args()
    z = zipfile.ZipFile(a.zip)
    t = from_table(z, a.member, a.block_col, a.district_col) if a.member else from_shapes(a.state, z, a.district_col)
    t["CDFP"] = pd.to_numeric(t.CDFP, errors="coerce").astype("Int64").astype(str).str.zfill(2)
    t.to_csv(a.out, index=False)
    print(f"{a.state}: {len(t):,} blocks, districts {sorted(t.CDFP.unique())} -> {a.out}")


COMMANDS = {"rdh": rdh_main, "plan": plan_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv.pop(1)]()
