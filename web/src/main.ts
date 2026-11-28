import { Map as MLMap, NavigationControl, addProtocol, setWorkerUrl } from "maplibre-gl";
import type { AddLayerObject, MapLayerMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";
import "./style.css";
import { DEM, LEGEND_MAX, LEGEND_MIN, REP, legendGradientCss, shareColorExpression } from "./colors";
import { dataUrl, getJSON, loadState, precinctShares, statewideShare } from "./data";
import type { StateData } from "./data";
import { histogramSvg, loadEnsemble, percentileOfPlan, planAssignment, planAtPercentile } from "./ensemble";
import type { Ensemble, EnsembleStats } from "./ensemble";
import { OPT_KINDS, choiceLabel, findPlan, findPlans, floorLevels, loadOptimized, optAssignment } from "./optimized";
import type { OptChoice, OptEntry, Optimized } from "./optimized";
import { COMPETITIVE_HI, COMPETITIVE_LO, evaluatePlan, makeContext, median, percentileOf } from "./metrics";
import type { PlanContext, PlanResult } from "./metrics";
import { DISTRICT_PALETTE, Drawing, UNASSIGNED_COLOR, adjacency, colorDistricts, decodePlan, encodePlan } from "./draw";
import type { Adjacency, PlanFile } from "./draw";
import type { OptInput, OptMessage } from "./optimize.worker";

// MapLibre 6 loads its worker from a separate module; let Vite serve/bundle it.
setWorkerUrl(workerUrl);
const protocol = new Protocol();
addProtocol("pmtiles", protocol.tile);

let STATE = ""; // code of the built state whose precinct data is loaded ("" = none)
const SRC = "state";
const US_BOUNDS: [number, number, number, number] = [-125.5, 23.5, -66, 50];
const BASEMAP = "https://tiles.openfreemap.org/styles/positron";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
/** Small "i" bubble; its tip (trusted HTML from this file) shows on hover/focus. */
const info = (tip: string, label = "More information") =>
  `<span class="info" tabindex="0" role="button" aria-label="${label}" data-tip="${esc(tip)}"></span>`;
/** Decimals for vote percentages of all votes cast, from the Harris-Trump gap in points of all votes. */
const gapDigits = (dem: number, rep: number, total: number) => {
  const gap = total > 0 ? (Math.abs(dem - rep) / total) * 100 : 0;
  if (gap >= 1 || gap === 0) return 1;
  return Math.min(6, Math.floor(-Math.log10(gap)) + 2);
};
const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;
const int = (x: number) => Math.round(x).toLocaleString("en-US");
const signedPct = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%`;
const ordinal = (x: number) => {
  const n = Math.round(x);
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th";
  return `${n}${s}`;
};

type View = "precincts" | string; // "precincts" or a chamber key
type PlanMode = "enacted" | "ensemble" | "optimized";

let data: StateData;
let map: MLMap;
let view: View = "precincts";
let swing = 0; // fraction
let shares: Float64Array;
let ctx: PlanContext;
let shares0: Float64Array; // zero swing, for comparisons with the (zero-swing) ensemble
let result: PlanResult | null = null;

const planMode: Record<string, PlanMode> = {};
const planPct: Record<string, number> = {};
let ensemble: Ensemble | null = null; // for the current chamber, once loaded
let ensembleIndex = -1;
let optimized: Optimized | null = null; // for the current chamber, once loaded
let optIndex = -1;
const optChoice: Record<string, OptChoice> = {};

// feature-state caches so we only touch what changed
let shownValue: Float64Array;
let edgeCut: Uint8Array;
let districtEdges = new Map<number, number[]>();
let highlighted: number[] = [];
let hoverPid: number | null = null;
let litKey = ""; // which district/precinct is washed by the hover-fill layer ("" = none)
let litPids: number[] = [];
let nTileEdges = 0;
// drawing mode
let drawing = false;
const drawings = new Map<string, Drawing>(); // per chamber of the open state
let selDistrict = 1;
let colorBy: "district" | "partisan" | "precinct" = "district";
let tool: "paint" | "pan" = "paint";
let brushPx = 0;
let wholeCounty = false;
let painting = false;
let spaceDown = false;
let adj: Adjacency;
let incident: number[][] = []; // tile edge ids per precinct
let countyPids = new Map<string, number[]>();
let distColors: Int32Array = new Int32Array(0);
let shownColor = new Int32Array(0); // feature-state "c" cache
let pieces: Int32Array = new Int32Array(0);
let pendingPlan: { state: string; chamber: string; code: string } | null = null; // from a #plan= link
// optimizing a drawn plan (Web Worker)
const optSettings = { target: "dem" as "dem" | "rep", margin: 0, floor: "start" as "start" | 0, seconds: 30 };
let optWorker: Worker | null = null;
let optOriginal: Uint16Array | null = null;
let viewGen = 0; // bumps on every setView, so retries for a previous view stop
const RETRY_MS = 60_000;

// ------------------------------------------------------------------ national layer
interface UsState { abbr: string; name: string; fips: number; dem: number; rep: number; total: number;
  ev: number; ev_dem: number; ev_rep: number; built: boolean }
interface UsDistrict { state: string; district: number; dem: number; rep: number; total: number }
interface FC<P> { type: "FeatureCollection"; features: { type: "Feature"; id: number; properties: P; geometry: { type: string; coordinates: unknown } }[] }

let usStates: FC<UsState>;
let usHouse: FC<UsDistrict>;
let mode: "us" | "state" = "us";
let usView: "house" | "statewide" = "house";
let current: UsState | null = null; // the open state (built or not)
let enterToken = 0; // bumps on every navigation, so stale async loads are dropped
let usLit: { source: string; id: number } | null = null;
let stateHandlersWired = false;

async function main() {
  [usStates, usHouse] = await Promise.all([
    getJSON<FC<UsState>>(dataUrl("US", "states.geojson")),
    getJSON<FC<UsDistrict>>(dataUrl("US", "house.geojson")),
  ]);
  buildLegend();
  wireControls();
  wireDraw();
  const m = location.hash.match(/^#plan=([A-Za-z0-9_]+)\.([A-Za-z0-9_-]+)$/);
  const qs = new URLSearchParams(location.search).get("state")?.toUpperCase();
  if (m && qs) pendingPlan = { state: qs, chamber: m[1], code: m[2] };
  $("back").addEventListener("click", () => showUS());
  map = new MLMap({ container: "map", style: BASEMAP, bounds: US_BOUNDS, fitBoundsOptions: { padding: 24 } });
  map.addControl(new NavigationControl({ showCompass: false }), "top-right");
  if (import.meta.env.DEV) Object.assign(window, { __map: map });
  map.on("load", () => {
    addUsLayers();
    wireDrawMap();
    const want = new URLSearchParams(location.search).get("state")?.toUpperCase();
    if (want && stateByAbbr(want)) enterState(want, false);
    else showUS(false);
  });
}

const stateByAbbr = (abbr: string) => usStates.features.find((f) => f.properties.abbr === abbr)?.properties ?? null;

/** Two-party Harris share after the current swing. */
const swungShare = (dem: number, rep: number) =>
  dem + rep > 0 ? Math.min(1, Math.max(0, dem / (dem + rep) + swing)) : NaN;

function bboxOf(abbr: string): [number, number, number, number] {
  const f = usStates.features.find((x) => x.properties.abbr === abbr)!;
  let w = 180, s = 90, e = -180, n = -90;
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      const [x, y] = c as number[];
      if (x > 0) return; // Aleutians across the antimeridian: keep Alaska's frame sane
      w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  walk(f.geometry.coordinates);
  return [w, s, e, n];
}

function addUsLayers() {
  map.addSource("us", { type: "geojson", data: usStates as never,
    attribution: "States: U.S. Census Bureau · Statewide results: FEC" });
  map.addSource("us-house", { type: "geojson", data: usHouse as never });
  const firstSymbol = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
  const lit = ["boolean", ["feature-state", "lit"], false];
  const hidden = { visibility: "none" as const };
  const layers: AddLayerObject[] = [
    { id: "us-fill", type: "fill", source: "us", paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": 0.82 } },
    { id: "us-house-fill", type: "fill", source: "us-house", layout: hidden,
      paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": 0.9 } },
    { id: "us-wash", type: "fill", source: "us", paint: { "fill-color": "#ffffff", "fill-opacity": ["case", lit, 0.3, 0] as never } },
    { id: "us-house-wash", type: "fill", source: "us-house", layout: hidden,
      paint: { "fill-color": "#ffffff", "fill-opacity": ["case", lit, 0.3, 0] as never } },
    { id: "us-house-lines", type: "line", source: "us-house", layout: hidden,
      paint: { "line-color": "#1f1f1f", "line-width": ["case", lit, 2.2, 0.6] as never, "line-opacity": 0.8 } },
    { id: "us-lines", type: "line", source: "us",
      paint: { "line-color": "#1f1f1f", "line-width": ["case", lit, 2.2, 0.7] as never, "line-opacity": ["case", lit, 1, 0.6] as never } },
  ];
  for (const l of layers) map.addLayer(l, firstSymbol);
  map.on("mousemove", "us-fill", (e) => onUsHover(e, "us"));
  map.on("mousemove", "us-house-fill", (e) => onUsHover(e, "us-house"));
  map.on("mouseleave", "us-fill", clearUsHover);
  map.on("mouseleave", "us-house-fill", clearUsHover);
  const open = (abbr: unknown) => { if (typeof abbr === "string") enterState(abbr); };
  map.on("click", "us-fill", (e) => {
    if (houseUnder(e)) return; // the district layer's handler opens it
    open(e.features?.[0]?.properties?.abbr);
  });
  map.on("click", "us-house-fill", (e) => open(e.features?.[0]?.properties?.state));
}

const houseVisible = () => map.getLayoutProperty("us-house-fill", "visibility") === "visible";
const houseUnder = (e: MapLayerMouseEvent) =>
  houseVisible() && map.queryRenderedFeatures(e.point, { layers: ["us-house-fill"] }).length > 0;

function recomputeUS() {
  for (const f of usStates.features) {
    const v = swungShare(f.properties.dem, f.properties.rep);
    map.setFeatureState({ source: "us", id: f.id }, { v: Number.isNaN(v) ? -1 : v });
  }
  for (const f of usHouse.features) {
    const v = swungShare(f.properties.dem, f.properties.rep);
    map.setFeatureState({ source: "us-house", id: f.id }, { v: Number.isNaN(v) ? -1 : v });
  }
}

function setUsLit(source: string, id: number | null) {
  if (usLit && (usLit.source !== source || usLit.id !== id)) {
    map.setFeatureState({ source: usLit.source, id: usLit.id }, { lit: false });
    usLit = null;
  }
  if (id !== null && !usLit) {
    map.setFeatureState({ source, id }, { lit: true });
    usLit = { source, id };
  }
}

function onUsHover(e: MapLayerMouseEvent, source: "us" | "us-house") {
  const f = e.features?.[0];
  if (!f || typeof f.id !== "number") return;
  if (source === "us" && houseUnder(e)) return;
  map.getCanvas().style.cursor = "pointer";
  setUsLit(source, f.id);
  const p = f.properties as Record<string, number | string>;
  const dem = Number(p.dem), rep = Number(p.rep), total = Number(p.total);
  const s = swungShare(dem, rep);
  const name = source === "us" ? String(p.name)
    : `${stateByAbbr(String(p.state))?.name ?? p.state} district ${p.district}`;
  const ev = source === "us" ? `<div class="tt-grid"><span>Electoral votes</span><span>${p.ev}</span></div>` : "";
  const html = `<div class="tt-title">${esc(name)}</div>` +
    voteRows(s * (dem + rep), (1 - s) * (dem + rep), total, swing !== 0) + ev;
  const box = $("map").getBoundingClientRect();
  showTooltip(html, box.left + e.point.x, box.top + e.point.y);
}

function clearUsHover() {
  hideTooltip();
  if (map) setUsLit("", null);
  if (map) map.getCanvas().style.cursor = "";
}

/** Electoral votes after the swing: winner-take-all, except Maine and Nebraska keep their 2024
 *  district electoral votes and give the 2 at-large votes to the statewide winner. */
function electoralVotes(): [number, number] {
  let d = 0, r = 0;
  for (const { properties: p } of usStates.features) {
    const dWins = swungShare(p.dem, p.rep) > 0.5;
    if (p.abbr === "ME" || p.abbr === "NE") {
      const actualD = p.dem > p.rep;
      d += p.ev_dem - (actualD ? 2 : 0) + (dWins ? 2 : 0);
      r += p.ev_rep - (actualD ? 0 : 2) + (dWins ? 0 : 2);
    } else if (dWins) d += p.ev;
    else r += p.ev;
  }
  return [d, r];
}

function seatBar(label: string, note: string, d: number, r: number, majority: number, current = false): string {
  const n = d + r, dw = (d / n) * 100;
  return `
    <div class="seat-row${current ? " current" : ""}">
      <div class="seat-head"><span>${esc(label)} <span class="muted">${esc(note)}</span></span>
        <span class="seat-nums"><span class="dot" style="background:${DEM}"></span>D ${d}
        <span class="dot" style="background:${REP}"></span>R ${r}</span></div>
      <div class="seat-bar" role="img" aria-label="${d} Democratic, ${r} Republican">
        ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
        ${r ? `<span style="width:${100 - dw}%;background:${REP}"></span>` : ""}
        <i class="majority" style="left:${(majority / n) * 100}%"></i>
      </div>
    </div>`;
}

/** Summary panel for the national view and for states without precinct data. */
function renderUsPanel() {
  renderSwingLabel();
  const swungRows = (dem: number, rep: number, total: number) => {
    const s = swungShare(dem, rep);
    return voteRows(s * (dem + rep), (1 - s) * (dem + rep), total, false, false);
  };
  if (mode === "us") {
    let dem = 0, rep = 0, total = 0;
    for (const { properties: p } of usStates.features) { dem += p.dem; rep += p.rep; total += p.total; }
    const [evd, evr] = electoralVotes();
    let html = `<div class="statewide"><div class="statewide-h">National popular vote${swing ? " (with swing)" : ""}</div>` +
      swungRows(dem, rep, total) + `</div>` +
      seatBar("Electoral College", "270 to win", evd, evr, 270);
    const built = usStates.features.filter((f) => f.properties.built).map((f) => f.properties.abbr);
    if (usHouse.features.length) {
      let hd = 0;
      for (const { properties: p } of usHouse.features) hd += swungShare(p.dem, p.rep) > 0.5 ? 1 : 0;
      const n = usHouse.features.length;
      html += seatBar("U.S. House", `${built.join(", ")} only`, hd, n - hd, Math.floor(n / 2) + 1);
    }
    $("summary").innerHTML = html;
    $("plan-note").innerHTML = usView === "house"
      ? `Districts shown for states with precinct data (${built.join(", ")}); other states show statewide totals. ` +
        `Click a state to open it.`
      : "Click a state to open it.";
  } else if (current) {
    const p = current;
    const dWins = swungShare(p.dem, p.rep) > 0.5;
    const evNote = p.abbr === "ME" || p.abbr === "NE" ? " (2024 split by district)" : "";
    const evd = p.abbr === "ME" || p.abbr === "NE" ? p.ev_dem - (p.dem > p.rep ? 2 : 0) + (dWins ? 2 : 0) : dWins ? p.ev : 0;
    $("summary").innerHTML = `<div class="statewide"><div class="statewide-h">Statewide${swing ? " (with swing)" : ""}</div>` +
      swungRows(p.dem, p.rep, p.total) + `</div>` + seatBar("Electoral votes", evNote, evd, p.ev - evd, Math.floor(p.ev / 2) + 1);
    $("plan-note").textContent = `Precinct data for ${p.name} hasn't been built yet: statewide totals only.`;
  }
}

