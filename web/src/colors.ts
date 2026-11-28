// Diverging red–gray–blue scale for two-party Dem share.
// Blue arm: reference sequential blue ramp (steps 100/250/400/550/700).
// Red arm: hand-matched to the blue arm's OKLab lightness at each step (within 0.02).
// Midpoint: neutral gray. Symmetric around 50%.

export const STOPS: [number, string][] = [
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

export const NO_DATA = "#c8c8c8";

/** MapLibre expression coloring by a numeric feature-state (negative = no data). */
export function shareColorExpression(stateKey: string): unknown {
  const v = ["coalesce", ["feature-state", stateKey], -1];
  return [
    "case",
    ["<", v, 0],
    NO_DATA,
    ["interpolate", ["linear"], v, ...STOPS.flatMap(([s, c]) => [s, c])],
  ];
}

export const LEGEND_MIN = 0.2;
export const LEGEND_MAX = 0.8;

export function legendGradientCss(): string {
  const parts = STOPS.map(([s, c]) => `${c} ${(((s - LEGEND_MIN) / (LEGEND_MAX - LEGEND_MIN)) * 100).toFixed(1)}%`);
  return `linear-gradient(to right, ${parts.join(", ")})`;
}

export const DEM = "#1b64be";
export const REP = "#b8302d";
