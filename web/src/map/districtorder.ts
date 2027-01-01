// Districts in order (replaced the winning-margin histogram on state pages): the shown map's districts
// from most Republican to most Democratic, over the middle 90% of the random maps at each rank. After the ordered
// box plots of Herschlag et al., "Quantifying Gerrymandering in North Carolina" (arXiv 1801.03783).
import { DEM, DEM_LETTER, DEM_WORD, REP, TIED, shareColor } from "../shared/colors";
import { isTied } from "../shared/metrics";
import { type Ensemble, planAssignment } from "./ensemble";
import { gerryBase } from "../shared/gerryscore";
import { ordinal } from "../shared/ordinal";

/** Each random map's districts' Democratic shares in order, rows of `seats` (NaN row: a district without votes). */
function sortedShares(ens: Ensemble, seats: number, shares: Float64Array, tp: Float64Array): Float64Array {
  const n = tp.length, N = ens.stats.n_plans, out = new Float64Array(seats * N);
  const dv = new Float64Array(n);
  for (let i = 0; i < n; i++) dv[i] = tp[i] > 0 ? shares[i] * tp[i] : 0;
  const d = new Float64Array(seats + 1), t = new Float64Array(seats + 1), s = new Float64Array(seats);
  for (let k = 0; k < N; k++) {
    const a = planAssignment(ens, k);
    d.fill(0); t.fill(0);
    for (let i = 0; i < n; i++) { d[a[i]] += dv[i]; t[a[i]] += tp[i]; }
    let ok = true;
    for (let x = 1; x <= seats; x++) { if (!(t[x] > 0)) ok = false; s[x - 1] = d[x] / t[x]; }
    out.set(ok ? s.sort() : s.fill(NaN), k * seats);
  }
  return out;
}

/** Puts the random maps in order for the percentile slider: Democratic seats, then the Democratic seat
 *  score, then the sum of the districts' Democratic shares. The seat score adds up the districts, each the square root of
 *  its winning margin over 20 points, at most 1 (the gerrymanders' safety curve), minus for a Republican district: safer
 *  Democratic seats and closer Republican ones raise it. shares, tp: the votes of the election shown (setGerry: the 2024
 *  votes, which also set the gerrymander score's baseline; the order follows the election shown; a swing
 *  map, its second election).
 *  pipeline/ensembles/representative.py picks the 50th percentile by the same rule. */
export function orderPlans(ens: Ensemble, seats: number, shares: Float64Array, tp: Float64Array, setGerry = true): void {
  const N = ens.stats.n_plans, all = ens.plans ? sortedShares(ens, seats, shares, tp) : ens.sorted!; // (not loaded yet: 2024)
  if (setGerry && !ens.gerry) {  // (the gerrymander score's baseline: the 2024 votes only)
    let dv = 0, tv = 0;
    for (let i = 0; i < tp.length; i++) if (tp[i] > 0) { dv += shares[i] * tp[i]; tv += tp[i]; }
    ens.gerry = gerryBase(all, seats, dv / tv);
  }
  // Democratic seats in these votes (the slider follows the election shown)
  const ds = new Int32Array(N);
  const score = new Float64Array(N), sum = new Float64Array(N);
  for (let k = 0; k < N; k++) {
    for (let r = 0; r < seats; r++) {
      const m = all[k * seats + r] - 0.5;
      if (Number.isNaN(m)) continue; // (a map with a district without votes: score 0)
      if (m > 0) ds[k]++;
      score[k] += Math.sign(m) * Math.sqrt(Math.min(Math.abs(m) / 0.1, 1));
      sum[k] += m;
    }
    score[k] = Math.round(score[k] * 1e9); // (rounding noise is no difference)
    sum[k] = Math.round(sum[k] * 1e9);
  }
  ens.order = Int32Array.from({ length: N }, (_, i) => i).sort((a, b) => ds[a] - ds[b] || score[a] - score[b] || sum[a] - sum[b] || a - b);
  ens.rank = new Int32Array(N);
  ens.order.forEach((k, r) => (ens.rank[k] = r));
}

/** The random maps' 5th percentile, median and 95th percentile of the Democratic share, per rank (0 = most Republican). */
export interface RankRanges { lo: number[]; mid: number[]; hi: number[]; plans: number }

/** shares: each precinct's two-party Democratic share (NaN: no votes); tp: its two-party votes. */
export function rankRanges(ens: Ensemble, seats: number, shares: Float64Array, tp: Float64Array): RankRanges {
  return rangesOf(sortedShares(ens, seats, shares, tp), seats);
}

/** The same from each random map's shares in order, `seats` at a time. */
export function rangesOf(rows: Float64Array, seats: number): RankRanges {
  const N = rows.length / seats, all = new Float64Array(seats * N);
  let m = 0; // plans counted (one with a district without votes is left out)
  for (let k = 0; k < N; k++) {
    if (Number.isNaN(rows[k * seats])) continue;
    for (let r = 0; r < seats; r++) all[r * N + m] = rows[k * seats + r];
    m++;
  }
  const out: RankRanges = { lo: [], mid: [], hi: [], plans: m };
  if (!m) return out;
  for (let r = 0; r < seats; r++) {
    const v = all.subarray(r * N, r * N + m).sort();
    const q = (p: number) => { const x = p * (m - 1), j = Math.floor(x); return v[j] + (x - j) * ((v[j + 1] ?? v[j]) - v[j]); };
    out.lo.push(q(0.05)); out.mid.push(q(0.5)); out.hi.push(q(0.95));
  }
  return out;
}