function setUsFilter(abbr: string | null, built: boolean) {
  // a built state's own precinct layers replace its statewide fill; other states show their
  // statewide totals, a little lighter
  const filter = abbr && built ? (["!=", ["get", "abbr"], abbr] as never) : null;
  for (const id of ["us-fill", "us-wash"]) map.setFilter(id, filter);
  map.setPaintProperty("us-fill", "fill-opacity",
    abbr ? (["case", ["==", ["get", "abbr"], abbr], 0.85, 0.5] as never) : 0.82);
}

function setUsView(v: "house" | "statewide") {
  usView = v;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === v));
  }
  const vis = mode === "us" && v === "house" ? "visible" : "none";
  for (const id of ["us-house-fill", "us-house-wash", "us-house-lines"]) map.setLayoutProperty(id, "visibility", vis);
  renderUsPanel();
}

function buildUsButtons() {
  const box = $("view-buttons");
  box.innerHTML = "";
  for (const [key, label] of [["house", "U.S. House"], ["statewide", "Statewide totals"]] as const) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.view = key;
    b.textContent = label;
    b.addEventListener("click", () => setUsView(key));
    box.appendChild(b);
  }
}

const STATE_LAYERS = ["precinct-fill", "hover-fill", "precinct-lines", "district-lines", "state-outline", "precinct-hover"];

