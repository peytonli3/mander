// Plan evaluation. Must match pipeline/core/metrics.py exactly (dev builds check parity against the
// ensemble stats). Every partisan metric is oriented so that > 0 favors Democrats.
//   share_d      two-party Dem share of district d (after swing)
//   demSeats     #districts with share_d > 0.5
//   eg           efficiency gap: (wasted_R - wasted_D) / total two-party votes
//   meanMedian   median(share_d) - mean(share_d)
//   bias         partisan bias at 50%: uniform swing to a 50/50 state, then Dem seat share - 0.5
//                (independent of the swing slider)
//   competitive  #districts with 0.45 <= share_d <= 0.55
//   pp           Polsby-Popper per district (ppMean = mean over districts), 4*pi*area/perimeter^2 without dissolving geometry:
//                area = sum of precinct areas; perimeter = shared lengths of edges crossing
//                district lines + outer-boundary lengths
//   expectedSeats  Dem seats counted on the seat curve, Phi((share - 0.5) / EXPECTED_SPREAD) per district
import type { StateData } from "./data";
import { dhondt, membersOf, seatShare } from "./members";

export const COMPETITIVE_LO = 0.45;
export const COMPETITIVE_HI = 0.55;

/** Per-state arrays shared by all plan evaluations. Build once with makeContext(). */
export interface PlanContext {
  n: number;
  pop: number[];
  dem: number[];
  rep: number[];
  total: number[]; // all votes cast, including third parties
  tp: Float64Array;
  dem50: Float64Array; // Dem votes after the uniform swing that makes the state 50/50
  area: number[];
  outer: number[];
  ea: Int32Array;
  eb: Int32Array;
  elen: Float64Array;
  county: Int32Array; // county index per precinct
  nCounties: number;
  land: Uint8Array; // 1 = edge joins land pieces (a shared boundary not through water)
  landmass: Int32Array; // connected land of each precinct (mainland, each island)
}

export function makeContext(d: StateData): PlanContext {
  const p = d.precincts;
  const tp = new Float64Array(p.n);
  let dSum = 0, tSum = 0;
  for (let i = 0; i < p.n; i++) {
    tp[i] = p.dem[i] + p.rep[i];
    dSum += p.dem[i];
    tSum += tp[i];
  }
  const shift = 0.5 - dSum / tSum;
  const dem50 = new Float64Array(p.n);
  for (let i = 0; i < p.n; i++) {
    const s = tp[i] > 0 ? p.dem[i] / tp[i] : 0;
    dem50[i] = Math.min(1, Math.max(0, s + shift)) * tp[i];
  }
  const m = d.graph.length;
  const ea = new Int32Array(m), eb = new Int32Array(m), elen = new Float64Array(m);
  d.graph.forEach(([a, b, l], k) => { ea[k] = a; eb[k] = b; elen[k] = l; });
  const counties = [...new Set(p.county)].sort();
  const index = new Map(counties.map((c, i) => [c, i]));
  const county = Int32Array.from(p.county, (c) => index.get(c)!);
  const land = Uint8Array.from(d.graph, ([, , l], k) => (l > 0 && !d.water.has(k) ? 1 : 0));
  const lp = Int32Array.from({ length: p.n }, (_, i) => i);
  const lf = (x: number): number => { while (lp[x] !== x) { lp[x] = lp[lp[x]]; x = lp[x]; } return x; };
  d.graph.forEach(([a, b], k) => { if (land[k]) { const x = lf(a), y = lf(b); if (x !== y) lp[x] = y; } });
  const landmass = Int32Array.from({ length: p.n }, (_, i) => lf(i));
  return { n: p.n, pop: p.pop, dem: p.dem, rep: p.rep, total: p.total, tp, dem50, area: p.area, outer: p.outer_len, ea, eb, elen,
    county, nCounties: counties.length, land, landmass };
}

