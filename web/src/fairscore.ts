// Fair maps' own scores, ported from pipeline/optimize.py (user, 2026-12-22: the Draw tab's Evaluate popup). Each
// takes the districts' Democratic two-party shares (index 0..k-1, 2024 votes). Must match the pipeline: checked
// against fair_value on the served maps (GA, NC).
import { EXPECTED_SPREAD, capped, type TidyWeights } from "./metrics";

/** CDF of Student's t with 4 degrees of freedom (closed form; optimize._t4_cdf). */
export function t4cdf(x: number): number {
  const q = 1 + (x * x) / 4;
  return 0.5 + 0.375 * (x / Math.sqrt(q)) * (1 - (x * x) / (12 * q));
}
/** Integral of t f(t) from -inf to x, t with 4 df (optimize._t4_partial). */
function t4partial(x: number): number {
  return (-(4 + x * x) / 3) * 0.375 * (1 + (x * x) / 4) ** -2.5;
}

/** E over swings S = sigma x T (T: t, 4 df) of |seats(S) - k clip(statewide + S, 0, 1)| (optimize.weighted_seat_gap). */
export function weightedSeatGap(s: number[], statewide: number, sigma: number): number {
  const k = s.length;
  const flips = s.map((x) => 0.5 - x).sort((a, b) => a - b);
  const pts = [...new Set([...flips, -statewide, 1 - statewide])].sort((a, b) => a - b);
  const edges = [-Infinity, ...pts, Infinity];
  let total = 0;
  for (let e = 0; e + 1 < edges.length; e++) {
    const a = edges[e], b = edges[e + 1];
    if (b <= a) continue;
    const mid = Number.isFinite(a) && Number.isFinite(b) ? (a + b) / 2 : !Number.isFinite(a) ? b - 1 : a + 1;
    const seats = flips.filter((f) => f < mid).length;
    const v = statewide + mid;
    let c: number, m: number;
    if (v <= 0) { c = seats; m = 0; } else if (v >= 1) { c = seats - k; m = 0; } else { c = seats - k * statewide; m = -k; }
    let cuts = [a, b];
    if (m !== 0) { const z0 = -c / m; if (a < z0 && z0 < b) cuts = [a, z0, b]; }
    for (let j = 0; j + 1 < cuts.length; j++) {
      const lo = cuts[j], hi = cuts[j + 1], lo_ = lo / sigma, hi_ = hi / sigma;
      const P = (Number.isFinite(hi_) ? t4cdf(hi_) : 1) - (Number.isFinite(lo_) ? t4cdf(lo_) : 0);
      const D = (Number.isFinite(hi_) ? t4partial(hi_) : 0) - (Number.isFinite(lo_) ? t4partial(lo_) : 0);
      const part = c * P + m * sigma * D;
      const mid2 = Number.isFinite(lo) && Number.isFinite(hi) ? (lo + hi) / 2 : !Number.isFinite(lo) ? hi - 1 : lo + 1;
      total += c + m * mid2 >= 0 ? part : -part;
    }
  }
  return total;
}

/** Proportional to votes (swing_step 0, the site's rule): minus the weighted seat gap. */
export const proportionalValue = (s: number[], statewide: number, sigma: number) => -weightedSeatGap(s, statewide, sigma);

export interface SymTarget { target: number[]; weight: number; seat_target?: number; seat_weight?: number; seat_sigma?: number;
  now_target?: number; now_weight?: number; now_sigma?: number }

const expectedT = (s: number[], sigma: number) => s.reduce((t, x) => t + 1 - t4cdf((0.5 - x) / sigma), 0);

/** The Symmetric random map's score (optimize.typical_value). */
export function typicalValue(s: number[], typ: SymTarget): number {
  const r = typicalRaw(s, typ);
  return -typ.weight * r.shape - (typ.seat_weight ?? 0) * r.seatOff - (typ.now_weight ?? 0) * r.nowOff;
}

/** The symmetric score's inputs: squared gaps between the sorted district shares and the target's, expected seats
 *  over vote swings off the target's, seats today off the target's (0 when that part has no weight). */
