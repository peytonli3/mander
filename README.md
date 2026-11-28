# mander

Personal, non-commercial redistricting simulator. Fully static site; data built offline per state.

## Data pipeline

```sh
uv venv -p 3.12 .venv
uv pip install -p .venv -r pipeline/requirements.txt
.venv/bin/python pipeline/build_state.py NC
```

Needs `tippecanoe` on PATH (or at `~/.local/bin/tippecanoe`). Without root, build it from
https://github.com/felt/tippecanoe against a locally built zlib and SQLite amalgamation by passing
`CFLAGS/CXXFLAGS=-I<prefix>/include LDFLAGS=-L<prefix>/lib` to `make`.

Random-plan ensembles (GerryChain ReCom; settings in `pipeline/states.py` → `ensemble`):

```sh
.venv/bin/python pipeline/ensemble.py NC congress                 # or senate / house / all
.venv/bin/python pipeline/ensemble.py NC all --engine rust        # same output, ~30-60x faster
```

Plans come from several independent chains run in parallel (`chains` in the config, or `--chains`).
`--engine rust` uses [RustReCom](https://github.com/mggg/frcw.rs) (MIT, MGGG Redistricting Lab),
variant `district-pairs-mst`, one single-threaded process per chain. To install it:

```sh
# Rust toolchain (user-local): https://rustup.rs
git clone https://github.com/mggg/frcw.rs ~/.local/src/rustrecom
cd ~/.local/src/rustrecom && cargo build --release --bin rustrecom
cp target/release/rustrecom ~/.local/bin/   # or set $RUSTRECOM to the binary path
```

Goal-seeking plans (gerrymanders for each party with a compactness floor, durability margin and
county option; proportional; competitive; compact; compact following county borders). Needs the
patched RustReCom described in [pipeline/rustrecom/README.md](pipeline/rustrecom/README.md):

```sh
.venv/bin/python pipeline/optimize.py NC all            # ~30 min per chamber on 16 threads
.venv/bin/python pipeline/optimize.py NC congress --quick   # short runs, for testing
```

Settings are in `pipeline/states.py` → `optimize`. Shared metric definitions:
[pipeline/metrics.py](pipeline/metrics.py) (mirrored in `web/src/metrics.ts`).

Outputs go to `web/public/data/<STATE>/`; the validation report and logs go to `data/build/<STATE>/`.
Sources and licenses are listed in [DATA_SOURCES.md](DATA_SOURCES.md).

## Web viewer

```sh
cd web
npm install
npm run dev      # http://localhost:5173/?state=NC
npm run build    # static site in web/dist/ (relative paths; host anywhere)
```

Needs Node.js (developed with v26 LTS). The host must support HTTP range requests (for `.pmtiles`).
