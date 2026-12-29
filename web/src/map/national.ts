// National view: every built state's own precinct tiles, colored by the districts of one plan per state, picked by
// one universal setting (enacted, or an optimized kind with party, margin, compactness level and county mode).
import type { Map as MLMap, AddLayerObject } from "maplibre-gl";
import { BUILT, TRIAL_DATA, dataUrl, getJSON, swingShares } from "../shared/data";
import { type PackedShapes, type Shapes, unpackShapes } from "../shared/packed";
import { tileSource } from "../shared/tiles";
import { encodeShift, marginShift, resultColorExpression, shareColorExpression, swingColorExpression } from "../shared/colors";
import { type Demographics, type Group, EXTRAS, LARGEST_ORDER, demoRow, loadExtra, groupColorExpression, groupCount, groupShare, largestCode, loadDemographics } from "./demographics";
import { findPlans, floorLevels, forgetOptimized, loadOptPlans, loadOptimized, optAssignment } from "./optimized";
import { dhondt } from "../shared/members";
import { isTied } from "../shared/metrics";
import type { Optimized } from "./optimized";

export interface NatSetting {
  plan: "enacted" | "before" | "random" | "optimized" | "mine"; // mine: one of the visitor's own national maps (`mine`: its id); before: the 2024 map where a state redrew mid-decade, else the
  // enacted one; random: each state's 50th percentile random map (pipeline/ensembles/representative.py)
  kind: "gerrymander" | "proportional" | "competitive" | "typical" | "symmetric" | "compact" | "fewest_splits" | "minority";
  target: "dem" | "rep";
  margin: number;
  county: boolean;
  level: number; // compactness level index (0 = no limit)
  mine?: string;
}
/** A state's part of the visitor's national map: its number of districts, and the drawing if there is one. */
export type OwnPart = { seats: number; assign: ArrayLike<number> | null; reps?: number[] }; // (reps: each district's, where they have several)
export const DEFAULT_NAT: NatSetting = { plan: "enacted", kind: "gerrymander", target: "rep", margin: 0, county: false, level: 1 }; // (≥ 40% compact by default, user 2026-12-19)

export type NatView = "house" | "precincts" | "counties";
/** One House seat of the shown maps: its state, district number (0: at large) and two-party Democratic share. */
export interface SeatRow { abbr: string; d: number; share: number }
/** The presidential results the national view shows (user, 2026-12-10): 2024 (precincts.json, what every map is
 *  scored on) or 2020 (each state's election_pres2020.json, display only). */
export type NatYear = 2024 | 2020;
let year: NatYear = 2024;
let group: Group | null = null; // a group's share of the voting-age population colors the map (as inside a state)
// the 2020 -> 2024 swing map (user, 2026-12-12): colored by each area's shift in margin; votes and seats stay 2024
let swingMap = false;
let swingRev = false; // (user, 2026-12-22: 2024 -> 2020 too; its shifts flip sign)
/** 2026 results by district: the map value of a state's district (house view), or null. */
let results: ((abbr: string, d: number, dem: number, rep: number) => number) | null = null; // (dem, rep: the district's votes in the year shown)
let resultsShift = false; // (the values are shifts, not shares)
const fillColor = () => (results && !resultsShift ? resultColorExpression("v") : results ? swingColorExpression("v") : swingMap ? swingColorExpression("v") : group ? groupColorExpression("v", group) : shareColorExpression("v")) as never;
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
  geoid: string[] | null; // precinct names (needNames)
  names?: Promise<void>;
  unit: string;
  nTile: number | undefined;
  pairs: [number, number][]; // drawn edges, then display-only borders (needLines)
  lines?: Promise<void>;
  ids: number[]; // tile feature id of each pair
  enacted: number[] | null;
  before: number[] | null; // the map before a mid-decade redraw
  random?: number[] | null; // the 50th percentile random map (read when first shown)
  opt: Optimized | null | undefined; // (undefined: not read yet)
  assign: ArrayLike<number> | null; // the shown plan
  note: string; // what was shown, if not the setting itself
  seats: number; // districts in the shown map
  house: number; // its U.S. House seats
  reps?: number[]; // the visitor's map with several reps to a district: each district's
  undrawn?: boolean; // the visitor's national map has nothing here yet: gray
  cut: Uint8Array;
  coarseIndex: Record<string, string> | null; // plan key -> whole-district shapes file (coarse/<hash>.json)
  fresh?: number; // the show() call that last read its saved maps (they change as the optimizer runs)
  countyIds: Map<string, number>; // county code -> feature id in coarse/counties.json
  coarse?: boolean; // whole-district / county shapes drawn below COARSE_ZOOM
  sw?: Float64Array; // precinct shares after the swing swAt (cached)
  swAt?: number;
  v24: { dem: number[]; rep: number[] }; // 2024 votes (dem/rep above hold the shown year's)
  v20?: { dem: number[]; rep: number[] } | null; // 2020 votes once read (null: the state has none, e.g. D.C.)
  noYear?: boolean; // the shown year has no precinct results here: the state keeps its statewide fill
  demo: Demographics | null | undefined; // (undefined: not read yet) voting-age population by group (display only)
}

