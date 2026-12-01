"""Build all static data for one state.

    .venv/bin/python pipeline/build_state.py NC

Downloads raw inputs (cached in data/raw/<STATE>/), builds intermediate files in
data/build/<STATE>/, validates, and only if validation passes writes the served
files to web/public/data/<STATE>/.
"""

import gzip
import json
import os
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
        if c["baf"].startswith("local:"):  # a file placed by hand (e.g. a Redistricting Data Hub download)
            files[f"baf_{ch}"] = ROOT / c["baf"][len("local:"):]
            if not files[f"baf_{ch}"].exists():
                raise SystemExit(f"FAIL: {ch}: plan file {files[f'baf_{ch}']} not found")
            continue
        ext = ".txt" if c["baf"].lower().endswith((".txt", ".csv")) else ".zip"  # plain block files (Florida)
        files[f"baf_{ch}"] = fetch(c["baf"], raw / f"baf_{ch}{ext}")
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
    original = geoms.copy()
    for j in np.unique(b[big]):
        lower = a[(b == j) & big]
        geoms[j] = _polygonal(shapely.make_valid(shapely.difference(geoms[j], shapely.union_all(geoms[lower]))))
    log(f"geometry repair: {n_invalid} invalid shapes fixed; {n_overlap} overlapping pairs resolved "
        f"({total_overlap / 1e6:.3f} km² total, assigned to lower pid)")
    empty = shapely.is_empty(geoms)
    for j in np.flatnonzero(empty):
        # a precinct lying wholly inside lower-numbered ones (an enclave drawn on top): it keeps its own shape and
        # the precincts around it give up that area instead
        geoms[j] = original[j]
        for i in a[(b == j) & big]:
            geoms[i] = _polygonal(shapely.make_valid(shapely.difference(geoms[i], original[j])))
        log(f"geometry repair: precinct {g.GEOID.iat[j]} lies inside others; kept, and cut out of them")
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


EXTRA_WATER = []  # water cut out of blocks that hold both land and water (load_blocks), for owned_water


def load_blocks(path, crs, log):
    b = gpd.read_file(f"zip://{path}", columns=["GEOID20", "POP20", "ALAND20", "AWATER20"], engine="pyogrio")
    b = b.to_crs(crs)
    b["POP20"] = b.POP20.astype(int)
    log(f"Census blocks: {len(b)} blocks, POP20 total {b.POP20.sum():,}")
    # A block with both land and water is drawn as one polygon covering both (e.g. a barrier-island block with a
    # stretch of bay): cut the water out with the Census water areas (TIGER AREAWATER, per county), so precincts
    # follow the real shoreline. The water cut out joins the open water.
    mixed = np.flatnonzero((b.ALAND20.values > 0) & (b.AWATER20.astype(float).values > 0))
    EXTRA_WATER.clear()
    if len(mixed):
        raw = Path(path).parent / "areawater"
        raw.mkdir(exist_ok=True)
        counties = sorted({g[:5] for g in b.GEOID20.values[mixed]})
        aw = []
        for c in counties:
            z = fetch(f"https://www2.census.gov/geo/tiger/TIGER2020/AREAWATER/tl_2020_{c}_areawater.zip",
                      raw / f"tl_2020_{c}_areawater.zip")
            aw.append(gpd.read_file(f"zip://{z}", columns=[], engine="pyogrio").to_crs(crs).geometry.values)
        aw = np.concatenate(aw) if aw else np.array([])
        if len(aw):
            tree = shapely.STRtree(aw)
            geoms = b.geometry.values.copy()
            cut_total = 0.0
            for i in mixed:
                hit = tree.query(geoms[i], predicate="intersects")
                if not len(hit):
                    continue
                w = shapely.union_all(aw[hit])
                rest = _polygonal(shapely.make_valid(shapely.difference(geoms[i], w)))
                if rest.is_empty:
                    continue  # (the water map covers all the land the Census counts: keep the block whole)
                cut = shapely.intersection(geoms[i], w)
                if not cut.is_empty:
                    EXTRA_WATER.append(cut)
                    cut_total += cut.area
                geoms[i] = rest
            b = b.set_geometry(geoms)
            log(f"Census blocks: water cut out of {len(mixed)} blocks with both land and water "
                f"({cut_total / 1e6:,.0f} km², TIGER AREAWATER)")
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


def split_by_plans(prec, bl, files, st, log, only=None):
    """Split reporting units that the enacted plans divide (e.g. Maine towns split between legislative
    districts) into one unit per combination of districts, built from Census blocks. Population is exact;
    the unit's votes are shared out by population (land area if it has none), rounded so totals are kept.
    Returns the new precincts, the blocks with updated pids, and the pids whose votes are estimated."""
    combo = np.zeros(len(bl), dtype=object)
    cols = []
    for ch, c in st["chambers"].items():
        baf = read_baf(files[f"baf_{ch}"], c.get("baf_member")).set_index("block")["district"]
        cols.append(bl.GEOID20.map(baf).fillna(-1).astype(int).values)
    combo = np.array(["-".join(map(str, t)) for t in zip(*cols)], dtype=object)
    landish = (bl.ALAND20.values > 0) | (bl.POP20.values > 0)
    df = pd.DataFrame({"pid": bl.pid.values, "combo": combo, "pop": bl.POP20.values, "area": bl.ALAND20.values,
                       "land": landish})
    parts = df[df.land].groupby(["pid", "combo"]).agg(pop=("pop", "sum"), area=("area", "sum")).reset_index()
    counts = parts.groupby("pid").size()
    split_pids = set(counts[counts > 1].index.tolist())
    if only is not None:  # just these units (where rounding to whole precincts can't keep an enacted district whole)
        split_pids = {p_ for p_ in split_pids if prec.geoid.iat[p_] in only}
    rows, new_pid_of, estimated = [], {}, []
    cols_out = ["geoid", "county", "dem", "rep", "total"]
    for p in range(len(prec)):
        r = prec.iloc[p]
        if p not in split_pids:
            new_pid_of[(p, None)] = len(rows)
            rows.append({k: r[k] for k in cols_out} | {"geometry": r.geometry})
            continue
        sub = parts[parts.pid == p].sort_values("pop", ascending=False).reset_index(drop=True)
        w = sub["pop"].values.astype(float)
        if w.sum() == 0:
            w = sub["area"].values.astype(float)
        w = w / w.sum()
        alloc = {}
        for k in ("dem", "rep", "total"):  # largest-remainder rounding keeps each total exact
            x = w * int(r[k])
            base = np.floor(x).astype(int)
            base[np.argsort(-(x - base))[: int(r[k]) - base.sum()]] += 1
            alloc[k] = base
        for i, c in enumerate(sub.combo):
            new_pid_of[(p, c)] = len(rows)
            estimated.append(len(rows))
            rows.append({"geoid": f"{r.geoid}~{i + 1}", "county": r.county, "dem": int(alloc["dem"][i]),
                         "rep": int(alloc["rep"][i]), "total": int(alloc["total"][i]), "geometry": r.geometry})
    # blocks -> new units (water/zero-land blocks of a split unit go to its most populous part)
    main_combo = parts.sort_values("pop", ascending=False).drop_duplicates("pid").set_index("pid")["combo"]
    new = np.empty(len(bl), dtype=np.int64)
    for i, (p, c, land) in enumerate(zip(df.pid.values, df.combo.values, df.land.values)):
        if p not in split_pids:
            new[i] = new_pid_of[(p, None)]
        else:
            new[i] = new_pid_of.get((p, c if land else None), new_pid_of[(p, main_combo[p])])
    out = gpd.GeoDataFrame(rows, geometry="geometry", crs=prec.crs)
    out.insert(0, "pid", np.arange(len(out)))
    bl = bl.copy()
    bl["pid"] = new
    log(f"split {len(split_pids)} reporting units along enacted district lines into {len(estimated)} parts "
        f"(population exact; votes estimated by population share)")
    return out, bl, estimated


def append_pieces(prec, new, pid, block_pop, estimated):
    """Add the split-off pieces (precinct_pieces.split_populated_pieces) as units after the existing ones: geoid
    "<parent>~p<k>", the parent's county, the parent's votes shared out by population with the parent (largest
    remainder, totals kept), geometry the piece (the parent keeps the rest). Parent and pieces are flagged as
    estimated."""
    pops = np.bincount(pid, weights=block_pop, minlength=len(prec) + len(new))
    rows = prec.to_dict("records")
    geoms = prec.geometry.values.copy()
    by_parent = {}
    for j, (parent, q) in enumerate(new):
        by_parent.setdefault(parent, []).append((len(prec) + j, q))
    extra = [None] * len(new)
    est = set(estimated)
    for parent, kids in by_parent.items():
        ids = [parent] + [k for k, _ in kids]
        w = pops[ids].astype(float)
        w = w / w.sum() if w.sum() > 0 else np.full(len(ids), 1 / len(ids))
        alloc = {}
        for key in ("dem", "rep", "total"):
            tot = int(rows[parent][key])
            x = w * tot
            base = np.floor(x).astype(int)
            base[np.argsort(-(x - base))[: tot - base.sum()]] += 1
            alloc[key] = base
        r = rows[parent]
        geoms[parent] = shapely.difference(geoms[parent], shapely.union_all([q for _, q in kids]))
        for key in ("dem", "rep", "total"):
            r[key] = int(alloc[key][0])
        for t, (k, q) in enumerate(kids, start=1):
            extra[k - len(prec)] = r | {"pid": k, "geoid": f"{r['geoid']}~p{t}", "geometry": q,
                                        **{key: int(alloc[key][t]) for key in ("dem", "rep", "total")}}
            est.add(k)
        est.add(parent)
    for i, r in enumerate(rows):
        r["geometry"] = geoms[i]
    out = gpd.GeoDataFrame(rows + extra, geometry="geometry", crs=prec.crs)
    out["pid"] = np.arange(len(out))
    return out, sorted(est)