function removeStateLayers() {
  ++viewGen; // stop pending retries for the state being left
  if (optWorker) finishOptimizing(null);
  if (drawing) {
    drawing = false;
    painting = false;
    $("panel").classList.remove("drawing");
    $("draw-section").hidden = true;
    $("brush-cursor").hidden = true;
    $("draw-chip").hidden = true;
    map.dragPan.enable();
  }
  $("mode-tabs").hidden = true;
  if (map.getSource(SRC)) clearHover();
  for (const id of STATE_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
  if (map.getSource(SRC)) map.removeSource(SRC);
  highlighted = []; hoverPid = null; litKey = ""; litPids = [];
  districtEdges = new Map();
  ensemble = null; optimized = null; result = null;
  STATE = "";
}

function showUS(animate = true) {
  ++enterToken;
  mode = "us";
  current = null;
  history.replaceState(null, "", location.pathname);
  clearUsHover();
  removeStateLayers();
  setUsFilter(null, false);
  document.title = "Redistricting simulator";
  $("back").hidden = true;
  $("title").textContent = "United States";
  $("subtitle").textContent = "2024 presidential results · click a state to open it";
  $("plan-section").hidden = true;
  buildUsButtons();
  buildFooter();
  map.fitBounds(US_BOUNDS, { padding: 24, duration: animate ? 900 : 0 });
  recomputeUS();
  setUsView(usView);
}

async function enterState(abbr: string, animate = true) {
  const st = stateByAbbr(abbr);
  if (!st || (mode === "state" && current?.abbr === abbr)) return;
  const token = ++enterToken;
  mode = "state";
  current = st;
  history.replaceState(null, "", `?state=${abbr}${pendingPlan?.state === abbr ? location.hash : ""}`);
  clearUsHover();
  removeStateLayers();
  for (const id of ["us-house-fill", "us-house-wash", "us-house-lines"]) map.setLayoutProperty(id, "visibility", "none");
  setUsFilter(abbr, false);
  $("back").hidden = false;
  $("title").textContent = st.name;
  $("plan-section").hidden = true;
  $("view-buttons").innerHTML = "";
  map.fitBounds(bboxOf(abbr), { padding: 40, duration: animate ? 900 : 0 });
  document.title = `${st.name} — redistricting simulator`;
  if (!st.built) {
    $("subtitle").textContent = "2024 presidential results";
    buildFooter();
    renderUsPanel();
    return;
  }
  $("subtitle").textContent = "Loading precinct data…";
  $("summary").innerHTML = "";
  $("plan-note").textContent = "";
  const d = await loadState(abbr);
  if (token !== enterToken) return; // navigated elsewhere meanwhile
  setupState(d);
  setUsFilter(abbr, true);
}

function setupState(d: StateData) {
  data = d;
  STATE = d.code;
  const p = data.precincts;
  $("subtitle").textContent = `2024 presidential results · ${p.n.toLocaleString()} precincts`;
  shownValue = new Float64Array(p.n).fill(NaN);
  nTileEdges = data.graph.filter((e) => e[2] > 0).length; // tiles hold real (non-synthetic) edges
  edgeCut = new Uint8Array(nTileEdges);
  ctx = makeContext(data);
  shares0 = precinctShares(p, 0);
  shares = shares0;
  for (const k of Object.keys(data.enacted)) {
    planMode[k] = "enacted";
    planPct[k] = 50;
    optChoice[k] = { kind: "gerrymander", target: "rep", margin: 0, county: false, floorIndex: 0, alt: 0 };
  }
  if (import.meta.env.DEV) Object.assign(window, { __data: data });
  drawings.clear();
  adj = adjacency(data);
  incident = Array.from({ length: p.n }, () => [] as number[]);
  data.graph.forEach(([a, b], i) => { if (i < nTileEdges) { incident[a].push(i); incident[b].push(i); } });
  countyPids = new Map();
  p.county.forEach((c, i) => { if (!countyPids.has(c)) countyPids.set(c, []); countyPids.get(c)!.push(i); });
  $("mode-tabs").hidden = false;
  buildViewButtons();
  buildFooter();
  addLayers();
  // open on the same kind of map as the national view: U.S. House districts, or precincts
  setView(usView === "house" && data.enacted.congress ? "congress" : "precincts");
  for (const b of document.querySelectorAll<HTMLButtonElement>("#mode-tabs button")) {
    b.setAttribute("aria-selected", String(b.dataset.mode === "view"));
  }
  void restoreDrawings().then(() => applyPendingPlan());
}

function renderSwingLabel() {
  $("swing-label").textContent =
    swing === 0 ? "none" : swing > 0 ? `D +${(swing * 200).toFixed(1)} margin` : `R +${(-swing * 200).toFixed(1)} margin`;
}

/** After a swing change: national colors always; the open state's panel. */
function onSwing() {
  recomputeUS();
  if (mode === "state" && STATE) recompute();
  else renderUsPanel();
}

function wireControls() {
  const slider = $<HTMLInputElement>("swing");
  slider.addEventListener("input", () => {
    // the slider is a margin swing (Harris minus Trump, in points); a margin swing of m points
    // moves each precinct's two-party Harris share by m/2 points
    swing = Number(slider.value) / 200;
    onSwing();
  });
  $("swing-reset").addEventListener("click", () => {
    slider.value = "0";
    swing = 0;
    onSwing();
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#plan-buttons button")) {
    b.addEventListener("click", () => {
      planMode[view] = b.dataset.plan as PlanMode;
      refreshPlan();
    });
  }
  const pctSlider = $<HTMLInputElement>("pct");
  pctSlider.addEventListener("input", () => {
    planPct[view] = Number(pctSlider.value);
    refreshPlan();
  });
  $("random-plan").addEventListener("click", () => {
    if (!ensemble) return;
    const k = Math.floor(Math.random() * ensemble.stats.n_plans);
    planPct[view] = percentileOfPlan(ensemble, k);
    pctSlider.value = String(planPct[view]);
    refreshPlan(k);
  });
  const kinds = $("opt-kinds");
  for (const [key, label] of OPT_KINDS) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.kind = key;
    b.textContent = label;
    b.addEventListener("click", () => {
      const c = optChoice[view];
      if (key === "gerry_rep" || key === "gerry_dem") {
        c.kind = "gerrymander";
        c.target = key === "gerry_rep" ? "rep" : "dem";
      } else c.kind = key;
      c.alt = 0;
      refreshPlan();
    });
    kinds.appendChild(b);
  }
  $<HTMLInputElement>("pp-floor").addEventListener("input", (e) => {
    optChoice[view].floorIndex = Number((e.target as HTMLInputElement).value);
    optChoice[view].alt = 0;
    refreshPlan();
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#margin-buttons button")) {
    b.addEventListener("click", () => { optChoice[view].margin = Number(b.dataset.margin); optChoice[view].alt = 0; refreshPlan(); });
  }
  $("opt-note").addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("button[data-step]");
    if (!b || !optimized) return;
    const c = optChoice[view];
    const n = findPlans(optimized, c).length;
    c.alt = Math.max(0, Math.min(n - 1, c.alt + Number(b.dataset.step)));
    refreshPlan();
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#county-buttons button")) {
    b.addEventListener("click", () => {
      const c = optChoice[view];
      c.county = b.dataset.county === "1";
      c.alt = 0;
      if (optimized) c.floorIndex = Math.min(c.floorIndex, floorLevels(optimized, c.county).length - 1);
      refreshPlan();
    });
  }
  // "i" bubbles: show their tip in the shared tooltip on hover or keyboard focus
  const showInfo = (el: HTMLElement) => {
    const r = el.getBoundingClientRect();
    showTooltip(el.dataset.tip ?? "", r.right, r.top);
  };
  document.addEventListener("mouseover", (e) => {
    const el = (e.target as Element).closest?.(".info") as HTMLElement | null;
    if (el) showInfo(el);
  });
  document.addEventListener("mouseout", (e) => {
    if ((e.target as Element).closest?.(".info")) hideTooltip();
  });
  document.addEventListener("focusin", (e) => {
    const el = (e.target as Element).closest?.(".info") as HTMLElement | null;
    if (el) showInfo(el);
  });
  document.addEventListener("focusout", (e) => {
    if ((e.target as Element).closest?.(".info")) hideTooltip();
  });
  const hist = $("hist");
  hist.addEventListener("mousemove", (e) => {
    const t = e.target as Element;
    if (!(t instanceof SVGRectElement) || !ensemble) return hideTooltip();
    const s = Number(t.dataset.seats), c = Number(t.dataset.count);
    showTooltip(
      `<div class="tt-title">${s} Democratic seat${s === 1 ? "" : "s"}</div>` +
        `<div>${int(c)} of ${int(ensemble.stats.n_plans)} random plans (${pct(c / ensemble.stats.n_plans)})</div>`,
      e.clientX, e.clientY,
    );
  });
  hist.addEventListener("mouseleave", hideTooltip);
}

function addLayers() {
  map.addSource(SRC, {
    type: "vector",
    url: `pmtiles://${dataUrl(STATE, "precincts.pmtiles")}`,
    promoteId: { precincts: "pid", edges: "eid" }, // feature-state ids (pid 0 needs this; MVT id 0 = no id)
    attribution: "Precincts: The New York Times · Population: U.S. Census Bureau",
  });
  // Put our layers below the basemap's labels.
  const firstSymbol = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
  const hl = ["boolean", ["feature-state", "hl"], false];
  const layers: AddLayerObject[] = [
    {
      id: "precinct-fill", type: "fill", source: SRC, "source-layer": "precincts",
      paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": 0.82 },
    },
    {
      // hover highlight: a light wash over the hovered district (or precinct)
      id: "hover-fill", type: "fill", source: SRC, "source-layer": "precincts",
      paint: { "fill-color": "#ffffff", "fill-opacity": ["case", ["boolean", ["feature-state", "lit"], false], 0.3, 0] },
    },
    {
      id: "precinct-lines", type: "line", source: SRC, "source-layer": "precincts",
      paint: { "line-color": "#ffffff", "line-width": 0.5, "line-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.6] },
    },
    {
      id: "district-lines", type: "line", source: SRC, "source-layer": "edges",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": "#1f1f1f",
        "line-opacity": ["case", ["boolean", ["feature-state", "cut"], false], 1, 0],
        "line-width": ["interpolate", ["linear"], ["zoom"], 5, ["case", hl, 3, 0.9], 10, ["case", hl, 4.5, 2]] as never,
      },
    },
    {
      id: "state-outline", type: "line", source: SRC, "source-layer": "outline",
      paint: { "line-color": "#1f1f1f", "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 10, 2] },
    },
    {
      id: "precinct-hover", type: "line", source: SRC, "source-layer": "precincts",
      paint: { "line-color": "#1f1f1f", "line-width": 2.5, "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0] },
    },
  ];
  for (const l of layers) map.addLayer(l, firstSymbol);
  if (!stateHandlersWired) { // layer-id handlers survive removing and re-adding the layers
    map.on("mousemove", "precinct-fill", onHover);
    map.on("mouseleave", "precinct-fill", clearHover);
    stateHandlersWired = true;
  }
}

// ------------------------------------------------------------------ plan selection

function setView(v: View) {
  if (optWorker && v !== view) finishOptimizing(null); // switching chamber stops the optimizer
  view = v;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === v));
  }
  if (!map?.getSource(SRC)) return; // map not ready; the load handler calls setView again
  if (drawing && v === "precincts") { setView(Object.keys(data.enacted)[0]); return; }
  if (drawing) ensureDrawing(v);
  $("plan-section").hidden = v === "precincts" || drawing;
  applyPrecinctLines();
  $("metrics-section").hidden = v === "precincts";
  ensemble = null;
  optimized = null;
  refreshPlan();
  if (v !== "precincts") {
    // results still being computed are missing for now: check again every minute, so the Random plans
    // and Optimized buttons switch on as each stage finishes (no reload needed)
    const gen = ++viewGen;
    const live = () => gen === viewGen;
    const code = STATE;
    const getOpt = () => loadOptimized(code, v)
      .then((o) => {
        if (!live()) return;
        if (!o) { setTimeout(() => live() && getOpt(), RETRY_MS); return; }
        optimized = o;
        refreshPlan();
      })
      .catch((err) => {
        console.error(err);
        $("opt-note").textContent = `Could not load optimized plans: ${err}`;
      });
    const getEns = () => loadEnsemble(code, v)
      .then((e) => {
        if (!live()) return;
        if (!e) { setTimeout(() => live() && getEns(), RETRY_MS); return; }
        ensemble = e;
        refreshPlan();
      })
      .catch((err) => {
        console.error(err);
        $("metrics-info").textContent = ` (could not load random plans: ${err})`;
      });
    getOpt();
    getEns();
  } else ++viewGen;
}

/** The assignment currently on the map (null in precinct view). */
function currentAssignment(): ArrayLike<number> | null {
  if (view === "precincts") return null;
  if (drawing && drawings.has(view)) return drawings.get(view)!.assign;
  if (planMode[view] === "ensemble" && ensemble && ensembleIndex >= 0) return planAssignment(ensemble, ensembleIndex);
  if (planMode[view] === "optimized" && optimized && optIndex >= 0) return optAssignment(optimized, optIndex);
  return data.enacted[view].district;
}

function refreshPlan(forceIndex?: number) {
  if (view !== "precincts" && ensemble) {
    ensembleIndex = forceIndex ?? planAtPercentile(ensemble, planPct[view]);
  } else {
    ensembleIndex = -1;
  }
  optIndex = view !== "precincts" && optimized ? findPlan(optimized, optChoice[view]) : -1;
  const assign = currentAssignment();
  // district lines: an edge is drawn when its two precincts are in different districts
  districtEdges = new Map();
  data.graph.forEach(([a, b], i) => {
    if (i >= nTileEdges) return;
    const cut = assign ? assign[a] !== assign[b] : false;
    if (cut !== Boolean(edgeCut[i])) {
      edgeCut[i] = cut ? 1 : 0;
      map.setFeatureState({ source: SRC, sourceLayer: "edges", id: i }, { cut });
    }
    if (cut && assign) {
      for (const d of [assign[a], assign[b]]) {
        if (!districtEdges.has(d)) districtEdges.set(d, []);
        districtEdges.get(d)!.push(i);
      }
    }
  });
  clearHover();
  recompute();
}

function recompute() {
  const p = data.precincts;
  shares = swing === 0 ? shares0 : precinctShares(p, swing);
  const assign = currentAssignment();
  result = assign ? evaluatePlan(ctx, assign, data.enacted[view].seats, shares) : null;
  if (map?.getSource(SRC)) {
    for (let i = 0; i < p.n; i++) {
      let v = drawing && colorBy === "precinct" ? shares[i]
        : result && assign ? (assign[i] ? result.share[assign[i]] : NaN) : shares[i];
      if (Number.isNaN(v)) v = -1;
      if (v !== shownValue[i]) {
        shownValue[i] = v;
        map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { v });
      }
    }
  }
  renderSwingLabel();
  if (drawing) renderDrawPanel();
  renderPlanNote();
  renderPlanSection();
  renderSummary();
}

// ------------------------------------------------------------------ panels

function renderPlanNote() {
  const note = $("plan-note");
  if (view === "precincts") {
    note.innerHTML = "";
    return;
  }
  const ch = data.enacted[view];
  if (drawing) {
    note.textContent = `Drawing a ${ch.label} plan (${ch.seats} districts).`;
    return;
  }
  const labels = "Districts are numbered after the enacted district they overlap most (matching districts one-to-one).";
  if (planMode[view] === "optimized") {
    const e = optimized && optIndex >= 0 ? optimized.meta.plans[optIndex] : null;
    note.innerHTML = e ? `Optimized: ${esc(choiceLabel(optChoice[view]))} ${info(`${describeOpt(e)}. ${labels}`)}` : "Loading optimized plans…";
  } else if (planMode[view] === "ensemble") {
    note.innerHTML = ensemble
      ? `Random plan #${ensembleIndex + 1} of ${int(ensemble.stats.n_plans)} ${info(labels)}`
      : "Loading random plans…";
  } else {
    note.innerHTML = `${esc(ch.plan.split(" (")[0])}, enacted ${esc(ch.enacted)} ` + info(
      `${ch.plan}. Source: ${ch.source}. Each precinct is assigned to the district holding most of its ` +
      `residents, so district populations differ slightly from the official plan.`);
  }
}