export interface PlanResult {
  seats: number;
  pop: Float64Array; // index 1..seats
  share: Float64Array; // index 1..seats
  dem: Float64Array; // Dem votes after swing, index 1..seats
  votes: Float64Array; // two-party votes, index 1..seats
  allVotes: Float64Array; // all votes cast (incl. third parties), index 1..seats
  pp: Float64Array; // index 1..seats
  ideal: number;
  demSeats: number;
  tied: number; // districts with an exact tie
  eg: number;
  meanMedian: number;
  bias: number;
  competitive: number;
  ppMean: number;
  countySplits: number;
  expectedSeats: number;
  lean: number;
  reps?: { total: number; mem: Int32Array; dem: Int32Array; rep: Int32Array }; // districts of several reps (withReps): each district's, and by party
}

/** The result of a plan whose districts elect several reps, `total` in the state: seats counted by D'Hondt. */
export function withReps(r: PlanResult, total: number): PlanResult {
  if (!total) return r;
  const mem = membersOf(r.pop, (r.ideal * r.seats) / total), dem = new Int32Array(mem.length), rep = new Int32Array(mem.length);
  let demSeats = 0, tied = 0;
  for (let d = 1; d < mem.length; d++) {
    const s = dhondt(r.share[d], mem[d]);
    dem[d] = s.dem; rep[d] = s.rep;
    demSeats += s.dem; tied += s.tied;
  }
  return { ...r, demSeats, tied, reps: { total, mem, dem, rep } };
}

/** An exact tie in a two-party share, floating-point dust aside (one vote is over 1e-7 in any district). It counts for neither
 *  party on the page (user, 2026-12-24); the scores always gave it to neither. */
export const isTied = (share: number) => Math.abs(share - 0.5) < 1e-9;

export function evaluatePlan(ctx: PlanContext, assign: ArrayLike<number>, seats: number, shares: Float64Array): PlanResult {
  const pop = new Float64Array(seats + 1);
  const dem = new Float64Array(seats + 1);
  const dem50 = new Float64Array(seats + 1);
  const votes = new Float64Array(seats + 1);
  const allVotesD = new Float64Array(seats + 1);
  const area = new Float64Array(seats + 1);
  const per = new Float64Array(seats + 1);
  let totalPop = 0;
  for (let i = 0; i < ctx.n; i++) {
    const d = assign[i];
    pop[d] += ctx.pop[i];
    totalPop += ctx.pop[i];
    area[d] += ctx.area[i];
    allVotesD[d] += ctx.total[i];
    per[d] += ctx.outer[i];
    const tp = ctx.tp[i];
    if (tp > 0) {
      dem[d] += shares[i] * tp;
      dem50[d] += ctx.dem50[i];
      votes[d] += tp;
    }
  }
  for (let k = 0; k < ctx.ea.length; k++) {
    const da = assign[ctx.ea[k]], db = assign[ctx.eb[k]];
    if (da !== db) {
      per[da] += ctx.elen[k];
      per[db] += ctx.elen[k];
    }
  }
  const share = new Float64Array(seats + 1);
  const pp = new Float64Array(seats + 1);
  let demSeats = 0, tied = 0, seats50 = 0, competitive = 0, wastedD = 0, wastedR = 0, allVotes = 0, lean = 0;
  const list: number[] = [];
  for (let d = 1; d <= seats; d++) {
    pp[d] = per[d] > 0 ? (4 * Math.PI * area[d]) / (per[d] * per[d]) : 0;
    const V = votes[d], D = dem[d], R = V - D;
    share[d] = V > 0 ? D / V : NaN;
    if (!(V > 0)) continue;
    const s = share[d];
    list.push(s);
    lean += s;
    allVotes += V;
    if (dem50[d] / V > 0.5) seats50++;
    if (s >= COMPETITIVE_LO && s <= COMPETITIVE_HI) competitive++;
    if (isTied(s)) tied++;
    if (s > 0.5) {
      if (!isTied(s)) demSeats++;
      wastedD += D - V / 2;
      wastedR += R;
    } else {
      wastedD += D;
      wastedR += R - V / 2;
    }
  }
  const present = new Uint8Array(ctx.nCounties * (seats + 1));
  for (let i = 0; i < ctx.n; i++) present[ctx.county[i] * (seats + 1) + assign[i]] = 1;
  let countySplits = 0;
  for (let c = 0; c < ctx.nCounties; c++) {
    let k = 0;
    for (let d = 1; d <= seats; d++) k += present[c * (seats + 1) + d];
    countySplits += Math.max(0, k - 1);
  }
  let expectedSeats = 0;
  for (let d = 1; d <= seats; d++) if (votes[d] > 0) expectedSeats += normCdf((share[d] - 0.5) / EXPECTED_SPREAD);
  list.sort((a, b) => a - b);
  const m = list.length;
  const median = m % 2 ? list[(m - 1) / 2] : (list[m / 2 - 1] + list[m / 2]) / 2;
  return {
    seats, pop, share, dem, votes, allVotes: allVotesD, pp, ideal: totalPop / seats, demSeats, tied,
    eg: (wastedR - wastedD) / allVotes,
    meanMedian: median - lean / m,
    bias: seats50 / seats - 0.5,
    competitive,
    ppMean: lowQuarterMean(pp, seats),
    countySplits,
    expectedSeats,
    lean,
  };
}