/** shares: two-party Democratic share by district number - 1 (NaN: no votes, left out). ranges: null while drawing, or
 *  for a chamber without random maps. need: a statehouse's seats for a majority and a supermajority, marked by lines once
 *  every district has votes. Each column's data-d is its district, data-r its rank. */
export function districtOrderSvg(shares: number[], ranges: RankRanges | null, need?: ArrayLike<number>): string {
  const ds = shares.map((s, i) => ({ s, d: i + 1 })).filter((x) => x.s >= 0).sort((a, b) => a.s - b.s);
  if (!ds.length) return "";
  const rg = ranges && ranges.lo.length === ds.length ? ranges : null;
  const marks = need && ds.length === shares.length ? need : null;
  const W = 300, H = 150, left = 37, top = 5, bottom = 5;
  const vals = [...ds.map((x) => x.s), ...(rg ? [...rg.lo, ...rg.hi] : []), 0.45, 0.55];
  const lo = Math.max(0, Math.floor(Math.min(...vals) * 20 - 0.2) / 20), hi = Math.min(1, Math.ceil(Math.max(...vals) * 20 + 0.2) / 20);
  const y = (v: number) => top + ((hi - v) / (hi - lo)) * (H - top - bottom);
  const step = (W - left) / ds.length, x = (r: number) => left + (r + 0.5) * step;
  const grid = hi - lo > 0.45 ? 0.2 : 0.1, out: string[] = [];
  for (let g = 0.5 - 5 * grid; g <= 1; g += grid) {
    if (g < lo - 1e-9 || g > hi + 1e-9) continue;
    const half = Math.abs(g - 0.5) < 1e-9;
    out.push(`<line x1="${left}" x2="${W}" y1="${y(g)}" y2="${y(g)}" stroke="${half ? "var(--ink-2)" : "var(--line)"}"/>` +
      `<text x="${left - 5}" y="${y(g) + 3.5}" text-anchor="end">${half ? "Even" : `${g > 0.5 ? DEM_LETTER : "R"}+${Math.round(Math.abs(2 * g - 1) * 100)}`}</text>`);
  }
  if (rg) {
    const w = step > 6 ? Math.min(16, step * 0.72) : step + 0.3; // (many districts: the bars join into a band)
    ds.forEach((_, r) => out.push(
      `<rect x="${x(r) - w / 2}" y="${y(rg.hi[r])}" width="${w}" height="${Math.max(1, y(rg.lo[r]) - y(rg.hi[r]))}" rx="${step > 6 ? 2 : 0}" fill="#d9d9d9"/>`));
    ds.forEach((_, r) => out.push(`<line x1="${x(r) - w / 2}" x2="${x(r) + w / 2}" y1="${y(rg.mid[r])}" y2="${y(rg.mid[r])}" stroke="#8a8a8a" stroke-width="1.5"/>`));
  }
  if (marks) { // a party holds the majority once its districts reach past the middle, a supermajority past the far line
    const [maj, sup] = [marks[0], marks[1]], n = ds.length;
    const mark = (at: number, color: string) => out.push(
      `<line x1="${left + at * step}" x2="${left + at * step}" y1="${top}" y2="${H - bottom}" stroke="${color}" stroke-dasharray="3 3"/>`);
    mark(n / 2, "var(--ink-2)");
    if (sup > maj) { mark(n - sup, "#b0b0b0"); mark(sup, "#b0b0b0"); }
  }
  const R = Math.max(1.1, Math.min(4.5, step * 0.36));
  ds.forEach((c, r) => out.push(`<circle data-d="${c.d}" cx="${x(r)}" cy="${y(c.s)}" r="${R}" fill="${shareColor(c.s)}" stroke="${isTied(c.s) ? TIED : c.s > 0.5 ? DEM : REP}" stroke-width="${R > 2.5 ? 1.2 : R > 1.5 ? 0.7 : 0}"/>`));
  ds.forEach((c, r) => out.push(`<rect class="hit" x="${left + r * step}" y="0" width="${step}" height="${H}" fill="transparent" data-d="${c.d}" data-r="${r}"/>`));
  const tied = ds.filter((c) => isTied(c.s)).length, dem = ds.filter((c) => c.s > 0.5 && !isTied(c.s)).length;
  return `<div class="do">
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Districts from most Republican to most ${DEM_WORD}: ${ds.length - dem - tied} Republican, ${dem} ${DEM_WORD}${tied ? `, ${tied} tied` : ""}">${out.join("")}</svg>
    <div class="mh-axis"><span>Most Republican</span><span>Most ${DEM_WORD}</span></div>
  </div>`;
}

/** A district's place in the order, from the nearer end (r: 0 = most Republican, of n); the district that brings a party
 *  its majority or supermajority is counted from that party's end. */
export function rankText(r: number, n: number, need?: ArrayLike<number>): string {
  const fromDem = n - r, fromRep = r + 1;
  const at = (k: number) => (fromDem === k ? "D" : fromRep === k ? "R" : "");
  const maj = need ? at(need[0]) : "", sup = need && need[1] > need[0] ? at(need[1]) : "";
  const dem = maj || sup ? (maj || sup) === "D" : fromDem <= fromRep, k = dem ? fromDem : fromRep;
  if (fromDem === fromRep) return `median district${maj ? " (majority seat)" : ""}`; // (an odd number of districts)
  return `${k > 1 ? `${ordinal(k)} most` : "most"} ${dem ? DEM_WORD : "Republican"} district${maj ? " (majority seat)" : sup ? " (supermajority seat)" : ""}`;
}
