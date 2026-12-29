// A clicked district in a state's View mode, in the style of the New York Times' results maps: the district on a white
// background with its county lines, a circle per county (the part of the county inside the district) sized by the
// votes the winner won it by and colored by the winner; everything else washed out.
import type { Map as MLMap } from "maplibre-gl";
import { dataUrl, getJSON } from "../shared/data";
import { DEM, REP } from "../shared/colors";

const R_MAX = 30; // px: the state's biggest net-vote circle (any district of the shown map), at the zoom opened
const centroids = new Map<string, Promise<([number, number] | null)[] | null>>();

export interface FocusPrecincts {
  dem: ArrayLike<number>;
  rep: ArrayLike<number>;
  total: ArrayLike<number>;
  county: ArrayLike<string>;
  area: ArrayLike<number>;
  county_names?: Record<string, string>;
  /** The votes the circle sizes are measured against, when a uniform swing moved dem and rep. */
  scale?: { dem: ArrayLike<number>; rep: ArrayLike<number> };
}

/** Every precinct of the state as a circle (user, 2026-12-25: the precinct view), as the county circles: its area the votes the
 *  winner won it by, its color the winner's. The circles together cover DOT_COVER of the state's area at the zoom where the state fills DOT_FIT_PX2 square
 *  pixels; zooming in, they grow by half as many steps as the map, so crowded city precincts come apart. */
const DOT_COVER = 0.3, DOT_FIT_PX2 = 350_000;

export interface CountyPart { name: string; dem: number; rep: number; total: number; county: string; ids: number[] }

/** What the circles show (user, 2026-12-22: the view shown, not always the votes): net votes; the swing, as arrows
 *  (New York Times style: leaning right and red toward Republicans, left and blue toward Democrats, length the shift
 *  in margin); or a population view, circles sized by a weight (adults) in a color from the part's precincts. */
export type FocusSpec =
  | { kind: "votes" }
  /** a race's own votes by county, of(district, county): the two candidates' and all others', and the two's colors */
  | { kind: "results"; of: (d: number, county: string) => ArrayLike<number> | undefined; colors: [string, string] }
  | { kind: "swing"; from: { dem: ArrayLike<number>; rep: ArrayLike<number> } }
  | { kind: "size"; weight: ArrayLike<number>; color: (ids: number[]) => string };

const ARROW_ANGLE = Math.PI / 4; // (45 degrees up from flat)
// (user, 2026-12-22) one scale everywhere, every state and pair of elections, on screen at any zoom: ARROW_PX_PER_PT px
// per point of shift. From ARROW_FULL_PX up the arrow has its full shaft width and head and only the shaft grows; a
// shorter arrow is the full one scaled down whole.
const ARROW_PX_PER_PT = 4, ARROW_FULL_PX = 20, ARROW_SHAFT_PX = 2, ARROW_HEAD_PX = 9, ARROW_HEAD_W = 1.15;
/** The arrowhead image: a triangle pointing up (SDF, colored per arrow), drawn at twice its size. */
function arrowHead(): ImageData {
  const h = ARROW_HEAD_PX * 2, w = Math.round(h * ARROW_HEAD_W), cv = document.createElement("canvas");
  cv.width = w; cv.height = h;
  const g = cv.getContext("2d")!;
  g.fillStyle = "#000";
  g.beginPath(); g.moveTo(w / 2, 0); g.lineTo(w, h); g.lineTo(0, h); g.closePath(); g.fill();
  return g.getImageData(0, 0, w, h);
}
/** Web Mercator, as 0..1 of the world (y down) and back. */
const mx = (lon: number) => (lon + 180) / 360;
const my = (lat: number) => (1 - Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) / Math.PI) / 2;
const lonOf = (x: number) => x * 360 - 180;
const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;

interface Edges { a: ArrayLike<number>; b: ArrayLike<number>; id: ArrayLike<number> }

