import { Map as MLMap, NavigationControl, addProtocol, setWorkerUrl } from "maplibre-gl";
import type { AddLayerObject, MapLayerMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";
import "./style.css";
import { DEM, LEGEND_MAX, LEGEND_MIN, REP, legendGradientCss, shareColorExpression } from "./colors";
import { dataUrl, districtStats, loadState, precinctShares, statewideShare } from "./data";
import type { DistrictStats, StateData } from "./data";

// MapLibre 6 loads its worker from a separate module; let Vite serve/bundle it.
setWorkerUrl(workerUrl);
const protocol = new Protocol();
addProtocol("pmtiles", protocol.tile);

const STATE = (new URLSearchParams(location.search).get("state") ?? "NC").toUpperCase();
const SRC = "state";
const BASEMAP = "https://tiles.openfreemap.org/styles/positron";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;
const int = (x: number) => Math.round(x).toLocaleString("en-US");
const signedPct = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%`;

type View = "precincts" | string; // "precincts" or a chamber key

let data: StateData;
let map: MLMap;
let view: View = "precincts";
let swing = 0; // fraction
let shares: Float64Array;
let stats: DistrictStats | null = null;

// feature-state caches so we only touch what changed
let shownValue: Float64Array;
let edgeCut: Uint8Array;
let districtEdges = new Map<number, number[]>();
let highlighted: number[] = [];
let hoverPid: number | null = null;
let nTileEdges = 0;

async function main() {
  data = await loadState(STATE);
  const p = data.precincts;
  document.title = `${p.name} — redistricting simulator`;
  $("title").textContent = p.name;
  $("subtitle").textContent = `2024 presidential results · ${p.n.toLocaleString()} precincts`;
  shownValue = new Float64Array(p.n).fill(NaN);
  nTileEdges = data.graph.filter((e) => e[2] > 0).length; // tiles hold real (non-synthetic) edges
  edgeCut = new Uint8Array(nTileEdges);

  buildViewButtons();
  buildLegend();
  buildFooter();
  const slider = $<HTMLInputElement>("swing");
  slider.addEventListener("input", () => {
    swing = Number(slider.value) / 100;
    recompute();
  });
  $("swing-reset").addEventListener("click", () => {
    slider.value = "0";
    swing = 0;
    recompute();
  });

  const [w, s, e, n] = p.bbox;
  map = new MLMap({
    container: "map",
    style: BASEMAP,
    bounds: [w, s, e, n],
    fitBoundsOptions: { padding: 24 },
  });
  map.addControl(new NavigationControl({ showCompass: false }), "top-right");
  if (import.meta.env.DEV) Object.assign(window, { __map: map, __data: data });
  map.on("load", () => {
    addLayers();
    recompute();
    setView(view);
  });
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
  const layers: AddLayerObject[] = [
    {
      id: "precinct-fill",
      type: "fill",
      source: SRC,
      "source-layer": "precincts",
      paint: { "fill-color": shareColorExpression("v") as never, "fill-opacity": 0.82 },
    },
    {
      id: "precinct-lines",
      type: "line",
      source: SRC,
      "source-layer": "precincts",
      paint: {
        "line-color": "#ffffff",
        "line-width": 0.5,
        "line-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.6],
      },
    },
    {
      id: "district-lines",
      type: "line",
      source: SRC,
      "source-layer": "edges",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": "#1f1f1f",
        "line-opacity": ["case", ["boolean", ["feature-state", "cut"], false], 1, 0],
        "line-width": [
          "interpolate", ["linear"], ["zoom"],
          5, ["case", ["boolean", ["feature-state", "hl"], false], 3, 0.9],
          10, ["case", ["boolean", ["feature-state", "hl"], false], 4.5, 2],
        ],
      },
    },
    {
      id: "state-outline",
      type: "line",
      source: SRC,
      "source-layer": "outline",
      paint: { "line-color": "#1f1f1f", "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 10, 2] },
    },
    {
      id: "precinct-hover",
      type: "line",
      source: SRC,
      "source-layer": "precincts",
      paint: {
        "line-color": "#1f1f1f",
        "line-width": 2.5,
        "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0],
      },
    },
  ];
  for (const l of layers) map.addLayer(l, firstSymbol);

  map.on("mousemove", "precinct-fill", onHover);
  map.on("mouseleave", "precinct-fill", clearHover);
}

// ------------------------------------------------------------------ state updates

function setView(v: View) {
  view = v;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === v));
  }
  if (!map?.getSource(SRC)) return; // map not ready; the load handler calls setView again
  const ch = v === "precincts" ? null : data.enacted[v];
  // district lines: an edge is drawn when its two precincts are in different districts
  districtEdges = new Map();
  data.graph.forEach(([a, b], i) => {
    if (i >= nTileEdges) return;
    const cut = ch ? ch.district[a] !== ch.district[b] : false;
    if (cut !== Boolean(edgeCut[i])) {
      edgeCut[i] = cut ? 1 : 0;
      map.setFeatureState({ source: SRC, sourceLayer: "edges", id: i }, { cut });
    }
    if (cut && ch) {
      for (const d of [ch.district[a], ch.district[b]]) {
        if (!districtEdges.has(d)) districtEdges.set(d, []);
        districtEdges.get(d)!.push(i);
      }
    }
  });
  $("plan-note").innerHTML = ch
    ? `<strong>${esc(ch.plan)}</strong>, enacted ${esc(ch.enacted)}. ` +
      `Each precinct is assigned to the district holding most of its residents, so district populations ` +
      `differ slightly from the official plan.`
    : `Color shows each precinct's two-party Harris share. Pick a chamber to see its enacted districts.`;
  clearHover();
  recompute();
}