interface MetricRow {
  label: string;
  stat: keyof EnsembleStats & keyof OptEntry;
  value: (r: PlanResult) => number;
  fmt: (x: number) => string;
  hint: string;
  /** what the small number under each value shows */
  rel: "percentile" | "best" | "none";
}

function describeOpt(e: OptEntry): string {
  switch (e.kind) {
    case "gerrymander":
      return `most ${e.target === "rep" ? "Republican" : "Democratic"} seats found` +
        `${e.margin ? `, maximizing seats won by more than ${Math.round(e.margin * 200)} points` : ""}` +
        `${e.pp_floor ? `, mean Polsby–Popper ≥ ${e.pp_floor.toFixed(3)}` : ", no compactness limit"}` +
        `${e.county ? ", keeping counties mostly whole" : ""}`;
    case "proportional":
      return `seats that track the vote: across uniform swings of ±${Math.round((e.swing_range ?? 0.06) * 100)} points, ` +
        `Democratic seats stay as close as possible to their share of the vote (${e.target_seats} of the seats at the ` +
        `2024 result), with compactness of at least ${(e.pp_floor ?? 0).toFixed(3)} required`;
    case "competitive":
      return "districts as close to 50–50 as possible: each district with a two-party share of 45–55% counts, " +
        "and a 50–50 district counts twice as much as one at the edge of that range";
    case "compact":
      return "the most compact plan found (highest mean Polsby–Popper)";
    case "compact_county":
      return "fewest county splits found, then most compact";
  }
}

const signedPts = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}`;
const METRICS: MetricRow[] = [
  { label: "Democratic seats", stat: "dem_seats", value: (r) => r.demSeats, fmt: (x) => `${Math.round(x)}`, hint: "Districts with a Harris two-party majority.", rel: "percentile" },
  { label: "Efficiency gap", stat: "eg", value: (r) => r.eg, fmt: signedPct, hint: "(Wasted Republican − wasted Democratic votes) ÷ all votes. > 0 favors Democrats.", rel: "percentile" },
  { label: "Mean–median", stat: "mean_median", value: (r) => r.meanMedian, fmt: (x) => `${signedPts(x)} pts`, hint: "Median district Harris share minus the mean district share. > 0 favors Democrats.", rel: "percentile" },
  { label: "Partisan bias at 50%", stat: "bias", value: (r) => r.bias, fmt: (x) => `${signedPts(x)}%`, hint: "Democratic seat share minus 50% after a uniform swing to a tied statewide vote. > 0 favors Democrats.", rel: "percentile" },
  { label: "Competitive districts", stat: "competitive", value: (r) => r.competitive, fmt: (x) => `${Math.round(x)}`, hint: "Districts with a Harris two-party share between 45% and 55%.", rel: "percentile" },
  { label: "Seats across ±5-pt swings", stat: "swing_seats", value: (r) => r.swingSeats, fmt: (x) => x.toFixed(1), hint: "Democratic seats averaged over uniform swings from 5 points toward Republicans to 5 points toward Democrats (0.5-point steps).", rel: "percentile" },
  { label: "Compactness (Polsby–Popper)", stat: "pp_mean", value: (r) => r.ppMean, fmt: (x) => x.toFixed(3), hint: "Compactness 4π·area/perimeter², averaged over districts (1 = circle). Small number: share of the most compact plan found.", rel: "best" },
  { label: "County splits", stat: "county_splits", value: (r) => r.countySplits, fmt: (x) => `${Math.round(x)}`, hint: "For each county, the number of districts it is divided among, minus one; summed over counties.", rel: "none" },
];

function renderPlanSection() {
  if (view === "precincts") return;
  const ch = data.enacted[view];
  if (drawing) {
    renderSeatHero(ch.seats);
    const plans: [string, PlanResult][] = [["Enacted", evaluatePlan(ctx, ch.district, ch.seats, shares0)]];
    const dr = drawings.get(view)!;
    if (dr.count[0] === 0) plans.push(["Your plan", evaluatePlan(ctx, dr.assign, ch.seats, shares0)]);
    renderMetricsTable(plans);
    if (dr.count[0] > 0) {
      $("placement").insertAdjacentHTML("beforeend",
        `<p class="planline">Assign every precinct to see your plan's metrics and percentiles.</p>`);
    }
    return;
  }
  const mode = planMode[view];
  for (const b of document.querySelectorAll<HTMLButtonElement>("#plan-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.plan === mode));
    b.disabled = (b.dataset.plan === "ensemble" && !ensemble) || (b.dataset.plan === "optimized" && !optimized);
  }
  $("ensemble-controls").hidden = mode !== "ensemble";
  renderOptimizedControls(mode === "optimized");
  $<HTMLInputElement>("pct").value = String(planPct[view]);
  const st = ensemble?.stats ?? null;

  // Metrics use zero swing, like the ensemble statistics.
  const plans: [string, PlanResult][] = [["Enacted", evaluatePlan(ctx, ch.district, ch.seats, shares0)]];
  if (ensemble && st && mode === "ensemble" && ensembleIndex >= 0) {
    const shown = evaluatePlan(ctx, planAssignment(ensemble, ensembleIndex), ch.seats, shares0);
    plans.push([`Random #${ensembleIndex + 1}`, shown]);
    if (import.meta.env.DEV) {
      // parity check: client metrics must match pipeline/metrics.py
      const bad = METRICS.filter((m) => st[m.stat] !== undefined && Math.abs(m.value(shown) - (st[m.stat] as number[])[ensembleIndex]) > 1e-4)
        .map((m) => `${m.label}: ${m.value(shown)} vs ${(st[m.stat] as number[])[ensembleIndex]}`);
      console[bad.length ? "error" : "info"](`metric parity plan ${ensembleIndex}: ${bad.length ? "MISMATCH " + bad.join("; ") : "OK"}`);
    }
  }

  if (optimized && mode === "optimized" && optIndex >= 0) {
    const shown = evaluatePlan(ctx, optAssignment(optimized, optIndex), ch.seats, shares0);
    plans.push([`Optimized: ${choiceLabel(optChoice[view])}`, shown]);
    if (import.meta.env.DEV) {
      const e = optimized.meta.plans[optIndex];
      const bad = METRICS.filter((m) => e[m.stat] !== undefined && Math.abs(m.value(shown) - (e[m.stat] as number)) > 1e-4).map((m) => m.label);
      console[bad.length ? "error" : "info"](`metric parity optimized ${optIndex}: ${bad.length ? "MISMATCH " + bad.join("; ") : "OK"}`);
    }
  }
  renderSeatHero(ch.seats);
  renderMetricsTable(plans);
  if (!ensemble || !st) {
    $("ensemble-box").hidden = true;
    return;
  }
  $("ensemble-box").hidden = false;
  $("ens-count").textContent = `${int(st.n_plans)} random plans`;
  $("hist").innerHTML = histogramSvg(st, { enacted: plans[0][1].demSeats, shown: plans[1]?.[1].demSeats });
  if (mode === "ensemble") {
    const sw = st.swing_seats?.[ensembleIndex];
    $("pct-label").textContent = `${ordinal(planPct[view])} · D ${st.dem_seats[ensembleIndex]} seats`;
    $("pct-info").innerHTML = info(
      "Random plans are sorted by Democratic seats at the 2024 result. Plans with the same number of seats are " +
      "ordered by Democratic seats averaged over uniform swings from 5 points toward Republicans to 5 points toward " +
      "Democrats (0.5-point steps), so the slider moves from the least to the most Democratic-leaning plans." +
      (sw !== undefined ? ` This plan: ${sw.toFixed(1)} seats averaged over those swings.` : ""),
      "About the percentile slider");
  }
  $("hist-info").innerHTML = info(
    `At the 2024 result (no swing). Dashed line: the enacted plan. Dark bar: the plan on the map. ` +
    `Random plans: ${(st.method ?? "GerryChain ReCom").split(" (")[0]}` +
    `${st.chains && st.chains > 1 ? `, ${st.chains} independent chains` : ""}; contiguous districts with population within ` +
    `±${pct(st.pop_tolerance, 0)} of ideal. They ignore state-specific rules such as county-split limits and ` +
    `Voting Rights Act districts.`, "About the random plans");
}

/** Metrics table: one column per plan, plus the random plans' median; percentiles under partisan rows. */
function renderMetricsTable(plans: [string, PlanResult][]) {
  const st = ensemble?.stats ?? null;
  const bestPP = optimized ? Math.max(optimized.meta.max_pp, optimized.meta.max_pp_county) : null;
  const pctile = (x: number) => (x < 1 ? "&lt;1st" : x > 99 ? "&gt;99th" : ordinal(x));
  const head = plans.map(([name]) => `<th>${esc(name)}</th>`).join("") + (st ? "<th>Random plans<br><span class=\"muted\">median</span></th>" : "");
  const rows = METRICS.map((m) => {
    const vals = st && st[m.stat] !== undefined ? (st[m.stat] as number[]) : null;
    const cells = plans.map(([, r]) => {
      const v = m.value(r);
      const p = m.rel === "percentile" && vals ? `<span class="pctile">${pctile(percentileOf(v, vals))}</span>`
        : m.rel === "best" && bestPP ? `<span class="pctile">${Math.round((v / bestPP) * 100)}% of best</span>` : "";
      return `<td>${m.fmt(v)}${p}</td>`;
    }).join("");
    return `<tr title="${esc(m.hint)}"><th scope="row">${m.label}</th>${cells}${vals ? `<td class="muted">${m.fmt(median(vals))}</td>` : ""}</tr>`;
  }).join("");
  $("placement").innerHTML = `
    <table class="placement">
      <thead><tr><th></th>${head}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;

  const metricsTip =
    "At the 2024 result (no swing). Hover a row for its definition. Small numbers under the partisan rows are " +
    "percentiles: the share of random plans with a lower value, i.e. less favorable to Democrats (ties count half). " +
    "Compactness is compared with the most compact plan the optimizer found, not with random plans, which make " +
    "no attempt to be compact.";
  $("metrics-info").innerHTML = info(metricsTip, "About the metrics");
}

/** Big Democratic vs Republican seat numbers for the plan on the map (at the current swing). */
function renderSeatHero(seats: number) {
  if (!result) {
    $("seat-hero").innerHTML = "";
    return;
  }
  const d = result.demSeats;
  let r = seats - d;
  if (drawing) { // districts with no votes yet don't count for either party
    r = 0;
    for (let k = 1; k <= seats; k++) if (result.votes[k] > 0 && !(result.share[k] > 0.5)) r++;
  }
  const empty = seats - d - r;
  const which = drawing ? `Your plan${empty ? ` · ${empty} district${empty > 1 ? "s" : ""} not drawn yet` : ""}`
    : planMode[view] === "ensemble" && ensembleIndex >= 0 ? `Random plan #${ensembleIndex + 1}`
    : planMode[view] === "optimized" && optIndex >= 0 ? `Optimized: ${choiceLabel(optChoice[view])}` : "Enacted plan";
  const at = swing === 0 ? "2024 result" : `${$("swing-label").textContent} swing`;
  const dw = (d / seats) * 100;
  $("seat-hero").innerHTML = `
    <div class="hero-row" role="img" aria-label="${d} Democratic and ${r} Republican seats of ${seats}">
      <div class="hero dem"><span class="hero-num" style="color:${DEM}">${d}</span><span class="hero-lbl">Democratic</span></div>
      <div class="hero-mid">of ${seats} seats</div>
      <div class="hero rep"><span class="hero-num" style="color:${REP}">${r}</span><span class="hero-lbl">Republican</span></div>
    </div>
    <div class="seat-bar hero-bar">
      ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
      ${r ? `<span style="width:${100 - dw}%;background:${REP}"></span>` : ""}
      <i class="majority" style="left:50%"></i>
    </div>
    <div class="hero-caption">${esc(which)} · ${esc(at)}</div>`;
}