export class DistrictFocus {
  private map: MLMap;
  private src: string;
  private hl: number[] = []; // edge ids of the hovered county part's outline
  private inIds: number[] = []; // the shown district's precincts (feature state "fin")
  private clIds: number[] = []; // its county lines ("fcl") and its border ("fdl")
  private dlIds: number[] = [];
  private assign: ArrayLike<number> | null = null;
  private p: FocusPrecincts | null = null;
  private edges: Edges | null = null;
  district = 0;
  precincts = false; // showing every precinct (showPrecincts)
  parts: CountyPart[] = []; // circle feature id -> its county part
  private arrowSpec: { id: number; x: number; y: number; pts: number }[] = []; // swing arrows: base and shift (points)
  private colors: [string, string] | null = null; // of a race shown by its own votes
  private spots: { id: number; at: [number, number] }[] = []; // where the circles sit (update)
  constructor(map: MLMap, src: string) { this.map = map; this.src = src; }

  /** The wash and line layers, added once per state (after its own layers; call uninstall before removing the
   *  source). (2026-12-22, speed) Adding or removing a layer of the precinct source, or changing a data-driven paint
   *  value, makes the map reload all its tiles and apply every precinct's state again (about half a second in Texas):
   *  the layers stay, their expressions never change; a click marks only the district's precincts and lines, and the
   *  wash turns on with a plain opacity value. */
  install() {
    if (this.map.getLayer("focus-dim") || !this.map.getSource(this.src)) return;
    const st = (k: string) => ["boolean", ["feature-state", k], false];
    // the wash: everything translucent white, the district fully white
    this.map.addLayer({ id: "focus-dim", type: "fill", source: this.src, "source-layer": "precincts",
      paint: { "fill-color": "#ffffff", "fill-opacity": 0, "fill-opacity-transition": { duration: 30, delay: 0 } } });
    this.map.addLayer({ id: "focus-in", type: "fill", source: this.src, "source-layer": "precincts",
      paint: { "fill-color": ["case", st("fin"), "#ffffff", "rgba(255,255,255,0)"] as never, "fill-opacity": 0, "fill-opacity-transition": { duration: 30, delay: 0 } } });
    const edgeLine = (id: string, state: string, color: string, width: unknown) => this.map.addLayer({
      id, type: "line", source: this.src, "source-layer": "edges", layout: { "line-join": "round", "line-cap": "round" },
      paint: { "line-color": color, "line-width": width as never, "line-opacity": ["case", st(state), 1, 0] as never } });
    // every precinct line, light and thin (the precinct circles; user, 2026-12-25): on with a plain opacity value
    this.map.addLayer({ id: "focus-plines", type: "line", source: this.src, "source-layer": "edges", layout: { "line-join": "round", "line-cap": "round" },
      paint: { "line-color": "#d2d2d2", "line-width": 0.5, "line-opacity": 0, "line-opacity-transition": { duration: 30, delay: 0 } } });
    // county lines a little bolder than precinct lines; the district border as bold as the usual district lines; the
    // hovered county part's outline bolder still
    edgeLine("focus-clines", "fcl", "#8c8c8c", 0.9);
    edgeLine("focus-dline", "fdl", "#1f1f1f", ["interpolate", ["linear"], ["zoom"], 5, 0.9, 10, 2]);
    edgeLine("focus-hline", "fhl", "#333333", ["interpolate", ["linear"], ["zoom"], 5, 1.6, 10, 3]);
  }

  uninstall() {
    this.hide();
    for (const id of ["focus-hline", "focus-dline", "focus-clines", "focus-plines", "focus-in", "focus-dim"]) if (this.map.getLayer(id)) this.map.removeLayer(id);
  }

