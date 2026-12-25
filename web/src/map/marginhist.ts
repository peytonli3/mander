// Seats by winning margin: a diverging histogram of the shown map's districts (after the swing), 5-point bins from
// 0-5 to 35-40 on each side plus 40+, Republican bins on the left, Democratic on the right.
import { shareColor } from "../shared/colors";

const EDGES = [0, 5, 10, 15, 20, 25, 30, 35, 40]; // margin points (D share - R share, x100)

/** shares: each district's two-party Democratic share after the swing (NaN: no votes, skipped). */
export function marginHistogram(shares: number[]): string {
  const rep = new Array(EDGES.length).fill(0), dem = new Array(EDGES.length).fill(0);
  let n = 0;
  for (const s of shares) {
    if (!(s >= 0)) continue;
    n++;
    const m = (2 * s - 1) * 100;
    const k = Math.min(EDGES.length - 1, Math.floor(Math.abs(m) / 5));
    (m > 0 ? dem : rep)[k]++;
  }
  if (!n) return "";
  const max = Math.max(...rep, ...dem, 1);
  const label = (k: number) => (k === EDGES.length - 1 ? "40+" : `${EDGES[k]}–${EDGES[k] + 5}`);
  const bar = (party: "D" | "R", k: number, c: number) => {
    const mid = (k === EDGES.length - 1 ? 42.5 : EDGES[k] + 2.5) / 100;
    const color = shareColor(party === "D" ? 0.5 + mid / 2 : 0.5 - mid / 2);
    const tip = `${party} +${label(k)}: ${c} seat${c === 1 ? "" : "s"}`;
    return `<div class="mh-col" title="${tip}" aria-label="${tip}">` +
      (c ? `<div class="mh-bar" style="height:${(100 * c) / max}%;background:${color}"></div>` : "") + `</div>`;
  };
  const cols = [...rep.map((c, k) => bar("R", k, c)).reverse(), `<div class="mh-mid"></div>`, ...dem.map((c, k) => bar("D", k, c))];
  return `<div class="mh">
    <div class="mh-h">Seats by winning margin</div>
    <div class="mh-plot" role="img" aria-label="Seats by winning margin: ${
      [...rep.map((c, k) => `R +${label(k)}: ${c}`).reverse(), ...dem.map((c, k) => `D +${label(k)}: ${c}`)].join(", ")}">${cols.join("")}</div>
    <div class="mh-axis"><span>R +40</span><span>0</span><span>D +40</span></div>
  </div>`;
}
