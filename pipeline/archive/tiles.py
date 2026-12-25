"""The precinct tiles every page reads (precincts.pmtiles), in two levels of detail (2026-12-04):

  zoom 1-5   coarse: precincts too small to see at that scale are folded into nearby ones (tippecanoe's tiny-polygon
             reduction), so the national map loads fast
  zoom 6-12  every precinct exactly (no reduction), as the state pages show them

    .venv/bin/python pipeline/archive/tiles.py <folder> [...]   (remake a built state's tiles from its tiles_*.geojsonl)
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

COARSE_MAX_ZOOM = 5


def _tool(name):
    return shutil.which(name) or str(Path.home() / ".local/bin" / name)


def make_pmtiles(layers, out):
    """layers: {layer name: geojsonl path}; out: the .pmtiles to write."""
    out = Path(out)
    args = []
    for name, src in layers.items():
        args += ["-L", f"{name}:{src}"]
    common = ["--force", "--detect-shared-borders", "--no-feature-limit", "--no-tile-size-limit", "-P", "--quiet"]
    with tempfile.TemporaryDirectory(prefix="mander-tiles-") as tmp:
        coarse, detail = Path(tmp) / "coarse.pmtiles", Path(tmp) / "detail.pmtiles"
        subprocess.run([_tippecanoe(), "-o", str(coarse), "-Z", "1", "-z", str(COARSE_MAX_ZOOM), *common, *args], check=True)
        subprocess.run([_tippecanoe(), "-o", str(detail), "-Z", str(COARSE_MAX_ZOOM + 1), "-z", "12",
                        "--no-tiny-polygon-reduction", *common, *args], check=True)
        tmp_out = out.with_name(out.stem + ".tmp.pmtiles")  # (the tools pick the format from the extension)
        subprocess.run([_tool("tile-join"), "-o", str(tmp_out), "--force", "--no-tile-size-limit", "--quiet",
                        str(coarse), str(detail)], check=True)
        tmp_out.replace(out)
    return out


def _tippecanoe():
    return _tool("tippecanoe")


def retile(d):
    d = Path(d)
    layers = {k: d / f"tiles_{k}.geojsonl" for k in ("precincts", "edges", "outline")}
    if not all(p.exists() for p in layers.values()):
        print(f"[{d.name}] no tile sources: skipped", flush=True)
        return
    before = (d / "precincts.pmtiles").stat().st_size if (d / "precincts.pmtiles").exists() else 0
    make_pmtiles(layers, d / "precincts.pmtiles")
    print(f"[{d.name}] precincts.pmtiles {before / 1e6:.1f} -> {(d / 'precincts.pmtiles').stat().st_size / 1e6:.1f} MB",
          flush=True)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        retile(p)
