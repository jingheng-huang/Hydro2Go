# Annual glacier area change per whole glacier ([GLACIER] glacier_area_method; row = the row-wise update in glacier.py).
#
# va_glacier: volume-area scaling of the whole glacier against its inventory state,
#   A_t = min(A_{t-1}, A_ref (V_t / V_ref)^(1 / 1.375)) (Bahr et al. 1997); the area is taken from the lowest rows.
# delta_h: the elevation-change pattern of Huss et al. (2010) as used by Huss and Hock (2015) and PyGEM,
#   dh = (h + a)^gamma + b (h + a) + c, h = (z_max - z) / (z_max - z_min), scaled to the glacier's volume loss;
#   a row loses its area when its thickness reaches 0, and the rest of its loss goes over the other rows.
#   A row that ran out of ice during the year loses its area first. A net gain thickens the other rows alike.
#   A glacier that ran out in every row keeps only the area its remaining snow covers at MIN_DEPTH.
# Area never grows, and the volume of every glacier is kept exactly in both methods.
import numpy as np

VA_EXPONENT = 1.375
MIN_DEPTH = 1.                                       # m w.e.
VA_GLACIER, DELTA_H = 1, 2
METHODS = {'va_glacier': VA_GLACIER, 'delta_h': DELTA_H}
#-a, b, c, gamma of Huss et al. (2010) by glacier area (km2): small < 5, medium 5-20, large > 20
DELTA_H_SMALL = (-0.30, 0.60, 0.09, 2.)
DELTA_H_MEDIUM = (-0.05, 0.19, 0.01, 4.)
DELTA_H_LARGE = (-0.02, 0.12, 0.00, 6.)


def delta_h_curve(h, area_km2):
    """Normalised thickness loss at normalised elevation h (0 = top, 1 = terminus; about 1 at the terminus), >= 0."""
    if area_km2 > 20.:
        a, b, c, gamma = DELTA_H_LARGE
    elif area_km2 >= 5.:
        a, b, c, gamma = DELTA_H_MEDIUM
    else:
        a, b, c, gamma = DELTA_H_SMALL
    value = np.abs(h + a) ** gamma * (1. if (h + a) >= 0. or gamma % 2. == 0. else -1.) + b * (h + a) + c
    return max(0., value)


def _va_glacier(rows, frac, volume, cell, frac_new, depth_new, a_ref, v_ref):
    area0 = 0.
    total = 0.
    for i in rows:
        area0 += frac[i] * cell[i]
        total += volume[i]
    if area0 <= 0. or total <= 0.:
        for i in rows:
            frac_new[i] = 0.
            depth_new[i] = 0.
        return
    target = area0
    if v_ref > 0. and a_ref > 0.:
        target = min(area0, a_ref * (total / v_ref) ** (1. / VA_EXPONENT))
    remove = area0 - target
    moved = 0.
    kept = np.zeros(rows.size)
    left = np.zeros(rows.size)
    for k in range(rows.size):                       # rows sorted by elevation: lowest first
        i = rows[k]
        area = frac[i] * cell[i]
        cut = min(area, remove)
        share = cut / area if area > 0. else 0.
        moved += volume[i] * share
        kept[k] = volume[i] - volume[i] * share
        left[k] = area - cut
        remove -= cut
    area1 = left.sum()
    if area1 <= 0.:                                  # A_ref (V / V_ref)^... so small that the rows are rounded away
        k = rows.size - 1
        i = rows[k]
        frac_new[i] = frac[i]
        depth_new[i] = total / (frac[i] * cell[i])
        for j in range(k):
            frac_new[rows[j]] = 0.
            depth_new[rows[j]] = 0.
        return
    for k in range(rows.size):
        i = rows[k]
        if left[k] > 0.:
            frac_new[i] = left[k] / cell[i]
            depth_new[i] = (kept[k] + moved * left[k] / area1) / left[k]
        else:
            frac_new[i] = 0.
            depth_new[i] = 0.


