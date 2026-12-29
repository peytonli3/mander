// Collapsible sections of the panel (user, 2026-12-29). A section's heading opens and closes it. Each page load starts from the defaults
// (`shut` in map.html): remembering them made sections look closed by default (user, 2026-12-29).

function setFold(el: HTMLElement, open: boolean) {
  el.classList.toggle("shut", !open);
  el.querySelector(":scope > .fold-h > .fold-b")?.setAttribute("aria-expanded", String(open));
}

/** Open the closed sections `el` is in. */
export function unfold(el: Element | null) {
  for (let f = el?.closest<HTMLElement>(".fold"); f; f = f.parentElement?.closest<HTMLElement>(".fold")) setFold(f, true);
}

export function wireFolds() {
  for (const el of document.querySelectorAll<HTMLElement>(".fold")) {
    setFold(el, !el.classList.contains("shut"));
    el.querySelector(":scope > .fold-h")!.addEventListener("click", (e) => {
      if ((e.target as Element).closest(".info")) return;
      const open = el.classList.contains("shut");
      setFold(el, open);
      if ((e as MouseEvent).detail) (document.activeElement as HTMLElement | null)?.blur(); // (Space pans while drawing)
    });
  }
}