  /** Show district d. edges: the drawn borders (precinct a, precinct b, tile feature id). */
  async show(state: string, assign: ArrayLike<number>, d: number, p: FocusPrecincts, edges: Edges, spec: FocusSpec = { kind: "votes" }) {
    if (!centroids.has(state)) centroids.set(state, getJSON<([number, number] | null)[]>(dataUrl(state, "centroids.json")).catch(() => null));
    const pts = await centroids.get(state)!;
    if (!pts || pts.length !== assign.length) return false;
    this.hide();
    this.district = d;
    this.colors = spec.kind === "results" ? spec.colors : null;
    this.assign = assign; this.p = p; this.edges = edges;
    const n = assign.length;
    // every district's county parts: votes (for one circle scale across the whole state's map)
    const key = (i: number) => `${assign[i]}|${p.county[i]}`;
    const votes = new Map<string, { dem: number; rep: number; total: number; fd: number; fr: number; w: number; net0: number }>();
    const ids = new Map<string, number[]>(); // (this district's parts: their precincts)
    for (let i = 0; i < n; i++) {
      const k = key(i);
      const v = votes.get(k) ?? { dem: 0, rep: 0, total: 0, fd: 0, fr: 0, w: 0, net0: 0 };
      v.dem += p.dem[i]; v.rep += p.rep[i]; v.total += p.total[i];
      if (p.scale) v.net0 += p.scale.dem[i] - p.scale.rep[i];
      if (spec.kind === "swing") { v.fd += spec.from.dem[i]; v.fr += spec.from.rep[i]; }
      if (spec.kind === "size") v.w += spec.weight[i] || 0;
      votes.set(k, v);
      if (assign[i] === d) (ids.get(k) ?? ids.set(k, []).get(k)!).push(i);
    }
    if (spec.kind === "results") {
      for (const [k, v] of votes) {
        const [x, c] = k.split("|"), g = spec.of(Number(x), c);
        v.dem = g?.[0] ?? 0; v.rep = g?.[1] ?? 0; v.total = v.dem + v.rep + (g?.[2] ?? 0);
      }
    }
    const shiftOf = (v: { dem: number; rep: number; fd: number; fr: number }) =>
      v.dem + v.rep > 0 && v.fd + v.fr > 0 ? (v.dem - v.rep) / (v.dem + v.rep) - (v.fd - v.fr) / (v.fd + v.fr) : NaN;
    const sizeOf = (v: { dem: number; rep: number; w: number }) => Math.sqrt(spec.kind === "size" ? v.w : Math.abs(v.dem - v.rep));
    let maxS = 1e-9; // (one scale for the whole state's map: circle sizes, or the largest shift)
    for (const v of votes.values()) {
      const x = spec.kind === "swing" ? Math.abs(shiftOf(v)) : p.scale ? Math.sqrt(Math.abs(v.net0)) : sizeOf(v);
      if (Number.isFinite(x)) maxS = Math.max(maxS, x);
    }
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
    const z0 = this.map.getZoom();
    this.arrowSpec = [];
    for (const [c, pos] of best) {
      const v = votes.get(`${d}|${c}`)!;
      if (spec.kind === "results" && !v.total) continue; // (no votes counted there)
      const net = v.dem - v.rep, mine = ids.get(`${d}|${c}`) ?? [];
      this.parts.push({ name: p.county_names?.[c] ?? c, dem: v.dem, rep: v.rep, total: v.total, county: c, ids: mine });
      const id = this.parts.length - 1;
      if (spec.kind === "swing") {
        // an arrow from the part's spot: length the shift (the state's largest = the largest circle's diameter)
        const sh = shiftOf(v);
        feats.push({ type: "Feature", id, geometry: { type: "Point", coordinates: [pos.x, pos.y] }, properties: { s: 0, c: "#000" } });
        if (!Number.isFinite(sh) || sh === 0) continue;
        this.arrowSpec.push({ id, x: pos.x, y: pos.y, pts: sh * 100 }); // (drawn by drawArrows, for the zoom shown)
        continue;
      }
      if (spec.kind !== "size") this.spots.push({ id, at: [pos.x, pos.y] });
      feats.push({ type: "Feature", id, geometry: { type: "Point", coordinates: [pos.x, pos.y] },
        properties: { s: sizeOf(v), c: spec.kind === "size" ? spec.color(mine) : spec.kind === "results" ? spec.colors[net >= 0 ? 0 : 1] : net >= 0 ? DEM : REP } });
    }
    feats.sort((a, b) => b.properties.s - a.properties.s); // (small circles drawn on top of big ones)
    // the district's precincts and lines get a state (only those: a click changes a few hundred, not every precinct)
    this.install();
    const fs = (layer: string, id: number, s: object) => this.map.setFeatureState({ source: this.src, sourceLayer: layer, id }, s);
    for (let i = 0; i < n; i++) if (assign[i] === d) { this.inIds.push(i); fs("precincts", i, { fin: true }); }
    for (let k = 0; k < edges.a.length; k++) {
      const a = edges.a[k], b = edges.b[k];
      const inA = assign[a] === d, inB = assign[b] === d;
      if (inA && inB && p.county[a] !== p.county[b]) { this.clIds.push(edges.id[k]); fs("edges", edges.id[k], { fcl: true }); }
      else if (inA !== inB) { this.dlIds.push(edges.id[k]); fs("edges", edges.id[k], { fdl: true }); }
    }
    // the wash on: plain opacity values (no reload)
    this.map.setPaintProperty("focus-dim", "fill-opacity", 0.75);
    this.map.setPaintProperty("focus-in", "fill-opacity", 1);
    this.map.addSource("focus-circles", { type: "geojson", data: { type: "FeatureCollection", features: feats } as never });
    const swing = spec.kind === "swing", pop = spec.kind === "size";
    if (swing) {
      const empty = { type: "FeatureCollection", features: [] } as never;
      this.map.addSource("focus-arrows", { type: "geojson", data: empty });
      this.map.addSource("focus-heads", { type: "geojson", data: empty });
      if (!this.map.hasImage("focus-arrowhead")) this.map.addImage("focus-arrowhead", arrowHead(), { sdf: true, pixelRatio: 2 });
      this.map.addLayer({ id: "focus-arrows", type: "line", source: "focus-arrows", layout: { "line-cap": "butt" },
        paint: { "line-color": ["get", "c"] as never, "line-width": ["case", ["boolean", ["feature-state", "hover"], false], ["+", ["get", "w"], 1], ["get", "w"]] as never } });
      this.map.addLayer({ id: "focus-heads", type: "symbol", source: "focus-heads",
        layout: { "icon-image": "focus-arrowhead", "icon-anchor": "top", "icon-rotate": ["get", "r"] as never,
          "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
          "icon-size": ["get", "s"] as never },
        paint: { "icon-color": ["get", "c"] as never } });
      this.drawArrows();
      this.map.on("zoom", this.onZoom);
    }
    this.map.addLayer({ id: "focus-circles", type: "circle", source: "focus-circles",
      paint: {
        // (swing: no circles; the points stay, invisible, so the hover finds a part)
        "circle-color": ["get", "c"] as never,
        "circle-opacity": swing ? 0 : ["case", ["boolean", ["feature-state", "hover"], false], pop ? 0.9 : 0.6, pop ? 0.75 : 0.35] as never,
        "circle-stroke-color": pop ? "#555" : ["get", "c"] as never,
        "circle-stroke-width": swing ? 0 : pop ? 0.6 : 1,
        "circle-stroke-opacity": 0.85,
        // (zoom may only drive a top-level interpolate: base 2 between two stops is exactly 2^(zoom - z0))
        "circle-radius": ["interpolate", ["exponential", 2], ["zoom"],
          z0 - 8, ["*", ["/", ["get", "s"], maxS], R_MAX / 256],
          z0 + 8, ["*", ["/", ["get", "s"], maxS], R_MAX * 256]] as never,
      } });
    return true;
  }

