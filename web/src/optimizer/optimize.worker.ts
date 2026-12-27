// In-browser optimizer for drawn plans (one Web Worker per search; the page runs several with different seeds and
// keeps the best, ranked like the site).
//
// 1. Prepare: assign unassigned precincts to a neighboring district and reattach stray pieces to the neighbor they
//    touch most. Districts with no precincts get land first (balance.ts fillEmpty). A drawing outside the population
//    limit is then evened out (balance.ts evenOut), and only if that fails by the staged search below.
// 2. Seats (about 3/4 of the time): ReCom short bursts (merge two neighboring districts, draw a random spanning
//    tree, cut it into two halves; bursts of 10 steps from the best plan so far) with the pipeline's seat score
//    (RustReCom `mander`): seats won by the margin, then total seats won (In reach: win chances), then
//    0.35 x progress toward the next seat + 0.25 x safety of won seats + 0.14 x packing of conceded seats.
//    Population is balanced gradually: the limit tightens in stages (loose, 1/2, 1/4, 2%, the real tolerance); in
//    each stage ReCom splits within that stage's limit and the score penalizes deviation beyond it, so a drawing far
//    from balance is fixed while it improves.
//    Plans below the compactness floor (harmonic mean of the districts' PP) are infeasible.
//    A drawing that starts below the floor first climbs to it (see climb()): steepest-ascent border moves on
//    compactness alone, never losing a seat; if it can't get there, the search stops and says so.
// 3. Tidy (the rest): the site's ranking -- same seats, then the served tie-breaker (safety of won seats against
//    compactness) -- with ReCom at the real tolerance plus single-precinct border moves that straighten borders.

export interface OptInput {
  n: number;
  seats: number;
  start: Int32Array; // CSR adjacency (all graph edges: the state's contiguity rules)
  nbr: Int32Array;
  elen: Float64Array; // shared length per CSR entry (0 = water/synthetic link)
  pop: Float64Array;
  dem: Float64Array;
  rep: Float64Array;
  area: Float64Array;
  outer: Float64Array;
  assign: Int32Array; // 0 = unassigned
  tol: number;
  target: "dem" | "rep";
  margin: number; // two-party share above 50% (0.05 = 10-point margin; -0.05 = In reach)
  ppFloor: number; // 0 = no limit
  tidy: { safety: number; pp_mean: number; pp_cap: number; pp_zero?: number };
  seconds: number; // the ceiling (Light 60 s, Medium 2 min, Heavy 10 min); each phase also stops when it stalls
  seed: number;
  /** (user, 2026-12-22) effort, in place of the 30 s / 2 min / 10 min runs: light = single-precinct border moves, then
   *  equalizing; medium = also ReCom bursts (seats, then the tie-breakers), peninsula swaps and the county cleanup;
   *  heavy = also the pipeline's hull polish (bays, arms, corner counties; hullpolish.ts), which needs `xy` */
  effort?: "light" | "medium" | "heavy";
  /** (2026-12-25) stop once the population is even: no polishing (the Random start) */
  balanceOnly?: boolean;
  xy?: Float64Array; // precinct centroids (x scaled by cos(latitude)): x0, y0, x1, y1, ...
  usable: Uint8Array; // per CSR entry: 1 = a connection districts may rely on (the pipeline's water rules)
  land: Uint8Array; // per CSR entry: 1 = a shared boundary over land (border moves stay on these)
  water: { search: number; tidy: number; cap: number }; // the water term: weights, and the crossings cap
  keepSeats?: boolean; // the drawing's seat count at the margin is a floor for the whole run (the site always sets it)
  /** (2026-12-09) unbiased: no party -- only population balance and compactness (no seat terms, no seat floor) */
  unbiased?: boolean;
  /** (2026-12-09) county index per precinct (0..): county splits (each county's districts - 1, summed) -- a slight
   *  penalty on polish moves that add splits, a cleanup of small county pieces at the end, and equalizing never adds one */
  county?: Int32Array;
  /** (2026-12-25) reps per district (index 1..seats), adding up to the state's; none: one each. `tol` is of one rep's
   *  population, whatever the district's number, and seats go by D'Hondt (shared/members.ts) */
  mem?: Int32Array;
}

export type OptMessage =
  | { type: "progress"; phase: string; steps: number; wins: number; score: number; feasible: boolean; assign?: Int32Array }
  | { type: "done"; assign: Int32Array; steps: number; feasible: boolean; note: string; past?: number /* (balance not reached: what all the districts are past the limit) */; climbFailed?: { reached: number; wins: number } }
  | { type: "error"; message: string };

import { evenOut, fillEmpty, winBack, type Keep, type Units } from "./balance";
import { hullPolish } from "./hullpolish";
import { seatShare } from "../shared/members";

let stopFlag = false;

/** Compactness as the site's tie-breaker counts it (metrics.ts capped): cap (1 - e^(-c/cap)), a straight line below
 *  pp_zero (0% on the site's scale). */
function capped(c: number, t: { pp_cap: number; pp_zero?: number }): number {
  const cap = t.pp_cap, z = t.pp_zero ?? 0;
  return cap > 0 ? cap * (1 - Math.exp(-Math.max(c, z) / cap)) + Math.min(c - z, 0) * Math.exp(-z / cap) : c;
}

self.onmessage = (e: MessageEvent) => {
  if (e.data === "stop") { stopFlag = true; return; }
  stopFlag = false;
  try {
    run(e.data as OptInput);
  } catch (err) {
    (self as unknown as Worker).postMessage({ type: "error", message: String(err) } satisfies OptMessage);
  }
};

function rng(seed: number) {
  let s = seed >>> 0 || 1;
  return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return (s >>> 0) / 4294967296; };
}

/** Standard normal CDF (same formula as metrics.ts and the Rust objective). */
/** A won seat's safety, margin / (margin + 10 points) (as metrics.ts seatSafety). */
function seatSafety(t: number): number {
  const m = Math.max(t - 0.5, 0);
  return m / (m + 0.05);
}

function normCdf(x: number): number {
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * z);
  const erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return x >= 0 ? 0.5 * (1 + erf) : 0.5 * (1 - erf);
}

const CUSHION = 0.25; // metrics.ts CUSHION
const SEAT_W = { progress: 0.35, safety: 0.25, packing: 0.14 }; // pipeline seat_weights
const PACKING_CAP = 0.3;
// the pipeline's seat curves (metrics.py / the Rust objective, 2026-12-05): +5..+20 count each district's win chance at
// the setting's line on a 0.2-point curve (nearly a hard count); In reach keeps the 2-point curve (a better year is
// uncertain) and mixes 90% better-year chances, 7.5% chances today and 2.5% districts won today
const SEAT_SPREAD = 0.002, REACH_SPREAD = 0.02;