function recompute() {
  const p = data.precincts;
  shares = precinctShares(p, swing);
  const ch = view === "precincts" ? null : data.enacted[view];
  stats = ch ? districtStats(p, ch.district, ch.seats, shares) : null;
  if (map?.getSource(SRC)) {
    for (let i = 0; i < p.n; i++) {
      let v = stats && ch ? stats.share[ch.district[i]] : shares[i];
      if (Number.isNaN(v)) v = -1;
      if (v !== shownValue[i]) {
        shownValue[i] = v;
        map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { v });
      }
    }
  }
  $("swing-label").textContent =
    swing === 0 ? "none" : swing > 0 ? `D +${(swing * 100).toFixed(1)} pts` : `R +${(-swing * 100).toFixed(1)} pts`;
  renderSummary();
}

function renderSummary() {
  const p = data.precincts;
  const state = statewideShare(p, shares);
  const rows = Object.entries(data.enacted).map(([key, ch]) => {
    const s = key === view && stats ? stats : districtStats(p, ch.district, ch.seats, shares);
    const d = s.demSeats, r = ch.seats - d;
    const dw = (d / ch.seats) * 100;
    return `
      <div class="seat-row${key === view ? " current" : ""}">
        <div class="seat-head"><span>${esc(ch.label)}</span>
          <span class="seat-nums"><span class="dot" style="background:${DEM}"></span>D ${d}
          <span class="dot" style="background:${REP}"></span>R ${r}
          <span class="muted">of ${ch.seats}</span></span></div>
        <div class="seat-bar" role="img" aria-label="${d} Democratic, ${r} Republican seats">
          ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
          ${r ? `<span style="width:${100 - dw}%;background:${REP}"></span>` : ""}
          <i class="majority" style="left:50%"></i>
        </div>
      </div>`;
  });
  $("summary").innerHTML =
    `<p class="statewide">Statewide two-party: Harris <strong>${pct(state)}</strong> · Trump <strong>${pct(1 - state)}</strong></p>` +
    rows.join("") +
    `<p class="note">Tick marks a majority. Seats are won by the higher two-party share.</p>`;
}

// ------------------------------------------------------------------ hover

