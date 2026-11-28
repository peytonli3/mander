"""Plan metrics. Must match web/src/metrics.ts exactly (the viewer checks parity in dev mode).

Conventions -- every partisan metric is oriented so that > 0 favors Democrats:
  share_d      two-party Dem share of district d: D_d / (D_d + R_d)
  dem_seats    #districts with share_d > 0.5
  eg           efficiency gap: (wasted_R - wasted_D) / total two-party votes
  mean_median  median(share_d) - mean(share_d)
  bias         partisan bias at 50%: shift every precinct's two-party share by the same amount
               (clamped to [0, 1], as the viewer's swing slider does) so the statewide two-party
               vote is 50/50, then (Dem seat share - 0.5). Fraction of seats.
  competitive  #districts with 0.45 <= share_d <= 0.55
  pp_mean      mean Polsby-Popper over districts.
               PP_d = 4*pi*area_d / perimeter_d^2, computed without dissolving geometry:
               area_d = sum of precinct areas; perimeter_d = shared lengths of graph edges that
               cross district lines + outer-boundary lengths of the district's precincts.
  swing_seats  Dem seats averaged over uniform swings of -5..+5 points in 0.5-point steps (21 swings),
               each applied per precinct and clamped to [0, 1] like the viewer's swing slider. Tie-breaker
               for ordering plans with equal seats.
  county_splits  sum over counties of (number of districts containing part of the county - 1)
  lean         sum_d share_d (tie-breaker when sorting plans)
"""

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

COMPETITIVE_LO, COMPETITIVE_HI = 0.45, 0.55
SWINGS = np.round(np.arange(-0.05, 0.05 + 1e-9, 0.005), 4)


class PlanContext:
    """Precomputed per-state arrays shared by all plans."""

    def __init__(self, precincts, edges):
        p = precincts
        self.dem = np.asarray(p["dem"], float)
        self.rep = np.asarray(p["rep"], float)
        self.tp = self.dem + self.rep
        self.area = np.asarray(p["area"], float)
        self.outer = np.asarray(p["outer_len"], float)
        e = np.asarray(edges, float)
        self.ea = e[:, 0].astype(np.int64)
        self.eb = e[:, 1].astype(np.int64)
        self.elen = e[:, 2]
        with np.errstate(invalid="ignore", divide="ignore"):
            share = np.where(self.tp > 0, self.dem / self.tp, 0.0)
        statewide = self.dem.sum() / self.tp.sum()
        # Dem votes per precinct after the uniform swing that makes the state 50/50
        self.dem50 = np.clip(share + (0.5 - statewide), 0, 1) * self.tp
        # Dem votes per precinct under each uniform swing in SWINGS (rows)
        self.dem_sw = np.clip(share[None, :] + SWINGS[:, None], 0, 1) * self.tp[None, :]
        counties = sorted(set(p["county"]))
        self.county = np.array([counties.index(c) for c in p["county"]], dtype=np.int64)
        self.n_counties = len(counties)


def district_shares(assign, seats, dem, tp):
    D = np.bincount(assign, weights=dem, minlength=seats + 1)[1:]
    V = np.bincount(assign, weights=tp, minlength=seats + 1)[1:]
    return D, V


def polsby_popper(assign, seats, ctx):
    area = np.bincount(assign, weights=ctx.area, minlength=seats + 1)[1:]
    per = np.bincount(assign, weights=ctx.outer, minlength=seats + 1)[1:]
    da, db = assign[ctx.ea], assign[ctx.eb]
    cut = da != db
    per += np.bincount(da[cut], weights=ctx.elen[cut], minlength=seats + 1)[1:]
    per += np.bincount(db[cut], weights=ctx.elen[cut], minlength=seats + 1)[1:]
    return 4 * np.pi * area / per**2


def county_splits(assign, seats, ctx):
    present = np.zeros((ctx.n_counties, seats + 1), dtype=bool)
    present[ctx.county, assign] = True
    return int(np.maximum(present.sum(axis=1) - 1, 0).sum())