def unit_names(geoms, geoids, crs, cousub_path, log):
    """Display names for town-level reporting units (e.g. Maine): the Census county subdivision (town, city,
    plantation, unorganized territory) holding most of each unit; split parts get " (part k)"."""
    towns = gpd.read_file(f"zip://{cousub_path}").to_crs(crs)
    pts = gpd.GeoDataFrame(geometry=gpd.GeoSeries(geoms, crs=crs).representative_point(), crs=crs)
    j = gpd.sjoin(pts, towns[["NAMELSAD", "geometry"]], how="left", predicate="within")
    j = j[~j.index.duplicated(keep="first")]
    names = []
    for gid, nm in zip(geoids, j.NAMELSAD.tolist()):
        base = nm if isinstance(nm, str) else gid
        part = gid.split("~")[1] if "~" in gid else None
        names.append(f"{base} (part {part})" if part else base)
    log(f"unit names from Census county subdivisions: {sum(isinstance(x, str) for x in j.NAMELSAD)} of {len(geoids)} matched")
    return names


def add_names_only(code):
    """Add town names to an existing build (precincts.json) without rebuilding anything else."""
    st = STATES[code]
    web = ROOT / "web/public/data" / code
    p = json.loads((web / "precincts.json").read_text())
    g = gpd.read_file(ROOT / "data/build" / code / "tiles_precincts.geojsonl").set_index("pid").sort_index().to_crs(st["crs"])
    cous = fetch(st["sources"]["cousub"], ROOT / "data/raw" / code / "cousub.zip")
    p["names"] = unit_names(g.geometry.values, p["geoid"], st["crs"], cous, print)
    p["unit_label"] = st.get("unit_label", "precinct")
    (web / "precincts.json").write_text(json.dumps(p, separators=(",", ":")))
    print(f"wrote names into {web / 'precincts.json'}")


NARROW_WATER_M = 500.0  # m: in a large body of water, only water this close to land is owned (rivers up to ~1 km)


def assign_water_blocks(blocks, bl, max_area, log):
    """Precinct for each inland water block, the precinct whose blocks it shares the longest boundary with.
    Census blocks follow town lines, so a river between two towns is split along the legal line. Which water:
    by body (touching water blocks together), not block by block (Census splits sounds and bays into thousands of
    small blocks): a body up to max_area m² (a pond, a small lake) entirely; in a larger body (a sound, a bay, a
    big lake or river), only blocks lying within NARROW_WATER_M of land (rivers, canals, narrow channels). The
    rest stays open water, like the ocean. Water blocks touching only other water blocks are assigned in later
    passes."""
    geom = blocks.geometry.values
    pid = bl.pid.values.astype(np.int64).copy()
    is_w = bl.ALAND20.values == 0
    water = is_w.copy()
    allw0 = np.flatnonzero(is_w)
    if len(allw0):
        bodies = shapely.get_parts(shapely.union_all(shapely.buffer(geom[allw0], 1.0)))
        big = np.flatnonzero(shapely.area(bodies) > max_area)
        if len(big):
            hit_w, hit_b = shapely.STRtree(bodies[big]).query(geom[allw0], predicate="intersects")
            in_big = allw0[np.unique(hit_w)]
            landi = np.flatnonzero(~is_w)
            lt = shapely.STRtree(geom[landi])
            wi, li = lt.query(geom[in_big], predicate="dwithin", distance=NARROW_WATER_M)
            near = {}
            for x, y in zip(wi.tolist(), li.tolist()):
                near.setdefault(x, []).append(landi[y])
            narrow = np.zeros(len(in_big), dtype=bool)
            for x in range(len(in_big)):
                if x in near:
                    reach = shapely.buffer(shapely.union_all(geom[near[x]]), NARROW_WATER_M)
                    narrow[x] = shapely.area(shapely.difference(geom[in_big[x]], reach)) < 1.0
            water[in_big[~narrow]] = False
            log(f"inland water: {len(big)} bodies larger than {max_area / 1e6:g} km²; of their {len(in_big)} blocks, "
                f"{int(narrow.sum())} lie within {NARROW_WATER_M:.0f} m of land (owned, e.g. rivers), "
                f"{int((~narrow).sum())} ({shapely.area(geom[in_big[~narrow]]).sum() / 1e6:,.0f} km²) stay open")
    # small water blocks of the large lakes left open (water_display.OPEN_LAKES, e.g. Lake Winnebago's shore blocks)
    # stay open water: the lake is every water block connected to one of its points
    # (the Great Lakes are treated like the ocean, whose small shore blocks join the shore precincts as before)
    from water_display import OPEN_LAKES
    great = ("Lake Superior", "Lake Michigan", "Lake Huron", "Lake Erie", "Lake Ontario")
    lk = [pt for name, v in OPEN_LAKES.items() if name not in great for pt in v]
    pts = gpd.GeoSeries(gpd.points_from_xy([lon for _, lon in lk], [lat for lat, _ in lk]), crs=4326).to_crs(blocks.crs)
    allw = np.flatnonzero(bl.ALAND20.values == 0)
    if len(allw):
        body = shapely.get_parts(shapely.union_all(shapely.buffer(geom[allw], 1.0)))
        lake = [g for g in body if g.intersects(shapely.union_all(pts.values))]
        if lake:
            lt = shapely.STRtree(lake)
            hit = np.unique(lt.query(geom[allw], predicate="intersects")[0])
            in_lake = allw[hit]
            n_open = int(water[in_lake].sum())
            water[in_lake] = False
            log(f"inland water: {n_open} small water blocks of the open lakes kept open")
    pid[(bl.ALAND20.values == 0)] = -1  # all water blocks start unassigned; only `water` ones get a precinct
    todo = np.where(water)[0]
    tree = shapely.STRtree(geom)
    bnd = shapely.boundary(geom)
    for _ in range(30):
        if not len(todo):
            break
        a, b = tree.query(geom[todo], predicate="touches")
        a = todo[a]
        ok = pid[b] >= 0
        a, b = a[ok], b[ok]
        if not len(a):
            break
        shared = shapely.length(shapely.intersection(bnd[a], bnd[b]))
        best = {}
        for x, y, ln in zip(a.tolist(), b.tolist(), shared.tolist()):
            tally = best.setdefault(x, {})
            tally[pid[y]] = tally.get(pid[y], 0.0) + ln
        newly = {x: max(t, key=t.get) for x, t in best.items()}
        for x, q in newly.items():
            pid[x] = q
        todo = np.array([x for x in todo if pid[x] < 0], dtype=np.int64)
    got = water & (pid >= 0)
    log(f"inland water: {int(got.sum())} water blocks ({shapely.area(geom[got]).sum() / 1e6:,.0f} km²) given to the "
        f"precincts they border; {int(len(todo))} left as open water")
    return pid, got


