// In-browser optimizer for drawn plans (one Web Worker per search; the page runs several with different seeds and
// keeps the best, ranked like the site).
//
// 1. Prepare: assign unassigned precincts to a neighboring district and reattach stray pieces to the neighbor they
//    touch most. Population is not fixed here: the search balances it gradually, as the pipeline's staged
//    population tolerance does.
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
  tidy: { safety: number; pp_min: number; pp_mean: number; pp_all: number; reach: number; pp_cap: number; pp_cap_slope: number };
  seconds: number;
  seed: number;
}

export type OptMessage =
  | { type: "progress"; phase: string; steps: number; wins: number; score: number; feasible: boolean; assign?: Int32Array }
  | { type: "done"; assign: Int32Array; steps: number; feasible: boolean; note: string; climbFailed?: { reached: number; wins: number } }
  | { type: "error"; message: string };

let stopFlag = false;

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
function normCdf(x: number): number {
  const z = Math.abs(x) / Math.SQRT2;
  const t = 1 / (1 + 0.3275911 * z);
  const erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-z * z);
  return x >= 0 ? 0.5 * (1 + erf) : 0.5 * (1 - erf);
}

const SEAT_W = { progress: 0.35, safety: 0.25, packing: 0.14 }; // pipeline seat_weights
const SAFETY_CAP = 0.1, PACKING_CAP = 0.3, SPREAD = 0.02;

