"""Build all static data for one state.

    .venv/bin/python pipeline/build/build_state.py NC

Downloads raw inputs (cached in data/raw/<STATE>/), builds intermediate files in
data/build/<STATE>/, validates, and only if validation passes writes the served
files to web/public/data/<STATE>/.
"""
import sys
from pathlib import Path

import json
import os
import pickle
import re
import shutil
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import zipfile

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import shapely

from pipeline.core.states import STATES

ROOT = Path(__file__).resolve().parents[2]

# Adjacency tuning (meters). Precinct shapes come from many county sources and
# contain small gaps/overlaps, so boundaries are matched within a tolerance.
SNAP_TOL = 2.0        # boundary of A within this distance of B counts as shared
MIN_SHARED = 10.0     # shorter contacts are treated as corner/point contacts (not rook)


STAGE = {"msg": "starting", "t0": 0.0}


def rss_gb(field="VmRSS"):
    """This process's memory in use now (VmRSS), or its peak so far (VmHWM), in GB."""
    try:
        for line in open("/proc/self/status"):
            if line.startswith(field + ":"):
                return int(line.split()[1]) / 1e6
    except OSError:
        pass
    return 0.0


def release_memory():
    """Hand memory freed by Python and GEOS back to the system (glibc keeps it otherwise, so a build's footprint
    only grows)."""
    import ctypes
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass


def stage(msg):
    """What the build is doing now (shown by the watchdog when a step runs long). Each new stage also returns freed
    memory to the system and records the memory in use (build log: mem_trace.txt)."""
    import time
    release_memory()
    STAGE["msg"], STAGE["t0"] = msg, time.time()
    if STAGE.get("trace"):
        STAGE["trace"].write(f"{time.strftime('%H:%M:%S')} now {rss_gb():6.2f} GB, peak so far {rss_gb('VmHWM'):6.2f} GB  "
                             f"{msg[:150]}\n")
        STAGE["trace"].flush()


def start_watchdog(every=120):
    """Print what the build is working on every `every` s while one stage runs long, so a stall shows where it is."""
    import threading
    import time
    if getattr(start_watchdog, "started", False):
        return
    start_watchdog.started = True
    if not STAGE["t0"]:
        STAGE["t0"] = time.time()

    def run():
        while True:
            time.sleep(every)
            mins = (time.time() - STAGE["t0"]) / 60
            if mins >= every / 60:
                print(f"  [still working, {mins:.1f} min on: {STAGE['msg']}; memory {rss_gb():.1f} GB]", flush=True)
    threading.Thread(target=run, daemon=True).start()


class Log:
    def __init__(self, path):
        self.f = open(path, "w")

    def __call__(self, *args):
        msg = " ".join(str(a) for a in args)
        print(msg, flush=True)
        self.f.write(msg + "\n")
        self.f.flush()
        stage(f"after: {msg[:120]}")


# ---------------------------------------------------------------- download

CENSUS_PAUSE_S = 20.0  # s: pause after each download from www2.census.gov (spacing downloads out, as asked)


class Rejected(Exception):
    """A site's firewall refused this one file. Only that file is skipped: other files from the site are still
    requested (a refusal of one file says nothing about the rest)."""


def fetch(url, dest):
    """Download once. Polite to the servers when several builds run at once: one download at a time across
    processes, a pause between requests, and a server's "too many requests" (429) or outage waited out
    (Retry-After when given, else growing waits)."""
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    import fcntl
    import time
    lock_path = ROOT / "data/raw/.download.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    rejected = ROOT / "data/raw/.rejected"  # files a site's firewall refused, one URL per line: never asked for again
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if dest.exists():  # (another build fetched it while this one waited)
            return dest
        host = urllib.parse.urlparse(url).netloc
        if rejected.exists() and url in rejected.read_text().split():
            raise Rejected(f"{url} was refused earlier (listed in {rejected}); not requesting it again")
        print(f"downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (redistricting-sim pipeline)"})
        tmp = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(8):
            try:
                with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f)
                if b"Request Rejected" in tmp.read_bytes()[:2000]:  # the site's firewall: stop, don't retry
                    tmp.unlink()
                    with open(rejected, "a") as fb:
                        fb.write(f"{url} {time.strftime('%Y-%m-%d %H:%M')}\n")
                    time.sleep(CENSUS_PAUSE_S if host == "www2.census.gov" else 1.0)
                    raise Rejected(f"{url} was refused by the site's firewall (this file only)")
                if dest.suffix == ".zip" and not zipfile.is_zipfile(tmp):  # an error page sent as a success
                    if attempt == 7:
                        raise SystemExit(f"FAIL: {url}: not a zip file after {attempt + 1} tries")
                    print(f"  got {tmp.stat().st_size} bytes that aren't a zip file; waiting {30 * 2 ** attempt} s")
                    time.sleep(min(30 * 2 ** attempt, 900))
                    continue
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or attempt == 7:
                    raise
                wait = e.headers.get("Retry-After")
                wait = int(wait) if wait and wait.isdigit() else 30 * 2 ** attempt
                print(f"  server answered {e.code}; waiting {wait} s")
                time.sleep(min(wait, 900))
            except (urllib.error.URLError, TimeoutError):
                if attempt == 7:
                    raise
                time.sleep(30 * 2 ** attempt)
        tmp.rename(dest)
        time.sleep(CENSUS_PAUSE_S if host == "www2.census.gov" else 1.0)  # (spaced out)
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
            if files[f"baf_{ch}"].suffix == ".py":  # made by a prep script (pipeline/prep), into the raw folder
                files[f"baf_{ch}"] = raw / f"baf_{ch}.zip"
            if not files[f"baf_{ch}"].exists():
                raise SystemExit(f"FAIL: {ch}: plan file {files[f'baf_{ch}']} not found")
            continue
        ext = ".txt" if c["baf"].lower().endswith((".txt", ".csv")) else ".zip"  # plain block files (Florida)
        files[f"baf_{ch}"] = fetch(c["baf"], raw / f"baf_{ch}{ext}")
    return files


# ---------------------------------------------------------------- official totals (state-specific parsers)

def official_totals_fec(path, code):
    """FEC "Official 2024 Presidential General Election Results" workbook (one row per state)."""
    from pipeline.build.build_us import fec_results  # noqa: PLC0415 (reads the .xlsx as XML; no extra deps)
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
OCEAN_WATER = []  # NHD sea/ocean features only (load_blocks): the open sea, for own_all_water states
KEEP_RULES_WATER = []  # own_all_water states: NHD rivers, and lakes/reservoirs over 250 km², kept under the usual rules
OWN_ALL_LAKE_M2 = 250e6  # (the user's limit, 2026-12-03: Lake Pontchartrain stays open)
SEA_WATER = []  # NHD sea/ocean, bay/inlet and estuary water, and any feature over OPEN_AREA and OPEN_WIDTH (load_blocks):
# split among precincts roughly (split_by_type)
NHD_SEA_FTYPES = [445, 312, 493]  # sea/ocean, bay/inlet, estuary (estuaries split roughly too: user, 2026-12-04)


# NHD feature types that are water (as TIGER counts it): lake/pond, reservoir, estuary (waterbodies); bay/inlet, canal,
# rapids, sea/ocean, stream/river (areas). Not: swamp/marsh, foreshore, inundation area, complex channels, structures.
NHD_WATER_FTYPES = [390, 436, 493, 312, 336, 431, 445, 460]


def load_blocks(path, crs, log, state_name=None):
    b = gpd.read_file(f"zip://{path}", columns=["GEOID20", "POP20", "ALAND20", "AWATER20"], engine="pyogrio")
    b = b.to_crs(crs)
    b["POP20"] = b.POP20.astype(int)
    log(f"Census blocks: {len(b)} blocks, POP20 total {b.POP20.sum():,}")
    # A block with both land and water is drawn as one polygon covering both (e.g. a barrier-island block with a
    # stretch of bay): cut the water out with the Census water areas (TIGER AREAWATER, per county), so precincts
    # follow the real shoreline. The water cut out joins the open water.
    mixed = np.flatnonzero((b.ALAND20.values > 0) & (b.AWATER20.astype(float).values > 0))
    EXTRA_WATER.clear()
    SEA_WATER.clear()
    OCEAN_WATER.clear()
    KEEP_RULES_WATER.clear()
    if len(mixed):
        aw = []
        if os.environ.get("MANDER_WATER", "nhd") == "nhd":
            # USGS National Hydrography Dataset (one file per state; MANDER_WATER=tiger: TIGER AREAWATER per county)
            nm = state_name.replace(" ", "_")
            z = fetch(f"https://prd-tnm.s3.amazonaws.com/StagedProducts/Hydrography/NHD/State/Shape/NHD_H_{nm}_State_Shape.zip",
                      Path(path).parent / "nhd" / f"NHD_H_{nm}_State_Shape.zip")
            import zipfile as _zf
            with _zf.ZipFile(z) as zz:  # (a big state's layer comes in numbered parts: NHDWaterbody_0.shp, _1, ...)
                layers = sorted(n for n in zz.namelist() if re.match(r"Shape/(NHDWaterbody|NHDArea)(_\d+)?\.shp$", n))
            for z, lyr in [(z, n) for n in layers]:
                if True:
                    g = gpd.read_file(f"zip://{z}!{lyr}", columns=["ftype"], engine="pyogrio",
                                      bbox=tuple(b.to_crs(4269).total_bounds))
                    g = g[g.ftype.isin(NHD_WATER_FTYPES)]
                    geo = shapely.make_valid(shapely.force_2d(g.to_crs(crs).geometry.values))  # (NHD has elevations)
                    aw.append(geo)
                    # rough split: sea/ocean, bay/inlet and estuary water, and any single feature too large for the exact one
                    # (bigger than OPEN_AREA and wider than OPEN_WIDTH: Long Island Sound, a Great Lake, Oneida Lake)
                    big = shapely.area(geo) > OPEN_AREA
                    big[big] = [_wider_than(x, OPEN_WIDTH) for x in geo[big]]
                    SEA_WATER.extend(geo[g.ftype.isin(NHD_SEA_FTYPES).values | big].tolist())
                    OCEAN_WATER.extend(geo[(g.ftype == 445).values].tolist())
                    keep = (g.ftype == 460).values | (g.ftype.isin([390, 436]).values & (shapely.area(geo) > OWN_ALL_LAKE_M2))
                    KEEP_RULES_WATER.extend(geo[keep].tolist())
            log(f"Census blocks: water from USGS NHD ({sum(len(a) for a in aw):,} features)")
        else:
            raw = Path(path).parent / "areawater"
            raw.mkdir(exist_ok=True)
            counties = sorted({g[:5] for g in b.GEOID20.values[mixed]})
            for c in counties:
                z = fetch(f"https://www2.census.gov/geo/tiger/TIGER2020/AREAWATER/tl_2020_{c}_areawater.zip",
                          raw / f"tl_2020_{c}_areawater.zip")
                g = gpd.read_file(f"zip://{z}", columns=["MTFCC"], engine="pyogrio").to_crs(crs)
                aw.append(g.geometry.values)
                OCEAN_WATER.extend(g.geometry.values[(g.MTFCC == "H2053").values].tolist())  # ocean / sea: no shore bands
        aw = np.concatenate(aw) if aw else np.array([])
        if len(aw) and os.environ.get("MANDER_ROUGH_WATER") == "1":
            # coarse water rules (user, 2026-12-06, for Alaska): every water body gets the fast rough split, not only
            # the sea, bays and estuaries
            SEA_WATER.extend(aw.tolist())
        if len(aw):
            # big features (the Gulf of Mexico, a sound) cut into 5 km tiles once, so each block's cut works on the few
            # tiles it touches, not on the whole sea (the same water, computed locally)
            from pipeline.build.water_display import TILE_M, _tiles
            nv = shapely.get_num_coordinates(aw)
            big = nv > 10_000
            if big.any():
                stage(f"Census blocks: cutting {int(big.sum())} large water features into {TILE_M / 1000:g} km tiles")
                aw = np.array(list(aw[~big]) + [t for g in aw[big] for t in _tiles(g, TILE_M)], dtype=object)
            stage(f"Census blocks: cutting the water out of {len(mixed):,} blocks with land and water")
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
                f"({cut_total / 1e6:,.0f} km², {'USGS NHD' if os.environ.get('MANDER_WATER', 'nhd') == 'nhd' else 'TIGER AREAWATER'})")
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