function renderOptimizedControls(show: boolean) {
  $("optimized-box").hidden = !show;
  if (!show || !optimized) return;
  const c = optChoice[view];
  const meta = optimized.meta;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#opt-kinds button")) {
    const k = b.dataset.kind!;
    const on = c.kind === "gerrymander" ? k === (c.target === "rep" ? "gerry_rep" : "gerry_dem") : k === c.kind;
    b.setAttribute("aria-checked", String(on));
  }
  const gerry = c.kind === "gerrymander";
  $("gerry-controls").hidden = !gerry;
  const levels = floorLevels(optimized, c.county);
  const slider = $<HTMLInputElement>("pp-floor");
  slider.max = String(levels.length - 1);
  slider.value = String(Math.min(c.floorIndex, levels.length - 1));
  const f = levels[Number(slider.value)];
  const best = c.county ? meta.max_pp_county : Math.max(meta.max_pp, meta.max_pp_county);
  $("pp-floor-label").textContent = f > 0 ? `PP ≥ ${f.toFixed(3)} (${Math.round((f / best) * 100)}%)` : "no limit";
  $("pp-floor-max").textContent = `${Math.round((levels[levels.length - 1] / best) * 100)}% of most compact`;
  const margins = new Set(meta.plans.filter((e) => e.kind === "gerrymander").map((e) => e.margin));
  if (!margins.has(c.margin)) c.margin = 0;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#margin-buttons button")) {
    b.disabled = !margins.has(Number(b.dataset.margin));
    b.setAttribute("aria-checked", String(Number(b.dataset.margin) === c.margin));
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#county-buttons button")) {
    b.setAttribute("aria-checked", String((b.dataset.county === "1") === c.county));
  }
  const e = optIndex >= 0 ? meta.plans[optIndex] : null;
  let line = "", tip = "";
  if (gerry && e) {
    const bound = Object.entries(meta.vote_bound[c.target]).find(([k]) => Math.abs(Number(k) - c.margin) < 1e-9)?.[1] ?? "?";
    line = `${e.wins} ${c.target === "rep" ? "R" : "D"} seats${c.margin ? ` won by ${Math.round(c.margin * 200)}+` : ""}`;
    tip = `For scale: the statewide vote totals alone would allow at most ${bound} seats if voters could be ` +
      `spread perfectly evenly; real geography (Democratic voters concentrated in cities) makes that unreachable, ` +
      `so it is a loose ceiling, not a target. `;
    if (c.county) tip += `County mode allows at most ${meta.county_split_cap} county splits (fewest found: ${meta.min_county_splits}). `;
  }
  tip += "Optimized plans are the best a search found (RustReCom short bursts), not proven optima, with the " +
    "same population tolerance and contiguity as the random plans.";
  const alts = findPlans(optimized, c);
  let step = "";
  if (alts.length > 1) {
    const k = Math.min(c.alt, alts.length - 1);
    const differs = meta.plans[alts[k]].differs;
    step = `<span class="alt-step"><button type="button" data-step="-1" aria-label="Previous near-optimal map"${k === 0 ? " disabled" : ""}>‹</button>` +
      `${k + 1} of ${alts.length}<button type="button" data-step="1" aria-label="Next near-optimal map"${k === alts.length - 1 ? " disabled" : ""}>›</button></span>`;
    tip = `${alts.length} clearly different maps with ${gerry ? "the same number of seats and " : ""}nearly the best score (the first is ` +
      `the best found)${differs ? `; this one puts ${Math.round(differs * 100)}% of residents in a different district than the best` : ""}. ` + tip;
  }
  $("opt-note").innerHTML = `${line} ${step} ${info(tip, "About optimized plans")}`;
}

function voteRowsStatewide(state: number): string {
  const p = data.precincts;
  let tp = 0, total = 0;
  for (let i = 0; i < p.n; i++) {
    tp += p.dem[i] + p.rep[i];
    total += p.total[i];
  }
  return voteRows(state * tp, (1 - state) * tp, total, false, false);
}

function renderSummary() {
  const p = data.precincts;
  const state = statewideShare(p, shares);
  const rows = Object.entries(data.enacted).map(([key, ch]) => {
    const isCurrent = key === view && result;
    const s = isCurrent ? result! : evaluatePlan(ctx, ch.district, ch.seats, shares);
    const which = !isCurrent ? "enacted" : drawing ? "your plan"
      : planMode[key] === "ensemble" && ensembleIndex >= 0 ? `random #${ensembleIndex + 1}`
      : planMode[key] === "optimized" && optIndex >= 0 ? `optimized: ${choiceLabel(optChoice[key])}` : "enacted";
    const d = s.demSeats, r = ch.seats - d;
    const dw = (d / ch.seats) * 100;
    return `
      <div class="seat-row${key === view ? " current" : ""}">
        <div class="seat-head"><span>${esc(ch.label)} <span class="muted">${which}</span></span>
          <span class="seat-nums"><span class="dot" style="background:${DEM}"></span>D ${d}
          <span class="dot" style="background:${REP}"></span>R ${r}</span></div>
        <div class="seat-bar" role="img" aria-label="${d} Democratic, ${r} Republican seats">
          ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
          ${r ? `<span style="width:${100 - dw}%;background:${REP}"></span>` : ""}
          <i class="majority" style="left:50%"></i>
        </div>
      </div>`;
  });
  $("summary").innerHTML =
    `<div class="statewide"><div class="statewide-h">Statewide${swing ? " (with swing)" : ""}</div>` +
    voteRowsStatewide(state) + `</div>` +
    rows.join("");
}

// ------------------------------------------------------------------ hover

/** Two candidate rows: votes and percentage of all votes cast (third parties included in the total).
 *  The leader is bold. `swung` labels swing estimates. */
function voteRows(dem: number, rep: number, total: number, swung: boolean, note = true): string {
  if (!(total > 0)) return `<div class="tt-votes"><span></span><span>No votes</span><span></span><span></span></div>`;
  const digits = gapDigits(dem, rep, total);
  const row = (name: string, color: string, votes: number, lead: boolean) => {
    const cls = lead ? ' class="lead"' : "";
    return `<span class="dot" style="background:${color}"></span><span${cls}>${name}</span>` +
      `<span${cls}>${int(votes)}</span><span${cls}>${pct(votes / total, digits)}</span>`;
  };
  const text = swung ? `Votes estimated with ${$("swing-label").textContent} swing; % of all votes cast.` : "% of all votes cast.";
  return `<div class="tt-votes">${row("Harris (D)", DEM, dem, dem > rep)}${row("Trump (R)", REP, rep, rep > dem)}</div>` +
    (note ? `<div class="muted tt-note">${text}</div>` : "");
}

function onHover(e: MapLayerMouseEvent) {
  const f = e.features?.[0];
  if (!f || typeof f.id !== "number") return;
  const pid = f.id;
  map.getCanvas().style.cursor = "default";
  const assign = currentAssignment();
  let html: string;
  if (drawing && assign) {
    // while drawing: the precinct under the cursor and its district; the selected district stays outlined
    setHoverPrecinct(pid);
    const p = data.precincts;
    const county = p.county_names[p.county[pid]] ?? p.county[pid];
    const d = assign[pid];
    html = `<div class="tt-title">${esc(county)} · precinct ${esc(p.geoid[pid].split("-").slice(1).join("-"))}</div>
      ${voteRows(p.dem[pid], p.rep[pid], p.total[pid], false)}
      <div class="tt-grid"><span>Population</span><span>${int(p.pop[pid])}</span>
        <span>District</span><span>${d ? d : "unassigned"}</span></div>` + (d ? (() => {
        const s = drawStats(d);
        return `<div class="muted tt-note">District ${d}: ${int(s.pop)} people (${signedPct(s.dev)})` +
          `${Number.isNaN(s.share) ? "" : `, Harris ${pct(s.share)}`}. Right-click to paint with it.</div>`;
      })() : "");
  } else if (assign && result) {
    const ch = data.enacted[view];
    const d = assign[pid];
    setHighlight(districtEdges.get(d) ?? []);
    setHoverPrecinct(null);
    setLit(`d${d}`, () => {
      const out: number[] = [];
      for (let i = 0; i < assign.length; i++) if (assign[i] === d) out.push(i);
      return out;
    });
    const share = result.share[d];
    html = `
      <div class="tt-title">${esc(ch.label)} district ${d}</div>
      ${voteRows(result.dem[d], result.votes[d] - result.dem[d], result.allVotes[d], swing !== 0)}
      <div class="tt-grid">
        <span>Population</span><span>${int(result.pop[d])}</span>
        <span>Competitive</span><span>${share >= COMPETITIVE_LO && share <= COMPETITIVE_HI ? "yes (45–55%)" : "no"}</span>
      </div>`;
  } else {
    setHighlight([]);
    setHoverPrecinct(pid);
    setLit(`p${pid}`, () => [pid]);
    const p = data.precincts;
    const share = shares[pid];
    const tp = p.dem[pid] + p.rep[pid];
    const county = p.county_names[p.county[pid]] ?? p.county[pid];
    const name = p.geoid[pid].split("-").slice(1).join("-");
    html = `
      <div class="tt-title">${esc(county)} · precinct ${esc(name)}</div>
      ${swing && tp > 0 ? voteRows(share * tp, (1 - share) * tp, p.total[pid], true) : voteRows(p.dem[pid], p.rep[pid], p.total[pid], false)}
      <div class="tt-grid">
        <span>All candidates</span><span>${int(p.total[pid])} votes</span>
        <span>Population</span><span>${int(p.pop[pid])}</span>
      </div>`;
  }
  const box = $("map").getBoundingClientRect();
  showTooltip(html, box.left + e.point.x, box.top + e.point.y);
}

