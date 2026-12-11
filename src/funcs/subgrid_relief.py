"""Sub-grid elevation spread of each model cell, used for a reference sub-grid snow cover."""
import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject

# Sub-cell size [m] of the elevation spread, about the MODIS SCF pixel (500 m).
TARGET_SUBCELL_M = 500.0


def subcell_factor(cell_size_m: float, target_m: float = TARGET_SUBCELL_M) -> int:
    """Number of sub-cells per model cell edge (at least 2 so a spread exists)."""
    return max(2, int(round(abs(float(cell_size_m)) / target_m)))


def cell_elevation_std(high_dem: str, model_dem_tif: str, factor: int | None = None) -> np.ndarray:
    """Standard deviation [m] of the factor x factor sub-cell mean elevations of every model cell; NaN without data."""
    with rasterio.open(model_dem_tif) as model:
        transform, crs, (rows, cols) = model.transform, model.crs, model.shape
    factor = factor or subcell_factor(transform.a)
    fine = np.full((rows * factor, cols * factor), np.nan, dtype="float64")
    with rasterio.open(high_dem) as src:
        reproject(
            rasterio.band(src, 1),
            fine,
            src_nodata=src.nodata,
            dst_transform=transform * transform.scale(1.0 / factor, 1.0 / factor),
            dst_crs=crs,
            dst_nodata=np.nan,
            resampling=Resampling.average,
        )
    fine[fine < -500] = np.nan  # ocean / fill values
    blocks = fine.reshape(rows, factor, cols, factor).transpose(0, 2, 1, 3).reshape(rows, cols, factor * factor)
    with np.errstate(invalid="ignore"), np.testing.suppress_warnings() as sup:
        sup.filter(RuntimeWarning)
        std = np.nanstd(blocks, axis=2)
    return std


def write_cell_elevation_std(high_dem: str, model_dem_tif: str, out_tif: str, factor: int | None = None) -> str:
    """Write cell_elevation_std as a GeoTIFF on the model grid (nodata -9999)."""
    std = cell_elevation_std(high_dem, model_dem_tif, factor)
    with rasterio.open(model_dem_tif) as model:
        profile = model.profile.copy()
    profile.update(dtype="float32", count=1, nodata=-9999.0, compress="lzw")
    with rasterio.open(out_tif, "w", **profile) as dst:
        dst.write(np.where(np.isfinite(std), std, -9999.0).astype("float32"), 1)
    return out_tif
