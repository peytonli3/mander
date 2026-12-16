// Random-plan ensembles: loading, ordering, and the seats histogram.
import { dataUrl } from "./data";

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
  mm_single?: number[]; // majority-minority districts per plan (racial data, display only; pipeline/demographics.py)
  mm_coalition?: number[];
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
  plans: Uint8Array | Uint16Array; // plan-major, n_plans x n_precincts
  order: Int32Array; // plan indices sorted by (dem seats, lean)
  rank: Int32Array; // inverse of order
}

const cache = new Map<string, Promise<Ensemble | null>>();

export function loadEnsemble(code: string, chamber: string): Promise<Ensemble | null> {
  const key = `${code}/${chamber}`;
  if (!cache.has(key)) cache.set(key, fetchEnsemble(code, chamber));
  return cache.get(key)!;
}

async function fetchEnsemble(code: string, chamber: string): Promise<Ensemble | null> {
  const sr = await fetch(dataUrl(code, `ensemble_${chamber}_stats.json`));
  // Missing file: a 404, or (dev servers / SPA hosts) an HTML fallback page with status 200.
  if (!sr.ok || !(sr.headers.get("content-type") ?? "").includes("json")) return null;
  const stats = (await sr.json()) as EnsembleStats;
  const br = await fetch(dataUrl(code, `ensemble_${chamber}.bin.gz`));
  if (!br.ok) return null;
  let buf = new Uint8Array(await br.arrayBuffer());
  // Some hosts send .gz with Content-Encoding: gzip (browser already decompressed); others don't.
  if (buf[0] === 0x1f && buf[1] === 0x8b) {
    const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    buf = new Uint8Array(await new Response(stream).arrayBuffer());
  }
  const plans = stats.dtype === "uint16" ? new Uint16Array(buf.buffer, buf.byteOffset, buf.byteLength / 2) : buf;
  if (plans.length !== stats.n_plans * stats.n_precincts) {
    throw new Error(`ensemble_${chamber}: expected ${stats.n_plans}x${stats.n_precincts} values, got ${plans.length}`);
  }
  const tie = stats.expected_seats ?? stats.swing_seats;
  const order = Int32Array.from({ length: stats.n_plans }, (_, i) => i).sort(
    // seats at the 2024 result, then expected seats (win chances), then lean
    (a, b) => stats.dem_seats[a] - stats.dem_seats[b] || (tie ? tie[a] - tie[b] : 0) || stats.lean[a] - stats.lean[b],
  );
  const rank = new Int32Array(stats.n_plans);
  order.forEach((k, r) => (rank[k] = r));
  return { stats, plans, order, rank };
}

export function planAssignment(e: Ensemble, k: number): Uint8Array | Uint16Array {
  const n = e.stats.n_precincts;
  return e.plans.subarray(k * n, (k + 1) * n);
}

/** Plan index shown at a percentile (0–100) of the (seats, lean) ordering. */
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
  /** seats x the Democratic two-party share of the 2024 vote (no swing): where seats would match the vote, as a
   *  fractional position; voteShare labels it */
  vote?: number;
  voteShare?: number;
}

/** Bars of plan counts per Dem seat total; returns an SVG string. The marker lines (enacted plan, the plan on the
 *  map when no random plan has its seat count, the vote share) carry no text on the chart: a legend row under the seat
 *  numbers names them (2026-12-06: the labels over the bars were cluttered). */
export function histogramSvg(stats: EnsembleStats, marks: HistogramMarks, width = 300, height = 120): string {
  const counts = new Map<number, number>();
  for (const s of stats.dem_seats) counts.set(s, (counts.get(s) ?? 0) + 1);
  const xs = [...counts.keys(), ...(marks.enacted !== undefined ? [marks.enacted] : []), ...(marks.shown !== undefined ? [marks.shown] : []),
    ...(marks.before !== undefined ? [marks.before] : []),
    // (the vote line: only the seat column it is drawn in, never an empty neighbor it doesn't reach -- user, 2026-12-13)
    ...(marks.vote !== undefined ? [Math.round(marks.vote)] : [])];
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
    legend.push([st, "This plan"]);
  }
  if (marks.vote !== undefined) {
    const st = `stroke="var(--ink-2)" stroke-width="1.5" stroke-dasharray="1 2"`;
    vline(marks.vote, st);
    legend.push([st, marks.voteShare !== undefined ? `Two-party vote: ${(marks.voteShare * 100).toFixed(1)}% D` : "Two-party vote"]);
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
  const H = height + (legend.length ? legendH : 0);
  return `<svg viewBox="0 0 ${width} ${H}" width="100%" role="img" aria-label="Histogram of Democratic seats across ${stats.n_plans} random plans">${parts.join("")}</svg>`;
}

