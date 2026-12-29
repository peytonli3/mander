// Diverging red–gray–blue scale for two-party Dem share.
// Blue arm: reference sequential blue ramp (steps 100/250/400/550/700).
// Red arm: hand-matched to the blue arm's OKLab lightness at each step (within 0.02).
// Midpoint: neutral gray. Symmetric around 50%.

const DEM_STOPS: [number, string][] = [
  [0.2, "#7c1616"],
  [0.32, "#b8302d"],
  [0.4, "#e65a52"],
  [0.46, "#f6a097"],
  [0.49, "#fdd3cf"],
  [0.5, "#efefef"],
  [0.51, "#cce3fd"],
  [0.54, "#84b9f3"],
  [0.6, "#338ced"],
  [0.68, "#1b64be"],
  [0.8, "#0e3d7e"],
];

// An independent in the Democrat's place (user, 2026-12-18: Nebraska's and South Dakota's 2026 Senate races, an
// independent against a Republican): the blue arm becomes a yellow one at the same lightness steps.
const IND_STOPS: [number, string][] = [
  ...DEM_STOPS.filter(([s]) => s <= 0.5),
  [0.51, "#fbeeb8"],
  [0.54, "#f4d66c"],
  [0.6, "#e0b52a"],
  [0.68, "#b38a12"],
  [0.8, "#73570a"],
];

export let STOPS = DEM_STOPS;
/** The non-Republican side of the race shown: its letter, word and color (Democratic unless an independent). */
export let DEM_LETTER = "D", DEM_WORD = "Democratic";

export const IND_GOLD = "#b38a12"; // (an independent in the Democrat's place)
export const DEM_BLUE = "#1b64be"; // (Democratic blue, also while DEM is an independent's gold)
export function setOpponent(independent: boolean) {
  STOPS = independent ? IND_STOPS : DEM_STOPS;
  DEM = independent ? IND_GOLD : DEM_BLUE;
  DEM_LETTER = independent ? "I" : "D";
  DEM_WORD = independent ? "Independent" : "Democratic";
}

export const NO_DATA = "#c8c8c8";

/** MapLibre expression coloring by a numeric feature-state (negative = no data). */
export function shareColorExpression(stateKey: string, stops: [number, string][] = STOPS): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return [
    "case",
    ["<", v, 0],
    NO_DATA,
    // (a third candidate's place, see thirdValue: Democratic blue beside an independent's yellow)
    ...(stops === IND_STOPS ? [[">=", v, 2], ["interpolate", ["linear"], ["-", v, 2], ...DEM_STOPS.flatMap(([s, c]) => [s, c])]] : []),
    ["interpolate", ["linear"], v, ...stops.flatMap(([s, c]) => [s, c])],
  ];
}

/** The map value of a place where the third candidate came first (user, 2026-12-25): 2 + its share of the votes of the top two;
 *  else the two main candidates' share v itself. tp: the two main candidates' votes. */
export function thirdValue(v: number, tp: number, third: number): number {
  const top = tp > 0 ? Math.max(v, 1 - v) * tp : 0;
  return third > top ? 2 + third / (third + top) : v;
}

/** Always Democratic blue against Republican red (the other states' presidential vote while a state shows a race with an
 *  independent; user, 2026-12-23). */
export const presShareColorExpression = (stateKey: string): unknown => shareColorExpression(stateKey, DEM_STOPS);

/** 2026 results by district: the margin's color, or a party's flat color for a race without a Democrat against a
 *  Republican: the scale's deepest shade where only that party ran (user, 2026-12-29). */
export const RESULT_FLAT = { D: 10, R: 11, I: 12, onlyD: 13, onlyR: 14 };
export function resultColorExpression(stateKey: string): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return ["case", ["<", v, 0], NO_DATA, [">=", v, 14], DEM_STOPS[0][1], [">=", v, 13], DEM_STOPS[DEM_STOPS.length - 1][1], [">=", v, 12], IND_GOLD, [">=", v, 11], REP, [">=", v, 10], DEM_BLUE,
    ["interpolate", ["linear"], v, ...DEM_STOPS.flatMap(([s, c]) => [s, c])]];
}

