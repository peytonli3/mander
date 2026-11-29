"""Alaska 2024 presidential results by precinct, in the NYT file layout that build_state.py reads.

The NYT has no Alaska precinct file. Inputs (data/raw/AK/):
  ENRbyPrecinct.csv      Division of Elections, 2024 general election results by precinct (downloaded by hand from
                         elections.alaska.gov/results/24GENR). Precinct rows hold the votes cast in that precinct
                         (mostly election day); absentee, early and questioned ballots are reported per State House
                         district ("District 12 - Absentee", ...), and federal overseas ballots statewide ("HD99").
  precincts_doe.geojson  Division of Elections precinct boundaries (via the Department of Commerce map service,
                         maps.commerce.alaska.gov, layer "Alaska Election Precincts"); fetched if missing.
  blocks.zip             Census 2020 blocks (to give each precinct its borough or census area).

District-level ballots are allocated to the district's precincts: each precinct's share of the district's two-party
(and other-candidate) votes follows its share of the district's precinct-reported votes, and its Democratic share is
its own precinct Democratic share plus one uniform shift per district, chosen so the district's allocated Democratic
votes match exactly (shares clipped to 0..1). Overseas ballots are allocated statewide the same way. Rounding keeps
every pool's totals exact. JBER No. 2 (18-556, split from JBER No. 1 in 2024) has no boundary yet and is merged
into JBER No. 1 (18-555).

Writes data/raw/AK/precincts.geojson.gz and data/raw/AK/allocation.csv (per precinct: reported and allocated votes).
usage: python pipeline/prep_ak.py
"""
import gzip
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/AK"
LAYER = ("https://maps.commerce.alaska.gov/server/rest/services/Govt_Related/Govt_House_and_Senate_Districts/"
         "MapServer/4/query")
MERGE = {"18-556": "18-555"}


def largest_remainder(x, total):
    base = np.floor(x).astype(int)
    short = int(total) - int(base.sum())
    if short > 0:
        base[np.argsort(-(x - base))[:short]] += 1
    return base


def allocate(dem_p, rep_p, oth_p, pool_d, pool_r, pool_o):
    """Allocate a pool of (D, R, other) votes to precincts with reported votes (dem_p, rep_p, oth_p)."""
    two = dem_p + rep_p
    if pool_d + pool_r > 0 and two.sum() > 0:
        a = (pool_d + pool_r) * two / two.sum()
        s = np.where(two > 0, dem_p / np.maximum(two, 1), dem_p.sum() / two.sum())
        lo, hi = -1.0, 1.0
        for _ in range(60):  # uniform shift: allocated Dem votes are increasing in it
            mid = (lo + hi) / 2
            if (a * np.clip(s + mid, 0, 1)).sum() < pool_d:
                lo = mid
            else:
                hi = mid
        share = np.clip(s + (lo + hi) / 2, 0, 1)
        d = largest_remainder(a * share, pool_d)
        r = largest_remainder(a * (1 - share), pool_r)
    else:
        d = r = np.zeros(len(dem_p), dtype=int)
    tot = dem_p + rep_p + oth_p
    o = largest_remainder(pool_o * tot / tot.sum(), pool_o) if pool_o and tot.sum() else np.zeros(len(dem_p), dtype=int)
    return d, r, o


