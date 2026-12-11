"""Elevation bands: equal cell counts for the forcing bands, equal weight (non-glacier area) for the SCF bands."""

from __future__ import annotations

import math


def calculate_elevation_bands(dem_file, num_bands, min_value=None, max_value=None):
    """(lower_bounds, upper_bounds) [m] of num_bands bands with about equal cell counts of a DEM file."""
    import numpy as np
    from osgeo import gdal
    gdal.UseExceptions()
    try:
        ds = gdal.Open(dem_file)
        if ds is None:
            raise ValueError(f"Could not open {dem_file}")
    except Exception as e:
        raise ValueError(f"Error opening DEM file: {e}") from e
    band = ds.GetRasterBand(1)
    data = band.ReadAsArray()
    no_data = band.GetNoDataValue()
    filtered_data = data.flatten()
    if no_data is not None:
        filtered_data = filtered_data[filtered_data != no_data]
    filtered_data = filtered_data[np.isfinite(filtered_data)]
    if min_value is not None:
        filtered_data = filtered_data[filtered_data >= min_value]
    if max_value is not None:
        filtered_data = filtered_data[filtered_data <= max_value]
    percentiles = np.percentile(filtered_data, np.linspace(0, 100, num_bands + 1))
    
    # Edges in cm; the outer edges are rounded outward so the lowest and highest cells stay inside a band.
    edges = [round(float(value), 2) for value in percentiles]
    edges[0] = math.floor(float(percentiles[0]) * 100.0) / 100.0
    edges[-1] = math.ceil(float(percentiles[-1]) * 100.0) / 100.0
    lower_bounds = []
    upper_bounds = []

    for i in range(len(edges) - 1):
        lower_bounds.append(edges[i])
        upper_bounds.append(edges[i + 1])
    ds = None
    return lower_bounds, upper_bounds


def _cm_edge_between(below, above):
    """Edge e with below < e <= above: the midpoint rounded to cm, else the next whole cm, else the midpoint."""
    middle = 0.5 * (below + above)
    for candidate in (round(middle, 2), (math.floor(below * 100.0) + 1) / 100.0):
        if below < candidate <= above:
            return float(candidate)
    return float(middle)


def weighted_elevation_bands(values, weights, num_bands):
    """(lower_bounds, upper_bounds) [m] of num_bands elevation bands holding equal shares of weights.

    Cells with a finite elevation and weight > 0 place the edges; equal elevations share a band. Inner edge k lies
    between the distinct elevations where the cumulative weight share is closest to k/N (rounded to cm when it
    fits); the outer edges are the minimum and maximum elevation rounded outward. ValueError when a band would
    hold no weight.
    """
    import numpy as np

    num_bands = int(num_bands)
    if num_bands < 1:
        raise ValueError(f"The number of elevation bands must be at least 1, got {num_bands}.")
    values = np.asarray(values, dtype=float).ravel()
    weights = np.asarray(weights, dtype=float).ravel()
    if values.shape != weights.shape:
        raise ValueError(f"values and weights differ in size ({values.size} vs {weights.size}).")
    finite = np.isfinite(values)
    if np.any(finite & ~np.isfinite(weights)) or np.any(weights[finite & np.isfinite(weights)] < 0):
        raise ValueError("Band weights must be finite and >= 0 for every cell with an elevation.")
    positive = finite & (weights > 0)
    if not positive.any():
        raise ValueError("No cell with an elevation has a positive weight (no non-glacier area); "
                         "elevation bands cannot be built.")

    distinct, group = np.unique(values[positive], return_inverse=True)
    group_weight = np.bincount(group, weights=weights[positive])
    share = np.cumsum(group_weight) / group_weight.sum()

    inner = []
    last_index = -1
    for k in range(1, num_bands):
        target = k / num_bands
        # crossing: first distinct elevation whose cumulative share reaches k/N.
        crossing = int(np.searchsorted(share, target - 1e-12, side="left"))
        before = share[crossing - 1] if crossing > 0 else 0.0
        if target - before < share[crossing] - target:
            nearest_first = (crossing - 1, crossing)   # crossing elevation starts the upper band
        else:
            nearest_first = (crossing, crossing - 1)   # crossing elevation stays in the lower band
        # The lower band of edge k ends at distinct elevation ``index``: after the
        # previous edge (band k not empty) and before the last elevation (band N not empty).
        valid = [index for index in nearest_first if last_index < index <= distinct.size - 2]
        if not valid:
            heaviest = float(group_weight.max() / group_weight.sum())
            raise ValueError(
                f"Band {k} of {num_bands} would hold no weight: the non-glacier area is too concentrated to split "
                f"into {num_bands} bands of equal area (the heaviest elevation holds {heaviest:.1%} of it, "
                f"{distinct.size} distinct elevation(s) carry weight). Lower statistic_bands_number "
                "(GEE_SNOW_ELEV_BANDS) or use a finer grid.")
        index = valid[0]
        inner.append(_cm_edge_between(float(distinct[index]), float(distinct[index + 1])))
        last_index = index

    low = math.floor(float(values[finite].min()) * 100.0) / 100.0
    high = math.ceil(float(values[finite].max()) * 100.0) / 100.0
    if inner and high <= inner[-1]:
        # The top edge equals the highest elevation: keep the top band a real interval.
        high = round(inner[-1] + 0.01, 2)
    edges = [low] + inner + [high]
    lower_bounds, upper_bounds = edges[:-1], edges[1:]

    band = assign_elevation_bands(values, lower_bounds, upper_bounds)
    band_weight = np.bincount(band[positive], weights=weights[positive], minlength=num_bands + 1)[1:]
    if np.any(band_weight <= 0):
        empty = [i + 1 for i, w in enumerate(band_weight) if w <= 0]
        raise ValueError(f"Elevation band(s) {empty} of {num_bands} hold no weight. Lower statistic_bands_number.")
    return lower_bounds, upper_bounds


def assign_elevation_bands(values, lower_bounds, upper_bounds):
    """Band 1..N of every value (lower edge inclusive, outer bands open-ended); 0 where the value is not finite."""
    import numpy as np

    lower_bounds = [float(v) for v in lower_bounds]
    upper_bounds = [float(v) for v in upper_bounds]
    if not lower_bounds or len(lower_bounds) != len(upper_bounds):
        raise ValueError("lower_bounds and upper_bounds must be non-empty lists of equal length.")
    values = np.asarray(values, dtype=float)
    inner = np.asarray(lower_bounds[1:], dtype=float)
    band = np.searchsorted(inner, values, side="right").astype(np.int64) + 1
    return np.where(np.isfinite(values), band, 0)
