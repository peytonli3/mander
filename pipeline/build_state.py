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


def split_by_plans(prec, bl, files, st, log):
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


def shapes_from_blocks(prec, blocks, bl, log, fill_holes=False, water_max_km2=0.0):
    """Rebuild each precinct's shape as the union of the land blocks assigned to it (votes unchanged).

    Some precinct files (NYT New York City) leave gaps along streets, highways and parks, so true
    neighbors don't touch and the land between them belongs to no precinct. Census blocks tile all land
    exactly, so the rebuilt precincts do too: only open water separates them."""
    land = (bl.ALAND20 > 0).values
    pids = bl.pid.values
    water_used = np.zeros(len(bl), dtype=bool)
    if water_max_km2:
        pids, water_used = assign_water_blocks(blocks, bl, water_max_km2 * 1e6, log)
        land = land | water_used  # the precinct shape includes its share of inland water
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
    water = shapely.union_all(blocks.geometry.values[water_used]) if water_used.any() else None
    return out, water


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


def classify_connections(prec, blocks, bl, edges, link_pairs, roads, enacted, log):
    """Which connections count as land, which as water, and which no district may rely on (methodology, "The
    rules every map follows"). Precincts own narrow water (assign_water_blocks), so touching shapes are land
    neighbors (across rivers too). Across open water:
    - bridges and tunnels are land: a primary/secondary road (Census TIGER) running over open water joins the
      precincts at its two ends (added as an edge if they weren't neighbors);
    - listed ferry routes (link_pairs) and links to another landmass (an island, at any distance) are water
      connections, allowed but counted as water crossings;
    - any other connection across open water on the same landmass: no district may rely on it, unless an
      enacted plan does (then it stays, as water).
    Returns (edges, indices that count as water, indices no district may rely on)."""
    n = len(prec)
    geoms = prec.geometry.values
    edges = list(edges)
    index = {(min(x, y), max(x, y)): k for k, (x, y, _) in enumerate(edges)}
    n_bridge = 0
    if roads is not None:
        shapes = shapely.union_all(shapely.buffer(geoms, 2.0))
        over = shapely.get_parts(shapely.line_merge(shapely.difference(shapely.union_all(roads), shapes)))
        over = over[shapely.length(over) > 50.0]
        tree = shapely.STRtree(geoms)
        for piece in over:
            ends = shapely.get_coordinates(piece)[[0, -1]]
            sides = []
            for x, y in ends:
                hit = tree.query(shapely.Point(x, y), predicate="dwithin", distance=30.0)
                sides.append(int(hit[np.argmin(shapely.distance(geoms[hit], shapely.Point(x, y)))]) if len(hit) else -1)
            p, q = sides
            if p < 0 or q < 0 or p == q:
                continue
            key = (min(p, q), max(p, q))
            if key in index:
                k = index[key]
                if edges[k][2] <= 0:
                    edges[k] = (edges[k][0], edges[k][1], 1.0)  # a bridged water link: land
                    n_bridge += 1
            else:
                index[key] = len(edges)
                edges.append((key[0], key[1], 1.0))
                n_bridge += 1
    a = np.array([x for x, _, _ in edges], dtype=np.int64)
    b = np.array([y for _, y, _ in edges], dtype=np.int64)
    landish = np.array([ln > 0 for _, _, ln in edges])
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    _, lm = connected_components(coo_matrix((np.ones(int(landish.sum())), (a[landish], b[landish])), shape=(n, n)),
                                 directed=False)
    ferry = np.array([(int(x), int(y)) in link_pairs or (int(y), int(x)) in link_pairs for x, y in zip(a, b)])
    other_mass = lm[a] != lm[b]
    forbid = ~landish & ~ferry & ~other_mass
    kept = set()
    for ch, plan in enacted.items():  # enacted plans may rely on such a connection (e.g. a harbor): it stays
        plan = np.asarray(plan)
        for dist in np.unique(plan[plan > 0]):
            ok = (plan[a] == dist) & (plan[b] == dist)
            if not (ok & forbid).any():
                continue
            ids = np.flatnonzero(ok & ~forbid)
            idx = np.flatnonzero(plan == dist)
            loc = -np.ones(n, dtype=np.int64)
            loc[idx] = np.arange(len(idx))
            c, lab = connected_components(coo_matrix((np.ones(len(ids)), (loc[a[ids]], loc[b[ids]])),
                                                     shape=(len(idx), len(idx))), directed=False)
            if c > 1:
                for k in np.flatnonzero(ok & forbid):
                    if lab[loc[a[k]]] != lab[loc[b[k]]]:
                        kept.add(int(k))
    forbid_idx = sorted(set(np.flatnonzero(forbid).tolist()) - kept)
    log(f"connections: {int(landish.sum())} land ({n_bridge} by bridge or tunnel), {int((~landish & ferry).sum())} "
        f"ferry, {int((~landish & ~ferry & other_mass).sum())} to another landmass (islands), {len(forbid_idx)} across "
        f"open water on the same landmass (no district may rely on them)"
        f"{f'; {len(kept)} kept because an enacted plan relies on them' if kept else ''}")
    for k in forbid_idx[:40]:
        log(f"      no-reliance: {prec.geoid.iat[a[k]]} - {prec.geoid.iat[b[k]]} "
            f"(gap {shapely.distance(geoms[a[k]], geoms[b[k]]):,.0f} m)")
    return edges, sorted(int(k) for k in np.flatnonzero(~landish)), forbid_idx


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

