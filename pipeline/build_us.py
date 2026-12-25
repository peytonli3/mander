"""National layer for the viewer: state outlines with 2024 presidential totals, plus enacted U.S. House
districts (dissolved from precincts) for every state that has been built.

    .venv/bin/python pipeline/build_us.py
    .venv/bin/python pipeline/build_us.py --add-2020   (only add the 2020 fields to the existing states.geojson)
    .venv/bin/python pipeline/build_us.py --add-vap    (only add the voting-age population fields to it)

Inputs (downloaded once into data/raw/US/, ~210 KB):
  cb_2024_us_state_20m.zip   Census cartographic boundary file (states, 1:20M)
  2024presgeresults.xlsx     FEC "Official 2024 Presidential General Election Results" by state
  federalelections2020.xlsx  FEC "Federal Elections 2020", table 2 (electoral and popular vote by state)
Outputs (web/public/data/US/):
  states.geojson   one feature per state + DC: abbr, name, fips, dem, rep, total, electoral votes
                   (total and each candidate's), built (precinct data available); the same for 2020 as
                   dem20, rep20, total20, ev20, ev_dem20, ev_rep20 (2020's own electoral votes, 2010 census);
                   voting-age population by group (vap, white, hisp, black, asian, native, pacific: Census 2020
                   P.L. 94-171, summed from each state's demographics.json) for the racial data view
  house.geojson    enacted U.S. House districts of built states: state, district, dem, rep, total
"""

import limits  # noqa: F401  (memory cap: first, before anything heavy loads)
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw/US"
WEB = ROOT / ("data/trial" if os.environ.get("MANDER_TRIAL") == "1" else "web/public/data")  # (trial: 2026-12-22)
OUT = WEB / "US"
SOURCES = {
    "cb_2024_us_state_20m.zip": "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_20m.zip",
    "2024presgeresults.xlsx": "https://www.fec.gov/resources/cms-content/documents/2024presgeresults.xlsx",
    "federalelections2020.xlsx": "https://www.fec.gov/resources/cms-content/documents/federalelections2020.xlsx",
}
SIMPLIFY_DEG = 0.004  # ~400 m: plenty for a national/neighbor overview
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def fetch():
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        if not (RAW / name).exists():
            print(f"downloading {url}")
            urllib.request.urlretrieve(url, RAW / name)


def fec_results(path=None):
    """{abbr: {dem, rep, total, ev, ev_dem, ev_rep}} from the FEC workbook (read as XML; no extra deps)."""
    z = zipfile.ZipFile(path or RAW / "2024presgeresults.xlsx")
    strings = ["".join(t.itertext()) for t in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)]
    rows = []
    for r in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{{{NS['m']}}}row"):
        vals = {}
        for c in r.findall("m:c", NS):
            v = c.find("m:v", NS)
            col = "".join(ch for ch in c.get("r") if ch.isalpha())
            vals[col] = None if v is None else (strings[int(v.text)] if c.get("t") == "s" else v.text)
        rows.append(vals)
    header = rows[0]
    col = {name: k for k, name in header.items()}
    num = lambda row, name: int(float(row.get(col[name]) or 0))  # noqa: E731
    out = {}
    for row in rows[1:]:
        abbr = row.get("A")
        if not abbr or len(abbr) != 2:
            continue
        out[abbr] = {"dem": num(row, "HARRIS"), "rep": num(row, "TRUMP"), "total": num(row, "TOTAL VOTES"),
                     "ev": num(row, "ELECTORAL VOTES"), "ev_dem": num(row, "ELECTORAL VOTE: HARRIS (D)"),
                     "ev_rep": num(row, "ELECTORAL VOTE: TRUMP (R)")}
    assert len(out) == 51, len(out)
    assert sum(v["ev"] for v in out.values()) == 538
    return out


def fec_results_2020(path=None):
    """{abbr: {dem20, rep20, total20, ev20, ev_dem20, ev_rep20}} from the FEC's Federal Elections 2020, table 2
    (sheet 3: state, electoral votes Biden / Trump, popular vote Biden / Trump / others / total). Electoral votes
    are 2020's own (2010 census apportionment), Maine and Nebraska as cast."""
    z = zipfile.ZipFile(path or RAW / "federalelections2020.xlsx")
    strings = ["".join(t.itertext()) for t in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)]
    out = {}
    for r in ET.fromstring(z.read("xl/worksheets/sheet3.xml")).iter(f"{{{NS['m']}}}row"):
        v = {}
        for c in r.findall("m:c", NS):
            x = c.find("m:v", NS)
            col = "".join(ch for ch in c.get("r") if ch.isalpha())
            v[col] = None if x is None else (strings[int(x.text)] if c.get("t") == "s" else x.text)
        a = (v.get("A") or "").strip().rstrip("*")  # (Maine and Nebraska: "ME*", "NE*")
        if len(a) == 2 and a.isupper() and v.get("D"):
            n = lambda k: int(float(v.get(k) or 0))  # noqa: E731
            out[a] = {"dem20": n("D"), "rep20": n("E"), "total20": n("G"), "ev20": n("B") + n("C"),
                      "ev_dem20": n("B"), "ev_rep20": n("C")}
    assert len(out) == 51, len(out)
    assert sum(v["ev20"] for v in out.values()) == 538
    assert sum(v["ev_dem20"] for v in out.values()) == 306, "2020: Biden 306 electoral votes"
    return out


