// Evening out a drawing's population (user, 2026-12-25), before the polisher's searches (optimize.worker.ts).
//
// fillEmpty: districts with no precincts get land: undrawn areas, and the districts with the most people to spare, are
//   split with random spanning trees (as ReCom does) into parts of equal population. An empty drawing becomes a random map.
// evenOut: a surplus is often several districts away from the shortage, and re-splitting one pair of neighbors at a time
//   (ReCom) can't carry it there. So it is treated as a flow: how many people must cross each border between districts so
//   that every district ends up even, with the least movement in total (a Laplacian system over the districts). The
//   largest flows are carried out one at a time by moving border precincts, and the flow is worked out again after each.
//   Once what is left is a few precincts' worth, single precincts are moved or swapped between the most uneven neighbors.

import { seatShare } from "../shared/members";
import { seatSafety } from "../shared/metrics";

export interface Units {
  n: number;
  start: Int32Array; nbr: Int32Array; elen: Float64Array; // CSR adjacency, shared lengths (0 = water or link)
  usable: Uint8Array; // per entry: districts may rely on it
  land: Uint8Array; // per entry: a shared boundary over land
  pop: Float64Array;
  county?: Int32Array;
  xy?: Float64Array;
  mem?: Int32Array; // reps per district (index 1..; none: one each); `tol` is of one rep's population
}

/** One rep's population, and what each district's reps past its first add to it (taken off its population, every district is
 *  measured against one rep's). */
const shape = (mem: Int32Array | undefined, seats: number, tot: number) => {
  const m = mem ?? new Int32Array(seats + 1).fill(1, 1), ideal = tot / m.reduce((a, b) => a + b, 0);
  return { m, ideal, extra: Float64Array.from(m, (k) => (k > 1 ? (k - 1) * ideal : 0)) };
};
/** Seats past the line, of a district with k reps. */
const seatsPast = (share: number, k: number, thr: number) => { let w = 0; while (w < k && seatShare(share, w + 1, k) > thr) w++; return w; };
/** How many of its seats each district should keep for `wins` in all: the safest ones. */
const safest = (share: (d: number) => number, m: Int32Array, wins: number): Int32Array => {
  const all: [number, number][] = [], out = new Int32Array(m.length);
  for (let d = 1; d < m.length; d++) for (let j = 1; j <= m[d]; j++) all.push([seatShare(share(d), j, m[d]), d]);
  for (const [, d] of all.sort((x, y) => y[0] - x[0]).slice(0, wins)) out[d]++;
  return out;
};

/** Seats to keep while evening out: at least `wins` where `own` votes pass `thr` of own + other. `aim`: the party's share of each
 *  district as drawn, where it leads (0: it doesn't), whose safety is given up last (user, 2026-12-29: a district at D+9.5 with
 *  the margin at +10 was not protected at all). */
export interface Keep { own: Float64Array; other: Float64Array; thr: number; wins: number; aim: Float64Array }

/** The safety of a district's seats (the site's: margin / (margin + 10 points)), from a tie, or from the line of In reach. */
const worth = (share: number, m: number, thr: number) => { let s = 0; for (let j = 1; j <= m; j++) s += seatSafety(seatShare(share, j, m) + 0.5 - Math.min(thr, 0.5)); return s; };
/** How much of that a district has lost since it was drawn. */
const lost = (keep: Keep, d: number, share: number, m: number) => (keep.aim[d] ? Math.max(0, worth(keep.aim[d], m, keep.thr) - worth(share, m, keep.thr)) : 0);

export const worstDev = (a: ArrayLike<number>, pop: ArrayLike<number>, seats: number, mem?: Int32Array) => {
  const P = new Float64Array(seats + 1);
  let tot = 0;
  for (let i = 0; i < pop.length; i++) { P[a[i]] += pop[i]; tot += pop[i]; }
  const { ideal, extra } = shape(mem, seats, tot);
  let w = 0;
  for (let d = 1; d <= seats; d++) w = Math.max(w, Math.abs((P[d] - extra[d]) / ideal - 1));
  return w;
};

