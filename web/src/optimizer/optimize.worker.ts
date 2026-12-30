// In-browser optimizer for drawn plans (one Web Worker per search; the page runs several with different seeds and
// keeps the best, ranked like the site).
//
// 1. Prepare: assign unassigned precincts to a neighboring district and reattach stray pieces to the neighbor they
//    touch most. Districts with no precincts get land first (balance.ts fillEmpty). A drawing outside the population
//    limit is then evened out (balance.ts evenOut), and only if that fails by the staged search below.
// 2. Clean up: the pipeline's hull polish (hullpolish.ts), with no separate search for seats. Every seat the drawing wins, and
//    every one past the margin, is kept. First on shape alone (compactness, with a small term for detached pieces)
//    until it is stuck, slows down (SLOW) or has had its share of the time; then from that map on the site's formula for the margin (user, 2026-12-28). Heavy
//    (user, 2026-12-30) first merges and splits neighboring districts again (redraw.ts), and does so again whenever it is stuck. Medium
//    takes the bays and arms of the starting map only and keeps its districts recognizable (hullpolish.ts origin): no shake-ups,
//    reshuffles, or redrawn districts for balance.
// 3. Small county pieces, then the population is evened out further.
// Light (user, 2026-12-30): instead of 2 and 3, single precincts across the borders while each one improves the map (borderMoves). It also
//    balances that way (nudgeBalance), and only precincts on a border at the start ever move: borders shift by one precinct at most.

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
  ppFloor: number; // 0 = no limit (only a check: a map that reaches it doesn't go back under it)
  tidy: { safety: number; pp_mean: number; pp_cap: number; pp_zero?: number; pop?: number }; // (pop: even population, metrics.ts evenness)
  seconds: number; // the ceiling (Light 1 min, Medium 2 min, Heavy 10 min); each phase also stops when it stalls
  seed: number;
  /** how long it goes on when stuck: KICKS shake-ups in a row without a better map, within `seconds` */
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
  /** (2026-12-09) county index per precinct (0..): county splits (each county's districts - 1, summed). They count only with splitCap (user, 2026-12-30) */
  county?: Int32Array;
  /** Statehouses (user, 2026-12-30): the seats for a majority, a supermajority and blocking one. The party's statehouse score (shared/
   *  power.ts) never ends below the starting map's (or the first balanced map's), in place of its seats and the margin. */
  power?: number[];
  /** Keep counties whole (user, 2026-12-30): most county splits allowed. Comes before the compactness level and the score, after
   *  the population and the seats kept. */
  splitCap?: number;
  /** (2026-12-25) reps per district (index 1..seats), adding up to the state's; none: one each. `tol` is of one rep's
   *  population, whatever the district's number, and seats go by D'Hondt (shared/members.ts) */
  mem?: Int32Array;
}

export type OptMessage =
  | { type: "progress"; phase: string; steps: number; wins: number; score: number; feasible: boolean; pp?: number /* compactness */; assign?: Int32Array }
  | { type: "try"; assign: Int32Array } // (a map tried on the way, to show only; user, 2026-12-30)
  | { type: "done"; assign: Int32Array; steps: number; feasible: boolean; note: string; past?: number /* (balance not reached: what all the districts are past the limit) */ }
  | { type: "error"; message: string };

import { evenOut, fillEmpty, winBack, type Keep, type Units } from "./balance";
import { hullPolish, type Heat, type Limit } from "./hullpolish";
import { makeRedraw } from "./redraw";
import { seatShare } from "../shared/members";
import { powerScorer } from "../shared/power";
import { CUSHION, safetyParts, seatSafety, seatValue } from "../shared/metrics";

/** Shake-ups in a row without a better map before giving up on a requirement (user, 2026-12-30: none once all are met). */
const KICKS = { light: 0, medium: 0, heavy: 1e9 }; // (light: no hull polish at all; heavy: to the end of its time)
/** With every requirement met, a stage ends after so many changes kept, or tries in a row without one (hullpolish.ts Limit). */
const POLISH: Limit = { changes: 10, fails: 25 }, SEARCH: Limit = { changes: 15, fails: 100 };
/** Heavy's search for districts to redraw (hullpolish.ts redraws). */
const HEAT: Heat = { hot: 0.01, cold: 0.0003, round: 500, keen: 0.0003, mild: 0.005, steps: 4000 };
const OVER = 0.015; // hullpolish.ts soft: what a county split over the limit costs on the way (100% compact is worth about 0.2)
/** The shape stage ends (2026-12-29) when compactness rose by less than `gain` (relative) over `wait` of the run, or after
 *  `most` of the time left; up to 90% of the run while the compactness level isn't reached. */
