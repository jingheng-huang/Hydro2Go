"""Clone cover: every cell overlapping the basin polygon joins the clone (single-basin IHU models only).

The IHU clone is the catchment of the coarse flow network, so a cell overlapping the polygon can lie outside it.
extend_clone adds those cells after the IHU quality check, each with a flow direction to a cell already in the
model (acyclic, no existing direction changes), inside its own sub-basin and preferably towards the cell its
polygon part drains to on the fine network. A detached polygon part is connected over the shortest 8-neighbour
path of bridge cells, which get the in-basin fraction BRIDGE_FRACTION.
PCRaster LDD codes: keypad 7 8 9 / 4 5 6 / 1 2 3, 5 = pit, 255 = missing value.
"""
import json
import os
from pathlib import Path

import numpy as np
from shapely.geometry import box
from shapely.ops import unary_union

VERSION = 2  # algorithm version, recorded in the begin manifest
LDD_MV = 255
LDD_OFFSETS = {1: (1, -1), 2: (1, 0), 3: (1, 1), 4: (0, -1), 6: (0, 1), 7: (-1, -1), 8: (-1, 0), 9: (-1, 1)}
OFFSET_TO_LDD = {offset: code for code, offset in LDD_OFFSETS.items()}
# Positive overlap of a cell with a polygon [m2] (edge touches excluded); also ihu_routing.overlap_reference.
MIN_OVERLAP_M2 = 1e-4
# The routing grid must contain the whole polygon (sum of f * cell area = polygon area).
BOX_AREA_TOLERANCE = 1e-6
# In-basin fraction of a bridge cell: f > 0 is needed in every clone cell, and snow moves only into cells with
# f > 1e-6 (modules/snow.py). Each bridge cell adds BRIDGE_FRACTION * cell area (bridge_area_km2).
BRIDGE_FRACTION = 1e-5
# An added cell avoids a downstream cell with f <= THIN_FRACTION, which takes no redistributed snow;
# cells without another choice are counted as snow_blocked_cells.
THIN_FRACTION = 2e-6
# 8 neighbours, edge neighbours first (a bridge prefers straight steps).
BRIDGE_STEPS = ((-1, 0), (0, -1), (0, 1), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1))


class CloneCoverError(ValueError):
    """The clone cover could not be built consistently."""


def cells_text(cells, limit=8):
    """'(row, col), (row, col), ... (+n more)' for an error message; accepts a boolean grid or cell pairs."""
    if isinstance(cells, np.ndarray):
        cells = np.argwhere(cells)
    cells = [(int(r), int(c)) for r, c in cells]
    text = ", ".join(f"({r}, {c})" for r, c in cells[:limit])
    return text + (f" (+{len(cells) - limit} more)" if len(cells) > limit else "")


def downstream_cells(ldd):
    """Flat index of the downstream cell of every model cell (itself for a pit), -1 outside the model."""
    rows, cols = ldd.shape
    down = np.full(ldd.size, -1, dtype=np.int64)
    for r, c in np.argwhere(ldd != LDD_MV):
        code = int(ldd[r, c])
        if code == 5:
            down[r * cols + c] = r * cols + c
            continue
        if code not in LDD_OFFSETS:
            raise CloneCoverError(f"Invalid LDD code {code} at row {r}, column {c}.")
        dr, dc = LDD_OFFSETS[code]
        nr, nc = r + dr, c + dc
        if not (0 <= nr < rows and 0 <= nc < cols) or ldd[nr, nc] == LDD_MV:
            raise CloneCoverError(f"LDD at row {r}, column {c} points outside the model.")
        down[r * cols + c] = nr * cols + nc
    return down


def flow_paths(ldd):
    """{flat index: [cells from it down to its pit]} for every model cell; raises on a cycle."""
    down = downstream_cells(ldd)
    paths = {}
    for start in np.flatnonzero(down >= 0):
        trail, seen, cell = [], set(), int(start)
        while cell not in paths:
            if cell in seen:
                cols = ldd.shape[1]
                loop = trail[trail.index(cell):]
                raise CloneCoverError("The LDD contains a cycle through the cells (row, col) "
                                      + cells_text([divmod(c, cols) for c in loop]) + ".")
            seen.add(cell)
            trail.append(cell)
            nxt = int(down[cell])
            if nxt == cell:
                paths[cell] = [cell]
                trail.pop()
                break
            cell = nxt
        tail = paths[cell]
        for index in range(len(trail) - 1, -1, -1):
            tail = [trail[index]] + tail
            paths[trail[index]] = tail
    return paths