/** Give every empty district land (changes `a`); returns how many it filled. */
export function fillEmpty(U: Units, a: Int32Array, seats: number, rand: () => number): number {
  const { n, start, nbr, usable, pop } = U, mem = U.mem ?? new Int32Array(seats + 1).fill(1, 1);
  const count = new Int32Array(seats + 1);
  for (let i = 0; i < n; i++) count[a[i]]++;
  const empty: number[] = [];
  for (let d = 1; d <= seats; d++) if (!count[d]) empty.push(d);
  if (!empty.length) return 0;
  // the connected parts: every undrawn area, and each district's largest part
  interface Region { d: number; nodes: number[]; pop: number; k: number; w: number; take: number[] }
  const seen = new Uint8Array(n), regions: Region[] = [], main = new Map<number, Region>();
  for (let r = 0; r < n; r++) {
    if (seen[r]) continue;
    seen[r] = 1;
    const nodes = [r];
    let p = 0;
    for (let q = 0; q < nodes.length; q++) {
      const u = nodes[q];
      p += pop[u];
      for (let k = start[u]; k < start[u + 1]; k++) {
        const v = nbr[k];
        if (usable[k] && !seen[v] && a[v] === a[u]) { seen[v] = 1; nodes.push(v); }
      }
    }
    const g = { d: a[r], nodes, pop: p, k: a[r] ? 1 : 0, w: a[r] ? mem[a[r]] : 0, take: [] as number[] };
    if (!g.d) regions.push(g);
    else if (!main.has(g.d) || main.get(g.d)!.pop < p) main.set(g.d, g);
  }
  regions.push(...main.values());
  // each empty district to the part whose districts would stay the largest (highest averages)
  empty.sort((x, y) => mem[y] - mem[x]);
  for (let e = 0; e < empty.length; e++) {
    const m = mem[empty[e]];
    let best: Region | null = null;
    for (const g of regions) if (g.nodes.length > g.k && (!best || g.pop / (g.w + m) > best.pop / (best.w + m))) best = g;
    if (!best) return e;
    best.k++; best.w += m; best.take.push(empty[e]);
  }
  // split a connected part into k districts of about the same population
  const uf = new Int32Array(n), inside = new Int32Array(n).fill(-1), parent = new Int32Array(n), sub = new Float64Array(n), cnt = new Int32Array(n);
  const find = (x: number): number => { while (uf[x] !== x) { uf[x] = uf[uf[x]]; x = uf[x]; } return x; };
  let stamp = 0;
  const split = (nodes: number[], labels: number[]) => {
    if (labels.length === 1) { for (const u of nodes) a[u] = labels[0]; return; }
    const k = labels.length, k1 = k >> 1, id = ++stamp, A = labels.slice(0, k1), B = labels.slice(k1);
    const wA = A.reduce((s, d) => s + mem[d], 0), w = wA + B.reduce((s, d) => s + mem[d], 0);
    let tot = 0;
    for (const u of nodes) { inside[u] = id; tot += pop[u]; }
    const edges: number[] = [], from: number[] = [];
    for (const u of nodes) for (let e = start[u]; e < start[u + 1]; e++) if (usable[e] && nbr[e] > u && inside[nbr[e]] === id) { edges.push(e); from.push(u); }
    let bestGap = Infinity, bestSide: number[] | null = null, sideA = true;
    for (let tree = 0; tree < 12 && bestGap > 0.002 * (tot / w); tree++) {
      const ord = edges.map((_, i) => i);
      for (let i = ord.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); const t = ord[i]; ord[i] = ord[j]; ord[j] = t; }
      for (const u of nodes) uf[u] = u;
      const adj = new Map<number, number[]>();
      const link = (x: number, y: number) => { const l = adj.get(x); if (l) l.push(y); else adj.set(x, [y]); };
      let used = 0;
      for (const i of ord) {
        const x = from[i], y = nbr[edges[i]], rx = find(x), ry = find(y);
        if (rx === ry) continue;
        uf[rx] = ry; link(x, y); link(y, x);
        if (++used === nodes.length - 1) break;
      }
      const order = [nodes[0]];
      parent[nodes[0]] = -1;
      for (let r = 0; r < order.length; r++) for (const y of adj.get(order[r]) ?? []) if (y !== parent[order[r]]) { parent[y] = order[r]; order.push(y); }
      for (const u of order) { sub[u] = pop[u]; cnt[u] = 1; }
      for (let r = order.length - 1; r > 0; r--) { sub[parent[order[r]]] += sub[order[r]]; cnt[parent[order[r]]] += cnt[order[r]]; }
      let cut = -1, cutA = true;
      for (let r = 1; r < order.length; r++) {
        const x = order[r];
        for (const isA of k1 === k - k1 && 2 * wA === w ? [true] : [true, false]) {
          const kk = isA ? k1 : k - k1;
          if (cnt[x] < kk || order.length - cnt[x] < k - kk) continue;
          const gap = Math.abs(sub[x] - (tot * (isA ? wA : w - wA)) / w);
          if (gap < bestGap) { bestGap = gap; cut = x; cutA = isA; }
        }
      }
      if (cut < 0) continue;
      const side = [cut];
      for (let q = 0; q < side.length; q++) for (const y of adj.get(side[q]) ?? []) if (y !== parent[side[q]]) side.push(y);
      bestSide = side; sideA = cutA;
    }
    if (!bestSide) { for (const u of nodes) a[u] = labels[0]; return; } // (can't be split: left whole)
    const one = new Set(bestSide), rest = nodes.filter((u) => !one.has(u));
    split(bestSide, sideA ? A : B);
    split(rest, sideA ? B : A);
  };
  for (const g of regions) if (g.take.length) split(g.nodes, [...(g.d ? [g.d] : []), ...g.take]);
  return empty.length;
}