/** Gerrymander grades by state (statescores.ts scoreValue): the favored party's color; no party: white for an A+, then light grays for
 *  A, A− and B+ or lower; one-seat states: a darker gray (user, 2026-12-29). */
export function gradeColorExpression(stateKey: string): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return ["case", ["<", v, 0], "#a8a8a8", [">=", v, 10], ["step", v, "#f7f7f7", 14, "#e6e6e6", 17, "#dcdcdc", 20, "#d0d0d0"],
    ["interpolate", ["linear"], v, ...DEM_STOPS.flatMap(([s, c]) => [s, c])]];
}

export const LEGEND_MIN = 0.2;
export const LEGEND_MAX = 0.8;

export function legendGradientCss(): string {
  const parts = STOPS.map(([s, c]) => `${c} ${(((s - LEGEND_MIN) / (LEGEND_MAX - LEGEND_MIN)) * 100).toFixed(1)}%`);
  return `linear-gradient(to right, ${parts.join(", ")})`;
}

export let DEM = "#1b64be";
export const REP = "#b8302d";
export const TIED = "#6f6f6f"; // an exactly tied district's label and bar

/** The map's color for a two-party Democratic share (the same diverging scale, linearly interpolated). */
export const shareColor = (v: number): string => (v >= 2 ? colorAt(v - 2, DEM_STOPS) : colorAt(v, STOPS));

function colorAt(v: number, stops: [number, string][]): string {
  if (!(v >= 0)) return NO_DATA;
  const s = Math.min(stops[stops.length - 1][0], Math.max(stops[0][0], v));
  for (let i = 1; i < stops.length; i++) {
    const [s1, c1] = stops[i];
    if (s <= s1) {
      const [s0, c0] = stops[i - 1];
      const t = (s - s0) / (s1 - s0 || 1);
      const h = (c: string, k: number) => parseInt(c.slice(1 + 2 * k, 3 + 2 * k), 16);
      const mix = [0, 1, 2].map((k) => Math.round(h(c0, k) + t * (h(c1, k) - h(c0, k))).toString(16).padStart(2, "0"));
      return `#${mix.join("")}`;
    }
  }
  return stops[stops.length - 1][1];
}

/** Swing maps (user, 2026-12-12): the shift in two-party margin from 2020 to 2024, in points; the scale's full red
 *  and blue at ±30 points (user, 2026-12-22; was 15), gray at no shift. Stored as a feature-state in 0..1 (0.5 = no shift;
 *  negative = no data). */
export const SWING_MAX = 30; // (user, 2026-12-22: was 15, saturated easily)
export const SWING_STOPS: [number, string][] = [
  [0, "#7c1616"], [0.1, "#b8302d"], [0.2, "#e65a52"], [0.3, "#f6a097"], [0.4, "#fdd3cf"],
  [0.5, "#efefef"],
  [0.6, "#cce3fd"], [0.7, "#84b9f3"], [0.8, "#338ced"], [0.9, "#1b64be"], [1, "#0e3d7e"],
];

/** The same, gold toward an independent (a swing to a race with an independent; user, 2026-12-23). */
const SWING_IND_STOPS: [number, string][] = [
  ...SWING_STOPS.filter(([s]) => s <= 0.5),
  [0.6, "#fbeeb8"], [0.7, "#f4d66c"], [0.8, "#e0b52a"], [0.9, "#b38a12"], [1, "#73570a"],
];

export function swingColorExpression(stateKey: string, independent = false): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return ["case", ["<", v, 0], NO_DATA, ["interpolate", ["linear"], v, ...(independent ? SWING_IND_STOPS : SWING_STOPS).flatMap(([s, c]) => [s, c])]];
}

/** The change in two-party margin (Democratic minus Republican, points) from the older votes to the newer; NaN
 *  without votes in either. */
export function marginShift(dOld: number, rOld: number, dNew: number, rNew: number): number {
  if (!(dOld + rOld > 0) || !(dNew + rNew > 0)) return NaN;
  return ((dNew - rNew) / (dNew + rNew) - (dOld - rOld) / (dOld + rOld)) * 100;
}

/** A margin shift as the swing maps' feature-state value (-1: no data). */
export function encodeShift(dm: number): number {
  return Number.isNaN(dm) ? -1 : Math.min(1, Math.max(0, 0.5 + dm / (2 * SWING_MAX)));
}
