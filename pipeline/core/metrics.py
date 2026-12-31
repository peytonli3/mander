"""Plan metrics. Must match web/src/shared/metrics.ts exactly (the viewer checks parity in dev mode).

Conventions -- every partisan metric is oriented so that > 0 favors Democrats:
  share_d      two-party Dem share of district d: D_d / (D_d + R_d)
  dem_seats    #districts with share_d > 0.5
  eg           efficiency gap: (wasted_R - wasted_D) / total two-party votes
  mean_median  median(share_d) - mean(share_d)
  bias         partisan bias at 50%: shift every precinct's two-party share by the same amount
               (clamped to [0, 1], as the viewer's swing slider does) so the statewide two-party
               vote is 50/50, then (Dem seat share - 0.5). Fraction of seats.
  competitive  #districts with 0.45 <= share_d <= 0.55
  pp_mean      compactness: harmonic mean of the districts' Polsby-Popper scores (see compactness). The key
               keeps its old name.
               PP_d = 4*pi*area_d / perimeter_d^2, computed without dissolving geometry:
               area_d = sum of precinct areas; perimeter_d = shared lengths of graph edges that
               cross district lines + outer-boundary lengths of the district's precincts.
  expected_seats  Dem expected seats: each district counted by its chance of a Democratic win,
               Phi((share - 0.5) / EXPECTED_SPREAD) (0.2 points: a district at 50% counts half, one 0.2 points ahead about 0.84; as the
               In reach setting's second level). Tie-breaker for ordering plans with equal seats.
  county_splits  sum over counties of (number of districts containing part of the county - 1)
  lean         sum_d share_d (tie-breaker when sorting plans)
"""

import math

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

COMPETITIVE_LO, COMPETITIVE_HI = 0.45, 0.55


def water_edge_mask(precincts, n_edges):
    """Boolean mask of graph edges whose boundary runs through water (web/public/data/<STATE>/water_edges.json,
    written by build_state.py); all False if the state has none."""
    from pipeline.core.paths import WEB_ROOT  # (live or trial)
    path = WEB_ROOT / precincts.get("state", "") / "water_edges.json"
    mask = np.zeros(n_edges, dtype=bool)
    if precincts.get("state") and path.exists():
        idx = np.asarray(__import__("json").loads(path.read_text()), dtype=np.int64)
        mask[idx[idx < n_edges]] = True
    return mask


class PlanContext:
    """Precomputed per-state arrays shared by all plans."""

    def __init__(self, precincts, edges):
        p = precincts
        self.dem = np.asarray(p["dem"], float)
        self.rep = np.asarray(p["rep"], float)
        self.tp = self.dem + self.rep
        self.pop = np.asarray(p["pop"], float)
        self.area = np.asarray(p["area"], float)
        self.outer = np.asarray(p["outer_len"], float)
        e = np.asarray(edges, float)
        self.ea = e[:, 0].astype(np.int64)
        self.eb = e[:, 1].astype(np.int64)
        self.elen = e[:, 2]
        # land edges: a shared boundary that is not through water (water-crossing count)
        self.land = (self.elen > 0) & ~water_edge_mask(p, len(e))
        # landmass of each precinct: its connected piece of land in the state (mainland, each island)
        n = len(self.dem)
        g = coo_matrix((np.ones(int(self.land.sum())), (self.ea[self.land], self.eb[self.land])), shape=(n, n))
        self.landmass = connected_components(g, directed=False)[1]
        with np.errstate(invalid="ignore", divide="ignore"):
            share = np.where(self.tp > 0, self.dem / self.tp, 0.0)
        statewide = self.dem.sum() / self.tp.sum()
        # Dem votes per precinct after the uniform swing that makes the state 50/50
        self.dem50 = np.clip(share + (0.5 - statewide), 0, 1) * self.tp
        counties = sorted(set(p["county"]))
        self.county = np.array([counties.index(c) for c in p["county"]], dtype=np.int64)
        self.n_counties = len(counties)


