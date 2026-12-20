"""Extra elections as data views: votes of another statewide race on the map's precincts, for the viewer only
(the optimizer and ensembles always use the 2024 presidential results in precincts.json).

Precinct results of the other election rarely use the same precincts as the map, so votes go through Census
blocks: each result precinct's votes are split over the blocks inside it by 2020 population (equally if it has
none), and blocks are summed into the map's precincts. Votes reported for a county or district as a whole
(early-voting sites, absentee, provisional) are first allocated to that area's precincts: each precinct's share
follows its share of the reported votes, and its Democratic share is its own plus one uniform shift, chosen so
the pool's Democratic votes match exactly (as for Alaska, pipeline/prep/prep_ak.py).

Writes web/public/data/<STATE>/election_<id>.json (dem, rep, total per map precinct) and adds the race to
web/public/data/<STATE>/elections.json, the list the viewer offers.

usage: python pipeline/elections.py NC sen2026
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import BUILD_ROOT, WEB_ROOT  # noqa: E402  (live, or trial with MANDER_TRIAL=1)


def largest_remainder(x, total):
    base = np.floor(x).astype(int)
    short = int(total) - int(base.sum())
    if short > 0:
        base[np.argsort(-(x - base))[:short]] += 1
    return base


def allocate(dem_p, rep_p, oth_p, pool_d, pool_r, pool_o):
    """Allocate a pool of (D, R, other) votes to precincts with reported votes (dem_p, rep_p, oth_p): two-party
    votes by share of reported two-party votes, Democratic share = own share + one uniform shift (exact total)."""
    two = dem_p + rep_p
    if pool_d + pool_r > 0 and two.sum() > 0:
        a = (pool_d + pool_r) * two / two.sum()
        s = np.where(two > 0, dem_p / np.maximum(two, 1), dem_p.sum() / two.sum())
        lo, hi = -1.0, 1.0
        for _ in range(60):  # allocated Dem votes increase with the shift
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


def block_units(code):
    """Census 2020 blocks of the state with POP20, representative point and the map precinct (unit) holding it."""
    b = gpd.read_file(f"zip://{ROOT / 'data/raw' / code / 'blocks.zip'}", columns=["GEOID20", "POP20"], engine="pyogrio")
    pts = gpd.GeoDataFrame({"GEOID20": b.GEOID20, "pop": b.POP20.astype(float)},
                           geometry=b.to_crs(5070).geometry.representative_point(), crs=5070)
    build = BUILD_ROOT / code
    shapes = build / "precincts_4326.geojsonl" if (build / "precincts_4326.geojsonl").exists() else \
        build / "tiles_precincts.geojsonl"  # the map's own precinct shapes (land only), with pid
    units = gpd.read_file(shapes, engine="pyogrio").to_crs(5070)
    j = gpd.sjoin(pts, units[["pid", "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    miss = j.pid.isna()
    if miss.any():  # water/edge blocks outside every unit: nearest unit
        near = gpd.sjoin_nearest(pts.loc[miss], units[["pid", "geometry"]], how="left")
        j.loc[miss, "pid"] = near[~near.index.duplicated(keep="first")].pid
    j["pid"] = j.pid.astype(int)
    return gpd.GeoDataFrame(j[["GEOID20", "pop", "pid"]], geometry=pts.geometry, crs=5070)


def to_blocks(blocks, prec, votes, key):
    """Split each result precinct's votes (votes: key + dem, rep, total) over the blocks inside its polygon
    (prec: key + geometry) by population. Returns per-block dem, rep, total (floats)."""
    j = gpd.sjoin(blocks, prec[[key, "geometry"]].to_crs(blocks.crs), how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    miss = j[key].isna()
    if miss.any():
        near = gpd.sjoin_nearest(blocks.loc[miss], prec[[key, "geometry"]].to_crs(blocks.crs), how="left")
        j.loc[miss, key] = near[~near.index.duplicated(keep="first")][key]
    v = votes.set_index(key)
    lost = sorted(set(v.index) - set(j[key]))
    for k in lost:  # result precinct with no block inside: give it the block nearest its polygon
        poly = prec.loc[prec[key] == k].to_crs(blocks.crs)
        if len(poly):
            j.loc[blocks.distance(poly.geometry.iloc[0]).idxmin(), key] = k
    w = j.groupby(key)["pop"].transform("sum")
    n = j.groupby(key)["pop"].transform("size")
    frac = np.where(w > 0, j["pop"] / w.replace(0, 1), 1.0 / n)
    out = pd.DataFrame({"pid": j.pid.values})
    for c in ("dem", "rep", "total"):
        out[c] = frac * j[key].map(v[c]).fillna(0).values
    unplaced = sorted(set(v.index) - set(j[key].dropna()))
    return out, unplaced


def write(code, eid, meta, per_block, n):
    web = WEB_ROOT / code
    agg = per_block.groupby("pid")[["dem", "rep", "total"]].sum().reindex(range(n), fill_value=0.0)
    data = {"id": eid, **meta}
    for c in ("dem", "rep", "total"):
        data[c] = [int(x) for x in largest_remainder(agg[c].values, round(agg[c].sum()))]
    if not sum(data["dem"]) + sum(data["rep"]):  # (no results for this state in the source: write nothing)
        raise SystemExit(f"{code} {eid}: no votes found in the source for this state; nothing written")
    (web / f"election_{eid}.json").write_text(json.dumps(data, separators=(",", ":")))
    idx_path = web / "elections.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else []
    idx = [e for e in idx if e["id"] != eid] + [{"id": eid, **{k: meta[k] for k in ("label", "dem_name", "rep_name", "dem_party") if k in meta},
                                                  "file": f"election_{eid}.json"}]
    idx_path.write_text(json.dumps(sorted(idx, key=lambda e: e["id"]), indent=1))
    d, r = sum(data["dem"]), sum(data["rep"])
    print(f"{code} {eid}: {meta['dem_name']} {d:,} / {meta['rep_name']} {r:,} ({100 * d / (d + r):.2f}% D two-party), "
          f"total {sum(data['total']):,}; wrote {web / f'election_{eid}.json'}")


# ---------------------------------------------------------------- per-race loaders

def nc_sen2026():
    """NC State Board of Elections certified precinct results (results_pct_20261103), precinct polygons in force
    for the 2026 general election (SBE_PRECINCTS_20260824). 34 counties report early votes (and some mail and
    provisional ballots) by early-voting site, not by precinct: those pools are allocated within the county."""
    raw = ROOT / "data/raw/NC/2026"
    df = pd.read_csv(raw / "results_pct_20261103.txt", sep="\t", dtype=str)
    df = df[df["Contest Name"] == "US SENATE"].copy()
    df["v"] = df["Total Votes"].astype(int)
    df["party"] = df["Choice Party"].map(lambda p: p if p in ("DEM", "REP") else "OTH")
    df["real"] = df["Real Precinct"].str.strip() == "Y"
    wide = df.pivot_table(index=["County", "Precinct", "real"], columns="party", values="v", aggfunc="sum",
                          fill_value=0).reset_index()
    pct = wide[wide.real].copy()
    pct[["aD", "aR", "aO"]] = 0
    pools = wide[~wide.real]
    for county, g in pools.groupby("County"):
        m = (pct.County == county).values
        d, r, o = allocate(*(pct.loc[m, c].values.astype(float) for c in ("DEM", "REP", "OTH")),
                           int(g.DEM.sum()), int(g.REP.sum()), int(g.OTH.sum()))
        pct.loc[m, "aD"] += d
        pct.loc[m, "aR"] += r
        pct.loc[m, "aO"] += o
    pct["key"] = pct.County + "|" + pct.Precinct
    votes = pd.DataFrame({"key": pct.key, "dem": pct.DEM + pct.aD, "rep": pct.REP + pct.aR,
                          "total": pct.DEM + pct.REP + pct.OTH + pct.aD + pct.aR + pct.aO})
    assert votes.dem.sum() == wide.DEM.sum() and votes.rep.sum() == wide.REP.sum()
    prec = gpd.read_file(f"zip://{raw / 'SBE_PRECINCTS_20260824.zip'}", engine="pyogrio")
    prec["key"] = prec.county_nam.str.upper() + "|" + prec.prec_id
    pooled = int(pools[["DEM", "REP", "OTH"]].sum().sum())
    meta = {"label": "U.S. Senate 2026", "dem_name": "Cooper", "rep_name": "Whatley",
            "note": f"NC State Board of Elections precinct results; {pooled:,} votes reported by early-voting site "
                    "or countywide were allocated to precincts (estimate)",
            "source": "https://s3.amazonaws.com/dl.ncsbe.gov/ENRS/2026_11_03/results_pct_20261103.zip"}
    return votes, prec, "key", meta


def ma_sen2026():
    """Massachusetts Secretary of the Commonwealth precinct results (electionstats.state.ma.us, election 173531).
    Massachusetts reports every ballot (early and absentee too) in its home precinct, and its precincts are the map's,
    so votes join by town, ward and precinct. Sub-precincts created where a district line splits a precinct ("13A",
    Chicopee "6AN") fold into their precinct; a precinct new since 2024 (none matching) is shared over its ward (or
    town) by 2024 votes."""
    import re
    p = json.loads((ROOT / "web/public/data/MA/precincts.json").read_text())

    def ours(g):
        s = g.split("-", 1)[1]
        m = re.match(r"(.+?) Ward (\S+) Precinct (\S+)$", s) or re.match(r"(.+?) Precinct (\S+)-(\S+)$", s)
        return (m[1].lower(), m[2], m[3]) if m else (re.match(r"(.+?) Precinct (\S+)$", s)[1].lower(), "",
                                                      re.match(r"(.+?) Precinct (\S+)$", s)[2])
    index = {ours(g): i for i, g in enumerate(p["geoid"])}
    abbr = {"E.": "East", "N.": "North", "S.": "South", "W.": "West"}
    df = pd.read_csv(ROOT / "data/raw/MA/2026/sen2026_precincts.csv", skiprows=[1], dtype=str, thousands=",")
    df = df[df["City/Town"] != "TOTALS"]
    dem_c, rep_c = "Edward J. Markey", "John Deaton"
    cand = [c for c in df.columns[3:] if c not in ("Blanks", "Total Votes Cast")]
    for c in cand:
        df[c] = df[c].str.replace(",", "").astype(int)
    rows = []
    for _, r in df.iterrows():
        town = r["City/Town"].split(" ", 1)
        town = (abbr[town[0]] + " " + town[1] if town[0] in abbr else r["City/Town"]).lower()
        ward = "" if r.Ward == "-" else r.Ward
        k = (town, ward, r.Pct)
        if k not in index:
            k = (town, ward, re.sub(r"[A-Z]+$", "", r.Pct) or r.Pct)  # sub-precinct: its precinct
        if k not in index and re.fullmatch(r"[A-Z]{2}", r.Pct):
            k = (town, ward, r.Pct[:1])  # Chicopee 6AN -> 6A
        if k not in index and town == "warren":
            k = (town, "", "1")  # Warren reports A/B for its one 2024 precinct
        targets = [index[k]] if k in index else \
            [i for kk, i in index.items() if kk[0] == town and kk[1] == ward] or [i for kk, i in index.items() if kk[0] == town]
        if k not in index:
            print(f"  MA: {r['City/Town']} ward {r.Ward} precinct {r.Pct} not on the map; shared over {len(targets)} precincts")
        w = np.array([p["total"][i] for i in targets], float)
        w = w / w.sum() if w.sum() > 0 else np.full(len(targets), 1 / len(targets))
        for i, f in zip(targets, w):
            rows.append((i, f * r[dem_c], f * r[rep_c], f * sum(r[c] for c in cand)))
    per_unit = pd.DataFrame(rows, columns=["pid", "dem", "rep", "total"])
    meta = {"label": "U.S. Senate 2026", "dem_name": "Markey", "rep_name": "Deaton",
            "note": "Massachusetts Secretary of the Commonwealth precinct results",
            "source": "https://electionstats.state.ma.us/elections/view/173531/"}
    return per_unit, meta


def me_sen2026():
    """Maine Secretary of State town tabulation (US Senate - FINAL.xlsx, saved by hand: the site refuses automated
    downloads). The map's units are AP reporting units (towns, with the townships that vote in them), so each row
    joins to the unit of its lead town ("Ashland/T11 R4 WELS" -> Ashland) by name within its county; a few townships
    AP files under another code are paired by hand. A unit split by district lines shares its town's votes over
    its parts by their 2024 votes. Rows with no unit, and the statewide overseas (UOCAVA) ballots, are allocated
    over the state like North Carolina's pooled votes."""
    import re
    import xml.etree.ElementTree as ET
    import zipfile
    from collections import defaultdict
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    z = zipfile.ZipFile(ROOT / "data/raw/ME/2026/us_senate_2026.xlsx")
    strings = ["".join(t.itertext()) for t in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)]
    rows, county = [], None
    for r in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{{{ns['m']}}}row"):
        v = {}
        for c in r.findall("m:c", ns):
            x = c.find("m:v", ns)
            v["".join(ch for ch in c.get("r") if ch.isalpha())] = None if x is None else \
                (strings[int(x.text)] if c.get("t") == "s" else x.text)
        if v.get("A") and len(v["A"]) == 3 and v["A"] != "COU":
            county = v["A"]
        if not v.get("B") or not (v.get("C") or "").isdigit() or "total" in v["B"].lower() or v["B"] == "Municipality":
            continue
        if v["B"] == "STATE UOCAVA":
            rows.append(("UOCAVA", None, int(v["C"]), int(v["D"]), int(v["E"])))
            continue
        rows.append((v["B"], county, int(v["C"]), int(v["D"]), int(v["E"])))  # Collins (R), Jackson (D), others
    fips = dict(zip("AND ARO CUM FRA HAN KEN KNO LIN OXF PEN PIS SAG SOM WAL WAS YOR".split(),
                    [f"23{i:03d}" for i in range(1, 32, 2)]))
    p = json.loads((ROOT / "web/public/data/ME/precincts.json").read_text())

    def norm(s):
        s = re.sub(r"\b(plt|plantation|town|city|twp|township|ut|gore|reservation)\b", "", s.lower().replace("saint ", "st. "))
        return re.sub(r"[^a-z0-9]", "", s)
    groups = defaultdict(list)
    for i, g in enumerate(p["geoid"]):
        groups[g.split("~")[0]].append(i)
    index = defaultdict(list)
    for g, ix in groups.items():
        main = max(ix, key=lambda i: p["total"][i])
        index[(g[:5], norm(re.sub(r" \(part \d+\)$", "", p["names"][main])))].append(g)
    by_hand = {"Carrabassett Valley": "2300707018", "Rangeley/Adamstown/Cupsuptic": "2300707150",
               "Rangeley Plt": "2300707160", "Monhegan Island Plt": "2301515100", "Albany Twp": "2301717802",
               "Upton": "2301717320", "Atkinson Twp": "2302121020", "Beaver Cove": "2302121037",
               "Highland Plt/Lexington Twp": "2302525150", "Jackman/Twps": "2302525160",
               "Rockwood Strip Twp": "2302525844", "West Forks Plt": "2302525330", "Day Block Twp": "2302900000",
               "Greenlaw Chopping Twp": "2302900000", "Penobscot Nation Voting District/Argyle Twp": "2301919630",
               "Pleasant Point Voting District": "2302929480", "Indian Township/Sakom Twp": "2302929832"}
    n = p["n"]
    dem, rep, oth = np.zeros(n), np.zeros(n), np.zeros(n)
    pool = np.zeros(3, dtype=int)
    for name, cty, r_, d_, o_ in rows:
        g = by_hand.get(name)
        if g is None and cty:
            hit = index.get((fips[cty], norm(name.split("/")[0])), [])
            g = hit[0] if len(hit) == 1 else None
        if g is None:
            if name != "UOCAVA":
                print(f"  ME: {name} ({cty}, {d_ + r_ + o_} votes) has no map unit; allocated statewide")
            pool += (d_, r_, o_)
            continue
        ix = groups[g]
        w = np.array([p["total"][i] for i in ix], float)
        w = w / w.sum() if w.sum() > 0 else np.full(len(ix), 1 / len(ix))
        dem[ix] += w * d_; rep[ix] += w * r_; oth[ix] += w * o_
    d, r, o = allocate(dem, rep, oth, *map(int, pool))
    dem, rep, oth = dem + d, rep + r, oth + o
    print(f"  ME: {len(rows)} rows; pooled {int(pool.sum()):,} votes (overseas and unmatched); units without "
          f"2026 votes: {int(((dem + rep + oth) == 0).sum())}")
    per_unit = pd.DataFrame({"pid": range(n), "dem": dem, "rep": rep, "total": dem + rep + oth})
    meta = {"label": "U.S. Senate 2026", "dem_name": "Jackson", "rep_name": "Collins",
            "note": "Maine Secretary of State town results; overseas ballots allocated statewide",
            "source": "https://www.maine.gov/sos/cec/elec/results/"}
    return per_unit, meta