def split_narrow_water(geoms, water, width_m, log, spacing_m=100.0):
    """Give narrow open water (narrower than width_m: what an inward-then-outward buffer of width_m / 2 cannot reach)
    to the precincts on its shores, split by nearest shore (Voronoi), so district lines run down the middle of
    narrow lakes and channels (e.g. the Finger Lakes) instead of along both shores. Wider water stays open.
    geoms: precinct shapes (array, modified copy returned); water: open water (polygonal)."""
    if water is None or water.is_empty:
        return geoms
    r = width_m / 2
    wide = shapely.buffer(shapely.buffer(water, -r), r)
    narrow = _polygonal(shapely.make_valid(shapely.difference(water, wide)))
    parts = [g for g in shapely.get_parts(narrow) if g.area > 1.0]
    if not parts:
        return geoms
    geoms = geoms.copy()
    tree = shapely.STRtree(geoms)
    gained = {}
    for part in parts:
        near = tree.query(shapely.buffer(part, 5.0), predicate="intersects")
        if len(near) == 0:
            continue
        if len(near) == 1:
            gained.setdefault(int(near[0]), []).append(part)
            continue
        pts, owner = [], []
        zone = shapely.buffer(part, 5.0)
        for i in near.tolist():
            shore = shapely.intersection(shapely.boundary(geoms[i]), zone)
            if shore.is_empty:
                continue
            n = max(2, int(shapely.length(shore) / spacing_m))
            for line in shapely.get_parts(shore):
                if line.geom_type not in ("LineString", "LinearRing") or line.length == 0:
                    continue
                k = max(2, int(line.length / spacing_m) + 1)
                for t in np.linspace(0, line.length, k):
                    pts.append(line.interpolate(t))
                    owner.append(i)
        seen, upts, uown = set(), [], []  # points where two shores meet appear twice: keep one
        for pt, i in zip(pts, owner):
            k = (round(pt.x, 1), round(pt.y, 1))
            if k not in seen:
                seen.add(k)
                upts.append(pt)
                uown.append(i)
        pts, owner = upts, uown
        if len(set(owner)) < 2:
            gained.setdefault(int(near[0]), []).append(part)
            continue
        cells = shapely.get_parts(shapely.voronoi_polygons(shapely.MultiPoint(pts), extend_to=part, ordered=True))
        by = {}
        for c, i in zip(cells, owner):
            by.setdefault(i, []).append(c)
        for i, cs in by.items():
            piece = _polygonal(shapely.make_valid(shapely.intersection(part, shapely.union_all(cs))))
            if not piece.is_empty:
                gained.setdefault(i, []).append(piece)
    for i, pieces in gained.items():
        geoms[i] = _polygonal(shapely.make_valid(shapely.union_all([geoms[i], *pieces])))
    log(f"narrow water (under {width_m / 1000:g} km wide): {sum(p.area for p in parts) / 1e6:,.1f} km² in {len(parts)} "
        f"pieces split between the {len(gained)} precincts on their shores (nearest shore)")
    return geoms


SAME_LANDMASS_WATER_M = 0.0  # m: line-of-sight links within one landmass: none (owned water covers up to ~400 m)
OPEN_AREA, OPEN_WIDTH = 200e6, 5000.0  # m², m: a lake or enclosed water bigger and wider than this stays open
WATER_BAND_M = 250.0  # m: a precinct owns sea, bay and river water this close to its shore, where it meets another shore


def _wider_than(poly, width):
    """Does the polygon contain a circle `width` across?"""
    return not shapely.buffer(poly, -width / 2).is_empty


def owned_water(land, blocks, bl, max_area, lenient, log, spacing=100.0):
    """Each precinct's share of the water (methodology, Data), by one rule: water joined to the sea (open water that
    reaches the ocean coastline), or bigger than OPEN_AREA and wider than OPEN_WIDTH, is open -- except where the band
    of WATER_BAND_M along a shore meets the band of another precinct's shore across (rivers and channels up to
    ~500 m; only the meeting part, not the whole strip along that shore); all other water (ponds, lakes, river reaches
    and bays cut off between narrows) is owned. Owned water is split among the precincts on its shores by nearest
    mainland shore (Voronoi), and water a precinct's land doesn't touch is never its own. Lenient states (whose law
    accepts contiguity by water): precincts facing each other across open enclosed water are connected too --
    returned as links (their full nearest-shore cells share a boundary away from the ocean coastline), not drawn.
    (`max_area`: kept only as the switch that turns water ownership on.) Returns ({precinct: polygon}, [(p, q, line)])."""
    from water_display import voronoi_pieces
    is_w = bl.ALAND20.values == 0
    if not is_w.any() and not EXTRA_WATER:
        return {}, []
    allland = shapely.union_all(land)
    water = _polygonal(shapely.make_valid(shapely.difference(
        shapely.union_all(list(blocks.geometry.values[is_w]) + EXTRA_WATER), allland)))
    parts = [g for g in shapely.get_parts(water) if g.area > 1e3]
    coast = gpd.read_file(ROOT / "data/raw/US/coastline.zip").to_crs(blocks.crs)
    xmin, ymin, xmax, ymax = shapely.bounds(allland)
    coast = coast.cx[xmin - 5e4:xmax + 5e4, ymin - 5e4:ymax + 5e4]
    coastline = shapely.union_all(coast.geometry.values) if len(coast) else None
    sea_zone = shapely.buffer(coastline, 200.0) if coastline is not None else None  # touching the coastline
    ocean = shapely.buffer(coastline, 3000.0) if (lenient and coastline is not None) else None
    tree = shapely.STRtree(land)
    # nearest-shore split by mainland shores: a precinct's land in several pieces splits by its largest piece
    mainland = np.array([max(shapely.get_parts(g), key=lambda x: x.area) if len(shapely.get_parts(g)) > 1 else g
                         for g in land], dtype=object)
    out, pairs = {}, []
    owned_area = band_area = 0.0
    n_open = 0

    def is_open(w):  # joined to the sea, or big and wide
        return (sea_zone is not None and w.intersects(sea_zone)) or (w.area > OPEN_AREA and _wider_than(w, OPEN_WIDTH))

    zones, gaps = {}, {}

    def band_zone(i):  # (each precinct's band zone, once: a town touches many ponds)
        if i not in zones:
            zones[i] = shapely.buffer(land[i], WATER_BAND_M, quad_segs=4)
        return zones[i]

    def apart(i, j):  # precincts whose land doesn't touch (bands between land neighbors don't count)
        k = (min(i, j), max(i, j))
        if k not in gaps:
            gaps[k] = shapely.distance(land[i], land[j]) > 2.0
        return gaps[k]

    def add(i, g, touch):  # pieces of g touching `touch` (the precinct's land, or land + its band)
        nonlocal owned_area
        for c in shapely.get_parts(g):
            if not c.is_empty and c.area > 1.0 and shapely.distance(c, touch) < 1.0:
                out.setdefault(i, []).append(c)
                owned_area += c.area

    for part in parts:
        near = tree.query(part, predicate="dwithin", distance=5.0).tolist()
        if not near:
            continue
        cells = voronoi_pieces(part, mainland, near, spacing)
        if not is_open(part):
            for i, g in cells.items():  # owned whole (a pond, a lake, a river reach not joined to the sea)
                add(i, g, land[i])
            continue
        n_open += 1
        if len(near) == 1:
            continue  # one precinct on its shores: no bands to meet
        # bands along each shore, kept where they meet the band of a precinct across the water
        bands = {i: [c for c in shapely.get_parts(shapely.intersection(g, band_zone(i)))
                     if not c.is_empty and shapely.distance(c, land[i]) < 1.0] for i, g in cells.items()}
        flat = [(i, c) for i, cs in bands.items() for c in cs]
        kept = []
        if flat:
            bt = shapely.STRtree([c for _, c in flat])
            for x, (i, c) in enumerate(flat):
                across = {flat[y][0] for y in bt.query(shapely.buffer(c, 1.0), predicate="intersects")
                          if y != x and flat[y][0] != i and apart(i, flat[y][0])}
                if not across:
                    continue
                # only where the bands meet (the narrows: within two bands of the shore across), not the whole strip
                # along this shore (a band running down a coast would otherwise be kept for one narrows at its end)
                meet = _polygonal(shapely.make_valid(shapely.intersection(
                    c, shapely.buffer(shapely.union_all([land[j] for j in across]), 2 * WATER_BAND_M + 1.0))))
                for m in shapely.get_parts(meet):
                    if m.area > 1.0 and shapely.distance(m, land[i]) < 1.0:
                        out.setdefault(i, []).append(m)
                        owned_area += m.area
                        band_area += m.area
                        kept.append((i, m))
        # what the kept bands cut off from the open water (a reach between two narrows, a bay behind one) is owned
        # unless it is itself joined to the sea or big and wide
        if kept:
            rest = shapely.difference(part, shapely.buffer(shapely.union_all([c for _, c in kept]), 1.0))
            for hole in shapely.get_parts(rest):
                if hole.area < 1e3 or is_open(hole):
                    continue
                for i, g in cells.items():
                    own = [c for j, c in kept if j == i]
                    add(i, shapely.intersection(g, hole), shapely.union_all([land[i]] + own))
        if lenient:
            keys = list(cells)
            if len(keys) > 1:
                ct = shapely.STRtree([cells[k] for k in keys])
                for x, y in zip(*ct.query([cells[k] for k in keys], predicate="intersects")):
                    if x >= y:
                        continue
                    line = shapely.intersection(shapely.boundary(cells[keys[x]]), shapely.boundary(cells[keys[y]]))
                    if ocean is not None:
                        line = shapely.difference(line, ocean)
                    if not line.is_empty and line.length > 50.0:
                        pairs.append((keys[x], keys[y], line))
    out = {i: _polygonal(shapely.make_valid(shapely.union_all(gs))) for i, gs in out.items()}
    log(f"owned water: {len(parts)} bodies ({water.area / 1e6:,.0f} km²); {n_open} open (joined to the sea, or over "
        f"{OPEN_AREA / 1e6:g} km² and {OPEN_WIDTH / 1000:g} km wide); {owned_area / 1e6:,.0f} km² owned in all, "
        f"{band_area / 1e6:,.0f} km² of it in {WATER_BAND_M:.0f} m bands where shores meet; split by nearest mainland shore"
        f"{f'; lenient: {len(pairs)} pairs facing each other across open enclosed water' if lenient else ''}")
    return out, pairs


