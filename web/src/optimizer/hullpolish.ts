// The pipeline's strongest polish (pipeline/optimize/hull_polish.py + hull_polish.c), for the browser (user, 2026-12-22;
// at every effort, on shape alone, since 2026-12-28). The gaps between a district and its convex hull show where its bays and arms are. Over and over:
//  1. Candidates per district: each bay (the other districts' precincts inside its hull, the 6 largest by area) filled in
//     slices from its deepest end (1/8, 1/4, 1/2, all of its people); the district's arms -- its part beyond a line
//     through the bay's deepest point, in 12 directions -- given to each neighbor they touch; and its parts of the
//     counties at the hull's corners shaved off the same way. Slices with more people than a whole district are dropped.
//  2. Most compactness gained per person moved first.
//  3. One candidate is applied whole, then the districts involved and their neighbors are repaired and smoothed by
//     annealed single-precinct moves (populations evened out, seats kept, borders shortened; a district never gets
//     more pieces).
//  4. Kept only if the finished map meets every rule and ranks higher on the site's ranking (`key`).
// A round: every candidate tried, then a whole-map reshuffle. DRY rounds in a row on the same map without any gain, however small
// (user, 2026-12-28), and it is stuck: the best map is shaken up (a hot annealing; Heavy: districts merged and split again) and cleaned again, until `kicks` shake-ups in
// a row gave nothing better, or at `until`.

import { seatShare } from "../shared/members";

export interface HullInput {
  n: number; seats: number;
  start: Int32Array; nbr: Int32Array; elen: Float64Array; // CSR, all links; elen = shared length (0 = water link)
  usable: Uint8Array; land: Uint8Array; // per CSR entry: a link districts may rely on; a land boundary
  pop: Float64Array; own: Float64Array; tp: Float64Array; // own: the protected party's votes; tp: two-party votes
  area: Float64Array; outer: Float64Array; county: Int32Array;
  xy: Float64Array; // centroids, x scaled by cos(latitude): x0, y0, x1, y1, ...
  lo: number; hi: number; ideal: number; // population limits (one rep's)
  base: Float64Array; mem: Int32Array; // per district: what its reps past the first take off its population (<= 0); its reps
  floor: number; // compactness level (harmonic mean of the districts' PP; 0 = none)
  tidy: { safety: number; pp_mean: number; pp_cap: number; pp_zero?: number };
  /** Statehouses (user, 2026-12-30): how much the statehouse score rises per unit of each district's share, how far it may fall,
   *  and what a point of it is worth in the ranking (0 while shapes come first). */
  guard?: (asg: Int32Array) => { slope: Float64Array; room: number; worth: number };
  protect: boolean; // keep every seat the party wins now (false: Unbiased)
  hold?: Float64Array; // shares not to go under while the district is short of that line (the shape stage: as drawn; 0 = none)
  margin: number; // the setting's line above 50% (seats past it are kept past it too)
  rand: () => number;
  kicks: number; // shake-ups in a row without a better map before it ends (0: none)
  /** Medium (user, 2026-12-30: the districts stay recognizable): the bays and arms of this map only, each precinct leaves its
   *  district in it at most once, repairs move the borders only, and nothing shakes or reshuffles the map. */
  origin?: Int32Array;
  /** Keep counties whole: most county splits allowed (each county's districts - 1, summed). Repairs may cross it on the way. */
  splitCap?: number;
  /** Heavy (user, 2026-12-30): two or three neighboring districts merged and split again (null: no split found). Used by `redraws`,
   *  and in place of the shake-ups. */
  redraw?: (asg: Int32Array) => Int32Array | null;
  tried?: (asg: Int32Array) => void; // every map tried and not kept (the page shows one now and then)
  /** When it ends (user, 2026-12-30): with every requirement met (`met`), after so many changes kept, or so many tries in a row that
   *  gave none. Not met: it goes on, shaking the map up when stuck, until the time given. */
  limit: Limit;
  met: () => boolean;
  /** Heavy with a split limit: the ranking just given by `key`, with each split over the limit costing only a little (OVER), so that
   *  the search can cross the limit on the way to a better map within it. */
  soft?: (key: number) => number;
  key: (asg: Int32Array) => number | null; // the site's ranking of a map, null if it breaks a rule
}

export interface Limit { changes: number; fails: number }
/** Heavy's search (redraws): while a requirement isn't met, temperatures (on the ranking's scale) from hot to cold over `round` tries, then
 *  again; with all met, one between the last two, by chance: each of the page's searches gets its own. steps: repair proposals per district. */
export interface Heat { hot: number; cold: number; round: number; keen: number; mild: number; steps: number }

const KICK_T = [1e-3, 3e-3, 1e-2]; // the shake-ups' starting temperatures, in turn
const DRY = 3; // rounds in a row without a gain before it counts as stuck
const PER_D = 20_000; // repair proposals per district involved

const COUNTY = { steps: 200, hot: 0.03, mid: 0.001, cold: 1e-4, ease: 0.03, more: 2 }; // countyMoves: proposals per unit, temperatures, the population rule's share at first, counties opened past the limit

/** What the annealing works on: precincts, or whole counties (countyMoves). */
interface Graph {
  n: number; start: Int32Array; nbr: Int32Array; elen: Float64Array; usable: Uint8Array; land: Uint8Array;
  pop: Float64Array; own: Float64Array; tp: Float64Array; area: Float64Array; outer: Float64Array; county: Int32Array;
  src: Int32Array; rev: Int32Array; // per entry: the precinct it belongs to, and the same link from the other side
}
const reverse = (n: number, start: Int32Array, nbr: Int32Array) => {
  const src = new Int32Array(nbr.length), rev = new Int32Array(nbr.length).fill(-1);
  for (let u = 0; u < n; u++) for (let e = start[u]; e < start[u + 1]; e++) src[e] = u;
  for (let u = 0; u < n; u++) for (let e = start[u]; e < start[u + 1]; e++) {
    const v = nbr[e];
    for (let f = start[v]; f < start[v + 1]; f++) if (nbr[f] === u) { rev[e] = f; break; }
  }
  return { src, rev };
};