# certified 2020 statewide totals (Biden, Trump, all presidential votes) where the NYT file is short by more than ~0.5%
CERTIFIED_2020 = {"ME": (435072, 360737, 819461)}  # Maine Secretary of State, 2020 general election, certified


def pres2020(code):
    """2020 presidential results (Biden-Trump) by precinct from The New York Times' Upshot (MIT license;
    https://github.com/TheUpshot/presidential-precinct-map-2020), national file saved as
    data/raw/US/nyt_precincts_2020.geojson.gz. Their precinct shapes are mostly generated from voter-file points, so
    votes go through Census blocks like every other race. Maine and Connecticut are by town."""
    from states import STATES
    fips = STATES[code]["fips"]
    src = f"/vsigzip/{ROOT / 'data/raw/US/nyt_precincts_2020.geojson.gz'}"
    prec = gpd.read_file(src, where=f"GEOID LIKE '{fips}%'", engine="pyogrio")
    prec = prec[prec.GEOID.str[:2] == fips].reset_index(drop=True)
    prec["key"] = prec.GEOID.astype(str)
    votes = pd.DataFrame({"key": prec.key, "dem": prec.votes_dem.astype(float), "rep": prec.votes_rep.astype(float),
                          "total": prec.votes_total.astype(float)})
    note = "The New York Times (The Upshot), 2020 precinct results, MIT license"
    if code in CERTIFIED_2020:
        # votes the NYT file leaves out (e.g. statewide overseas ballots) are spread over the state's precincts with a
        # uniform shift, so the statewide totals match the certified count
        cd, cr, ct = CERTIFIED_2020[code]
        oth = (votes.total - votes.dem - votes.rep).clip(lower=0).values
        pd_, pr_, po_ = int(cd - votes.dem.sum()), int(cr - votes.rep.sum()), int(ct - votes.total.sum()) - int(cd - votes.dem.sum()) - int(cr - votes.rep.sum())
        if min(pd_, pr_, po_) >= 0 and pd_ + pr_ + po_ > 0:
            d, r, o = allocate(votes.dem.values, votes.rep.values, oth, pd_, pr_, po_)
            votes["dem"] += d; votes["rep"] += r; votes["total"] += d + r + o
            note += f"; {pd_ + pr_ + po_:,} votes missing from it (statewide ballots) allocated statewide"
    meta = {"label": "President 2020", "dem_name": "Biden", "rep_name": "Trump", "note": note,
            "source": "https://github.com/TheUpshot/presidential-precinct-map-2020"}
    return votes, prec[["key", "geometry"]], "key", meta


