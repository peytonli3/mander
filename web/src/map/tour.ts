// The tour for first-time visitors (user, 2026-12-27): eight cards, each pointing at one part of the page, the rest dimmed.
// The parts pointed at stay usable, the dimmed ones take no clicks (user, 2026-12-27). The tour follows what the visitor does.

import { unfold } from "./folds";

export type Where = "us" | "loading" | "state" | "edit";
export interface TourPage {
  where(): Where;
  /** On the enacted districts of a chamber that can be edited. */
  showDistricts(): void;
  openExample(): void;
  national(): void;
  edit(): void;
  exitEdit(): Promise<void>;
  /** The selected district pulses. */
  pulse(on: boolean): void;
  /** A clicked district's circles are open (Esc closes those first). */
  circles(): boolean;
  /** The box over the map, folded on a phone, open or as it was. */
  openBox(on: boolean): void;
}

const SEEN = "mander:tour-seen";
const PHONE = "(max-width: 760px)", TOUCH = `${PHONE}, (pointer: coarse)`;
const STEPS: { at: string[]; text: string; touch?: string }[] = [
  { at: ["#map"], text: "Click a state to see its maps.", touch: "Tap a state to see its votes. Tap Open, or hold the state, to see its maps." },
  { at: ["#map"], text: "The map shows the current districts. Click one to see how its counties voted.",
    touch: "The map shows the current districts. Tap one to see its votes. Hold it to see how its counties voted." },
  { at: ["#float-box"], text: "Pick another election, or move the slider to see how a swing would change the results." },
  { at: ["#plan-buttons, #plan-buttons-opt"], text: "You can also see random maps and gerrymanders here." },
  { at: ["#edit-map", "#mode-tabs"], text: "Click Edit this map to change it. To start from a blank map or another one, click Draw." },
  { at: ["#map", "#tools-box"],
    text: "Drag on the map to add precincts to the selected district. Right-click another district to switch to it, and press P to switch to pan mode.",
    touch: "Drag on the map to add precincts to the selected district. Tap another district in the table to switch to it, and tap Pan to move the map." },
  { at: ["#polish-box"], text: "This tool balances populations and cleans up district shapes." },
  { at: ["#edit-actions"], text: "Save keeps the map in this browser. Share copies a link to it or exports it to other mapping apps." },
];

const DISTRICTS = 1, BOX = 2, PLANS = 3, EDIT = 4, DRAW = 5; // places in STEPS

let running = false;

/** True once per browser (never where the browser keeps nothing: it would come back on every visit). */
export function firstVisit(): boolean {
  try {
    if (localStorage.getItem(SEEN)) return false;
    localStorage.setItem(SEEN, "1");
    return localStorage.getItem(SEEN) === "1";
  } catch { return false; }
}

interface Box { l: number; t: number; r: number; b: number }
/** The box around the visible elements of a selector, cut to the panel when they are in it. */
function boxOf(sel: string): Box | null {
  const els = [...document.querySelectorAll<HTMLElement>(sel)].filter((e) => e.getClientRects().length);
  if (!els.length) return null;
  const rs = els.map((e) => e.getBoundingClientRect());
  const b = { l: Math.min(...rs.map((r) => r.left)), t: Math.min(...rs.map((r) => r.top)), r: Math.max(...rs.map((r) => r.right)), b: Math.max(...rs.map((r) => r.bottom)) };
  const panel = els[0].closest("#panel")?.getBoundingClientRect();
  if (!panel) return b;
  const pad = 6, head = document.querySelector("#edit-head")!;
  const top = head.contains(els[0]) ? panel.top : Math.max(panel.top, head.getBoundingClientRect().bottom); // (it stays in place over the rest)
  return { l: Math.max(panel.left, b.l - pad), t: Math.max(top, b.t - pad), r: Math.min(panel.right, b.r + pad), b: Math.min(panel.bottom, b.b + pad) };
}

