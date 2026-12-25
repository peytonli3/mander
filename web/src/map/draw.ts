// Drawing mode: a user-edited plan with undo/redo, per-district tallies, contiguity, district colors,
// and save/load (URL and JSON). Pure logic, no map code.
import type { StateData } from "../shared/data";

/** Categorical colors for districts (neighbors get different ones). Unassigned precincts are gray. */
export const DISTRICT_PALETTE = [
  "#4e79a7", "#f28e2b", "#59a14f", "#b07aa1", "#edc948", "#76b7b2", "#e15759", "#9c755f", "#ff9da7", "#bab0ac",
  "#86bcb6", "#d37295",
];
export const UNASSIGNED_COLOR = "#e4e4e4";

/** Compressed-sparse adjacency of the precinct graph (all edges, including water and synthetic links,
 *  which encode the state's own contiguity rules). */
export interface Adjacency { start: Int32Array; nbr: Int32Array }

export function adjacency(d: StateData): Adjacency {
  const n = d.precincts.n;
  const deg = new Int32Array(n + 1);
  for (const [a, b] of d.graph) { deg[a + 1]++; deg[b + 1]++; }
  for (let i = 0; i < n; i++) deg[i + 1] += deg[i];
  const nbr = new Int32Array(deg[n]);
  const fill = deg.slice(0, n);
  for (const [a, b] of d.graph) { nbr[fill[a]++] = b; nbr[fill[b]++] = a; }
  return { start: deg, nbr };
}

type Change = [pid: number, from: number, to: number];

export class Drawing {
  readonly seats: number;
  readonly assign: Uint16Array; // 0 = unassigned, else 1..seats
  readonly pop: Float64Array; // per district (index 0 = unassigned)
  readonly dem: Float64Array;
  readonly rep: Float64Array;
  readonly count: Int32Array;
  private undoStack: Change[][] = [];
  private redoStack: Change[][] = [];
  private stroke: Map<number, number> | null = null; // pid -> district before this stroke
  constructor(private d: StateData, seats: number, init?: ArrayLike<number>) {
    this.seats = seats;
    const n = d.precincts.n;
    this.assign = new Uint16Array(n);
    this.pop = new Float64Array(seats + 1);
    this.dem = new Float64Array(seats + 1);
    this.rep = new Float64Array(seats + 1);
    this.count = new Int32Array(seats + 1);
    for (let i = 0; i < n; i++) this.add(i, 0, 1);
    if (init) this.load(init, false);
  }

  private add(i: number, dist: number, sign: number) {
    const p = this.d.precincts;
    this.pop[dist] += sign * p.pop[i];
    this.dem[dist] += sign * p.dem[i];
    this.rep[dist] += sign * p.rep[i];
    this.count[dist] += sign;
  }

  private setRaw(i: number, to: number) {
    const from = this.assign[i];
    if (from === to) return;
    this.add(i, from, -1);
    this.add(i, to, 1);
    this.assign[i] = to;
  }

  beginStroke() { this.stroke = new Map(); }

  /** Paint precinct i into district `to` (within a stroke). Returns true if it changed. */
  paint(i: number, to: number): boolean {
    if (this.assign[i] === to) return false;
    if (this.stroke && !this.stroke.has(i)) this.stroke.set(i, this.assign[i]);
    this.setRaw(i, to);
    return true;
  }

  /** Close the stroke as one undo step. Returns the precincts it changed. */
  endStroke(): number[] {
    const s = this.stroke;
    this.stroke = null;
    if (!s) return [];
    const changes: Change[] = [];
    for (const [i, from] of s) if (this.assign[i] !== from) changes.push([i, from, this.assign[i]]);
    if (changes.length) { this.undoStack.push(changes); this.redoStack = []; }
    return changes.map((c) => c[0]);
  }

  /** Replace the whole plan (one undo step unless record = false). */
  load(plan: ArrayLike<number>, record = true): number[] {
    this.beginStroke();
    for (let i = 0; i < this.assign.length; i++) {
      const v = plan[i];
      this.paint(i, v >= 0 && v <= this.seats ? v : 0);
    }
    if (record) return this.endStroke();
    const changed = [...this.stroke!.keys()];
    this.stroke = null;
    return changed;
  }

  get canUndo() { return this.undoStack.length > 0; }
  get canRedo() { return this.redoStack.length > 0; }

  undo(): number[] {
    const c = this.undoStack.pop();
    if (!c) return [];
    for (let k = c.length - 1; k >= 0; k--) this.setRaw(c[k][0], c[k][1]);
    this.redoStack.push(c);
    return c.map((x) => x[0]);
  }

  redo(): number[] {
    const c = this.redoStack.pop();
    if (!c) return [];
    for (const [i, , to] of c) this.setRaw(i, to);
    this.undoStack.push(c);
    return c.map((x) => x[0]);
  }

