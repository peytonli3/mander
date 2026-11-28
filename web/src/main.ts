import { Map as MLMap, NavigationControl, addProtocol, setWorkerUrl } from "maplibre-gl";
import type { AddLayerObject, MapLayerMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { Protocol } from "pmtiles";
import "./style.css";
import { DEM, LEGEND_MAX, LEGEND_MIN, REP, legendGradientCss, shareColorExpression } from "./colors";
import { dataUrl, loadState, precinctShares, statewideShare } from "./data";
import type { StateData } from "./data";
import { histogramSvg, loadEnsemble, percentileOfPlan, planAssignment, planAtPercentile } from "./ensemble";
import type { Ensemble, EnsembleStats } from "./ensemble";
import { OPT_KINDS, choiceLabel, findPlan, floorLevels, loadOptimized, optAssignment } from "./optimized";
import type { OptChoice, OptEntry, Optimized } from "./optimized";
import { COMPETITIVE_HI, COMPETITIVE_LO, evaluatePlan, makeContext, median, percentileOf } from "./metrics";
import type { PlanContext, PlanResult } from "./metrics";

// MapLibre 6 loads its worker from a separate module; let Vite serve/bundle it.
setWorkerUrl(workerUrl);
const protocol = new Protocol();
addProtocol("pmtiles", protocol.tile);

const STATE = (new URLSearchParams(location.search).get("state") ?? "NC").toUpperCase();
const SRC = "state";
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
  ctx = makeContext(data);
  shares0 = precinctShares(p, 0);
  shares = shares0;
  for (const k of Object.keys(data.enacted)) {
    planMode[k] = "enacted";
    planPct[k] = 50;
    optChoice[k] = { kind: "gerrymander", target: "rep", margin: 0, county: false, floorIndex: 0 };
  }

  buildViewButtons();
  buildLegend();
  buildFooter();
  wireControls();

  const [w, s, e, n] = p.bbox;
  map = new MLMap({ container: "map", style: BASEMAP, bounds: [w, s, e, n], fitBoundsOptions: { padding: 24 } });
  map.addControl(new NavigationControl({ showCompass: false }), "top-right");
  if (import.meta.env.DEV) Object.assign(window, { __map: map, __data: data });
  map.on("load", () => {
    addLayers();
    setView(view);
  });
}

function wireControls() {
  const slider = $<HTMLInputElement>("swing");
  slider.addEventListener("input", () => {
    // the slider is a margin swing (Harris minus Trump, in points); a margin swing of m points
    // moves each precinct's two-party Harris share by m/2 points
    swing = Number(slider.value) / 200;
    recompute();
  });
  $("swing-reset").addEventListener("click", () => {
    slider.value = "0";
    swing = 0;
    recompute();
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
      refreshPlan();
    });
    kinds.appendChild(b);
  }
  $<HTMLInputElement>("pp-floor").addEventListener("input", (e) => {
    optChoice[view].floorIndex = Number((e.target as HTMLInputElement).value);
    refreshPlan();
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#margin-buttons button")) {
    b.addEventListener("click", () => { optChoice[view].margin = Number(b.dataset.margin); refreshPlan(); });
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#county-buttons button")) {
    b.addEventListener("click", () => {
      const c = optChoice[view];
      c.county = b.dataset.county === "1";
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
  map.on("mousemove", "precinct-fill", onHover);
  map.on("mouseleave", "precinct-fill", clearHover);
}

// ------------------------------------------------------------------ plan selection

function setView(v: View) {
  view = v;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === v));
  }
  if (!map?.getSource(SRC)) return; // map not ready; the load handler calls setView again
  $("plan-section").hidden = v === "precincts";
  ensemble = null;
  optimized = null;
  refreshPlan();
  if (v !== "precincts") {
    loadOptimized(STATE, v)
      .then((o) => {
        if (view !== v) return;
        optimized = o;
        refreshPlan();
      })
      .catch((err) => {
        console.error(err);
        $("opt-note").textContent = `Could not load optimized plans: ${err}`;
      });
    loadEnsemble(STATE, v)
      .then((e) => {
        if (view !== v) return;
        ensemble = e;
        refreshPlan();
      })
      .catch((err) => {
        console.error(err);
        $("metrics-info").textContent = ` (could not load random plans: ${err})`;
      });
  }
}

/** The assignment currently on the map (null in precinct view). */
function currentAssignment(): ArrayLike<number> | null {
  if (view === "precincts") return null;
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
      let v = result && assign ? result.share[assign[i]] : shares[i];
      if (Number.isNaN(v)) v = -1;
      if (v !== shownValue[i]) {
        shownValue[i] = v;
        map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { v });
      }
    }
  }
  $("swing-label").textContent =
    swing === 0 ? "none" : swing > 0 ? `D +${(swing * 200).toFixed(1)} margin` : `R +${(-swing * 200).toFixed(1)} margin`;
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

/** Big Democratic vs Republican seat numbers for the plan on the map (at the current swing). */
function renderSeatHero(seats: number) {
  if (!result) {
    $("seat-hero").innerHTML = "";
    return;
  }
  const d = result.demSeats, r = seats - d;
  const which = planMode[view] === "ensemble" && ensembleIndex >= 0 ? `Random plan #${ensembleIndex + 1}`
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
  $("opt-note").innerHTML = `${line} ${info(tip, "About optimized plans")}`;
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
    const which = !isCurrent ? "enacted"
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
  if (assign && result) {
    const ch = data.enacted[view];
    const d = assign[pid];
    setHighlight(districtEdges.get(d) ?? []);
    setHoverPrecinct(null);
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
  const sources = [...new Set(Object.values(data.enacted).map((c) => c.source.split(",")[0]))];
  const plans = Object.values(data.enacted).map((c) => esc(c.plan.split(" (")[0])).join(", ");
  $("footer").innerHTML = `
    <p><strong>Data</strong></p>
    <p>Precinct results and boundaries: <a href="https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html" target="_blank" rel="noopener">The New York Times, 2024 Precinct-Level Election Results</a>.
      Provided under the <a href="https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE" target="_blank" rel="noopener">NYT Computational Use of Data Agreement (Non-Commercial)</a>;
      any reuse of this data must credit The New York Times and follow those terms.</p>
    <p>Population: U.S. Census Bureau, 2020 Census (TIGER/Line blocks).</p>
    <p>District plans: ${sources.map(esc).join("; ")} (${plans}).</p>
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
