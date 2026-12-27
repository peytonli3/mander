"""2024 precinct results and boundaries from the Redistricting Data Hub (used with permission), in the shape the
build reads from the NYT file (GEOID, votes_dem, votes_rep, votes_total, official_boundary) -- for states whose NYT
file falls short of the official totals (NJ, OK, VT; 2026-12-04).

    .venv/bin/python pipeline/sources/prep/prep_rdh_precincts.py NJ OK VT

Reads data/raw/<ST>/rdh/<st>_2024_gen_prec.zip (layer <st>_2024_gen_all_prec), writes
data/raw/<ST>/precincts.geojson.gz (the NYT file is kept as precincts_nyt.geojson.gz). GEOID: state FIPS + county
FIPS + RDH's UNIQUE_ID (the first five characters are the county, as the build expects). votes_total: every
presidential candidate (G24PRE*).
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[2].glob("[!_.]*/")]  # (every pipeline folder)
import gzip
import shutil

import geopandas as gpd

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def prep(ab):
    st = STATES[ab]
    import zipfile
    z = next(f for f in sorted((ROOT / f"data/raw/{ab}/rdh").glob(f"{ab.lower()}_2024_gen_*.zip"))
             if any("_all_" in m for m in zipfile.ZipFile(f).namelist()))
    layer = next(m for m in zipfile.ZipFile(z).namelist() if "_all_" in m and m.endswith(".shp"))  # (all races)
    g = gpd.read_file(f"zip://{z}!{layer}", engine="pyogrio")
    pre = [c for c in g.columns if c.startswith("G24PRE")]
    out = gpd.GeoDataFrame({
        "GEOID": [f"{st['fips']}{str(c).zfill(3)}-{u}" for c, u in zip(g.COUNTYFP, g.UNIQUE_ID)],
        "votes_dem": g["G24PREDHAR"].astype(int).values,
        "votes_rep": g["G24PRERTRU"].astype(int).values,
        "votes_total": g[pre].sum(axis=1).astype(int).values,
        "official_boundary": True,
    }, geometry=g.geometry.values, crs=g.crs).to_crs(4326)
    raw = ROOT / f"data/raw/{ab}"
    dest = raw / "precincts.geojson.gz"
    if dest.exists() and not (raw / "precincts_nyt.geojson.gz").exists():
        shutil.move(dest, raw / "precincts_nyt.geojson.gz")
    with gzip.open(dest, "wt") as f:
        f.write(out.to_json())
    print(f"[{ab}] {len(out)} precincts; Harris {out.votes_dem.sum():,}, Trump {out.votes_rep.sum():,}, "
          f"total {out.votes_total.sum():,} -> {dest}", flush=True)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        prep(a)
