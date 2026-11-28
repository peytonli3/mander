"""Build all static data for one state.

    .venv/bin/python pipeline/build_state.py NC

Downloads raw inputs (cached in data/raw/<STATE>/), builds intermediate files in
data/build/<STATE>/, validates, and only if validation passes writes the served
files to web/public/data/<STATE>/.
"""

import gzip
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).parent))
from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# Adjacency tuning (meters). Precinct shapes come from many county sources and
# contain small gaps/overlaps, so boundaries are matched within a tolerance.
SNAP_TOL = 2.0        # boundary of A within this distance of B counts as shared
MIN_SHARED = 10.0     # shorter contacts are treated as corner/point contacts (not rook)


class Log:
    def __init__(self, path):
        self.f = open(path, "w")

    def __call__(self, *args):
        msg = " ".join(str(a) for a in args)
        print(msg, flush=True)
        self.f.write(msg + "\n")


# ---------------------------------------------------------------- download

def fetch(url, dest):
    if dest.exists():
        return dest
    print(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (redistricting-sim pipeline)"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.rename(dest)
    return dest


def download_all(st, raw):
    s = st["sources"]
    files = {
        "precincts": fetch(s["precincts"], raw / "precincts.geojson.gz"),
        "blocks": fetch(s["blocks"], raw / "blocks.zip"),
        "counties": fetch(s["counties"], raw / "counties.txt"),
        "official": fetch(s["official_results"], raw / ("official_results" + Path(s["official_results"]).suffix)),
    }
    for ch, c in st["chambers"].items():
        files[f"baf_{ch}"] = fetch(c["baf"], raw / f"baf_{ch}.zip")
    return files


# ---------------------------------------------------------------- official totals (state-specific parsers)

def official_totals_fec(path, code):
    """FEC "Official 2024 Presidential General Election Results" workbook (one row per state)."""
    from build_us import fec_results  # noqa: PLC0415 (reads the .xlsx as XML; no extra deps)
    r = fec_results(path)[code]
    return r["dem"], r["rep"]


def official_totals_ncsbe(path, code=None):
    df = pd.read_csv(path, sep="\t", dtype=str, compression="zip")
    df = df[df["Contest Name"] == "US PRESIDENT"]
    v = df["Total Votes"].astype(int)
    dem = int(v[df["Choice"].str.contains("Harris")].sum())
    rep = int(v[df["Choice"].str.contains("Trump")].sum())
    return dem, rep


OFFICIAL_PARSERS = {"ncsbe": official_totals_ncsbe, "fec": official_totals_fec}


# ---------------------------------------------------------------- steps

def load_precincts(path, crs, swaps, log):
    g = gpd.read_file(f"/vsigzip/{path}")
    log(f"NYT precincts: {len(g)} features; official_boundary=True for {int(g.official_boundary.sum())}")
    g = g.sort_values("GEOID").reset_index(drop=True)
    cols = ["votes_dem", "votes_rep", "votes_total"]
    for x, y in swaps:
        ix, iy = g.index[g.GEOID == x], g.index[g.GEOID == y]
        if len(ix) != 1 or len(iy) != 1:
            raise SystemExit(f"FAIL: vote swap {x}<->{y}: GEOID not found")
        g.loc[ix, cols], g.loc[iy, cols] = g.loc[iy, cols].values, g.loc[ix, cols].values
        log(f"correction: swapped vote columns of {x} and {y} (NYT data error; see states.py)")
    g = g.to_crs(crs)
    n_invalid = int((~g.is_valid).sum())
    geoms = shapely.make_valid(g.geometry.values)
    # keep polygonal parts only
    geoms = np.array([_polygonal(x) for x in geoms], dtype=object)
    # Resolve overlaps: an area claimed by several precincts goes to the lowest pid.
    tree = shapely.STRtree(geoms)
    a, b = tree.query(geoms, predicate="intersects")
    m = a < b
    a, b = a[m], b[m]
    inter = shapely.intersection(geoms[a], geoms[b])
    ov_area = shapely.area(inter)
    big = ov_area > 1.0
    n_overlap, total_overlap = int(big.sum()), float(ov_area[big].sum())
    for j in np.unique(b[big]):
        lower = a[(b == j) & big]
        geoms[j] = _polygonal(shapely.make_valid(shapely.difference(geoms[j], shapely.union_all(geoms[lower]))))
    log(f"geometry repair: {n_invalid} invalid shapes fixed; {n_overlap} overlapping pairs resolved "
        f"({total_overlap / 1e6:.3f} km² total, assigned to lower pid)")
    empty = shapely.is_empty(geoms)
    if empty.any():
        raise SystemExit(f"FAIL: {empty.sum()} precincts became empty during overlap resolution")
    g = gpd.GeoDataFrame(
        {
            "pid": np.arange(len(g)),
            "geoid": g.GEOID.values,
            "county": g.GEOID.str[:5].values,
            "dem": g.votes_dem.astype(int).values,
            "rep": g.votes_rep.astype(int).values,
            "total": g.votes_total.astype(int).values,
        },
        geometry=geoms,
        crs=crs,
    )
    return g


def _polygonal(geom):
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [p for p in shapely.get_parts(geom) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else shapely.Polygon()


def load_blocks(path, crs, log):
    b = gpd.read_file(f"zip://{path}", columns=["GEOID20", "POP20", "ALAND20"], engine="pyogrio")
    b = b.to_crs(crs)
    b["POP20"] = b.POP20.astype(int)
    log(f"Census blocks: {len(b)} blocks, POP20 total {b.POP20.sum():,}")
    return b


def assign_blocks(blocks, prec, log):
    pts = gpd.GeoDataFrame(
        blocks[["GEOID20", "POP20", "ALAND20"]],
        geometry=blocks.geometry.representative_point(),
        crs=blocks.crs,
    )
    j = gpd.sjoin(pts, prec[["pid", "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]  # overlaps were removed; guard anyway
    miss = j.pid.isna()
    log(f"blocks inside a precinct: {int((~miss).sum())}; outside any precinct: {int(miss.sum())} "
        f"(population {int(j.loc[miss, 'POP20'].sum()):,})")
    if miss.any():
        near = gpd.sjoin_nearest(pts.loc[miss], prec[["pid", "geometry"]], how="left")
        near = near[~near.index.duplicated(keep="first")]
        j.loc[miss, "pid"] = near.pid
        top = j.loc[miss].sort_values("POP20", ascending=False).head(5)
        for _, r in top.iterrows():
            log(f"    unmatched block {r.GEOID20} pop {r.POP20} -> nearest pid {int(r.pid)}")
    j["pid"] = j.pid.astype(int)
    return j[["GEOID20", "POP20", "ALAND20", "pid"]]


def shapes_from_blocks(prec, blocks, bl, log, fill_holes=False):
    """Rebuild each precinct's shape as the union of the land blocks assigned to it (votes unchanged).

    Some precinct files (NYT New York City) leave gaps along streets, highways and parks, so true
    neighbors don't touch and the land between them belongs to no precinct. Census blocks tile all land
    exactly, so the rebuilt precincts do too: only open water separates them."""
    land = (bl.ALAND20 > 0).values
    g = gpd.GeoDataFrame({"pid": bl.pid.values[land]}, geometry=blocks.geometry.values[land], crs=blocks.crs)
    d = g.dissolve("pid")
    geoms = prec.geometry.values.copy()
    geoms[d.index.values] = d.geometry.values
    rebuilt = np.zeros(len(prec), dtype=bool)
    rebuilt[d.index.values] = True
    # precincts that got no land block keep their own shape, minus anything now covered by others
    keep = np.where(~rebuilt)[0]
    if len(keep):
        tree = shapely.STRtree(geoms[rebuilt])
        idx = np.where(rebuilt)[0]
        for i in keep:
            hit = idx[tree.query(geoms[i], predicate="intersects")]
            if len(hit):
                rest = _polygonal(shapely.make_valid(shapely.difference(geoms[i], shapely.union_all(geoms[hit]))))
                geoms[i] = rest if not rest.is_empty else geoms[i]
    geoms = np.array([_polygonal(shapely.make_valid(x)) for x in geoms], dtype=object)
    if fill_holes:
        # lakes and ponds (water blocks) leave holes inside precincts: fill each precinct's holes, except
        # where another precinct sits inside one (an enclave keeps its own shape)
        filled = np.array([shapely.union_all([shapely.Polygon(p.exterior) for p in shapely.get_parts(x)])
                           if not x.is_empty else x for x in geoms], dtype=object)
        tree = shapely.STRtree(geoms)
        a_idx, b_idx = tree.query(filled, predicate="intersects")
        others = {}
        for i, j in zip(a_idx.tolist(), b_idx.tolist()):
            if i != j:
                others.setdefault(i, []).append(j)
        n_filled = 0
        for i in range(len(geoms)):
            if shapely.area(filled[i]) - shapely.area(geoms[i]) < 1.0:
                continue
            g = filled[i]
            if i in others:
                g = shapely.difference(g, shapely.union_all(geoms[others[i]]))
            g = _polygonal(shapely.make_valid(g))
            if not g.is_empty:
                geoms[i] = g
                n_filled += 1
        log(f"filled lake/pond holes inside {n_filled} precincts")
    log(f"precinct shapes rebuilt from Census land blocks: {int(rebuilt.sum())}; "
        f"{len(keep)} precincts without land blocks keep their own shape")
    out = prec.copy()
    out["geometry"] = geoms
    return out


def build_adjacency(prec, log):
    geoms = prec.geometry.values
    tree = shapely.STRtree(geoms)
    a, b = tree.query(geoms, predicate="dwithin", distance=SNAP_TOL)
    m = a < b
    a, b = a[m], b[m]
    bnd = shapely.boundary(geoms)
    buf = shapely.buffer(geoms, SNAP_TOL)
    lab = shapely.length(shapely.intersection(bnd[a], buf[b]))
    lba = shapely.length(shapely.intersection(bnd[b], buf[a]))
    shared = (lab + lba) / 2
    keep = shared >= MIN_SHARED
    log(f"adjacency: {len(a)} candidate pairs within {SNAP_TOL} m; {int(keep.sum())} rook edges "
        f"(shared >= {MIN_SHARED} m); {int((~keep).sum())} corner/point contacts dropped")
    edges = list(zip(a[keep].tolist(), b[keep].tolist(), shared[keep].tolist()))
    # Line geometry of each shared boundary (A's side), drawn as district lines in the viewer.
    edge_geoms = shapely.line_merge(shapely.intersection(bnd[a[keep]], buf[b[keep]]))
    perim = shapely.length(bnd)
    shared_sum = np.zeros(len(prec))
    np.add.at(shared_sum, a[keep], shared[keep])
    np.add.at(shared_sum, b[keep], shared[keep])
    outer = np.clip(perim - shared_sum, 0, None)
    return edges, edge_geoms, outer


LAND_CLOSE = 40.0  # m: gaps between precincts narrower than 80 m count as land (streets), not water


def add_water_edges(prec, edges, max_gap, log, land_close=None):
    """Water contiguity: connect precincts that face each other across water (no other precinct in
    between) within max_gap meters. These edges have no shared boundary (length 0, like synthetic ones)."""
    geoms = prec.geometry.values
    tree = shapely.STRtree(geoms)
    a, b = tree.query(geoms, predicate="dwithin", distance=max_gap)
    m = a < b
    a, b = a[m], b[m]
    have = {(x, y) for x, y, _ in edges}
    cand = [(x, y) for x, y in zip(a.tolist(), b.tolist()) if (x, y) not in have]
    if not cand:
        return edges, []
    ca, cb = np.array(cand).T
    lines = shapely.shortest_line(geoms[ca], geoms[cb])
    # the connecting line may not pass through any other precinct (shrunk 1 m so touching ends don't count)
    inner = shapely.buffer(geoms, -1.0)
    li, gi = shapely.STRtree(inner).query(lines, predicate="intersects")
    blocked = np.zeros(len(lines), dtype=bool)
    other = (gi != ca[li]) & (gi != cb[li])
    blocked[li[other]] = True
    # ...and must mostly cross water, not land: precinct shapes leave thin gaps along streets, and a
    # line threading down a street gap passes no precinct but is not a water crossing. Sample points
    # along each line; a point within LAND_CLOSE of any precinct is on land (a street gap), farther
    # away it is open water. Most of the samples must be water.
    fr = np.linspace(0.1, 0.9, 9)
    pts = shapely.line_interpolate_point(np.repeat(lines, len(fr)), np.tile(fr, len(lines)), normalized=True)
    pi, _ = tree.query(pts, predicate="dwithin", distance=land_close or LAND_CLOSE)
    near = np.zeros(len(pts), dtype=bool)
    near[pi] = True
    wet = (~near).reshape(len(lines), len(fr)).mean(axis=1) >= 0.5
    log(f"water contiguity: {int((~blocked).sum())} candidate lines pass no other precinct; "
        f"{int((~blocked & ~wet).sum())} rejected as crossing land (street gaps)")
    keep = ~blocked & wet
    water = [(int(x), int(y), 0.0) for x, y in zip(ca[keep], cb[keep])]
    gaps = shapely.length(lines[keep])
    log(f"water contiguity: {len(water)} edges across water gaps up to {max_gap:,.0f} m "
        f"(median gap {np.median(gaps) if len(gaps) else 0:,.0f} m)")
    return edges + water, water


def connect_components(prec, edges, log):
    G = nx.Graph()
    G.add_nodes_from(range(len(prec)))
    G.add_edges_from((a, b) for a, b, _ in edges)
    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    log(f"connected components before fix: {len(comps)}")
    geoms = prec.geometry.values
    synthetic = []
    while len(comps) > 1:
        comp = comps[-1]
        inside = np.array(sorted(comp))
        outside = np.setdiff1d(np.arange(len(prec)), inside)
        tree = shapely.STRtree(geoms[outside])
        best = None
        for i in inside:
            k = tree.nearest(geoms[i])
            d = shapely.distance(geoms[i], geoms[outside[k]])
            if best is None or d < best[2]:
                best = (int(i), int(outside[k]), float(d))
        i, k, d = best
        synthetic.append((min(i, k), max(i, k), 0.0))
        G.add_edge(i, k)
        log(f"    synthetic edge: component of {len(comp)} precinct(s) [{prec.geoid[i]}] -> "
            f"{prec.geoid[k]} (gap {d:,.0f} m)")
        comps = sorted(nx.connected_components(G), key=len, reverse=True)
    return edges + synthetic, synthetic, G


def connect_enacted(prec, edges, G, enacted, log):
    """Enacted plans are legally contiguous, so each one shows connections the state accepts. Join every
    detached piece of an enacted district to the rest of it at the closest pair of precincts (an edge with
    no shared boundary, like water and synthetic edges)."""
    geoms = prec.geometry.values
    added = []
    for ch, a in enacted.items():
        for d in np.unique(a):
            comps = sorted(nx.connected_components(G.subgraph(np.where(a == d)[0].tolist())), key=len, reverse=True)
            for comp in comps[1:]:
                main = np.array(sorted(comps[0]))
                tree = shapely.STRtree(geoms[main])
                best = None
                for i in sorted(comp):
                    k = tree.nearest(geoms[i])
                    dist = shapely.distance(geoms[i], geoms[main[k]])
                    if best is None or dist < best[2]:
                        best = (int(i), int(main[k]), float(dist))
                i, k, dist = best
                G.add_edge(i, k)
                added.append((min(i, k), max(i, k), 0.0))
                comps[0] = comps[0] | comp
                log(f"    enacted contiguity ({ch} {d}): {len(comp)} precinct(s) [{prec.geoid[i]}] -> "
                    f"{prec.geoid[k]} (gap {dist:,.0f} m)")
    log(f"enacted-plan contiguity: {len(added)} edges added")
    return edges + added


def read_baf(path, member=None):
    """Block assignment file: (block GEOID, district number). `member`: regex picking the state's file
    inside a multi-state zip (Census block equivalency files). Census marks blocks outside every district
    (water) with Z's; they are dropped (zero population) and their precincts fall back to their other
    blocks or to a neighbor."""
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))]
        if member:
            names = [n for n in names if re.search(member, n)]
        if len(names) != 1:
            raise SystemExit(f"FAIL: {path.name}: expected one block assignment file, found {names}")
        df = pd.read_csv(z.open(names[0]), dtype=str, encoding="utf-8-sig", sep=None, engine="python")
    df = df.iloc[:, :2]
    df.columns = ["block", "district"]
    df = df[~df.district.str.fullmatch(r"Z+")]
    # numeric district codes, possibly with a letter prefix (Massachusetts Senate: "D01".."D40")
    df["district"] = df.district.str.extract(r"(\d+)$", expand=False).astype(int)
    return df


def assign_districts(bl, prec, files, st, outdir, log):
    out = {}
    n = len(prec)
    for ch, c in st["chambers"].items():
        baf = read_baf(files[f"baf_{ch}"], c.get("baf_member"))
        d = bl.merge(baf, left_on="GEOID20", right_on="block", how="left")
        miss = d.district.isna()
        if miss.any() and int(d.loc[miss, "POP20"].sum()) > 0:
            raise SystemExit(f"FAIL: {int(miss.sum())} populated blocks missing from {ch} block assignment file")
        d = d[~miss]  # unpopulated water blocks outside every district
        # Majority by population; ties and zero-population precincts fall back to land area.
        agg = d.groupby(["pid", "district"]).agg(pop=("POP20", "sum"), area=("ALAND20", "sum")).reset_index()
        agg = agg.sort_values(["pid", "pop", "area"], ascending=[True, False, False])
        best = agg.drop_duplicates("pid").set_index("pid")
        assign = np.full(n, -1, dtype=int)
        assign[best.index.values] = best.district.values
        noblock = np.where(assign < 0)[0]
        if len(noblock):
            # filled in by main() from graph neighbors
            out.setdefault("_noblock", set()).update(noblock.tolist())
        tot = agg.groupby("pid")["pop"].sum()
        maj = best["pop"]
        split = agg.groupby("pid").district.nunique()
        split_pids = split[split > 1].index
        split_pop_out = (tot - maj).loc[split_pids]
        rows = pd.DataFrame({
            "geoid": prec.geoid.values[split_pids],
            "pop": tot.loc[split_pids].values,
            "pop_outside_majority": split_pop_out.values,
            "districts": [";".join(map(str, sorted(agg.loc[agg.pid == p, "district"]))) for p in split_pids],
        }).sort_values("pop_outside_majority", ascending=False)
        rows.to_csv(outdir / f"split_precincts_{ch}.csv", index=False)
        log(f"{ch}: {len(split_pids)} precincts split between districts; "
            f"{int(split_pop_out.sum()):,} people ({split_pop_out.sum() / tot.sum():.2%}) assigned away from "
            f"their enacted district (list: {(outdir / f'split_precincts_{ch}.csv').relative_to(ROOT)})")
        out[ch] = assign
    return out


# ---------------------------------------------------------------- outputs

def _write_geojsonl(path, key, ids, geoms):
    with open(path, "w") as f:
        for i, geom in zip(ids, geoms):
            if geom is None or geom.is_empty:
                continue
            f.write(json.dumps({"type": "Feature", "properties": {key: int(i)},
                                "geometry": shapely.geometry.mapping(geom)}) + "\n")


def write_tiles(prec, edge_geoms, outdir, pmtiles_path, log):
    """Layers: precincts (attribute pid), edges (attribute eid = index into graph.json), outline.

    Ids are attributes, not MVT feature ids: an MVT id of 0 is indistinguishable from "no id",
    which would make pid 0 unreachable. The viewer uses MapLibre's promoteId instead.
    """
    crs = prec.crs
    to4326 = lambda geoms: gpd.GeoSeries(geoms, crs=crs).to_crs(4326).values
    layers = {
        "precincts": ("pid", prec.pid.values, to4326(prec.geometry.values)),
        "edges": ("eid", np.arange(len(edge_geoms)), to4326(edge_geoms)),
        # exterior rings only: slivers between precincts leave tiny interior holes in the union
        "outline": ("part", [0], to4326([shapely.MultiLineString([
            p.exterior for p in shapely.get_parts(shapely.union_all(prec.geometry.values))])])),
    }
    args = []
    for name, (key, ids, geoms) in layers.items():
        src = outdir / f"tiles_{name}.geojsonl"
        _write_geojsonl(src, key, ids, geoms)
        args += ["-L", f"{name}:{src}"]
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    cmd = [tippecanoe, "-o", str(pmtiles_path), "--force",
           "-Z", "4", "-z", "12", "--detect-shared-borders", "--no-feature-limit",
           "--no-tile-size-limit", "--no-tiny-polygon-reduction",
           "-P", "--quiet", *args]
    subprocess.run(cmd, check=True)
    log(f"tiles: {pmtiles_path.name} {pmtiles_path.stat().st_size / 1e6:.1f} MB "
        f"(layers: precincts, edges [{len(edge_geoms)}], outline)")


def r1(x):
    return [round(float(v), 1) for v in x]


# ---------------------------------------------------------------- main

def main(code):
    st = STATES[code]
    raw = ROOT / "data/raw" / code
    build = ROOT / "data/build" / code
    web = ROOT / "web/public/data" / code
    for p in (raw, build):
        p.mkdir(parents=True, exist_ok=True)
    log = Log(build / "build_log.txt")
    log(f"=== build {code} ({st['name']}) ===")

    files = download_all(st, raw)
    prec = load_precincts(files["precincts"], st["crs"], st.get("vote_swaps", []), log)
    n = len(prec)

    blocks = load_blocks(files["blocks"], st["crs"], log)
    bl = assign_blocks(blocks, prec, log)
    if st.get("precinct_shapes") == "blocks":
        prec = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False))
    pop = bl.groupby("pid").POP20.sum().reindex(range(n), fill_value=0).values.astype(int)
    prec["pop"] = pop
    prec["area"] = shapely.area(prec.geometry.values)

    edges, edge_geoms, outer = build_adjacency(prec, log)
    if st.get("water_contiguity_m"):
        # with block-based shapes the precincts tile all land, so anything outside them is water
        edges, _water = add_water_edges(prec, edges, st["water_contiguity_m"], log,
                                        land_close=1.0 if st.get("precinct_shapes") == "blocks" else None)
    edges, synthetic, G = connect_components(prec, edges, log)

    enacted = assign_districts(bl, prec, files, st, build, log)
    noblock = enacted.pop("_noblock", set())
    if noblock:
        # Precincts that contain no block representative point: copy a neighbor's district.
        for ch in enacted:
            for p in sorted(noblock):
                nbrs = sorted(G.neighbors(p), key=lambda q: -prec["pop"].iat[q])
                enacted[ch][p] = next(enacted[ch][q] for q in nbrs if enacted[ch][q] >= 0)
        log(f"{len(noblock)} precincts contain no block points (pop 0); district copied from most populous neighbor")

    if st.get("enacted_contiguity"):
        edges = connect_enacted(prec, edges, G, enacted, log)

    counties = pd.read_csv(files["counties"], sep="|", dtype=str)
    county_names = {r.STATEFP + r.COUNTYFP: r.COUNTYNAME for r in counties.itertuples()}

    # ------------------------------------------------------------ validation
    log("\n=== VALIDATION REPORT ===")
    failures = []

    def check(ok, msg):
        log(("PASS  " if ok else "FAIL  ") + msg)
        if not ok:
            failures.append(msg)

    check(int(pop.sum()) == st["census_total_pop"],
          f"population: precinct total {pop.sum():,} vs 2020 Census {st['census_total_pop']:,}")
    off_dem, off_rep = OFFICIAL_PARSERS[st.get("official_parser", "ncsbe")](files["official"], code)
    for name, ours, off in (("Harris", prec.dem.sum(), off_dem), ("Trump", prec.rep.sum(), off_rep)):
        diff = (ours - off) / off
        check(abs(diff) <= 0.005, f"{name}: precinct total {ours:,} vs official {off:,} ({diff:+.3%})")
    log(f"      official figures: {st['official_results_source']}")
    nodes = set(np.unique(np.array([(a, b) for a, b, _ in edges]).ravel()).tolist())
    check(len(nodes) == n, f"graph: {len(nodes)} of {n} precincts appear in edge list")
    check(nx.is_connected(G), f"graph connected after fix ({len(synthetic)} synthetic edges, {len(edges)} edges total)")

    for ch, c in st["chambers"].items():
        a = enacted[ch]
        check((a > 0).all(), f"{ch}: every precinct has a district")
        broken = [d for d in np.unique(a) if not nx.is_connected(G.subgraph(np.where(a == d)[0].tolist()))]
        log(("INFO  " if not broken else "WARN  ") + f"{ch}: {len(broken)} enacted districts not contiguous in the "
            f"precinct graph{': ' + ', '.join(map(str, broken[:20])) if broken else ''} (optimizer starts repair these)")
        dpop = np.bincount(a, weights=pop, minlength=c["seats"] + 1)[1:]
        ndist = len(np.unique(a))
        check(ndist == c["seats"], f"{ch}: {ndist} districts present (expected {c['seats']})")
        ideal = pop.sum() / c["seats"]
        dev = (dpop - ideal) / ideal
        worst = int(np.argmax(np.abs(dev)))
        msg = (f"{ch}: max population deviation {dev[worst]:+.2%} (district {worst + 1}); "
               f"range {dev.min():+.2%} .. {dev.max():+.2%}; tolerance ±{c['pop_tolerance']:.0%}")
        if c["fail_on_deviation"]:
            check(abs(dev[worst]) <= c["pop_tolerance"], msg)
        else:
            log(("INFO  " if abs(dev[worst]) <= c["pop_tolerance"] else "WARN  ") + msg)

    pz = prec[(prec["pop"] > 0) & (prec.total == 0)]
    zp = prec[(prec["pop"] == 0) & (prec.total > 0)]
    log(f"INFO  precincts with population but zero votes: {len(pz)}")
    for r in pz.sort_values("pop", ascending=False).head(5).itertuples():
        log(f"        {r.geoid}: pop {r.pop:,}")
    log(f"INFO  precincts with votes but zero population: {len(zp)}")
    for r in zp.sort_values("total", ascending=False).head(5).itertuples():
        log(f"        {r.geoid}: {r.total:,} votes (D {r.dem:,} / R {r.rep:,})")
    ratio = prec.total / prec["pop"].replace(0, np.nan)
    hi = prec.assign(ratio=ratio).sort_values("ratio", ascending=False).head(5)
    log("INFO  highest votes-per-resident ratios (possible population/precinct mismatch):")
    for r in hi.itertuples():
        log(f"        {r.geoid}: {r.total:,} votes / {r.pop:,} residents = {r.ratio:.2f}")
    lo = prec.assign(ratio=ratio)[prec["pop"] >= 1000].sort_values("ratio").head(5)
    log("INFO  lowest votes-per-resident ratios, pop >= 1000 (bases, prisons, campuses -- or mismatches):")
    for r in lo.itertuples():
        log(f"        {r.geoid}: {r.total:,} votes / {r.pop:,} residents = {r.ratio:.2f}")

    if failures:
        log(f"\n{len(failures)} CHECK(S) FAILED -- served files not written")
        sys.exit(1)
    log("\nall checks passed")

    # ------------------------------------------------------------ write served files
    web.mkdir(parents=True, exist_ok=True)
    write_tiles(prec, edge_geoms, build, web / "precincts.pmtiles", log)
    precincts_json = {
        "state": code,
        "name": st["name"],
        "election": st["election"],
        "bbox": [round(float(v), 4) for v in prec.to_crs(4326).total_bounds],
        "n": n,
        "geoid": prec.geoid.tolist(),
        "county": prec.county.tolist(),
        "county_names": county_names,
        "pop": prec["pop"].astype(int).tolist(),
        "dem": prec.dem.astype(int).tolist(),
        "rep": prec.rep.astype(int).tolist(),
        "total": prec.total.astype(int).tolist(),
        "outer_len": r1(outer),
        "area": r1(prec.area),
    }
    (web / "precincts.json").write_text(json.dumps(precincts_json, separators=(",", ":")))
    (web / "graph.json").write_text(json.dumps([[a, b, round(l, 1)] for a, b, l in edges], separators=(",", ":")))
    enacted_json = {
        ch: {"label": c["label"], "seats": c["seats"], "plan": c["plan"], "enacted": c["enacted"],
             "source": c["source"], "district": enacted[ch].tolist()}
        for ch, c in st["chambers"].items()
    }
    (web / "enacted.json").write_text(json.dumps(enacted_json, separators=(",", ":")))
    for f in sorted(web.iterdir()):
        log(f"wrote {f.relative_to(ROOT)} ({f.stat().st_size / 1e3:,.0f} kB)")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in STATES:
        raise SystemExit(f"usage: build_state.py <{'|'.join(STATES)}>")
    main(sys.argv[1])