  /** Every precinct as a circle: margin(i) its size in votes and its color. */
  async showPrecincts(state: string, p: FocusPrecincts, edges: Edges, margin: (i: number) => { votes: number; color: string },
    scale = margin) { // scale: the margins the sizes are measured against (without the uniform swing)
    if (!centroids.has(state)) centroids.set(state, getJSON<([number, number] | null)[]>(dataUrl(state, "centroids.json")).catch(() => null));
    const pts = await centroids.get(state)!, n = p.total.length;
    if (!pts || pts.length !== n) return false;
    this.hide();
    this.district = 1; this.precincts = true;
    this.p = p; this.edges = edges;
    let area = 0, votes = 0, lat = 0, seen = 0;
    const feats = [];
    for (let i = 0; i < n; i++) {
      area += p.area[i] || 0;
      const m = margin(i);
      votes += scale === margin ? m.votes : scale(i).votes;
      if (!pts[i]) continue;
      this.spots.push({ id: i, at: pts[i]! });
      lat += pts[i]![1]; seen++;
      if (m.votes > 0) feats.push({ type: "Feature", id: i, geometry: { type: "Point", coordinates: pts[i] }, properties: { s: Math.sqrt(m.votes), c: m.color } });
    }
    feats.sort((a, b) => b.properties.s - a.properties.s); // (small circles on top)
    // the zoom where the state covers DOT_FIT_PX2, and the radius there of a precinct with one vote
    const mPerPx0 = (40_075_016 * Math.cos(((lat / Math.max(seen, 1)) * Math.PI) / 180)) / 512; // (at zoom 0)
    const zFit = Math.log2(mPerPx0 / Math.sqrt(area / DOT_FIT_PX2)), k = Math.sqrt((DOT_COVER * DOT_FIT_PX2) / Math.PI / Math.max(votes, 1));
    this.install();
    this.map.setPaintProperty("focus-dim", "fill-opacity", 1);
    this.map.setPaintProperty("focus-plines", "line-opacity", 1);
    this.map.addSource("focus-circles", { type: "geojson", data: { type: "FeatureCollection", features: feats } as never });
    const radius = (f: number) => ["interpolate", ["exponential", Math.SQRT2], ["zoom"],
      zFit - 8, ["*", ["get", "s"], (k * f) / 16], zFit + 8, ["*", ["get", "s"], k * f * 16]] as never;
    this.map.addLayer({ id: "focus-circles", type: "circle", source: "focus-circles",
      paint: { "circle-color": ["get", "c"] as never, "circle-radius": radius(1), "circle-opacity": 0.35,
        // (the rim a share of the radius: one px would hide the small circles)
        "circle-stroke-color": ["get", "c"] as never, "circle-stroke-width": radius(0.12), "circle-stroke-opacity": 0.85 } });
    return true;
  }