# states the NYT 2020 data doesn't cover fully (Alaska: absentee, early and questioned ballots reported by district;
# Michigan: incomplete): VEST's precinct files, whose totals match the certified results
VEST_2020 = {"AK", "MI"}


def vest_pres2020(code):
    """2020 presidential results from the Voting and Election Science Team (VEST), 2020 Precinct-Level Election
    Results, Harvard Dataverse doi:10.7910/DVN/K7760H (CC BY 4.0), file <state>_2020.zip saved in data/raw/US/vest2020/.
    VEST places votes reported for a district or county as a whole into precincts, so the totals match the
    certified results."""
    prec = gpd.read_file(f"zip://{ROOT / 'data/raw/US/vest2020' / f'{code.lower()}_2020.zip'}", engine="pyogrio")
    pre = [c for c in prec.columns if c.startswith("G20PRE")]
    prec["key"] = [f"vest{i}" for i in range(len(prec))]
    votes = pd.DataFrame({"key": prec.key, "dem": prec.G20PREDBID.astype(float), "rep": prec.G20PRERTRU.astype(float),
                          "total": prec[pre].astype(float).sum(axis=1)})
    meta = {"label": "President 2020", "dem_name": "Biden", "rep_name": "Trump",
            "note": "Voting and Election Science Team (VEST), 2020 precinct results, Harvard Dataverse, CC BY 4.0",
            "source": "https://doi.org/10.7910/DVN/K7760H"}
    return votes, prec[["key", "geometry"]], "key", meta