def main(code):
    st = STATES[code]
    raw = ROOT / "data/raw" / code
    build = ROOT / "data/build" / code
    web = ROOT / "web/public/data" / code
    if os.environ.get("MANDER_BUILD_OUT"):  # a trial build: write everything to another folder
        web = build = Path(os.environ["MANDER_BUILD_OUT"]) / code
    for p in (raw, build, web):
        p.mkdir(parents=True, exist_ok=True)
    log = Log(build / "build_log.txt")
    log(f"=== build {code} ({st['name']}) ===")

    files = download_all(st, raw)
    prec = load_precincts(files["precincts"], st["crs"], st.get("vote_swaps", []), log)
    n = len(prec)

    blocks = load_blocks(files["blocks"], st["crs"], log)
    bl = assign_blocks(blocks, prec, log)
    inland_water = None
    estimated = []
    if st.get("split_by_plans"):
        prec, bl, estimated = split_by_plans(prec, bl, files, st, log)
        n = len(prec)
    if st.get("estimated_all"):  # every unit's votes include an allocated share (Alaska early/absentee ballots)
        estimated = list(range(n))
    block_pts = block_pop = None
    if st.get("precinct_shapes") == "blocks":
        prec, inland_water = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                water_max_km2=st.get("inland_water_km2", 0.0))
        # precincts in several pieces (precinct_pieces.py): empty pieces touching other precincts go to their
        # longest-bordered neighbor, then the shapes are rebuilt
        from precinct_pieces import merge_empty_pieces
        block_pts = shapely.point_on_surface(blocks.geometry.values)
        block_pop = bl.POP20.values.astype(float)
        pid_new = bl.pid.values.astype(np.int64).copy()
        if merge_empty_pieces(prec.geometry.values, block_pts, block_pop, pid_new, log):
            bl["pid"] = pid_new
            prec, inland_water = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                    water_max_km2=st.get("inland_water_km2", 0.0))
    # populated extra pieces of a precinct become units of their own (precinct_pieces.split_populated_pieces)
    piece_parent = []  # parent unit of each split-off piece (units n_before.. in order)
    n_before = n
    if st.get("split_pieces", True):
        from precinct_pieces import split_populated_pieces
        if block_pts is None:
            block_pts = shapely.point_on_surface(blocks.geometry.values)
            block_pop = bl.POP20.values.astype(float)
        pid_new = bl.pid.values.astype(np.int64).copy()
        new = split_populated_pieces(prec.geometry.values, block_pts, block_pop, pid_new, log)
        if new:
            piece_parent = [int(p_) for p_, _ in new]
            prec, estimated = append_pieces(prec, new, pid_new, block_pop, estimated)
            bl["pid"] = pid_new
            n = len(prec)
            if st.get("precinct_shapes") == "blocks":
                prec, inland_water = shapes_from_blocks(prec, blocks, bl, log, fill_holes=st.get("fill_holes", False),
                                                        water_max_km2=st.get("inland_water_km2", 0.0))
    pop = bl.groupby("pid").POP20.sum().reindex(range(n), fill_value=0).values.astype(int)
    prec["pop"] = pop
    prec["area"] = shapely.area(prec.geometry.values)

    edges, edge_geoms, outer = build_adjacency(prec, log, st.get("corner_fraction", 0.0), st.get("corner_max_m", 200.0))
    # boundaries through inland water (rivers, small lakes) count as land unless the state says otherwise: the
    # water belongs to the precincts on each bank, so such districts look continuous on the map
    water_ids = (water_boundary_edges(edges, edge_geoms, inland_water, log)
                 if inland_water is not None and st.get("count_water_boundaries") else [])
    if st.get("water_contiguity_m"):
        # with block-based shapes the precincts tile all land, so anything outside them is water
        edges, _water = add_water_edges(prec, edges, st["water_contiguity_m"], log,
                                        land_close=1.0 if st.get("precinct_shapes") == "blocks" else None)
    link_pairs = set()
    if st.get("links"):
        before = {(x, y) for x, y, _ in edges}
        edges = add_links(prec, edges, st["links"], log)
        link_pairs = {(x, y) for x, y, _ in edges} - before
    edges, synthetic, G = connect_components(prec, edges, log, same_county=st.get("island_same_county", False))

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

    no_rely = []
    if st.get("precinct_shapes") == "blocks" and st.get("transport_contiguity", True):
        # land vs water vs no-reliance connections by the precincts' land, bridges and ferries
        roads_zip = raw / "prisecroads.zip"
        fetch(f"https://www2.census.gov/geo/tiger/TIGER2020/PRISECROADS/tl_2020_{st['fips']}_prisecroads.zip", roads_zip)
        roads = gpd.read_file(roads_zip).to_crs(st["crs"]).geometry.values
        edges, tw, no_rely = classify_connections(prec, blocks, bl, edges, link_pairs, roads, enacted, log)
        water_ids = sorted(set(water_ids) | set(tw))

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
        classes = classify_pieces(prec.geometry.values, block_pts, block_pop, bl.pid.values.astype(np.int64))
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
