# Mandle

The code behind [mandlemaps.org](https://mandlemaps.org), a site about gerrymandering in the United States. It shows how
far each state's districts could be pushed toward either party, next to the current map and 1,000 random ones, and lets
visitors draw their own.

It covers the U.S. House in the 44 states with more than one district, and 89 state legislative chambers. How the maps are
made and scored is on the [methodology page](https://mandlemaps.org/methodology.html); the data is credited on the
[sources page](https://mandlemaps.org/sources.html).

The site is static. Python scripts build each state's data ahead of time, and everything else, including the optimizer for
drawn maps, runs in the browser.

## Folders

| folder | holds |
|---|---|
| [docs/](docs/README.md) | the text of the site's pages, and the full records of methods and data |
| [pipeline/](pipeline/README.md) | the Python scripts: downloads, state builds, random maps, optimizer |
| `web/` | the site (TypeScript, Vite, MapLibre) |
| `tests/` | checks on the finished maps and the built site |
| `data/`, `web/public/data/` | not in Git: downloads and working files, and the files the site serves |

The data files are too large for Git, so a fresh copy of the repository has no maps until at least one state is built.

## Running the site

Needs Node.js (developed with version 26).

```sh
cd web
npm install
npm run dev      # http://localhost:5173/
npm run build    # writes web/dist/
```

The built site is about 0.8 GB in 11,700 files. Any static host can serve it: map tiles are cut into small parts, so no
file is over 25 MB and range requests aren't needed.

To publish on Cloudflare, run `SITE_URL=https://mandlemaps.org npm run build`, then `npx wrangler deploy`.

## Building a state

Needs Python 3.12, [uv](https://docs.astral.sh/uv/) and [Tippecanoe](https://github.com/felt/tippecanoe).

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv -e ".[test]"
.venv/bin/python pipeline/build/build_state.py NC     # one state; downloads what it needs into data/raw/NC
.venv/bin/python pipeline/build/build_us.py           # the national map
```

A few sources have to be downloaded by hand or need a free account. They are listed by state in
[docs/records/data-sources.md](docs/records/data-sources.md).

**Random maps:**

```sh
.venv/bin/python pipeline/ensembles/ensemble.py NC all                      # 1,000 maps per chamber
.venv/bin/python pipeline/ensembles/ensemble.py NC all --restats --relabel  # their statistics and district numbers
```

These use [RustReCom](https://github.com/mggg/frcw.rs) from the MGGG Redistricting Lab. The optimizer needs a patched
version; [pipeline/optimize/rustrecom/](pipeline/optimize/rustrecom/README.md) has the patch and how to install it.

**Optimized maps:**

```sh
.venv/bin/python pipeline/optimize/scheduler.py NC congress --bootstrap    # a new chamber, from start to end
.venv/bin/python pipeline/optimize/scheduler.py NC congress --hours 2      # more searching on a finished one
```

Every map found is kept in `data/archive/`, so running a search again never loses a better one. Each script's
opening comment says what it does and how to call it.

### Adding a state

1. Add the state to `pipeline/core/states.py` and its sources to [docs/records/data-sources.md](docs/records/data-sources.md).
   Check which map is in force for each chamber, and what the state's law says about districts joined across water.
2. Run `build_state.py`. It stops if populations, vote totals or the current districts don't check out. Read the warnings too.
3. Run `build_us.py`, then make the random maps and the optimized maps.
4. Look at the result on the site: the current, random and optimized maps of each chamber, and drawing a map.

## Tests

Run both after `npm run build`. Together they take about a minute and a half.

```sh
.venv/bin/python -m pytest tests     # every optimized map follows its rules; the built site is complete
cd web && npm test                   # the browser optimizer and share links
```

## License

[LICENSE](LICENSE) is a copy of the site's [terms of use](https://mandlemaps.org/terms.html). They allow noncommercial use
with credit, and forbid using the maps to gerrymander in an actual redistricting process.

The data has terms of its own. Votes come mostly from the [Redistricting Data Hub](https://redistrictingdatahub.org/), used
with permission. Most precinct shapes come from The New York Times'
[2024 precinct-level election results](https://www.nytimes.com/interactive/2025/us/elections/2024-election-map-precinct-results.html),
under its [noncommercial data agreement](https://github.com/nytimes/presidential-precinct-map-2024/blob/main/LICENSE): any use
of them must be noncommercial, credit The New York Times and follow the same terms. The background map is
[OpenFreeMap](https://openfreemap.org), © OpenMapTiles, with data © OpenStreetMap contributors.