def main():
    res = pd.read_csv(RAW / "ENRbyPrecinct.csv", dtype=str)
    res = res[res.Contest_title.str.contains("President")].copy()
    res["Pct_Id"] = res.Pct_Id.fillna(res.Precinct_name)  # early-voting pool rows have no id
    res["v"] = res.total_votes.astype(int)
    res["party"] = res.Party_Code.map(lambda c: c if c in ("DEM", "REP") else "OTH")
    wide = res.pivot_table(index=["Pct_Id", "Precinct_name"], columns="party", values="v", aggfunc="sum",
                           fill_value=0).reset_index()
    is_pct = wide.Pct_Id.str.fullmatch(r"\d\d-\d\d\d") & (wide.Pct_Id != "99-999")
    pct = wide[is_pct].copy()
    pct["code"] = pct.Pct_Id.replace(MERGE)
    pct = pct.groupby("code")[["DEM", "REP", "OTH"]].sum().reset_index()
    pct["hd"] = pct.code.str[:2].astype(int)
    pools = wide[~is_pct].copy()
    pools["hd"] = pools.Precinct_name.str.extract(r"^District (\d+) ", expand=False)
    if pools.hd.isna().sum() != 1:  # only the statewide overseas row has no district
        raise SystemExit(f"unexpected pool rows: {pools[pools.hd.isna()].Precinct_name.tolist()}")
    pct[["aD", "aR", "aO"]] = 0
    for hd, g in pools.dropna(subset=["hd"]).groupby(pools.hd.dropna().astype(int)):
        m = (pct.hd == hd).values
        d, r, o = allocate(*(pct.loc[m, c].values.astype(float) for c in ("DEM", "REP", "OTH")),
                           int(g.DEM.sum()), int(g.REP.sum()), int(g.OTH.sum()))
        pct.loc[m, "aD"] += d
        pct.loc[m, "aR"] += r
        pct.loc[m, "aO"] += o
    ov = pools[pools.hd.isna()].iloc[0]  # federal overseas ballots: statewide
    d, r, o = allocate(*(pct[c].values.astype(float) for c in ("DEM", "REP", "OTH")), int(ov.DEM), int(ov.REP),
                       int(ov.OTH))
    pct["aD"] += d
    pct["aR"] += r
    pct["aO"] += o
    pct["votes_dem"] = pct.DEM + pct.aD
    pct["votes_rep"] = pct.REP + pct.aR
    pct["votes_total"] = pct.votes_dem + pct.votes_rep + pct.OTH + pct.aO
    tot = wide[["DEM", "REP", "OTH"]].sum()
    assert pct.votes_dem.sum() == tot.DEM and pct.votes_rep.sum() == tot.REP, "allocation lost votes"
    print(f"precincts {len(pct)}; Harris {pct.votes_dem.sum():,}, Trump {pct.votes_rep.sum():,}; allocated from "
          f"district/overseas pools: {int(pct[['aD', 'aR', 'aO']].sum().sum()):,} of {int(pct.votes_total.sum()):,} votes")

    shp = RAW / "precincts_doe.geojson"
    if not shp.exists():
        q = urllib.parse.urlencode({"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson"})
        shp.write_bytes(urllib.request.urlopen(f"{LAYER}?{q}").read())
    g = gpd.read_file(shp)
    g["code"] = g.Precinct_Name.str[:6]
    g = g.dissolve(by="code", as_index=False)
    missing = set(pct.code) - set(g.code)
    if missing:
        raise SystemExit(f"precincts without a boundary: {sorted(missing)}")
    # borough / census area: the one holding most of the precinct's residents (Census blocks)
    b = gpd.read_file(f"zip://{RAW / 'blocks.zip'}", columns=["GEOID20", "POP20"], engine="pyogrio").to_crs(3338)
    gp = g.to_crs(3338)
    pts = gpd.GeoDataFrame(b[["GEOID20", "POP20"]], geometry=b.geometry.representative_point(), crs=3338)
    j = gpd.sjoin(pts, gp[["code", "geometry"]], how="inner", predicate="within")
    j["county"] = "02" + j.GEOID20.str[2:5]
    j["w"] = j.POP20.astype(int) + 1e-3
    county = j.groupby(["code", "county"]).w.sum().reset_index().sort_values("w").drop_duplicates("code", keep="last")
    g = g.merge(county[["code", "county"]], on="code", how="left")
    if g.county.isna().any():  # no block point inside: nearest block
        near = gpd.sjoin_nearest(gp[g.county.isna().values][["code", "geometry"]], pts, how="left")
        fill = near.drop_duplicates("code").set_index("code").GEOID20.str[2:5].radd("02")
        g.loc[g.county.isna(), "county"] = g.loc[g.county.isna(), "code"].map(fill)
    out = g.merge(pct, on="code")
    out["GEOID"] = out.county + "-" + out.code
    out["official_boundary"] = True
    out = gpd.GeoDataFrame(out[["GEOID", "votes_dem", "votes_rep", "votes_total", "official_boundary", "geometry"]],
                           crs=4326)
    with gzip.open(RAW / "precincts.geojson.gz", "wt") as f:
        f.write(out.to_json())
    pct.to_csv(RAW / "allocation.csv", index=False)
    print(f"wrote {RAW / 'precincts.geojson.gz'} and {RAW / 'allocation.csv'}")


if __name__ == "__main__":
    sys.exit(main())
