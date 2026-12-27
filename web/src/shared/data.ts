// Loading per-state data and computing plan results. Pure functions, no map code.
import { isPackedFile, unpack } from "./packed";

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
  /** the map used in 2024, in states that redrew theirs mid-decade (pipeline/build/add_plan.py --before) */
  before?: { plan: string; enacted: string; source: string; district: number[] };
  /** the decade's other maps: used in 2022 only, or adopted and never used (pipeline/build/finish_state.py --other) */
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
  approx?: number; // percent of votes estimated from county totals; shown as a note under the menu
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

/** Set in the built site (vite.config.ts): each state's data version. Its files are stored as scripts/site-data.ts writes them. */
declare const __DATA_V__: Record<string, string> | null;
export const BUILT = __DATA_V__ !== null;

/** Files the first view can do without: they give way to the map (user, 2026-12-27). */
const LATER = /\/(demographics|census_extra|states_extra|order|optimized_\w+|ensemble_\w+)\./;

/** A file's bytes, unpacked if gzipped (some hosts have the browser unpack .gz already); null if it isn't there. */
export async function getBytes(url: string): Promise<Uint8Array | null> {
  const r = await fetch(url, LATER.test(url) ? { priority: "low" } : undefined);
  if (!r.ok) return null;
  const buf = new Uint8Array(await r.arrayBuffer());
  if (buf[0] !== 0x1f || buf[1] !== 0x8b) return buf;
  const s = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Uint8Array(await new Response(s).arrayBuffer());
}

/** A data file (.json, stored as .json.gz in the built site), or null if it isn't there. */
export async function tryJSON<T>(url: string): Promise<T | null> {
  const b = await getBytes(BUILT ? url.replace(/(\.(?:geo)?json)(?=\?|$)/, "$1.gz") : url);
  // (a missing file: a 404, or the page itself on hosts and dev servers that answer with it)
  if (!b || b[0] === 0x3c) return null;
  if (isPackedFile(b)) return unpack(b) as T;
  return JSON.parse(new TextDecoder().decode(b)) as T;
}

export async function getJSON<T>(url: string): Promise<T> {
  const j = await tryJSON<T>(url);
  if (j === null) throw new Error(`${url}: not found`);
  return j;
}

const orders = new Map<string, Promise<Uint16Array | null>>();
/** A file of whole maps (random or optimized): plan after plan, a district per precinct; null if it isn't there. */
export async function getPlans(code: string, file: string, dtype: string, n: number): Promise<Uint8Array | Uint16Array | null> {
  if (BUILT && !orders.has(code)) {
    orders.set(code, getBytes(dataUrl(code, "order.bin.gz")).then((b) => b && new Uint16Array(b.buffer, b.byteOffset, b.byteLength / 2)));
  }
  const [buf, order] = await Promise.all([getBytes(dataUrl(code, file)), BUILT ? orders.get(code)! : null]);
  if (!buf) return null;
  const v = dtype === "uint16" ? new Uint16Array(buf.buffer, buf.byteOffset, buf.byteLength / 2) : buf;
  if (!BUILT) return v;
  if (order?.length !== n) throw new Error(`${code}: precinct order missing`);
  const out = dtype === "uint16" ? new Uint16Array(v.length) : new Uint8Array(v.length);
  for (let s = 0; s < v.length; s += n) for (let j = 0; j < n; j++) out[s + order[j]] = v[s + j];
  return out;
}

// "?trial" (user, 2026-12-26): features not on the main site -- custom maps of any size, national maps to draw, multi-member
// districts -- on the site's own data. "?trial=data" also loads a trial build of the data from data-trial/ (web/public/data-trial,
// a link to data/trial made only for local trial work; the build leaves it out).
const trialKey = new URLSearchParams(location.search).get("trial");
export const TRIAL = trialKey !== null;
export const TRIAL_DATA = trialKey === "data";
/** The query prefix that keeps the trial in links; "" on the main site. */
export const DATA_QS = TRIAL_DATA ? "trial=data&" : TRIAL ? "trial&" : "";

export function dataUrl(code: string, file: string): string {
  const v = __DATA_V__?.[code];
  return new URL(`${TRIAL_DATA && code !== "US" ? "data-trial" : "data"}/${code}/${file}${v ? `?v=${v}` : ""}`, document.baseURI).href;
}

export async function loadState(code: string): Promise<StateData> {
  const optional = <T>(file: string, empty: T) => tryJSON<T>(dataUrl(code, file)).then((x) => x ?? empty);
  // (the built site has the small files in one, "rest": scripts/site-data.ts)
  const rest = BUILT && !TRIAL_DATA ? tryJSON<Record<string, unknown>>(dataUrl(code, "rest.json")) : null;
  const small = <T>(file: string, empty: T) => rest ? rest.then((r) => (r ? (r[file] as T | undefined) ?? empty : optional(file, empty))) : optional(file, empty);
  const [precincts, enacted, graph, water, lakeBorders, links, noRely, crossings] = await Promise.all([
    getJSON<Precincts>(dataUrl(code, "precincts.json")),
    getJSON<Record<string, Chamber>>(dataUrl(code, "enacted.json")),
    getJSON<Edge[]>(dataUrl(code, "graph.json")),
    small<number[]>("water_edges.json", []),
    small("lake_borders.json", { offset: 0, pairs: [] as [number, number][] }),
    small<StateData["links"]>("links.json", {}),
    small<number[]>("piece_land_edges.json", []),
    small<[number, number][]>("crossings.json", []),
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
