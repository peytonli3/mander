// The November 2026 results by district (user, 2026-12-29), shown on the current maps only (pipeline/site/results_2026.py).
// Colors: the margin where the two leading candidates are a Democrat and a Republican, else the winner's party in one flat color,
// the deepest shade where only that party ran.
import { DEM_BLUE, IND_GOLD, REP, RESULT_FLAT } from "../shared/colors";
import { dataUrl, tryJSON } from "../shared/data";

/** c: [name, party, votes], most votes first; s: seats; w: the winners' places in c (none: undecided); t: its name. */
export interface Contest { c: [string, string, number][]; s: number; w: number[]; t?: string }
export type Districts = Record<string, Contest[]>;

const cache = new Map<string, Promise<Record<string, Districts>>>();
/** A state's results by chamber ("US": the U.S. House by state); {} without any. */
export function loadResults(code: string): Promise<Record<string, Districts>> {
  let p = cache.get(code);
  if (!p) {
    p = tryJSON<Record<string, Districts>>(dataUrl(code, "results2026.json")).then((x) => x ?? {}).catch(() => { cache.delete(code); return {}; });
    cache.set(code, p);
  }
  return p;
}

/** The U.S. House races by county: the two leading candidates (the district's first one first) and, by county, their votes and all others'. */
export interface CountyRace { c: [[string, string], [string, string]]; p: Record<string, [number, number, number]> }
const byCounty = new Map<string, Promise<Record<string, CountyRace>>>();
export function loadCounties(code: string): Promise<Record<string, CountyRace>> {
  let p = byCounty.get(code);
  if (!p) {
    p = tryJSON<Record<string, CountyRace>>(dataUrl(code, "results2026_counties.json")).then((x) => x ?? {}).catch(() => { byCounty.delete(code); return {}; });
    byCounty.set(code, p);
  }
  return p;
}
/** The two candidates' colors: their parties', the second of the same party lighter. */
export const raceColors = (r: CountyRace): [string, string] => {
  const [a, b] = [r.c[0][1], r.c[1][1]], x = partyColor(a), y = partyColor(b);
  return [x, x !== y ? y : a === "D" ? "#84b9f3" : a === "R" ? "#f6a097" : "#f4d66c"];
};
/** A county's votes after the swing (a Democrat against a Republican only). */
export function swungCounty(r: CountyRace, v: ArrayLike<number> | undefined, swing: number): ArrayLike<number> | undefined {
  const ps = r.c[0][1] + r.c[1][1], tp = v ? v[0] + v[1] : 0;
  if (!v || !swing || !tp || (ps !== "DR" && ps !== "RD")) return v;
  const a = Math.min(1, Math.max(0, v[0] / tp + (ps === "DR" ? swing : -swing))) * tp;
  return [a, tp - a, v[2]];
}
/** Hover rows of a county's part of a race. */
export function countyRows(r: CountyRace, v: [number, number, number], esc: (s: string) => string): string {
  const total = v[0] + v[1] + v[2], col = [...raceColors(r), "#9a9a9a"], top = Math.max(v[0], v[1]);
  return `<div class="tt-votes">` + v.map((x, i) => {
    if (i === 2 ? !(x > SHOWN_SHARE * total) : !r.c[i][0]) return "";
    const cls = i < 2 && x === top ? ' class="lead"' : "", p = i < 2 ? r.c[i][1] : "";
    return `<span class="dot" style="background:${col[i]}"></span><span${cls}>${i < 2 ? esc(r.c[i][0]) + (p === "O" ? "" : ` (${esc(p)})`) : "Others"}</span>` +
      `<span${cls}>${Math.round(x).toLocaleString("en-US")}</span><span${cls}>${((100 * x) / total).toFixed(1)}%</span>`;
  }).join("") + `</div>`;
}

const partyColor = (p: string) => p === "D" ? DEM_BLUE : p === "R" ? REP : IND_GOLD;
const isWriteIn = (n: string) => n === "Write-ins";

/** The two-party Democratic share of a Democrat-Republican race; NaN for any other. For several seats at once, each
 *  party's votes per candidate. */
export function contestShare(k: Contest): number {
  const real = k.c.filter((x) => !isWriteIn(x[0]));
  if (k.s > 1) {
    const mean = (p: string) => { const v = real.filter((x) => x[1] === p).map((x) => x[2]); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : 0; };
    const d = mean("D"), r = mean("R");
    return d && r ? d / (d + r) : NaN;
  }
  const [a, b] = real;
  if (!a || !b || a[1] + b[1] !== "DR" && a[1] + b[1] !== "RD") return NaN;
  const d = a[1] === "D" ? a[2] : b[2];
  return a[2] + b[2] > 0 ? d / (a[2] + b[2]) : NaN;
}

/** Results after a uniform swing (points of two-party share, as everywhere): Democrat-Republican races move, others stay. */
export function swungDistricts(ds: Districts, swing: number): Districts {
  if (!swing) return ds;
  return Object.fromEntries(Object.entries(ds).map(([d, ks]) => [d, ks.map((k) => swungContest(k, swing))]));
}
function swungContest(k: Contest, swing: number): Contest {
  const s = contestShare(k);
  if (Number.isNaN(s)) return k;
  const t = Math.min(1, Math.max(0, s + swing)), fd = t / s, fr = (1 - t) / (1 - s);
  const c = k.c.map(([n, p, v]): [string, string, number] => [n, p, Math.round(v * (p === "D" ? fd : p === "R" ? fr : 1))]);
  c.sort((a, b) => Number(isWriteIn(a[0])) - Number(isWriteIn(b[0])) || b[2] - a[2]);
  return { ...k, c, w: Array.from({ length: Math.min(k.s, c.length) }, (_, i) => i) };
}