function showTooltip(html: string, x: number, y: number) {
  const tip = $("tooltip");
  tip.innerHTML = html;
  tip.hidden = false;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${x + 16 + tw > window.innerWidth ? x - tw - 16 : x + 16}px`;
  tip.style.top = `${Math.min(y + 16, window.innerHeight - th - 8)}px`;
}

function hideTooltip() {
  $("tooltip").hidden = true;
}

function clearHover() {
  hideTooltip();
  setHighlight(drawing && selDistrict ? districtEdges.get(selDistrict) ?? [] : []);
  setHoverPrecinct(null);
  if (map) setLit("", () => []);
  if (map) map.getCanvas().style.cursor = "";
}

function setLit(key: string, pids: () => number[]) {
  if (key === litKey) return;
  for (const i of litPids) map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { lit: false });
  litPids = pids();
  for (const i of litPids) map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { lit: true });
  litKey = key;
}

function setHighlight(edges: number[]) {
  if (edges === highlighted) return;
  for (const i of highlighted) map.setFeatureState({ source: SRC, sourceLayer: "edges", id: i }, { hl: false });
  for (const i of edges) map.setFeatureState({ source: SRC, sourceLayer: "edges", id: i }, { hl: true });
  highlighted = edges;
}

function setHoverPrecinct(pid: number | null) {
  if (pid === hoverPid) return;
  if (hoverPid !== null) map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: hoverPid }, { hover: false });
  if (pid !== null) map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: pid }, { hover: true });
  hoverPid = pid;
}

// ------------------------------------------------------------------ drawing mode

const drawFill = () => ["match", ["coalesce", ["feature-state", "c"], -1],
  ...DISTRICT_PALETTE.flatMap((c, i) => [i, c]), UNASSIGNED_COLOR] as never;

/** The plan shown on the View tab for chamber v. */
function viewAssignment(v: string): ArrayLike<number> {
  if (v === view && planMode[v] === "ensemble" && ensemble && ensembleIndex >= 0) return planAssignment(ensemble, ensembleIndex);
  if (v === view && planMode[v] === "optimized" && optimized && optIndex >= 0) return optAssignment(optimized, optIndex);
  return data.enacted[v].district;
}

function ensureDrawing(v: string, init?: ArrayLike<number>) {
  if (!drawings.has(v)) drawings.set(v, new Drawing(data, data.enacted[v].seats, init ?? data.enacted[v].district));
  selDistrict = Math.min(selDistrict, data.enacted[v].seats);
}

function setDrawMode(on: boolean) {
  if (on && !STATE) return;
  if (on === drawing) return;
  const startFrom = on && view !== "precincts" ? viewAssignment(view) : undefined;
  drawing = on;
  $("panel").classList.toggle("drawing", on);
  for (const b of document.querySelectorAll<HTMLButtonElement>("#mode-tabs button")) {
    b.setAttribute("aria-selected", String((b.dataset.mode === "draw") === on));
  }
  $("draw-section").hidden = !on;
  if (!on) $("draw-chip").hidden = true;
  if (on) {
    const v = view === "precincts" ? Object.keys(data.enacted)[0] : view;
    ensureDrawing(v, startFrom);
    shownColor = new Int32Array(data.precincts.n).fill(-2);
    distColors = new Int32Array(0);
    setView(v);
  } else {
    painting = false;
    setView(view);
  }
  applyDrawStyle();
}

/** Fill colors, panning and the brush cursor for the current mode / tool / color choice. */
/** Precinct lines: everywhere on the precinct map and while drawing; on a district map only inside the
 *  hovered district (feature-state "lit"), so it stands out. */
function applyPrecinctLines() {
  if (!map?.getLayer("precinct-lines")) return;
  const all = view === "precincts" || drawing;
  const lit = ["boolean", ["feature-state", "lit"], false];
  map.setPaintProperty("precinct-lines", "line-opacity", (all
    ? ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.6]
    : ["interpolate", ["linear"], ["zoom"], 5, ["case", lit, 0.35, 0], 9, ["case", lit, 0.7, 0]]) as never);
}

function applyDrawStyle() {
  applyPrecinctLines();
  if (!map?.getLayer("precinct-fill")) return;
  const districtColors = drawing && colorBy === "district";
  map.setPaintProperty("precinct-fill", "fill-color", districtColors ? drawFill() : shareColorExpression("v") as never);
  map.setPaintProperty("precinct-fill", "fill-opacity", districtColors ? 0.78 : 0.82);
  if (drawing && tool === "paint" && !spaceDown) map.dragPan.disable();
  else map.dragPan.enable();
  if (!drawing || tool !== "paint") $("brush-cursor").hidden = true;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-tool button")) b.setAttribute("aria-checked", String(b.dataset.tool === tool));
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-color button")) b.setAttribute("aria-checked", String(b.dataset.color === colorBy));
  if (drawing) applyDrawColors();
}

/** District colors (neighbors differ) -> feature-state "c" on every precinct that changed color. */
function applyDrawColors() {
  const dr = drawings.get(view);
  if (!dr || !map?.getSource(SRC)) return;
  distColors = colorDistricts(dr.assign, dr.seats, data, distColors.length ? distColors : undefined);
  for (let i = 0; i < dr.assign.length; i++) {
    const c = dr.assign[i] ? distColors[dr.assign[i]] : -1;
    if (c !== shownColor[i]) {
      shownColor[i] = c;
      map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { c });
    }
  }
}

function renderDrawPanel() {
  const dr = drawings.get(view);
  if (!dr) return;
  const ch = data.enacted[view];
  const n = dr.seats;
  pieces = dr.pieces(adj);
  const total = dr.pop.reduce((a, b) => a + b, 0);
  const ideal = total / n;
  const tol = ensemble?.stats.pop_tolerance ?? (view === "congress" ? 0.01 : 0.05);
  const swatch = (k: number) => k === 0 ? UNASSIGNED_COLOR : DISTRICT_PALETTE[distColors[k] ?? 0] ?? "#999";
  const rows: string[] = [];
  let bad = 0;
  for (let k = 1; k <= n; k++) {
    const dev = (dr.pop[k] - ideal) / ideal;
    const tp = dr.dem[k] + dr.rep[k];
    const sh = tp > 0 ? Math.min(1, Math.max(0, dr.dem[k] / tp + swing)) : NaN;
    const devBad = Math.abs(dev) > tol, split = pieces[k] > 1, empty = dr.count[k] === 0;
    if (devBad || split || empty) bad++;
    const warn = empty ? "empty" : split ? `${pieces[k]} pieces` : "";
    rows.push(`<tr class="row${k === selDistrict ? " sel" : ""}" data-d="${k}">
      <td><span class="sw" style="background:${swatch(k)}"></span>${k}</td>
      <td>${int(dr.pop[k])}</td>
      <td class="${devBad ? "warn" : ""}">${empty ? "" : signedPct(dev)}</td>
      <td style="color:${Number.isNaN(sh) ? "inherit" : sh > 0.5 ? DEM : REP}">${Number.isNaN(sh) ? "" : pct(sh)}</td>
      <td class="${empty ? "empty" : "warn"}">${empty ? "empty" : warn ? "⚠ " + warn : ""}</td></tr>`);
  }
  rows.push(`<tr class="row${selDistrict === 0 ? " sel" : ""}" data-d="0">
    <td><span class="sw" style="background:${UNASSIGNED_COLOR}"></span>Unassigned</td>
    <td>${int(dr.pop[0])}</td><td></td><td></td><td class="muted">${dr.count[0] ? int(dr.count[0]) + " precincts" : "eraser"}</td></tr>`);
  $("draw-table").innerHTML = `<table>
    <thead><tr><th>District</th><th>Population</th><th>Deviation</th><th>Harris</th><th></th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>`;
  $("draw-status").innerHTML =
    (dr.count[0] ? `${int(dr.count[0])} precincts (${int(dr.pop[0])} people) unassigned. ` : "Every precinct is assigned. ") +
    (bad ? `${bad} district${bad > 1 ? "s" : ""} need${bad > 1 ? "" : "s"} attention.` : "All districts are contiguous and within " +
      `±${pct(tol, 0)} of the ideal population (${int(ideal)}).`) + " " +
    info(`Deviation is measured against the ideal population ${int(ideal)} (state population ÷ ${n}). Warnings: ` +
      `beyond ±${pct(tol, 0)} (the tolerance used for this chamber's random plans), split into pieces (contiguity follows ` +
      `the precinct graph, which includes this state's water crossings), or empty. Harris share uses the current swing. ` +
      `Your drawing is saved in this browser automatically (one per chamber) and restored next time.`,
      "About the district table");
  renderDrawAlternatives();
  renderDrawChip();
  ($("undo") as HTMLButtonElement).disabled = !dr.canUndo;
  ($("redo") as HTMLButtonElement).disabled = !dr.canRedo;
  $("brush-label").textContent = brushPx ? `${brushPx} px${wholeCounty ? " · counties" : ""}` : wholeCounty ? "counties" : "1 precinct";
  void ch;
}

/** "Start from" list: the near-optimal maps for the optimized setting chosen on the View tab. */
function renderDrawAlternatives() {
  const sel = $<HTMLSelectElement>("draw-alt");
  const c = optChoice[view];
  const alts = optimized && c ? findPlans(optimized, c) : [];
  sel.hidden = !alts.length;
  if (!alts.length) return;
  const key = `${view}|${alts.join(",")}`;
  if (sel.dataset.key === key) return;
  sel.dataset.key = key;
  const head = `Optimized: ${choiceLabel({ ...c, alt: 0 })}${c.kind === "gerrymander" ? (c.margin ? `, won by ${Math.round(c.margin * 200)}+` : "") : ""}`;
  sel.innerHTML = `<option value="">${esc(head)} (set on View tab)…</option>` + alts.map((k, i) => {
    const e = optimized!.meta.plans[k];
    const seats = e.kind === "gerrymander" ? `${e.wins} ${c.target === "rep" ? "R" : "D"} seats` : `${e.dem_seats} D seats`;
    return `<option value="${k}">${i + 1} of ${alts.length}: ${seats} · compactness ${e.pp_mean.toFixed(2)} · ` +
      `${e.county_splits} county splits${i === 0 ? " · best found" : ""}</option>`;
  }).join("");
}

/** Population, deviation, Harris share (with swing) and pieces of district k in the drawing. */
function drawStats(k: number) {
  const dr = drawings.get(view)!;
  const total = dr.pop.reduce((a, b) => a + b, 0);
  const ideal = total / dr.seats;
  const tp = dr.dem[k] + dr.rep[k];
  return {
    pop: dr.pop[k], dev: (dr.pop[k] - ideal) / ideal,
    share: tp > 0 ? Math.min(1, Math.max(0, dr.dem[k] / tp + swing)) : NaN,
    pieces: pieces[k] ?? 0, count: dr.count[k],
  };
}

/** The on-map chip showing the district being painted. */
function renderDrawChip() {
  const chip = $("draw-chip");
  const dr = drawings.get(view);
  if (!drawing || !dr) { chip.hidden = true; return; }
  const box = $("map").getBoundingClientRect();
  chip.style.left = `${box.left + 12}px`;
  chip.style.top = `${box.top + 12}px`;
  chip.hidden = false;
  if (selDistrict === 0) {
    chip.innerHTML = `<span><span class="sw" style="background:${UNASSIGNED_COLOR}"></span><b>Eraser</b></span>` +
      `<span class="muted">${int(dr.count[0])} precincts unassigned</span>`;
    return;
  }
  const s = drawStats(selDistrict);
  const tol = ensemble?.stats.pop_tolerance ?? (view === "congress" ? 0.01 : 0.05);
  chip.innerHTML = `<span><span class="sw" style="background:${DISTRICT_PALETTE[distColors[selDistrict] ?? 0]}"></span><b>District ${selDistrict}</b></span>` +
    `<span>${int(s.pop)} <span class="${Math.abs(s.dev) > tol ? "warn" : "muted"}">${s.count ? signedPct(s.dev) : "empty"}</span></span>` +
    (Number.isNaN(s.share) ? "" : `<span style="color:${s.share > 0.5 ? DEM : REP}"><b>Harris ${pct(s.share)}</b></span>`) +
    (s.pieces > 1 ? `<span class="warn">⚠ ${s.pieces} pieces</span>` : "") +
    `<span class="muted">right-click: pick · [ ]: cycle</span>`;
}