/** Even out the districts' populations to within `tol`; the best map reached by `until` (ms, performance.now) if it can't.
 *  With `keep`: strict refuses every step that goes below the seats to keep; otherwise it only picks precincts in their
 *  favor (winBack below makes up for what is lost). */
export function evenOut(U: Units, from: Int32Array, seats: number, tol: number, rand: () => number, until: number,
  keep: Keep | null = null, strict = true, stop: () => boolean = () => false, onStep: (a: Int32Array, now: Int32Array) => void = () => {}): { assign: Int32Array; dev: number; ok: boolean } {
  const { n, start, nbr, elen, usable, land, pop, county, xy } = U;
  const a = Int32Array.from(from);
  let tot = 0;
  for (let i = 0; i < n; i++) tot += pop[i];
  const { m: mem, ideal, extra } = shape(U.mem, seats, tot), unit = tot / n;
  const P = Float64Array.from(extra, (x) => -x), W = new Float64Array(seats + 1), L = new Float64Array(seats + 1);
  const members: Set<number>[] = Array.from({ length: seats + 1 }, () => new Set<number>());
  for (let i = 0; i < n; i++) { P[a[i]] += pop[i]; members[a[i]].add(i); if (keep) { W[a[i]] += keep.own[i]; L[a[i]] += keep.other[i]; } }
  const move = (u: number, to: number) => {
    const d = a[u];
    P[d] -= pop[u]; P[to] += pop[u];
    members[d].delete(u); members[to].add(u);
    if (keep) { W[d] -= keep.own[u]; L[d] -= keep.other[u]; W[to] += keep.own[u]; L[to] += keep.other[u]; }
    a[u] = to;
  };
  const wins = () => { let w = 0; for (let d = 1; d <= seats; d++) if (W[d] + L[d] > 0) w += seatsPast(W[d] / (W[d] + L[d]), mem[d], keep!.thr); return w; };
  // how far off: what all the districts are past the limit, together (user, 2026-12-26; was the worst district alone, which one
  // precinct too large for any district keeps where it is, so no better map was ever kept). 0: every district within it
  const dev = () => { let w = 0; for (let d = 1; d <= seats; d++) w += Math.max(0, Math.abs(P[d] / ideal - 1) - tol - 1e-12); return w; };
  let best = Int32Array.from(a), bestDev = dev();
  // the seats to keep: the ones won most safely
  const kept = new Uint8Array(seats + 1);
  if (keep) safest((d) => W[d] / (W[d] + L[d] || 1), mem, keep.wins).forEach((g, d) => { kept[d] = g || keep.aim[d] ? 1 : 0; });
  /** How much a district needs the party's voters: not at all, or 1, and 2 while it is less safe than drawn. */
  const need = (d: number) => (!kept[d] ? 0 : lost(keep!, d, W[d] / (W[d] + L[d] || 1), mem[d]) > 0 ? 2 : 1);
  const note = () => { const w = dev(); if (w < bestDev && (!keep || !strict || wins() >= keep.wins)) { bestDev = w; best = Int32Array.from(a); } };
  const over = () => performance.now() >= until || stop();

  /** What has to leave district d together with u so that d stays in one piece: [u], or u and the smaller parts it holds
   *  on; null if that is more than `room` people or everything. */
  const seenAt = new Int32Array(n).fill(-1);
  let tick = 0;
  const leaving = (u: number, d: number, room: number): number[] | null => {
    const t: number[] = [];
    for (let k = start[u]; k < start[u + 1]; k++) if (usable[k] && a[nbr[k]] === d) t.push(nbr[k]);
    if (!t.length) return members[d].size === 1 ? null : [u]; // (a stray precinct)
    if (t.length === 1) return [u];
    const id = ++tick;
    seenAt[u] = id;
    const parts: { nodes: number[]; pop: number }[] = [];
    for (const s of t) {
      if (seenAt[s] === id) continue;
      seenAt[s] = id;
      const nodes = [s];
      let p = 0, need = 0;
      for (const x of t) if (seenAt[x] !== id) need++;
      for (let q = 0; q < nodes.length; q++) {
        const x = nodes[q];
        p += pop[x];
        for (let k = start[x]; k < start[x + 1]; k++) {
          const y = nbr[k];
          if (usable[k] && a[y] === d && seenAt[y] !== id) { seenAt[y] = id; nodes.push(y); if (!parts.length && t.includes(y) && --need === 0) return [u]; }
        }
      }
      parts.push({ nodes, pop: p });
    }
    if (parts.length === 1) return [u];
    parts.sort((x, y) => y.pop - x.pop || y.nodes.length - x.nodes.length);
    const out = [u];
    let p = pop[u];
    for (const g of parts.slice(1)) { p += g.pop; if (p > room) return null; for (const x of g.nodes) out.push(x); }
    return out;
  };
  /** Where a district's people are. */
  const center = (d: number): [number, number, number] => {
    let x = 0, y = 0, m = 0, r = 0;
    for (const u of members[d]) { const w = pop[u] + 1; x += w * xy![2 * u]; y += w * xy![2 * u + 1]; m += w; }
    x /= m; y /= m;
    for (const u of members[d]) r += (pop[u] + 1) * ((xy![2 * u] - x) ** 2 + (xy![2 * u + 1] - y) ** 2);
    return [x, y, r / m];
  };
  const noise = 0.05 + 0.3 * rand();
  /** Move about f people from district i to its neighbor j, border precinct by border precinct; returns the people moved. */
  const carry = (i: number, j: number, f: number, overWater: boolean): number => {
    const ci = xy ? center(i) : null, cj = xy ? center(j) : null, scale = xy ? ci![2] + cj![2] + 1e-9 : 1;
    const touches = (u: number) => { for (let k = start[u]; k < start[u + 1]; k++) if ((overWater ? usable[k] : land[k]) && a[nbr[k]] === j) return true; return false; };
    const front = new Set<number>();
    for (const u of members[i]) if (touches(u)) front.add(u);
    const lean = keep ? need(j) - need(i) : 0; // (from a seat to keep: the other party's voters first)
    const value = (u: number) => {
      let toI = 0, toJ = 0, all = 0, cI = 0, cJ = 0;
      for (let k = start[u]; k < start[u + 1]; k++) {
        const v = nbr[k], l = elen[k];
        all += l;
        if (a[v] === i) { toI += l; if (county && county[v] === county[u]) cI += l; } else if (a[v] === j) { toJ += l; if (county && county[v] === county[u]) cJ += l; }
      }
      let s = all > 0 ? (toJ - toI) / all + (0.4 * (cJ - cI)) / all : 0;
      if (xy) s += (1.2 * (((xy[2 * u] - ci![0]) ** 2 + (xy[2 * u + 1] - ci![1]) ** 2) - ((xy[2 * u] - cj![0]) ** 2 + (xy[2 * u + 1] - cj![1]) ** 2))) / scale;
      if (lean) { const t = keep!.own[u] + keep!.other[u]; if (t > 0) s += 5 * lean * (keep!.own[u] / t - 0.5); }
      return s + noise * rand();
    };
    let left = f;
    while (left > 0 && front.size && members[i].size > 1) {
      const list = [...front].filter((u) => pop[u] < 2 * left).map((u) => [value(u), u] as [number, number]).sort((x, y) => y[0] - x[0]);
      let done = false;
      for (const [, u] of list.slice(0, 40)) {
        const go = leaving(u, i, Math.max(left * 1.2, pop[u]));
        if (!go || go.length >= members[i].size) continue;
        for (const x of go) { move(x, j); front.delete(x); left -= pop[x]; }
        for (const x of go) for (let k = start[x]; k < start[x + 1]; k++) if ((overWater ? usable[k] : land[k]) && a[nbr[k]] === i) front.add(nbr[k]);
        done = true;
        break;
      }
      if (!done) break;
      if (over()) break;
    }
    return f - left;
  };
  /** Move one precinct, or swap two, between i and j so that closest to f people go from i to j, if it brings the two
   *  closer to even than they are. */
  const fine = (i: number, j: number, f: number): boolean => {
    const edge = (x: number, y: number) => { const out: number[] = []; for (const u of members[x]) for (let k = start[u]; k < start[u + 1]; k++) if (land[k] && a[nbr[k]] === y) { out.push(u); break; } return out; };
    const I = edge(i, j), J = edge(j, i);
    const cost = (x: number) => (P[i] - x - ideal) ** 2 + (P[j] + x - ideal) ** 2, now = cost(0);
    const opts: [number, number, number][] = [];
    for (const u of I) { opts.push([Math.abs(pop[u] - f), u, -1]); for (const v of J) opts.push([Math.abs(pop[u] - pop[v] - f), u, v]); }
    for (const v of J) opts.push([Math.abs(-pop[v] - f), -1, v]);
    opts.sort((x, y) => x[0] - y[0]);
    for (const [, u, v] of opts.slice(0, 60)) {
      const x = (u >= 0 ? pop[u] : 0) - (v >= 0 ? pop[v] : 0);
      if (cost(x) >= now - 1e-6) continue;
      if (u >= 0) { const g = leaving(u, i, pop[u]); if (!g || g.length !== 1) continue; move(u, j); }
      if (v >= 0) {
        const g = leaving(v, j, pop[v]);
        let near = false;
        for (let k = start[v]; k < start[v + 1]; k++) if (land[k] && a[nbr[k]] === i) near = true;
        if (!near || !g || g.length !== 1) { if (u >= 0) move(u, i); continue; }
        move(v, i);
      }
      return true;
    }
    return false;
  };

  /** How far neighbors are willing to pass people on (lowered where a transfer got stuck). */
  const ease = new Map<number, number>();
  const key = (i: number, j: number) => (i < j ? i * (seats + 1) + j : j * (seats + 1) + i);
  const neighbors = () => {
    const m = new Map<number, boolean>(); // pair -> joined over land
    for (let u = 0; u < n; u++) for (let k = start[u]; k < start[u + 1]; k++) {
      const v = nbr[k];
      if (v < u || a[u] === a[v] || !a[u] || !a[v] || !usable[k]) continue;
      const c = key(a[u], a[v]);
      if (land[k]) m.set(c, true); else if (!m.has(c)) m.set(c, false);
    }
    return m;
  };
  /** The people to pass over each border so that every district ends up even (conjugate gradients). */
  const flows = (pairs: Map<number, boolean>): { i: number; j: number; f: number; land: boolean }[] => {
    const es = [...pairs].map(([c, l]) => ({ i: Math.floor(c / (seats + 1)), j: c % (seats + 1), w: (ease.get(c) ?? 1) * (l ? 1 : 0.02), land: l }));
    const b = Float64Array.from(P, (p, d) => (d ? p - ideal : 0)), x = new Float64Array(seats + 1);
    const mul = (v: Float64Array) => { const o = new Float64Array(seats + 1); for (const e of es) { const t = e.w * (v[e.i] - v[e.j]); o[e.i] += t; o[e.j] -= t; } return o; };
    const diag = new Float64Array(seats + 1);
    for (const e of es) { diag[e.i] += e.w; diag[e.j] += e.w; }
    const r = Float64Array.from(b), z = r.map((q, d) => (diag[d] ? q / diag[d] : 0)), p = Float64Array.from(z);
    let rz = r.reduce((s, q, d) => s + q * z[d], 0);
    for (let it = 0; it < 4 * seats + 20 && rz > 1e-3; it++) {
      const Ap = mul(p), al = rz / (p.reduce((s, q, d) => s + q * Ap[d], 0) || 1);
      for (let d = 1; d <= seats; d++) { x[d] += al * p[d]; r[d] -= al * Ap[d]; z[d] = diag[d] ? r[d] / diag[d] : 0; }
      const rz2 = r.reduce((s, q, d) => s + q * z[d], 0), be = rz2 / rz;
      rz = rz2;
      for (let d = 1; d <= seats; d++) p[d] = z[d] + be * p[d];
    }
    return es.map((e) => { const f = e.w * (x[e.i] - x[e.j]); return f >= 0 ? { i: e.i, j: e.j, f, land: e.land } : { i: e.j, j: e.i, f: -f, land: e.land }; });
  };
  const guarded = (act: () => number | boolean, touched: number[]): boolean => {
    if (!keep || !strict) return Boolean(act());
    const w0 = wins(), was = touched.map((d) => [...members[d]]);
    const r = Boolean(act());
    if (r && w0 >= keep.wins && wins() < keep.wins) { touched.forEach((d, t) => { for (const u of was[t]) if (a[u] !== d) move(u, d); }); return false; }
    return r;
  };

  const barred = new Map<number, number>(); // pairs that had nothing left to improve -> when to try again
  for (let step = 0, idle = 0; bestDev > 0 && !over(); step++) {
    if (step % 20 === 0) onStep(best, a);
    const pairs = neighbors();
    // far from even: the flow; the pair with the most to pass on, from a district that has it
    let big: { i: number; j: number; f: number; land: boolean } | null = null, top = 0;
    if (step < 60 * seats) {
      for (const e of flows(pairs)) {
        if (e.f < 1.5 * unit || members[e.i].size < 2) continue;
        const v = e.f * (P[e.i] > ideal ? 1 : 0.25) * (0.8 + 0.4 * rand());
        if (v > top) { top = v; big = e; }
      }
    }
    if (big) {
      const e = big, want = Math.min(e.f, 0.6 * (P[e.i] + extra[e.i]));
      let got = 0;
      const ok = guarded(() => (got = carry(e.i, e.j, want, !e.land)) > 0, [e.i, e.j]);
      const c = key(e.i, e.j);
      if (!ok || got < 0.3 * want) ease.set(c, Math.max(1e-4, (ease.get(c) ?? 1) * 0.3));
      else if (ease.has(c)) ease.set(c, Math.min(1, ease.get(c)! * 1.3));
      note();
      continue;
    }
    // close: the most uneven neighbors trade single precincts
    const list = [...pairs].filter(([c, l]) => l && (barred.get(c) ?? 0) <= step)
      .map(([c]) => { const i = Math.floor(c / (seats + 1)), j = c % (seats + 1); return P[i] >= P[j] ? [P[i] - P[j], i, j] : [P[j] - P[i], j, i]; })
      .sort((x, y) => y[0] - x[0]);
    if (!list.length) { if (++idle > 20) break; barred.clear(); step += 1; continue; }
    const [gap, i, j] = list[Math.min(list.length - 1, Math.floor(rand() * rand() * 3))];
    if (guarded(() => fine(i, j, gap / 2), [i, j])) { idle = 0; for (const c of barred.keys()) { const x = Math.floor(c / (seats + 1)), y = c % (seats + 1); if (x === i || x === j || y === i || y === j) barred.delete(c); } }
    else barred.set(key(i, j), step + 5 * seats);
    note();
  }
  return { assign: best, dev: bestDev, ok: bestDev <= 0 };
}