def _delta_h(rows, frac, depth0, ice_end, volume, glac_h, cell, frac_new, depth_new, a_ref):
    area0 = 0.
    area1 = 0.
    v0 = 0.
    total = 0.
    for i in rows:
        area = frac[i] * cell[i]
        area0 += area
        total += volume[i]
        if ice_end[i] > 0.:
            area1 += area
            v0 += area * depth0[i]
    if area0 <= 0. or total <= 0.:
        for i in rows:
            frac_new[i] = 0.
            depth_new[i] = 0.
        return
    if area1 <= 0.:                                  # every row ran out: only the snow of the year is left
        depth = max(total / area0, MIN_DEPTH)
        share = total / (area0 * depth)
        for i in rows:
            frac_new[i] = frac[i] * share
            depth_new[i] = depth
        return
    if total >= v0:                                  # net gain: the same thickening on every row that keeps ice
        gain = (total - v0) / area1
        for i in rows:
            if ice_end[i] > 0.:
                frac_new[i] = frac[i]
                depth_new[i] = depth0[i] + gain
            else:
                frac_new[i] = 0.
                depth_new[i] = 0.
        return
    area_ref_km2 = a_ref / 1.e6
    thick = np.array([depth0[i] for i in rows])
    area = np.array([frac[i] * cell[i] for i in rows])
    alive = np.array([frac[i] > 0. and ice_end[i] > 0. for i in rows])
    deficit = v0 - total
    for _ in range(rows.size + 1):
        if deficit <= 1e-9 * v0 or not alive.any():
            break
        zs = np.array([glac_h[rows[k]] for k in range(rows.size) if alive[k]])
        zmax, zmin = zs.max(), zs.min()
        pattern = np.zeros(rows.size)
        weight = 0.
        for k in range(rows.size):
            if alive[k]:
                h = (zmax - glac_h[rows[k]]) / (zmax - zmin) if zmax > zmin else 1.
                pattern[k] = delta_h_curve(h, area_ref_km2)
                weight += area[k] * pattern[k]
        if weight <= 0.:
            pattern[alive] = 1.
            weight = area[alive].sum()
        scale = deficit / weight
        deficit = 0.
        for k in range(rows.size):
            if alive[k]:
                new = thick[k] - scale * pattern[k]
                if new <= 0.:
                    deficit += -new * area[k]        # what this row could not lose goes over the others
                    thick[k] = 0.
                    alive[k] = False
                else:
                    thick[k] = new
    for k in range(rows.size):
        i = rows[k]
        frac_new[i] = frac[i] if alive[k] else 0.
        depth_new[i] = thick[k] if alive[k] else 0.


def _update(method, order, starts, frac, depth0, ice_end, volume, glac_h, cell, a_ref, v_ref):
    frac_new = frac.copy()
    depth_new = np.zeros(frac.size)
    for g in range(starts.size - 1):
        rows = order[starts[g]:starts[g + 1]]
        if method == VA_GLACIER:
            _va_glacier(rows, frac, volume, cell, frac_new, depth_new, a_ref[g], v_ref[g])
        else:
            _delta_h(rows, frac, depth0, ice_end, volume, glac_h, cell, frac_new, depth_new, a_ref[g])
    return frac_new, depth_new


def area_update(method, glac_id, frac, depth0, ice_end, volume, glac_h, cell, frac_ref, depth_ref):
    """(new glacier fraction, new ice depth [m w.e.]) of every row.

    volume [m3 w.e.]: ice and snow of the row after the year (>= 0); depth0 [m w.e.]: ice depth at the start of the
    year; ice_end [m w.e.]: ice depth now, without the snow; cell [m2]; frac_ref, depth_ref [m w.e.]: the inventory
    state of the row."""
    as_float = lambda values: np.asarray(values, dtype=float)  # noqa: E731
    frac, depth0, ice_end, volume, glac_h, cell = map(as_float, (frac, depth0, ice_end, volume, glac_h, cell))
    _, group = np.unique(np.asarray(glac_id), return_inverse=True)
    order = np.lexsort((glac_h, group)).astype(np.int64)
    counts = np.bincount(group)
    starts = np.concatenate(([0], np.cumsum(counts))).astype(np.int64)
    a_ref = np.bincount(group, weights=as_float(frac_ref) * cell)
    v_ref = np.bincount(group, weights=as_float(frac_ref) * as_float(depth_ref) * cell)
    return _update(METHODS[method], order, starts, frac, depth0, ice_end, np.maximum(volume, 0.), glac_h, cell, a_ref, v_ref)