def _absorb_empty_parts(geoms, land_geoms, blocks, bl):
    """Detached parts of a precinct with nobody in them (marsh islets of a mostly-water block, water cut off from its
    owner's land) that touch other precincts go to the one sharing the longest border, on the final shapes. One at a
    time, so two such parts touching each other (an islet the town line cuts) end up together. No votes move."""
    pts = shapely.point_on_surface(blocks.geometry.values)
    popd = pts[bl.POP20.values > 0]
    ptree = shapely.STRtree(popd)
    tree = shapely.STRtree(geoms)
    moved = 0
    for i in range(len(geoms)):
        parts = list(shapely.get_parts(geoms[i]))
        if len(parts) < 2:
            continue
        people = [len(ptree.query(q, predicate="contains")) for q in parts]
        main = max(range(len(parts)), key=lambda k: (people[k], parts[k].area))
        for k, q in enumerate(parts):
            if k == main or people[k]:
                continue
            best, best_len = None, 1.0
            for j in tree.query(q, predicate="intersects"):
                if j != i:
                    ln = shapely.length(shapely.intersection(shapely.boundary(q), shapely.boundary(geoms[j])))
                    if ln > best_len:
                        best, best_len = int(j), ln
            if best is None:
                continue  # an island in open water: stays its precinct's
            geoms[i] = _polygonal(shapely.make_valid(shapely.difference(geoms[i], q)))
            geoms[best] = _polygonal(shapely.make_valid(shapely.union(geoms[best], q)))
            lq = shapely.intersection(land_geoms[i], q)
            if not lq.is_empty:
                land_geoms[i] = _polygonal(shapely.make_valid(shapely.difference(land_geoms[i], q)))
                land_geoms[best] = _polygonal(shapely.make_valid(shapely.union(land_geoms[best], lq)))
            moved += 1
    return moved


def islands_to_nearest_kin(geoms, land_geoms, families, blocks, bl):
    """An empty island of a precinct split into several units (a town with populated islands) goes to the nearest unit
    of the same precinct (Patience Island to the Prudence Island unit, not to Portsmouth proper). On the final shapes;
    no votes move. families: [[units of one precinct]]."""
    pts = shapely.point_on_surface(blocks.geometry.values)
    ptree = shapely.STRtree(pts[bl.POP20.values > 0])
    moved = 0
    for fam in families:
        if len(fam) < 2:
            continue
        mains = {}
        for u in fam:
            parts = list(shapely.get_parts(geoms[u]))
            people = [len(ptree.query(q, predicate="contains")) for q in parts]
            mains[u] = parts[max(range(len(parts)), key=lambda k: (people[k], parts[k].area))]
        for u in fam:
            for q in list(shapely.get_parts(geoms[u])):
                if q.equals(mains[u]) or len(ptree.query(q, predicate="contains")):
                    continue
                v = min(fam, key=lambda w: shapely.distance(q, mains[w]))
                if v == u:
                    continue
                geoms[u] = _polygonal(shapely.make_valid(shapely.difference(geoms[u], q)))
                geoms[v] = _polygonal(shapely.make_valid(shapely.union(geoms[v], q)))
                lq = shapely.intersection(land_geoms[u], q)
                if not lq.is_empty:
                    land_geoms[u] = _polygonal(shapely.make_valid(shapely.difference(land_geoms[u], q)))
                    land_geoms[v] = _polygonal(shapely.make_valid(shapely.union(land_geoms[v], lq)))
                moved += 1
    return moved


def shapes_from_blocks(prec, blocks, bl, log, fill_holes=False, water_max_km2=0.0, lenient=False):
    """Rebuild each precinct's shape as the union of the land blocks assigned to it (votes unchanged), plus its
    share of the water (owned_water). Returns (precincts, land-only shapes).

    Some precinct files (NYT New York City) leave gaps along streets, highways and parks, so true
    neighbors don't touch and the land between them belongs to no precinct. Census blocks tile all land
    exactly, so the rebuilt precincts do too: only open water separates them."""
    shapes_from_blocks.lenient_pairs = []
    land = (bl.ALAND20 > 0).values
    pids = bl.pid.values
    g = gpd.GeoDataFrame({"pid": pids[land]}, geometry=blocks.geometry.values[land], crs=blocks.crs)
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
    land_geoms = geoms.copy()
    if water_max_km2:
        owned, shapes_from_blocks.lenient_pairs = owned_water(land_geoms, blocks, bl, water_max_km2 * 1e6, lenient, log)
        for i, w in owned.items():
            geoms[i] = _polygonal(shapely.make_valid(shapely.union(geoms[i], w)))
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
    n_abs = _absorb_empty_parts(geoms, land_geoms, blocks, bl)
    if n_abs:
        log(f"precinct pieces: {n_abs} detached empty parts (islets, cut-off water) joined to the precinct they touch")
    log(f"precinct shapes rebuilt from Census land blocks: {int(rebuilt.sum())}; "
        f"{len(keep)} precincts without land blocks keep their own shape")
    out = prec.copy()
    out["geometry"] = geoms
    return out, land_geoms


def build_adjacency(prec, log, corner_fraction=0.0, corner_max_m=200.0):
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
    if corner_fraction:
        # corner contacts: where four units meet, census boundaries rarely cross exactly, so diagonal neighbors
        # share a sliver (tens of meters, up to ~1 km for big townships) that looks like a point on the map.
        # A boundary shorter than both corner_fraction of the smaller unit's perimeter and corner_max_m is a corner
        # contact; anything at least corner_max_m long is a real border, as are short borders of small units.
        per = shapely.length(bnd)
        corner = keep & (shared < np.minimum(corner_fraction * np.minimum(per[a], per[b]), corner_max_m))
        log(f"adjacency: {int(corner.sum())} corner-like boundaries (< {corner_fraction:.0%} of the smaller unit's "
            f"perimeter and < {corner_max_m:.0f} m) not counted as adjacency")
        keep &= ~corner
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


def water_boundary_edges(edges, edge_geoms, water, log):
    """Indices of graph edges whose shared boundary lies mostly in water (inland water given to precincts by
    shapes_from_blocks): drawn like any boundary, but for the water-crossing count they don't join land."""
    parts = shapely.get_parts(water)
    tree = shapely.STRtree(parts)
    out = []
    for k, g in enumerate(edge_geoms):
        if g is None or g.is_empty:
            continue
        total = shapely.length(g)
        near = tree.query(g, predicate="intersects")
        if total > 0 and len(near):
            wet = sum(shapely.length(shapely.intersection(g, parts[t])) for t in near)
            if wet > 0.5 * total:
                out.append(k)
    log(f"{len(out)} precinct boundaries run through water (counted as water crossings)")
    return out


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


def land_contact_water_edges(edges, land_geoms, log):
    """Indices of edges whose precincts touch only through owned water (their land doesn't share a boundary)."""
    a = np.array([x for x, _, _ in edges], dtype=np.int64)
    b = np.array([y for _, y, _ in edges], dtype=np.int64)
    lab = shapely.length(shapely.intersection(shapely.boundary(land_geoms[a]), shapely.buffer(land_geoms[b], SNAP_TOL)))
    out = sorted(int(k) for k in np.flatnonzero(lab < MIN_SHARED))
    log(f"connections: {len(edges) - len(out)} over land, {len(out)} through owned water (rivers, lakes; water crossings)")
    return out


def _add_link(edges, index, p, q, geom, geoms, kinds, kind):
    key = (min(p, q), max(p, q))
    if key in index:
        return False
    index[key] = len(edges)
    edges.append((key[0], key[1], 0.0))
    geoms[index[key]] = geom
    kinds[index[key]] = kind
    return True