type NatChamber = { seats: number; district: number[] | null; before?: { district: number[] } };
const states = new Map<string, StateNat>();
const loading = new Map<string, Promise<StateNat | null>>();

type NatVotes = { n: number; dem: number[]; rep: number[]; n_tile_edges?: number; county: string[]; county_names?: Record<string, string>; geoid?: string[]; unit_label?: string };
/** The built site has every state's part of this map in two files (scripts/site-data.ts): votes and House districts, and the
 *  current districts' shapes by file name. */
const together = BUILT && !TRIAL_DATA;
let allStates: Promise<Record<string, { votes: NatVotes; enacted: Record<string, NatChamber>; coarse: Record<string, string> | null }> | null> | undefined;
let allShapes: Promise<Record<string, Record<string, Shapes>> | null> | undefined;

async function load(abbr: string): Promise<StateNat | null> {
  const all = together ? (await (allStates ??= getJSON<never>(dataUrl("US", "national.json")).catch(() => null)))?.[abbr] : undefined;
  const p = all?.votes ?? await getJSON<NatVotes>(dataUrl(abbr, BUILT ? "votes.json" : "precincts.json")).catch(() => null);
  if (!p) return null;
  const enacted = all?.enacted ?? await getJSON<Record<string, NatChamber>>(dataUrl(abbr, "enacted.json")).catch(() => ({} as Record<string, NatChamber>));
  // (no House chamber: an at-large state, one district -- except D.C., which has no voting seat: precincts only)
  const ch: NatChamber = enacted.congress ?? { seats: abbr === "DC" ? 0 : 1, district: null };
  return { abbr, n: p.n, dem: p.dem, rep: p.rep, v24: { dem: p.dem, rep: p.rep }, county: p.county, countyNames: p.county_names ?? {}, geoid: p.geoid ?? null,
    unit: p.unit_label ?? "precinct", nTile: p.n_tile_edges, pairs: [], ids: [], enacted: ch.district, before: ch.before?.district ?? null, opt: undefined, assign: null, note: "",
    seats: ch.seats, house: ch.seats, cut: new Uint8Array(0),
    coarseIndex: all ? all.coarse : await getJSON<Record<string, string>>(dataUrl(abbr, "coarse/index.json")).catch(() => null),
    countyIds: new Map(), demo: undefined };
}

/** The state's precinct names, read when first needed (zoomed in on the Precincts view). */
function needNames(st: StateNat): Promise<void> {
  return st.names ??= st.geoid ? Promise.resolve() : getJSON<{ geoid: string[] }>(dataUrl(st.abbr, "precincts.json"))
    .then((p) => { st.geoid = p.geoid; }).catch((err) => { st.names = undefined; console.error(err); });
}