/** Win back seats at even population: border precincts are traded (simulated annealing) until `keep.wins` districts pass the
 *  line and every district is within `tol`; null if that doesn't come by `until`.
 *  settle: from a map that has both already, win back the safety the party's districts lost (`lost`), keeping both at every
 *  step; ends when nothing is left to win back, or after a third of the time without a better map. */
export function winBack(U: Units, from: Int32Array, seats: number, tol: number, rand: () => number, until: number, keep: Keep,
  stop: () => boolean = () => false, settle = false, onTry: (a: Int32Array) => void = () => {}): Int32Array | null {
  const { n, start, nbr, elen, usable, land, pop } = U;
  const a = Int32Array.from(from), W = new Float64Array(seats + 1), L = new Float64Array(seats + 1);
  let tot = 0;
  for (let i = 0; i < n; i++) tot += pop[i];
  const { m: mem, ideal, extra } = shape(U.mem, seats, tot), P = Float64Array.from(extra, (x) => -x);
  for (let i = 0; i < n; i++) { P[a[i]] += pop[i]; W[a[i]] += keep.own[i]; L[a[i]] += keep.other[i]; }
  const share = (w: number, l: number) => (w + l > 0 ? w / (w + l) : 0);
  const per = new Float64Array(n);
  for (let u = 0; u < n; u++) for (let k = start[u]; k < start[u + 1]; k++) per[u] += elen[k];
  // the seats to win: the best ones now, looked at again as the map changes; per district, the vote share they take
  const goal = new Float64Array(seats + 1);
  const pick = () => {
    safest((d) => share(W[d], L[d]), mem, keep.wins).forEach((g, d) => { goal[d] = !g ? 0 : keep.thr - 0.5 + g / (mem[d] + 1); });
  };
  const popCost = (p: number) => { const x = Math.max(0, Math.abs(p / ideal - 1) / tol - 0.85); return 4 * x * x + 2 * x; };
  // (1 point of vote share short costs 2 per rep, as a precinct moves a larger district's share less; the aim is a hair past the line, so no seat is left exactly on it)
  // (safety lost: 40 for all of a seat's, so that a point of share costs the same 2 for a seat won by 10)
  const seatCost = (d: number, w: number, l: number) => (goal[d] ? 200 * mem[d] * Math.max(0, goal[d] + 0.001 - share(w, l)) : 0) + 40 * lost(keep, d, share(w, l), mem[d]);
  const lostAll = () => { let s = 0; for (let d = 1; d <= seats; d++) s += lost(keep, d, share(W[d], L[d]), mem[d]); return s; };
  const past = (d: number, w: number, l: number) => seatsPast(share(w, l), mem[d], keep.thr);
  const inside = (p: number) => Math.abs(p / ideal - 1) <= tol;
  const done = () => {
    let w = 0;
    for (let d = 1; d <= seats; d++) { if (Math.abs(P[d] / ideal - 1) > tol) return false; w += seatsPast(share(W[d], L[d]), mem[d], keep.thr); }
    return w >= keep.wins;
  };
  const seen = new Int32Array(n).fill(-1), want = new Int32Array(n).fill(-1);
  let tick = 0;
  const joined = (u: number, d: number, mask: Uint8Array): boolean => {
    const id = ++tick;
    let need = 0, s = -1;
    for (let k = start[u]; k < start[u + 1]; k++) { const v = nbr[k]; if (mask[k] && a[v] === d && want[v] !== id) { want[v] = id; need++; s = v; } }
    if (need <= 1) return need === 1 || mask === land;
    seen[u] = id; seen[s] = id; need--;
    const st = [s];
    for (let q = 0; q < st.length; q++) for (let k = start[st[q]]; k < start[st[q] + 1]; k++) {
      const y = nbr[k];
      if (mask[k] && a[y] === d && seen[y] !== id) { seen[y] = id; if (want[y] === id && --need === 0) return true; st.push(y); }
    }
    return false;
  };
  const t0 = performance.now(), hot = settle ? 0.3 : 1.5, cold = 0.03;
  let best: Int32Array | null = null, bestLost = Infinity, bestAt = t0;
  let T = hot;
  for (let it = 0; ; it++) {
    if (it % 512 === 0) {
      const now = performance.now();
      if (settle) {
        const x = lostAll();
        if (x < bestLost - 1e-4) { bestLost = x; best = Int32Array.from(a); bestAt = now; }
        if (bestLost < 1e-3 || now - bestAt > (until - t0) / 3) return best;
      }
      if (now >= until || stop()) return best;
      onTry(a);
      T = hot * (cold / hot) ** ((now - t0) / (until - t0));
      if (!settle && done()) return a;
      if (it % 8192 === 0) pick();
    }
    const u = Math.floor(rand() * n), g = start[u + 1] - start[u];
    if (!g) continue;
    const k0 = start[u] + Math.floor(rand() * g), i = a[u], j = a[nbr[k0]];
    if (i === j || !land[k0]) continue;
    const p = pop[u], w = keep.own[u], l = keep.other[u];
    if (settle && (!inside(P[i] - p) || !inside(P[j] + p) || past(i, W[i] - w, L[i] - l) + past(j, W[j] + w, L[j] + l) < past(i, W[i], L[i]) + past(j, W[j], L[j]))) continue;
    let dE = popCost(P[i] - p) + popCost(P[j] + p) - popCost(P[i]) - popCost(P[j]) +
      seatCost(i, W[i] - w, L[i] - l) + seatCost(j, W[j] + w, L[j] + l) - seatCost(i, W[i], L[i]) - seatCost(j, W[j], L[j]);
    if (per[u] > 0) { let x = 0; for (let k = start[u]; k < start[u + 1]; k++) x += a[nbr[k]] === i ? elen[k] : a[nbr[k]] === j ? -elen[k] : 0; dE += (0.12 * x) / per[u]; }
    if (dE > 0 && rand() >= Math.exp(-dE / T)) continue;
    if (!joined(u, i, usable) || !joined(u, i, land)) continue;
    a[u] = j;
    P[i] -= p; P[j] += p; W[i] -= w; W[j] += w; L[i] -= l; L[j] += l;
  }
}