function onHover(e: MapLayerMouseEvent) {
  const f = e.features?.[0];
  if (!f || typeof f.id !== "number") return;
  const pid = f.id;
  map.getCanvas().style.cursor = "default";
  const tip = $("tooltip");
  const ch = view === "precincts" ? null : data.enacted[view];
  if (ch && stats) {
    const d = ch.district[pid];
    setHighlight(districtEdges.get(d) ?? []);
    setHoverPrecinct(null);
    const share = stats.share[d];
    const dev = stats.pop[d] / stats.ideal - 1;
    const win = share > 0.5 ? "Harris (D)" : share < 0.5 ? "Trump (R)" : "Tie";
    tip.innerHTML = `
      <div class="tt-title">${esc(ch.label)} district ${d}</div>
      <div class="tt-grid">
        <span>Winner</span><strong>${win}</strong>
        <span>Harris share</span><span>${pct(share)} <span class="muted">(Trump ${pct(1 - share)})</span></span>
        <span>Population</span><span>${int(stats.pop[d])}</span>
        <span>Deviation</span><span>${signedPct(dev)} <span class="muted">from ${int(stats.ideal)}</span></span>
      </div>`;
  } else {
    setHighlight([]);
    setHoverPrecinct(pid);
    const p = data.precincts;
    const share = shares[pid];
    const county = p.county_names[p.county[pid]] ?? p.county[pid];
    const name = p.geoid[pid].split("-").slice(1).join("-");
    tip.innerHTML = `
      <div class="tt-title">${esc(county)} · precinct ${esc(name)}</div>
      <div class="tt-grid">
        <span>Harris share</span><span>${Number.isNaN(share) ? "no votes" : pct(share)}${swing ? ' <span class="muted">(with swing)</span>' : ""}</span>
        <span>Votes</span><span>Harris ${int(p.dem[pid])} · Trump ${int(p.rep[pid])}</span>
        <span>Total votes</span><span>${int(p.total[pid])}</span>
        <span>Population</span><span>${int(p.pop[pid])}</span>
      </div>`;
  }
  tip.hidden = false;
  const box = $("map").getBoundingClientRect();
  const x = box.left + e.point.x, y = box.top + e.point.y;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${x + 16 + tw > window.innerWidth ? x - tw - 16 : x + 16}px`;
  tip.style.top = `${Math.min(y + 16, window.innerHeight - th - 8)}px`;
}

function clearHover() {
  $("tooltip").hidden = true;
  setHighlight([]);
  setHoverPrecinct(null);
  if (map) map.getCanvas().style.cursor = "";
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

// ------------------------------------------------------------------ static UI

function buildViewButtons() {
  const box = $("view-buttons");
  const views: [View, string][] = [["precincts", "Precincts"], ...Object.entries(data.enacted).map(([k, c]) => [k, c.label] as [View, string])];
  for (const [key, label] of views) {
    const b = document.createElement("button");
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
    <p class="note">Values beyond 20% / 80% use the end colors. Gray: no votes.</p>`;
}

function buildFooter() {
  const sources = [...new Set(Object.values(data.enacted).map((c) => c.source.split(",")[0]))];
  const plans = Object.values(data.enacted).map((c) => esc(c.plan.split(" (")[0])).join(", ");
  $("footer").innerHTML = `
    <p><strong>Data</strong></p>
    <p>Precinct results and boundaries: <a href="https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html" target="_blank" rel="noopener">The New York Times, 2024 Precinct-Level Election Results</a>.
      Provided under the <a href="https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE" target="_blank" rel="noopener">NYT Computational Use of Data Agreement (Non-Commercial)</a>;
      any reuse of this data must credit The New York Times and follow those terms.</p>
    <p>Population: U.S. Census Bureau, 2020 Census (TIGER/Line blocks).</p>
    <p>District plans: ${sources.map(esc).join("; ")} (${plans}).</p>
    <p>Basemap: <a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> © <a href="https://openmaptiles.org" target="_blank" rel="noopener">OpenMapTiles</a>, data © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>.</p>
    <p class="muted">Personal, non-commercial project.</p>`;
}

main().catch((err) => {
  $("title").textContent = "Failed to load";
  $("subtitle").textContent = String(err);
  console.error(err);
});