  /** The open circles with other votes (the uniform swing's slider), on the same scale; not the swing's arrows. */
  update(dem: ArrayLike<number>, rep: ArrayLike<number>, margin: (i: number) => { votes: number; color: string }) {
    const src = this.map.getSource("focus-circles") as unknown as { setData(d: unknown): void } | undefined;
    if (!src || !this.spots.length) return;
    const feats = [];
    for (const { id, at } of this.spots) {
      let m: { votes: number; color: string };
      if (this.precincts) m = margin(id);
      else {
        const c = this.parts[id];
        c.dem = c.rep = 0;
        for (const i of c.ids) { c.dem += dem[i]; c.rep += rep[i]; }
        m = { votes: Math.abs(c.dem - c.rep), color: (this.colors ?? [DEM, REP])[c.dem >= c.rep ? 0 : 1] };
      }
      if (m.votes > 0) feats.push({ type: "Feature", id, geometry: { type: "Point", coordinates: at }, properties: { s: Math.sqrt(m.votes), c: m.color } });
    }
    feats.sort((a, b) => b.properties.s - a.properties.s);
    src.setData({ type: "FeatureCollection", features: feats });
  }

  /** The county part (circle feature id) precinct i belongs to, if it is in the shown district; else null. */
  partOf(i: number): number | null {
    if (this.precincts) return i;
    if (!this.assign || !this.p || this.assign[i] !== this.district) return null;
    const k = this.parts.findIndex((c) => c.county === this.p!.county[i]);
    return k >= 0 ? k : null;
  }