export function hullPolish(I: HullInput, a0: Int32Array, until: number, stop: () => boolean, say?: (s: string, asg: Int32Array) => void, heat?: Heat): Int32Array {
  const { n, seats: k, start, nbr, elen, usable, land, pop, own, tp, area, outer, county, xy } = I;
  let a: Int32Array = Int32Array.from(a0); // labels 1..k
  let cur = I.key(a);
  if (cur === null) return a;
  const fine: Graph = { n, start, nbr, elen, usable, land, pop, own, tp, area, outer, county, ...reverse(n, start, nbr) };
  const everyone = new Uint8Array(k + 1).fill(1);
  const { src, rev } = fine;
  const mark = new Int32Array(n);
  let stamp = 0;
  const queue = new Int32Array(n);

  // ------------------------------------------------------------ the repair (hull_polish.c anneal)
  let thr = new Float64Array(k + 1);
  let wsafe = 0, cush = 1;
  let gd: Float64Array | null = null, gLow = 0, gUp = 0; // (guard: per district; the weighted sum of shares not to go under; what more of it is worth)
  const fGuard = (x: number) => { const e = gLow - x; return (e > 0 ? WP * e + WP2 * e * e : 0) - gUp * x; };
  const line = new Float64Array(k + 1), reps = I.mem.reduce((x, y) => x + y, 0); // (line: added to a district's share: its last seat won, against a half)
  const at = I.margin !== 0 ? Math.abs(I.margin) / (Math.abs(I.margin) + 0.05) : 1;
  const stage = () => {
    const D = new Float64Array(k + 1), V = new Float64Array(k + 1);
    for (let i = 0; i < n; i++) { D[a[i]] += own[i]; V[a[i]] += tp[i]; }
    if (I.guard) {
      const g = I.guard(a);
      gd = g.slope; gLow = -g.room; gUp = g.worth;
      for (let d = 1; d <= k; d++) if (V[d] > 0) gLow += gd[d] * D[d] / V[d];
    }
    thr = new Float64Array(k + 1);
    let won = 0, past = 0;
    for (let d = 1; d <= k; d++) {
      const s = V[d] > 0 ? D[d] / V[d] : 0, m = I.mem[d];
      let j = 1;
      for (let i = 1; i <= m; i++) {
        if (seatShare(s, i, m) > 0.5) { won++; j = i; }
        if (seatShare(s, i, m) > 0.5 + Math.max(I.margin, 0)) past++;
      }
      line[d] = m > 1 ? 0.5 - j / (m + 1) : 0;
      const t = s + line[d];
      if (I.protect) {
        const hi = 0.5 + Math.max(I.margin, 0), lo = 0.5 + Math.min(I.margin, 0); // (the highest line the seat is past)
        thr[d] = t > hi ? hi + 2e-5 : t > 0.5 ? 0.5 + 2e-5 : t > lo ? lo + 2e-5 : 0;
        if (thr[d]) thr[d] -= line[d];
        if (I.hold && t > lo && t <= hi) thr[d] = Math.max(thr[d], Math.min(I.hold[d], s)); // (user, 2026-12-29)
      }
    }
    // the ranking's safety term: margin / (margin + 10 points), averaged over won seats (summed here, weight / won);
    // every setting but "Any": metrics.ts safetyParts, averaged over all districts, the cushion over the seats past the line
    wsafe = I.protect && I.tidy.safety > 0 ? I.tidy.safety / (I.margin !== 0 ? reps : Math.max(won, 1)) : 0;
    cush = I.margin !== 0 ? 0.25 * reps / Math.max(past, 1) : 1; // (0.25: metrics.ts CUSHION)
  };
  const capped = (c: number) => {
    const cap = I.tidy.pp_cap, z = I.tidy.pp_zero ?? 0;
    return cap > 0 ? cap * (1 - Math.exp(-Math.max(c, z) / cap)) + Math.min(c - z, 0) * Math.exp(-z / cap) : c;
  };
  const fComp = (S: number) => { const c = k / S; return -I.tidy.pp_mean * capped(c) + (c < I.floor ? 100 * (I.floor - c) + 0.01 : 0); };
  const WP = 20, WP2 = 2000;
  const off = (P: number) => (P > I.hi ? P - I.hi : P < I.lo ? I.lo - P : 0) / I.ideal;
  const fPop = (P: number) => { const e = P > I.hi ? (P - I.hi) / I.ideal : P < I.lo ? (I.lo - P) / I.ideal : 0; return WP * e + WP2 * e * e; };
  const fVote = (D: number, V: number, t0: number) => { const e = t0 - D / V; return e > 0 ? WP * e + WP2 * e * e : 0; };
  const safe = (D: number, V: number, d: number) => { const m = D / V + line[d] - 0.5 - Math.min(I.margin, 0); if (m <= 0) return 0; const q = m / (m + 0.05); return q <= at ? q : at + cush * (q - at); };
  /** u's neighbors in district d over the links in `mask` still meet without u (need1: u must have one). */
  const holds = ({ start, nbr }: Graph, asg: Int32Array, mask: Uint8Array, u: number, d: number, need1: boolean) => {
    let first = -1, want = 0;
    for (let e = start[u]; e < start[u + 1]; e++) if (mask[e] && asg[nbr[e]] === d) { if (first < 0) first = nbr[e]; want++; }
    if (want === 0) return !need1;
    if (want === 1) return true;
    stamp += 2;
    const W = stamp - 1, S = stamp;
    for (let e = start[u]; e < start[u + 1]; e++) if (mask[e] && asg[nbr[e]] === d) mark[nbr[e]] = W;
    mark[u] = S; mark[first] = S; want--;
    let h = 0, t = 0;
    queue[t++] = first;
    while (h < t && want) {
      const v = queue[h++];
      for (let e = start[v]; e < start[v + 1]; e++) {
        const w = nbr[e];
        if (!mask[e] || asg[w] !== d || mark[w] === S) continue;
        if (mark[w] === W) want--;
        mark[w] = S;
        queue[t++] = w;
      }
    }
    return want === 0;
  };
  const cap = I.splitCap ?? -1, nc = county.reduce((m, c) => Math.max(m, c + 1), 1);
  const cc = cap >= 0 ? new Int32Array((k + 1) * nc) : null, dIn = new Int32Array(nc); // (precincts per district and county; districts per county)
  const fSplit = (x: number) => 0.4 * Math.max(0, x - cap); // (each split over the limit costs what a district 1% out of range does, as in the pipeline)
  const orig = I.origin;
  let allow: Uint8Array | null = null; // (origin: the precincts a repair may move)
  const free = (u: number, s: number, t: number) => !orig || ((!allow || allow[u] === 1) && (s === orig[u] || t === orig[u]));
  const anneal = (asg: Int32Array, active: Uint8Array, steps: number, T0: number, T1: number) => {
    const P = Float64Array.from(I.base), D = new Float64Array(k + 1), V = new Float64Array(k + 1), A = new Float64Array(k + 1), R = new Float64Array(k + 1);
    for (let u = 0; u < n; u++) {
      const d = asg[u];
      P[d] += pop[u]; D[d] += own[u]; V[d] += tp[u]; A[d] += area[u]; R[d] += outer[u];
      for (let e = start[u]; e < start[u + 1]; e++) if (asg[nbr[e]] !== d) R[d] += elen[e];
    }
    let S = 0, Z = 0, spl = 0;
    if (cc) {
      cc.fill(0); dIn.fill(0);
      for (let u = 0; u < n; u++) if (cc[asg[u] * nc + county[u]]++ === 0 && ++dIn[county[u]] > 1) spl++;
    }
    for (let d = 1; d <= k; d++) { S += R[d] * R[d] / (4 * Math.PI * A[d]); Z += safe(D[d], V[d], d); }
    let L = 0; // (guard's sum)
    if (gd) for (let d = 1; d <= k; d++) if (V[d] > 0) L += gd[d] * D[d] / V[d];
    const pos = new Int32Array(nbr.length).fill(-1), lst = new Int32Array(nbr.length);
    let m = 0;
    for (let e = 0; e < nbr.length; e++) {
      const u = src[e], v = nbr[e];
      if (land[e] && asg[u] !== asg[v] && active[asg[u]] && active[asg[v]] && (!allow || allow[u])) { pos[e] = m; lst[m++] = e; }
    }
    const lam = steps > 1 ? Math.pow(T1 / T0, 1 / steps) : 1;
    
    let T = T0;
    for (let it = 0; it < steps && m; it++, T *= lam) {
      const q = lst[Math.floor(I.rand() * m)], u = src[q], s = asg[u], t = asg[nbr[q]];
      if (!free(u, s, t)) continue;
      let rs = -outer[u], rt = outer[u];
      for (let e = start[u]; e < start[u + 1]; e++) {
        const w = asg[nbr[e]], l = elen[e];
        if (w === s) { rs += l; rt += l; } else if (w === t) { rs -= l; rt -= l; } else { rs -= l; rt += l; }
      }
      const As = A[s] - area[u], At = A[t] + area[u];
      if (As <= 0 || V[s] - tp[u] <= 0) continue;
      const Rs = R[s] + rs, Rt = R[t] + rt;
      const Sn = S + (Rs * Rs / As - R[s] * R[s] / A[s] + Rt * Rt / At - R[t] * R[t] / A[t]) / (4 * Math.PI);
      let dE = fComp(Sn) - fComp(S);
      dE += fPop(P[s] - pop[u]) + fPop(P[t] + pop[u]) - fPop(P[s]) - fPop(P[t]);
      const Ds = D[s] - own[u], Dt = D[t] + own[u], Vs = V[s] - tp[u], Vt = V[t] + tp[u];
      dE += fVote(Ds, Vs, thr[s]) + fVote(Dt, Vt, thr[t]) - fVote(D[s], V[s], thr[s]) - fVote(D[t], V[t], thr[t]);
      let Ln = L;
      if (gd) { Ln += gd[s] * (Ds / Vs - D[s] / V[s]) + gd[t] * (Dt / Vt - (V[t] > 0 ? D[t] / V[t] : 0)); dE += fGuard(Ln) - fGuard(L); }
      let ds = 0; // (the change in county splits)
      const cu = county[u];
      if (cc) {
        ds = (cc[t * nc + cu] === 0 ? 1 : 0) - (cc[s * nc + cu] === 1 ? 1 : 0);
        if (ds) dE += fSplit(spl + ds) - fSplit(spl);
      }
      let Zn = Z;
      if (wsafe > 0) { Zn += safe(Ds, Vs, s) + safe(Dt, Vt, t) - safe(D[s], V[s], s) - safe(D[t], V[t], t); dE -= wsafe * (Zn - Z); }
      if (dE > 0 && I.rand() >= Math.exp(-dE / T)) continue;
      if (!holds(fine, asg, land, u, s, true) || !holds(fine, asg, usable, u, s, true)) continue;
      asg[u] = t;
      if (cc) { cc[s * nc + cu]--; cc[t * nc + cu]++; dIn[cu] += ds; spl += ds; }
      P[s] -= pop[u]; P[t] += pop[u]; D[s] = Ds; D[t] = Dt; V[s] = Vs; V[t] = Vt; A[s] = As; A[t] = At; R[s] = Rs; R[t] = Rt; S = Sn; Z = Zn; L = Ln;
      for (let e = start[u]; e < start[u + 1]; e++) {
        if (!land[e]) continue;
        const w = asg[nbr[e]], on = w !== t && active[w] === 1;
        for (const g of [e, rev[e]]) {
          if (g < 0 || (allow && !allow[src[g]])) continue;
          if (on && pos[g] < 0) { pos[g] = m; lst[m++] = g; } else if (!on && pos[g] >= 0) { const l = lst[--m]; lst[pos[g]] = l; pos[l] = pos[g]; pos[g] = -1; }
        }
      }
    }
    return asg;
  };

  /** Annealing of units (countyMoves) between districts, one at a time or two traded between neighbors, from temperature T0 to T1
   *  while the population rule goes from w0 to w1 of its weight. */
  const trade = (asg: Int32Array, G: Graph, steps: number, T0: number, T1: number, w0: number, w1: number) => {
    const P = Float64Array.from(I.base), D = new Float64Array(k + 1), V = new Float64Array(k + 1), A = new Float64Array(k + 1), R = new Float64Array(k + 1);
    const cc = new Int32Array((k + 1) * nc), dIn = new Int32Array(nc), edges: number[] = [];
    let S = 0, Z = 0, spl = 0, O = 0, F = 0, L = 0; // (sums of 1 / compactness, safety, splits, population past the limit, votes short)
    for (let u = 0; u < G.n; u++) {
      const d = asg[u];
      P[d] += G.pop[u]; D[d] += G.own[u]; V[d] += G.tp[u]; A[d] += G.area[u]; R[d] += G.outer[u];
      if (cc[d * nc + G.county[u]]++ === 0 && ++dIn[G.county[u]] > 1) spl++;
      for (let e = G.start[u]; e < G.start[u + 1]; e++) { if (asg[G.nbr[e]] !== d) R[d] += G.elen[e]; if (G.land[e]) edges.push(e); }
    }
    const part = (d: number, x: number) => {
      S += x * R[d] * R[d] / (4 * Math.PI * A[d]); O += x * off(P[d]);
      if (gd && V[d] > 0) L += x * gd[d] * D[d] / V[d];
      if (V[d] > 0) { F += x * fVote(D[d], V[d], thr[d]); if (wsafe > 0) Z += x * safe(D[d], V[d], d); }
    };
    for (let d = 1; d <= k; d++) part(d, 1);
    const energy = () => fComp(S) + w0 * WP * O + F - wsafe * Z + fSplit(spl) + (gd ? fGuard(L) : 0);
    /** u to district t; false (and nothing done) if that cuts its district. */
    const move = (u: number, t: number) => {
      const s = asg[u];
      if (A[s] - G.area[u] <= 0 || !holds(G, asg, G.land, u, s, true) || !holds(G, asg, G.usable, u, s, true)) return false;
      force(u, t);
      return true;
    };
    const cool = Math.pow(T1 / T0, 1 / steps), up = Math.pow(w1 / w0, 1 / steps);
    let T = T0;
    for (let it = 0, idle = 0; it < steps && idle < 1000; it++, T *= cool, w0 *= up) {
      const e = edges[Math.floor(I.rand() * edges.length)], u = G.src[e], s = asg[u], t = asg[G.nbr[e]];
      if (s === t) { it--; idle += 0.01; T /= cool; w0 /= up; continue; } // (not on a border: doesn't count)
      idle = 0;
      const E0 = energy();
      if (!move(u, t)) continue;
      let v = -1;
      if (I.rand() < 0.5) { // (a trade: a unit of t on the border with s comes back)
        for (let tries = 0; tries < 50 && v < 0; tries++) { const f = edges[Math.floor(I.rand() * edges.length)], x = G.src[f]; if (x !== u && asg[x] === t && asg[G.nbr[f]] === s) v = x; }
        if (v >= 0 && !move(v, s)) v = -1;
      }
      const dE = energy() - E0;
      if (dE > 0 && I.rand() >= Math.exp(-dE / T)) { if (v >= 0) force(v, t); force(u, s); }
    }
    return asg;
    function force(x: number, to: number) {
      const s = asg[x], c = G.county[x];
      part(s, -1); part(to, -1);
      for (let e = G.start[x]; e < G.start[x + 1]; e++) { const w = asg[G.nbr[e]], l = G.elen[e]; R[s] += w === s ? l : -l; R[to] += w === to ? -l : l; }
      R[s] -= G.outer[x]; R[to] += G.outer[x]; A[s] -= G.area[x]; A[to] += G.area[x]; P[s] -= G.pop[x]; P[to] += G.pop[x];
      D[s] -= G.own[x]; D[to] += G.own[x]; V[s] -= G.tp[x]; V[to] += G.tp[x];
      if (--cc[s * nc + c] === 0 && dIn[c]-- > 1) spl--;
      if (cc[to * nc + c]++ === 0 && ++dIn[c] > 1) spl++;
      asg[x] = to;
      part(s, 1); part(to, 1);
    }
  };
  /** The map's units: each county's part in a district, or its precincts where it is open. */
  const units = (asg: Int32Array, open: Uint8Array): { id: Int32Array; at: Int32Array; G: Graph } => {
    // (a county's part whole, also where a scrap of it is joined to the rest only over water: those would hold the counties around them in place)
    const id = new Int32Array(n), part = new Map<number, number>();
    let m = 0;
    for (let u = 0; u < n; u++) {
      const x = county[u] * (k + 1) + asg[u];
      if (open[county[u]]) id[u] = m++;
      else { if (!part.has(x)) part.set(x, m++); id[u] = part.get(x)!; }
    }
    const sum = (x: Float64Array) => { const y = new Float64Array(m); for (let u = 0; u < n; u++) y[id[u]] += x[u]; return y; };
    const links = Array.from({ length: m }, () => new Map<number, [number, number, number]>()); // (length, usable, land)
    const cty = new Int32Array(m), at = new Int32Array(m);
    for (let u = 0; u < n; u++) {
      cty[id[u]] = county[u]; at[id[u]] = asg[u];
      for (let e = start[u]; e < start[u + 1]; e++) {
        const v = id[nbr[e]];
        if (v === id[u]) continue;
        const l = links[id[u]].get(v) ?? [0, 0, 0];
        l[0] += elen[e]; l[1] |= usable[e]; l[2] |= land[e];
        links[id[u]].set(v, l);
      }
    }
    const st = new Int32Array(m + 1);
    links.forEach((l, u) => { st[u + 1] = st[u] + l.size; });
    const M = st[m], nb = new Int32Array(M), ln = new Float64Array(M), us = new Uint8Array(M), la = new Uint8Array(M);
    links.forEach((l, u) => { let e = st[u]; for (const [v, x] of l) { nb[e] = v; ln[e] = x[0]; us[e] = x[1]; la[e++] = x[2]; } });
    return { id, at, G: { n: m, start: st, nbr: nb, elen: ln, usable: us, land: la, pop: sum(pop), own: sum(own), tp: sum(tp), area: sum(area), outer: sum(outer), county: cty, ...reverse(m, st, nb) } };
  };
  /** Whole counties at once (user, 2026-12-30: keep counties whole). First every county is whole (but those with more people than a
   *  district) and changes districts as a unit, with the population rule loose. Then a few counties on the borders open up, precinct
   *  by precinct, and the rule comes in in full. */
  const countyMoves = (asg0: Int32Array): Int32Array => {
    let asg = asg0;
    const P = new Map<number, number>(), by = new Map<number, number[]>();
    for (let u = 0; u < n; u++) { const x = county[u] * (k + 1) + asg0[u]; P.set(x, (P.get(x) ?? 0) + pop[u]); }
    for (const x of P.keys()) { const c = Math.floor(x / (k + 1)); (by.get(c) ?? by.set(c, []).get(c)!).push(x % (k + 1)); }
    for (const [c, ds] of by) {
      if (ds.length < 2 || ds.reduce((t, d) => t + P.get(c * (k + 1) + d)!, 0) > I.ideal) continue;
      for (const d of ds.sort((p, q) => P.get(c * (k + 1) + q)! - P.get(c * (k + 1) + p)!)) { // (the district with the most of its people that holds together)
        const b = Int32Array.from(asg);
        for (let u = 0; u < n; u++) if (county[u] === c) b[u] = d;
        if (ds.every((x) => b.includes(x) && piecesOf(b, usable, x) <= piecesOf(asg, usable, x))) { asg = b; break; }
      }
    }
    const open = new Uint8Array(nc), one = units(asg, open), x1 = trade(one.at, one.G, COUNTY.steps * one.G.n, COUNTY.hot, COUNTY.mid, COUNTY.ease, COUNTY.ease);
    asg = Int32Array.from(one.id, (x) => x1[x]);
    const edge = new Set<number>();
    for (let e = 0; e < nbr.length; e++) if (land[e] && asg[src[e]] !== asg[nbr[e]]) edge.add(county[src[e]]);
    const list = [...edge];
    for (let j = 0; j < cap + COUNTY.more && list.length; j++) open[list.splice(Math.floor(I.rand() * list.length), 1)[0]] = 1;
    const two = units(asg, open), x2 = trade(two.at, two.G, COUNTY.steps * two.G.n, COUNTY.mid, COUNTY.cold, COUNTY.ease, 1);
    return Int32Array.from(two.id, (x) => x2[x]);
  };

  // ------------------------------------------------------------ helpers
  /** District d's pieces over the links in `mask`. */
  const piecesOf = (asg: Int32Array, mask: Uint8Array, d: number) => {
    stamp += 1;
    const S = stamp;
    let c = 0;
    for (let s = 0; s < n; s++) {
      if (asg[s] !== d || mark[s] === S) continue;
      c++;
      let h = 0, t = 0;
      queue[t++] = s; mark[s] = S;
      while (h < t) {
        const v = queue[h++];
        for (let e = start[v]; e < start[v + 1]; e++) { const w = nbr[e]; if (mask[e] && asg[w] === d && mark[w] !== S) { mark[w] = S; queue[t++] = w; } }
      }
    }
    return c;
  };
  /** The map's pieces over the links districts may rely on (k: every district in one). */
  const allPieces = (asg: Int32Array): number[][] => {
    stamp += 1;
    const S = stamp, out: number[][] = [];
    for (let s = 0; s < n; s++) {
      if (mark[s] === S) continue;
      const q = [s];
      mark[s] = S;
      for (let h = 0; h < q.length; h++) for (let e = start[q[h]]; e < start[q[h] + 1]; e++) { const w = nbr[e]; if (usable[e] && asg[w] === asg[s] && mark[w] !== S) { mark[w] = S; q.push(w); } }
      out.push(q);
    }
    return out;
  };
  /** Parts cut off from their districts (a county's share moves as one, also where only its neighbors joined it) go to the district
   *  they border most; the repair that follows evens out the rest. */
  const attach = (asg: Int32Array): Int32Array => {
    for (let round = 0; round < 20; round++) {
      const all = allPieces(asg), size = all.map((q) => q.reduce((t, u) => t + pop[u], 0)), main = new Map<number, number>();
      if (all.length <= k) break;
      all.forEach((q, i) => { const d = asg[q[0]], m = main.get(d); if (m === undefined || size[i] > size[m]) main.set(d, i); });
      all.forEach((q, i) => {
        const d = asg[q[0]];
        if (main.get(d) === i) return;
        const by = new Map<number, number>();
        for (const u of q) for (let e = start[u]; e < start[u + 1]; e++) if (usable[e] && asg[nbr[e]] !== d) by.set(asg[nbr[e]], (by.get(asg[nbr[e]]) ?? 0) + elen[e] + 1e-9);
        const to = [...by].sort((x, y) => y[1] - x[1])[0]?.[0];
        if (to !== undefined) for (const u of q) asg[u] = to;
      });
    }
    return asg;
  };
  /** Set S in connected parts over land. */
  const parts = (S: number[]) => {
    const left = new Set(S), out: number[][] = [];
    for (const s0 of S) {
      if (!left.has(s0)) continue;
      left.delete(s0);
      const q = [s0];
      for (let h = 0; h < q.length; h++) {
        const u = q[h];
        for (let e = start[u]; e < start[u + 1]; e++) if (land[e] && left.has(nbr[e])) { left.delete(nbr[e]); q.push(nbr[e]); }
      }
      out.push(q);
    }
    return out;
  };
  const touches = (S: number[], d: number) => S.some((u) => { for (let e = start[u]; e < start[u + 1]; e++) if (land[e] && a[nbr[e]] === d) return true; return false; });
  const neighborsOf = (S: number[], d: number) => {
    const w = new Set<number>();
    for (const u of S) for (let e = start[u]; e < start[u + 1]; e++) if (land[e] && a[nbr[e]] !== d) w.add(a[nbr[e]]);
    return w;
  };
  const popOf = (S: number[]) => S.reduce((t, u) => t + pop[u], 0);
  const sums = (asg: Int32Array) => {
    const A = new Float64Array(k + 1), per = new Float64Array(k + 1);
    for (let u = 0; u < n; u++) {
      const d = asg[u];
      A[d] += area[u]; per[d] += outer[u];
      for (let e = start[u]; e < start[u + 1]; e++) if (asg[nbr[e]] !== d) per[d] += elen[e];
    }
    return { A, per };
  };
  /** Compactness gained (fall of the summed inverse Polsby-Popper) per person if S goes to district `to`. */
  const gain = (S: number[], to: number, A: Float64Array, per: Float64Array) => {
    const inS = new Set(S), dA = new Map<number, number>(), dR = new Map<number, number>();
    const add = (m: Map<number, number>, d: number, x: number) => m.set(d, (m.get(d) ?? 0) + x);
    for (const u of S) {
      const d = a[u];
      add(dA, d, -area[u]); add(dA, to, area[u]); add(dR, d, -outer[u]); add(dR, to, outer[u]);
      for (let e = start[u]; e < start[u + 1]; e++) {
        const v = nbr[e], ln = elen[e], w = a[v];
        if (w !== d) add(dR, d, -ln);
        if (inS.has(v)) continue;
        if (w === d) add(dR, d, ln);
        if (w !== to) add(dR, to, ln); else add(dR, to, -ln);
      }
    }
    let g = 0;
    for (const [d, x] of dA) {
      const A2 = A[d] + x, R2 = per[d] + (dR.get(d) ?? 0);
      if (A2 <= 0) return -1;
      g += (per[d] * per[d] / A[d] - R2 * R2 / A2) / (4 * Math.PI);
    }
    return g / Math.max(popOf(S), 1);
  };
  let over = false; // (more county splits than allowed)
  const splitsOf = (asg: Int32Array) => { const s = new Set<number>(), c = new Set<number>(); for (let u = 0; u < n; u++) { s.add(county[u] * (k + 1) + asg[u]); c.add(county[u]); } return s.size - c.size; };
  type Cand = { g: number; kind: string; to: number; S: number[]; id: string };
  /** Convex hull (monotone chain) of these precincts' centroids: vertex precincts in counterclockwise order. */
  const hull = (ids: number[]) => {
    const P = ids.slice().sort((p, q) => xy[2 * p] - xy[2 * q] || xy[2 * p + 1] - xy[2 * q + 1]);
    const cross = (o: number, p: number, q: number) =>
      (xy[2 * p] - xy[2 * o]) * (xy[2 * q + 1] - xy[2 * o + 1]) - (xy[2 * p + 1] - xy[2 * o + 1]) * (xy[2 * q] - xy[2 * o]);
    const lower: number[] = [], upper: number[] = [];
    for (const p of P) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop(); lower.push(p); }
    for (let i = P.length - 1; i >= 0; i--) { const p = P[i]; while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop(); upper.push(p); }
    return lower.slice(0, -1).concat(upper.slice(0, -1));
  };
  const candidates = (d: number, A: Float64Array, per: Float64Array): Cand[] => {
    const mine: number[] = [];
    for (let u = 0; u < n; u++) if (a[u] === d) mine.push(u);
    if (mine.length < 4) return [];
    const H = hull(mine);
    if (H.length < 3) return [];
    // each precinct's depth inside the hull (distance to its nearest side; > 0 inside), within the hull's box
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const h of H) { x0 = Math.min(x0, xy[2 * h]); x1 = Math.max(x1, xy[2 * h]); y0 = Math.min(y0, xy[2 * h + 1]); y1 = Math.max(y1, xy[2 * h + 1]); }
    const sides = H.map((p, i) => {
      const q = H[(i + 1) % H.length], dx = xy[2 * q] - xy[2 * p], dy = xy[2 * q + 1] - xy[2 * p + 1], L = Math.hypot(dx, dy) || 1;
      return [dy / L, -dx / L, xy[2 * p], xy[2 * p + 1]];
    });
    const depth = new Map<number, number>();
    for (let u = 0; u < n; u++) {
      const x = xy[2 * u], y = xy[2 * u + 1];
      if (x < x0 || x > x1 || y < y0 || y > y1) continue;
      let mx = -Infinity;
      for (const [nx, ny, px, py] of sides) mx = Math.max(mx, nx * (x - px) + ny * (y - py));
      if (-mx > 0) depth.set(u, -mx);
    }
    const gap = [...depth.keys()].filter((u) => a[u] !== d);
    const bays = parts(gap).map((b) => ({ b, ar: b.reduce((t, u) => t + area[u], 0) })).sort((p, q) => q.ar - p.ar).slice(0, 6).map((x) => x.b);
    const sets = new Map<string, Cand>();
    const put = (to: number, S: number[], kind: string, keep = false) => {
      const id = `${to}|${S.slice().sort((p, q) => p - q).join(",")}`;
      if (keep && sets.has(id)) return;
      sets.set(id, { g: 0, kind, to, S, id });
    };
    const popMine = popOf(mine);
    for (const bay of bays) {
      const o = bay.slice().sort((p, q) => depth.get(q)! - depth.get(p)!);
      const cum: number[] = [];
      o.reduce((t, u) => { cum.push(t + pop[u]); return t + pop[u]; }, 0);
      const total = cum[cum.length - 1];
      for (const fr of [0.125, 0.25, 0.5, 1]) {
        let idx = cum.findIndex((c) => c >= fr * total);
        if (idx < 0) idx = cum.length - 1;
        for (const S of parts(o.slice(0, Math.max(1, idx + 1)))) if (popOf(S) <= I.ideal && touches(S, d)) put(d, S, "fill");
      }
      // arms: the district beyond a line through the bay's deepest point that touches the district
      const rim = o.find((u) => { for (let e = start[u]; e < start[u + 1]; e++) if (land[e] && a[nbr[e]] === d) return true; return false; });
      if (rim === undefined) continue;
      for (let j = 0; j < 12; j++) {
        const th = (j * Math.PI) / 12, cx = Math.cos(th), cy = Math.sin(th);
        const plus: number[] = [], minus: number[] = [];
        for (const u of mine) ((xy[2 * u] - xy[2 * rim]) * cx + (xy[2 * u + 1] - xy[2 * rim + 1]) * cy > 0 ? plus : minus).push(u);
        for (const half of [plus, minus]) {
          if (!half.length || popOf(half) > popMine / 2) continue; // (the smaller part is the arm)
          for (const S of parts(half)) for (const w of neighborsOf(S, d)) put(w, S, "arm");
        }
      }
    }
    // tips: the district's parts of the counties at the hull's corners (the ends of arms)
    for (const c of new Set(H.map((h) => county[h]))) {
      const part = mine.filter((u) => county[u] === c);
      if (popOf(part) > popMine / 2) continue;
      for (const S of parts(part)) for (const w of neighborsOf(S, d)) put(w, S, "county tip", true);
    }
    const out: Cand[] = [];
    for (const c of sets.values()) { c.g = gain(c.S, c.to, A, per); if (c.g > 0) out.push(c); }
    // over the limit on county splits: the district's part of each county it shares, to the districts with the rest, the fewest people first
    if (over) for (const c of new Set(mine.map((u) => county[u]))) {
      const part = mine.filter((u) => county[u] === c), P = popOf(part);
      if (P > I.ideal / 2 || part.length === mine.length) continue;
      const to = new Set<number>();
      for (const u of part) for (let e = start[u]; e < start[u + 1]; e++) if (land[e] && county[nbr[e]] === c && a[nbr[e]] !== d) to.add(a[nbr[e]]);
      for (const w of to) out.push({ g: 1e6 - P / I.ideal, kind: "county part", to: w, S: part, id: `${w}|c${c}|${d}` });
    }
    return out;
  };

  // ------------------------------------------------------------ the search
  let changes = 0, fails = 0;
  // (Medium also when stuck short of a requirement, such as the county limit: more small changes seldom reach it; user, 2027-01-01)
  const enough = () => ((changes >= I.limit.changes || fails >= I.limit.fails) && I.met()) || (!!I.origin && fails >= I.limit.fails);
  const ended = () => stop() || enough() || performance.now() >= until;
  const take = (b: Int32Array) => {
    const kb = I.key(b);
    if (kb === null || kb <= cur! || allPieces(b).length > Math.max(k, allPieces(a).length)) { fails++; I.tried?.(b); return false; }
    a = b; cur = kb; changes++; fails = 0;
    return true;
  };
  /** The districts of S, `to` and their neighbors, for the repair; null if moving S cuts a district into more pieces. */
  const around = (b: Int32Array, S: number[], to: number): [Uint8Array, number] | null => {
    const ds = new Set<number>([to, ...S.map((u) => a[u])]);
    for (const d of ds) if (!b.includes(d) || piecesOf(b, land, d) > piecesOf(a, land, d) || piecesOf(b, usable, d) > piecesOf(a, usable, d)) return null;
    const act = new Uint8Array(k + 1);
    for (const d of ds) act[d] = 1;
    for (let u = 0; u < n; u++) if (ds.has(a[u])) for (let e = start[u]; e < start[u + 1]; e++) if (a[nbr[e]] !== a[u]) act[a[nbr[e]]] = 1;
    return [act, act.reduce((t, x) => t + x, 0)];
  };
  /** Medium: see `origin`. */
  const gentle = (o: Int32Array) => {
    let may = new Uint8Array(n);
    for (let u = 0; u < n; u++) for (let e = start[u]; e < start[u + 1]; e++) if (o[nbr[e]] !== o[u]) { may[u] = 1; break; }
    const now = a;
    a = o;
    const { A, per } = sums(o);
    over = cap >= 0 && splitsOf(o) > cap;
    let list: Cand[] = [];
    for (let d = 1; d <= k; d++) list = list.concat(candidates(d, A, per));
    list.sort((p, q) => q.g - p.g);
    a = now;
    const smooth = () => { allow = may; stage(); if (take(anneal(Int32Array.from(a), everyone, PER_D * k * 2, 3e-5, 3e-6))) { say?.("smoothed", a); return true; } return false; };
    smooth();
    for (let more = true; more && !ended();) {
      more = false;
      const left: Cand[] = [];
      for (const c of list) {
        if (ended()) break;
        const S = c.S.filter((u) => a[u] !== c.to && a[u] === o[u]);
        if (!S.length) continue;
        const b = Int32Array.from(a);
        for (const u of S) b[u] = c.to;
        const act = around(b, S, c.to);
        if (!act) { left.push(c); continue; }
        const m2 = Uint8Array.from(may);
        for (const u of S) { m2[u] = 1; for (let e = start[u]; e < start[u + 1]; e++) m2[nbr[e]] = 1; }
        allow = m2;
        stage();
        if (take(anneal(b, act[0], PER_D * act[1], 3e-4, 3e-6))) { may = m2; more = true; say?.(`${c.kind} of ${S.length} precincts`, a); } else left.push(c);
      }
      list = left;
      if (more) smooth();
    }
  };
  /** The districts that differ between a and b, and their neighbors: what a repair of b works on. */
  const changed = (b: Int32Array): [Uint8Array, number] => {
    const ds = new Uint8Array(k + 1);
    for (let u = 0; u < n; u++) if (a[u] !== b[u]) { ds[a[u]] = 1; ds[b[u]] = 1; }
    const act = Uint8Array.from(ds);
    for (let u = 0; u < n; u++) if (ds[b[u]]) for (let e = start[u]; e < start[u + 1]; e++) act[b[nbr[e]]] = 1;
    return [act, act.reduce((t, x) => t + x, 0)];
  };
  /** Heavy's next map to try: a redraw, or with a county limit as often whole counties moved. */
  let byCounty = false;
  const next = (asg: Int32Array) => { byCounty = cap >= 0 && I.rand() < 0.5; if (!byCounty) return I.redraw!(asg); stage(); return attach(countyMoves(asg)); };
  let champ = a, champKey: number = cur, idle = 0, kicked = 0; // the best map; the work goes on from a shaken-up copy of it
  const tell = (s: string) => { if (cur! > champKey) say?.(s, a); };
  /** Stuck: note the map if it is the best, then shake the best one up; false once `kicks` in a row gave nothing. */
  const kick = () => {
    if (cur! > champKey) { champ = a; champKey = cur!; idle = 0; } else if (kicked) idle++;
    while (idle < I.kicks && performance.now() < until && !stop()) {
      a = champ;
      stage();
      let b: Int32Array;
      if (I.redraw) { // (Heavy: a few redraws in a row, each repaired)
        b = a;
        for (let j = 0, m = 1 + (kicked++ % 3); j < m && performance.now() < until; j++) {
          const c = next(a);
          if (!c) continue;
          const [act, cnt] = changed(c);
          a = b = anneal(c, act, PER_D * cnt, 1e-3, 1e-5);
          stage();
        }
      } else b = anneal(Int32Array.from(champ), everyone, PER_D * k * 4, KICK_T[kicked++ % KICK_T.length], 1e-5);
      const kb = I.key(b);
      I.tried?.(b);
      if (kb === null) { idle++; continue; }
      a = b; cur = kb;
      failed.clear(); gained = false; dry = 0;
      return true;
    }
    return false;
  };
  /** Heavy's search: redraw, repair and smooth, and go on from the result if it ranks higher, or at times when lower (see Heat). */
  function redraws(h: Heat) {
    const soft = I.soft ?? ((x: number) => x), own = h.keen * Math.pow(h.mild / h.keen, I.rand());
    let at = soft(I.key(a)!); // (key first: soft reads its map)
    for (let i = 0; !ended(); i++) {
      if (i % h.round === 0 && cur! < champKey) { a = champ; cur = champKey; at = soft(I.key(a)!); }
      const T = I.met() ? own : h.hot * Math.pow(h.cold / h.hot, (i % h.round) / h.round);
      const c = next(a);
      if (!c) { fails++; continue; }
      const [act, cnt] = changed(c);
      stage();
      const b = anneal(c, act, h.steps * cnt, 3e-4, 1e-5), kb = I.key(b);
      const to = kb === null ? 0 : soft(kb);
      fails++;
      if (kb === null || (to < at && kb <= champKey && I.rand() >= Math.exp((to - at) / T))) { I.tried?.(b); continue; }
      a = b; cur = kb; at = to;
      if (cur > champKey) { champ = a; champKey = cur; changes++; fails = 0; say?.("redrawn", a); } else I.tried?.(b);
    }
  }
  const failed = new Set<string>();
  let gained = false, dry = 0;
  if (orig) { gentle(orig); return a; }
  if (heat) { redraws(heat); return cur! > champKey ? a : champ; }
  stage();
  for (const T of [3e-4, 1e-4]) { if (!ended()) take(anneal(Int32Array.from(a), everyone, PER_D * k * 2, T, 3e-6)); }
  tell("smoothed");
  const cache = new Map<number, { sig: string; c: Cand[] }>();
  const sigOf = (d: number) => { let h = 0, c = 0; for (let u = 0; u < n; u++) if (a[u] === d) { h = (h * 31 + u) | 0; c++; } return `${c}:${h}`; };
  while (!ended()) {
    const { A, per } = sums(a);
    over = cap >= 0 && splitsOf(a) > cap;
    let cands: Cand[] = [];
    for (let d = 1; d <= k; d++) {
      const sig = sigOf(d) + over, hit = cache.get(d);
      if (!hit || hit.sig !== sig) cache.set(d, { sig, c: candidates(d, A, per) });
      cands = cands.concat(cache.get(d)!.c);
    }
    cands = cands.filter((c) => !failed.has(c.id)).sort((p, q) => q.g - p.g);
    if (!cands.length) {
      failed.clear(); // everything was tried: a whole-map reshuffle, then everything again
      stage();
      if (take(anneal(Int32Array.from(a), everyone, PER_D * k * 2, 5e-4, 3e-6))) { gained = true; tell("reshuffled"); }
      dry = gained ? 0 : dry + 1;
      gained = false;
      if (dry >= DRY && (I.met() || !kick())) break;
      continue;
    }
    for (const c of cands) {
      if (ended()) break;
      if (c.S.some((u) => a[u] === c.to)) continue;
      failed.add(c.id);
      const b = Int32Array.from(a);
      const ds = new Set<number>([c.to, ...c.S.map((u) => a[u])]);
      for (const u of c.S) b[u] = c.to;
      let okMove = true;
      for (const d of ds) {
        if (!b.includes(d) || piecesOf(b, land, d) > piecesOf(a, land, d) || piecesOf(b, usable, d) > piecesOf(a, usable, d)) { okMove = false; break; }
      }
      if (!okMove) continue;
      const act = new Uint8Array(k + 1);
      for (const d of ds) act[d] = 1;
      for (let u = 0; u < n; u++) {
        if (!ds.has(a[u])) continue;
        for (let e = start[u]; e < start[u + 1]; e++) if (a[nbr[e]] !== a[u]) act[a[nbr[e]]] = 1;
      }
      let cnt = 0;
      for (let d = 1; d <= k; d++) cnt += act[d];
      stage();
      if (take(anneal(b, act, PER_D * cnt, 3e-4, 3e-6))) { gained = true; tell(`${c.kind} of ${c.S.length} precincts`); break; }
    }
  }
  return cur! > champKey ? a : champ;
}