def drainage_order(ldd):
    """(downstream index array, model cells ordered so that every cell comes after its downstream cell).

    One pass over the network (no path lists: suited to large grids); raises on a cycle.
    """
    down = downstream_cells(ldd)
    state = np.zeros(ldd.size, dtype=np.int8)      # 0 new, 1 on the current trail, 2 done
    order = []
    for start in np.flatnonzero(down >= 0):
        trail, cell = [], int(start)
        while state[cell] == 0:
            state[cell] = 1
            trail.append(cell)
            nxt = int(down[cell])
            if nxt == cell:
                break
            cell = nxt
        else:
            if state[cell] == 1:
                cols = ldd.shape[1]
                loop = trail[trail.index(cell):]
                raise CloneCoverError("The LDD contains a cycle through the cells (row, col) "
                                      + cells_text([divmod(c, cols) for c in loop]) + ".")
        for done in reversed(trail):
            state[done] = 2
            order.append(done)
    return down, order


def station_catchments(ldd, station):
    """{station id: boolean catchment} by walking the LDD (every cell whose path passes the station cell)."""
    flat = station.ravel()
    ids = sorted(int(v) for v in np.unique(flat) if v > 0)
    masks = {i: np.zeros(ldd.size, dtype=bool) for i in ids}
    down, order = drainage_order(ldd)
    passed = {}                                     # cell -> stations at or downstream of it (shared tuples)
    for cell in order:
        below = () if down[cell] == cell else passed[int(down[cell])]
        passed[cell] = ((int(flat[cell]),) + below) if flat[cell] > 0 else below
        for station_id in passed[cell]:
            masks[station_id][cell] = True
    return {i: mask.reshape(ldd.shape) for i, mask in masks.items()}


def station_labels(ldd, station):
    """First station at or downstream of every model cell (0 = none, -1 outside the model)."""
    flat = station.ravel()
    labels = np.full(ldd.size, -1, dtype=np.int64)
    down, order = drainage_order(ldd)
    for cell in order:
        if flat[cell] > 0:
            labels[cell] = int(flat[cell])
        else:
            labels[cell] = 0 if down[cell] == cell else labels[down[cell]]
    return labels.reshape(ldd.shape)


def exclusive_geometries(geometries):
    """Part of each basin polygon that belongs to no basin nested inside it.

    Basin j is nested in basin i when it is smaller and mostly inside it. A
    cell is owned by the basin whose exclusive part it overlaps most, i.e. by
    the innermost station its polygon part drains to.
    """
    exclusive = []
    for i, geom in enumerate(geometries):
        inner = [other for j, other in enumerate(geometries)
                 if j != i and other.area < geom.area and other.intersection(geom).area >= 0.5 * other.area]
        exclusive.append(geom.difference(unary_union(inner)) if inner else geom)
    return exclusive