OPEN_AREA, OPEN_WIDTH = 200e6, 5000.0  # m², m: a lake or enclosed water bigger and wider than this stays open
WATER_BAND_M = 250.0  # m: a precinct owns sea, bay and river water this close to its shore, where it meets another shore


def _wider_than(poly, width):
    """Does the polygon contain a circle `width` across? (Its largest inscribed circle, found to within 10 m -- the
    same question as shrinking it by width / 2, which on a sound with 300,000 vertices needs over 6 GB.)"""
    if poly is None or poly.is_empty or poly.area < 3.14159 * (width / 2) ** 2:
        return False
    return shapely.length(shapely.maximum_inscribed_circle(poly, tolerance=min(10.0, width / 100))) >= width / 2


def split_by_type(part, mainland, near, tree, spacing):
    """{precinct: polygon}: a body of water split among the precincts on its shores by nearest shore -- exactly
    (equal distance) for rivers, ponds, small lakes and canals; roughly (shore points every `spacing` m)
    for open sea, bays and estuaries (USGS NHD sea/ocean, bay/inlet, estuary) and for any single USGS feature bigger than OPEN_AREA and
    wider than OPEN_WIDTH (Long Island Sound, not the Hudson joined to it), where nothing is across and the exact
    middle doesn't matter (and the exact split is slowest)."""
    from pipeline.build.water_display import voronoi_pieces
    rough = _polygonal(shapely.Polygon())
    if SEA_WATER:
        if getattr(split_by_type, "n", -1) != len(SEA_WATER):  # (index the sea polygons once per state)
            split_by_type.geoms = np.array(SEA_WATER, dtype=object)
            split_by_type.tree, split_by_type.n = shapely.STRtree(split_by_type.geoms), len(SEA_WATER)
        hit = split_by_type.tree.query(part, predicate="intersects")
        if len(hit):
            rough = _polygonal(shapely.make_valid(shapely.intersection(part, shapely.union_all(split_by_type.geoms[hit]))))
    rest = _polygonal(shapely.make_valid(shapely.difference(part, rough))) if not rough.is_empty else part
    regions = [(g, True) for g in shapely.get_parts(rough)]
    regions += [(g, False) for g in shapely.get_parts(rest)]  # (a big feature is in SEA_WATER already)
    if len(regions) == 1:
        return voronoi_pieces(part, mainland, near, spacing, rough=regions[0][1])
    cells = {}
    for k_reg, (reg, rgh) in enumerate(regions):
        if reg.area <= 1.0:
            continue
        nr = tree.query(reg, predicate="dwithin", distance=5.0).tolist()
        stage(f"water split, region {k_reg + 1}/{len(regions)} ({'rough' if rgh else 'exact'}): {reg.area / 1e6:,.1f} km², "
              f"{len(nr)} shore precincts, {len(shapely.get_coordinates(reg)):,} vertices")
        if not nr:
            continue
        if rgh or len(nr) == 1:
            got = voronoi_pieces(reg, mainland, nr, spacing, rough=rgh)
        else:
            got = _exact_simplified(reg, mainland, nr, spacing)
        for i, w in got.items():
            cells.setdefault(i, []).append(w)
    return {i: _polygonal(shapely.make_valid(shapely.union_all(ws))) for i, ws in cells.items()}


EXACT_SIMPLIFY_M = 5.0  # the exact split works on the water piece simplified to 5 m (user, 2026-12-04)


def _exact_simplified(reg, mainland, nr, spacing):
    """Exact split of one water piece, computed on its outline simplified to EXACT_SIMPLIFY_M (the dividing lines
    move by at most about that much; a shoreline of 400,000 points took over half an hour), then cut back to the
    piece itself: each precinct gets its cell inside the real piece, and the slivers between the simplified and the
    real outline go to the cell they share the most boundary with."""
    from pipeline.build.water_display import voronoi_pieces
    simple = _polygonal(shapely.make_valid(shapely.simplify(reg, EXACT_SIMPLIFY_M, preserve_topology=True)))
    if simple.is_empty:
        return voronoi_pieces(reg, mainland, nr, spacing)
    got = voronoi_pieces(simple, mainland, nr, spacing)
    ids = list(got)
    if not ids:
        return {}
    clipped = {i: _polygonal(shapely.make_valid(shapely.intersection(got[i], reg))) for i in ids}
    left = _polygonal(shapely.make_valid(shapely.difference(reg, shapely.union_all(list(clipped.values())))))
    ids = [i for i in ids if not clipped[i].is_empty]
    if not ids:  # (nothing of the simplified split inside the piece: split the piece itself)
        return voronoi_pieces(reg, mainland, nr, spacing)
    if not left.is_empty:
        arr = np.array([clipped[i] for i in ids], dtype=object)
        tree = shapely.STRtree(arr)
        add = {}
        halo = {}  # each cell's 1 cm halo, made once (not once per sliver: a cell can have thousands of slivers)

        def touch(j, q):
            if j not in halo:
                halo[j] = shapely.buffer(arr[j], 0.01)
                shapely.prepare(halo[j])
            x0, y0, x1, y1 = shapely.bounds(q)
            return shapely.length(shapely.intersection(shapely.boundary(q),
                                                       shapely.clip_by_rect(halo[j], x0 - 1, y0 - 1, x1 + 1, y1 + 1)))
        for q in shapely.get_parts(left):
            if q.area <= 0:
                continue
            cand = tree.query(q, predicate="dwithin", distance=EXACT_SIMPLIFY_M * 2)
            if not len(cand):
                cand = [int(tree.nearest(q))]
            j = max(cand, key=lambda j: touch(int(j), q)) if len(cand) > 1 else cand[0]
            add.setdefault(ids[int(j)], []).append(q)
        for i, qs in add.items():
            clipped[i] = _polygonal(shapely.make_valid(shapely.union_all([clipped[i], *qs])))
    return {i: clipped[i] for i in ids}


WATER_CKPT = {}  # {"dir": the build folder, "key": the inputs' signature}: set by main for the water-step checkpoints


