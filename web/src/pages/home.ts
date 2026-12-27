// The main page's drawings (user, 2026-12-25): one state's three maps at the top, the 1812 cartoon, picture cards for the other
// pages. The maps come from web/src/pages/home-maps.json (pipeline/site/site_home.py).
import { DEM, REP, shareColor } from "../shared/colors";
import data from "./home-maps.json";

type District = [number, string]; // Democratic share, outline
const maps = data.maps as unknown as Record<string, District[]>;
const won = (k: string) => maps[k].filter(([v]) => v > 0.5).length;
const CHOICES: [string, string][] = [["rep", "Republican gerrymander"], ["fair", "Proportional map"], ["dem", "Democratic gerrymander"]];
const [W, H] = data.size;
const districts = (d: District[]) => d.map(([v, p]) => `<path d="${p}" fill="${shareColor(v)}"/>`).join("");

function threeMaps(el: HTMLElement) {
  el.innerHTML = `<div class="pick" role="group" aria-label="Map shown">${CHOICES.map(([k, label]) =>
    `<button type="button" data-map="${k}">${label}</button>`).join("")}</div>
    <svg viewBox="-3 -3 ${W + 6} ${H + 6}" role="img">${CHOICES.map(([k]) => `<g data-map="${k}">${districts(maps[k])}</g>`).join("")}</svg>
    <div class="won" aria-live="polite"></div>
    <figcaption>North Carolina's ${data.seats} U.S. House districts. 2024 presidential vote: ${(data.share * 100).toFixed(0)}% Democratic, ${(100 - data.share * 100).toFixed(0)}% Republican.</figcaption>`;
  const show = (k: string) => {
    for (const x of el.querySelectorAll<HTMLElement>("[data-map]")) {
      if (x.tagName === "BUTTON") x.setAttribute("aria-pressed", String(x.dataset.map === k));
      else x.classList.toggle("on", x.dataset.map === k);
    }
    const d = won(k), label = CHOICES.find(([q]) => q === k)![1];
    el.querySelector("svg")!.setAttribute("aria-label", `${label} of North Carolina: ${d} Democratic and ${data.seats - d} Republican districts`);
    el.querySelector(".won")!.innerHTML = `<b style="color:${DEM}">${d}</b><span class="seats" aria-hidden="true">${Array.from({ length: data.seats }, (_, i) =>
      `<i style="background:${i < d ? DEM : REP}"></i>`).join("")}</span><b style="color:${REP}">${data.seats - d}</b>
      <small>Democratic</small><small></small><small>Republican</small>`;
  };
  for (const b of el.querySelectorAll<HTMLButtonElement>("button")) b.onclick = () => show(b.dataset.map!);
  show("fair");
}

function cartoon(el: HTMLElement) {
  el.innerHTML = `<img src="./home/gerry-mander-1812.webp" width="720" height="754" loading="lazy" alt="1812 cartoon of a Massachusetts state senate district drawn as a winged, clawed monster">
    <figcaption>The original "Gerry-mander", Boston Gazette, March 26, 1812.</figcaption>`;
}

// card pictures, 200 x 120
const svg = (inner: string) => `<svg viewBox="0 0 200 120" aria-hidden="true">${inner}</svg>`;
const mini = (k: string) => { const s = 184 / W; return `<g transform="translate(8 ${60 - (H * s) / 2}) scale(${s})" stroke="#fff" stroke-width="2">${districts(maps[k])}</g>`; };
function histogram(): string {
  const n = data.hist, lo = Math.min(data.enacted, n.findIndex((x) => x > 0)), hi = n.length - 1 - [...n].reverse().findIndex((x) => x > 0);
  const w = 160 / (hi - lo + 1), top = Math.max(...n), x = 20 + (data.enacted - lo + 0.5) * w;
  let s = "";
  for (let i = lo; i <= hi; i++) if (n[i]) { const h = Math.max(1.5, (82 * n[i]) / top); s += `<rect x="${20 + (i - lo) * w + 1.5}" y="${104 - h}" width="${w - 3}" height="${h}" rx="2" fill="#a9a9a9"/>`; }
  return `${s}<path d="M16 104H184" stroke="#777"/><path d="M${x} 14V104" stroke="#e76624" stroke-width="3" stroke-dasharray="5 4"/>`;
}
function grid(): string { // districts assembled from small units
  const rows = ["1112222", "1113322", "1433352", "4443555", "4446655"], S = 20, X = 30, Y = 10, fill = ["#dbe9fb", "#f7d9d5", "#e9e9e9", "#c5dcf8", "#f2c1bb", "#dcdcdc"];
  let s = "", l = "";
  rows.forEach((r, y) => [...r].forEach((c, x) => {
    s += `<rect x="${X + x * S}" y="${Y + y * S}" width="${S}" height="${S}" fill="${fill[+c - 1]}" stroke="#fff"/>`;
    if (rows[y - 1]?.[x] !== c) l += `M${X + x * S} ${Y + y * S}h${S}`;
    if (r[x - 1] !== c) l += `M${X + x * S} ${Y + y * S}v${S}`;
  }));
  return `${s}<path d="${l}M${X} ${Y + 5 * S}h${7 * S}v${-5 * S}" fill="none" stroke="#1f1f1f" stroke-width="2" stroke-linecap="square"/>`;
}
const patch = () => `<g stroke="#fff" stroke-width=".7">${(data.patch as unknown as District[]).map(([v, p]) => `<path d="${p}" fill="${shareColor(v)}"/>`).join("")}</g>`;
const PICTURES: Record<string, () => string> = { findings: () => mini("dem"), detecting: histogram, methodology: grid, sources: patch };

/** The list of links right after "[[chart: cards]]" as cards, each with its picture. */
function cards(el: HTMLElement) {
  const list = el.nextElementSibling;
  if (list?.tagName !== "UL") return el.remove();
  el.outerHTML = `<div class="cards">${[...list.children].map((li) => {
    const a = li.querySelector("a")!, key = /(\w+)\.html/.exec(a.getAttribute("href")!)![1];
    const text = li.textContent!.trim().slice(a.textContent!.length).replace(/^:\s*/, "");
    return `<a class="card" href="${a.getAttribute("href")}">${svg(PICTURES[key]())}<strong>${a.textContent}</strong><span>${text[0].toUpperCase()}${text.slice(1)}</span></a>`;
  }).join("")}</div>`;
  list.remove();
}

/** Everything above the first heading, with the header, on a pale band: text left, maps right. */
export function drawHome(doc: HTMLElement) {
  const band = document.createElement("div"), text = document.createElement("div"), inner = document.createElement("div");
  band.id = "band"; inner.className = "in"; text.className = "text";
  const first = doc.querySelector("h2");
  while (doc.firstChild && doc.firstChild !== first) text.append(doc.firstChild);
  const fig = text.querySelector<HTMLElement>('[data-chart="threemaps"]')!;
  inner.append(text, fig);
  band.append(document.getElementById("site")!, inner);
  doc.before(band);
  threeMaps(fig);
  for (const el of doc.querySelectorAll<HTMLElement>('[data-chart="cartoon"]')) cartoon(el);
  for (const el of doc.querySelectorAll<HTMLElement>('[data-chart="cards"]')) cards(el);
}