function selectDistrict(k: number) {
  selDistrict = k;
  setHighlight(k ? districtEdges.get(k) ?? [] : []);
  renderDrawPanel();
}

/** Select the district under a map point (eyedropper). */
function pickDistrictAt(x: number, y: number) {
  const dr = drawings.get(view);
  const f = map.queryRenderedFeatures([x, y], { layers: ["precinct-fill"] })[0];
  if (!dr || !f || typeof f.id !== "number") return;
  selectDistrict(dr.assign[f.id]);
}

// ---- autosave: each chamber's drawing is kept in this browser (localStorage), restored on the next visit
const saveKey = (code: string, chamber: string) => `mander:draw:${code}:${chamber}`;
let saveTimer = 0;

function scheduleSave() {
  const code = STATE, chamber = view, dr = drawings.get(chamber);
  if (!dr || !code) return;
  clearTimeout(saveTimer);
  saveTimer = window.setTimeout(async () => {
    try {
      const plan = await encodePlan(dr.assign, dr.seats);
      localStorage.setItem(saveKey(code, chamber), JSON.stringify({ n: dr.assign.length, seats: dr.seats, plan, saved: Date.now() }));
    } catch (err) {
      console.warn("could not save the drawing in this browser", err);
    }
  }, 400);
}

/** Load saved drawings for the open state (chambers without one start from the enacted plan as before). */
async function restoreDrawings() {
  const code = STATE;
  for (const [chamber, ch] of Object.entries(data.enacted)) {
    const raw = localStorage.getItem(saveKey(code, chamber));
    if (!raw || drawings.has(chamber)) continue;
    try {
      const j = JSON.parse(raw) as { n: number; seats: number; plan: string };
      if (j.n !== data.precincts.n || j.seats !== ch.seats) continue; // data changed since it was saved
      const plan = await decodePlan(j.plan, j.n, j.seats);
      if (STATE !== code || drawings.has(chamber)) return;
      drawings.set(chamber, new Drawing(data, ch.seats, plan));
    } catch (err) {
      console.warn("could not restore a saved drawing", err);
    }
  }
}

/** After any change to the drawing: district lines, colors, metrics, table. */
function afterDrawChange() {
  scheduleSave();
  refreshPlan();
  applyDrawColors();
  setHighlight(selDistrict ? districtEdges.get(selDistrict) ?? [] : []);
}

function brushPids(x: number, y: number): number[] {
  const r = brushPx;
  const feats = r > 0
    ? map.queryRenderedFeatures([[x - r, y - r], [x + r, y + r]], { layers: ["precinct-fill"] })
    : map.queryRenderedFeatures([x, y], { layers: ["precinct-fill"] });
  const ids = new Set<number>();
  for (const f of feats) if (typeof f.id === "number") ids.add(f.id);
  if (wholeCounty) {
    for (const i of [...ids]) for (const j of countyPids.get(data.precincts.county[i]) ?? []) ids.add(j);
  }
  return [...ids];
}

function paintAt(x: number, y: number) {
  const dr = drawings.get(view);
  if (!dr) return;
  const changed = brushPids(x, y).filter((i) => dr.paint(i, selDistrict));
  if (!changed.length) return;
  // quick feedback during the stroke: the painted precincts' colors and their edges
  for (const i of changed) {
    const c = selDistrict ? (distColors[selDistrict] ?? 0) : -1;
    shownColor[i] = c;
    map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { c });
    for (const eId of incident[i]) {
      const [a, b] = data.graph[eId];
      const cut = dr.assign[a] !== dr.assign[b];
      if (cut !== Boolean(edgeCut[eId])) {
        edgeCut[eId] = cut ? 1 : 0;
        map.setFeatureState({ source: SRC, sourceLayer: "edges", id: eId }, { cut });
      }
    }
  }
}

function moveBrushCursor(x: number, y: number) {
  const cur = $("brush-cursor");
  if (!drawing || tool !== "paint" || spaceDown) { cur.hidden = true; return; }
  const box = $("map").getBoundingClientRect();
  const r = Math.max(brushPx, 3);
  cur.hidden = false;
  cur.style.left = `${box.left + x - r}px`;
  cur.style.top = `${box.top + y - r}px`;
  cur.style.width = cur.style.height = `${2 * r}px`;
}

function endStroke() {
  if (!painting) return;
  painting = false;
  const changed = drawings.get(view)?.endStroke() ?? [];
  if (changed.length) afterDrawChange();
}

function undoRedo(redo: boolean) {
  const dr = drawings.get(view);
  if (!dr || painting || optWorker) return;
  const changed = redo ? dr.redo() : dr.undo();
  if (changed.length) afterDrawChange();
}

function startDrawing(kind: string) {
  const dr = drawings.get(view);
  if (!dr) return;
  let plan: ArrayLike<number>;
  if (kind === "blank") plan = new Uint16Array(dr.assign.length);
  else if (kind === "enacted") plan = data.enacted[view].district;
  else if (kind === "random") {
    if (!ensemble) { $("draw-status").textContent = "Random plans are still loading."; return; }
    plan = planAssignment(ensemble, Math.floor(Math.random() * ensemble.stats.n_plans));
  } else {
    // the plan on the View tab for this chamber
    const m = planMode[view];
    plan = m === "ensemble" && ensemble ? planAssignment(ensemble, planAtPercentile(ensemble, planPct[view]))
      : m === "optimized" && optimized && findPlan(optimized, optChoice[view]) >= 0
        ? optAssignment(optimized, findPlan(optimized, optChoice[view])) : data.enacted[view].district;
  }
  if (dr.load(plan).length) afterDrawChange();
}

function planFile(): PlanFile {
  const dr = drawings.get(view)!;
  return { format: "mander-plan", version: 1, state: STATE, chamber: view, election: data.precincts.election,
    seats: dr.seats, n_precincts: dr.assign.length, assignment: Array.from(dr.assign) };
}

async function shareLink() {
  const dr = drawings.get(view);
  if (!dr) return;
  const code = await encodePlan(dr.assign, dr.seats);
  const url = `${location.origin}${location.pathname}?state=${STATE}#plan=${view}.${code}`;
  history.replaceState(null, "", url);
  try {
    await navigator.clipboard.writeText(url);
    $("draw-status").textContent = `Link copied (${url.length.toLocaleString()} characters). It also is in the address bar.`;
  } catch {
    $("draw-status").textContent = "The link is in the address bar (copying to the clipboard was blocked).";
  }
}