def fine_exit_targets(idxs_ds, upstream_area, fine_shape, factor, cells):
    """{(row, col): [coarse cells, best first]} that the fine network of a coarse cell drains to.

    For every fine cell of the coarse cell whose downstream fine cell lies in
    another coarse cell, that coarse cell is a target, ranked by the upstream
    area of the leaving fine cell (the IHU outlet-pixel idea). Fine pits and
    masked cells give no target.
    """
    rows, cols = fine_shape
    down = np.asarray(idxs_ds).reshape(-1)
    area = np.asarray(upstream_area, dtype=float).reshape(-1)
    size = rows * cols
    targets = {}
    for r, c in cells:
        rr, cc = np.meshgrid(np.arange(r * factor, (r + 1) * factor), np.arange(c * factor, (c + 1) * factor),
                             indexing="ij")
        best = {}
        for index in (rr * cols + cc).ravel():
            nxt = int(down[index])
            # Outside the fine network (pyflwdir marks it with -1, other engines with a huge index) or a fine pit.
            if nxt < 0 or nxt >= size or nxt == index:
                continue
            target = (nxt // cols // factor, nxt % cols // factor)
            if target == (r, c):
                continue
            best[target] = max(best.get(target, -np.inf), float(area[index]))
        targets[(int(r), int(c))] = [cell for cell, _ in sorted(best.items(), key=lambda item: (-item[1], item[0]))]
    return targets


def _cell_box(transform, r, c):
    x, y = transform * (int(c), int(r))
    return box(x, y + transform.e, x + transform.a, y)


def bridge_path(sources, mask, blocked, accept):
    """Shortest 8-neighbour path from one of ``sources`` to a model cell that ``accept`` takes.

    The path runs over cells outside the model (``mask`` False) that are not
    ``blocked``; it ends in the first model cell with ``accept(cell)`` True.
    Returns [source, bridge cell, ..., model cell] or None. Deterministic:
    breadth first from the sorted sources, edge neighbours before diagonal ones.
    """
    rows, cols = mask.shape
    parent = {cell: None for cell in sorted(sources)}
    frontier = sorted(sources)
    while frontier:
        following = []
        for cell in frontier:
            for dr, dc in BRIDGE_STEPS:
                nxt = (cell[0] + dr, cell[1] + dc)
                if not (0 <= nxt[0] < rows and 0 <= nxt[1] < cols) or nxt in parent:
                    continue
                if mask[nxt]:
                    if not accept(nxt):
                        continue
                    path = [nxt, cell]
                    while parent[path[-1]] is not None:
                        path.append(parent[path[-1]])
                    return path[::-1]
                if nxt in blocked:
                    continue
                parent[nxt] = cell
                following.append(nxt)
        frontier = following
    return None


def extend_clone(ldd, mask, station, geometries, transform, fine_targets=None, coverage=None):
    """Add every cell overlapping the basin polygons to the model; returns (ldd, mask, diagnostics).

    geometries: basin polygons in station order; fine_targets: optional cells -> {cell: [preferred downstream]}.
    Rule of each added cell: fine_flow, fine_flow_secondary / geometry, relaxed_subbasin, or via_bridge over
    bridge cells for a detached polygon part.
    """
    if coverage is None:
        from .ihu_routing import coverage_fraction as coverage
    ldd = np.array(ldd, copy=True)
    mask = np.array(mask, dtype=bool, copy=True)
    rows, cols = ldd.shape
    cell_area = abs(transform.a * transform.e)
    union = unary_union(list(geometries))
    f_union = np.clip(coverage(union, ldd.shape, transform), 0.0, 1.0)
    polygon_area = float(union.area)
    covered = float(f_union.sum()) * cell_area
    if polygon_area <= 0 or abs(covered / polygon_area - 1.0) > BOX_AREA_TOLERANCE:
        raise CloneCoverError(
            f"The model box holds {covered / 1e6:.3f} km2 of the {polygon_area / 1e6:.3f} km2 basin polygon; "
            "the box must contain the whole polygon before the clone can cover it.")
    overlap = f_union * cell_area > MIN_OVERLAP_M2
    pending = {(int(r), int(c)) for r, c in np.argwhere(overlap & ~mask)}
    candidates = sorted(pending)
    labels = station_labels(ldd, station)

    exclusive = exclusive_geometries(geometries)
    pieces, owners = {}, {}
    for cell in candidates:
        cell_box = _cell_box(transform, *cell)
        pieces[cell] = union.intersection(cell_box)
        areas = [part.intersection(cell_box).area for part in exclusive]
        owners[cell] = int(np.argmax(areas)) + 1
    targets = fine_targets(candidates) if (fine_targets and candidates) else {}

    thin_grid = (f_union <= THIN_FRACTION)

    def thin(cell):
        """A model cell too thin to take redistributed snow (bridge cells carry BRIDGE_FRACTION and are not)."""
        return bool(thin_grid[cell]) and cell not in bridge_set

    def neighbours(cell, strict):
        found = []
        for (dr, dc) in OFFSET_TO_LDD:
            nr, nc = cell[0] + dr, cell[1] + dc
            if 0 <= nr < rows and 0 <= nc < cols and mask[nr, nc] and (not strict or labels[nr, nc] == owners[cell]):
                found.append((nr, nc))
        # Thin cells only when nothing else is there.
        return [option for option in found if not thin(option)] or found

    def geometric_choice(cell, options):
        piece = pieces[cell]
        centroid = piece.centroid if not piece.is_empty else _cell_box(transform, *cell).centroid

        def score(option):
            other = _cell_box(transform, *option)
            return (-piece.intersection(other).length, centroid.distance(other.centroid), option)
        return min(options, key=score)

    added = []
    bridge_set = set()

    def attach(cell, target, rule, layer, station_id=None):
        ldd[cell] = OFFSET_TO_LDD[(target[0] - cell[0], target[1] - cell[1])]
        bridge = rule == "bridge"
        added.append(dict(row=cell[0], col=cell[1],
                          f=max(float(f_union[cell]), BRIDGE_FRACTION) if bridge else float(f_union[cell]),
                          station_id=int(labels[target]) if station_id is None else int(station_id),
                          owner_station_id=owners[cell], to_row=target[0], to_col=target[1], rule=rule, layer=layer,
                          bridge=bridge))

    def build_bridge(layer):
        """Connect the detached polygon cell nearest to the model; True when a path was added."""
        best = None
        for owner in sorted({owners[cell] for cell in pending}):
            sources = [cell for cell in pending if owners[cell] == owner]
            path = bridge_path(sources, mask, pending, lambda cell, owner=owner: labels[cell] == owner)
            if path and (best is None or len(path) < len(best)):
                best = path
        if best is None:
            # No sub-basin of an owner can be reached around the model: any model cell (counted as relaxed).
            best = bridge_path(sorted(pending), mask, pending, lambda cell: True)
        if best is None:
            return False
        station_id = int(labels[best[-1]])
        for cell in best[1:-1]:
            owners[cell] = station_id
        for index, cell in enumerate(best[:-1]):
            attach(cell, best[index + 1], "via_bridge" if index == 0 else "bridge", layer, station_id)
        for cell in best[:-1]:
            mask[cell] = True
            labels[cell] = station_id
            pending.discard(cell)
        bridge_set.update(best[1:-1])
        return True

    def commit(batch):
        # Directions were chosen against the model before this batch; only now do the cells join it.
        for cell, target in batch:
            mask[cell] = True
            labels[cell] = labels[target]
            pending.discard(cell)

    layer = 0
    while pending:
        layer += 1
        # 1. Fine-network outlet of the polygon part, inside the owning sub-basin.
        batch = []
        for cell in sorted(pending):
            preferred = targets.get(cell, [])
            if preferred and preferred[0] in neighbours(cell, strict=True):
                attach(cell, preferred[0], "fine_flow", layer)
                batch.append((cell, preferred[0]))
        if batch:
            commit(batch)
            continue
        # 2. One ring of cells next to their own sub-basin.
        ring = {cell: neighbours(cell, strict=True) for cell in sorted(pending)}
        ring = {cell: options for cell, options in ring.items() if options}
        rule = None
        if not ring:
            # 3. No cell touches its own sub-basin: accept any model neighbour (reported).
            ring = {cell: neighbours(cell, strict=False) for cell in sorted(pending)}
            ring = {cell: options for cell, options in ring.items() if options}
            rule = "relaxed_subbasin"
        if not ring:
            # 4. A detached polygon part: bridge cells along the shortest path to the model.
            if not build_bridge(layer):
                break
            continue
        # A cell whose fine outlet is another cell of this ring (same owner) waits for it.
        waiting = {cell for cell in ring
                   if targets.get(cell) and targets[cell][0] in ring and targets[cell][0] != cell
                   and owners[targets[cell][0]] == owners[cell] and not thin(targets[cell][0])}
        if len(waiting) == len(ring):
            waiting = set()
        for cell, options in ring.items():
            if cell in waiting:
                continue
            ranked = [target for target in targets.get(cell, []) if target in options]
            if ranked:
                attach(cell, ranked[0], rule or "fine_flow_secondary", layer)
                batch.append((cell, ranked[0]))
            else:
                choice = geometric_choice(cell, options)
                attach(cell, choice, rule or "geometry", layer)
                batch.append((cell, choice))
        commit(batch)

    unreachable = sorted(pending)
    if unreachable:
        raise CloneCoverError(
            f"Clone cover could not connect {len(unreachable)} polygon cell(s) (row, col) "
            f"{cells_text(unreachable)} to the model ({len(added)} cell(s) added, grid {rows} x {cols}).")
    per_station = {}
    for item in added:
        entry = per_station.setdefault(str(item["station_id"]), dict(added_cells=0, added_area_km2=0.0))
        entry["added_cells"] += 1
        entry["added_area_km2"] += item["f"] * cell_area / 1e6
    # A relaxed cell drains to another station than the one its polygon part belongs to.
    relaxed = [item for item in added
               if item["rule"] == "relaxed_subbasin" or (not item["bridge"] and item["station_id"] != item["owner_station_id"])]
    bridges = [item for item in added if item["bridge"]]
    # What the bridge cells add to the f-weighted model area beyond their (sub-threshold) polygon overlap.
    bridge_area = float(sum(item["f"] - float(f_union[item["row"], item["col"]]) for item in bridges)) * cell_area
    polygon_in_model = float(f_union[mask].sum()) * cell_area
    if abs(polygon_in_model / polygon_area - 1.0) > BOX_AREA_TOLERANCE:
        outside = np.argwhere(overlap & ~mask)
        raise CloneCoverError(
            f"Clone cover holds {polygon_in_model / 1e6:.6f} km2 of the {polygon_area / 1e6:.6f} km2 basin polygon "
            f"after adding {len(added)} cell(s); polygon cells outside the model (row, col): {cells_text(outside)}.")
    polygon_added = float(sum(float(f_union[item["row"], item["col"]]) for item in added)) * cell_area
    diagnostics = dict(
        version=VERSION,
        polygon_area_km2=polygon_area / 1e6,
        clone_cells_before=int(np.count_nonzero(mask)) - len(added),
        effective_area_before_km2=(polygon_in_model - polygon_added) / 1e6,
        candidate_cells=len(candidates),
        added_cells=len(added),
        # Polygon area of the added cells; effective_area_after = before + added + bridge area.
        added_area_km2=polygon_added / 1e6,
        effective_area_after_km2=(polygon_in_model + bridge_area) / 1e6,
        bridge_cells=len(bridges),
        bridge_fraction=BRIDGE_FRACTION,
        bridge_area_km2=bridge_area / 1e6,
        bridge=[dict(row=item["row"], col=item["col"], f=item["f"]) for item in bridges],
        # Added cells whose downstream cell is too thin (f <= THIN_FRACTION) to take their redistributed snow.
        snow_blocked_cells=sum(1 for item in added if thin((item["to_row"], item["to_col"]))),
        unreachable_cells=len(unreachable),
        unreachable_area_km2=float(sum(f_union[cell] for cell in unreachable)) * cell_area / 1e6,
        unreachable=[dict(row=r, col=c, f=float(f_union[r, c])) for r, c in unreachable],
        relaxed_subbasin_cells=len(relaxed),
        rules={rule: sum(1 for item in added if item["rule"] == rule)
               for rule in sorted({item["rule"] for item in added})},
        per_station=per_station,
        cells=added,
    )
    return ldd, mask, diagnostics


def verify_extension(old_ldd, old_mask, new_ldd, new_mask, station, diagnostics):
    """{station id: new catchment}; CloneCoverError unless the extension only adds leaf cells to the network.

    Checks: no cycle, pits, existing directions and stations unchanged, each catchment = old one plus its added
    cells, every added cell drains to a station, no polygon cell left out.
    """
    old_mask = np.asarray(old_mask, dtype=bool)
    new_mask = np.asarray(new_mask, dtype=bool)
    removed = old_mask & ~new_mask
    if removed.any():
        raise CloneCoverError(f"Clone cover removed {int(removed.sum())} model cell(s) (row, col): {cells_text(removed)}.")
    differ = (new_ldd != LDD_MV) != new_mask
    if differ.any():
        raise CloneCoverError("Clone cover LDD and clone mask differ in cell(s) (row, col): " + cells_text(differ) + ".")
    changed = old_mask & (new_ldd != old_ldd)
    if changed.any():
        r, c = (int(v) for v in np.argwhere(changed)[0])
        raise CloneCoverError(
            f"Clone cover changed an existing flow direction in {int(changed.sum())} cell(s) (row, col): "
            f"{cells_text(changed)}; first: LDD {int(old_ldd[r, c])} -> {int(new_ldd[r, c])}.")
    pits = (new_ldd == 5) != (old_ldd == 5)
    if pits.any():
        raise CloneCoverError("Clone cover changed the pits of the network in cell(s) (row, col): " + cells_text(pits) + ".")
    if diagnostics.get("unreachable_cells") or diagnostics.get("unreachable"):
        raise CloneCoverError(
            "Clone cover left polygon cell(s) out of the model (row, col): "
            + cells_text([(i["row"], i["col"]) for i in diagnostics.get("unreachable", [])]) + ".")
    added_cells = {(item["row"], item["col"]) for item in diagnostics["cells"]}
    actual = {(int(r), int(c)) for r, c in np.argwhere(new_mask & ~old_mask)}
    if added_cells != actual:
        raise CloneCoverError(
            "Clone cover diagnostics do not list exactly the added cells: not listed (row, col) "
            f"{cells_text(sorted(actual - added_cells)) or '-'}; listed but not added "
            f"{cells_text(sorted(added_cells - actual)) or '-'}.")
    before = station_catchments(old_ldd, station)  # also proves the old network acyclic
    after = station_catchments(new_ldd, station)   # raises on a cycle
    labels = station_labels(new_ldd, station)
    for item in diagnostics["cells"]:
        found = int(labels[item["row"], item["col"]])
        if found != item["station_id"]:
            raise CloneCoverError(
                f"Clone cover diagnostics name station {item['station_id']} for the added cell (row, col) "
                f"({item['row']}, {item['col']}), but it drains to station {found}.")
        if found <= 0:
            raise CloneCoverError(
                f"The added cell (row, col) ({item['row']}, {item['col']}) drains to no station.")
    for station_id, old in before.items():
        new = after[station_id]
        if np.any(old & ~new):
            raise CloneCoverError(f"Clone cover shrank the catchment of station {station_id}; cells lost (row, col): "
                                  f"{cells_text(old & ~new)}.")
        if np.any(new & ~old & old_mask):
            raise CloneCoverError(f"Clone cover moved existing cells into the catchment of station {station_id} "
                                  f"(row, col): {cells_text(new & ~old & old_mask)}.")
    return after


def summary_line(diagnostics):
    return (f"Clone cover: {diagnostics['added_cells']} cell(s) added ({diagnostics['added_area_km2']:.3f} km2 of polygon), "
            f"f-weighted area {diagnostics['effective_area_before_km2']:,.3f} -> {diagnostics['effective_area_after_km2']:,.3f} km2 "
            f"(polygon {diagnostics['polygon_area_km2']:,.3f} km2); bridge cells to detached polygon parts: "
            f"{diagnostics.get('bridge_cells', 0)} ({diagnostics.get('bridge_area_km2', 0.0):.6f} km2 with f = {BRIDGE_FRACTION:g}); "
            f"rules {diagnostics['rules']}")


def bridge_cells(quality_path):
    """[(row, col)] of the bridge cells recorded in flow_direction_quality.json ([] without a clone cover)."""
    if not (quality_path and os.path.exists(quality_path)):
        return []
    try:
        block = json.loads(Path(quality_path).read_text(encoding="utf-8")).get("clone_cover") or {}
    except (OSError, ValueError):
        return []
    return [(int(item["row"]), int(item["col"])) for item in block.get("bridge", [])]


def record_elevations(quality_path, dem_path):
    """Add the model elevation of every added cell to the clone_cover block; the block, or None when absent."""
    import rasterio as rio

    if not (quality_path and os.path.exists(quality_path) and os.path.exists(dem_path)):
        return None
    path = Path(quality_path)
    quality = json.loads(path.read_text(encoding="utf-8"))
    block = quality.get("clone_cover")
    if not block:
        return None
    with rio.open(dem_path) as src:
        dem = src.read(1).astype(float)
    if block["cells"] and max(max(i["row"] for i in block["cells"]) - dem.shape[0] + 1,
                              max(i["col"] for i in block["cells"]) - dem.shape[1] + 1) > 0:
        raise CloneCoverError(f"{dem_path} is smaller than the routing grid of the clone cover.")
    weights, heights = [], []
    for item in block["cells"]:
        item["elevation_m"] = float(dem[item["row"], item["col"]])
        weights.append(item["f"])
        heights.append(item["elevation_m"])
    if heights:
        block["added_elevation_min_m"] = float(min(heights))
        block["added_elevation_max_m"] = float(max(heights))
        block["added_elevation_f_weighted_mean_m"] = (
            float(np.average(heights, weights=weights)) if sum(weights) > 0 else None)
    path.write_text(json.dumps(quality, indent=2), encoding="utf-8")
    return block
