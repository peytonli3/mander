// National view: every built state's own precinct tiles, colored by the districts of one plan per state, picked by
// one universal setting (enacted, or an optimized kind with party, margin, compactness level and county mode).
import type { Map as MLMap, AddLayerObject } from "maplibre-gl";
import { dataUrl, getJSON, swingShares } from "./data";
import { shareColorExpression } from "./colors";
import { findPlans, floorLevels, forgetOptimized, loadOptimized, optAssignment } from "./optimized";
import { winProb } from "./metrics";
import type { Optimized } from "./optimized";

export interface NatSetting {
  plan: "enacted" | "optimized";
  kind: "gerrymander" | "proportional" | "competitive" | "typical" | "symmetric" | "compact";
  target: "dem" | "rep";
  margin: number;
  county: boolean;
  level: number; // compactness level index (0 = no limit)
}
export const DEFAULT_NAT: NatSetting = { plan: "enacted", kind: "gerrymander", target: "rep", margin: 0, county: false, level: 0 };

export type NatView = "house" | "precincts" | "counties";
export const COARSE_ZOOM = 6; // below it: whole districts / counties; from it: precincts
// the hovered district or county shows lighter (the basemap shows through), as states do when hovered
// (0.82: as inside a state)
const LIT_OPACITY = ["case", ["boolean", ["feature-state", "lit"], false], 0.5, 0.82] as never;

interface StateNat {
  abbr: string;
  n: number;
  dem: number[];
  rep: number[];
  county: string[];
  countyNames: Record<string, string>;
  geoid: string[];
  unit: string;
  nTile: number;
  pairs: [number, number][]; // drawn edges, then display-only borders
  ids: number[]; // tile feature id of each pair
  enacted: number[] | null;
  opt: Optimized | null;
  assign: ArrayLike<number> | null; // the shown plan
  note: string; // what was shown, if not the setting itself
  seats: number;
  cut: Uint8Array;
  coarseIndex: Record<string, string> | null; // plan key -> whole-district shapes file (coarse/<hash>.json)
  fresh?: number; // the show() call that last read its saved maps (they change as the optimizer runs)
  countyIds: Map<string, number>; // county code -> feature id in coarse/counties.json
  coarse?: boolean; // whole-district / county shapes drawn below COARSE_ZOOM
  sw?: Float64Array; // precinct shares after the swing swAt (cached)
  swAt?: number;
}

const states = new Map<string, StateNat>();
const loading = new Map<string, Promise<StateNat | null>>();

async function load(abbr: string): Promise<StateNat | null> {
  const p = await getJSON<{ n: number; dem: number[]; rep: number[]; n_tile_edges?: number; county: string[];
    county_names?: Record<string, string>; geoid: string[]; unit_label?: string }>(dataUrl(abbr, "precincts.json")).catch(() => null);
  if (!p) return null;
  const [graph, lake, enacted, opt] = await Promise.all([
    getJSON<[number, number, number][]>(dataUrl(abbr, "graph.json")),
    getJSON<{ offset: number; pairs: [number, number][] }>(dataUrl(abbr, "lake_borders.json")).catch(() => ({ offset: 0, pairs: [] })),
    getJSON<Record<string, { seats: number; district: number[] | null }>>(dataUrl(abbr, "enacted.json")).catch(() => ({} as Record<string, { seats: number; district: number[] | null }>)),
    loadOptimized(abbr, "congress").catch(() => null),
  ]);
  // (no House chamber: an at-large state, one district -- except D.C., which has no voting seat: precincts only)
  const ch = enacted.congress ?? { seats: abbr === "DC" ? 0 : 1, district: null };
  const nTile = p.n_tile_edges ?? graph.filter((e) => e[2] > 0).length;
  const pairs: [number, number][] = [];
  const ids: number[] = [];
  for (let i = 0; i < nTile; i++) { pairs.push([graph[i][0], graph[i][1]]); ids.push(i); }
  lake.pairs.forEach(([a, b], k) => { pairs.push([a, b]); ids.push(lake.offset + k); });
  return { abbr, n: p.n, dem: p.dem, rep: p.rep, county: p.county, countyNames: p.county_names ?? {}, geoid: p.geoid,
    unit: p.unit_label ?? "precinct", nTile, pairs, ids, enacted: ch.district, opt, assign: null, note: "",
    seats: ch.seats, cut: new Uint8Array(pairs.length),
    coarseIndex: await getJSON<Record<string, string>>(dataUrl(abbr, "coarse/index.json")).catch(() => null),
    countyIds: new Map() };
}