def add_bridges(prec, edges, roads, geoms_out, kinds, log):
    """Bridges and tunnels over open water: each road (TIGER, any class) is cut where it leaves every precinct's land
    and owned water; a piece that runs fairly directly from one precinct to another that isn't already its neighbor
    is a crossing. Crossings at one place (decks, directions, ramps) count once: the longest pair of each cluster.
    The road's own line is kept for the map and the rules."""
    if roads is None:
        return edges
    geoms = prec.geometry.values
    shapes = shapely.union_all(shapely.buffer(geoms, 1.0))
    shapely.prepare(shapes)
    roads = shapely.get_parts(roads)
    roads = roads[~shapely.covered_by(roads, shapes)]
    tree = shapely.STRtree(geoms)
    index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
    # the road files split a bridge into several segments, some ending mid-span: join the over-water parts into
    # continuous chains first
    over = [pc for road in roads for pc in shapely.get_parts(shapely.difference(road, shapes))]
    chains = shapely.get_parts(shapely.line_merge(shapely.union_all(over))) if over else []
    cands = []
    for piece in chains:
        if True:
            if piece.length < 30.0:
                continue
            (x0, y0), (x1, y1) = shapely.get_coordinates(piece)[[0, -1]]
            ends = []
            for x, y in ((x0, y0), (x1, y1)):
                pt = shapely.Point(x, y)
                hit = tree.query(pt, predicate="dwithin", distance=5.0)
                ends.append(int(hit[np.argmin(shapely.distance(geoms[hit], pt))]) if len(hit) else -1)
            p, q = ends
            straight = float(np.hypot(x1 - x0, y1 - y0))
            if p < 0 or q < 0 or p == q or piece.length > 1.6 * straight + 50.0:
                continue  # a dead end in the water, a loop, or a road wandering along a shore
            k = index.get((min(p, q), max(p, q)))
            if k is not None and k not in kinds:
                continue  # already neighbors
            cands.append((p, q, piece))
    if not cands:
        log("bridges and tunnels: none over open water")
        return edges
    blobs = shapely.get_parts(shapely.union_all([shapely.buffer(c[2], 150.0) for c in cands]))
    bt = shapely.STRtree(blobs)
    groups = {}
    for c in cands:
        groups.setdefault(int(bt.query(c[2], predicate="intersects")[0]), []).append(c)
    added = 0
    for grp in groups.values():
        by = {}
        for p, q, piece in grp:
            by.setdefault((min(p, q), max(p, q)), []).append(piece)
        (p, q), pieces = max(by.items(), key=lambda kv: sum(x.length for x in kv[1]))
        added += _add_link(edges, index, p, q, max(pieces, key=lambda x: x.length), geoms_out, kinds, "bridge")
    log(f"bridges and tunnels: {len(cands)} road pieces over open water in {len(groups)} places; {added} new connections")
    return edges


def add_ferries(prec, edges, path, geoms_out, kinds, landmass, log, reach=300.0):
    """Ferry routes (BTS National Transportation Atlas Database, National Census of Ferry Operators): a route with
    both terminals in this state (within `reach` m of a precinct, so terminals across a state line don't count)
    joins the precincts at its two ends along the route's own line (a water connection) -- only where it links two
    landmasses (an island to the mainland, across a sound), not two places on the same shore."""
    if not path.exists():
        return edges
    geoms = prec.geometry.values
    r = gpd.read_file(path).to_crs(prec.crs)
    xmin, ymin, xmax, ymax = shapely.bounds(shapely.union_all(shapely.envelope(geoms)))
    r = r.cx[xmin:xmax, ymin:ymax]
    tree = shapely.STRtree(geoms)
    index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
    added = 0
    for g in r.geometry.values:
        line = shapely.line_merge(g)
        if line.geom_type != "LineString":
            line = max(shapely.get_parts(line), key=lambda x: x.length)
        ends = []
        for x, y in shapely.get_coordinates(line)[[0, -1]]:
            pt = shapely.Point(x, y)
            hit = tree.query(pt, predicate="dwithin", distance=reach)
            ends.append(int(hit[np.argmin(shapely.distance(geoms[hit], pt))]) if len(hit) else -1)
        p, q = ends
        if p < 0 or q < 0 or p == q or landmass[p] == landmass[q]:
            continue
        added += _add_link(edges, index, p, q, line, geoms_out, kinds, "ferry")
    log(f"ferries: {len(r)} routes in the area; {added} connections")
    return edges


def drop_over_links(prec, edges, link_geom, link_kind, log):
    """Links (bridges, ferries, water lines) that pass over another precinct's land or water are left out: only links
    a district can use on its own are kept. Returns (edges, link_geom, link_kind), re-indexed."""
    geoms = prec.geometry.values
    tree = shapely.STRtree(shapely.buffer(geoms, -1.0))
    keep, drop = [], 0
    for k, (a, b, ln) in enumerate(edges):
        if ln <= 0:
            seg = link_geom.get(k)
            if seg is None:
                seg = shapely.shortest_line(geoms[a], geoms[b])
            if any(i != a and i != b for i in tree.query(seg, predicate="intersects")):
                drop += 1
                continue
        keep.append(k)
    new = {old: j for j, old in enumerate(keep)}
    log(f"links passing over another precinct: {drop} left out")
    return ([edges[k] for k in keep], {new[k]: v for k, v in link_geom.items() if k in new},
            {new[k]: v for k, v in link_kind.items() if k in new})


def link_records(prec, edges, geoms_in, kinds, web, log, exempt=()):
    """For every zero-length edge (bridge, ferry, island, sound, or enacted-plan link): its line (the road or ferry
    route; else the shortest line between the two precincts) and the precincts it passes over (a district relying
    on it may not pass over another district's land or water; links an enacted plan needs are exempt). Writes
    links.json {edge: {"seg": [[lon, lat], ...], "over": [precincts], "kind": ...}}."""
    geoms = prec.geometry.values
    inner = shapely.buffer(geoms, -1.0)
    tree = shapely.STRtree(inner)
    out, n_over = {}, 0
    for k, (a, b, ln) in enumerate(edges):
        if ln > 0:
            continue
        seg = geoms_in.get(k)
        if seg is None:
            seg = shapely.shortest_line(geoms[a], geoms[b])
        over = [] if k in exempt else sorted(int(i) for i in tree.query(seg, predicate="intersects") if i != a and i != b)
        n_over += bool(over)
        ll = gpd.GeoSeries([shapely.simplify(seg, 20.0)], crs=prec.crs).to_crs(4326).values[0]
        out[str(k)] = {"seg": [[round(x, 5), round(y, 5)] for x, y in shapely.get_coordinates(ll)], "over": over,
                       "kind": "enacted" if k in exempt else kinds.get(k, "island")}
    (web / "links.json").write_text(json.dumps(out, separators=(",", ":")))
    from collections import Counter
    log(f"water links: {len(out)} ({dict(Counter(v['kind'] for v in out.values()))}); {n_over} pass over other precincts")


def add_links(prec, edges, links, log):
    """Named connections the state's law or practice recognizes across wide water (bridges, ferries): each
    joins the precincts at (or nearest to) two lon/lat points with a zero-length edge."""
    pts = gpd.GeoSeries(gpd.points_from_xy([p for l in links for p in (l["a"][0], l["b"][0])],
                                           [p for l in links for p in (l["a"][1], l["b"][1])]), crs=4326)
    pts = pts.to_crs(prec.crs).values
    tree = shapely.STRtree(prec.geometry.values)
    have = {(a, b) for a, b, _ in edges}
    out = []
    for k, l in enumerate(links):
        i, j = (int(tree.nearest(pts[2 * k + s])) for s in (0, 1))
        e = (min(i, j), max(i, j))
        if i != j and e not in have:
            out.append((*e, 0.0))
            have.add(e)
        log(f"    link ({l['name']}): {prec.geoid[i]} <-> {prec.geoid[j]}")
    log(f"named links: {len(out)} edges added")
    return edges + out


def connect_components(prec, edges, log, same_county=False):
    """Join isolated pieces of the graph (islands beyond the water-contiguity distance) to the nearest
    precinct; with same_county, to the nearest one in the island's own county where there is one
    (Michigan: islands are contiguous by land to the county they belong to)."""
    G = nx.Graph()
    G.add_nodes_from(range(len(prec)))
    G.add_edges_from((a, b) for a, b, _ in edges)
    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    log(f"connected components before fix: {len(comps)}")
    geoms = prec.geometry.values
    county = prec.county.values
    synthetic = []
    while len(comps) > 1:
        comp = comps[-1]
        inside = np.array(sorted(comp))
        outside = np.setdiff1d(np.arange(len(prec)), inside)
        if same_county:
            same = outside[np.isin(county[outside], county[inside])]
            if len(same):
                outside = same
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
    def read(f):
        # header row optional (Florida's files have none: the first row is already a block)
        df = pd.read_csv(f, dtype=str, encoding="utf-8-sig", sep=None, engine="python", header=None)
        return df.iloc[1:] if not str(df.iloc[0, 0]).strip().isdigit() else df
    if not zipfile.is_zipfile(path):
        df = read(path)
    else:
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))]
            if member:
                names = [n for n in names if re.search(member, n)]
            if len(names) != 1:
                raise SystemExit(f"FAIL: {path.name}: expected one block assignment file, found {names}")
            df = read(z.open(names[0]))
    df = df.iloc[:, :2].copy()
    df.columns = ["block", "district"]
    df["block"] = df.block.str.strip()
    df["district"] = df.district.str.strip()
    df = df[~df.district.str.fullmatch(r"Z+")]
    # numeric district codes, possibly with a letter prefix (Massachusetts Senate: "D01".."D40")
    # letter codes (Alaska Senate: "00A".."00T") become 1..26
    num = df.district.str.extract(r"(\d+)$", expand=False)
    letter = df.district.str.extract(r"([A-Z])$", expand=False)
    df["district"] = num.fillna(letter.map(lambda c: str(ord(c) - 64) if isinstance(c, str) else None)).astype(int)
    if set(df.district.unique()) == {0}:  # Census codes an at-large seat "00"
        df["district"] = 1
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
            f"their enacted district (list: {os.path.relpath(outdir / f'split_precincts_{ch}.csv', ROOT)})")
        out[ch] = assign
        # districts each split precinct overlaps, largest share first (for contiguity-respecting rounding)
        out.setdefault("_cands", {})[ch] = {int(p_): [int(x) for x in agg.loc[agg.pid == p_, "district"]] for p_ in split_pids}
    return out


