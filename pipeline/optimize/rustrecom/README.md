# RustReCom patch for mander

`pipeline/ensembles/ensemble.py --engine rust` works with stock RustReCom. `pipeline/optimize/optimize.py` needs
this patch, which adds:

- `src/objectives/mander.rs`: the `mander` objective (`goal`: seats with a durability margin,
  competitive, proportional, typical, compact; optional Polsby-Popper floor and county-split penalty/cap).
  Perimeters follow `pipeline/core/metrics.py` (outer boundary + shared lengths of edges that leave
  the district), so scores match the viewer's metrics.
- `--best-output-file` for `rustrecom short-bursts`: writes the best plan found as a JSON array
  of 0-based district labels.
- `--start-file` for `rustrecom short-bursts`: starts from a plan given as a JSON array of labels,
  so one graph file can be reused across many short runs.
- Faster `mander` scoring (reusable membership array, no per-move copies, cached move work).

Base: https://github.com/mggg/frcw.rs at commit `f551e02` (2026-08-02). RustReCom is MIT-licensed
(Parker J. Rule & MGGG Redistricting Lab).

```sh
git clone https://github.com/mggg/frcw.rs ~/.local/src/rustrecom
cd ~/.local/src/rustrecom
git checkout f551e02
git apply /path/to/mander/pipeline/optimize/rustrecom/mander.patch
RUSTFLAGS="-C target-cpu=native" cargo build --release --bin rustrecom
cp target/release/rustrecom ~/.local/bin/
```