def add_2020():
    """Add the 2020 fields to the existing states.geojson (shapes and every other field unchanged)."""
    path = OUT / "states.geojson"
    fc = json.loads(path.read_text())
    r20 = fec_results_2020()
    for f in fc["features"]:
        f["properties"].update(r20[f["properties"]["abbr"]])
    path.write_text(json.dumps(fc, separators=(",", ":")))
    print(f"added 2020 results to {path}")


VAP_KEYS = ("vap", "white", "hisp", "black", "asian", "native", "pacific")


def state_vap(code):
    """{vap, white, ...} statewide, summed from the state's demographics.json ({} where it has none)."""
    f = WEB / code / "demographics.json"
    if not f.exists():
        return {}
    d = json.loads(f.read_text())
    return {k: int(sum(d[k])) for k in VAP_KEYS}


def add_extra():
    """(user, 2026-12-22) The extra views' statewide sums (each state's census_extra.json, one-element lists) for the
    national screen's whole-state hovers and statewide fill: <WEB>/US/states_extra.json, {abbr: sums}. With
    MANDER_TRIAL=1, from the trial folders (the viewer reads it from data-trial/US in ?trial view)."""
    out = {}
    for x in sorted(WEB.glob("*/census_extra.json")):
        e = json.loads(x.read_text())
        ex = {k: [round(float(sum(v)), 3)] for k, v in e.items() if isinstance(v, list) and v and not isinstance(v[0], list)
              and k != "income_brackets_k"}
        ex["inc"] = [[round(float(sum(b)), 3)] for b in e.get("inc", [])]  # (16 brackets, each one value per precinct)
        ex["income_brackets_k"] = e["income_brackets_k"]
        out[x.parent.name] = ex
    (WEB / "US").mkdir(exist_ok=True)
    (WEB / "US" / "states_extra.json").write_text(json.dumps(out, separators=(",", ":")))
    print(f"wrote {WEB / 'US' / 'states_extra.json'}: {len(out)} states")


def add_vap():
    """Add each state's voting-age population by group to the existing states.geojson (nothing else changes)."""
    path = OUT / "states.geojson"
    fc = json.loads(path.read_text())
    missing = []
    for f in fc["features"]:
        v = state_vap(f["properties"]["abbr"])
        if not v:
            missing.append(f["properties"]["abbr"])
        f["properties"].update(v)
    path.write_text(json.dumps(fc, separators=(",", ":")))
    print(f"added voting-age population to {path}; no demographics.json for: {missing or 'none'}")


def tiles(code):
    """The state's precinct shapes: its own folder's (a state rebuilt on trial has its own units), else the live build's."""
    own = WEB / code / "tiles_precincts.geojsonl"
    return own if own.exists() else ROOT / "data/build" / code / "tiles_precincts.geojsonl"


def kept_house(built):
    """{state: its features in house.geojson} for the states whose shapes, votes and enacted map haven't changed since it was
    written: dissolving every state took ~40 minutes and 3 GB after every search round (2026-12-24)."""
    f = OUT / "house.geojson"
    if not f.exists():
        return {}
    t, by = f.stat().st_mtime, {}
    for x in json.loads(f.read_text())["features"]:
        by.setdefault(x["properties"]["state"], []).append(x)
    # (the live build's shapes were used for every state until 2026-12-24: states with units of their own are made once more)
    return {c: by[c] for c in built if c in by and all(
        q.stat().st_mtime < t for q in (WEB / c / "precincts.json", WEB / c / "enacted.json", tiles(c)))
        and len(by[c]) == len(set(json.loads((WEB / c / "enacted.json").read_text())["congress"]["district"]) - {0})}


def house_districts(code):
    """Enacted U.S. House districts of a built state, dissolved from its precinct tiles."""
    p = json.loads((WEB / code / "precincts.json").read_text())
    enacted = json.loads((WEB / code / "enacted.json").read_text())
    ch = enacted.get("congress")
    if ch is None:
        return None
    g = gpd.read_file(tiles(code))
    dist = np.array(ch["district"])
    g["district"] = dist[g["pid"].to_numpy()]
    g["geometry"] = g.geometry.make_valid().buffer(0)  # tile shapes have tiny self-intersections
    d = g.dissolve("district").reset_index()[["district", "geometry"]]
    for key in ("dem", "rep", "total"):
        d[key] = [int(np.array(p[key])[dist == k].sum()) for k in d["district"]]
    d["state"] = code
    # close slivers/pinholes left between precincts, then simplify like the states
    d["geometry"] = d.geometry.buffer(0.0003).buffer(-0.0003).simplify(0.0003, preserve_topology=True)
    return d


