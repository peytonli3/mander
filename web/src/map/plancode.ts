// Short codes for share links (user, 2026-12-25). Precincts are visited outward from a corner of the state; for each, a
// model guesses its district from the neighbors already visited (their shared borders, the neighbors' neighbors, the county,
// how full each district is, and, if it helps, the enacted map), and an arithmetic coder stores only what the guess
// missed. Several guesses are blended with weights learned as it goes (as in the PAQ compressors), so nothing is sent about them.
// The reader rebuilds the same guesses, so both sides need the same state data: a checksum catches a mismatch.
// Only + - * / are used on fractions (no Math.exp / Math.log), so every browser gets exactly the same numbers.

export interface CodeData {
  n: number;
  seats: number;
  edges: ArrayLike<ArrayLike<number>>; // [a, b, shared length]; links without a shared border are skipped
  pop: ArrayLike<number>;
  county: ArrayLike<string>;
  enacted: ArrayLike<number> | null;
}

// ---- deterministic squash (logistic) and stretch (its inverse), by table
const STEPS = 4096, LIM = 12; // stretch domain -12..12
const squashT = new Float64Array(STEPS + 1);
const expd = (x: number) => { // e^x from its series, halved into range first
  let y = x / 1024, t = 1, s = 1;
  for (let k = 1; k < 12; k++) { t = (t * y) / k; s += t; }
  for (let k = 0; k < 10; k++) s *= s;
  return s;
};
for (let i = 0; i <= STEPS; i++) squashT[i] = 1 / (1 + expd(-((i / STEPS) * 2 - 1) * LIM));
const squash = (x: number) => {
  if (x >= LIM) return squashT[STEPS];
  if (x <= -LIM) return squashT[0];
  const f = ((x + LIM) / (2 * LIM)) * STEPS, i = Math.floor(f);
  return squashT[i] + (squashT[Math.min(i + 1, STEPS)] - squashT[i]) * (f - i);
};
const stretchT = new Float64Array(STEPS + 1);
for (let i = 0; i <= STEPS; i++) { // (bisection on squash)
  const p = Math.min(Math.max(i / STEPS, 1 / 65536), 1 - 1 / 65536);
  let lo = -LIM, hi = LIM;
  for (let k = 0; k < 40; k++) { const m = (lo + hi) / 2; if (squash(m) < p) lo = m; else hi = m; }
  stretchT[i] = (lo + hi) / 2;
}
const stretch = (p: number) => {
  const f = p * STEPS, i = Math.min(Math.floor(f), STEPS - 1);
  return stretchT[i] + (stretchT[i + 1] - stretchT[i]) * (f - i);
};

// ---- binary arithmetic coder (32-bit, carryless)
interface Coder { bit(p1: number, b: number): number }
const P = 65536;
const split = (x1: number, x2: number, p1: number) => {
  const q = Math.min(P - 1, Math.max(1, Math.floor(p1 * P)));
  return x1 + Math.floor((x2 - x1) / P) * q + Math.floor((((x2 - x1) % P) * q) / P);
};
class Encoder implements Coder {
  private x1 = 0;
  private x2 = 0xffffffff;
  readonly out: number[] = [];
  bit(p1: number, b: number): number {
    const m = split(this.x1, this.x2, p1);
    if (b) this.x2 = m; else this.x1 = m + 1;
    while (Math.floor(this.x1 / 0x1000000) === Math.floor(this.x2 / 0x1000000)) {
      this.out.push(Math.floor(this.x1 / 0x1000000));
      this.x1 = (this.x1 % 0x1000000) * 256;
      this.x2 = (this.x2 % 0x1000000) * 256 + 255;
    }
    return b;
  }
  finish(): Uint8Array { // (the reader takes missing bytes as zeros: only as many as needed are kept)
    const out = this.out;
    if (this.x1 > 0) {
      for (let k = 1; k <= 4; k++) {
        const u = 256 ** (4 - k), v = Math.ceil(this.x1 / u) * u;
        if (v <= this.x2) { for (let j = 0; j < k; j++) out.push(Math.floor(v / 256 ** (3 - j)) % 256); break; }
      }
    }
    while (out.length && out[out.length - 1] === 0) out.pop();
    return Uint8Array.from(out);
  }
}
class Decoder implements Coder {
  private x1 = 0;
  private x2 = 0xffffffff;
  private x = 0;
  private at = 0;
  private buf: Uint8Array;
  constructor(buf: Uint8Array) { this.buf = buf; for (let k = 0; k < 4; k++) this.x = this.x * 256 + this.next(); }
  private next() { return this.at < this.buf.length ? this.buf[this.at++] : 0; }
  bit(p1: number): number {
    const m = split(this.x1, this.x2, p1), b = this.x <= m ? 1 : 0;
    if (b) this.x2 = m; else this.x1 = m + 1;
    while (Math.floor(this.x1 / 0x1000000) === Math.floor(this.x2 / 0x1000000)) {
      this.x1 = (this.x1 % 0x1000000) * 256;
      this.x2 = (this.x2 % 0x1000000) * 256 + 255;
      this.x = (this.x % 0x1000000) * 256 + this.next();
    }
    return b;
  }
}