def district_shares(assign, seats, dem, tp):
    D = np.bincount(assign, weights=dem, minlength=seats + 1)[1:]
    V = np.bincount(assign, weights=tp, minlength=seats + 1)[1:]
    return D, V


def compactness(pp):
    """Compactness of a plan: the harmonic mean of its districts' Polsby-Popper scores, 1 / mean(1 / PP), i.e. the
    average inverse Polsby-Popper score (Chikina et al. 2017; Duchin 2018) put back on the 0-1 scale. One very
    irregular district pulls it down hard, so a good average can't hide it (as in the Rust objective)."""
    pp = np.asarray(pp, dtype=float)
    return float(1.0 / np.mean(1.0 / np.maximum(pp, 1e-12)))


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
    keys = ("dem_seats", "eg", "mean_median", "bias", "competitive", "expected_seats", "pp_mean", "county_splits", "lean")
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
        out["pp_mean"][k] = compactness(pp)
        out["county_splits"][k] = county_splits(a, seats, ctx)
        out["expected_seats"][k] = _win_chances(s, 0.5)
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
    """Detached pieces of a plan: over all districts, land pieces beyond each district's first -- parts joined only
    across water (a river, a bay, a bridge or ferry link) count. Pieces join only over land (zero-length graph edges
    are open-water or synthetic links; boundaries through owned water don't join). An island costs one piece to
    whichever district holds it, the same in every plan, so it doesn't change which plan is preferred."""
    a = np.asarray(assign, dtype=np.int64)
    m = ctx.land & (a[ctx.ea] == a[ctx.eb])
    n = len(a)
    g = coo_matrix((np.ones(int(m.sum())), (ctx.ea[m], ctx.eb[m])), shape=(n, n))
    pieces = int(connected_components(g, directed=False)[0])
    return pieces - len(set(a.tolist()))


EXPECTED_SPREAD = 0.002  # width of the seat curve: 0.2 points of two-party share (districts park ~0.6 points past a line)
REACH_SPREAD = 0.02  # In reach (margin < 0) keeps the wider 2-point curve (an uncertain better year)


def quant_seats(x):
    """Soft seat counts rounded to 0.05 seats, so compactness and the other tie-breakers still decide between maps
    whose win chances barely differ (as in the Rust objective)."""
    return round(round(x / 0.05) * 0.05, 6)


def _norm_cdf(x):
    """Standard normal CDF by the Abramowitz-Stegun 7.1.26 erf (|error| < 1.5e-7): the same formula as the Rust
    objective and the site, so the three give identical scores."""
    z = np.abs(x) / math.sqrt(2)
    t = 1 / (1 + 0.3275911 * z)
    erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-z * z)
    return np.where(x >= 0, 0.5 * (1 + erf), 0.5 * (1 - erf))


def _win_chances(t, center, spread=EXPECTED_SPREAD):
    z = (np.asarray(t, dtype=float) - center) / spread
    return float(_norm_cdf(z).sum())


def expected_count(t, margin):
    """Expected seats (every setting but "Any", margin != 0): the sum of each district's win chance at the setting's
    line, a normal curve centered on 50% + margin with a 2-point spread (+5..+20: a worse year; In reach: a 10-point
    better year). What the site shows."""
    return round(_win_chances(t, 0.5 + margin, REACH_SPREAD if margin < 0 else EXPECTED_SPREAD), 6)


def reach_count(t, margin):
    """Seat score (every setting but "Any"), as in the Rust objective: 0.95 x expected seats past the setting's line + 0.05 x
    districts won today. One formula for In reach and +5..+20 (user, 2026-12-24; In reach was 0.9 / 0.075 win chances today /
    0.025); In reach keeps the wider 2-point curve (an uncertain better year)."""
    t = np.asarray(t, dtype=float)
    chances = _win_chances(t, 0.5 + margin, REACH_SPREAD) if margin < 0 else _win_chances(t, 0.5 + margin)
    return 0.95 * chances + 0.05 * int((t > 0.5).sum())