/** Mid-rank percentile of `value` within `values`: % below, counting ties as half. */
export function percentileOf(value: number, values: ArrayLike<number>, eps = 1e-9): number {
  let below = 0, equal = 0;
  for (let i = 0; i < values.length; i++) {
    if (values[i] < value - eps) below++;
    else if (values[i] <= value + eps) equal++;
  }
  return ((below + equal / 2) / values.length) * 100;
}

export function median(values: ArrayLike<number>): number {
  const s = Array.from(values).sort((a, b) => a - b);
  const m = s.length;
  return m % 2 ? s[(m - 1) / 2] : (s[m / 2 - 1] + s[m / 2]) / 2;
}

/** Weights of the tie-breaker among gerrymanders with the same seats (pipeline/core/states.py "tidy_weights"). */
/** Compactness of a plan: harmonic mean of its districts' Polsby-Popper scores (see below). */
export function lowQuarterMean(pp: ArrayLike<number>, seats: number): number {
  // compactness: harmonic mean of the districts' Polsby-Popper scores (the average inverse score on the 0-1 scale);
  // the name is kept from the earlier least-compact-quarter measure
  let inv = 0;
  for (let d = 1; d <= seats; d++) inv += 1 / Math.max(pp[d], 1e-12);
  return seats / inv;
}

export interface TidyWeights { safety: number; pp_mean: number; water: number; water_cap: number; water_cap_min: number; pp_cap?: number; pp_zero?: number; pp_cap_fraction?: number;
  /** even population (user, 2026-12-30): weight, and the chamber's limit (pop_tol, set by the page) */
  pop?: number; pop_tol?: number }
export const DEFAULT_TIDY: TidyWeights = { safety: 0.4, pp_mean: 0.25, water: 0.25, water_cap: 2, water_cap_min: 30 };

/** Detached pieces per district (index = district): land pieces beyond the first, whatever the landmass -- two parts
 *  joined only across water (a river, a bay, a bridge or ferry) count as separate. An island costs one piece to
 *  whichever district holds it, the same in every plan. Must match pipeline/core/metrics.py water_crossings. */
export function landPartsByDistrict(ctx: PlanContext, assign: ArrayLike<number>, seats: number): Int32Array {
  const parent = Int32Array.from({ length: ctx.n }, (_, i) => i);
  const find = (x: number): number => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
  for (let k = 0; k < ctx.ea.length; k++) {
    const a = ctx.ea[k], b = ctx.eb[k];
    if (ctx.land[k] && assign[a] && assign[a] === assign[b]) { const x = find(a), y = find(b); if (x !== y) parent[x] = y; }
  }
  const pieces = Array.from({ length: seats + 1 }, () => new Set<number>());
  for (let i = 0; i < ctx.n; i++) if (assign[i]) pieces[assign[i]].add(find(i));
  return Int32Array.from(pieces, (s) => Math.max(0, s.size - 1));
}

/** Total detached pieces of a plan (see landPartsByDistrict). */
export function waterCrossings(ctx: PlanContext, assign: ArrayLike<number>): number {
  let seats = 0;
  for (let i = 0; i < ctx.n; i++) seats = Math.max(seats, assign[i]);
  return landPartsByDistrict(ctx, assign, seats).reduce((a, b) => a + b, 0);
}

