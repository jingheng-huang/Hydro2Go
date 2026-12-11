"""Depression-filling statistics of a DEM catchment (descriptive only)."""
import numpy as np
from numba import njit


@njit(cache=True)
def _downstream_maximum(idxs_ds, sequence, depth, basin):
    """Largest fill depth on the flow path from each cell to the outlet."""
    result = depth.copy()
    for i in sequence:  # downstream to upstream
        j = idxs_ds[i]
        if i != j and 0 <= j < basin.size and basin[i] and basin[j]:
            result[i] = max(result[i], result[j])
    return result


def conditioning_summary(flow, elevation, filled, basin, cell_area_m2):
    """Fill depth [m] and the area filled or draining through fills deeper than 1, 5 and 10 m [km2]."""
    basin = np.asarray(basin, dtype=bool)
    elevation = np.asarray(elevation)
    filled = np.asarray(filled)
    if elevation.shape != basin.shape or filled.shape != basin.shape:
        raise ValueError('Elevation, filled surface and basin shapes must match.')
    if basin.size != flow.size or not basin.any():
        raise ValueError('A nonempty basin matching the flow grid is required.')
    if not np.isfinite(cell_area_m2) or cell_area_m2 <= 0:
        raise ValueError('Finite positive projected cell area required.')
    depth = np.maximum(filled - elevation, 0.)
    if not np.isfinite(depth[basin]).all():
        raise ValueError('Nonfinite conditioning depth inside basin.')
    depth = np.where(basin, depth, 0.).ravel()
    downstream = _downstream_maximum(flow.idxs_ds, flow.idxs_seq,
                                    depth, basin.ravel())
    depths = depth[basin.ravel()]
    routes = downstream[basin.ravel()]
    bands = []
    for threshold in (1., 5., 10.):
        bands.append(dict(depth_exceeds_m=threshold,
                          filled_area_km2=float((depths > threshold).sum()*cell_area_m2/1e6),
                          dependent_area_km2=float((routes > threshold).sum()*cell_area_m2/1e6),
                          dependent_fraction=float((routes > threshold).mean())))
    return dict(max_fill_depth_m=float(depths.max()), bands=bands,
                interpretation='descriptive_only_not_a_boundary_validity_test')