/** The plan a setting picks in one state: compactness kept first; a margin with no map falls back to the next lower
 *  margin, and a level with none at any margin to the next lower level. */
function pick(st: StateNat, s: NatSetting): { assign: ArrayLike<number> | null; note: string; key?: string } {
  if (s.plan === "enacted") return { assign: st.enacted, note: st.enacted ? "" : "no enacted plan", key: "enacted" };
  const o = st.opt;
  if (!o) return { assign: null, note: "no optimized maps yet" };
  if (s.kind !== "gerrymander") {
    const k = findPlans(o, { kind: s.kind, target: s.target, margin: 0, county: s.county, floorIndex: 0, alt: 0 } as never);
    return k.length ? { assign: optAssignment(o, k[0]), note: "", key: String(k[0]) } : { assign: null, note: "no such map" };
  }
  const levels = floorLevels(o, s.county);
  const margins = [...new Set(o.meta.plans.filter((e) => e.kind === "gerrymander").map((e) => e.margin ?? 0))].sort((a, b) => b - a);
  for (let li = Math.min(s.level, levels.length - 1); li >= 0; li--) {
    for (const m of margins.filter((x) => x <= s.margin + 1e-9)) {
      const k = o.meta.plans.findIndex((e) => e.kind === "gerrymander" && e.target === s.target && (e.margin ?? 0) === m &&
        Boolean(e.county) === s.county && Math.abs((e.pp_floor ?? 0) - levels[li]) < 1e-9 && !e.rank &&
        (m < 0 || (e.wins ?? 0) > 0));
      if (k >= 0) {
        const note = li !== Math.min(s.level, levels.length - 1) || m !== s.margin ? "nearest available" : "";
        return { assign: optAssignment(o, k), note, key: String(k) };
      }
    }
  }
  return { assign: null, note: "no map for this party" };
}

export class National {
  private map: MLMap;
  private shown = false;
  constructor(map: MLMap) { this.map = map; }