def rdh_pres2020(code):
    """2020 presidential results from the Redistricting Data Hub (used with permission; RDH for every state's 2020
    results, user 2026-12-10): "<State> 2020 General Election Results Disaggregated to the 2020 Block" -- VEST's
    certified-total precinct results, split by RDH over each precinct's 2020 blocks by voting-age population minus
    prison population (their README). Saved by data/build/rdh_pres2020_get.py as
    data/raw/<STATE>/rdh/<st>_2020_gen_2020_blocks.zip. Blocks join the map's precincts by GEOID20 (each block's
    precinct: elections.block_units), so no shapes are matched here. Returns per-unit votes (results already on the
    map's precincts)."""
    import pyogrio
    files = sorted((ROOT / "data/raw" / code / "rdh").glob("*_2020_gen_2020_blocks*.zip"))
    if not files:
        raise SystemExit(f"{code} pres2020: no RDH 2020 block file in data/raw/{code}/rdh/")
    df = pyogrio.read_dataframe(f"zip://{files[0]}", read_geometry=False)
    pre = [c for c in df.columns if c.startswith("G20PRE")]
    if "G20PREDBID" not in pre or "G20PRERTRU" not in pre:
        raise SystemExit(f"{code} pres2020: {files[0].name} has no G20PREDBID / G20PRERTRU")
    bu = block_units(code)[["GEOID20", "pid"]]
    j = df[["GEOID20"] + pre].merge(bu, on="GEOID20", how="left")
    lost = j.pid.isna()
    if lost.any():  # (blocks not in our block file: none expected, both are Census 2020 blocks)
        print(f"warning: {int(lost.sum())} RDH blocks not among the state's blocks "
              f"({int(j.loc[lost, 'G20PREDBID'].sum() + j.loc[lost, 'G20PRERTRU'].sum()):,} two-party votes left out)")
        j = j[~lost]
    per = pd.DataFrame({"pid": j.pid.astype(int), "dem": j.G20PREDBID.astype(float), "rep": j.G20PRERTRU.astype(float),
                        "total": j[pre].astype(float).sum(axis=1)})
    meta = {"label": "President 2020", "dem_name": "Biden", "rep_name": "Trump",
            "note": "Redistricting Data Hub, 2020 General Election Results Disaggregated to the 2020 Block (VEST)",
            "source": "https://redistrictingdatahub.org/"}
    return per, meta