function run(I: OptInput) {
  const post = (m: OptMessage) => (self as unknown as Worker).postMessage(m);
  const { n, seats, start, nbr, elen, pop } = I;
  const rand = rng(I.seed);
  const a = Int32Array.from(I.assign);
  const totalPop = pop.reduce((x, y) => x + y, 0);
  const ideal = totalPop / seats;
  const thr = 0.5 + I.margin;
  const tAt = performance.now();
  const deadline = tAt + I.seconds * 1000;

  // ---------------------------------------------------------------- prepare
  const dPop = new Float64Array(seats + 1);
  const recount = () => { dPop.fill(0); for (let i = 0; i < n; i++) dPop[a[i]] += pop[i]; };
  if (!a.some((x) => x > 0)) throw new Error("the drawing is empty: paint at least one precinct for every district");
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
    if (!a.some((x) => x === d)) throw new Error(`district ${d} is empty: draw at least one precinct for every district`);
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
          if (comp[v] < 0 && a[v] === a[r]) { comp[v] = id; nodes.push(v); }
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
  const tally = (asg: Int32Array) => {
    D.fill(0); R.fill(0); A.fill(0); P.fill(0); dPop.fill(0);
    for (let i = 0; i < n; i++) {
      const d = asg[i];
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (asg[nbr[k]] !== d) P[d] += elen[k];
    }
  };
  /** Re-tally districts da and db from their nodes (after a ReCom step). */
  const tally2 = (asg: Int32Array, da: number, db: number, nodes: number[]) => {
    for (const d of [da, db]) { D[d] = 0; R[d] = 0; A[d] = 0; P[d] = 0; dPop[d] = 0; }
    for (const i of nodes) {
      const d = asg[i];
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (asg[nbr[k]] !== d) P[d] += elen[k];
    }
  };

  // ---------------------------------------------------------------- score
  const ppD = new Float64Array(seats);
  let popTarget = I.tol; // the score's population target (tightens in stages)
  let tidyMode = false;
  // seat-first (default): an unbalanced or not-compact-enough plan ranks below a feasible one with the same seats but
  // above any plan with fewer seats, so balancing never gives a seat away; off only for the last-resort fallback
  let seatFirst = true;
  /** [score, wins by the margin, feasible at the real tolerance] for the tallied plan. */
  const score = (): [number, number, boolean] => {
    // compactness: harmonic mean of the districts' PP (as metrics.ts lowQuarterMean)
    let ppSum = 0, ppMin = Infinity;
    for (let d = 1; d <= seats; d++) {
      const v = P[d] > 0 ? 4 * Math.PI * A[d] / (P[d] * P[d]) : 0;
      ppD[d - 1] = v; ppSum += v; ppMin = Math.min(ppMin, v);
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
    if (ppShort > 0 && !seatFirst) return [-2000 - 100 * (I.ppFloor - lowQ) - 100 * excess, 0, false];
    let wins = 0, won = 0, safe = 0, bestLoser = 0, packing = 0, lost = 0, any = 0, good = 0;
    for (let d = 1; d <= seats; d++) {
      const s = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      const t = I.target === "dem" ? s : 1 - s;
      if (t > 0.5) { won++; safe += Math.sqrt(Math.min((t - 0.5) / (I.margin + SAFETY_CAP), 1)); }
      if (t > thr) wins++;
      else { lost++; bestLoser = Math.max(bestLoser, t); packing += Math.min(1, Math.max(0, ((1 - t) - 0.5) / PACKING_CAP)); }
      if (I.margin !== 0) { any += normCdf((t - 0.5) / SPREAD); good += normCdf((t - thr) / SPREAD); }
    }
    if (I.margin >= 0) any = won;
    // expected seats (every setting but "Any"): In reach 85/10/5, +5..+20 the win chance at the line
    // seat score (every setting but "Any"): 95% the win chances at the setting's line + 5% districts won today
    const reach = I.margin < 0 ? good : 0.95 * good + 0.05 * won; // In reach: better-year chances alone
    const lv1 = I.margin !== 0 ? reach : wins;
    const safety = won ? safe / won : 0;
    const rest = (tidyMode
      ? (I.margin !== 0 ? 0 : I.tidy.safety * safe) + I.tidy.pp_min * ppMin + I.tidy.pp_mean * (I.tidy.pp_cap > 0 ? I.tidy.pp_cap * (1 - Math.exp(-lowQ / I.tidy.pp_cap)) : lowQ) + I.tidy.pp_all * (ppSum / seats)
      : SEAT_W.progress * (bestLoser / thr) + (I.margin !== 0 ? 0 : SEAT_W.safety * safety) + SEAT_W.packing * (lost ? packing / lost : 1))
      ;
    const tie = 0.5 + 0.5 * rest / (1 + Math.abs(rest)); // squeezed into (0, 1) without saturating, as in the pipeline
    const base = I.margin !== 0 ? lv1 + rest : lv1 + tie; // outside "Any": a straight sum, no levels
    if (seatFirst) {
      // seats first; at the same seats, feasible (tie-breaker in the upper half) beats infeasible (closeness to
      // balance and to the compactness level in the lower half)
      const bad = excess > 0 || ppShort > 0;
      const frac = bad ? 0.5 / (1 + 50 * excess + 10 * ppShort) : 0.5 + 0.5 * tie;
      if (I.margin !== 0) return [bad ? lv1 + rest - 1 + 0.5 / (1 + 50 * excess + 10 * ppShort) : lv1 + rest, wins, !bad && real];
      return [lv1 + frac, wins, !bad && real];
    }
    if (excess > 0) return [-1000 - 100 * excess + 0.5 * Math.min(1, Math.max(0, base) / (seats + 1)), wins, false];
    return [base, wins, real];
  };

  // ---------------------------------------------------------------- ReCom
  const cur = Int32Array.from(a);
  const parent = new Int32Array(n), order = new Int32Array(n), sub = new Float64Array(n);
  const uf = new Int32Array(n);
  const find = (x: number): number => { while (uf[x] !== x) { uf[x] = uf[uf[x]]; x = uf[x]; } return x; };
  let lastPair: [number, number, number[]] = [0, 0, []];
  let lo = 0, hi = Infinity; // ReCom cut bounds (district population)
  const recom = (): boolean => {
    let u = 0, v = 0;
    for (let tries = 0; ; tries++) {
      u = Math.floor(rand() * n);
      const deg = start[u + 1] - start[u];
      if (!deg) continue;
      v = nbr[start[u] + Math.floor(rand() * deg)];
      if (cur[u] !== cur[v]) break;
      if (tries > 100000) return false;
    }
    const da = cur[u], db = cur[v];
    const nodes: number[] = [];
    for (let i = 0; i < n; i++) if (cur[i] === da || cur[i] === db) nodes.push(i);
    const edges: [number, number, number][] = [];
    for (const x of nodes) {
      uf[x] = x;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (y > x && (cur[y] === da || cur[y] === db)) edges.push([rand(), x, y]);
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
    const cuts: number[] = [];
    let near = -1, nearGap = Infinity;
    for (let r = 1; r < m; r++) {
      const x = order[r];
      if (sub[x] >= lo && sub[x] <= hi && tot - sub[x] >= lo && tot - sub[x] <= hi) cuts.push(x);
      const gap = Math.abs(sub[x] - tot / 2);
      if (gap < nearGap) { nearGap = gap; near = x; }
    }
    const c = cuts.length ? cuts[Math.floor(rand() * cuts.length)] : near;
    if (c < 0 || (!cuts.length && hi - lo < 4 * ideal * I.tol)) return false; // tight phase: only balanced cuts
    lastPair = [da, db, nodes];
    for (const x of nodes) cur[x] = db;
    const stack = [c];
    cur[c] = da;
    while (stack.length) {
      const x = stack.pop()!;
      for (const y of adjT.get(x) ?? []) if (y !== parent[x]) { cur[y] = da; stack.push(y); }
    }
    return true;
  };

  // ---------------------------------------------------------------- single-precinct border moves (tidy)
  const connectedWithout = (asg: Int32Array, d: number, u: number): boolean => {
    const targets: number[] = [];
    for (let k = start[u]; k < start[u + 1]; k++) if (asg[nbr[k]] === d && nbr[k] !== u) targets.push(nbr[k]);
    if (targets.length <= 1) return targets.length === 1;
    const seen = new Set<number>([targets[0], u]);
    const stack = [targets[0]];
    const want = new Set(targets.slice(1));
    let need = want.size;
    while (stack.length && need) {
      const x = stack.pop()!;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (asg[y] === d && !seen.has(y)) { seen.add(y); if (want.has(y)) need--; stack.push(y); }
      }
    }
    return need === 0;
  };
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
    asg[u] = to;
  };
  /** Hill-climb with border moves from `asg` (tallied); returns the improved score. */
  const flips = (asg: Int32Array, sc: number, tries: number): number => {
    for (let t = 0; t < tries; t++) {
      const u = Math.floor(rand() * n);
      const from = asg[u];
      const deg = start[u + 1] - start[u];
      if (!deg) continue;
      const to = asg[nbr[start[u] + Math.floor(rand() * deg)]];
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
  const bursts = (until: number, phase: string) => {
    while (performance.now() < until && !stopFlag) {
      cur.set(best);
      tally(cur);
      for (let b = 0; b < 10; b++) {
        if (!recom()) continue;
        steps++;
        tally2(cur, lastPair[0], lastPair[1], lastPair[2]);
        const [s, w, ok] = score();
        if (s > bestScore) { bestScore = s; bestWins = w; bestOk = ok; best = Int32Array.from(cur); }
      }
      report(phase);
    }
  };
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
  const loose = dev0 > I.tol ? dev0 * 1.05 : I.tol;
  const targets = [loose, loose / 2, loose / 4, 0.02].filter((t) => t > I.tol).concat([I.tol]);
  const seatEnd = tAt + 0.75 * (deadline - tAt);
  const t1 = performance.now();
  targets.forEach((t, i) => {
    // ReCom splits within the stage's limit (a pair too far off for any such split is cut as evenly as possible)
    popTarget = t;
    lo = ideal * (1 - t); hi = ideal * (1 + t);
    rescoreBest();
    bursts(t1 + ((i + 1) / targets.length) * (seatEnd - t1), "seats");
  });
  // tidy: the site's ranking, ReCom at the real tolerance plus border moves
  tidyMode = true;
  popTarget = I.tol;
  lo = ideal * (1 - I.tol); hi = ideal * (1 + I.tol);
  rescoreBest();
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
  while (performance.now() < deadline && !stopFlag) {
    bursts(Math.min(deadline, performance.now() + 300), "tidy");
    cur.set(best);
    tally(cur);
    const s = flips(cur, bestScore, 4 * n);
    if (s >= bestScore) { best = Int32Array.from(cur); rescoreBest(); }
    report("tidy");
  }
  if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
  if (dev0 > I.tol) notes.push(`population balanced from ${(dev0 * 100).toFixed(1)}% off`);
  post({ type: "done", assign: best, steps, feasible: bestOk, note: notes.join("; ") });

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
    const reachOf = (t: number) => (I.margin < 0 ? normCdf((t - thr) / SPREAD)
      : I.margin > 0 ? 0.95 * normCdf((t - thr) / SPREAD) + (t > 0.5 ? 0.05 : 0) : 0);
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
    const need1 = lv1(wins, reach) - (I.margin !== 0 ? 0.05 : 0), need2 = I.margin === 0 ? won : -1;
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