def state_outline(code):
    """A state's outline from its own precinct shapes (user, 2026-12-14: so neighboring states line up with the open
    state's precincts), closed and simplified like the House districts."""
    g = gpd.read_file(ROOT / "data/build" / code / "tiles_precincts.geojsonl")
    u = g.geometry.make_valid().buffer(0).union_all()
    return u.buffer(0.0003).buffer(-0.0003).simplify(0.0003, preserve_topology=True)


def add_outlines():
    """Each built state's outline from its precincts (cached in data/build/state_outlines.geojson), served as map
    tiles: data/US/states.pmtiles, layer "states", feature id = state FIPS, property abbr (user, 2026-12-14: tiles,
    so the detail loads only where and when needed; one file of every outline was 16 MB). states.geojson keeps the
    Census shapes and every number; the map draws the states from the tiles."""
    import shutil
    import subprocess
    cache = ROOT / "data/build/state_outlines.geojson"
    fc = json.loads(cache.read_text()) if cache.exists() else {"type": "FeatureCollection", "features": []}
    have = {f["properties"]["abbr"] for f in fc["features"]}
    for f in json.loads((OUT / "states.geojson").read_text())["features"]:
        code = f["properties"]["abbr"]
        if code in have:
            continue
        built = (ROOT / "data/build" / code / "tiles_precincts.geojsonl").exists()
        geom = json.loads(gpd.GeoSeries([state_outline(code)]).to_json())["features"][0]["geometry"] if built \
            else f["geometry"]  # (no build: the Census shape)
        fc["features"].append({"type": "Feature", "properties": {"abbr": code, "fips": f["id"]}, "geometry": geom})
        print(f"{code}: outline {'from precincts' if built else '(Census)'}", flush=True)
    cache.write_text(json.dumps(fc))
    tip = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    subprocess.run([tip, "-o", str(OUT / "states.pmtiles"), "--force", "-l", "states", "-Z", "0", "-z", "12",
                    "--use-attribute-for-id=fips", "--detect-shared-borders", "--no-feature-limit",
                    "--no-tile-size-limit", "--no-tiny-polygon-reduction", "--quiet", str(cache)], check=True)
    print(f"wrote {OUT / 'states.pmtiles'} ({(OUT / 'states.pmtiles').stat().st_size / 1e6:.1f} MB)")


def main():
    fetch()
    res = fec_results()
    r20 = fec_results_2020()
    st = gpd.read_file(f"zip://{RAW / 'cb_2024_us_state_20m.zip'}").to_crs(4326)
    st = st[st["STUSPS"].isin(res.keys())].copy()
    built = sorted(c.name for c in WEB.iterdir() if (c / "precincts.json").exists())
    st["geometry"] = st.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
    feats = []
    for _, r in st.sort_values("STUSPS").iterrows():
        fips = int(r["STATEFP"])
        props = {"abbr": r["STUSPS"], "name": r["NAME"], "fips": fips, **res[r["STUSPS"]], **r20[r["STUSPS"]], **state_vap(r["STUSPS"]),
                 "built": r["STUSPS"] in built}
        feats.append({"type": "Feature", "id": fips, "properties": props,
                      "geometry": json.loads(gpd.GeoSeries([r.geometry]).to_json())["features"][0]["geometry"]})
    OUT.mkdir(parents=True, exist_ok=True)
    write(OUT / "states.geojson", {"type": "FeatureCollection", "features": feats})
    add_outlines()
    kept = kept_house(built)
    parts = [d for d in (house_districts(c) for c in built if c not in kept) if d is not None]
    hfeats = [x for c in kept for x in kept[c]]
    for d in parts:
        for _, r in d.iterrows():
            fid = int(st.loc[st["STUSPS"] == r["state"], "STATEFP"].iloc[0]) * 100 + int(r["district"])
            hfeats.append({"type": "Feature", "id": fid,
                           "properties": {"state": r["state"], "district": int(r["district"]),
                                          "dem": r["dem"], "rep": r["rep"], "total": r["total"]},
                           "geometry": json.loads(gpd.GeoSeries([r.geometry]).to_json())["features"][0]["geometry"]})
    write(OUT / "house.geojson", {"type": "FeatureCollection", "features": hfeats})
    print(f"states: {len(feats)} ({', '.join(built)} built); house districts: {len(hfeats)}")


def write(path, obj):
    def rnd(x):  # 4 decimals (~10 m) is far below the simplification tolerance
        if isinstance(x, float):
            return round(x, 4)
        if isinstance(x, list):
            return [rnd(v) for v in x]
        if isinstance(x, dict):
            return {k: rnd(v) for k, v in x.items()}
        return x
    path.write_text(json.dumps(rnd(obj), separators=(",", ":")))
    print(f"wrote {path} ({path.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    import sys
    if "--outlines" in sys.argv[1:]:
        add_outlines()
    elif "--add-extra" in sys.argv[1:]:
        add_extra()
    elif "--add-2020" in sys.argv[1:] or "--add-vap" in sys.argv[1:]:
        if "--add-2020" in sys.argv[1:]:
            add_2020()
        if "--add-vap" in sys.argv[1:]:
            add_vap()
    else:
        main()
