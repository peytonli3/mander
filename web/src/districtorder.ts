// Districts in order (user, 2026-12-15; replaced the winning-margin histogram on state pages): the shown map's districts
// from most Republican to most Democratic, over the middle 90% of the random maps at each rank. After the ordered
// box plots of Herschlag et al., "Quantifying Gerrymandering in North Carolina" (arXiv 1801.03783).
import { DEM, REP, shareColor } from "./colors";
import { type Ensemble, planAssignment } from "./ensemble";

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

/** The most representative random map (user, 2026-12-15): among the maps whose Democratic seats equal the random maps'
 *  average, rounded (or the nearest count any map has), the one whose districts in order are closest (least squares) to the
 *  average at each rank. shares, tp: the 2024 votes. */
export function representativePlan(ens: Ensemble, seats: number, shares: Float64Array, tp: Float64Array): number {
  const N = ens.stats.n_plans, all = sortedShares(ens, seats, shares, tp), ds = ens.stats.dem_seats;
  const mean = new Float64Array(seats);
  let m = 0;
  for (let k = 0; k < N; k++) if (!Number.isNaN(all[k * seats])) { m++; for (let r = 0; r < seats; r++) mean[r] += all[k * seats + r]; }
  if (!m) return 0;
  for (let r = 0; r < seats; r++) mean[r] /= m;
  const want = Math.round(ds.reduce((x, y) => x + y, 0) / N);
  let best = 0, off = Infinity, dist = Infinity;
  for (let k = 0; k < N; k++) {
    if (Number.isNaN(all[k * seats])) continue;
    const o = Math.abs(ds[k] - want);
    if (o > off) continue;
    let e = 0;
    for (let r = 0; r < seats; r++) e += (all[k * seats + r] - mean[r]) ** 2;
    if (o < off || e < dist) { best = k; off = o; dist = e; }
  }
  return best;
}

/** The random maps' 5th percentile, median and 95th percentile of the Democratic share, per rank (0 = most Republican). */
export interface RankRanges { lo: number[]; mid: number[]; hi: number[]; plans: number }

/** shares: each precinct's two-party Democratic share (NaN: no votes); tp: its two-party votes. */
export function rankRanges(ens: Ensemble, seats: number, shares: Float64Array, tp: Float64Array): RankRanges {
  const N = ens.stats.n_plans, rows = sortedShares(ens, seats, shares, tp), all = new Float64Array(seats * N);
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
 *  for a chamber without random maps. Each column's data-d is its district, data-r its rank. */
export function districtOrderSvg(shares: number[], ranges: RankRanges | null): string {
  const ds = shares.map((s, i) => ({ s, d: i + 1 })).filter((x) => x.s >= 0).sort((a, b) => a.s - b.s);
  if (!ds.length) return "";
  const rg = ranges && ranges.lo.length === ds.length ? ranges : null;
  const W = 300, H = 150, left = 30, top = 5, bottom = 5;
  const vals = [...ds.map((x) => x.s), ...(rg ? [...rg.lo, ...rg.hi] : []), 0.45, 0.55];
  const lo = Math.max(0, Math.floor(Math.min(...vals) * 20 - 0.2) / 20), hi = Math.min(1, Math.ceil(Math.max(...vals) * 20 + 0.2) / 20);
  const y = (v: number) => top + ((hi - v) / (hi - lo)) * (H - top - bottom);
  const step = (W - left) / ds.length, x = (r: number) => left + (r + 0.5) * step;
  const grid = hi - lo > 0.45 ? 0.2 : 0.1, out: string[] = [];
  for (let g = 0.5 - 5 * grid; g <= 1; g += grid) {
    if (g < lo - 1e-9 || g > hi + 1e-9) continue;
    const half = Math.abs(g - 0.5) < 1e-9;
    out.push(`<line x1="${left}" x2="${W}" y1="${y(g)}" y2="${y(g)}" stroke="${half ? "var(--ink-2)" : "var(--line)"}"/>` +
      `<text x="${left - 5}" y="${y(g) + 3.5}" text-anchor="end">${Math.round(g * 100)}%</text>`);
  }
  if (rg) {
    const w = step > 6 ? Math.min(16, step * 0.72) : step + 0.3; // (many districts: the bars join into a band)
    ds.forEach((_, r) => out.push(
      `<rect x="${x(r) - w / 2}" y="${y(rg.hi[r])}" width="${w}" height="${Math.max(1, y(rg.lo[r]) - y(rg.hi[r]))}" rx="${step > 6 ? 2 : 0}" fill="#d9d9d9"/>`));
    ds.forEach((_, r) => out.push(`<line x1="${x(r) - w / 2}" x2="${x(r) + w / 2}" y1="${y(rg.mid[r])}" y2="${y(rg.mid[r])}" stroke="#8a8a8a" stroke-width="1.5"/>`));
  }
  const R = Math.max(1.1, Math.min(4.5, step * 0.36));
  ds.forEach((c, r) => out.push(`<circle cx="${x(r)}" cy="${y(c.s)}" r="${R}" fill="${shareColor(c.s)}" stroke="${c.s > 0.5 ? DEM : REP}" stroke-width="${R > 2.5 ? 1.2 : R > 1.5 ? 0.7 : 0}"/>`));
  ds.forEach((c, r) => out.push(`<rect class="hit" x="${left + r * step}" y="0" width="${step}" height="${H}" fill="transparent" data-d="${c.d}" data-r="${r}"/>`));
  const dem = ds.filter((c) => c.s > 0.5).length;
  return `<div class="do">
    <div class="mh-h">Districts in order: Democratic share of the two-party vote</div>
    <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Districts from most Republican to most Democratic: ${ds.length - dem} under 50% Democratic, ${dem} over">${out.join("")}</svg>
    <div class="mh-axis"><span>Most Republican</span><span>Most Democratic</span></div>
    ${rg ? `<div class="do-key"><i></i>Middle 90% of random plans, with the median</div>` : ""}
  </div>`;
}
