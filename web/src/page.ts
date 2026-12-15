// The site's text pages: home, findings, detecting gerrymanders, methodology, sources. Each .html file names its page in
// <body data-page="...">. The text is in web/content/*.md; the methodology page shows docs/how-it-works.md
// (docs/methodology.md is the full record with history and is not served).
import detecting from "../content/detecting.md?raw";
import findings from "../content/findings.md?raw";
import home from "../content/home.md?raw";
import sources from "../content/sources.md?raw";
import methodology from "../../docs/how-it-works.md?raw";
import { drawCharts } from "./charts";
import { render } from "./markdown";
import "./doc.css";

const SITE = "Redistricting simulator";
const PAGES: Record<string, { text: string; link: string; label: string }> = {
  home: { text: home, link: "./", label: "Home" },
  maps: { text: "", link: "./map.html", label: "Maps" },
  findings: { text: findings, link: "./findings.html", label: "Findings" },
  detecting: { text: detecting, link: "./detecting.html", label: "Detecting gerrymanders" },
  methodology: { text: methodology, link: "./methodology.html", label: "Methodology" },
  sources: { text: sources, link: "./sources.html", label: "Sources" },
};

const page = document.body.dataset.page!;
const nav = Object.entries(PAGES).filter(([k]) => k !== "home").map(([k, p]) =>
  `<a href="${p.link}"${k === page ? ' aria-current="page"' : ""}>${p.label}</a>`).join("");
document.body.insertAdjacentHTML("afterbegin",
  `<header id="site"><a class="name" href="./">${SITE}</a><nav aria-label="Pages">${nav}</nav></header>`);
const doc = document.getElementById("doc")!;
doc.innerHTML = render(PAGES[page].text);
// a paragraph holding only a link to the maps is shown as a button
for (const a of doc.querySelectorAll<HTMLAnchorElement>('p > a[href="./map.html"]:only-child')) {
  if (a.parentElement!.textContent === a.textContent) a.className = "button";
}
void drawCharts(doc);
if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
