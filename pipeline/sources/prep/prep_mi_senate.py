"""Michigan's 2024 remedial Senate plan ("Crane A1", first used 2026) as a block assignment file.

The plan is not in the Census block equivalency files, and the commission publishes it as a district
shapefile only (michigan.gov/micrc, Mapping Data: "Remedial State Senate District Shapefiles"; saved by hand
as data/raw/MI/senate_remedial_2024.zip, since the site refuses automated downloads). Blocks are assigned by
representative point. The remedial plan only redrew districts in Wayne, Oakland, Macomb, Lapeer and Genesee
counties; elsewhere the shapefile's simplified borders would misplace a few dozen edge blocks, so blocks
outside those counties keep their district from the 2022 Census file (sldu_2022, which build_state.py also
downloads as data/raw/PA/baf_senate.zip). Writes data/raw/MI/baf_senate.zip.

usage: python pipeline/sources/prep/prep_mi_senate.py
"""
import io
import re
import zipfile
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data/raw/MI"
REDRAWN = {"163", "125", "099", "087", "049"}  # Wayne, Oakland, Macomb, Lapeer, Genesee


def main():
    d = gpd.read_file(f"zip://{RAW / 'senate_remedial_2024.zip'}")[["Name", "geometry"]]
    b = gpd.read_file(f"zip://{RAW / 'blocks.zip'}", columns=["GEOID20", "POP20"], engine="pyogrio").to_crs(d.crs)
    pts = gpd.GeoDataFrame(b[["GEOID20", "POP20"]], geometry=b.geometry.representative_point(), crs=d.crs)
    j = gpd.sjoin(pts, d, how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    miss = j.Name.isna()
    if miss.any():  # water/edge blocks outside every polygon: nearest district
        near = gpd.sjoin_nearest(pts.loc[miss], d, how="left")
        j.loc[miss, "Name"] = near[~near.index.duplicated(keep="first")].Name
    new = pd.DataFrame({"BLOCKID": j.GEOID20.values, "DISTRICT": j.Name.astype(int).astype(str).values})
    old_zip = RAW / "baf_senate_old.zip"
    if not old_zip.exists():
        old_zip.write_bytes((ROOT / "data/raw/PA/baf_senate.zip").read_bytes())  # national sldu_2022 file
    with zipfile.ZipFile(old_zip) as z:
        name = [x for x in z.namelist() if re.search(r"26_MI_SLDU22\.txt$", x)][0]
        old = pd.read_csv(z.open(name), dtype=str, sep=None, engine="python").iloc[:, :2]
    old.columns = ["BLOCKID", "old"]
    full = new.merge(old, on="BLOCKID", how="left")
    keep = ~full.BLOCKID.str[2:5].isin(REDRAWN) & full.old.notna() & ~full.old.fillna("Z").str.fullmatch("Z+")
    full.loc[keep, "DISTRICT"] = full.loc[keep, "old"].astype(int).astype(str)
    out = io.StringIO()
    full[["BLOCKID", "DISTRICT"]].to_csv(out, index=False)
    with zipfile.ZipFile(RAW / "baf_senate.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("MI_senate_2024_remedial_blocks.csv", out.getvalue())
    print(f"{len(full):,} blocks; {int(keep.sum()):,} outside the redrawn counties kept from the 2022 file; "
          f"wrote {RAW / 'baf_senate.zip'}")


if __name__ == "__main__":
    main()