  /** Auto-clean (within the current stroke, so one undo reverts both): every detached piece of a district of at most
   *  `maxSize` precincts -- not the district's largest piece -- joins the neighboring district it borders most,
   *  regardless of population. Returns the precincts changed. */
  cleanSmallPieces(adj: Adjacency, maxSize = 2): number[] {
    const n = this.assign.length;
    const comp = new Int32Array(n).fill(-1);
    const members: number[][] = [];
    const dist: number[] = [];
    for (let r = 0; r < n; r++) {
      if (this.assign[r] === 0 || comp[r] >= 0) continue;
      const id = members.length, d = this.assign[r], list = [r];
      comp[r] = id;
      for (let h = 0; h < list.length; h++) {
        const u = list[h];
        for (let k = adj.start[u]; k < adj.start[u + 1]; k++) {
          const v = adj.nbr[k];
          if (comp[v] < 0 && this.assign[v] === d) { comp[v] = id; list.push(v); }
        }
      }
      members.push(list);
      dist.push(d);
    }
    const largest = new Map<number, number>(); // district -> its largest piece (by precincts)
    members.forEach((m, id) => {
      const cur = largest.get(dist[id]);
      if (cur === undefined || m.length > members[cur].length) largest.set(dist[id], id);
    });
    const changed: number[] = [];
    members.forEach((m, id) => {
      if (m.length > maxSize || largest.get(dist[id]) === id) return;
      // a piece holding a precinct just painted into this district is the user's own doing (e.g. starting a new
      // piece away from the district): leave it; only clean up leftovers the stroke cut off from their district
      if (this.stroke && m.some((u) => this.stroke!.has(u) && this.assign[u] === dist[id])) return;
      const touch = new Map<number, number>();
      for (const u of m)
        for (let k = adj.start[u]; k < adj.start[u + 1]; k++) {
          const t = this.assign[adj.nbr[k]];
          if (t && t !== dist[id]) touch.set(t, (touch.get(t) ?? 0) + 1);
        }
      let best = 0, bestN = 0;
      for (const [t, c] of touch) if (c > bestN) { best = t; bestN = c; }
      if (!best) return; // an island with no neighbor: leave it
      for (const u of m) if (this.paint(u, best)) changed.push(u);
    });
    return changed;
  }

  /** Number of connected pieces of each district (index 1..seats; 0 for an empty district). */
  pieces(adj: Adjacency): Int32Array {
    const n = this.assign.length;
    const out = new Int32Array(this.seats + 1);
    const seen = new Uint8Array(n);
    const stack: number[] = [];
    for (let r = 0; r < n; r++) {
      const dist = this.assign[r];
      if (dist === 0 || seen[r]) continue;
      out[dist]++;
      seen[r] = 1;
      stack.push(r);
      while (stack.length) {
        const u = stack.pop()!;
        for (let k = adj.start[u]; k < adj.start[u + 1]; k++) {
          const v = adj.nbr[k];
          if (!seen[v] && this.assign[v] === dist) { seen[v] = 1; stack.push(v); }
        }
      }
    }
    return out;
  }
}

/** Colors for districts so that districts sharing a border differ; keeps existing colors when possible.
 *  colors[d] is an index into DISTRICT_PALETTE. */
export function colorDistricts(assign: ArrayLike<number>, seats: number, d: StateData, prev?: Int32Array): Int32Array {
  const nb: Set<number>[] = Array.from({ length: seats + 1 }, () => new Set<number>());
  for (const [a, b] of d.graph) {
    const x = assign[a], y = assign[b];
    if (x && y && x !== y) { nb[x].add(y); nb[y].add(x); }
  }
  const colors = new Int32Array(seats + 1).fill(-1);
  const P = DISTRICT_PALETTE.length;
  for (let k = 1; k <= seats; k++) {
    const used = new Set<number>();
    for (const o of nb[k]) if (colors[o] >= 0) used.add(colors[o]);
    const keep = prev && prev[k] >= 0 && !used.has(prev[k]) ? prev[k] : -1;
    if (keep >= 0) { colors[k] = keep; continue; }
    let c = (k - 1) % P; // default: spread by number
    for (let t = 0; t < P && used.has(c); t++) c = (c + 1) % P;
    colors[k] = c;
  }
  return colors;
}

// ------------------------------------------------------------------ save / load

export const b64url = (bytes: Uint8Array) => {
  let s = "";
  for (const x of bytes) s += String.fromCharCode(x);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};
export const unb64url = (s: string) => {
  const t = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
  return Uint8Array.from(t, (c) => c.charCodeAt(0));
};

async function pipe(bytes: Uint8Array, stream: CompressionStream | DecompressionStream): Promise<Uint8Array> {
  const out = new Response(new Blob([bytes as BlobPart]).stream().pipeThrough(stream));
  return new Uint8Array(await out.arrayBuffer());
}

/** Assignment -> compact text for saving in this browser (shared links use plancode.ts; older ones used this): one byte per precinct (two if > 255 districts), raw deflate, base64url. */
export async function encodePlan(assign: ArrayLike<number>, seats: number): Promise<string> {
  const wide = seats > 255;
  const raw = new Uint8Array(assign.length * (wide ? 2 : 1));
  for (let i = 0; i < assign.length; i++) {
    if (wide) { raw[2 * i] = assign[i] & 255; raw[2 * i + 1] = assign[i] >> 8; } else raw[i] = assign[i];
  }
  return b64url(await pipe(raw, new CompressionStream("deflate-raw")));
}

export async function decodePlan(text: string, n: number, seats: number): Promise<Uint16Array> {
  const raw = await pipe(unb64url(text), new DecompressionStream("deflate-raw"));
  const wide = seats > 255;
  if (raw.length !== n * (wide ? 2 : 1)) throw new Error(`plan has ${raw.length} entries, expected ${n}`);
  const out = new Uint16Array(n);
  for (let i = 0; i < n; i++) out[i] = wide ? raw[2 * i] | (raw[2 * i + 1] << 8) : raw[i];
  return out;
}

export interface PlanFile {
  format: "mander-plan";
  version: 1;
  state: string;
  chamber: string;
  election: string;
  seats: number;
  n_precincts: number;
  assignment: number[]; // per precinct, in precincts.json order; 0 = unassigned
}
