"""National layer for the viewer: state outlines with 2024 presidential totals, plus enacted U.S. House
districts (dissolved from precincts) for every state that has been built.

    .venv/bin/python pipeline/build_us.py

Inputs (downloaded once into data/raw/US/, ~210 KB):
  cb_2024_us_state_20m.zip   Census cartographic boundary file (states, 1:20M)
  2024presgeresults.xlsx     FEC "Official 2024 Presidential General Election Results" by state
Outputs (web/public/data/US/):
  states.geojson   one feature per state + DC: abbr, name, fips, dem, rep, total, electoral votes
                   (total and each candidate's), built (precinct data available)
  house.geojson    enacted U.S. House districts of built states: state, district, dem, rep, total
"""

import json
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw/US"
WEB = ROOT / "web/public/data"
OUT = WEB / "US"
SOURCES = {
    "cb_2024_us_state_20m.zip": "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_20m.zip",
    "2024presgeresults.xlsx": "https://www.fec.gov/resources/cms-content/documents/2024presgeresults.xlsx",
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


def house_districts(code):
    """Enacted U.S. House districts of a built state, dissolved from its precinct tiles."""
    p = json.loads((WEB / code / "precincts.json").read_text())
    enacted = json.loads((WEB / code / "enacted.json").read_text())
    ch = enacted.get("congress")
    if ch is None:
        return None
    g = gpd.read_file(ROOT / "data/build" / code / "tiles_precincts.geojsonl")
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


def main():
    fetch()
    res = fec_results()
    st = gpd.read_file(f"zip://{RAW / 'cb_2024_us_state_20m.zip'}").to_crs(4326)
    st = st[st["STUSPS"].isin(res.keys())].copy()
    built = sorted(c.name for c in WEB.iterdir() if (c / "precincts.json").exists())
    st["geometry"] = st.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
    feats = []
    for _, r in st.sort_values("STUSPS").iterrows():
        fips = int(r["STATEFP"])
        props = {"abbr": r["STUSPS"], "name": r["NAME"], "fips": fips, **res[r["STUSPS"]],
                 "built": r["STUSPS"] in built}
        feats.append({"type": "Feature", "id": fips, "properties": props,
                      "geometry": json.loads(gpd.GeoSeries([r.geometry]).to_json())["features"][0]["geometry"]})
    OUT.mkdir(parents=True, exist_ok=True)
    write(OUT / "states.geojson", {"type": "FeatureCollection", "features": feats})
    parts = [d for d in (house_districts(c) for c in built) if d is not None]
    hfeats = []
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
    main()
