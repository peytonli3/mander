// In-browser optimizer for drawn plans (runs in a Web Worker).
//
// 1. Prepare: assign unassigned precincts to a neighboring district, reattach stray pieces to the
//    neighbor they touch most, and balance populations by moving single border precincts (keeping
//    every district contiguous) -- small changes, so the drawn shape survives.
// 2. Optimize: ReCom short bursts (merge two neighboring districts, draw a random spanning tree,
//    cut it into two population-balanced halves; bursts of 10 steps from the best plan so far), with the
//    same seat score as the pipeline's RustReCom `mander` objective:
//      wins + 0.4 x progress toward the next seat + 0.3 x safety of won seats + 0.24 x packing,
//    and an optional floor on mean Polsby-Popper (plans below it are infeasible).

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
  margin: number; // two-party share above 50% (0.05 = 10-point margin)
  ppFloor: number | "start" | 0;
  seconds: number;
  seed: number;
}

export type OptMessage =
  | { type: "progress"; phase: string; steps: number; wins: number; score: number; assign?: Int32Array }
  | { type: "done"; assign: Int32Array; wins: number; startWins: number; steps: number; note: string }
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

function run(I: OptInput) {
  const post = (m: OptMessage) => (self as unknown as Worker).postMessage(m);
  const { n, seats, start, nbr, elen, pop } = I;
  const rand = rng(I.seed);
  const a = Int32Array.from(I.assign);
  const totalPop = pop.reduce((x, y) => x + y, 0);
  const ideal = totalPop / seats;
  const lo = ideal * (1 - I.tol), hi = ideal * (1 + I.tol);

  // ---------------------------------------------------------------- prepare
  const dPop = new Float64Array(seats + 1);
  const recount = () => { dPop.fill(0); for (let i = 0; i < n; i++) dPop[a[i]] += pop[i]; };
  // unassigned -> neighboring district with the least population (breadth-first from assigned land)
  if (!a.some((x) => x > 0)) throw new Error("the drawing is empty: paint at least one precinct for every district");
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
    if (pending && !progressed) break; // the rest cannot be reached (handled by the empty-district check)
  }
  for (let d = 1; d <= seats; d++) {
    if (!a.some((x) => x === d)) throw new Error(`district ${d} is empty: draw at least one precinct for every district`);
  }
  // stray pieces: keep each district's largest piece; reattach the others to the neighbor they touch most
  const comp = new Int32Array(n);
  const pieces = () => {
    comp.fill(-1);
    const list: { d: number; nodes: number[]; pop: number }[] = [];
    for (let r = 0; r < n; r++) {
      if (comp[r] >= 0) continue;
      const id = list.length, nodes = [r];
      comp[r] = id;
      let p = 0;
      for (let q = 0; q < nodes.length; q++) {
        const u = nodes[q];
        p += pop[u];
        for (let k = start[u]; k < start[u + 1]; k++) {
          const v = nbr[k];
          if (comp[v] < 0 && a[v] === a[r]) { comp[v] = id; nodes.push(v); }
        }
      }
      list.push({ d: a[r], nodes, pop: p });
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
  // population balance: move border precincts from the most over-populated district to a lighter
  // neighbor, keeping both contiguous
  recount();
  const connectedWithout = (d: number, u: number): boolean => {
    const targets: number[] = [];
    for (let k = start[u]; k < start[u + 1]; k++) if (a[nbr[k]] === d) targets.push(nbr[k]);
    if (targets.length === 0) return false;
    if (targets.length === 1) return true;
    const seen = new Set<number>([targets[0], u]);
    const stack = [targets[0]];
    let need = targets.length - 1;
    const want = new Set(targets.slice(1));
    while (stack.length && need) {
      const x = stack.pop()!;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (a[y] === d && !seen.has(y)) { seen.add(y); if (want.has(y)) need--; stack.push(y); }
      }
    }
    return need === 0;
  };
  const excess = () => { let s = 0; for (let d = 1; d <= seats; d++) s += Math.max(0, dPop[d] - hi) + Math.max(0, lo - dPop[d]); return s; };
  let moves = 0;
  const t0 = performance.now();
  const tabu = new Map<number, number>();
  for (let iter = 0; excess() > 0 && iter < 200000 && performance.now() - t0 < 20000 && !stopFlag; iter++) {
    // the district furthest outside the tolerance
    let worst = 1, wv = -1;
    for (let d = 1; d <= seats; d++) {
      const v = Math.max(dPop[d] - hi, lo - dPop[d]);
      if (v > wv) { wv = v; worst = d; }
    }
    const over = dPop[worst] > hi;
    // candidate moves: border precincts between `worst` and a neighbor, in the direction that helps
    let best: [number, number, number] | null = null; // [precinct, from, to]
    let bestGain = 0;
    for (let u = 0; u < n; u++) {
      const du = a[u];
      if (over ? du !== worst : du === worst) continue;
      for (let k = start[u]; k < start[u + 1]; k++) {
        const dv = a[nbr[k]];
        if (dv === du || (over ? false : dv !== worst)) continue;
        const from = du, to = dv;
        if ((tabu.get(u) ?? -1) > iter) continue;
        const before = Math.max(0, dPop[from] - hi) + Math.max(0, lo - dPop[from]) + Math.max(0, dPop[to] - hi) + Math.max(0, lo - dPop[to]);
        const pf = dPop[from] - pop[u], pt = dPop[to] + pop[u];
        const after = Math.max(0, pf - hi) + Math.max(0, lo - pf) + Math.max(0, pt - hi) + Math.max(0, lo - pt);
        const gain = before - after + 1e-6 * rand();
        if (gain > bestGain) { bestGain = gain; best = [u, from, to]; }
      }
    }
    if (!best) break;
    const [u, from, to] = best;
    if (!connectedWithout(from, u)) { tabu.set(u, iter + 50); continue; }
    a[u] = to; dPop[from] -= pop[u]; dPop[to] += pop[u]; moves++;
    tabu.set(u, iter + 5);
  }
  const balanced = excess() === 0;
  post({ type: "progress", phase: "prepared", steps: 0, wins: 0, score: 0, assign: Int32Array.from(a) });
  if (!balanced) {
    let worst = 0;
    for (let d = 1; d <= seats; d++) worst = Math.max(worst, Math.abs(dPop[d] - ideal) / ideal);
    throw new Error(`could not bring every district within ±${(I.tol * 100).toFixed(0)}% of the ideal population ` +
      `(worst is ${(worst * 100).toFixed(1)}% off). Rebalance the drawing by hand, then try again.`);
  }

  // ---------------------------------------------------------------- score
  const D = new Float64Array(seats + 1), R = new Float64Array(seats + 1);
  const A = new Float64Array(seats + 1), P = new Float64Array(seats + 1);
  const tally = (assign: Int32Array) => {
    D.fill(0); R.fill(0); A.fill(0); P.fill(0); dPop.fill(0);
    for (let i = 0; i < n; i++) {
      const d = assign[i];
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (assign[nbr[k]] !== d) P[d] += elen[k];
    }
  };
  /** Re-tally only districts da and db (their nodes changed). */
  const tally2 = (assign: Int32Array, da: number, db: number, nodes: number[]) => {
    for (const d of [da, db]) { D[d] = 0; R[d] = 0; A[d] = 0; P[d] = 0; dPop[d] = 0; }
    for (const i of nodes) {
      const d = assign[i];
      D[d] += I.dem[i]; R[d] += I.rep[i]; A[d] += I.area[i]; P[d] += I.outer[i]; dPop[d] += pop[i];
      for (let k = start[i]; k < start[i + 1]; k++) if (assign[nbr[k]] !== d) P[d] += elen[k];
    }
  };
  let lastPair: [number, number, number[]] = [0, 0, []];
  const thr = 0.5 + I.margin;
  // compactness: mean PP of the least compact quarter of districts (as metrics.ts lowQuarterMean)
  const ppD: number[] = new Array(seats).fill(0), q = Math.max(1, Math.floor((seats + 3) / 4));
  const ppMean = () => {
    for (let d = 1; d <= seats; d++) ppD[d - 1] = P[d] > 0 ? 4 * Math.PI * A[d] / (P[d] * P[d]) : 0;
    ppD.sort((x, y) => x - y);
    let s = 0;
    for (let i = 0; i < q; i++) s += ppD[i];
    return s / q;
  };
  let floor = 0;
  const score = (): [number, number] => {
    const pp = ppMean();
    if (floor > 0 && pp < floor) return [-1000 - 100 * (floor - pp), 0];
    let wins = 0, bestLoser = 0, safety = 0, packing = 0, lost = 0;
    for (let d = 1; d <= seats; d++) {
      const s = D[d] + R[d] > 0 ? D[d] / (D[d] + R[d]) : 0.5;
      const t = I.target === "dem" ? s : 1 - s;
      if (t > thr) { wins++; safety += Math.sqrt(Math.min((t - thr) / 0.1, 1)); }
      else { lost++; bestLoser = Math.max(bestLoser, t); packing += Math.min(1, Math.max(0, ((1 - t) - 0.5) / 0.3)); }
    }
    return [wins + 0.4 * (bestLoser / thr) + 0.3 * (wins ? safety / wins : 0) + 0.24 * (lost ? packing / lost : 1), wins];
  };
  tally(a);
  if (I.ppFloor === "start") floor = ppMean() * 0.999;
  else if (I.ppFloor) floor = I.ppFloor;
  const [startScore, startWins] = score();

  // ---------------------------------------------------------------- ReCom short bursts
  const cur = Int32Array.from(a);
  let best = Int32Array.from(a), bestScore = startScore, bestWins = startWins;
  let steps = 0;
  const parent = new Int32Array(n), order = new Int32Array(n), sub = new Float64Array(n);
  const uf = new Int32Array(n);
  const find = (x: number): number => { while (uf[x] !== x) { uf[x] = uf[uf[x]]; x = uf[x]; } return x; };
  const tStart = performance.now();
  let lastPost = 0;
  const recom = (): boolean => {
    // a random edge between two districts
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
    // random spanning tree (Kruskal with random edge order) on the merged region
    const edges: [number, number, number][] = [];
    for (const x of nodes) {
      uf[x] = x;
      for (let k = start[x]; k < start[x + 1]; k++) {
        const y = nbr[k];
        if (y > x && (cur[y] === da || cur[y] === db)) edges.push([rand(), x, y]);
      }
    }
    edges.sort((p, q) => p[0] - q[0]);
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
    // subtree populations from a root; collect balanced cuts
    const root = nodes[0];
    let m = 0;
    order[m++] = root; parent[root] = -1;
    for (let q = 0; q < m; q++) {
      const x = order[q];
      for (const y of adjT.get(x) ?? []) if (y !== parent[x]) { parent[y] = x; order[m++] = y; }
    }
    let tot = 0;
    for (let q = m - 1; q >= 0; q--) { const x = order[q]; sub[x] = pop[x]; for (const y of adjT.get(x) ?? []) if (y !== parent[x]) sub[x] += sub[y]; tot += 0; }
    tot = sub[root];
    const cuts: number[] = [];
    for (let q = 1; q < m; q++) { const x = order[q]; if (sub[x] >= lo && sub[x] <= hi && tot - sub[x] >= lo && tot - sub[x] <= hi) cuts.push(x); }
    if (!cuts.length) return false;
    const c = cuts[Math.floor(rand() * cuts.length)];
    lastPair = [da, db, nodes];
    // nodes under c -> da, the rest -> db
    for (const x of nodes) cur[x] = db;
    const stack = [c];
    cur[c] = da;
    while (stack.length) {
      const x = stack.pop()!;
      for (const y of adjT.get(x) ?? []) if (y !== parent[x]) { cur[y] = da; stack.push(y); }
    }
    return true;
  };
  const deadline = tStart + I.seconds * 1000;
  while (performance.now() < deadline && !stopFlag) {
    cur.set(best);
    tally(cur);
    for (let b = 0; b < 10; b++) {
      if (!recom()) continue;
      steps++;
      tally2(cur, lastPair[0], lastPair[1], lastPair[2]);
      const [s, w] = score();
      if (s > bestScore) { bestScore = s; bestWins = w; best = Int32Array.from(cur); }
    }
    const now = performance.now();
    if (now - lastPost > 500) {
      lastPost = now;
      post({ type: "progress", phase: "optimizing", steps, wins: bestWins, score: bestScore, assign: Int32Array.from(best) });
    }
  }
  const notes: string[] = [];
  if (fixedPieces) notes.push(`${fixedPieces} stray piece${fixedPieces > 1 ? "s" : ""} reattached`);
  if (moves) notes.push(`${moves} precinct${moves > 1 ? "s" : ""} moved to balance population`);
  post({ type: "done", assign: best, wins: bestWins, startWins, steps, note: notes.join("; ") });
}
