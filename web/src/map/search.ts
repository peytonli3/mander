// The map's search box (user, 2026-12-29): cities and ZIP codes from a list built into the site (pipeline/site/places.py), street
// addresses from the Census Bureau's geocoder, asked when what is typed starts like an address. The visitor always picks from the list:
// a street without its city fits many places.
import { dataUrl, tryJSON } from "../shared/data";

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** What was found: a place's spot with its unit and all its units, or an address's spot. */
export interface Found { abbr: string; label: string; name: string; lon: number; lat: number; zoom: number; unit: number | null; units: number[] | null }
type Row = [string, number, number, number, number, number[]];
interface Item { label: string; name: string; abbr: string; go: () => Promise<Found | null> }

const SHOWN = 5, ADDRESS_ZOOM = 12.5;
const plain = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[.']/g, "").replace(/[^a-z0-9]+/g, " ").trimStart()
  .replace(/^saint /, "st ").replace(/^ft /, "fort ").replace(/^mt /, "mount ");

let names: Record<string, string> = {}; // (states by abbreviation)
let list: { places: { name: string; abbr: string; row: number; key: string; short: string }[]; zips: { zip: string; abbr: string; row: number }[] } | null = null;
let loading: Promise<void> | undefined;
function load(): Promise<void> {
  return (loading ??= tryJSON<{ p: string[]; z: Record<string, string[]> }>(dataUrl("US", "places.json")).then((x) => {
    if (!x) throw new Error("places.json: not found");
    list = {
      places: x.p.map((line) => { const [name, abbr, row] = line.split("|"), k = plain(name); return { name, abbr, row: Number(row), key: `${k} ${plain(names[abbr] ?? "")}`, short: `${k} ${abbr.toLowerCase()}` }; }),
      zips: Object.entries(x.z).flatMap(([abbr, zs]) => zs.map((zip, row) => ({ zip, abbr, row }))).sort((a, b) => (a.zip < b.zip ? -1 : 1)),
    };
  }).catch((err) => { loading = undefined; throw err; }));
}

const files = new Map<string, Promise<{ p: Row[]; z: Row[] } | null>>();
async function placeAt(abbr: string, kind: "p" | "z", row: number, label: string): Promise<Found | null> {
  if (!files.has(abbr)) files.set(abbr, tryJSON<{ p: Row[]; z: Row[] }>(dataUrl(abbr, "places.json")).catch(() => { files.delete(abbr); return null; }));
  const r = (await files.get(abbr)!)?.[kind][row];
  if (!r) return null;
  let u = 0;
  return { abbr, label, name: r[0], lon: r[1], lat: r[2], zoom: r[3], unit: r[4], units: r[5].map((d) => (u += d)) };
}

/** Cities or ZIP codes that begin with what was typed; the open state's first (first: its abbreviation). */
function match(text: string, first: string | null = null): Item[] {
  const q = plain(text);
  if (!list || !q.trim()) return [];
  const label = (name: string, abbr: string) => `${name}, ${names[abbr]}`;
  if (/^\d+$/.test(q)) {
    return list.zips.filter((z) => z.zip.startsWith(q)).slice(0, SHOWN).map((z) => ({ name: z.zip, abbr: z.abbr, label: label(z.zip, z.abbr), go: () => placeAt(z.abbr, "z", z.row, label(z.zip, z.abbr)) }));
  }
  const t = q.trim(), hits = list.places.filter((p) => p.key.startsWith(q) || p.short.startsWith(q)); // (most residents first)
  const exact = (p: (typeof hits)[number]) => p.short === t || p.key === t || p.short.slice(0, -3) === t;
  const rank = (p: (typeof hits)[number]) => (p.abbr === first ? 0 : 2) + (exact(p) ? 0 : 1);
  return hits.sort((a, b) => rank(a) - rank(b)).slice(0, SHOWN)
    .map((p) => ({ name: p.name, abbr: p.abbr, label: label(p.name, p.abbr), go: () => placeAt(p.abbr, "p", p.row, label(p.name, p.abbr)) }));
}

interface Match { matchedAddress: string; coordinates: { x: number; y: number }; addressComponents: { state: string; city: string; zip: string } }
/** The Census geocoder answers web pages only as a script. It runs in a frame that can't reach this page, which gets the answer
 *  back as a message. null: no answer. */
function lookUp(address: string): Promise<Match[] | null> {
  return new Promise((done) => {
    const url = `https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?benchmark=Public_AR_Current&format=jsonp&callback=answer&address=${encodeURIComponent(address).replace(/'/g, "%27")}`;
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts");
    frame.hidden = true;
    frame.srcdoc = `<meta name="referrer" content="no-referrer"><script>const send = (x) => parent.postMessage(x, "*"); const answer = (x) => send({ matches: x?.result?.addressMatches ?? null });</` +
      `script><script src="${url.replace(/&/g, "&amp;")}" onerror="send({ matches: null })"></` + `script>`;
    const end = (m: Match[] | null) => { clearTimeout(timer); removeEventListener("message", hear); frame.remove(); done(m); };
    const hear = (e: MessageEvent) => { if (e.source === frame.contentWindow) end(Array.isArray(e.data?.matches) ? e.data.matches : null); };
    const timer = setTimeout(() => end(null), 15000);
    addEventListener("message", hear);
    document.body.append(frame);
  });
}

const asked = new Map<string, Promise<Match[] | null>>();
function ask(address: string): Promise<Match[] | null> {
  if (!asked.has(address)) asked.set(address, lookUp(address).then((m) => { if (!m) asked.delete(address); return m; }));
  return asked.get(address)!;
}

const STREET = /\b(st|street|ave?|avenue|rd|road|dr|drive|ln|lane|blvd|boulevard|ct|court|pl|place|way|ter|terrace|cir|circle|hwy|highway|pkwy|parkway|broadway|sq|square|trl|trail|pike|row|loop|aly|alley|plz|plaza|run|path|xing|expy|tpke|turnpike)\b\.?(\s+(n|s|e|w|ne|nw|se|sw|north|south|east|west)\b\.?)?/gi;
/** Number and street, then what was typed after them; sure: they end in a comma or a word like "St". */
function split(text: string): { street: string; rest: string; sure: boolean } | null {
  if (!/^\d+[a-z]?(-\d+)?\s+\S*[a-z0-9]{2}/i.test(text)) return null;
  const c = text.indexOf(",");
  if (c > 0) return { street: text.slice(0, c).trim(), rest: text.slice(c + 1).replace(/,/g, " ").replace(/\s+/g, " ").trim(), sure: true };
  STREET.lastIndex = text.indexOf(" ") + 2; // ("12 St Paul Ave": not the first word)
  const m = STREET.exec(text);
  return m ? { street: text.slice(0, m.index + m[0].length), rest: text.slice(m.index + m[0].length).trim(), sure: true } : { street: text, rest: "", sure: false };
}

/** The open state and the middle of the map. */
export interface Here { abbr: string | null; lon: number; lat: number }
const cased = (a: string) => a.split(", ").map((part, i, all) => (i >= all.length - 2 ? part : part.replace(/[A-Z0-9']+/g, (w) => (/^(N|S)(E|W)$/.test(w) && !i ? w : /^\d/.test(w) ? w.toLowerCase() : w[0] + w.slice(1).toLowerCase()))))
  .join(", ").replace(/, (\d{5})$/, " $1");

/** Addresses that fit what was typed, the closest to the map's middle first where the town is missing. null: no answer. */
async function addresses(text: string, here: Here): Promise<Found[] | "where" | null> {
  const p = split(text), rest = p ? plain(p.rest).trim() : "";
  let q = [text], near = false;
  if (p && (rest || p.sure || here.abbr)) {
    const state = Object.keys(names).find((a) => a.toLowerCase() === rest || (plain(names[a]).trim() === rest && !list?.places.some((x) => x.short.slice(0, -3) === rest)));
    const inState = rest && /\d{5}$/.test(rest) && !/^\d+$/.test(rest); // (a city or state and its ZIP code: whole as it is)
    if (state || !rest) {
      if (!state && !here.abbr) return "where";
      q = [`${p.street}, ${state ?? here.abbr}`];
      near = true;
    } else if (!inState) {
      const found = match(p.rest, here.abbr);
      if (found.length) q = found.map((f) => (/^\d{5}$/.test(f.name) ? `${p.street}, ${f.name}` : `${p.street}, ${f.name.replace(/ \(.*\)$| (charter )?(township|town)$/, "")}, ${f.abbr}`));
    }
  }
  const got = await Promise.all([...new Set(q)].map(ask));
  if (got.every((x) => !x)) return null;
  const seen = new Set<string>(), out: Found[] = [];
  for (const a of got.flatMap((x) => x ?? [])) {
    const c = a.addressComponents, x = a.coordinates?.x, y = a.coordinates?.y;
    if (!names[c?.state] || !Number.isFinite(x) || !Number.isFinite(y) || seen.has(a.matchedAddress)) continue;
    seen.add(a.matchedAddress);
    const label = cased(String(a.matchedAddress));
    out.push({ abbr: c.state, label, name: label, lon: x, lat: y, zoom: ADDRESS_ZOOM, unit: null, units: null });
  }
  const far = (f: Found) => ((f.lon - here.lon) * Math.cos((here.lat * Math.PI) / 180)) ** 2 + (f.lat - here.lat) ** 2;
  // (a whole state's: the closest with the state open, else the largest towns first)
  const size = new Map((list?.places ?? []).map((x, i) => [x.short, i])), town = (f: Found) => size.get(`${plain(f.name.split(", ")[1] ?? "")} ${f.abbr.toLowerCase()}`) ?? Infinity;
  const order = !near ? null : here.abbr && out[0]?.abbr === here.abbr ? (a: Found, b: Found) => far(a) - far(b) : (a: Found, b: Found) => (town(a) < town(b) ? -1 : town(a) > town(b) ? 1 : 0);
  return (order ? out.sort(order) : out).slice(0, SHOWN);
}

export interface SearchBox { note(text: string): void; clear(): void }
/** Puts the box on the map. pick: a result was chosen; cleared: the × was pressed. */
export function addSearch(host: HTMLElement, states: Record<string, string>, here: () => Here, pick: (f: Found) => void, cleared: () => void): SearchBox {
  names = states;
  host.insertAdjacentHTML("beforeend", `<div id="search">
    <button type="button" id="search-open" aria-label="Search for a place">${ICON}</button>
    <div id="search-box"><span class="search-icon" aria-hidden="true">${ICON}</span>
      <input id="search-text" type="text" placeholder="Address, city or ZIP code" aria-label="Address, city or ZIP code" autocomplete="off" spellcheck="false"
        role="combobox" aria-expanded="false" aria-controls="search-list" aria-autocomplete="list" maxlength="100">
      <button type="button" id="search-clear" aria-label="Clear the search" hidden>×</button></div>
    <ul id="search-list" role="listbox" aria-label="Places" hidden></ul>
    <div id="search-note" role="status" hidden></div></div>`);
  const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
  const box = $("search"), input = $<HTMLInputElement>("search-text"), ul = $("search-list"), noteEl = $("search-note"), x = $("search-clear");
  let items: Item[] = [], at = 0, turn = 0;
  const note = (text: string) => { noteEl.textContent = text; noteEl.hidden = !text; };
  const close = () => { ul.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); };
  /** line: a row that can't be picked. */
  const show = (list: Item[], line = "") => {
    items = list;
    ul.innerHTML = items.map((it, i) => `<li role="option" id="search-${i}" data-i="${i}">${esc(it.label)}</li>`).join("") + (line ? `<li class="search-by" role="presentation">${esc(line)}</li>` : "");
    ul.hidden = !items.length && !line;
    input.setAttribute("aria-expanded", String(!ul.hidden));
    mark(0);
  };
  const mark = (i: number) => {
    at = i;
    ul.querySelectorAll("[role=option]").forEach((li, k) => li.setAttribute("aria-selected", String(k === i)));
    if (items.length) input.setAttribute("aria-activedescendant", `search-${i}`);
  };
  let timer = 0;
  const suggest = () => {
    const text = input.value.trim(), p = split(text);
    x.hidden = !input.value;
    clearTimeout(timer);
    if (p) { // (once typing pauses)
      const mine = turn;
      if (p.sure) show([], "Searching…"); else show([]);
      timer = window.setTimeout(() => { if (mine === turn) void findAddress(text, p.sure); }, 500);
      return;
    }
    const found = match(input.value, here().abbr);
    show(found);
    if (!found.length && /^\d{5}$/.test(text) && list) note("ZIP code not found. Try a city or an address.");
  };
  const findAddress = async (text: string, tell: boolean) => {
    const mine = turn;
    const found = await addresses(text, here());
    if (mine !== turn || document.activeElement !== input) return;
    if (Array.isArray(found) && found.length) { show(found.map((f) => ({ name: f.name, abbr: f.abbr, label: f.label, go: async () => f })), "Address search by the Census Bureau"); return; }
    show([], !tell ? "" : found === "where" ? "Add a city, state or ZIP code" : found ? "No address found. Check the city or ZIP code" : "Address search is down. Try a city or ZIP code");
  };
  const choose = async (i: number) => {
    const it = items[i];
    if (!it) return;
    const mine = ++turn;
    clearTimeout(timer);
    close();
    note("");
    const f = await it.go();
    if (mine !== turn) return;
    if (f) { input.value = f.label; x.hidden = false; input.blur(); pick(f); }
    else if (it.abbr) note("This place couldn't be loaded. Try again.");
  };
  const ready = () => load().then(() => { if (document.activeElement === input && input.value) suggest(); }).catch((err) => console.error(err));
  input.addEventListener("focus", () => { void ready(); input.select(); });
  input.addEventListener("input", () => { turn++; note(""); suggest(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.stopPropagation(); if (ul.hidden) shrink(); close(); return; }
    if (e.key === "Enter") { e.preventDefault(); if (items.length && !ul.hidden) void choose(at); else if (input.value.trim().length >= 3 && !/^\d+$/.test(input.value.trim())) { clearTimeout(timer); show([], "Searching…"); void findAddress(input.value.trim(), true); } return; }
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && items.length && !ul.hidden) { e.preventDefault(); mark((at + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length); }
  });
  ul.addEventListener("mousedown", (e) => e.preventDefault()); // (the box keeps the focus until the click)
  ul.addEventListener("mousemove", (e) => { const li = (e.target as HTMLElement).closest<HTMLElement>("[data-i]"); if (li) mark(Number(li.dataset.i)); });
  ul.addEventListener("click", (e) => { const li = (e.target as HTMLElement).closest<HTMLElement>("[data-i]"); if (li) void choose(Number(li.dataset.i)); });
  input.addEventListener("blur", () => { close(); if (!input.value) shrink(); });
  const clear = () => { turn++; clearTimeout(timer); input.value = ""; x.hidden = true; note(""); close(); shrink(); };
  x.addEventListener("click", () => { clear(); cleared(); });
  // small screens: a button until it is pressed
  const shrink = () => box.classList.remove("open");
  $("search-open").addEventListener("click", () => { box.classList.add("open"); input.focus(); });
  return { note, clear };
}

const ICON = `<svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="6.8" cy="6.8" r="4.6"/><path d="M10.4 10.4 14 14"/></svg>`;
