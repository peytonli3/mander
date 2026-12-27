"""List chambers with no enacted plan in a built state's enacted.json ("district": null), so the site offers their
random and optimized maps. Also for states built before (no rebuild):

    .venv/bin/python pipeline/build/add_planless.py AL TN ...      (writes data/trial/<STATE>/enacted.json)
"""
import sys
from pathlib import Path
sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[1].glob("[!_.]*/")]  # (every pipeline folder)
import json

from states import STATES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def add_planless(code, out, planless=None):
    planless = planless if planless is not None else \
        {k: v for k, v in STATES[code]["chambers"].items() if v.get("baf") is None}
    f = Path(out) / "enacted.json"
    if not planless or not f.exists():
        return
    en = json.loads(f.read_text())
    for ch, c in planless.items():
        en.setdefault(ch, {"label": c["label"], "seats": c["seats"], "plan": None, "enacted": None, "source": None,
                           "district": None})
    f.write_text(json.dumps(en))
    print(f"[{code}] chambers with no enacted plan listed: {', '.join(planless)}", flush=True)


if __name__ == "__main__":
    for code in sys.argv[1:]:
        add_planless(code, ROOT / "data/trial" / code)
