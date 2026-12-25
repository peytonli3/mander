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
  estimated?: number[]; // pids whose votes are estimated (a reporting unit split between districts)
  n_tile_edges?: number; // edges drawn in the tiles (the first ones in graph.json)
  split_pieces?: { n_before: number; parent: number[] }; // units n_before.. are pieces split off unit `parent`
  estimate_note?: { subtitle: string; info: string; tooltip: string }; // state-specific wording
  names?: string[]; // display names (town-level data, e.g. Maine)
  unit_label?: string; // "precinct" (default) or "town"
}

export interface Chamber {
  label: string;
  seats: number;
  plan: string | null; // (null: no enacted plan on file)
  enacted: string | null;
  source: string | null;
  district: number[] | null; // pid -> district number (1-based); null: no enacted plan on file (random/optimized only)
  /** the map used in 2024, in states that redrew theirs mid-decade (pipeline/add_plan.py --before) */
  before?: { plan: string; enacted: string; source: string; district: number[] };
  /** the decade's other maps: used in 2022 only, or adopted and never used (pipeline/finish_state.py --other) */
  others?: { id: string; label: string; note: string; plan: string; enacted: string; source: string; district: number[] }[];
}

/** An extra election offered as a data view (elections.json); the optimizer and ensembles use 2024 only. */
export interface ElectionMeta {
  id: string;
  label: string; // e.g. "U.S. Senate 2026"
  dem_name: string;
  rep_name: string;
  dem_party?: "I"; // an independent in the Democrat's place
  third?: { name: string; party: "D" }; // the Democrat, where an independent beat them (Montana's 2026 Senate race)
  file: string;
}

export interface ElectionVotes {
  dem: number[];
  rep: number[];
  total: number[];
  third?: number[]; // the third candidate's votes (ElectionMeta.third)
  note?: string;
}

export type Edge = [number, number, number]; // pid_a, pid_b, shared length (m); 0 = synthetic

export interface StateData {
  code: string;
  precincts: Precincts;
  enacted: Record<string, Chamber>;
  graph: Edge[];
  water: Set<number>; // graph edge indices whose boundary runs through water (water_edges.json)
  /** Display-only borders through inland water (lake_borders.json): tile edge ids offset + k, between pairs[k]. */
  lakeBorders: { offset: number; pairs: [number, number][] };
  // water links (bridges and tunnels over open water, ferries, islands, enacted-plan links): graph edge -> its
  // segment and the precincts it passes over (a district may rely on it only if those are in the same district)
  links: Record<string, { seg: [number, number][]; over: number[]; kind?: string }>;
  // graph edges no district may rely on (through a precinct's separate land piece)
  noRely: Set<number>;
  // pairs of water links that cross (two districts may not each rely on one of a pair)
  crossings: [number, number][];
}

export async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json() as Promise<T>;
}

// The site's data is web/public/data (the trial build became the live data on 2026-12-10). "?trial" loads a trial
// build from data-trial/ (a link to data/trial, made only for local trial work; not part of the site).
export const TRIAL = new URLSearchParams(location.search).has("trial");
/** The query prefix that keeps the current data set in links: "trial&" for a trial build, "" for the site's data. */
export const DATA_QS = TRIAL ? "trial&" : "";

export function dataUrl(code: string, file: string): string {
  return new URL(`${TRIAL && code !== "US" ? "data-trial" : "data"}/${code}/${file}`, document.baseURI).href;
}

export async function loadState(code: string): Promise<StateData> {
  const optional = <T>(file: string, empty: T) => fetch(dataUrl(code, file)).then((r) =>
    r.ok && (r.headers.get("content-type") ?? "").includes("json") ? (r.json() as Promise<T>) : empty);
  const [precincts, enacted, graph, water, lakeBorders, links, noRely, crossings] = await Promise.all([
    getJSON<Precincts>(dataUrl(code, "precincts.json")),
    getJSON<Record<string, Chamber>>(dataUrl(code, "enacted.json")),
    getJSON<Edge[]>(dataUrl(code, "graph.json")),
    optional<number[]>("water_edges.json", []),
    optional("lake_borders.json", { offset: 0, pairs: [] as [number, number][] }),
    optional<StateData["links"]>("links.json", {}),
    optional<number[]>("piece_land_edges.json", []),
    optional<[number, number][]>("crossings.json", []),
  ]);
  return { code, precincts, enacted, graph, water: new Set(water), lakeBorders, links, noRely: new Set(noRely), crossings };
}

/** Two-party Dem share per precinct after a uniform swing (fraction, e.g. 0.02). NaN if no votes. */
/** Each precinct's two-party Democratic share after a uniform swing (points of two-party share, clamped to 0–100%).
 *  (A log-odds swing was tried on 2026-12-04 and dropped: uniform swing is the standard and easier to read.) */
export function swingShares(dem: ArrayLike<number>, rep: ArrayLike<number>, n: number, swing: number): Float64Array {
  const out = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const tp = dem[i] + rep[i];
    out[i] = tp > 0 ? Math.min(1, Math.max(0, dem[i] / tp + swing)) : NaN;
  }
  return out;
}

export function precinctShares(p: Precincts, swing: number): Float64Array {
  return swingShares(p.dem, p.rep, p.n, swing);
}

export function statewideShare(p: Precincts, shares: Float64Array): number {
  let dw = 0, tw = 0;
  for (let i = 0; i < p.n; i++) {
    const tp = p.dem[i] + p.rep[i];
    if (tp > 0) { dw += shares[i] * tp; tw += tp; }
  }
  return dw / tw;
}