def first_level(t, margin):
    """First ranking level: "Any" (margin 0): seats won; +5..+20: seats won by more than the margin (user, 2026-12-28); In
    reach: the seat score (reach_count; no levels there -- the seat score plus the tie-breakers, see gerry_key)."""
    if margin < 0:
        return reach_count(t, margin)
    return int((np.asarray(t) > 0.5 + margin).sum())


def shown_wins(share, target, margin):
    """Seat count shown and stored for a served gerrymander: "Any" and +5..+20: seats won by more than the margin; In reach:
    expected seats (to 0.01)."""
    t = np.asarray(share, dtype=float) if target == "dem" else 1 - np.asarray(share, dtype=float)
    return round(expected_count(t, margin), 2) if margin < 0 else first_level(t, margin)


def hard_wins(share, target, margin):
    """Displayed seat count: districts won by more than the margin (also for -5, whose ranking is soft)."""
    t = share if target == "dem" else 1 - share
    return int((np.asarray(t) > 0.5 + margin).sum())


def second_level(t, margin):
    """Second ranking level of a gerrymander: total seats actually won ("Any": the same as the first; +5..+20: user,
    2026-12-28). None for In reach: seats won would beat a better expected count (as in the Rust objective)."""
    if margin < 0:
        return 0
    return int((np.asarray(t) > 0.5).sum())


def seat_bound(votes, two_party, pop, seats, tol, margin):
    """Most seats a party could win by more than `margin` from precinct votes alone (district shapes and contiguity
    ignored): k districts can only be won if some set of precincts holding at least k x the smallest allowed
    district population has the party's share above 0.5 + margin. The best such set takes precincts in order of
    surplus per resident (party votes - threshold x two-party votes), so k is possible only if that prefix,
    taken to the population where adding more no longer helps (within the allowed range), has a surplus >= 0.
    Much tighter than spreading statewide votes evenly (which assumes lost districts are 100% the other party)."""
    thr = 0.5 + margin
    sur = np.asarray(votes, float) - thr * np.asarray(two_party, float)
    pop = np.asarray(pop, float)
    free = (pop <= 0)
    base = float(sur[free & (sur > 0)].sum())  # unpopulated precincts with a surplus cost nothing
    m = ~free
    dens = sur[m] / pop[m]
    order = np.argsort(-dens)
    cp, cs = np.cumsum(pop[m][order]), np.cumsum(sur[m][order])
    ideal = pop.sum() / seats
    best = 0
    for k in range(1, seats + 1):
        lo, hi = k * ideal * (1 - tol), k * ideal * (1 + tol)
        # surplus of the best prefix at population P (piecewise linear); it peaks where density turns negative
        peak = float(cp[np.searchsorted(-dens[order], 0, side="left") - 1]) if (dens > 0).any() else 0.0
        P = min(max(peak, lo), hi)
        j = int(np.searchsorted(cp, P))
        if j >= len(cp):
            s = float(cs[-1])
        else:
            prev_p = float(cp[j - 1]) if j else 0.0
            prev_s = float(cs[j - 1]) if j else 0.0
            s = prev_s + (P - prev_p) * float(dens[order][j])
        if s + base >= 0:
            best = k
    return best


def _pool_ok(votes, two_party, pop, k, ideal, tol, thr):
    """Can some set of precincts with population in [k x ideal x (1 - tol), k x ideal x (1 + tol)] have the party's
    share >= thr? (the check in seat_bound, for one k)"""
    sur = votes - thr * two_party
    free = pop <= 0
    base = float(sur[free & (sur > 0)].sum())
    m = ~free
    dens = sur[m] / pop[m]
    order = np.argsort(-dens)
    cp, cs = np.cumsum(pop[m][order]), np.cumsum(sur[m][order])
    lo, hi = k * ideal * (1 - tol), k * ideal * (1 + tol)
    peak = float(cp[np.searchsorted(-dens[order], 0, side="left") - 1]) if (dens > 0).any() else 0.0
    P = min(max(peak, lo), hi)
    j = int(np.searchsorted(cp, P))
    if j >= len(cp):
        s = float(cs[-1])
    else:
        s = (float(cs[j - 1]) if j else 0.0) + (P - (float(cp[j - 1]) if j else 0.0)) * float(dens[order][j])
    return s + base >= 0


