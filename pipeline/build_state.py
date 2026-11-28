"""Build all static data for one state.

    .venv/bin/python pipeline/build_state.py NC

Downloads raw inputs (cached in data/raw/<STATE>/), builds intermediate files in
data/build/<STATE>/, validates, and only if validation passes writes the served
files to web/public/data/<STATE>/.
"""

import gzip
import json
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
        "official": fetch(s["official_results"], raw / "official_results.zip"),
    }
    for ch, c in st["chambers"].items():
        files[f"baf_{ch}"] = fetch(c["baf"], raw / f"baf_{ch}.zip")
    return files


# ---------------------------------------------------------------- official totals (state-specific parsers)

def official_totals_ncsbe(path):
    df = pd.read_csv(path, sep="\t", dtype=str, compression="zip")
    df = df[df["Contest Name"] == "US PRESIDENT"]
    v = df["Total Votes"].astype(int)
    dem = int(v[df["Choice"].str.contains("Harris")].sum())
    rep = int(v[df["Choice"].str.contains("Trump")].sum())
    return dem, rep


OFFICIAL_PARSERS = {"NC": official_totals_ncsbe}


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


def read_baf(path):
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))][0]
        df = pd.read_csv(z.open(name), dtype=str, encoding="utf-8-sig")
    df.columns = ["block", "district"]
    df["district"] = df.district.astype(int)
    return df


def assign_districts(bl, prec, files, st, outdir, log):
    out = {}
    n = len(prec)
    for ch, c in st["chambers"].items():
        baf = read_baf(files[f"baf_{ch}"])
        d = bl.merge(baf, left_on="GEOID20", right_on="block", how="left")
        if d.district.isna().any():
            raise SystemExit(f"FAIL: {int(d.district.isna().sum())} blocks missing from {ch} block assignment file")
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
    pop = bl.groupby("pid").POP20.sum().reindex(range(n), fill_value=0).values.astype(int)
    prec["pop"] = pop
    prec["area"] = shapely.area(prec.geometry.values)

    edges, edge_geoms, outer = build_adjacency(prec, log)
    edges, synthetic, G = connect_components(prec, edges, log)

    enacted = assign_districts(bl, prec, files, st, build, log)
    noblock = enacted.pop("_noblock", set())
    if noblock:
        # Precincts that contain no block representative point: copy a neighbor's district.
        for ch in enacted:
            for p in sorted(noblock):
                nbrs = sorted(G.neighbors(p), key=lambda q: -prec.pop[q])
                enacted[ch][p] = next(enacted[ch][q] for q in nbrs if enacted[ch][q] >= 0)
        log(f"{len(noblock)} precincts contain no block points (pop 0); district copied from most populous neighbor")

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
    off_dem, off_rep = OFFICIAL_PARSERS[code](files["official"])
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