def owned_water(land, blocks, bl, max_area, lenient, log, spacing=100.0, own_all=False):
    """Each precinct's share of the water (methodology, Data), by one rule: water joined to the sea (open water that
    reaches the ocean coastline), or bigger than OPEN_AREA and wider than OPEN_WIDTH, is open -- except where the band
    of WATER_BAND_M along a shore meets the band of another precinct's shore across (rivers and channels up to
    ~500 m; only the meeting part, not the whole strip along that shore); all other water (ponds, lakes, river reaches
    and bays cut off between narrows) is owned. Owned water is split among the precincts on its shores by nearest
    mainland shore (Voronoi), and water a precinct's land doesn't touch is never its own. Lenient states (whose law
    accepts contiguity by water): precincts facing each other across open enclosed water are connected too --
    returned as links (their full nearest-shore cells share a boundary away from the ocean coastline), not drawn.
    (`max_area`: kept only as the switch that turns water ownership on.) Returns ({precinct: polygon}, [(p, q, line)])."""
    is_w = bl.ALAND20.values == 0
    if not is_w.any() and not EXTRA_WATER:
        return {}, []
    # water: the water blocks and the water cut out of mixed blocks. Census blocks tile the state, so this never
    # overlaps a unit built from land blocks; only a unit with no land block keeps its own (precinct file) shape,
    # which can reach into the water -- only those are subtracted (not the whole state's land: slow in a marshy state)
    # checkpoint (2026-12-05): the merged water bodies, saved once the merge is done (an hour in Texas), so a build
    # that dies later in the water step restarts at its bodies; the bodies' flags (own_all) saved with them
    ck_m = WATER_CKPT["dir"] / "checkpoint_water_merged.pkl" if WATER_CKPT else None
    merged = None
    if ck_m is not None and ck_m.exists():
        try:
            with open(ck_m, "rb") as fh:
                merged = pickle.load(fh)
            if merged.get("key") != WATER_CKPT["key"]:
                merged = None
        except Exception as e:
            log(f"checkpoint (merged water): not usable ({e})")
            merged = None
    if merged is not None:
        parts, water_km2 = merged["parts"], merged["water_km2"]
        own_ids = {id(g) for g, fl in zip(parts, merged["own"]) if fl}
        sea_ids = {id(g) for g, fl in zip(parts, merged["sea"]) if fl}
        del merged
        EXTRA_WATER.clear()
        log(f"checkpoint: merged water loaded from the last run ({len(parts):,} bodies)")
    else:
        stage(f"water step: merging {int(is_w.sum()):,} water blocks and {len(EXTRA_WATER):,} water pieces cut from "
              f"mixed blocks")
        # (the water blocks and the water pieces cut from mixed blocks don't overlap -- they come from different blocks --
        # so they form a coverage: merged along shared edges, far faster and lighter than a general union, which took
        # over 30 min and 11 GB for Texas; the general union only if the coverage merge fails)
        wgeoms = np.array([g for g in list(blocks.geometry.values[is_w]) + EXTRA_WATER if g is not None and not g.is_empty],
                          dtype=object)
        EXTRA_WATER.clear()  # (merged into wgeoms: not needed again)
        try:
            water = shapely.coverage_union_all(wgeoms)
        except shapely.errors.GEOSException:
            # overlapping pieces (NHD's layers overlap, so the pieces cut from them do): cleaned into a coverage first
            # (overlaps given to one side, edges matched), then merged the same fast way; a general union only if that fails
            # (cleaning 79,000 pieces into a coverage took 12 GB for Texas): a union per group of touching pieces
            # (disjoint subsets), much lighter than one union of everything; a general union on a 1 cm grid last
            stage(f"water step: merging {len(wgeoms):,} overlapping water pieces by touching groups")
            try:
                water = shapely.disjoint_subset_union_all(shapely.make_valid(wgeoms))
            except Exception:
                water = shapely.union_all(wgeoms, grid_size=0.01)
        with_land = set(bl.pid.values[~is_w].tolist())
        own_shape = [land[i] for i in range(len(land)) if i not in with_land and land[i] is not None and not land[i].is_empty]
        if own_shape:
            water = shapely.difference(water, shapely.union_all(own_shape))
        del wgeoms  # (merged: the pieces aren't needed again)
        if own_all or water.geom_type != "MultiPolygon":
            water = _polygonal(shapely.make_valid(water))
        else:
            # body by body (2026-12-24): repairing the state's water as one shape took 5-8 GB (North Dakota, Mississippi: killed),
            # and only bodies touching along an edge made it invalid; they are taken apart below anyway
            water = shapely.multipolygons([x for g in shapely.make_valid(shapely.get_parts(water)) for y in shapely.get_parts(g)
                                           for x in shapely.get_parts(_polygonal(y)) if not x.is_empty])
        own_ids, sea_ids = set(), set()
        if own_all:
            # own_all_water (Louisiana's bayous): all water is divided among the precincts on its shores (each keeping
            # only pieces joined to its land), except the open sea (NHD sea/ocean), rivers, and lakes over 250 km², which
            # keep the usual rules
            # the open sea (NHD sea/ocean) is left open with no shore bands at all (user, 2026-12-04: Louisiana's Gulf
            # band step ran out of memory twice); rivers and big lakes keep the usual rules
            def _union_hit(geoms):
                arr = np.array(geoms, dtype=object)
                hit = shapely.STRtree(arr).query(water, predicate="intersects") if len(arr) else []
                return shapely.union_all(arr[hit]) if len(hit) else shapely.Polygon()
            oc = _union_hit(OCEAN_WATER)
            keep = shapely.difference(_union_hit(KEEP_RULES_WATER), oc)
            own_w = _polygonal(shapely.make_valid(shapely.difference(water, shapely.union_all([oc, keep]))))
            sea_w = _polygonal(shapely.make_valid(shapely.intersection(water, oc)))
            usual = _polygonal(shapely.make_valid(shapely.intersection(water, keep)))
            own_parts = [g for g in shapely.get_parts(own_w) if g.area > 1.0]
            own_ids = {id(g) for g in own_parts}
            sea_parts = [g for g in shapely.get_parts(sea_w) if g.area > 1.0]
            sea_ids = {id(g) for g in sea_parts}
            parts = own_parts + sea_parts + [g for g in shapely.get_parts(usual) if g.area > 1.0]
        else:
            parts = [g for g in shapely.get_parts(water) if g.area > 1.0]  # (every body of water, however small: a sliver of river left to nobody shows as a gap)
        # the merged water is not needed past here: the bodies above are copies of it, so keeping it held the state's water
        # twice for the whole loop (several GB in Texas; the bands step of its coast ran out of memory, 2026-12-04)
        water_km2 = water.area / 1e6
        del water
        if own_all:
            del own_w, sea_w, usual
        release_memory()
        if ck_m is not None:
            try:
                with open(ck_m, "wb") as fh:
                    pickle.dump({"key": WATER_CKPT["key"], "parts": parts, "water_km2": water_km2,
                                 "own": [id(g) in own_ids for g in parts], "sea": [id(g) in sea_ids for g in parts]},
                                fh, protocol=5)
                log(f"checkpoint: merged water saved ({ck_m.stat().st_size / 1e6:,.0f} MB)")
            except Exception as e:
                log(f"checkpoint (merged water): not saved ({e})")
    coast = gpd.read_file(ROOT / "data/raw/US/coastline.zip").to_crs(blocks.crs)
    xmin, ymin, xmax, ymax = shapely.total_bounds(land)
    coast = coast.cx[xmin - 5e4:xmax + 5e4, ymin - 5e4:ymax + 5e4]
    coastline = shapely.union_all(coast.geometry.values) if len(coast) else None
    sea_zone = shapely.buffer(coastline, 200.0) if coastline is not None else None  # touching the coastline
    if sea_zone is not None:
        shapely.prepare(sea_zone)  # (tested against every body of water)
    ocean = shapely.buffer(coastline, 3000.0) if (lenient and coastline is not None) else None
    tree = shapely.STRtree(land)
    # nearest-shore split by mainland shores: a precinct's land in several pieces splits by its largest piece
    mainland = np.array([max(shapely.get_parts(g), key=lambda x: x.area) if len(shapely.get_parts(g)) > 1 else g
                         for g in land], dtype=object)
    out, pairs = {}, []
    owned_area = band_area = 0.0
    n_open = 0
    open_parts = []

    def is_open(w):  # joined to the sea, or big and wide (own_all_water: never for the divided water)
        if id(w) in own_ids:
            return False
        return (sea_zone is not None and w.intersects(sea_zone)) or (w.area > OPEN_AREA and _wider_than(w, OPEN_WIDTH))

    zones = {}

    def band_zone(i):  # (each precinct's band zone, once: a town touches many ponds)
        if i not in zones:
            zones[i] = shapely.buffer(shapely.simplify(land[i], EXACT_SIMPLIFY_M), WATER_BAND_M, quad_segs=4)
        return zones[i]

    reaches, touches = {}, {}
    MEET = 2 * WATER_BAND_M + 1.0  # a band meets the shore across within two bands of it

    def shore_near(g, box, pad):  # the outline of g near a box (all that can be the nearest land to it)
        x0, y0, x1, y1 = shapely.bounds(box)
        # simplified to 5 m before it is widened into a band (user, 2026-12-05: a detailed coastline's widened outline
        # took 4-5 GB at once in Texas)
        return shapely.simplify(shapely.clip_by_rect(shapely.boundary(g), x0 - pad, y0 - pad, x1 + pad, y1 + pad),
                                EXACT_SIMPLIFY_M)

    def reach(i, j, c, big):  # where i's band piece c meets j's shore across the water: within MEET of j's land, but
        # not near where their land touches (neighbors along one shore meet there trivially, at the end of their border).
        # A body with many shore precincts (a sea): only j's outline near c is widened, and nothing is kept -- whole
        # widened shapes for every shore precinct of the Gulf took over 13 GB
        if big:
            r = shapely.buffer(shore_near(land[j], c, MEET), MEET, quad_segs=4)
        else:
            if j not in reaches:
                reaches[j] = shapely.buffer(shapely.simplify(land[j], EXACT_SIMPLIFY_M), MEET, quad_segs=4)
            r = reaches[j]
        if big:
            # only where their land touches near c can matter (within MEET of it): that stretch alone, kept nowhere
            # (a cache of whole shared borders widened by MEET, for every touching pair along a coast, took 15 GB)
            t = shapely.intersection(shapely.buffer(shore_near(land[i], c, MEET + 2.0), 2.0, quad_segs=2),
                                     shore_near(land[j], c, MEET + 2.0))
            return r if t.is_empty else shapely.difference(r, shapely.buffer(t, MEET, quad_segs=4))
        k = (min(i, j), max(i, j))
        if k not in touches:
            t = shapely.intersection(shapely.buffer(land[i], 2.0, quad_segs=2), land[j])
            touches[k] = None if t.is_empty else shapely.buffer(t, MEET, quad_segs=4)
        return r if touches[k] is None else shapely.difference(r, touches[k])

    def add(i, g, touch):  # pieces of g touching `touch` (the precinct's land, or land + its band)
        nonlocal owned_area
        for c in shapely.get_parts(g):
            if not c.is_empty and c.area > 1.0 and shapely.distance(c, touch) < 1.0:
                out.setdefault(i, []).append(c)
                owned_area += c.area

    import time as _t
    tm = {"split": 0.0, "bands": 0.0}
    # first, all at once: a body of water with one precinct on its shore (most ponds) is that precinct's whole if
    # closed, or stays open if joined to the sea -- only water shared by several precincts goes through the loop below
    parr = np.array(parts, dtype=object)
    qa, qb = tree.query(parr, predicate="dwithin", distance=5.0)
    cnt = np.bincount(qa, minlength=len(parr))
    one = cnt == 1
    owner1 = np.full(len(parr), -1)
    owner1[qa[one[qa]]] = qb[one[qa]]
    openf = shapely.intersects(sea_zone, parr) if sea_zone is not None else np.zeros(len(parr), dtype=bool)
    for k in np.flatnonzero(shapely.area(parr) > OPEN_AREA):
        openf[k] |= _wider_than(parr[k], OPEN_WIDTH)
    if own_ids:
        openf[np.array([id(g) in own_ids for g in parr])] = False
    k1 = np.flatnonzero(one & ~openf)
    k1 = k1[shapely.distance(parr[k1], land[owner1[k1]]) < 1.0] if len(k1) else k1
    for k in k1.tolist():
        out.setdefault(int(owner1[k]), []).append(parr[k])
        owned_area += parr[k].area
    k2 = np.flatnonzero(one & openf)
    n_open += len(k2)
    open_parts.extend(parr[k2].tolist())
    log(f"owned water: {len(k1)} bodies with one precinct on their shore owned whole, {len(k2)} joined to the sea left "
        f"open, {int((cnt >= 2).sum())} shared by several precincts")
    parts = parr[cnt >= 2].tolist()
    # checkpoint (2026-12-05): progress through the shared bodies, saved every 10 minutes (and right after a slow split,
    # before its bands), so a build that dies here restarts at the body it was on. Only what the loop added is saved
    # (the single-owner bodies above are recomputed in seconds).
    ck_p = WATER_CKPT["dir"] / "checkpoint_water_progress.pkl" if WATER_CKPT else None
    base_len = {i: len(v) for i, v in out.items()}
    base_open = len(open_parts)
    k_start, pending = 0, None
    if ck_p is not None and ck_p.exists():
        try:
            with open(ck_p, "rb") as fh:
                pr = pickle.load(fh)
            if pr.get("key") == WATER_CKPT["key"] and pr.get("n") == len(parts):
                for i, gs in pr["added"].items():
                    out.setdefault(i, []).extend(gs)
                open_parts.extend(pr["open"])
                pairs.extend(pr["pairs"])
                owned_area, band_area, n_open, tm = pr["owned_area"], pr["band_area"], pr["n_open"], pr["tm"]
                k_start, pending = pr["next"], pr.get("cells")
                log(f"checkpoint: water step resumed at body {k_start + 1:,} of {len(parts):,}"
                    + (" (its split already done)" if pending else ""))
            del pr
        except Exception as e:
            log(f"checkpoint (water progress): not usable ({e})")
            k_start, pending = 0, None
    last_save = _t.time()

    def save_progress(next_k, cells_now=None):
        nonlocal last_save
        if ck_p is None:
            return
        try:
            added = {i: v[base_len.get(i, 0):] for i, v in out.items() if len(v) > base_len.get(i, 0)}
            tmp_p = ck_p.with_suffix(".tmp")
            with open(tmp_p, "wb") as fh:
                pickle.dump({"key": WATER_CKPT["key"], "n": len(parts), "next": next_k, "added": added,
                             "open": open_parts[base_open:], "pairs": pairs, "owned_area": owned_area,
                             "band_area": band_area, "n_open": n_open, "tm": tm,
                             "cells": (next_k, cells_now) if cells_now is not None else None}, fh, protocol=5)
            tmp_p.replace(ck_p)  # (never a half-written checkpoint)
            log(f"checkpoint: water step saved at body {next_k + 1:,} of {len(parts):,}"
                + (" (its split done)" if cells_now is not None else ""))
        except Exception as e:
            log(f"checkpoint (water progress): not saved ({e})")
        last_save = _t.time()

    for k_part, part in enumerate(parts):
        if k_part < k_start:
            continue  # (done in an earlier run: restored from the checkpoint)
        if _t.time() - last_save > float(os.environ.get("MANDER_CKPT_EVERY_S", 600)):  # (env: tests)
            save_progress(k_part)
        near = tree.query(part, predicate="dwithin", distance=5.0).tolist()
        t_part = _t.time()
        desc = (f"body {k_part + 1}/{len(parts)}: {part.area / 1e6:,.1f} km², {len(near)} shore precincts, "
                f"{shapely.length(shapely.boundary(part)) / 1000:,.0f} km of shore, "
                f"{len(shapely.get_coordinates(part)):,} vertices")
        stage(f"water step, {desc}")
        if not near:
            continue
        if id(part) in sea_ids:  # (own_all_water: the open sea stays open, no split, no bands)
            n_open += 1
            open_parts.append(part)
            continue
        t0 = _t.time()
        if pending is not None and pending[0] == k_part:
            cells = pending[1]  # (this body's split, saved before its bands in an earlier run)
            pending = None
        else:
            cells = split_by_type(part, mainland, near, tree, spacing)
            tm["split"] += _t.time() - t0
            if _t.time() - t0 > 300:
                save_progress(k_part, cells)  # (a slow split: saved before the bands)
        stage(f"water step, bands of {desc}")
        if not is_open(part):
            for i, g in cells.items():  # owned whole (a pond, a lake, a river reach not joined to the sea)
                add(i, g, land[i])
            continue
        n_open += 1
        open_parts.append(part)
        if len(near) == 1:
            continue  # one precinct on its shores: no bands to meet
        # bands along each shore, kept where they meet the band of a precinct across the water
        t0 = _t.time()
        # (as the water split's tiling: a sea -- bands from nearby outline only, nothing kept; always so in own_all_water
        # states, whose marsh precincts' whole-land buffers took over 11 GB on an 86 km² river body in Louisiana)
        big = len(near) > 50 or own_all
        kept = []
        # no bands on the open Gulf (USGS sea/ocean water), in every state (user, 2026-12-05; Louisiana's own_all rule
        # already skips its sea): bands only in bays, channels and inland water
        oc_here = None
        if OCEAN_WATER:
            if getattr(owned_water, "ocean_n", -1) != len(OCEAN_WATER):
                owned_water.ocean_geoms = np.array(OCEAN_WATER, dtype=object)
                owned_water.ocean_tree, owned_water.ocean_n = shapely.STRtree(owned_water.ocean_geoms), len(OCEAN_WATER)
            hit = owned_water.ocean_tree.query(part, predicate="intersects")
            if len(hit):
                oc_here = _polygonal(shapely.make_valid(shapely.intersection(
                    shapely.union_all(owned_water.ocean_geoms[hit]), part)))
                oc_here = None if oc_here.is_empty else oc_here

        def no_sea(b):  # a band without the open sea in it
            if oc_here is None or b.is_empty:
                return b
            x0, y0, x1, y1 = shapely.bounds(b)
            sea = shapely.clip_by_rect(oc_here, x0 - 1, y0 - 1, x1 + 1, y1 + 1)
            return b if sea.is_empty else _polygonal(shapely.make_valid(shapely.difference(b, sea)))
        if big:
            # one precinct's band at a time, and the precincts across it found from their land (within a band of it),
            # not from every band held at once (a Gulf body's 1,000+ bands took 9-11 GB)
            near_set = set(near)
            for k_i, i in enumerate(list(cells)):
                g = cells[i] if lenient else cells.pop(i)  # (a cell is done once its band is: freed, unless needed below)
                if k_i % 50 == 49:
                    release_memory()  # (hand memory back inside the step too: Texas grew 5 GB in one body)
                band = no_sea(shapely.intersection(g, shapely.buffer(shore_near(land[i], g, WATER_BAND_M), WATER_BAND_M,
                                                                     quad_segs=4)))
                for c in shapely.get_parts(band):
                    if c.is_empty or shapely.distance(c, land[i]) >= 1.0:
                        continue
                    across = {int(j) for j in tree.query(c, predicate="dwithin", distance=WATER_BAND_M + 1.0)
                              if j != i and int(j) in near_set}
                    if not across:
                        continue
                    meet = _polygonal(shapely.make_valid(shapely.intersection(
                        c, shapely.union_all([reach(i, j, c, True) for j in across]))))
                    for m in shapely.get_parts(meet):
                        if m.area > 1.0 and shapely.distance(m, land[i]) < 1.0:
                            out.setdefault(i, []).append(m)
                            owned_area += m.area
                            band_area += m.area
                del band
            release_memory()
        flat = [] if big else [(i, c) for i, g in cells.items() for c in shapely.get_parts(no_sea(shapely.intersection(g, band_zone(i))))
                               if not c.is_empty and shapely.distance(c, land[i]) < 1.0]
        if flat:
            bt = shapely.STRtree([c for _, c in flat])
            for x, (i, c) in enumerate(flat):
                across = {flat[y][0] for y in bt.query(shapely.buffer(c, 1.0), predicate="intersects")
                          if y != x and flat[y][0] != i}
                if not across:
                    continue
                # only where the bands meet (the narrows: within two bands of the shore across), not the whole strip
                # along this shore (a band running down a coast would otherwise be kept for one narrows at its end)
                meet = _polygonal(shapely.make_valid(shapely.intersection(
                    c, shapely.union_all([reach(i, j, c, big) for j in across]))))
                for m in shapely.get_parts(meet):
                    if m.area > 1.0 and shapely.distance(m, land[i]) < 1.0:
                        out.setdefault(i, []).append(m)
                        owned_area += m.area
                        band_area += m.area
                        kept.append((i, m))
        tm["bands"] += _t.time() - t0
        # (water the kept bands seal off from the sea is enclosed: fill_enclosed_gaps colors it at the end)
        if _t.time() - t_part > 30:
            log(f"    water step: {desc} took {(_t.time() - t_part) / 60:.1f} min (split {(t0 - t_part) / 60:.1f})")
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
    # (for add_bridges: roads over open water -- owned water is inside the precinct shapes and cut away there anyway;
    # the whole state's merged water is not kept: in Texas it held gigabytes until the end of the build)
    owned_water.water = shapely.union_all(open_parts) if open_parts else None
    owned_water.owned = out  # (for the crossing step: open water = water minus owned)
    log("owned water timing: " + ", ".join(f"{k} {v / 60:.1f} min" for k, v in tm.items()))
    owned_water.open_parts = open_parts  # (which counties' roads are needed)
    log(f"owned water: {len(parts)} bodies ({water_km2:,.0f} km²); {n_open} open (joined to the sea, or over "
        f"{OPEN_AREA / 1e6:g} km² and {OPEN_WIDTH / 1000:g} km wide); {owned_area / 1e6:,.0f} km² owned in all, "
        f"{band_area / 1e6:,.0f} km² of it in {WATER_BAND_M:.0f} m bands where shores meet; split by nearest mainland shore"
        f"{f'; lenient: {len(pairs)} pairs facing each other across open enclosed water' if lenient else ''}")
    return out, pairs


