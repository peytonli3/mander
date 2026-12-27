# Pipeline

Everything that runs offline. Run scripts from the repository root, e.g. `.venv/bin/python pipeline/build/build_state.py NC`.
Each script's opening comment says what it does and how to call it. Heavy jobs share one memory cap (`core/limits.py`;
`limited.sh <command>` puts any other command under it).

| folder | holds |
|---|---|
| `core/` | what everything else uses: state settings (`states.py`), folders (`paths.py`), plan metrics (`metrics.py`), the memory cap |
| `sources/` | downloads and input data: Redistricting Data Hub, other elections, Census groups and ages, plan files; `prep/` has one-time preparation for single states |
| `build/` | from source files to a state's map: precincts, links, borders, tiles, exports, the national map, and the checks |
| `ensembles/` | the random maps |
| `optimize/` | the searched maps: `optimize.py` (search and selection), `scheduler.py` (long runs), `refine.py`, `climb.py` and other polishing, rescue and carry-over tools; `native/` has their C code, `rustrecom/` our patch to the search engine |
| `site/` | numbers and drawings for the home, Findings and Sources pages |
| `archive/` | finished one-time jobs and experiments; nothing else uses them ([list](archive/README.md)) |

Scripts import each other by plain name (`import metrics`): the `sys.path` line at the top of each one adds every folder here, so
file names must be unique across folders.

The tools that change a built state in place (`finish_state.py`, `check_state.py`, `fix_overlaps.py`, `drop_units.py`) expect its
served and working files in one folder, as in a trial build (`data/trial/<STATE>`).