def plan_metrics(plans, seats, ctx):
    """Zero-swing metrics for each row of `plans` (district labels 1..seats)."""
    keys = ("dem_seats", "eg", "mean_median", "bias", "competitive", "swing_seats", "pp_mean", "county_splits", "lean")
    out = {k: np.zeros(len(plans)) for k in keys}
    for k, row in enumerate(plans):
        a = np.asarray(row, dtype=np.int64)
        D, V = district_shares(a, seats, ctx.dem, ctx.tp)
        R = V - D
        s = D / V
        dwin = s > 0.5
        wd = np.where(dwin, D - V / 2, D).sum()
        wr = np.where(dwin, R, R - V / 2).sum()
        D50, _ = district_shares(a, seats, ctx.dem50, ctx.tp)
        pp = polsby_popper(a, seats, ctx)
        out["dem_seats"][k] = dwin.sum()
        out["eg"][k] = (wr - wd) / V.sum()
        out["mean_median"][k] = np.median(s) - s.mean()
        out["bias"][k] = (D50 / V > 0.5).sum() / seats - 0.5
        out["competitive"][k] = ((s >= COMPETITIVE_LO) & (s <= COMPETITIVE_HI)).sum()
        out["pp_mean"][k] = pp.mean()
        out["county_splits"][k] = county_splits(a, seats, ctx)
        sw = 0
        for row in ctx.dem_sw:
            sw += (np.bincount(a, weights=row, minlength=seats + 1)[1:] / V > 0.5).sum()
        out["swing_seats"][k] = sw / len(ctx.dem_sw)
        out["lean"][k] = s.sum()
    return out


def metrics_json(m):
    """Rounded lists for the stats JSON."""
    ints = {"dem_seats", "competitive", "county_splits"}
    return {k: (v.astype(int).tolist() if k in ints else [round(float(x), 5) for x in v]) for k, v in m.items()}


def relabel_like(plans, reference, pop, seats):
    """Renumber each plan's districts to match `reference` (e.g. the enacted plan): an optimal
    one-to-one matching that maximizes the population keeping its district number. Labels only;
    district shapes and all metrics are unchanged. plans: (P, n) array of labels 1..seats."""
    ref = np.asarray(reference, dtype=np.int64)
    pop = np.asarray(pop, dtype=float)
    out = np.empty_like(plans)
    for k, plan in enumerate(plans):
        a = np.asarray(plan, dtype=np.int64)
        overlap = np.zeros((seats + 1, seats + 1))
        np.add.at(overlap, (a, ref), pop)
        rows, cols = linear_sum_assignment(-overlap[1:, 1:])
        mapping = np.zeros(seats + 1, dtype=np.int64)
        mapping[rows + 1] = cols + 1
        out[k] = mapping[a]
    return out


def plan_difference(a, b, pop, seats):
    """Share of residents in a different district in plan b than in plan a, after matching district
    numbers one-to-one to maximize the population that keeps its number (0 = same plan)."""
    a = np.asarray(a, dtype=np.int64)
    b = np.asarray(b, dtype=np.int64)
    overlap = np.zeros((seats + 1, seats + 1))
    np.add.at(overlap, (a, b), pop)
    rows, cols = linear_sum_assignment(-overlap[1:, 1:])
    return float(1 - overlap[1:, 1:][rows, cols].sum() / overlap.sum())


def water_crossings(assign, seats, ctx):
    """Minimum number of water crossings of a plan: sum over districts of (land pieces - 1), where pieces
    are joined only through edges with a shared boundary (zero-length graph edges are water/synthetic)."""
    a = np.asarray(assign, dtype=np.int64)
    m = (ctx.elen > 0) & (a[ctx.ea] == a[ctx.eb])
    n = len(a)
    g = coo_matrix((np.ones(int(m.sum())), (ctx.ea[m], ctx.eb[m])), shape=(n, n))
    return int(connected_components(g, directed=False)[0]) - seats


def gerry_key(share, target, margin, pp, tidy, crossings=0):
    """Ranking key for a gerrymander: (seats won by more than `margin`, tidy value).

    share: Dem two-party share per district; pp: Polsby-Popper per district; tidy: weights
    {"safety", "pp_min", "pp_mean"}. Safety is the mean over won seats of sqrt(margin above the
    threshold / 10 points), capped at 1 (as in the Rust `mander` objective).
    """
    t = share if target == "dem" else 1 - share
    thr = 0.5 + margin
    won = t > thr
    safety = float(np.sqrt(np.minimum((t[won] - thr) / 0.10, 1)).mean()) if won.any() else 0.0
    value = tidy["safety"] * safety + tidy["pp_min"] * float(pp.min()) + tidy["pp_mean"] * float(pp.mean())
    cap = max(1, round(tidy.get("water_cap", 1.0) * len(share)))  # fewer water crossings, as in the Rust objective
    value += tidy.get("water", 0.0) * (1 - min(crossings, cap) / cap)
    return int(won.sum()), value, safety
