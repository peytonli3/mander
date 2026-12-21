/** Voting-age population by race and Hispanic origin (Census 2020 P.L. 94-171, table P4; pipeline/demographics.py),
 *  for display only: the map coloring, hovers and the majority-minority metric. Never used by the optimizer. */
import { dataUrl } from "./data";

export const GROUPS = ["hisp", "black", "asian", "native", "pacific"] as const;
export type Group = (typeof GROUPS)[number] | "white" | "minority";
/** The groups the "Shown" selector offers, in its order (non-Hispanic white added, user 2026-12-10). */
export const SELECTABLE: Group[] = ["white", ...GROUPS]; // (user, 2026-12-21: no "Non-white" view; every group on its own)
export const GROUP_LABELS: Record<Group, string> = {
  white: "White (non-Hispanic)", black: "Black", hisp: "Hispanic", asian: "Asian", native: "Native American",
  pacific: "Pacific Islander", minority: "Non-white",
};
/** Hovers list a group only above this share of the voting-age population (user, 2026-12-10). */
const HOVER_MIN = 0.05;

export interface Demographics {
  vap: number[]; hisp: number[]; white: number[]; black: number[]; native: number[]; asian: number[]; pacific: number[];
  source: string; rule: string;
}

/** The state's demographics.json, or null where it hasn't been made. */
export async function loadDemographics(code: string): Promise<Demographics | null> {
  try {
    const r = await fetch(dataUrl(code, "demographics.json"));
    if (!r.ok || !(r.headers.get("content-type") ?? "").includes("json")) return null;
    return (await r.json()) as Demographics;
  } catch {
    return null;
  }
}

/** A group's count in precinct i ("minority": everyone but non-Hispanic whites). */
export function groupCount(d: Demographics, g: Group, i: number): number {
  return g === "minority" ? d.vap[i] - d.white[i] : d[g][i];
}

/** A group's share of the voting-age population over a set of precincts (NaN if nobody of voting age). */
export function groupShare(d: Demographics, g: Group, ids: Iterable<number>): number {
  let n = 0, v = 0;
  for (const i of ids) { n += groupCount(d, g, i); v += d.vap[i]; }
  return v > 0 ? n / v : NaN;
}

/** Every group's share per district (index 1..seats). */
export function districtShares(d: Demographics, assign: ArrayLike<number>, seats: number): Record<Group, Float64Array> {
  const keys = [...GROUPS, "white"] as const;
  const sum: Record<string, Float64Array> = {};
  for (const k of keys) sum[k] = new Float64Array(seats + 1);
  const vap = new Float64Array(seats + 1);
  for (let i = 0; i < assign.length; i++) {
    const k = assign[i];
    if (!k) continue;
    vap[k] += d.vap[i];
    for (const g of keys) sum[g][k] += d[g][i];
  }
  const out = {} as Record<Group, Float64Array>;
  for (const g of keys) out[g] = sum[g].map((x, k) => (vap[k] > 0 ? x / vap[k] : NaN));
  out.minority = out.white.map((w) => 1 - w);
  return out;
}

/** Majority-minority districts, counted like pipeline/demographics.py: "single" -- one minority group over half the
 *  voting-age population; "coalition" -- non-white (everyone but non-Hispanic whites) over half; and each group's count. */
export function majorityMinority(d: Demographics, assign: ArrayLike<number>, seats: number):
    { single: number; coalition: number; by: Record<(typeof GROUPS)[number], number> } {
  const s = districtShares(d, assign, seats);
  const by = Object.fromEntries(GROUPS.map((g) => [g, 0])) as Record<(typeof GROUPS)[number], number>;
  let single = 0, coalition = 0;
  for (let k = 1; k <= seats; k++) {
    let any = false;
    for (const g of GROUPS) if (s[g][k] > 0.5) { by[g]++; any = true; }
    if (any) single++;
    if (s.minority[k] > 0.5) coalition++;
  }
  return { single, coalition, by };
}

/** Tooltip rows (two-column grid): the groups over 5% of the voting-age population here, largest first; the group
 *  the map is colored by (shown) comes first whatever its share, in bold. */
export function demoRow(d: Demographics, ids: Iterable<number>, shown: Group | null = null): string {
  const list = [...ids];
  let vap = 0;
  for (const i of list) vap += d.vap[i];
  if (!(vap > 0)) return "";
  const share = (g: Group) => { let n = 0; for (const i of list) n += groupCount(d, g, i); return n / vap; };
  const rows = (["white", ...GROUPS] as Group[]).map((g) => ({ g, s: share(g) }))
    .filter((r) => r.s > HOVER_MIN && r.g !== shown).sort((a, b) => b.s - a.s);
  if (shown) rows.unshift({ g: shown, s: share(shown) });
  if (!rows.length) return "";
  const pct = (x: number) => `${Math.round(100 * x)}%`;
  return `<span class="tt-sub">Voting-age population</span>` +
    rows.map((r) => {
      const b = r.g === shown ? ' style="font-weight:700"' : ""; // the group the map is colored by: bold
      return `<span${b}>${r.g === "white" ? "White" : GROUP_LABELS[r.g]}</span><span${b}>${pct(r.s)}</span>`;
    }).join("");
}

/** The group scale's five colors, evenly spaced along the square root of the share: a smooth curve that tells small
 *  groups apart instead of showing them all in the lightest purple (user, 2026-12-11; was linear in the share). */
export const GROUP_COLORS = ["#f4f1fa", "#cbbfe3", "#9580c4", "#5e3f9e", "#2f1a66"];

export function groupColorExpression(stateKey: string): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return ["case", ["<", v, 0], "#e6e6e6",
    ["interpolate", ["linear"], ["sqrt", v], ...GROUP_COLORS.flatMap((c, k) => [k / (GROUP_COLORS.length - 1), c])]];
}