def reach_bound(votes, two_party, pop, seats, tol, margin):
    """Theoretical maximum of the expected-seat count (every setting but "Any"), to 0.01 seats. The j-th
    most favorable district's share is at most the share of the top j districts together, which is at most S_j, the
    best share any set of precincts of j districts' population can have (seat_bound's pooling, solved for the
    share); the win-chance curve rises with the share, so the count is at most the sum over j of its value at S_j."""
    votes, two_party, pop = (np.asarray(x, float) for x in (votes, two_party, pop))
    ideal = pop.sum() / seats
    total = 0.0
    for k in range(1, seats + 1):
        lo, hi = 0.0, 1.0
        for _ in range(30):  # largest share a pool of k districts can reach
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if _pool_ok(votes, two_party, pop, k, ideal, tol, mid) else (lo, mid)
        total += expected_count([lo], margin)
    return round(total, 2)  # unrounded (to 0.01), as the site shows the In reach count


def absolute_tidy(tw, max_pp, zero=None):
    """Tie-breaker weights for gerry_key / the Rust objective, for one chamber: adds the compactness curve's scale
    ("pp_cap" = pp_cap_fraction x the most compact map's compactness `max_pp`) and, with pp_worth, 0% on the site's
    scale ("pp_zero", below which compactness counts on a straight line)."""
    out = dict(tw)
    out["pp_cap"] = tw.get("pp_cap_fraction", 0.0) * max_pp
    worth = out.pop("pp_worth", None)
    if worth and zero is not None and max_pp > zero:
        # the same worth in every state (user, 2026-12-17): compactness counts on the site's scale, from 0% (`zero`, the
        # least compact 5% of random maps) to 100% (max_pp), and going from 0% to 100% is worth `worth`; diminishing returns
        # as before, with the bar at pp_cap_fraction of that scale. The weight is written so that m (1 - e^(-c/m)) of the
        # raw score, which the Rust search and the page use, gives exactly that above 0%.
        m = tw["pp_cap_fraction"] * (max_pp - zero)
        out.update(pp_cap=m, pp_zero=zero,
                   pp_mean=worth / (1 - math.exp(-(max_pp - zero) / m)) * math.exp(zero / m) / m)
    return out


def tidy_from_meta(cfg, meta, plans, ctx):
    """absolute_tidy for a served output: the most compact map's values from its metadata (all-district mean
    computed from the plans if the metadata predates it)."""
    max_pp = max(meta["max_pp"], meta.get("max_pp_county", 0))
    return absolute_tidy(cfg["tidy_weights"], max_pp, meta.get("random_pp"))


def pop_off(plan, pop, seats, tol):
    """The districts' average distance from equal population, as a share of the chamber's limit (0: all equal; 1: all at the limit).
    plan: labels 1..seats."""
    return pop_share(np.bincount(np.asarray(plan, dtype=np.int64), pop, seats + 1)[1:], tol)


def pop_share(P, tol):
    """pop_off from the district populations."""
    return float(np.abs(P * (len(P) / P.sum()) - 1).mean() / tol)


def tidy_terms(pp, tidy, crossings, k, off):
    """The tie-breaker terms every setting shares: compactness with smoothly diminishing returns, m (1 - e^(-c/m)) with
    m = the bar "pp_cap" (as in Rust), detached pieces ("water", capped), and even population ("pop", user, 2026-12-30): pop x (1 - off), off = pop_off.
    pp: Polsby-Popper per district."""
    c = compactness(pp)
    cap = tidy.get("pp_cap", 0.0)
    z = tidy.get("pp_zero", 0.0)  # (below 0% on the site's scale: a straight line, so the score can't run away)
    value = tidy["pp_mean"] * (cap * (1 - math.exp(-max(c, z) / cap)) + min(c - z, 0.0) * math.exp(-z / cap) if cap > 0 else c)
    wcap = max(1, round(tidy.get("water_cap", 1.0) * k), tidy.get("water_cap_min", 0))  # as in the Rust objective
    return value + tidy.get("water", 0.0) * (1 - min(crossings, wcap) / wcap) + tidy.get("pop", 0.0) * max(0.0, 1 - off)