/** The state's precinct borders, read when first needed (zoomed in, or no whole-district shapes to draw). */
function needLines(st: StateNat): Promise<void> {
  return st.lines ??= (async () => {
    const [graph, lake] = await Promise.all([
      getJSON<[number, number, number][]>(dataUrl(st.abbr, "graph.json")),
      getJSON<{ offset: number; pairs: [number, number][] }>(dataUrl(st.abbr, "lake_borders.json")).catch(() => ({ offset: 0, pairs: [] })),
    ]);
    const nTile = st.nTile ?? graph.filter((e) => e[2] > 0).length;
    const pairs: [number, number][] = [], ids: number[] = [];
    for (let i = 0; i < nTile; i++) { pairs.push([graph[i][0], graph[i][1]]); ids.push(i); }
    lake.pairs.forEach(([a, b], k) => { pairs.push([a, b]); ids.push(lake.offset + k); });
    st.cut = new Uint8Array(pairs.length);
    st.ids = ids;
    st.pairs = pairs;
  })().catch((err) => { st.lines = undefined; console.error(err); });
}

const isExtraGroup = (g: Group | null) => (EXTRAS as readonly string[]).includes(g as string);

/** A population view is shown: read the state's demographics (and census_extra.json for a census-extra view) the first time. */
async function needExtra(st: StateNat): Promise<void> {
  if (group && st.demo === undefined) st.demo = await loadDemographics(st.abbr);
  if (isExtraGroup(group) && st.demo && st.demo.extra === undefined) st.demo.extra = await loadExtra(st.abbr);
}

/** Point a state's votes at the shown year (reading its 2020 results the first time). */
async function useYear(st: StateNat): Promise<void> {
  if ((year === 2020 || swingMap) && st.v20 === undefined) {
    const e = await getJSON<{ dem: number[]; rep: number[] }>(dataUrl(st.abbr, "election_pres2020.json")).catch(() => null);
    st.v20 = e && e.dem.length === st.n ? { dem: e.dem, rep: e.rep } : null;
  }
  const v = year === 2020 ? st.v20 ?? null : st.v24;
  st.noYear = !v || (swingMap && !st.v20);
  if (v && st.dem !== v.dem) { st.dem = v.dem; st.rep = v.rep; st.sw = undefined; }
}

/** The plan a setting picks in one state: compactness kept first; a margin with no map falls back to the next lower
 *  margin, and a level with none at any margin to the next lower level. */
export function pick(st: Pick<StateNat, "enacted" | "before" | "random" | "opt">, s: NatSetting): { assign: ArrayLike<number> | null; note: string; key?: string } {
  if (s.plan === "before" && st.before) return { assign: st.before, note: "", key: "before" };
  if (s.plan === "random") return st.random ? { assign: st.random, note: "", key: "random" } : { assign: null, note: "no random maps" };
  if (s.plan !== "optimized") return { assign: st.enacted, note: st.enacted ? "" : "no enacted map", key: "enacted" };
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

/** Precinct lines by zoom: only close up on the maps to look at (user, 2026-12-25: they washed out areas of many small
 *  precincts); from farther out in draw mode, where precincts are painted. */
export const precinctLineOpacity = (closeUp: boolean) =>
  closeUp ? ["interpolate", ["linear"], ["zoom"], 10, 0, 13, 0.6] : ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.6];

export class National {
  private map: MLMap;
  private shown = false;
  private boxOf: (abbr: string) => [number, number, number, number]; // a state's bounds: west, south, east, north
  /** The visitor's national map in one state (main.ts); null: the state has no part in it. */
  own: (setting: NatSetting, abbr: string, n: number) => Promise<OwnPart | null> = async () => null;
  constructor(map: MLMap, boxOf: (abbr: string) => [number, number, number, number]) {
    this.map = map;
    this.boxOf = boxOf;
    map.on("move", () => { void this.linesInView(); });
  }

  /** Zoomed in on the state (or nearly: the precinct tiles take over at COARSE_ZOOM). */
  private closeTo(st: StateNat): boolean {
    if (this.map.getZoom() < COARSE_ZOOM - 0.5) return false;
    const [w, s, e, n] = this.boxOf(st.abbr), b = this.map.getBounds();
    return w < b.getEast() && e > b.getWest() && s < b.getNorth() && n > b.getSouth();
  }

