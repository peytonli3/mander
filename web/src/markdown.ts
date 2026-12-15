// Small markdown renderer for the site's text pages (web/content/*.md and docs/how-it-works.md).
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** Inline markdown: `code`, **bold**, *italic*, [text](url). */
function inline(s: string): string {
  const parts = s.split(/(`[^`]*`)/);
  return parts.map((p, i) => {
    if (i % 2) return `<code>${esc(p.slice(1, -1))}</code>`;
    return esc(p)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, text, url) =>
        `<a href="${url}"${url.startsWith("./") ? "" : ' target="_blank" rel="noopener"'}>${text}</a>`);
  }).join("");
}

/** The subset of markdown the pages use: headings, paragraphs, nested bullet and numbered lists, and a line
 *  "[[chart: name]]", which becomes an empty <figure data-chart="name"> (filled by charts.ts). */
export function render(src: string): string {
  const out: string[] = [];
  const stack: { indent: number; tag: string }[] = []; // open lists
  let para: string[] = [];
  let item: string[] | null = null; // text of the open list item
  const flushPara = () => { if (para.length) out.push(`<p>${inline(para.join(" "))}</p>`); para = []; };
  const flushItem = () => { if (item) out.push(inline(item.join(" "))); item = null; };
  const closeTo = (indent: number) => {
    while (stack.length && stack[stack.length - 1].indent >= indent) {
      flushItem(); out.push(`</li></${stack.pop()!.tag}>`);
    }
  };
  for (const raw of src.split("\n")) {
    const line = raw.replace(/\s+$/, "");
    const indent = line.length - line.trimStart().length;
    const h = /^(#{1,4}) (.*)$/.exec(line);
    const li = /^(\s*)([-*]|\d+\.) (.*)$/.exec(line);
    if (!line.trim()) { flushPara(); continue; }
    const chart = /^\[\[chart: ([a-z]+)\]\]$/.exec(line);
    if (chart) {
      flushPara(); closeTo(0);
      out.push(`<figure data-chart="${chart[1]}"></figure>`);
    } else if (h) {
      flushPara(); closeTo(0);
      const n = h[1].length, text = h[2];
      const id = text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
      out.push(`<h${n} id="${id}">${inline(text)}</h${n}>`);
    } else if (li) {
      flushPara();
      const tag = /\d/.test(li[2]) ? "ol" : "ul";
      const top = stack[stack.length - 1];
      if (top && top.indent > indent) closeTo(indent + 1);
      const cur = stack[stack.length - 1];
      if (cur && cur.indent === indent) { flushItem(); out.push("</li><li>"); }
      else { flushItem(); stack.push({ indent, tag }); out.push(`<${tag}><li>`); }
      item = [li[3]];
    } else if (item && stack.length && indent > stack[stack.length - 1].indent) {
      item.push(line.trim()); // continuation of a list item
    } else {
      closeTo(0); para.push(line.trim());
    }
  }
  flushPara(); closeTo(0);
  return out.join("\n");
}