def rdh2026(code, office):
    """2026 U.S. Senate (office "USS") or governor ("GOV") results from the Redistricting Data Hub (user, 2026-12-18):
    "<State> 2026 General Election Results Disaggregated to the 2020 Block", saved as
    data/raw/<STATE>/rdh/<st>_2026_gen_2020_blocks.zip. The Democrat against the Republican; where no Democrat ran, the
    independent with the most votes in the Democrat's place (dem_party "I"). Candidate names from the file's README."""
    import re
    import zipfile
    f = ROOT / "data/raw" / code / "rdh" / f"{code.lower()}_2026_gen_2020_blocks.zip"
    if not f.exists():
        raise SystemExit(f"{code}: no RDH 2026 block file at {f}")
    z = zipfile.ZipFile(f)
    csv_name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
    head = pd.read_csv(z.open(csv_name), nrows=0).columns
    cols = [c for c in head if c.startswith(f"G26{office}")]
    if not cols:
        raise SystemExit(f"{code}: no {office} race in {f.name}")
    df = pd.read_csv(z.open(csv_name), usecols=["GEOID20"] + cols, dtype={"GEOID20": str})
    tot = df[cols].sum()
    rep = [c for c in cols if c[6] == "R"]
    dem = [c for c in cols if c[6] == "D"]
    ind = not dem
    if ind:
        dem = sorted([c for c in cols if c[6] == "I"], key=lambda c: -tot[c])[:1]
    if not rep or not dem:
        raise SystemExit(f"{code} {office}: no two main candidates among {cols}")
    rep, dem = max(rep, key=lambda c: tot[c]), max(dem, key=lambda c: tot[c])
    readme = z.read(next(n for n in z.namelist() if n.lower().startswith("readme"))).decode("utf-8", "replace")

    def name(c):
        m = re.search(rf"^{c}\s+[^\n]*?-:-([^\n]*?)-:-", readme, re.M) or re.search(rf"{c} records votes for ([^\n]*?) for ", readme) \
            or re.search(rf"^{c}\s+[^,\n]*,\s*([^,\n]+),", readme, re.M)  # (Vermont: "Governor, Name, Party, ...")
        full = re.split(r"(?i) and |/", m.group(1))[0].strip() if m else c[7:].title()  # (the governor, not the running mate)
        full = re.sub(r"^(DEM|REP|GRN|UNC|LIB|IND|CON) ", "", full)  # (South Carolina puts the party first)
        return full.split()[-1].rstrip(",").title() if full.split()[-1].lower() not in ("jr.", "sr.", "ii", "iii") else full.split()[-2]

    bu = block_units(code)[["GEOID20", "pid"]]
    j = df.merge(bu, on="GEOID20", how="left")
    lost = j.pid.isna()
    if lost.any():
        print(f"warning: {int(lost.sum())} blocks not among the state's blocks ({int(j.loc[lost, [dem, rep]].sum().sum()):,} votes left out)")
        j = j[~lost]
    per = pd.DataFrame({"pid": j.pid.astype(int), "dem": j[dem].astype(float), "rep": j[rep].astype(float),
                        "total": j[cols].astype(float).sum(axis=1)})
    meta = {"label": f"{'U.S. Senate' if office == 'USS' else 'Governor'} 2026", "dem_name": name(dem), "rep_name": name(rep),
            "note": "Redistricting Data Hub, 2026 General Election Results Disaggregated to the 2020 Block",
            "source": "https://redistrictingdatahub.org/"}
    if ind:
        meta["dem_party"] = "I"
    return per, meta


