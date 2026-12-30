// Heavy's redraws (user, 2026-12-30): two or three neighboring districts are merged and split again, as in the searches behind the
// site's maps. hullpolish.ts repairs and smooths the result and decides whether to go on from it.
// A split puts the merged precincts in an order and cuts it where the population is right:
//  - along a line in a random direction (straight cuts), or by the distance from a random precinct on the area's edge (round ones);
//  - or cuts a random spanning tree (as ReCom does), which gives shapes the other two can't.
// Keeping counties whole, whole counties are put in order first, so that a cut divides one county at most, and none if a cut
// between counties is within the population limit; the trees leave links between counties for last, to the same end.

export interface RedrawInput {
  n: number; seats: number;
  start: Int32Array; nbr: Int32Array; usable: Uint8Array; land: Uint8Array;
  pop: Float64Array; county: Int32Array; xy: Float64Array;
  mem: Int32Array; ideal: number; tol: number; // reps per district; one rep's population; the limit
  whole: boolean; // keep counties whole
  rand: () => number;
}

const TREES = 0.25, ROUND = 0.2, THREE = 0.35; // shares of the splits: trees, round cuts (else straight); of the redraws: three districts
const ROUGH = 0.1; // a split may be this far off (of one rep's population): the repair evens it out
const TRIES = 12; // splits tried per redraw

