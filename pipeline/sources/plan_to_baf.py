"""A downloaded congressional plan as a block file like the Census Bureau's ("GEOID,CDFP" per 2020 block), for the 2020s
maps (user, 2026-12-23: every map used in the 2020s, and prominent maps never used).

    .venv/bin/python pipeline/sources/plan_to_baf.py ST ZIP OUT [--member NAME] [--block-col COL --district-col COL]

A zip holding a block assignment table (.csv or .dbf, --member) is converted as it is. A zip holding only district
shapes: each 2020 block goes to the district holding its Census internal point (INTPTLAT20/INTPTLON20 of the state's
TIGER block file, data/raw/ST/blocks.zip; read without the block shapes, so it stays light), a point outside every
district to the nearest one. Prints the districts and the blocks placed by the nearest rule.
"""
import argparse
import io
import zipfile
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

ROOT = Path(__file__).resolve().parents[2]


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("state"), ap.add_argument("zip"), ap.add_argument("out")
    ap.add_argument("--member"), ap.add_argument("--block-col"), ap.add_argument("--district-col")
    a = ap.parse_args()
    z = zipfile.ZipFile(a.zip)
    t = from_table(z, a.member, a.block_col, a.district_col) if a.member else from_shapes(a.state, z, a.district_col)
    t["CDFP"] = pd.to_numeric(t.CDFP, errors="coerce").astype("Int64").astype(str).str.zfill(2)
    t.to_csv(a.out, index=False)
    print(f"{a.state}: {len(t):,} blocks, districts {sorted(t.CDFP.unique())} -> {a.out}")


if __name__ == "__main__":
    main()