LOADERS = {("NC", "sen2026"): nc_sen2026, ("MA", "sen2026"): ma_sen2026, ("ME", "sen2026"): me_sen2026}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("state")
    ap.add_argument("election", help="e.g. sen2026")
    a = ap.parse_args()
    out = rdh_pres2020(a.state) if a.election == "pres2020" \
        else LOADERS[(a.state, a.election)]() if (a.state, a.election) in LOADERS \
        else rdh2026(a.state, {"sen2026": "USS", "gov2026": "GOV"}[a.election])
    n = json.loads((WEB_ROOT / a.state / "precincts.json").read_text())["n"]
    if len(out) == 2:  # results already on the map's precincts
        write(a.state, a.election, out[1], out[0], n)
        return
    votes, prec, key, meta = out
    votes = votes.astype({c: float for c in ("dem", "rep", "total")})
    missing = sorted(set(votes[key]) - set(prec[key]))
    if missing:
        print(f"warning: {len(missing)} result precincts have no polygon ({int(votes[votes[key].isin(missing)].total.sum()):,}"
              f" votes): {missing[:10]}; their votes go to the rest of their county pro rata")
        for k in missing:
            county = k.split("|")[0]
            same = votes[key].str.startswith(county + "|") & ~votes[key].isin(missing)
            row = votes[votes[key] == k].iloc[0]
            for c in ("dem", "rep", "total"):
                w = votes.loc[same, "total"] / votes.loc[same, "total"].sum()
                votes.loc[same, c] = votes.loc[same, c] + w * row[c]
        votes = votes[~votes[key].isin(missing)]
    blocks = block_units(a.state)
    per_block, unplaced = to_blocks(blocks, prec, votes, key)
    if unplaced:
        # small precincts holding no block's center point: their votes go to the map precinct nearest their center
        pts = gpd.GeoDataFrame({key: prec[key]}, geometry=prec.geometry.representative_point(), crs=prec.crs)
        pts = pts[pts[key].isin(unplaced)].to_crs(blocks.crs)
        near = gpd.sjoin_nearest(pts, blocks[["pid", "geometry"]], how="left")
        near = near[~near.index.duplicated(keep="first")].set_index(key)
        v = votes.set_index(key)
        extra = pd.DataFrame({"pid": near.loc[unplaced, "pid"].astype(int).values,
                              "dem": v.loc[unplaced, "dem"].values, "rep": v.loc[unplaced, "rep"].values,
                              "total": v.loc[unplaced, "total"].values})
        per_block = pd.concat([per_block, extra], ignore_index=True)
        print(f"{len(unplaced)} small precincts hold no block center; their votes go to the nearest map precinct")
    write(a.state, a.election, meta, per_block, n)


if __name__ == "__main__":
    main()