  private addLayers(abbr: string) {
    const src = `nat-${abbr}`;
    if (this.map.getSource(src)) return;
    this.map.addSource(src, { type: "vector", url: `pmtiles://${dataUrl(abbr, "precincts.pmtiles")}`,
      promoteId: { precincts: "pid", edges: "eid" } });
    const firstSymbol = this.map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    const layers: AddLayerObject[] = [
      { id: `${src}-fill`, type: "fill", source: src, "source-layer": "precincts",
        // (opaque, with antialiased edges: no white specks between precincts, no darker seams)
        paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": 0, "fill-opacity-transition": { duration: 0 } } },
      // precinct lines, faint and only when zoomed in, as inside a state
      { id: `${src}-plines`, type: "line", source: src, "source-layer": "precincts",
        paint: { "line-color": "#ffffff", "line-width": 0.5,
          "line-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.6] as never } },
      { id: `${src}-lines`, type: "line", source: src, "source-layer": "edges",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": "#111111",
          "line-width": ["case", ["boolean", ["feature-state", "hl"], false], 2.6, 0.7] as never,
          "line-opacity": 0, "line-opacity-transition": { duration: 0 } } },
      // the state's own outline (from its precinct shapes), in place of the Census state line
      { id: `${src}-outline`, type: "line", source: src, "source-layer": "outline",
        paint: { "line-color": "#1f1f1f", "line-width": 1, "line-opacity": 0, "line-opacity-transition": { duration: 0 } } },
    ];
    for (const l of layers) this.map.addLayer(l, firstSymbol);
  }

  private view: NatView = "house";
  private visible = new Set<string>(); // states drawn from their own precincts right now

  /** Show the listed states: House view with the setting's plans (one-seat states keep their statewide fill), or
   *  every precinct / county by its own vote. Loads what it needs once. */
  async show(abbrs: string[], s: NatSetting, swing: number, view: NatView, onReady: () => void,
    progress: (done: number, total: number, stage: string) => void = () => {}) {
    this.shown = true;
    this.view = view;
    const token = ++this.token;
    this.highlight(null);
    this.visible.clear();
    // each state on its own: its data, then its layers and colors, then it appears once its tiles are in; the bar
    // counts the states that have appeared
    let done = 0;
    const total = abbrs.length;
    progress(0, 100, "Loading map");
    const tick = () => progress(Math.round((100 * ++done) / total), 100, "Loading map");
    await Promise.all(abbrs.map(async (a) => {
      if (!loading.has(a)) loading.set(a, load(a).then((st) => { if (st) states.set(a, st); return st; }));
      const st = await loading.get(a)!;
      if (token !== this.token) return;
      if (st && st.fresh !== undefined && st.fresh !== token) {
        // loaded in an earlier view: its saved maps and their zoomed-out shapes may have changed since (the optimizer
        // keeps improving them) -- read both again, so the picks and the shapes match the state's own page
        forgetOptimized(a, "congress");
        st.opt = await loadOptimized(a, "congress").catch(() => null);
        st.coarseIndex = await getJSON<Record<string, string>>(dataUrl(a, "coarse/index.json")).catch(() => null);
        if (token !== this.token) return;
      }
      if (st) st.fresh = token;
      // (D.C.: precincts only -- in the House and Counties views it keeps its statewide fill)
      if (!st || (view !== "precincts" && st.seats === 0)) { tick(); return; }
      this.addLayers(a);
      for (const id of [`nat-${a}-fill`, `nat-${a}-plines`, `nat-${a}-lines`, `nat-${a}-outline`]) this.map.setLayoutProperty(id, "visibility", "visible");
      this.visible.add(a);
      this.map.setPaintProperty(`nat-${a}-lines`, "line-width", this.lineWidth("hl") as never);
      const p = st.seats < 2 ? { assign: new Uint8Array(st.n).fill(1), note: "", key: "atlarge" } : pick(st, s);
      st.assign = p.assign;
      st.note = p.note;
      this.drawLines(st);
      st.coarse = await this.setCoarse(st, p.key);
      if (token !== this.token) return;
      this.recolorState(st, swing);
      await this.whenLoaded(`nat-${a}`);
      if (token !== this.token) return;
      this.map.setPaintProperty(`nat-${a}-fill`, "fill-opacity", LIT_OPACITY);
      this.map.setPaintProperty(`nat-${a}-lines`, "line-opacity", ["case", ["boolean", ["feature-state", "cut"], false], 0.9, 0] as never);
      this.map.setPaintProperty(`nat-${a}-outline`, "line-opacity", 0.7);
      tick();
    }));
    if (token !== this.token) return;
    this.stateLines();
    progress(-1, 100, "");
    onReady();
  }

  private token = 0;

  /** Zoomed out (below COARSE_ZOOM), the House and Counties views draw whole districts / counties from ready-made
   *  shapes; the precinct tiles take over from COARSE_ZOOM. Falls back to precincts when no shapes exist. */
  private async setCoarse(st: StateNat, key: string | undefined): Promise<boolean> {
    const a = st.abbr, src = `natc-${a}`;
    const file = this.view === "counties" ? "counties" : key && st.coarseIndex ? st.coarseIndex[key] : undefined;
    const fc = file ? await getJSON<{ features: { id: number; properties: { county?: string } }[] }>(dataUrl(a, `coarse/${file}.json`)).catch(() => null) : null;
    const prec = [`nat-${a}-fill`, `nat-${a}-plines`, `nat-${a}-lines`, `nat-${a}-outline`];
    if (!fc || this.view === "precincts") {
      for (const id of prec) this.map.setLayerZoomRange(id, 0, 24);
      for (const id of [`${src}-fill`, `${src}-line`]) if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility", "none");
      return false;
    }
    if (this.view === "counties") st.countyIds = new Map(fc.features.map((f) => [String(f.properties.county), f.id]));
    if (this.map.getSource(src)) (this.map.getSource(src) as unknown as { setData: (d: unknown) => void }).setData(fc);
    else {
      this.map.addSource(src, { type: "geojson", data: fc as never });
      const firstSymbol = this.map.getStyle().layers.find((l) => l.type === "symbol")?.id;
      this.map.addLayer({ id: `${src}-fill`, type: "fill", source: src, maxzoom: COARSE_ZOOM,
        paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": LIT_OPACITY } }, firstSymbol);
      this.map.addLayer({ id: `${src}-line`, type: "line", source: src, maxzoom: COARSE_ZOOM,
        paint: { "line-color": "#111111", "line-opacity": 0.85,
          "line-width": ["case", ["boolean", ["feature-state", "lit"], false], 2.6, 0.7] as never } }, firstSymbol);
    }
    for (const id of [`${src}-fill`, `${src}-line`]) this.map.setLayoutProperty(id, "visibility", "visible");
    for (const id of prec) this.map.setLayerZoomRange(id, COARSE_ZOOM, 24);
    this.map.setPaintProperty(`${src}-line`, "line-width", this.lineWidth("lit") as never);
    // counties view: county lines lighter than the state lines drawn over them (stateLines); a hovered county stays dark
    this.map.setPaintProperty(`${src}-line`, "line-opacity", (this.view === "counties"
      ? ["case", ["boolean", ["feature-state", "lit"], false], 0.85, 0.35] : 0.85) as never);
    return true;
  }

  /** Counties view, zoomed out: the county shapes' lines are light, so state lines go on top of them, dark (the
   *  county shapes' outer edges would otherwise be the only state lines there). */
  private stateLines() {
    const id = "nat-state-lines";
    if (!this.map.getLayer(id) && this.map.getSource("us")) {
      this.map.addLayer({ id, type: "line", source: "us", maxzoom: COARSE_ZOOM, layout: { "line-join": "round" },
        paint: { "line-color": "#1f1f1f", "line-width": ["case", ["boolean", ["feature-state", "natlit"], false], 2.6, 1] as never } });
    }
    if (!this.map.getLayer(id)) return;
    const firstSymbol = this.map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    this.map.moveLayer(id, firstSymbol);  // (above every state's county shapes)
    // counties: every state line (over the light county lines); precincts: only the hovered state's, bold
    this.map.setPaintProperty(id, "line-opacity", ["case", ["boolean", ["feature-state", "natlit"], false], 1,
      this.view === "counties" ? 0.9 : 0] as never);
    this.map.setLayoutProperty(id, "visibility", this.view === "house" ? "none" : "visible");
  }

  /** District lines as usual; county lines thinner (between precinct lines and district lines), state outlines as is. */
  private lineWidth(state: string): unknown {
    const [base, hl] = this.view === "counties" ? [0.45, 2.0] : [0.7, 2.6];
    return ["case", ["boolean", ["feature-state", state], false], hl, base];
  }

  /** Resolves once a source has its tiles for the current view (30 s at most). */
  private whenLoaded(src: string): Promise<void> {
    return new Promise((res) => {
      let t = 0;
      const check = () => {
        if (this.map.getSource(src) && this.map.isSourceLoaded(src)) finish();
      };
      const finish = () => {
        this.map.off("sourcedata", check);
        this.map.off("idle", check);
        clearTimeout(t);
        res();
      };
      this.map.on("sourcedata", check);
      this.map.on("idle", check);
      t = window.setTimeout(finish, 30000);
      this.map.triggerRepaint();
    });
  }

  hide() {
    this.highlight(null);
    this.shown = false;
    this.token++; // (a load still running stops adding states)
    this.visible.clear();
    for (const a of states.keys()) {
      for (const id of [`nat-${a}-fill`, `nat-${a}-plines`, `nat-${a}-lines`, `nat-${a}-outline`, `natc-${a}-fill`, `natc-${a}-line`]) {
        if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility", "none");
      }
    }
  }

  /** The unit a precinct belongs to in the current view: district number, county code, or the precinct itself. */
  private group(st: StateNat, i: number): number | string {
    return this.view === "house" ? (st.assign ? st.assign[i] : 0) : this.view === "counties" ? st.county[i] : i;
  }

  private drawLines(st: StateNat) {
    const src = `nat-${st.abbr}`;
    st.pairs.forEach(([a, b], k) => {
      const cut = this.view === "precincts" ? 0 : this.group(st, a) !== this.group(st, b) ? 1 : 0;
      if (cut !== st.cut[k]) {
        st.cut[k] = cut;
        this.map.setFeatureState({ source: src, sourceLayer: "edges", id: st.ids[k] }, { cut: Boolean(cut) });
      }
    });
  }

  /** Color each precinct by its group's two-party share after the swing (district, county, or itself; the
   *  statewide share in the House view when a state shows no plan). */
  recolor(swing: number) {
    if (!this.shown) return;
    for (const a of this.visible) this.recolorState(states.get(a)!, swing);
  }

  /** Each precinct's two-party Democratic share after the (uniform) swing (data.swingShares). */
  private swung(st: StateNat, swing: number): Float64Array {
    if (!st.sw || st.swAt !== swing) { st.sw = swingShares(st.dem, st.rep, st.n, swing); st.swAt = swing; }
    return st.sw;
  }

  /** Swung Democratic votes and two-party votes summed by group (district, county or precinct). */
  private sums(st: StateNat, swing: number): { D: Map<number | string, number>; T: Map<number | string, number> } {
    const sh = this.swung(st, swing);
    const D = new Map<number | string, number>(), T = new Map<number | string, number>();
    for (let i = 0; i < st.n; i++) {
      const tp = st.dem[i] + st.rep[i];
      if (!(tp > 0)) continue;
      const g = this.group(st, i);
      D.set(g, (D.get(g) ?? 0) + sh[i] * tp);
      T.set(g, (T.get(g) ?? 0) + tp);
    }
    return { D, T };
  }

  private recolorState(st: StateNat, swing: number) {
    const src = `nat-${st.abbr}`;
    const { D, T } = this.sums(st, swing);
    let sd = 0, st_ = 0;
    for (const [g, t] of T) { sd += D.get(g)!; st_ += t; }
    const whole = st_ > 0 ? sd / st_ : -1;
    for (let i = 0; i < st.n; i++) {
      const g = this.group(st, i);
      const t = T.get(g);
      const v = this.view === "house" && !st.assign ? whole : t ? D.get(g)! / t : -1;
      this.map.setFeatureState({ source: src, sourceLayer: "precincts", id: i }, { v });
    }
    if (st.coarse && this.map.getSource(`natc-${st.abbr}`)) {  // the whole-district / county shapes
      for (const [g, t] of T) {
        const id = this.view === "counties" ? st.countyIds.get(String(g)) : Number(g);
        if (id !== undefined) this.map.setFeatureState({ source: `natc-${st.abbr}`, id }, { v: D.get(g)! / t });
      }
    }
  }

  /** Democratic and total seats of the shown plans after the swing, and states shown with a fallback. */
  seats(swing: number): { dem: number; total: number; notes: string[]; expDem: number; shares: number[] } {
    let dem = 0, total = 0, expDem = 0;
    const shares: number[] = [];
    const notes: string[] = [];
    for (const st of states.values()) {
      if (st.note) notes.push(`${st.abbr}: ${st.note}`);
      if (!st.assign) continue;
      const sh = this.swung(st, swing);
      const d = new Float64Array(st.seats + 1), t = new Float64Array(st.seats + 1);
      for (let i = 0; i < st.n; i++) {
        const tp = st.dem[i] + st.rep[i];
        if (tp > 0) { d[st.assign[i]] += sh[i] * tp; t[st.assign[i]] += tp; }
      }
      for (let k = 1; k <= st.seats; k++) {
        if (t[k] <= 0) continue;
        total++;
        const v = d[k] / t[k];
        if (v > 0.5) dem++;
        expDem += winProb(v);
        shares.push(v);
      }
    }
    return { dem, total, notes, expDem, shares };
  }

  /** What a precinct belongs to in the current view: its votes (2024) and its two-party share after the swing. */
  info(abbr: string, pid: number, swing: number): { kind: NatView; d: number; name: string; dem: number; rep: number; share: number; seats: number; note: string; unit: string } | null {
    const st = states.get(abbr);
    if (!st || pid >= st.n || (this.view === "house" && !st.assign)) return null;
    const g = this.group(st, pid);
    let dem = 0, rep = 0;
    for (let i = 0; i < st.n; i++) if (this.group(st, i) === g) { dem += st.dem[i]; rep += st.rep[i]; }
    const { D, T } = this.sums(st, swing);
    const share = T.get(g) ? D.get(g)! / T.get(g)! : NaN;
    const name = this.view === "counties" ? (st.countyNames[String(g)] ?? String(g)) : this.view === "precincts" ? st.geoid[pid] : "";
    return { kind: this.view, d: typeof g === "number" ? g : 0, name, dem, rep, share, seats: st.seats, note: st.note, unit: st.unit };
  }

  private litState: { abbr: string; fid: number; fills: boolean } | null = null;
  /** Zoomed out in the Precincts and Counties views: the hovered state as a whole, lighter with a bold outline
   *  (fid: its feature id in the "us" source); null clears. */
  highlightState(abbr: string | null, fid = -1) {
    if (this.litState && this.litState.abbr === abbr) return;
    if (this.litState) {
      const a = this.litState.abbr;
      if (this.litState.fills) {
        for (const id of [`nat-${a}-fill`, `natc-${a}-fill`]) if (this.map.getLayer(id)) this.map.setPaintProperty(id, "fill-opacity", LIT_OPACITY);
      }
      if (this.map.getSource("us")) this.map.setFeatureState({ source: "us", id: this.litState.fid }, { natlit: false });
      this.litState = null;
    }
    if (!abbr || !this.visible.has(abbr)) return;
    // precincts view: only the state's bold outline (re-painting its precinct shapes made hovering slow); counties
    // view: the state's counties lighter too
    const fills = this.view !== "precincts";
    if (fills) {
      for (const id of [`nat-${abbr}-fill`, `natc-${abbr}-fill`]) if (this.map.getLayer(id)) this.map.setPaintProperty(id, "fill-opacity", 0.5);
    }
    if (fid >= 0 && this.map.getSource("us")) this.map.setFeatureState({ source: "us", id: fid }, { natlit: true });
    this.litState = { abbr, fid, fills };
  }

  private lit: { abbr: string; g: number | string; ks: number[]; ps: number[]; cid?: number } | null = null;
  /** Emphasize the borders of one district or county (abbr, precinct inside it); null clears. */
  highlight(abbr: string | null, pid = 0) {
    const st = abbr ? states.get(abbr) : null;
    const g = st ? this.group(st, pid) : null;
    if (this.lit && st && this.lit.abbr === st.abbr && this.lit.g === g) return;
    if (this.lit) {
      const src = `nat-${this.lit.abbr}`;
      for (const k of this.lit.ks) this.map.setFeatureState({ source: src, sourceLayer: "edges", id: states.get(this.lit.abbr)!.ids[k] }, { hl: false });
      for (const i of this.lit.ps) this.map.setFeatureState({ source: src, sourceLayer: "precincts", id: i }, { lit: false });
      if (this.lit.cid !== undefined && this.map.getSource(`natc-${this.lit.abbr}`)) {
        this.map.setFeatureState({ source: `natc-${this.lit.abbr}`, id: this.lit.cid }, { lit: false });
      }
    }
    this.lit = null;
    if (!st || g === null) return;
    const ks: number[] = [], ps: number[] = [];
    st.pairs.forEach(([a, b], k) => {
      if ((this.group(st, a) === g) !== (this.group(st, b) === g)) ks.push(k);
    });
    for (let i = 0; i < st.n; i++) if (this.group(st, i) === g) ps.push(i);
    for (const k of ks) this.map.setFeatureState({ source: `nat-${st.abbr}`, sourceLayer: "edges", id: st.ids[k] }, { hl: true });
    for (const i of ps) this.map.setFeatureState({ source: `nat-${st.abbr}`, sourceLayer: "precincts", id: i }, { lit: true });
    const cid = st.coarse ? (this.view === "counties" ? st.countyIds.get(String(g)) : Number(g)) : undefined;
    if (cid !== undefined) this.map.setFeatureState({ source: `natc-${st.abbr}`, id: cid }, { lit: true });
    this.lit = { abbr: st.abbr, g, ks, ps, cid };
  }

  /** A hovered feature of a national layer: its state and one precinct inside it (for coarse shapes, the first
   *  precinct of that district or county). */
  hitPrecinct(layerId: string, featureId: number): { abbr: string; pid: number } | null {
    const m = layerId.match(/^natc?-([A-Z]{2})-/);
    if (!m) return null;
    const abbr = m[1];
    if (!layerId.startsWith("natc-")) return { abbr, pid: featureId };
    const st = states.get(abbr);
    if (!st) return null;
    if (this.view === "counties") {
      const code = [...st.countyIds].find(([, id]) => id === featureId)?.[0];
      const pid = code === undefined ? -1 : st.county.indexOf(code);
      return pid >= 0 ? { abbr, pid } : null;
    }
    if (!st.assign) return null;
    for (let i = 0; i < st.n; i++) if (st.assign[i] === featureId) return { abbr, pid: i };
    return null;
  }

  shownStates(): string[] { return [...this.visible]; }
  fillLayers(): string[] {
    return [...this.visible].flatMap((a) => [`nat-${a}-fill`, `natc-${a}-fill`]).filter((id) => this.map.getLayer(id));
  }
}