export interface GerryKey { expected: number; wins: number; winsCount: number; winsAny: number; value: number; safety: number; between: number; cushion: number; ppMean: number; crossings: number; countySplits: number; maxDev: number; even: number;
  odds?: number; // (the page's polisher, statehouses: the statehouse score, shared/power.ts)
}

/** Compactness as the tie-breaker counts it: smoothly diminishing returns, m (1 - e^(-c/m)), m = the chamber's
 *  bar (w.pp_cap), as in the pipeline; a straight line below w.pp_zero (0% on the site's scale). */
export function capped(c: number, w: TidyWeights): number {
  const cap = w.pp_cap ?? 0, z = w.pp_zero ?? 0;
  return cap > 0 ? cap * (1 - Math.exp(-Math.max(c, z) / cap)) + Math.min(c - z, 0) * Math.exp(-z / cap) : c;
}

/** Compare two gerrymander keys: seats won by the margin, then total seats won, then the tie-breaker. > 0: a is better. */
export function compareKeys(a: GerryKey, b: GerryKey): number {
  const any = Math.abs(a.winsAny - b.winsAny) < 1e-6 ? 0 : a.winsAny - b.winsAny;
  const w = Math.abs(a.wins - b.wins) < 1e-6 ? 0 : a.wins - b.wins;
  return w || any || (Math.abs(a.value - b.value) < 1e-9 ? 0 : a.value - b.value);
}

/** Width of the seat curve behind the line settings and In reach (formerly "expected seats"). */
export const EXPECTED_SPREAD = 0.002; // seat curve width: 0.2 points of two-party share (pipeline/core/metrics.py)
/** In reach (margin < 0) keeps a wider 2-point curve (pipeline/core/metrics.py REACH_SPREAD). */
export const REACH_SPREAD = 0.02;
/** A district's chance to win at the shown swing ("expected" seats, the gerrymander grade): the same 2-point curve
 *  (user, 2026-12-17). */
export const WIN_PROB_SPREAD = REACH_SPREAD;
export function winProb(demShare: number): number {
  return normCdf((demShare - 0.5) / WIN_PROB_SPREAD);
}
/** Standard normal CDF (Abramowitz-Stegun 7.1.26 erf, |error| < 1.5e-7; same formula as the Rust objective). */
/** A district's win chance at the setting's line (every setting but "Any"): normal curve centered on 50% + margin,
 *  2-point spread (+5..+20: a worse year; In reach: a 10-point better year). */
export function winChance(t: number, margin: number): number {
  return normCdf((t - 0.5 - margin) / (margin < 0 ? REACH_SPREAD : EXPECTED_SPREAD));
}

/** A district's share of the seat score (as metrics.reach_count): 95% its win chance at the setting's line + 5% if
 *  won today (one formula for In reach and +5..+20: user, 2026-12-24; In reach on the wider 2-point curve). */
export function seatValue(t: number, margin: number): number {
  return 0.95 * winChance(t, margin) + (t > 0.5 ? 0.05 : 0);
}

export function normCdf(x: number): number {
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * z);
  const erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return x >= 0 ? 0.5 * (1 + erf) : 0.5 * (1 - erf);
}

/** A won seat's safety, margin / (margin + 10 points) (as metrics.seat_safety): 0 at a tie, 1/2 at a 10-point win. */
export function seatSafety(t: number): number {
  const m = Math.max(t - 0.5, 0);
  return m / (m + 0.05);
}

/** The cushion's weight against the first part's (metrics.CUSHION: 0.4 against 1.6). */
export const CUSHION = 0.25;

/** Every setting but "Any" (as metrics.safety_parts): [safety between a tie and the setting's line, averaged over all districts;
 *  cushion past the higher of the two, averaged over the seats past it]. t: the party's share per district. */
export function safetyParts(t: number[], margin: number): [number, number] {
  const lo = 0.5 + Math.min(margin, 0), hi = 0.5 + Math.max(margin, 0), at = seatSafety(hi - lo + 0.5);
  let between = 0, beyond = 0, past = 0;
  for (const x of t) {
    const q = seatSafety(x - lo + 0.5);
    between += Math.min(q, at);
    if (x > hi) { beyond += Math.max(q - at, 0); past++; }
  }
  return [between / t.length, past ? beyond / past : 0];
}

