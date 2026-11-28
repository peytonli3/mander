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