export function makeRedraw(I: RedrawInput): (asg: Int32Array) => Int32Array | null {
  const { n, start, nbr, usable, land, pop, county, xy, mem, ideal, tol, rand } = I;
  const nc = county.reduce((m, c) => Math.max(m, c + 1), 1);
  const key = new Float64Array(n), cSum = new Float64Array(nc), cPop = new Float64Array(nc);
  const inSet = new Int32Array(n), mark = new Int32Array(n), uf = new Int32Array(n), parent = new Int32Array(n), sub = new Float64Array(n);
  const deg = new Int32Array(n);
  let stamp = 0, stampM = 0;
  const find = (x: number) => { while (uf[x] !== x) { uf[x] = uf[uf[x]]; x = uf[x]; } return x; };
  const pops = (S: number[]) => { let t = 0; for (const u of S) t += pop[u]; return t; };

  /** The precincts in the order of `key`, cut where the first part has `want` people: [first part, on a county line]. */
  const cutOrder = (S: number[], want: number): [number[], boolean] => {
    if (I.whole) {
      for (const u of S) { cSum[county[u]] = 0; cPop[county[u]] = 0; }
      for (const u of S) { cSum[county[u]] += key[u] * (pop[u] + 1); cPop[county[u]] += pop[u] + 1; }
      const at = (u: number) => cSum[county[u]] / cPop[county[u]];
      S.sort((u, v) => (county[u] === county[v] ? key[u] - key[v] : at(u) - at(v) || county[u] - county[v]));
    } else S.sort((u, v) => key[u] - key[v]);
    let t = 0, best = 1, gap = Infinity, line = -1, lineGap = tol * ideal;
    for (let i = 0; i < S.length - 1; i++) {
      t += pop[S[i]];
      const g = Math.abs(t - want);
      if (g < gap) { gap = g; best = i + 1; }
      if (I.whole && g <= lineGap && county[S[i]] !== county[S[i + 1]]) { lineGap = g; line = i + 1; }
    }
    return [S.slice(0, line > 0 ? line : best), line > 0];
  };
  const cutTree = (S: number[], want: number): [number[], boolean] | null => {
    stamp++;
    for (const u of S) { inSet[u] = stamp; uf[u] = u; deg[u] = 0; parent[u] = -1; }
    const E: [number, number, number][] = [];
    for (const u of S) for (let e = start[u]; e < start[u + 1]; e++) {
      const v = nbr[e];
      if (v > u && usable[e] && inSet[v] === stamp) E.push([rand() + (I.whole && county[u] !== county[v] ? 1 : 0) + (land[e] ? 0 : 2), u, v]);
    }
    E.sort((p, q) => p[0] - q[0]);
    const T = new Map<number, number[]>();
    let used = 0;
    for (const [, u, v] of E) {
      const x = find(u), y = find(v);
      if (x === y) continue;
      uf[x] = y; used++;
      (T.get(u) ?? T.set(u, []).get(u)!).push(v); (T.get(v) ?? T.set(v, []).get(v)!).push(u);
    }
    if (used !== S.length - 1) return null;
    const order = [S[Math.floor(rand() * S.length)]];
    for (let i = 0; i < order.length; i++) for (const v of T.get(order[i]) ?? []) if (v !== parent[order[i]]) { parent[v] = order[i]; order.push(v); }
    const tot = pops(S), cuts: [number, boolean, boolean][] = []; // (precinct, its side is the second part, on a county line)
    for (const u of S) sub[u] = pop[u];
    for (let i = order.length - 1; i > 0; i--) {
      const u = order[i], p = parent[u], on = county[u] !== county[p];
      sub[p] += sub[u];
      if (Math.abs(sub[u] - want) <= tol * ideal) cuts.push([u, false, on]);
      if (Math.abs(tot - sub[u] - want) <= tol * ideal) cuts.push([u, true, on]);
    }
    if (!cuts.length) return null;
    const lines = I.whole ? cuts.filter((c) => c[2]) : [], from = lines.length ? lines : cuts;
    const [c, other, on] = from[Math.floor(rand() * from.length)], side = [c];
    for (let i = 0; i < side.length; i++) for (const v of T.get(side[i]) ?? []) if (v !== parent[side[i]]) side.push(v);
    if (!other) return [side, on];
    const inSide = new Set(side);
    return [S.filter((u) => !inSide.has(u)), on];
  };
  /** S's pieces over the links districts may rely on, the largest first. */
  const pieces = (S: number[]): number[][] => {
    stamp++; stampM++;
    for (const u of S) inSet[u] = stamp;
    const out: number[][] = [];
    for (const s of S) {
      if (mark[s] === stampM) continue;
      const q = [s];
      mark[s] = stampM;
      for (let h = 0; h < q.length; h++) for (let e = start[q[h]]; e < start[q[h] + 1]; e++) {
        const v = nbr[e];
        if (usable[e] && inSet[v] === stamp && mark[v] !== stampM) { mark[v] = stampM; q.push(v); }
      }
      out.push(q);
    }
    return out.sort((p, q) => q.length - p.length);
  };
  /** S in two parts, the first with `want` people, each in one piece; null if this try gave none. */
  const split = (S0: number[], want: number): { one: number[]; two: number[]; line: boolean } | null => {
    const S = S0.slice(), r = rand();
    let cut: [number[], boolean] | null;
    if (r < TREES) cut = cutTree(S, want);
    else {
      const th = rand() * 2 * Math.PI, cx = Math.cos(th), cy = Math.sin(th);
      for (const u of S) key[u] = xy[2 * u] * cx + xy[2 * u + 1] * cy;
      if (r < TREES + ROUND) {
        const o = S.reduce((p, u) => (key[u] < key[p] ? u : p), S[0]);
        for (const u of S) key[u] = Math.hypot(xy[2 * u] - xy[2 * o], xy[2 * u + 1] - xy[2 * o + 1]);
      }
      cut = cutOrder(S, want);
    }
    if (!cut) return null;
    const first = new Set(cut[0]);
    let A = cut[0], B = S.filter((u) => !first.has(u));
    // (pieces cut off from either part go to the other)
    const pA = pieces(A), pB = pieces(B);
    if (pA.length > 1 || pB.length > 1) {
      A = pA[0].concat(...pB.slice(1)); B = pB[0].concat(...pA.slice(1));
      if (pieces(A).length > 1 || pieces(B).length > 1) return null;
    }
    if (!A.length || !B.length || Math.abs(pops(A) - want) > ROUGH * ideal) return null;
    return { one: A, two: B, line: cut[1] };
  };

  return (asg) => {
    // a random border, and with luck a third district beside the two
    let da = 0, db = 0, dc = 0;
    for (let t = 0; t < 100_000 && !db; t++) {
      const u = Math.floor(rand() * n), m = start[u + 1] - start[u];
      if (!m) continue;
      const e = start[u] + Math.floor(rand() * m);
      if (usable[e] && asg[nbr[e]] !== asg[u]) { da = asg[u]; db = asg[nbr[e]]; }
    }
    if (!db) return null;
    const S: number[] = [];
    for (let u = 0; u < n; u++) if (asg[u] === da || asg[u] === db) S.push(u);
    if (rand() < THREE) {
      const near: number[] = [];
      for (const u of S) for (let e = start[u]; e < start[u + 1]; e++) if (usable[e]) { const d = asg[nbr[e]]; if (d !== da && d !== db) near.push(d); }
      if (near.length) { dc = near[Math.floor(rand() * near.length)]; for (let u = 0; u < n; u++) if (asg[u] === dc) S.push(u); }
    }
    const ds = dc ? [da, db, dc] : [da, db];
    for (let i = ds.length - 1; i > 0; i--) { const j = Math.floor(rand() * (i + 1)); [ds[i], ds[j]] = [ds[j], ds[i]]; }
    const tot = pops(S), reps = ds.reduce((t, d) => t + mem[d], 0);
    let parts: number[][] | null = null;
    for (let t = 0; t < TRIES; t++) {
      const p = split(S, (tot * mem[ds[0]]) / reps);
      if (!p) continue;
      if (!dc) { parts = [p.one, p.two]; if (!I.whole || p.line) break; continue; } // (counties whole: a cut on a county line, if one comes up)
      for (let t2 = 0; t2 < TRIES; t2++) {
        const q = split(p.two, (pops(p.two) * mem[ds[1]]) / (mem[ds[1]] + mem[ds[2]]));
        if (!q) continue;
        parts = [p.one, q.one, q.two];
        if (!I.whole || q.line) break;
      }
      if (parts && (!I.whole || p.line)) break;
    }
    if (!parts) return null;
    // the numbers: each part takes the district it shares the most people with (of as many reps)
    const both: [number, number, number][] = [];
    parts.forEach((P, i) => {
      const w = new Map<number, number>();
      for (const u of P) w.set(asg[u], (w.get(asg[u]) ?? 0) + pop[u]);
      for (const d of ds) if (mem[d] === mem[ds[i]]) both.push([w.get(d) ?? 0, i, d]);
    });
    both.sort((p, q) => q[0] - p[0]);
    const name = new Map<number, number>(), taken = new Set<number>();
    for (const [, i, d] of both) if (!name.has(i) && !taken.has(d)) { name.set(i, d); taken.add(d); }
    const out = Int32Array.from(asg);
    parts.forEach((P, i) => { for (const u of P) out[u] = name.get(i)!; });
    return out;
  };
}
