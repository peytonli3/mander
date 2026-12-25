"""2020 Census block groups as a state's map units (user, 2026-12-22: Connecticut and Hawaii, whose towns / precincts are
too coarse for their legislative chambers), in the shape the build reads from the NYT file (GEOID, votes_dem,
votes_rep, votes_total, official_boundary).

    .venv/bin/python -I pipeline/sources/prep/prep_block_groups.py CT HI

Shapes: TIGER/Line 2020 block groups (data/raw/<ST>/bg.zip; the build reshapes units from Census blocks anyway).
Votes: the Redistricting Data Hub's 2024 results disaggregated to 2020 blocks (rdh/<st>_2024_gen_2020_blocks_csv.zip),
summed per block group -- below RDH's reporting precincts the votes are RDH's estimates by voting-age population.
GEOID: county + "-" + block group GEOID; Connecticut's "county" is the planning region of the town holding the block
group's interior point (from the town file the state used before, precincts_town.geojson.gz).
The file used before is kept: Connecticut precincts_town.geojson.gz, Hawaii precincts_nyt.geojson.gz.
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[2].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import shutil
import urllib.request
import zipfile

import geopandas as gpd
import pandas as pd

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
KEEP = {"CT": "precincts_town.geojson.gz", "HI": "precincts_nyt.geojson.gz"}


def prep(ab):
    st, raw = STATES[ab], ROOT / f"data/raw/{ab}"
    bgz = raw / "bg.zip"
    if not bgz.exists():
        try:
            urllib.request.urlretrieve(f"https://www2.census.gov/geo/tiger/TIGER2020/BG/tl_2020_{st['fips']}_bg.zip", bgz)
        except OSError as e:  # offline (user, 2026-12-23): the 2020 blocks on file, joined by block group (blocks nest in them)
            bgz.unlink(missing_ok=True)
            print(f"{ab}: block group download failed ({e}); joining the 2020 blocks in data/raw/{ab}/blocks.zip", flush=True)
    if bgz.exists():
        bg = gpd.read_file(f"zip://{bgz}", engine="pyogrio")[["GEOID", "geometry"]]
    else:
        blk = gpd.read_file(f"zip://{raw / 'blocks.zip'}", engine="pyogrio", columns=["GEOID20"])
        blk["GEOID"] = blk.GEOID20.str[:12]
        bg = blk[["GEOID", "geometry"]].dissolve(by="GEOID").reset_index()
        bg["geometry"] = bg.geometry.make_valid()
    # block groups of open water only (Census tracts 9900-9998: no residents) are no units: they touch every shore around
    # them, so districts could connect across the sea (2026-12-24: Hawaii and Connecticut were first built with them)
    sea = bg.GEOID.str[5:7] == "99"
    if sea.any():
        print(f"{ab}: {int(sea.sum())} open-water block groups left out")
        bg = bg[~sea].reset_index(drop=True)
    keep = raw / KEEP.get(ab, "precincts_before_bg.geojson.gz")
    if not keep.exists():
        shutil.copy2(raw / "precincts.geojson.gz", keep)
    # votes: RDH 2024 block results summed per block group
    z = raw / "rdh" / f"{ab.lower()}_2024_gen_2020_blocks_csv.zip"
    name = next(m for m in zipfile.ZipFile(z).namelist() if m.endswith(".csv"))
    head = pd.read_csv(zipfile.ZipFile(z).open(name), nrows=0).columns
    pre = [c for c in head if c.startswith("G24PRE")]
    b = pd.read_csv(zipfile.ZipFile(z).open(name), usecols=["GEOID20", *pre], dtype={"GEOID20": str})
    b["GEOID20"] = b.GEOID20.str.zfill(15)
    b[pre] = b[pre].fillna(0)
    b["bg"] = b.GEOID20.str[:12]
    v = b.groupby("bg")[pre].sum()
    bg = bg.join(v, on="GEOID").fillna({c: 0 for c in pre})
    if ab == "CT":  # planning region of the town holding each block group's interior point
        towns = gpd.read_file(f"/vsigzip/{keep}")[["GEOID", "geometry"]].rename(columns={"GEOID": "town"})
        pts = gpd.GeoDataFrame(geometry=bg.to_crs(towns.crs).representative_point(), index=bg.index)
        j = gpd.sjoin_nearest(pts, towns, how="left").groupby(level=0).first()
        county = j.town.str[:5]
    else:
        county = bg.GEOID.str[:5]
    out = gpd.GeoDataFrame({
        "GEOID": county.values + "-" + bg.GEOID.values,
        "votes_dem": bg["G24PREDHAR"].round().astype(int).values,
        "votes_rep": bg["G24PRERTRU"].round().astype(int).values,
        "votes_total": bg[pre].sum(axis=1).round().astype(int).values,
        "official_boundary": False,
    }, geometry=bg.geometry.values, crs=bg.crs).to_crs(4326)
    tmp = raw / "precincts.geojson"
    out.to_file(tmp, driver="GeoJSON")
    with open(tmp, "rb") as fi, gzip.open(raw / "precincts.geojson.gz", "wb") as fo:
        shutil.copyfileobj(fi, fo)
    tmp.unlink()
    print(f"{ab}: {len(out)} block groups; Harris {out.votes_dem.sum():,}, Trump {out.votes_rep.sum():,}, "
          f"all {out.votes_total.sum():,}; previous file kept as {keep.name}")


if __name__ == "__main__":
    for a in sys.argv[1:]:
        prep(a)