/** Even population, 1 (all districts equal) to 0 (all at the limit): 1 - average deviation / limit (metrics.py pop_off).
 *  pop: per district (index 1..seats); ideal: one rep's; mem: reps per district (none: one each). */
export function evenness(pop: ArrayLike<number>, ideal: number, tol: number, seats: number, mem?: ArrayLike<number>): number {
  let off = 0;
  for (let d = 1; d <= seats; d++) off += Math.abs(pop[d] / ideal - (mem ? mem[d] : 1));
  return Math.max(0, 1 - off / seats / tol);
}

/** Ranking key of a gerrymander, as in pipeline/core/metrics.py gerry_key: seats won by more than `margin`, then all
 *  seats won (user, 2026-12-28; In reach: one sum instead), then the tie-breaker value (safety of won seats, least-compact and mean Polsby-Popper, water crossings). 2024 result. */
export function gerryKey(ctx: PlanContext, assign: ArrayLike<number>, seats: number, target: "dem" | "rep",
  margin: number, w: TidyWeights = DEFAULT_TIDY, mem?: ArrayLike<number>): GerryKey { // (mem: reps per district; none: one each)
  const r = evaluatePlan(ctx, assign, seats, makeShares0(ctx));
  const thr = 0.5 + margin, ts: number[] = [];
  let wins = 0, winsCount = 0, winsAny = 0, nAny = 0, safe = 0, expected = 0; // safe: summed over won seats
  for (let d = 1; d <= seats; d++) {
    const s = r.share[d], k = mem ? mem[d] : 1;
    for (let j = 1; j <= k; j++) {
    const t = seatShare(target === "dem" ? s : 1 - s, j, k);
    if (t > thr) winsCount++;
    // In reach: the seat score (seatValue); the others: seats won by more than the margin
    wins += margin < 0 ? seatValue(t, margin) : t > thr ? 1 : 0;
    if (margin !== 0) expected += winChance(t, margin);
    // safety: every seat won, by seatSafety
    if (t > 0.5) nAny++;
    if (t > 0.5) safe += seatSafety(t);
    ts.push(t);
    // second level: seats actually won (none for In reach: it would beat a better win-chance count)
    winsAny += t > 0.5 && margin >= 0 ? 1 : 0;
    }
  }
  // every setting but "Any" (user, 2026-12-24): metrics.line_safety
  const [between, cushion] = safetyParts(ts, margin);
  const safety = margin !== 0 ? between + CUSHION * cushion : nAny ? safe / nAny : 0;
  const ppMean = lowQuarterMean(r.pp, seats);
  const crossings = waterCrossings(ctx, assign);
  const cap = Math.max(1, Math.round(w.water_cap * seats), w.water_cap_min);
  // safety averaged over won seats (user, 2026-12-21)
  let value = w.safety * safety + w.pp_mean * capped(ppMean, w) +
    w.water * (1 - Math.min(crossings, cap) / cap);
  const one = mem ? (r.ideal * seats) / Array.from(mem).reduce((a, b) => a + b, 0) : r.ideal;
  const even = evenness(r.pop, one, w.pop_tol ?? 0.01, seats, mem);
  value += (w.pop ?? 0) * even;
  if (margin < 0) wins += value; // In reach, a straight sum: seat score plus the tie-breakers (no levels)
  let maxDev = 0;
  for (let d = 1; d <= seats; d++) maxDev = Math.max(maxDev, Math.abs(r.pop[d] / one - (mem ? mem[d] : 1)));
  return { expected: margin !== 0 ? expected : wins, wins, winsCount, winsAny, value, safety, between, cushion, ppMean, crossings, countySplits: r.countySplits, maxDev, even };
}

let shares0Cache: { ctx: PlanContext; shares: Float64Array } | null = null;
function makeShares0(ctx: PlanContext): Float64Array {
  if (shares0Cache?.ctx === ctx) return shares0Cache.shares;
  const shares = new Float64Array(ctx.n);
  for (let i = 0; i < ctx.n; i++) shares[i] = ctx.tp[i] > 0 ? ctx.dem[i] / ctx.tp[i] : NaN;
  shares0Cache = { ctx, shares };
  return shares;
}
