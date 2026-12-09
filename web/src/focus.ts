// A clicked district in a state's View mode, in the style of the New York Times' results maps: the district on a white
// background with its county lines, a circle per county (the part of the county inside the district) sized by the
// votes the winner won it by and colored by the winner; everything else washed out.
import type { Map as MLMap } from "maplibre-gl";
import { dataUrl, getJSON } from "./data";
import { DEM, REP } from "./colors";

const R_MAX = 30; // px: the state's biggest net-vote circle (any district of the shown map), at the zoom opened
const centroids = new Map<string, Promise<([number, number] | null)[] | null>>();

export interface FocusPrecincts {
  dem: ArrayLike<number>;
  rep: ArrayLike<number>;
  total: ArrayLike<number>;
  county: ArrayLike<string>;
  area: ArrayLike<number>;
  county_names?: Record<string, string>;
}

export interface CountyPart { name: string; dem: number; rep: number; total: number; county: string }

interface Edges { a: ArrayLike<number>; b: ArrayLike<number>; id: ArrayLike<number> }

export class DistrictFocus {
  private map: MLMap;
  private src: string;
  private lit: number[] = []; // edge feature ids with a focus state
  private hl: number[] = []; // edge ids of the hovered county part's outline
  private assign: ArrayLike<number> | null = null;
  private p: FocusPrecincts | null = null;
  private edges: Edges | null = null;
  district = 0;
  parts: CountyPart[] = []; // circle feature id -> its county part
  constructor(map: MLMap, src: string) { this.map = map; this.src = src; }

