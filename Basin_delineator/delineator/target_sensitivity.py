"""Sensitivity of the target-coverage outlet to the required coverage fraction (report only)."""
import numpy as np
from scipy.ndimage import binary_dilation


def coverage_sensitivity(flow, area, distance, valid, ice_free_search,
                         fraction, required, selected, transform, inverse):
    """Nearest eligible outlet per coverage threshold in the accepted window; never an accepted output."""
    thresholds = sorted(set([.90, .92, .94, .95, .96, .97, .99, float(required)]))
    cache, rows = {}, []
    for threshold in thresholds:
        ids = np.flatnonzero(ice_free_search & (fraction >= threshold - 1e-12))
        row = {'required_fraction': threshold}
        if not ids.size:
            row['status'] = 'no_candidate_in_final_window'
            rows.append(row)
            continue
        order = np.lexsort((ids, area.ravel()[ids], distance.ravel()[ids]))
        idx = int(ids[order[0]])
        if idx not in cache:
            mask = flow.basins(idxs=[idx]) > 0
            edge = bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())
            missing = bool((binary_dilation(mask, structure=np.ones((3, 3))) & ~valid).any())
            r, c = divmod(idx, area.shape[1])
            x, y = transform * (c + .5, r + .5)
            lon, lat = inverse.transform(x, y)
            cache[idx] = dict(outlet=[float(lon), float(lat)],
                              area_km2=float(mask.sum() * abs(transform.determinant) / 1e6),
                              target_fraction=float(fraction.ravel()[idx]),
                              distance_m=float(distance.ravel()[idx]),
                              touches_edge=edge, touches_nodata=missing,
                              is_selected_outlet=idx == selected,
                              window_stability_checked=idx == selected)
        row.update(status='candidate', **cache[idx])
        rows.append(row)
    return dict(method='sampled_nearest_eligible_coverage_v1',
                interpretation='sensitivity_only_not_alternative_boundary_acceptance',
                alternative_downstream_terminal_checked=False, rows=rows)