def merge_empty_slivers(blocks, bl, prec, files, st, log):
    """Empty slivers: unpopulated Census blocks of a precinct that lie in another enacted district (precinct and
    district lines that don't quite line up, water blocks). Each goes to a neighboring precinct whose own district
    (in every chamber) is the sliver's, so the precinct follows the enacted lines without splitting it. A sliver no
    such precinct touches stays (and is rounded). No people move, so no votes change. Changes bl.pid in place."""
    # a block's district in every chamber, as one key (-1: outside some chamber's districts, e.g. water)
    cols = pd.DataFrame({ch: bl.GEOID20.map(read_baf(files[f"baf_{ch}"], c.get("baf_member"))
                                             .set_index("block").district).values
                         for ch, c in st["chambers"].items()})
    key = pd.MultiIndex.from_frame(cols.fillna(-1).astype(np.int64)).factorize()[0].astype(np.int64)
    key[cols.isna().any(axis=1).values] = -1
    pid = bl.pid.values.astype(np.int64)
    pop = bl.POP20.values.astype(float)
    area = bl.ALAND20.values.astype(float)
    # each precinct's district key: by population, ties and empty precincts by land area
    df = pd.DataFrame({"pid": pid, "key": key, "pop": pop, "area": area})
    df = df[df.key >= 0].groupby(["pid", "key"]).agg(pop=("pop", "sum"), area=("area", "sum")).reset_index()
    best = df.sort_values(["pid", "pop", "area"], ascending=[True, False, False]).drop_duplicates("pid")
    home = dict(zip(best.pid, best.key))
    cand = np.flatnonzero((pop == 0) & (key >= 0) & (key != np.array([home.get(p, -2) for p in pid])))
    if not len(cand):
        return 0
    geoms = blocks.geometry.values
    tree = shapely.STRtree(geoms)
    # neighbors of each candidate block (sharing a boundary)
    a, b = tree.query(geoms[cand], predicate="intersects")
    nbrs = {}
    for i, j in zip(cand[a], b):
        if i != j:
            nbrs.setdefault(int(i), []).append(int(j))
    left, moved = set(cand.tolist()), 0
    for _ in range(50):  # a sliver several blocks deep is absorbed from its edge inward
        step = {}
        for i in left:
            votes = {}
            for j in nbrs.get(i, ()):
                q = pid[j]
                if q != pid[i] and home.get(q) == key[i] and (j not in left or j in step):
                    votes[q] = votes.get(q, 0) + 1
            if votes:
                step[i] = max(votes, key=votes.get)
        if not step:
            break
        for i, q in step.items():
            pid[i] = q
            left.discard(i)
        moved += len(step)
    # never empty a precinct of all its blocks
    for p_ in set(range(len(prec))) - set(pid.tolist()):
        back = np.flatnonzero(bl.pid.values == p_)
        pid[back] = p_
        moved -= len(back)
    bl["pid"] = pid
    log(f"empty slivers: {moved} unpopulated blocks across an enacted line given to the neighboring precinct in their "
        f"district; {len(left)} stay (no such neighbor)")
    return moved


def early_enacted_splits(prec, blocks, bl, files, st, build, log):
    """Which precincts must be split along the enacted lines (rounding to whole precincts can't keep an enacted
    district in one piece through them), found before the expensive steps: the enacted assignment needs only the
    blocks, and rounding gaps are over land, so land-only shapes and their adjacency are enough. The list is saved
    (data/build/<STATE>/enacted_splits.json) so later builds start with it."""
    land = (bl.ALAND20 > 0).values
    g = gpd.GeoDataFrame({"pid": bl.pid.values[land]}, geometry=blocks.geometry.values[land], crs=blocks.crs)
    d = g.dissolve("pid")
    geoms = prec.geometry.values.copy()
    geoms[d.index.values] = d.geometry.values
    lp = prec.copy()
    lp["geometry"] = [_polygonal(shapely.make_valid(x)) for x in geoms]
    edges, _, _ = build_adjacency(lp, lambda m: None, st.get("corner_fraction", 0.0), st.get("corner_max_m", 200.0))
    G = nx.Graph()
    G.add_nodes_from(range(len(prec)))
    G.add_edges_from((a, b) for a, b, _ in edges)
    enacted = assign_districts(bl, prec, files, st, build, lambda m: None)
    cands = enacted.pop("_cands", {})
    enacted.pop("_noblock", None)
    blockers = round_contiguously(enacted, cands, G, lambda m: None) if cands else set()
    # a district line with people on both sides always splits the precinct (enacted populations stay exact);
    # unpopulated slivers are rounded, and split only where rounding would cut a district (blockers)
    peopled = set()
    for ch in st["chambers"]:
        d = pd.read_csv(build / f"split_precincts_{ch}.csv", dtype={"geoid": str})
        peopled |= set(d.geoid[d.pop_outside_majority > 0])
    ids = sorted(peopled | {prec.geoid.iat[b] for b in blockers})
    (build / "enacted_splits.json").write_text(json.dumps(ids))
    log(f"enacted plans: {len(peopled)} precincts with people on both sides of a district line, "
        f"{len(ids) - len(peopled)} more where rounding can't keep a district in one piece: split along the enacted lines")
    return ids


def round_contiguously(enacted, cands, G, log):
    """Rounding split precincts can cut an enacted district in pieces (slivers of other districts between them).
    For each piece cut off from its district's main body, find the cheapest chain of split precincts that the
    district itself overlaps joining it back, and give the chain to the district -- precinct by precinct, only
    while the district each one leaves stays in one piece. Enacted maps then stay contiguous wherever the plan
    itself is; what remains are real gaps (water), which the enacted-plan links bridge."""
    import heapq

    def n_pieces(plan, d):
        nodes = np.flatnonzero(plan == d).tolist()
        return nx.number_connected_components(G.subgraph(nodes)) if nodes else 0

    blockers = set()
    for ch, cand in cands.items():
        plan = enacted[ch]
        overlap = {}
        for p_, ds in cand.items():
            for d_ in ds:
                overlap.setdefault(d_, set()).add(p_)
        moved = 0
        for d in sorted(set(plan[plan > 0].tolist())):
            for _ in range(10):
                comps = sorted(nx.connected_components(G.subgraph(np.flatnonzero(plan == d).tolist())),
                               key=lambda c: -len(c))
                if len(comps) < 2:
                    break
                main, piece = comps[0], comps[1]
                ok_nodes = overlap.get(d, set())
                # cheapest path from the piece to the main body: through d's own precincts (free) or split precincts
                # that overlap d (1 each)
                dist, prev, heap, goal = {}, {}, [], None
                for u in piece:
                    dist[u] = 0
                    heapq.heappush(heap, (0, u))
                while heap:
                    du, u = heapq.heappop(heap)
                    if du > dist.get(u, 1e9):
                        continue
                    if u in main:
                        goal = u
                        break
                    for v in G.neighbors(u):
                        w = 0 if plan[v] == d else (1 if v in ok_nodes else None)
                        if w is not None and du + w < dist.get(v, 1e9):
                            dist[v] = du + w
                            prev[v] = u
                            heapq.heappush(heap, (du + w, v))
                if goal is None:
                    break  # no chain of overlapping precincts: a real gap
                chain, u = [], goal
                while u in prev:
                    if plan[u] != d:
                        chain.append(u)
                    u = prev[u]
                done = bool(chain)
                for u in chain:
                    old = plan[u]
                    before = n_pieces(plan, old)
                    plan[u] = d
                    if old > 0 and n_pieces(plan, old) > before:
                        plan[u] = old  # would cut the district it leaves: split this precinct along the plan instead
                        blockers.add(int(u))
                        done = False
                        break
                    moved += 1
                if not done:
                    break
        if moved:
            log(f"{ch}: {moved} split precincts given to another district they overlap, to keep districts in one piece")
    return blockers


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
        # (hairline gaps between neighbors, e.g. a precinct's water and the land beside it, are closed first, or each
        # side's edge would be drawn inside the state)
        "outline": ("part", [0], to4326([shapely.MultiLineString([
            p.exterior for p in shapely.get_parts(shapely.buffer(shapely.union_all(
                shapely.buffer(prec.geometry.values, 1.0, quad_segs=2)), -1.0, quad_segs=2))])])),
    }
    args = []
    for name, (key, ids, geoms) in layers.items():
        src = outdir / f"tiles_{name}.geojsonl"
        _write_geojsonl(src, key, ids, geoms)
        args += ["-L", f"{name}:{src}"]
    tippecanoe = shutil.which("tippecanoe") or str(Path.home() / ".local/bin/tippecanoe")
    cmd = [tippecanoe, "-o", str(pmtiles_path), "--force",
           # from zoom 1, so Alaska shows when zoomed out
           "-Z", "1", "-z", "12", "--detect-shared-borders", "--no-feature-limit",
           "--no-tile-size-limit", "--no-tiny-polygon-reduction",
           "-P", "--quiet", *args]
    subprocess.run(cmd, check=True)
    log(f"tiles: {pmtiles_path.name} {pmtiles_path.stat().st_size / 1e6:.1f} MB "
        f"(layers: precincts, edges [{len(edge_geoms)}], outline)")