  /** Show district d. edges: the drawn borders (precinct a, precinct b, tile feature id). */
  async show(state: string, assign: ArrayLike<number>, d: number, p: FocusPrecincts, edges: Edges) {
    if (!centroids.has(state)) centroids.set(state, getJSON<([number, number] | null)[]>(dataUrl(state, "centroids.json")).catch(() => null));
    const pts = await centroids.get(state)!;
    if (!pts || pts.length !== assign.length) return false;
    this.hide();
    this.district = d;
    this.assign = assign; this.p = p; this.edges = edges;
    const n = assign.length;
    // every district's county parts: votes (for one circle scale across the whole state's map)
    const key = (i: number) => `${assign[i]}|${p.county[i]}`;
    const votes = new Map<string, { dem: number; rep: number; total: number }>();
    for (let i = 0; i < n; i++) {
      const v = votes.get(key(i)) ?? { dem: 0, rep: 0, total: 0 };
      v.dem += p.dem[i]; v.rep += p.rep[i]; v.total += p.total[i];
      votes.set(key(i), v);
    }
    let maxS = 1;
    for (const v of votes.values()) maxS = Math.max(maxS, Math.sqrt(Math.abs(v.dem - v.rep)));
    // this district's parts: the circle at the area-weighted center of the part's largest connected piece
    const nb = new Map<number, number[]>();
    for (let k = 0; k < edges.a.length; k++) {
      const a = edges.a[k], b = edges.b[k];
      if (assign[a] === d && assign[b] === d && p.county[a] === p.county[b]) {
        (nb.get(a) ?? nb.set(a, []).get(a)!).push(b);
        (nb.get(b) ?? nb.set(b, []).get(b)!).push(a);
      }
    }
    const seen = new Uint8Array(n);
    const best = new Map<string, { area: number; x: number; y: number }>();
    for (let i = 0; i < n; i++) {
      if (assign[i] !== d || seen[i]) continue;
      let area = 0, x = 0, y = 0;
      const stack = [i], members: number[] = [];
      seen[i] = 1;
      while (stack.length) {
        const j = stack.pop()!;
        members.push(j);
        const w = Math.max(p.area[j] ?? 0, 1);
        if (pts[j]) { area += w; x += pts[j]![0] * w; y += pts[j]![1] * w; }
        for (const k of nb.get(j) ?? []) if (!seen[k]) { seen[k] = 1; stack.push(k); }
      }
      if (area <= 0) continue;
      // the center can fall outside an oddly shaped piece: the circle goes on the piece's own precinct nearest to it
      // (a point inside that precinct), so it always sits over the part of the county in the district
      const cx = x / area, cy = y / area;
      let bx = cx, by = cy, bd = Infinity;
      for (const j of members) {
        if (!pts[j]) continue;
        const dd = (pts[j]![0] - cx) ** 2 + (pts[j]![1] - cy) ** 2;
        if (dd < bd) { bd = dd; bx = pts[j]![0]; by = pts[j]![1]; }
      }
      const c = p.county[i];
      const cur = best.get(c);
      if (!cur || area > cur.area) best.set(c, { area, x: bx, y: by });
    }
    this.parts = [];
    const feats = [];
    for (const [c, pos] of best) {
      const v = votes.get(`${d}|${c}`)!;
      const net = v.dem - v.rep;
      this.parts.push({ name: p.county_names?.[c] ?? c, dem: v.dem, rep: v.rep, total: v.total, county: c });
      feats.push({ type: "Feature", id: this.parts.length - 1, geometry: { type: "Point", coordinates: [pos.x, pos.y] },
        properties: { s: Math.sqrt(Math.abs(net)), d: net >= 0 ? 1 : 0 } });
    }
    feats.sort((a, b) => b.properties.s - a.properties.s); // (small circles drawn on top of big ones)
    const z0 = this.map.getZoom();
    this.map.addSource("focus-circles", { type: "geojson", data: { type: "FeatureCollection", features: feats } as never });
    // the wash: the district white, everything else translucent white over its colors
    this.map.addLayer({ id: "focus-dim", type: "fill", source: this.src, "source-layer": "precincts",
      paint: { "fill-color": "#ffffff", "fill-opacity": ["case", ["boolean", ["feature-state", "fin"], false], 1, 0.75] as never } });
    const edgeLine = (id: string, state: string, color: string, width: unknown) => this.map.addLayer({
      id, type: "line", source: this.src, "source-layer": "edges", layout: { "line-join": "round", "line-cap": "round" },
      paint: { "line-color": color, "line-width": width as never,
        "line-opacity": ["case", ["boolean", ["feature-state", state], false], 1, 0] as never } });
    // county lines a little bolder than precinct lines; the district border as bold as the usual district lines; the
    // hovered county part's outline bolder still
    edgeLine("focus-clines", "fcl", "#8c8c8c", 0.9);
    edgeLine("focus-dline", "fdl", "#1f1f1f", ["interpolate", ["linear"], ["zoom"], 5, 0.9, 10, 2]);
    edgeLine("focus-hline", "fhl", "#333333", ["interpolate", ["linear"], ["zoom"], 5, 1.6, 10, 3]);
    this.map.addLayer({ id: "focus-circles", type: "circle", source: "focus-circles",
      paint: {
        "circle-color": ["case", ["==", ["get", "d"], 1], DEM, REP] as never,
        "circle-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.6, 0.35] as never,
        "circle-stroke-color": ["case", ["==", ["get", "d"], 1], DEM, REP] as never,
        "circle-stroke-width": 1,
        "circle-stroke-opacity": 0.85,
        // (zoom may only drive a top-level interpolate: base 2 between two stops is exactly 2^(zoom - z0))
        "circle-radius": ["interpolate", ["exponential", 2], ["zoom"],
          z0 - 8, ["*", ["/", ["get", "s"], maxS], R_MAX / 256],
          z0 + 8, ["*", ["/", ["get", "s"], maxS], R_MAX * 256]] as never,
      } });
    for (let i = 0; i < n; i++) {
      this.map.setFeatureState({ source: this.src, sourceLayer: "precincts", id: i }, { fin: assign[i] === d });
    }
    for (let k = 0; k < edges.a.length; k++) {
      const a = edges.a[k], b = edges.b[k];
      const inA = assign[a] === d, inB = assign[b] === d;
      if (inA && inB && p.county[a] !== p.county[b]) {
        this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id: edges.id[k] }, { fcl: true });
        this.lit.push(edges.id[k]);
      } else if (inA !== inB) {
        this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id: edges.id[k] }, { fdl: true });
        this.lit.push(edges.id[k]);
      }
    }
    return true;
  }

  /** The county part (circle feature id) precinct i belongs to, if it is in the shown district; else null. */
  partOf(i: number): number | null {
    if (!this.assign || !this.p || this.assign[i] !== this.district) return null;
    const k = this.parts.findIndex((c) => c.county === this.p!.county[i]);
    return k >= 0 ? k : null;
  }

  /** Outline one county part (circle feature id); null clears. */
  hover(part: number | null) {
    for (const id of this.hl) this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id }, { fhl: false });
    this.hl = [];
    const c = part === null ? null : this.parts[part]?.county;
    if (c == null || !this.assign || !this.p || !this.edges) return;
    const d = this.district, as = this.assign, cty = this.p.county, e = this.edges;
    for (let k = 0; k < e.a.length; k++) {
      const inA = as[e.a[k]] === d && cty[e.a[k]] === c, inB = as[e.b[k]] === d && cty[e.b[k]] === c;
      if (inA !== inB) {
        this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id: e.id[k] }, { fhl: true });
        this.hl.push(e.id[k]);
      }
    }
  }

  hide() {
    if (this.map.getSource(this.src)) {
      for (const id of [...this.lit, ...this.hl]) this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id }, { fcl: false, fdl: false, fhl: false });
    }
    this.lit = []; this.hl = [];
    this.district = 0;
    this.parts = [];
    this.assign = null; this.p = null; this.edges = null;
    for (const id of ["focus-circles", "focus-hline", "focus-dline", "focus-clines", "focus-dim"]) if (this.map.getLayer(id)) this.map.removeLayer(id);
    if (this.map.getSource("focus-circles")) this.map.removeSource("focus-circles");
  }
}
