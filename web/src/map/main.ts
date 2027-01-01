import { Map as MLMap, Marker, NavigationControl, setWorkerUrl } from "maplibre-gl";
import type { AddLayerObject, MapLayerMouseEvent } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { EXPORT_FORMATS, type ExportFormat } from "./exportformats";
import "./style.css";
import { DEM, TIED, DEM_BLUE, DEM_LETTER, IND_GOLD, DEM_WORD, LEGEND_MAX, presShareColorExpression, setOpponent, LEGEND_MIN, NO_DATA, REP, encodeShift, legendGradientCss, marginShift, shareColor, shareColorExpression, thirdValue, swingColorExpression, resultColorExpression, gradeColorExpression } from "../shared/colors";
import { type Districts, contestRows, contestShare, districtShare, flatText, loadResults, resultValue, tally, winners, type CountyRace, countyRows, loadCounties, partyVotes, raceColors, swungCounty, swungDistricts, countyVotes, districtVotes } from "./results2026";
import { type Demographics, type Extra, type ExtraData, type Group, EXTRAS, extraCode, GROUP_LABELS, RURAL_HEX, URBAN_HEX, isPacked, loadExtra, LARGEST_COLORS, LARGEST_ORDER, SELECTABLE, largestCode, demoRow, districtShares, groupColorExpression, groupCount,
  groupShare, loadDemographics } from "./demographics";
import { mapMaker } from "./mapmakers";
import { LOGO, SITE } from "../shared/brand";
import { firstVisit, startTour, type TourPage } from "./tour";
import { tileSource } from "../shared/tiles";
import { DATA_QS, TRIAL, TRIAL_DATA, dataUrl, getJSON, tryJSON, loadState, precinctShares, statewideShare } from "../shared/data";
import type { ElectionMeta, ElectionVotes, Precincts, StateData } from "../shared/data";
import { histogramSvg, loadEnsemble, loadPlans, percentileOfPlan, planAssignment, planAtPercentile } from "./ensemble";
import type { Ensemble, EnsembleStats } from "./ensemble";
import { speedUpFeatureState } from "./faststate";
import { precinctLineOpacity, COARSE_ZOOM, DEFAULT_NAT, National } from "./national";
import { type Found, type SearchBox, addSearch } from "./search";
import { type StateScore, type StateScores, loadScores, scoreOf, scoreValue, seatValue } from "./statescores";
import { type GerryScore, gerryGrade, gerryParty, gerryScore } from "../shared/gerryscore";
import { type RankRanges, districtOrderSvg, orderPlans, rangesOf, rankRanges, rankText } from "./districtorder";
import { ordinal } from "../shared/ordinal";
import { marginHistogram } from "./marginhist";
import { type CountyPart, DistrictFocus, type FocusSpec } from "./focus";
import type { NatSetting, NatYear, SeatRow } from "./national";
import { COUNTY_KINDS, OPT_KINDS, POWER_MARGIN, choiceLabel, findPlan, findPlans, floorLevels, forgetOptimized, gerryEntry, loadOptPlans, loadOptimized, optAssignment } from "./optimized";
import type { OptChoice, OptEntry, Optimized } from "./optimized";
import { powerScorer } from "../shared/power";
import { dhondt, evenReps, membersOf, planReps } from "../shared/members";
import { CUSHION, DEFAULT_TIDY, capped, compareKeys, evaluatePlan, evenness, isTied, gerryKey, withReps, makeContext, median, percentileOf, waterCrossings, winChance } from "../shared/metrics";
import type { GerryKey, PlanContext, PlanResult, TidyWeights } from "../shared/metrics";
import { COMPETITIVE_NEAR, COMPETITIVE_SEAT_WEIGHT, GROUP_COLS, type SymTarget, competitiveRaw, competitiveValue, minorityValue, proportionalValue, tidyParts, typicalRaw, typicalValue } from "../shared/fairscore";
import { DISTRICT_PALETTE, Drawing, UNASSIGNED_COLOR, adjacency, b64url, colorDistricts, decodePlan, encodePlan, unb64url } from "./draw";
import { packPlan, unpackPlan, type CodeData } from "./plancode";
import type { Adjacency, PlanFile } from "./draw";
import { unfold, wireFolds } from "./folds";
import { dropHistory, keepHistory, readHistory } from "./history";
import { isOld, oldCode, stampOf, toToday } from "./versions";
import { type DistrictCsv, planFromCsv, readDistrictCsv } from "./importplan";
import type { OptInput, OptMessage } from "../optimizer/optimize.worker";
import { graphArrays } from "../optimizer/units";
import { STATE_POP, apportion } from "../shared/apportion";
import { CUSTOM, MAX_HOUSE, MAX_SEATS, MAX_TOL, MIN_TOL, type MyMap, type NatMap, deleteNatMap, myMaps, natEntry, natMap, natMaps, natSeats, natTotal, newId, seatsFor, writeMyMaps, writeNatMaps } from "./mymaps";

// MapLibre 6 loads its worker from a separate module; let Vite serve/bundle it.
setWorkerUrl(workerUrl);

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
  return Math.min(3, Math.floor(-Math.log10(gap)) + 2);
};
/** Two-party margin from a Harris share, e.g. "D+3.2" / "R+0.45": 1 decimal, 2 under 1 point, 3 under 0.1;
 *  truncated, never rounded up. */
const marginLabel = (share: number) => isTied(share) ? "Tied" : partyPts((2 * share - 1) * 100);
const winnerColor = (share: number) => isTied(share) ? TIED : share > 0.5 ? DEM : REP;
/** The same in the leading party's color, darker for safer seats and as heavy as the hover box's title. The map's scale
 *  from its 20-point shade (a tie) to its darkest (60 points and over): the paler shades can't be read as text on white. */
const marginHtml = (share: number) => {
  if (isTied(share)) return `<span style="color:${TIED};font-weight:600">Tied</span>`;
  const off = 0.1 + (Math.min(0.3, Math.abs(share - 0.5)) * 2) / 3;
  return `<span style="color:${shareColor(share >= 0.5 ? 0.5 + off : 0.5 - off)};font-weight:600">${marginLabel(share)}</span>`;
};
/** Points (margin, or a shift in margin) with the margin rule's decimals: 1, 2 under 1 point, 3 under 0.1; truncated
 *  toward zero, so "D+20.0" always means at least 20 points (thresholds like +20 are exact). */
const ptsAbs = (m: number) => {
  const a = Math.abs(m), d = a >= 1 ? 1 : a >= 0.1 ? 2 : 3, f = 10 ** d;
  return (Math.floor(a * f + 1e-9) / f).toFixed(d);
};
const partyPts = (m: number) => `${m >= 0 ? DEM_LETTER : "R"}+${ptsAbs(m)}`;
const pct = (x: number, digits = 1) => `${(x * 100).toFixed(digits)}%`;
const int = (x: number) => Math.round(x).toLocaleString("en-US");
const signedPct = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}%`;

type View = "precincts" | "counties" | string; // "precincts", "counties" or a chamber key
/** Views that show results, not a plan: precincts, or the same precincts colored by their county. */
const isRaw = (v: View) => v === "precincts" || v === "counties";
type PlanMode = "enacted" | "ensemble" | "optimized" | "mine"; // mine: the visitor's own drawing or saved map

/** Per chamber: which of the decade's other maps is shown in the enacted plan's place: "" the current
 *  one, "before" the one before the state's mid-decade redraw (2026-12-15), else the id of one of `others`. */
const earlierPick: Record<string, string> = {};
interface EarlierMap { id: string; label: string; note: string; plan: string; enacted: string; source: string; district: number[] }
const earlierMaps = (v: View): EarlierMap[] => {
  const c = data.enacted[v];
  if (!c) return [];
  return [...(c.before ? [{ id: "before", label: beforeYears(v), note: "used in 2024", ...c.before }] : []), ...(c.others ?? [])];
};
const earlierShown = (v: View): EarlierMap | null =>
  (earlierPick[v] && planMode[v] === "enacted" && earlierMaps(v).find((x) => x.id === earlierPick[v])) || null;
/** Who won each current U.S. House district in November 2026 (pipeline/site/results_2026.py), by state. */
let houseWinners: Record<string, [string, string][]> = {};
void import("./house2026.json").then((m) => { houseWinners = m.default as unknown as typeof houseWinners; });
const winnerRow = (state: string, d: number) => {
  const w = houseWinners[state]?.[d - 1];
  return w ? `<span>Elected in 2026</span><span>${esc(w[0])} (${w[1]})</span>` : "";
};
/** The November 2026 results by district, only on a chamber's current enacted map: offered in Shown while
 *  that map is on screen; any other map goes back to the votes before. results: the state's, by chamber ("legislature:house" where
 *  both chambers use one map); resultsKey: the one shown. */
const RESULTS = "results:";
let results: Record<string, Districts> = {};
let resultsKey: string | null = null;
let usResults = false, usResultsData: Record<string, Districts> = {};
const resultKeys = (): string[] => drawing || mode !== "state" || isRaw(view) || planMode[view] !== "enacted" || earlierShown(view) ? []
  : Object.keys(results).filter((k) => k.split(":")[0] === view);
const resultsLabel = (k: string) => k === "congress" ? "U.S. House 2026"
  : k.includes(":") ? `${STATE} ${k.endsWith("senate") ? "Senate" : "House"} 2026` : `${data.enacted[k].label} 2026`;
/** The results shown, after the swing. */
const swungCache = new Map<Districts, { swing: number; ds: Districts }>();
function withSwing(ds: Districts): Districts {
  let c = swungCache.get(ds);
  if (!c || c.swing !== swing) swungCache.set(ds, c = { swing, ds: swungDistricts(ds, swing) });
  return c.ds;
}
const shownResults = (): Districts | null => (resultsKey ? withSwing(results[resultsKey]) : null);
const usShown = (abbr: string): Districts => (usResultsData[abbr] ? withSwing(usResultsData[abbr]) : {});
const swingNote = () => (swing ? `<div class="muted tt-note">Estimated with ${$("swing-label").textContent}</div>` : "");
/** The votes in all of the races shown, in the floating box. */
function resultsVote(title: string, ds: Districts[]): string {
  const v = partyVotes(ds);
  return `<div class="statewide"><div class="statewide-h">${esc(title)}${swing ? " (with swing)" : ""}</div>` +
    voteRows(v.dem, v.rep, v.total, false, false, { dem: "Democrats", rep: "Republicans", letter: "D", color: DEM_BLUE }) + `</div>`;
}

/** The results' entries in Shown, after the elections. */
function syncResultsMenu(keys: string[]) {
  const races = [...swingRaces.filter(([x]) => !x.startsWith(RESULTS)), ...keys.map((k): [string, string] => [RESULTS + k, resultsLabel(k)])];
  if (races.map((x) => x[0]).join() !== swingRaces.map((x) => x[0]).join()) { swingRaces = races; renderSwingPair(); }
  const sel = $<HTMLSelectElement>("election"), have = [...sel.querySelectorAll<HTMLOptionElement>(`option[value^="${RESULTS}"]`)];
  if (have.map((o) => o.value.slice(RESULTS.length)).join() === keys.join()) return;
  for (const o of have) o.remove();
  const box = sel.querySelector("optgroup"), swingOpt = sel.querySelector(`option[value="${SWING_ID}"]`);
  for (const k of keys) box?.insertBefore(new Option(resultsLabel(k), RESULTS + k), swingOpt);
}

/** Results on (a chamber's key) or off, without repainting. */
function putResults(k: string | null) {
  resultsKey = k;
  showSlider(!(mode === "us" ? usSwing || usShift : swingFrom));
}

/** Swing maps with a 2026 result on one side: the pair's two sides that are results. */
const pairResults = () => [swingPair.from, swingPair.to].filter((x) => x.startsWith(RESULTS));
/** The pair without results: President 2024 in their place; false if that leaves the same election on both sides. */
function pairWithout(): boolean {
  const plain = (x: string) => (x.startsWith(RESULTS) ? BASE_ELECTION : x);
  swingPair = { from: plain(swingPair.from), to: plain(swingPair.to) };
  if (swingPair.from !== swingPair.to) return true;
  swingPair = { from: "pres2020", to: BASE_ELECTION };
  return false;
}
/** A chamber's results as precinct votes that add up to each district's two-party result (none for races without both parties). */
function resultPrecincts(k: string): { dem: number[]; rep: number[] } {
  const [v, p, ds] = [k.split(":")[0], data.precincts, results[k]], a = data.enacted[v].district!, seats = data.enacted[v].seats;
  const w = new Float64Array(seats + 1), dem = new Array<number>(p.n).fill(0), rep = new Array<number>(p.n).fill(0);
  for (let i = 0; i < p.n; i++) w[a[i]] += p.dem[i] + p.rep[i];
  const votes = Array.from({ length: seats + 1 }, (_, d) => districtVotes(ds[d]));
  for (let i = 0; i < p.n; i++) {
    const d = a[i], x = w[d] > 0 ? (p.dem[i] + p.rep[i]) / w[d] : 0;
    if (d) { dem[i] = votes[d][0] * x; rep[i] = votes[d][1] * x; }
  }
  return { dem, rep };
}

const resultsFit = () => usView === "house" && natSetting.plan === "enacted";
/** National screen: the 2026 U.S. House results on or off. */
async function setUsResults(on: boolean, redraw = true, shift = false) {
  if (on) {
    usResultsData = (await loadResults("US")) as unknown as Record<string, Districts>;
    if (mode !== "us" || !resultsFit() || !Object.keys(usResultsData).length) return;
    if (usSwing) setUsSwing(false, false);
    if (colorGroup) setUsGroup(null);
  }
  const y: NatYear = shift && [swingPair.from, swingPair.to].includes("pres2020") ? 2020 : 2024, reload = on && shift && y !== usYear;
  usResults = on;
  usShift = on && shift;
  if (reload) { usYear = y; candNames = usCandidates(); nat.setYear(y); applyUsYear(); }
  nat.setResults(!on ? null : shift ? (a, d, dem, rep) => usShiftValue(a, d, dem, rep) : (a, d) => resultValue(usShown(a)[d]), usShift);
  putResults(null);
  renderSwingPair();
  if (!redraw) return;
  $<HTMLSelectElement>("election").value = usShift ? SWING_ID : on ? `${RESULTS}congress` : `pres${usYear}`;
  $("subtitle").textContent = usShift ? `Shift, ${raceLabel(swingPair.from)} → ${raceLabel(swingPair.to)}` : on ? "2026 U.S. House results" : `${usYear} presidential results`;
  map.setPaintProperty("us-fill", "fill-color", (usShift ? swingColorExpression("v") : on ? resultColorExpression("v") : presShareColorExpression("v")) as never);
  recomputeUS();
  if (reload) setUsView(usView); else renderUsPanel(); // (the other year's votes are read)
}

/** National swing maps with the 2026 House on one side: the pair's votes of a district, From then To; null without both parties. */
let usShift = false;
const usToResults = () => swingPair.to.startsWith(RESULTS);
function usShiftVotes(abbr: string, d: number, dem: number, rep: number): [number, number, number, number] | null {
  const [a, b] = districtVotes(usResultsData[abbr]?.[d]);
  return !(a + b > 0) || !(dem + rep > 0) ? null : usToResults() ? [dem, rep, a, b] : [a, b, dem, rep];
}
function usShiftValue(abbr: string, d: number, dem: number, rep: number): number {
  const v = usShiftVotes(abbr, d, dem, rep);
  return v ? encodeShift(marginShift(...v)) : -1;
}
/** A district's hover there: the To side's votes, then the shift. */
function usShiftRows(abbr: string, d: number, dem: number, rep: number): string {
  const v = usShiftVotes(abbr, d, dem, rep);
  return (usToResults() ? contestRows(usResultsData[abbr]?.[d], esc) : voteRows(dem, rep, dem + rep, false, false)) + (v ? `<div class="tt-grid">${swingRowsHtml(...v)}</div>` : "");
}
/** The national swing map for the pair picked. */
function showUsSwing() {
  if (pairResults().length && resultsFit()) {
    if (!["pres2020", BASE_ELECTION].some((x) => x === swingPair.from || x === swingPair.to)) swingPair = { from: BASE_ELECTION, to: `${RESULTS}congress` };
    void setUsResults(true, true, true);
    return;
  }
  if (usResults) void setUsResults(false, false);
  if (pairResults().length) pairWithout();
  setUsSwing(true);
}

/** The seats won, in the panel: the two counts, the bar, seats not up, and the closest races (rows). */
function resultsSummary(ds: Districts[], notUp: number): string {
  const t = ds.map(tally).reduce((a, b) => ({ dem: a.dem + b.dem, rep: a.rep + b.rep, other: a.other + b.other, undecided: a.undecided + b.undecided }));
  const n = t.dem + t.rep + t.other + t.undecided, w = (x: number, c: string) => x ? `<span style="width:${(100 * x) / n}%;background:${c}"></span>` : "";
  return `<div class="hero-row" role="img" aria-label="${t.dem} Democratic and ${t.rep} Republican seats won of ${n}">
      <div class="hero dem"><span class="hero-num" style="color:${DEM_BLUE}">${t.dem}</span><span class="hero-lbl">Democratic</span></div>
      <div class="hero-mid">${t.other ? `<b style="color:${IND_GOLD}">${t.other} other</b>` : ""}${t.undecided ? `<b style="color:${TIED}">${t.undecided} undecided</b>` : ""}${t.other || t.undecided ? "" : `of ${n} seats`}</div>
      <div class="hero rep"><span class="hero-num" style="color:${REP}">${t.rep}</span><span class="hero-lbl">Republican</span></div>
    </div>
    <div class="seat-bar hero-bar">${w(t.dem, DEM_BLUE)}${w(t.other, IND_GOLD)}${w(t.undecided, TIED)}${w(t.rep, REP)}<i class="majority" style="left:50%"></i></div>` +
    (notUp ? `<p class="muted results-note">${notUp} of ${notUp + Object.keys(ds[0]).length} districts not up in 2026.</p>` : "");
}

/** A state's ten closest Democrat-Republican races. */
function closestResults(ds: Districts): string {
  const rows = Object.entries(ds).flatMap(([d, ks]) => ks.map((k) => ({ d, t: k.t, s: contestShare(k) }))).filter((r) => !Number.isNaN(r.s))
    .sort((a, b) => Math.abs(a.s - 0.5) - Math.abs(b.s - 0.5)).slice(0, 10);
  return rows.length ? `<div class="close-races"><h3>Closest races</h3><div class="district-list">` + rows.map((r) =>
    `<div class="dist-row" data-d="${r.d}"><span>${r.d}${r.t ? ` <span class="muted">${esc(r.t)}</span>` : ""}</span><span>${marginHtml(r.s)}</span></div>`).join("") + `</div></div>` : "";
}

/** Its name in tables and legends: "2021–2023 map", "2022 map (struck down)". */
const earlierName = (e: EarlierMap) => {
  const [y, why] = e.label.split(", ");
  return `${y} map${why ? ` (${why})` : ""}`;
};
/** The earlier map's years: "2023–2025", from the year it was adopted to the year the state redrew it. */
const beforeYears = (v: View) => {
  const c = data.enacted[v];
  return `${String(c?.before?.enacted ?? "").slice(0, 4)}–${String(c?.enacted ?? "").slice(0, 4)}`;
};
/** The enacted plan shown for a chamber: the current one, or the one before the redraw. */
const enactedShown = (v: View) => earlierShown(v)?.district ?? data.enacted[v].district;
let data: StateData;
let map: MLMap;
let view: View = "precincts";
let swing = 0; // fraction
let shares: Float64Array;
let ctx: PlanContext;
let shares0: Float64Array; // zero swing, for comparisons with the (zero-swing) ensemble
// votes shown on the map, in hovers and seat counts: 2024 president (data.precincts) or an extra election;
// the metrics table, ensembles, optimizer and Draw comparisons always use 2024
const BASE_ELECTION = "pres2024";
let electionId = BASE_ELECTION;
let electionList: ElectionMeta[] = [];
// racial data (display only): the state's voting-age population by group, and the group coloring the map (null: votes)
let demo: Demographics | null = null;
let colorGroup: Group | null = null;
// the 2020 -> 2024 swing map: its "Shown" choice, and inside a state the 2020 votes it compares
// with (votes, seats and metrics stay 2024); usSwing: the national screen's
const SWING_ID = "swing:pres2020";
let swingFrom: { dem: number[]; rep: number[] } | null = null;
let swingTo: { dem: number[]; rep: number[] } | null = null; // the To side's votes where it is a 2026 result (else vp)
let usSwing = false;
// the swing map compares any two elections, From -> To; votes, seats and hovers follow To
let swingPair = { from: "pres2020", to: BASE_ELECTION };
/** The elections the From / To menus offer, in the Shown menu's order: [id, label]. */
let swingRaces: [string, string][] = [];
let linkSwing = false;
let swingPending = false; // (setElection for a swing map's To election: no district view redraw yet) // (a shared link's swing pair, for the state it opens)
const raceLabel = (id: string) => (swingRaces.find(([x]) => x === id)?.[1] ?? id).replace(/^U\.S\. /, "");
/** The pair as a presidential 2020 / 2024 one: 1 (2020 -> 2024), -1 (2024 -> 2020), 0 (anything else). */
const presPair = () => swingPair.from === "pres2020" && swingPair.to === BASE_ELECTION ? 1
  : swingPair.from === BASE_ELECTION && swingPair.to === "pres2020" ? -1 : 0;
/** What "Shown" holds inside a state (the swing map, else the election). */
const shownId = () => swingFrom ? SWING_ID : electionId;
const electionCache = new Map<string, ElectionVotes>();
let vp: Precincts;
let ctxView: PlanContext;
let sharesView0: Float64Array;
let candNames: { dem: string; rep: string; third?: string } = { dem: "Harris", rep: "Trump" };
let third: number[] | null = null; // the third candidate's votes in the race shown, by precinct (Montana's 2026 Senate race)
const thirdOf = (ids: Iterable<number>): number => { let t = 0; if (third) for (const i of ids) t += third[i]; return t; };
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
// borders drawn as district lines: the tile's precinct edges (graph edges with a shared border) and display-only
// borders through inland water; border k separates precincts bA[k] and bB[k] and is tile feature bId[k]
let bA = new Int32Array(0), bB = new Int32Array(0), bId = new Int32Array(0);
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
let incident: number[][] = []; // border indices (into bA/bB/bId) per precinct
let countyPids = new Map<string, number[]>();
let distColors: Int32Array = new Int32Array(0);
let shownColor = new Int32Array(0); // feature-state "c" cache
// clicking a district's "N pieces" warning: show only that district, each piece in its own color
let pieceFocus: number | null = null;
const PIECE_PALETTE = ["#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#17becf", "#e377c2", "#8c564b", "#bcbd22", "#000000"];
let pieceIds: number[] = []; // precincts holding a piece number (feature state "pc") while focused
let pieces: Int32Array = new Int32Array(0);
let pendingPlan: { state: string; chamber: string; code: string; old: boolean; seats: number; tol: number; reps: number; v?: string } | null = null; // from a shared link: #m= (plancode.ts), or the older #plan=
// optimizing a drawn plan (Web Worker)
// target: whose seats to protect ("none" = Unbiased: population and compactness only); margin: which seats count, as the
// site's settings (buttons removed 2026-12-09, back 2026-12-23: drawing a map for +5..+20 or In reach needs them)
const optSettings = { target: "none" as "dem" | "rep" | "none", margin: 0, floor: 0, county: false, effort: "light" as Effort }; // floor: index into the site's levels
// effort levels in place of run times: each stops when it stalls, at the latest at its ceiling
type Effort = "balance" | "light" | "medium" | "heavy"; // (balance: population only, 2026-12-25)
const EFFORT_CEILING: Record<Effort, number> = { balance: 60, light: 60, medium: 30, heavy: 120 }; // (medium 2 min and heavy 10 min until 2027-01-01)
/** Precinct centroids for the Heavy polish (x scaled by cos of the mean latitude; a missing one takes its neighbors'
 *  mean), per state; null if the file is missing. */
const xyCache = new Map<string, Float64Array | null>();
async function loadXY(code: string, adj: Adjacency): Promise<void> {
  const pts = await getJSON<([number, number] | null)[]>(dataUrl(code, "centroids.json")).catch(() => null);
  if (!pts) { xyCache.set(code, null); return; }
  const ok = pts.filter((q): q is [number, number] => !!q);
  const lat = ok.reduce((t, q) => t + q[1], 0) / Math.max(ok.length, 1), cx = Math.cos((lat * Math.PI) / 180);
  const xy = new Float64Array(2 * pts.length).fill(NaN);
  pts.forEach((q, i) => { if (q) { xy[2 * i] = q[0] * cx; xy[2 * i + 1] = q[1]; } });
  for (let round = 0; round < 50; round++) {
    let left = 0;
    for (let u = 0; u < pts.length; u++) {
      if (!Number.isNaN(xy[2 * u])) continue;
      let x = 0, y = 0, m = 0;
      for (let k = adj.start[u]; k < adj.start[u + 1]; k++) { const v = adj.nbr[k]; if (!Number.isNaN(xy[2 * v])) { x += xy[2 * v]; y += xy[2 * v + 1]; m++; } }
      if (m) { xy[2 * u] = x / m; xy[2 * u + 1] = y / m; } else left++;
    }
    if (!left) break;
  }
  for (let i = 0; i < xy.length; i++) if (Number.isNaN(xy[i])) xy[i] = i % 2 ? lat : (ok[0]?.[0] ?? 0) * cx;
  xyCache.set(code, xy);
}
let optWorkers: Worker[] | null = null; // one per parallel search while optimizing
let stopOptimizing: (() => void) | null = null; // Stop: end the searches now and keep the best maps reported so far
let optOriginal: Uint16Array | null = null;
let estimatedPids = new Set<number>(); // precincts whose votes are estimated

/** Display name of a precinct: the part of its id after the county code ("~k": part k of a split unit). */
function precinctName(pid: number): string {
  if (data.precincts.names) return data.precincts.names[pid];
  const id = data.precincts.geoid[pid];
  const base = id.includes("-") ? id.split("-").slice(1).join("-") : id;
  const [unit, part] = base.split("~");
  return part ? `${unit} (part ${part})` : unit;
}

/** Tooltip title: "Rockland city · Knox County" for named towns, "County · precinct X" otherwise. */
function unitTitle(_pid: number, county: string, name: string): string {
  return data.precincts.names ? `${esc(name)} · ${esc(county)}` : `${esc(county)} · precinct ${esc(name)}`;
}

/** Tooltip note for precincts whose votes are estimated. */
let estimatedTip = "Votes estimated by population.";
const estimatedNote = (pid: number) => estimatedPids.has(pid)
  ? `<div class="muted tt-note">${estimatedTip}</div>`
  : "";
let viewGen = 0; // bumps on every setView, so retries for a previous view stop
const RETRY_MS = 60_000;

// ------------------------------------------------------------------ national layer
interface UsState { abbr: string; name: string; fips: number; dem: number; rep: number; total: number;
  ev: number; ev_dem: number; ev_rep: number; built: boolean;
  // 2020 (FEC, 2020's own electoral votes); the fields above hold the shown year's, y24 keeps 2024's
  dem20: number; rep20: number; total20: number; ev20: number; ev_dem20: number; ev_rep20: number;
  // voting-age population by group, statewide (Census 2020 P.L. 94-171; display only)
  vap?: number; white?: number; hisp?: number; black?: number; asian?: number; native?: number; pacific?: number;
  extra?: ExtraData; // (the extra views' statewide sums, one-element lists: build_us.py, 2026-12-22)
  y24?: { dem: number; rep: number; total: number; ev: number; ev_dem: number; ev_rep: number } }

interface FC<P> { type: "FeatureCollection"; features: { type: "Feature"; id: number; properties: P; geometry: { type: string; coordinates: unknown } }[] }

let usStates: FC<UsState>;
let mode: "us" | "state" = "us";
type UsView = "house" | "statewide" | "precincts" | "counties";
let usView: UsView = "house";
let usYear: NatYear = 2024; // the national screen's presidential results
// Display settings carry between the national screen and states, every way (national -> state, state -> state,
// state -> national): the election shown, the group the map is colored by, and the map view.
// Updated when leaving the national screen or a state with precinct data; a state without precinct data leaves it as
// it was. Where the next screen lacks one (an election, a chamber), that part falls back as usual.
let keepShown: { election: string; group: Group | null; view: View | null; results?: boolean } = { election: BASE_ELECTION, group: null, view: null };
/** The national map view <-> a state's view. */
const stateViewFor = (v: typeof usView): View => v === "counties" ? "counties" : v === "house" || (v === "statewide" && usScores) ? "congress" : "precincts";
const usViewFor = (v: View): typeof usView | null => v === "counties" ? "counties" : v === "precincts" ? "precincts" : v === "congress" ? "house" : null;
/** House seats of a state: from today's apportionment (2024 electoral votes), whichever year's votes are shown. */
const houseSeats = (p: UsState) => (p.y24?.ev ?? p.ev) - 2;
// national precinct/county views: below it, hovering shows the whole state; from it, the unit itself -- the zoom where
// the zoomed-out county shapes give way to the detailed map (was 6.4; matched to that switch, 2026-12-04)
const NAT_DETAIL_ZOOM = COARSE_ZOOM;
let current: UsState | null = null; // the open state (built or not)
let enterToken = 0; // bumps on every navigation, so stale async loads are dropped
let usLit: number | null = null; // the hovered state (feature id)
let nat: National; // national view: each built state's own precincts, by one universal setting
let natSetting: NatSetting = { ...DEFAULT_NAT };
// Statewide totals, one map type at a time: each state by the parties' shares of its seats, or by its map's grade
let usScores = false; // picked in the view's menu (false: the presidential vote)
let scoresShown = false; // on the map now
let scoresBy: "seats" | "grade" = "seats"; // what colors the states
let scoresFile: StateScores | null = null;
let backToScores = false; // the open state was opened from it
const scoreSetting = (): NatSetting => (natSetting.plan === "mine" ? { ...natSetting, plan: "enacted" } : natSetting);
const stateScore = (abbr: string): StateScore | null => scoresFile && scoreOf(scoresFile, abbr, scoreSetting(), usYear, swing);
/** The states in the colors of their seats or grades, or back to what Shown says (a population view or a swing map: its own colors). */
function paintScores(on = mode === "us" && usView === "statewide" && usScores && !usSwing && !colorGroup) {
  if (on && !scoresFile) void loadScores().then((x) => { scoresFile = x; if (x && scoresShown) { recomputeUS(); renderUsPanel(); } });
  const was = scoresShown;
  scoresShown = on;
  if (!on && !was) return;
  $("subtitle").textContent = !on ? `${usYear} presidential results` : scoresBy === "seats" ? `U.S. House seats by state, ${usYear} votes` : "Gerrymander grades";
  map.setPaintProperty("us-fill", "fill-color", (on ? (scoresBy === "grade" ? gradeColorExpression("v") : presShareColorExpression("v"))
    : usSwing ? swingColorExpression("v") : colorGroup ? groupColorExpression("v", colorGroup) : presShareColorExpression("v")) as never);
  recomputeUS();
}
let natTip = false; // the tooltip shows a national-view district
let carryNat = false; // the state being opened takes the national view's setting
// the state being opened takes the previous state's setting (plan type and optimized setting), and a carried setting
// the new state doesn't have falls back: victory margin first, then compactness
let carryState: { mode: PlanMode; choice: OptChoice } | null = null;
let carryFallback = false;
let focus: DistrictFocus; // a clicked district's precincts as circles
const builtStates = () => usStates.features.filter((f) => f.properties.built).map((f) => f.properties.abbr);
let stateHandlersWired = false;

/** The state in the page's address, read while the map starts. */
let early: { code: string; data: Promise<StateData> } | null = null;

async function main() {
  const want0 = new URLSearchParams(location.search).get("state")?.toUpperCase();
  if (want0 && /^[A-Z]{2}$/.test(want0) && want0 !== "US") { early = { code: want0, data: loadState(want0) }; early.data.catch(() => {}); }
  // offline (the local page without wifi): no basemap, a plain background; everything else is local
  const blank = { version: 8 as const, sources: {}, layers: [{ id: "background", type: "background" as const, paint: { "background-color": "#f2f3f0" } }] };
  const basemap = fetch(BASEMAP, { signal: AbortSignal.timeout(4000) }).then((r) => (r.ok ? r.json() : blank)).catch(() => blank);
  let usExtra: Record<string, ExtraData> | null;
  [usStates, usExtra] = await Promise.all([
    getJSON<FC<UsState>>(dataUrl("US", "states.geojson")),
    // the extra views' statewide sums (build_us.py --add-extra; trial view: the trial build's)
    getJSON<Record<string, ExtraData>>(dataUrl("US", "states_extra.json")).catch(() => null),
  ]);
  for (const f of usStates.features) if (usExtra?.[f.properties.abbr]) f.properties.extra = usExtra[f.properties.abbr];
  if (TRIAL_DATA) {
    // a trial build (data/trial/index.json lists its states) opens those states even if not built for the site
    const codes = await getJSON<string[]>(new URL("data-trial/index.json", document.baseURI).href).catch((): string[] => []);
    for (const f of usStates.features) if (codes.includes(f.properties.abbr)) f.properties.built = true;
  }
  buildLegend();
  wireControls();
  wireDistrictList();
  wireDistrictOrder();
  wireDraw();
  if (import.meta.env.DEV) addEval();
  const m = location.hash.match(/^#(m|plan)=([A-Za-z0-9_]+)\.(?:(\d+)\.(\d+)\.(?:r(\d+)\.)?)?([A-Za-z0-9_-]+)(?:\.v([a-z0-9]+))?$/);
  const qs = new URLSearchParams(location.search).get("state")?.toUpperCase();
  if (!TRIAL && m?.[2] === CUSTOM && qs) { location.replace(`${location.pathname}?trial&state=${qs}${location.hash}`); return; } // (a custom map's link: only the trial draws them)
  const sq = new URLSearchParams(location.search).get("swing")?.split(","); // (a shared swing map: its pair)
  if (qs && sq?.length === 2 && sq[0] && sq[1] && sq[0] !== sq[1]) { swingPair = { from: sq[0], to: sq[1] }; linkSwing = true; }
  if (m && qs) pendingPlan = { state: qs, chamber: m[2], code: m[6], v: m[7], old: m[1] === "plan", seats: Number(m[3] ?? 0), tol: Number(m[4] ?? 0) / 1e4, reps: Number(m[5] ?? 0) };
  $("back").addEventListener("click", () => showUS());
  const homeUrl = TRIAL ? `./?${DATA_QS.slice(0, -1)}` : "./"; // (an easy way back to the main page)
  $("brand").innerHTML = `<a href="${homeUrl}">${LOGO}${SITE}</a><span class="go"><button type="button" id="tour">Tutorial</button><a href="${homeUrl}">Home</a></span>`;
  $("tour").addEventListener("click", () => startTour(tourPage));
  map = new MLMap({ container: "map", style: await basemap, bounds: US_BOUNDS, fitBoundsOptions: { padding: 24 } });
  map.addControl(new NavigationControl({ showCompass: false }), "top-right");
  if (import.meta.env.DEV) Object.assign(window, { __map: map });
  search = addSearch($("map"), Object.fromEntries(usStates.features.map((f) => [f.properties.abbr, f.properties.name])), 
    () => ({ abbr: mode === "state" && current ? current.abbr : null, lon: map.getCenter().lng, lat: map.getCenter().lat }), (f) => void goToPlace(f), clearPin);
  foldCredits();
  map.once("style.load", () => { // (not "load", which waits for the basemap's tiles)
    // about half as many place names zoomed in: wider empty space around each, bigger places first
    for (const l of ["label_other", "label_village", "label_town", "label_city", "label_city_capital"]) {
      if (map.getLayer(l)) map.setLayoutProperty(l, "text-padding", ["interpolate", ["linear"], ["zoom"], 8, 2, 10, 20, 11, 20, 12, 60, 14, 130]);
    }
    addUsLayers();
    wireDrawMap();
    const want = new URLSearchParams(location.search).get("state")?.toUpperCase();
    if (want && stateByAbbr(want)) enterState(want, false);
    else showUS(false);
    if (!m && !linkSwing && firstVisit()) startTour(tourPage); // (a link to a shared map: straight to the map)
  });
}

// ---- the search box's pin: its district on whichever map is shown is pointed at
let search: SearchBox | null = null;
let pin: { found: Found; marker: Marker; unit: number | null } | null = null;
function clearPin() {
  if (!pin) return;
  pin.marker.remove();
  pin = null;
  if (mode === "state") { hoverPoint = null; overUnit = false; clearHover(); } // (its popup)
}

async function goToPlace(f: Found) {
  clearPin();
  if (mode === "us" && usView === "statewide" && !usScores) usView = "house"; // (the presidential map by state: its districts)
  if (mode === "us" || current?.abbr !== f.abbr) await enterState(f.abbr);
  if (mode !== "state" || STATE !== f.abbr) return; // (stayed on an unsaved map, or went elsewhere)
  clearPin();
  const mine = pin = { found: f, unit: f.unit, marker: new Marker({ color: "#1f1f1f" }).setLngLat([f.lon, f.lat]).addTo(map) };
  mine.marker.getElement().style.pointerEvents = "none";
  map.flyTo({ center: [f.lon, f.lat], zoom: onPhone() ? f.zoom - 1 : f.zoom, duration: 900 });
  for (let k = 0; k < 20 && pin === mine; k++) { // (an address: its precinct, once the map there is drawn)
    await new Promise<void>((done) => { map.once("idle", () => done()); setTimeout(done, 1500); });
    if (pin !== mine || map.isMoving() || !map.getLayer("precinct-fill")) continue;
    if (mine.unit === null) mine.unit = unitAt(f.lon, f.lat);
    if (mine.unit !== null) break;
  }
  if (pin === mine) followPin();
}

/** The precinct at a spot in view (or the closest within a few pixels: along a shore). */
function unitAt(lon: number, lat: number): number | null {
  const { x, y } = map.project([lon, lat]), layers = ["precinct-fill"];
  for (const r of [0, 4, 8, 16]) {
    const hit = map.queryRenderedFeatures([[x - r, y - r], [x + r, y + r]], { layers })[0];
    if (hit) return Number(hit.id);
  }
  return null;
}

/** The district, precinct or county at the pin, as if pointed at (its votes, its outline). The circles of a clicked district would
 *  leave the map blank this close up. */
function followPin() {
  if (!pin || pin.unit === null || mode !== "state" || STATE !== pin.found.abbr) return;
  const { found } = pin, assign = currentAssignment(), units = found.units;
  const n = assign && units ? new Set(units.map((u) => assign[u]).filter((x) => x > 0)).size : 1;
  search?.note(n > 1 ? "Enter an exact address for a precise district" : "");
  if (focus.district) return;
  hoverPoint = map.project([found.lon, found.lat]);
  hoverSoon();
}
let pinTimer = 0;
const followPinSoon = () => { if (pin) { clearTimeout(pinTimer); pinTimer = window.setTimeout(followPin, 150); } };

/** Phones: the map's credits start folded behind their button. */
function foldCredits() {
  const box = document.querySelector<HTMLElement>(".maplibregl-ctrl-attrib");
  if (!box || !onPhone()) return;
  const watch = new MutationObserver(() => {
    if (!box.classList.contains("maplibregl-compact-show")) return;
    watch.disconnect();
    box.classList.remove("maplibregl-compact-show");
    box.removeAttribute("open");
  });
  watch.observe(box, { attributes: true, attributeFilter: ["class"] });
}

/** What the tour (tour.ts) needs of the page. */
const tourChamber = () => (Object.keys(data.enacted) as View[]).find((k) => k !== CUSTOM && data.enacted[k].seats > 1);
let tourOpened = false; // the tour unfolded the box
const tourPage: TourPage = {
  where: () => (mode === "us" || !current?.built ? "us" : !STATE ? "loading" : drawing ? "edit" : tourChamber() ? "state" : "us"),
  showDistricts: () => {
    focus?.hide(); // (a district clicked in step 2)
    if (isRaw(view) || (view !== CUSTOM && data.enacted[view].seats < 2)) setView(tourChamber()!);
    const b = document.querySelector<HTMLButtonElement>('[data-plan="enacted"]')!;
    if (b.getAttribute("aria-checked") !== "true") b.click();
  },
  openExample: () => { void enterState("NC"); },
  national: () => showUS(),
  edit: () => $("edit-map").click(),
  exitEdit: () => doneEdit(),
  pulse: pulseSelected,
  circles: () => !!focus?.district,
  openBox: (on) => {
    const shut = !!$("float-body").hidden;
    if (on ? shut : tourOpened && !shut) $("float-toggle").click();
    tourOpened = on && shut;
  },
};

const stateByAbbr = (abbr: string) => usStates.features.find((f) => f.properties.abbr === abbr)?.properties ?? null;

/** Point the statewide numbers (fill, hovers, popular vote, Electoral College) at the shown year. */
function applyUsYear() {
  for (const { properties: p } of usStates.features) {
    p.y24 ??= { dem: p.dem, rep: p.rep, total: p.total, ev: p.ev, ev_dem: p.ev_dem, ev_rep: p.ev_rep };
    const v = usYear === 2020
      ? { dem: p.dem20, rep: p.rep20, total: p.total20, ev: p.ev20, ev_dem: p.ev_dem20, ev_rep: p.ev_rep20 } : p.y24;
    Object.assign(p, v);
  }
}

/** The national screen's population views: the largest group and the extra views (age, education, income, density). */
const US_GROUPS: Group[] = [...SELECTABLE, ...EXTRAS]; // (the extra views too)

/** The national screen's "Shown" choices, in the floating box as in every state: President 2024 or 2020. */
function usElectionList() {
  const sel = $<HTMLSelectElement>("election");
  sel.innerHTML = `<optgroup label="Votes"><option value="pres2024">President 2024 (Harris–Trump)</option>` +
    `<option value="pres2020">President 2020 (Biden–Trump)</option>` +
    `<option value="${SWING_ID}">Swing between two elections</option></optgroup>` +
    `<optgroup label="Population">${US_GROUPS.map((g) =>
      `<option value="vap:${g}">${esc(GROUP_LABELS[g])}</option>`).join("")}</optgroup>`;
  $("election-section").hidden = false;
  // what was shown before (keepShown): its presidential year (another race: the year shown before), its group
  const sw = keepShown.election === SWING_ID;
  swingRaces = [["pres2020", "President 2020"], [BASE_ELECTION, "President 2024"]];
  const shift = sw && swingPair.from !== swingPair.to && [swingPair.from, swingPair.to].every((x) => ["pres2020", BASE_ELECTION, `${RESULTS}congress`].includes(x)) && pairResults().length > 0;
  if (!presPair() && !shift) swingPair = { from: "pres2020", to: BASE_ELECTION }; // (the national screen has the presidential races only)
  const year: NatYear = shift ? usYear : keepShown.election === "pres2020" ? 2020 : keepShown.election === BASE_ELECTION ? 2024 : sw ? (presPair() < 0 ? 2020 : 2024) : usYear;
  const g = keepShown.group && US_GROUPS.includes(keepShown.group) ? keepShown.group : null;
  if (year !== usYear) { usYear = year; nat.setYear(year); applyUsYear(); }
  candNames = usCandidates();
  setOpponent(false); // (a state's race with an independent: back to blue)
  setUsGroup(g);
  if (!g && !usSwing && map) if (map.getLayer("us-fill")) map.setPaintProperty("us-fill", "fill-color", presShareColorExpression("v") as never);
  swingFrom = swingTo = null; // (a state's swing map: the state is closed)
  $("districts-section").hidden = true;
  if ((sw && !shift) !== usSwing) setUsSwing(sw && !shift, false); else showSlider(!usSwing);
  sel.value = g ? `vap:${g}` : usSwing ? SWING_ID : `pres${usYear}`;
  if (shift) { if (resultsFit()) void setUsResults(true, true, true); else { pairWithout(); if (sw) setUsSwing(true, false); } }
  else if (keepShown.results) void setUsResults(true);
}

/** A state's hover rows for its voting-age population by group (statewide totals), as inside a state. */
function stateDemoRows(p: UsState | null): string {
  if (!p?.vap) return "";
  const d = { vap: [p.vap], white: [p.white], hisp: [p.hisp], black: [p.black], asian: [p.asian], native: [p.native],
    pacific: [p.pacific], extra: p.extra ?? null } as unknown as Demographics;
  const rows = demoRow(d, [0], colorGroup);
  return rows ? `<div class="tt-grid">${rows}</div>` : "";
}

/** A state's group share statewide (NaN without data); the extra views: their packed color, from the statewide sums. */
const stateGroupShare = (p: UsState, g: Group) =>
  (EXTRAS as readonly string[]).includes(g) ? (p.extra ? extraCode(p.extra, g as Extra, [0]) : NaN)
  : !p.vap || isPacked(g) && g !== "largest" ? NaN : g === "largest" ? largestCode((x) => p[x] ?? 0, p.vap)
    : (g === "minority" ? p.vap - (p.white ?? 0) : (p[g as "white"] ?? 0)) / p.vap;

/** National screen: color by a group's share of the voting-age population (null: by votes), as inside a state. */
function setUsGroup(g: Group | null) {
  if (g && usSwing) setUsSwing(false);
  colorGroup = g;
  renderGroupLegend();
  map.setPaintProperty("us-fill", "fill-color", (g ? groupColorExpression("v", g) : presShareColorExpression("v")) as never);
  nat.setGroup(g, swing);
  recomputeUS();
  if (mode === "us" && usView === "statewide" && usScores) { paintScores(); renderUsPanel(); }
}

/** The swing slider and its labels, hidden while a swing map is shown (it moves one election only). */
function showSlider(on: boolean) {
  const sl = $<HTMLInputElement>("swing");
  for (const el of [sl, sl.previousElementSibling, sl.nextElementSibling]) if (el) (el as HTMLElement).hidden = !on;
  if (!on && swing !== 0) { sl.value = "0"; swing = 0; renderSwingLabel(); }
}

/** National screen: the 2020 -> 2024 swing map on or off (on: 2024 votes, no group). `reshow`: draw the national
 *  layers again (not when leaving for a state). */
function setUsSwing(on: boolean, reshow = true) {
  usSwing = on;
  nat.setSwingMap(on, presPair() < 0);
  showSlider(!on);
  renderSwingPair();
  if (on) {
    if (colorGroup) { colorGroup = null; nat.setGroup(null, swing); }
    const y: NatYear = presPair() < 0 ? 2020 : 2024; // (votes and seats: the To election)
    if (usYear !== y) { usYear = y; candNames = usCandidates(); nat.setYear(y); applyUsYear();
      $("subtitle").textContent = `${usYear} presidential results`; }
  }
  renderGroupLegend();
  const expr = (on ? swingColorExpression("v") : colorGroup ? groupColorExpression("v", colorGroup) : presShareColorExpression("v")) as never;
  map.setPaintProperty("us-fill", "fill-color", expr);
  recomputeUS();
  if (reshow && mode === "us") setUsView(usView);
}

/** A state's 2020 -> 2024 shift in margin (points; NaN without data). */
const stateShift = (p: UsState) => {
  const y = p.y24 ?? p, k = presPair();
  return k > 0 ? marginShift(p.dem20, p.rep20, y.dem, y.rep) : k < 0 ? marginShift(y.dem, y.rep, p.dem20, p.rep20) : NaN;
};

/** National hovers: the swing rows from 2020 and 2024 votes, in the pair's order. */
const presSwingRows = (d20: number, r20: number, d24: number, r24: number) =>
  presPair() < 0 ? swingRowsHtml(d24, r24, d20, r20) : swingRowsHtml(d20, r20, d24, r24);

/** Hover row (two-column grid) for the swing map: the shift in margin from 2020 to 2024 (2024 shows above it). */
function swingRowsHtml(d20: number, r20: number, d24: number, r24: number): string {
  // any pair: the From result, then the shift (the To result shows above)
  const dm = marginShift(d20, r20, d24, r24), from = raceLabel(swingPair.from);
  const was = d20 + r20 > 0 ? (d20 - r20) / (d20 + r20) * 100 : NaN;
  const pts = (m: number) => `<span style="color:${m >= 0 ? DEM : REP};font-weight:600">${partyPts(m)}</span>`;
  // the From result in its own race's terms: an independent, else a Democrat
  const fi = electionList.find((e) => e.id === swingPair.from)?.dem_party === "I";
  const ptsFrom = (m: number) => `<span style="color:${m >= 0 ? (fi ? IND_GOLD : DEM_BLUE) : REP};font-weight:600">${m >= 0 ? (fi ? "I" : "D") : "R"}+${ptsAbs(m)}</span>`;
  const shift = Number.isNaN(dm) ? `no ${esc(from)} votes` : dm === 0 ? "none" : pts(dm);
  return (Number.isNaN(was) ? "" : `<span>${esc(from)}</span><span>${ptsFrom(was)}</span>`) +
    `<span>Shift to ${esc(raceLabel(swingPair.to))}</span><span>${shift}</span>`;
}

/** Inside a state, swing map: the rows for an area's precincts ("" otherwise). */
function swingRows(ids: Iterable<number>): string {
  if (!swingFrom) return "";
  const p = swingTo ?? vp; // (the To election's votes)
  let d20 = 0, r20 = 0, d24 = 0, r24 = 0;
  for (const i of ids) { d20 += swingFrom.dem[i]; r20 += swingFrom.rep[i]; d24 += p.dem[i]; r24 += p.rep[i]; }
  if (pairResults().length && !(d20 + r20 > 0 && d24 + r24 > 0)) return ""; // (not a Democrat against a Republican in 2026)
  return swingRowsHtml(d20, r20, d24, r24);
}

/** The national screen's candidates: the shown year's presidential race. */
const usCandidates = () => ({ dem: usYear === 2020 ? "Biden" : "Harris", rep: "Trump" });

/** The other states' presidential vote while inside a state: 2020 with the 2020 race shown (a swing
 *  map: its second election), else 2024 -- whatever race the state shows. The national view: the year shown. */
function usPres(p: UsState): { dem: number; rep: number; total: number; ev: number; year: number } {
  if (mode !== "state") return { dem: p.dem, rep: p.rep, total: p.total, ev: p.ev, year: usYear };
  if (electionId === "pres2020") return { dem: p.dem20, rep: p.rep20, total: p.total20, ev: p.ev20, year: 2020 };
  const y = p.y24 ?? p;
  return { dem: y.dem, rep: y.rep, total: y.total, ev: y.ev, year: 2024 };
}

function setUsYear(y: NatYear) {
  if (y === usYear) return;
  usYear = y;
  candNames = usCandidates();
  nat.setYear(y);
  applyUsYear();
  $("subtitle").textContent = `${usYear} presidential results`;
  recomputeUS();
  setUsView(usView);
}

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

const NO_STATE = ["in", ["get", "abbr"], ["literal", []]] as never;
function addUsLayers() {
  // state shapes: outlines merged from each state's precincts, as map tiles (neighbors line up with
  // the open state's precincts); the numbers stay in states.geojson (usStates), joined by feature id (FIPS)
  map.addSource("us", { ...tileSource("US", "states.pmtiles"),
    attribution: "States: U.S. Census Bureau · Statewide results: FEC" });
  const firstSymbol = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
  const lit = ["boolean", ["feature-state", "lit"], false];
  const layers: AddLayerObject[] = [
    { id: "us-fill", type: "fill", source: "us", "source-layer": "states", paint: { "fill-color": presShareColorExpression("v") as never, "fill-opacity": 0.82 } },
    // (a layout of its own, so MapLibre doesn't bucket it with us-fill: with the state tiles, changing the two layers'
    // filters while tiles reloaded crashed in updatePaintArrays)
    { id: "us-wash", type: "fill", source: "us", "source-layer": "states", layout: { "fill-sort-key": 1 }, paint: { "fill-color": "#ffffff", "fill-opacity": ["case", lit, 0.3, 0] as never } },
    // (states of the visitor's national map not drawn yet: one flat gray shape)
    { id: "us-empty", type: "fill", source: "us", "source-layer": "states", layout: { "fill-sort-key": 2 }, filter: NO_STATE, paint: { "fill-color": NO_DATA, "fill-opacity": ["case", lit, 0.5, 0.82] as never } },
    { id: "us-lines", type: "line", source: "us", "source-layer": "states",
      paint: { "line-color": "#1f1f1f", "line-width": ["case", lit, 2.2, 0.7] as never, "line-opacity": ["case", lit, 1, 0.6] as never } },
  ];
  for (const l of layers) map.addLayer(l, firstSymbol);
  nat = new National(map, bboxOf);
  nat.own = ownPart;
  focus = new DistrictFocus(map, SRC);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") focus.hide(); });
  // the circles view: hovering anywhere in the district shows its county part (the circle under the cursor first,
  // else the part the precinct under the cursor belongs to), with the part's outline and its circle lit (2026-12-07)
  let focusHover: number | null = null;
  const setFocusHover = (id: number | null, ev?: MouseEvent) => {
    const lit = (i: number, on: boolean) => { for (const s of ["focus-circles", "focus-arrows"]) if (map.getSource(s)) map.setFeatureState({ source: s, id: i }, { hover: on }); };
    if (focusHover !== null && focusHover !== id) lit(focusHover, false);
    if (focusHover !== id) focus.hover(id); // (the county part's outline)
    focusHover = id;
    if (id === null) { hideTooltip(); return; }
    lit(id, true);
    if (focus.precincts) { if (ev) showTooltip(precinctTip(id), ev.clientX, ev.clientY); return; }
    const c = focus.parts[id];
    if (c && ev) showTooltip(`<div class="tt-title">${esc(c.name)}</div>` + focusPartRows(c), ev.clientX, ev.clientY);
  };
  map.on("mousemove", (e) => {
    if (mode !== "state" || !focus.district || !map.getLayer("focus-circles")) { focusHover = null; return; }
    const circ = focus.precincts ? null : map.queryRenderedFeatures(e.point, { layers: ["focus-circles"] })[0]; // (precinct circles overlap in cities: the precinct under the mouse counts)
    let id: number | null = circ && typeof circ.id === "number" ? circ.id : null;
    if (id === null) {
      const pf = map.queryRenderedFeatures(e.point, { layers: ["precinct-fill"] })[0];
      if (pf && typeof pf.id === "number") id = focus.partOf(pf.id);
    }
    setFocusHover(id, e.originalEvent);
  });
  map.getCanvas().addEventListener("mouseleave", () => { if (focusHover !== null) setFocusHover(null); });
  map.on("click", (e) => {  // a click outside every precinct closes the circles
    if (mode === "state" && focus.district && !map.queryRenderedFeatures(e.point, { layers: ["precinct-fill"] }).length) focus.hide();
  });
  map.on("click", (e) => {  // a built state's precincts in the national view: open it
    if (mode !== "us" || byTouch()) return; // (touch: the popup's button or a hold opens it)
    const hit = map.queryRenderedFeatures(e.point, { layers: nat.fillLayers() })[0];
    if (hit) enterState(hit.layer.id.match(/^natc?-([A-Z]{2})-/)![1]);
  });
  map.on("mousemove", (e) => {  // a district in the national view (a built state's own precincts)
    if (mode !== "us" || usView === "statewide") return;
    const hit = map.queryRenderedFeatures(e.point, { layers: nat.fillLayers() })[0];
    if (!hit) {
      if (natTip) { natTip = false; hideTooltip(); nat.highlight(null); nat.highlightState(null); map.getCanvas().style.cursor = ""; }
      return;
    }
    natTip = true;
    const hp = nat.hitPrecinct(hit.layer.id, Number(hit.id));
    if (!hp) return;
    const abbr = hp.abbr;
    const st = stateByAbbr(abbr);
    map.getCanvas().style.cursor = "pointer";
    const pid = hp.pid;
    if (usView !== "house" && map.getZoom() < NAT_DETAIL_ZOOM) {
      // zoomed out: the state (precincts and counties are too small to point at), highlighted as a whole
      nat.highlight(null);
      nat.highlightState(abbr, usStates.features.find((f) => f.properties.abbr === abbr)?.id ?? -1);
      const sp = st;
      const s0 = sp ? swungShare(sp.dem, sp.rep) : NaN;
      showTooltip(`<div class="tt-title">${esc(sp?.name ?? abbr)}</div>` + (sp ? voteRows(s0 * (sp.dem + sp.rep), (1 - s0) * (sp.dem + sp.rep), sp.total, swing !== 0) : "") +
        (usSwing && sp ? `<div class="tt-grid">${presSwingRows(sp.dem20, sp.rep20, (sp.y24 ?? sp).dem, (sp.y24 ?? sp).rep)}</div>` : "") +
        stateDemoRows(sp) + `<div class="muted tt-note">Zoom in for ${usView}</div>` + openButton(abbr), e.originalEvent.clientX, e.originalEvent.clientY);
      return;
    }
    const r = nat.info(abbr, pid, swing);
    if (!r || !st) { showTooltip(`<div class="tt-title">${esc(st?.name ?? abbr)}</div>${natSetting.plan === "mine" ? `<div class="muted tt-note">Not drawn yet${byTouch() ? "" : ". Click to draw"}</div>` : byTouch() ? "" : `<div class="muted tt-note">Click to open</div>`}` + openButton(abbr, natSetting.plan === "mine" ? "Draw" : "Open"), e.originalEvent.clientX, e.originalEvent.clientY); return; }
    const sh = r.share;
    nat.highlightState(null);
    nat.highlight(abbr, pid);
    const title = r.kind === "house" ? (r.seats < 2 ? `${st.name} At Large` : `${st.name}'s ${ordinal(r.d)}`)
      : r.kind === "counties" ? `${r.name}, ${st.name}` : r.name ? `${r.unit[0].toUpperCase()}${r.unit.slice(1)} ${r.name}, ${st.name}` : `${st.name} ${r.unit}`; // (names still loading)
    showTooltip(`<div class="tt-title">${esc(title)}</div>` +
      (usShift ? usShiftRows(abbr, Math.max(1, r.d), r.dem, r.rep) : usResults ? contestRows(usShown(abbr)[Math.max(1, r.d)], esc) + swingNote() : voteRows(sh * (r.dem + r.rep), (1 - sh) * (r.dem + r.rep), r.dem + r.rep, swing !== 0, false)) +
      (r.kind === "house" && natSetting.plan === "enacted" && !usResults ? `<div class="tt-grid">${winnerRow(abbr, Math.max(1, r.d))}</div>` : "") +
      (r.reps ? `<div class="tt-grid"><span>Reps</span><span>${repsText(dhondt(sh, r.reps))}</span></div>` : "") +
      ((yv) => yv ? `<div class="tt-grid">${presSwingRows(yv.d20, yv.r20, yv.d24, yv.r24)}</div>` : "")(usSwing ? nat.yearVotes(abbr, pid) : null) +
      ((rows) => rows ? `<div class="tt-grid">${rows}</div>` : "")(nat.demoRows(abbr, pid)) +
      (natSetting.plan === "mine" && usView === "house" ? (byTouch() ? openButton(abbr, "Edit") : `<div class="muted tt-note">Click to edit</div>`) : openButton(abbr)), e.originalEvent.clientX, e.originalEvent.clientY);
  });
  map.on("mouseout", () => { if (mode === "us") { hideTooltip(); nat.highlight(null); nat.highlightState(null); } });
  map.on("mousemove", "us-fill", onUsHover);
  map.on("mouseleave", "us-fill", clearUsHover);
  const open = (abbr: unknown) => { if (typeof abbr === "string" && !(mode === "us" && byTouch())) enterState(abbr); };
  // touch, national view: a tap shows the popup; its button, or holding the state, opens it
  wireHold((point) => {
    if (mode !== "us") return false;
    const at = map.queryRenderedFeatures([point.x, point.y], { layers: [...nat.fillLayers(), "us-fill", "us-empty"].filter((l) => map.getLayer(l)) })[0];
    const abbr = at?.properties?.abbr ?? at?.layer.id.match(/^natc?-([A-Z]{2})-/)?.[1];
    if (typeof abbr !== "string") return false;
    void enterState(abbr);
    return true;
  });
  const closeTip = () => { if (mode === "us" && byTouch()) { natTip = false; clearUsHover(); nat.highlight(null); nat.highlightState(null); } };
  map.on("movestart", closeTip);
  document.addEventListener("scroll", () => { if (mode === "us" && $("tooltip").querySelector("[data-open]")) hideTooltip(); }, true);
  const press = (e: Event, to: Element | null) => {
    const b = to?.closest<HTMLElement>("#tooltip [data-open]");
    if (!b) return;
    e.preventDefault(); // (no mouse events after it: they would close the popup or reach the map)
    void enterState(b.dataset.open!);
  };
  $("tooltip").addEventListener("touchend", (e) => { const t = e.changedTouches[0]; press(e, document.elementFromPoint(t.clientX, t.clientY)); });
  $("tooltip").addEventListener("click", (e) => press(e, e.target as Element));
  map.on("click", "us-fill", (e) => open(e.features?.[0]?.properties?.abbr));
  map.on("mousemove", "us-empty", (e) => {
    const f = e.features?.[0], abbr = String(f?.properties.abbr), nm = natMap(natSetting.mine);
    if (!f || typeof f.id !== "number") return;
    map.getCanvas().style.cursor = "pointer";
    setUsLit(f.id);
    showTooltip(`<div class="tt-title">${esc(stateByAbbr(abbr)?.name ?? abbr)}</div><div class="muted tt-note">${nm && !natSeats(nm)[abbr] ? "No seats on this map"
      : `Not drawn yet${byTouch() ? "" : ". Click to draw"}`}</div>` + openButton(abbr, nm && !natSeats(nm)[abbr] ? "Open" : "Draw"), e.originalEvent.clientX, e.originalEvent.clientY);
  });
  map.on("mouseleave", "us-empty", clearUsHover);
  map.on("click", "us-empty", (e) => open(e.features?.[0]?.properties?.abbr));
}

function recomputeUS() {
  if (mode === "us") nat?.recolor(swing);
  for (const f of usStates.features) {
    const v = scoresShown ? (scoresBy === "seats" ? seatValue : scoreValue)(stateScore(f.properties.abbr)) : mode === "us" && usShift ? usShiftValue(f.properties.abbr, 1, usPres(f.properties).dem, usPres(f.properties).rep)
      : mode === "us" && usResults ? resultValue(usShown(f.properties.abbr)["1"]) // (only the one-seat states show here)
      : (mode === "us" ? usSwing : swingFrom !== null) ? encodeShift(stateShift(f.properties))
      : colorGroup ? stateGroupShare(f.properties, colorGroup) : ((y) => swungShare(y.dem, y.rep))(usPres(f.properties));
    map.setFeatureState({ source: "us", sourceLayer: "states", id: f.id }, { v: Number.isNaN(v) ? -1 : v });
  }
}

function setUsLit(id: number | null) {
  if (usLit === id) return;
  const set = (x: number, lit: boolean) => map.setFeatureState({ source: "us", sourceLayer: "states", id: x }, { lit });
  if (usLit !== null) set(usLit, false);
  if (id !== null) set(id, true);
  usLit = id;
}

function onUsHover(e: MapLayerMouseEvent) {
  const f = e.features?.[0];
  if (!f || typeof f.id !== "number") return;
  if (mode === "state" && overUnit) return; // (the state's own popup is showing: no taking turns along its edge)
  map.getCanvas().style.cursor = "pointer";
  setUsLit(f.id);
  // (the state tiles carry only abbr: the numbers come from states.geojson)
  const p = (stateByAbbr(String(f.properties.abbr)) ?? {}) as Record<string, number | string>;
  // (Statewide totals with a map type: the votes, then the state's seats and grade on that map in place of its number of districts)
  const x = mode === "us" && usView === "statewide" && usScores ? stateScore(String(p.abbr)) : null, g = x?.score, party = g && gerryParty(g);
  const seatRows = x ? `<div class="tt-grid"><span>Seats</span><span>` +
    `<span style="color:${DEM_BLUE};font-weight:600">D ${x.dem}</span> · <span style="color:${REP};font-weight:600">R ${x.seats - x.dem - x.tied}</span>${x.tied ? ` · ${x.tied} tied` : ""}</span>` +
    (g ? `<span>Gerrymander grade</span><span><b${party ? ` style="color:${g.lean > 0 ? DEM_BLUE : REP}"` : ""}>${gerryGrade(g)}</b></span>` : "") + `</div>` : "";
  const pres = p.abbr ? usPres(p as unknown as UsState) : null;
  const dem = pres?.dem ?? Number(p.dem), rep = pres?.rep ?? Number(p.rep), total = pres?.total ?? Number(p.total);
  // inside a state: Harris or Biden against Trump, whatever race (and colors) the state shows
  const year = pres?.year ?? (mode === "state" ? 2024 : usYear);
  const who = mode === "state" ? { dem: year === 2020 ? "Biden" : "Harris", rep: "Trump", letter: "D", color: DEM_BLUE } : undefined;
  const s = swungShare(dem, rep);
  // one House seat (electoral votes - 2 = 1; not D.C.): in the House view, the state is its district
  const atLarge = usView === "house" && houseSeats(stateByAbbr(String(p.abbr))!) === 1 && p.abbr !== "DC";
  const name = atLarge ? `${p.name} At Large` : String(p.name);
  // (districts, not electoral votes; none for D.C. or a state that is its own district)
  const n = p.abbr && p.abbr !== "DC" ? houseSeats(stateByAbbr(String(p.abbr))!) : 0;
  const districts = n && !atLarge ? `<div class="tt-grid"><span>U.S. House districts</span><span>${n}</span></div>` : "";

  const seat26 = mode === "us" && usResults && atLarge;
  const html = `<div class="tt-title">${esc(name)}</div>` +
    (seat26 && usShift ? usShiftRows(String(p.abbr), 1, dem, rep) : seat26 ? contestRows(usShown(String(p.abbr))["1"], esc) + swingNote() : voteRows(s * (dem + rep), (1 - s) * (dem + rep), total, swing !== 0, true, who)) + (atLarge && !seat26 && natSetting.plan !== "mine" ? `<div class="tt-grid">${winnerRow(String(p.abbr), 1)}</div>` : "") + (seatRows || districts) +
    ((sp) => usSwing && sp
      ? `<div class="tt-grid">${presSwingRows(sp.dem20, sp.rep20, (sp.y24 ?? sp).dem, (sp.y24 ?? sp).rep)}</div>` : "")(
      stateByAbbr(String(p.abbr))) +
    stateDemoRows(stateByAbbr(String(p.abbr))) + (mode === "us" && p.abbr ? openButton(String(p.abbr), natSetting.plan === "mine" && usView === "house" ? "Edit" : "Open") : "");
  const box = $("map").getBoundingClientRect();
  showTooltip(html, box.left + e.point.x, box.top + e.point.y);
}

/** Touch, national view: the popup's button into the state (on a computer a click on the map does it). */
function openButton(abbr: string, verb = "Open"): string {
  return byTouch() ? `<div class="tt-open"><button type="button" data-open="${esc(abbr)}">${verb} ${esc(stateByAbbr(abbr)?.name ?? abbr)}</button></div>` : "";
}

function clearUsHover() {
  if (!(mode === "state" && overUnit)) hideTooltip();
  if (map) setUsLit(null);
  if (map) map.getCanvas().style.cursor = "";
}

/** Electoral votes after the swing: winner-take-all, except Maine and Nebraska keep the shown year's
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

/** Loading bar over the map: done/total with a label; done < 0 hides it. */
function loadBar(done: number, total: number, label: string) {
  const bar = $("loadbar");
  if (done < 0) { bar.hidden = true; return; }
  bar.hidden = false;
  (bar.querySelector(".loadbar-fill") as HTMLElement).style.width = `${total ? Math.round((100 * done) / total) : 0}%`;
  (bar.querySelector(".loadbar-text") as HTMLElement).textContent = total === 100 ? `${label} · ${done}%` : label;
}

/** The national map menu; wide: in the Statewide totals view, the presidential vote first. */
function natKindSelect(s: NatSetting, wide: boolean): string {
  const opt = (v: string, label: string, on: boolean) => `<option value="${v}"${on ? " selected" : ""}>${label}</option>`;
  const kindVal = wide && !usScores ? "pres" : s.plan !== "optimized" ? s.plan : s.kind === "gerrymander" ? `gerry_${s.target}` : s.kind;
  return `<select data-nat="kind" aria-label="Map shown in every state">
      ${wide ? opt("pres", "Presidential results", kindVal === "pres") : ""}
      ${opt("enacted", "Enacted maps", kindVal === "enacted")}
      ${opt("before", "Before mid-decade redistricting", kindVal === "before")}
      ${opt("random", "Median Random Map", kindVal === "random")}
      <optgroup label="Gerrymanders">
      ${opt("gerry_rep", "Gerrymander for Republicans", kindVal === "gerry_rep")}
      ${opt("gerry_dem", "Gerrymander for Democrats", kindVal === "gerry_dem")}
      </optgroup><optgroup label="Fair maps">
      ${opt("proportional", "Proportional to votes", kindVal === "proportional")}
      ${opt("symmetric", "Symmetric", kindVal === "symmetric")}
      ${opt("competitive", "Highly competitive", kindVal === "competitive")}
      ${opt("minority", "Proportional racial representation", kindVal === "minority")}
      ${opt("compact", "Most compact", kindVal === "compact")}
      ${opt("fewest_splits", "Fewest county splits", kindVal === "fewest_splits")}
      </optgroup>
      ${s.plan === "mine" ? `<optgroup label="My maps">${opt(`mine:${s.mine}`, esc(natMap(s.mine)?.name ?? "My map"), true)}</optgroup>` : "" /* (only the one shown: the rest are in My maps) */}
    </select>`;
}

/** The national view's universal setting: every state shows its map for it (or the nearest available). */
function natControls(): string {
  const wide = usView === "statewide", s = wide ? scoreSetting() : natSetting;
  if (wide && !usScores) return `<div class="nat-controls"><div class="nat-pick">${natKindSelect(s, true)}</div></div>`;
  const opt = (v: string, label: string, on: boolean) => `<option value="${v}"${on ? " selected" : ""}>${label}</option>`;
  const gerry = s.plan === "optimized" && s.kind === "gerrymander";
  return `<div class="nat-controls">
    <div class="nat-pick">${natKindSelect(s, wide)}
    ${TRIAL && !wide ? `<button type="button" data-nat-maps aria-haspopup="dialog">My maps</button>` : ""}</div>
    ${wide ? "" : natMineNote()}
    ${gerry ? `<select data-nat="margin" aria-label="Seat safety">
      ${[[-0.05, "In reach"], [0, "Any margin"], [0.025, "+5"], [0.05, "+10"], [0.075, "+15"], [0.1, "+20"]]
        .map(([m, l]) => opt(String(m), String(l), s.margin === m)).join("")}</select>
    <select data-nat="level" aria-label="Compactness">
      ${["No compactness limit", "≥ 40% compact", "≥ 60% compact", "≥ 80% compact"].map((l, i) => opt(String(i), l, s.level === i)).join("")}
    </select>` : ""}
    ${s.plan === "optimized" && s.kind !== "fewest_splits" ? `<label class="nat-county"><input type="checkbox" data-nat="county"${s.county ? " checked" : ""}> Keep counties mostly whole</label>` : ""}
    ${wide ? !scoresShown ? "" : `<select data-nat="by" aria-label="Color the states by">${opt("seats", "Color by seats", scoresBy === "seats")}${opt("grade", "Color by gerrymander grade", scoresBy === "grade")}</select>
      <div class="muted nat-basis">${scoresBy === "seats" ? "Darker means one party has a larger share of the state's seats."
        : "Blue maps favor Democrats and red maps favor Republicans. Darker is a worse grade."}</div>`
      : s.plan === "optimized" ? `<div class="muted nat-basis">Optimized maps use the 2024 presidential results.</div>` : ""}
  </div>`;
}

let natWired = false;
function wireNatControls() {
  if (natWired) return;
  natWired = true;
  // hovering a closest-races row: its district emphasized on the map, as when the map itself is hovered (no popup)
  $("summary").addEventListener("mouseover", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLElement>(".close-row");
    if (!b?.dataset.state || mode !== "us" || usView !== "house") return;
    const abbr = b.dataset.state, d = Number(b.dataset.d ?? 0);
    hideTooltip();
    if (!nat.highlightDistrict(abbr, d)) nat.highlight(null);
  });
  $("summary").addEventListener("mouseout", (e) => {
    const b = (e.target as HTMLElement).closest(".close-row");
    if (!b || b.contains(e.relatedTarget as Node | null) || mode !== "us") return;
    nat.highlight(null);
  });
  $("summary").addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLElement>(".close-row");
    if (b?.dataset.state && mode === "us") void enterState(b.dataset.state);
  });
  $("plan-note").addEventListener("click", (e) => {
    if (mode !== "us") return;
    if ((e.target as HTMLElement).closest("[data-nat-maps]")) showMyMaps("", false);
  });
  $("plan-note").addEventListener("change", (e) => {
    const t = e.target as HTMLInputElement | HTMLSelectElement;
    const key = t.dataset.nat;
    if (!key) return;
    const s = natSetting;
    if (key === "kind") {
      const v = t.value;
      if (usView === "statewide") usScores = v !== "pres";
      if (v === "pres") { /* (the map type stays as it was for the U.S. House view) */ }
      else if (v.startsWith("mine:")) { s.plan = "mine"; s.mine = v.slice(5); }
      else if (v === "enacted" || v === "before" || v === "random") s.plan = v;
      else {
        s.plan = "optimized";
        if (v.startsWith("gerry_")) { s.kind = "gerrymander"; s.target = v.slice(6) as "dem" | "rep"; }
        else s.kind = v as NatSetting["kind"];
      }
    } else if (key === "by") scoresBy = t.value as typeof scoresBy;
    else if (key === "margin") s.margin = Number(t.value);
    else if (key === "level") s.level = Number(t.value);
    else if (key === "county") s.county = (t as HTMLInputElement).checked;
    setUsView(usView);
  });
}

/** National House view: the closest seats of the maps shown -- up to 10 a side with a two-party share
 *  within 5 points of 50% (45-55%), ordered from the Democrats' safest of them to the Republicans' safest, shaded by
 *  the map's colors; the seat that gives a party its majority (the tipping point) is marked. A row opens its state. */
/** A closest-races row: light blue or red, palest at an even race and a little deeper toward a
 *  5-point margin, no gray. */
function closeRowColor(share: number): string {
  if (isTied(share)) return "#efefef";
  const t = Math.min(1, Math.abs(share - 0.5) * 2 * 100 / 5);
  const [a, b] = share >= 0.5 ? [[234, 242, 253], [200, 222, 248]] : [[253, 236, 236], [247, 204, 204]];
  return `rgb(${a.map((x, k) => Math.round(x + t * (b[k] - x))).join(",")})`;
}

function closestRaces(rows: SeatRow[]): string {
  if (!rows.length) return "";
  const total = rows.length, need = Math.floor(total / 2) + 1;
  const sorted = [...rows].sort((a, b) => b.share - a.share);
  const tip = sorted[need - 1];
  const dem = rows.filter((r) => r.share > 0.5 && r.share <= 0.55 && !isTied(r.share)).sort((a, b) => a.share - b.share).slice(0, 10).reverse();
  const rep = rows.filter((r) => r.share <= 0.5 && r.share >= 0.45 && !isTied(r.share)).sort((a, b) => b.share - a.share).slice(0, 10);
  const ties = rows.filter((r) => isTied(r.share)), nd = rows.filter((r) => r.share > 0.5 && !isTied(r.share)).length;
  const margin = marginLabel;
  const name = (r: SeatRow) => `${r.abbr}-${r.d ? r.d : "AL"}`;
  const row = (r: SeatRow) => `<button type="button" class="close-row" data-state="${r.abbr}" data-d="${r.d}" style="background:${closeRowColor(r.share)}"><span>${name(r)}${r === tip ? ' <span class="tip-tag">tipping point</span>' : ""}</span><span>${margin(r.share)}</span></button>`;
  return `<div class="close-races">
    <h3>Closest races</h3>
    ${tip ? `<div class="muted close-tip">Tipping point: ${name(tip)} (${margin(tip.share)})</div>` : ""}
    ${dem.map(row).join("")}
    ${ties.map(row).join("")}
    <div class="close-divider">D ${nd} · R ${total - nd - ties.length}${ties.length ? ` · ${ties.length} tied` : ""}</div>
    ${rep.map(row).join("")}
    ${!dem.length && !rep.length && !ties.length ? `<div class="muted">No seat within 5 points of 50%.</div>` : ""}
  </div>`;
}

/** As on a state's page: the two counts and the bar with the majority mark. */
function heroSeats(dem: number, tied: number, total: number): string {
  const d = dem, r = total - d - tied, dw = (d / total) * 100, rw = (r / total) * 100;
  return `<div class="hero-row" role="img" aria-label="${d} Democratic and ${r} Republican seats of ${total}${tied ? `, ${tied} tied` : ""}">
      <div class="hero dem"><span class="hero-num" style="color:${DEM}">${d}</span><span class="hero-lbl">Democratic</span></div>
      <div class="hero-mid">${tied ? `<b style="color:${TIED}">${tied} tied</b>` : ""}</div>
      <div class="hero rep"><span class="hero-num" style="color:${REP}">${r}</span><span class="hero-lbl">Republican</span></div>
    </div>
    <div class="seat-bar hero-bar">
      ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
      ${tied ? `<span style="width:${100 - dw - rw}%;background:${TIED}"></span>` : ""}
      ${r ? `<span style="width:${rw}%;background:${REP}"></span>` : ""}
      <i class="majority" style="left:50%"></i>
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
    // the national vote and the Electoral College: in the floating box with the swing
    $("statewide").innerHTML = `<div class="statewide"><div class="statewide-h">National popular vote${swing ? " (with swing)" : ""}</div>` +
      swungRows(dem, rep, total) + `</div>` +
      seatBar("Electoral College", "270 to win", evd, evr, 270);
    let html = "";
    const ns = nat ? nat.seats(swing) : { dem: 0, tied: 0, total: 0, notes: [] as string[], shares: [] as number[], rows: [] as SeatRow[] };
    // at-large states not drawn from their own precincts (not built, or still loading): their one seat is the
    // statewide vote (D.C. has no voting seat)
    const drawn = new Set(nat ? nat.shownStates() : []);
    for (const { properties: p } of usStates.features) {
      if ((natSetting.plan === "mine" && usView === "house") || houseSeats(p) !== 1 || p.abbr === "DC" || drawn.has(p.abbr)) continue;
      const s = swungShare(p.dem, p.rep);
      ns.total++;
      if (isTied(s)) ns.tied++;
      else if (s > 0.5) ns.dem++;
      ns.shares.push(s);
      ns.rows.push({ abbr: p.abbr, d: 0, share: s });
    }
    if (ns.total && usView === "house") {
      html = heroSeats(ns.dem, ns.tied, ns.total) +
        (ns.shares.length ? marginHistogram(ns.shares) + closestRaces(ns.rows) : "");
    }
    if (usView === "statewide" && usScores && scoresFile) {
      const xs = usStates.features.flatMap((f) => stateScore(f.properties.abbr) ?? []), sum = (f: (x: StateScore) => number) => xs.reduce((n, x) => n + f(x), 0);
      html = heroSeats(sum((x) => x.dem), sum((x) => x.tied), sum((x) => x.seats));
    }
    syncResultsMenu(resultsFit() ? ["congress"] : []);
    if (usResults && !(usShift && !usToResults())) { // (a swing to the presidential race: its seats)
      const all = Object.keys(usResultsData).map((a): [string, Districts] => [a, usShown(a)]);
      const rows = all.flatMap(([abbr, ds]) => Object.entries(ds).map(([d, ks]) => {
        const s = districtShare(ks);
        return { abbr, d: Object.keys(ds).length < 2 ? 0 : Number(d), share: Number.isNaN(s) ? (winners(ks)[0] === "D" ? 1 : 0) : s };
      }));
      html = resultsSummary(all.map((x) => x[1]), 0) + marginHistogram(rows.map((r) => r.share)) + closestRaces(rows);
      $("statewide").innerHTML = resultsVote("National U.S. House vote", all.map((x) => x[1]));
    }
    if (natSetting.plan === "mine" && usView === "house" && (!ns.total || !natMap(natSetting.mine))) html = "";
    setSummary(html);
    $("plan-note").innerHTML = usView === "house" || usView === "statewide" ? natControls() : "";
  } else if (current) {
    const p = current;
    const dWins = swungShare(p.dem, p.rep) > 0.5;
    const evNote = p.abbr === "ME" || p.abbr === "NE" ? ` (${usYear} split by district)` : "";
    const evd = p.abbr === "ME" || p.abbr === "NE" ? p.ev_dem - (p.dem > p.rep ? 2 : 0) + (dWins ? 2 : 0) : dWins ? p.ev : 0;
    $("statewide").innerHTML = `<div class="statewide"><div class="statewide-h">Statewide${swing ? " (with swing)" : ""}</div>` +
      swungRows(p.dem, p.rep, p.total) + `</div>` + seatBar("Electoral votes", evNote, evd, p.ev - evd, Math.floor(p.ev / 2) + 1);
    setSummary("");
    $("plan-note").textContent = `Precinct data for ${p.name} hasn't been built yet: statewide totals only.`;
  }
}

/** A carried setting the state has no map for: lower victory margins first (down to In reach), then lower
 *  compactness levels, as the national view picks. */
function carriedChoice(o: Optimized, c: OptChoice): OptChoice {
  if (findPlan(o, c) >= 0 || c.kind !== "gerrymander") return c;
  const margins = [...new Set(o.meta.plans.filter((e) => e.kind === "gerrymander").map((e) => e.margin ?? 0))]
    .filter((m) => m <= c.margin + 1e-9).sort((a, b) => b - a);
  for (let li = c.floorIndex; li >= 0; li--) {
    for (const m of margins) {
      const t = { ...c, margin: m, floorIndex: li, alt: 0 };
      if (findPlan(o, t) >= 0) return t;
    }
  }
  return c;
}

function setUsFilter(abbr: string | null, built: boolean) {
  // a built state's own precinct layers replace its statewide fill; other states show their
  // statewide totals, a little lighter
  const filter = abbr && built ? (["!=", ["get", "abbr"], abbr] as never) : null;
  for (const id of ["us-fill", "us-wash"]) map.setFilter(id, filter);
  map.setFilter("us-lines", null);
  map.setPaintProperty("us-fill", "fill-opacity",
    abbr ? (["case", ["==", ["get", "abbr"], abbr], 0.85, 0.5] as never) : 0.82);
}

let usShow = 0; // (only the latest call shows its states)
function setUsView(v: typeof usView) {
  usView = v;
  if (usResults && !resultsFit()) { // (another map: President 2024 in place of the 2026 results)
    const s = usShift && pairWithout();
    void setUsResults(false);
    if (s) { setUsSwing(true, false); $<HTMLSelectElement>("election").value = SWING_ID; }
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === v));
  }
  if (mode === "us") paintScores();
  if (mode === "us" && v !== "statewide") {
    // states drawn from their own precincts lose their statewide fill; the rest (one-seat states, states not built)
    // keep their statewide totals
    const without = (list: string[]) => ["!", ["in", ["get", "abbr"], ["literal", list]]] as never;
    const hideFill = (list: string[], empty: string[] = []) => {
      for (const id of ["us-fill", "us-wash"]) map.setFilter(id, without([...list, ...empty]));
      map.setFilter("us-lines", without(list));
      map.setFilter("us-empty", empty.length ? ["in", ["get", "abbr"], ["literal", empty]] as never : NO_STATE);
    };
    const all = builtStates(), mine = natSetting.plan === "mine" && v === "house", id = natSetting.mine;
    // (the visitor's map: only the states drawn on it are loaded)
    const drawn = () => (mine ? all.filter((a) => id && natEntry(id, a)) : all), rest = (list: string[]) => (mine ? all.filter((a) => !list.includes(a)) : []);
    hideFill(drawn(), rest(drawn())); // (built states stay blank until their own maps are drawn, then one-seat states return)
    const token = ++usShow;
    void (mine ? flushSave() : Promise.resolve()).then(() => { // (a drawing just left is saved first)
      if (token !== usShow || mode !== "us") return;
      const list = drawn();
      hideFill(list, rest(list));
      void nat.show(list, natSetting, swing, v, () => { if (mode === "us" && usView === v) hideFill(nat.shownStates(), rest(nat.shownStates())); renderUsPanel(); },
        (done, total, stage) => loadBar(done, total, stage));
    });
  } else {
    usShow++;
    nat.hide();
    map.setFilter("us-empty", NO_STATE);
    if (mode === "us") for (const id of ["us-fill", "us-wash", "us-lines"]) map.setFilter(id, null);
  }
  renderUsPanel();
}

function buildUsButtons() {
  const box = $("view-buttons");
  box.innerHTML = "";
  for (const [key, label] of [["house", "U.S. House"], ["statewide", "Statewide totals"], ["precincts", "Precincts"], ["counties", "Counties"]] as const) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.view = key;
    b.textContent = label;
    b.addEventListener("click", () => setUsView(key));
    box.appendChild(b);
  }
}

const STATE_LAYERS = ["precinct-fill", "piece-fill", "sel-flash", "hover-fill", "precinct-lines", "district-casing", "district-lines", "state-outline", "water-links", "water-links-hover", "precinct-hover"];

function removeStateLayers() {
  results = {};
  if (resultsKey) putResults(null);
  ++viewGen; // stop pending retries for the state being left
  if (optWorkers) finishOptimizing(null);
  if (drawing) {
    putEditing(false);
    map.dragPan.enable();
  }
  $("map-actions").hidden = $("unsaved-note").hidden = $("mode-tabs").hidden = true;
  // back to the national panel: state-only sections off
  for (const id of ["metrics-section", "election-section", "plan-section", "draw-section"]) $(id).hidden = true;
  $("plan-note").textContent = "";

  if (map.getSource(SRC)) clearHover();
  focus?.uninstall();
  for (const id of STATE_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
  if (map.getSource(SRC)) map.removeSource(SRC);
  if (map.getSource("links")) map.removeSource("links");
  highlighted = []; hoverPid = null; litKey = ""; litPids = []; pieceFocus = null; pieceIds = [];
  districtEdges = new Map();
  ensemble = null; optimized = null; result = null;
  STATE = "";
}

function showUS(animate = true) {
  if (needsSave()) { void askSave().then((ok) => { if (ok) showUS(animate); }); return; }
  ++enterToken;
  clearPin();
  search?.clear();
  mode = "us";
  // (a one-district state has no U.S. House view and opens on Precincts: that doesn't move the national page off the House)
  const noHouse = usView === "house" && !!current && houseSeats(current) === 1 && current.abbr !== "DC" && view === "precincts";
  current = null;
  history.replaceState(null, "", location.pathname + (TRIAL ? `?${DATA_QS.slice(0, -1)}` : ""));
  clearUsHover();
  if (STATE) keepShown = { election: shownId(), group: colorGroup, view, results: resultsKey === "congress" && !swingFrom }; // (the state's settings, before they are cleared)
  if (edit?.nat && natMap(edit.nat)) { natSetting = { ...natSetting, plan: "mine", mine: edit.nat }; usView = "house"; }
  else if (!noHouse && keepShown.view && usViewFor(keepShown.view)) usView = backToScores && keepShown.view === "congress" ? "statewide" : usViewFor(keepShown.view)!;
  leaveEdit();
  removeStateLayers();
  setUsFilter(null, false);
  document.title = "Mandle";
  $("back").hidden = true;
  $("title").textContent = "United States";
  usElectionList();
  $("subtitle").textContent = `${usYear} presidential results`;
  $("plan-section").hidden = true;
  buildUsButtons();
  wireNatControls();
  buildFooter();
  map.fitBounds(US_BOUNDS, { padding: 24, duration: animate ? 900 : 0 });
  recomputeUS();
  setUsView(usView);
}

async function enterState(abbr: string, animate = true) {
  const st = stateByAbbr(abbr);
  if (!st || (mode === "state" && current?.abbr === abbr)) return;
  if (needsSave() && !(await askSave())) return;
  if (pin && pin.found.abbr !== abbr) { clearPin(); search?.clear(); }
  // (each visit reads the state's saved maps again: the optimizer keeps improving them while the page is open)
  if (import.meta.env.DEV) for (const ch of ["congress", "senate", "house"]) forgetOptimized(abbr, ch);
  const token = ++enterToken;
  const fromUs = mode === "us";
  // what was shown where we come from (a state without precinct data: what was kept before it)
  if (fromUs) keepShown = { election: usSwing || usShift || linkSwing ? SWING_ID : usYear === 2020 ? "pres2020" : BASE_ELECTION, group: colorGroup, view: stateViewFor(usView), results: usResults && !usShift };
  else if (STATE) keepShown = { election: shownId(), group: colorGroup, view, results: resultsKey !== null && !swingFrom };
  if (usResults) void setUsResults(false, false);
  if (fromUs) backToScores = usView === "statewide" && usScores;
  if (scoresShown) paintScores(false);
  linkSwing = false;
  const wasNat = edit?.nat ?? null, wasMine = !drawing && !fromUs && STATE && planMode[view] === "mine" ? mineMap()?.saved?.nat : undefined;
  leaveEdit();
  mode = "state";
  current = st;
  history.replaceState(null, "", `?${DATA_QS}state=${abbr}${pendingPlan?.state === abbr ? location.hash : ""}`);
  clearUsHover();
  removeStateLayers();
  usShow++;
  nat.hide();
  map.setFilter("us-empty", NO_STATE);

  setUsFilter(abbr, false);
  $("back").hidden = false;
  $("title").textContent = st.name;
  $("plan-section").hidden = true;
  $("view-buttons").innerHTML = "";
  map.fitBounds(bboxOf(abbr), { padding: 40, duration: animate ? 900 : 0 });
  document.title = `${st.name} · Mandle`;
  if (fromUs && colorGroup) setUsGroup(null); // (the neighbors' statewide fill goes back to votes)
  if (fromUs && usSwing) setUsSwing(false, false);
  if (!st.built) {
    $("subtitle").textContent = `${usYear} presidential results`;
    buildFooter();
    renderUsPanel();
    return;
  }
  $("subtitle").textContent = "Loading precinct data…";
  setSummary("");
  $("statewide").innerHTML = "";
  $("plan-note").textContent = "";
  // (a state of the visitor's national map: straight to editing it, from the national screen or from editing another state of it)
  const natId = fromUs ? (usView === "house" && natSetting.plan === "mine" ? natSetting.mine : null) : wasNat ?? wasMine;
  if (!pendingOpen && !pendingPlan) pendingOpen = natId ? { nat: natId, look: !fromUs && !wasNat } : null;
  carryNat = fromUs && (usView === "house" || backToScores) && natSetting.plan !== "enacted" && natSetting.plan !== "mine";
  // (planMode / optChoice still hold the previous state's setting here: they are reset in setupState below)
  carryState = !fromUs && planMode.congress && optChoice.congress ? { mode: planMode.congress, choice: { ...optChoice.congress } } : null;
  loadBar(0, 2, `Loading ${st.name}`);
  const d = await (early?.code === abbr ? early.data : loadState(abbr));
  early = null;
  if (token !== enterToken) { loadBar(-1, 0, ""); return; } // navigated elsewhere meanwhile
  loadBar(1, 2, `Drawing ${st.name}`);
  setupState(d);
  setUsFilter(abbr, true);
  paintOtherStates(); // (opened straight from a link: the other states have no values yet)
  // the precincts appear together once their tiles are in, not tile by tile
  const op = map.getPaintProperty("precinct-fill", "fill-opacity");
  map.setPaintProperty("precinct-fill", "fill-opacity", 0);
  // (until the state's own tile source has its tiles: the map's first "idle" can come before they were requested)
  const reveal = () => {
    if (token !== enterToken) { map.off("sourcedata", reveal); map.off("idle", reveal); return; }
    if (!map.getSource(SRC) || !map.isSourceLoaded(SRC)) return;
    map.off("sourcedata", reveal);
    map.off("idle", reveal);
    loadBar(-1, 0, "");
    if (map.getLayer("precinct-fill")) map.setPaintProperty("precinct-fill", "fill-opacity", op ?? 0.82);
  };
  map.on("sourcedata", reveal);
  map.on("idle", reveal);
}

function setupState(d: StateData) {
  data = d;
  STATE = d.code;
  const p = data.precincts;
  const unit = p.unit_label ?? "precinct";
  const est = p.estimated?.length ?? 0;
  const note = p.estimate_note; // state-specific wording (e.g. Alaska: early and absentee ballots allocated)
  estimatedTip = note?.tooltip ?? "Votes estimated by population.";
  $("subtitle").innerHTML = `<span id="subtitle-race">${esc(raceSubtitle())}</span>` + (est && note ? `<br>` +
    `<span class="muted">${note.subtitle} ${info(d.code === "AK" ? "Alaska reports absentee and early votes by State House district. They are divided among its precincts." : `${esc(p.name)} reports results by larger precincts. Their votes are divided by adult population.`, "About estimated votes")}</span>` : est ? `<br>` +
    `<span class="muted">Votes estimated in split ${unit}s</span>` : "");
  shownValue = new Float64Array(p.n).fill(NaN);
  {
    // tiles hold the real (drawn) edges first; links added after them (water, ferries, bridges) have no line
    const nTile = data.precincts.n_tile_edges ?? data.graph.filter((e) => e[2] > 0).length;
    const lake = data.lakeBorders.pairs;
    bA = new Int32Array(nTile + lake.length); bB = new Int32Array(bA.length); bId = new Int32Array(bA.length);
    for (let i = 0; i < nTile; i++) { bA[i] = data.graph[i][0]; bB[i] = data.graph[i][1]; bId[i] = i; }
    lake.forEach(([a, b], k) => { bA[nTile + k] = a; bB[nTile + k] = b; bId[nTile + k] = data.lakeBorders.offset + k; });
  }
  edgeCut = new Uint8Array(bA.length);
  ctx = makeContext(data);
  shares0 = precinctShares(p, 0);
  shares = shares0;
  electionId = BASE_ELECTION;
  vp = p;
  ctxView = ctx;
  third = null;
  sharesView0 = shares0;
  candNames = { dem: "Harris", rep: "Trump" };
  setOpponent(false);
  void loadElectionList(d.code);
  minePick = "";
  mineHost = "";
  planBefore = {};
  customNat = null;
  customTol = customPref().tol;
  customReps = 0;
  data.enacted[CUSTOM] = { label: "Custom", seats: defaultCustomSeats(), plan: null, enacted: null, source: null, district: null };
  for (const k of Object.keys(data.enacted)) {
    planMode[k] = k === CUSTOM ? "mine" : data.enacted[k].district ? "enacted" : "optimized"; // (no enacted plan on file: the site's maps)
    planPct[k] = 50;
    earlierPick[k] = "";
    optChoice[k] = { kind: "gerrymander", target: "rep", margin: 0, county: false, floorIndex: 1, alt: 0 }; // (≥ 40% compact by default)
  }
  // opened from the national House view: the same setting (the controls fall back as usual where it isn't available)
  if (carryNat && data.enacted.congress) {
    const s = natSetting;
    if (s.plan !== "mine") planMode.congress = s.plan === "random" ? "ensemble" : s.plan !== "optimized" && data.enacted.congress.district ? "enacted" : "optimized";
    earlierPick.congress = s.plan === "before" ? "before" : "";
    optChoice.congress = { kind: s.kind, target: s.target, margin: s.margin, county: s.county, floorIndex: s.level, alt: 0 };
    carryFallback = true;
  } else if (carryState && data.enacted.congress) {
    // from another state: its plan type and setting (enacted stays enacted where there is one)
    const m = carryState.mode === "mine" ? "enacted" : carryState.mode;
    planMode.congress = m === "enacted" && !data.enacted.congress.district ? "optimized" : m;
    optChoice.congress = { ...carryState.choice, alt: 0 };
    carryFallback = true;
  }
  carryNat = false;
  carryState = null;
  if (import.meta.env.DEV) Object.assign(window, { __data: data });
  estimatedPids = new Set(p.estimated ?? []);
  drawings.clear();
  copies.clear();
  shared = null;
  adj = adjacency(data);
  incident = Array.from({ length: p.n }, () => [] as number[]);
  for (let k = 0; k < bA.length; k++) { incident[bA[k]].push(k); incident[bB[k]].push(k); }
  countyPids = new Map();
  p.county.forEach((c, i) => { if (!countyPids.has(c)) countyPids.set(c, []); countyPids.get(c)!.push(i); });
  buildViewButtons();
  buildFooter();
  addLayers();
  // open on the map view shown before (the national view's House districts, counties or precincts; the previous state's
  // chamber, counties or precincts), where this state has it
  const kv = keepShown.view;
  setView(kv && kv !== CUSTOM && (isRaw(kv) || data.enacted[kv]) ? kv : kv === "congress" || !kv ? (data.enacted.congress ? "congress" : "precincts") : "precincts");
  void restoreDrawings().then(() => { if (mode === "state") renderMapActions(); }).then(() => applyPendingPlan()).then(() => openPending());
}

async function loadElectionList(code: string) {
  const wants = keepShown.results;
  void loadResults(code).then((r) => { if (code === STATE) results = r; });
  const sel = $<HTMLSelectElement>("election");
  electionList = [];
  demo = null;
  colorGroup = null;
  swingFrom = swingTo = null;
  showSlider(true);
  $("election-section").hidden = true;
  $("election-note").hidden = true;
  const [list, dm] = await Promise.all([
    tryJSON<ElectionMeta[]>(dataUrl(code, "elections.json")).then((x) => x ?? []).catch((): ElectionMeta[] => []),
    loadDemographics(code),
  ]);
  if (code !== STATE) return;
  electionList = list;
  demo = dm;
  if (!electionList.length && !demo) return;
  const groups: Group[] = [...SELECTABLE, ...EXTRAS];
  // in order of year; within a year President, Senate, Governor
  const races = [{ id: BASE_ELECTION, label: "President 2024", dem_name: "Harris", rep_name: "Trump" }, ...electionList];
  const year = (l: string) => Number(l.match(/\d{4}/)?.[0] ?? 0), rank = (l: string) => ["President", "Senate", "Governor"].findIndex((w) => l.includes(w));
  races.sort((x, y) => year(x.label) - year(y.label) || rank(x.label) - rank(y.label));
  sel.innerHTML = `<optgroup label="Votes">` +
    races.map((e) => `<option value="${esc(e.id)}">${esc(e.label)} (${esc(e.dem_name)}–${esc(e.rep_name)})</option>`).join("") +
    (races.length > 1 ? `<option value="${SWING_ID}">Swing between two elections</option>` : "") +
    "</optgroup>" + (demo ? `<optgroup label="Population">${groups.map((g) =>
      `<option value="vap:${g}">${esc(GROUP_LABELS[g])}</option>`).join("")}</optgroup>` : "");
  swingRaces = races.map((e) => [e.id, e.label]);
  sel.value = BASE_ELECTION;
  syncShownVisible();
  if (demo) applyDrawStyle();
  // what was shown before (keepShown): the same election where this state has it (its maps stay scored on 2024), and
  // the group the map was colored by
  const { election: el, group: g } = keepShown;
  await loadResults(code);
  if (code !== STATE) return;
  syncResultsMenu(resultKeys());
  if (el === SWING_ID ? fitSwingPair() : el !== BASE_ELECTION && electionList.some((e) => e.id === el)) await setElection(el);
  if (g && demo && code === STATE && groups.includes(g)) { sel.value = `vap:${g}`; await setElection(`vap:${g}`); }
  if (code !== STATE) return;
  const keys = resultKeys();
  if (wants && keys.length) await setElection(RESULTS + keys[0]);
}

/** Show another election's votes on the map, hovers and seat counts (not the metrics table). */
async function setElection(id: string) {
  const p = data.precincts;
  const code = STATE;
  if (resultsKey) putResults(null);
  if (id.startsWith(RESULTS)) {
    // the 2026 results of the chamber on screen: colors, hovers and seats of the current map (everything else: 2024)
    const k = id.slice(RESULTS.length);
    if (electionId !== BASE_ELECTION || colorGroup || swingFrom) await setElection(BASE_ELECTION);
    if (code !== STATE || !resultKeys().includes(k)) return;
    putResults(k);
    $<HTMLSelectElement>("election").value = id;
    applyDrawStyle();
    recompute();
    if (!swingPending) refocus();
    return;
  }
  if (id === SWING_ID) {
    // the swing map (any two elections): the To election's votes for everything else, the From
    // election's to compare with
    if (pairResults().some((x) => !resultKeys().includes(x.slice(RESULTS.length))) && !pairWithout()) { await setElection(BASE_ELECTION); return; }
    const { from, to } = swingPair, toResults = to.startsWith(RESULTS);
    let fv: { dem: number[]; rep: number[] };
    if (from === BASE_ELECTION) fv = p;
    else if (from.startsWith(RESULTS)) fv = resultPrecincts(from.slice(RESULTS.length));
    else {
      const meta = electionList.find((e) => e.id === from);
      if (!meta) return;
      let v = electionCache.get(`${code}/${from}`);
      if (!v) { v = await getJSON<ElectionVotes>(dataUrl(code, meta.file)); electionCache.set(`${code}/${from}`, v); }
      fv = v;
    }
    if (code !== STATE) return;
    swingFrom = swingTo = null; // (the To election's votes first, as a plain election)
    swingPending = true; // (its district view waits for the swing)
    try { if (electionId !== to || colorGroup) await setElection(to); } finally { swingPending = false; }
    if (code !== STATE) return;
    swingFrom = { dem: fv.dem, rep: fv.rep };
    if (toResults) swingTo = resultPrecincts(to.slice(RESULTS.length));
    showSlider(false);
    renderSwingPair();
    $<HTMLSelectElement>("election").value = id;
    renderGroupLegend();
    applyDrawStyle();
    recompute();
    paintOtherStates();
    refocus();
    return;
  }
  if (swingFrom) { swingFrom = swingTo = null; showSlider(true); renderSwingPair(); }
  if (id.startsWith("vap:")) {
    // a group's share of the voting-age population colors the map; seat counts keep the election shown before
    const g = id.slice(4) as Group;
    if ((EXTRAS as readonly string[]).includes(g) && demo && demo.extra === undefined) { // (age, density, education, income: read when first shown)
      const dm = demo;
      dm.extra = await loadExtra(code);
      if (code !== STATE || demo !== dm || $<HTMLSelectElement>("election").value !== id) return;
    }
    colorGroup = g;
    $<HTMLSelectElement>("election").value = id;
    renderGroupLegend();
    applyDrawStyle();
    recompute();
    paintOtherStates();
    refocus();
    return;
  }
  colorGroup = null;
  renderGroupLegend();
  applyDrawStyle();
  if (id === BASE_ELECTION) {
    vp = p;
    ctxView = ctx;
    sharesView0 = shares0;
    candNames = { dem: "Harris", rep: "Trump" };
    third = null;
    setOpponent(false);
  } else {
    const meta = electionList.find((e) => e.id === id);
    if (!meta) return;
    let v = electionCache.get(`${code}/${id}`);
    if (!v) {
      v = await getJSON<ElectionVotes>(dataUrl(code, meta.file));
      electionCache.set(`${code}/${id}`, v);
    }
    if (code !== STATE) return;
    vp = { ...p, dem: v.dem, rep: v.rep, total: v.total };
    ctxView = makeContext({ ...data, precincts: vp });
    sharesView0 = precinctShares(vp, 0);
    candNames = { dem: meta.dem_name, rep: meta.rep_name, third: meta.third?.name };
    third = v.third ?? null;
    setOpponent(meta.dem_party === "I");
  }
  electionId = id;
  renderElectionNote();
  applyDrawStyle(); // (the colors may have changed sides)
  $<HTMLSelectElement>("election").value = id;
  // a random map stays on the map; its place in this election's order moves the slider
  if (ensemble && !isRaw(view) && planMode[view] === "ensemble" && !drawing) refreshPlan(); else recompute();
  paintOtherStates();
  if (!swingPending) refocus();
}

/** Inside a state: the other states show the same view statewide -- a population view's statewide
 *  value, the 2020 -> 2024 swing, else the presidential vote. */
function paintOtherStates() {
  if (mode !== "state") return;
  const expr = swingFrom ? swingColorExpression("v") : colorGroup ? groupColorExpression("v", colorGroup) : presShareColorExpression("v");
  map.setPaintProperty("us-fill", "fill-color", expr as never);
  recomputeUS();
}

/** Inside a state: the swing pair kept from before, fitted to this state's elections: a missing To
 *  becomes President 2024, a missing From the nearest year's election. False: no pair possible. */
function fitSwingPair(): boolean {
  const has = (id: string) => swingRaces.some(([x]) => x === id);
  if (swingRaces.length < 2) return false;
  let { from, to } = swingPair;
  if (!has(to)) to = BASE_ELECTION;
  if (!has(from) || from === to) {
    const y = Number(from.match(/\d{4}/)?.[0] ?? 2020), yr = (l: string) => Number(l.match(/\d{4}/)?.[0] ?? 0);
    from = swingRaces.filter(([x]) => x !== to).sort((a, b) => Math.abs(yr(a[1]) - y) - Math.abs(yr(b[1]) - y))[0][0];
  }
  swingPair = { from, to };
  return true;
}

/** The From / To menus under Shown, while a swing map is shown. */
function renderSwingPair() {
  const box = $("swing-pair"), on = mode === "us" ? usSwing || usShift : swingFrom !== null;
  box.hidden = !on;
  if (on) {
    // (the other side's election too: picking it swaps the two)
    const opts = swingRaces.map(([id, l]) => `<option value="${esc(id)}">${esc(l)}</option>`).join("");
    const f = $<HTMLSelectElement>("swing-from"), t = $<HTMLSelectElement>("swing-to");
    f.innerHTML = opts; t.innerHTML = opts;
    f.value = swingPair.from; t.value = swingPair.to;
  }
  syncSwingUrl();
  renderElectionNote();
}

/** Under Shown: an election whose votes are partly estimated from county totals (Texas 2026). */
function renderElectionNote() {
  const ids = mode !== "state" ? [] : swingFrom ? [swingPair.from, swingPair.to] : [electionId];
  const pct = Math.max(0, ...electionList.filter((e) => ids.includes(e.id)).map((e) => e.approx ?? 0));
  $("election-note").hidden = !pct;
  if (pct) $("election-note").textContent = `Approximate: about ${pct}% of the votes were reported only by county and are divided among precincts by 2024 votes.`;
}

/** The pair in the address bar while a state's swing map is shown (?swing=from,to), else none. */
function syncSwingUrl() {
  const on = mode === "state" && swingFrom !== null;
  let q = location.search.replace(/([?&])swing=[^&]*&?/, "$1").replace(/[?&]$/, ""); // (the rest left as written)
  if (on) q += `${q ? "&" : "?"}swing=${swingPair.from},${swingPair.to}`;
  if (q !== location.search) history.replaceState(null, "", location.pathname + q + location.hash);
}

/** A From or To menu changed: the pair (the same election on both sides swaps them), then the map. */
function setSwingSide(side: "from" | "to", id: string) {
  const other = side === "from" ? "to" : "from";
  if (swingPair[other] === id) swingPair = { ...swingPair, [other]: swingPair[side] };
  swingPair = { ...swingPair, [side]: id };
  if (mode === "us") {
    showUsSwing();
    renderSwingPair();
  } else void setElection(SWING_ID);
}

function renderSwingLabel() {
  $("swing-label").textContent =
    swing === 0 ? "none" : swing > 0 ? `${DEM_LETTER}+${(swing * 200).toFixed(1)} swing` : `R+${(-swing * 200).toFixed(1)} swing`;
  $("swing-max").textContent = `${DEM_LETTER} +30`; // (I: a race with an independent in the Democrat's place)
}

/** After a swing change: national colors always; the open state's panel. */
function onSwing() {
  recomputeUS();
  if (mode === "state" && STATE) {
    recompute();
    if (focus?.district && resultsKey === "congress") focus.update(...focusVotes(), () => ({ votes: 0, color: "" }));
    else if (focus?.district && !swingFrom) { const v = swungVotes(); focus.update(v.dem, v.rep, precinctMargin(v)); } // (the circles follow the swing)
  }
  else renderUsPanel();
}

/** The shown votes after the uniform swing. */
function swungVotes(): { dem: ArrayLike<number>; rep: ArrayLike<number> } {
  if (!swing) return vp;
  const n = vp.n, dem = new Float64Array(n), rep = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const tp = vp.dem[i] + vp.rep[i];
    if (tp > 0) { dem[i] = shares[i] * tp; rep[i] = tp - dem[i]; }
  }
  return { dem, rep };
}

/** A precinct's circle: the votes its winner won it by, in the winner's color. */
const precinctMargin = (v: { dem: ArrayLike<number>; rep: ArrayLike<number> }) => {
  const sw = swingFrom, t = third;
  return (i: number) => {
    const dem = v.dem[i], rep = v.rep[i], x = t ? t[i] : 0, top = Math.max(dem, rep);
    // (a swing map: the votes the margin moved by)
    if (sw) { const net = dem - rep - (sw.dem[i] - sw.rep[i]); return { votes: Math.abs(net), color: net >= 0 ? DEM : REP }; }
    if (x > top) return { votes: x - top, color: DEM_BLUE };
    return { votes: top - Math.max(Math.min(dem, rep), x), color: dem >= rep ? DEM : REP };
  };
};

/** Runs f once in the next screen frame, however often it is called before (dragging a slider sends many events a frame). */
function oncePerFrame(f: () => void): () => void {
  let waiting = false;
  return () => {
    if (waiting) return;
    waiting = true;
    requestAnimationFrame(() => { waiting = false; f(); });
  };
}

function wireControls() {
  $<HTMLSelectElement>("election").addEventListener("change", (e) => {
    const v = (e.target as HTMLSelectElement).value;
    if (mode === "us") {
      if (v.startsWith(RESULTS)) { void setUsResults(true); return; }
      if (v === SWING_ID) { // (from the 2026 results: the swing to them)
        if (usResults && !usShift) swingPair = { from: BASE_ELECTION, to: `${RESULTS}congress` };
        showUsSwing();
        return;
      }
      if (usResults) void setUsResults(false);
      (e.target as HTMLSelectElement).value = v;
      if (v.startsWith("vap:")) setUsGroup(v.slice(4) as Group);
      else {
        const y = v === "pres2020" ? 2020 : 2024, wasSwing = usSwing;
        if (colorGroup) setUsGroup(null);
        if (usSwing) setUsSwing(false, false);
        if (y !== usYear) setUsYear(y); else if (wasSwing) setUsView(usView); // (the national layers back to votes)
      }
    }
    else {
      if (v === SWING_ID && resultsKey) swingPair = { from: BASE_ELECTION, to: RESULTS + resultsKey };
      void setElection(v);
    }
  });
  $<HTMLSelectElement>("swing-from").addEventListener("change", (e) => setSwingSide("from", (e.target as HTMLSelectElement).value));
  $<HTMLSelectElement>("swing-to").addEventListener("change", (e) => setSwingSide("to", (e.target as HTMLSelectElement).value));
  $("float-toggle").addEventListener("click", () => {  // the floating swing / statewide box folds to its title
    const open = $("float-toggle").getAttribute("aria-expanded") !== "true";
    $("float-toggle").setAttribute("aria-expanded", String(open));
    $("float-body").hidden = !open;
  });
  if (onPhone()) $("float-toggle").click(); // (it covers much of a phone's map)
  const slider = $<HTMLInputElement>("swing");
  const swingSoon = oncePerFrame(onSwing);
  slider.addEventListener("input", () => {
    // the slider is a margin swing (Harris minus Trump, in points); a margin swing of m points
    // moves each precinct's two-party Harris share by m/2 points
    swing = Number(slider.value) / 200;
    swingSoon();
  });
  $("swing-reset").addEventListener("click", () => {
    slider.value = "0";
    swing = 0;
    onSwing();
  });
  for (const b of document.querySelectorAll<HTMLButtonElement>("#plan-buttons button, #plan-buttons-opt button")) {
    b.addEventListener("click", () => {
      const h = hostView(), mode = b.dataset.plan as PlanMode;
      if (mode === "mine") { showMyMaps("", false); return; }
      if (b.dataset.group) pickGroup(h, b.dataset.group === "gerry");
      planMode[h] = mode;
      if (h !== view) setView(h); else refreshPlan();
    });
  }
  $<HTMLSelectElement>("before-menu").addEventListener("change", (ev) => {
    earlierPick[view] = (ev.target as HTMLSelectElement).value;
    refreshPlan();
  });
  const pctSlider = $<HTMLInputElement>("pct");
  // (the view is read when the event comes; a plan is drawn only if its state and chamber are still shown then)
  const planSoon = oncePerFrame(() => { if (mode === "state" && data && !isRaw(view) && map?.getSource(SRC)) refreshPlan(); });
  pctSlider.addEventListener("input", () => {
    planPct[view] = Number(pctSlider.value);
    planSoon();
  });
  // a click on a seat count in the random-plan histogram: Random plans, showing one random map with that many D seats
  // (another one on each click), the percentile slider moved to it
  $("hist").addEventListener("click", (e) => {
    const r = (e.target as Element).closest<SVGRectElement>("rect.hit.pick");
    if (!r || !ensemble) return;
    const seats = Number(r.dataset.seats);
    const ks: number[] = [];
    histSeats.forEach((d, k) => { if (d === seats) ks.push(k); });
    if (!ks.length) return;
    const k = ks[Math.floor(Math.random() * ks.length)];
    needPlans(() => {
      orderEnsemble();
      planMode[view] = "ensemble";
      planPct[view] = percentileOfPlan(ensemble!, k);
      pctSlider.value = String(planPct[view]);
      refreshPlan(k);
    });
  });
  $("random-plan").addEventListener("click", () => {
    if (!ensemble?.plans) return;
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
    planSoon();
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
  $("county-box").addEventListener("change", (e) => {  // (a checkbox, as in the national view)
    const c = optChoice[view];
    c.county = (e.target as HTMLInputElement).checked;
    c.alt = 0;
    if (optimized) c.floorIndex = Math.min(c.floorIndex, floorLevels(optimized, c.county).length - 1);
    refreshPlan();
  });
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
      `<div class="tt-title">${s} ${DEM_WORD} seat${s === 1 ? "" : "s"}</div>` +
        `<div>${int(c)} of ${int(ensemble.stats.n_plans)} random maps (${pct(c / ensemble.stats.n_plans)})</div>`,
      e.clientX, e.clientY,
    );
  });
  hist.addEventListener("mouseleave", hideTooltip);
}

function addLayers() {
  map.addSource(SRC, {
    ...tileSource(STATE, "precincts.pmtiles", bboxOf(STATE)),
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
      // a district's pieces, each in its own color, the rest gray (see applyPieceFocus): always there, off at opacity 0
      id: "piece-fill", type: "fill", source: SRC, "source-layer": "precincts",
      paint: { "fill-color": ["match", ["coalesce", ["feature-state", "pc"], -1], ...PIECE_PALETTE.flatMap((c, i) => [i, c]), "#e4e4e4"] as never,
        "fill-opacity": 0, "fill-opacity-transition": { duration: 30, delay: 0 } } as never,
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
      // pulses white over the selected district in the tour (pulseSelected)
      id: "sel-flash", type: "fill", source: SRC, "source-layer": "precincts",
      paint: { "fill-color": ["case", ["boolean", ["feature-state", "sel"], false], "#ffffff", "rgba(255,255,255,0)"] as never, "fill-opacity": 0, "fill-antialias": false,
        "fill-opacity-transition": { duration: 700, delay: 0 } } as never,
    },
    {
      // a white casing under the district lines, shown in draw mode's by-precinct colors, where the precinct
      // patchwork otherwise hides the districts (see applyDrawStyle)
      id: "district-casing", type: "line", source: SRC, "source-layer": "edges",
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": "#ffffff",
        "line-opacity": 0,
        "line-width": ["interpolate", ["linear"], ["zoom"], 5, 3.5, 10, 7] as never,
      },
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
      // water links (draw mode only): bridges and tunnels over open water, ferries, islands, sounds, links enacted
      // plans use (dashed; red ones pass over other precincts' land or water, usable only by a district that holds
      // those too). Short crossings of open water (up to 2 km) only for the precinct under the cursor (next layer).
      id: "water-links", type: "line", source: "links", filter: ["!=", ["get", "kind"], "water"],
      layout: { "line-cap": "round", visibility: "none" },
      paint: {
        "line-color": ["case", ["get", "over"], "#c0392b", "#1f5fbf"],
        "line-width": ["interpolate", ["linear"], ["zoom"], 6, 1.2, 11, 2.6],
        "line-dasharray": [2, 1.5],
        "line-opacity": 0.85,
      },
    },
    {
      id: "water-links-hover", type: "line", source: "links", filter: ["==", ["get", "a"], -1],
      layout: { "line-cap": "round", visibility: "none" },
      paint: { "line-color": "#1f5fbf", "line-width": 2, "line-dasharray": [1.5, 1.5], "line-opacity": 0.9 },
    },
    {
      id: "precinct-hover", type: "line", source: SRC, "source-layer": "precincts",
      paint: { "line-color": "#1f1f1f", "line-width": 2.5, "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0] },
    },
  ];
  map.addSource("links", {
    type: "geojson",
    data: {
      type: "FeatureCollection",
      features: Object.entries(data.links).map(([k, l]) => ({
        type: "Feature",
        properties: { over: l.over.length > 0, kind: l.kind ?? "", a: data.graph[Number(k)][0], b: data.graph[Number(k)][1] },
        geometry: { type: "LineString", coordinates: l.seg },
      })),
    },
  });
  for (const l of layers) map.addLayer(l, firstSymbol);
  speedUpFeatureState(map, SRC);
  focus.install(); // (the district view's layers: once per state, see focus.ts)
  if (!stateHandlersWired) { // layer-id handlers survive removing and re-adding the layers
    map.on("mousemove", (e) => { hoverPoint = e.point; hoverSoon(); });
    map.on("mouseout", () => { hoverPoint = null; overUnit = false; if (mode === "state") clearHover(); });
    map.on("moveend", () => { if (hoverPoint && !$("tooltip").hidden) hoverSoon(); }); // (zoomed or moved under a resting mouse)
    // View mode: clicking a district shows its precincts as circles (net votes), the rest washed out; again or Esc
    // closes it. On a touch screen a tap shows the popup, and holding opens the circles
    const toggleCircles = (pid: number) => {
      const assign = focusAssignment();
      if (!assign || Number.isNaN(pid)) return;
      const d = assign[pid];
      if (focus.district === d) { focus.hide(); return; }
      clearHover();
      void focusShow(assign, d);
    };
    map.on("click", "precinct-fill", (e) => {
      if (mode !== "state" || (drawing && tool !== "pan")) return; // (Draw mode: with the pan tool, any coloring)
      if (byTouch()) { // (a tap outside the open district closes it and shows the popup there)
        const open = focus.district, pid = Number(e.features?.[0]?.id);
        if (open && focusAssignment()?.[pid] !== open) { focus.hide(); hoverPoint = e.point; hoverSoon(); }
        return;
      }
      if (focus.district && !focus.precincts && map.getLayer("focus-circles") &&
        map.queryRenderedFeatures(e.point, { layers: ["focus-circles"] }).length) return; // (a circle: its hover shows it)
      toggleCircles(Number(e.features?.[0]?.id));
    });
    wireHold((point) => {
      if (mode !== "state" || (drawing && tool !== "pan") || !map.getLayer("precinct-fill")) return false;
      const f = map.queryRenderedFeatures([point.x, point.y], { layers: ["precinct-fill"] })[0];
      if (!f) return false;
      toggleCircles(Number(f.id));
      return true;
    });
    map.on("dragstart", () => { if (byTouch() && mode === "state") { hoverPoint = null; overUnit = false; clearHover(); } }); // (no finger resting on the map: the popup would stay behind)
    stateHandlersWired = true;
  }
}

/** Touch: the mouse events a browser sends after a tap come within a moment of the finger lifting. */
let touchedAt = -Infinity;
const byTouch = () => performance.now() - touchedAt < 1000;
const HOLD_MS = 500, HOLD_SLIP_PX = 10;
/** One finger held still on the map. `held` returns whether it did something: the tap that would follow is then dropped. */
function wireHold(held: (point: { x: number; y: number }) => boolean) {
  let timer = 0, from = { x: 0, y: 0 }, done = false;
  const stop = () => { clearTimeout(timer); touchedAt = performance.now(); };
  map.on("touchstart", (e) => {
    stop();
    done = false;
    if (e.points.length !== 1) return;
    from = e.point;
    timer = window.setTimeout(() => { done = held(from); }, HOLD_MS);
  });
  map.on("touchmove", (e) => {
    touchedAt = performance.now();
    if (e.points.length !== 1 || Math.hypot(e.point.x - from.x, e.point.y - from.y) > HOLD_SLIP_PX) stop();
  });
  map.on("touchend", (e) => { stop(); if (done && e.originalEvent.cancelable) e.originalEvent.preventDefault(); });
  map.on("touchcancel", stop);
}

/** The districts the circles view opens: the map's; in the county view the whole state as one, so a click anywhere shows
 *  every county's circle, in the precinct view every precinct's. */
function focusAssignment(): ArrayLike<number> | null {
  return view === "counties" || view === "precincts" ? new Uint8Array(data.precincts.n).fill(1) : currentAssignment();
}

/** Open district d's circles view: the swing's arrows on a swing map, else the vote circles (the
 *  population views too, after a short try of population circles). */
function focusShow(assign: ArrayLike<number>, d: number) {
  if (swingFrom && pairResults().length) return focusShift(assign, d);
  if (resultsKey === "congress") return focusResults(assign, d); // (legislatures: 2024 president, as their results aren't by county)
  const v = swungVotes(), scale = swing ? vp : undefined;
  if (view === "precincts") {
    return focus.showPrecincts(STATE, { dem: v.dem, rep: v.rep, total: vp.total, county: vp.county, area: data.precincts.area },
      { a: bA, b: bB, id: bId }, precinctMargin(v), scale && precinctMargin(scale));
  }
  const spec: FocusSpec = swingFrom ? { kind: "swing", from: swingFrom } : { kind: "votes" };
  return focus.show(STATE, assign, d, { dem: v.dem, rep: v.rep, scale, total: vp.total, county: vp.county,
    area: data.precincts.area, county_names: data.precincts.county_names }, { a: bA, b: bB, id: bId }, spec);
}

/** Counties for the 2026 votes: Alaska counts by state house district. */
function resultPlaces(): { county: string[]; names: Record<string, string> } {
  const p = data.precincts, hd = STATE === "AK" ? data.enacted.house?.district : null, id = (x: number) => `029${String(x).padStart(2, "0")}`;
  return hd ? { county: hd.map(id), names: Object.fromEntries(hd.map((x) => [id(x), `State House district ${x}`])) } : { county: p.county, names: p.county_names };
}
/** A district's swing arrows with the 2026 House on one side; state legislatures have no votes by county. */
let shiftFocus: { from: { dem: ArrayLike<number>; rep: ArrayLike<number> }; to: { dem: ArrayLike<number>; rep: ArrayLike<number> } } | null = null;
async function focusShift(assign: ArrayLike<number>, d: number) {
  if (pairResults()[0] !== `${RESULTS}congress`) return false;
  const code = STATE, all = await loadCounties(code), p = data.precincts, race = all[d];
  if (code !== STATE || !swingFrom || pairResults()[0] !== `${RESULTS}congress`) return false;
  if (!race || !countyVotes(race, [1, 1, 0])) { focus.hide(); return false; } // (not a Democrat against a Republican)
  const { county, names } = resultPlaces(), dem = new Float64Array(p.n), rep = new Float64Array(p.n), seen = new Set<string>();
  for (let i = 0; i < p.n; i++) { // (each county part's votes on its first precinct)
    const k = `${assign[i]}|${county[i]}`;
    if (seen.has(k)) continue;
    seen.add(k);
    const r = all[assign[i]], v = r && countyVotes(r, r.p[county[i]]);
    if (v) { dem[i] = v[0]; rep[i] = v[1]; }
  }
  const own = { dem, rep }, to = swingTo ? own : { dem: vp.dem, rep: vp.rep }, from = swingTo ? swingFrom : own;
  shiftFocus = { from, to };
  focusRace = race;
  return focus.show(code, assign, d, { ...to, total: vp.total, county, area: p.area, county_names: names }, { a: bA, b: bB, id: bId }, { kind: "swing", from });
}
/** A county's hover there: the To side's votes, then the shift. */
function shiftPartRows(c: CountyPart): string {
  const sum = (v: ArrayLike<number>) => c.ids.reduce((a, i) => a + v[i], 0), { from, to } = shiftFocus!;
  const v = [sum(from.dem), sum(from.rep), sum(to.dem), sum(to.rep)] as const, r26 = focusRace?.p[c.county];
  return (swingTo ? (focusRace && r26 ? countyRows(focusRace, r26, esc) : `<div class="muted tt-note">No 2026 votes by county</div>`) : voteRows(c.dem, c.rep, c.total, false, true, undefined, thirdOf(c.ids))) +
    (v[0] + v[1] > 0 && v[2] + v[3] > 0 ? `<div class="tt-grid">${swingRowsHtml(...v)}</div>` : "");
}

/** The district's 2026 race by county; Alaska counts by state house district. */
let focusRace: CountyRace | null = null;
let focusVotes: () => [Float64Array, Float64Array] = () => [new Float64Array(0), new Float64Array(0)];
async function focusResults(assign: ArrayLike<number>, d: number) {
  const code = STATE, all = await loadCounties(code), race = all[d], p = data.precincts;
  if (code !== STATE || resultsKey !== "congress") return false;
  if (!race) { focus.hide(); return false; } // (unopposed, no votes counted)
  const { county, names } = resultPlaces();
  focusRace = race;
  focusVotes = () => { // (after another swing: each county's votes on its first precinct)
    const a = new Float64Array(p.n), b = new Float64Array(p.n);
    for (const c of focus.parts) { const v = swungCounty(race, race.p[c.county], swing); if (v) { a[c.ids[0]] = v[0]; b[c.ids[0]] = v[1]; } }
    return [a, b];
  };
  return focus.show(code, assign, d, { dem: p.dem, rep: p.rep, total: p.total, county, area: p.area, county_names: names },
    { a: bA, b: bB, id: bId }, { kind: "results", of: (x, c) => all[x] && swungCounty(all[x], all[x].p[c], swing), colors: raceColors(race) });
}

/** The open district's view again, for a new view shown (the same district). */
function refocus() {
  const assign = focusAssignment();
  if (focus?.district && assign && mode === "state") void focusShow(assign, focus.district);
}

/** A circles-view part's hover rows, for the view shown. */
function focusPartRows(c: CountyPart): string {
  if (swingFrom && shiftFocus && pairResults().length) return shiftPartRows(c);
  if (resultsKey === "congress" && focusRace) return countyRows(focusRace, [c.dem, c.rep, c.total - c.dem - c.rep], esc) + swingNote();
  if (swingFrom) return voteRows(c.dem, c.rep, c.total, false, true, undefined, thirdOf(c.ids)) + `<div class="tt-grid">${swingRows(c.ids)}</div>`;
  return voteRows(c.dem, c.rep, c.total, swing !== 0, true, undefined, thirdOf(c.ids));
}

// ------------------------------------------------------------------ plan selection

function setView(v: View) {
  if (optWorkers && v !== view) stopOptimizing?.(); // switching chamber stops the optimizer (its map so far is kept)
  if (pieceFocus && v !== view) setPieceFocus(null);
  if (!drawing && !isRaw(v)) v = mineView(v);
  view = v;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#view-buttons button")) {
    b.setAttribute("aria-checked", String(b.dataset.view === hostView()));
  }
  if (!map?.getSource(SRC)) return; // map not ready; the load handler calls setView again
  if (v === CUSTOM) syncCustom();
  if (drawing) { // (this chamber's own district colors, before the table's swatches are drawn)
    distColors = new Int32Array(0);
    applyDrawColors();
  }
  // single-district chambers (e.g. Alaska's at-large U.S. House seat) have no plans to choose
  $("plan-section").hidden = isRaw(v) || (v !== CUSTOM && (data.enacted[v]?.seats ?? 2) < 2 && planMode[v] !== "mine");
  $("custom-box").hidden = !drawing || v !== CUSTOM;
  if (drawing && v === CUSTOM) { renderCustomBox(); if (!customSeen) { customSeen = true; optSettings.target = "none"; renderOptControls(); } }
  applyPrecinctLines();
  $("metrics-section").hidden = isRaw(v);
  ensemble = null;
  optimized = null;
  refreshPlan();
  if (!isRaw(v) && v !== CUSTOM) { // (custom maps have no random or optimized maps)
    // results still being computed are missing for now: check again every minute, so the Random plans
    // and Optimized buttons switch on as each stage finishes (no reload needed)
    const gen = ++viewGen;
    const live = () => gen === viewGen;
    const code = STATE;
    const getOpt = () => loadOptimized(code, v)
      .then((o) => {
        if (!live()) return;
        if (!o) { setTimeout(() => live() && getOpt(), RETRY_MS); return; }
        if (o.meta.n_precincts !== data.precincts.n) { staleData(); return; }
        optimized = o;
        refreshPlan();
        renderOptControls(); // compactness levels for "Optimize this map"
      })
      .catch((err) => {
        console.error(err);
        $("opt-note").textContent = `Could not load these maps: ${err}`;
      });
    const getEns = () => loadEnsemble(code, v)
      .then((e) => {
        if (!live()) return;
        if (!e) { setTimeout(() => live() && getEns(), RETRY_MS); return; }
        if (e.stats.n_precincts !== data.precincts.n) { staleData(); return; }
        const p = data.precincts;
        orderPlans(e, data.enacted[v].seats, shares0, Float64Array.from({ length: p.n }, (_, i) => p.dem[i] + p.rep[i]));
        ensemble = e;
        if (e.plans) ensembleOrderFor = { ens: e, key: `${STATE}|${v}|${BASE_ELECTION}` }; // (in 2024 order now)
        refreshPlan();
      })
      .catch((err) => {
        console.error(err);
        console.warn(`could not load random plans: ${err}`);
      });
    getOpt();
    getEns();
  } else ++viewGen;
  if (v === CUSTOM) matchChamber();
}

/** A custom map with as many districts as one of the state's chambers is measured against that chamber's optimized maps:
 *  compactness on its scale and its levels in the polisher, and Evaluate. */
let matched: View | "" = "";
function matchChamber() {
  if (view !== CUSTOM) return;
  const n = data.enacted[CUSTOM].seats, code = STATE;
  const ch = repsTotal() ? undefined : Object.keys(data.enacted).find((k) => k !== CUSTOM && data.enacted[k].seats === n);
  if (optimized && matched === ch) return;
  const had = optimized !== null;
  optimized = null;
  matched = ch ?? "";
  if (had) refreshPlan();
  renderOptControls();
  if (!ch) return;
  void loadOptimized(code, ch).catch(() => null).then((o) => {
    if (!o || code !== STATE || view !== CUSTOM || matched !== ch || o.meta.n_precincts !== data.precincts.n) return;
    optimized = o;
    refreshPlan();
    renderOptControls();
  });
}

/** The state's data was rebuilt while this page was open: plans no longer match the loaded precincts. */
function staleData() {
  $("plan-note").textContent = "This state's data has been updated. Reload the page to see it.";
}

/** How far a district's population may be off in the chamber shown. */
const popTol = () => view === CUSTOM ? (drawing ? customTol : shownTol) : ensemble?.stats.pop_tolerance ?? (view === "congress" ? 0.01 : 0.05);
const pctTol = (t: number) => `±${+(t * 100).toFixed(2)}%`;

/** The assignment currently on the map (null in precinct view). */
function currentAssignment(): ArrayLike<number> | null {
  if (isRaw(view)) return null;
  if (drawing && drawings.has(view)) return drawings.get(view)!.assign;
  if (planMode[view] === "mine") return mineAssignment();
  if (planMode[view] === "ensemble" && ensemble && ensembleIndex >= 0) return planAssignment(ensemble, ensembleIndex);
  if (planMode[view] === "optimized" && optimized && optIndex >= 0) return optAssignment(optimized, optIndex);
  return enactedShown(view);  // (null when there is no enacted plan: no districts shown)
}

/** The random maps in slider order for the election shown (a swing map: its second election, whose
 *  votes the page uses; a population view: the election shown before it). */
let ensembleOrderFor: { ens: Ensemble; key: string } | null = null;
/** The random maps themselves, loaded when something needs them: Random plans, or another election's votes. */
let plansWait: Ensemble | null = null; // (asked for already)
function needPlans(then?: () => void) {
  const e = ensemble, v = view, code = STATE;
  if (!e || e.plans) { then?.(); return; }
  if (!then && plansWait === e) return;
  plansWait = e;
  loadPlans(e, code).then(() => {
    if (ensemble !== e || view !== v || STATE !== code) return;
    const p = data.precincts;
    orderPlans(e, data.enacted[v].seats, shares0, Float64Array.from({ length: p.n }, (_, i) => p.dem[i] + p.rep[i]));
    ensembleOrderFor = { ens: e, key: `${STATE}|${v}|${BASE_ELECTION}` };
    if (then) then(); else refreshPlan();
  }).catch((err) => {
    console.error(err);
    if (ensemble === e && planMode[v] === "ensemble") $("plan-note").textContent = "Could not load the random maps. Try again.";
  }).finally(() => { if (plansWait === e) plansWait = null; });
}
function orderEnsemble() {
  if (!ensemble?.plans) return;
  const key = `${STATE}|${view}|${electionId}`;
  if (ensembleOrderFor?.ens === ensemble && ensembleOrderFor.key === key) return;
  const kept = planAtPercentile(ensemble, planPct[view]); // (the same random map stays; the slider moves)
  const n = vp.n, tp = new Float64Array(n);
  for (let i = 0; i < n; i++) tp[i] = vp.dem[i] + vp.rep[i];
  orderPlans(ensemble, data.enacted[view].seats, electionId === BASE_ELECTION ? shares0 : sharesView0, tp, false);
  ensembleOrderFor = { ens: ensemble, key };
  planPct[view] = percentileOfPlan(ensemble, kept);
  $<HTMLInputElement>("pct").value = String(planPct[view]);
}

/** The optimized maps themselves, loaded when one is to be shown or compared with. */
function needOptPlans(then: () => void) {
  const o = optimized;
  if (!o) return;
  loadOptPlans(o, STATE).then(() => { if (optimized === o) then(); }).catch((err) => {
    console.error(err);
    if (optimized === o && !drawing) $("plan-note").textContent = "Could not load these maps. Try again.";
  });
}

function refreshPlan(forceIndex?: number) {
  focus?.hide();
  if (!isRaw(view) && ensemble && !ensemble.plans && (planMode[view] === "ensemble" || electionId !== BASE_ELECTION)) needPlans();
  if (!isRaw(view) && ensemble?.plans) {
    orderEnsemble();
    ensembleIndex = forceIndex ?? planAtPercentile(ensemble, planPct[view]);
  } else {
    ensembleIndex = -1;
  }
  if (carryFallback && !isRaw(view) && optimized && view === "congress") {
    carryFallback = false;
    optChoice[view] = carriedChoice(optimized, optChoice[view]);
  }
  optIndex = !isRaw(view) && optimized?.plans ? findPlan(optimized, optChoice[view]) : -1;
  if (optimized && !optimized.plans && !isRaw(view) && planMode[view] === "optimized") needOptPlans(() => refreshPlan());
  const assign = currentAssignment();
  // district lines: an edge is drawn when its two precincts are in different districts
  districtEdges = new Map();
  const cty = data.precincts.county;
  for (let k = 0; k < bA.length; k++) {
    const a = bA[k], b = bB[k], id = bId[k];
    const cut = assign ? assign[a] !== assign[b] : view === "counties" ? cty[a] !== cty[b] : false;
    if (cut !== Boolean(edgeCut[k])) {
      edgeCut[k] = cut ? 1 : 0;
      map.setFeatureState({ source: SRC, sourceLayer: "edges", id }, { cut });
    }
    if (cut && assign) {
      for (const d of [assign[a], assign[b]]) {
        if (!districtEdges.has(d)) districtEdges.set(d, []);
        districtEdges.get(d)!.push(id);
      }
    }
  }
  clearHover();
  recompute();
  followPinSoon();
}

/** The state view's subtitle: the race shown. */
function raceSubtitle(): string {
  if (swingFrom) return `Shift, ${raceLabel(swingPair.from)} → ${raceLabel(swingPair.to)}`;
  if (resultsKey) return resultsLabel(resultsKey).replace(/^(.*) 2026$/, "2026 $1 results");
  if (electionId === BASE_ELECTION) return "2024 presidential results";
  // "President 2020" -> "2020 presidential results", "U.S. Senate 2026" -> "2026 U.S. Senate results"
  const label = electionList.find((e) => e.id === electionId)?.label ?? electionId;
  const m = label.match(/^(.*\S)\s+(\d{4})$/);
  if (!m) return `${label} results`;
  const office = m[1] === "President" ? "presidential" : m[1] === "Governor" ? "gubernatorial" : m[1];
  return `${m[2]} ${office} results`;
}

function recompute() {
  const p = data.precincts;
  const keys = resultKeys();
  if (swingFrom && pairResults().some((x) => !keys.includes(x.slice(RESULTS.length)))) { // (another map: President 2024 in place of the results)
    const other = pairWithout();
    swingTo = null;
    swingFrom = !other ? null : swingPair.from === BASE_ELECTION ? p : swingFrom;
    resultsKey = null;
    showSlider(!swingFrom);
    renderSwingPair();
    applyDrawStyle();
    $<HTMLSelectElement>("election").value = swingFrom ? SWING_ID : electionId;
    paintOtherStates();
  }
  if (resultsKey && !keys.includes(resultsKey)) { // (another map: the votes before)
    putResults(null);
    applyDrawStyle();
    $<HTMLSelectElement>("election").value = BASE_ELECTION;
  }
  syncResultsMenu(keys);
  const won = shownResults();
  shares = swing === 0 ? sharesView0 : precinctShares(vp, swing);
  const assign = currentAssignment();
  result = assign ? withReps(evaluatePlan(ctxView, assign, data.enacted[view].seats, shares), repsTotal()) : null;
  const g = colorGroup && demo ? colorGroup : null;
  const sw = swingFrom;
  const byCounty = view === "counties" ? (sw ? countySwing(sw) : g ? countyGroupShares(g) : countyShares()) : null;
  const byDistrict = sw && result && assign ? districtSwing(sw, assign, data.enacted[view].seats)
    : g && result && assign ? districtShares(demo!, assign, data.enacted[view].seats)[g] : null;
  const precinctV = (i: number) => sw ? encodeShift(marginShift(sw.dem[i], sw.rep[i], vp.dem[i], vp.rep[i]))
    : g ? (isPacked(g) ? groupShare(demo!, g, [i]) : demo!.vap[i] > 0 ? groupCount(demo!, g, i) / demo!.vap[i] : NaN)
    : third ? thirdValue(shares[i], vp.dem[i] + vp.rep[i], third[i]) : shares[i];
  const thirdD = third && result && assign ? new Float64Array(data.enacted[view].seats + 1) : null;
  if (thirdD) for (let i = 0; i < p.n; i++) thirdD[assign![i]] += third![i];
  let thirdC: Map<string, number> | null = null; // (counties the third candidate won)
  if (third && byCounty && !sw && !g) {
    thirdC = new Map();
    for (const [c, ids] of countyPids) {
      let tp = 0;
      for (const i of ids) tp += vp.dem[i] + vp.rep[i];
      const v = thirdValue(byCounty.get(c) ?? NaN, tp, thirdOf(ids));
      if (v >= 2) thirdC.set(c, v);
    }
  }
  const wonV = won ? Array.from({ length: data.enacted[view].seats + 1 }, (_, d) => resultValue(won[d])) : null;
  const districtV = (d: number) => wonV ? wonV[d] : thirdD ? thirdValue(result!.share[d], result!.votes[d], thirdD[d]) : result!.share[d];
  if (map?.getSource(SRC)) {
    for (let i = 0; i < p.n; i++) {
      let v = drawing && colorBy === "precinct" ? precinctV(i)
        : byCounty ? (thirdC?.get(p.county[i]) ?? byCounty.get(p.county[i]) ?? NaN)
        : result && assign ? (assign[i] ? (byDistrict ? byDistrict[assign[i]] : districtV(assign[i])) : NaN) : precinctV(i);
      if (Number.isNaN(v)) v = -1;
      if (v !== shownValue[i]) {
        shownValue[i] = v;
        map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { v });
      }
    }
  }
  renderSwingLabel();
  const sub = document.getElementById("subtitle-race");
  if (sub) sub.textContent = raceSubtitle();
  if (drawing) renderDrawPanel();
  renderPlanNote();
  renderMapActions();
  renderPlanSection();
  renderSummary();
  listPlanSerial++;
  if (!drawing) renderDistrictList(assign);
}

/** State view: every district of the map shown, in numerical order, with its two-party margin at
 *  the race and swing shown (the swing map: its 2020 -> 2024 shift), shaded like the map. Hovering a row lights the
 *  district on the map. Districts without votes yet (drawing) show a dash. */
function renderDistrictList(assign: ArrayLike<number> | null) {
  const box = $("district-list");
  if (mode !== "state" || !assign || !result) { box.innerHTML = ""; $("districts-section").hidden = true; return; }
  const seats = data.enacted[view].seats, sw = swingFrom;
  let shift: Float64Array | null = null;
  if (sw) {
    const p = swingTo ?? vp, s = new Float64Array((seats + 1) * 4);
    for (let i = 0; i < assign.length; i++) {
      const k = assign[i] * 4;
      s[k] += sw.dem[i]; s[k + 1] += sw.rep[i]; s[k + 2] += p.dem[i]; s[k + 3] += p.rep[i];
    }
    shift = new Float64Array(seats + 1);
    for (let d = 1; d <= seats; d++) shift[d] = marginShift(s[4 * d], s[4 * d + 1], s[4 * d + 2], s[4 * d + 3]);
  }
  const rows: string[] = [], won = sw ? null : shownResults();
  const t3 = third && !shift ? new Float64Array(seats + 1) : null; // (a district the third candidate won: its lead over the next)
  if (t3) for (let i = 0; i < assign.length; i++) t3[assign[i]] += third![i];
  for (let d = 1; d <= seats; d++) {
    if (won) { // (a margin for one race between a Democrat and a Republican, else the winners' parties)
      const ks = won[d], s = ks?.length === 1 && ks[0].s === 1 && ks[0].w.length ? contestShare(ks[0]) : NaN;
      rows.push(`<div class="dist-row" data-d="${d}"><span>${d}</span><span>${!ks ? "—" : Number.isNaN(s) ? flatText(ks) : marginHtml(s)}</span></div>`);
      continue;
    }
    const top = Math.max(result.dem[d], result.votes[d] - result.dem[d]);
    if (t3 && t3[d] > top) {
      rows.push(`<div class="dist-row" data-d="${d}"><span>${d}</span><span><span style="color:${DEM_BLUE};font-weight:600">D+${ptsAbs(((t3[d] - top) / (t3[d] + top)) * 100)}</span></span></div>`);
      continue;
    }
    // black on white; the margin in party blue or red, darker for safer seats; a shift in one shade
    const m = shift ? shift[d] : result.votes[d] > 0 ? (2 * result.share[d] - 1) * 100 : NaN;
    const txt = Number.isNaN(m) ? "—" : shift && m === 0 ? "none"
      : shift ? `<span style="color:${m >= 0 ? DEM : REP};font-weight:600">${partyPts(m)}</span>`
      : marginHtml(result.share[d]) + (result.reps ? ` · ${repsSplit(result.reps.dem[d], result.reps.rep[d])}` : "");
    rows.push(`<div class="dist-row" data-d="${d}"><span>${d}</span><span>${txt}</span></div>`);
  }
  box.className = `district-list${view !== "congress" ? " long" : ""}${result.reps ? " reps" : ""}`; // (legislative chambers scroll)
  box.innerHTML = rows.join("");
  $("districts-section").hidden = false;
}

function wireDistrictList() {
  for (const id of ["district-list", "summary"]) wireDistrictRows($(id)); // (summary: the closest 2026 races)
}

function wireDistrictRows(box: HTMLElement) {
  box.addEventListener("mouseover", (e) => {
    const r = (e.target as HTMLElement).closest<HTMLElement>(".dist-row");
    const assign = currentAssignment();
    if (!r || !assign || !map) return;
    const d = Number(r.dataset.d);
    hideTooltip();
    setHighlight(districtEdges.get(d) ?? []);
    setLit(`list${d}:${planKeyForList()}`, () => {
      const out: number[] = [];
      for (let i = 0; i < assign.length; i++) if (assign[i] === d) out.push(i);
      return out;
    });
  });
  box.addEventListener("mouseout", (e) => {
    const r = (e.target as HTMLElement).closest(".dist-row");
    if (!r || r.contains(e.relatedTarget as Node | null) || !map) return;
    clearHover();
  });
}
/** (a lit key that changes with the map shown, so a row never lights a previous map's precincts) */
let listPlanSerial = 0;
const planKeyForList = () => listPlanSerial;

/** Swing map: each county's 2020 -> 2024 shift (as the map's feature-state value). */
function countySwing(sw: { dem: number[]; rep: number[] }): Map<string, number> {
  const p = vp, out = new Map<string, number>();
  for (const [c, ids] of countyPids) {
    let a = 0, b = 0, d = 0, r = 0;
    for (const i of ids) { a += sw.dem[i]; b += sw.rep[i]; d += p.dem[i]; r += p.rep[i]; }
    out.set(c, encodeShift(marginShift(a, b, d, r)));
  }
  return out;
}

/** Swing map: each district's 2020 -> 2024 shift (feature-state value), indexed by district number. */
function districtSwing(sw: { dem: number[]; rep: number[] }, assign: ArrayLike<number>, seats: number): Float64Array {
  const p = swingTo ?? vp, s = new Float64Array((seats + 1) * 4), out = new Float64Array(seats + 1).fill(-1);
  for (let i = 0; i < assign.length; i++) {
    const k = assign[i] * 4;
    s[k] += sw.dem[i]; s[k + 1] += sw.rep[i]; s[k + 2] += p.dem[i]; s[k + 3] += p.rep[i];
  }
  for (let d = 1; d <= seats; d++) out[d] = encodeShift(marginShift(s[4 * d], s[4 * d + 1], s[4 * d + 2], s[4 * d + 3]));
  return out;
}

/** A group's share of each county's voting-age population. */
function countyGroupShares(g: Group): Map<string, number> {
  const out = new Map<string, number>();
  for (const [c, ids] of countyPids) out.set(c, groupShare(demo!, g, ids));
  return out;
}

/** Under the Shown menu, while a group colors the map: what light and dark mean. */
function renderGroupLegend() {
  let el = document.getElementById("group-legend");
  if (!el) {
    $("swing-pair").insertAdjacentHTML("afterend", '<div id="group-legend" class="muted" hidden></div>');
    el = $("group-legend");
  }
  // (no swing color bar or scale; no income / density scale; a single group, degree: no legend)
  el.hidden = !(colorGroup === "largest" || colorGroup === "density") || (mode === "us" ? usSwing : swingFrom !== null);
  if (el.hidden) return;
  if (colorGroup === "largest") {
    el.innerHTML = `<div class="largest-key">${LARGEST_ORDER.map((g) =>
      `<span><i style="background:${LARGEST_COLORS[g][1]}"></i>${esc(g === "white" ? "White" : GROUP_LABELS[g])}</span>`).join("")}</div>`;
  } else if (colorGroup === "density") {
    el.innerHTML = `<div class="largest-key"><span><i style="background:${URBAN_HEX}"></i>Urban</span><span><i style="background:${RURAL_HEX}"></i>Rural</span></div>`;
  }
}

/** Two-party Harris share of each county (with the current swing). */
function countyShares(): Map<string, number> {
  const p = vp, out = new Map<string, number>();
  for (const [c, ids] of countyPids) {
    let d = 0, t = 0;
    for (const i of ids) { const tp = p.dem[i] + p.rep[i]; if (tp > 0 && !Number.isNaN(shares[i])) { d += shares[i] * tp; t += tp; } }
    out.set(c, t > 0 ? d / t : NaN);
  }
  return out;
}

// ------------------------------------------------------------------ panels

function renderPlanNote() {
  const note = $("plan-note");
  if (isRaw(view)) {
    note.innerHTML = "";
    return;
  }
  const ch = data.enacted[view];
  if (drawing) return;
  if (planMode[view] === "mine") {
    const m = mineMap(), of = m?.saved?.nat ? natMap(m.saved.nat)?.name : undefined;
    note.innerHTML = m ? `<b>${esc(m.name || "Unsaved map")}</b>${minePick === "shared" ? " (not saved)" : minePick.startsWith("draw:") && m.name ? " (not saved)" : ""}, ${of ? `${esc(data.precincts.name)}'s part, ` : ""}` +
      `${esc(sizeText(m.seats, m.reps ?? 0))}${m.tol ? `, population limit ${pctTol(m.tol)}${m.reps ? " of one rep's population" : ""}` : ""}` : "";
    const a = m && mineAssignment(), warn = a ? pieceWarnings(a, m.seats) : [];
    if (warn.length) note.insertAdjacentHTML("beforeend", `<br>${warn.join(" · ")}`);
    return;
  }
  if (planMode[view] === "optimized") {
    const e = optimized && optIndex >= 0 ? optimized.meta.plans[optIndex] : null;
    note.innerHTML = e ? `${esc(noteLabel(choiceLabel(optChoice[view])))}${describeOpt(e) && ` ${info(`${describeOpt(e)}.`)}`}` : "Loading maps…";
  } else if (planMode[view] === "ensemble") {
    note.innerHTML = ensemble && ensembleIndex >= 0
      ? `Random map (#${ensembleIndex + 1} of ${int(ensemble.stats.n_plans)})`
      : "Loading random maps…";
  } else if (!ch.plan) {
    note.innerHTML = "No enacted map yet";
  } else {
    const old = earlierShown(view), e = old ?? ch;
    const by = ch.seats > 1 ? mapMaker(data.code, view, old?.id ?? "") : null; // (who drew it)
    const plan = by?.plan ?? e.plan!, date = by?.date ?? e.enacted;
    note.innerHTML = `${esc(plan.split(" (")[0])}${date && !/^passed by /.test(old?.note ?? "") ? `, ${old && / never used$/.test(old.note) ? "adopted" : "enacted"} ${esc(date)}` : ""}${old ? `, ${esc(old.note)}` : ""}` +
      (by?.label ? `<br>Drawn by: <b>${esc(by.label)}</b> ${info(esc(by.note), "Who drew this map")}` : "");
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
  /** a high value favors Democrats: the percentile is shaded by party */
  party?: boolean;
}

/** "R gerrymander" -> "Republican gerrymander", under the Map section. */
const noteLabel = (l: string) => l.replace(/^R /, "Republican ").replace(/^D /, "Democratic ").replace(/^./, (x) => x.toUpperCase());

function describeOpt(e: OptEntry): string {
  switch (e.kind) {
    case "proportional":
      return "Each party's share of the seats is as close as possible to its share of the vote, in 2024 and after statewide swings";
    case "competitive":
      return "Most districts within 45–55%, without favoring either party";
    case "typical":
      return "Districts as safe and as close as in the average random map";
    case "symmetric":
      return "Both parties win about the same number of seats with the same share of the vote";
    case "compact":
      return "Most compact map found";
    case "compact_county":
      return "Most compact map found within the county split limit";
    case "fewest_splits":
      return "Fewest county splits found, then most compact";
    case "minority":
      return "Each racial group's seats are as close as possible to its share of the state's adults";
    default:
      return ""; // (gerrymanders: the settings already say it)
  }
}

const signedPts = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}`;
const METRICS: MetricRow[] = [
  { label: "Democratic seats", stat: "dem_seats", value: (r) => r.demSeats, fmt: (x) => `${Math.round(x)}`, hint: "Districts Harris won.", rel: "percentile", party: true },
  { label: "Efficiency gap", stat: "eg", value: (r) => r.eg, fmt: signedPct, hint: "Wasted Republican votes minus wasted Democratic votes, as a share of all votes. Above 0 favors Democrats.", rel: "percentile", party: true },
  { label: "Mean–median", stat: "mean_median", value: (r) => r.meanMedian, fmt: (x) => `${signedPts(x)} pts`, hint: "The median district's Harris share minus the average district's. Above 0 favors Democrats.", rel: "percentile" },  // (no party color: its sign misleads in lopsided states)
  { label: "Competitive districts", stat: "competitive", value: (r) => r.competitive, fmt: (x) => `${Math.round(x)}`, hint: "Districts where each party has 45–55% of the vote.", rel: "percentile" },
  { label: "Compactness", stat: "pp_mean", value: (r) => r.ppMean, fmt: (x) => x.toFixed(3), hint: "Polsby–Popper score. 1 means every district is a circle.", rel: "best" },
  { label: "County splits", stat: "county_splits", value: (r) => r.countySplits, fmt: (x) => `${Math.round(x)}`, hint: "A county divided among 3 districts counts as 2.", rel: "none" },
];

/** Every precinct is assigned and no district is empty: the map can be measured. */
const allDrawn = (dr: { seats: number; count: ArrayLike<number> }) =>
  dr.count[0] === 0 && Array.from({ length: dr.seats }, (_, k) => dr.count[k + 1]).every((c) => c > 0);

/** Editing: the Results section of the map being drawn. Nothing is counted while it is closed. */
function renderDrawResults() {
  const dr = drawings.get(view), ch = data.enacted[view];
  if (!dr || $("draw-results").classList.contains("shut")) return;
  const plans: PlanRow[] = ch.district ? [["Enacted", evaluatePlan(ctx, ch.district, ch.seats, shares0), ch.district]] : [];
  const whole = allDrawn(dr);
  if (whole) plans.push(["Your map", withReps(evaluatePlan(ctx, dr.assign, ch.seats, shares0), repsTotal()), dr.assign]);
  renderSeatHero(ch.seats);
  renderMetricsTable(plans);
  if (!plans.length && !ensemble) $("placement").innerHTML = ""; // (a custom map under way: nothing to list yet)
  if (!whole) $("placement").insertAdjacentHTML("beforeend", `<p class="planline">Assign ${dr.count[0] ? "every precinct" : "precincts to every district"} to see the metrics.</p>`);
  if (!ensemble?.plans && ensemble && electionId !== BASE_ELECTION) needPlans(); // (the chart's random maps in another election)
}

function renderPlanSection() {
  if (isRaw(view)) return;
  const ch = data.enacted[view];
  if (drawing) { renderDrawResults(); return; } // (editing: the tools and Results only)
  const mode = planMode[view];
  for (const b of document.querySelectorAll<HTMLButtonElement>("#plan-buttons button, #plan-buttons-opt button")) {
    const group = b.dataset.group;
    b.setAttribute("aria-checked", String(b.dataset.plan === (view === CUSTOM ? "mine" : mode) && (!group || (group === "gerry") === (optChoice[view]?.kind === "gerrymander"))));
    const host = data.enacted[hostView()], away = view === CUSTOM; // (away: a map of another size than the chamber's; its plans load on the way back)
    b.disabled = (b.dataset.plan === "ensemble" && !ensemble && !away) || (b.dataset.plan === "optimized" && !optimized && !away) ||
      (b.dataset.plan === "enacted" && !host?.district);
    b.hidden = (b.dataset.plan !== "mine" && b.dataset.plan !== "enacted" && (host?.seats ?? 2) < 2) ||
      (!!optimized && ((group === "gerry" && optimized.meta.gerrymanders === false) || (group === "fair" && !fairKinds(optimized).length)));
    if (b.dataset.plan === "enacted") b.title = host?.district ? "" : "No enacted map yet";
  }
  const olds = earlierMaps(view), menu = $<HTMLSelectElement>("before-menu"), oldShown = earlierShown(view);
  menu.hidden = mode !== "enacted" || !olds.length;
  if (!menu.hidden) {
    menu.innerHTML = `<option value="">Current map</option>` + olds.map((x) => `<option value="${esc(x.id)}">${esc(earlierName(x))}</option>`).join("");
    menu.value = oldShown?.id ?? "";
  }
  $("ensemble-controls").hidden = mode !== "ensemble";
  renderOptimizedControls(mode === "optimized");
  $<HTMLInputElement>("pct").value = String(planPct[view]);
  const st = ensemble?.stats ?? null;

  // Metrics use zero swing, like the ensemble statistics.
  const plans: PlanRow[] = ch.district ? [["Enacted", evaluatePlan(ctx, ch.district, ch.seats, shares0), ch.district]] : [];
  if (oldShown) plans.push([earlierName(oldShown), evaluatePlan(ctx, oldShown.district, ch.seats, shares0), oldShown.district]);
  if (ensemble && st && mode === "ensemble" && ensembleIndex >= 0) {
    const a = planAssignment(ensemble, ensembleIndex);
    const shown = evaluatePlan(ctx, a, ch.seats, shares0);
    plans.push([`Random #${ensembleIndex + 1}`, shown, a]);
    if (import.meta.env.DEV) {
      // parity check: client metrics must match pipeline/core/metrics.py
      const bad = METRICS.filter((m) => st[m.stat] !== undefined && Math.abs(m.value(shown) - (st[m.stat] as number[])[ensembleIndex]) > 1e-4)
        .map((m) => `${m.label}: ${m.value(shown)} vs ${(st[m.stat] as number[])[ensembleIndex]}`);
      console[bad.length ? "error" : "info"](`metric parity plan ${ensembleIndex}: ${bad.length ? "MISMATCH " + bad.join("; ") : "OK"}`);
    }
  }

  if (optimized && mode === "optimized" && optIndex >= 0) {
    const a = optAssignment(optimized, optIndex);
    const shown = evaluatePlan(ctx, a, ch.seats, shares0);
    const lab = choiceLabel(optChoice[view]); // (table header: the setting alone, e.g. "R gerrymander")
    plans.push([lab.charAt(0).toUpperCase() + lab.slice(1), shown, a]);
    if (import.meta.env.DEV) {
      const e = optimized.meta.plans[optIndex];
      const bad = METRICS.filter((m) => e[m.stat] !== undefined && Math.abs(m.value(shown) - (e[m.stat] as number)) > 1e-4).map((m) => m.label);
      console[bad.length ? "error" : "info"](`metric parity optimized ${optIndex}: ${bad.length ? "MISMATCH " + bad.join("; ") : "OK"}`);
    }
  }
  let whole = false;
  if (mode === "mine") {
    const a = mineAssignment();
    whole = !!a && !Array.prototype.includes.call(a, 0) && new Set(Array.from(a)).size === ch.seats; // (no district empty)
    if (a && whole) plans.push(["Your map", withReps(evaluatePlan(ctx, a, ch.seats, shares0), repsTotal()), a]);
  }
  renderSeatHero(ch.seats);
  renderMetricsTable(plans);
  const mine = mode === "mine" && !whole ? mineAssignment() : null;
  if (mine) {
    $("gerry-hero").hidden = true;
    if (!plans.length && !st) $("placement").innerHTML = "";
    $("placement").insertAdjacentHTML("beforeend", `<p class="planline">Assign ${Array.prototype.includes.call(mine, 0) ? "every precinct" : "precincts to every district"} to see the metrics.</p>`);
  }
  if (import.meta.env.DEV) updateEvalButton(whole);
  const waits = !!ensemble && !ensemble.plans && electionId !== BASE_ELECTION; // (every random map is recounted)
  if (waits) needPlans();
  if (!ensemble || !st || waits) {
    $("ensemble-box").hidden = true;
    $("hist-bottom").hidden = true;
    return;
  }
  $("ensemble-box").hidden = false;
  placeHistogram(false);  // (always in the Plan section)
  $("ens-count").textContent = `${int(st.n_plans)} random maps${resultsKey ? ", 2024 president" : ""}`;
  // (the race shown: "Independent" where one stands in the Democrat's place)
  $("hist-party").textContent = DEM_WORD;
  $("pct-few").textContent = `fewest ${DEM_LETTER} seats`;
  $("pct-most").textContent = `most ${DEM_LETTER} seats`;
  // The histogram counts seats at the election shown, with no swing (the swing slider doesn't change it): for 2024 the
  // random plans' own statistics; for another election, every random plan recounted with that election's votes
  // (2026-12-06). The enacted / shown marks and the two-party vote below follow the same election.
  const base = electionId === BASE_ELECTION;
  const sE0 = base ? shares0 : precinctShares(vp, 0);
  histSeats = base ? st.dem_seats : electionSeats(sE0);
  const seatsAt = (a: ArrayLike<number> | null) => a ? evaluatePlan(ctxView, a, ch.seats, sE0).demSeats : undefined;
  const enactedE = base ? plans[0]?.[1].demSeats : seatsAt(ch.district ?? null);
  const shownE = base ? plans[1]?.[1].demSeats : plans.length > 1 ? seatsAt(currentAssignment()) : undefined;
  const vote0 = statewideShare(vp, sE0);
  $("hist").innerHTML = histogramSvg({ ...st, dem_seats: histSeats }, { enacted: enactedE, ...(oldShown ? { before: shownE, beforeLabel: oldShown.label } : { shown: shownE }),
    voteNote: `Two-party vote: ${(vote0 * 100).toFixed(1)}% ${DEM_LETTER} (${(ch.seats * vote0).toFixed(1)} of ${ch.seats} seats)` });
  if (mode === "ensemble") {
    $("pct-label").textContent = `${ordinal(planPct[view])} · ${DEM_LETTER} ${histSeats[ensembleIndex] ?? "…"} seats`;
  }
}

/** Metrics table: one column per plan, plus the random plans' median; percentiles under partisan rows. */
/** A metrics-table column: name, metrics, and the plan itself. */
type PlanRow = [string, PlanResult, ArrayLike<number>?];

/** A partisan row's percentile: gray at the 50th, darkening to blue toward the 100th (more
 *  Democratic than the random maps) and to red toward the 0th. */
function pctileColor(q: number): string {
  const t = Math.min(1, Math.abs(q - 50) / 50), to = q >= 50 ? "#0e3d7e" : "#7c1616", from = "#9a9a9a";
  const h = (c: string, k: number) => parseInt(c.slice(1 + 2 * k, 3 + 2 * k), 16);
  return `#${[0, 1, 2].map((k) => Math.round(h(from, k) + t * (h(to, k) - h(from, k))).toString(16).padStart(2, "0")).join("")}`;
}

/** The shown map's gerrymander grade, large at the top of the metrics, with the enacted map's beside it;
 *  what it means and what it compares are in its bubble. plans: the table's columns, the shown map last. */
function renderGerryScore(plans: PlanRow[]) {
  const el = $("gerry-hero"), b = ensemble?.gerry;
  const undrawn = drawing && !allDrawn(drawings.get(view)!); // (no score until the map is whole)
  el.hidden = !b || !plans.length || undrawn;
  if (el.hidden || !b) return;
  const s = plans.map(([, r]) => gerryScore(b, r.share.subarray(1, b.seats + 1)));
  const mid = b.competitive[b.competitive.length >> 1];
  const tip = "Maps get a worse grade for giving one party more seats than random maps do, and for having fewer competitive districts.<br><br>" +
    plans.map(([name, r], i) => `<b>${esc(name)}:</b> ${r.demSeats} ${DEM_WORD} seat${r.demSeats === 1 ? "" : "s"}, ${s[i].competitive} competitive.`).join("<br>") +
    `<br><b>Typical random map:</b> ${+b.random.toFixed(1)} ${DEM_WORD} seat${b.random === 1 ? "" : "s"}, ${mid} competitive.`;
  const grade = (x: GerryScore) => `<span class="gs-num"${gerryParty(x) ? ` style="color:${x.lean > 0 ? DEM : REP}"` : ""}>${gerryGrade(x)}</span>`;
  const last = s[s.length - 1];
  const party = DEM_LETTER === "I" && last.lean > 0 ? "independents" : gerryParty(last); // (NE and SD Senate)
  el.innerHTML = `<span class="gs-lbl">Gerrymander grade ${info(tip, "About the gerrymander grade")}</span>` +
    (plans.length > 1 ? `<span class="gs-ref">${esc(plans[0][0])}: ${grade(s[0])}</span>` : "") + grade(last) +
    (party ? `<span class="gs-of">favors<br>${party}</span>` : last.points >= 6.5 ? `<span class="gs-of gs-few">few<br>competitive<br>districts</span>` : "");
}

/** Racial representation: the minority setting's squared loss for each map, with its percentile
 *  among the random plans and their median (pipeline/ensembles/ensemble.py --minority-gaps) when the stats have it. */
function representationRow(plans: PlanRow[], randomCol: boolean): string {
  if (!demo || repsTotal()) return ""; // (one winner per district)
  const v = plans.map(([, r, a]) => (a ? minorityLoss(a, r.share.length - 1)?.loss ?? null : null));
  if (v.every((x) => x === null)) return "";
  const vals = ensemble?.stats.minority_gap ?? null;
  const pctile = (x: number) => (x < 1 ? "&lt;1st" : x > 99 ? "&gt;99th" : ordinal(x));
  const cell = (x: number | null) => x === null ? "<td>—</td>"
    : `<td>${x.toFixed(2)}${vals ? `<span class="pctile">${pctile(percentileOf(x, vals))}</span>` : ""}</td>`;
  return `<tr title="How far each racial group's seats are from its share of adults. 0 is proportional.">` +
    `<th scope="row">Racial representation gap</th>${v.map(cell).join("")}` +
    `${randomCol ? `<td class="muted">${vals ? median(vals).toFixed(2) : ""}</td>` : ""}</tr>`;
}

function renderMetricsTable(plans: PlanRow[]) {
  renderGerryScore(plans);
  const st = ensemble?.stats ?? null;
  const bestPP = optimized ? Math.max(optimized.meta.max_pp, optimized.meta.max_pp_county) : null;
  // a county-following map's compactness is a share of the most compact county-following map's
  const e = !drawing && planMode[view] === "optimized" && optimized && optIndex >= 0 ? optimized.meta.plans[optIndex] : null;
  const shownCounty = !!e && (!!e.county || e.kind.endsWith("_county") || e.kind === "fewest_splits");
  const pctile = (x: number) => (x < 1 ? "&lt;1st" : x > 99 ? "&gt;99th" : ordinal(x));
  const head = plans.map(([name]) => `<th>${esc(name)}</th>`).join("") + (st ? "<th>Random maps<br><span class=\"muted\">median</span></th>" : "");
  // (districts of several reps: not the measures that need one winner per district)
  const rows = METRICS.filter((m) => !repsTotal() || ["dem_seats", "pp_mean", "county_splits"].includes(m.stat)).map((m) => {
    const vals = st && st[m.stat] !== undefined ? (st[m.stat] as number[]) : null;
    const cells = plans.map(([, r], i) => {
      const cty = shownCounty && i === plans.length - 1;
      const v = m.value(r);
      const q = vals ? percentileOf(v, vals) : 50;
      const p = m.rel === "percentile" && vals ? `<span class="pctile"${m.party ? ` style="color:${pctileColor(q)}"` : ""}>${pctile(q)}</span>`
        : m.rel === "best" && bestPP ? `<span class="pctile" title="0%: least compact random maps. 100%: most compact map found">${compactPct(v, cty)}% compact</span>` : "";
      // (partisan rows: the value in its percentile's shade too)
      const vs = m.party && m.rel === "percentile" && vals ? ` style="color:${pctileColor(q)}"` : "";
      return `<td><span${vs}>${m.fmt(v)}</span>${p}</td>`;
    }).join("");
    return `<tr title="${esc(m.hint)}"><th scope="row">${m.label}</th>${cells}${vals ? `<td class="muted">${m.fmt(median(vals))}</td>` : ""}</tr>`;
  }).join("") + representationRow(plans, !!st);
  $("placement").innerHTML = `
    <table class="placement">
      <thead><tr><th class="basis">2024 presidential votes</th>${head}</tr></thead>
      <tbody>${rows}</tbody>
    </table>`;

}

/** Big Democratic vs Republican seat numbers for the plan on the map (at the current swing). */
function renderSeatHero(seats: number) {
  if (!result) {
    $("seat-hero").innerHTML = "";
    return;
  }
  const won = shownResults();
  if (won) { // (the 2026 seats and margins; the random maps' ranges are of 2024 votes)
    $("seat-hero").innerHTML = resultsSummary([won], seats - Object.keys(won).length) + districtOrderSvg(Array.from({ length: seats }, (_, k) => districtShare(won[k + 1])), null, powerSeats());
    return;
  }
  const d = result.demSeats, tied = result.tied, districts = seats, reps = result.reps;
  if (reps) seats = reps.total;
  let r = seats - d - tied;
  if (reps) r = reps.rep.reduce((a, b) => a + b, 0);
  else if (drawing || view === CUSTOM || planMode[view] === "mine") { // districts with no votes yet don't count for either party
    r = 0;
    for (let k = 1; k <= seats; k++) if (result.votes[k] > 0 && result.share[k] < 0.5 && !isTied(result.share[k])) r++;
  }
  const dw = (d / seats) * 100, tw = (tied / seats) * 100;
  $("seat-hero").innerHTML = `
    <div class="hero-row" role="img" aria-label="${d} ${DEM_WORD} and ${r} Republican seats of ${seats}${tied ? `, ${tied} tied` : ""}">
      <div class="hero dem"><span class="hero-num" style="color:${DEM}">${d}</span><span class="hero-lbl">${DEM_WORD}</span></div>
      <div class="hero-mid">of ${seats} seats${tied ? ` · <b style="color:${TIED}">${tied} tied</b>` : ""}</div>
      <div class="hero rep"><span class="hero-num" style="color:${REP}">${r}</span><span class="hero-lbl">Republican</span></div>
    </div>
    <div class="seat-bar hero-bar">
      ${d ? `<span style="width:${dw}%;background:${DEM}"></span>` : ""}
      ${tied ? `<span style="width:${tw}%;background:${TIED}"></span>` : ""}
      ${r ? `<span style="width:${(r / seats) * 100}%;background:${REP};margin-left:auto"></span>` : ""}
      <i class="majority" style="left:50%"></i>
    </div>
    ` +
    districtOrderSvg(Array.from({ length: districts }, (_, k) => (result!.votes[k + 1] > 0 ? result!.share[k + 1] : NaN)), currentRanges(), reps ? undefined : powerSeats());
}

/** The ordered district chart's random-plan ranges at the election and swing shown. A new swing first moves the last
 *  ranges by the change in swing, then recounts the plans once the slider rests (big chambers take ~0.1 s). */
let ranges: { key: string; swing: number; r: RankRanges } | null = null;
let rangesTimer = 0;
function currentRanges(): RankRanges | null {
  clearTimeout(rangesTimer);
  if (!ensemble || (drawing && drawings.get(view)!.count[0] > 0)) return null;
  if (!ensemble.plans && electionId !== BASE_ELECTION) return null; // (until they are loaded)
  const key = `${STATE}|${view}|${electionId}|${ensemble.stats.n_plans}`;
  if (ranges?.key === key && ranges.swing === swing) return ranges.r;
  if (!ensemble.plans && ranges?.key !== key) ranges = { key, swing: 0, r: rangesOf(ensemble.sorted!, data.enacted[view].seats) };
  if (ranges?.key === key) {
    const by = swing - ranges.swing, move = (v: number[]) => v.map((x) => Math.min(1, Math.max(0, x + by)));
    if (ensemble.plans) rangesTimer = window.setTimeout(() => { if (mode === "state" && !isRaw(view) && data) { ranges = null; renderSeatHero(data.enacted[view].seats); } }, 200);
    return { ...ranges.r, lo: move(ranges.r.lo), mid: move(ranges.r.mid), hi: move(ranges.r.hi) };
  }
  const tp = Float64Array.from({ length: vp.n }, (_, i) => vp.dem[i] + vp.rep[i]);
  ranges = { key, swing, r: rankRanges(ensemble, data.enacted[view].seats, shares, tp) };
  return ranges.r;
}

/** Hovering a district in the ordered chart: its votes and its rank's random-plan range, and the district lit on the map. */
function wireDistrictOrder() {
  const box = $("seat-hero");
  box.addEventListener("mousemove", (e) => {
    const t = (e.target as Element).closest?.<SVGRectElement>(".do rect.hit");
    const assign = currentAssignment();
    if (!t || !result || !assign) { hideTooltip(); if (map) clearHover(); return; }
    const d = Number(t.dataset.d), r = Number(t.dataset.r), won = shownResults(), rg = won ? null : currentRanges();
    const share = result.share[d], n = box.querySelectorAll(".do rect.hit").length;
    const rank = rankText(r, n, n === result.seats && !result.reps ? powerSeats() : undefined);
    const note = `<div class="muted tt-note">${rg ? `Random maps: median and middle 90% for the ${rank}` : rank[0].toUpperCase() + rank.slice(1)}</div>`;
    markOrder(d);
    if (map) {
      setHighlight(districtEdges.get(d) ?? []);
      setLit(`list${d}:${planKeyForList()}`, () => {
        const ids: number[] = [];
        for (let i = 0; i < assign.length; i++) if (assign[i] === d) ids.push(i);
        return ids;
      });
    }
    if (won) { showTooltip(`<div class="tt-title">District ${d} · ${marginHtml(districtShare(won[d]))}</div>` + contestRows(won[d], esc) + swingNote() + note, e.clientX, e.clientY); return; }
    showTooltip(`<div class="tt-title">District ${d} · ${marginHtml(share)}</div>` +
      voteRows(result.dem[d], result.votes[d] - result.dem[d], result.allVotes[d], swing !== 0, true, undefined,
        thirdOf(third ? Array.from(assign, (_, i) => i).filter((i) => assign[i] === d) : [])) +
      (rg ? `<div class="tt-grid"><span>Random maps</span><span style="white-space:nowrap">${marginHtml(rg.mid[r])} (${marginHtml(rg.lo[r])} – ${marginHtml(rg.hi[r])})</span></div>` : "") +
      note, e.clientX, e.clientY);
  });
  box.addEventListener("mouseleave", () => { hideTooltip(); if (map) clearHover(); });
}

const lastFair: Record<string, OptChoice["kind"]> = {}; // each chamber's fair map shown last
/** Gerrymanders or Fair maps: the kind shown there before, or its first one. */
function pickGroup(h: View, gerry: boolean) {
  const c = optChoice[h];
  if (gerry === (c.kind === "gerrymander")) return;
  c.alt = 0;
  if (gerry) { lastFair[h] = c.kind; c.kind = "gerrymander"; return; }
  c.kind = lastFair[h] ?? fairKinds(h === view ? optimized : null)[0] ?? "compact";
}
/** The kinds of fair map there are. */
const fairKinds = (o: Optimized | null) => OPT_KINDS.map(([k]) => k).filter((k): k is OptChoice["kind"] => k !== "gerry_rep" && k !== "gerry_dem" &&
  (!o || o.meta.plans.some((e) => (e.kind as string).startsWith(k))));

/** The county setting's split limit, in words. */
function countyLimitText(meta: { county_split_cap: number; min_county_splits: number }): string {
  return meta.county_split_cap === 0
    ? "No county is split."
    : `At most ${meta.county_split_cap} county splits (fewest found: ${meta.min_county_splits}).`;
}

function renderOptimizedControls(show: boolean) {
  $("optimized-box").hidden = !show;
  if (!show || !optimized) return;
  const c = optChoice[view];
  const meta = optimized.meta;
  const noGerry = meta.gerrymanders === false;  // (trial statehouses with fair maps only: no gerrymander buttons)
  // (statehouses, 2026-12-20: power gerrymanders only) a party's maps are its Power setting
  if (c.kind === "gerrymander" && c.margin !== POWER_MARGIN && !meta.plans.some((e) => e.kind === "gerrymander") &&
      meta.plans.some((e) => e.kind === "power")) {
    c.margin = POWER_MARGIN;
    c.alt = 0;
    setTimeout(() => refreshPlan(), 0);
  }
  if (noGerry && c.kind === "gerrymander") {
    c.kind = "compact";
    c.alt = 0;
    setTimeout(() => refreshPlan(), 0);
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#opt-kinds button")) {
    const k = b.dataset.kind!;
    const on = c.kind === "gerrymander" ? k === (c.target === "rep" ? "gerry_rep" : "gerry_dem") : k === c.kind;
    b.setAttribute("aria-checked", String(on));
    b.hidden = false;
    if (k === "gerry_rep" || k === "gerry_dem") {  // (a party with no map at all: not clickable)
      b.hidden = noGerry;
      const t = k === "gerry_rep" ? "rep" : "dem";
      b.disabled = !meta.plans.some((e) => (e.kind === "gerrymander" || e.kind === "power") && e.target === t); // (statehouses: power maps only)
      b.title = b.disabled ? `${t === "rep" ? "Republicans" : "Democrats"} can't win a seat here` : "";
    } else if (k === "minority") {  // (hidden where a state has none yet)
      b.hidden = !meta.plans.some((e) => (e.kind as string).startsWith("minority"));
    } else if (k === "fewest_splits") {  // (maps picked before 2026-12-18 have none: hidden)
      b.hidden = !meta.plans.some((e) => e.kind === "fewest_splits");
    } else if (k === "typical" || k === "symmetric") {  // (states optimized before these maps existed: none yet)
      b.disabled = !meta.plans.some((e) => (e.kind as string).startsWith(k));
      b.title = b.disabled ? `No ${k === "typical" ? "average random" : "symmetric"} map for this state yet` : "";
    }
    if ((k === "gerry_rep" || k === "gerry_dem") !== (c.kind === "gerrymander")) b.hidden = true; // (the other group's)
  }
  const gerry = c.kind === "gerrymander";
  $("gerry-controls").hidden = !gerry;
  $("county-controls").hidden = !(gerry || COUNTY_KINDS.has(c.kind));
  // levels only as high as a map reaches: the highest level with a map for this party and county mode (e.g. Arizona's
  // county-following maps stop at 60%)
  const allLevels = floorLevels(optimized, c.county);
  const reached = allLevels.filter((lv) => meta.plans.some((e) => (e.kind === "gerrymander" || e.kind === "power") &&
    e.target === c.target && e.county === c.county && Math.abs((e.pp_floor ?? 0) - lv) < 1e-9));
  const levels = gerry && reached.length ? allLevels.slice(0, allLevels.indexOf(reached[reached.length - 1]) + 1) : allLevels;
  const slider = $<HTMLInputElement>("pp-floor");
  slider.max = String(levels.length - 1);
  slider.value = String(Math.min(c.floorIndex, levels.length - 1));
  const f = levels[Number(slider.value)];
  $("pp-floor-label").textContent = f > 0 ? `≥ ${compactPct(f, c.county)}% compact` : "no limit";
  $("pp-floor-max").textContent = `${compactPct(levels[levels.length - 1], c.county)}% compact`;
  const margins = new Set(meta.plans.filter((e) => e.kind === "gerrymander").map((e) => e.margin ?? 0));
  if (meta.plans.some((e) => e.kind === "power")) margins.add(POWER_MARGIN); // (trial: power gerrymanders)
  $("margin-section").hidden = margins.size === 1 && margins.has(POWER_MARGIN); // (statehouses: power maps only, nothing to choose)
  // margins at which no map wins this party a single seat at the current compactness floor and county setting
  // (e.g. R +20 in Maine, or D +20 at the strictest floor): greyed out
  // In reach is never greyed out while it has a map: with no seat winnable at all (e.g. Democrats in West Virginia)
  // it shows the map where the party comes closest
  const hasMap = (m: number) => meta.plans.some((e) => gerryEntry(e, c.target, m, c.county) &&
    Math.abs((e.pp_floor ?? 0) - f) < 1e-9);
  const hopeless = new Set([...margins].filter((m) => m < 0 || m === POWER_MARGIN ? !hasMap(m) : !meta.plans.some((e) =>
    e.kind === "gerrymander" && e.target === c.target && e.margin === m && e.county === c.county &&
    Math.abs((e.pp_floor ?? 0) - f) < 1e-9 && (e.wins ?? 0) > 0)));
  const was = c.margin;
  if (!margins.has(c.margin) || (gerry && hopeless.has(c.margin))) {
    // fall back to "Any"; with no "Any" map either, to In reach
    const reach = [...margins].find((m) => m < 0);
    c.margin = !hopeless.has(0) && margins.has(0) ? 0 : reach !== undefined && !hopeless.has(reach) ? reach : 0;
    c.alt = 0;
    if (c.margin !== was) setTimeout(() => refreshPlan(), 0); // show the map for the margin we fell back to (none to fall
    // back to, e.g. a chamber with fair maps only: redrawing would never end)
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#margin-buttons button")) {
    const m = Number(b.dataset.margin);
    b.hidden = !margins.has(m); // small maps optimize fewer margins: show only those
    b.disabled = hopeless.has(m);
    b.title = b.disabled ? `With these settings, no map found gives ${c.target === "rep" ? "Republicans" : "Democrats"} a seat${byMargin(m)}${m > 0 ? " points" : ""}` : "";
    b.setAttribute("aria-checked", String(m === c.margin));
  }
  ($("county-box") as HTMLInputElement).checked = c.county;
  $("county-label").title = countyLimitText(meta);
  const cn = $("county-note");
  cn.hidden = !(gerry && c.county);
  cn.textContent = countyLimitText(meta);
  const e = optIndex >= 0 ? meta.plans[optIndex] : null;
  let line = "";
  if (gerry && e && e.kind === "power") {
    const party = c.target === "rep" ? "R" : "D";
    const today = c.target === "rep" ? meta.seats - e.dem_seats : e.dem_seats;
    const [nMaj, nSup] = e.power_seats ?? [0, 0, 0];
    // (no chances on screen -- they make no sense out of context; the seats and the thresholds only)
    line = `${today} ${party} seats in 2024 (majority ${nMaj} of ${meta.seats}, supermajority ${nSup})`;
  }  // (gerrymanders: no seats / upper-limit line)
  const alts = findPlans(optimized, c);
  let step = "";
  if (alts.length > 1) {
    const k = Math.min(c.alt, alts.length - 1);
    step = `<span class="alt-step"><button type="button" data-step="-1" aria-label="Previous map"${k === 0 ? " disabled" : ""}>‹</button>` +
      `${k + 1} of ${alts.length}<button type="button" data-step="1" aria-label="Next map"${k === alts.length - 1 ? " disabled" : ""}>›</button></span>`;
  }
  // the seats line, then the "1 of N" selector (it wraps to the next row if it doesn't fit)
  $("opt-note").innerHTML = `<span>${line}</span>${step}`;
}

function voteRowsStatewide(state: number): string {
  const p = vp;
  let tp = 0, total = 0;
  for (let i = 0; i < p.n; i++) {
    tp += p.dem[i] + p.rep[i];
    total += p.total[i];
  }
  return voteRows(state * tp, (1 - state) * tp, total, false, false, undefined, third ? third.reduce((a, b) => a + b, 0) : 0);
}

/** The statewide vote (floating box). The per-chamber seat bars that sat under it were removed:
 *  the metrics' seat count above already shows the seats. */
function renderSummary() {
  const state = statewideShare(vp, shares);
  $("statewide").innerHTML =
    `<div class="statewide"><div class="statewide-h">Statewide${swing ? " (with swing)" : ""}</div>` +
    voteRowsStatewide(state) + `</div>`;
  const won = shownResults();
  if (won) $("statewide").innerHTML = resultsVote(resultsKey === "congress" ? "Statewide U.S. House vote" : `${resultsLabel(resultsKey!).replace(/ 2026$/, "")} vote`, [won]);
  setSummary(won ? closestResults(won) : "");
}

/** D seats of every random plan at the histogram's election (2024: the plans' statistics). */
let histSeats: number[] = [];
let electionSeatsCache: { key: string; seats: number[] } | null = null;
/** Every random plan's Democratic seats with another election's votes (precinct shares sE0, no swing); cached per
 *  chamber and election. */
function electionSeats(sE0: Float64Array): number[] {
  // (the state is part of the key: every state has the same election ids, e.g. pres2020, and a key without it gave the
  // next state the previous state's recount)
  const key = `${STATE}|${view}|${electionId}|${ensemble!.stats.n_plans}`;
  if (electionSeatsCache?.key === key) return electionSeatsCache.seats;
  const ens = ensemble!, seats = data.enacted[view].seats, n = vp.n;
  const tp = new Float64Array(n);
  for (let i = 0; i < n; i++) tp[i] = vp.dem[i] + vp.rep[i];
  const d = new Float64Array(seats + 1), t = new Float64Array(seats + 1);
  const out: number[] = [];
  for (let k = 0; k < ens.stats.n_plans; k++) {
    const a = planAssignment(ens, k);
    d.fill(0); t.fill(0);
    // (precincts without votes have no share -- NaN -- and are skipped: NaN x 0 would void the district's sum)
    for (let i = 0; i < n; i++) if (tp[i] > 0) { d[a[i]] += sE0[i] * tp[i]; t[a[i]] += tp[i]; }
    let w = 0;
    for (let x = 1; x <= seats; x++) if (t[x] > 0 && d[x] / t[x] > 0.5 && !isTied(d[x] / t[x])) w++;
    out.push(w);
  }
  electionSeatsCache = { key, seats: out };
  return out;
}

/** The random-plan histogram: at the bottom of the panel while an optimized map is shown, at the top (under the
 *  plan buttons) for enacted and random plans. */
let histHome: { parent: Node; next: Node | null } | null = null;
function placeHistogram(bottom: boolean) {
  const box = $("ensemble-box"), slot = $("hist-bottom");
  if (!histHome) histHome = { parent: box.parentNode!, next: box.nextSibling };
  if (bottom && box.parentNode !== slot) slot.appendChild(box);
  else if (!bottom && box.parentNode === slot) histHome.parent.insertBefore(box, histHome.next);
  slot.hidden = !bottom;
}

/** The Seats section's content; the section hides when empty. */
function setSummary(html: string) {
  $("summary").innerHTML = html;
  $("seats-section").hidden = !html;
}

// ------------------------------------------------------------------ hover

/** " won by 10+" (positive margin), " won or within 5 points" (negative margin: districts the party wins or loses by
 *  less, i.e. that flip in a good year for it), "" for any margin. */
const byMargin = (m: number) => m === POWER_MARGIN ? ", power" : m > 0 ? ` won by ${Math.round(m * 200)}+` : m < 0 ? ` winnable with a ${Math.round(-m * 200)}-point swing` : "";

/** Two candidate rows: votes and percentage of all votes cast (third parties included in the total).
 *  The leader is bold. `swung` labels swing estimates. */
function voteRows(dem: number, rep: number, total: number, swung: boolean, note = true,
  who?: { dem: string; rep: string; letter: string; color: string }, thirdVotes = 0): string {
  if (!(total > 0)) return `<div class="tt-votes"><span></span><span>No votes</span><span></span><span></span></div>`;
  const digits = gapDigits(dem, rep, total);
  const row = (name: string, color: string, votes: number, lead: boolean) => {
    const cls = lead ? ' class="lead"' : "";
    return `<span class="dot" style="background:${color}"></span><span${cls}>${name}</span>` +
      `<span${cls}>${int(votes)}</span><span${cls}>${pct(votes / total, digits)}</span>`;
  };
  const showThird = !who && third !== null, extra = showThird ? thirdVotes : 0;
  const w = who ?? { dem: candNames.dem, rep: candNames.rep, letter: DEM_LETTER, color: DEM };
  return `<div class="tt-votes">${row(`${w.dem} (${w.letter})`, w.color, dem, dem > Math.max(rep, extra))}${row(`${w.rep} (R)`, REP, rep, rep > Math.max(dem, extra))}` +
    `${showThird ? row(`${candNames.third} (D)`, DEM_BLUE, extra, extra > Math.max(dem, rep)) : ""}</div>` +
    (note && swung ? `<div class="muted tt-note">Estimated with ${$("swing-label").textContent}</div>` : "");
}

/** What the mouse is over in a state's map, looked up once per frame. Units drawn at low zoom have hairline gaps between
 *  them (and a tile being redrawn shows nothing for a moment): there the popup stays with a unit a few pixels away instead
 *  of blinking off. Away from every unit (water, other states) it closes. */
const HOVER_GAP_PX = 4;
let hoverPoint: { x: number; y: number } | null = null, overUnit = false;
const hoverSoon = oncePerFrame(() => {
  if (mode !== "state" || !hoverPoint || focus?.district || !map.getLayer("precinct-fill")) return;
  const { x, y } = hoverPoint, r = HOVER_GAP_PX, layers = ["precinct-fill"];
  let features = map.queryRenderedFeatures([x, y], { layers });
  if (!features.length && overUnit) features = map.queryRenderedFeatures([[x - r, y - r], [x + r, y + r]], { layers });
  if (!features.length) {
    if (!overUnit || !map.isSourceLoaded(SRC)) return; // (already left: the popup may be a neighboring state's; or tiles still loading)
    overUnit = false;
    clearHover();
    return;
  }
  if (!overUnit) { overUnit = true; clearUsHover(); map.getCanvas().style.cursor = "default"; }
  const assign = drawing ? null : currentAssignment(); // (in a gap between units of the same district: that district)
  const same = assign ? features.find((f) => litKey === `d${assign[Number(f.id)]}`) : undefined;
  onHover({ point: hoverPoint, features: [same ?? features[0]] } as unknown as MapLayerMouseEvent);
});

/** The precinct view's popup. */
function precinctTip(pid: number): string {
  const p = vp, share = shares[pid], tp = p.dem[pid] + p.rep[pid], t = thirdOf([pid]);
  const county = p.county_names[p.county[pid]] ?? p.county[pid];
  return `
    <div class="tt-title">${unitTitle(pid, county, precinctName(pid))}</div>
    ${swing && tp > 0 ? voteRows(share * tp, (1 - share) * tp, p.total[pid], true, true, undefined, t) : voteRows(p.dem[pid], p.rep[pid], p.total[pid], false, true, undefined, t)}
    <div class="tt-grid">${swingRows([pid])}
      <span>Population</span><span>${int(p.pop[pid])}</span>
      ${demo ? demoRow(demo, [pid], colorGroup) : ""}
    </div>${estimatedNote(pid)}`;
}

function onHover(e: MapLayerMouseEvent) {
  if (focus?.district) return; // (the circles view has its own hover)
  const f = e.features?.[0];
  if (!f || typeof f.id !== "number") return;
  const pid = f.id;
  map.getCanvas().style.cursor = "default";
  const assign = currentAssignment();
  let html: string;
  if (drawing && assign && colorBy === "partisan" && assign[pid]) {
    // while drawing, colored by district totals: the whole district under the cursor, its votes in the election shown
    // and its voting-age population by group (as in View mode)
    const d = assign[pid], dr = drawings.get(view)!, p = vp;
    setHoverPrecinct(null);
    const ids: number[] = [];
    let dem = 0, rep = 0, total = 0;
    for (let i = 0; i < assign.length; i++) if (assign[i] === d) { ids.push(i); dem += p.dem[i]; rep += p.rep[i]; total += p.total[i]; }
    setLit(`draw${d}:${dr.count[d]}:${dr.pop[d]}`, () => ids);
    const st = drawStats(d);
    const sw = swing !== 0 && dem + rep > 0;
    html = `<div class="tt-title">District ${d}</div>
      ${sw ? voteRows(st.share * (dem + rep), (1 - st.share) * (dem + rep), total, true, true, undefined, thirdOf(ids)) : voteRows(dem, rep, total, false, true, undefined, thirdOf(ids))}
      <div class="tt-grid">${swingRows(ids)}<span>Population</span><span>${int(st.pop)} (${signedPct(st.dev)})</span>
        ${demo ? demoRow(demo, ids, colorGroup) : ""}</div>
      <div class="muted tt-note">${unitTitle(pid, p.county_names[p.county[pid]] ?? p.county[pid], precinctName(pid))}</div>`;
  } else if (drawing && assign) {
    // while drawing: the precinct under the cursor and its district; the selected district stays outlined
    setLit("", () => []);
    setHoverPrecinct(pid);
    const p = vp;
    const county = p.county_names[p.county[pid]] ?? p.county[pid];
    const d = assign[pid];
    const tp = p.dem[pid] + p.rep[pid], sh = shares[pid];
    html = `<div class="tt-title">${unitTitle(pid, county, precinctName(pid))}</div>
      ${swing && tp > 0 ? voteRows(sh * tp, (1 - sh) * tp, p.total[pid], true, true, undefined, thirdOf([pid])) : voteRows(p.dem[pid], p.rep[pid], p.total[pid], false, true, undefined, thirdOf([pid]))}
      <div class="tt-grid">${swingRows([pid])}<span>Population</span><span>${int(p.pop[pid])}</span>
        <span>District</span><span>${d ? d : "unassigned"}</span>
        ${demo ? demoRow(demo, [pid], colorGroup) : ""}</div>` + (d ? (() => {
        const s = drawStats(d);
        return `<div class="muted tt-note">District ${d}: ${int(s.pop)} people (${s.devText})` +
          `${Number.isNaN(s.share) ? "" : `, ${marginLabel(s.share)}`}${s.reps && !Number.isNaN(s.share) ? `, ${repsText(dhondt(s.share, s.reps))}` : ""}.</div>`;
      })() : "");
  } else if (assign && result) {
    const ch = data.enacted[view];
    const d = assign[pid];
    const box = $("map").getBoundingClientRect(), x = box.left + e.point.x, y = box.top + e.point.y;
    const key = `${listPlanSerial}|${d}`;
    if (key === tipKey && litKey === `d${d}` && !$("tooltip").hidden) { placeTooltip(x, y); return; } // (the same district: only moved)
    markOrder(d);
    setHighlight(districtEdges.get(d) ?? []);
    setHoverPrecinct(null);
    setLit(`d${d}`, () => {
      const out: number[] = [];
      for (let i = 0; i < assign.length; i++) if (assign[i] === d) out.push(i);
      return out;
    });
    const members = litPids;
    html = `
      <div class="tt-title">${esc(ch.label)} district ${d}</div>
      ${resultsKey ? contestRows(shownResults()?.[d], esc) + swingNote() : voteRows(result.dem[d], result.votes[d] - result.dem[d], result.allVotes[d], swing !== 0, true, undefined, thirdOf(members))}
      <div class="tt-grid">${!resultsKey && view === "congress" && planMode[view] === "enacted" && !earlierShown(view) ? winnerRow(STATE, d) : ""}${swingRows(members)}
        <span>Population</span><span>${int(result.pop[d])}</span>
        ${result.reps && d ? `<span>Reps</span><span>${repsText({ dem: result.reps.dem[d], rep: result.reps.rep[d], tied: result.reps.mem[d] - result.reps.dem[d] - result.reps.rep[d] })}</span>` : ""}
        ${demo ? demoRow(demo, members, colorGroup) : ""}
      </div>`;
    showTooltip(html, x, y);
    tipKey = key;
    return;
  } else if (view === "counties") {
    const p = vp, c = p.county[pid], ids = countyPids.get(c) ?? [pid];
    setHighlight([]);
    setHoverPrecinct(null);
    setLit(`c${c}`, () => ids);
    let dem = 0, rep = 0, total = 0, pop = 0;
    for (const i of ids) { dem += p.dem[i]; rep += p.rep[i]; total += p.total[i]; pop += p.pop[i]; }
    const sh = countyShares().get(c) ?? NaN, tp = dem + rep;
    html = `
      <div class="tt-title">${esc(p.county_names[c] ?? c)}</div>
      ${swing && tp > 0 && !Number.isNaN(sh) ? voteRows(sh * tp, (1 - sh) * tp, total, true, true, undefined, thirdOf(ids)) : voteRows(dem, rep, total, false, true, undefined, thirdOf(ids))}
      <div class="tt-grid">${swingRows(ids)}
        <span>Population</span><span>${int(pop)}</span>
        ${demo ? demoRow(demo, ids, colorGroup) : ""}
      </div>`;
  } else {
    setHighlight([]);
    setHoverPrecinct(pid);
    setLit(`p${pid}`, () => [pid]);
    html = precinctTip(pid);
  }
  const box = $("map").getBoundingClientRect();
  showTooltip(html, box.left + e.point.x, box.top + e.point.y);
}

function showTooltip(html: string, x: number, y: number) {
  const tip = $("tooltip");
  tip.innerHTML = html;
  tip.hidden = false;
  tipKey = "";
  placeTooltip(x, y);
}

let tipKey = ""; // the district (and the plan shown) the tooltip is about, while hovering the map
function placeTooltip(x: number, y: number) {
  const tip = $("tooltip");
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${x + 16 + tw <= window.innerWidth ? x + 16 : Math.max(8, x - tw - 16)}px`; // (narrow screens: not past the left edge)
  tip.style.top = `${Math.min(y + 16, window.innerHeight - th - 8)}px`;
}

function hideTooltip() {
  $("tooltip").hidden = true;
}

/** The district hovered on the map (or in the chart) marked in the ordered chart. */
function markOrder(d: number | null) {
  for (const el of $("seat-hero").querySelectorAll(".do .on")) el.classList.remove("on");
  if (d === null) return;
  for (const el of $("seat-hero").querySelectorAll(`.do [data-d="${d}"]`)) el.classList.add("on");
}

function clearHover() {
  markOrder(null);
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
  // draw mode: the precinct's short water crossings (up to 2 km of open water)
  if (map.getLayer("water-links-hover")) {
    map.setFilter("water-links-hover", (pid !== null && drawing
      ? ["all", ["==", ["get", "kind"], "water"], ["any", ["==", ["get", "a"], pid], ["==", ["get", "b"], pid]]]
      : ["==", ["get", "a"], -1]) as never);
  }
}

// ------------------------------------------------------------------ drawing mode

const drawFill = () => ["match", ["coalesce", ["feature-state", "c"], -1],
  ...DISTRICT_PALETTE.flatMap((c, i) => [i, c]), UNASSIGNED_COLOR] as never;

/** May a district holding both ends of graph edge k rely on it? Not through a precinct's separate land piece, and
 *  a water link only if every precinct it passes over is in the same district (as the pipeline's rule). */
function edgeUsable(assign: ArrayLike<number>, k: number): boolean {
  if (data.noRely.has(k)) return false;
  const l = data.links[String(k)];
  if (!l || !l.over.length) return true;
  const d = assign[ctx.ea[k]];
  return l.over.every((p) => assign[p] === d);
}

/** Pieces of every district over the connections it may rely on (index 1..seats; 0 for an empty district). `peopled`: a
 *  piece where nobody lives doesn't count as one apart (the warnings; 2026-12-26). */
function usablePieces(assign: ArrayLike<number>, seats: number, peopled = false): Int32Array {
  const parent = Int32Array.from({ length: assign.length }, (_, i) => i);
  const find = (x: number): number => { while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; } return x; };
  for (let k = 0; k < ctx.ea.length; k++) {
    const a = ctx.ea[k], b = ctx.eb[k];
    if (assign[a] && assign[a] === assign[b] && edgeUsable(assign, k)) { const x = find(a), y = find(b); if (x !== y) parent[x] = y; }
  }
  const roots = Array.from({ length: seats + 1 }, () => new Set<number>());
  const any = new Uint8Array(seats + 1);
  for (let i = 0; i < assign.length; i++) if (assign[i]) { any[assign[i]] = 1; if (!peopled || data.precincts.pop[i] > 0) roots[assign[i]].add(find(i)); }
  return Int32Array.from(roots, (r, d) => Math.max(r.size, any[d]));
}

/** Districts relying on a water link that crosses one another district relies on (the crossing rule, as in the
 *  pipeline): {district: the other district}. A link is relied on when its district falls apart without it. */
function crossingConflicts(assign: ArrayLike<number>, seats: number): Map<number, number> {
  const out = new Map<number, number>();
  if (!data.crossings.length) return out;
  const base = usablePieces(assign, seats);
  const needed = (k: number): number => {
    const d = assign[ctx.ea[k]];
    if (!d || assign[ctx.eb[k]] !== d) return 0;
    const without = usablePiecesExcept(assign, d, k);
    return without > base[d] ? d : 0;
  };
  for (const [k1, k2] of data.crossings) {
    const d1 = needed(k1), d2 = d1 ? needed(k2) : 0;
    if (d1 && d2 && d1 !== d2) { out.set(d1, d2); out.set(d2, d1); }
  }
  return out;
}

/** Pieces of district d over the connections it may rely on, leaving out graph edge `skip`. */
function usablePiecesExcept(assign: ArrayLike<number>, d: number, skip: number): number {
  const parent = new Map<number, number>();
  const find = (x: number): number => { while (parent.get(x)! !== x) { const p = parent.get(parent.get(x)!)!; parent.set(x, p); x = p; } return x; };
  for (let i = 0; i < assign.length; i++) if (assign[i] === d) parent.set(i, i);
  for (let k = 0; k < ctx.ea.length; k++) {
    if (k === skip) continue;
    const a = ctx.ea[k], b = ctx.eb[k];
    if (assign[a] === d && assign[b] === d && edgeUsable(assign, k)) { const x = find(a), y = find(b); if (x !== y) parent.set(x, y); }
  }
  const roots = new Set<number>();
  for (const i of parent.keys()) roots.add(find(i));
  return roots.size;
}

/** Connected pieces of district d (largest first), over every allowed connection. */
function districtPieces(assign: ArrayLike<number>, d: number): Int32Array {
  const lab = new Int32Array(assign.length).fill(-1);
  const sizes: number[] = [];
  const nbr: number[][] = [];
  for (let k = 0; k < ctx.ea.length; k++) {
    const a = ctx.ea[k], b = ctx.eb[k];
    if (assign[a] !== d || assign[b] !== d || !edgeUsable(assign, k)) continue;
    (nbr[a] ??= []).push(b); (nbr[b] ??= []).push(a);
  }
  for (let i = 0; i < assign.length; i++) {
    if (assign[i] !== d || lab[i] >= 0) continue;
    const id = sizes.length, stack = [i];
    lab[i] = id; let size = 0;
    while (stack.length) {
      const u = stack.pop()!; size += data.precincts.pop[u] + 1;
      for (const v of nbr[u] ?? []) if (lab[v] < 0) { lab[v] = id; stack.push(v); }
    }
    sizes.push(size);
  }
  const order = sizes.map((_, i) => i).sort((x, y) => sizes[y] - sizes[x]);
  const rank = new Int32Array(sizes.length);
  order.forEach((id, r) => { rank[id] = r; });
  for (let i = 0; i < lab.length; i++) if (lab[i] >= 0) lab[i] = rank[lab[i]];
  return lab;
}

// ---- viewing and editing (one page in place of the View and Draw tabs). Viewing shows any map, the visitor's own
// included, with everything known about it. Edit opens a copy with only the tools around it, and leaving asks once whether to save it.
// A map in My maps is edited itself and saved as it is drawn on. `drawings` holds the map being edited, and each chamber's unsaved
// one (left by a page closed while editing)
interface CopyInfo { link?: string; name?: string } // link: the saved map being edited, which is saved as it is drawn on
const copies = new Map<string, CopyInfo>(); // about each entry of `drawings`
interface EditState {
  chamber: View;
  cont: boolean; // an unsaved map from before is worked on
  nat: string | null; // part of a national map
  start: { assign: Uint16Array; seats: number; tol: number; reps: number };
  label: string; // what it was started from
  from: ShownMap | null; // the map shown before, offered to start from (its name: what it is)
  before: { host: View; mode: PlanMode; minePick: string; mineHost: View | ""; election: string; group: Group | null }; // the map last shown in Explore
  saved?: string; // the map in My maps that Save or Save a copy last made
}
let edit: EditState | null = null;
/** A map open without being kept anywhere: from a link or a file. */
interface SharedMap { state: string; v?: string; chamber: View; seats: number; tol?: number; reps?: number; assign: ArrayLike<number>; name: string }
let shared: SharedMap | null = null;

const firstChamber = (): View => (data.enacted.congress ? "congress" : Object.keys(data.enacted).find((k) => k !== CUSTOM) ?? CUSTOM) as View;

/** The map on the screen, viewed or edited. */
interface ShownMap { chamber: View; seats: number; tol?: number; reps?: number; assign: ArrayLike<number>; name: string }
function shownMap(): ShownMap | null {
  if (!STATE || mode !== "state" || isRaw(view)) return null;
  if (drawing) {
    const dr = drawings.get(view);
    return dr ? { chamber: view, seats: dr.seats, assign: dr.assign, name: copies.get(view)?.name ?? "", ...(view === CUSTOM ? { tol: customTol, reps: customReps } : {}) } : null;
  }
  const assign = currentAssignment();
  if (!assign) return null;
  if (planMode[view] === "mine") {
    const m = mineMap();
    return m ? { chamber: m.chamber, seats: m.seats, tol: m.tol, reps: m.reps, assign, name: m.name } : null;
  }
  return { chamber: view, seats: data.enacted[view].seats, assign, name: "" };
}

/** The Explore and Draw tabs, and Edit and Save under the map's name. */
function renderMapActions() {
  $("map-actions").hidden = drawing || mode !== "state" || !STATE || isRaw(view); // (not on precincts and counties)
  const m = drawing ? null : shownMap();
  $("mode-tabs").hidden = mode !== "state" || !STATE || !newKinds().length;
  $("tab-explore").setAttribute("aria-selected", String(!drawing));
  $("tab-draw").setAttribute("aria-selected", String(drawing));
  // the unsaved map of this chamber (or a custom one), when another is shown (not in the My maps list)
  const own = [hostView(), ...(TRIAL ? [CUSTOM] : [])].filter((ch, i, all) => !isRaw(ch as View) && all.indexOf(ch) === i && drawings.has(ch) && !(ch === CUSTOM && customNat) && !(minePick === `draw:${ch}` && planMode[view] === "mine"));
  $("unsaved-note").hidden = drawing || mode !== "state" || !own.length;
  $("unsaved-note").innerHTML = own.map((ch) => `<button type="button" class="linkish" data-ch="${ch}">Open your unsaved ${ch === CUSTOM ? "custom " : ""}map</button>`).join("<br>");
  $<HTMLButtonElement>("edit-map").disabled = $<HTMLButtonElement>("save-map").disabled = $<HTMLButtonElement>("share-map").disabled = !m || (m.seats < 2 && planMode[view] !== "mine");
}

/** Fill the slot of custom maps: the state's unsaved one, or its part of a national map (null: none kept). */
async function openCustom(natId: string | null) {
  const code = STATE;
  await flushSave();
  const nm = natMap(natId), share = nm ? natSeats(nm)[code] : 0;
  let j: { n: number; v?: string; seats: number; plan: string; tol?: number; reps?: number; name?: string } | null = null;
  if (nm && share) j = natEntry(nm.id, code);
  else try { j = JSON.parse(localStorage.getItem(saveKey(code, CUSTOM)) ?? "null"); } catch { /* (storage blocked) */ }
  // (districts of several reps: a new map starts from one district)
  const reps = nm && share ? (nm.multi ? share : 0) : j?.reps ?? 0;
  const seats = nm && share && !nm.multi ? share : j?.seats ?? 1;
  const plan = j ? await savedPlan(j, j.seats).catch(() => null) : null;
  if (STATE !== code) return;
  customNat = nm && share ? nm.id : null;
  drawings.delete(CUSTOM);
  copies.delete(CUSTOM);
  if (!customNat && !plan?.some((d) => d > 0)) return;
  customTol = customNat ? nm!.tol : j?.tol ?? customPref().tol;
  customReps = reps;
  drawings.set(CUSTOM, new Drawing(data, seats, plan ?? new Uint16Array(data.precincts.n)));
  copies.set(CUSTOM, customNat ? { name: nm!.name } : { name: j?.name });
}

interface EditStart { chamber: View; plan?: ArrayLike<number>; seats?: number; tol?: number; reps?: number; link?: MyMap; name?: string; cont?: boolean; random?: boolean; label?: string } // label: what the map is while nothing is changed on it
/** Start editing: a copy of a plan, one of the visitor's saved maps (`link`), or their unsaved one (`cont`). */
async function startEdit(s: EditStart) {
  const code = STATE, ch = s.chamber;
  if (drawing) return;
  await flushSave();
  if (code !== STATE || drawing) return;
  const cont = drawings.has(ch) && !!s.cont;
  closeNotice();
  if (!cont && drawings.has(ch) && !(ch === CUSTOM && customNat) && !(await askReplace(ch))) return;
  if (code !== STATE || drawing) return;
  const steps = s.link && s.link.n === data.precincts.n && !(await isOld(code, s.link.v)) ? await readHistory(s.link.id, s.link.plan) : null;
  if (code !== STATE || drawing) return;
  if (!cont) {
    const seats = s.seats ?? data.enacted[ch].seats;
    if (ch === CUSTOM) { customNat = null; customTol = s.tol ?? customPref().tol; customReps = s.reps ?? 0; }
    drawings.set(ch, new Drawing(data, seats, s.plan ?? new Uint16Array(data.precincts.n)));
    if (steps) drawings.get(ch)!.history = steps;
    copies.set(ch, { link: s.link?.id, name: s.link?.name ?? s.name });
  }
  enterEdit(ch, cont, s.label ?? s.name);
  if (s.random) startRandom();
}

const onPhone = () => matchMedia("(max-width: 760px), (max-height: 500px)").matches; // (or on its side)

/** Editing another map takes the place of the unsaved one left by a closed page (a warning): true to go on. */
function askReplace(ch: View): Promise<boolean> {
  $("notice-title").textContent = "You have an unsaved map";
  $("notice-body").innerHTML = `<p class="planline">Editing another map will delete it.</p>`;
  noticeButtons("Cancel", `<button type="button" data-act="drop" class="danger">Delete it and continue</button><button type="button" data-act="open" class="primary">Open unsaved map</button>`);
  $("notice").hidden = false;
  const body = $("notice");
  return new Promise((done) => {
    noticeClosed = () => done(false);
    const act = (a: string, go: () => void) => body.querySelector(`[data-act="${a}"]`)!.addEventListener("click", () => { noticeClosed = null; closeNotice(); go(); });
    act("open", () => { done(false); void startEdit({ chamber: ch, cont: true }); });
    act("drop", () => done(true));
  });
}

/** The state's part of a national map. */
async function editNatPart(natId: string) {
  const code = STATE;
  if (drawing) return;
  await openCustom(natId);
  const x = natEntry(natId, code), steps = x && x.n === data?.precincts.n && !(await isOld(code, x.v)) ? await readHistory(x.id, x.plan) : null;
  if (code !== STATE || drawing || !customNat) return;
  if (steps) drawings.get(CUSTOM)!.history = steps;
  enterEdit(CUSTOM, false);
}

function enterEdit(ch: View, cont: boolean, label = "Current map") {
  const dr = drawings.get(ch)!, nat = ch === CUSTOM ? customNat : null, host = hostView();
  edit = { chamber: ch, cont, nat, label, from: exploredMap(),
    start: { assign: Uint16Array.from(dr.assign), seats: dr.seats, tol: customTol, reps: customReps },
    before: { host, mode: view === CUSTOM ? "mine" : planMode[host], minePick, mineHost, election: shownId(), group: colorGroup } };
  if (ch === CUSTOM) data.enacted[CUSTOM].seats = dr.seats;
  selDistrict = Math.min(selDistrict, dr.seats);
  $("opt-status").textContent = "";
  putEditing(true);
  setView(ch);
  applyDrawStyle();
  if (colorBy === "district") resetShown(); // (Districts coloring: "Shown" hidden, the table on 2024)
  $("panel").scrollTop = 0;
}

/** The panel and the map's tools for editing or viewing. */
function putEditing(on: boolean) {
  drawing = on;
  painting = false;
  pieceFocus = null;
  focus?.hide();
  if (on) { clearPin(); search?.clear(); }
  $("search").hidden = on;
  $("panel").classList.toggle("drawing", on);
  $("draw-section").hidden = !on;
  // (one set of results: in the Draw panel while editing, else in its own section)
  $(on ? "draw-results" : "metrics-section").querySelector(".fold-h")!.after($("gerry-hero"), $("seat-hero"), $("placement"));
  syncShownVisible();
  if (on) {
    renderOptControls();
    shownColor = new Int32Array(data.precincts.n).fill(-2);
    distColors = new Int32Array(0);
    selShown = new Uint8Array(data.precincts.n);
  } else {
    markSelected(false);
    $("draw-chip").hidden = true;
    $("brush-cursor").hidden = true;
    edit = null;
  }
}

/** The map being edited is in My maps, and saved as it is drawn on. */
const autosaved = () => !!edit && (!!edit.nat || !!copies.get(edit.chamber)?.link);

function edited(): boolean {
  const dr = edit && drawings.get(edit.chamber), s = edit?.start;
  if (!dr || !s) return false;
  return dr.seats !== s.seats || (edit!.chamber === CUSTOM && (customTol !== s.tol || customReps !== s.reps)) || dr.assign.some((d, i) => d !== s.assign[i]);
}

/** A saved map's entry for a map of the open state. */
async function mapEntry(m: Omit<ShownMap, "name">, id: string, name: string): Promise<MyMap> {
  const assign = Uint16Array.from(m.assign), pop = new Float64Array(m.seats + 1), state = STATE;
  assign.forEach((d, i) => { pop[d] += data.precincts.pop[i]; });
  const several = m.reps ? { reps: m.reps, mem: Array.from(membersOf(pop, pop.reduce((a, b) => a + b, 0) / m.reps)) } : {};
  const plan = await encodePlan(assign, m.seats);
  return { id, name, state, chamber: m.chamber, n: assign.length, v: stampOf(data), seats: m.seats, ...(m.chamber === CUSTOM ? { tol: m.tol ?? 0.05, ...several } : {}), plan, saved: Date.now() };
}

/** Forget a chamber's unsaved map. */
function dropCopy(code: string, ch: string) {
  try { localStorage.removeItem(saveKey(code, ch)); } catch { /* (storage blocked) */ }
  if (code === STATE) { drawings.delete(ch); copies.delete(ch); }
}

/** Finish editing: a map in My maps is there already, a new one that was saved or given up is dropped from the drawings.
 *  Gives the map to view then ("" = what was shown before). */
function storeEdit(): Promise<string> {
  const e = edit!, ch = e.chamber, code = STATE, link = copies.get(ch)?.link;
  if (e.nat) return flushSave().then(() => natEntry(e.nat!, code)?.id ?? "");
  const dr = drawings.get(ch)!, blank = dr.count[0] === dr.assign.length; // (nothing drawn: not kept)
  if (!link && !blank && (edited() || e.cont)) return flushSave().then(() => `draw:${ch}`);
  const p = flushSave().then(() => dropCopy(code, ch));
  saving = p;
  return p.then(() => link ?? "");
}

/** Leaving the state while editing: as Done. */
function leaveEdit() {
  stopOptimizing?.(); // (its map so far is kept)
  if (edit) void storeEdit();
}

/** Back to viewing: the map `pick` (a saved map's id or "draw:<chamber>"), or what was shown before editing. */
function showAfterEdit(b: EditState["before"], ch: View, pick: string): Promise<void> {
  if (pick) { minePick = pick; showMine(ch === CUSTOM ? (b.host === CUSTOM || isRaw(b.host) ? firstChamber() : b.host) : ch); }
  else {
    minePick = b.minePick;
    planMode[b.host] = b.mode;
    if (b.mode === "mine" && !isRaw(b.host) && mineMap()) showMine(b.mineHost || b.host); else setView(b.host);
  }
  applyDrawStyle();
  return restoreShown(b);
}

async function doneEdit() {
  const code = STATE, e = edit;
  if (!e) return;
  stopOptimizing?.();
  if (needsSave() && !(await askSave())) return;
  if (code !== STATE || edit !== e) return;
  // back to the map last shown in Explore; to the saved one only right after a save
  const saved = e.saved && !edited() ? e.saved : "", kept = await storeEdit(), pick = saved || (e.nat || kept.startsWith("draw:") ? kept : "");
  if (code !== STATE || edit !== e) return;
  const nat = e.nat;
  if (nat) { await openCustom(null); if (code !== STATE || edit !== e) return; }
  putEditing(false);
  void showAfterEdit(e.before, e.chamber, pick);
}

// ---- the Draw tab: the first time in a state it asks what to start from, later it opens the latest map.
// The Start from menu switches to another one, asking to save a new map first, as leaving does

/** The map on the screen, unless it is the visitor's own (those are listed by name). */
function exploredMap(): ShownMap | null {
  const m = shownMap();
  return m && !drawing && view !== CUSTOM && planMode[view] !== "mine" ? { ...m, name: "Map shown in Explore" } : null;
}

const savedHere = () => listedMaps().filter((x) => !x.nat && x.state === STATE && !!data.enacted[x.chamber]).sort((a, b) => b.saved - a.saved);
const unsavedHere = () => [...drawings.keys()].filter((ch) => !(ch === CUSTOM && (customNat || !TRIAL)));

async function openDraw() {
  if (drawing || mode !== "state" || !STATE) return;
  if (!isRaw(view) && planMode[view] === "mine" && mineMap()) { await editShown(); return; } // (the visitor's map on the screen)
  const when = (ch: string) => { try { return Number(JSON.parse(localStorage.getItem(saveKey(STATE, ch)) ?? "{}").saved) || 0; } catch { return 0; } };
  const last = savedHere()[0], open = unsavedHere().sort((a, b) => when(b) - when(a))[0];
  if (open && (!last || when(open) >= last.saved)) await startEdit({ chamber: open as View, cont: true });
  else if (!last || !(await openSaved(last))) showStart();
}

/** Draw on a saved map: false if it can't be opened. */
async function openSaved(x: MyMap): Promise<boolean> {
  const code = STATE, plan = await savedPlan(x, x.seats).catch(() => null);
  if (code !== STATE) return true;
  if (!plan) return false;
  await startEdit({ chamber: x.chamber as View, seats: x.seats, tol: x.tol, reps: x.reps, name: x.name, plan, link: x });
  return true;
}

/** From the map being drawn back to Explore as it was, to start on another one: false to go on drawing. */
async function leaveForAnother(): Promise<boolean> {
  const code = STATE, e = edit;
  if (!e) return true;
  stopOptimizing?.();
  if (needsSave() && !(await askSave())) return false;
  if (code !== STATE || edit !== e) return false;
  await storeEdit();
  if (code !== STATE || edit !== e) return false;
  if (e.nat) { await openCustom(null); if (code !== STATE || edit !== e) return false; }
  putEditing(false);
  await showAfterEdit(e.before, e.chamber, "");
  return code === STATE && !drawing;
}

type Start = "blank" | "random" | "enacted" | "shown";
const START_LABEL: Record<Exclude<Start, "shown">, string> = { blank: "Blank map", random: "Random map", enacted: "Enacted map" };
const startsOf = (ch: View, from: ShownMap | null): [Start, string][] => [...(from?.chamber === ch ? [["shown", from.name] as [Start, string]] : []),
  ["blank", START_LABEL.blank], ...(ch !== CUSTOM && data.enacted[ch]?.district ? [["enacted", START_LABEL.enacted] as [Start, string]] : []), ["random", START_LABEL.random]];

async function startFrom(ch: View, what: Start, from: ShownMap | null) {
  if (drawing && !(await leaveForAnother())) { renderStartMenu(); return; }
  if (what === "shown" && from) { await startEdit({ chamber: from.chamber, plan: from.assign, seats: from.seats, label: from.name }); return; }
  if (what === "enacted") { await startEdit({ chamber: ch, plan: data.enacted[ch].district!, label: START_LABEL.enacted }); return; }
  const multi = ch === CUSTOM && !!customPref().multi, k = ch === CUSTOM ? defaultCustomSeats() : undefined;
  await startEdit({ chamber: ch, seats: multi ? 1 : k, reps: multi ? k : 0, random: what === "random", label: what === "random" ? START_LABEL.random : START_LABEL.blank });
}

/** The popup: what to start from. */
function showStart() {
  closeNotice();
  const from = edit ? edit.from : exploredMap(), at = edit ? view : isRaw(hostView()) ? firstChamber() : hostView(), kinds = newKinds();
  $("notice-title").textContent = "What would you like to start from?";
  $("notice-body").innerHTML = (kinds.length > 1 ? `<div class="mymaps-tools"><select aria-label="Chamber">${kinds.map(([k, c]) => `<option value="${k}"${k === at ? " selected" : ""}>${esc(c.label)}${k === CUSTOM ? "" : ` (${c.seats} districts)`}</option>`).join("")}</select></div>` : "") +
    `<div class="export-menu" id="start-list"></div>`;
  noticeButtons("Cancel");
  const list = $("start-list"), sel = $("notice-body").querySelector("select"), chosen = () => (sel?.value ?? kinds[0][0]) as View;
  const fill = () => {
    list.innerHTML = startsOf(chosen(), from).map(([v, l]) => `<button type="button" data-start="${v}">${esc(l)}</button>`).join("") + `<button type="button" data-start="file">Load from file</button>`;
  };
  fill();
  sel?.addEventListener("change", fill);
  list.addEventListener("click", (e) => {
    const v = (e.target as HTMLElement).closest<HTMLElement>("[data-start]")?.dataset.start;
    if (v === "file") { showLoadFile(true); return; }
    if (v) { const ch = chosen(); closeNotice(); void startFrom(ch, v as Start, from); }
  });
  $("notice").hidden = false;
  list.querySelector("button")!.focus();
}

/** The Start from menu: the map being drawn, the visitor's others in this state, and new ones. */
let startMenuHtml = "";
function renderStartMenu() {
  const e = edit, menu = $<HTMLSelectElement>("start-from");
  if (!e) return;
  const at = copies.get(e.chamber), nm = e.nat ? natMap(e.nat) : null, opt = (v: string, l: string) => `<option value="${esc(v)}">${esc(l)}</option>`;
  const label = (ch: string) => data.enacted[ch]?.label ?? ch;
  const name = nm ? `${data.precincts.name}'s part of "${nm.name}"` : at?.link ? at.name! : e.cont || edited() ? `${at?.name || "Current map"} (unsaved)` : e.label; // (nothing changed: nothing to save)
  const mine = savedHere().filter((x) => x.id !== at?.link).map((x) => opt(`saved:${x.id}`, `${x.name} (${label(x.chamber)})`));
  const open = unsavedHere().filter((ch) => ch !== e.chamber).map((ch) => opt(`unsaved:${ch}`, `Unsaved ${label(ch)} map`));
  const html = opt("", name) + (mine.length + open.length ? `<optgroup label="My maps">${open.join("")}${mine.join("")}</optgroup>` : "") +
    `<optgroup label="Start a new ${esc(label(e.chamber))} map from">${startsOf(e.chamber, e.from).filter(([, l]) => l !== name).map(([v, l]) => opt(`new:${v}`, l)).join("")}</optgroup>` +
    `<optgroup label="Other">${newKinds().length > 1 ? opt("other", "Another chamber") : ""}${opt("file", "Load from file")}</optgroup>`;
  if (html !== startMenuHtml) { menu.innerHTML = html; startMenuHtml = html; }
  menu.value = "";
}

async function pickStart(v: string) {
  renderStartMenu(); // (back to the map being drawn, until another one is open)
  const e = edit;
  if (!e || !v) return;
  if (v === "other") { showStart(); return; }
  if (v === "file") { showLoadFile(true); return; }
  if (v.startsWith("new:")) { await startFrom(e.chamber, v.slice(4) as Start, e.from); return; }
  if (!(await leaveForAnother())) { renderStartMenu(); return; }
  if (v.startsWith("unsaved:")) { await startEdit({ chamber: v.slice(8) as View, cont: true }); return; }
  const x = myMaps().find((y) => y.id === v.slice(6));
  if (x && !(await openSaved(x))) notice("This map couldn't be opened", "This state's precincts have changed since it was saved.");
}

/** A question with one red answer: true if it was chosen. */
function askSure(title: string, yes: string, no: string): Promise<boolean> {
  closeNotice();
  $("notice-title").textContent = title;
  $("notice-body").innerHTML = "";
  noticeButtons(no, `<button type="button" data-act="drop" class="danger">${yes}</button>`);
  $("notice").hidden = false;
  return new Promise((done) => {
    noticeClosed = () => done(false);
    $("notice").querySelector("[data-act]")!.addEventListener("click", () => { noticeClosed = null; closeNotice(); done(true); });
  });
}

/** Cancel: only for a map not in My maps yet; one that is there goes back with Undo. */
async function cancelEdit() {
  const code = STATE, e = edit, ch = e?.chamber;
  if (!e || !ch || autosaved()) return;
  if ((edited() || optWorkers) && !(await askSure("Discard your changes?", "Discard", "Keep editing"))) return;
  if (code !== STATE || edit !== e) return;
  if (optWorkers) { stopOptimizing = null; finishOptimizing(null); }
  savePending = null;
  await flushSave();
  if (code !== STATE || edit !== e) return;
  if (e.cont) {
    const { assign, seats, tol, reps } = e.start;
    if (ch === CUSTOM) { customTol = tol; customReps = reps; }
    drawings.set(ch, new Drawing(data, seats, assign));
    scheduleSave();
  } else dropCopy(code, ch);
  putEditing(false);
  void showAfterEdit(e.before, ch, "");
}

/** Delete the saved map being drawn, then draw on from the chamber's enacted map. */
async function deleteEdited() {
  const code = STATE, e = edit, x = e && !e.nat ? myMaps().find((y) => y.id === copies.get(e.chamber)?.link) : undefined;
  if (!e || !x || !(await askSure(`Delete "${x.name}"?`, "Delete", "Cancel"))) return;
  if (code !== STATE || edit !== e) return;
  if (optWorkers) { stopOptimizing = null; finishOptimizing(null); }
  clearTimeout(saveTimer);
  savePending = null;
  await saving; // (a save under way would bring it back)
  if (code !== STATE || edit !== e) return;
  if (!writeMyMaps(myMaps().filter((y) => y.id !== x.id))) return;
  void dropHistory(x.id);
  dropCopy(code, e.chamber);
  putEditing(false);
  await showAfterEdit(e.before, e.chamber, "");
  if (code === STATE && !drawing) await startFrom(e.chamber, e.chamber !== CUSTOM && data.enacted[e.chamber].district ? "enacted" : "blank", null);
}

/** Edit: the map on the screen. */
async function editShown() {
  const m = shownMap();
  if (!m || drawing) return;
  if (planMode[view] !== "mine") { await startEdit({ chamber: m.chamber, plan: m.assign, seats: m.seats, label: planMode[view] === "enacted" && !earlierShown(view) ? START_LABEL.enacted : "Map shown in Explore" }); return; }
  const x = mineMap()!.saved, { chamber, seats, tol, reps, name } = m;
  if (x?.nat) await editNatPart(x.nat);
  else await startEdit({ chamber, seats, tol, reps, name, plan: m.assign, link: x, cont: minePick.startsWith("draw:") });
}

/** The map being edited is new and drawn on, so leaving would lose it. */
function needsSave(): boolean {
  if (!edit || edit.nat || !(edit.cont || edited())) return false;
  const link = copies.get(edit.chamber)?.link, dr = drawings.get(edit.chamber)!;
  return dr.count[0] < dr.assign.length && !(link && myMaps().some((x) => x.id === link));
}

/** Leaving a new map (asked on the way out): true once it was saved or given up, false to go on editing. */
function askSave(): Promise<boolean> {
  stopOptimizing?.(); // (its map so far is kept)
  const e = edit!, ch = e.chamber, given = copies.get(ch)?.name, mine = new Set(myMaps().filter((x) => x.state === STATE).map((x) => x.name));
  let k = 1;
  const base = `${ch === CUSTOM ? "Custom" : data.enacted[ch].label} map`;
  while (mine.has(`${base} ${k}`)) k++;
  closeNotice();
  $("notice-title").textContent = "Save this map?";
  $("notice-body").innerHTML = `<form class="mymaps-save" id="ask-save"><input type="text" maxlength="60" aria-label="Map name" required value="${esc(given || `${base} ${k}`)}" /></form>
    <p class="mymaps-msg" role="status"></p>`;
  noticeButtons("Keep editing", `<button type="submit" form="ask-save" class="primary">Save</button>`, `<button type="button" data-act="drop">Don't save</button>`);
  $("notice").hidden = false;
  const body = $("notice"), input = body.querySelector("input")!;
  input.select();
  return new Promise((done) => {
    noticeClosed = () => done(false);
    const go = () => { noticeClosed = null; closeNotice(); done(edit === e); };
    body.querySelector("[data-act]")!.addEventListener("click", () => { settleEdit(e); copies.set(ch, {}); go(); });
    body.querySelector("form")!.addEventListener("submit", (ev) => {
      ev.preventDefault();
      const m = shownMap(), name = input.value.trim();
      if (m && name) void saveMap(m, name).then((r) => {
        if (r === null || edit !== e) return;
        if (r === false) { body.querySelector(".mymaps-msg")!.textContent = NO_ROOM; return; }
        markSaved(e, r, name);
        go();
      });
    });
  });
}

/** Nothing left to save: the map as it is now is the one editing goes on from. */
function settleEdit(e: EditState) {
  const dr = drawings.get(e.chamber)!, code = STATE;
  e.cont = false;
  e.start = { assign: Uint16Array.from(dr.assign), seats: dr.seats, tol: customTol, reps: customReps };
  savePending = null;
  saving = flushSave().then(() => { try { localStorage.removeItem(saveKey(code, e.chamber)); } catch { /* (storage blocked) */ } });
}
/** The map being edited is now the saved map `id`. */
function markSaved(e: EditState, id: string, name: string) {
  settleEdit(e);
  copies.set(e.chamber, { link: id, name });
  const plan = myMaps().find((x) => x.id === id)?.plan;
  if (plan) void keepHistory(id, { plan, ...drawings.get(e.chamber)!.history });
  if (e.before.minePick === `draw:${e.chamber}`) e.before = { ...e.before, minePick: id }; // (the map shown before is this one, saved now)
  e.saved = id;
}

const NO_ROOM = "Browser storage is full. Delete a saved map, or download this one.";
/** Into My maps, over the map `id` or as a new one: its id, false if there is no room, null if the visitor kept the map that has the name. */
async function saveMap(m: Omit<ShownMap, "name">, name: string, id?: string): Promise<string | false | null> {
  const code = STATE, same = id ? undefined : myMaps().find((x) => !x.nat && x.state === code && x.name === name && x.chamber === m.chamber);
  if (same && !window.confirm(`Replace your saved map "${name}"?`)) return null;
  const entry = await mapEntry(m, id ?? same?.id ?? newId(), name);
  return writeMyMaps([...myMaps().filter((x) => x.id !== entry.id), entry]) ? entry.id : false;
}

/** The Save popup: into My maps. */
function showSave() {
  const m = shownMap(), code = STATE;
  if (!m) return;
  const e = edit, info0 = drawing ? copies.get(view) : undefined;
  const link = info0?.link ? myMaps().find((x) => x.id === info0.link) : undefined, part = e?.nat ?? (planMode[view] === "mine" && !drawing ? mineMap()?.saved?.nat : undefined);
  const kept = !drawing && planMode[view] === "mine" ? mineMap()?.saved : undefined;
  $("notice-title").textContent = "Save";
  $("notice-body").innerHTML = (part ? `<p class="planline">Part of "${esc(natMap(part)?.name ?? "")}", saved as you draw.</p>` : kept || link ? `<p class="planline">Saved as "${esc((kept ?? link)!.name)}".${link ? " Changes are saved as you draw." : ""}</p>` : "") +
    `<form class="mymaps-save" id="save-form"><input type="text" maxlength="60" placeholder="${link || kept || part ? "Name of the copy" : "Name this map"}" aria-label="Map name" required value="${link || kept || part ? "" : esc(m.name)}" />` +
    `</form><p class="mymaps-msg" role="status"></p>`;
  noticeButtons("Close", `<button type="submit" form="save-form" class="primary">${link || kept || part ? "Save a copy" : "Save"}</button>`);
  const body = $("notice-body"), say = (t: string) => { body.querySelector(".mymaps-msg")!.textContent = t; };
  const done = (r: string | false | null, name: string) => {
    if (r === null || code !== STATE) return;
    if (r === false) { say(NO_ROOM); return; }
    if (e && edit === e && !autosaved()) {
      markSaved(e, r, name); // (editing goes on, on the map just saved)
      renderDrawPanel();
    } else if (e && edit === e) {
      const dr = drawings.get(e.chamber)!;
      e.saved = r;
      e.start = { assign: Uint16Array.from(dr.assign), seats: dr.seats, tol: customTol, reps: customReps };
    } else if (!drawing && planMode[view] === "mine" && !mineMap()?.saved) {
      if (minePick.startsWith("draw:")) dropCopy(code, minePick.slice(5));
      minePick = r;
      showMine(hostView());
    }
    if (edit) renderStartMenu(); // (a copy is listed right away)
    showSave();
    $("notice-body").querySelector(".mymaps-msg")!.textContent = `Saved "${name}".`;
  };
  body.querySelector("form")!.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const name = body.querySelector("input")!.value.trim(), now = shownMap();
    if (name && now) void saveMap(now, name).then((r) => done(r, name));
  });
  $("notice").hidden = false;
  $("notice-body").querySelector("input")!.focus();
}

/** The Share popup: a link, or a file. */
function showShare() {
  if (!shownMap()) return;
  closeNotice();
  $("notice-title").textContent = "Share";
  $("notice-body").innerHTML = `<div class="mymaps-tools"><button type="button" data-act="link">Copy link</button><button type="button" data-act="file">Download map file</button></div><input type="text" class="link-out" readonly aria-label="Link" hidden /><p class="mymaps-msg" role="status"></p>` +
    `<h3 class="mymaps-h">Export</h3><div class="export-menu">` +
    EXPORT_FORMATS.map(([v, l]) => `<button type="button" data-format="${v}">${esc(l)}</button>`).join("") + `</div>` +
    `<p class="planline">By downloading, you agree to the <a href="./terms.html" target="_blank" rel="noopener">terms of use</a>: noncommercial use only, and no gerrymandering in an actual redistricting process. Do not present a map as official or as endorsed by Mandle. Credit Mandle and the <a href="./sources.html" target="_blank" rel="noopener">data sources</a>.</p>`;
  const body = $("notice-body"), say = (t: string) => { body.querySelector(".mymaps-msg")!.textContent = t; };
  body.querySelector('[data-act="link"]')!.addEventListener("click", () => {
    const now = shownMap(), out = body.querySelector<HTMLInputElement>(".link-out")!;
    if (!now) return;
    const url = shareUrl(now);
    navigator.clipboard.writeText(url).then(() => say("Link copied."), () => { out.hidden = false; out.value = url; out.select(); say("Copy the link above."); });
  });
  body.querySelector('[data-act="file"]')!.addEventListener("click", () => { const now = shownMap(); if (now) { saveFile(now); say("Saved the map file."); } });
  const planOf = (now: ShownMap) => ({ state: STATE, chamber: now.chamber, label: now.chamber === CUSTOM ? "Custom" : data.enacted[now.chamber].label, seats: now.seats, assign: now.assign, precincts: data.precincts });
  // about how large each file is, filled in once known
  const shown = shownMap()!, sizeOf = (b: number) => (b < 999.5e3 ? `${int(Math.max(1, Number((b / 1e3).toPrecision(2))))} KB` : `${(b / 1e6).toFixed(b < 9.95e6 ? 1 : 0)} MB`);
  void import("./export").then(({ fileSizes }) => fileSizes(planOf(shown), data.graph)).then((s) => {
    if (s) for (const b of body.querySelectorAll<HTMLElement>(".export-menu button")) b.append(` (${sizeOf(s[b.dataset.format as ExportFormat])})`);
  }).catch(() => { /* (the sizes are left out) */ });
  body.querySelector(".export-menu")!.addEventListener("click", (ev) => {
    const b = (ev.target as HTMLElement).closest<HTMLButtonElement>("button"), now = shownMap();
    if (!b || !now) return;
    b.disabled = true;
    say("Preparing the file…");
    void import("./export").then(({ exportPlan }) => exportPlan(planOf(now), b.dataset.format as ExportFormat))
      .then(say, (err) => say(`Could not make the file: ${err instanceof Error ? err.message : err}`)).finally(() => { b.disabled = false; });
  });
  $("notice").hidden = false;
  $("notice-close").focus();
}

/** "Shown" as it was before. */
async function restoreShown(t: { election: string; group: Group | null }) {
  const code = STATE;
  if (t.election !== shownId() || (colorGroup && !t.group)) await setElection(t.election);
  if (t.group && t.group !== colorGroup && code === STATE) { $<HTMLSelectElement>("election").value = `vap:${t.group}`; await setElection(`vap:${t.group}`); }
}

/** Editing colored by Districts (each its own color): "Shown" is hidden, so the votes go back to 2024. */
function resetShown() {
  if (electionId !== BASE_ELECTION || colorGroup || swingFrom) void setElection(BASE_ELECTION);
}

/** "Shown" is offered everywhere but in the Districts coloring of a map being edited. */
function syncShownVisible() {
  if (!STATE) return;
  const any = electionList.length > 0 || demo !== null;
  $("election-section").hidden = !any || (drawing && colorBy === "district");
}

/** Fill colors, panning and the brush cursor for the current mode / tool / color choice. */
/** Precinct lines: everywhere on the precinct map and while drawing; on a district map only inside the
 *  hovered district (feature-state "lit"), so it stands out. */
function applyPrecinctLines() {
  if (!map?.getLayer("precinct-lines")) return;
  const all = view === "precincts" || drawing;
  const lit = ["boolean", ["feature-state", "lit"], false];
  map.setPaintProperty("precinct-lines", "line-opacity", (all
    ? precinctLineOpacity(!drawing)
    : ["interpolate", ["linear"], ["zoom"], 5, ["case", lit, 0.35, 0], 9, ["case", lit, 0.7, 0]]) as never);
}

function applyDrawStyle() {
  applyPrecinctLines();
  if (!map?.getLayer("precinct-fill")) return;
  const districtColors = drawing && colorBy === "district";
  for (const id of ["water-links", "water-links-hover"]) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", drawing ? "visible" : "none");
  map.setPaintProperty("precinct-fill", "fill-color", districtColors ? drawFill()
    : (swingFrom ? swingColorExpression("v", DEM_LETTER === "I") : resultsKey ? resultColorExpression("v") : colorGroup ? groupColorExpression("v", colorGroup) : shareColorExpression("v")) as never);
  applyPieceFocus();
  // by precinct: each precinct has its own color, so districts show only by their borders -- make those bold
  // (white casing, thicker dark line) and the precinct lines fainter
  const byPrecinct = drawing && colorBy === "precinct";
  const cut = ["boolean", ["feature-state", "cut"], false];
  const hl = ["boolean", ["feature-state", "hl"], false];
  map.setPaintProperty("district-casing", "line-opacity", (byPrecinct ? ["case", cut, 0.9, 0] : 0) as never);
  map.setPaintProperty("district-lines", "line-width", (byPrecinct
    ? ["interpolate", ["linear"], ["zoom"], 5, ["case", hl, 3, 1.6], 10, ["case", hl, 4.5, 3]]
    : ["interpolate", ["linear"], ["zoom"], 5, ["case", hl, 3, 0.9], 10, ["case", hl, 4.5, 2]]) as never);
  if (byPrecinct) map.setPaintProperty("precinct-lines", "line-opacity", ["interpolate", ["linear"], ["zoom"], 6, 0, 9, 0.3] as never);
  if (drawing && tool === "paint" && !spaceDown) map.dragPan.disable();
  else map.dragPan.enable();
  if (!drawing || tool !== "paint") $("brush-cursor").hidden = true;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-tool button")) b.setAttribute("aria-checked", String(b.dataset.tool === tool));
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-color button")) b.setAttribute("aria-checked", String(b.dataset.color === colorBy));
  if (drawing) applyDrawColors();
}

/** The focused district's pieces, each in its own color (piece-fill), or the usual colors back. As the district view's
 *  layers (focus.ts, 2026-12-22): only that district's precincts get a state, and the layers switch
 *  with plain opacities, instead of a new color on every precinct in the state. */
function applyPieceFocus() {
  if (!map?.getLayer("piece-fill")) return;
  const dr = drawing ? drawings.get(view) : undefined, on = !!(pieceFocus !== null && dr), was = pieceIds;
  const state = (id: number, pc: number) => map.setFeatureState({ source: SRC, sourceLayer: "precincts", id }, { pc });
  const lab = on ? districtPieces(dr!.assign, pieceFocus!) : null;
  for (const i of was) if (!lab || lab[i] < 0) state(i, -1);
  pieceIds = [];
  if (lab) for (let i = 0; i < lab.length; i++) if (lab[i] >= 0) { pieceIds.push(i); state(i, lab[i] % PIECE_PALETTE.length); }
  map.setPaintProperty("piece-fill", "fill-opacity", on ? 0.78 : 0);
  map.setPaintProperty("precinct-fill", "fill-opacity-transition", { duration: on || was.length ? 30 : 300, delay: 0 } as never);
  map.setPaintProperty("precinct-fill", "fill-opacity", on ? 0 : (drawing && colorBy === "district" ? ["case", ["boolean", ["feature-state", "sel"], false], 0.95, 0.45] : 0.82) as never);
}

let selShown = new Uint8Array(0); // precinct -> 1 if marked as in the selected district
/** Mark the precincts of the selected district (the others are paler); with the eraser all alike. */
function markSelected(on = true) {
  const dr = drawings.get(view);
  if (!map?.getSource(SRC) || !selShown.length || (on && !dr)) return;
  for (let i = 0; i < selShown.length; i++) {
    const s = on && (!selDistrict || dr!.assign[i] === selDistrict) ? 1 : 0;
    if (s === selShown[i]) continue;
    selShown[i] = s;
    map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { sel: s === 1 });
  }
}
let pulsing = 0;
/** The tour's step 5 (only there): the selected district pulses until the visitor paints. */
function pulseSelected(on: boolean) {
  clearInterval(pulsing);
  let up = false;
  const step = () => {
    up = on && drawing && !up;
    if (map?.getLayer("sel-flash")) map.setPaintProperty("sel-flash", "fill-opacity", up && selDistrict ? 0.6 : 0);
  };
  step();
  if (on && !matchMedia("(prefers-reduced-motion: reduce)").matches) pulsing = window.setInterval(step, 800);
  else if (on) step();
}

/** Turn a district's piece view on or off: the map's layers and the table's marked cell, nothing recomputed. */
function setPieceFocus(f: typeof pieceFocus) {
  pieceFocus = f;
  applyPieceFocus();
  for (const td of document.querySelectorAll<HTMLElement>("#draw-table td[data-focus]")) {
    td.classList.toggle("focused", f !== null && Number(td.closest<HTMLElement>("tr[data-d]")!.dataset.d) === f);
  }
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
  markSelected();
  const ch = data.enacted[view];
  const n = dr.seats;
  pieces = usablePieces(dr.assign, n, true); // over the connections a district may rely on (as the pipeline)
  const crossing = crossingConflicts(dr.assign, n);
  // a focused warning that is fixed (the district is whole again) ends the focus
  if (pieceFocus !== null && (pieceFocus > n || pieces[pieceFocus] <= 1)) {
    pieceFocus = null;
    applyPieceFocus();
  }
  const total = dr.pop.reduce((a, b) => a + b, 0);
  const reps = repsTotal(), ideal = total / (reps || n), mem = reps ? membersOf(dr.pop, ideal) : null; // (ideal: one rep's population)
  const tol = popTol();
  const swatch = (k: number) => k === 0 ? UNASSIGNED_COLOR : DISTRICT_PALETTE[distColors[k] ?? 0] ?? "#999";
  const rows: string[] = [];
  const pp = evaluatePlan(ctx, dr.assign, n, shares0).pp; // Polsby–Popper per district
  let invSum = 0, filled = 0;
  const dsh = drawShares();
  for (let k = 1; k <= n; k++) {
    const dev = dr.pop[k] / ideal - (mem ? mem[k] : 1);
    const tp = dr.dem[k] + dr.rep[k];
    const sh = tp > 0 ? dsh[k] : NaN, won = mem ? dhondt(sh, mem[k]) : null;
    const devBad = Math.abs(dev) > tol, split = pieces[k] > 1, empty = dr.count[k] === 0, crosses = crossing.get(k);
    if (!empty && pp[k] > 0) { invSum += 1 / pp[k]; filled++; }
    const warn = empty ? "empty" : split ? `⚠ ${pieces[k]} pieces` : crosses ? `⚠ crosses ${crosses}` : "";
    rows.push(`<tr class="row${k === selDistrict ? " sel" : ""}" data-d="${k}">
      <td><span class="sw" style="background:${swatch(k)}"></span>${k}</td>
      <td>${int(dr.pop[k])}</td>
      ${mem ? `<td>${mem[k] || ""}</td>` : ""}
      <td class="${devBad ? "warn" : ""}">${empty ? "" : mem ? signedInt(dev * ideal) : signedPct(dev)}</td>
      <td style="color:${Number.isNaN(sh) ? "inherit" : winnerColor(sh)}">${Number.isNaN(sh) ? "" : marginLabel(sh)}</td>
      <td>${empty ? "" : won ? (Number.isNaN(sh) ? "" : repsSplit(won.dem, won.rep)) : pp[k].toFixed(3)}</td>
      <td class="${empty ? "empty" : "warn"}${pieceFocus === k ? " focused" : ""}"${split ? ` data-focus role="button" tabindex="0"` : ""} title="${split ? "Click to show the pieces" : crosses ? `Its water link crosses one of district ${crosses}'s` : ""}">${warn}</td></tr>`);
  }
  rows.push(`<tr class="row${selDistrict === 0 ? " sel" : ""}" data-d="0">
    <td colspan="2"><span class="end">${int(dr.pop[0])}</span><span class="sw" style="background:${UNASSIGNED_COLOR}"></span>Unassigned</td>
    <td colspan="${mem ? 5 : 4}" class="muted">${dr.count[0] ? int(dr.count[0]) + " precincts" : "eraser"}</td></tr>`);
  const overall = filled ? filled / invSum : NaN; // harmonic mean, as the site's compactness score
  const overallNote = !Number.isNaN(overall) && optimized ? ` <span class="muted" title="0%: least compact random maps. 100%: most compact map found">(${compactPct(overall)}% compact)</span>` : "";
  $("draw-table").innerHTML = `<table>
    <thead><tr><th>District</th><th>Population</th>${mem ? `<th>Reps</th><th title="People more or fewer than that many reps' share">Off by</th><th>Margin</th><th title="Democratic and Republican reps">Seats</th>`
      : `<th>Deviation</th><th>Margin</th><th title="Polsby–Popper compactness (1 is a circle)">Compactness</th>`}<th></th></tr></thead>
    <tbody>${rows.join("")}</tbody>
    <tfoot><tr><td colspan="3">Compactness${filled < n ? " (drawn districts)" : ""}</td>
      <td colspan="${mem ? 4 : 3}" class="overall">${Number.isNaN(overall) ? "" : overall.toFixed(3) + overallNote}</td></tr></tfoot></table>`;
  const repSum = mem ? mem.reduce((a, b) => a + b, 0) : 0;
  $("add-district").hidden = !reps || n >= reps;
  $("draw-status").innerHTML = (reps ? `${repSum} of ${reps} reps drawn. ` : "") +
    (dr.count[0] ? `${int(dr.count[0])} precincts (${int(dr.pop[0])} people) unassigned. ` : "") +
    `${reps ? "One rep per" : "Ideal population:"} ${int(ideal)}${reps ? " people" : ""}, limit ${pctTol(tol)}.`;
  renderDrawChip();
  renderEditLine();
  ($("undo") as HTMLButtonElement).disabled = !dr.canUndo;
  ($("redo") as HTMLButtonElement).disabled = !dr.canRedo;
  $("brush-label").textContent = brushPx ? `${brushPx} px${wholeCounty ? " · counties" : ""}` : wholeCounty ? "counties" : "1 precinct";
  void ch;
}

/** Districts in more than one piece (a warning), as words; a click while editing shows the first one's pieces. */
function pieceWarnings(assign: ArrayLike<number>, seats: number): string[] {
  const parts = usablePieces(assign, seats, true), split: number[] = [];
  for (let d = 1; d <= seats; d++) if (parts[d] > 1) split.push(d);
  return split.length ? [`<span class="warn" data-piece="${split[0]}">⚠ ${split.length} disconnected district${split.length === 1 ? "" : "s"}</span>`] : [];
}

/** What stays in sight while editing: the map's name, seats, compactness, county splits and the districts off on population. */
function renderEditLine() {
  const dr = drawings.get(view), r = result;
  if (!dr || !r) return;
  renderStartMenu();
  const size = sizeText(dr.seats, repsTotal());
  $("edit-cancel").hidden = autosaved();
  $("edit-delete").hidden = !autosaved() || !!edit?.nat;
  $("edit-name").textContent = view === CUSTOM ? size : `${data.enacted[view].label}, ${size}`;
  const whole = dr.count[0] === 0;
  if (import.meta.env.DEV) { const ev = $<HTMLButtonElement>("edit-eval"); ev.disabled = !whole || !optimized; ev.title = evalTitle(whole); }
  const seats = r.reps ? r.reps.total : dr.seats, filled = dr.count.subarray(1).reduce((t, x) => t + (x ? 1 : 0), 0);
  let gop = 0, off = 0, inv = 0;
  if (r.reps) gop = r.reps.rep.reduce((a, b) => a + b, 0);
  else for (let d = 1; d <= dr.seats; d++) if (r.votes[d] > 0 && !isTied(r.share[d]) && r.share[d] < 0.5) gop++;
  const total = dr.pop.reduce((a, b) => a + b, 0), one = total / seats, mem = r.reps ? r.reps.mem : null, tol = popTol();
  for (let d = 1; d <= dr.seats; d++) {
    if (dr.count[d]) inv += 1 / r.pp[d];
    if (Math.abs(dr.pop[d] / one - (mem ? mem[d] : 1)) > tol) off++;
  }
  const pp = filled ? filled / inv : NaN;
  $("edit-line").innerHTML = [`<b style="color:${DEM}">${DEM_LETTER} ${r.demSeats}</b> – <b style="color:${REP}">R ${gop}</b>`,
    Number.isNaN(pp) ? "" : optimized ? `${compactPct(pp)}% compact` : `compactness ${pp.toFixed(3)}`,
    `${r.countySplits} county split${r.countySplits === 1 ? "" : "s"}`,
    off ? `<span class="warn">${off} district${off === 1 ? "" : "s"} off on population</span>` : "population balanced", ...pieceWarnings(dr.assign, dr.seats)].filter(Boolean).join(" · ");
}

/** Each drawn district's two-party Democratic share after the swing: its precincts' swung shares (uniform swing,
 *  clamped), weighted by their two-party votes. */
function drawShares(): Float64Array {
  const dr = drawings.get(view)!;
  const D = new Float64Array(dr.seats + 1), T = new Float64Array(dr.seats + 1);
  for (let i = 0; i < dr.assign.length; i++) {
    const tp = vp.dem[i] + vp.rep[i];
    if (tp > 0 && !Number.isNaN(shares[i])) { D[dr.assign[i]] += shares[i] * tp; T[dr.assign[i]] += tp; }
  }
  for (let k = 0; k <= dr.seats; k++) D[k] = T[k] > 0 ? D[k] / T[k] : NaN;
  return D;
}

/** Population, deviation, Harris share (with swing) and pieces of district k in the drawing. */
function drawStats(k: number) {
  const dr = drawings.get(view)!;
  const total = dr.pop.reduce((a, b) => a + b, 0);
  const all = repsTotal(), ideal = total / (all || dr.seats), reps = all ? membersOf(dr.pop, ideal)[k] : 0;
  const tp = dr.dem[k] + dr.rep[k], dev = dr.pop[k] / ideal - (all ? reps : 1);
  return {
    pop: dr.pop[k], dev, reps, devText: all ? `${reps} rep${reps === 1 ? "" : "s"}, ${signedInt(dev * ideal)}` : signedPct(dev),
    share: tp > 0 ? drawShares()[k] : NaN,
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
  const tol = popTol();
  chip.innerHTML = `<span><span class="sw" style="background:${DISTRICT_PALETTE[distColors[selDistrict] ?? 0]}"></span><b>District ${selDistrict}</b></span>` +
    `<span>${int(s.pop)} <span class="${Math.abs(s.dev) > tol ? "warn" : "muted"}">${s.count ? s.devText : "empty"}</span></span>` +
    (Number.isNaN(s.share) ? "" : `<span style="color:${winnerColor(s.share)}"><b>${marginLabel(s.share)}</b></span>${s.reps ? `<span>${repsText(dhondt(s.share, s.reps))}</span>` : ""}`) +
    (s.pieces > 1 ? `<span class="warn">⚠ ${s.pieces} pieces</span>` : "") +
    (switchedBefore() ? "" : `<span class="muted keys">right-click: select · [ ]: cycle</span>`);
}

/** The hint above goes once the visitor has switched districts that way; the bubbles by the tools still say how. */
const SWITCHED = "mander:switched-district";
let switched: boolean | null = null;
function switchedBefore(): boolean {
  if (switched === null) try { switched = localStorage.getItem(SWITCHED) !== null; } catch { switched = false; }
  return switched;
}
function noteSwitch() {
  if (switchedBefore()) return;
  switched = true;
  try { localStorage.setItem(SWITCHED, "1"); } catch { /* (storage off: for this visit) */ }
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
let savePending: (() => Promise<void>) | null = null;

function scheduleSave() {
  const code = STATE, chamber = view, dr = drawings.get(chamber), nat = chamber === CUSTOM ? customNat : null, tol = customTol, reps = chamber === CUSTOM ? customReps : 0;
  if (!dr || !code) return;
  const { link, name } = copies.get(chamber) ?? {}, about = nat ? {} : { ...(name && !link ? { name } : {}) };
  clearTimeout(saveTimer);
  savePending = async () => {
    try {
      const v = stampOf(data), plan = await encodePlan(dr.assign, dr.seats);
      const mine = { n: dr.assign.length, v, seats: dr.seats, plan, saved: Date.now(), ...(chamber === CUSTOM ? { tol } : {}), ...(reps ? { reps, mem: Array.from(drawnReps(dr, reps)) } : {}), ...about };
      if (nat) { // (part of a national map: its entry in My maps)
        const nm = natMap(nat), list = myMaps(), old = list.find((x) => x.nat === nat && x.state === code);
        if (!nm) return;
        const entry: MyMap = { ...mine, id: old?.id ?? newId(), name: nm.name, state: code, chamber: CUSTOM, nat };
        if (writeMyMaps([...list.filter((x) => x !== old), entry])) void keepHistory(entry.id, { plan, ...dr.history });
        else $("draw-status").textContent = "Browser storage is full, so this drawing isn't saved. Delete a saved map, or download this one with Share.";
      } else if (link && myMaps().some((x) => x.id === link)) { // (a map in My maps: saved as it is drawn on)
        const list = myMaps(), old = list.find((x) => x.id === link)!;
        if (writeMyMaps([...list.filter((x) => x !== old), { ...old, ...mine }])) {
          minePlans.set(link, { saved: mine.saved, plan: Uint16Array.from(dr.assign) });
          void keepHistory(link, { plan, ...dr.history });
        } else $("draw-status").textContent = "Browser storage is full, so your last changes aren't saved. Delete a saved map, or download this one with Share.";
      } else localStorage.setItem(saveKey(code, chamber), JSON.stringify(mine));
    } catch (err) {
      console.warn("could not save the drawing in this browser", err);
    }
  };
  saveTimer = window.setTimeout(() => void flushSave(), 400);
}

/** Save a change that is still waiting, now. */
let saving: Promise<void> = Promise.resolve();
function flushSave(): Promise<void> {
  clearTimeout(saveTimer);
  const f = savePending;
  savePending = null;
  if (f) saving = saving.then(f);
  return saving;
}

/** A drawing saved in this browser as an assignment of the open state's precincts; null if the precincts changed since. */
async function savedPlan(j: { n: number; seats: number; plan: string; v?: string }, seats: number): Promise<Uint16Array | null> {
  if (j.seats !== seats) return null;
  if (await isOld(STATE, j.v)) return toToday(STATE, j.v!, await decodePlan(j.plan, j.n, j.seats));
  return carried(j.n === data.precincts.n || carriable(j.n) ? await decodePlan(j.plan, j.n, j.seats) : null);
}

/** Drawn before the latest precinct pieces were split off (pieces are numbered in the order they were made). */
function carriable(was: number): boolean {
  const sp = data.precincts.split_pieces, n = data.precincts.n;
  return !!sp && was >= sp.n_before && was < n && sp.n_before + sp.parent.length === n;
}

/** Such a map on today's precincts: each new piece takes its parent's district. Null if it can't be carried over. */
function carried(plan: Uint16Array | null): Uint16Array | null {
  const n = data.precincts.n;
  if (!plan || plan.length === n) return plan;
  if (!carriable(plan.length)) return null;
  const sp = data.precincts.split_pieces!, full = new Uint16Array(n);
  full.set(plan);
  for (let i = plan.length; i < n; i++) full[i] = full[sp.parent[i - sp.n_before]];
  return full;
}

/** The open state's unsaved maps. */
async function restoreDrawings() {
  const code = STATE;
  if (!pendingOpen?.nat || pendingOpen.look) await openCustom(null);
  for (const [chamber, ch] of Object.entries(data.enacted)) {
    if (chamber === CUSTOM) continue;
    const raw = localStorage.getItem(saveKey(code, chamber));
    if (!raw || drawings.has(chamber)) continue;
    try {
      const j = JSON.parse(raw) as { n: number; v?: string; seats: number; plan: string; name?: string };
      const plan = await savedPlan(j, ch.seats);
      if (!plan) continue;
      if (STATE !== code || drawings.has(chamber)) return;
      if (!plan.some((d) => d > 0) || (ch.district && plan.every((d, i) => d === ch.district![i]))) continue; // (nothing drawn)
      drawings.set(chamber, new Drawing(data, ch.seats, plan));
      copies.set(chamber, { name: j.name });
    } catch (err) {
      console.warn("could not restore a saved drawing", err);
    }
  }
}

/** After any change to the drawing: district lines, colors, metrics, table. */
function afterDrawChange() {
  focus?.hide(); // (the drawing changed: its circles are stale)
  scheduleSave();
  refreshPlan();
  applyDrawColors();
  if (pieceFocus) applyPieceFocus();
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
    map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, selDistrict ? { c, sel: true } : { c });
    if (selDistrict) selShown[i] = 1;
    if (pieceFocus) { // (its pieces are counted again when the stroke ends)
      const mine = pieceFocus === selDistrict;
      map.setFeatureState({ source: SRC, sourceLayer: "precincts", id: i }, { pc: mine ? 0 : -1 });
      if (mine) pieceIds.push(i);
    }
    for (const k of incident[i]) {
      const cut = dr.assign[bA[k]] !== dr.assign[bB[k]];
      if (cut !== Boolean(edgeCut[k])) {
        edgeCut[k] = cut ? 1 : 0;
        map.setFeatureState({ source: SRC, sourceLayer: "edges", id: bId[k] }, { cut });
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
  pulseSelected(false);
  const dr = drawings.get(view);
  if (dr && ($("auto-clean") as HTMLInputElement).checked) dr.cleanSmallPieces(adj); // same undo step
  const changed = dr?.endStroke() ?? [];
  if (changed.length) afterDrawChange();
}

function undoRedo(redo: boolean) {
  const dr = drawings.get(view);
  if (!dr || painting || optWorkers) return;
  if (!(redo ? dr.redo() : dr.undo())) return;
  if (view === CUSTOM && customReps && dr.seats > customReps) customReps = dr.seats;
  if (view === CUSTOM) { syncCustom(); renderCustomBox(); matchChamber(); }
  selDistrict = Math.min(selDistrict, dr.seats);
  afterDrawChange();
}

/** A new map filled with random districts. */
function startRandom() {
  const dr = drawings.get(view);
  if (!dr || optWorkers) return;
  if (repsTotal() > 1) {
    const t = window.prompt(`How many districts? The ${customReps} reps are split among them as evenly as possible.`, String(dr.seats)), k = Math.round(Number(t));
    if (!t || !(k > 0)) return;
    if (k !== dr.seats) setCustomSize(k, customTol);
  }
  unfold($("polish-box")); // (its progress and Stop are there)
  toggleOptimize(true);
}

/** What the link coder (plancode.ts) guesses from: the drawn borders, population, counties and the enacted map. */
function codeData(chamber: string, seats: number): CodeData {
  const p = data.precincts, ch = data.enacted[chamber];
  return { n: p.n, seats, edges: p.n_tile_edges === undefined ? data.graph : data.graph.slice(0, p.n_tile_edges),
    pop: p.pop, county: p.county, enacted: ch.district ?? null };
}

function shareUrl(m: ShownMap): string {
  const code = b64url(packPlan(codeData(m.chamber, m.seats), Uint16Array.from(m.assign)));
  const size = m.chamber === CUSTOM ? `${m.seats}.${Math.round((m.tol ?? 0.05) * 1e4)}.${m.reps ? `r${m.reps}.` : ""}` : ""; // (a custom map: districts, population limit and reps)
  return `${location.origin}${location.pathname}?${DATA_QS}state=${STATE}#m=${m.chamber}.${size}${code}.v${stampOf(data)}`;
}

// ---- Custom maps: any number of districts with a population limit of the visitor's own. They are a
// chamber of their own (CUSTOM) in every state, without enacted, random or optimized maps.
let customTol = 0.05; // the population limit of the custom map open now
let shownTol = 0.05; // of the custom map shown in View
// districts of several reps (shared/members.ts): the state's reps in all; 0 = one to a district, and no more is said of them
let customReps = 0; // the custom map open now
let shownReps = 0; // the one shown in View
const repsTotal = () => (view !== CUSTOM ? 0 : drawing ? customReps : shownReps);
const drawnReps = (dr: Drawing, reps: number) => membersOf(dr.pop, dr.pop.reduce((a, b) => a + b, 0) / reps);
const sizeText = (seats: number, reps: number) => `${reps ? `${reps} rep${reps === 1 ? "" : "s"} in ` : ""}${seats} district${seats === 1 ? "" : "s"}`;
const repsText = (s: { dem: number; rep: number; tied: number }) => [s.dem ? `${s.dem} ${DEM_LETTER}` : "", s.rep ? `${s.rep} R` : "", s.tied ? `${s.tied} tied` : ""].filter(Boolean).join(", ");
const repsSplit = (d: number, r: number) => `<b style="color:${DEM}">${d}</b>–<b style="color:${REP}">${r}</b>`;
const signedInt = (x: number) => `${Math.round(x) > 0 ? "+" : Math.round(x) < 0 ? "−" : ""}${int(Math.abs(Math.round(x)))}`;
let customNat: string | null = null; // the national map it is part of
let customSeen = false; // (the first time: Unbiased, which is what evening out a new map needs)
/** The last size asked for: a state without a custom drawing starts from it. */
interface CustomPref { tol: number; house?: number; people?: number; multi?: boolean }
const PREF_KEY = "mander:custom";
function customPref(): CustomPref {
  try { return { tol: 0.05, ...(JSON.parse(localStorage.getItem(PREF_KEY) ?? "{}") as Partial<CustomPref>) }; } catch { return { tol: 0.05 }; }
}
function setCustomPref(p: CustomPref) { try { localStorage.setItem(PREF_KEY, JSON.stringify(p)); } catch { /* (storage blocked) */ } }
const statePop = () => STATE_POP[STATE] ?? data.precincts.pop.reduce((a, b) => a + b, 0);
const houseShare = (size: number) => apportion(size, STATE === "DC")[STATE] ?? 1;
function defaultCustomSeats(): number {
  const p = customPref();
  return Math.min(MAX_SEATS, p.house ? houseShare(p.house) : p.people ? seatsFor(STATE, p.people) : data.enacted.congress?.seats ?? 2);
}

/** The Custom chamber's number of districts and limit follow the map shown: the drawing, or the saved map picked in View. */
function syncCustom() {
  const dr = drawings.get(CUSTOM), pick = drawing ? null : mineMap();
  if (pick) { data.enacted[CUSTOM].seats = pick.seats; shownTol = pick.tol ?? (pick.chamber === "congress" ? 0.01 : 0.05); shownReps = pick.reps ?? 0; }
  else if (dr) { data.enacted[CUSTOM].seats = dr.seats; shownTol = customTol; shownReps = customReps; }
}

/** Change the custom drawing's number of districts and limit (and plan), as one undo step. */
function setCustomSize(seats: number, tol: number, plan?: ArrayLike<number>, reps = customReps) {
  const dr = drawings.get(CUSTOM);
  if (!dr) return;
  customTol = tol;
  customReps = reps;
  if (reps) seats = Math.min(seats, reps);
  if (seats !== dr.seats || plan) dr.resize(seats, plan);
  data.enacted[CUSTOM].seats = seats;
  selDistrict = Math.min(selDistrict, seats);
  distColors = new Int32Array(0);
  matchChamber();
  afterDrawChange();
  renderCustomBox();
}

function renderCustomBox() {
  const dr = drawings.get(CUSTOM);
  if (!dr) return;
  const pop = statePop(), part = $("custom-nat");
  part.hidden = !natMap(customNat);
  part.innerHTML = `Part of <button type="button" class="linkish">${esc(natMap(customNat)?.name ?? "")}</button>`;
  const set = (id: string, v: string, off: boolean) => { const el = $<HTMLInputElement>(id); if (document.activeElement !== el || off) el.value = v; el.disabled = off; };
  const nm = natMap(customNat), pref = customPref();
  const size = customReps || dr.seats, multi = $<HTMLInputElement>("custom-multi");
  multi.checked = customReps > 0;
  multi.disabled = !!nm;
  $("custom-reps").parentElement!.hidden = !customReps;
  $("custom-people-label").textContent = customReps ? "People per rep" : "People per district";
  set("custom-seats", String(dr.seats), !!nm && !customReps);
  set("custom-reps", String(size), !!nm);
  set("custom-people", String(Math.round(pop / size)), !!nm);
  set("custom-house", nm ? String(nm.house ?? "") : pref.house && houseShare(pref.house) === size ? String(pref.house) : "", !!nm);
  set("custom-tol", String(+(customTol * 100).toFixed(2)), !!nm);
  let big = 0;
  data.precincts.pop.forEach((x, i) => { if (x > data.precincts.pop[big]) big = i; });
  const most = data.precincts.pop[big], unit = data.precincts.unit_label ?? "precinct";
  $("custom-note").textContent = !customReps && most > (pop / dr.seats) * (1 + customTol)
    ? `One ${unit} has ${int(most)} people, more than a district may have here, so not every district can be within the limit.` : "";
}

function wireCustomBox() {
  const on = (id: string, f: (v: number) => void) => $<HTMLInputElement>(id).addEventListener("change", (e) => {
    const el = e.target as HTMLInputElement, v = Number(el.value);
    if (optWorkers || !(v > 0)) { el.blur(); renderCustomBox(); return; }
    f(v);
    el.blur();
    renderCustomBox();
  });
  const seats = (k: number) => Math.min(MAX_SEATS, Math.max(1, Math.round(k)));
  const pref = (p: Partial<CustomPref>) => setCustomPref({ tol: customTol, multi: customReps > 0, ...p });
  const size = (k: number) => (customReps ? setCustomSize(drawings.get(CUSTOM)!.seats, customTol, undefined, k) : setCustomSize(k, customTol)); // (reps, or districts of one)
  on("custom-seats", (v) => { if (!customReps) pref({ people: Math.round(statePop() / seats(v)) }); setCustomSize(seats(v), customTol); });
  on("custom-reps", (v) => { pref({ people: Math.round(statePop() / seats(v)) }); size(seats(v)); });
  $<HTMLInputElement>("custom-multi").addEventListener("change", (e) => {
    const dr = drawings.get(CUSTOM), on = (e.target as HTMLInputElement).checked;
    if (!dr || optWorkers) { renderCustomBox(); return; }
    setCustomPref({ ...customPref(), multi: on });
    // on: as many reps as there were districts, and the districts drawn so far; off: a district for every rep
    let last = 1;
    for (let d = 1; d <= dr.seats; d++) if (dr.count[d]) last = d;
    if (on) setCustomSize(last, customTol, undefined, dr.seats); else setCustomSize(customReps, customTol, undefined, 0);
  });
  $("add-district").addEventListener("click", () => {
    const dr = drawings.get(CUSTOM);
    if (!dr || optWorkers || !customReps || dr.seats >= customReps) return;
    setCustomSize(dr.seats + 1, customTol);
    selectDistrict(dr.seats);
  });
  on("custom-people", (v) => { pref({ people: v }); size(seats(seatsFor(STATE, v))); });
  on("custom-house", (v) => { const h = Math.max(51, Math.round(Math.min(v, MAX_HOUSE))); pref({ house: h }); size(seats(houseShare(h))); });
  on("custom-tol", (v) => { const t = Math.min(MAX_TOL, Math.max(MIN_TOL, v / 100)); setCustomPref({ ...customPref(), tol: t }); setCustomSize(drawings.get(CUSTOM)!.seats, t); });
  $("custom-nat").addEventListener("click", (e) => { if ((e.target as HTMLElement).closest("button")) showUS(); }); // (back to the national map)
}

// ---- the visitor's own maps while viewing (any of them, from the My maps popup). A map with as many districts as
// the chamber is shown as one of its plans; any other through the custom chamber, with the chamber's button still marked
let minePick = ""; // a saved map's id, "draw:<chamber>" for an unsaved one, or "shared" (from a link or a file)
let mineHost: View | "" = ""; // the chamber whose button is marked meanwhile
let planBefore: Record<string, PlanMode> = {}; // and what it showed before
const minePlans = new Map<string, { saved: number; plan: Uint16Array | null }>();
const hostView = (): View => (!drawing && view === CUSTOM && mineHost ? mineHost : view);
interface Mine { seats: number; tol?: number; reps?: number; chamber: View; name: string; saved?: MyMap }
function mineMap(): Mine | null {
  if (minePick === "shared") return shared && shared.state === STATE ? shared : null;
  if (minePick.startsWith("draw:")) {
    const chamber = minePick.slice(5) as View, dr = drawings.get(chamber);
    return dr ? { seats: dr.seats, chamber, name: copies.get(chamber)?.name ?? "", ...(chamber === CUSTOM ? { tol: customTol, reps: customReps } : {}) } : null;
  }
  const x = minePick ? myMaps().find((y) => y.id === minePick && y.state === STATE) : undefined;
  return x ? { seats: x.seats, tol: x.tol, reps: x.reps, chamber: x.chamber as View, name: x.name, saved: x } : null;
}
/** The saved maps offered: on the main site, those of the state's own chambers. */
const listedMaps = () => myMaps().filter((x) => TRIAL || x.chamber !== CUSTOM);
const planDefault = (v: View): PlanMode => planBefore[v] ?? (data.enacted[v]?.district ? "enacted" : "optimized");
/** The map picked, beside chamber `host`'s plans. */
function showMine(host: View) {
  mineHost = host;
  setView(CUSTOM);
}
/** The chamber to show for `v`: a map of the visitor's goes with its chamber when their sizes match. */
function mineView(v: View): View {
  const m = mineMap();
  if (v !== CUSTOM) {
    if (planMode[v] === "mine" && (m?.reps || m?.seats !== data.enacted[v]?.seats)) planMode[v] = planDefault(v);
    return v;
  }
  if (!mineHost) mineHost = firstChamber();
  if (mineHost === CUSTOM) return CUSTOM; // (D.C. has no chambers)
  if (planMode[mineHost] !== "mine") planBefore[mineHost] = planMode[mineHost];
  if (m && (m.reps || m.seats !== data.enacted[mineHost].seats)) { planMode[mineHost] = planDefault(mineHost); return CUSTOM; }
  planMode[mineHost] = m ? "mine" : planDefault(mineHost);
  return mineHost;
}
/** The visitor's map picked; null while it is being read (the view is drawn again then). */
function mineAssignment(): ArrayLike<number> | null {
  const m = mineMap(), x = m?.saved;
  if (!m) return null;
  if (!x) return minePick === "shared" ? shared!.assign : drawings.get(m.chamber)?.assign ?? null;
  const got = minePlans.get(x.id);
  if (got && got.saved === x.saved) return got.plan;
  minePlans.set(x.id, { saved: x.saved, plan: null });
  const code = STATE;
  void savedPlan(x, x.seats).catch(() => null).then((plan) => {
    minePlans.set(x.id, { saved: x.saved, plan });
    if (code !== STATE || minePick !== x.id || drawing || planMode[view] !== "mine") return;
    if (plan) refreshPlan();
    else $("plan-note").textContent = `"${x.name}" can't be shown: this state's precincts have changed since it was saved.`;
  });
  return null;
}

// ---- national maps: one custom map per state
/** A state's part of the national map shown (national.ts). */
async function ownPart(s: NatSetting, abbr: string, n: number): Promise<{ seats: number; assign: ArrayLike<number> | null; reps?: number[] } | null> {
  await flushSave();
  const nm = natMap(s.mine), seats = nm ? natSeats(nm)[abbr] : 0;
  if (!nm || !seats) return null;
  const x = natEntry(nm.id, abbr);
  const was = await isOld(abbr, x?.v);
  if (!x || (x.n !== n && !was) || (nm.multi ? x.reps !== seats : x.seats !== seats)) return { seats, assign: null };
  const assign = await decodePlan(x.plan, x.n, x.seats).then((a) => (was ? toToday(abbr, x.v!, a) : a)).catch(() => null);
  return { seats: x.seats, assign: assign?.some((d) => d > 0) ? assign : null, ...(nm.multi ? { reps: x.mem ?? Array.from(evenReps(seats, x.seats)) } : {}) };
}

function natMineNote(): string {
  const nm = natSetting.plan === "mine" ? natMap(natSetting.mine) : null;
  if (!nm) return "";
  const total = natTotal(nm), drawn = nat?.ready === `mine:${nm.id}` ? `${int(nat.seats(0).total)} of ${int(total)} ${nm.multi ? "reps" : "districts"} drawn. ` : "";
  return `<div class="muted nat-basis">${drawn}Click a state to draw it.</div>`;
}

const NAT_FORM = `<form id="nat-form" class="nat-form">
    <input type="text" name="name" maxlength="60" placeholder="Name, e.g. 650-seat House" aria-label="Name" />
    <label><input type="radio" name="by" value="house" checked /> Seats in the House <input type="number" name="house" min="51" value="435" aria-label="Seats in the House" /></label>
    <label><input type="radio" name="by" value="people" /> People per seat <input type="number" name="people" min="1" value="500000" aria-label="People per seat" /></label>
    <label>Population limit ± <input type="number" name="tol" min="0.1" max="25" step="0.1" value="1" aria-label="Population limit in percent" /> %</label>
    <label><input type="checkbox" name="multi" /> Multi-member districts</label>
    <label><input type="checkbox" name="dc" /> Give D.C. seats</label>
    <p class="mymaps-msg" role="status"></p>
    </form>`;
function newNatMap() {
  closeNotice();
  $("notice-title").textContent = "New national map";
  $("notice-body").innerHTML = NAT_FORM;
  noticeButtons("Cancel", `<button type="submit" form="nat-form" class="primary">Create</button>`);
  wireNatForm($("notice-body").querySelector("form")!);
  $("notice").hidden = false;
  $("notice-body").querySelector<HTMLInputElement>('[name="name"]')!.focus();
}
function wireNatForm(f: HTMLFormElement) {
  const el = (k: string) => f.elements.namedItem(k) as HTMLInputElement;
  for (const k of ["house", "people"]) el(k).addEventListener("focus", () => { f.querySelector<HTMLInputElement>(`[name="by"][value="${k}"]`)!.checked = true; });
  f.addEventListener("submit", (e) => {
    e.preventDefault();
    const say = (t: string) => { f.querySelector(".mymaps-msg")!.textContent = t; };
    const byHouse = (new FormData(f).get("by") ?? "house") === "house", v = Math.round(Number(el(byHouse ? "house" : "people").value));
    const tol = Number(el("tol").value) / 100;
    if (!(v > 0) || (byHouse && v < 51)) { say(byHouse ? "The House needs at least 51 seats." : "Enter the number of people per seat."); return; }
    if (!(tol >= MIN_TOL - 1e-9 && tol <= MAX_TOL + 1e-9)) { say("The population limit can be 0.1% to 25%."); return; }
    const size = byHouse ? { house: v } : { people: v };
    if (byHouse && v > MAX_HOUSE) { say(`The House can have at most ${int(MAX_HOUSE)} seats.`); return; }
    if (!byHouse && natTotal({ ...size, dc: el("dc").checked }) > MAX_HOUSE) { say(`The House can have at most ${int(MAX_HOUSE)} seats, so a seat needs at least 83,000 people.`); return; }
    const m: NatMap = { id: newId(), name: el("name").value.trim() || (byHouse ? `${v}-seat House` : `${int(v)} people per seat`), ...size, dc: el("dc").checked, tol, ...(el("multi").checked ? { multi: true } : {}), saved: Date.now() };
    if (!writeNatMaps([...natMaps(), m])) { say("Browser storage is full. Delete a saved map first."); return; }
    showNatMap(m.id);
  });
}

/** Show a national map; a click on a state then edits its part. */
function showNatMap(id: string) {
  closeNotice();
  if (mode !== "us") showUS();
  natSetting = { ...natSetting, plan: "mine", mine: id };
  setUsView("house");
}

const NAT_FORMAT = "mander-national";
interface NatFile { format: string; version: 1; map: Omit<NatMap, "id" | "saved">; states: { state: string; n: number; v?: string; seats: number; plan: string; reps?: number; mem?: number[] }[] }
function saveNatFile(m: NatMap) {
  const { name, house, people, dc, tol, multi } = m;
  const file: NatFile = { format: NAT_FORMAT, version: 1, map: { name, house, people, dc, tol, multi },
    states: myMaps().filter((x) => x.nat === m.id).map(({ state, n, v, seats, plan, reps, mem }) => ({ state, n, v, seats, plan, reps, mem })) };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(file)], { type: "application/json" }));
  a.download = `${m.name.replace(/[^\w-]+/g, "-") || "national-map"}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function loadNatFile(f: NatFile) {
  const { name, house, people, dc, tol, multi } = f.map ?? {};
  const size = Number(house) >= 51 ? { house: Math.round(Number(house)) } : Number(people) > 0 ? { people: Number(people) } : null;
  if (!size || !Array.isArray(f.states)) throw new Error("the file is incomplete");
  if ((size.house ?? natTotal({ ...size, dc: !!dc })) > MAX_HOUSE) throw new Error(`it has more than ${int(MAX_HOUSE)} seats`);
  const m: NatMap = { id: newId(), name: String(name ?? "National map").slice(0, 60), ...size, dc: !!dc, tol: Math.min(MAX_TOL, Math.max(MIN_TOL, Number(tol) || 0.01)), ...(multi ? { multi: true } : {}), saved: Date.now() };
  const whole = (x: unknown, most: number) => Number.isInteger(x) && Number(x) >= 0 && Number(x) <= most;
  const share = natSeats(m), list = myMaps();
  for (const x of f.states) if ((multi ? x.reps === share[x.state] && x.seats >= 1 && whole(x.seats, x.reps) : share[x.state] === x.seats) && typeof x.plan === "string") list.push({ id: newId(), name: m.name, state: x.state, chamber: CUSTOM, n: Number(x.n), ...(/^[a-z0-9]{1,8}$/.test(String(x.v ?? "")) ? { v: x.v } : {}), seats: x.seats, tol: m.tol, ...(multi ? { reps: x.reps, ...(Array.isArray(x.mem) && x.mem.length === x.seats + 1 && x.mem.every((k) => whole(k, MAX_SEATS)) ? { mem: x.mem } : {}) } : {}), plan: x.plan, saved: Date.now(), nat: m.id });
  if (!writeMyMaps(list) || !writeNatMaps([...natMaps(), m])) { deleteNatMap(m.id); throw new Error("browser storage is full"); }
  showNatMap(m.id);
}

// ---- My maps: named maps kept in this browser, one list for every state; no account and no server
/** What to open once the state's data is in. */
interface Pending { map?: MyMap; nat?: string; look?: boolean; shared?: SharedMap; csv?: { file: DistrictCsv; name: string } } // (nat: the state's part of a national map, edited unless `look`)
let pendingOpen: Pending | null = null;
async function openPending() {
  const p = pendingOpen;
  pendingOpen = null;
  if (!p || !STATE) return;
  const code = STATE;
  if (p.map) await viewSaved(p.map);
  else if (p.shared) await viewShared(p.shared);
  else if (p.csv) await importCsv(p.csv.file, p.csv.name);
  else if (p.nat && p.look) {
    const x = natEntry(p.nat, code);
    if (x) await viewSaved(x);
  } else if (p.nat) await editNatPart(p.nat);
}

const hostFor = (ch: View): View => (ch !== CUSTOM && data.enacted[ch] ? ch : isRaw(hostView()) || hostView() === CUSTOM ? firstChamber() : hostView());
/** Show a saved map of the open state. */
async function viewSaved(x: MyMap) {
  const code = STATE, plan = await savedPlan(x, x.seats).catch(() => null);
  if (code !== STATE || drawing) return;
  if (!plan) { showMyMaps(`"${x.name}" can't be opened: this state's precincts have changed since it was saved.`); return; }
  minePlans.set(x.id, { saved: x.saved, plan });
  minePick = x.id;
  closeNotice();
  showMine(hostFor(x.chamber as View));
}
function viewUnsaved(ch: string) {
  minePick = `draw:${ch}`;
  closeNotice();
  showMine(hostFor(ch as View));
}
async function viewShared(m: SharedMap) {
  const code = STATE, assign = (await isOld(m.state, m.v)) ? await toToday(m.state, m.v!, m.assign).catch(() => null) : carried(m.assign as Uint16Array);
  if (code !== STATE) return;
  if (assign) m = { ...m, assign };
  if (!assign) { notice("This map couldn't be opened", "This state's precincts have changed since it was saved."); return; }
  shared = m;
  minePick = "shared";
  closeNotice();
  showMine(hostFor(m.chamber));
  if (fileToDraw) { fileToDraw = false; await editShown(); }
}

/** A plain message. */
function notice(title: string, text: string) {
  closeNotice();
  $("notice-title").textContent = title;
  $("notice-body").innerHTML = `<p>${esc(text)}</p>`;
  $("notice").hidden = false;
  $("notice-close").focus();
}

let everyState = false; // My maps lists every state's maps, not only the open state's
/** The open state's saved maps, or with All states every state's in alphabetical order; all of them on the national map. */
function showMyMaps(message = "", every = everyState) {
  if (drawing) return;
  closeNotice();
  everyState = every;
  const here = mode === "state" && !!STATE, wide = every || !here;
  const all = listedMaps(), nats = TRIAL && wide ? natMaps().sort((a, b) => b.saved - a.saved) : [];
  const date = (t: number) => (t ? " · edited " + esc(new Date(t).toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" })) : "");
  const nameOf = (c: string) => stateByAbbr(c)?.name ?? c;
  const saved = [...new Set(all.filter((x) => !x.nat).map((x) => x.state))], states = saved.filter((c) => wide || c === STATE).sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
  const more = !wide && (saved.some((c) => c !== STATE) || (TRIAL && natMaps().length > 0)); // (nothing to switch to otherwise)
  const CH: Record<string, string> = { congress: "U.S. House", senate: "Senate", house: "House" };
  const about = (c: string, ch: string, seats: number, reps = 0) => esc(ch === CUSTOM ? sizeText(seats, reps) : `${(c === STATE && data.enacted[ch]?.label) || CH[ch] || ch}, ${sizeText(seats, 0)}`);
  const row = (id: string, name: string, text: string, kind: "map" | "nat") => `<li data-id="${esc(id)}" data-kind="${kind}"><div><button type="button" class="open" data-act="open">${esc(name)}</button><span>${text}</span></div>` +
    `${kind === "nat" ? `<button type="button" data-act="file">Download</button>` : ""}<button type="button" data-act="rename">Rename</button><button type="button" data-act="delete">Delete</button></li>`;
  $("notice-title").textContent = "My maps";
  $("notice-body").innerHTML =
    `<p class="mymaps-msg" role="status">${esc(message)}</p>` +
    (nats.length ? `<h3 class="mymaps-h">National maps</h3><ul class="mymaps">${nats.map((m) => row(m.id, m.name,
      `${int(natTotal(m))} ${m.multi ? "reps, multi-member districts" : "districts"} · ${all.filter((x) => x.nat === m.id).length} of ${Object.keys(natSeats(m)).length} states started${date(Math.max(m.saved, ...all.filter((x) => x.nat === m.id).map((x) => x.saved)))}`, "nat")).join("")}</ul>` : "") +
    states.map((c) => `<h3 class="mymaps-h">${esc(nameOf(c))}</h3><ul class="mymaps">` +
      all.filter((x) => !x.nat && x.state === c).sort((a, b) => b.saved - a.saved).map((x) => row(x.id, x.name, about(c, x.chamber, x.seats, x.reps) + date(x.saved), "map")).join("") + `</ul>`).join("") +
    (states.length || nats.length ? "" : `<p class="planline">${wide ? "No saved maps yet." : `No saved maps in ${esc(nameOf(STATE))} yet.`}</p>`) +
    `<div class="mymaps-tools">${more ? `<button type="button" data-act="every">All states</button>` : ""}<button type="button" data-act="load">Load from file</button>${TRIAL ? `<button type="button" data-act="new">New national map</button>` : ""}</div>` +
    `<p class="muted">Stored only in this browser. To back up a map, open it and use Share.</p>`;
  const body = $("notice-body");
  for (const b of body.querySelectorAll<HTMLButtonElement>("button[data-act]")) b.addEventListener("click", () => myMapsAction(b.dataset.act!, b.closest("li")));
  $("notice").hidden = false;
  $("notice-close").focus();
}

/** The chambers a new map can be of. */
const newKinds = () => Object.entries(data.enacted).filter(([k, c]) => (k === CUSTOM ? TRIAL : c.seats > 1));

/** Load from file: the kinds of file accepted, each opening the file chooser. */
let fileToDraw = false; // the file is opened in Draw (asked for there), not in Explore
function showLoadFile(toDraw = false) {
  closeNotice();
  fileToDraw = toDraw;
  $("notice-title").textContent = "Load from file";
  $("notice-body").innerHTML = `<div class="export-menu">${([[".json", "Map file (.json), downloaded with Share"], [".csv,.txt", "Block assignment CSV, 2020 Census blocks (Dave's Redistricting, Districtr)"], [".csv", "Precinct CSV, exported with Share"]])
    .map(([types, l]) => `<button type="button" data-types="${types}">${esc(l)}</button>`).join("")}</div>`;
  for (const b of $("notice-body").querySelectorAll("button")) b.addEventListener("click", () => {
    const f = $<HTMLInputElement>("load-file");
    f.accept = b.dataset.types!;
    f.click();
  });
  $("notice").hidden = false;
  $("notice-body").querySelector("button")!.focus();
}

function myMapsAction(act: string, li: HTMLLIElement | null) {
  const id = li?.dataset.id ?? "", kind = li?.dataset.kind;
  if (act === "every") { showMyMaps("", true); return; }
  if (act === "new") { newNatMap(); return; }
  if (act === "load") { showLoadFile(); return; }
  if (kind === "nat") {
    const m = natMap(id);
    if (!m) return;
    if (act === "open") { showNatMap(m.id); return; }
    if (act === "file") { void flushSave().then(() => saveNatFile(m)); return; }
    if (act === "rename") {
      const to = window.prompt("New name:", m.name)?.trim().slice(0, 60);
      if (!to) return;
      writeNatMaps(natMaps().map((y) => (y.id === m.id ? { ...y, name: to } : y)));
      writeMyMaps(myMaps().map((y) => (y.nat === m.id ? { ...y, name: to } : y)));
    } else {
      if (!window.confirm(`Delete "${m.name}" and its drawings in every state?`)) return;
      for (const x of myMaps()) if (x.nat === m.id) void dropHistory(x.id);
      deleteNatMap(m.id);
      if (natSetting.mine === m.id) {
        natSetting = { ...natSetting, plan: "enacted", mine: undefined };
        if (mode === "us") setUsView(usView);
      }
    }
  } else {
    const x = myMaps().find((y) => y.id === id);
    if (!x) return;
    if (act === "open") {
      if (x.state === STATE) void viewSaved(x); else { closeNotice(); pendingOpen = { map: x }; void enterState(x.state); }
      return;
    }
    if (act === "rename") {
      const to = window.prompt("New name:", x.name)?.trim().slice(0, 60);
      if (!to || to === x.name) return;
      if (myMaps().some((y) => y.id !== x.id && !y.nat && y.state === x.state && y.name === to && y.chamber === x.chamber)) { showMyMaps(`You already have a map named "${to}".`); return; }
      writeMyMaps(myMaps().map((y) => (y.id === x.id ? { ...y, name: to } : y)));
    } else {
      if (!window.confirm(`Delete "${x.name}"?`)) return;
      writeMyMaps(myMaps().filter((y) => y.id !== x.id));
      void dropHistory(x.id);
    }
  }
  if (mode === "us") renderUsPanel();
  else if (STATE && !isRaw(view) && planMode[view] === "mine") {
    if (mineMap()) renderPlanNote(); // (its name may have changed)
    else { const h = hostView(); planMode[h] = planDefault(h); setView(h === CUSTOM ? "precincts" : h); } // (the map shown was deleted)
  }
  showMyMaps();
}

/** The popup's buttons, in one row: the one that closes it, then the others, the main one last; `left` stands apart. */
function noticeButtons(close: string, others = "", left = "") {
  $("notice-close").textContent = close;
  $("notice-more").innerHTML = others;
  $("notice-left").innerHTML = left;
}

/** Called once when the popup is closed without an answer (askSave). */
let noticeClosed: (() => void) | null = null;
function closeNotice() {
  $("notice").hidden = true;
  noticeButtons("Close");
  const f = noticeClosed;
  noticeClosed = null;
  f?.();
}

/** Localhost only: a Submit button while editing. The drawn map competes with the chamber's best maps
 *  (vite.config.ts submitPlan), then a list of the settings it won or came close in. */
function addSubmit() {
  const b = document.createElement("button");
  b.type = "button"; b.id = "edit-submit"; b.textContent = "Submit";
  const row = document.createElement("div");
  row.className = "seg small";
  row.append(b);
  $("edit-actions").after(row);
  b.addEventListener("click", async () => {
    const dr = drawings.get(view), code = STATE, chamber = view;
    if (!dr || chamber === CUSTOM) { notice("Can't submit this map", "Only maps of the state's own chambers can be submitted."); return; }
    if (dr.count[0] > 0) { notice("Can't submit this map yet", "Every precinct needs a district first."); return; }
    localStorage.removeItem("mander:author"); // (names are no longer kept)
    const file: PlanFile = { format: "mander-plan", version: 1, state: code, chamber, election: data.precincts.election, seats: dr.seats,
      n_precincts: dr.assign.length, data: stampOf(data), assignment: Array.from(dr.assign) };
    b.disabled = true; b.textContent = "Submitting…";
    try {
      if (optimized) await loadOptPlans(optimized, code);
      const before = STATE === code && view === chamber ? standings(file.assignment, file.seats) : [];
      const r = await fetch("/__submit-plan", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(file) });
      const j = await r.json() as { error?: string; log?: string; settings?: (OptEntry & { rank: number })[] };
      if (!r.ok) { if (j.log) console.error(j.log); notice("Couldn't submit", `${j.error ?? "The merge failed"}.`); return; }
      forgetOptimized(code, chamber);
      const o = await loadOptimized(code, chamber);
      if (STATE === code && view === chamber && o) { optimized = o; refreshPlan(); }
      const label = (e: OptEntry) => {
        const c = { ...optChoice[chamber], kind: e.kind, target: e.target ?? "dem", alt: 0, county: Boolean(e.county) || e.kind.endsWith("_county") } as OptChoice;
        const m = EVAL_MARGINS.find(([x]) => x === e.margin)?.[1];
        return choiceLabel(c) + (e.kind === "gerrymander" ? `, ${m}` : "") + (e.county ? ", counties" : "") +
          (e.pp_floor && e.kind === "gerrymander" ? `, ≥ ${floorPercent(e.pp_floor, Boolean(e.county))}% compact` : "");
      };
      const list = (title: string, rows: string[]) => (rows.length ? `<p><b>${title}</b></p><ul>${rows.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
      const all = j.settings ?? [], best = all.filter((x) => !x.rank), alts = all.filter((x) => x.rank);
      const close = before.filter((x) => x.status === "close" && !best.some((u) => u.target === x.e.target && u.margin === x.e.margin &&
        Boolean(u.county) === Boolean(x.e.county) && Math.abs((u.pp_floor ?? 0) - (x.e.pp_floor ?? 0)) < 1e-9)).sort((x, y) => x.closeness - y.closeness).slice(0, 8);
      notice(best.length ? `Your map is now the best in ${best.length} setting${best.length > 1 ? "s" : ""}` : alts.length ? "Your map is now an alternative" : "Your map isn't the best in any setting", "");
      $("notice-body").innerHTML = list("Best map", best.map(label)) + list("Alternative", alts.map(label)) +
        list("Close", close.map((x) => `${label(x.e)}: ${x.detail}`)) + "<p>A short search from your map is running where it's close.</p>";
    } catch (err) {
      notice("Couldn't submit", `${err}`);
    } finally {
      b.disabled = false; b.textContent = "Submit";
    }
  });
}

function saveFile(m: ShownMap) {
  const file: PlanFile = { format: "mander-plan", version: 1, state: STATE, chamber: m.chamber, election: data.precincts.election, ...(m.name ? { name: m.name } : {}),
    seats: m.seats, n_precincts: m.assign.length, data: stampOf(data), assignment: Array.from(m.assign), ...(m.chamber === CUSTOM ? { tol: m.tol ?? 0.05, ...(m.reps ? { reps: m.reps } : {}) } : {}) };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(file)], { type: "application/json" }));
  a.download = `${STATE}-${(m.name || m.chamber).replace(/[^\w-]+/g, "-")}.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** Import a file: shown as a map that isn't kept until it is saved. */
async function loadFile(file: File) {
  const name = file.name.replace(/\.\w+$/, "").slice(0, 60);
  try {
    const text = await file.text();
    if (!text.trimStart().startsWith("{")) {
      const csv = readDistrictCsv(text), st = usStates.features.find((f) => f.properties.fips === Number(csv.fips))?.properties;
      if (!st?.built) throw new Error("its state wasn't recognized");
      if (st.abbr === STATE) await importCsv(csv, name); else { closeNotice(); pendingOpen = { csv: { file: csv, name } }; void enterState(st.abbr); }
      return;
    }
    const j = JSON.parse(text) as PlanFile;
    if (!TRIAL && ((j.format as string) === NAT_FORMAT || j.chamber === CUSTOM)) throw new Error("it isn't a map of one of the state's chambers");
    if ((j.format as string) === NAT_FORMAT) { loadNatFile(j as unknown as NatFile); return; }
    const a = j.assignment, reps = Math.round(Number(j.reps) || 0);
    if (j.format !== "mander-plan") throw new Error("it isn't a saved map");
    if (!stateByAbbr(j.state)?.built || !["congress", "senate", "house", "assembly", "legislature", CUSTOM].includes(j.chamber) || !(j.seats >= 1 && j.seats <= MAX_SEATS) || !Array.isArray(a) ||
      a.length !== j.n_precincts || !a.every((d) => Number.isInteger(d) && d >= 0 && d <= j.seats) || (reps && !(reps >= j.seats && reps <= MAX_SEATS))) throw new Error("the file is incomplete");
    const m: SharedMap = { state: j.state, chamber: j.chamber as View, seats: j.seats, assign: Uint16Array.from(a), name: String(j.name ?? name).slice(0, 60), v: String(j.data ?? ""),
      ...(j.chamber === CUSTOM ? { tol: Math.min(MAX_TOL, Math.max(MIN_TOL, Number(j.tol) || 0.05)), reps } : {}) };
    if (m.state === STATE) await viewShared(m); else { closeNotice(); pendingOpen = { shared: m }; void enterState(m.state); }
  } catch (err) {
    notice(`Could not import ${file.name}`, `${err instanceof Error ? `${err.message[0].toUpperCase()}${err.message.slice(1)}` : err}.`);
  }
}

async function importCsv(csv: DistrictCsv, name: string) {
  const code = STATE, chambers = Object.keys(data.enacted).filter((k) => k !== CUSTOM) as View[], at = hostView();
  try {
    const r = await planFromCsv(csv, code, data.precincts, TRIAL ? null : chambers.map((k) => data.enacted[k].seats));
    if (code !== STATE || drawing) return;
    if (r.seats > MAX_SEATS) throw new Error(`it has ${int(r.seats)} districts, and the most is ${MAX_SEATS}`);
    // the chamber with that many districts, the one on the screen first
    const ch = [at, ...chambers].find((k) => k !== CUSTOM && data.enacted[k]?.seats === r.seats) ?? CUSTOM;
    await viewShared({ state: code, chamber: ch, seats: r.seats, assign: r.assign, name, ...(ch === CUSTOM ? { tol: customPref().tol, reps: 0 } : {}) });
    const unit = data.precincts.unit_label ?? "precinct", many = (k: number, w: string) => `${int(k)} ${w}${k === 1 ? "" : "s"}`;
    const told = [r.split ? `${many(r.split, unit)} ${r.split === 1 ? "was" : "were"} divided between districts and went to the district most of ${r.split === 1 ? "its" : "their"} people are in.` : "",
      r.missing ? csv.kind === "blocks" ? `${many(r.missing, "Census block")} ${r.missing === 1 ? "is" : "are"} not in the file.` : `${many(r.missing, unit)} in the file ${r.missing === 1 ? "is" : "are"} not on this map.` : ""].filter(Boolean).join(" ");
    if (told) notice(`Imported ${name}`, told);
  } catch (err) {
    if (code === STATE) notice(`Could not import ${name}`, `${err instanceof Error ? `${err.message[0].toUpperCase()}${err.message.slice(1)}` : err}.`);
  }
}

/** Show a plan from a shared link once the state's data is loaded. */
async function applyPendingPlan() {
  const pp = pendingPlan;
  if (!pp || pp.state !== STATE || !data.enacted[pp.chamber]) return;
  pendingPlan = null;
  const code = STATE;
  try {
    const own = pp.chamber === CUSTOM;
    if (own && (!(pp.seats >= 1 && pp.seats <= MAX_SEATS) || (pp.reps && !(pp.reps >= pp.seats && pp.reps <= MAX_SEATS)))) throw new Error("link");
    const seats = own ? pp.seats : data.enacted[pp.chamber].seats;
    const was = await isOld(code, pp.v);
    const assign = pp.old ? await decodePlan(pp.code, data.precincts.n, seats)
      : unpackPlan(was ? await oldCode(code, pp.v!, pp.chamber, seats) : codeData(pp.chamber, seats), unb64url(pp.code));
    if (code !== STATE || drawing) return;
    void viewShared({ state: STATE, chamber: pp.chamber as View, seats, assign, v: pp.v, name: "Shared map", ...(own ? { tol: Math.min(MAX_TOL, Math.max(MIN_TOL, pp.tol || 0.05)), reps: pp.reps } : {}) });
  } catch (err) {
    console.error(err);
    notice("This link's map couldn't be opened", "The link may be incomplete.");
  }
}

function wireDraw() {
  $("edit-map").addEventListener("click", () => void editShown());
  $("tab-draw").addEventListener("click", (e) => { (e.currentTarget as HTMLElement).blur(); void openDraw(); });
  $("tab-explore").addEventListener("click", () => void doneEdit());
  $("start-from").addEventListener("change", (e) => { const m = e.target as HTMLSelectElement; m.blur(); void pickStart(m.value); });
  wireFolds();
  $("draw-results").querySelector(".fold-h")!.addEventListener("click", () => { if (drawing) renderDrawResults(); });
  $("unsaved-note").addEventListener("click", (e) => { const ch = (e.target as HTMLElement).dataset.ch; if (ch && drawings.has(ch)) viewUnsaved(ch); });
  for (const id of ["save-map", "edit-save"]) $(id).addEventListener("click", showSave);
  for (const id of ["share-map", "edit-share"]) $(id).addEventListener("click", showShare);
  if (import.meta.env.DEV) addSubmit();
  $("edit-line").addEventListener("click", (e) => {
    const d = Number((e.target as HTMLElement).closest<HTMLElement>("[data-piece]")?.dataset.piece);
    if (!d) return;
    const on = pieceFocus !== d;
    setPieceFocus(on ? d : null);
    if (on) document.querySelector(`#draw-table tr[data-d="${d}"]`)?.scrollIntoView({ block: "center" });
  });
  $("edit-cancel").addEventListener("click", () => void cancelEdit());
  $("edit-delete").addEventListener("click", () => void deleteEdited());
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-tool button")) {
    b.addEventListener("click", () => { tool = b.dataset.tool as "paint" | "pan"; if (tool === "paint") focus.hide(); applyDrawStyle(); });
  }
  for (const b of document.querySelectorAll<HTMLButtonElement>("#draw-color button")) {
    b.addEventListener("click", () => {
      colorBy = b.dataset.color as typeof colorBy;
      if (colorBy === "district") resetShown(); // "Shown" is hidden here: back to the 2024 votes
      syncShownVisible();
      applyDrawStyle();
      recompute();
    });
  }
  const brush = $<HTMLInputElement>("brush");
  brush.addEventListener("input", () => { brushPx = Number(brush.value) / 2; renderDrawPanel(); });
  $<HTMLInputElement>("whole-county").addEventListener("change", (e) => {
    wholeCounty = (e.target as HTMLInputElement).checked;
    renderDrawPanel();
  });
  $("undo").addEventListener("click", () => undoRedo(false));
  $("redo").addEventListener("click", () => undoRedo(true));
  $("notice-close").addEventListener("click", closeNotice);
  wireCustomBox();
  $("notice").addEventListener("click", (e) => { if (e.target === $("notice")) closeNotice(); });
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("notice").hidden) closeNotice(); });
  $<HTMLInputElement>("load-file").addEventListener("change", (e) => {
    const input = e.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = "";
    if (f) void (async () => { if (!drawing || (await leaveForAnother())) await loadFile(f); })();
  });
  $("draw-table").addEventListener("click", (e) => {
    const cell = (e.target as HTMLElement).closest<HTMLElement>("td[data-focus]");
    if (cell) {
      const d = Number(cell.closest<HTMLElement>("tr[data-d]")!.dataset.d);
      setPieceFocus(pieceFocus === d ? null : d); // click again: off
      return;
    }
    const row = (e.target as HTMLElement).closest<HTMLElement>("tr[data-d]");
    if (row) selectDistrict(Number(row.dataset.d));
  });
  window.addEventListener("keydown", (e) => {
    if (!drawing || (e.target as HTMLElement).closest("input, textarea")) return;
    const k = e.key.toLowerCase();
    if (e.key === "Escape" && pieceFocus) { setPieceFocus(null); return; }
    if ((e.ctrlKey || e.metaKey) && k === "z") { e.preventDefault(); undoRedo(e.shiftKey); }
    else if ((e.ctrlKey || e.metaKey) && k === "y") { e.preventDefault(); undoRedo(true); }
    else if ((e.key === "[" || e.key === "]") && drawings.has(view)) {
      const n = drawings.get(view)!.seats + 1; // 0 = unassigned (eraser)
      noteSwitch();
      selectDistrict((selDistrict + (e.key === "]" ? 1 : n - 1)) % n);
    }
    else if (e.key === " " && !spaceDown) { e.preventDefault(); spaceDown = true; applyDrawStyle(); $("brush-cursor").hidden = true; }
    // P switches between the paint and pan tools (holding Space pans while painting)
    else if (!e.ctrlKey && !e.metaKey && !e.altKey && k === "p") {
      document.querySelector<HTMLButtonElement>(`[data-tool="${tool === "paint" ? "pan" : "paint"}"]`)?.click();
    }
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
  pick("#opt-target", "target", (v) => { optSettings.target = v as "dem" | "rep" | "none"; });
  pick("#opt-margin", "margin", (v) => { optSettings.margin = Number(v); });
  pick("#opt-floor", "floor", (v) => { optSettings.floor = Number(v); });
  pick("#opt-time", "effort", (v) => { optSettings.effort = v as Effort; });
  $<HTMLInputElement>("opt-county").addEventListener("change", (e) => { optSettings.county = (e.target as HTMLInputElement).checked; renderOptControls(); });
  $("opt-run").addEventListener("click", () => toggleOptimize());
  renderOptControls();
}

/** Statehouses: the seats for a majority, a supermajority and blocking one, whose chances the polisher protects in
 *  place of seats at a margin; undefined elsewhere. */
const powerSeats = (): number[] | undefined => optimized?.meta.plans.find((e) => e.kind === "power")?.power_seats;

function renderOptControls() {
  const on = (sel: string, attr: string, val: unknown) => {
    for (const b of document.querySelectorAll<HTMLButtonElement>(`${sel} button[data-${attr}]`)) {
      b.setAttribute("aria-checked", String(b.dataset[attr] === String(val)));
    }
  };
  on("#opt-target", "target", optSettings.target);
  on("#opt-margin", "margin", optSettings.margin);
  const odds = powerSeats();
  $("opt-margin").hidden = optSettings.target === "none" || Boolean(odds); // (Unbiased counts no seats)
  for (const [t, x] of [["dem", "D"], ["rep", "R"]]) document.querySelector(`#opt-target [data-target="${t}"]`)!.textContent = `Protect ${x} ${odds ? "odds" : "seats"}`;
  // compactness: the site's levels (keeping counties whole: the county ones, a share of the most compact county-following map);
  // without optimized maps only "no limit", and no county limit
  const levels = optimized ? floorLevels(optimized, optSettings.county) : [0];
  $("opt-county-row").hidden = !optimized;
  $<HTMLInputElement>("opt-county").checked = optSettings.county;
  if (optSettings.floor >= levels.length) optSettings.floor = 0;
  $("opt-floor").hidden = levels.length < 2;
  for (const b of document.querySelectorAll<HTMLButtonElement>("#opt-floor button[data-floor]")) {
    const i = Number(b.dataset.floor);
    b.hidden = i >= levels.length;
    b.textContent = i === 0 ? "Any compactness" : `≥ ${floorPercent(levels[i], optSettings.county)}%`;
  }
  on("#opt-floor", "floor", optSettings.floor);
  on("#opt-time", "effort", optSettings.effort);
  const run = $("opt-run");
  run.textContent = optWorkers ? "Stop" : "Balance & polish";
  run.classList.toggle("running", Boolean(optWorkers));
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
  for (const w of optWorkers ?? []) w.terminate();
  optWorkers = null;
  if (dr && optOriginal) {
    dr.load(optOriginal, false); // back to the drawing, then the result as one undoable step
    if (final) dr.load(final);
    afterDrawChange();
  }
  optOriginal = null;
  renderOptControls();
}

/** The served tie-breaker weights (the pipeline's tidy_weights). */
function tidyWeights(): TidyWeights {
  // (custom maps have no weights of their own: typical ones for a U.S. House map)
  if (view === CUSTOM && !optimized) return { safety: 1.6, pp_mean: 2.7, pp_cap: 0.18, pp_zero: 0.13, water: 0.2, water_cap: 2, water_cap_min: 30, pop: 0.1, pop_tol: popTol() };
  return { ...DEFAULT_TIDY, pop_tol: popTol(), ...((optimized?.meta as unknown as { tidy_weights?: Partial<TidyWeights> })?.tidy_weights ?? {}) };
}

/** A compactness score on the site's scale: 0% = the mean of the chamber's random maps, 100% = the most compact map
 *  known (county modes: the most compact county-following map). Older map sets without a random baseline: the
 *  share of the most compact map. */
function compactPct(pp: number, county = false): number {
  if (!optimized) return 0;
  const m = optimized.meta;
  const best = county ? m.max_pp_county : Math.max(m.max_pp, m.max_pp_county);
  const base = m.random_pp ?? 0;
  return Math.round(((pp - base) / (best - base)) * 100);
}

/** A compactness level on the site's scale (see compactPct). */
function floorPercent(f: number, county = false): number {
  return compactPct(f, county);
}

const siteKeyCache = new WeakMap<Optimized, Map<number, GerryKey>>();
/** Ranking key of a served plan (cached per loaded set of optimized maps). */
function siteKey(i: number): GerryKey {
  const o = optimized!;
  let c = siteKeyCache.get(o);
  if (!c) siteKeyCache.set(o, (c = new Map()));
  let k = c.get(i);
  if (!k) {
    const e = o.meta.plans[i];
    k = gerryKey(ctx, optAssignment(o, i), o.meta.seats, e.target!, e.margin ?? 0, tidyWeights());
    c.set(i, k);
  }
  return k;
}

/** A drawn plan against one served gerrymander setting. */
interface Standing {
  i: number; e: OptEntry; mine: GerryKey; site: GerryKey;
  status: "beat" | "tie" | "close" | "behind" | "unqualified";
  detail: string; closeness: number; // lower = closer
  near: boolean; // unqualified, but only just: compactness within 15% of the floor, county splits within 25% of the cap
}

/** The drawn plan against every served gerrymander setting (best map per setting). */
function standings(assign: ArrayLike<number>, seats: number): Standing[] {
  if (!optimized) return [];
  const o = optimized, out: Standing[] = [];
  const mineBy = new Map<string, GerryKey>();
  const tol = popTol();
  o.meta.plans.forEach((e, i) => {
    if (e.kind !== "gerrymander" || e.rank) return;
    const key = `${e.target}|${e.margin}`;
    let mine = mineBy.get(key);
    if (!mine) mineBy.set(key, (mine = gerryKey(ctx, assign, seats, e.target!, e.margin ?? 0, tidyWeights())));
    const site = siteKey(i);
    const party = e.target === "rep" ? "R" : "D";
    const mg = e.margin ?? 0, fmt = (x: number) => (mg < 0 ? x.toFixed(2) : String(x));
    // shown: what is ranked first -- In reach's seat score, with the seats past the line beside it; else the seats won by the margin
    const ms = mine.wins, ss = site.wins;
    const unit = mg < 0 ? `${party} seat score` : mg > 0 ? `${party} seats won by ${Math.round(mg * 200)}+` : `${party} seats`;
    const past = mg < 0
      ? ` (seats past the line ${mine.expected.toFixed(2)} vs ${site.expected.toFixed(2)})` : "";
    const short: string[] = [];
    if (mine.maxDev > tol + 1e-9) short.push(`population ${(mine.maxDev * 100).toFixed(1)}% off (limit ${pctTol(tol)})`);
    if ((e.pp_floor ?? 0) > mine.ppMean + 1e-9) short.push(`compactness ${mine.ppMean.toFixed(3)}, needs ${(e.pp_floor ?? 0).toFixed(3)}`);
    if (e.county && mine.countySplits > o.meta.county_split_cap) short.push(`${mine.countySplits} county splits, at most ${o.meta.county_split_cap} allowed`);
    const near = mine.maxDev <= tol + 1e-9 && mine.ppMean >= 0.85 * (e.pp_floor ?? 0) &&
      (!e.county || mine.countySplits <= Math.max(o.meta.county_split_cap + 2, 1.25 * o.meta.county_split_cap));
    const cmp = compareKeys(mine, site), gap = site.wins - mine.wins;
    let status: Standing["status"], detail: string, closeness: number;
    if (short.length) {
      status = "unqualified";
      const seatsNote = mine.wins >= site.wins ? ` (your ${fmt(ms)} ${unit} would ${mine.wins > site.wins ? "beat" : "match"} the best found, ${fmt(ss)})` : "";
      detail = short.join("; ") + seatsNote;
      closeness = (e.pp_floor ? ((e.pp_floor - mine.ppMean) / e.pp_floor) : 0) + Math.max(0, gap);
    } else if (cmp > 0) { status = "beat"; detail = `${fmt(ms)} vs ${fmt(ss)} ${unit}${past}`; closeness = -1; }
    else if (cmp === 0) { status = "tie"; detail = "ties the best map found"; closeness = 0; }
    else if (Math.abs(gap) < 1e-6) {
      status = "close";
      detail = Math.abs(site.winsAny - mine.winsAny) >= 1e-6
        ? `same ${fmt(ms)} seats; ${site.winsAny} vs your ${mine.winsAny} seats overall`
        : `same seats; tie-breaker ${mine.value.toFixed(3)} vs ${site.value.toFixed(3)} (safety ${mine.safety.toFixed(2)} vs ${site.safety.toFixed(2)}, compactness ${mine.ppMean.toFixed(3)} vs ${site.ppMean.toFixed(3)})`;
      closeness = site.value - mine.value;
    } else if (gap <= 1 + 1e-6) {
      status = "close"; detail = `${fmt(gap)} short on the ${unit} (${fmt(ms)} vs ${fmt(ss)})${past}`; closeness = gap;
    } else { status = "behind"; detail = `${fmt(gap)} short on the ${unit} (${fmt(ms)} vs ${fmt(ss)})${past}`; closeness = gap; }
    out.push({ i, e, mine, site, status, detail, closeness, near });
  });
  return out;
}

// ---- Evaluate (on localhost only, beside Submit, since 2027-01-01): a drawn map against one of the site's options, beside the site's best and the
// enacted map. Gerrymanders: the highest compactness level the map meets, counties kept when it is within the split
// limit; fair maps: their own level (the score ported in fairscore.ts, the same tie-breaker added).
const EVAL_MARGINS: [number, string][] = [[-0.05, "In reach"], [0, "Any margin"], [0.025, "+5"], [0.05, "+10"], [0.075, "+15"], [0.1, "+20"]];
const evalSel = { option: "compact", margin: 0 }; // (nothing partisan until chosen)

/** The options the chamber has maps for: [id, label]; gerrymanders "gerry_dem" / "gerry_rep", fair maps by kind. */
function evalOptions(): [string, string][] {
  if (!optimized) return [];
  const plans = optimized.meta.plans, base = new Set(plans.map((e) => e.kind.replace(/_county$/, "")));
  return OPT_KINDS.filter(([k]) =>
    k === "gerry_dem" || k === "gerry_rep" ? plans.some((e) => e.kind === "gerrymander" && e.target === k.slice(6)) : base.has(k))
    .map(([k, l]) => [k, l]);
}

/** The margins a party's gerrymanders have on the site. */
function evalMargins(target: string): [number, string][] {
  const have = new Set(optimized!.meta.plans.filter((e) => e.kind === "gerrymander" && e.target === target).map((e) => e.margin ?? 0));
  return EVAL_MARGINS.filter(([m]) => have.has(m));
}

interface EvalCol { name: string; assign: ArrayLike<number> }
/** A table row: level 1-2 rows add up (weight × value) to the row above (indented); nums + better mark the best cells
 *  in bold; weight: how the value counts. */
interface EvalRow { label: string; cells: string[]; hint?: string; level?: number; nums?: number[]; better?: 1 | -1; weight?: string }
interface EvalResult { title: string; verdict: string; rows: EvalRow[] }

/** A weight as shown ("× 1.6", "× −43.6"). */
const wt = (x: number) => `× ${x < 0 ? "−" : ""}${Number(Math.abs(x).toPrecision(3))}`;
const num = (x: number, d: number) => (x < -0.5 * 10 ** -d ? "−" : "") + Math.abs(x).toFixed(d);

/** Seats and (when no row above shows it) compactness on the site's scale. */
function generalRows(cols: EvalCol[], county: boolean, compact: boolean): EvalRow[] {
  const seats = data.enacted[view]?.seats ?? optimized!.meta.seats;
  const r = cols.map((c) => evaluatePlan(ctx, c.assign, seats, shares0));
  const rows: EvalRow[] = [{ label: "Seats (D–R)", cells: r.map((x) => `${x.demSeats}–${seats - x.demSeats - x.tied}${x.tied ? ` (${x.tied} tied)` : ""}`) }];
  if (compact) rows.push({ label: "Compactness", cells: r.map((x) => `${compactPct(x.ppMean, county)}%`), nums: r.map((x) => x.ppMean), better: 1,
    hint: "0%: least compact random maps. 100%: most compact map found" });
  return rows;
}

/** The tie-breaker (points) and its parts at level lv + 1: safety (gerrymanders; outside "Any" in two parts, metrics.ts safetyParts),
 *  compactness (points counted from 0%, so a map at 0% gets none), detached pieces. */
function tieRows(lv: number, seats: number, county: boolean, k: { pp: number; crossings: number; even: number; safety?: number; between?: number; cushion?: number }[], withSafety: boolean, margin = 0): [EvalRow[], number[]] {
  const w = tidyWeights(), z = w.pp_zero ?? 0, cap = Math.max(1, Math.round(w.water_cap * seats), w.water_cap_min);
  const t = k.map((x) => tidyParts(x.pp, w, x.crossings, seats, x.even)), t0 = tidyParts(z, w, 0, seats, 0)[0];
  const pts = k.map((x, j) => (withSafety ? w.safety * (x.safety ?? 0) : 0) + t[j][0] - t0 + t[j][1] + t[j][2]);
  const rows: EvalRow[] = [{ label: "Tie-breaker", level: lv, weight: "sum below", cells: pts.map((x) => num(x, 3)), nums: pts, better: 1 }];
  if (withSafety && margin === 0) rows.push({ label: "Safety of seats won (avg)", level: lv + 1, weight: wt(w.safety), cells: k.map((x) => (x.safety ?? 0).toFixed(2)),
    nums: k.map((x) => x.safety ?? 0), better: 1, hint: "Margin ÷ (margin + 10 points), averaged over seats won" });
  if (withSafety && margin !== 0) {
    const n = Math.round(Math.abs(margin) * 200), top = (n / (n + 10)).toFixed(2);
    rows.push({ label: margin < 0 ? "Safety up to a tie (avg of all districts)" : `Safety up to +${n} (avg of all districts)`, level: lv + 1, weight: wt(w.safety),
      cells: k.map((x) => (x.between ?? 0).toFixed(2)), nums: k.map((x) => x.between ?? 0), better: 1,
      hint: margin < 0 ? `From 0 for a ${n}-point loss to ${top} at a tie or better` : `From 0 for a tie or a loss to ${top} at +${n} or better` },
    { label: margin < 0 ? "Cushion of seats won (avg)" : `Cushion past +${n} (avg of those seats)`, level: lv + 1, weight: wt(Number((w.safety * CUSHION).toPrecision(3))),
      cells: k.map((x) => (x.cushion ?? 0).toFixed(2)), nums: k.map((x) => x.cushion ?? 0), better: 1, hint: "Each further point counts for less" });
  }
  rows.push({ label: "Compactness", level: lv + 1, weight: `${Number((w.pp_mean * (capped(z + (w.pp_cap ?? 0) / (w.pp_cap_fraction ?? 1), w) - capped(z, w))).toPrecision(2))} at 100%, tapering`,
    cells: k.map((x) => `${compactPct(x.pp, county)}%`), nums: k.map((x) => x.pp), better: 1,
    hint: "0%: least compact random maps. 100%: most compact map found" },
  { label: "Detached pieces", level: lv + 1, weight: `${w.water} at none → 0 at ${cap}`, cells: k.map((x) => String(x.crossings)),
    nums: k.map((x) => x.crossings), better: -1, hint: "District parts joined only across water" });
  if (w.pop) rows.push({ label: "Population deviation (avg)", level: lv + 1, weight: `${w.pop} at 0% → 0 at ${pctTol(w.pop_tol!).replace("±", "")}`,
    cells: k.map((x) => `${((1 - x.even) * w.pop_tol! * 100).toFixed(2)}%`), nums: k.map((x) => x.even), better: 1, hint: "How far districts are from equal population" });
  return [rows, pts];
}

/** A gerrymander option: the site's maps for the party and margin, at the highest level the drawn map meets. */
function evalGerry(target: "dem" | "rep", margin: number, mine: ArrayLike<number>, seats: number): EvalResult | string {
  const o = optimized!, cap = o.meta.county_split_cap;
  const all = standings(mine, seats).filter((x) => x.e.target === target && x.e.margin === margin);
  if (!all.length) return "No map for this setting.";
  const k0 = all[0].mine;
  const useCounty = all.some((x) => x.e.county) && k0.countySplits <= cap;
  const pool = all.filter((x) => Boolean(x.e.county) === useCounty);
  const met = pool.filter((x) => x.status !== "unqualified").sort((a, b) => (b.e.pp_floor ?? 0) - (a.e.pp_floor ?? 0));
  const s = met[0] ?? pool.sort((a, b) => (a.e.pp_floor ?? 0) - (b.e.pp_floor ?? 0))[0];
  const party = target === "rep" ? "R" : "D", label = EVAL_MARGINS.find(([m]) => m === margin)?.[1] ?? "";
  const lvl = s.e.pp_floor ? `≥ ${floorPercent(s.e.pp_floor, useCounty)}% compact` : "no compactness limit";
  const title = `Gerrymander for ${target === "rep" ? "Republicans" : "Democrats"}, ${label} · compared at ${lvl}, counties ${useCounty ? "kept" : "ignored"}`;
  const verdict = s.status === "unqualified" ? `Not eligible: ${s.detail}.` : "";
  const cols: EvalCol[] = [{ name: "Yours", assign: mine }, { name: "Best found", assign: optAssignment(o, s.i) }];
  const enacted = data.enacted[view]?.district;
  if (enacted) cols.push({ name: "Enacted", assign: enacted });
  const keys = cols.map((c, j) => j === 0 ? s.mine : j === 1 ? s.site : gerryKey(ctx, c.assign, seats, target, margin, tidyWeights()));
  // the seat score's parts, from the district shares (as metrics.seatValue)
  const sh = cols.map((c) => { const r = evaluatePlan(ctx, c.assign, seats, shares0);
    return Array.from({ length: seats }, (_, d) => (target === "dem" ? r.share[d + 1] : 1 - r.share[d + 1])); });
  const sum = (f: (t: number) => number) => sh.map((v) => v.reduce((a, t) => a + f(t), 0));
  const won = sum((t) => (t > 0.5 ? 1 : 0));
  const [tie, tiePts] = tieRows(margin >= 0 ? 0 : 1, seats, useCounty, keys.map((k) => ({ pp: k.ppMean, crossings: k.crossings, even: k.even, safety: k.safety, between: k.between, cushion: k.cushion })), true, margin);
  const n2 = (v: number[]) => v.map((x) => x.toFixed(2));
  let rows: EvalRow[];
  if (margin === 0) {
    rows = [{ label: `${party} seats won`, weight: "ranked first", cells: won.map(String), nums: won, better: 1 }, ...tie];
  } else if (margin > 0) { // seats past the line, then seats won, then the tie-breaker
    const past = keys.map((k) => k.winsCount);
    rows = [{ label: `${party} seats won by ${Math.round(margin * 200)}+ points`, weight: "ranked first", cells: past.map(String), nums: past, better: 1 },
      { label: `${party} seats won`, weight: "ranked second", cells: won.map(String), nums: won, better: 1 }, ...tie];
  } else {
    const ex = sum((t) => winChance(t, margin));
    const parts: EvalRow[] = [{ label: "Expected seats with a 10-point swing", level: 1, weight: wt(0.95), cells: n2(ex), nums: ex, better: 1 },
      { label: `${party} seats won`, level: 1, weight: wt(0.05), cells: won.map(String), nums: won, better: 1 }];
    const total = keys.map((k, j) => k.wins - k.value + tiePts[j]);
    rows = [{ label: "Seat score", weight: "sum below", cells: total.map((x) => x.toFixed(3)), nums: total, better: 1 },
      ...parts, ...tie];
  }
  return { title, verdict, rows: [...rows, ...generalRows(cols, useCounty, false)] };
}

/** The minority setting's loss for a map: squared gaps between each group's seats credited and its fair share (its
 *  share of the state's adults × seats), summed; null without demographics. */
function minorityLoss(assign: ArrayLike<number>, seats: number): { loss: number; credit: number[]; targets: number[] } | null {
  if (!demo || demo.vap.length !== assign.length) return null;
  const vap = new Array(seats).fill(0), g = GROUP_COLS.map(() => new Array(seats).fill(0)), tot = GROUP_COLS.map(() => 0);
  let all = 0;
  for (let i = 0; i < assign.length; i++) {
    const d = assign[i] - 1;
    all += demo.vap[i];
    if (d >= 0) vap[d] += demo.vap[i];
    GROUP_COLS.forEach((c, j) => { const x = demo![c][i]; tot[j] += x; if (d >= 0) g[j][d] += x; });
  }
  const targets = tot.map((x) => (x / all) * seats), [core, credit] = minorityValue(vap, g, targets);
  return { loss: -core, credit, targets };
}

/** A fair option's score inputs for a map. */
interface FairKey { core: number; pp: number; crossings: number; even: number; split: number; gap?: number;
  comp?: { band: number; out: number; seatOff: number }; sym?: { shape: number; seatOff: number; nowOff: number }; credit?: number[]; targets?: number[] }
function fairKey(kind: string, assign: ArrayLike<number>, seats: number): FairKey {
  const r = evaluatePlan(ctx, assign, seats, shares0);
  const s = Array.from({ length: seats }, (_, d) => r.share[d + 1]);
  const T = { pp: r.ppMean, crossings: waterCrossings(ctx, assign), even: evenness(r.pop, r.ideal, popTol(), seats), split: r.countySplits };
  const meta = optimized!.meta as unknown as { symmetric?: SymTarget };
  const b = kind.replace(/_county$/, "");
  let tp = 0, dm = 0;
  for (let i = 0; i < ctx.n; i++) { tp += ctx.tp[i]; dm += ctx.dem[i]; }
  if (b === "proportional") {
    const sigma = optimized!.meta.plans.find((e) => e.kind === kind)?.swing_range ?? 0.05, core = proportionalValue(s, dm / tp, sigma);
    return { core, gap: -core, ...T };
  }
  if (b === "competitive") return { core: competitiveValue(s, meta.symmetric ?? null), comp: competitiveRaw(s, meta.symmetric ?? null), ...T };
  if (b === "symmetric") {
    if (!meta.symmetric) return { core: NaN, ...T };
    return { core: typicalValue(s, meta.symmetric), sym: typicalRaw(s, meta.symmetric), ...T };
  }
  if (b === "minority") {
    const x = minorityLoss(assign, seats);
    return x ? { core: -x.loss, credit: x.credit, targets: x.targets, ...T } : { core: NaN, ...T };
  }
  if (b === "compact") return { core: r.ppMean, ...T };
  return { core: -r.countySplits, ...T };
}

/** A fair option: the site's best map of the kind (counties kept when the drawn map is within the split limit and
 *  the kind has a county version). */
function evalFair(base: string, mine: ArrayLike<number>, seats: number): EvalResult | string {
  const o = optimized!, cap = o.meta.county_split_cap, tol = popTol();
  const r0 = evaluatePlan(ctx, mine, seats, shares0);
  const hasCounty = o.meta.plans.some((e) => e.kind === `${base}_county`);
  const county = hasCounty && r0.countySplits <= cap, kind = county ? `${base}_county` : base;
  const i = o.meta.plans.findIndex((e) => e.kind === kind && !e.rank);
  if (i < 0) return "No map for this setting.";
  const e = o.meta.plans[i], floor = e.pp_floor ?? 0;
  const cols: EvalCol[] = [{ name: "Yours", assign: mine }, { name: "Best found", assign: optAssignment(o, i) }];
  const enacted = data.enacted[view]?.district;
  if (enacted) cols.push({ name: "Enacted", assign: enacted });
  const k = cols.map((c) => fairKey(kind, c.assign, seats));
  if (Number.isNaN(k[0].core)) return "This option's score isn't available for this state.";
  const label = OPT_KINDS.find(([x]) => x === base)?.[1] ?? base;
  const title = `${label} · ${floor ? `at ≥ ${floorPercent(floor, county)}% compact` : "no compactness limit"}, counties ${county ? "kept" : "ignored"}`;
  let dev = 0;
  for (let d = 1; d <= seats; d++) dev = Math.max(dev, Math.abs(r0.pop[d] / r0.ideal - 1));
  const why: string[] = [];
  if (dev > tol + 1e-9) why.push(`population ${(dev * 100).toFixed(1)}% off (limit ${pctTol(tol)})`);
  if (r0.ppMean + 1e-9 < floor) why.push(`compactness ${compactPct(r0.ppMean, county)}%, needs ${floorPercent(floor, county)}%`);
  const verdict = why.length ? `Not eligible: ${why.join("; ")}.` : "";
  const rows: EvalRow[] = [];
  if (base === "fewest_splits") {
    rows.push({ label: "County splits", weight: "ranked first", cells: k.map((x) => String(x.split)), nums: k.map((x) => x.split), better: -1 },
      { label: "Compactness", weight: "breaks ties", cells: k.map((x) => `${compactPct(x.pp, county)}%`), nums: k.map((x) => x.pp), better: 1 });
    return { title, verdict, rows: [...rows, ...generalRows(cols, county, false)] };
  }
  if (base === "compact") return { title, verdict, rows: generalRows(cols, county, true) };
  const meta = o.meta as unknown as { symmetric?: SymTarget };
  const parts: EvalRow[] = [];
  const add = (label: string, weight: string, v: number[], d: number, better: 1 | -1, hint?: string) =>
    parts.push({ label, level: 1, weight, cells: v.map((x) => num(x, d)), nums: v, better, hint });
  if (base === "proportional")
    add("Seats away from proportional", wt(-1), k.map((x) => x.gap!), 3, -1, "Averaged over statewide swings");
  if (base === "competitive") {
    add("Close districts", wt(1), k.map((x) => x.comp!.band), 2, 1, "1 at 50%, falling to ½ at 45% or 55%");
    const out = k.map((x) => x.comp!.out);
    if (out.some(Number.isFinite)) parts.push({ label: "Next closest district: points from 45–55%", level: 1, weight: `${COMPETITIVE_NEAR} at 0 → 0 at 50`,
      cells: out.map((x) => (Number.isFinite(x) ? (x * 100).toFixed(1) : "—")), nums: out.map((x) => (Number.isFinite(x) ? x : 0)), better: -1 });
    if (meta.symmetric?.seat_target != null) add("Seats away from the symmetric target", wt(-COMPETITIVE_SEAT_WEIGHT), k.map((x) => x.comp!.seatOff), 2, -1,
      undefined);
  }
  if (base === "symmetric") {
    const t = meta.symmetric!;
    add("District vote shares, distance from the symmetric target", wt(-t.weight), k.map((x) => x.sym!.shape), 4, -1,
      "Districts sorted by vote share and compared in order");
    if ((t.seat_weight ?? 0) > 0) add("Seats away from the target, averaged over swings", wt(-t.seat_weight!), k.map((x) => x.sym!.seatOff), 2, -1);
    if ((t.now_weight ?? 0) > 0) add("Seats away from the target, 2024 result", wt(-t.now_weight!), k.map((x) => x.sym!.nowOff), 2, -1);
  }
  if (base === "minority") {
    const tg = k[0].targets!;
    GROUP_COLS.forEach((c, j) => {
      if (tg[j] < 0.25) return;
      parts.push({ label: `${c === "white" ? "White" : GROUP_LABELS[c]} seats credited (fair share ${tg[j].toFixed(2)})`, level: 1, weight: "−(credited − share)²",
        cells: k.map((x) => x.credit![j].toFixed(2)), nums: k.map((x) => -Math.abs(x.credit![j] - tg[j])), better: 1,
        hint: "Each district is split among its groups, with larger groups counting extra" });
    });
  }
  const [tie, tiePts] = tieRows(1, seats, county, k, false);
  const total = k.map((x, j) => x.core + tiePts[j]);
  rows.push({ label: "Ranking score", weight: "sum below", cells: total.map((x) => num(x, 3)), nums: total, better: 1 },
    ...parts, ...tie);
  return { title, verdict, rows: [...rows, ...generalRows(cols, county, false)] };
}

function renderEval() {
  const dr = shownMap(), body = $("eval-body");
  const opts = evalOptions();
  const sel = $<HTMLSelectElement>("eval-option"), msel = $<HTMLSelectElement>("eval-margin");
  sel.innerHTML = opts.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
  if (!opts.some(([k]) => k === evalSel.option)) evalSel.option = opts[0]?.[0] ?? "";
  sel.value = evalSel.option;
  const gerry = evalSel.option.startsWith("gerry_"), target = evalSel.option.slice(6) as "dem" | "rep";
  msel.hidden = !gerry;
  if (gerry) {
    const ms = evalMargins(target);
    msel.innerHTML = ms.map(([m, l]) => `<option value="${m}">${l}</option>`).join("");
    if (!ms.some(([m]) => m === evalSel.margin)) evalSel.margin = ms.find(([m]) => m === 0)?.[0] ?? ms[0]?.[0] ?? 0;
    msel.value = String(evalSel.margin);
  }
  if (!dr || !optimized) { body.textContent = "Nothing to evaluate."; return; }
  if (!optimized.plans) { body.textContent = "Loading…"; needOptPlans(() => { if (!$("eval-dialog").hidden) renderEval(); }); return; }
  const res = gerry ? evalGerry(target, evalSel.margin, dr.assign, dr.seats) : evalFair(evalSel.option, dr.assign, dr.seats);
  if (typeof res === "string") { body.textContent = res; return; }
  const names = ["Yours", "Best found", ...(data.enacted[view]?.district ? ["Enacted"] : [])];
  body.innerHTML = `<p class="planline muted">${esc(res.title)}</p>${res.verdict ? `<p class="planline"><b>${esc(res.verdict)}</b></p>` : ""}` +
    `<table class="eval-table"><thead><tr><th></th><th class="eval-w">Weight</th>${names.map((n) => `<th>${n}</th>`).join("")}</tr></thead><tbody>` +
    res.rows.map((r) => {
      let best = new Set<number>();
      if (r.nums && r.better) {
        const v = r.nums.map((x) => x * r.better!), top = Math.max(...v);
        best = new Set(v.flatMap((x, j) => (Math.abs(x - top) < 1e-9 ? [j] : [])));
        if (best.size === v.length) best = new Set(); // (all equal: no best)
      }
      const cls = r.level ? ` class="eval-l${r.level}"` : "";
      return `<tr${cls}><td${r.hint ? ` title="${esc(r.hint)}"` : ""}>${esc(r.label)}</td><td class="eval-w">${esc(r.weight ?? "")}</td>${r.cells.map((c, j) => `<td>${best.has(j) ? `<b>${esc(c)}</b>` : esc(c)}</td>`).join("")}</tr>`;
    }).join("") +
    "</tbody></table>";
}

function openEval() {
  $("eval-dialog").hidden = false;
  $("eval-body").textContent = "Evaluating…";
  setTimeout(renderEval, 0); // (let the popup appear first: big states take a moment)
}

/** The Evaluate button, for the visitor's own maps: on once every precinct is assigned and the site's maps are in. */
function updateEvalButton(whole: boolean) {
  const b = $<HTMLButtonElement>("draw-eval");
  b.hidden = drawing || planMode[view] !== "mine";
  b.disabled = !whole || !optimized;
  b.title = evalTitle(whole);
}
const evalTitle = (whole: boolean) => (view === CUSTOM && !optimized ? "No maps of this size to compare with" : !optimized ? "No maps for this chamber to compare with yet" : !whole ? "Assign every precinct to evaluate" : "");

/** Its two buttons and popup. */
function addEval() {
  $("edit-share").insertAdjacentHTML("afterend", `<button type="button" id="edit-eval" aria-haspopup="dialog">Evaluate</button>`);
  $("placement").insertAdjacentHTML("afterend", `<p class="planline"><button type="button" id="draw-eval" hidden>Evaluate</button></p>`);
  document.body.insertAdjacentHTML("beforeend", `<div id="eval-dialog" class="modal-backdrop" hidden>
    <div class="modal eval-modal" role="dialog" aria-modal="true" aria-labelledby="eval-title">
      <h2 id="eval-title">Evaluate your map</h2>
      <div class="eval-pick"><select id="eval-option" aria-label="Option"></select><select id="eval-margin" aria-label="Safety" hidden></select></div>
      <div id="eval-body"></div>
      <div class="modal-actions"><button type="button" id="eval-close">Close</button></div>
    </div></div>`);
  for (const id of ["draw-eval", "edit-eval"]) $(id).addEventListener("click", openEval);
  $("eval-close").addEventListener("click", () => { $("eval-dialog").hidden = true; });
  $("eval-dialog").addEventListener("click", (ev) => { if (ev.target === ev.currentTarget) $("eval-dialog").hidden = true; });
  $<HTMLSelectElement>("eval-option").addEventListener("change", (ev) => { evalSel.option = (ev.target as HTMLSelectElement).value; renderEval(); });
  $<HTMLSelectElement>("eval-margin").addEventListener("change", (ev) => { evalSel.margin = Number((ev.target as HTMLSelectElement).value); renderEval(); });
}

function toggleOptimize(random = false) {
  // Stop: a worker can't read messages while its search runs (it is one long call), so stopping terminates the
  // workers and keeps the best map each one last reported
  if (optWorkers) { stopOptimizing?.(); return; }
  const dr = drawings.get(view);
  if (!dr) return;
  if (!xyCache.has(data.code)) { // (the centroids first)
    const code = data.code;
    $("opt-status").textContent = "Loading precinct positions…";
    void loadXY(code, adj).then(() => { if (data.code === code) toggleOptimize(random); });
    return;
  }
  const p = data.precincts;
  const n = p.n;
  // districts of several reps: how many each is to have, and the searches' numbering, which leaves out the ones that get none
  let K = dr.seats, mem: Int32Array | undefined, back: number[] | null = null;
  const reps = repsTotal();
  if (reps) {
    const all = random ? evenReps(reps, dr.seats) : planReps(dr.pop, reps, dr.pop.reduce((t, x) => t + x, 0) / reps);
    if (all.length - 1 > dr.seats) setCustomSize(all.length - 1, customTol); // (a new district for the land not drawn)
    back = [0];
    all.forEach((k, d) => { if (k > 0) back!.push(d); });
    mem = Int32Array.from(back, (d) => (d ? all[d] : 0));
    K = back.length - 1;
  }
  const fwd = back ? new Map(back.map((d, i) => [d, i])) : null;
  const inward = (asg: ArrayLike<number>): ArrayLike<number> => (fwd ? Int32Array.from(asg, (d) => fwd.get(d) ?? 0) : asg);
  const outward = (asg: ArrayLike<number>): ArrayLike<number> => (back ? Int32Array.from(asg, (d) => back![d]) : asg);
  const { elen, usable, land: landE } = graphArrays(data, ctx, adj);
  // the Random start: an empty drawing filled in and balanced, no polishing
  const effort: Effort = random ? "balance" : optSettings.effort, balanceOnly = effort === "balance";
  const county = !random && optSettings.county && Boolean(optimized), splitCap = county ? optimized!.meta.county_split_cap : Infinity;
  const levels = optimized ? floorLevels(optimized, county) : [0];
  const ppFloor = balanceOnly ? 0 : levels[Math.min(optSettings.floor, levels.length - 1)] ?? 0;
  const tw = tidyWeights();
  const tol = popTol();
  // whose seats to protect: Unbiased runs as "dem" internally but scores no seats (worker unbiased)
  const unbiased = random || optSettings.target === "none";
  const target: "dem" | "rep" = unbiased ? "dem" : (optSettings.target as "dem" | "rep");
  const power = unbiased || mem ? undefined : powerSeats(), odds = power ? powerScorer(K, power) : null;
  const margin = unbiased || power ? 0 : optSettings.margin;
  // county index per precinct (county splits)
  const ctyId = new Map<string, number>();
  const ctyIdx = Int32Array.from(p.county, (c) => { let j = ctyId.get(c); if (j === undefined) ctyId.set(c, j = ctyId.size); return j; });
  const splitsOf = (asg: ArrayLike<number>) => {
    const seen = new Set<number>(), per = new Int32Array(ctyId.size);
    for (let i = 0; i < n; i++) { const key = ctyIdx[i] * 1000 + asg[i]; if (!seen.has(key)) { seen.add(key); per[ctyIdx[i]]++; } }
    return per.reduce((t, x) => t + Math.max(0, x - 1), 0);
  };
  const input: OptInput = {
    n, seats: K, mem, start: adj.start, nbr: adj.nbr, elen,
    pop: Float64Array.from(p.pop), dem: Float64Array.from(p.dem), rep: Float64Array.from(p.rep),
    area: Float64Array.from(p.area), outer: Float64Array.from(p.outer_len),
    assign: random ? new Int32Array(n) : Int32Array.from(inward(dr.assign)), tol, target, margin, ppFloor,
    tidy: { safety: unbiased ? 0 : tw.safety, pp_mean: tw.pp_mean, pp_cap: tw.pp_cap ?? 0, pp_zero: tw.pp_zero ?? 0, pop: tw.pop ?? 0 },
    seconds: EFFORT_CEILING[effort], seed: 0, effort: effort === "balance" ? "light" : effort, balanceOnly,
    xy: xyCache.get(data.code) ?? undefined,
    usable, land: landE,
    // the water term (fewer detached pieces): the pipeline's search weight, the site's ranking weight in the tidy phase
    water: { search: 0.25, tidy: tw.water, cap: Math.max(1, Math.round(tw.water_cap * K), tw.water_cap_min) },
    keepSeats: !unbiased, // (protecting a party: never gives one of its seats away)
    unbiased,
    county: ctyIdx, splitCap: county ? splitCap : undefined, power,
  };
  optOriginal = Uint16Array.from(dr.assign);
  // parallel searches from different seeds; the best is kept, ranked like the site
  const nW = random ? 1 : Math.max(1, Math.min(8, (navigator.hardwareConcurrency || 4) - 1));
  const party = target === "dem" ? "D" : "R", by = byMargin(margin);
  const neat = (x: GerryKey) => tw.pp_mean * capped(x.ppMean, tw) + (tw.pop ?? 0) * x.even; // (Unbiased: compactness and even population)
  /** A map's statehouse score for the party (out of 3). */
  const oddsOf = (asg: ArrayLike<number>) => {
    const D = new Float64Array(K + 1), V = new Float64Array(K + 1);
    for (let i = 0; i < n; i++) { D[asg[i]] += (target === "dem" ? p.dem : p.rep)[i]; V[asg[i]] += p.dem[i] + p.rep[i]; }
    return odds!.score((d) => (V[d + 1] > 0 ? D[d + 1] / V[d + 1] : 0.5));
  };
  /** The site's statehouse ranking: the score in seats, then every tie-breaker. */
  const full = (x: GerryKey) => K * x.odds! + neat(x) + input.water.tidy * (1 - Math.min(x.crossings, input.water.cap) / input.water.cap);
  const better = (x: GerryKey, y: GerryKey) => (odds ? full(y) - full(x) : unbiased ? neat(y) - neat(x) : compareKeys(y, x));
  // before -> after: population deviation, compactness, seats, residents moved (2026-12-09)
  const totalPop = p.pop.reduce((t, x) => t + x, 0);
  const keyOf = (asg: ArrayLike<number>): GerryKey => ({ ...gerryKey(ctx, asg, K, target, margin, tw, mem), odds: odds ? oddsOf(asg) : undefined });
  const ppText = (pp: number) => (optimized ? `${floorPercent(pp, county)}%` : pp.toFixed(3));
  const summary = (drawn: ArrayLike<number>, after: ArrayLike<number>) => {
    const before = inward(drawn);
    const k0 = gerryKey(ctx, before, K, "dem", 0, tw, mem), k1 = gerryKey(ctx, after, K, "dem", 0, tw, mem);
    let moved = 0;
    for (let i = 0; i < n; i++) if (before[i] && before[i] !== after[i]) moved += p.pop[i];
    const atMargin = (asg: ArrayLike<number>) => keyOf(asg).winsCount;
    const seatsTxt = (k: GerryKey) => `D ${k.winsAny} – R ${(reps || K) - k.winsAny}`;
    // a drawing with empty districts has no seat count or compactness of its own to compare with
    const have = new Set(Array.from(before)), whole = Array.from({ length: K }, (_, i) => i + 1).every((d) => have.has(d));
    const was = (x: string | number) => (whole ? `${x} → ` : "");
    return `population off by ${was(`${(k0.maxDev * 100).toFixed(2)}%`)}${(k1.maxDev * 100).toFixed(2)}%; ` +
      `compactness ${was(ppText(k0.ppMean))}${ppText(k1.ppMean)}; seats ${was(seatsTxt(k0))}${seatsTxt(k1)}; ` +
      (odds ? `${party} statehouse score ${was(oddsOf(before).toFixed(2))}${oddsOf(after).toFixed(2)} of 3; ` : "") +
      (margin !== 0 ? `${party} seats${by} ${was(atMargin(before))}${atMargin(after)}; ` : "") +
      `county splits ${was(splitsOf(before))}${splitsOf(after)}` +
      (have.size > 1 || !have.has(0) ? `; ${(100 * moved / totalPop).toFixed(1)}% of residents in a different district` : "");
  };
  const fmtW = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(2));
  const latest: { score: number; pp: number }[] = Array.from({ length: nW }, () => ({ score: -Infinity, pp: 0 }));
  const results: { assign: Int32Array; feasible: boolean; steps: number; note: string; past?: number }[] = [];
  const snapshots: ({ assign: Int32Array; feasible: boolean; steps: number } | null)[] = Array.from({ length: nW }, () => null);
  const errors: string[] = [], done: boolean[] = [];
  let tryTimer = 0, shown: ArrayLike<number> | null = null; // (the best map so far, on screen between tries)
  let finished = 0, lastPreview = 0, stopped = false, stage = 0;
  /** Every district in one piece: checked here too, whatever the search says (2026-12-31). */
  const whole = (asg: ArrayLike<number>) => usablePieces(asg, K, true).every((x, d) => d === 0 || x === 1);
  const meets = (asg: ArrayLike<number>, k: GerryKey) => whole(asg) && k.ppMean + 1e-9 >= ppFloor && (!county || splitsOf(asg) <= splitCap);
  const started = performance.now();
  let endTimer = 0;
  const finalize = () => {
    stopOptimizing = null;
    clearTimeout(endTimer);
    clearTimeout(tryTimer);
    if (stopped) {
      // stopped: keep the map as it is now (best search so far), even if not yet balanced or compact enough; Undo
      // goes back to the drawing
      const ok = results.filter((r) => r.feasible).map((r) => ({ r, k: keyOf(r.assign) }))
        .filter((x) => meets(x.r.assign, x.k)).sort((x, y) => better(x.k, y.k));
      const top = latest.reduce((bi, x, j) => (snapshots[j] && x.score > latest[bi].score ? j : bi), 0);
      const pick = ok[0]?.r.assign ?? snapshots[top]?.assign;
      finishOptimizing(pick ? outward(pick) : null);
      if (!pick) { $("opt-status").textContent = "Stopped. No map found yet."; return; }
      const k = keyOf(pick);
      $("opt-status").textContent = `Stopped: ${fmtW(k.expected)} ${party} seats${by}; compactness ${ppText(k.ppMean)}` +
        (ok.length ? "." : k.maxDev > tol + 1e-9 ? `; population up to ${(k.maxDev * 100).toFixed(1)}% off.`
          : ppFloor && k.ppMean < ppFloor ? ` (below ${floorPercent(ppFloor, county)}%).` : county && splitsOf(pick) > splitCap ? `; ${splitsOf(pick)} county splits.` : ".");
      return;
    }
    const ranked = results.filter((r) => r.feasible).map((r) => ({ r, k: keyOf(r.assign) }))
      .filter((x) => meets(x.r.assign, x.k)).sort((x, y) => better(x.k, y.k));
    if (!ranked.length) {
      // the limits weren't all met: the best it got is kept, whatever it misses, never the drawing as it was
      const got: { assign: ArrayLike<number>; past?: number }[] = results.length ? results : snapshots.filter((s) => s !== null);
      const top = got.map((r) => ({ r, k: keyOf(r.assign) }))
        .sort((x, y) => Number(whole(y.r.assign)) - Number(whole(x.r.assign)) || (x.r.past ?? 0) - (y.r.past ?? 0) || Math.max(x.k.maxDev, tol + 1e-9) - Math.max(y.k.maxDev, tol + 1e-9) || (county ? Math.max(splitsOf(x.r.assign), splitCap) - Math.max(splitsOf(y.r.assign), splitCap) : 0) || Math.min(y.k.ppMean, ppFloor) - Math.min(x.k.ppMean, ppFloor) || better(x.k, y.k))[0]; // (then the closest to the compactness level)
      finishOptimizing(top ? outward(top.r.assign) : null);
      if (!top) { $("opt-status").textContent = `Could not optimize: ${errors[0] ?? "no result"}.`; return; }
      const miss: string[] = [];
      if (!whole(top.r.assign)) miss.push("Unable to keep every district in one piece");
      if (top.k.maxDev > tol + 1e-9) {
        const big = p.pop.reduce((t, x) => Math.max(t, x), 0);
        miss.push(`Unable to balance population within ${pctTol(tol)}: closest found is ${(top.k.maxDev * 100).toFixed(1)}% off` +
          (big > (totalPop / (reps || K)) * ((mem ? Math.max(...mem) : 1) + tol) ? `. One ${p.unit_label ?? "precinct"} has ${int(big)} people, more than a district may have` : ""));
      }
      if (top.k.ppMean + 1e-9 < ppFloor) miss.push(`Unable to reach ${floorPercent(ppFloor, county)}% compactness: highest compactness found is ${floorPercent(top.k.ppMean, county)}%`);
      if (county && splitsOf(top.r.assign) > splitCap) miss.push(`Unable to keep to ${splitCap} county split${splitCap === 1 ? "" : "s"}: fewest found is ${splitsOf(top.r.assign)}`);
      if (results.some((r) => r.note.startsWith("keep:")) && !miss.length) miss.push("Unable to keep every protected seat");
      $("opt-status").textContent = (miss.length ? miss.join(". ") : "Unable to meet every limit") + (effort === "medium" ? ". Try Heavy." : effort === "light" ? ". Try Medium or Heavy." : "");
      return;
    }
    const b = ranked[0];
    const report = summary(optOriginal ?? dr.assign, b.r.assign); // (before finishOptimizing, which clears optOriginal)
    finishOptimizing(outward(b.r.assign));
    if (random) { $("opt-status").textContent = `Random map with ${sizeText(K, reps)}, all within ${pctTol(tol)}.`; return; }
    $("opt-status").textContent = `Done: ${report}.`;
  };
  optWorkers = [];
  for (let wi = 0; wi < nW; wi++) {
    const w = new Worker(new URL("../optimizer/optimize.worker.ts", import.meta.url), { type: "module" });
    w.onmessage = (e: MessageEvent<OptMessage>) => {
      const m = e.data;
      if (!optWorkers) return;
      if (m.type === "try") {
        // nothing better for a second: a map being tried shows for 0.4 s, then the best one again
        const now = performance.now();
        if (now - lastPreview < 1000) return;
        lastPreview = now;
        previewPlan(outward(m.assign));
        clearTimeout(tryTimer);
        tryTimer = window.setTimeout(() => { if (optWorkers) previewPlan(shown ?? optOriginal!); }, 400);
        return;
      }
      if (m.type === "progress") {
        latest[wi] = { score: m.phase === "prepared" ? -Infinity : m.score, pp: m.pp ?? 0 };
        if (m.assign) snapshots[wi] = { assign: m.assign, feasible: m.feasible, steps: m.steps };
        const top = latest.reduce((bi, x, j) => (x.score > latest[bi].score ? j : bi), 0);
        const now = performance.now();
        if (m.assign && top === wi && now - lastPreview > 400) { lastPreview = now; clearTimeout(tryTimer); previewPlan((shown = outward(m.assign))); } else if (m.assign && top === wi) shown = outward(m.assign);
        // the stage of the search furthest along (they move on at different times)
        stage = Math.max(stage, { balance: 1, shape: 2, score: 3 }[m.phase] ?? 0);
        const light = effort === "light", steps = unbiased || (light && !ppFloor) ? 2 : 3, pp = latest[top].pp;
        if (stage && !random) $("opt-status").textContent = `Step ${Math.min(stage, steps)} of ${steps}: ` + (stage === 1 ? "balancing population…"
          : `${stage === 2 ? "cleaning up shapes" : `improving the ${party} ${odds ? "statehouse" : EVAL_MARGINS.find(([x]) => x === margin)?.[1] ?? ""} score`}…` +
            (pp ? ` ${ppText(pp)}${optimized ? " compact" : " compactness"} so far.` : ""));
      } else {
        if (m.type === "done") results.push(m); else errors.push(m.message);
        w.terminate();
        done[wi] = true;
        if (++finished === nW) finalize();
        // one map has every requirement: the other searches get as long again, then the best map so far counts
        else if (m.type === "done" && m.feasible && !endTimer && meets(m.assign, keyOf(m.assign))) {
          endTimer = window.setTimeout(() => {
            if (!optWorkers || finished === nW) return;
            optWorkers.forEach((x, j) => { if (!done[j]) { x.terminate(); const sn = snapshots[j]; if (sn) results.push({ ...sn, note: "" }); } });
            finalize();
          }, performance.now() - started);
        }
      }
    };
    w.postMessage({ ...input, seed: Math.floor(Math.random() * 2 ** 31) ^ (wi * 7919) });
    optWorkers.push(w);
  }
  stopOptimizing = () => {
    stopOptimizing = null;
    stopped = true;
    for (const w of optWorkers ?? []) w.terminate();
    results.length = 0;
    for (const sn of snapshots) if (sn) results.push({ ...sn, note: "" });
    finalize();
  };
  $("opt-status").textContent = random ? "Drawing a random map…" : "Starting…";
  renderOptControls();
}

/** Map handlers for painting (registered once). */
function wireDrawMap() {
  map.on("contextmenu", (e) => {
    if (!drawing) return;
    e.preventDefault();
    if (tool === "pan" && byTouch()) return; // (Android sends this for a held finger, which opens the circles)
    noteSwitch();
    pickDistrictAt(e.point.x, e.point.y);
  });
  map.getCanvas().addEventListener("contextmenu", (ev) => { if (drawing) ev.preventDefault(); });
  map.on("mousedown", (e) => {
    if (drawing && e.originalEvent.button === 0 && e.originalEvent.shiftKey) {
      e.preventDefault();
      pickDistrictAt(e.point.x, e.point.y);
      return;
    }
    if (!drawing || optWorkers || tool !== "paint" || spaceDown || e.originalEvent.button !== 0 || !drawings.has(view)) return;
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
  // one finger paints as it moves (a tap comes as a mouse click); two fingers zoom
  let from: { x: number; y: number } | null = null;
  map.on("touchstart", (e) => {
    endStroke();
    from = drawing && !optWorkers && tool === "paint" && e.points.length === 1 && drawings.has(view) ? e.point : null;
  });
  map.on("touchmove", (e) => {
    if (!from) return;
    if (!painting) {
      painting = true;
      drawings.get(view)!.beginStroke();
      paintAt(from.x, from.y);
    }
    paintAt(e.point.x, e.point.y);
  });
  const lift = () => { from = null; endStroke(); };
  map.on("touchend", lift);
  map.on("touchcancel", lift);
}

// ------------------------------------------------------------------ static UI

function buildViewButtons() {
  const box = $("view-buttons");
  box.innerHTML = "";
  // results (precincts, counties) on the top row; the chambers side by side below
  const chambers = Object.entries(data.enacted).filter(([k]) => k !== CUSTOM)
    .map(([k, c]) => [k, c.label] as [View, string]);
  const unit = data.precincts.unit_label ?? "precinct";
  const views: [View, string][] = [["precincts", `${unit[0].toUpperCase()}${unit.slice(1)}s`], ["counties", "Counties"], ...chambers];
  for (const [key, label] of views) {
    const b = document.createElement("button");
    if (isRaw(key)) b.classList.add("half");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.dataset.view = key;
    b.textContent = label;
    b.setAttribute("aria-checked", String(key === hostView()));
    b.addEventListener("click", () => {
      if (!isRaw(key) && planMode[key] === "mine") planMode[key] = planDefault(key); // (a chamber's button: its own plans)
      setView(key);
    });
    box.appendChild(b);
  }
}

function buildLegend() {
  if (!document.getElementById("legend")) return; // (the color scale was removed from the panel, 2026-12-06)
  const ticks = [0.2, 0.35, 0.5, 0.65, 0.8];
  $("legend").innerHTML = `
    <div class="legend-bar" style="background:${legendGradientCss()}"></div>
    <div class="legend-ticks">${ticks
      .map((t) => `<span style="left:${((t - LEGEND_MIN) / (LEGEND_MAX - LEGEND_MIN)) * 100}%">${Math.round(t * 100)}%</span>`)
      .join("")}</div>
    <div class="legend-ends"><span>← more Republican</span><span>more Democratic →</span></div>
`;
}

function buildFooter() {
  $("footer").innerHTML = `
    <p><strong>Data</strong></p>
    <p>This map was created using data from the Redistricting Data Hub. Other sources are on the <a href="./sources.html" target="_blank" rel="noopener">Sources</a> page.</p>
    <p>Precinct boundaries: <a href="https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html" target="_blank" rel="noopener">The New York Times, 2024 Precinct-Level Election Results</a>.
      Provided under the <a href="https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE" target="_blank" rel="noopener">NYT Computational Use of Data Agreement (Non-Commercial)</a>;
      any reuse of this data must credit The New York Times and follow those terms.</p>
    <p><a href="./">Home</a> · <a href="./findings.html" target="_blank" rel="noopener">Findings</a> ·
      <a href="./detecting.html" target="_blank" rel="noopener">Detecting gerrymanders</a> · <a href="./methodology.html" target="_blank" rel="noopener">Methodology</a> · <a href="./sources.html" target="_blank" rel="noopener">Sources</a> · <a href="./terms.html" target="_blank" rel="noopener">Terms of use</a></p>
    <p>Basemap: <a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> © <a href="https://openmaptiles.org" target="_blank" rel="noopener">OpenMapTiles</a>, data © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>.</p>
    <p class="muted">Noncommercial use only; not for gerrymandering in an actual redistricting process (<a href="./terms.html" target="_blank" rel="noopener">terms of use</a>).</p>`;
}

main().catch((err) => {
  $("title").textContent = "Failed to load";
  $("subtitle").textContent = String(err);
  console.error(err);
});