function saveFile() {
  const blob = new Blob([JSON.stringify(planFile())], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${STATE}-${view}-plan.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function loadFile(file: File) {
  try {
    const j = JSON.parse(await file.text()) as PlanFile;
    if (j.format !== "mander-plan") throw new Error("not a plan file saved by this site");
    if (j.state !== STATE) throw new Error(`this plan is for ${j.state}; open that state first`);
    if (!data.enacted[j.chamber]) throw new Error(`unknown chamber ${j.chamber}`);
    if (j.n_precincts !== data.precincts.n || j.assignment.length !== data.precincts.n)
      throw new Error("the precinct list has changed since this plan was saved");
    if (j.chamber !== view) setView(j.chamber);
    if (drawings.get(view)!.load(j.assignment).length) afterDrawChange();
    $("draw-status").textContent = `Loaded ${file.name}.`;
  } catch (err) {
    $("draw-status").textContent = `Could not load ${file.name}: ${err instanceof Error ? err.message : err}`;
  }
}

/** Open a plan from a #plan=<chamber>.<code> link once the state's data is loaded. */
async function applyPendingPlan() {
  const pp = pendingPlan;
  if (!pp || pp.state !== STATE || !data.enacted[pp.chamber]) return;
  pendingPlan = null;
  try {
    const plan = await decodePlan(pp.code, data.precincts.n, data.enacted[pp.chamber].seats);
    drawings.set(pp.chamber, new Drawing(data, data.enacted[pp.chamber].seats, plan));
    view = pp.chamber;
    setDrawMode(true);
    scheduleSave();
  } catch (err) {
    console.error(err);
    $("plan-note").textContent = `Could not open the plan in this link: ${err}`;
  }
}

function wireDraw() {
  for (const b of document.querySelectorAll<HTMLButtonElement>("#mode-tabs button")) {
    b.addEventListener("click", () => setDrawMode(b.dataset.mode === "draw"));
  }
  $<HTMLSelectElement>("draw-alt").addEventListener("change", (e) => {
    const sel = e.target as HTMLSelectElement;
    const dr = drawings.get(view);
    if (sel.value === "" || !optimized || !dr) return;
    if (dr.load(optAssignment(optimized, Number(sel.value))).length) afterDrawChange();
    sel.value = "";
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-start button")) {
    b.addEventListener("click", () => startDrawing(b.dataset.start!));
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-tool button")) {
    b.addEventListener("click", () => { tool = b.dataset.tool as "paint" | "pan"; applyDrawStyle(); });
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-color button")) {
    b.addEventListener("click", () => { colorBy = b.dataset.color as typeof colorBy; applyDrawStyle(); recompute(); });
  }
  const brush = $<HTMLInputElement>("brush");
  brush.addEventListener("input", () => { brushPx = Number(brush.value) / 2; renderDrawPanel(); });
  $<HTMLInputElement>("whole-county").addEventListener("change", (e) => {
    wholeCounty = (e.target as HTMLInputElement).checked;
    renderDrawPanel();
  });
  $("undo").addEventListener("click", () => undoRedo(false));
  $("redo").addEventListener("click", () => undoRedo(true));
  $("share-link").addEventListener("click", () => void shareLink());
  $("save-json").addEventListener("click", saveFile);
  $("load-json").addEventListener("click", () => $<HTMLInputElement>("load-file").click());
  $<HTMLInputElement>("load-file").addEventListener("change", (e) => {
    const input = e.target as HTMLInputElement;
    if (input.files?.[0]) void loadFile(input.files[0]);
    input.value = "";
  });
  $("draw-table").addEventListener("click", (e) => {
    const row = (e.target as HTMLElement).closest<HTMLElement>("tr[data-d]");
    if (row) selectDistrict(Number(row.dataset.d));
  });
  window.addEventListener("keydown", (e) => {
    if (!drawing || (e.target as HTMLElement).closest("input, textarea")) return;
    const k = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && k === "z") { e.preventDefault(); undoRedo(e.shiftKey); }
    else if ((e.ctrlKey || e.metaKey) && k === "y") { e.preventDefault(); undoRedo(true); }
    else if ((e.key === "[" || e.key === "]") && drawings.has(view)) {
      const n = drawings.get(view)!.seats + 1; // 0 = unassigned (eraser)
      selectDistrict((selDistrict + (e.key === "]" ? 1 : n - 1)) % n);
    }
    else if (e.key === " " && !spaceDown) { e.preventDefault(); spaceDown = true; applyDrawStyle(); $("brush-cursor").hidden = true; }
  });
  window.addEventListener("keyup", (e) => {
    if (e.key === " " && spaceDown) { spaceDown = false; applyDrawStyle(); }
  });
  window.addEventListener("mouseup", endStroke);
  window.addEventListener("resize", () => { if (drawing) renderDrawChip(); });
  const pick = (sel: string, attr: string, apply: (v: string) => void) => {
    for (const b of document.querySelectorAll<HTMLButtonElement>(`${sel} button[data-${attr}]`)) {
      b.addEventListener("click", () => { apply(b.dataset[attr]!); renderOptControls(); });
    }
  };
  pick("#opt-target", "target", (v) => { optSettings.target = v as "dem" | "rep"; });
  pick("#opt-margin", "margin", (v) => { optSettings.margin = Number(v); });
  pick("#opt-floor", "floor", (v) => { optSettings.floor = v === "start" ? "start" : 0; });
  pick("#opt-time", "seconds", (v) => { optSettings.seconds = Number(v); });
  $("opt-run").addEventListener("click", toggleOptimize);
  renderOptControls();
}

function renderOptControls() {
  const on = (sel: string, attr: string, val: unknown) => {
    for (const b of document.querySelectorAll<HTMLButtonElement>(`${sel} button[data-${attr}]`)) {
      b.setAttribute("aria-checked", String(b.dataset[attr] === String(val)));
    }
  };
  on("#opt-target", "target", optSettings.target);
  on("#opt-margin", "margin", optSettings.margin);
  on("#opt-floor", "floor", optSettings.floor);
  on("#opt-time", "seconds", optSettings.seconds);
  const run = $("opt-run");
  run.textContent = optWorker ? "Stop" : "Optimize";
  run.classList.toggle("running", Boolean(optWorker));
}

/** Show a plan from the optimizer on the map without adding it to the undo history. */
function previewPlan(assign: ArrayLike<number>) {
  const dr = drawings.get(view);
  if (!dr) return;
  dr.load(assign, false);
  afterDrawChange();
}

function finishOptimizing(final: ArrayLike<number> | null) {
  const dr = drawings.get(view);
  optWorker?.terminate();
  optWorker = null;
  if (dr && optOriginal) {
    dr.load(optOriginal, false); // back to the drawing, then the result as one undoable step
    if (final) dr.load(final);
    afterDrawChange();
  }
  optOriginal = null;
  renderOptControls();
}

/** How a drawn plan compares with the site's best map for the same goal, at least as compact. */
function compareWithSite(wins: number): string {
  const dr = drawings.get(view);
  if (!optimized || !dr) return "";
  const pp = evaluatePlan(ctx, dr.assign, dr.seats, shares0).ppMean;
  let site = -1;
  for (const e of optimized.meta.plans) {
    if (e.kind === "gerrymander" && !e.rank && e.target === optSettings.target && e.margin === optSettings.margin &&
      !e.county && (e.pp_floor ?? 0) <= pp + 1e-9) site = Math.max(site, e.wins ?? -1);
  }
  if (site < 0) return "";
  if (wins > site) {
    return `This beats the site's best map with at least this compactness (${site} seats): use Save file, then ` +
      `"optimize.py ${STATE} ${view} --merge web/public/data/${STATE} --add-plans <file>" to make it the site's map.`;
  }
  return `The site's best map with at least this compactness has ${site} seats.`;
}

function toggleOptimize() {
  if (optWorker) { optWorker.postMessage("stop"); return; }
  const dr = drawings.get(view);
  if (!dr) return;
  const p = data.precincts;
  const n = p.n;
  const elen = new Float64Array(adj.nbr.length);
  const lenOf = new Map<number, number>();
  for (const [a, b, l] of data.graph) lenOf.set(a * n + b, l), lenOf.set(b * n + a, l);
  for (let u = 0; u < n; u++) for (let k = adj.start[u]; k < adj.start[u + 1]; k++) elen[k] = lenOf.get(u * n + adj.nbr[k]) ?? 0;
  const input: OptInput = {
    n, seats: dr.seats, start: adj.start, nbr: adj.nbr, elen,
    pop: Float64Array.from(p.pop), dem: Float64Array.from(p.dem), rep: Float64Array.from(p.rep),
    area: Float64Array.from(p.area), outer: Float64Array.from(p.outer_len),
    assign: Int32Array.from(dr.assign),
    tol: ensemble?.stats.pop_tolerance ?? (view === "congress" ? 0.01 : 0.05),
    target: optSettings.target, margin: optSettings.margin, ppFloor: optSettings.floor,
    seconds: optSettings.seconds, seed: Math.floor(Math.random() * 2 ** 31),
  };
  optOriginal = Uint16Array.from(dr.assign);
  optWorker = new Worker(new URL("./optimize.worker.ts", import.meta.url), { type: "module" });
  const party = optSettings.target === "dem" ? "D" : "R";
  optWorker.onmessage = (e: MessageEvent<OptMessage>) => {
    const m = e.data;
    if (m.type === "progress") {
      if (m.assign) previewPlan(m.assign);
      $("opt-status").textContent = m.phase === "prepared" ? "Prepared the drawing (filled gaps, balanced population); optimizing…"
        : `Optimizing… ${int(m.steps)} steps; best so far: ${m.wins} ${party} seats${optSettings.margin ? ` won by ${Math.round(optSettings.margin * 200)}+` : ""}.`;
    } else if (m.type === "done") {
      finishOptimizing(m.assign);
      $("opt-status").textContent = `Done: ${m.wins} ${party} seats${optSettings.margin ? ` won by ${Math.round(optSettings.margin * 200)}+` : ""} ` +
        `(prepared drawing: ${m.startWins}) after ${int(m.steps)} steps.${m.note ? ` Preparation: ${m.note}.` : ""} Undo to go back. ` +
        compareWithSite(m.wins);
    } else {
      finishOptimizing(null);
      $("opt-status").textContent = `Could not optimize: ${m.message}`;
    }
  };
  optWorker.postMessage(input);
  $("opt-status").textContent = "Preparing the drawing…";
  renderOptControls();
}

/** Map handlers for painting (registered once). */
function wireDrawMap() {
  map.on("contextmenu", (e) => {
    if (!drawing) return;
    e.preventDefault();
    pickDistrictAt(e.point.x, e.point.y);
  });
  map.getCanvas().addEventListener("contextmenu", (ev) => { if (drawing) ev.preventDefault(); });
  map.on("mousedown", (e) => {
    if (drawing && e.originalEvent.button === 0 && e.originalEvent.shiftKey) {
      e.preventDefault();
      pickDistrictAt(e.point.x, e.point.y);
      return;
    }
    if (!drawing || optWorker || tool !== "paint" || spaceDown || e.originalEvent.button !== 0 || !drawings.has(view)) return;
    e.preventDefault();
    painting = true;
    drawings.get(view)!.beginStroke();
    paintAt(e.point.x, e.point.y);
  });
  map.on("mousemove", (e) => {
    moveBrushCursor(e.point.x, e.point.y);
    if (painting) paintAt(e.point.x, e.point.y);
  });
  map.getCanvas().addEventListener("mouseleave", () => { $("brush-cursor").hidden = true; });
}

// ------------------------------------------------------------------ static UI

function buildViewButtons() {
  const box = $("view-buttons");
  box.innerHTML = "";
  // the first chamber (U.S. House) gets the full-width button on top; the rest share the row below
  const chambers = Object.entries(data.enacted).map(([k, c]) => [k, c.label] as [View, string]);
  const views: [View, string][] = [chambers[0], ["precincts", "Precincts"], ...chambers.slice(1)];
  for (const [key, label] of views) {
    const b = document.createElement("button");
    if (key === chambers[0][0]) b.classList.add("wide");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.view = key;
    b.textContent = label;
    b.addEventListener("click", () => setView(key));
    box.appendChild(b);
  }
}

function buildLegend() {
  const ticks = [0.2, 0.35, 0.5, 0.65, 0.8];
  $("legend").innerHTML = `
    <div class="legend-bar" style="background:${legendGradientCss()}"></div>
    <div class="legend-ticks">${ticks
      .map((t) => `<span style="left:${((t - LEGEND_MIN) / (LEGEND_MAX - LEGEND_MIN)) * 100}%">${Math.round(t * 100)}%</span>`)
      .join("")}</div>
    <div class="legend-ends"><span>← more Trump</span><span>more Harris →</span></div>
`;
}

function buildFooter() {
  const loaded = STATE && data ? data : null;
  const sources = loaded ? [...new Set(Object.values(loaded.enacted).map((c) => c.source.split(",")[0]))] : [];
  const plans = loaded ? Object.values(loaded.enacted).map((c) => esc(c.plan.split(" (")[0])).join(", ") : "";
  $("footer").innerHTML = `
    <p><strong>Data</strong></p>
    <p>Precinct results and boundaries: <a href="https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html" target="_blank" rel="noopener">The New York Times, 2024 Precinct-Level Election Results</a>.
      Provided under the <a href="https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE" target="_blank" rel="noopener">NYT Computational Use of Data Agreement (Non-Commercial)</a>;
      any reuse of this data must credit The New York Times and follow those terms.</p>
    <p>Population: U.S. Census Bureau, 2020 Census (TIGER/Line blocks).</p>
    <p>Statewide results and electoral votes: <a href="https://www.fec.gov/introduction-campaign-finance/election-results-and-voting-information/" target="_blank" rel="noopener">Federal Election Commission, Official 2024 Presidential General Election Results</a>.
      State outlines: U.S. Census Bureau cartographic boundary files (2024).</p>
    ${loaded ? `<p>District plans (${esc(loaded.precincts.name)}): ${sources.map(esc).join("; ")} (${plans}).</p>` : ""}
    <p>Random plans: ReCom chains generated with <a href="https://github.com/mggg/GerryChain" target="_blank" rel="noopener">GerryChain</a> or <a href="https://github.com/mggg/frcw.rs" target="_blank" rel="noopener">RustReCom</a> (MGGG Redistricting Lab).</p>
    <p><strong>Methods</strong></p>
    <p>All results use the 2024 two-party presidential vote (Harris vs. Trump). Enacted districts are rebuilt from
      whole precincts, so their populations differ slightly from the official plans. Random plans are ReCom ensembles
      that require only contiguity and equal population; they ignore county-split limits, Voting Rights Act districts
      and other state rules. Optimized plans are the best a search found, not proven optima.</p>
    <p>Basemap: <a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> © <a href="https://openmaptiles.org" target="_blank" rel="noopener">OpenMapTiles</a>, data © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>.</p>
    <p class="muted">Personal, non-commercial project.</p>`;
}

main().catch((err) => {
  $("title").textContent = "Failed to load";
  $("subtitle").textContent = String(err);
  console.error(err);
});