  /** Zoomed in: the district lines of the states in view, their borders read the first time. */
  private async linesInView() {
    if (!this.shown || this.map.getZoom() < COARSE_ZOOM - 0.5) return;
    const token = this.token;
    await Promise.all([...this.visible].map(async (a) => {
      const st = states.get(a)!;
      if ((st.lines && (st.names || this.view !== "precincts")) || !this.closeTo(st)) return;
      if (this.view === "precincts") void needNames(st);
      if (st.lines) return;
      await needLines(st);
      if (token === this.token && this.visible.has(a)) this.drawLines(st);
    }));
  }

  /** Color by a group's share of the voting-age population (null: by votes); recolors what is shown. */
  async setGroup(g: Group | null, swing: number) {
    group = g;
    if (g) await Promise.all([...this.visible].map((a) => needExtra(states.get(a)!)));
    if (group !== g) return;  // (another view picked meanwhile)
    for (const a of states.keys()) {
      for (const id of [`nat-${a}-fill`, `natc-${a}-fill`]) if (this.map.getLayer(id)) this.map.setPaintProperty(id, "fill-color", fillColor());
    }
    this.recolor(swing);
  }

  /** Hover rows (two-column grid): the voting-age population by group of what a precinct belongs to in this view. */
  demoRows(abbr: string, pid: number): string {
    const st = states.get(abbr);
    if (!st?.demo || pid >= st.n) return "";
    const g = this.group(st, pid);
    const ids: number[] = [];
    for (let i = 0; i < st.n; i++) if (this.group(st, i) === g) ids.push(i);
    return demoRow(st.demo, ids, group);
  }

  /** The 2026 results in place of votes, or null; takes effect at the next recolor(). */
  setResults(f: typeof results, shift = false) { results = f; resultsShift = shift; }
  /** Show 2024 or 2020 results; takes effect at the next show(). */
  setYear(y: NatYear) { year = y; }
  /** The 2020 -> 2024 swing map on or off; takes effect at the next show(). */
  setSwingMap(on: boolean, rev = false) { swingMap = on; swingRev = rev; }
  get year(): NatYear { return year; }

