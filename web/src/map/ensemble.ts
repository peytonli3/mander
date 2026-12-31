// Random-plan ensembles: loading, ordering, and the seats histogram.
import { BUILT, dataUrl, getBytes, getPlans, tryJSON } from "../shared/data";
import type { GerryBase } from "../shared/gerryscore";

export interface EnsembleStats {
  chamber: string;
  seats: number;
  n_plans: number;
  n_precincts: number;
  dtype: "uint8" | "uint16";
  pop_tolerance: number;
  method?: string;
  chains?: number;
  burn_in: number;
  thin: number;
  dem_seats: number[];
  mm_single?: number[]; // majority-minority districts per plan (racial data, display only; pipeline/sources/demographics.py)
  mm_coalition?: number[];
  minority_gap?: number[]; // racial representation gap per plan (pipeline/ensembles/ensemble.py --minority-gaps)
  eg: number[];
  mean_median: number[];
  bias: number[];
  competitive: number[];
  pp_mean: number[];
  county_splits: number[];
  expected_seats?: number[];
  swing_seats?: number[]; // older stats files
  lean: number[];
}

export interface Ensemble {
  stats: EnsembleStats;
  plans: Uint8Array | Uint16Array | null; // plan-major, n_plans x n_precincts; null until loadPlans
  sorted?: Float64Array; // each plan's Democratic shares by district in 2024, in order (`seats` at a time; NaN: a district without votes)
  order: Int32Array; // plan indices, fewest Democratic seats first (districtorder.ts orderPlans)
  rank: Int32Array; // inverse of order
  gerry?: GerryBase | null; // what the gerrymander score measures against (gerryscore.ts)
}

const cache = new Map<string, Promise<Ensemble | null>>();

export function loadEnsemble(code: string, chamber: string): Promise<Ensemble | null> {
  const key = `${code}/${chamber}`;
  if (!cache.has(key)) cache.set(key, fetchEnsemble(code, chamber));
  return cache.get(key)!;
}

async function fetchEnsemble(code: string, chamber: string): Promise<Ensemble | null> {
  const stats = await tryJSON<EnsembleStats>(dataUrl(code, `ensemble_${chamber}_stats.json`));
  if (!stats) return null;
  const order = Int32Array.from({ length: stats.n_plans }, (_, i) => i);
  // the built site has the districts' shares apart (scripts/site-data.ts), enough for everything but showing a random map
  const s = BUILT ? await getBytes(dataUrl(code, `ensemble_${chamber}_shares.bin.gz`)) : null;
  if (s && s.length === 2 * stats.n_plans * stats.seats) {
    const q = new Uint16Array(s.buffer, s.byteOffset, s.length / 2);
    return { stats, plans: null, sorted: Float64Array.from(q, (x) => (x ? (x - 1) / 65534 : NaN)), order, rank: order.slice() };
  }
  const plans = await fetchPlans(code, stats);
  return plans && { stats, plans, order, rank: order.slice() }; // (put in order by districtorder.ts orderPlans, with the votes)
}

async function fetchPlans(code: string, stats: EnsembleStats): Promise<Uint8Array | Uint16Array | null> {
  const chamber = stats.chamber, plans = await getPlans(code, `ensemble_${chamber}.bin.gz`, stats.dtype, stats.n_precincts);
  if (!plans) return null;
  if (plans.length !== stats.n_plans * stats.n_precincts) {
    throw new Error(`ensemble_${chamber}: expected ${stats.n_plans}x${stats.n_precincts} values, got ${plans.length}`);
  }
  return plans;
}

const loading = new WeakMap<Ensemble, Promise<void>>();
/** Loads the maps of an ensemble that has only its numbers. */
export function loadPlans(e: Ensemble, code: string): Promise<void> {
  if (e.plans) return Promise.resolve();
  if (!loading.has(e)) {
    const p = fetchPlans(code, e.stats).then((x) => {
      if (!x) throw new Error(`${code}: random maps not found`);
      e.plans = x;
    });
    loading.set(e, p);
    p.catch(() => loading.delete(e));
  }
  return loading.get(e)!;
}

export function planAssignment(e: Ensemble, k: number): Uint8Array | Uint16Array {
  const n = e.stats.n_precincts;
  return e.plans!.subarray(k * n, (k + 1) * n);
}

/** Plan index shown at a percentile (0–100) of the order. */
export function planAtPercentile(e: Ensemble, pct: number): number {
  const r = Math.round((pct / 100) * (e.stats.n_plans - 1));
  return e.order[Math.min(e.stats.n_plans - 1, Math.max(0, r))];
}

export function percentileOfPlan(e: Ensemble, k: number): number {
  return (e.rank[k] / (e.stats.n_plans - 1)) * 100;
}

// ------------------------------------------------------------------ histogram (SVG)

