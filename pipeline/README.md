# Pipeline

Everything that runs offline. Run scripts from the repository root, e.g. `.venv/bin/python pipeline/build/build_state.py NC`.
Each script's opening comment says what it does and how to call it. Heavy jobs share one memory cap (`core/limits.py`;
`limited.sh <command>` puts any other command under it).

| folder | holds |
|---|---|
| `core/` | what everything else uses: state settings (`states.py`), folders (`paths.py`), reading and saving maps (`maps.py`), map metrics (`metrics.py`), the memory cap |
| `sources/` | downloads and input data: Redistricting Data Hub, other elections, Census groups and ages, plan files; `prep/` has one-time preparation for single states |
| `build/` | from source files to a state's map: precincts, links, borders, tiles, exports, the national map, and the checks |
| `ensembles/` | the random maps |
| `optimize/` | the searched maps: `optimize.py` (search and selection), `scheduler.py` (long runs), `refine.py` and `climb.py` (polishing), `seats.py` (more seats), `rebuild.py` (keeping maps when precincts or limits change); `native/` has their C code, `rustrecom/` our patch to the search engine |
| `site/` | numbers and drawings for the home, Findings and Sources pages |

It is a Python package, installed in place by the setup in the main [README](../README.md) (`uv pip install -p .venv -e .`), so files import
each other by full name (`from pipeline.core import metrics`). Reading and saving maps goes through `core/maps.py`.

Files that hold several related jobs take the job as their first word, e.g. `pipeline/optimize/rebuild.py nudge`; run one without it for the list:
`optimize/seats.py`, `optimize/rebuild.py`, `site/pages.py`, `build/borders.py`, `build/unit_files.py` and `sources/block_files.py`.

Finished one-time scripts are not kept here. Those removed on 2026-12-31 (the old `archive/` folder and four repair scripts) are in the Git history.

The tools that change a built state in place (`finish_state.py`, `check_state.py`, `fix_overlaps.py`, `drop_units.py`) expect its
served and working files in one folder, as in a trial build (`data/trial/<STATE>`).