def r1(x):
    return [round(float(v), 1) for v in x]


# ---------------------------------------------------------------- main

def main(code, enacted_splits=None):
    st = STATES[code]
    raw = ROOT / "data/raw" / code
    build = ROOT / "data/build" / code
    web = ROOT / "web/public/data" / code
    if os.environ.get("MANDER_BUILD_OUT"):  # a trial build: write everything to another folder
        web = build = Path(os.environ["MANDER_BUILD_OUT"]).resolve() / code
    for p in (raw, build, web):
        p.mkdir(parents=True, exist_ok=True)
    if os.environ.get("MANDER_BUILD_OUT"):  # the site's ?trial switch opens the states listed here
        idx = build.parent / "index.json"
        idx.write_text(json.dumps(sorted(set(json.loads(idx.read_text()) if idx.exists() else []) | {code})))
    log = Log(build / "build_log.txt")
    log(f"=== build {code} ({st['name']}) ===")

    files = download_all(st, raw)
    prec = load_precincts(files["precincts"], st["crs"], st.get("vote_swaps", []), log)
    n = len(prec)

    blocks = load_blocks(files["blocks"], st["crs"], log)
    bl = assign_blocks(blocks, prec, log)
    land_geoms = None
    lenient = st.get("water_rule", "strict") == "lenient"  # state law accepts contiguity by water (DATA_SOURCES.md)
    estimated = []
    if st.get("split_by_plans"):
        prec, bl, estimated = split_by_plans(prec, bl, files, st, log)
    elif st.get("chambers"):
        # the few precincts where rounding to whole precincts can't keep an enacted district whole are split along
        # the enacted lines (votes estimated by population share): found early (land shapes only), or saved
        merge_empty_slivers(blocks, bl, prec, files, st, log)
        if enacted_splits is None:
            cache = build / "enacted_splits.json"
            enacted_splits = json.loads(cache.read_text()) if cache.exists() else \
                early_enacted_splits(prec, blocks, bl, files, st, build, log)
        if enacted_splits:
            prec, bl, estimated = split_by_plans(prec, bl, files, st, log, only=set(enacted_splits))
        n = len(prec)
    if st.get("estimated_all"):  # every unit's votes include an allocated share (Alaska early/absentee ballots)
        estimated = list(range(n))
    block_pts = block_pop = None
    if st.get("precinct_shapes") == "blocks":
        prec, land_geoms = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                water_max_km2=st.get("inland_water_km2", 0.0), lenient=lenient)
        # precincts in several pieces (precinct_pieces.py): empty pieces touching other precincts go to their
        # longest-bordered neighbor, then the shapes are rebuilt
        from precinct_pieces import merge_empty_pieces
        block_pts = shapely.point_on_surface(blocks.geometry.values)
        block_pop = bl.POP20.values.astype(float)
        pid_new = bl.pid.values.astype(np.int64).copy()
        # (empty pieces on the shapes with their water: an uninhabited island goes to whoever owns the water around it)
        if merge_empty_pieces(prec.geometry.values, block_pts, block_pop, pid_new, log):
            bl["pid"] = pid_new
            prec, land_geoms = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                    water_max_km2=st.get("inland_water_km2", 0.0), lenient=lenient)
    # populated extra pieces of a precinct become units of their own (precinct_pieces.split_populated_pieces)
    piece_parent = []  # parent unit of each split-off piece (units n_before.. in order)
    n_before = n
    if st.get("split_pieces", True):
        from precinct_pieces import split_populated_pieces
        if block_pts is None:
            block_pts = shapely.point_on_surface(blocks.geometry.values)
            block_pop = bl.POP20.values.astype(float)
        pid_new = bl.pid.values.astype(np.int64).copy()
        new = split_populated_pieces(land_geoms if land_geoms is not None else prec.geometry.values,
                                     block_pts, block_pop, pid_new, log)
        if new:
            piece_parent = [int(p_) for p_, _ in new]
            prec, estimated = append_pieces(prec, new, pid_new, block_pop, estimated)
            bl["pid"] = pid_new
            n = len(prec)
            if st.get("precinct_shapes") == "blocks":
                prec, land_geoms = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                        water_max_km2=st.get("inland_water_km2", 0.0), lenient=lenient)
                # empty bits left with the parent around a split-off piece now touch that piece: they join it
                from precinct_pieces import merge_empty_pieces
                pid_new = bl.pid.values.astype(np.int64).copy()
                if merge_empty_pieces(prec.geometry.values, block_pts, block_pop, pid_new, log):
                    bl["pid"] = pid_new
                    prec, land_geoms = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                            water_max_km2=st.get("inland_water_km2", 0.0),
                                                            lenient=lenient)
                fams = {}
                for k, par in enumerate(piece_parent):
                    fams.setdefault(par, [par]).append(n_before + k)
                g = prec.geometry.values.copy()
                n_isl = islands_to_nearest_kin(g, land_geoms, list(fams.values()), blocks, bl)
                if n_isl:
                    prec["geometry"] = g
                    log(f"precinct pieces: {n_isl} empty islands given to the nearest unit of their own precinct")
    pop = bl.groupby("pid").POP20.sum().reindex(range(n), fill_value=0).values.astype(int)
    prec["pop"] = pop
    prec["area"] = shapely.area(prec.geometry.values)

    edges, edge_geoms, outer = build_adjacency(prec, log, st.get("corner_fraction", 0.0), st.get("corner_max_m", 200.0))
    # boundaries through inland water (rivers, small lakes) count as land unless the state says otherwise: the
    # water belongs to the precincts on each bank, so such districts look continuous on the map
    link_geom, link_kind = {}, {}  # water links: their line (road, ferry route, sound boundary) and kind
    if land_geoms is not None:
        # shapes include their owned water: an edge is land only where the precincts' land touches; otherwise
        # they meet in water (a river, a lake) -- allowed, but a water crossing
        water_ids = land_contact_water_edges(edges, land_geoms, log)
        index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
        n_sound = sum(_add_link(edges, index, p, q, line, link_geom, link_kind, "sound")
                      for p, q, line in getattr(shapes_from_blocks, "lenient_pairs", []))
        if n_sound:
            log(f"lenient water: {n_sound} connections across wide enclosed water (state law accepts contiguity by water)")
        # water links: precincts facing each other across up to 2 km of open water, along a straight line that passes
        # over no other precinct (allowed; a water crossing)
        n0 = len(edges)
        edges, _ = add_water_edges(prec, edges, st.get("water_contiguity_m", 2000), log, land_close=1.0)
        # ...only between landmasses (an island, a barrier island): within one landmass the owned water (channels up
        # to ~400 m) is the only water connection, so a district can't skip around a bay by hopping its mouth
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        lk = [(x, y) for x, y, ln in edges[:n0] if ln > 0]
        _, mass = connected_components(coo_matrix((np.ones(len(lk)), ([x for x, _ in lk], [y for _, y in lk])),
                                                  shape=(len(prec), len(prec))), directed=False)
        geoms_ = prec.geometry.values
        kept = [e for e in edges[n0:] if mass[e[0]] != mass[e[1]]
                or shapely.distance(geoms_[e[0]], geoms_[e[1]]) <= SAME_LANDMASS_WATER_M]
        log(f"water links: {len(edges) - n0} across up to 2 km of open water; {len(edges) - n0 - len(kept)} dropped "
            f"(within one landmass and wider than {SAME_LANDMASS_WATER_M:.0f} m)")
        edges = edges[:n0] + kept
        for k in range(n0, len(edges)):
            link_kind[k] = "water"
        # bridges and tunnels (any road over open water: TIGER per county, local streets included), then ferries
        road_parts = []
        for cfips in sorted({str(c)[:5] for c in prec.county}):
            z = raw / "roads" / f"tl_2020_{cfips}_roads.zip"
            z.parent.mkdir(exist_ok=True)
            fetch(f"https://www2.census.gov/geo/tiger/TIGER2020/ROADS/tl_2020_{cfips}_roads.zip", z)
            road_parts.append(gpd.read_file(z).to_crs(st["crs"]).geometry.values)
        edges = add_bridges(prec, edges, np.concatenate(road_parts) if road_parts else None, link_geom, link_kind, log)
        # landmasses: connected over land (and owned water); a ferry or bridge doesn't make one
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        lk = [(x, y) for k, (x, y, ln) in enumerate(edges) if ln > 0]
        _, landmass = connected_components(coo_matrix((np.ones(len(lk)), ([x for x, _ in lk], [y for _, y in lk])),
                                                      shape=(len(prec), len(prec))), directed=False)
        edges = add_ferries(prec, edges, ROOT / "data/raw/US/ferry_routes.geojson", link_geom, link_kind, landmass, log)
    else:
        water_ids = []
        if st.get("water_contiguity_m"):
            edges, _water = add_water_edges(prec, edges, st["water_contiguity_m"], log, land_close=None)
        if st.get("links"):
            edges = add_links(prec, edges, st["links"], log)
    if land_geoms is not None:
        edges, link_geom, link_kind = drop_over_links(prec, edges, link_geom, link_kind, log)
    edges, synthetic, G = connect_components(prec, edges, log, same_county=st.get("island_same_county", False))

    enacted = assign_districts(bl, prec, files, st, build, log)
    cands = enacted.pop("_cands", {})
    noblock = enacted.pop("_noblock", set())
    if noblock:
        # Precincts that contain no block representative point: copy a neighbor's district.
        for ch in enacted:
            for p in sorted(noblock):
                nbrs = sorted(G.neighbors(p), key=lambda q: -prec["pop"].iat[q])
                enacted[ch][p] = next(enacted[ch][q] for q in nbrs if enacted[ch][q] >= 0)
        log(f"{len(noblock)} precincts contain no block points (pop 0); district copied from most populous neighbor")

    enacted_links = set()
    if cands:
        blockers = round_contiguously(enacted, cands, G, log)
        if blockers and not enacted_splits and not st.get("split_by_plans"):
            ids = sorted({re.sub(r"~p\d+$", "", prec.geoid.iat[b]) for b in blockers})
            log(f"rounding can't keep {len(blockers)} enacted districts' pieces together through {len(ids)} precincts: "
                f"rebuilding with those split along the enacted lines")
            (build / "enacted_splits.json").write_text(json.dumps(sorted(set(enacted_splits or []) | set(ids))))
            return main(code, enacted_splits=sorted(set(enacted_splits or []) | set(ids)))
    if st.get("enacted_contiguity"):
        before = {(x, y) for x, y, _ in edges}
        edges = connect_enacted(prec, edges, G, enacted, log)
        enacted_links = {k for k, (x, y, _) in enumerate(edges) if (x, y) not in before}

    no_rely = []
    if land_geoms is not None:
        water_ids = sorted(set(water_ids) | {k for k, (_, _, ln) in enumerate(edges) if ln <= 0})
        link_records(prec, edges, link_geom, link_kind, web, log, exempt=enacted_links)

    counties = pd.read_csv(files["counties"], sep="|", dtype=str)
    # (a national county list is fine too: only this state's rows are kept)
    county_names = {r.STATEFP + r.COUNTYFP: r.COUNTYNAME for r in counties.itertuples() if r.STATEFP == st["fips"]}
    county_names |= st.get("county_names", {})  # e.g. Connecticut's planning regions (county equivalents since 2022)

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
        # (a looser tolerance where the NYT file leaves out counties that report absentee votes countywide:
        # Oklahoma, South Dakota, Mississippi's Issaquena County -- see DATA_SOURCES.md)
        tol_off = st.get("official_tolerance", 0.005)
        check(abs(diff) <= tol_off, f"{name}: precinct total {ours:,} vs official {off:,} ({diff:+.3%}; tolerance ±{tol_off:.1%})")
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
        "bbox": st.get("bbox") or [round(float(v), 4) for v in prec.to_crs(4326).total_bounds],
        "n": n,
        "geoid": prec.geoid.tolist(),
        "county": prec.county.tolist(),
        "county_names": county_names,
        "pop": prec["pop"].astype(int).tolist(),
        "dem": prec.dem.astype(int).tolist(),
        "rep": prec.rep.astype(int).tolist(),
        "total": prec.total.astype(int).tolist(),
        "outer_len": r1(outer),
        "estimated": estimated,  # pids whose votes are estimated (reporting unit split between districts)
        "unit_label": st.get("unit_label", "precinct"),
        **({"estimate_note": st["estimate_note"]} if st.get("estimate_note") else {}),
        "area": r1(prec.area),
        # units n_before.. are populated pieces split off a precinct (parent = its unit number): plans made before
        # the split are carried over by giving each piece its parent's district (pipeline/split_translate.py)
        "split_pieces": {"n_before": n_before, "parent": piece_parent},
        "n_tile_edges": len(edge_geoms),  # graph.json's first edges are the drawn ones; links follow (no line)
    }
    if st["sources"].get("cousub"):  # town-level data: show town names
        cous = fetch(st["sources"]["cousub"], raw / "cousub.zip")
        precincts_json["names"] = unit_names(prec.geometry.values, prec.geoid.tolist(),
                                             st["crs"], cous, log)
    (web / "precincts.json").write_text(json.dumps(precincts_json, separators=(",", ":")))
    (web / "graph.json").write_text(json.dumps([[a, b, round(l, 1)] for a, b, l in edges], separators=(",", ":")))
    # boundaries through water (indices into graph.json): drawn as district lines, but a district joined only
    # through them still counts as crossing water
    piece_land, piece_links = [], {}
    if block_pts is not None:  # (every state with Census blocks: block-built shapes, or split pieces)
        # connections through a precinct's extra piece: across water -> a water connection (gap = its segment for
        # the crossing rule); through other precincts' land -> a district may not rely on it (listed for monitoring)
        from precinct_pieces import classify_pieces, edge_flags
        classes = classify_pieces(land_geoms if land_geoms is not None else prec.geometry.values, block_pts, block_pop,
                                  bl.pid.values.astype(np.int64))
        flags = edge_flags(edges, prec.geometry.values, classes)
        for e, (kind, seg) in sorted(flags.items()):
            a_, b_, _ = edges[e]
            if kind == "water":
                water_ids = sorted(set(water_ids) | {e})
                piece_links[str(e)] = [list(c) for c in seg.coords]
            else:
                piece_land.append(e)
            log(f"      precinct piece link ({kind}): {prec.geoid.iat[a_]} - {prec.geoid.iat[b_]}")
        log(f"precinct pieces: {len(classes)} precincts in several pieces; {sum(1 for k, _ in flags.values() if k == 'water')} "
            f"connections through a piece across water (water links), {len(piece_land)} through a separate land piece "
            f"(districts may not rely on these)")
    # connections no district may rely on: through a precinct's separate land piece, or across open water on the
    # same landmass with no bridge or ferry (classify_connections)
    piece_land = sorted(set(piece_land) | set(no_rely))
    (web / "piece_land_edges.json").write_text(json.dumps(piece_land))
    (web / "piece_links.json").write_text(json.dumps(piece_links))
    (web / "water_edges.json").write_text(json.dumps(water_ids))
    if land_geoms is not None:
        # water links that cross each other (water_cross.crossing_pairs_from: topology over the open water, with a
        # bounded detour), for the site's draw mode; the pipeline recomputes the same at selection
        from water_cross import crossing_pairs_from
        geoms_ = prec.geometry.values
        lines = {}
        for k, (a_, b_, ln) in enumerate(edges):
            if str(k) in piece_links:
                lines[k] = shapely.LineString(piece_links[str(k)])
            elif ln <= 0:
                lines[k] = link_geom.get(k) or shapely.shortest_line(geoms_[a_], geoms_[b_])
        is_w = bl.ALAND20.values == 0
        open_w = shapely.difference(
            shapely.union_all(list(shapely.buffer(blocks.geometry.values[is_w], 5.0)) + EXTRA_WATER),
            shapely.union_all(shapely.buffer(shapely.make_valid(geoms_), 0.0)))
        parts_ = [pt for pt in shapely.get_parts(open_w) if pt.area > 1e4]
        crossings = crossing_pairs_from(edges, lines, parts_)
        (web / "crossings.json").write_text(json.dumps(crossings))
        log(f"water links that cross each other: {len(crossings)} pairs")
    if land_geoms is not None:  # water is part of the precinct shapes now: no separate display-only lake borders
        (web / "lake_borders.json").write_text(json.dumps({"offset": len(edges), "pairs": []}))
    enacted_json = {
        ch: {"label": c["label"], "seats": c["seats"], "plan": c["plan"], "enacted": c["enacted"],
             "source": c["source"], "district": enacted[ch].tolist()}
        for ch, c in st["chambers"].items()
    }
    (web / "enacted.json").write_text(json.dumps(enacted_json, separators=(",", ":")))
    for f in sorted(web.iterdir()):
        log(f"wrote {f.relative_to(ROOT)} ({f.stat().st_size / 1e3:,.0f} kB)")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] == "--names-only" and sys.argv[1] in STATES:
        add_names_only(sys.argv[1])
    elif len(sys.argv) != 2 or sys.argv[1] not in STATES:
        raise SystemExit(f"usage: build_state.py <{'|'.join(STATES)}> [--names-only]")
    else:
        main(sys.argv[1])