export interface HistogramMarks {
  enacted?: number; // Dem seats of the enacted plan
  before?: number; // Dem seats of the map before a mid-decade redraw (while it is shown)
  beforeLabel?: string; // its years, for the legend
  shown?: number; // Dem seats of the plan on the map
  voteNote?: string; // the statewide two-party vote and the seats it would be worth, written below (no line: user, 2026-12-16)
}

/** Bars of plan counts per Dem seat total; returns an SVG string. The marker lines (enacted plan, the plan on the
 *  map when no random plan has its seat count) carry no text on the chart: a legend row under the seat
 *  numbers names them (2026-12-06: the labels over the bars were cluttered). */
export function histogramSvg(stats: EnsembleStats, marks: HistogramMarks, width = 300, height = 120): string {
  const counts = new Map<number, number>();
  for (const s of stats.dem_seats) counts.set(s, (counts.get(s) ?? 0) + 1);
  const xs = [...counts.keys(), ...(marks.enacted !== undefined ? [marks.enacted] : []), ...(marks.shown !== undefined ? [marks.shown] : []),
    ...(marks.before !== undefined ? [marks.before] : [])];
  const lo = Math.min(...xs), hi = Math.max(...xs);
  const nBins = hi - lo + 1;
  const maxC = Math.max(...counts.values());
  const top = 6, axisLabels = 20, legendH = 18;
  const plotH = height - top - axisLabels;
  const bw = width / nBins;
  const gap = Math.min(2, bw * 0.2);
  const parts: string[] = [];
  for (let s = lo; s <= hi; s++) {
    const c = counts.get(s) ?? 0;
    const x = (s - lo) * bw;
    const h = (c / maxC) * plotH;
    const isShown = marks.shown === s;
    const fill = isShown ? "var(--ink)" : "var(--bar)";
    if (c > 0) {
      const r = Math.min(4, (bw - gap) / 2, h);
      const w = bw - gap;
      // rounded top corners, square at the baseline
      parts.push(`<path d="M${x + gap / 2},${top + plotH} v${-(h - r)} q0,${-r} ${r},${-r} h${w - 2 * r} q${r},0 ${r},${r} v${h - r} z" fill="${fill}"/>`);
    }
    // full-height hit target for hover, down over the seat number; a seat count with maps is clickable (shows one)
    parts.push(`<rect class="hit${c > 0 ? " pick" : ""}" x="${x}" y="${top}" width="${bw}" height="${plotH + axisLabels}" fill="transparent" data-seats="${s}" data-count="${c}"/>`);
    const label = nBins <= 16 || (s - lo) % Math.ceil(nBins / 12) === 0;
    if (label) parts.push(`<text x="${x + bw / 2}" y="${top + plotH + 14}" text-anchor="middle">${s}</text>`);
  }
  parts.push(`<line x1="0" x2="${width}" y1="${top + plotH + 0.5}" y2="${top + plotH + 0.5}" stroke="var(--axis)"/>`);
  const legend: [string, string][] = []; // [line style, text]
  const vline = (v: number, style: string) =>
    parts.push(`<line x1="${(v - lo + 0.5) * bw}" x2="${(v - lo + 0.5) * bw}" y1="${top}" y2="${top + plotH}" ${style}/>`);
  if (marks.shown !== undefined && !counts.get(marks.shown)) {
    // the plan on the map has a seat count no random plan produced: mark it explicitly
    const st = `stroke="var(--ink)" stroke-width="2"`;
    vline(marks.shown, st);
    legend.push([st, "This map"]);
  }
  if (marks.before !== undefined) {
    const st = `stroke="var(--ink)" stroke-width="2" stroke-dasharray="6 2"`;
    vline(marks.before, st);
    legend.unshift([st, marks.beforeLabel ?? "Earlier"]);
  }
  if (marks.enacted !== undefined) {
    const st = `stroke="var(--accent)" stroke-width="2" stroke-dasharray="3 2"`;
    vline(marks.enacted, st);
    legend.unshift([st, "Enacted"]);
  }
  // legend row: a short line swatch and its name for each marker
  let lx = 0;
  const ly = height + legendH - 5;
  for (const [st, text] of legend) {
    parts.push(`<line x1="${lx}" x2="${lx + 14}" y1="${ly - 4}" y2="${ly - 4}" ${st}/>`);
    parts.push(`<text x="${lx + 18}" y="${ly}" class="mark-label legend">${text}</text>`);
    lx += 18 + text.length * 6.2 + (legend.length > 2 ? 6 : 14);
  }
  let H = height + (legend.length ? legendH : 0);
  if (marks.voteNote) {
    H += legendH;
    parts.push(`<text x="0" y="${H - 5}" class="mark-label legend">${marks.voteNote}</text>`);
  }
  return `<svg viewBox="0 0 ${width} ${H}" width="100%" role="img" aria-label="Histogram of Democratic seats across ${stats.n_plans} random maps">${parts.join("")}</svg>`;
}