/** Votes by party over all contests. */
export function partyVotes(ds: Districts[]): { dem: number; rep: number; total: number } {
  const v = { dem: 0, rep: 0, total: 0 };
  for (const [, p, x] of ds.flatMap((y) => Object.values(y).flat()).flatMap((k) => k.c)) { v.total += x; if (p === "D") v.dem += x; else if (p === "R") v.rep += x; }
  return v;
}

/** A district's share over its Democrat-Republican races; NaN without one. */
export function districtShare(ks: Contest[] | undefined): number {
  const s = (ks ?? []).map(contestShare).filter((x) => !Number.isNaN(x));
  return s.length ? s.reduce((a, b) => a + b, 0) / s.length : NaN;
}

/** A district's two-party votes over its Democrat-Republican races, at its margin (swing maps); zeros without one. */
export function districtVotes(ks: Contest[] | undefined): [number, number] {
  const s = districtShare(ks);
  if (Number.isNaN(s)) return [0, 0];
  const t = ks!.filter((k) => !Number.isNaN(contestShare(k))).flatMap((k) => k.c).reduce((a, [, p, v]) => a + (p === "D" || p === "R" ? v : 0), 0);
  return [s * t, (1 - s) * t];
}
/** A county's Democratic and Republican votes; null for any other race. */
export function countyVotes(r: CountyRace, v: ArrayLike<number> | undefined): [number, number] | null {
  const ps = r.c[0][1] + r.c[1][1];
  return !v || (ps !== "DR" && ps !== "RD") ? null : ps === "DR" ? [v[0], v[1]] : [v[1], v[0]];
}

/** The district's map value: its share, a flat party color's code, or -1 where no seat was up. */
export function resultValue(ks: Contest[] | undefined): number {
  if (!ks?.length) return -1;
  const s = districtShare(ks);
  if (!Number.isNaN(s)) return s;
  const ran = new Set(ks.flatMap((k) => k.c.filter((x) => !isWriteIn(x[0])).map((x) => x[1])));
  if (ran.size === 1 && ran.has("D")) return RESULT_FLAT.onlyD;
  if (ran.size === 1 && ran.has("R")) return RESULT_FLAT.onlyR;
  const p = winners(ks)[0] ?? ks[0].c[0]?.[1];
  return p === "D" ? RESULT_FLAT.D : p === "R" ? RESULT_FLAT.R : RESULT_FLAT.I;
}

/** The winners' parties. */
export const winners = (ks: Contest[]): string[] => ks.flatMap((k) => k.w.map((i) => k.c[i][1]));

export interface Tally { dem: number; rep: number; other: number; undecided: number }
export function tally(ds: Districts): Tally {
  const t: Tally = { dem: 0, rep: 0, other: 0, undecided: 0 };
  for (const k of Object.values(ds).flat()) {
    for (const i of k.w) { const p = k.c[i][1]; if (p === "D") t.dem++; else if (p === "R") t.rep++; else t.other++; }
    if (!k.w.length) t.undecided += k.s;
  }
  return t;
}

const SHOWN_SHARE = 0.05; // (user, 2026-12-29: besides the two leading candidates and the winners, only those over 5%)
/** Hover rows: the candidates with votes and share, the winners in bold. */
export function contestRows(ks: Contest[] | undefined, esc: (s: string) => string): string {
  if (!ks?.length) return `<div class="muted tt-note">Not up in 2026</div>`;
  const pct = (x: number) => `${(100 * x).toFixed(1)}%`;
  return ks.map((k) => {
    const total = k.c.reduce((a, x) => a + x[2], 0);
    return (k.t || ks.length > 1 ? `<div class="muted tt-seat">${esc(k.t ?? "Full term")}</div>` : "") + `<div class="tt-votes">` + k.c.map(([n, p, v], i) => {
      const cls = k.w.includes(i) ? ' class="lead"' : "", w = isWriteIn(n);
      if (!cls && (i > 1 || w) && !(v > SHOWN_SHARE * total)) return "";
      return `<span class="dot" style="background:${w ? "#9a9a9a" : partyColor(p)}"></span><span${cls}>${esc(n)}${w || p === "O" ? "" : ` (${esc(p)})`}</span>` +
        (total > 0 ? `<span${cls}>${v.toLocaleString("en-US")}</span><span${cls}>${pct(v / total)}</span>` : `<span${cls}>Unopposed</span><span></span>`);
    }).join("") + `</div>`;
  }).join("");
}

/** A district without a margin, in short: its winners' parties ("D", "D · R"), with the winner's share of the votes for one seat. */
export function flatText(ks: Contest[]): string {
  const w = winners(ks);
  if (!w.length) return "undecided";
  const one = ks.length === 1 && ks[0].s === 1 ? ks[0] : null;
  const total = one ? one.c.reduce((a, x) => a + x[2], 0) : 0;
  return w.map((p) => `<span style="color:${partyColor(p)};font-weight:600">${p === "O" ? "I" : p}</span>`).join(" · ") +
    (one && total > 0 ? ` <span class="muted">${((100 * one.c[one.w[0]][2]) / total).toFixed(1)}%</span>` : "");
}