def _absorb_empty_parts(geoms, land_geoms, blocks, bl):
    """Detached parts of a precinct with nobody in them (an uninhabited island in someone's water, marsh islets of a
    mostly-water block, water cut off from its owner's land) that touch other precincts go to the one sharing the
    longest border, on the final shapes. All moves are decided first, then each precinct is rebuilt once; an islet a
    town line cuts in two (each side's part touching the other's) goes whole to the side holding the larger part.
    No votes move. Modifies geoms and land_geoms in place; returns the number of parts moved."""
    pts = shapely.point_on_surface(blocks.geometry.values)
    ptree = shapely.STRtree(pts[bl.POP20.values > 0])
    tree = shapely.STRtree(geoms)
    moves = []  # (from, part, to)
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
            box = shapely.box(*shapely.bounds(shapely.buffer(q, 2.0)))
            for j in tree.query(q, predicate="intersects"):
                if j != i:
                    near = shapely.intersection(geoms[j], box)  # (the neighbor's outline near this part only)
                    ln = shapely.length(shapely.intersection(shapely.boundary(q), shapely.boundary(near)))
                    if ln > best_len:
                        best, best_len = int(j), ln
            if best is not None:  # (else an island in open water: stays its precinct's)
                moves.append((i, q, best))
    # two parts swapping into each other's precinct while touching: one islet -- the smaller part's move stands
    cancel = set()
    into = {}
    for m, (i, q, j) in enumerate(moves):
        into.setdefault((i, j), []).append(m)
    for m, (i, q, j) in enumerate(moves):
        for m2 in into.get((j, i), []):
            q2 = moves[m2][1]
            if m < m2 and shapely.distance(q, q2) < 1.0:
                cancel.add(m if q.area >= q2.area else m2)
    removed, added, added_land = {}, {}, {}
    for m, (i, q, j) in enumerate(moves):
        if m in cancel:
            continue
        removed.setdefault(i, []).append(q)
        added.setdefault(j, []).append(q)
        lq = shapely.intersection(land_geoms[i], q)
        if not lq.is_empty:
            added_land.setdefault(j, []).append(lq)
    for i, qs in removed.items():
        geoms[i] = _polygonal(shapely.make_valid(shapely.difference(geoms[i], shapely.union_all(qs))))
        land_geoms[i] = _polygonal(shapely.make_valid(shapely.difference(land_geoms[i], shapely.union_all(qs))))
    for j, qs in added.items():
        geoms[j] = _polygonal(shapely.make_valid(shapely.union_all([geoms[j]] + qs)))
    for j, ls in added_land.items():
        land_geoms[j] = _polygonal(shapely.make_valid(shapely.union_all([land_geoms[j]] + ls)))
    return sum(len(v) for v in removed.values())


def fill_enclosed_gaps(geoms):
    """The last word on gaps: any area left to nobody but completely surrounded by precincts (a hole in the state's
    shape -- a sliver of river, a pond, water sealed off from the sea by owned narrows) is split among the precincts
    around it by equal distance to their shores (water_display.voronoi_pieces). Exempt, as everywhere: a lake bigger
    than OPEN_AREA and wider than OPEN_WIDTH stays open. (A salt pond inside one town is joined to the sea through
    its unowned inlet, so it isn't enclosed and stays open.) Modifies geoms in place; returns (pieces, area)."""
    from pipeline.build.water_display import voronoi_pieces
    fill_enclosed_gaps.pieces = []
    u = shapely.union_all(geoms)
    tree = shapely.STRtree(geoms)
    n = area = 0
    adds = {}  # precinct -> its gap pieces (joined once, below)
    for poly in shapely.get_parts(u):
        for ring in poly.interiors:
            hole = shapely.Polygon(ring)
            if hole.area <= 1.0 or (hole.area > OPEN_AREA and _wider_than(hole, OPEN_WIDTH)):
                continue
            inside = tree.query(hole, predicate="intersects")
            gap = _polygonal(shapely.make_valid(shapely.difference(hole, shapely.union_all(geoms[inside])))) \
                if len(inside) else hole
            for piece in shapely.get_parts(gap):
                if piece.area <= 1.0:
                    continue
                around = tree.query(piece, predicate="dwithin", distance=1.0).tolist()
                if not around:
                    continue
                for i, w in voronoi_pieces(piece, geoms, around, 100.0).items():
                    adds.setdefault(i, []).append(w)
                fill_enclosed_gaps.pieces.append(piece)
                n += 1
                area += piece.area
    # each precinct's gap pieces joined to it once, at the end (2026-12-05: one union per piece rebuilt a coastal
    # precinct's huge outline thousands of times -- over an hour in Texas); the split itself is unchanged
    for i, ws in adds.items():
        geoms[i] = _polygonal(shapely.make_valid(shapely.union_all([geoms[i], *ws])))
    return n, area


