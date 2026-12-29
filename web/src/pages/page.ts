// The site's text pages: home, findings, detecting gerrymanders, methodology, sources. Each .html file names its page in
// <body data-page="...">. The text is in docs/pages/*.md
// (docs/records/methodology.md is the full record with history and is not served).
import contact from "../../../docs/pages/contact.md?raw";
import detecting from "../../../docs/pages/detecting.md?raw";
import findings from "../../../docs/pages/findings.md?raw";
import home from "../../../docs/pages/home.md?raw";
import sources from "../../../docs/pages/sources.md?raw";
import terms from "../../../docs/pages/terms.md?raw";
import methodology from "../../../docs/pages/methodology.md?raw";
import { EMAIL, LOGO, SITE } from "../shared/brand";
import { drawCharts } from "./charts";
import { drawHome } from "./home";
import { render } from "./markdown";
import { DATA_QS } from "../shared/data";
import "./doc.css";

const PAGES: Record<string, { text: string; link: string; label: string }> = {
  home: { text: home, link: "./", label: "Home" },
  maps: { text: "", link: "./map.html", label: "Maps" },
  findings: { text: findings, link: "./findings.html", label: "Findings" },
  detecting: { text: detecting, link: "./detecting.html", label: "Detecting gerrymanders" },
  methodology: { text: methodology, link: "./methodology.html", label: "Methodology" },
  sources: { text: sources, link: "./sources.html", label: "Sources" },
  terms: { text: terms, link: "./terms.html", label: "Terms" },
  contact: { text: contact.replace("[[email]]", EMAIL ? `[${EMAIL}](mailto:${EMAIL})` : "(address to come)"), link: "./contact.html", label: "Contact" },
};

const page = document.body.dataset.page!;
const keep = (l: string) => (DATA_QS ? `${l}${l.includes("?") ? "&" : "?"}${DATA_QS.slice(0, -1)}` : l); // (trial pages stay trial)
const nav = Object.entries(PAGES).filter(([k]) => !["home", "terms", "contact"].includes(k)).map(([k, p]) =>
  `<a href="${keep(p.link)}"${k === page ? ' aria-current="page"' : ""}>${p.label}</a>`).join("");
document.body.insertAdjacentHTML("afterbegin",
  `<header id="site"><a class="name" href="${keep("./")}">${LOGO}${SITE}</a><nav aria-label="Pages">${nav}</nav></header>`);
const doc = document.getElementById("doc")!;
doc.innerHTML = render(PAGES[page].text);
// a paragraph holding only a link to the maps is shown as a button
for (const a of doc.querySelectorAll<HTMLAnchorElement>('p > a[href^="./map.html"]:only-child')) {
  if (a.parentElement!.textContent === a.textContent) a.className = "button";
}
if (DATA_QS) for (const a of doc.querySelectorAll<HTMLAnchorElement>('a[href^="./"]')) {
  const [l, h] = a.getAttribute("href")!.split("#");
  a.setAttribute("href", keep(l) + (h ? `#${h}` : ""));
}
// (a full address: a relative one would be looked up next to the built style sheet)
const art = (name: string) => `--art: url("${new URL(`./art/${name}.svg`, document.baseURI).href}")`;
if (page === "home") drawHome(doc);
else { // the header and the page's title on a navy banner with a line drawing
  const hero = document.createElement("div");
  hero.id = "hero";
  hero.append(document.getElementById("site")!, doc.querySelector("h1")!);
  doc.before(hero);
}
document.querySelector("#hero, #band")!.setAttribute("style", art(["findings", "detecting", "methodology", "sources"].includes(page) ? page : "home"));
// pointing at a link to the maps starts loading that page's code (user, 2026-12-27)
let mapsAhead = false;
for (const kind of ["pointerover", "touchstart", "focusin"]) document.addEventListener(kind, (e) => {
  if (mapsAhead || import.meta.env.DEV || !(e.target as Element).closest?.('a[href*="map.html"]')) return;
  mapsAhead = true;
  void fetch("./map.html").then((r) => r.text()).then((t) => {
    for (const f of new Set(t.match(/\.\/assets\/[\w.-]+\.(?:m?js|css)/g) ?? [])) {
      const l = document.createElement("link");
      l.rel = "prefetch";
      l.href = f;
      document.head.appendChild(l);
    }
  }).catch(() => {});
}, { passive: true });
doc.insertAdjacentHTML("afterend", `<footer id="site-foot" style='${art("sources")}'><div><a class="name" href="${keep("./")}">${SITE}</a>${nav}<a href="./terms.html">Terms of use</a>${EMAIL ? `<a href="./contact.html">Contact</a>` : ""}</div></footer>`);
void drawCharts(doc);
if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