function run(I: OptInput) {
  const post = (m: OptMessage) => (self as unknown as Worker).postMessage(m);
  const { n, seats, start, nbr, elen, pop } = I;
  const usable = I.usable, landE = I.land;
  const rand = rng(I.seed);
  // several reps to a district: each of its seats counts like a district of its own, with the share shifted to that seat's
  // line (seatShare); and its population is kept less that of the reps past its first (base), so that every check of a
  // district against one rep's population, give or take the limit, holds as it is
  const mem = I.mem ?? new Int32Array(seats + 1).fill(1, 1), reps = mem.reduce((x, y) => x + y, 0);
  const a = Int32Array.from(I.assign);
  // "Never lose a seat" (2026-12-08): the drawing's districts past the margin line, as given (before the preparation)
  let seatFloor = -1;
  if (I.keepSeats) {
    const dd = new Float64Array(I.seats + 1), rr = new Float64Array(I.seats + 1);
    for (let i = 0; i < I.n; i++) if (a[i] > 0) { dd[a[i]] += I.dem[i]; rr[a[i]] += I.rep[i]; }
    seatFloor = 0;
    for (let d = 1; d <= I.seats; d++) {
      const sh = dd[d] + rr[d] > 0 ? dd[d] / (dd[d] + rr[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) if (seatShare(I.target === "dem" ? sh : 1 - sh, j, mem[d]) > 0.5 + I.margin) seatFloor++;
    }
  }
  const totalPop = pop.reduce((x, y) => x + y, 0);
  const ideal = totalPop / reps; // (one rep's)
  const base = Float64Array.from(mem, (m) => (m > 1 ? -(m - 1) * ideal : 0));
  const thr = 0.5 + I.margin;
  const tAt = performance.now();
  const deadline = tAt + I.seconds * 1000;

  // ---------------------------------------------------------------- prepare
  const dPop = new Float64Array(seats + 1);
  const recount = () => { dPop.set(base); for (let i = 0; i < n; i++) dPop[a[i]] += pop[i]; };
  const units: Units = { n, start, nbr, elen, usable, land: landE, pop, county: I.county, xy: I.xy, mem };
  const filled = fillEmpty(units, a, seats, rand); // (districts not drawn yet)
  // unassigned -> the neighboring district with the least population (breadth-first from assigned land)
  let pending = true;
  while (pending) {
    pending = false;
    let progressed = false;
    recount();
    for (let i = 0; i < n; i++) {
      if (a[i]) continue;
      let best = 0;
      for (let k = start[i]; k < start[i + 1]; k++) {
        const d = a[nbr[k]];
        if (d && (!best || dPop[d] < dPop[best])) best = d;
      }
      if (best) { a[i] = best; dPop[best] += pop[i]; progressed = true; } else pending = true;
    }
    if (pending && !progressed) break;
  }
  for (let d = 1; d <= seats; d++) {
    if (!a.some((x) => x === d)) throw new Error(`district ${d} is empty and there is nothing left to split for it`);
  }
  // stray pieces: keep each district's largest piece; reattach the others to the neighbor they touch most
  const comp = new Int32Array(n);
  const pieces = () => {
    comp.fill(-1);
    const list: { d: number; nodes: number[] }[] = [];
    for (let r = 0; r < n; r++) {
      if (comp[r] >= 0) continue;
      const id = list.length, nodes = [r];
      comp[r] = id;
      for (let q = 0; q < nodes.length; q++) {
        const u = nodes[q];
        for (let k = start[u]; k < start[u + 1]; k++) {
          const v = nbr[k];
          if (usable[k] && comp[v] < 0 && a[v] === a[r]) { comp[v] = id; nodes.push(v); }
        }
      }
      list.push({ d: a[r], nodes });
    }
    return list;
  };
  let fixedPieces = 0;
  for (let round = 0; round < 50; round++) {
    const list = pieces();
    const main = new Map<number, number>();
    list.forEach((c, id) => { const m = main.get(c.d); if (m === undefined || list[m].nodes.length < c.nodes.length) main.set(c.d, id); });
    const strays = list.filter((c, id) => main.get(c.d) !== id);
    if (!strays.length) break;
    for (const c of strays) {
      const touch = new Map<number, number>();
      for (const u of c.nodes) for (let k = start[u]; k < start[u + 1]; k++) {
        const d = a[nbr[k]];
        if (d !== c.d) touch.set(d, (touch.get(d) ?? 0) + 1 + elen[k]);
      }
      let to = 0, bestT = -1;
      for (const [d, t] of touch) if (t > bestT) { bestT = t; to = d; }
      if (to) { for (const u of c.nodes) a[u] = to; fixedPieces++; }
    }
  }
  recount();
  let dev0 = 0;
  for (let d = 1; d <= seats; d++) dev0 = Math.max(dev0, Math.abs(dPop[d] / ideal - 1));
  post({ type: "progress", phase: "prepared", steps: 0, wins: 0, score: 0, feasible: dev0 <= I.tol, assign: Int32Array.from(a) });

  // ---------------------------------------------------------------- tallies
  const D = new Float64Array(seats + 1), R = new Float64Array(seats + 1);
  const A = new Float64Array(seats + 1), P = new Float64Array(seats + 1);
  // water crossings (detached pieces): per district, its land pieces - 1 (joined only over land boundaries)
  const cross = new Int32Array(seats + 1);
  const seenC = new Int32Array(n).fill(-1);
  let stampC = 0;
  const crossOf = (asg: Int32Array, d: number, members: Iterable<number>) => {
    stampC++;
    let pcs = 0;
    for (const s0 of members) {
      if (asg[s0] !== d || seenC[s0] === stampC) continue;
      pcs++;
      seenC[s0] = stampC;
      const st = [s0];
      while (st.length) {
        const x = st.pop()!;
        for (let k = start[x]; k < start[x + 1]; k++) {
          const y = nbr[k];
          if (landE[k] && asg[y] === d && seenC[y] !== stampC) { seenC[y] = stampC; st.push(y); }
        }
      }
    }
    return Math.max(0, pcs - 1);
  };
  // county splits: precincts of county c in district d (cnt[c * (seats + 1) + d]), districts per county, the total
  const cty = I.county ?? new Int32Array(n);
  const nCty = cty.reduce((m, c) => Math.max(m, c + 1), 1);
  const cnt = new Int32Array(nCty * (seats + 1)), dIn = new Int32Array(nCty);
  let splits = 0;
  const ctyAdd = (i: number, d: number, by: number) => {
    const c = cty[i], j = c * (seats + 1) + d;
    if (by > 0 && cnt[j]++ === 0 && ++dIn[c] > 1) splits++;
    if (by < 0 && --cnt[j] === 0 && dIn[c]-- > 1) splits--;
  };
  const tally = (asg: Int32Array) => {
    D.fill(0); R.fill(0); A.fill(0); P.fill(0); dPop.set(base);
    cnt.fill(0); dIn.fill(0); splits = 0;
    for (let i = 0; i < n; i++) ctyAdd(i, asg[i], 1);
    const members: number[][] = Array.from({ length: seats + 1 }, () => []);
    for (let i = 0; i < n; i++) {
      const d = asg[i];
      members[d].push(i);
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (asg[nbr[k]] !== d) P[d] += elen[k];
    }
    for (let d = 1; d <= seats; d++) cross[d] = crossOf(asg, d, members[d]);
  };
  /** Re-tally districts da and db from their nodes (after a ReCom step). */
  const tally2 = (asg: Int32Array, da: number, db: number, nodes: number[]) => {
    for (const d of [da, db]) {
      D[d] = 0; R[d] = 0; A[d] = 0; P[d] = 0; dPop[d] = base[d];
      for (let c = 0; c < nCty; c++) {
        const j = c * (seats + 1) + d;
        if (cnt[j] > 0) { cnt[j] = 0; if (dIn[c]-- > 1) splits--; }
      }
    }
    for (const i of nodes) ctyAdd(i, asg[i], 1);
    for (const i of nodes) {
      const d = asg[i];
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (asg[nbr[k]] !== d) P[d] += elen[k];
    }
    cross[da] = crossOf(asg, da, nodes); cross[db] = crossOf(asg, db, nodes);
  };

  // ---------------------------------------------------------------- score
  const ppD = new Float64Array(seats);
  let popTarget = I.tol; // the score's population target (tightens in stages)
  let tidyMode = false;
  // the polish phase's county-split baseline (-1 = none yet): each split above it costs as much as 0.005 compactness
  // (harmonic-mean Polsby-Popper, the site's measure) in the tie-breaker (user, 2026-12-09)
  let splitBase = -1;
  const SPLIT_PEN = 0.005;
  // the balance-first phase (2026-12-07): the score is population excess only, keeping the starting seat count balWins
  let balanceFocus = false, balWins = 0;
  /** Districts won by the margin in the current tallies. */
  const winsOf = () => {
    let w = 0;
    for (let d = 1; d <= seats; d++) {
      const sh = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) if (seatShare(I.target === "dem" ? sh : 1 - sh, j, mem[d]) > thr) w++;
    }
    return w;
  };
  // seat-first (default): an unbalanced or not-compact-enough plan ranks below a feasible one with the same seats but
  // above any plan with fewer seats, so balancing never gives a seat away; off only for the last-resort fallback
  let seatFirst = true;
  // every setting but "Any": safety as metrics.ts safetyParts (user, 2026-12-24)
  const sLo = 0.5 + Math.min(I.margin, 0), sHi = 0.5 + Math.max(I.margin, 0), sAt = seatSafety(sHi - sLo + 0.5);
  /** [score, wins by the margin, feasible at the real tolerance] for the tallied plan. */
  const score = (): [number, number, boolean] => {
    // compactness: harmonic mean of the districts' PP (as metrics.ts lowQuarterMean)
    for (let d = 1; d <= seats; d++) {
      const v = P[d] > 0 ? 4 * Math.PI * A[d] / (P[d] * P[d]) : 0;
      ppD[d - 1] = v;
    }
    let inv = 0;
    for (let d = 0; d < seats; d++) inv += 1 / Math.max(ppD[d], 1e-12);
    const lowQ = seats / inv;
    let excess = 0, real = true;
    for (let d = 1; d <= seats; d++) {
      const dev = Math.abs(dPop[d] / ideal - 1);
      excess += Math.max(0, dev - popTarget);
      if (dev > I.tol + 1e-12) real = false;
    }
    const ppShort = I.ppFloor > 0 && lowQ < I.ppFloor ? (I.ppFloor - lowQ) / I.ppFloor : 0;
    if (balanceFocus) {
      // balance first: excess population over the real limit only; a plan below the starting seat count ranks under any
      // plan that keeps it. "Feasible" here means within the real limit (the compactness level comes after)
      let exReal = 0;
      for (let d = 1; d <= seats; d++) exReal += Math.max(0, Math.abs(dPop[d] / ideal - 1) - I.tol);
      const w = winsOf();
      return [w >= balWins ? -exReal : -1000 - exReal + w, w, w >= balWins && real];
    }
    if (ppShort > 0 && !seatFirst) return [-2000 - 100 * (I.ppFloor - lowQ) - 100 * excess, 0, false];
    let beyond = 0, past = 0;
    let wins = 0, won = 0, safe = 0, bestLoser = 0, packing = 0, lost = 0, any = 0, good = 0;
    for (let d = 1; d <= seats; d++) {
      const s = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) {
      const t = seatShare(I.target === "dem" ? s : 1 - s, j, mem[d]);
      if (t > 0.5) won++;
      if (I.margin === 0) { if (t > 0.5) safe += seatSafety(t); }
      else { const q = seatSafety(t - sLo + 0.5); safe += Math.min(q, sAt); if (t > sHi) { beyond += Math.max(q - sAt, 0); past++; } }
      if (t > thr) wins++;
      else { lost++; bestLoser = Math.max(bestLoser, t); packing += Math.min(1, Math.max(0, ((1 - t) - 0.5) / PACKING_CAP)); }
      if (I.margin < 0) { any += normCdf((t - 0.5) / REACH_SPREAD); good += normCdf((t - thr) / REACH_SPREAD); }
      else if (I.margin > 0) good += normCdf((t - thr) / SEAT_SPREAD);
      }
    }
    if (I.margin >= 0) any = won;
    // "Never lose a seat": below the drawing's seat count, under every plan that keeps it (and never a result)
    if (wins < seatFloor) return [-3000 + wins - excess, wins, false];
    // seat score (every setting but "Any"), as the pipeline: 0.95 x win chances at the setting's line + 0.05 x districts won today
    const reach = 0.95 * good + 0.05 * won;
    const lv1 = I.unbiased ? 0 : I.margin !== 0 ? reach : wins;
    const safety = I.margin !== 0 ? safe / reps + (past ? CUSHION * beyond / past : 0) : won ? safe / won : 0;
    const rest0 = (tidyMode
      ? I.tidy.safety * safety + I.tidy.pp_mean * capped(lowQ, I.tidy)
      : SEAT_W.progress * (bestLoser / thr) + (I.margin !== 0 ? 0 : SEAT_W.safety * safety) + SEAT_W.packing * (lost ? packing / lost : 1))
      ;
    // fewer detached pieces (the pipeline's water term): weight x (1 - min(crossings, cap) / cap)
    let nc = 0;
    for (let d = 1; d <= seats; d++) nc += cross[d];
    const waterT = (tidyMode ? I.water.tidy : I.water.search) * (1 - Math.min(nc, I.water.cap) / I.water.cap);
    // new county splits in the polish phase: 0.005 compactness each, at the compactness term's slope here
    const splitT = tidyMode && splitBase >= 0 && splits > splitBase
      ? SPLIT_PEN * (splits - splitBase) * I.tidy.pp_mean * (I.tidy.pp_cap > 0 ? Math.exp(-Math.max(lowQ, I.tidy.pp_zero ?? 0) / I.tidy.pp_cap) : 1) : 0;
    const rest = rest0 + waterT - splitT;
    const tie = 0.5 + 0.5 * rest / (1 + Math.abs(rest)); // squeezed into (0, 1) without saturating, as in the pipeline
    const base0 = I.margin !== 0 ? lv1 + rest : lv1 + tie; // outside "Any": a straight sum, no levels
    if (seatFirst) {
      // seats first; at the same seats, feasible (tie-breaker in the upper half) beats infeasible (closeness to
      // balance and to the compactness level in the lower half)
      const bad = excess > 0 || ppShort > 0;
      const frac = bad ? 0.5 / (1 + 50 * excess + 10 * ppShort) : 0.5 + 0.5 * tie;
      if (I.margin !== 0) return [bad ? lv1 + rest - 1 + 0.5 / (1 + 50 * excess + 10 * ppShort) : lv1 + rest, wins, !bad && real];
      return [lv1 + frac, wins, !bad && real];
    }
    if (excess > 0) return [-1000 - 100 * excess + 0.5 * Math.min(1, Math.max(0, base0) / (reps + 1)), wins, false];
    return [base0, wins, real];
  };

  // ---------------------------------------------------------------- ReCom
  const cur = Int32Array.from(a);
  const parent = new Int32Array(n), order = new Int32Array(n), sub = new Float64Array(n);
  const uf = new Int32Array(n);
  const find = (x: number): number => { while (uf[x] !== x) { uf[x] = uf[uf[x]]; x = uf[x]; } return x; };
  let lastPair: [number, number, number[]] = [0, 0, []];
  let lo = 0, hi = Infinity; // ReCom cut bounds (district population)
  const recom = (pair?: [number, number]): boolean => {
    let da = 0, db = 0;
    if (pair) {
      [da, db] = pair;
    } else {
      let u = 0, v = 0;
      for (let tries = 0; ; tries++) {
        u = Math.floor(rand() * n);
        const deg = start[u + 1] - start[u];
        if (!deg) continue;
        v = nbr[start[u] + Math.floor(rand() * deg)];
        if (cur[u] !== cur[v]) break;
        if (tries > 100000) return false;
      }
      da = cur[u]; db = cur[v];
    }
    const nodes: number[] = [];
    for (let i = 0; i < n; i++) if (cur[i] === da || cur[i] === db) nodes.push(i);
    const edges: [number, number, number][] = [];
    for (const x of nodes) {
      uf[x] = x;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (usable[k] && y > x && (cur[y] === da || cur[y] === db)) edges.push([rand(), x, y]);
      }
    }
    edges.sort((p, r) => p[0] - r[0]);
    const adjT = new Map<number, number[]>();
    let used = 0;
    for (const [, x, y] of edges) {
      const rx = find(x), ry = find(y);
      if (rx === ry) continue;
      uf[rx] = ry;
      (adjT.get(x) ?? adjT.set(x, []).get(x)!).push(y);
      (adjT.get(y) ?? adjT.set(y, []).get(y)!).push(x);
      if (++used === nodes.length - 1) break;
    }
    if (used !== nodes.length - 1) return false;
    const root = nodes[0];
    let m = 0;
    order[m++] = root; parent[root] = -1;
    for (let r = 0; r < m; r++) {
      const x = order[r];
      for (const y of adjT.get(x) ?? []) if (y !== parent[x]) { parent[y] = x; order[m++] = y; }
    }
    for (let r = m - 1; r >= 0; r--) { const x = order[r]; sub[x] = pop[x]; for (const y of adjT.get(x) ?? []) if (y !== parent[x]) sub[x] += sub[y]; }
    const tot = sub[root];
    // cuts within the bounds; if none (a pair far from balance), the cut closest to an even split
    // (districts of unequal reps: the cut-off part may be either one)
    const cuts: number[] = [], bA = base[da], bB = base[db], same = mem[da] === mem[db], wA = mem[da] / (mem[da] + mem[db]);
    let near = -1, nearGap = Infinity;
    for (let r = 1; r < m; r++) {
      const x = order[r];
      const y = sub[x], z = tot - y;
      if (y + bA >= lo && y + bA <= hi && z + bB >= lo && z + bB <= hi) cuts.push(x);
      const gap = Math.abs(y - tot * wA);
      if (gap < nearGap) { nearGap = gap; near = x; }
      if (same) continue;
      if (y + bB >= lo && y + bB <= hi && z + bA >= lo && z + bA <= hi) cuts.push(-x);
      const gap2 = Math.abs(z - tot * wA);
      if (gap2 < nearGap) { nearGap = gap2; near = -x - n; }
    }
    let c = cuts.length ? cuts[Math.floor(rand() * cuts.length)] : near;
    if (near === -1 || (!cuts.length && hi - lo < 4 * ideal * I.tol)) return false; // tight phase: only balanced cuts
    lastPair = [da, db, nodes];
    const old = nodes.map((x) => cur[x]);
    const flip = c < 0, inC = flip ? db : da, outC = flip ? da : db;
    if (flip) c = c < -n ? -c - n : -c;
    for (const x of nodes) cur[x] = outC;
    const stack = [c];
    cur[c] = inC;
    while (stack.length) {
      const x = stack.pop()!;
      for (const y of adjT.get(x) ?? []) if (y !== parent[x]) { cur[y] = inC; stack.push(y); }
    }
    // keep the district numbers that match the old districts best (by residents), so a re-split never renumbers the
    // drawing's districts (2026-12-09)
    let keep = 0, swap = 0;
    nodes.forEach((x, j) => { if (cur[x] === old[j]) keep += pop[x]; else swap += pop[x]; });
    if (same && swap > keep) for (const x of nodes) cur[x] = cur[x] === da ? db : da;
    return true;
  };

  /** The pipeline's targeted pair (steps 1, 6 and 10 of a burst): the farthest-apart pair of neighboring districts
   *  held by different parties whose combined votes clear the line -- else held by the same party -- one of the 3
   *  farthest-apart at random; null if none. Reads the tallies (D, R) of `cur`. */
  const targetPair = (): [number, number] | null => {
    const good = (d: number) => (I.target === "dem" ? D[d] : R[d]);
    const tot = (d: number) => D[d] + R[d];
    const tsh = (d: number) => (tot(d) > 0 ? good(d) / tot(d) : 0.5);
    const adjD = new Set<number>();
    for (let u = 0; u < n; u++) for (let k = start[u]; k < start[u + 1]; k++) {
      const x = cur[u], y = cur[nbr[k]];
      if (usable[k] && x < y) adjD.add(x * (seats + 1) + y);
    }
    const clears = (x: number, y: number) => tot(x) + tot(y) > 0 && (good(x) + good(y)) / (tot(x) + tot(y)) > thr;
    const pick = (same: boolean) => {
      const out: [number, number, number][] = [];
      for (const c of adjD) {
        const x = Math.floor(c / (seats + 1)), y = c % (seats + 1);
        const sx = tsh(x) > 0.5, sy = tsh(y) > 0.5;
        if ((sx === sy) === same && clears(x, y)) out.push([Math.abs(tsh(x) - tsh(y)), x, y]);
      }
      return out.sort((p, q) => q[0] - p[0]).slice(0, 3);
    };
    let top = pick(false);
    if (!top.length) top = pick(true);
    if (!top.length) return null;
    const c = top[Math.floor(rand() * top.length)];
    return [c[1], c[2]];
  };

  // ---------------------------------------------------------------- single-precinct border moves (tidy)
  /** District d stays in one piece without u: its neighbors of u over `mask` edges still reach each other over them. */
  const joinedWithout = (asg: Int32Array, d: number, u: number, mask: Uint8Array): boolean => {
    const targets: number[] = [];
    for (let k = start[u]; k < start[u + 1]; k++) if (mask[k] && asg[nbr[k]] === d && nbr[k] !== u) targets.push(nbr[k]);
    if (targets.length <= 1) return targets.length === 1;
    const seen = new Set<number>([targets[0], u]);
    const stack = [targets[0]];
    const want = new Set(targets.slice(1));
    let need = want.size;
    while (stack.length && need) {
      const x = stack.pop()!;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (mask[k] && asg[y] === d && !seen.has(y)) { seen.add(y); if (want.has(y)) need--; stack.push(y); }
      }
    }
    return need === 0;
  };
  /** Removing u keeps district d connected over every allowed link (water links too: a piece hanging off u by a
   *  bridge or ferry must not be cut off) and adds no land piece (its land neighbors still meet over land). */
  const connectedWithout = (asg: Int32Array, d: number, u: number): boolean =>
    joinedWithout(asg, d, u, usable) && joinedWithout(asg, d, u, landE);
  /** Move precinct u from its district to `to` in the tallies (D, R, A, P, dPop) and in asg. */
  const applyMove = (asg: Int32Array, u: number, to: number) => {
    const from = asg[u];
    for (let k = start[u]; k < start[u + 1]; k++) {
      const dv = asg[nbr[k]], l = elen[k];
      if (dv === from) P[from] += l; else P[from] -= l;
      if (dv === to) P[to] -= l; else P[to] += l;
    }
    P[from] -= I.outer[u]; P[to] += I.outer[u];
    D[from] -= I.dem[u]; D[to] += I.dem[u]; R[from] -= I.rep[u]; R[to] += I.rep[u];
    A[from] -= I.area[u]; A[to] += I.area[u]; dPop[from] -= pop[u]; dPop[to] += pop[u];
    ctyAdd(u, from, -1); ctyAdd(u, to, 1);
    asg[u] = to;
  };
  /** Hill-climb with border moves from `asg` (tallied); returns the improved score. */
  const flips = (asg: Int32Array, sc: number, tries: number): number => {
    for (let t = 0; t < tries; t++) {
      const u = Math.floor(rand() * n);
      const from = asg[u];
      const deg = start[u + 1] - start[u];
      if (!deg) continue;
      const kk = start[u] + Math.floor(rand() * deg);
      if (!landE[kk]) continue; // (border moves over land only: no new detached piece)
      const to = asg[nbr[kk]];
      if (to === from) continue;
      const pf = dPop[from] - pop[u], pt = dPop[to] + pop[u];
      if (Math.abs(pf / ideal - 1) > I.tol || Math.abs(pt / ideal - 1) > I.tol) continue;
      applyMove(asg, u, to);
      const [s] = score();
      if (s >= sc && connectedWithout(asg, from, u)) { sc = s; continue; }
      applyMove(asg, u, from); // undo
    }
    return sc;
  };

  // ---------------------------------------------------------------- search
  const notes: string[] = [];
  let steps = 0, lastPost = 0;
  if (filled) notes.push(`${filled} empty district${filled > 1 ? "s" : ""} filled in`);
  let best = Int32Array.from(a);
  tally(best);
  let [bestScore, bestWins, bestOk] = score();
  const report = (phase: string) => {
    const now = performance.now();
    if (now - lastPost < 500) return;
    lastPost = now;
    post({ type: "progress", phase, steps, wins: bestWins, score: bestScore, feasible: bestOk, assign: Int32Array.from(best) });
  };
  const rescoreBest = () => { tally(best); [bestScore, bestWins, bestOk] = score(); };
  /** The pair for a re-split while any district is outside the real population limit (every phase since 2026-12-09;
   *  the balance-first phase first): such a district and a neighbor of it (a random border precinct of an off district
   *  and the district across that border), so districts in balance that don't border one stay as drawn; null if every
   *  district is within the limit (then the pair is random). */
  const offPair = (): [number, number] | null => {
    const off: number[] = [];
    for (let d = 1; d <= seats; d++) if (Math.abs(dPop[d] / ideal - 1) > I.tol) off.push(d);
    if (!off.length) return null;
    for (let tries = 0; tries < 200000; tries++) {
      const u = Math.floor(rand() * n);
      if (!off.includes(cur[u])) continue;
      const deg = start[u + 1] - start[u];
      if (!deg) continue;
      const k = start[u] + Math.floor(rand() * deg);
      if (usable[k] && cur[nbr[k]] !== cur[u]) return [cur[u], cur[nbr[k]]];
    }
    return null;
  };
  /** ReCom short bursts until `until`, or (seatStall > 0) once no new seat has come for `seatStall` ms. */
  const bursts = (until: number, phase: string, seatStall = 0) => {
    let lastGain = performance.now(), atWins = bestWins;
    while (performance.now() < until && !stopFlag && !(balanceFocus && bestOk)) {
      if (bestWins > atWins) { atWins = bestWins; lastGain = performance.now(); }
      if (seatStall > 0 && performance.now() - lastGain > seatStall) break;
      cur.set(best);
      tally(cur);
      for (let b = 0; b < 10; b++) {
        // (balance-first phase: every step from the best plan, so only re-splits that improve the balance are kept --
        // a burst's in-between steps would otherwise ride along into the saved plan and redraw much more)
        if (balanceFocus && b > 0) { cur.set(best); tally(cur); }
        // while a district is outside the population limit (any phase): the pair is it and a neighbor, every step;
        // otherwise the 1st, 6th and 10th step: the targeted seat pair (up to 10 tree draws), else a random pair
        const op = offPair();
        let okStep = false;
        if (!op && !balanceFocus && (b === 0 || b === 5 || b === 9)) {
          const pr = targetPair();
          for (let tr = 0; pr && tr < 10 && !okStep; tr++) okStep = recom(pr);
        }
        if (!okStep && !recom(op ?? undefined)) continue;
        steps++;
        tally2(cur, lastPair[0], lastPair[1], lastPair[2]);
        const [s, w, ok] = score();
        if (s > bestScore) { bestScore = s; bestWins = w; bestOk = ok; best = Int32Array.from(cur); }
      }
      report(phase);
    }
  };
  // off balance: population first, keeping every seat (user, 2026-12-07), for up to half the run; then everything
  // else at the real limit. If it can't be balanced without losing a seat in that time: stop, with the drawing as
  // balanced as it got.
  let balancedFirst = false;
  if (dev0 > I.tol) {
    // the usual staged ReCom search (population limit loose, then tightening), scored on population alone -- excess
    // over the real limit, never below the seat count kept, no safety or other tie-breakers -- until a balanced plan
    // proves it can be done. Time (user, 2026-12-09): half the run for 30 s and 2 min runs, 3 minutes for 10 min runs;
    // its first two thirds keep every seat, the last third may give up one (protecting a party); then an error.
    balanceFocus = true;
    tally(best);
    const keepWins = I.unbiased ? 0 : Math.max(winsOf(), seatFloor); // (Unbiased: no seats kept)
    const allot = I.seconds > 120 ? 180_000 : 0.5 * (deadline - tAt); // (Light 30 s, Medium 1 min, Heavy 3 min)
    const runStages = (until: number) => {
      tally(best);
      let devNow = 0;
      for (let d = 1; d <= seats; d++) devNow = Math.max(devNow, Math.abs(dPop[d] / ideal - 1));
      const bLoose = devNow * 1.05, bTargets = [bLoose, bLoose / 2, bLoose / 4, 0.02].filter((t) => t > I.tol).concat([I.tol]);
      const b0 = performance.now();
      for (let i = 0; i < bTargets.length && !bestOk && !stopFlag; i++) {
        popTarget = bTargets[i];
        lo = ideal * (1 - popTarget); hi = ideal * (1 + popTarget);
        bursts(b0 + ((i + 1) / bTargets.length) * (until - b0), "balance");
      }
    };
    // first the direct way (balance.ts, 2026-12-25): seconds even for a drawing far from balance. Up to a third of the
    // time for tries that keep every seat; what it can't do is left to the staged search
    // (a precinct with more people than a district may have: no map is within the limit -- a few seconds, as close as it gets)
    const most = mem.reduce((x, y) => Math.max(x, y), 0), hopeless = pop.some((x) => x > ideal * (most + I.tol));
    const direct = (wins: number, until: number) => {
      if (hopeless) until = Math.min(until, performance.now() + 5000);
      const keep: Keep | null = wins > 0 && !I.unbiased ? { own: I.target === "dem" ? I.dem : I.rep, other: I.target === "dem" ? I.rep : I.dem, thr, wins } : null;
      let top: { assign: Int32Array; dev: number } | null = null;
      const from = Int32Array.from(best);
      for (let t = 0; t < 40 && performance.now() < until && !stopFlag && !bestOk; t++) {
        // (keeping seats: a try that refuses every loss, then ones that even out first and win back what they lost)
        const strict = t === 0 || hopeless; // (no map within the limit: only tries that keep the seats as they go give one to keep)
        let o = evenOut(units, from, seats, I.tol, rand, keep && strict && !hopeless ? performance.now() + (until - performance.now()) / 6 : until, keep, strict, () => stopFlag, (asg) => {
          if (performance.now() - lastPost < 300) return;
          lastPost = performance.now();
          post({ type: "progress", phase: "balance", steps, wins, score: bestScore, feasible: false, assign: Int32Array.from(asg) });
        });
        steps++;
        if (keep && !strict) {
          const back = o.ok ? winBack(units, o.assign, seats, I.tol, rand, Math.min(until, performance.now() + Math.max(2500, (until - performance.now()) / 3)), keep, () => stopFlag) : null;
          if (!back) continue;
          o = { ...o, assign: back };
        }
        if (!top || o.dev < top.dev) top = o;
        if (o.ok) { best = Int32Array.from(o.assign); rescoreBest(); break; }
      }
      // (closer than it was, but not there: the staged search goes on from it)
      if (!bestOk && top) { best = Int32Array.from(top.assign); rescoreBest(); }
    };
    balWins = keepWins;
    rescoreBest();
    direct(keepWins, tAt + allot / 3);
    if (!bestOk && !hopeless) runStages(I.unbiased ? tAt + allot : tAt + (2 / 3) * allot);
    let lostOne = false;
    if (!bestOk && !I.unbiased && keepWins > 0 && !stopFlag) {
      // could not balance keeping every seat: the last third may give up one
      balWins = keepWins - 1;
      seatFloor = Math.min(seatFloor, keepWins - 1); // (the rest of the run keeps the one fewer)
      rescoreBest();
      direct(balWins, tAt + 0.8 * allot);
      if (!bestOk && !hopeless) runStages(tAt + allot);
      lostOne = bestOk;
    }
    const okBal = bestOk;
    balanceFocus = false;
    popTarget = I.tol; lo = ideal * (1 - I.tol); hi = ideal * (1 + I.tol);
    rescoreBest();
    if (!okBal) {
      // (the closest it got, never back to the drawing as it was; user, 2026-12-26)
      post({ type: "done", assign: Int32Array.from(best), steps, feasible: false, note: "closest:", past: Array.from({ length: seats }, (_, d) => Math.max(0, Math.abs(dPop[d + 1] / ideal - 1) - I.tol)).reduce((x, y) => x + y, 0) });
      return;
    }
    balancedFirst = true;
    notes.push(`population balanced first from ${(dev0 * 100).toFixed(1)}% off` +
      (I.unbiased || filled === seats ? "" : lostOne ? `, giving up one seat (${keepWins} -> ${keepWins - 1}): it could not be done keeping every seat` : ", keeping every seat"));
  }
  if (I.balanceOnly) {
    if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
    post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });
    return;
  }
  // below the compactness floor: climb to it first, keeping every seat
  if (I.ppFloor > 0) {
    const c = climb();
    if (!c.ok) {
      post({ type: "done", assign: Int32Array.from(cur), steps, feasible: false, note: "", climbFailed: { reached: c.reached, wins: c.wins } });
      return;
    }
    best = Int32Array.from(cur);
    rescoreBest();
  }
  // seats, with the population target tightening in stages (loose enough for the drawing as it is)
  // stages from just loose enough for the drawing as drawn (a balanced drawing searches at the real limit throughout:
  // wandering off balance and coming back costs seats in a short run)
  const loose = dev0 > I.tol && !balancedFirst ? dev0 * 1.05 : I.tol; // (balanced first: the real limit throughout)
  const targets = [loose, loose / 2, loose / 4, 0.02].filter((t) => t > I.tol).concat([I.tol]);
  // effort (user, 2026-12-22): the share of the ceiling each phase may use, and when a phase has stalled -- the seat
  // search: no new seat for SEAT_STALL; the polish: its last RECENT added under 2% of what it has gained so far
  const effort = I.effort ?? "medium", light = effort === "light", heavy = effort === "heavy" && !!I.xy;
  const span = deadline - tAt, SEAT_STALL = heavy ? 30_000 : 10_000, RECENT = heavy ? 15_000 : 5_000;
  const [fSeats, fTidy, fPen] = heavy ? [0.4, 0.55, 0.65] : light ? [0, 0.85, 0.97] : [0.6, 0.85, 0.97];
  const seatEnd = tAt + fSeats * span;
  const t1 = performance.now();
  // (no seat search for Light or Unbiased: straight to the tidy phase)
  if (!light && !I.unbiased) targets.forEach((t, i) => {
    // ReCom splits within the stage's limit (a pair too far off for any such split is cut as evenly as possible); the
    // real limit's stage ends once no new seat has come for SEAT_STALL, the looser ones at their share of the time
    popTarget = t;
    lo = ideal * (1 - t); hi = ideal * (1 + t);
    rescoreBest();
    bursts(t1 + ((i + 1) / targets.length) * (seatEnd - t1), "seats", t === I.tol ? SEAT_STALL : 0);
  });
  // tidy: the site's ranking, ReCom at the real tolerance plus border moves
  tidyMode = true;
  popTarget = I.tol;
  lo = ideal * (1 - I.tol); hi = ideal * (1 + I.tol);
  if (I.county) { tally(best); splitBase = splits; }
  rescoreBest();
  if (!bestOk && seatFloor >= 0) {
    // "Never lose a seat": no fallback that may cost one -- stop with the best plan as it is
    post({ type: "done", assign: Int32Array.from(best), steps, feasible: false,
      note: bestWins < seatFloor
        ? `keep: the search could not get back to the drawing's ${seatFloor} seats (best: ${bestWins})`
        : `keep: population could not be balanced without losing a seat in the time given` });
    return;
  }
  if (!bestOk) {
    // the seat search did not balance population in time: single-precinct moves toward balance (they ignore seats,
    // so this is the one step that can cost one), then the tidy phase
    const winsBefore = bestWins;
    seatFirst = false;
    balance(best);
    seatFirst = true;
    rescoreBest();
    if (bestWins < winsBefore) notes.push(`population could not be balanced without losing a seat (${winsBefore} -> ${bestWins})`);
  }
  // tidy: ReCom bursts (not Light, unless empty districts were filled in: border moves only, so the districts keep their shape) and random border moves until
  // the last RECENT added under 2% of the polish's gain so far
  // the map the polish starts from (user, 2026-12-22): equalizing may give back at most what the polish gained, and the
  // result never ranks below it
  const tidyStart = bestOk ? bestScore : -Infinity, tidyStartMap = Int32Array.from(best);
  const polishAt = tAt + fTidy * span;
  const tPol = performance.now(), base0 = bestScore, hist: [number, number][] = [[tPol, bestScore]];
  while (performance.now() < polishAt && !stopFlag) {
    if (!light || filled) bursts(Math.min(polishAt, performance.now() + 300), "tidy");
    cur.set(best);
    tally(cur);
    const s = flips(cur, bestScore, 4 * n);
    if (s >= bestScore) { best = Int32Array.from(cur); rescoreBest(); }
    report("tidy");
    const now = performance.now();
    hist.push([now, bestScore]);
    if (now - tPol >= RECENT) {
      let k = hist.length - 1;
      while (k > 0 && hist[k - 1][0] >= now - RECENT) k--;
      const back = hist[Math.max(0, k - 1)][1]; // (the score RECENT ago)
      if (bestScore - back <= 0.02 * (bestScore - base0)) break;
    }
  }
  if (!stopFlag) {
    peninsulas(tAt + fPen * span);
    if (I.county) countyCleanup();
  }
  if (!stopFlag && heavy) {
    // the pipeline's hull polish: bay fills, arm trims and corner counties, each followed by an annealed repair; a
    // change stands only if the map ranks higher (this search's tidy score) and meets every rule
    const tpv = new Float64Array(n), own = I.target === "dem" ? I.dem : I.rep;
    for (let i = 0; i < n; i++) tpv[i] = I.dem[i] + I.rep[i];
    best = Int32Array.from(hullPolish({
      n, seats, start, nbr, elen, usable, land: landE, pop, own, tp: tpv, area: I.area, outer: I.outer, county: cty,
      xy: I.xy!, lo: ideal * (1 - I.tol), hi: ideal * (1 + I.tol), ideal, base, mem, floor: I.ppFloor,
      tidy: I.tidy, protect: !I.unbiased, margin: I.margin, rand,
      key: (asg) => { tally(asg); const [s, , ok] = score(); return ok ? s : null; },
    }, best, tAt + 0.97 * span, () => stopFlag, (_, asg) => { best = Int32Array.from(asg); rescoreBest(); report("polish"); }));
    rescoreBest();
  }
  if (!stopFlag) {
    equalize(tidyStart);
    rescoreBest();
    if (bestScore < tidyStart) { best = Int32Array.from(tidyStartMap); rescoreBest(); }
  }
  if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
  if (dev0 > I.tol && !balancedFirst) notes.push(`population balanced from ${(dev0 * 100).toFixed(1)}% off`);
  post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });

  // ---------------------------------------------------------------- polish (ported from pipeline/optimize/refine.py)
  /** Land neighbors of u in district d (border moves and contiguity over land only). */
  function landTo(asg: Int32Array, u: number, d: number): number {
    let l = 0;
    for (let k = start[u]; k < start[u + 1]; k++) if (landE[k] && asg[nbr[k]] === d) l += elen[k];
    return l;
  }
  /** District d's land pieces - 1 in asg (-1 if empty): a move may not raise it (a district with an island is in two
   *  pieces over land from the start, so "in one piece over land" would refuse every move it is part of). */
  function landPieces(asg: Int32Array, d: number): number {
    const members: number[] = [];
    for (let i = 0; i < n; i++) if (asg[i] === d) members.push(i);
    if (!members.length) return -1;
    // (and connected over every allowed link: otherwise -1, so no move that cuts a district apart is accepted)
    const seen = new Set<number>([members[0]]), st = [members[0]];
    while (st.length) {
      const x = st.pop()!;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (usable[k] && asg[y] === d && !seen.has(y)) { seen.add(y); st.push(y); }
      }
    }
    return seen.size === members.length ? crossOf(asg, d, members) : -1;
  }
  /** Bring districts ds within the tolerance by moving border precincts among them (the most border-shortening first),
   *  each staying in one piece over land (refine.rebalance_many). */
  function rebalanceMany(asg: Int32Array, ds: number[]): boolean {
    const lo3 = ideal * (1 - I.tol), hi3 = ideal * (1 + I.tol);
    const pops = new Map<number, number>(ds.map((x) => [x, base[x]]));
    for (let i = 0; i < n; i++) if (pops.has(asg[i])) pops.set(asg[i], pops.get(asg[i])! + pop[i]);
    for (let it = 0; it < 800; it++) {
      const out = ds.filter((x) => pops.get(x)! < lo3 || pops.get(x)! > hi3);
      if (!out.length) return true;
      const ex = (y: number) => Math.max(pops.get(y)! - hi3, lo3 - pops.get(y)!);
      const x = out.reduce((p, q) => (ex(q) > ex(p) ? q : p));
      const over = pops.get(x)! > hi3;
      const others = ds.filter((y) => y !== x).sort((p, q) => (over ? pops.get(p)! - pops.get(q)! : pops.get(q)! - pops.get(p)!));
      let moved = false;
      for (const y of others) {
        const [frm, to] = over ? [x, y] : [y, x];
        const cands: [number, number][] = [];
        for (let u = 0; u < n; u++) {
          if (asg[u] !== frm) continue;
          const cTo = landTo(asg, u, to);
          if (cTo <= 0 || pops.get(frm)! - pop[u] < lo3 * 0.97) continue;
          cands.push([cTo - landTo(asg, u, frm), u]);
        }
        cands.sort((p, q) => q[0] - p[0]);
        const before = landPieces(asg, frm);
        for (const [, u] of cands.slice(0, 8)) {
          asg[u] = to;
          if (landPieces(asg, frm) <= before && landPieces(asg, frm) >= 0) { pops.set(frm, pops.get(frm)! - pop[u]); pops.set(to, pops.get(to)! + pop[u]); moved = true; break; }
          asg[u] = frm;
        }
        if (moved) break;
      }
      if (!moved) return false;
    }
    return ds.every((x) => pops.get(x)! >= lo3 && pops.get(x)! <= hi3);
  }
  /** Peninsula swaps (refine.peninsulas): each district's protrusions -- peel r = 1..4 layers; pieces of what's left
   *  other than the largest (with the peeled precincts nearest them), and precincts not within r of it (thin tendrils)
   *  -- most border removed per precinct first, each moved wholesale to the neighbor it touches most: alone, swapped
   *  with a piece of that neighbor (population within 60%), or rotated through a third district; population is then
   *  rebalanced, and the result kept if the site's ranking improves and every rule holds. Until nothing improves. */
  function peninsulas(until: number) {
    const asg = Int32Array.from(best);
    tally(asg);
    let [curS, , curOk] = score();
    if (!curOk) return;
    const failed = new Set<string>();
    const protrusions = (d: number, r: number): number[][] => {
      const nodes: number[] = [];
      for (let i = 0; i < n; i++) if (asg[i] === d) nodes.push(i);
      const depth = new Map<number, number>(), q: number[] = [];
      for (const u of nodes) {
        let edge = I.outer[u] > 0;
        for (let k = start[u]; k < start[u + 1] && !edge; k++) if (asg[nbr[k]] !== d) edge = true;
        if (edge) { depth.set(u, 0); q.push(u); }
      }
      for (let h = 0; h < q.length; h++) {
        const u = q[h];
        for (let k = start[u]; k < start[u + 1]; k++) {
          const v = nbr[k];
          if (landE[k] && asg[v] === d && !depth.has(v)) { depth.set(v, depth.get(u)! + 1); q.push(v); }
        }
      }
      const core = nodes.filter((u) => (depth.get(u) ?? 0) >= r);
      if (!core.length) return [];
      const back = new Map<number, number>(core.map((u) => [u, 0]));
      const q2 = [...core];
      for (let h = 0; h < q2.length; h++) {
        const u = q2[h];
        if (back.get(u)! >= r) continue;
        for (let k = start[u]; k < start[u + 1]; k++) {
          const v = nbr[k];
          if (landE[k] && asg[v] === d && !back.has(v)) { back.set(v, back.get(u)! + 1); q2.push(v); }
        }
      }
      const comps: number[][] = [];
      const thin = new Set(nodes.filter((u) => !back.has(u)));
      const seen = new Set<number>();
      for (const s0 of thin) {
        if (seen.has(s0)) continue;
        const comp = [s0];
        seen.add(s0);
        for (let h = 0; h < comp.length; h++) {
          const u = comp[h];
          for (let k = start[u]; k < start[u + 1]; k++) { const v = nbr[k]; if (landE[k] && thin.has(v) && !seen.has(v)) { seen.add(v); comp.push(v); } }
        }
        comps.push(comp);
      }
      // bulbs: the core in several pieces -- every piece but the largest, with the peeled precincts nearest it
      const coreSet = new Set(core), label = new Map<number, number>(), pieces: number[][] = [];
      for (const s0 of core) {
        if (label.has(s0)) continue;
        const kk = pieces.length, comp = [s0];
        label.set(s0, kk);
        for (let h = 0; h < comp.length; h++) {
          const u = comp[h];
          for (let k = start[u]; k < start[u + 1]; k++) { const v = nbr[k]; if (landE[k] && coreSet.has(v) && !label.has(v)) { label.set(v, kk); comp.push(v); } }
        }
        pieces.push(comp);
      }
      if (pieces.length > 1) {
        const q3 = [...core];
        for (let h = 0; h < q3.length; h++) {
          const u = q3[h];
          for (let k = start[u]; k < start[u + 1]; k++) { const v = nbr[k]; if (landE[k] && asg[v] === d && !label.has(v)) { label.set(v, label.get(u)!); q3.push(v); } }
        }
        let main = 0;
        pieces.forEach((p, kk) => { if (p.length > pieces[main].length) main = kk; });
        const regions = new Map<number, number[]>();
        for (const [u, kk] of label) if (kk !== main) (regions.get(kk) ?? regions.set(kk, []).get(kk)!).push(u);
        comps.push(...regions.values());
      }
      return comps;
    };
    const gainOf = (S: number[], d: number) => {
      const Ss = new Set(S);
      let g = 0;
      for (const u of S) {
        g += I.outer[u];
        for (let k = start[u]; k < start[u + 1]; k++) if (!Ss.has(nbr[k])) g += asg[nbr[k]] !== d ? elen[k] : -elen[k];
      }
      return g;
    };
    const attempt = (moves: [number[], number][]): [number, Int32Array] | null => {
      const b = Int32Array.from(asg);
      const ds = new Set<number>();
      for (const [S, to] of moves) { ds.add(asg[S[0]]); ds.add(to); for (const u of S) b[u] = to; }
      for (const x of ds) { const pb = landPieces(b, x); if (pb < 0 || pb > landPieces(asg, x)) return null; }
      if (!rebalanceMany(b, [...ds])) return null;
      tally(b);
      const [s, , ok] = score();
      return ok ? [s, b] : null;
    };
    let improved = true;
    while (improved && performance.now() < until && !stopFlag) {
      improved = false;
      const found: [number, number, number[]][] = [];
      for (let d = 1; d <= seats; d++) {
        let size = 0;
        for (let i = 0; i < n; i++) if (asg[i] === d) size++;
        const seenK = new Set<string>();
        for (const r of [1, 2, 3, 4]) for (const S of protrusions(d, r)) {
          const kS = d + ":" + [...S].sort((p, q) => p - q).join(",");
          if (seenK.has(kS) || S.length > 0.45 * size) continue;
          seenK.add(kS);
          const g = gainOf(S, d);
          if (g > 0) found.push([g / S.length, d, S]);
        }
      }
      found.sort((p, q) => q[0] - p[0]);
      // each piece's population and the districts it touches (for swaps and rotations)
      const piecesOf = new Map<number, { S: number[]; p: number; touch: Map<number, number> }[]>();
      for (const [, d, S] of found) {
        const touch = new Map<number, number>();
        for (const u of S) for (let k = start[u]; k < start[u + 1]; k++) {
          const x = asg[nbr[k]];
          if (landE[k] && x !== d) touch.set(x, (touch.get(x) ?? 0) + elen[k]);
        }
        (piecesOf.get(d) ?? piecesOf.set(d, []).get(d)!).push({ S, p: S.reduce((s, u) => s + pop[u], 0), touch });
      }
      outer: for (const [, d, S] of found) {
        if (performance.now() >= until || stopFlag) break;
        if (S.some((u) => asg[u] !== d)) continue;
        const info = piecesOf.get(d)!.find((x) => x.S === S)!;
        const Sset = new Set(S);
        const nbD = [...info.touch.entries()].sort((p, q) => q[1] - p[1]).slice(0, 2).map((x) => x[0]);
        for (const B of nbD) {
          const opts: [number[], number][][] = [[[S, B]]];
          const pairs = (piecesOf.get(B) ?? []).filter((T) => T.touch.has(d) && !T.S.some((u) => Sset.has(u)) && Math.abs(T.p - info.p) <= 0.6 * info.p)
            .sort((p, q) => Math.abs(p.p - info.p) - Math.abs(q.p - info.p)).slice(0, 3);
          for (const T of pairs) opts.push([[S, B], [T.S, d]]);
          const rots: [number, [number[], number][]][] = [];
          for (const T of piecesOf.get(B) ?? []) {
            if (Math.abs(T.p - info.p) > 0.6 * info.p || T.S.some((u) => Sset.has(u))) continue;
            for (const C of T.touch.keys()) {
              if (C === d || C === B) continue;
              for (const U of piecesOf.get(C) ?? []) {
                if (U.touch.has(d) && Math.abs(U.p - info.p) <= 0.6 * info.p && !U.S.some((u) => Sset.has(u) || T.S.includes(u)))
                  rots.push([Math.abs(T.p - info.p) + Math.abs(U.p - info.p), [[S, B], [T.S, C], [U.S, d]]]);
              }
            }
          }
          rots.sort((p, q) => p[0] - q[0]);
          for (const [, mv] of rots.slice(0, 3)) opts.push(mv);
          for (const mv of opts) {
            const fk = mv.map(([P, to]) => P.join(",") + ">" + to).join("|");
            if (failed.has(fk) || performance.now() >= until) continue;
            failed.add(fk);
            const r = attempt(mv);
            if (r && r[0] > curS) { curS = r[0]; asg.set(r[1]); improved = true; break outer; }
          }
        }
      }
    }
    tally(asg);
    const [s, w, ok] = score();
    if (ok && s >= bestScore) { best = Int32Array.from(asg); bestScore = s; bestWins = w; bestOk = ok; }
  }
  /** County-split cleanup (user, 2026-12-09; conservative): a district's piece of a split county (each land-connected
   *  piece separately) with under 2% of a district's population moves whole to the neighboring district (over land)
   *  that already holds the most of that county -- smallest pieces first, repeated until nothing more is accepted. A
   *  move stands only if both districts stay within the population limit and in one piece (no new detached piece), no
   *  seat is lost, the total splits go down and the score stays within 0.002 of where the cleanup started. */
  function countyCleanup() {
    const asg = Int32Array.from(best);
    tally(asg);
    const [s0, w0, ok0] = score();
    if (!ok0) return;
    const S1 = seats + 1, small = 0.02 * ideal;
    const all = Array.from({ length: n }, (_, i) => i);
    /** District d in one piece over usable links (the move must not cut it). */
    const whole = (d: number): boolean => {
      let r = -1, size = 0;
      for (let i = 0; i < n; i++) if (asg[i] === d) { size++; if (r < 0) r = i; }
      if (r < 0) return false;
      const seen = new Uint8Array(n), st = [r];
      seen[r] = 1;
      let got = 1;
      while (st.length) {
        const x = st.pop()!;
        for (let k = start[x]; k < start[x + 1]; k++) {
          const y = nbr[k];
          if (usable[k] && !seen[y] && asg[y] === d) { seen[y] = 1; got++; st.push(y); }
        }
      }
      return got === size;
    };
    for (let pass = 0; pass < 50 && !stopFlag; pass++) {
      // candidate pieces: land-connected parts of (county, district) in a split county, under the size limit
      const cpop = new Float64Array(nCty * S1);
      for (let i = 0; i < n; i++) cpop[cty[i] * S1 + asg[i]] += pop[i];
      const seen = new Uint8Array(n);
      const cands: { nodes: number[]; from: number; to: number; pop: number }[] = [];
      for (let r = 0; r < n; r++) {
        if (seen[r] || dIn[cty[r]] < 2) continue;
        const c = cty[r], d = asg[r];
        if (cpop[c * S1 + d] >= small) { seen[r] = 1; continue; } // (the district's whole part is too large to move)
        const nodes = [r];
        seen[r] = 1;
        let pp = 0;
        const touch = new Set<number>();
        for (let q = 0; q < nodes.length; q++) {
          const x = nodes[q];
          pp += pop[x];
          for (let k = start[x]; k < start[x + 1]; k++) {
            const y = nbr[k];
            if (!landE[k]) continue;
            if (asg[y] === d && cty[y] === c) { if (!seen[y]) { seen[y] = 1; nodes.push(y); } }
            else if (asg[y] !== d) touch.add(asg[y]);
          }
        }
        let to = 0;
        for (const e of touch) if (cpop[c * S1 + e] > 0 && (!to || cpop[c * S1 + e] > cpop[c * S1 + to])) to = e;
        if (to && pp < small) cands.push({ nodes, from: d, to, pop: pp });
      }
      cands.sort((x, y) => x.pop - y.pop);
      let accepted = false;
      for (const cd of cands) {
        if (stopFlag) break;
        const { from, to, nodes } = cd;
        const pf = dPop[from] - cd.pop, pt = dPop[to] + cd.pop;
        if (Math.abs(pf / ideal - 1) > I.tol || Math.abs(pt / ideal - 1) > I.tol) continue;
        const sp = splits, cf = cross[from], ct = cross[to];
        for (const u of nodes) applyMove(asg, u, to);
        cross[from] = crossOf(asg, from, all); cross[to] = crossOf(asg, to, all);
        let keep = splits < sp && cross[from] <= cf && cross[to] <= ct && whole(from);
        if (keep) {
          const [s, w, ok] = score();
          keep = ok && w >= w0 && s >= s0 - 0.002;
        }
        if (keep) { accepted = true; break; } // (the piece list is rebuilt after every accepted move)
        for (const u of nodes) applyMove(asg, u, from);
        cross[from] = cf; cross[to] = ct;
      }
      if (!accepted) break;
    }
    tally(asg);
    const [s, w, ok] = score();
    if (ok && w >= w0 && s >= s0 - 0.002) { best = Int32Array.from(asg); bestScore = s; bestWins = w; bestOk = ok; }
  }

  /** Population equalizing (refine.equalize): single-precinct border moves over land that lower the total deviation
   *  from the ideal, keeping the score within 0.002 of where it started (seats unchanged), up to 3,000 moves. */
  /** Population equalizing: single-precinct border moves that bring districts closer to the ideal population. Each
   *  step weighs the 200 moves that even it out most and makes the one that costs the least score (user, 2026-12-22;
   *  was the one that evened it out most); the score may fall by at most 0.002 in all, and never below `floor` (the
   *  map the polish started from). Never adds a county split or loses a seat. */
  function equalize(floor = -Infinity) {
    const asg = Int32Array.from(best);
    tally(asg);
    const [s0, w0, ok0] = score();
    if (!ok0) return;
    const least = Math.max(s0 - 0.002, Math.min(floor, s0));
    const lo3 = ideal * (1 - I.tol), hi3 = ideal * (1 + I.tol);
    for (let it = 0; it < 3000 && !stopFlag; it++) {
      const moves: [number, number, number, number][] = [];
      for (let u = 0; u < n; u++) {
        const d = asg[u];
        for (let k = start[u]; k < start[u + 1]; k++) {
          if (!landE[k]) continue;
          const e = asg[nbr[k]];
          if (e === d || dPop[e] >= dPop[d]) continue;
          const g = Math.abs(dPop[d] - ideal) + Math.abs(dPop[e] - ideal) - Math.abs(dPop[d] - pop[u] - ideal) - Math.abs(dPop[e] + pop[u] - ideal);
          if (g > 1e-9 && dPop[d] - pop[u] >= lo3 && dPop[e] + pop[u] <= hi3) moves.push([g, u, d, e]);
        }
      }
      moves.sort((p, q) => q[0] - p[0]);
      let pick: [number, number, number] | null = null, pickS = -Infinity;
      const seen = new Set<number>();
      for (const [, u, d, e] of moves.slice(0, 200)) {
        if (seen.has(u * (seats + 1) + e)) continue; // (a precinct listed once per neighboring district)
        seen.add(u * (seats + 1) + e);
        const sp = splits;
        applyMove(asg, u, e);
        const [s, w, ok] = score();
        const fine = splits <= sp && ok && w >= w0 && s >= least && s > pickS; // (never adds a county split)
        applyMove(asg, u, d);
        if (fine && connectedWithout(asg, d, u)) { pick = [u, d, e]; pickS = s; }
      }
      if (!pick) break;
      applyMove(asg, pick[0], pick[2]);
    }
    tally(asg);
    const [s, w, ok] = score();
    if (ok && w >= w0 && s >= least) { best = Int32Array.from(asg); bestScore = s; bestWins = w; bestOk = ok; }
  }


  /** Raise the plan's compactness (harmonic mean of the districts' PP) to the floor by steepest ascent: each step
   *  makes the single-precinct border move that raises it most, ignoring safety and everything else, as long as no
   *  seat is lost (seats by the margin -- In reach: the rounded win-chance count -- and seats won), the district
   *  left behind stays contiguous and no district's population moves further outside the tolerance than it
   *  started. When no move helps, a seat-keeping ReCom step that raises compactness is tried; failing that, the climb
   *  restarts from its most compact plan after a few random seat-keeping ReCom steps. It gives up after half the run
   *  time, leaving its most compact plan in `cur`. Returns whether the floor was reached and how far it got. */
  function climb(): { ok: boolean; reached: number; wins: number } {
    cur.set(best);
    tally(cur);
    const ppOf = (ar: number, pe: number) => (pe > 0 ? 4 * Math.PI * ar / (pe * pe) : 0);
    const tOf = (d: number, dd: number, rr: number) => {
      const x = D[d] + dd, y = R[d] + rr, sh = x + y > 0 ? x / (x + y) : 0.5;
      return I.target === "dem" ? sh : 1 - sh;
    };
    const reachOf = (t: number) => (I.margin < 0
      ? 0.95 * normCdf((t - thr) / REACH_SPREAD) + (t > 0.5 ? 0.05 : 0)
      : I.margin > 0 ? 0.95 * normCdf((t - thr) / SEAT_SPREAD) + (t > 0.5 ? 0.05 : 0) : 0);
    const bound = new Float64Array(seats + 1);
    let maxBound = I.tol;
    for (let d = 1; d <= seats; d++) {
      bound[d] = Math.max(I.tol, Math.abs(dPop[d] / ideal - 1)) + 1e-12;
      maxBound = Math.max(maxBound, bound[d]);
    }
    let wins = 0, won = 0, reach = 0, inv = 0;
    const recountAll = () => {
      wins = 0; won = 0; reach = 0; inv = 0;
      for (let d = 1; d <= seats; d++) {
        const t = tOf(d, 0, 0);
        if (t > thr) wins++;
        if (t > 0.5) won++;
        reach += reachOf(t);
        inv += 1 / Math.max(ppOf(A[d], P[d]), 1e-12);
      }
    };
    recountAll();
    // the climb keeps seats: "Any" whole seats; elsewhere the seat score may not drop by more than 0.05
    const lv1 = (w: number, r: number) => (I.margin !== 0 ? r : w);
    // (Unbiased: no seats to keep)
    const need1 = I.unbiased ? -Infinity : lv1(wins, reach) - (I.margin !== 0 ? 0.05 : 0), need2 = I.margin === 0 && !I.unbiased ? won : -1;
    const tabu = new Int32Array(n);
    const climbEnd = tAt + 0.5 * (deadline - tAt);
    let iter = 0, lastShown = 0;
    let top = Int32Array.from(cur), topVal = seats / inv; // most compact seat-keeping plan so far
    const giveUp = () => { cur.set(top); tally(cur); return { ok: false, reached: topVal, wins: need1 }; };
    while (seats / inv < I.ppFloor) {
      if (stopFlag || performance.now() > climbEnd) return giveUp();
      iter++;
      let bu = -1, bto = 0, bg = 1e-12;
      for (let u = 0; u < n; u++) {
        if (tabu[u] > iter) continue;
        const from = cur[u];
        for (let k = start[u]; k < start[u + 1]; k++) {
          if (!landE[k]) continue; // (over land only)
          const to = cur[nbr[k]];
          if (to === from) continue;
          let dup = false;
          for (let j = start[u]; j < k; j++) if (cur[nbr[j]] === to) { dup = true; break; }
          if (dup) continue;
          const pf = dPop[from] - pop[u], pt = dPop[to] + pop[u];
          if (Math.abs(pf / ideal - 1) > bound[from] || Math.abs(pt / ideal - 1) > bound[to]) continue;
          let dpf = -I.outer[u], dpt = I.outer[u];
          for (let j = start[u]; j < start[u + 1]; j++) {
            const dv = cur[nbr[j]], l = elen[j];
            if (dv === from) dpf += l; else dpf -= l;
            if (dv === to) dpt -= l; else dpt += l;
          }
          const ppf = ppOf(A[from] - I.area[u], P[from] + dpf), ppt = ppOf(A[to] + I.area[u], P[to] + dpt);
          if (ppf <= 0 || ppt <= 0) continue;
          const gain = 1 / Math.max(ppOf(A[from], P[from]), 1e-12) + 1 / Math.max(ppOf(A[to], P[to]), 1e-12) - 1 / ppf - 1 / ppt;
          if (gain <= bg) continue;
          // seats: only the two districts change
          const tf0 = tOf(from, 0, 0), tt0 = tOf(to, 0, 0);
          const tf = tOf(from, -I.dem[u], -I.rep[u]), tt = tOf(to, I.dem[u], I.rep[u]);
          const w2 = wins + (tf > thr ? 1 : 0) + (tt > thr ? 1 : 0) - (tf0 > thr ? 1 : 0) - (tt0 > thr ? 1 : 0);
          const n2 = won + (tf > 0.5 ? 1 : 0) + (tt > 0.5 ? 1 : 0) - (tf0 > 0.5 ? 1 : 0) - (tt0 > 0.5 ? 1 : 0);
          const r2 = reach + reachOf(tf) + reachOf(tt) - reachOf(tf0) - reachOf(tt0);
          if (lv1(w2, r2) < need1 || n2 < need2) continue;
          const g = gain * (1 + 0.02 * rand()); // small noise: parallel searches take different paths
          if (g > bg) { bg = g; bu = u; bto = to; }
        }
      }
      if (bu >= 0) {
        if (!connectedWithout(cur, cur[bu], bu)) { tabu[bu] = iter + 25; continue; }
        applyMove(cur, bu, bto);
        tabu[bu] = iter + 3;
        steps++;
        recountAll();
      } else if (!escape()) {
        // local optimum: restart from the best plan with a few random seat-keeping ReCom steps, then climb again
        cur.set(top); tally(cur); recountAll();
        if (!perturb(1 + Math.floor(rand() * 3))) return giveUp();
        tabu.fill(0);
      }
      if (seats / inv > topVal) { topVal = seats / inv; top = Int32Array.from(cur); }
      const now = performance.now();
      if (now - lastShown > 500) {
        lastShown = now;
        post({ type: "progress", phase: "climb", steps, wins: need1, score: -2000 + seats / inv, feasible: false, assign: Int32Array.from(cur) });
      }
    }
    return { ok: true, reached: seats / inv, wins: need1 };

    /** `k` random ReCom steps that keep seats and population bounds (compactness may drop); false if none found. */
    function perturb(k: number): boolean {
      lo = ideal * (1 - maxBound); hi = ideal * (1 + maxBound);
      let done = 0;
      for (let tries = 0; tries < 400 && done < k && !stopFlag; tries++) {
        const saved = Int32Array.from(cur);
        if (!recom()) continue;
        const [da, db, nodes] = lastPair;
        tally2(cur, da, db, nodes);
        recountAll();
        if ([da, db].every((d) => Math.abs(dPop[d] / ideal - 1) <= bound[d]) && lv1(wins, reach) >= need1 && won >= need2) { done++; steps++; continue; }
        cur.set(saved);
        tally2(cur, da, db, nodes);
        recountAll();
      }
      return done > 0;
    }

    /** Seat-keeping ReCom steps that raise compactness (up to a hundred tries); true if one was found. */
    function escape(): boolean {
      lo = ideal * (1 - maxBound); hi = ideal * (1 + maxBound);
      const before = seats / inv;
      for (let tries = 0; tries < 100 && !stopFlag; tries++) {
        const saved = Int32Array.from(cur);
        if (!recom()) continue;
        const [da, db, nodes] = lastPair;
        tally2(cur, da, db, nodes);
        recountAll();
        const okPop = [da, db].every((d) => Math.abs(dPop[d] / ideal - 1) <= bound[d]);
        if (okPop && lv1(wins, reach) >= need1 && won >= need2 && seats / inv > before + 1e-9) { steps++; return true; }
        cur.set(saved);
        tally2(cur, da, db, nodes);
        recountAll();
      }
      return false;
    }
  }

  /** Fallback: move border precincts out of the district furthest outside the tolerance, keeping contiguity. */
  function balance(asg: Int32Array) {
    tally(asg);
    const lo2 = ideal * (1 - I.tol), hi2 = ideal * (1 + I.tol);
    const ex = (x: number) => Math.max(0, x - hi2) + Math.max(0, lo2 - x);
    const tabu = new Map<number, number>();
    const t0 = performance.now();
    for (let iter = 0; iter < 200000 && performance.now() - t0 < 10000 && !stopFlag; iter++) {
      let worst = 0, wv = 0;
      for (let d = 1; d <= seats; d++) { const v = ex(dPop[d]); if (v > wv) { wv = v; worst = d; } }
      if (!worst) return;
      const over = dPop[worst] > hi2;
      // moves that keep every district's winner first; only if none helps, any move
      const won = (dd: number, rr: number) => { const t = dd + rr > 0 ? dd / (dd + rr) : 0.5; return (I.target === "dem" ? t : 1 - t) > thr; };
      let mv: [number, number] | null = null, bestGain = 0;
      for (const keepSeats of [true, false]) {
        for (let u = 0; u < n; u++) {
          const du = asg[u];
          if (over ? du !== worst : du === worst) continue;
          if ((tabu.get(u) ?? -1) > iter) continue;
          for (let k = start[u]; k < start[u + 1]; k++) {
            if (!landE[k]) continue; // (over land only)
            const dv = asg[nbr[k]];
            if (dv === du || (!over && dv !== worst)) continue;
            if (keepSeats && (won(D[du] - I.dem[u], R[du] - I.rep[u]) !== won(D[du], R[du]) ||
                won(D[dv] + I.dem[u], R[dv] + I.rep[u]) !== won(D[dv], R[dv]))) continue;
            const gain = ex(dPop[du]) + ex(dPop[dv]) - ex(dPop[du] - pop[u]) - ex(dPop[dv] + pop[u]) + 1e-6 * rand();
            if (gain > bestGain) { bestGain = gain; mv = [u, dv]; }
          }
        }
        if (mv) break;
      }
      if (!mv) return;
      const [u, to] = mv as [number, number];
      if (!connectedWithout(asg, asg[u], u)) { tabu.set(u, iter + 50); continue; }
      applyMove(asg, u, to);
      tabu.set(u, iter + 5);
    }
  }
}
