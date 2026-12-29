"""Keeps visitors' saved maps when a state's precincts are rebuilt (user, 2026-12-29). Run once after each rebuild, with a copy of the
state's data from before it:

    .venv/bin/python pipeline/build/precinct_versions.py ST data/backup/<before>/ST

Writes web/public/data/<ST>/was_<stamp>.json for the version before (for every precinct of today, the earlier one that holds most of
its people, by Census block, plus the lists its share links are coded with), brings the files of still earlier versions up
to date, and lists them all in web/public/data/US/was.json. With no folder it prints the state's stamp. web/src/map/versions.ts reads them.
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parents[2] / "web/public/data"
read = lambda f: json.loads(f.read_text())


def tile_edges(d):
    g = read(d / "graph.json")
    return g[:read(d / "precincts.json").get("n_tile_edges", len(g))]


def stamp(d):
    """The same sum as stampOf in versions.ts."""
    p, e, h = read(d / "precincts.json"), read(d / "enacted.json"), 0x811C9DC5
    xs = [c for g in p["geoid"] for c in (*map(ord, g), 10)] + [int(x) for x in p["pop"]] + [x for k in tile_edges(d) for x in k[:2]]
    for k in sorted(e):
        if e[k].get("plan") is not None and e[k].get("district"):
            xs += e[k]["district"]
    for x in xs:
        h = ((h ^ x) * 0x01000193) & 0xFFFFFFFF
    s = ""
    while h:
        h, r = divmod(h, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
    return s or "0"


def blocks(d):
    with gzip.open(d / "blocks.csv.gz", "rt") as f:
        next(f)
        rows = [x.rstrip("\n").split(",") for x in f]
    pop = np.frombuffer(gzip.open(d / "blockpop.bin.gz").read(), "<u2")
    assert len(pop) == len(rows), d
    return {g: (int(u), int(n)) for (g, u), n in zip(rows, pop) if u != ""}


def carry(before, now):
    """For each precinct of `now`, the one of `before` holding most of its people (of its blocks, where nobody lives); -1: none."""
    a, b, n = blocks(before), blocks(now), read(now / "precincts.json")["n"]
    share = [{} for _ in range(n)]
    for g, (u, people) in b.items():
        if g in a:
            share[u][a[g][0]] = share[u].get(a[g][0], 0) + people + 1e-6
    # (a precinct holding no block's point: the one of the same name)
    at, names = {g: i for i, g in enumerate(read(before / "precincts.json")["geoid"])}, read(now / "precincts.json")["geoid"]
    return [max(s, key=s.get) if s else at.get(names[i], -1) for i, s in enumerate(share)]


def main():
    now = DATA / sys.argv[1]
    s = stamp(now)
    if len(sys.argv) < 3:
        print(sys.argv[1], s)
        return
    before = Path(sys.argv[2])
    was = stamp(before)
    if was == s:
        print("the same version: nothing to do")
        return
    m, p, e = carry(before, now), read(before / "precincts.json"), read(before / "enacted.json")
    listed = read(DATA / "US/was.json") if (DATA / "US/was.json").exists() else {}
    out = {"n": p["n"], "map": m, "edges": tile_edges(before), "pop": p["pop"], "county": p["county"],
           "enacted": {k: c["district"] for k, c in e.items() if c.get("district")}}
    assert max(m) < p["n"]
    for v in listed.get(sys.argv[1], []):  # (earlier versions reach today's precincts through the one just replaced)
        f = now / f"was_{v}.json"
        o = read(f)
        o["map"] = [o["map"][i] if i >= 0 else -1 for i in m]
        f.write_text(json.dumps(o, separators=(",", ":")))
    (now / f"was_{was}.json").write_text(json.dumps(out, separators=(",", ":")))
    listed[sys.argv[1]] = [v for v in listed.get(sys.argv[1], []) if v not in (was, s)] + [was]
    (DATA / "US/was.json").write_text(json.dumps(listed, separators=(",", ":")))
    print(f"{sys.argv[1]}: {was} -> {s}; {p['n']} -> {len(m)} precincts, {sum(x < 0 for x in m)} without an earlier one")


if __name__ == "__main__":
    main()
