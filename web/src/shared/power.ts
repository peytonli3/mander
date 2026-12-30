// The statehouse score (pipeline/optimize/power.py power_score): 2 x chance of a majority + 0.5 x chance of a supermajority + 0.5 x chance
// of blocking the other party's, over statewide swings (Student t, 4 degrees of freedom) and each district's own shift (normal).

const WEIGHTS = [2, 0.5, 0.5], SD = 0.0205, POINTS = 64, SWING = 2, SIGMA = 0.05; // (power.py; SIGMA: states.py swing_range)

/** Normal distribution function (Numerical Recipes erfcc, within 1.2e-7). */
function cdf(x: number): number {
  const z = Math.abs(x) * Math.SQRT1_2, t = 1 / (1 + 0.5 * z);
  const r = 0.5 * t * Math.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 +
    t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))));
  return x > 0 ? 1 - r : r;
}
const pdf = (x: number) => Math.exp(-x * x / 2) / Math.sqrt(2 * Math.PI);
/** Equally likely swings: the t (4 df) quantiles, in closed form. */
const SWINGS = Float64Array.from({ length: POINTS }, (_, i) => {
  const p = (i + 0.5) / POINTS, a = Math.sqrt(4 * p * (1 - p)), q = Math.cos(Math.acos(a) / 3) / a;
  return Math.sign(p - 0.5) * 2 * Math.sqrt(q - 1) * SIGMA * SWING;
});

/** The score of a map with `k` districts, worked out again only for the districts whose share changed since the last call.
 *  need: seats for a majority, a supermajority, and blocking one. */
export function powerScorer(k: number, need: ArrayLike<number>) {
  const last = new Float64Array(k).fill(NaN), Q = new Float64Array(k * POINTS), mu = new Float64Array(POINTS), va = new Float64Array(POINTS);
  let calls = 0;
  const load = (share: (d: number) => number) => {
    if (calls++ % 5000 === 0) { last.fill(NaN); Q.fill(0); mu.fill(0); va.fill(0); } // (rounding doesn't add up)
    for (let d = 0; d < k; d++) {
      const s = share(d);
      if (s === last[d]) continue;
      last[d] = s;
      for (let i = 0; i < POINTS; i++) {
        const j = d * POINTS + i, q0 = Q[j], q = cdf((s - 0.5 + SWINGS[i]) / SD);
        mu[i] += q - q0; va[i] += q * (1 - q) - q0 * (1 - q0); Q[j] = q;
      }
    }
  };
  /** share(d): the party's two-party share in district d (0..k - 1). */
  const score = (share: (d: number) => number) => {
    load(share);
    let t = 0;
    for (let i = 0; i < POINTS; i++) { const sd = Math.max(Math.sqrt(Math.max(va[i], 0)), 1e-9); for (let w = 0; w < 3; w++) t += WEIGHTS[w] * cdf((mu[i] - need[w] + 0.5) / sd); }
    return t / POINTS;
  };
  /** How much the score rises per unit of each district's share. */
  const slope = (share: (d: number) => number) => {
    load(share);
    const g = new Float64Array(k);
    for (let i = 0; i < POINTS; i++) {
      const sd = Math.max(Math.sqrt(Math.max(va[i], 0)), 1e-9);
      let dm = 0, dv = 0; // (by the expected seats, and by their variance)
      for (let w = 0; w < 3; w++) { const z = (mu[i] - need[w] + 0.5) / sd, f = WEIGHTS[w] * pdf(z); dm += f / sd; dv -= f * z / (2 * sd * sd); }
      for (let d = 0; d < k; d++) g[d] += (dm + dv * (1 - 2 * Q[d * POINTS + i])) * pdf((last[d] - 0.5 + SWINGS[i]) / SD) / SD / POINTS;
    }
    return g;
  };
  return { score, slope };
}