const SLOW = { gain: 0.01, wait: 0.1, most: 0.3 };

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
  let seatFloor = -1, wonFloor = -1; // (won: past 50%, whatever the margin)
  if (I.keepSeats) {
    const dd = new Float64Array(I.seats + 1), rr = new Float64Array(I.seats + 1);
    for (let i = 0; i < I.n; i++) if (a[i] > 0) { dd[a[i]] += I.dem[i]; rr[a[i]] += I.rep[i]; }
    seatFloor = 0; wonFloor = 0;
    for (let d = 1; d <= I.seats; d++) {
      const sh = dd[d] + rr[d] > 0 ? dd[d] / (dd[d] + rr[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) {
        const t = seatShare(I.target === "dem" ? sh : 1 - sh, j, mem[d]);
        if (t > 0.5 + I.margin) seatFloor++;
        if (t > 0.5) wonFloor++;
      }
    }
  }
  // the party's share of each district it leads, as given (In reach: of each in reach): balance.ts and the shape stage give
  // it up last, also under the margin (user, 2026-12-29)
  const aim = new Float64Array(seats + 1);
  if (I.keepSeats && !I.unbiased) {
    const own = I.target === "dem" ? I.dem : I.rep, W = new Float64Array(seats + 1), V = new Float64Array(seats + 1);
    for (let i = 0; i < n; i++) if (a[i] > 0) { W[a[i]] += own[i]; V[a[i]] += I.dem[i] + I.rep[i]; }
    for (let d = 1; d <= seats; d++) if (V[d] > 0 && seatShare(W[d] / V[d], 1, mem[d]) > 0.5 + Math.min(I.margin, 0)) aim[d] = W[d] / V[d];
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
  // unassigned -> the neighboring district with the least population (breadth-first from assigned land), a district the party
  // leads counting as fuller by the precinct's margin for the other party, and emptier by one for its own (user, 2026-12-29)
  const fits = (i: number, d: number) => {
    const v = aim[d] ? I.dem[i] + I.rep[i] : 0;
    return dPop[d] / ideal - (v > 0 ? (2 * (I.target === "dem" ? I.dem[i] : I.rep[i])) / v - 1 : 0);
  };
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
        if (d && (!best || fits(i, d) < fits(i, best))) best = d;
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
  const pw = I.power && !I.unbiased ? powerScorer(seats, I.power) : null;
  const ownShare = (d: number) => { const v = D[d + 1] + R[d + 1]; return v > 0 ? (I.target === "dem" ? D[d + 1] : R[d + 1]) / v : 0.5; };
  let oddsLow = -Infinity; // (the statehouse score to keep: set once the population is within the limit)
  const ppD = new Float64Array(seats);
  let popTarget = I.tol; // the score's population target (tightens in stages)
  const cap = I.splitCap ?? Infinity; // (county splits over it: under every map within it)
  // the balance-first phase (2026-12-07): the score is population excess only, keeping the starting seat count balWins
  let balanceFocus = false, balWins = 0;
  /** Districts won by the margin (or past `line`) in the current tallies. */
  const wonOf = () => winsOf(0.5);
  const winsOf = (line = thr) => {
    let w = 0;
    for (let d = 1; d <= seats; d++) {
      const sh = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) if (seatShare(I.target === "dem" ? sh : 1 - sh, j, mem[d]) > line) w++;
    }
    return w;
  };
  let evenOn = false; // (even population counts at the end only: from the start, the borders lock on an even but ragged map)
  let formula = false; // (the second stage: the site's formula; before it, shape alone)
  let ppNow = 0, holdLevel = false; // (the last score's compactness; whether the compactness level has been reached)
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
    let excess = 0, real = true, off = 0;
    for (let d = 1; d <= seats; d++) {
      const dev = Math.abs(dPop[d] / ideal - 1);
      excess += Math.max(0, dev - popTarget);
      off += dev;
      if (dev > I.tol + 1e-12) real = false;
    }
    ppNow = lowQ;
    if (balanceFocus) {
      // balance first: excess population over the real limit only; a plan below the starting seat count ranks under any
      // plan that keeps it. "Feasible" here means within the real limit (the compactness level comes after)
      let exReal = 0;
      for (let d = 1; d <= seats; d++) exReal += Math.max(0, Math.abs(dPop[d] / ideal - 1) - I.tol);
      const w = winsOf();
      return [w >= balWins ? -exReal : -1000 - exReal + w, w, w >= balWins && real];
    }
    let wins = 0, won = 0;
    const ts: number[] = [];
    for (let d = 1; d <= seats; d++) {
      const s = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      for (let j = 1; j <= mem[d]; j++) {
        const t = seatShare(I.target === "dem" ? s : 1 - s, j, mem[d]);
        if (t > thr) wins++;
        if (t > 0.5) won++;
        ts.push(t);
      }
    }
    const odds = pw && !balanceFocus ? pw.score(ownShare) : 0;
    if (pw && odds < oddsLow - 1e-9) return [-3000 - (oddsLow - odds) - excess, wins, false];
    // a seat fewer than the drawing's: under every plan that keeps them (and never a result)
    const short = Math.max(0, seatFloor - wins) + Math.max(0, wonFloor - won);
    if (short) return [-3000 - short - excess, wins, false];
    // fewer detached pieces (the pipeline's water term): weight x (1 - min(crossings, cap) / cap)
    let nc = 0;
    for (let d = 1; d <= seats; d++) nc += cross[d];
    const waterT = I.water.tidy * (1 - Math.min(nc, I.water.cap) / I.water.cap);
    const shape = I.tidy.pp_mean * capped(lowQ, I.tidy) + waterT + (evenOn ? (I.tidy.pop ?? 0) * Math.max(0, 1 - off / seats / I.tol) : 0);
    if (excess > 0) return [shape - 1000 - 100 * excess, wins, false];
    const past = splits > cap ? 1e6 + 1000 * (splits - cap) : 0, ok = real && !(holdLevel && lowQ < I.ppFloor);
    if (!formula) return [shape - past, wins, ok];
    if (pw) return [seats * odds + shape - past, wins, ok]; // (the site's statehouse ranking, the final word also where shapes lose by it; user, 2026-12-30)
    // metrics.ts gerryKey and compareKeys as one number: seats past the margin, seats won, then the tie-breaker (In reach: a sum)
    const [between, cushion] = safetyParts(ts, I.margin);
    const safety = I.margin !== 0 ? between + CUSHION * cushion : won ? ts.reduce((x, t) => x + (t > 0.5 ? seatSafety(t) : 0), 0) / won : 0;
    const seatPart = I.margin < 0 ? ts.reduce((x, t) => x + seatValue(t, I.margin), 0) : 10_000 * wins + 10 * won;
    return [seatPart + I.tidy.safety * safety + shape - past, wins, ok];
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
  // ---------------------------------------------------------------- search
  const notes: string[] = [];
  let steps = 0, lastPost = 0;
  if (filled) notes.push(`${filled} empty district${filled > 1 ? "s" : ""} filled in`);
  let best = Int32Array.from(a);
  tally(best);
  let [bestScore, bestWins, bestOk] = score();
  let lastTry = 0;
  const showTry = (asg: Int32Array) => {
    const now = performance.now();
    if (now - lastTry < 700) return;
    lastTry = now;
    post({ type: "try", assign: Int32Array.from(asg) });
  };
  const report = (phase: string) => {
    const now = performance.now();
    if (now - lastPost < 500) return;
    lastPost = now;
    post({ type: "progress", phase, steps, wins: bestWins, score: bestScore, feasible: bestOk, pp: ppNow, assign: Int32Array.from(best) });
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
  /** ReCom short bursts (the balance-first phase). */
  const bursts = (until: number, phase: string) => {
    while (performance.now() < until && !stopFlag && !bestOk) {
      for (let b = 0; b < 10; b++) {
        // (every step from the best plan, so only re-splits that improve the balance are kept)
        cur.set(best); tally(cur);
        // the pair: a district outside the population limit and a neighbor
        if (!recom(offPair() ?? undefined)) continue;
        steps++;
        tally2(cur, lastPair[0], lastPair[1], lastPair[2]);
        const [s, w, ok] = score();
        if (s > bestScore) { bestScore = s; bestWins = w; bestOk = ok; best = Int32Array.from(cur); } else showTry(cur);
      }
      report(phase);
    }
  };
  // off balance: population first, keeping every seat (user, 2026-12-07), for up to half the run; then everything
  // else at the real limit. If it can't be balanced without losing a seat in that time: stop, with the drawing as
  // balanced as it got.
  // Light: the precincts on a border now are the only ones that move
  const edge = new Uint8Array(n), light = I.effort === "light" && !I.balanceOnly;
  if (light) for (let u = 0; u < n; u++) for (let k = start[u]; k < start[u + 1]; k++) if (landE[k] && best[nbr[k]] !== best[u]) { edge[u] = 1; break; }
  if (dev0 > I.tol && light) {
    report("balance");
    const off = nudgeBalance();
    if (off > 0) { post({ type: "done", assign: Int32Array.from(best), steps, feasible: false, note: "closest:", past: off }); return; }
    notes.push(`population balanced first from ${(dev0 * 100).toFixed(1)}% off`);
  } else if (dev0 > I.tol) {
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
    const leads = aim.some((x) => x > 0);
    const direct = (wins: number, until: number) => {
      if (hopeless) until = Math.min(until, performance.now() + 5000);
      const keep: Keep | null = (wins > 0 || leads) && !I.unbiased ? { own: I.target === "dem" ? I.dem : I.rep, other: I.target === "dem" ? I.rep : I.dem, thr, wins, aim } : null;
      let top: { assign: Int32Array; dev: number } | null = null;
      const from = Int32Array.from(best);
      for (let t = 0; t < 40 && performance.now() < until && !stopFlag && !bestOk; t++) {
        // (keeping seats: a try that refuses every loss, then ones that even out first and win back what they lost)
        const strict = t === 0 || hopeless; // (no map within the limit: only tries that keep the seats as they go give one to keep)
        let o = evenOut(units, from, seats, I.tol, rand, keep && strict && !hopeless ? performance.now() + (until - performance.now()) / 6 : until, keep, strict, () => stopFlag, (asg, now) => {
          showTry(now);
          if (performance.now() - lastPost < 300) return;
          lastPost = performance.now();
          post({ type: "progress", phase: "balance", steps, wins, score: bestScore, feasible: false, assign: Int32Array.from(asg) });
        });
        steps++;
        if (keep && !strict) {
          const back = o.ok ? winBack(units, o.assign, seats, I.tol, rand, Math.min(until, performance.now() + Math.max(2500, (until - performance.now()) / 3)), keep, () => stopFlag, false, showTry) : null;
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
    const redraw = !hopeless && I.effort === "heavy"; // (only Heavy redraws districts; user, 2026-12-30)
    if (!bestOk && redraw) runStages(I.unbiased ? tAt + allot : tAt + (2 / 3) * allot);
    let lostOne = false;
    if (!bestOk && !I.unbiased && keepWins > 0 && !stopFlag) {
      // could not balance keeping every seat: the last third may give up one
      balWins = keepWins - 1;
      seatFloor = Math.min(seatFloor, keepWins - 1); // (the rest of the run keeps the one fewer)
      rescoreBest();
      direct(balWins, tAt + 0.8 * allot);
      if (!bestOk && redraw) runStages(tAt + allot);
      lostOne = bestOk;
    }
    if (!bestOk && pw && !stopFlag) { balWins = 0; rescoreBest(); direct(0, tAt + allot); if (!bestOk && redraw) runStages(tAt + 1.2 * allot); } // (statehouses: the odds count, not each seat)
    const okBal = bestOk;
    if (bestOk && leads && !stopFlag) { // (the safety its districts lost: won back as far as it goes, in at most a sixth of the time for balance)
      const own = I.target === "dem" ? I.dem : I.rep, other = I.target === "dem" ? I.rep : I.dem;
      const back = winBack(units, best, seats, I.tol, rand, performance.now() + allot / 6, { own, other, thr, wins: balWins, aim }, () => stopFlag, true, showTry);
      if (back) best = Int32Array.from(back);
    }
    balanceFocus = false;
    popTarget = I.tol; lo = ideal * (1 - I.tol); hi = ideal * (1 + I.tol);
    rescoreBest();
    if (!okBal) {
      // (the closest it got, never back to the drawing as it was; user, 2026-12-26)
      post({ type: "done", assign: Int32Array.from(best), steps, feasible: false, note: "closest:", past: Array.from({ length: seats }, (_, d) => Math.max(0, Math.abs(dPop[d + 1] / ideal - 1) - I.tol)).reduce((x, y) => x + y, 0) });
      return;
    }
    wonFloor = Math.min(wonFloor, wonOf()); // (a seat won by less than the margin may have gone)
    notes.push(`population balanced first from ${(dev0 * 100).toFixed(1)}% off` +
      (I.unbiased || filled === seats ? "" : lostOne ? `, giving up one seat (${keepWins} -> ${keepWins - 1}): it could not be done keeping every seat` : ", keeping every seat"));
  }
  if (I.balanceOnly) {
    if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
    post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });
    return;
  }
  // clean up: shape only
  const effort = I.effort ?? "medium", span = deadline - tAt;
  popTarget = I.tol;
  if (pw) { seatFloor = -1; wonFloor = -1; tally(best); oddsLow = pw.score(ownShare); } // (a drawing within the rules is still as drawn here: its own score)
  rescoreBest();
  if (!bestOk) {
    post({ type: "done", assign: Int32Array.from(best), steps, feasible: false, note: "keep: the drawing's seats could not be kept" });
    return;
  }
  const origin = effort === "medium" ? Int32Array.from(best) : undefined; // (Medium keeps to this map's districts)
  const redraw = effort === "heavy" && I.xy ? makeRedraw({ n, seats, start, nbr, usable, land: landE, pop, county: cty, xy: I.xy, mem, ideal, tol: I.tol, whole: I.splitCap !== undefined, rand }) : undefined;
  const shapeOnly = { ...I.tidy, safety: 0 };
  const polish = (phase: string, tidy: OptInput["tidy"], kicks: number, until: number, slows = false, heat?: Heat) => {
    let ppRef = ppNow, tRef = performance.now();
    lastPost = -Infinity; report(phase); // (the page shows the stage from its start)
    if (!I.xy) return;
    const tpv = new Float64Array(n), own = I.target === "dem" ? I.dem : I.rep;
    for (let i = 0; i < n; i++) tpv[i] = I.dem[i] + I.rep[i];
    best = Int32Array.from(hullPolish({
      n, seats, start, nbr, elen, usable, land: landE, pop, own, tp: tpv, area: I.area, outer: I.outer, county: cty,
      xy: I.xy, lo: ideal * (1 - I.tol), hi: ideal * (1 + I.tol), ideal, base, mem, floor: holdLevel ? I.ppFloor : 0,
      tidy: pw ? shapeOnly : tidy, protect: !I.unbiased && !pw, margin: I.margin, rand, kicks, splitCap: I.splitCap, origin, redraw, tried: showTry, hold: tidy.safety > 0 || pw ? undefined : aim,
      guard: pw ? (asg) => { tally(asg); const now = pw.score(ownShare); return { slope: Float64Array.from([0, ...pw.slope(ownShare)]), room: Math.max(0, now - oddsLow), worth: formula ? seats : 0 }; } : undefined,
      limit: heat ? SEARCH : POLISH, met: () => met,
      soft: (x) => (splits > cap ? x + 1e6 + (1000 - OVER) * (splits - cap) : x),
      key: (asg) => { steps++; tally(asg); const [s, , ok] = score(); return ok ? s : null; },
    }, best, until, () => stopFlag || (slows && performance.now() - tRef > SLOW.wait * span), (_, asg) => {
      best = Int32Array.from(asg); rescoreBest(); report(phase);
      met = splits <= cap && ppNow >= I.ppFloor;
      if (ppNow >= ppRef * (1 + SLOW.gain)) { ppRef = ppNow; tRef = performance.now(); }
    }, heat));
    rescoreBest();
  };
  let met = false; // (the best map so far has every requirement: population, county splits, compactness level)
  const reached = () => { const few = splits <= cap; holdLevel = few && I.ppFloor > 0 && ppNow >= I.ppFloor; return (met = few && (!I.ppFloor || holdLevel)); };
  if (effort === "light") {
    if (splits > cap) countyCleanup();
    if (!reached()) { borderMoves("shape"); reached(); }
    // (as below: never trading compactness for the formula while the level isn't reached)
    if (!I.unbiased && reached()) { formula = true; borderMoves("score"); }
    else if (reached()) borderMoves("shape");
    evenOn = true;
    borderMoves(formula ? "score" : "shape");
    if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
    post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });
    return;
  }
  // (longer on shape alone only if the compactness level isn't reached yet; Unbiased is shape alone to the end)
  if (!I.unbiased) {
    const now = performance.now();
    reached();
    polish("shape", shapeOnly, 0, Math.min(now + SLOW.most * (deadline - now), tAt + 0.6 * span), true);
  }
  const search = (phase: string, tidy: OptInput["tidy"], until: number) => { if (redraw) { polish(phase, tidy, 0, until, false, HEAT); reached(); } };
  if (!reached()) search("shape", shapeOnly, tAt + 0.6 * span);
  if (!reached()) { polish("shape", shapeOnly, KICKS[effort], tAt + 0.9 * span); reached(); }
  // (the compactness level still not reached: it ends on shape, never trading compactness for the formula; user, 2026-12-29)
  formula = !I.unbiased && reached();
  rescoreBest();
  const tidyStart = bestScore, tidyStartMap = Int32Array.from(best); // (the result never ranks below the cleaned map)
  if (I.unbiased || formula) search(I.unbiased ? "shape" : "score", I.tidy, tAt + 0.8 * span);
  if (I.unbiased || formula) polish(I.unbiased ? "shape" : "score", I.tidy, KICKS[effort], tAt + 0.9 * span);
  if (!stopFlag) {
    rescoreBest();
    reached();
    if (I.splitCap !== undefined) countyCleanup(); // (counties count only with "Keep counties mostly whole"; user, 2026-12-30)
  }
  if (!stopFlag) {
    if (bestScore < tidyStart) { best = Int32Array.from(tidyStartMap); rescoreBest(); }
    equalize(); // (evenOn stays off: with it, evening out traded away about 10% of compactness; so the shapes give up at most 0.002, about 1%)
    rescoreBest();
  }
  if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
  post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });

  // ---------------------------------------------------------------- polish (ported from pipeline/optimize/refine.py)
  /** Light's balancing (user, 2026-12-30: border moves only, and it may fail): from each district outside the limit, people are passed
   *  along the shortest chain of neighbors to one with room, a border precinct per step, the last step first. No protected seat is
   *  lost. Changes `best`; returns what the districts are still past the limit, together (0: balanced). */
  function nudgeBalance(): number {
    const asg = best, lo3 = ideal * (1 - I.tol), hi3 = ideal * (1 + I.tol), until = Math.min(deadline, performance.now() + 10_000);
    tally(asg);
    const past = (p: number) => Math.max(0, p - hi3, lo3 - p) / ideal;
    const total = () => { let s = 0; for (let d = 1; d <= seats; d++) s += past(dPop[d]); return s; };
    const own = I.target === "dem" ? I.dem : I.rep;
    const need = (d: number) => (!aim[d] ? 0 : (I.target === "dem" ? D[d] : R[d]) / (D[d] + R[d] || 1) < aim[d] ? 2 : 1);
    // the border precinct of i that fits j best (shape, and the other party's voters first from a district the party leads)
    const pass = (i: number, j: number, ok: (p: number) => boolean): boolean => {
      const list: [number, number][] = [], lean = need(j) - need(i);
      for (let u = 0; u < n; u++) {
        if (!edge[u] || asg[u] !== i || !pop[u] || !ok(pop[u])) continue;
        let toI = 0, toJ = 0, all = I.outer[u], touch = false;
        for (let k = start[u]; k < start[u + 1]; k++) {
          const l = elen[k], v = asg[nbr[k]];
          all += l;
          if (v === i) toI += l; else if (v === j) { toJ += l; if (landE[k] && usable[k]) touch = true; }
        }
        if (!touch) continue;
        const t = I.dem[u] + I.rep[u];
        list.push([(all > 0 ? (toJ - toI) / all : 0) + (lean && t > 0 ? 5 * lean * (own[u] / t - 0.5) : 0), u]);
      }
      list.sort((p, q) => q[0] - p[0]);
      for (const [, u] of list) {
        if (!connectedWithout(asg, i, u)) continue;
        applyMove(asg, u, j);
        if (!I.unbiased && (wonOf() < seatFloor || winsOf(0.5) < wonFloor)) { applyMove(asg, u, i); continue; }
        steps++;
        return true;
      }
      return false;
    };
    const shut = new Set<number>(); // (pairs with nothing left to pass)
    while (total() > 0 && performance.now() < until && !stopFlag) {
      let w = 0;
      for (let d = 1; d <= seats; d++) if (past(dPop[d]) > (w ? past(dPop[w]) : 0) && !shut.has(d)) w = d;
      if (!w) break;
      const over = dPop[w] > ideal, S1 = seats + 1, touch = new Map<number, Set<number>>();
      for (let u = 0; u < n; u++) for (let k = start[u]; k < start[u + 1]; k++) {
        const x = asg[u], y = asg[nbr[k]];
        if (x !== y && landE[k] && usable[k]) (touch.get(x) ?? touch.set(x, new Set()).get(x)!).add(y);
      }
      // nearest district with room, over pairs not shut
      const from = new Map<number, number>([[w, 0]]), q = [w];
      const flow = (x: number, y: number) => (over ? [x, y] : [y, x]); // (x: nearer w)
      let end = 0;
      for (let h = 0; h < q.length && !end; h++) for (const y of touch.get(q[h]) ?? []) {
        const [i, j] = flow(q[h], y);
        if (from.has(y) || shut.has(S1 * i + j + S1)) continue;
        from.set(y, q[h]); q.push(y);
        if (over ? dPop[y] < ideal : dPop[y] > ideal) { end = y; break; }
      }
      if (!end) { shut.add(w); continue; }
      let moved = false;
      for (let y = end; y !== w; y = from.get(y)!) {
        const x = from.get(y)!, [i, j] = flow(x, y);
        // (neither side further past the limit than it was)
        const good = pass(i, j, (p) => past(dPop[j] + p) <= past(dPop[j]) && past(dPop[i] - p) <= past(dPop[i]));
        if (good) moved = true; else { shut.add(S1 * i + j + S1); break; }
      }
      if (moved && !shut.size) report("balance");
    }
    const left = total();
    rescoreBest();
    return left;
  }
  /** Light (user, 2026-12-30: "only border changes"): one precinct at a time across a border it touches, only if the map's score
   *  rises; every rule holds after each move. The moves that gain most go first, until no single one helps. */
  function borderMoves(phase: string) {
    const joinsBy = (m: Int32Array, u: number, e: number) => { for (let k = start[u]; k < start[u + 1]; k++) if (landE[k] && usable[k] && m[nbr[k]] === e) return true; return false; };
    lastPost = -Infinity;
    const asg = best = Int32Array.from(best), all = Array.from({ length: n }, (_, i) => i);
    rescoreBest(); // (the tallies are asg's from here on)
    report(phase);
    for (let any = true; any && !stopFlag && performance.now() < deadline;) {
      any = false;
      const moves: [number, number, number][] = [];
      for (let u = 0; u < n; u++) {
        if (!edge[u]) continue;
        const d = asg[u], tried = new Set([d]);
        for (let k = start[u]; k < start[u + 1]; k++) {
          const e = asg[nbr[k]];
          if (!landE[k] || !usable[k] || tried.has(e)) continue;
          tried.add(e);
          applyMove(asg, u, e);
          const [s, , ok] = score();
          applyMove(asg, u, d);
          if (ok && s > bestScore + 1e-9) moves.push([s, u, e]);
        }
      }
      moves.sort((p, q) => q[0] - p[0]);
      for (const [, u, e] of moves) {
        const d = asg[u];
        if (d === e || !joinsBy(asg, u, e) || !connectedWithout(asg, d, u)) continue;
        const cd = cross[d], ce = cross[e];
        applyMove(asg, u, e);
        cross[d] = crossOf(asg, d, all.filter((i) => asg[i] === d)); cross[e] = crossOf(asg, e, all.filter((i) => asg[i] === e));
        const [s, w, ok] = score();
        steps++;
        if (ok && s > bestScore + 1e-9 && cross[d] <= cd && cross[e] <= ce) { bestScore = s; bestWins = w; any = true; continue; }
        applyMove(asg, u, d);
        cross[d] = cd; cross[e] = ce;
      }
      rescoreBest();
      report(phase);
    }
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
   *  map the polish started from). Never loses a seat, nor adds a county split when counties are kept whole. */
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
        const fine = (I.splitCap === undefined || splits <= sp) && ok && w >= w0 && s >= least && s > pickS; // (counties kept whole: never adds a split)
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
}
