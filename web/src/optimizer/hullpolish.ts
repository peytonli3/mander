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
// (user, 2026-12-28), and it is stuck: the best map is shaken up (a hot annealing) and cleaned again, until `kicks` shake-ups in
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
  protect: boolean; // keep every seat the party wins now (false: Unbiased)
  hold?: Float64Array; // shares not to go under while the district is short of that line (the shape stage: as drawn; 0 = none)
  margin: number; // the setting's line above 50% (seats past it are kept past it too)
  rand: () => number;
  kicks: number; // shake-ups in a row without a better map before it ends (0: none)
  key: (asg: Int32Array) => number | null; // the site's ranking of a map, null if it breaks a rule
}

const KICK_T = [1e-3, 3e-3, 1e-2]; // the shake-ups' starting temperatures, in turn
const DRY = 3; // rounds in a row without a gain before it counts as stuck
const PER_D = 20_000; // repair proposals per district involved

export function hullPolish(I: HullInput, a0: Int32Array, until: number, stop: () => boolean, say?: (s: string, asg: Int32Array) => void): Int32Array {
  const { n, seats: k, start, nbr, elen, usable, land, pop, own, tp, area, outer, county, xy } = I;
  let a: Int32Array = Int32Array.from(a0); // labels 1..k
  let cur = I.key(a);
  if (cur === null) return a;
  // CSR reverse entries and sources (for the repair's list of border links)
  const src = new Int32Array(nbr.length), rev = new Int32Array(nbr.length).fill(-1);
  for (let u = 0; u < n; u++) for (let e = start[u]; e < start[u + 1]; e++) src[e] = u;
  for (let u = 0; u < n; u++) for (let e = start[u]; e < start[u + 1]; e++) {
    const v = nbr[e];
    for (let f = start[v]; f < start[v + 1]; f++) if (nbr[f] === u) { rev[e] = f; break; }
  }
  const mark = new Int32Array(n);
  let stamp = 0;
  const queue = new Int32Array(n);

  // ------------------------------------------------------------ the repair (hull_polish.c anneal)
  let thr = new Float64Array(k + 1);
  let wsafe = 0, cush = 1;
  const line = new Float64Array(k + 1), reps = I.mem.reduce((x, y) => x + y, 0); // (line: added to a district's share: its last seat won, against a half)
  const at = I.margin !== 0 ? Math.abs(I.margin) / (Math.abs(I.margin) + 0.05) : 1;
  const stage = () => {
    const D = new Float64Array(k + 1), V = new Float64Array(k + 1);
    for (let i = 0; i < n; i++) { D[a[i]] += own[i]; V[a[i]] += tp[i]; }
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
  const fPop = (P: number) => { const e = P > I.hi ? (P - I.hi) / I.ideal : P < I.lo ? (I.lo - P) / I.ideal : 0; return WP * e + WP2 * e * e; };
  const fVote = (D: number, V: number, t0: number) => { const e = t0 - D / V; return e > 0 ? WP * e + WP2 * e * e : 0; };
  const safe = (D: number, V: number, d: number) => { const m = D / V + line[d] - 0.5 - Math.min(I.margin, 0); if (m <= 0) return 0; const q = m / (m + 0.05); return q <= at ? q : at + cush * (q - at); };
  /** u's neighbors in district d over the links in `mask` still meet without u (need1: u must have one). */
  const holds = (asg: Int32Array, mask: Uint8Array, u: number, d: number, need1: boolean) => {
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
  const anneal = (asg: Int32Array, active: Uint8Array, steps: number, T0: number, T1: number) => {
    const P = Float64Array.from(I.base), D = new Float64Array(k + 1), V = new Float64Array(k + 1), A = new Float64Array(k + 1), R = new Float64Array(k + 1);
    for (let u = 0; u < n; u++) {
      const d = asg[u];
      P[d] += pop[u]; D[d] += own[u]; V[d] += tp[u]; A[d] += area[u]; R[d] += outer[u];
      for (let e = start[u]; e < start[u + 1]; e++) if (asg[nbr[e]] !== d) R[d] += elen[e];
    }
    let S = 0, Z = 0;
    for (let d = 1; d <= k; d++) { S += R[d] * R[d] / (4 * Math.PI * A[d]); Z += safe(D[d], V[d], d); }
    const pos = new Int32Array(nbr.length).fill(-1), lst = new Int32Array(nbr.length);
    let m = 0;
    for (let e = 0; e < nbr.length; e++) {
      const u = src[e], v = nbr[e];
      if (land[e] && asg[u] !== asg[v] && active[asg[u]] && active[asg[v]]) { pos[e] = m; lst[m++] = e; }
    }
    const lam = steps > 1 ? Math.pow(T1 / T0, 1 / steps) : 1;
    let T = T0;
    for (let it = 0; it < steps && m; it++, T *= lam) {
      const q = lst[Math.floor(I.rand() * m)], u = src[q], s = asg[u], t = asg[nbr[q]];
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
      let Zn = Z;
      if (wsafe > 0) { Zn += safe(Ds, Vs, s) + safe(Dt, Vt, t) - safe(D[s], V[s], s) - safe(D[t], V[t], t); dE -= wsafe * (Zn - Z); }
      if (dE > 0 && I.rand() >= Math.exp(-dE / T)) continue;
      if (!holds(asg, land, u, s, true) || !holds(asg, usable, u, s, true)) continue;
      asg[u] = t;
      P[s] -= pop[u]; P[t] += pop[u]; D[s] = Ds; D[t] = Dt; V[s] = Vs; V[t] = Vt; A[s] = As; A[t] = At; R[s] = Rs; R[t] = Rt; S = Sn; Z = Zn;
      for (let e = start[u]; e < start[u + 1]; e++) {
        if (!land[e]) continue;
        const w = asg[nbr[e]], on = w !== t && active[w] === 1;
        for (const g of [e, rev[e]]) {
          if (g < 0) continue;
          if (on && pos[g] < 0) { pos[g] = m; lst[m++] = g; } else if (!on && pos[g] >= 0) { const l = lst[--m]; lst[pos[g]] = l; pos[l] = pos[g]; pos[g] = -1; }
        }
      }
    }
    return asg;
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
    return out;
  };

  // ------------------------------------------------------------ the search
  const take = (b: Int32Array) => {
    const kb = I.key(b);
    if (kb === null || kb <= cur!) return false;
    a = b; cur = kb;
    return true;
  };
  const everyone = new Uint8Array(k + 1).fill(1);
  let champ = a, champKey = cur, idle = 0, kicked = 0; // the best map; the work goes on from a shaken-up copy of it
  const tell = (s: string) => { if (cur! > champKey) say?.(s, a); };
  /** Stuck: note the map if it is the best, then shake the best one up; false once `kicks` in a row gave nothing. */
  const kick = () => {
    if (cur! > champKey) { champ = a; champKey = cur!; idle = 0; } else if (kicked) idle++;
    while (idle < I.kicks && performance.now() < until && !stop()) {
      a = champ;
      stage();
      const b = anneal(Int32Array.from(champ), everyone, PER_D * k * 4, KICK_T[kicked++ % KICK_T.length], 1e-5), kb = I.key(b);
      if (kb === null) { idle++; continue; }
      a = b; cur = kb;
      failed.clear(); gained = false; dry = 0;
      return true;
    }
    return false;
  };
  const failed = new Set<string>();
  let gained = false, dry = 0;
  stage();
  for (const T of [3e-4, 1e-4]) { if (!stop() && performance.now() < until) take(anneal(Int32Array.from(a), everyone, PER_D * k * 2, T, 3e-6)); }
  tell("smoothed");
  const cache = new Map<number, { sig: string; c: Cand[] }>();
  const sigOf = (d: number) => { let h = 0, c = 0; for (let u = 0; u < n; u++) if (a[u] === d) { h = (h * 31 + u) | 0; c++; } return `${c}:${h}`; };
  while (performance.now() < until && !stop()) {
    const { A, per } = sums(a);
    let cands: Cand[] = [];
    for (let d = 1; d <= k; d++) {
      const sig = sigOf(d), hit = cache.get(d);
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
      if (dry >= DRY && !kick()) break;
      continue;
    }
    for (const c of cands) {
      if (performance.now() >= until || stop()) break;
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
