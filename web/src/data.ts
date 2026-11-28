// Loading per-state data and computing plan results. Pure functions, no map code.

export interface Precincts {
  state: string;
  name: string;
  election: string;
  bbox: [number, number, number, number];
  n: number;
  geoid: string[];
  county: string[];
  county_names: Record<string, string>;
  pop: number[];
  dem: number[];
  rep: number[];
  total: number[];
  outer_len: number[];
  area: number[];
}

export interface Chamber {
  label: string;
  seats: number;
  plan: string;
  enacted: string;
  source: string;
  district: number[]; // pid -> district number (1-based)
}

export type Edge = [number, number, number]; // pid_a, pid_b, shared length (m); 0 = synthetic

export interface StateData {
  code: string;
  precincts: Precincts;
  enacted: Record<string, Chamber>;
  graph: Edge[];
}

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json() as Promise<T>;
}

export function dataUrl(code: string, file: string): string {
  return new URL(`data/${code}/${file}`, document.baseURI).href;
}

export async function loadState(code: string): Promise<StateData> {
  const [precincts, enacted, graph] = await Promise.all([
    getJSON<Precincts>(dataUrl(code, "precincts.json")),
    getJSON<Record<string, Chamber>>(dataUrl(code, "enacted.json")),
    getJSON<Edge[]>(dataUrl(code, "graph.json")),
  ]);
  return { code, precincts, enacted, graph };
}

/** Two-party Dem share per precinct after a uniform swing (fraction, e.g. 0.02). NaN if no votes. */
export function precinctShares(p: Precincts, swing: number): Float64Array {
  const out = new Float64Array(p.n);
  for (let i = 0; i < p.n; i++) {
    const tp = p.dem[i] + p.rep[i];
    out[i] = tp > 0 ? Math.min(1, Math.max(0, p.dem[i] / tp + swing)) : NaN;
  }
  return out;
}

export interface DistrictStats {
  seats: number;
  pop: Float64Array; // index 1..seats
  share: Float64Array; // two-party Dem share, index 1..seats
  ideal: number;
  demSeats: number;
}

export function districtStats(p: Precincts, assign: ArrayLike<number>, seats: number, shares: Float64Array): DistrictStats {
  const pop = new Float64Array(seats + 1);
  const demW = new Float64Array(seats + 1);
  const tpW = new Float64Array(seats + 1);
  let totalPop = 0;
  for (let i = 0; i < p.n; i++) {
    const d = assign[i];
    pop[d] += p.pop[i];
    totalPop += p.pop[i];
    const tp = p.dem[i] + p.rep[i];
    if (tp > 0) {
      demW[d] += shares[i] * tp;
      tpW[d] += tp;
    }
  }
  const share = new Float64Array(seats + 1);
  let demSeats = 0;
  for (let d = 1; d <= seats; d++) {
    share[d] = tpW[d] > 0 ? demW[d] / tpW[d] : NaN;
    if (share[d] > 0.5) demSeats++;
  }
  return { seats, pop, share, ideal: totalPop / seats, demSeats };
}

export function statewideShare(p: Precincts, shares: Float64Array): number {
  let dw = 0, tw = 0;
  for (let i = 0; i < p.n; i++) {
    const tp = p.dem[i] + p.rep[i];
    if (tp > 0) { dw += shares[i] * tp; tw += tp; }
  }
  return dw / tw;
}
