// Gerrymander grade (user, 2026-12-17; trial first): points from 0 to 100, shown as a letter.
// Seats: each district counts half as won or lost and half as its chance to win (the page's "expected" curve), so a seat that
// barely flips doesn't move the score by a whole seat. A party's extra seats are the ones beyond the random maps' median, each
// weighted by how rarely random maps have it, 1 - 2 x the share that do; the part that brings the party up to its share of the
// statewide vote counts a quarter. Half the score is the 2024 result, half the average over shifts of the vote both ways (user, 2026-12-24:
// was only against the party, which missed seats sitting just short of flipping together)
// (the fair maps' swing curve: Student t, 4 degrees of freedom, 5 points of vote share wide). 100 = extra seats as many as the random maps' spread, 5th to 95th percentile, at least 1 seat (user, 2026-12-20; was a fifth of the seats).
// Competitive districts: up to 10 points more when random maps rarely have as few, times how far short of the random maps' median
// the map falls (user, 2026-12-25; was the rarity alone, which hit large chambers for small shortfalls). No bonus for many.
import { COMPETITIVE_HI, COMPETITIVE_LO, winProb } from "./metrics";

const STEP = 0.005, SIDE = 40, SPREAD = 0.05; // shifts: half a point of vote share apart, up to 20 points each way
const TOWARD_VOTE = 0.25, FEW_COMPETITIVE = 10; // quarter credit toward the vote share (user, 2026-12-20; was half)
const CELLS = 20; // tables in steps of 0.05 seats
const N = 2 * SIDE + 1;
const W = Float64Array.from({ length: SIDE + 1 }, (_, i) => (i ? (1 + ((i * STEP) / SPREAD) ** 2 / 4) ** -2.5 : 0));
const WSUM = W.reduce((a, b) => a + b, 0);
const clip = (x: number) => Math.min(1, Math.max(0, x));

// half won, half chance to win, by share in steps of 0.0001
const FINE = 10000;
const CHANCE = Float64Array.from({ length: FINE + 1 }, (_, i) => winProb(i / FINE) / 2);
const worth = (x: number) => (x > 0.5 ? 0.5 : 0) + CHANCE[Math.round(clip(x) * FINE)];

export interface GerryBase {
  seats: number;
  spread: number; // the random maps' seats, 5th to 95th percentile apart
  dem: Float64Array; rep: Float64Array; // weighted extra seats at shift i with c / CELLS Democratic seats: [i * (seats * CELLS + 1) + c]
  random: number; // the random maps' median Democratic seats at the 2024 result
  competitive: Int32Array; // each random map's competitive districts, sorted
}
export interface GerryScore {
  lean: number; // from the seats alone: above 0 Democratic, below 0 Republican
  points: number; // with the competitive-district points
  competitive: number;
}

const seatsAt = (shares: ArrayLike<number>, i: number) => {
  let s = 0;
  for (let k = 0; k < shares.length; k++) if (shares[k] === shares[k]) s += worth(shares[k] + (i - SIDE) * STEP);
  return s;
};
const countCompetitive = (shares: ArrayLike<number>) => {
  let n = 0;
  for (let k = 0; k < shares.length; k++) if (shares[k] >= COMPETITIVE_LO && shares[k] <= COMPETITIVE_HI) n++;
  return n;
};

/** rows: each random map's district shares, `seats` at a time; vote: the statewide two-party Democratic share. */
export function gerryBase(rows: Float64Array, seats: number, vote: number): GerryBase | null {
  const maps: Float64Array[] = [];
  for (let k = 0; k * seats < rows.length; k++) if (!Number.isNaN(rows[k * seats])) maps.push(rows.subarray(k * seats, (k + 1) * seats));
  if (!maps.length) return null;
  const M = maps.length, C = seats * CELLS, L = C + 1, dem = new Float64Array(N * L), rep = new Float64Array(N * L), count = new Int32Array(L + 1);
  for (let i = 0; i < N; i++) {
    count.fill(0);
    for (const m of maps) count[Math.min(C, Math.floor(seatsAt(m, i) * CELLS + 0.5))]++; // (cells whose middle it has passed)
    for (let c = C; c >= 0; c--) count[c] += count[c + 1];
    const v = seats * clip(vote + (i - SIDE) * STEP), o = i * L;
    const toward = (c: number, d: boolean) => ((c + 0.5) / CELLS < v === d ? TOWARD_VOTE : 1);
    for (let c = 0; c < C; c++) dem[o + c + 1] = dem[o + c] + (clip(1 - (2 * count[c + 1]) / M) * toward(c, true)) / CELLS;
    for (let c = C - 1; c >= 0; c--) rep[o + c] = rep[o + c + 1] + (clip((2 * count[c + 1]) / M - 1) * toward(c, false)) / CELLS;
  }
  const won = Int32Array.from(maps, (m) => m.reduce((n, x) => n + (x > 0.5 ? 1 : 0), 0)).sort(), h = M >> 1;
  // how far apart the random maps run: 5th to 95th percentile of their seats (user, 2026-12-20)
  const sp = Float64Array.from(maps, (m) => seatsAt(m, SIDE)).sort();
  const spread = sp[Math.floor(0.95 * (M - 1))] - sp[Math.floor(0.05 * (M - 1))];
  return { spread, seats, dem, rep, random: M % 2 ? won[h] : (won[h - 1] + won[h]) / 2, competitive: Int32Array.from(maps, countCompetitive).sort() };
}

export function gerryScore(b: GerryBase, shares: ArrayLike<number>): GerryScore {
  const C = b.seats * CELLS, L = C + 1;
  const at = (t: Float64Array, i: number) => {
    const x = Math.min(C, seatsAt(shares, i) * CELLS), c = Math.min(C - 1, Math.floor(x)), o = i * L + c;
    return t[o] + (x - c) * (t[o + 1] - t[o]);
  };
  let d = 0, r = 0;
  for (let j = 1; j <= SIDE; j++) {
    d += (W[j] * (at(b.dem, SIDE - j) + at(b.dem, SIDE + j))) / 2;
    r += (W[j] * (at(b.rep, SIDE - j) + at(b.rep, SIDE + j))) / 2;
  }
  d = (at(b.dem, SIDE) + d / WSUM) / 2;
  r = (at(b.rep, SIDE) + r / WSUM) / 2;
  const lean = (100 * (d >= r ? d : -r)) / Math.max(b.spread, 1);
  const competitive = countCompetitive(shares);
  let few = 0;
  while (few < b.competitive.length && b.competitive[few] <= competitive) few++;
  const mid = b.competitive[b.competitive.length >> 1], short = mid ? clip(1 - competitive / mid) : 0;
  return { lean, competitive, points: Math.min(100, Math.abs(lean) + FEW_COMPETITIVE * short * clip(1 - (2 * few) / b.competitive.length)) };
}

// letter grades on the rounded points (user, 2026-12-17): no D, which would read as "Democratic"
const GRADES: [number, string][] = [[50, "F"], [40, "C−"], [30, "C"], [20, "C+"], [17, "B−"], [13, "B"], [10, "B+"], [7, "A−"], [4, "A"], [0, "A+"]];
export const gerryGrade = (s: GerryScore) => GRADES.find(([from]) => Math.round(s.points) >= from)![1];
/** The party a map favors; none for an A or A+, or when only the lack of competitive districts lowers the grade. */
export const gerryParty = (s: GerryScore) => (Math.round(Math.abs(s.lean)) < 7 ? null : s.lean > 0 ? "Democrats" : "Republicans");
