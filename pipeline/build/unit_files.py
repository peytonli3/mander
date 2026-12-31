"""Small per-state files for the viewer.

centroids: A point inside each unit (its representative point), for the circle display of a district's precincts.

    .venv/bin/python pipeline/build/unit_files.py centroids <state folder> [...]      -> <folder>/centroids.json: [[lon, lat], ...]

blockpops: Each 2020 Census block's population, for importing block assignment files on the site (user, 2026-12-26).

blockpop.bin.gz: one little-endian uint16 per line of blocks.csv.gz, in its order.
    .venv/bin/python pipeline/build/unit_files.py blockpops [ST ...]   (default: every state with blocks.csv.gz)
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pyogrio
import shapely
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "web/public/data"


# ----------------------------------------------------------------- centroids

def make_centroids(d):
    d = Path(d)
    n = json.loads((d / "precincts.json").read_text())["n"]
    geom = {}
    with open(d / "tiles_precincts.geojsonl") as f:
        for line in f:
            ft = json.loads(line)
            k = ft["properties"]["pid"]
            g = shape(ft["geometry"])
            # (the largest piece: the point lands where the unit's main body is)
            big = max(shapely.get_parts(g), key=lambda q: q.area)
            if k not in geom or big.area > geom[k].area:
                geom[k] = big
    pts = [None] * n
    for k, g in geom.items():
        if k < n:
            p = shapely.point_on_surface(g)
            pts[k] = [round(p.x, 5), round(p.y, 5)]
    (d / "centroids.json").write_text(json.dumps(pts, separators=(",", ":")))
    print(f"[{d.name}] {sum(p is not None for p in pts)} of {n} unit points", flush=True)


def centroids_main():
    for a in sys.argv[1:]:
        make_centroids(a)


# --------------------------------------------------------- block populations

def block_pops():
    for out in sorted(p.parent for p in DATA.glob("??/blocks.csv.gz")):
        st = out.name
        if sys.argv[1:] and st not in sys.argv[1:]:
            continue
        with gzip.open(out / "blocks.csv.gz", "rt") as f:
            next(f)
            rows = [line.rstrip("\n").split(",") for line in f]
        raw = pyogrio.read_dataframe(ROOT / "data/raw" / st / "blocks.zip", columns=["GEOID20", "POP20"], read_geometry=False)
        pop_of = dict(zip(raw.GEOID20.astype(str), raw.POP20.astype(int)))
        pop = np.array([pop_of[g] for g, _ in rows])
        assert pop.max() < 65536, st
        (out / "blockpop.bin.gz").write_bytes(gzip.compress(pop.astype("<u2").tobytes(), 9, mtime=0))
        total = sum(json.loads((out / "precincts.json").read_text())["pop"])
        print(f"[{st}] {len(rows)} blocks, {pop.sum()} people (precincts: {total}), "
              f"{(out / 'blockpop.bin.gz').stat().st_size / 1e3:.0f} KB", flush=True)


COMMANDS = {"centroids": centroids_main, "blockpops": block_pops}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        raise SystemExit(__doc__)
    COMMANDS[sys.argv.pop(1)]()
