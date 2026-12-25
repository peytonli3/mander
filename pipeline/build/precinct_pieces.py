"""Precincts in several pieces (states built from Census blocks).

A precinct rebuilt from Census blocks can come out in several separate pieces: islands, a town's real detached
parts, or artifacts of assigning blocks by their center point (e.g. an empty strip of river shore cut off from the
rest of its precinct). Because a precinct is one unit in the graph, a district holding it would be connected across
the gap. At build time:

1. Empty pieces that touch other precincts are merged into the neighbor they share the most border with
   (merge_empty_pieces; the precinct shapes are then rebuilt).
1b. Pieces where people live become units of their own (split_populated_pieces): population exact from the blocks,
   the precinct's votes shared out by population (an estimate, flagged like other split units). Each piece then
   connects to its own neighbors only.
2. Every remaining extra piece is classified against the precinct's main piece (where most residents live):
   "water" if the straight gap between them crosses no other precinct's land (islands, across a river or lake),
   "land" if other precincts lie in between.
3. Graph edges that reach a precinct only through an extra piece are flagged with that category (edge_flags):
   "water" edges join water_edges.json (they count as water connections: detached pieces, crossing rule), with the
   gap as their segment for the crossing rule (piece_links.json); "land" edges go to piece_land_edges.json, and a
   district may not rely on them (piece_land_violations). Both lists are written to the build log for monitoring.
"""
import numpy as np
import shapely


def _piece_pops(geoms, idx, pts, pop, pid):
    """For precinct idx: (parts, population per part) from block center points `pts` assigned to it."""
    parts = list(shapely.get_parts(geoms[idx]))
    sel = np.flatnonzero(pid == idx)
    pops = np.zeros(len(parts))
    owner = np.full(len(sel), -1)
    if len(sel):
        tree = shapely.STRtree(parts)
        for j, b in enumerate(sel):
            hit = tree.query(pts[b], predicate="intersects")
            k = int(hit[0]) if len(hit) else int(np.argmin([q.distance(pts[b]) for q in parts]))
            owner[j] = k
            pops[k] += pop[b]
    return parts, pops, sel, owner


def main_piece(parts, pops):
    """The piece where most residents live (largest area if nobody lives in any)."""
    return int(np.lexsort((np.array([q.area for q in parts]), pops))[-1])


def merge_empty_pieces(geoms, pts, pop, pid, log):
    """Reassign the blocks of empty extra pieces that touch other precincts to the neighbor sharing the longest
    border. pid: block -> precinct (modified in place). Returns the number of pieces moved."""
    multi = [i for i in range(len(geoms)) if shapely.get_num_geometries(geoms[i]) > 1]
    tree = shapely.STRtree(geoms)
    moved = 0
    for i in multi:
        parts, pops, sel, owner = _piece_pops(geoms, i, pts, pop, pid)
        m = main_piece(parts, pops)
        for k, q in enumerate(parts):
            if k == m or pops[k] > 0:
                continue
            best, best_len = None, 0.0
            for j in tree.query(q, predicate="intersects"):
                if j == i:
                    continue
                ln = shapely.length(shapely.intersection(shapely.boundary(q), shapely.boundary(geoms[j])))
                if ln > best_len:
                    best, best_len = int(j), ln
            if best is not None and best_len > 1.0:
                pid[sel[owner == k]] = best
                moved += 1
    log(f"precinct pieces: {moved} empty pieces touching other precincts merged into their longest-bordered neighbor")
    return moved


def split_populated_pieces(geoms, pts, pop, pid, log):
    """Give every populated extra piece of a precinct its own unit. pid: block -> precinct (modified in place: the
    piece's blocks move to the new unit). Returns [(parent precinct, piece geometry)] in new-unit order; new units
    are numbered after the existing ones (len(geoms), len(geoms) + 1, ...)."""
    n = len(geoms)
    out = []
    for i in range(n):
        if shapely.get_num_geometries(geoms[i]) < 2:
            continue
        parts, pops, sel, owner = _piece_pops(geoms, i, pts, pop, pid)
        m = main_piece(parts, pops)
        for k, q in enumerate(parts):
            if k == m or pops[k] <= 0:
                continue
            pid[sel[owner == k]] = n + len(out)
            out.append((i, q))
    log(f"precinct pieces: {len(out)} populated extra pieces of {len({p for p, _ in out})} precincts split into units "
        f"of their own (votes shared out by population)")
    return out


def classify_pieces(geoms, pts, pop, pid):
    """{precinct: (main part index, parts, {extra part index: "water" | "land"})} for precincts in several pieces."""
    land = shapely.union_all(geoms)
    out = {}
    tree = shapely.STRtree(geoms)
    for i in range(len(geoms)):
        if shapely.get_num_geometries(geoms[i]) < 2:
            continue
        parts, pops, _, _ = _piece_pops(geoms, i, pts, pop, pid)
        m = main_piece(parts, pops)
        cat = {}
        for k, q in enumerate(parts):
            if k == m:
                continue
            gap = shapely.shortest_line(parts[m], q)
            others = [j for j in tree.query(gap, predicate="intersects") if j != i]
            crosses_land = any(shapely.length(shapely.intersection(gap, geoms[j])) > 1.0 for j in others)
            cat[k] = "land" if crosses_land else "water"
        out[i] = (m, parts, cat)
    del land
    return out


def edge_flags(edges, geoms, classes):
    """{edge index: ("water" | "land", segment)} for land edges reaching a precinct only through an extra piece; the
    segment is the gap between that precinct's main piece and the piece (for the crossing rule)."""
    flags = {}
    for e, (u, v, ln) in enumerate(edges):
        if ln <= 0:
            continue
        for x, y in ((u, v), (v, u)):
            if x not in classes:
                continue
            m, parts, cat = classes[x]
            touch = [k for k, q in enumerate(parts)
                     if shapely.length(shapely.intersection(shapely.boundary(q), shapely.boundary(geoms[y]))) > 1.0]
            if not touch or m in touch:
                continue
            kind = "land" if any(cat.get(k) == "land" for k in touch) else "water"
            k = max(touch, key=lambda t: parts[t].area)
            flags[e] = (kind, shapely.shortest_line(parts[m], parts[k]))
            break
    return flags


def piece_land_violations(a, ea, eb, flagged):
    """Districts that rely on a connection through a separate land piece of a precinct: removing those connections
    splits the district (counted over all other graph links, water included)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    a = np.asarray(a, dtype=np.int64)
    over = getattr(flagged, "over", {})
    if over:  # water links over another district's land or water: not usable by this plan
        flagged = set(flagged) | {k for k, ps in over.items()
                                  if a[ea[k]] == a[eb[k]] and (a[np.asarray(ps)] != a[ea[k]]).any()}
    if not flagged:
        return 0
    n = len(a)
    same = a[ea] == a[eb]
    use = same.copy()
    use[np.asarray(sorted(flagged), dtype=np.int64)] = False
    with_all = connected_components(coo_matrix((np.ones(int(same.sum())), (ea[same], eb[same])), shape=(n, n)),
                                    directed=False)[0]
    without = connected_components(coo_matrix((np.ones(int(use.sum())), (ea[use], eb[use])), shape=(n, n)),
                                   directed=False)[0]
    return int(without - with_all)