// ---- the model: adaptive guesses per context, blended
class Mixer {
  private p = new Map<number, [number, number]>(); // context -> [probability, times seen]
  private w = new Map<number, Float64Array>();
  code(c: Coder, ctx: number[], sel: number, b: number): number {
    const k = ctx.length;
    const cells = ctx.map((x, i) => { const key = x * 32 + i; let v = this.p.get(key); if (!v) this.p.set(key, v = [0.5, 0]); return v; });
    let w = this.w.get(sel);
    if (!w) this.w.set(sel, w = new Float64Array(k + 1).fill(START / k));
    // a context seen more often speaks louder
    const s = cells.map(([p, m]) => stretch(p) * (m === 0 ? 0 : m < 3 ? 0.7 : 1));
    let dot = 0;
    for (let i = 0; i < k; i++) dot += w[i] * s[i];
    dot += w[k] * 0.3;
    const p1 = Math.min(1 - 1 / 32768, Math.max(1 / 32768, squash(dot)));
    b = c.bit(p1, b);
    const err = (b - p1) * RATE;
    for (let i = 0; i < k; i++) w[i] += err * s[i];
    w[k] += err * 0.3;
    for (const v of cells) { v[1]++; v[0] += (b - v[0]) / (Math.min(v[1], LIMIT) + 0.6); }
    return b;
  }
}
const START = 1.6, RATE = 0.015, LIMIT = 250; // (first weights, learning rate, memory: tried on nine chambers' maps)

const bucket = (x: number, k: number) => Math.min(k - 1, Math.floor(x * k));

