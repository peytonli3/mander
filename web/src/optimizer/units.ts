// The precinct graph as the optimizer reads it.
import type { StateData } from "../shared/data";
import type { PlanContext } from "../shared/metrics";

export interface GraphArrays { elen: Float64Array; usable: Uint8Array; land: Uint8Array }

/** Per adjacency entry: the shared border's length; whether a district may rely on the connection (the pipeline's water
 *  rules, 2026-12-05: not through a precinct's separate land piece, nor a link over other precincts); whether it is a
 *  shared boundary not through water (border moves stay on these, so they never add a detached piece). */
export function graphArrays(data: StateData, ctx: PlanContext, adj: { start: Int32Array; nbr: Int32Array }): GraphArrays {
  const n = data.precincts.n, m = adj.nbr.length;
  const kOf = new Map<number, number>();
  data.graph.forEach(([a, b], k) => { kOf.set(a * n + b, k); kOf.set(b * n + a, k); });
  const elen = new Float64Array(m), usable = new Uint8Array(m), land = new Uint8Array(m);
  for (let u = 0; u < n; u++) for (let k = adj.start[u]; k < adj.start[u + 1]; k++) {
    const g = kOf.get(u * n + adj.nbr[k]);
    if (g === undefined) continue;
    elen[k] = data.graph[g][2];
    const l = data.links[String(g)];
    usable[k] = data.noRely.has(g) || (l && l.over.length) ? 0 : 1;
    land[k] = ctx.land[g] && usable[k] ? 1 : 0;
  }
  return { elen, usable, land };
}
