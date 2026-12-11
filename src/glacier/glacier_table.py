"""Glacier table (glacier.csv) of a SPHY model."""

from __future__ import annotations

import numpy as np
import pandas as pd
from mother_template.sphymodel.utilities.glacier_elevation_validation import (
    require_valid_elevations, validate_glacier_table_elevations,
)


MIN_ICE_DEPTH_FALLBACK_M_WE = 0.5  # [m w.e.]
ICE_DENSITY = 0.9  # ice / water density [-] (900 / 1000 kg m-3): m ice -> m w.e.


def model_ids_from_clone(clone, nodata=-9999):
    """Assign stable row-major IDs only to valid Boolean clone cells."""
    values = np.ma.asarray(clone)
    valid = (~np.ma.getmaskarray(values)) & (np.ma.getdata(values) == 1)
    ids = np.arange(1, values.size + 1, dtype=float).reshape(values.shape)
    return np.where(valid, ids, nodata)


def aggregate_glacier_cells(pair_df, num_of_high_cells, mod_h=None, basin_pixels=None, basin_fraction=None):
    """Per-(MOD_ID, GLAC_ID, DEBRIS) glacier statistics from the high-resolution glacier pixels.

    pair_df: one row per pixel with MOD_ID, GLAC_ID, GLAC_H [m], ICE_DEPTH [m ice] and DEBRIS_MASK (0/1).
    Without basin clipping FRAC_GLAC is relative to the whole cell (num_of_high_cells pixels). With
    clipping (basin_pixels: MOD_ID -> in-basin pixels, basin_fraction: MOD_ID -> f) it is relative to
    the in-basin pixels, BASIN_FRAC = f is added and cells without a finite f > 0 are dropped.
    """
    frame = pair_df.assign(
        DEBRIS=(pd.to_numeric(pair_df['DEBRIS_MASK'], errors='coerce').fillna(0) > 0).astype(int)
    )
    require_valid_elevations(frame['GLAC_H'], 'Glacier DEM pixels', frame['MOD_ID'], frame['GLAC_ID'])
    stats = frame.groupby(['MOD_ID', 'GLAC_ID', 'DEBRIS'], as_index=False).agg(
        GLAC_H=('GLAC_H', 'mean'),
        ICE_DEPTH=('ICE_DEPTH', 'mean'),
        PIXEL_COUNT=('GLAC_ID', 'size'),
    )
    stats['MOD_H'] = stats['MOD_ID'].map(dict(mod_h) if mod_h is not None else {})
    if mod_h is not None:
        require_valid_elevations(stats['MOD_H'], 'Model DEM elevations', stats['MOD_ID'], stats['GLAC_ID'])
    # Ice thickness [m ice] -> water-equivalent depth [m w.e.] (900 / 1000 kg m-3).
    stats['ICE_DEPTH'] = stats['ICE_DEPTH'] * ICE_DENSITY
    if basin_pixels is None:
        stats['FRAC_GLAC'] = stats['PIXEL_COUNT'] / num_of_high_cells
    else:
        if basin_fraction is None:
            raise ValueError('basin_fraction is required together with basin_pixels.')
        fraction = pd.to_numeric(stats['MOD_ID'].map(dict(basin_fraction)), errors='coerce')
        pixels = pd.to_numeric(stats['MOD_ID'].map(dict(basin_pixels)), errors='coerce')
        keep = np.isfinite(fraction) & (fraction > 0) & np.isfinite(pixels) & (pixels > 0)
        stats = stats.loc[keep].copy()
        pixels = pixels[keep]
        stats['FRAC_GLAC'] = stats['PIXEL_COUNT'] / pixels
        stats['BASIN_FRAC'] = fraction[keep].astype(float).clip(upper=1.0)
        stats = stats.reset_index(drop=True)
    return stats.drop(columns=['PIXEL_COUNT'])


def _ice_depth_fallback(depths: pd.Series) -> float:
    numeric = pd.to_numeric(depths, errors="coerce")
    valid = numeric[np.isfinite(numeric) & (numeric > 0)]
    if valid.empty:
        return MIN_ICE_DEPTH_FALLBACK_M_WE
    return max(MIN_ICE_DEPTH_FALLBACK_M_WE, float(valid.median()))


def finalize_glacier_result_table(stat_table: pd.DataFrame) -> pd.DataFrame:
    """glacier.csv table of the aggregate_glacier_cells rows: invalid ICE_DEPTH filled, U_ID numbered."""
    result_df = stat_table.dropna(subset=["GLAC_ID"]).copy()

    result_df["ICE_DEPTH"] = pd.to_numeric(result_df["ICE_DEPTH"], errors="coerce")
    fallback_depth = _ice_depth_fallback(result_df["ICE_DEPTH"])
    invalid_depth = ~np.isfinite(result_df["ICE_DEPTH"]) | (result_df["ICE_DEPTH"] <= 0)
    if invalid_depth.any():
        print(
            "Warning: replacing {} invalid glacier ICE_DEPTH value(s) with {:.3f} m w.e.".format(
                int(invalid_depth.sum()),
                fallback_depth,
            )
        )
        result_df.loc[invalid_depth, "ICE_DEPTH"] = fallback_depth

    result_df = result_df[pd.to_numeric(result_df["FRAC_GLAC"], errors="coerce").fillna(0) > 0].copy()
    validate_glacier_table_elevations(result_df, 'Generated glacier.csv')

    for col in ["MOD_ID", "GLAC_ID", "DEBRIS"]:
        result_df[col] = pd.to_numeric(result_df[col], errors="raise").astype(int)
    has_basin_frac = "BASIN_FRAC" in result_df.columns
    float_cols = ["MOD_H", "GLAC_H", "FRAC_GLAC", "ICE_DEPTH"] + (["BASIN_FRAC"] if has_basin_frac else [])
    for col in float_cols:
        result_df[col] = pd.to_numeric(result_df[col], errors="raise").astype(float)

    result_df = result_df.sort_values(["MOD_ID", "GLAC_ID", "DEBRIS"], kind="mergesort")
    result_df["U_ID"] = np.arange(1, len(result_df) + 1, dtype=int)
    result = result_df[
        ["U_ID", "MOD_ID", "GLAC_ID", "MOD_H", "GLAC_H", "DEBRIS", "FRAC_GLAC", "ICE_DEPTH"]
        + (["BASIN_FRAC"] if has_basin_frac else [])
    ]
    return result.reset_index(drop=True)