function run(c: Coder, g: CodeData, plan: ArrayLike<number> | null, useEnacted: boolean): Uint16Array {
  const { n, seats } = g;
  // neighbors with shared border lengths
  const deg = new Int32Array(n + 1);
  const ok = (e: ArrayLike<number>) => e[2] > 0 && e[0] !== e[1];
  for (let k = 0; k < g.edges.length; k++) { const e = g.edges[k]; if (ok(e)) { deg[e[0] + 1]++; deg[e[1] + 1]++; } }
  for (let i = 0; i < n; i++) deg[i + 1] += deg[i];
  const nbr = new Int32Array(deg[n]), len = new Float64Array(deg[n]), fill = deg.slice(0, n), per = new Float64Array(n);
  for (let k = 0; k < g.edges.length; k++) {
    const e = g.edges[k];
    if (!ok(e)) continue;
    nbr[fill[e[0]]] = e[1]; len[fill[e[0]]++] = e[2];
    nbr[fill[e[1]]] = e[0]; len[fill[e[1]]++] = e[2];
    per[e[0]] += e[2]; per[e[1]] += e[2];
  }
  let total = 0;
  for (let i = 0; i < n; i++) total += g.pop[i];
  const ideal = total / seats || 1;
  // visiting order: a breadth-first sweep, started from the unit the first sweep reaches last
  const sweep = (first: number) => {
    const seen = new Uint8Array(n), order: number[] = [];
    for (let k = -1; k < n; k++) {
      const s = k < 0 ? first : k;
      if (seen[s]) continue;
      seen[s] = 1;
      let head = order.length;
      order.push(s);
      while (head < order.length) {
        const u = order[head++];
        for (let j = deg[u]; j < deg[u + 1]; j++) if (!seen[nbr[j]]) { seen[nbr[j]] = 1; order.push(nbr[j]); }
      }
    }
    return order;
  };
  let start = 0;
  { const o = sweep(0); let end = 0; const s2 = new Uint8Array(n); s2[o[0]] = 1; // last unit of the first connected part
    for (let i = 1; i < o.length; i++) { let t = false; for (let j = deg[o[i]]; j < deg[o[i] + 1]; j++) if (s2[nbr[j]]) { t = true; break; } if (!t) break; s2[o[i]] = 1; end = i; }
    start = o[end]; }
  const order = sweep(start);
  const a = new Uint16Array(n), done = new Uint8Array(n);
  const dpop = new Float64Array(seats + 1), used = new Uint8Array(seats + 1);
  const mix = new Mixer();
  const one = new Float64Array(seats + 1), two = new Float64Array(seats + 1), cty = new Float64Array(seats + 1), ena = new Float64Array(seats + 1);
  for (const u of order) {
    const cand: number[] = [];
    let t1 = 0, t2 = 0, tc = 0, te = 0;
    const touched: number[] = [];
    const add = (arr: Float64Array, d: number, w: number) => { if (!one[d] && !two[d] && !cty[d] && !ena[d]) touched.push(d); arr[d] += w; };
    for (let j = deg[u]; j < deg[u + 1]; j++) {
      const v = nbr[j];
      if (done[v]) {
        const d = a[v];
        if (!one[d]) cand.push(d);
        add(one, d, len[j]); t1 += len[j];
        if (g.county[v] === g.county[u]) { add(cty, d, len[j]); tc += len[j]; }
        if (useEnacted && g.enacted![v] === g.enacted![u]) { add(ena, d, len[j]); te += len[j]; }
      }
      for (let i = deg[v]; i < deg[v + 1]; i++) {
        const x = nbr[i];
        if (x === u || !done[x]) continue;
        const w = (len[j] / per[u]) * (len[i] / per[v]);
        add(two, a[x], w); t2 += w;
      }
    }
    cand.sort((x, y) => (one[y] / t1 + 0.7 * two[y] / (t2 || 1)) - (one[x] / t1 + 0.7 * two[x] / (t2 || 1)) || x - y);
    const target = plan ? plan[u] : -1;
    let got = -1;
    const k = cand.length;
    const frac = per[u] > 0 ? t1 / per[u] : 0;
    for (let i = 0; i < k; i++) {
      const d = cand[i];
      const s1 = bucket(one[d] / t1, 12), s2 = t2 ? bucket(two[d] / t2, 12) : 12;
      const sc = tc ? (cty[d] === 0 ? 0 : cty[d] >= tc * 0.999 ? 2 : 1) : 3;
      const se = !useEnacted ? 4 : te ? (ena[d] === 0 ? 0 : ena[d] >= te * 0.999 ? 2 : 1) : 3;
      const full = d === 0 ? 11 : Math.min(10, Math.floor(((dpop[d] + g.pop[u]) / ideal) * 10));
      const near = d === 0 ? 7 : Math.min(6, Math.max(0, Math.floor(((dpop[d] + g.pop[u]) / ideal - 0.97) * 100)));
      const r = Math.min(i, 3), m = Math.min(k - i, 4);
      const K = (...xs: number[]) => { let h = 0; for (const x of xs) h = h * 14 + x; return h; };
      const ctx = [K(s1, r, m), K(s2, r, m), K(s1, s2, Math.min(m, 2)), K(sc, se, r, m), K(full, near, Math.min(m, 2)),
        K(bucket(frac, 6), s2, Math.min(m, 2)), K(sc, se, s2, Math.min(m, 2)), K(sc, s1, bucket(frac, 4), Math.min(m, 2)), K(near, s2, sc, Math.min(m, 3))];
      if (mix.code(c, ctx, Math.min(k, 3) * 4 + r, target === d ? 1 : 0)) { got = d; break; }
    }
    if (got < 0) {
      // not a neighbor's district: a new one (the usual case), or one already used elsewhere
      const isC = new Set(cand);
      const fresh: number[] = [], old: number[] = [];
      for (let d = 0; d <= seats; d++) if (!isC.has(d)) (used[d] ? old : fresh).push(d);
      let isNew = fresh.length > 0 ? 1 : 0;
      if (fresh.length && old.length) isNew = mix.code(c, [9e8 + (k ? 1 : 0)], 99, plan ? (used[target] ? 0 : 1) : 0);
      const list = isNew ? fresh : old;
      // (with the enacted map as a guide: its number for this precinct first)
      const guess = useEnacted ? list.indexOf(g.enacted![u]) : -1;
      let i = 0;
      if (guess >= 0 && mix.code(c, [91e7 + isNew], 98, plan ? (target === list[guess] ? 1 : 0) : 0)) i = guess;
      else {
        if (guess >= 0) list.splice(guess, 1);
        while (i < list.length - 1 && !c.bit(1 / (list.length - i), plan ? (list[i] === target ? 1 : 0) : 0)) i++;
      }
      got = list[i];
    }
    a[u] = got; done[u] = 1; used[got] = 1; dpop[got] += g.pop[u];
    for (const d of touched) one[d] = two[d] = cty[d] = ena[d] = 0;
  }
  return a;
}

const checksum = (a: ArrayLike<number>) => {
  let h = 2166136261;
  for (let i = 0; i < a.length; i++) h = Math.imul(h ^ a[i], 16777619) >>> 0;
  return (h ^ (h >>> 16)) & 0xffff;
};

/** The shorter of two codings (with and without the enacted map as a guide): 1 flag byte + 2 checksum bytes + the code. */
export function packPlan(g: CodeData, plan: ArrayLike<number>): Uint8Array {
  const sum = checksum(plan);
  let best: Uint8Array | null = null, flag = 0;
  for (const e of g.enacted ? [0, 1] : [0]) {
    const enc = new Encoder();
    run(enc, g, plan, e === 1);
    const b = enc.finish();
    if (!best || b.length < best.length) { best = b; flag = e; }
  }
  return Uint8Array.from([flag, sum >> 8, sum & 255, ...best!]);
}

export function unpackPlan(g: CodeData, bytes: Uint8Array): Uint16Array {
  if (bytes.length < 3 || bytes[0] > 1 || (bytes[0] === 1 && !g.enacted)) throw new Error("this link is incomplete");
  const a = run(new Decoder(bytes.subarray(3)), g, null, bytes[0] === 1);
  if (checksum(a) !== bytes[1] * 256 + bytes[2]) throw new Error("this link is incomplete, or was made before the state's data last changed");
  return a;
}