def close_hairlines(geoms, eps=1.0):
    """Geometry noise left where a precinct's land and water pieces almost meet: hairline holes and slits (gaps under
    2 * eps m, the same closing the state outline uses) are filled, but never over another precinct, and parts
    under 1 m² (zero-area specks) are dropped. Modifies geoms in place; returns how many precincts changed."""
    tree = shapely.STRtree(geoms)
    changed = 0
    for i, g in enumerate(geoms):
        if g is None or g.is_empty:
            continue
        g = _polygonal(shapely.make_valid(g))
        if shapely.minimum_clearance(g) >= 2 * eps:
            # no slit, hairline hole or near-touching edge anywhere (a cheap test; the closing below is slow on a
            # marsh precinct with a huge outline): only drop zero-area specks
            parts = [q for q in shapely.get_parts(g) if q.area >= 1.0]
            new = shapely.MultiPolygon(parts) if len(parts) > 1 else (parts[0] if parts else g)
            if len(parts) != len(shapely.get_parts(geoms[i])):
                changed += 1
            geoms[i] = new
            continue
        closed = shapely.buffer(shapely.buffer(g, eps, quad_segs=2, join_style="mitre"), -eps, quad_segs=2,
                                join_style="mitre")
        try:
            others = [j for j in tree.query(closed, predicate="intersects") if j != i]
            fill = closed
            if others:
                fill = shapely.difference(closed, shapely.make_valid(shapely.union_all(geoms[others])))
            # (the union with the closed shape, not just the area it adds: zero-area slits and holes add no area)
            new = _polygonal(shapely.make_valid(shapely.union(g, _polygonal(shapely.make_valid(fill)))))
        except shapely.errors.GEOSException:
            new = g  # (rare topology failure: keep the shape as it was, minus specks)
        parts = [q for q in shapely.get_parts(new) if q.area >= 1.0]
        new = shapely.MultiPolygon(parts) if len(parts) > 1 else (parts[0] if parts else g)
        rings = lambda x: sum(1 + len(q.interiors) for q in shapely.get_parts(x))
        if rings(new) != rings(geoms[i]) or abs(new.area - geoms[i].area) > 1e-6:
            changed += 1
        geoms[i] = new  # (topologically equal shapes can still differ by zero-area rings: always take the clean one)
    return changed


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


def shapes_from_blocks(prec, blocks, bl, log, fill_holes=False, water_max_km2=0.0, lenient=False, final=True,
                       own_all=False):
    """Rebuild each precinct's shape as the union of the land blocks assigned to it (votes unchanged), plus its
    share of the water (owned_water). Returns (precincts, land-only shapes).

    Some precinct files (NYT New York City) leave gaps along streets, highways and parks, so true
    neighbors don't touch and the land between them belongs to no precinct. Census blocks tile all land
    exactly, so the rebuilt precincts do too: only open water separates them."""
    shapes_from_blocks.lenient_pairs = []
    land = (bl.ALAND20 > 0).values
    pids = bl.pid.values
    g = gpd.GeoDataFrame({"pid": pids[land]}, geometry=blocks.geometry.values[land], crs=blocks.crs)
    stage(f"shapes: dissolving {int(land.sum()):,} land blocks into units")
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
        owned, shapes_from_blocks.lenient_pairs = owned_water(land_geoms, blocks, bl, water_max_km2 * 1e6, lenient, log,
                                                              own_all=own_all)
        for i, w in owned.items():
            geoms[i] = _polygonal(shapely.make_valid(shapely.union(geoms[i], w)))
    # (holes left inside precincts -- ponds, slivers -- are colored at the end: fill_enclosed_gaps)
    n_abs = _absorb_empty_parts(geoms, land_geoms, blocks, bl) if final else 0
    if n_abs:
        log(f"precinct pieces: {n_abs} detached empty parts (islets, cut-off water) joined to the precinct they touch")
    if final:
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


LAND_CLOSE = 40.0  # m: gaps between precincts narrower than 80 m count as land (streets), not water


def add_water_edges(prec, edges, max_gap, log, land_close=None, link_geoms=None, skip=None, mass=None):
    """Water contiguity: connect precincts that face each other across water (no other precinct in
    between) within max_gap meters. These edges have no shared boundary (length 0, like synthetic ones).
    link_geoms: the part of each unit a link may start from (its populated parts); skip: units that get no water
    links (uninhabited: they join their nearest populated unit in connect_components instead); mass: landmass of each
    unit -- only pairs on different landmasses are considered."""
    geoms = prec.geometry.values
    lg = geoms if link_geoms is None else link_geoms
    tree = shapely.STRtree(geoms)
    a, b = shapely.STRtree(lg).query(lg, predicate="dwithin", distance=max_gap)
    m = a < b
    if skip is not None and len(skip):
        sk = np.zeros(len(geoms), dtype=bool)
        sk[list(skip)] = True
        m &= ~sk[a] & ~sk[b]
    if mass is not None:
        m &= mass[a] != mass[b]
    a, b = a[m], b[m]
    have = {(x, y) for x, y, _ in edges}
    cand = [(x, y) for x, y in zip(a.tolist(), b.tolist()) if (x, y) not in have]
    if not cand:
        return edges, []
    ca, cb = np.array(cand).T
    lines = shapely.shortest_line(lg[ca], lg[cb])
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


def water_crossings(over, geoms, tree, connected):
    """Road crossings over open water: `over` are the road pieces over open water (LineStrings, metres), `geoms` the
    units' shapes and `tree` their STRtree. The pieces form a small network (segment ends within 1 cm are one point);
    a crossing is the shortest path through it from a road end within 5 m of one unit to a road end at another unit
    that isn't `connected(p, q)` yet, at least 30 m long and fairly direct (at most 1.6 x the straight distance + 50 m,
    so a road wandering along a shore doesn't count). Returns [(p, q, line)], the shortest per pair and network piece.
    (2026-12-10)"""
    import networkx as nx
    chains = shapely.get_parts(shapely.line_merge(shapely.union_all(over))) if len(over) else []
    G = nx.Graph()
    key = lambda c: (round(float(c[0]), 2), round(float(c[1]), 2))  # noqa: E731
    for c in chains:
        xy = shapely.get_coordinates(c)
        for a_, b_ in zip(xy[:-1], xy[1:]):
            ka, kb = key(a_), key(b_)
            if ka != kb:
                G.add_edge(ka, kb, w=float(np.hypot(*(b_ - a_))))
    unit_at = {}
    for nd in G.nodes:
        if G.degree(nd) == 1:  # a road end
            pt = shapely.Point(nd)
            hit = tree.query(pt, predicate="dwithin", distance=5.0)
            if len(hit):
                unit_at[nd] = int(hit[np.argmin(shapely.distance(geoms[hit], pt))])
    cands = []
    for comp in nx.connected_components(G):
        ends = [nd for nd in comp if nd in unit_at]
        best = {}
        for i, na in enumerate(ends):
            dist, path = nx.single_source_dijkstra(G, na, weight="w")
            for nb in ends[i + 1:]:
                p, q = unit_at[na], unit_at[nb]
                if p == q or nb not in dist:
                    continue
                straight = float(np.hypot(na[0] - nb[0], na[1] - nb[1]))
                if dist[nb] < 30.0 or dist[nb] > 1.6 * straight + 50.0:
                    continue  # too short, or a road wandering along a shore
                if connected(p, q):
                    continue
                k = (min(p, q), max(p, q))
                if k not in best or dist[nb] < best[k][0]:
                    best[k] = (dist[nb], shapely.LineString(path[nb]))
        cands += [(p, q, line) for (p, q), (_, line) in best.items()]
    return cands


def add_bridges(prec, edges, roads, geoms_out, kinds, log):
    """Bridges and tunnels over open water: each road (TIGER, any class) is cut where it leaves every precinct's land
    and owned water; a piece that runs fairly directly from one precinct to another that isn't already its neighbor
    is a crossing. Crossings at one place (decks, directions, ramps) count once: the longest pair of each cluster.
    The road's own line is kept for the map and the rules."""
    if roads is None:
        return edges
    geoms = prec.geometry.values
    roads = shapely.get_parts(roads)
    tree = shapely.STRtree(geoms)
    index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
    # the parts of roads over open water: only roads crossing water, each cut by the water and then by the precincts
    # right around it (their shapes hold their owned water), so what's left is over open water
    water = getattr(owned_water, "water", None)
    wparts = np.array([w for w in shapely.get_parts(water)] if water is not None else [], dtype=object)
    over = []
    if len(wparts):
        wtree = shapely.STRtree(wparts)
        shapely.prepare(wparts)  # (a sea or bay can have ~200,000 vertices: test against prepared shapes)
        ri, wi = wtree.query(roads)
        keep = shapely.intersects(wparts[wi], roads[ri])
        ri, wi = ri[keep], wi[keep]
        hits = {}
        for r_, w_ in zip(ri.tolist(), wi.tolist()):
            hits.setdefault(r_, []).append(w_)
        for r_, ws in hits.items():
            seg = shapely.intersection(roads[r_], shapely.union_all(wparts[ws]))
            if seg.is_empty:
                continue
            near = tree.query(seg, predicate="dwithin", distance=1.0)
            if len(near):
                seg = shapely.difference(seg, shapely.union_all(shapely.buffer(geoms[near], 1.0)))
            over += [pc for pc in shapely.get_parts(seg) if pc.geom_type == "LineString" and not pc.is_empty]
    # the road files split a bridge into several segments, some ending mid-span, and several roads can meet over the
    # water (decks, directions, ramps): a crossing is a path through the over-water pieces between two road ends
    def connected(p, q):
        k = index.get((min(p, q), max(p, q)))
        return k is not None and k not in kinds  # already neighbors (a link found earlier can still be replaced)
    cands = water_crossings(over, geoms, tree, connected)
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


FERRY_PURPOSES = ["trip_purpose_commuter_transit", "trip_purpose_lifeline", "trip_purpose_roadway_conn"]
FERRY_MAX_M = 15_000.0  # m: a ferry stretch up to this long counts; a longer one only as an island's only way across


def ferry_stretches(line, geoms, tree, reach=300.0):
    """The stretches of a ferry route over open water, each with the units at its two ends: [(p, q, piece)]; [] if a
    terminal is outside the state (no unit within `reach` m). Shared by the build and add_ferries.py."""
    def end_unit(pt):
        hit = tree.query(pt, predicate="dwithin", distance=reach)
        return int(hit[np.argmin(shapely.distance(geoms[hit], pt))]) if len(hit) else -1
    line = shapely.line_merge(line)
    if line.geom_type != "LineString":
        line = max(shapely.get_parts(line), key=lambda x: x.length)
    if min(end_unit(shapely.Point(x, y)) for x, y in shapely.get_coordinates(line)[[0, -1]]) < 0:
        return []
    near = tree.query(line, predicate="dwithin", distance=reach)
    open_part = shapely.difference(line, shapely.union_all(geoms[near])) if len(near) else line
    out = []
    for piece in shapely.get_parts(shapely.line_merge(open_part) if not open_part.is_empty else open_part):
        if piece.geom_type == "LineString" and piece.length > 0:
            p, q = (end_unit(shapely.Point(x, y)) for x, y in shapely.get_coordinates(piece)[[0, -1]])
            if p >= 0 and q >= 0 and p != q:
                out.append((p, q, piece))
    return out


def ferry_routes(path, crs, bounds):
    """BTS ferry routes in the area serving commuters, lifeline needs or road connections -- the only ones considered,
    even by hand (no tours): (count of all routes in the area, GeoDataFrame)."""
    r = gpd.read_file(path).to_crs(crs)
    xmin, ymin, xmax, ymax = bounds
    r = r.cx[xmin:xmax, ymin:ymax]
    return len(r), r[(r[FERRY_PURPOSES].apply(pd.to_numeric, errors="coerce").fillna(0) > 0).any(axis=1)]


