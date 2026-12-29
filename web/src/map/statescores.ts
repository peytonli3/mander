// National "Statewide totals" view, one map type at a time (user, 2026-12-29): each state's seats and gerrymander grade in
// 2024 votes, worked out ahead by scripts/state-scores.mjs so the view needn't read every state's maps.
import { dataUrl, tryJSON } from "../shared/data";
import { type GerryScore, gerryParty } from "../shared/gerryscore";
import type { NatSetting } from "./national";

/** A map's districts' Democratic shares x 100,000 in 2024 and in 2020, then lean, points and competitive districts (2024). */
type Row = [number[], number[], number, number, number];
/** By state: its number of seats, its maps, and the map each setting shows (settingKey). */
export type StateScores = Record<string, { seats: number; maps: Row[]; pick: Record<string, number> }>;
export interface StateScore { seats: number; dem: number; tied: number; score: GerryScore | null } // (score: none with one seat)

export const settingKey = (s: NatSetting) => s.plan !== "optimized" ? s.plan
  : s.kind === "gerrymander" ? `${s.target}|${s.margin}|${s.level}|${s.county ? 1 : 0}`
  : `${s.kind}|${s.county && s.kind !== "fewest_splits" ? 1 : 0}`;

let file: Promise<StateScores | null> | undefined;
export const loadScores = () => (file ??= tryJSON<StateScores>(dataUrl("US", "statescores.json")).catch(() => null));

/** The seats in the year's votes after the swing; the grade is always from the 2024 votes, as on the states' pages. */
export function scoreOf(all: StateScores, abbr: string, s: NatSetting, year: 2024 | 2020, swing: number): StateScore | null {
  const st = all[abbr], m = st?.maps[st.pick[settingKey(s)]];
  if (!m) return null;
  let dem = 0, tied = 0;
  for (const x of m[year === 2020 ? 1 : 0]) if (x === 50000 && !swing) tied++; else if (x / 1e5 + swing > 0.5 + 1e-9) dem++;
  return { seats: st.seats, dem, tied, score: st.seats > 1 ? { lean: m[2], points: m[3], competitive: m[4] } : null };
}

/** The place on gradeColorExpression's scale: the party the map favors, deeper with more points; 10 + points for no party; -1 without
 *  a score. */
export function scoreValue(x: StateScore | null): number {
  if (!x?.score) return -1;
  return gerryParty(x.score) ? 0.5 + (Math.sign(x.score.lean) * Math.min(100, x.score.points) * 0.3) / 100 : 10 + Math.round(x.score.points);
}

/** The place on the vote colors' scale by the Democratic share of the seats: none at its red end, all at its blue end, even in the middle. */
export const seatValue = (x: StateScore | null) => (x ? 0.2 + (0.6 * (x.dem + x.tied / 2)) / x.seats : -1);