SAFETY_HALF = 0.05  # share over 50% (a 10-point win) at which a won seat has half the credit


def seat_safety(t):
    """A won seat's safety: margin / (margin + 10 points) (user, 2026-12-21). A tie is worth 0, a 10-point win 1/2, a 20-point
    win 2/3; the first points on a weak seat always count the most. (Was the square root of the margin, then the chance to
    hold after a statewide swing, which valued every point up to about 8 the same and left seats at a tie.)"""
    m = np.maximum(np.asarray(t, dtype=float) - 0.5, 0.0)
    return m / (m + SAFETY_HALF)


CUSHION = 0.25  # line_safety: the cushion's weight against the first part's (0.4 against 1.6 on the site; user, 2026-12-24)


def safety_parts(t, margin):
    """(safety between a tie and the setting's line, cushion past the higher of the two), user, 2026-12-24, one rule for every
    setting but "Any". Each seat's margin counts from the lower of the two (+5..+20: a tie; In reach: its line, a 10-point loss)
    as seat_safety does. The first part stops at the higher one and is averaged over all districts, so one more win never lowers
    it; the cushion is what the seats past the higher one have beyond it, averaged over those seats."""
    t = np.asarray(t, dtype=float)
    lo, hi = 0.5 + min(margin, 0.0), 0.5 + max(margin, 0.0)
    q, at = seat_safety(t - lo + 0.5), float(seat_safety(hi - lo + 0.5))
    past = t > hi
    return float(np.minimum(q, at).mean()), float(np.maximum(q[past] - at, 0.0).mean()) if past.any() else 0.0


def line_safety(t, margin):
    """The safety term of every setting but "Any": safety_parts, the cushion at CUSHION of the first part's weight."""
    between, cushion = safety_parts(t, margin)
    return between + CUSHION * cushion


def search_score(share, target, margin, value):
    """What the searches climb outside "Any" (as in the Rust objective and the browser's): the seat score plus the
    tie-breaker value, one straight sum. Maps are picked by gerry_key."""
    return round(reach_count(share if target == "dem" else 1 - share, margin) + value, 9)


def gerry_key(share, target, margin, pp, tidy, crossings=0, *, off):
    """Ranking key for a gerrymander: (seats won by more than `margin`, total seats won, tidy value, safety), compared in
    that order; In reach has one level, the seat score plus the tidy value. (user, 2026-12-28: +5..+20 were one sum too, and an
    extra seat past the line or won at all could lose to compactness. The searches still climb that sum, search_score,
    whose soft line tells them when a seat is close.)

    share: Dem two-party share per district; pp: Polsby-Popper per district; tidy: absolute weights
    {"safety", "pp_mean" (compactness), "water", "pop"}; off: pop_off. Safety: "Any", the mean of seat_safety over won seats; the others,
    line_safety (as in the Rust `mander` objective).
    """
    t = share if target == "dem" else 1 - share
    any_won = t > 0.5
    per_seat = seat_safety(t[any_won])
    safety = float(per_seat.mean()) if any_won.any() else 0.0  # returned for reference (e.g. "safer" alternatives)
    if margin != 0:
        safety = line_safety(t, margin)
    # tie-breaker: safety averaged over won seats (user, 2026-12-21; was summed, so in big states it outweighed
    # compactness, which counts once per map); every other setting: line_safety
    value = tidy["safety"] * safety
    value += tidy_terms(pp, tidy, crossings, len(share), off)
    if margin < 0:  # In reach, a straight sum: seat score plus the tie-breakers (one exchange rate, no levels)
        return round(reach_count(t, margin) + value, 9), 0, value, safety
    # (seats won, total seats won, tie-breaker value, safety): compared in that order
    return first_level(t, margin), second_level(t, margin), value, safety