  private addLayers(abbr: string) {
    const src = `nat-${abbr}`;
    if (this.map.getSource(src)) return;
    this.map.addSource(src, { ...tileSource(abbr, "precincts.pmtiles", this.boxOf(abbr)),
      promoteId: { precincts: "pid", edges: "eid" } });
    const firstSymbol = this.map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    const layers: AddLayerObject[] = [
      { id: `${src}-fill`, type: "fill", source: src, "source-layer": "precincts",
        // (opaque, with antialiased edges: no white specks between precincts, no darker seams)
        paint: { "fill-color": fillColor(), "fill-opacity": 0, "fill-opacity-transition": { duration: 0 } } },
      // precinct lines, faint and only when zoomed in, as inside a state
      { id: `${src}-plines`, type: "line", source: src, "source-layer": "precincts",
        paint: { "line-color": "#ffffff", "line-width": 0.5,
          "line-opacity": precinctLineOpacity(true) as never } },
      { id: `${src}-lines`, type: "line", source: src, "source-layer": "edges",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": "#111111",
          "line-width": ["case", ["boolean", ["feature-state", "hl"], false], 2.6, 0.7] as never,
          "line-opacity": 0, "line-opacity-transition": { duration: 0 } } },
      // the state's own outline (from its precinct shapes), in place of the Census state line
      { id: `${src}-outline`, type: "line", source: src, "source-layer": "outline",
        paint: { "line-color": "#1f1f1f", "line-width": 1, "line-opacity": 0, "line-opacity-transition": { duration: 0 } } },
    ];
    // (House and Counties: no precinct tiles are fetched zoomed out, unless setCoarse finds no whole-district shapes)
    const from = this.view === "precincts" ? 0 : COARSE_ZOOM;
    for (const l of layers) this.map.addLayer({ ...l, minzoom: from, maxzoom: 24 } as AddLayerObject, firstSymbol);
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
    this.ready = "";
    this.highlight(null);
    this.visible.clear();
    const hideLayers = (a: string) => { for (const id of this.layersOf(a)) if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility", "none"); };
    // (states not listed: nothing drawn there on the visitor's map)
    for (const [a, st] of states) if (!abbrs.includes(a)) { st.undrawn = true; st.assign = null; hideLayers(a); }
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
      if (import.meta.env.DEV && st && st.fresh !== undefined && st.fresh !== token) {
        // loaded in an earlier view: its saved maps and their zoomed-out shapes may have changed since (the optimizer
        // keeps improving them) -- read both again, so the picks and the shapes match the state's own page
        forgetOptimized(a, "congress");
        st.opt = undefined;
        st.coarseIndex = await getJSON<Record<string, string>>(dataUrl(a, "coarse/index.json")).catch(() => null);
        if (token !== this.token) return;
      }
      if (st) st.fresh = token;
      const mine = s.plan === "mine" && view === "house", own = st && mine ? await this.own(s, a, st.n) : null;
      if (token !== this.token) return;
      if (st) { st.seats = own ? own.seats : st.house; st.reps = own?.reps; st.undrawn = mine && !own?.assign; }
      if (st?.undrawn) { st.assign = null; hideLayers(a); tick(); return; }
      if (st && s.plan === "optimized" && st.seats > 1 && st.opt === undefined) {
        st.opt = await loadOptimized(a, "congress").then(async (o) => { if (o) await loadOptPlans(o, a); return o; }).catch(() => null);
      }
      if (st) await useYear(st);
      if (st) await needExtra(st);
      if (st && st.seats > 1 && s.plan === "random" && !st.random) {
        const r = await getJSON<{ district: number[] }>(dataUrl(a, "representative_congress.json")).catch(() => null);
        st.random = r && r.district.length === st.n ? r.district : null;
      }
      if (token !== this.token) return;
      // (D.C.: precincts only -- in the House and Counties views it keeps its statewide fill; a year without precinct
      // results for the state: statewide fill too)
      if (!st || (view !== "precincts" && st.seats === 0 && !mine) || st.noYear) { tick(); return; }
      this.addLayers(a);
      for (const id of [`nat-${a}-fill`, `nat-${a}-plines`, `nat-${a}-lines`, `nat-${a}-outline`]) this.map.setLayoutProperty(id, "visibility", "visible");
      this.visible.add(a);
      this.map.setPaintProperty(`nat-${a}-lines`, "line-width", this.lineWidth("hl") as never);
      const p = mine ? { assign: own?.assign ?? null, note: "", key: own?.seats === 1 && own.assign && Array.from(own.assign).every((d) => d === 1) ? "atlarge" : undefined } : st.seats < 2 ? { assign: new Uint8Array(st.n).fill(1), note: "", key: "atlarge" } : pick(st, s);
      st.assign = p.assign;
      st.note = p.note;
      st.coarse = await this.setCoarse(st, p.key);
      if (token !== this.token) return;
      if ((!st.coarse && view !== "precincts") || this.closeTo(st)) await needLines(st);
      if (view === "precincts" && this.closeTo(st)) void needNames(st);
      if (token !== this.token) return;
      this.drawLines(st);
      this.recolorState(st, swing);
      await this.whenLoaded(`nat-${a}`);
      if (token !== this.token) return;
      this.map.setPaintProperty(`nat-${a}-fill`, "fill-opacity", LIT_OPACITY);
      this.map.setPaintProperty(`nat-${a}-lines`, "line-opacity", ["case", ["boolean", ["feature-state", "cut"], false], 0.9, 0] as never);
      this.map.setPaintProperty(`nat-${a}-outline`, "line-opacity", 0.7);
      tick();
    }));
    if (token !== this.token) return;
    this.ready = `${s.plan}:${s.mine ?? ""}`;
    this.stateLines();
    progress(-1, 100, "");
    onReady();
  }

  private token = 0;
  /** The plan whose states are all in ("" while they load). */
  ready = "";

  /** Zoomed out (below COARSE_ZOOM), the House and Counties views draw whole districts / counties from ready-made
   *  shapes; the precinct tiles take over from COARSE_ZOOM. Falls back to precincts when no shapes exist. */
  private async setCoarse(st: StateNat, key: string | undefined): Promise<boolean> {
    const a = st.abbr, src = `natc-${a}`;
    const file = this.view === "counties" ? "counties" : key && st.coarseIndex ? st.coarseIndex[key] ?? (key === "atlarge" ? st.coarseIndex.enacted : undefined) : undefined; // (Alaska's one district is filed as enacted)
    const ready = together && (key === "enacted" || key === "atlarge") && this.view === "house"
      ? (await (allShapes ??= getJSON<PackedShapes>(dataUrl("US", "national_shapes.json")).then(unpackShapes).catch(() => null)))?.[a]?.[file ?? ""] : undefined;
    const fc = ready ?? (file ? await getJSON<Shapes>(dataUrl(a, `coarse/${file}.json`)).catch(() => null) : null);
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
        paint: { "fill-color": fillColor(), "fill-opacity": LIT_OPACITY } }, firstSymbol);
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
      this.map.addLayer({ id, type: "line", source: "us", "source-layer": "states", maxzoom: COARSE_ZOOM, layout: { "line-join": "round" },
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

  private layersOf(a: string) {
    return [`nat-${a}-fill`, `nat-${a}-plines`, `nat-${a}-lines`, `nat-${a}-outline`, `natc-${a}-fill`, `natc-${a}-line`];
  }

  hide() {
    this.highlight(null);
    this.shown = false;
    this.token++; // (a load still running stops adding states)
    this.visible.clear();
    for (const a of states.keys()) {
      for (const id of this.layersOf(a)) {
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

  /** A group's voting-age population (D) and all voting-age population (T) summed by district, county or precinct
   *  (in place of votes when the map is colored by a group). */
  private groupSums(st: StateNat, g: Group, d: Demographics): { D: Map<number | string, number>; T: Map<number | string, number> } {
    const D = new Map<number | string, number>(), T = new Map<number | string, number>();
    if (isExtraGroup(g)) {  // (D / T = the packed color of each unit's precincts together; T = 1)
      if (!d.extra) return { D, T };
      const by = new Map<number | string, number[]>();
      for (let i = 0; i < st.n; i++) {
        const k = this.group(st, i);
        const l = by.get(k);
        if (l) l.push(i); else by.set(k, [i]);
      }
      for (const [k, ids] of by) {
        const v = groupShare(d, g!, ids);
        if (v >= 0) { D.set(k, v); T.set(k, 1); }
      }
      return { D, T };
    }
    if (g === "largest") {  // (D / T = the packed largest-group value: index + share)
      const by = new Map<number | string, Record<string, number>>();
      for (let i = 0; i < st.n; i++) {
        if (!(d.vap[i] > 0)) continue;
        const k = this.group(st, i);
        const r = by.get(k) ?? Object.fromEntries(LARGEST_ORDER.map((x) => [x, 0]));
        for (const x of LARGEST_ORDER) r[x] += d[x][i];
        by.set(k, r);
        T.set(k, (T.get(k) ?? 0) + d.vap[i]);
      }
      for (const [k, r] of by) D.set(k, largestCode((x) => r[x], T.get(k)!) * T.get(k)!);
      return { D, T };
    }
    for (let i = 0; i < st.n; i++) {
      if (!(d.vap[i] > 0)) continue;
      const k = this.group(st, i);
      D.set(k, (D.get(k) ?? 0) + groupCount(d, g, i));
      T.set(k, (T.get(k) ?? 0) + d.vap[i]);
    }
    return { D, T };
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
    for (const id of [`${src}-fill`, `natc-${st.abbr}-fill`]) if (this.map.getLayer(id)) this.map.setPaintProperty(id, "fill-color", fillColor());
    if (results && this.view === "house") {
      const D = new Float64Array(st.seats + 1), R = new Float64Array(st.seats + 1);
      if (st.assign && !st.noYear) for (let i = 0; i < st.n; i++) { D[st.assign[i]] += st.dem[i]; R[st.assign[i]] += st.rep[i]; }
      const val = Array.from({ length: st.seats + 1 }, (_, d) => (d ? results!(st.abbr, d, D[d], R[d]) : -1));
      for (let i = 0; i < st.n; i++) {
        this.map.setFeatureState({ source: src, sourceLayer: "precincts", id: i }, { v: st.undrawn || !st.assign ? -1 : val[st.assign[i]] ?? -1 });
      }
      if (st.coarse && this.map.getSource(`natc-${st.abbr}`)) val.forEach((v, id) => { if (id) this.map.setFeatureState({ source: `natc-${st.abbr}`, id }, { v }); });
      return;
    }
    if (swingMap && st.v20) { this.recolorSwing(st); return; }
    const { D, T } = group && st.demo ? this.groupSums(st, group, st.demo) : this.sums(st, swing);
    let sd = 0, st_ = 0;
    for (const [g, t] of T) { sd += D.get(g)!; st_ += t; }
    const whole = group && (group === "largest" || isExtraGroup(group)) && st.demo ? groupShare(st.demo, group, Array.from({ length: st.n }, (_, i) => i))
      : st_ > 0 ? sd / st_ : -1;
    for (let i = 0; i < st.n; i++) {
      const g = this.group(st, i);
      const t = T.get(g);
      const v = this.view === "house" && (st.undrawn || (st.assign && g === 0)) ? -1 : this.view === "house" && !st.assign ? whole : t ? D.get(g)! / t : -1;
      this.map.setFeatureState({ source: src, sourceLayer: "precincts", id: i }, { v });
    }
    if (st.coarse && this.map.getSource(`natc-${st.abbr}`)) {  // the whole-district / county shapes
      for (const [g, t] of T) {
        const id = this.view === "counties" ? st.countyIds.get(String(g)) : Number(g);
        if (id !== undefined) this.map.setFeatureState({ source: `natc-${st.abbr}`, id }, { v: D.get(g)! / t });
      }
    }
  }

  /** 2020 and 2024 votes summed by group (district, county or precinct). */
  private yearSums(st: StateNat): Map<number | string, [number, number, number, number]> {
    const out = new Map<number | string, [number, number, number, number]>();
    for (let i = 0; i < st.n; i++) {
      const g = this.group(st, i);
      let a = out.get(g);
      if (!a) out.set(g, a = [0, 0, 0, 0]);
      a[0] += st.v20!.dem[i]; a[1] += st.v20!.rep[i]; a[2] += st.v24.dem[i]; a[3] += st.v24.rep[i];
    }
    return out;
  }

  /** The swing map: each district, county or precinct colored by its 2020 -> 2024 shift in margin. */
  private recolorSwing(st: StateNat) {
    const src = `nat-${st.abbr}`;
    const sums = this.yearSums(st);
    const val = new Map<number | string, number>();
    const all = [0, 0, 0, 0];
    const sh = (a: number[]) => swingRev ? marginShift(a[2], a[3], a[0], a[1]) : marginShift(a[0], a[1], a[2], a[3]);
    for (const [g, a] of sums) { val.set(g, encodeShift(sh(a))); a.forEach((x, k) => { all[k] += x; }); }
    const whole = encodeShift(sh(all));
    for (let i = 0; i < st.n; i++) {
      const g = this.group(st, i);
      const v = this.view === "house" && (st.undrawn || (st.assign && g === 0)) ? -1 : this.view === "house" && !st.assign ? whole : val.get(g) ?? -1;
      this.map.setFeatureState({ source: src, sourceLayer: "precincts", id: i }, { v });
    }
    if (st.coarse && this.map.getSource(`natc-${st.abbr}`)) {
      for (const [g, v] of val) {
        const id = this.view === "counties" ? st.countyIds.get(String(g)) : Number(g);
        if (id !== undefined) this.map.setFeatureState({ source: `natc-${st.abbr}`, id }, { v });
      }
    }
  }

  /** The 2020 and 2024 votes of what a precinct belongs to in the current view (swing map hovers); null without 2020. */
  yearVotes(abbr: string, pid: number): { d20: number; r20: number; d24: number; r24: number } | null {
    const st = states.get(abbr);
    if (!st || !st.v20 || pid >= st.n || (this.view === "house" && !st.assign)) return null;
    const a = this.yearSums(st).get(this.group(st, pid));
    return a ? { d20: a[0], r20: a[1], d24: a[2], r24: a[3] } : null;
  }

  /** Democratic and total seats of the shown plans after the swing, and states shown with a fallback. */
  seats(swing: number): { dem: number; tied: number; total: number; notes: string[]; shares: number[]; rows: SeatRow[] } {
    let dem = 0, tied = 0, total = 0;
    const shares: number[] = [];
    const rows: SeatRow[] = [];
    const notes: string[] = [];
    for (const st of states.values()) {
      if (st.undrawn) continue;
      if (st.note) notes.push(`${st.abbr}: ${st.note}`);
      if (!st.assign || st.noYear) continue;
      const sh = this.swung(st, swing);
      const d = new Float64Array(st.seats + 1), t = new Float64Array(st.seats + 1);
      for (let i = 0; i < st.n; i++) {
        const tp = st.dem[i] + st.rep[i];
        if (tp > 0) { d[st.assign[i]] += sh[i] * tp; t[st.assign[i]] += tp; }
      }
      for (let k = 1; k <= st.seats; k++) {
        const v = d[k] / t[k];
        if (st.reps) { // (no closest races: a district isn't won as a whole)
          const s = dhondt(v, st.reps[k] ?? 0);
          dem += s.dem; tied += s.tied; total += st.reps[k] ?? 0;
          continue;
        }
        if (t[k] <= 0) continue;
        total++;
        if (isTied(v)) tied++;
        else if (v > 0.5) dem++;
        shares.push(v);
        rows.push({ abbr: st.abbr, d: st.seats < 2 ? 0 : k, share: v });
      }
    }
    return { dem, tied, total, notes, shares, rows };
  }

  /** What a precinct belongs to in the current view: its votes (the shown year) and its two-party share after the swing. */
  info(abbr: string, pid: number, swing: number): { kind: NatView; d: number; name: string; dem: number; rep: number; share: number; seats: number; reps?: number; note: string; unit: string } | null {
    const st = states.get(abbr);
    if (!st || pid >= st.n || (this.view === "house" && !st.assign)) return null;
    const g = this.group(st, pid);
    if (this.view === "house" && g === 0) return null; // (not drawn)
    let dem = 0, rep = 0;
    for (let i = 0; i < st.n; i++) if (this.group(st, i) === g) { dem += st.dem[i]; rep += st.rep[i]; }
    const { D, T } = this.sums(st, swing);
    const share = T.get(g) ? D.get(g)! / T.get(g)! : NaN;
    const name = this.view === "counties" ? (st.countyNames[String(g)] ?? String(g)) : this.view === "precincts" ? st.geoid?.[pid] ?? "" : "";
    return { kind: this.view, d: typeof g === "number" ? g : 0, name, dem, rep, share, seats: st.seats, reps: this.view === "house" ? st.reps?.[Number(g)] : undefined, note: st.note, unit: st.unit };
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
      if (this.map.getSource("us")) this.map.setFeatureState({ source: "us", sourceLayer: "states", id: this.litState.fid }, { natlit: false });
      this.litState = null;
    }
    if (!abbr || !this.visible.has(abbr)) return;
    // precincts view: only the state's bold outline (re-painting its precinct shapes made hovering slow); counties
    // view: the state's counties lighter too
    const fills = this.view !== "precincts";
    if (fills) {
      for (const id of [`nat-${abbr}-fill`, `natc-${abbr}-fill`]) if (this.map.getLayer(id)) this.map.setPaintProperty(id, "fill-opacity", 0.5);
    }
    if (fid >= 0 && this.map.getSource("us")) this.map.setFeatureState({ source: "us", sourceLayer: "states", id: fid }, { natlit: true });
    this.litState = { abbr, fid, fills };
  }

  private lit: { abbr: string; g: number | string; ks: number[]; ps: number[]; cid?: number } | null = null;
  /** Emphasize district d of a shown state (closest-races list hover); false if the state isn't drawn here. */
  highlightDistrict(abbr: string, d: number): boolean {
    const st = states.get(abbr);
    if (!st?.assign || !this.visible.has(abbr)) return false;
    let pid = -1;
    for (let i = 0; i < st.n; i++) if (d === 0 || st.assign[i] === d) { pid = i; break; }
    if (pid < 0) return false;
    this.highlight(abbr, pid);
    return true;
  }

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