export function typicalRaw(s: number[], typ: SymTarget): { shape: number; seatOff: number; nowOff: number } {
  const sorted = [...s].sort((a, b) => a - b);
  return {
    shape: sorted.reduce((t, x, i) => t + (x - typ.target[i]) ** 2, 0),
    seatOff: (typ.seat_weight ?? 0) > 0 ? Math.abs(expectedT(s, typ.seat_sigma!) - typ.seat_target!) : 0,
    nowOff: (typ.now_weight ?? 0) > 0 ? Math.abs(expectedT(s, typ.now_sigma!) - typ.now_target!) : 0,
  };
}

const COMPETITIVE_FLAT = 0.005, COMPETITIVE_SEAT_WEIGHT = 1.0;

/** Highly competitive (optimize.competitive_value): band 45-55%, full credit within half a point of 50%; minus a
 *  seat off the Symmetric random map's seats at the 2024 vote. */
export function competitiveValue(s: number[], sym: SymTarget | null): number {
  const r = competitiveRaw(s, sym);
  return r.band + COMPETITIVE_NEAR * (Number.isFinite(r.out) ? 1 - Math.min(r.out / 0.5, 1) : 1) - COMPETITIVE_SEAT_WEIGHT * r.seatOff;
}
export const COMPETITIVE_NEAR = 0.25;
export { COMPETITIVE_SEAT_WEIGHT };

/** The competitive score's inputs: band credit (1 per district near 50%, 1/2 at the band's edge), the closest
 *  district outside the band (share away from it; Infinity: none), expected seats off the symmetric count (0: none). */
export function competitiveRaw(s: number[], sym: SymTarget | null): { band: number; out: number; seatOff: number } {
  let value = 0, out = Infinity;
  for (const x of s) {
    if (Math.abs(x - 0.5) <= 0.05) value += 1 - 0.5 * Math.min(Math.max(Math.abs(x - 0.5) - COMPETITIVE_FLAT, 0) / (0.05 - COMPETITIVE_FLAT), 1);
    else out = Math.min(out, x < 0.45 ? 0.45 - x : x - 0.55);
  }
  let seatOff = 0;
  if (sym && sym.seat_target != null) seatOff = Math.abs(expectedT(s, EXPECTED_SPREAD) - expectedT(sym.target, EXPECTED_SPREAD));
  return { band: value, out, seatOff };
}

export const GROUP_COLS = ["hisp", "black", "asian", "native", "pacific", "white"] as const;

/** Proportional minority representation (optimize.minority_value, squared gaps): per group, its credit summed over
 *  districts (share cubed over the district's sum of cubes) against its share of the state's adults x seats.
 *  vap: per district; g: per group, per district (voting-age population). Returns [value, credit per group]. */
export function minorityValue(vap: number[], g: number[][], targets: number[]): [number, number[]] {
  const credit = g.map(() => 0);
  for (let d = 0; d < vap.length; d++) {
    if (!(vap[d] > 0)) continue;
    const w = g.map((x) => Math.max(x[d] / vap[d], 0) ** 3);
    const sum = Math.max(w.reduce((a, b) => a + b, 0), 1e-300);
    w.forEach((x, j) => { credit[j] += x / sum; });
  }
  return [-credit.reduce((t, n, j) => t + (n - targets[j]) ** 2, 0), credit];
}

/** The tie-breaker every fair setting adds (metrics.tidy_terms): capped compactness and detached pieces. */
export function tidyTerms(ppMean: number, w: TidyWeights, crossings: number, k: number): number {
  const [pp, water] = tidyParts(ppMean, w, crossings, k);
  return pp + water;
}

/** The tie-breaker's two parts: [compactness, detached pieces]. */
export function tidyParts(ppMean: number, w: TidyWeights, crossings: number, k: number): [number, number] {
  const cap = Math.max(1, Math.round(w.water_cap * k), w.water_cap_min);
  return [w.pp_mean * capped(ppMean, w), w.water * (1 - Math.min(crossings, cap) / cap)];
}
