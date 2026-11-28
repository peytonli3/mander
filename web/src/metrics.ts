// Plan evaluation. Must match pipeline/metrics.py exactly (dev builds check parity against the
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
//   swingSeats   Dem seats averaged over uniform swings of -5..+5 pts in 0.5-pt steps (21 swings),
//                applied per precinct and clamped to [0, 1]; tie-breaker for ordering plans
//   countySplits sum over counties of (number of districts containing part of the county - 1)
//   lean         sum of share_d (tie-breaker when sorting plans)
import type { StateData } from "./data";

export const COMPETITIVE_LO = 0.45;
export const COMPETITIVE_HI = 0.55;
export const SWINGS = Array.from({ length: 21 }, (_, i) => Math.round((-0.05 + 0.005 * i) * 10000) / 10000);

/** Per-state arrays shared by all plan evaluations. Build once with makeContext(). */
export interface PlanContext {
  n: number;
  pop: number[];
  dem: number[];
  rep: number[];
  total: number[]; // all votes cast, including third parties
  tp: Float64Array;
  dem50: Float64Array; // Dem votes after the uniform swing that makes the state 50/50
  demSw: Float64Array[]; // Dem votes per precinct under each swing in SWINGS
  area: number[];
  outer: number[];
  ea: Int32Array;
  eb: Int32Array;
  elen: Float64Array;
  county: Int32Array; // county index per precinct
  nCounties: number;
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
  const demSw = SWINGS.map((sw) => {
    const out = new Float64Array(p.n);
    for (let i = 0; i < p.n; i++) {
      const s = tp[i] > 0 ? p.dem[i] / tp[i] : 0;
      out[i] = Math.min(1, Math.max(0, s + sw)) * tp[i];
    }
    return out;
  });
  const m = d.graph.length;
  const ea = new Int32Array(m), eb = new Int32Array(m), elen = new Float64Array(m);
  d.graph.forEach(([a, b, l], k) => { ea[k] = a; eb[k] = b; elen[k] = l; });
  const counties = [...new Set(p.county)].sort();
  const index = new Map(counties.map((c, i) => [c, i]));
  const county = Int32Array.from(p.county, (c) => index.get(c)!);
  return { n: p.n, pop: p.pop, dem: p.dem, rep: p.rep, total: p.total, tp, dem50, demSw, area: p.area, outer: p.outer_len, ea, eb, elen,
    county, nCounties: counties.length };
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
  eg: number;
  meanMedian: number;
  bias: number;
  competitive: number;
  ppMean: number;
  countySplits: number;
  swingSeats: number;
  lean: number;
}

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
  let demSeats = 0, seats50 = 0, competitive = 0, wastedD = 0, wastedR = 0, allVotes = 0, lean = 0;
  let ppSum = 0;
  const list: number[] = [];
  for (let d = 1; d <= seats; d++) {
    pp[d] = per[d] > 0 ? (4 * Math.PI * area[d]) / (per[d] * per[d]) : 0;
    ppSum += pp[d];
    const V = votes[d], D = dem[d], R = V - D;
    share[d] = V > 0 ? D / V : NaN;
    if (!(V > 0)) continue;
    const s = share[d];
    list.push(s);
    lean += s;
    allVotes += V;
    if (dem50[d] / V > 0.5) seats50++;
    if (s >= COMPETITIVE_LO && s <= COMPETITIVE_HI) competitive++;
    if (s > 0.5) {
      demSeats++;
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
  let swingWins = 0;
  const dsw = new Float64Array(seats + 1);
  for (const row of ctx.demSw) {
    dsw.fill(0);
    for (let i = 0; i < ctx.n; i++) dsw[assign[i]] += row[i];
    for (let d = 1; d <= seats; d++) if (votes[d] > 0 && dsw[d] / votes[d] > 0.5) swingWins++;
  }
  list.sort((a, b) => a - b);
  const m = list.length;
  const median = m % 2 ? list[(m - 1) / 2] : (list[m / 2 - 1] + list[m / 2]) / 2;
  return {
    seats, pop, share, dem, votes, allVotes: allVotesD, pp, ideal: totalPop / seats, demSeats,
    eg: (wastedR - wastedD) / allVotes,
    meanMedian: median - lean / m,
    bias: seats50 / seats - 0.5,
    competitive,
    ppMean: ppSum / seats,
    countySplits,
    swingSeats: swingWins / ctx.demSw.length,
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