  /** Outline one county part (circle feature id); null clears. */
  hover(part: number | null) {
    for (const id of this.hl) this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id }, { fhl: false });
    this.hl = [];
    if (this.precincts && part !== null && this.edges) {
      const e = this.edges;
      for (let k = 0; k < e.a.length; k++) if (e.a[k] === part || e.b[k] === part) {
        this.map.setFeatureState({ source: this.src, sourceLayer: "edges", id: e.id[k] }, { fhl: true });
        this.hl.push(e.id[k]);
      }
      return;
    }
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

  /** The swing arrows for the zoom shown (their size is in screen px, so they are redrawn as the map zooms). */
  private drawArrows() {
    const a = this.map.getSource("focus-arrows") as unknown as { setData(d: unknown): void } | undefined;
    const h = this.map.getSource("focus-heads") as unknown as { setData(d: unknown): void } | undefined;
    if (!a || !h) return;
    const world = 512 * 2 ** this.map.getZoom(); // (px across the world now)
    const shafts = [], heads = [];
    for (const r of this.arrowSpec) {
      const px = Math.abs(r.pts) * ARROW_PX_PER_PT, k = Math.min(1, px / ARROW_FULL_PX); // (k: the small arrows' scale)
      if (!(px > 0)) continue;
      const side = r.pts > 0 ? -1 : 1, len = px / world; // (toward Democrats: left)
      const x0 = mx(r.x), y0 = my(r.y);
      const tip = [lonOf(x0 + side * len * Math.cos(ARROW_ANGLE)), latOf(y0 - len * Math.sin(ARROW_ANGLE))];
      const c = r.pts > 0 ? DEM : REP;
      shafts.push({ type: "Feature", id: r.id, properties: { c, w: ARROW_SHAFT_PX * k }, geometry: { type: "LineString", coordinates: [[r.x, r.y], tip] } });
      heads.push({ type: "Feature", id: r.id, properties: { c, s: k, r: side * 45 }, geometry: { type: "Point", coordinates: tip } });
    }
    a.setData({ type: "FeatureCollection", features: shafts });
    h.setData({ type: "FeatureCollection", features: heads });
  }
  private onZoom = () => this.drawArrows();

  hide() {
    this.map.off("zoom", this.onZoom);
    this.arrowSpec = [];
    if (this.map.getSource(this.src)) {
      const fs = (layer: string, id: number, s: object) => this.map.setFeatureState({ source: this.src, sourceLayer: layer, id }, s);
      for (const id of this.hl) fs("edges", id, { fhl: false });
      for (const id of this.clIds) fs("edges", id, { fcl: false });
      for (const id of this.dlIds) fs("edges", id, { fdl: false });
      for (const id of this.inIds) fs("precincts", id, { fin: false });
    }
    if (this.map.getLayer("focus-dim")) {
      this.map.setPaintProperty("focus-dim", "fill-opacity", 0);
      this.map.setPaintProperty("focus-in", "fill-opacity", 0);
      this.map.setPaintProperty("focus-plines", "line-opacity", 0);
    }
    this.hl = []; this.inIds = []; this.clIds = []; this.dlIds = [];
    this.district = 0;
    this.precincts = false;
    this.parts = [];
    this.spots = [];
    this.assign = null; this.p = null; this.edges = null;
    for (const id of ["focus-circles", "focus-heads", "focus-arrows"]) {
      if (this.map.getLayer(id)) this.map.removeLayer(id);
      if (this.map.getSource(id)) this.map.removeSource(id);
    }
  }
}