export function startTour(page: TourPage) {
  if (running) return;
  running = true;
  const w0 = page.where();
  let step = w0 === "edit" ? DRAW : w0 === "state" ? DISTRICTS : 0, shown = -1, going = false, layout = "";
  const shade = document.createElement("div"), card = document.createElement("div");
  shade.id = "tour-shade";
  card.id = "tour-card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-label", "Tutorial");
  card.innerHTML = `<p aria-live="polite"></p><div class="tour-row"><span class="tour-n"></span><button type="button" data-t="skip">Skip</button>
    <button type="button" data-t="back">Back</button><button type="button" data-t="next" class="primary"></button></div>`;
  document.body.append(shade, card);
  const q = (s: string) => card.querySelector<HTMLElement>(s)!;

  const end = () => {
    running = false;
    page.pulse(false);
    page.openBox(false);
    shade.remove();
    card.remove();
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("click", onPlan);
  };
  const popup = () => !!document.querySelector("#notice:not([hidden]), #eval-dialog:not([hidden])");
  const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !popup() && !page.circles()) end(); };
  document.addEventListener("keydown", onKey, true);
  // choosing one of the plans goes on to the next step (user, 2026-12-27)
  let own = false; // (the tour's own click on Enacted)
  const onPlan = (e: Event) => { if (step === PLANS && !own && (e.target as Element).closest("#plan-buttons button, #plan-buttons-opt button")) step = EDIT; };
  document.addEventListener("click", onPlan);

  card.addEventListener("click", (e) => {
    const b = (e.target as Element).closest<HTMLElement>("[data-t]");
    if (!b || going) return;
    b.blur(); // (Space pans while editing)
    if (b.dataset.t === "skip") end();
    else if (b.dataset.t === "next") {
      if (step === 0) page.openExample();
      else if (step === EDIT) page.edit();
      else if (step === STEPS.length - 1) end();
      else step++;
    } else if (step === DISTRICTS) page.national();
    else if (step === DRAW) { going = true; void page.exitEdit().finally(() => { if (page.where() === "state") step = EDIT; going = false; }); }
    else step--;
  });

  /** Bring the step's part of the panel into view, below the heading that stays in place. */
  const scrollTo = () => {
    for (const sel of STEPS[step].at) for (const e of sel === "#map" ? [] : document.querySelectorAll(sel)) unfold(e);
    const el = document.querySelector<HTMLElement>(STEPS[step].at.at(-1)!), panel = el?.closest<HTMLElement>("#panel");
    if (!el || !panel || el.closest("#edit-head")) return;
    const head = document.querySelector<HTMLElement>(step >= DRAW ? "#edit-head" : "#brand")!.offsetHeight + 12;
    const top = el.getBoundingClientRect().top - panel.getBoundingClientRect().top;
    if (top < head || top > panel.clientHeight * 0.5) panel.scrollTop += top - head;
  };

  const place = () => {
    // (on a touch screen, the painting step names the table of districts: all the tools stay usable)
    const at = step === DRAW && matchMedia(TOUCH).matches ? ["#map", "#draw-section > :not(#edit-head)"] : STEPS[step].at;
    const holes = at.map(boxOf).filter((b): b is Box => !!b && b.r > b.l && b.b > b.t);
    const W = innerWidth, H = innerHeight, phone = matchMedia(PHONE).matches, key = JSON.stringify([holes, W, H, step]);
    if (key === layout || !holes.length) return;
    layout = key;
    shade.style.clipPath = `path(evenodd, "M0 0H${W}V${H}H0Z${holes.map((b) => `M${b.l} ${b.t}H${b.r}V${b.b}H${b.l}Z`).join("")}")`;
    const onMap = STEPS[step].at[0] === "#map", m = document.querySelector("#map")!.getBoundingClientRect(), cw = card.offsetWidth, ch = card.offsetHeight;
    // the map's own steps on a phone: over the panel; the panel's: at the map's lower edge
    if (phone) { card.style.left = `${(W - cw) / 2}px`; card.style.top = `${(onMap ? H : m.bottom) - ch - 8}px`; return; }
    const b = holes.at(-1)!;
    if (step === BOX) { card.style.left = `${b.r - cw}px`; card.style.top = `${b.b + 12}px`; return; }
    card.style.left = `${step === 0 ? m.left + (m.width - cw) / 2 : m.left + 14}px`;
    card.style.top = `${onMap ? m.bottom - ch - 60 : Math.max(10, Math.min(H - ch - 10, b.t))}px`;
  };

  const tick = () => {
    if (!running) return;
    const at = page.where();
    if (at === "us") step = 0;
    else if (at === "edit") { if (step < DRAW) step = DRAW; }
    else if (at === "state") {
      if (step >= DRAW) { if (!going) return end(); } // (Exit pressed: the tour is over)
      else if (step === 0) step = DISTRICTS;
    }
    if (at === "loading") shown = -1; // (a neighboring state clicked)
    const hide = at === "loading" || popup();
    shade.hidden = card.hidden = hide;
    if (!hide) {
      if (step !== shown) {
        const from = shown;
        shown = step;
        page.openBox(step === BOX);
        if ((step >= DISTRICTS && step <= PLANS) || (step === EDIT && from < 0)) { own = true; page.showDistricts(); own = false; }
        page.pulse(step === DRAW);
        const s = STEPS[step];
        q("p").textContent = s.touch && matchMedia(TOUCH).matches ? s.touch : s.text;
        q(".tour-n").textContent = `${step + 1} of ${STEPS.length}`;
        q("[data-t=back]").hidden = step === 0;
        q("[data-t=skip]").hidden = step === STEPS.length - 1;
        q("[data-t=next]").textContent = step === STEPS.length - 1 ? "Done" : "Next";
        scrollTo();
        layout = "";
      }
      place();
    }
    requestAnimationFrame(tick);
  };
  tick();
}