def add_ferries(prec, edges, path, geoms_out, kinds, landmass, log, reach=300.0, added_ids=()):
    """Ferry routes (BTS National Transportation Atlas Database, National Census of Ferry Operators) that serve
    commuters, lifeline needs or road connections (not tours) with both terminals in this state (within `reach` m of
    a precinct, so terminals across a state line don't count). Each stretch of a route over open water joins the
    precincts at its two ends, along the route's own line (a water connection), where it links two landmasses (an
    island to the mainland, across a sound) and both ends are populated (an uninhabited island is no stepping stone).
    A stretch up to FERRY_MAX_M counts; a longer one only where nothing else connects the two sides -- shortest
    first, so an island reached only by long ferries keeps just its shortest one. Routes in `added_ids` (states.py
    "ferries_added": reviewed by hand, e.g. a river ferry far from any bridge; non-tourist routes only) count whatever
    the landmass or length.
    Every route that doesn't count is listed in add_ferries.candidates (written to ferry_candidates.json)."""
    add_ferries.candidates = []
    if not path.exists():
        return edges
    geoms = prec.geometry.values
    popd = prec["pop"].values > 0
    added_ids = {int(x) for x in added_ids}
    n_all, r = ferry_routes(path, prec.crs, shapely.bounds(shapely.union_all(shapely.envelope(geoms))))
    tree = shapely.STRtree(geoms)
    index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
    stretches, info, n_added = {}, {}, 0
    for row in r.itertuples():
        sid = int(row.segment_id)
        name = row.segment_name if isinstance(row.segment_name, str) else ""
        for p, q, piece in ferry_stretches(row.geometry, geoms, tree, reach):
            k = (min(p, q), max(p, q))
            if not (popd[p] and popd[q]):
                why = "an end is uninhabited"
            elif sid in added_ids:
                n_added += _add_link(edges, index, p, q, piece, geoms_out, kinds, "ferry_added")
                continue
            elif landmass[p] == landmass[q]:
                why = "both ends on one landmass (already joined by land or owned water)"
            else:
                if k not in stretches or piece.length < stretches[k].length:  # (both directions, several operators)
                    stretches[k], info[k] = piece, (sid, name, row.operator_name)
                continue
            add_ferries.candidates.append({"id": sid, "name": name, "operator": row.operator_name,
                                           "km": round(piece.length / 1000, 1), "ends": [p, q], "reason": why})
    short = {k: v for k, v in stretches.items() if v.length <= FERRY_MAX_M}
    added = sum(_add_link(edges, index, p, q, v, geoms_out, kinds, "ferry") for (p, q), v in short.items())
    # long ones: only to join what nothing else joins (land, bridges, water links, short ferries), shortest first
    parent = list(range(len(prec)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for x, y, _ in edges:
        parent[find(x)] = find(y)
    n_long = 0
    for (p, q), v in sorted(stretches.items(), key=lambda kv: kv[1].length):
        if v.length <= FERRY_MAX_M:
            continue
        if find(p) == find(q):
            sid, name, op = info[(p, q)]
            add_ferries.candidates.append({"id": sid, "name": name, "operator": op, "km": round(v.length / 1000, 1),
                                           "ends": [p, q], "reason": f"over {FERRY_MAX_M / 1000:g} km, and the two sides "
                                           "are connected otherwise"})
            continue
        parent[find(p)] = find(q)
        n_long += _add_link(edges, index, p, q, v, geoms_out, kinds, "ferry")
    log(f"ferries: {n_all} routes in the area, {len(r)} serving commuters, lifeline needs or road connections; "
        f"{added} connections up to {FERRY_MAX_M / 1000:g} km, {n_long} longer ones (an island's only way across), "
        f"{n_added} added by hand (states.py ferries_added); {len(add_ferries.candidates)} stretches not counted "
        f"(ferry_candidates.json)")
    return edges


def prune_uninhabited_islands(prec, edges, water_ids, link_geom, link_kind, edge_geoms, outer, log):
    """An uninhabited unit with no land border (an empty island that is a precinct of its own) keeps one connection:
    to the populated neighbor it shares the longest border with (else, if no neighbor is populated, its longest
    border) -- its other borders through water and its links are dropped, so it is never a stepping stone between
    places farther apart than the rules allow. A dropped border counts as outer boundary for both sides (perimeter).
    Returns the edges, water edge ids, link lines and kinds, edge lines and outer lengths, re-indexed."""
    pop = prec["pop"].values
    geoms = prec.geometry.values
    water = set(water_ids)
    land = np.zeros(len(prec), dtype=bool)
    inc = {}
    for k, (a, b, ln) in enumerate(edges):
        if ln > 0 and k not in water:
            land[a] = land[b] = True
        inc.setdefault(a, []).append(k)
        inc.setdefault(b, []).append(k)
    drop = set()
    for u in np.flatnonzero((pop == 0) & ~land).tolist():
        ks = inc.get(u, [])
        if len(ks) <= 1:
            continue
        other = {k: (edges[k][1] if edges[k][0] == u else edges[k][0]) for k in ks}
        cands = [k for k in ks if pop[other[k]] > 0] or ks
        best = max(cands, key=lambda k: (edges[k][2], -shapely.distance(geoms[u], geoms[other[k]])))
        drop |= {k for k in ks if k != best}
    if not drop:
        log("uninhabited islands: none with more than one connection")
        return edges, water_ids, link_geom, link_kind, edge_geoms, outer
    n_isl = len({u for k in drop for u in edges[k][:2] if pop[u] == 0 and not land[u]})
    log(f"uninhabited islands: {n_isl} keep one connection each (to their nearest populated neighbor); "
        f"{len(drop)} other borders or links dropped")
    return drop_edges(edges, drop, water_ids, link_geom, link_kind, edge_geoms, outer)


def drop_edges(edges, drop, water_ids, link_geom, link_kind, edge_geoms, outer):
    """Remove the edges `drop` and re-index what refers to edge positions (water edge ids, link lines and kinds; the
    drawn edge lines are the first len(edge_geoms) edges). A dropped border counts as outer boundary for both sides,
    so district perimeters stay whole. Returns (edges, water_ids, link_geom, link_kind, edge_geoms, outer)."""
    n_adj = len(edge_geoms)
    outer = np.asarray(outer, dtype=float).copy()
    for k in drop:
        a, b, ln = edges[k]
        if ln > 0:
            outer[a] += ln
            outer[b] += ln
    keep = [k for k in range(len(edges)) if k not in drop]
    new = {old: j for j, old in enumerate(keep)}
    return ([edges[k] for k in keep], sorted(new[k] for k in water_ids if k in new),
            {new[k]: v for k, v in link_geom.items() if k in new}, {new[k]: v for k, v in link_kind.items() if k in new},
            [edge_geoms[k] for k in keep if k < n_adj], outer)


def drop_over_links(prec, edges, link_geom, link_kind, log):
    """Links (bridges, ferries, water lines) that pass over another precinct's land or water are left out: only links
    a district can use on its own are kept. Each end is linked instead to the first precinct the link crosses from
    that end (user, 2026-12-06), unless they already border, so a unit never loses its only connection. Returns
    (edges, link_geom, link_kind), re-indexed (the replacement links at the end)."""
    geoms = prec.geometry.values
    tree = shapely.STRtree(shapely.buffer(geoms, -1.0))
    have = {(min(a, b), max(a, b)) for a, b, _ in edges}
    keep, drop, extra = [], 0, []
    for k, (a, b, ln) in enumerate(edges):
        if ln <= 0 and link_kind.get(k) != "ferry_added":  # (a ferry added by hand was reviewed as it is)
            seg = link_geom.get(k)
            if seg is None:
                seg = shapely.shortest_line(geoms[a], geoms[b])
            hit = [int(i) for i in tree.query(seg, predicate="intersects") if i != a and i != b]
            if hit:
                drop += 1
                for end in (a, b):
                    first = min(hit, key=lambda j: shapely.distance(geoms[end], geoms[j]))
                    pair = (min(end, first), max(end, first))
                    if pair in have:
                        continue
                    s2 = shapely.shortest_line(geoms[end], geoms[first])
                    if any(i not in pair for i in tree.query(s2, predicate="intersects")):
                        continue  # (the shorter line crosses something too: no replacement)
                    have.add(pair)
                    extra.append((pair, s2, link_kind.get(k, "island")))
                continue
        keep.append(k)
    new = {old: j for j, old in enumerate(keep)}
    out_e = [edges[k] for k in keep]
    out_g = {new[k]: v for k, v in link_geom.items() if k in new}
    out_k = {new[k]: v for k, v in link_kind.items() if k in new}
    for (x, y), s2, kind in extra:
        out_g[len(out_e)] = s2
        out_k[len(out_e)] = kind
        out_e.append((x, y, 0.0))
    log(f"links passing over another precinct: {drop} left out; {len(extra)} replaced by links to the first precinct "
        f"crossed")
    return out_e, out_g, out_k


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


def populated_parts(prec, blocks, bl):
    """Each unit's parts where people live (its shape keeps every part; links may start only from these). A unit
    with nobody in it keeps its whole shape here (it is told apart by its population)."""
    geoms = prec.geometry.values
    live = bl.POP20.values > 0
    pts = shapely.point_on_surface(blocks.geometry.values[live])
    pid = bl.pid.values[live]
    out = geoms.copy()
    for i, g in enumerate(geoms):
        parts = shapely.get_parts(g)
        if len(parts) < 2:
            continue
        mine = pts[pid == i]
        if not len(mine):
            continue
        hit = np.unique(shapely.STRtree(parts).query(mine, predicate="intersects")[1])
        if len(hit):
            out[i] = shapely.union_all(parts[hit])
    return out


def connect_components(prec, edges, log, same_county=False, link_geoms=None):
    """Join isolated pieces of the graph (islands beyond the water-contiguity distance) to the nearest
    precinct; with same_county, to the nearest one in the island's own county where there is one
    (Michigan: islands are contiguous by land to the county they belong to). link_geoms: links run from and to
    populated parts only, and only to units where people live -- an uninhabited island joins the nearest populated
    unit but is never a stepping stone onward."""
    G = nx.Graph()
    G.add_nodes_from(range(len(prec)))
    G.add_edges_from((a, b) for a, b, _ in edges)
    comps = sorted(nx.connected_components(G), key=len, reverse=True)
    log(f"connected components before fix: {len(comps)}")
    geoms = prec.geometry.values if link_geoms is None else link_geoms
    county = prec.county.values
    popd = prec["pop"].values > 0
    synthetic = []
    inner_tree = None
    while len(comps) > 1:
        comp = comps[-1]
        inside = np.array(sorted(comp))
        outside = np.setdiff1d(np.arange(len(prec)), inside)
        if link_geoms is not None and popd[outside].any():
            outside = outside[popd[outside]]
        if link_geoms is not None and popd[inside].any():
            inside = inside[popd[inside]]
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
        # the line to the nearest populated unit may cross another precinct (it would then be dropped as passing over
        # it, leaving the piece with no connection): link to the first precinct crossed instead (user, 2026-12-06)
        full = prec.geometry.values
        if inner_tree is None:
            inner_tree = shapely.STRtree(shapely.buffer(full, -1.0))
        seg = shapely.shortest_line(full[i], full[k])
        hit = [int(j) for j in inner_tree.query(seg, predicate="intersects") if j != i and j != k and j not in comp]
        if hit:
            k2 = min(hit, key=lambda j: shapely.distance(full[i], full[j]))
            log(f"    (the line to {prec.geoid[k]} crosses {len(hit)} precinct(s): linked to {prec.geoid[k2]} instead)")
            k, d = k2, float(shapely.distance(full[i], full[k2]))
        synthetic.append((min(i, k), max(i, k), 0.0))
        G.add_edge(i, k)
        log(f"    synthetic edge: component of {len(comp)} precinct(s) [{prec.geoid[i]}] -> "
            f"{prec.geoid[k]} (gap {d:,.0f} m)")
        comps = sorted(nx.connected_components(G), key=len, reverse=True)
    return edges + synthetic, synthetic, G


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
    if df.district.str.fullmatch(r"\d*[1-9]\d*[A-Z]").any():
        # nested halves (Minnesota House: "01A", "01B", ..., "67B"): numbered in order, 1A -> 1, 1B -> 2, 2A -> 3, ...
        codes = sorted(df.district.unique(), key=lambda c: (int(re.match(r"\d+", c).group()), c))
        df["district"] = df.district.map({c: i + 1 for i, c in enumerate(codes)})
        return df.reset_index(drop=True)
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
        # every ring of the state's shape: its edge and the shores of open water inside it (an open lake, a lagoon)
        # (hairline gaps between neighbors, e.g. a precinct's water and the land beside it, are closed first, or each
        # side's edge would be drawn inside the state)
        "outline": ("part", [0], to4326([shapely.MultiLineString([
            r for p in shapely.get_parts(shapely.buffer(shapely.union_all(
                shapely.buffer(prec.geometry.values, 1.0, quad_segs=2)), -1.0, quad_segs=2))
            for r in [p.exterior, *p.interiors]])])),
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

KEEP_CKPT = ("land_geoms", "lenient", "estimated", "prec", "bl", "n", "piece_parent", "n_before", "by_blocks",
             "block_pts", "block_pop", "enacted_splits")

def main(code, enacted_splits=None):
    import faulthandler
    import signal
    # `kill -USR1 <pid>` writes every thread's stack to the log (works even inside a long C call)
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    if os.environ.get("MANDER_CHAMBERS"):  # build only these chambers (e.g. "congress"), the rest skipped for now
        keep = os.environ["MANDER_CHAMBERS"].split(",")
        STATES[code]["chambers"] = {k: v for k, v in STATES[code]["chambers"].items() if k in keep}
    # chambers with no enacted plan file: left out of the build (no block file to read), listed in enacted.json with
    # "district": null at the end (random and optimized maps still run for them)
    planless = {k: v for k, v in STATES[code]["chambers"].items() if v.get("baf") is None}
    STATES[code]["chambers"] = {k: v for k, v in STATES[code]["chambers"].items() if v.get("baf") is not None}
    main.planless = planless
    st = STATES[code]
    raw = ROOT / "data/raw" / code
    build = ROOT / "data/build" / code
    web = ROOT / "web/public/data" / code
    if os.environ.get("MANDER_BUILD_OUT"):  # a trial build: write everything to another folder
        web = build = Path(os.environ["MANDER_BUILD_OUT"]).resolve() / code
    for p in (raw, build, web):
        p.mkdir(parents=True, exist_ok=True)
    if os.environ.get("MANDER_BUILD_OUT"):  # the site's ?trial switch opens the states listed here
        import fcntl
        idx = build.parent / "index.json"
        with open(build.parent / ".index.lock", "w") as lock:  # (several builds may run at once)
            fcntl.flock(lock, fcntl.LOCK_EX)
            have = json.loads(idx.read_text()) if idx.exists() and idx.stat().st_size else []
            idx.write_text(json.dumps(sorted(set(have) | {code})))
    log = Log(build / "build_log.txt")
    STAGE["trace"] = open(build / "mem_trace.txt", "a")
    start_watchdog()
    log(f"=== build {code} ({st['name']}) ===")

    files = download_all(st, raw)
    prec = load_precincts(files["precincts"], st["crs"], st.get("vote_swaps", []), log)
    n = len(prec)

    blocks = load_blocks(files["blocks"], st["crs"], log, st["name"])
    if st.get("clip_ocean") and OCEAN_WATER:
        # the state's own precinct shapes, water and all, minus the strip of open sea in front of the coast (NHD
        # sea/ocean): North Carolina's sounds stay in the precincts that hold them
        ocn = np.array(OCEAN_WATER, dtype=object)
        g = prec.geometry.values.copy()
        pi, oi = shapely.STRtree(ocn).query(g, predicate="intersects")
        for k in np.unique(pi):
            g[k] = _polygonal(shapely.make_valid(shapely.difference(g[k], shapely.union_all(ocn[oi[pi == k]]))))
        prec = prec.set_geometry(g)
        log(f"open sea (NHD sea/ocean) cut from {len(np.unique(pi))} precinct shapes")
    bl = assign_blocks(blocks, prec, log)
    block_pts = block_pop = None
    piece_parent, n_before, by_blocks = [], 0, False
    # checkpoint (2026-12-04): the shapes section below (enacted splits, populated pieces, precinct shapes from blocks
    # with their water) is saved once done, so a build that dies or hangs later resumes from here instead of redoing
    # it; valid while the input files are unchanged (MANDER_NO_CHECKPOINT=1 ignores it)
    import pickle
    ckpt = build / "checkpoint_shapes.pkl"
    ckey = repr(sorted((k, str(v), v.stat().st_size, int(v.stat().st_mtime)) for k, v in files.items()
                       if isinstance(v, Path) and v.exists()))
    resumed = False
    if os.environ.get("MANDER_NO_CHECKPOINT") != "1":  # (the water step's own checkpoints, owned_water)
        WATER_CKPT.update(dir=build, key=ckey)
    if ckpt.exists() and os.environ.get("MANDER_NO_CHECKPOINT") != "1":
        try:
            with open(ckpt, "rb") as fh:
                ck = pickle.load(fh)
            if ck.get("key") == ckey:
                (land_geoms, lenient, estimated, prec, bl, n, piece_parent, n_before, by_blocks, block_pts, block_pop,
                 enacted_splits) = (ck["v"].get(x) for x in KEEP_CKPT)
                owned_water.water, owned_water.open_parts, owned_water.owned = ck["ow"]
                fill_enclosed_gaps.pieces = ck["gaps"]
                shapes_from_blocks.lenient_pairs = ck["lenient_pairs"]
                resumed = True
                log("checkpoint: precinct shapes and water loaded from the last run (inputs unchanged)")
        except Exception as e:
            log(f"checkpoint: not usable ({e}); shapes rebuilt")
    # second checkpoint (2026-12-04): just before the water step (the precinct units and land shapes done), so a
    # build that dies or is stopped in the water step restarts there
    ckpt_w = build / "checkpoint_prewater.pkl"
    pre_water = False
    if not resumed and ckpt_w.exists() and os.environ.get("MANDER_NO_CHECKPOINT") != "1":
        try:
            with open(ckpt_w, "rb") as fh:
                ck = pickle.load(fh)
            if ck.get("key") == ckey:
                (land_geoms, lenient, estimated, prec, bl, n, piece_parent, n_before, by_blocks, block_pts, block_pop,
                 enacted_splits) = (ck["v"].get(x) for x in KEEP_CKPT)
                pre_water = True
                log("checkpoint: precinct units loaded from the last run, up to the water step (inputs unchanged)")
            del ck
        except Exception as e:
            log(f"checkpoint (before the water step): not usable ({e})")
    if not resumed and not pre_water:
        land_geoms = None
        lenient = st.get("water_rule", "strict") == "lenient"  # state law accepts contiguity by water (docs/records/data-sources.md)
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
        by_blocks = st.get("precinct_shapes") == "blocks"

        def land_shapes():  # (cleanup passes work on land only: cheap; the water is added once, at the end)
            return shapes_from_blocks(prec, blocks, bl, log, final=False)

        if by_blocks:
            prec, land_geoms = land_shapes()
        # populated extra pieces of a precinct become units of their own (precinct_pieces.split_populated_pieces)
        piece_parent = []  # parent unit of each split-off piece (units n_before.. in order)
        n_before = n
        if st.get("split_pieces", True):
            from pipeline.build.precinct_pieces import split_populated_pieces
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
        _v = locals()
        try:
            with open(ckpt_w, "wb") as fh:  # (streamed to disk: no second copy in memory)
                pickle.dump({"key": ckey, "v": {x: _v.get(x) for x in KEEP_CKPT}}, fh, protocol=5)
            log(f"checkpoint: precinct units saved before the water step ({ckpt_w.stat().st_size / 1e6:,.0f} MB)")
        except Exception as e:
            log(f"checkpoint (before the water step): not saved ({e})")
        del _v
    if not resumed:
        if by_blocks:
            # the final shapes, with their water (once); empty detached parts (an uninhabited island in someone's water,
            # empty bits left around a split-off piece, cut-off water) join the precinct they touch
            prec, land_geoms = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                    water_max_km2=st.get("inland_water_km2", 0.0), lenient=lenient,
                                                    own_all=st.get("own_all_water", False))
            if piece_parent:
                fams = {}
                for k, par in enumerate(piece_parent):
                    fams.setdefault(par, [par]).append(n_before + k)
                g = prec.geometry.values.copy()
                stage("shapes: empty islands to the nearest unit of their own precinct")
                n_isl = islands_to_nearest_kin(g, land_geoms, list(fams.values()), blocks, bl)
                if n_isl:
                    prec["geometry"] = g
                    log(f"precinct pieces: {n_isl} empty islands given to the nearest unit of their own precinct")
            g = prec.geometry.values.copy()
            stage(f"shapes: closing hairline slits and holes in {len(g):,} units")
            n_fix = close_hairlines(g)
            prec["geometry"] = g
            log(f"precinct shapes: hairline slits and holes closed, zero-area specks dropped in {n_fix} precincts")
            g = prec.geometry.values.copy()
            stage("shapes: filling gaps enclosed by precincts")
            n_gap, a_gap = fill_enclosed_gaps(g)
            prec["geometry"] = g
            log(f"enclosed gaps: {n_gap} pieces of water or land left to nobody but surrounded by precincts "
                f"({a_gap / 1e6:,.2f} km²) split among the precincts around them by equal distance; lakes over "
                f"{OPEN_AREA / 1e6:g} km² and {OPEN_WIDTH / 1000:g} km wide stay open")
    if not resumed:
        _v = locals()
        try:
            with open(ckpt, "wb") as fh:  # (streamed to disk: no second copy in memory)
                pickle.dump({
                    "key": ckey, "v": {x: _v.get(x) for x in KEEP_CKPT},
                    "ow": (getattr(owned_water, "water", None), getattr(owned_water, "open_parts", []),
                           getattr(owned_water, "owned", {})),
                    "gaps": getattr(fill_enclosed_gaps, "pieces", []),
                    "lenient_pairs": getattr(shapes_from_blocks, "lenient_pairs", [])}, fh, protocol=5)
            log(f"checkpoint: precinct shapes saved ({ckpt.stat().st_size / 1e6:,.0f} MB)")
            for _old in (ckpt_w, build / "checkpoint_water_merged.pkl", build / "checkpoint_water_progress.pkl"):
                _old.unlink(missing_ok=True)
        except Exception as e:
            log(f"checkpoint: not saved ({e})")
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
        live_geoms = populated_parts(prec, blocks, bl)
        blocks = None  # (the last use of the block shapes: free them -- 300,000 polygons in a big state)
        EXTRA_WATER.clear()
        SEA_WATER.clear()
        release_memory()
        empty_units = set(np.flatnonzero(prec["pop"].values == 0).tolist())
        # ...only between landmasses (an island, a barrier island): within one landmass the owned water (channels up
        # to ~400 m) is the only water connection, so a district can't skip around a bay by hopping its mouth
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        lk = [(x, y) for x, y, ln in edges if ln > 0]
        _, mass = connected_components(coo_matrix((np.ones(len(lk)), ([x for x, _ in lk], [y for _, y in lk])),
                                                  shape=(len(prec), len(prec))), directed=False)
        edges, _ = add_water_edges(prec, edges, st.get("water_contiguity_m", 2000), log, land_close=1.0,
                                   link_geoms=live_geoms, skip=empty_units, mass=mass)
        log(f"water links: {len(edges) - n0} across up to 2 km of open water between landmasses")
        for k in range(n0, len(edges)):
            link_kind[k] = "water"
        # bridges and tunnels (any road over open water: TIGER per county, local streets included), then ferries
        # only counties whose precincts touch open water: a bridge is a road over open water, so no other county's
        # roads can matter (saves most of the per-county downloads)
        opn = getattr(owned_water, "open_parts", [])
        # (counties from the units' Census blocks: the 2020 counties the road files come by, also where precinct
        # "counties" are something else, e.g. Connecticut's planning regions)
        blk_cnty = bl.GEOID20.str[:5].values
        if opn:
            ptree = shapely.STRtree(prec.geometry.values)
            wet = np.unique(np.concatenate([ptree.query(w, predicate="dwithin", distance=5.0) for w in opn]))
            need = sorted(set(blk_cnty[np.isin(bl.pid.values, wet)].tolist()))
        else:
            need = []
        log(f"roads: {len(need)} of {len(set(blk_cnty))} counties touch open water (their TIGER roads are read for bridges)")
        # the files still missing, listed in one place (raw/roads/NEEDED.txt) so a person can fetch them by hand
        missing = [f"tl_2020_{c}_roads.zip" for c in need if not (raw / "roads" / f"tl_2020_{c}_roads.zip").exists()]
        (raw / "roads").mkdir(exist_ok=True)
        (raw / "roads" / "NEEDED.txt").write_text("".join(
            f"https://www2.census.gov/geo/tiger/TIGER2020/ROADS/{f}\n" for f in missing))
        if missing:
            log(f"roads: {len(missing)} files still to download (listed in {raw / 'roads' / 'NEEDED.txt'})")
        road_parts = []
        for cfips in need:
            z = raw / "roads" / f"tl_2020_{cfips}_roads.zip"
            z.parent.mkdir(exist_ok=True)
            try:
                fetch(f"https://www2.census.gov/geo/tiger/TIGER2020/ROADS/tl_2020_{cfips}_roads.zip", z)
            except Rejected as e:  # (e.g. Dukes County MA, 25007: refused every time, also by hand)
                log(f"roads: county {cfips} skipped: {e}")
                continue
            road_parts.append(gpd.read_file(z, columns=[], engine="pyogrio").to_crs(st["crs"]).geometry.values)
        edges = add_bridges(prec, edges, np.concatenate(road_parts) if road_parts else None, link_geom, link_kind, log)
        # landmasses: connected over land (and owned water); a ferry or bridge doesn't make one
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        lk = [(x, y) for k, (x, y, ln) in enumerate(edges) if ln > 0]
        _, landmass = connected_components(coo_matrix((np.ones(len(lk)), ([x for x, _ in lk], [y for _, y in lk])),
                                                      shape=(len(prec), len(prec))), directed=False)
        edges = add_ferries(prec, edges, ROOT / "data/raw/US/ferry_routes.geojson", link_geom, link_kind, landmass, log,
                            added_ids=st.get("ferries_added", ()))
    else:
        water_ids = []
        if st.get("water_contiguity_m"):
            edges, _water = add_water_edges(prec, edges, st["water_contiguity_m"], log, land_close=None)
        if st.get("links"):
            edges = add_links(prec, edges, st["links"], log)
    if land_geoms is not None:
        edges, link_geom, link_kind = drop_over_links(prec, edges, link_geom, link_kind, log)
        edges, water_ids, link_geom, link_kind, edge_geoms, outer = prune_uninhabited_islands(
            prec, edges, water_ids, link_geom, link_kind, edge_geoms, outer, log)
        if block_pts is not None:
            # a border reaching a precinct only through an uninhabited part of it that isn't joined to the rest (an
            # empty piece left with its precinct, not split off: an island, or a piece beyond another precinct's land)
            # is no connection at all: dropped. (Kept and only flagged, such a border can be a unit's only connection
            # -- then no map at all could satisfy "districts may not rely on it".)
            from pipeline.build.precinct_pieces import classify_pieces, edge_flags
            classes = classify_pieces(land_geoms, block_pts, block_pop, bl.pid.values.astype(np.int64))
            via = set(edge_flags(edges, prec.geometry.values, classes))
            if via:
                edges, water_ids, link_geom, link_kind, edge_geoms, outer = drop_edges(
                    edges, via, water_ids, link_geom, link_kind, edge_geoms, outer)
            log(f"precinct pieces: {len(via)} borders reaching a precinct only through an uninhabited part of it not "
                f"joined to the rest (an island, or beyond another precinct's land) dropped")
    edges, synthetic, G = connect_components(prec, edges, log, same_county=st.get("island_same_county", False),
                                             link_geoms=live_geoms if land_geoms is not None else None)

    enacted = assign_districts(bl, prec, files, st, build, log)
    cands = enacted.pop("_cands", {})
    noblock = enacted.pop("_noblock", set())
    if noblock:
        # Precincts that contain no block representative point: copy a neighbor's district.
        for ch in enacted:
            # (2026-12-23, Connecticut block groups: an empty precinct can touch only other empty ones, so districts are
            # passed along until every precinct has one)
            todo = [p for p in sorted(noblock)]
            while todo:
                left = []
                for p in todo:
                    nbrs = sorted(G.neighbors(p), key=lambda q: -prec["pop"].iat[q])
                    d = next((enacted[ch][q] for q in nbrs if enacted[ch][q] >= 0), None)
                    if d is None:
                        left.append(p)
                    else:
                        enacted[ch][p] = d
                if len(left) == len(todo):
                    raise SystemExit(f"{ch}: no district to copy for {len(left)} empty precincts: "
                                     f"{[prec.geoid.iat[p] for p in left[:5]]}")
                todo = left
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
    # (enacted plans are drawn exactly as enacted: a piece cut off under these rules stays cut off, and is reported)

    no_rely = []
    if land_geoms is not None:
        water_ids = sorted(set(water_ids) | {k for k, (_, _, ln) in enumerate(edges) if ln <= 0})
        link_records(prec, edges, link_geom, link_kind, web, log, exempt=enacted_links)
        cands = [dict(c, ends=[prec.geoid.iat[c["ends"][0]], prec.geoid.iat[c["ends"][1]]])
                 for c in getattr(add_ferries, "candidates", [])]
        (web / "ferry_candidates.json").write_text(json.dumps(cands, indent=1))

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
        # Oklahoma, South Dakota, Mississippi's Issaquena County -- see docs/records/data-sources.md)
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
        # the split are carried over by giving each piece its parent's district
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
        from pipeline.build.precinct_pieces import classify_pieces, edge_flags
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
        from pipeline.build.water_cross import crossing_pairs_from
        geoms_ = prec.geometry.values
        lines = {}
        for k, (a_, b_, ln) in enumerate(edges):
            if str(k) in piece_links:
                lines[k] = shapely.LineString(piece_links[str(k)])
            elif ln <= 0:
                lines[k] = link_geom.get(k) or shapely.shortest_line(geoms_[a_], geoms_[b_])
        # open water: the water step's water minus what precincts own (owned bands and ponds, filled gaps) -- reused,
        # not rebuilt from the blocks and the whole state's shapes (slow, and a memory peak at the end of a build)
        stage("crossings: open water")
        # (the open bodies of water, minus only the owned pieces inside them -- bands, filled gaps -- not every pond
        # and river in the state merged: that took 2-3 GB in an inland state with hardly any open water)
        opn = list(getattr(owned_water, "open_parts", []))
        open_w = shapely.Polygon()
        if opn:
            open_u = shapely.union_all(opn)
            owned_pieces = np.array([g for v in getattr(owned_water, "owned", {}).values() for g in shapely.get_parts(v)]
                                    + list(getattr(fill_enclosed_gaps, "pieces", [])), dtype=object)
            hit = shapely.STRtree(owned_pieces).query(open_u, predicate="intersects") if len(owned_pieces) else []
            open_w = shapely.difference(open_u, shapely.union_all(owned_pieces[hit])) if len(hit) else open_u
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
        log(f"wrote {os.path.relpath(f, ROOT)} ({f.stat().st_size / 1e3:,.0f} kB)")


def add_planless(code, out, planless=None):
    """List chambers with no enacted plan in enacted.json ("district": null), so the site offers their random and optimized maps."""
    planless = planless if planless is not None else \
        {k: v for k, v in STATES[code]["chambers"].items() if v.get("baf") is None}
    f = Path(out) / "enacted.json"
    if not planless or not f.exists():
        return
    en = json.loads(f.read_text())
    for ch, c in planless.items():
        en.setdefault(ch, {"label": c["label"], "seats": c["seats"], "plan": None, "enacted": None, "source": None,
                           "district": None})
    f.write_text(json.dumps(en))
    print(f"[{code}] chambers with no enacted plan listed: {', '.join(planless)}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] == "--names-only" and sys.argv[1] in STATES:
        add_names_only(sys.argv[1])
    elif len(sys.argv) != 2 or sys.argv[1] not in STATES:
        raise SystemExit(f"usage: build_state.py <{'|'.join(STATES)}> [--names-only]")
    else:
        # one build at a time on this machine (a big state peaks at 10+ GB; two at once ran it out of memory): a
        # second build waits here for the first to finish
        import fcntl
        # one build per slot: MANDER_BUILD_SLOT=2 runs a small state beside the main queue's build
        lock_path = ROOT / "data/build" / (".build.lock" + ("" if os.environ.get("MANDER_BUILD_SLOT", "1") == "1"
                                                            else os.environ["MANDER_BUILD_SLOT"]))
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("another build is running: waiting for it to finish", flush=True)
                fcntl.flock(lock, fcntl.LOCK_EX)
            main(sys.argv[1])
            # the build finished: what only the build needed goes -- its checkpoint, and the state's USGS water file
            # (NHD, 0.2-4 GB; re-downloaded from USGS if the state is ever rebuilt)
            for _ck in {d_ / sys.argv[1] / nm for d_ in (ROOT / "data/build",
                                                          Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "data/build")).resolve())
                        for nm in ("checkpoint_shapes.pkl", "checkpoint_prewater.pkl", "checkpoint_water_merged.pkl",
                                   "checkpoint_water_progress.pkl")}:
                _ck.unlink(missing_ok=True)
            for _z in (ROOT / "data/raw" / sys.argv[1] / "nhd").glob("*.zip"):
                _z.unlink()
            add_planless(sys.argv[1], Path(os.environ.get("MANDER_BUILD_OUT", ROOT / "web/public/data")).resolve()
                         / sys.argv[1], getattr(main, "planless", {}))
            if os.environ.get("MANDER_BUILD_OUT"):  # display-only lines for borders that aren't graph edges
                from pipeline.build.borders import patch
                patch(Path(os.environ["MANDER_BUILD_OUT"]).resolve() / sys.argv[1], sys.argv[1])
                from pipeline.build.borders import restore  # (and those borders as real edges, where no crossing can follow)
                restore(Path(os.environ["MANDER_BUILD_OUT"]).resolve() / sys.argv[1], sys.argv[1])
                from pipeline.build.unit_files import make_centroids  # (a point per unit: the district circle display)
                make_centroids(Path(os.environ["MANDER_BUILD_OUT"]).resolve() / sys.argv[1])
