# mander

Personal, non-commercial redistricting simulator. Fully static site: all data is built offline per
state, and the browser does the rest (metrics, swing, drawing, optimizing drawn maps).

**States built:** every state and DC, in `web/public/data/` (since 2026-12-25, when the trial build became the site's data):
U.S. House maps for all 44 states with more than one district and 89 state legislative chambers. A new trial build goes in
`data/trial/` and opens with `?trial=data`. `?trial` alone turns on the trial features (custom and national maps, multi-member
districts) on the site's own data.

**Pages:** the home page (`web/index.html`), the maps (`web/map.html`), findings, detecting gerrymanders, methodology, and sources.
The text is in [docs/pages/](docs/pages/), one file per page. A line `[[chart: name]]` places a chart from `web/src/pages/charts.ts`, whose numbers
come from `pipeline/site/pages.py findings`. [docs/records/methodology.md](docs/records/methodology.md) is the full record with history.

## Layout

| folder | holds |
|---|---|
| [docs/](docs/README.md) | all text: `pages/` (what visitors read) and `records/` (full history, data sources) |
| [pipeline/](pipeline/README.md) | everything that runs offline: sources, state builds, random maps, optimizer |
| `web/src/` | the site's code: `map/` (the map page), `pages/` (text pages), `optimizer/` (the in-browser one), `shared/` |
| `web/scripts/` | build helpers |
| `data/` | not in git: `raw/` downloads, `build/` working files, `archive/` every map found, `submissions/`, `backup/` |
| `web/public/data/` | not in git: the files the site serves |

## What the site does

- **National map:** 2024 presidential results by state (FEC), the Electoral College, and enacted
  U.S. House districts for built states. Click a state to open it; neighboring states keep showing
  their statewide totals.
- **State view:** precinct results, and for each chamber the enacted plan, 1,000 random
  plans (ReCom ensembles, with percentile placement) and optimized plans: gerrymanders for either party
  (by seat margin, compactness floor, and with or without keeping counties mostly whole), the most compact
  maps, and fair maps (Proportional to votes, Highly competitive, Symmetric, Proportional racial representation). Symmetric aims for the random plans' seat-vote
  profile made symmetric between the parties, so both get the same winner's bonus; Highly competitive also aims
  for its seat count. Each setting can have up to 5 clearly different
  near-optimal maps (the "1 of N" arrows); fair settings keep only those close to the best's score. Gerrymander margins run from "Any" through +5 to +20 points,
  plus "In reach": seats won or within 5 points, counted by win chance (75% in a 5-point better year,
  25% today), so barely-won seats count less than safe ones; ties go to seats actually won. Ties within a
  setting go to a tie-breaker that trades the safety of won seats against compactness. Compactness is the
  harmonic mean of the districts' Polsby-Popper scores (the average inverse score), and the compactness levels
  are fractions of the most compact map
  found. Metrics: seats, efficiency gap, mean-median, partisan bias, competitive
  districts, compactness, county splits; a uniform margin swing slider applies to the map and seat counts.
- **Other elections:** where available ("Votes shown"), another 2026 statewide race (e.g. NC and MA
  U.S. Senate) colors the map and decides the district results and seat counts. Optimized and random
  plans and the metrics table stay on the 2024 presidential results.
- **Editing:** Edit copies the map on the screen, whichever it is, and New starts from a blank or random one. Paint precincts
  into districts (brush size, whole counties, right-click to select a district, `[` `]` to cycle, undo/redo), with live
  population, deviation, Harris share and warnings for disconnected districts. Color by Districts (each its own color),
  District totals or Precinct totals; the last two follow the "Shown" choice (any election on file, or a group's share of
  the voting-age population), as does the district table. "Balance & polish" runs a search in the browser (Web Worker)
  from the drawing: it balances population first (giving up a seat only as a fallback), then polishes shapes and the
  map's score. Exit goes back to viewing and asks once whether to save a new map.
- **Saving:** Save puts a map in "My maps" (kept in the browser), copies a link (`web/src/map/plancode.ts`), downloads a map
  file (JSON) or exports to other formats. A saved map is saved again as it is edited, undo history included
  (`web/src/map/history.ts`). Load opens My maps or a file: a map file, a 2020 Census block assignment CSV or an exported
  precinct CSV (`web/src/map/importplan.ts`). A map left unsaved by a closed tab can be reopened.

## Building the site

`cd web && npm run build` writes the site to `web/dist` (about 0.8 GB in 11,400 files, 2 minutes the first time). `web/scripts/site-data.ts`
copies only the files visitors use, packed (`web/scripts/pack.ts`) and compressed, and adds each state's version to its files' addresses, so a host can let
browsers keep everything under `data/` for good. Map tiles (`.pmtiles`) are cut into 64 KB parts (32 KB for the national file; `web/src/shared/tiles.ts`),
so any static host works: no range requests needed and no file is over 25 MB. `web/public/data-trial`, a link to `data/trial` made for trial
work, is left out.

## Tests

Run both before every upload, after the build (about a minute and a half together):

```sh
pipeline/limited.sh .venv/bin/python -m pytest tests   # every optimized map follows its rules; LICENSE, build
cd web && npm test                                     # the page's optimizer on real states
```

`MAPS=data/staging/...` in front of the first checks another set of maps before it goes on the site.

## Data pipeline

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv -e ".[test]"             # the pipeline as a package, with everything it needs
.venv/bin/python pipeline/build/build_state.py NC     # one state (downloads sources into data/raw/NC)
.venv/bin/python pipeline/build/build_us.py           # national layer (state outlines, results, U.S. House)
```

Needs `tippecanoe` on PATH (or at `~/.local/bin/tippecanoe`). Without root, build it from
https://github.com/felt/tippecanoe against a locally built zlib and SQLite amalgamation by passing
`CFLAGS/CXXFLAGS=-I<prefix>/include LDFLAGS=-L<prefix>/lib` to `make`.

Random-plan ensembles (settings in `pipeline/core/states.py` → `ensemble`):

```sh
.venv/bin/python pipeline/ensembles/ensemble.py NC all                      # 1,000 plans per chamber
.venv/bin/python pipeline/ensembles/ensemble.py NC all --restats --relabel  # metrics + enacted-like numbering
```

`--engine rust` (the default in the config) uses [RustReCom](https://github.com/mggg/frcw.rs) (MIT, MGGG
Redistricting Lab), variant `district-pairs-mst`, one single-threaded process per chain; `gerrychain`
is the reference engine (the two were checked against each other). To install RustReCom:

```sh
# Rust toolchain (user-local): https://rustup.rs
git clone https://github.com/mggg/frcw.rs ~/.local/src/rustrecom
cd ~/.local/src/rustrecom && git apply /path/to/mander/pipeline/optimize/rustrecom/mander.patch
cargo build --release --bin rustrecom
cp target/release/rustrecom ~/.local/bin/   # or set $RUSTRECOM to the binary path
```

The patch adds the `mander` objective used by the optimizer (seats with margin / safety / packing
tie-breakers, competitive, proportional and compact goals, compactness floors, county-split caps, a
least-compact-district term and a water-crossing term); see
[pipeline/optimize/rustrecom/README.md](pipeline/optimize/rustrecom/README.md).

### Optimized plans

```sh
.venv/bin/python pipeline/optimize/optimize.py NC congress --pack-first-parties dem              # first pass
.venv/bin/python pipeline/optimize/optimize.py NC congress --reuse-base --pack-first-parties dem --pass 1
.venv/bin/python pipeline/optimize/refine.py NC congress --seconds 120 --out /tmp/refined       # precinct moves
.venv/bin/python pipeline/optimize/optimize.py NC congress --merge web/public/data/NC /tmp/refined
.venv/bin/python pipeline/optimize/optimize.py NC congress --quick --fresh --out /tmp/test     # quick test
```

Every run pools with the plans already served and with the archive of every map found
(`data/archive/`), so a rerun never loses a better plan.

The usual way to improve the maps is the scheduler, which picks settings that can still improve and runs
short rounds of searches on them:

```sh
.venv/bin/python pipeline/optimize/scheduler.py NC congress --hours 2      # rounds on one chamber
.venv/bin/python pipeline/optimize/scheduler.py --all --hours 8            # every optimized chamber in turn
.venv/bin/python pipeline/optimize/scheduler.py NC congress --bootstrap    # a new chamber from start to end
```

**Trial mode:** with `MANDER_TRIAL=1`, every optimizer script reads and writes the trial folders (`data/trial/`,
`data/trial_archive/`, `data/trial_submissions/`) instead of the live ones (see `pipeline/core/paths.py`). Other options:

| option | does |
|---|---|
| `--tidy STEPS` | compactness tidy-up of the served gerrymanders (seats never drop); `--margins` limits it |
| `--tidy STEPS --tidy-compact` | re-polish the most compact maps (the compactness levels are set from them) |
| `--coarsen UNITS` | search on merged precincts (about UNITS per district) before precinct-level polishing |
| `--loose-tol`, `--hops`, `--weights` | experiments: staged population tolerance, basin hopping, extra terms |
| `--merge DIR... --add-plans PLAN.json` | pool outputs and map files downloaded from the site |
| `--only-submissions` | gerrymander sweeps starting from `data/submissions/<STATE>/<chamber>*.json` |
| `--only-base` | rerun only the compact / competitive / proportional searches |
| `refine.py --all-ranks --tidy-only` | polish every map, alternatives included, for compactness |

Search budgets scale with the number of districts (`optimize.scale` in `pipeline/core/states.py`);
single-district states are skipped. State-specific input preparation that runs once per data update
lives in `pipeline/sources/prep/` (e.g. Alaska's precinct results). Extra elections for the viewer:
`pipeline/sources/elections.py XX sen2026` (see docs/records/data-sources.md). Metric definitions: [pipeline/core/metrics.py](pipeline/core/metrics.py),
mirrored in `web/src/shared/metrics.ts` (dev builds check that the two agree).

Outputs go to `web/public/data/<STATE>/` (trial: `data/trial/<STATE>/`); validation reports and logs go to
`data/build/<STATE>/`.

## Adding a state

1. **Research and configure** an entry in `pipeline/core/states.py` (`_state(...)` / `_chamber(...)` for
   the common case) and a section in [docs/records/data-sources.md](docs/records/data-sources.md): the NYT precinct file, Census
   blocks and county names, official statewide totals (FEC), and the block-assignment file for the plan
   actually in force for each chamber (check for mid-decade redraws and court orders). Look up the
   state's contiguity law: water crossings (`water_contiguity_m`), links the enacted plans rely on
   (`enacted_contiguity`), and whether precinct shapes have gaps (`precinct_shapes: "blocks"`). Corner
   contacts never count. Record known data errors (`vote_swaps`).
2. **Build:** `build_state.py XX`. All checks must pass (population exact, votes within 0.5% of the
   official totals, connected graph, every district present and contiguous); read every WARN line and
   look at random districts for land splits. Then `build_us.py`.
3. **Random plans:** `ensemble.py XX all`, then `--restats --relabel`; check that the chains agree.
4. **Optimize** each chamber (U.S. House first): a first pass, then extra passes with `--reuse-base`
   (one for the U.S. House, two or more for legislatures), then `refine.py` and `--merge`. Compare
   seats per setting with the previous output: no setting may get worse.
5. **Check the viewer:** national view, the state, each chamber's enacted / random / optimized maps and
   alternatives, and editing a map.

## Web viewer

```sh
cd web
npm install
npm run dev      # http://localhost:5173/  (or ?state=NC)
npm run build    # static site in web/dist/ (relative paths; host anywhere)
```

Needs Node.js (developed with v26 LTS).

To publish on Cloudflare: `SITE_URL=https://mandlemaps.org npm run build`, then `npx wrangler deploy` (`web/wrangler.jsonc`). Only static
files are sent, which are free with no limit on visits; `web/public/_headers` sets how long browsers keep them.

## Data and licenses

Sources, retrieval dates and processing notes are in [docs/records/data-sources.md](docs/records/data-sources.md).

**Precinct data (in `web/public/data/` and anything derived from it in this repository) comes from
The New York Times' [2024 Precinct-Level Election Results](https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html)
and is provided under the [NYT Computational Use of Data Agreement (Non-Commercial)](https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE).**
Any use of it must be non-commercial, must credit The New York Times, and is subject to those terms;
by using these files you agree to them. Census Bureau and FEC data are U.S. government works. Basemap:
OpenFreeMap, © OpenMapTiles, data © OpenStreetMap contributors (ODbL).
