"""Native MODIS sinusoidal pixel zones of the SCF observation (no Earth Engine here).

The observed SCF of band i averages the native MODIS 500 m pixels whose centre lies inside the
SCF domain (input/basin_polygon.shp, or the clone cells without basin weighting), outside the RGI
outlines (non-glacier SCF only) and inside a clone cell with scf_bands == i and a positive weight.
The SCF support (scf_bands.tif, scf_weights.tif, scf_support.json) is written by the SPHY
preprocess, so observed and simulated band i cover the same cells. The yearly pixel-day counts
are cached per window (year_YYYY.npz).
"""

from __future__ import annotations

import collections.abc
import datetime as _dt
import hashlib
import json
import math
import os
import time
import uuid
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd
import rasterio
import shapely
from affine import Affine
from pyproj import CRS, Transformer
from rasterio import features
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from delineator.local_glacier_gmb import to_wsl_path


# MODIS sinusoidal grid of MOD10A1/MYD10A1 (SR-ORG:6974): 36 x 18 tiles of 2400 x 2400 pixels [m];
# the values Earth Engine reports, as in gee_stats.py.
MODIS_SPHERE_RADIUS_M = 6371007.181
MODIS_PIXEL_WIDTH_M = 463.3127165279165
MODIS_PIXEL_HEIGHT_M = 463.3127165279167
MODIS_GRID_ORIGIN_X_M = -20015109.354
MODIS_GRID_ORIGIN_Y_M = 10007554.677003
MODIS_GRID_COLUMNS = 36 * 2400
MODIS_GRID_ROWS = 18 * 2400
MODIS_SINUSOIDAL_PROJ4 = (
    f"+proj=sinu +lon_0=0 +x_0=0 +y_0=0 +R={MODIS_SPHERE_RADIUS_M} +units=m +no_defs"
)
MODIS_SINUSOIDAL_CRS = CRS.from_proj4(MODIS_SINUSOIDAL_PROJ4)
# Affine of the global grid (rasterio order = Earth Engine affineTransform order).
MODIS_GRID_TRANSFORM = (
    MODIS_PIXEL_WIDTH_M, 0.0, MODIS_GRID_ORIGIN_X_M,
    0.0, -MODIS_PIXEL_HEIGHT_M, MODIS_GRID_ORIGIN_Y_M,
)
# Sinusoidal is equal-area on the sphere: every pixel has the same area.
MODIS_PIXEL_AREA_KM2 = MODIS_PIXEL_WIDTH_M * MODIS_PIXEL_HEIGHT_M / 1e6
MODIS_GRID_ID = "modis_sinusoidal_500m"
MODIS_GRID = {
    "id": MODIS_GRID_ID,
    "proj4": MODIS_SINUSOIDAL_PROJ4,
    "sphere_radius_m": MODIS_SPHERE_RADIUS_M,
    "pixel_width_m": MODIS_PIXEL_WIDTH_M,
    "pixel_height_m": MODIS_PIXEL_HEIGHT_M,
    "origin_x_m": MODIS_GRID_ORIGIN_X_M,
    "origin_y_m": MODIS_GRID_ORIGIN_Y_M,
}

# Labels of the SCF workbook manifest.
SCF_SUPPORT_LABEL = "basin_polygon_pixel_v1"
REDUCTION_GRID_LABEL = "MODIS native sinusoidal (computePixels)"
SCOPE_NON_GLACIER = "sphy_non_glacier_pixels"
SCOPE_WHOLE_BASIN = "sphy_whole_basin_pixels"
PIXEL_ZONE_METHOD = "modis_pixel_centre_in_domain_outside_rgi_in_weighted_clone_cell_v1"

WINDOW_MARGIN_PIXELS = 2
DOMAIN_SEGMENT_M = 500.0
CONTAMINATION_SUPERSAMPLE = 10
# Model vs MODIS area differences [%] above which a warning is printed (per band, total).
BAND_AREA_WARNING_PCT = 1.0
TOTAL_AREA_WARNING_PCT = 0.5

PIXEL_CACHE_ENV = "HYDRO2GO_MODIS_PIXEL_CACHE"
PIXEL_CACHE_REFRESH_ENV = "HYDRO2GO_MODIS_PIXEL_CACHE_REFRESH"
# Runtime-data folder of the website, which holds the pixel cache there.
DATA_DIR_ENV = "HYDRO2GO_DATA_DIR"
PIXEL_CACHE_DIRNAME = "modis_scf_pixels"
PIXEL_CACHE_VERSION = 1
# A year is final when fetched after this (month, day) of the next year.
PIXEL_CACHE_FINAL_AFTER = (1, 15)

DAILY_NDSI_COLLECTIONS = {
    "MODIS/061/MOD10A1+MYD10A1": ["MODIS/061/MOD10A1", "MODIS/061/MYD10A1"],
    "MODIS/061/MOD10A1": ["MODIS/061/MOD10A1"],
    "MODIS/061/MYD10A1": ["MODIS/061/MYD10A1"],
}


# Window on the MODIS grid
@dataclass(frozen=True)
class ModisWindow:
    """Rectangle of the global MODIS grid: columns col0..col0+width-1, rows row0..row0+height-1."""

    col0: int
    row0: int
    width: int
    height: int

    def __post_init__(self) -> None:
        for name in ("col0", "row0", "width", "height"):
            value = getattr(self, name)
            if int(value) != value:
                raise ValueError(f"ModisWindow.{name} must be an integer, got {value!r}")
            object.__setattr__(self, name, int(value))
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"empty MODIS window {self.width}x{self.height}")
        if self.col0 < 0 or self.row0 < 0 or self.col0 + self.width > MODIS_GRID_COLUMNS \
                or self.row0 + self.height > MODIS_GRID_ROWS:
            raise ValueError(f"MODIS window {self.as_tuple()} is outside the global grid")

    def as_tuple(self) -> tuple[int, int, int, int]:
        return (self.col0, self.row0, self.width, self.height)

    @property
    def shape(self) -> tuple[int, int]:
        return (self.height, self.width)

    @property
    def transform(self) -> Affine:
        """rasterio Affine of the window (pixel corners on the global MODIS grid)."""
        return Affine(*self.affine)

    @property
    def affine(self) -> list[float]:
        """[scaleX, shearX, translateX, shearY, scaleY, translateY] (Earth Engine / rasterio order)."""
        return [
            MODIS_PIXEL_WIDTH_M, 0.0, MODIS_GRID_ORIGIN_X_M + self.col0 * MODIS_PIXEL_WIDTH_M,
            0.0, -MODIS_PIXEL_HEIGHT_M, MODIS_GRID_ORIGIN_Y_M - self.row0 * MODIS_PIXEL_HEIGHT_M,
        ]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """(left, bottom, right, top) in MODIS sinusoidal metres."""
        a = self.affine
        return (a[2], a[5] - self.height * MODIS_PIXEL_HEIGHT_M, a[2] + self.width * MODIS_PIXEL_WIDTH_M, a[5])

    def label(self) -> str:
        return f"c{self.col0}_r{self.row0}_{self.width}x{self.height}"

    def pixel_centres(self, rows: np.ndarray, cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Sinusoidal x, y of the centres of window pixels (row, col)."""
        a = self.affine
        x = a[2] + (np.asarray(cols, dtype=np.float64) + 0.5) * MODIS_PIXEL_WIDTH_M
        y = a[5] - (np.asarray(rows, dtype=np.float64) + 0.5) * MODIS_PIXEL_HEIGHT_M
        return x, y

    def to_dict(self) -> dict[str, Any]:
        return {
            "col0": self.col0, "row0": self.row0, "width": self.width, "height": self.height,
            "affine": self.affine, "crs": MODIS_SINUSOIDAL_PROJ4, "grid": MODIS_GRID_ID,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ModisWindow":
        return cls(int(data["col0"]), int(data["row0"]), int(data["width"]), int(data["height"]))

    def __getitem__(self, key: str) -> Any:
        """Mapping-style access (window["col0"], window["affine"]) for manifest code."""
        if key in {"col0", "row0", "width", "height", "affine", "transform", "shape", "bounds"}:
            return getattr(self, key)
        raise KeyError(key)


def _as_geometry(domain: Any, crs: Any = None) -> tuple[BaseGeometry, CRS]:
    """(geometry, CRS) from a shapely geometry + crs, a GeoSeries/GeoDataFrame or a vector file."""
    import geopandas as gpd

    if isinstance(domain, (str, os.PathLike)):
        domain = gpd.read_file(to_wsl_path(domain))
    if isinstance(domain, (gpd.GeoDataFrame, gpd.GeoSeries)):
        if domain.crs is None and crs is None:
            raise ValueError("SCF domain has no CRS")
        crs = crs if crs is not None else domain.crs
        series = domain.geometry if isinstance(domain, gpd.GeoDataFrame) else domain
        geometry = unary_union([g for g in series if g is not None and not g.is_empty])
    else:
        geometry = domain
    if crs is None:
        raise ValueError("crs is required for a shapely SCF domain geometry")
    if geometry is None or geometry.is_empty:
        raise ValueError("SCF domain geometry is empty")
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    return geometry, CRS.from_user_input(crs)


def to_modis_sinusoidal(geometry: BaseGeometry, crs: Any, segment_m: float = DOMAIN_SEGMENT_M) -> BaseGeometry:
    """Reproject ``geometry`` to MODIS sinusoidal after segmentizing it to ``segment_m`` [m] (straight edges curve)."""
    src = CRS.from_user_input(crs)
    if segment_m and segment_m > 0:
        if src.is_geographic:
            segment = float(segment_m) / 111_320.0
        else:
            unit = src.axis_info[0].unit_conversion_factor if src.axis_info else 1.0
            segment = float(segment_m) / float(unit or 1.0)
        geometry = shapely.segmentize(geometry, segment)
    transformer = Transformer.from_crs(src, MODIS_SINUSOIDAL_CRS, always_xy=True)

    def _project(coords: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geometry, _project)


def modis_window(
    domain: Any,
    crs: Any = None,
    margin: int = WINDOW_MARGIN_PIXELS,
    segment_m: float = DOMAIN_SEGMENT_M,
) -> ModisWindow:
    """Smallest MODIS-grid window holding ``domain`` plus ``margin`` pixels on every side."""
    geometry, src_crs = _as_geometry(domain, crs)
    sinu = to_modis_sinusoidal(geometry, src_crs, segment_m)
    return _window_for_sinusoidal_bounds(sinu.bounds, margin)


def _window_for_sinusoidal_bounds(bounds: Sequence[float], margin: int = WINDOW_MARGIN_PIXELS) -> ModisWindow:
    xmin, ymin, xmax, ymax = (float(v) for v in bounds)
    col_start = math.floor((xmin - MODIS_GRID_ORIGIN_X_M) / MODIS_PIXEL_WIDTH_M) - int(margin)
    col_stop = math.floor((xmax - MODIS_GRID_ORIGIN_X_M) / MODIS_PIXEL_WIDTH_M) + 1 + int(margin)
    row_start = math.floor((MODIS_GRID_ORIGIN_Y_M - ymax) / MODIS_PIXEL_HEIGHT_M) - int(margin)
    row_stop = math.floor((MODIS_GRID_ORIGIN_Y_M - ymin) / MODIS_PIXEL_HEIGHT_M) + 1 + int(margin)
    col_start, row_start = max(0, col_start), max(0, row_start)
    col_stop, row_stop = min(MODIS_GRID_COLUMNS, col_stop), min(MODIS_GRID_ROWS, row_stop)
    return ModisWindow(col_start, row_start, col_stop - col_start, row_stop - row_start)


# SCF support written by the SPHY preprocess
@dataclass
class SupportGrid:
    """scf_bands.tif + scf_weights.tif on the clone grid."""

    bands: np.ndarray        # int16, 0 outside the clone, 1..N
    w_land: np.ndarray       # float64, in-basin non-glacier fraction f*(1-g0) (0 for slivers)
    w_glac: np.ndarray       # float64, in-basin glacier fraction f*g0
    transform: Affine
    crs: CRS

    @property
    def cell_area_km2(self) -> float:
        return abs(self.transform.a * self.transform.e - self.transform.b * self.transform.d) / 1e6


def load_scf_support(input_dir: str, support: Mapping[str, Any] | str | os.PathLike | None = None) -> dict[str, Any]:
    """scf_support.json as a dict (``support`` may already be that dict or a path to it)."""
    if isinstance(support, Mapping):
        return dict(support)
    path = to_wsl_path(support) if support is not None else os.path.join(to_wsl_path(input_dir), "scf_support.json")
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"SCF support not found: {path}; rerun the SPHY preprocess (scf_bands.tif / scf_weights.tif / scf_support.json)."
        )
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _raster_crs(src: rasterio.io.DatasetReader, input_dir: str) -> CRS:
    if src.crs is not None:
        return CRS.from_user_input(src.crs.to_wkt())
    for name in ("clone.map", "dem.map"):
        path = os.path.join(input_dir, name)
        if os.path.exists(path):
            with rasterio.open(path) as other:
                if other.crs is not None:
                    return CRS.from_user_input(other.crs.to_wkt())
    prj = os.path.join(input_dir, "basin_polygon.prj")
    if os.path.exists(prj):
        with open(prj, encoding="utf-8") as handle:
            return CRS.from_user_input(handle.read())
    raise ValueError(f"{src.name} has no CRS and no clone.map/basin_polygon.prj CRS was found in {input_dir}")


def read_support_grid(input_dir: str) -> SupportGrid:
    input_dir = to_wsl_path(input_dir)
    bands_path = os.path.join(input_dir, "scf_bands.tif")
    weights_path = os.path.join(input_dir, "scf_weights.tif")
    for path in (bands_path, weights_path):
        if not os.path.exists(path):
            raise FileNotFoundError(f"{path} not found; rerun the SPHY preprocess to write the SCF support.")
    with rasterio.open(bands_path) as src:
        bands_raw = src.read(1, masked=True)
        bands = np.where(np.ma.getmaskarray(bands_raw), 0, np.asarray(bands_raw.filled(0))).astype(np.int16)
        transform, shape, crs = src.transform, src.shape, _raster_crs(src, input_dir)
    with rasterio.open(weights_path) as src:
        if src.count < 2:
            raise ValueError(f"{weights_path} must hold 2 bands (w_land, w_glac), found {src.count}")
        if src.shape != shape or not src.transform.almost_equals(transform):
            raise ValueError(f"{weights_path} is not on the grid of {bands_path}")
        weights = src.read([1, 2], masked=True).astype(np.float64).filled(0.0)
    weights = np.where(np.isfinite(weights), weights, 0.0)
    if transform.b != 0 or transform.d != 0:
        raise ValueError(f"{bands_path} has a rotated grid; not supported")
    return SupportGrid(bands=bands, w_land=weights[0], w_glac=weights[1], transform=transform, crs=crs)


def _support_domain_kind(support: Mapping[str, Any]) -> str | None:
    domain = support.get("domain")
    if domain is None:
        return None
    if isinstance(domain, Mapping):
        for key in ("type", "kind", "source", "name", "method"):
            value = domain.get(key)
            if isinstance(value, str):
                kind = _domain_kind_from_text(value)
                if kind:
                    return kind
    return _domain_kind_from_text(json.dumps(domain, default=str))


def _domain_kind_from_text(text: str) -> str | None:
    text = text.lower()
    if "basin_polygon" in text:
        return "basin_polygon"
    if "clone" in text:
        return "clone_cells"
    if "polygon" in text:
        return "basin_polygon"
    return None


def clone_cells_geometry(grid: SupportGrid) -> BaseGeometry:
    """Union of the clone cells (scf_bands > 0) in the model CRS."""
    mask = (grid.bands > 0).astype(np.uint8)
    parts = [shapely.geometry.shape(geom) for geom, value in features.shapes(mask, mask=mask > 0, transform=grid.transform) if value == 1]
    if not parts:
        raise ValueError("scf_bands.tif has no clone cell")
    return unary_union(parts)


def scf_domain(input_dir: str, support: Mapping[str, Any], grid: SupportGrid | None = None) -> tuple[BaseGeometry, CRS, str]:
    """Domain D: input/basin_polygon.shp (weighting on) or the union of the clone cells (weighting off)."""
    import geopandas as gpd

    input_dir = to_wsl_path(input_dir)
    polygon_path = os.path.join(input_dir, "basin_polygon.shp")
    kind = _support_domain_kind(support)
    if kind is None:
        kind = "basin_polygon" if os.path.exists(polygon_path) else "clone_cells"
    if kind == "basin_polygon":
        if not os.path.exists(polygon_path):
            raise FileNotFoundError(f"SCF domain is the basin polygon but {polygon_path} does not exist")
        gdf = gpd.read_file(polygon_path)
        geometry, crs = _as_geometry(gdf, gdf.crs if gdf.crs is not None else (grid.crs if grid else None))
        return geometry, crs, "basin_polygon.shp"
    grid = grid or read_support_grid(input_dir)
    return clone_cells_geometry(grid), grid.crs, "clone_cells"


def _support_glaciershp(support: Mapping[str, Any]) -> str | None:
    for key in ("glaciershp", "glaciershp_signature", "rgi", "glacier_shp", "rgi_signature"):
        value = support.get(key)
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, Mapping):
            for sub in ("path", "file", "source"):
                if isinstance(value.get(sub), str) and value[sub].strip():
                    return value[sub]
    return None


def _support_glacier_mask(support: Mapping[str, Any]) -> str:
    value = support.get("glacier_mask", "rgi")
    if isinstance(value, Mapping):
        value = value.get("type") or value.get("source") or "rgi"
    return "none" if str(value).strip().lower() in {"none", "", "false", "no", "off"} else "rgi"


def vector_signature(path: str) -> dict[str, Any]:
    real = Path(to_wsl_path(path)).expanduser().resolve()
    stat = real.stat()
    return {"path": str(real), "name": real.name, "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


# RGI outlines on the window
def _polygon_parts(geometry: BaseGeometry | None) -> BaseGeometry | None:
    if geometry is None or geometry.is_empty:
        return None
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    if isinstance(geometry, GeometryCollection):
        parts = [_polygon_parts(g) for g in geometry.geoms]
        parts = [g for g in parts if g is not None]
        return unary_union(parts) if parts else None
    return None


def read_rgi_sinusoidal(glaciershp: str, window: ModisWindow) -> list[BaseGeometry]:
    """RGI polygons whose bounding box meets the window, in MODIS sinusoidal metres."""
    import geopandas as gpd
    import pyogrio

    path = to_wsl_path(glaciershp)
    if not os.path.exists(path):
        raise FileNotFoundError(f"RGI glacier outlines not found: {path}")
    info = pyogrio.read_info(path)
    file_crs = CRS.from_user_input(info["crs"]) if info.get("crs") else CRS.from_epsg(4326)
    window_box = shapely.segmentize(box(*window.bounds), 10 * MODIS_PIXEL_WIDTH_M)
    to_file = Transformer.from_crs(MODIS_SINUSOIDAL_CRS, file_crs, always_xy=True)
    xs, ys = to_file.transform(*np.asarray(window_box.exterior.coords).T)
    pad = 1e-3 if file_crs.is_geographic else 100.0
    bbox = (float(np.min(xs)) - pad, float(np.min(ys)) - pad, float(np.max(xs)) + pad, float(np.max(ys)) + pad)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=RuntimeWarning)
        gdf = gpd.read_file(path, bbox=bbox)
    if gdf.empty:
        return []
    if gdf.crs is None:
        gdf = gdf.set_crs(file_crs)
    geoms = [_polygon_parts(g) for g in gdf.geometry]
    series = gpd.GeoSeries([g for g in geoms if g is not None], crs=gdf.crs).to_crs(MODIS_SINUSOIDAL_CRS)
    window_poly = box(*window.bounds)
    return [g for g in series if g is not None and not g.is_empty and g.intersects(window_poly)]


def _rasterize(geometries: Iterable[BaseGeometry], shape: tuple[int, int], transform: Affine) -> np.ndarray:
    """Pixel-centre rule (all_touched=False): 1 where the pixel centre is inside a geometry."""
    shapes = [(g, 1) for g in geometries if g is not None and not g.is_empty]
    if not shapes:
        return np.zeros(shape, dtype=bool)
    return features.rasterize(shapes, out_shape=shape, transform=transform, fill=0,
                              all_touched=False, dtype="uint8").astype(bool)


def glacier_fraction_supersampled(
    geometries: Sequence[BaseGeometry],
    window: ModisWindow,
    factor: int = CONTAMINATION_SUPERSAMPLE,
    max_cells: int = 32_000_000,
) -> np.ndarray:
    """Share (0..1) of each window pixel inside the outlines from factor x factor sub-pixel centres."""
    height, width = window.shape
    out = np.zeros(window.shape, dtype=np.float32)
    shapes = [(g, 1) for g in geometries if g is not None and not g.is_empty]
    if not shapes or factor < 1:
        return out
    left, _, _, top = window.bounds
    strip = max(1, int(max_cells // (factor * factor * width)))
    for row_start in range(0, height, strip):
        rows = min(strip, height - row_start)
        transform = Affine(MODIS_PIXEL_WIDTH_M / factor, 0.0, left,
                           0.0, -MODIS_PIXEL_HEIGHT_M / factor, top - row_start * MODIS_PIXEL_HEIGHT_M)
        fine = features.rasterize(shapes, out_shape=(rows * factor, width * factor), transform=transform,
                                  fill=0, all_touched=False, dtype="uint8")
        out[row_start:row_start + rows] = fine.reshape(rows, factor, width, factor).mean(axis=(1, 3), dtype=np.float64)
    return out


# Pixel zones
def zone_sha256(zone: np.ndarray, window: ModisWindow) -> str:
    """sha256 of the window and the little-endian int16 zone array."""
    digest = hashlib.sha256()
    header = {"grid": MODIS_GRID_ID, "window": list(window.as_tuple()), "dtype": "<i2", "shape": list(np.shape(zone))}
    digest.update(json.dumps(header, sort_keys=True).encode("utf-8"))
    digest.update(np.ascontiguousarray(zone, dtype="<i2").tobytes())
    return digest.hexdigest()


@dataclass
class PixelZones:
    """Observation zones on a MODIS window: zone[r, c] = band 1..N, 0 = not used."""

    zone: np.ndarray
    window: ModisWindow
    n_bands: int
    counts: list[int]
    zone_sha256: str
    scope: str
    glacier_mask: str
    bands_lower: list[float] = field(default_factory=list)
    bands_upper: list[float] = field(default_factory=list)
    scf_support_id: str | None = None
    rgi_signature: dict[str, Any] | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def exclude_glacier(self) -> bool:
        return self.scope == SCOPE_NON_GLACIER

    def band_info(self) -> pd.DataFrame:
        per_band = {row["band"]: row for row in self.diagnostics.get("bands", [])}
        rows = []
        for band in range(1, self.n_bands + 1):
            diag = per_band.get(band, {})
            rows.append({
                "band": band,
                "mindem": self.bands_lower[band - 1] if len(self.bands_lower) >= band else float("nan"),
                "maxdem": self.bands_upper[band - 1] if len(self.bands_upper) >= band else float("nan"),
                "cells": diag.get("model_cells", float("nan")),
                "pixels": int(self.counts[band - 1]),
                "modis_km2": diag.get("modis_km2", int(self.counts[band - 1]) * MODIS_PIXEL_AREA_KM2),
                "model_km2": diag.get("model_km2", float("nan")),
                "source": "scf_bands.tif cells; MODIS pixel centres (" + self.scope + ")",
            })
        return pd.DataFrame(rows)

    def manifest_fields(self) -> dict[str, Any]:
        """SCF workbook manifest entries of the pixel support; the RGI file is identified by name, size and features."""
        rgi = None
        if self.rgi_signature:
            rgi = {key: self.rgi_signature.get(key) for key in ("name", "size", "features_in_window")}
        return {
            "scf_support": SCF_SUPPORT_LABEL,
            "scf_support_id": self.scf_support_id,
            "modis_zone_sha256": self.zone_sha256,
            "modis_window": self.window.to_dict(),
            "reduction_grid": REDUCTION_GRID_LABEL,
            "scf_scope": self.scope,
            "glacier_mask": self.glacier_mask,
            "rgi_signature": rgi,
            "scf_band_lower": [float(v) for v in self.bands_lower],
            "scf_band_upper": [float(v) for v in self.bands_upper],
            "scf_n_bands": int(self.n_bands),
            "scf_band_pixel_counts": [int(v) for v in self.counts],
            "pixel_zone_method": PIXEL_ZONE_METHOD,
        }


def _json_safe(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def _pct(numerator: float, denominator: float) -> float:
    return float(100.0 * numerator / denominator) if denominator else float("nan")


def pixelize_scf_support(
    input_dir: str,
    support: Mapping[str, Any] | str | None = None,
    exclude_glacier: bool = True,
    *,
    glaciershp: str | None = None,
    supersample: int = CONTAMINATION_SUPERSAMPLE,
    domain: Any = None,
    domain_crs: Any = None,
) -> PixelZones:
    """Assign the native MODIS pixels of the SCF domain to the SCF bands of the model.

    glaciershp overrides the RGI outlines recorded in the support; domain / domain_crs override the domain.
    """
    input_dir = to_wsl_path(input_dir)
    support = load_scf_support(input_dir, support)
    grid = read_support_grid(input_dir)

    n_bands = int(support.get("n_bands") or int(grid.bands.max()))
    present = sorted(int(v) for v in np.unique(grid.bands) if v > 0)
    if int(grid.bands.min()) < 0 or (present and present[-1] > n_bands):
        raise ValueError(f"scf_bands.tif values must be 0..{n_bands}, found {int(grid.bands.min())}..{present[-1]}")
    missing = sorted(set(range(1, n_bands + 1)) - set(present))
    if missing:
        raise ValueError(f"scf_bands.tif has no clone cell in band(s) {missing}; lower statistic_bands_number")

    use_rgi = bool(exclude_glacier) and _support_glacier_mask(support) == "rgi"
    scope = SCOPE_NON_GLACIER if exclude_glacier else SCOPE_WHOLE_BASIN
    weight = grid.w_land if exclude_glacier else grid.w_land + grid.w_glac

    if domain is not None:
        geometry, crs = _as_geometry(domain, domain_crs)
        domain_label = "override"
    else:
        geometry, crs, domain_label = scf_domain(input_dir, support, grid)
    sinu = to_modis_sinusoidal(geometry, crs, DOMAIN_SEGMENT_M)
    window = _window_for_sinusoidal_bounds(sinu.bounds)
    in_domain = _rasterize([sinu], window.shape, window.transform)

    warnings_list: list[str] = []
    rgi_geoms: list[BaseGeometry] = []
    rgi_signature = None
    if use_rgi:
        rgi_path = glaciershp or _support_glaciershp(support)
        if not rgi_path:
            raise ValueError("Non-glacier SCF needs the RGI outlines: pass glaciershp or record it in scf_support.json")
        rgi_signature = vector_signature(rgi_path)
        recorded = support.get("glaciershp") if isinstance(support.get("glaciershp"), Mapping) else None
        if recorded and recorded.get("size") not in (None, rgi_signature["size"]):
            warnings_list.append(
                f"RGI file size {rgi_signature['size']} differs from scf_support.json ({recorded.get('size')})"
            )
        rgi_geoms = read_rgi_sinusoidal(rgi_path, window)
        rgi_signature["features_in_window"] = len(rgi_geoms)
        glacier = _rasterize(rgi_geoms, window.shape, window.transform)
    else:
        glacier = np.zeros(window.shape, dtype=bool)

    # Pixel centres of D -> model cell -> band / weight.
    rows, cols = np.nonzero(in_domain)
    x, y = window.pixel_centres(rows, cols)
    mx, my = Transformer.from_crs(MODIS_SINUSOIDAL_CRS, grid.crs, always_xy=True).transform(x, y)
    t = grid.transform
    cell_col = np.floor((np.asarray(mx) - t.c) / t.a).astype(np.int64)
    cell_row = np.floor((np.asarray(my) - t.f) / t.e).astype(np.int64)
    nrow, ncol = grid.bands.shape
    inside = (cell_row >= 0) & (cell_row < nrow) & (cell_col >= 0) & (cell_col < ncol)
    band_px = np.zeros(rows.shape, dtype=np.int16)
    weight_px = np.zeros(rows.shape, dtype=np.float64)
    band_px[inside] = grid.bands[cell_row[inside], cell_col[inside]]
    weight_px[inside] = weight[cell_row[inside], cell_col[inside]]

    glacier_px = glacier[rows, cols]
    outside_clone = ~glacier_px & (band_px <= 0)
    sliver = ~glacier_px & (band_px > 0) & ~(weight_px > 0)
    keep = ~glacier_px & (band_px > 0) & (weight_px > 0)

    zone = np.zeros(window.shape, dtype=np.int16)
    zone[rows[keep], cols[keep]] = band_px[keep]
    counts = np.bincount(zone[zone > 0].astype(np.int64), minlength=n_bands + 1)[1:].tolist()
    empty = [i + 1 for i, c in enumerate(counts) if c == 0]
    if empty:
        raise ValueError(f"SCF band(s) {empty} contain no MODIS pixel; lower statistic_bands_number")

    # Glacier contamination (glacier area inside the kept pixels) on sub-pixels.
    frac = glacier_fraction_supersampled(rgi_geoms, window, supersample) if use_rgi else None

    lower = [float(v) for v in support.get("bands_lower", [])]
    upper = [float(v) for v in support.get("bands_upper", [])]
    cell_km2 = grid.cell_area_km2
    band_rows = []
    for band in range(1, n_bands + 1):
        cells = grid.bands == band
        model_km2 = float(np.sum(weight[cells]) * cell_km2)
        modis_km2 = counts[band - 1] * MODIS_PIXEL_AREA_KM2
        row = {
            "band": band,
            "lower": lower[band - 1] if len(lower) >= band else None,
            "upper": upper[band - 1] if len(upper) >= band else None,
            "model_cells": int(cells.sum()),
            "model_cells_weighted": int(np.sum(cells & (weight > 0))),
            "model_km2": model_km2,
            "modis_pixels": int(counts[band - 1]),
            "modis_km2": modis_km2,
            "area_diff_pct": _pct(modis_km2 - model_km2, model_km2),
        }
        if frac is not None:
            contamination = float(np.sum(frac[zone == band], dtype=np.float64) * MODIS_PIXEL_AREA_KM2)
            row["glacier_contamination_km2"] = contamination
            row["glacier_contamination_pct"] = _pct(contamination, modis_km2)
        if abs(row["area_diff_pct"]) > BAND_AREA_WARNING_PCT:
            warnings_list.append(
                f"band {band}: MODIS pixel area {modis_km2:.1f} km2 differs from the model area "
                f"{model_km2:.1f} km2 by {row['area_diff_pct']:+.2f} %"
            )
        band_rows.append(row)

    zone_pixels = int(sum(counts))
    zone_km2 = zone_pixels * MODIS_PIXEL_AREA_KM2
    model_km2 = float(sum(r["model_km2"] for r in band_rows))
    nonglacier_domain = int(np.sum(~glacier_px))
    totals = {
        "domain": domain_label,
        "domain_crs": crs.to_string(),
        "domain_area_km2": float(sinu.area / 1e6),
        "pixel_area_km2": MODIS_PIXEL_AREA_KM2,
        "domain_pixels": int(rows.size),
        "domain_pixels_km2": int(rows.size) * MODIS_PIXEL_AREA_KM2,
        "glacier_pixels": int(np.sum(glacier_px)),
        "nonglacier_domain_pixels": nonglacier_domain,
        "nonglacier_domain_km2": nonglacier_domain * MODIS_PIXEL_AREA_KM2,
        "outside_clone_pixels": int(np.sum(outside_clone)),
        "sliver_pixels": int(np.sum(sliver)),
        "zone_pixels": zone_pixels,
        "zone_km2": zone_km2,
        "model_km2": model_km2,
        "area_diff_pct": _pct(zone_km2 - model_km2, model_km2),
        "model_cell_km2": cell_km2,
        "model_crs": grid.crs.to_string(),
    }
    if frac is not None:
        glacier_in_clone = glacier_px & (band_px > 0)
        contamination = float(np.sum(frac[zone > 0], dtype=np.float64) * MODIS_PIXEL_AREA_KM2)
        totals.update({
            "supersample": int(supersample),
            "glacier_contamination_km2": contamination,
            "glacier_contamination_pct": _pct(contamination, zone_km2),
            "nonglacier_in_glacier_pixels_km2": float(
                np.sum(1.0 - frac[rows[glacier_in_clone], cols[glacier_in_clone]], dtype=np.float64) * MODIS_PIXEL_AREA_KM2
            ),
            "rgi_area_in_domain_pixels_km2": float(np.sum(frac[rows, cols], dtype=np.float64) * MODIS_PIXEL_AREA_KM2),
        })
    if abs(totals["area_diff_pct"]) > TOTAL_AREA_WARNING_PCT:
        warnings_list.append(
            f"total MODIS pixel area {zone_km2:.1f} km2 differs from the model area {model_km2:.1f} km2 "
            f"by {totals['area_diff_pct']:+.2f} %"
        )

    diagnostics = _json_safe({
        "method": PIXEL_ZONE_METHOD,
        "scope": scope,
        "glacier_mask": "rgi" if use_rgi else "none",
        "window": window.to_dict(),
        "totals": totals,
        "bands": band_rows,
        "warnings": warnings_list,
    })
    return PixelZones(
        zone=zone,
        window=window,
        n_bands=n_bands,
        counts=[int(c) for c in counts],
        zone_sha256=zone_sha256(zone, window),
        scope=scope,
        glacier_mask="rgi" if use_rgi else "none",
        bands_lower=lower,
        bands_upper=upper,
        scf_support_id=support.get("scf_support_id"),
        rgi_signature=_json_safe(rgi_signature) if rgi_signature else None,
        diagnostics=diagnostics,
    )


# Monthly aggregation of the per-pixel counts
def _year_arrays(data: Any, shape: tuple[int, int], year: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if isinstance(data, Mapping):
        snow, valid, image_count = data["snow"], data["valid"], data["image_count"]
    else:
        snow, valid, image_count = data
    snow = np.asarray(snow)
    valid = np.asarray(valid)
    image_count = np.asarray(image_count).astype(np.int64).reshape(-1)
    expected = (12,) + tuple(shape)
    if snow.shape != expected or valid.shape != expected:
        raise ValueError(f"year {year}: snow/valid must have shape {expected}, got {snow.shape} / {valid.shape}")
    if image_count.shape != (12,):
        raise ValueError(f"year {year}: image_count must hold 12 months, got {image_count.shape}")
    return snow, valid, image_count


def aggregate_monthly_scf(
    zones: PixelZones | np.ndarray,
    archive: Mapping[int, Any],
    start_year: int | None = None,
    end_year: int | None = None,
    *,
    n_bands: int | None = None,
    product: str | None = None,
    ndsi_snow_threshold: int | None = None,
) -> dict[str, Any]:
    """Monthly SCF [%] per band and for all zones from per-pixel counts {year: {"snow", "valid", "image_count"}}.

    mean = 100 * sum(snow) / sum(valid); valid_fraction = sum(valid) / (pixels * image_count).
    """
    if isinstance(zones, PixelZones):
        zone, n = zones.zone, zones.n_bands
    else:
        zone, n = np.asarray(zones), None
    n = int(n_bands or n or int(np.max(zone)))
    flat = zone.reshape(-1)
    selected = np.flatnonzero(flat > 0)
    index = flat[selected].astype(np.int64)
    if index.size and int(index.max()) > n:
        raise ValueError(f"zone values exceed n_bands={n}")
    counts = np.bincount(index, minlength=n + 1)[1:].astype(np.int64)
    if np.any(counts == 0):
        raise ValueError(f"SCF band(s) {[i + 1 for i in np.flatnonzero(counts == 0)]} have no pixel")
    total_pixels = int(counts.sum())

    years = sorted(int(y) for y in archive)
    if start_year is None:
        start_year = years[0] if years else None
    if end_year is None:
        end_year = years[-1] if years else None
    if start_year is None or end_year is None:
        raise ValueError("empty pixel archive")
    wanted = list(range(int(start_year), int(end_year) + 1))
    missing = [y for y in wanted if y not in set(years)]
    if missing:
        raise KeyError(f"pixel archive has no counts for year(s) {missing}")

    band_rows: dict[int, list[dict[str, Any]]] = {i: [] for i in range(1, n + 1)}
    basin_rows: list[dict[str, Any]] = []
    for year in wanted:
        data = archive[year] if year in archive else archive[str(year)]
        snow, valid, image_count = _year_arrays(data, zone.shape, year)
        snow_px = snow.reshape(12, -1)[:, selected].astype(np.int64)
        valid_px = valid.reshape(12, -1)[:, selected].astype(np.int64)
        del data, snow, valid  # only the zone pixels are kept (archive may load years lazily)
        if np.any(snow_px > valid_px):
            raise ValueError(f"year {year}: snow pixel-days exceed valid pixel-days (corrupt counts)")
        for m in range(12):
            month = m + 1
            ic = int(image_count[m])
            base = {"year": year, "month": month, "date": f"{year}-{month:02d}"}
            if ic <= 0:
                if valid_px[m].any():
                    raise ValueError(f"{year}-{month:02d}: valid pixel-days without any image")
                empty = {**base, "mean": float("nan"), "valid_fraction": float("nan"), "image_count": 0.0}
                for band in band_rows:
                    band_rows[band].append(dict(empty))
                basin_rows.append(dict(empty))
                continue
            if int(valid_px[m].max(initial=0)) > ic:
                raise ValueError(f"{year}-{month:02d}: a pixel has more valid days than images ({ic})")
            snow_sum = np.bincount(index, weights=snow_px[m], minlength=n + 1)[1:]
            valid_sum = np.bincount(index, weights=valid_px[m], minlength=n + 1)[1:]
            for band in range(1, n + 1):
                s, v, c = float(snow_sum[band - 1]), float(valid_sum[band - 1]), int(counts[band - 1])
                band_rows[band].append({
                    **base,
                    "mean": 100.0 * s / v if v > 0 else float("nan"),
                    "valid_fraction": v / (c * ic),
                    "image_count": float(ic),
                })
            s_all, v_all = float(snow_sum.sum()), float(valid_sum.sum())
            basin_rows.append({
                **base,
                "mean": 100.0 * s_all / v_all if v_all > 0 else float("nan"),
                "valid_fraction": v_all / (total_pixels * ic),
                "image_count": float(ic),
            })

    columns = ["year", "month", "date", "mean", "valid_fraction", "image_count"]
    band_frames = {f"band{band}": pd.DataFrame(rows, columns=columns) for band, rows in band_rows.items()}
    basin_mean = pd.DataFrame(basin_rows, columns=columns)
    if isinstance(zones, PixelZones):
        band_info = zones.band_info()
        scope, glacier_mask, sha = zones.scope, zones.glacier_mask, zones.zone_sha256
    else:
        band_info = pd.DataFrame({"band": np.arange(1, n + 1), "pixels": counts,
                                  "modis_km2": counts * MODIS_PIXEL_AREA_KM2})
        scope, glacier_mask, sha = None, None, None
    threshold_text = f"NDSI_Snow_Cover > {int(ndsi_snow_threshold)}" if ndsi_snow_threshold is not None else "snow"
    result = {
        "bands": band_frames,
        "basin_mean": basin_mean,
        "band_info": band_info,
        "scf_mean": float(basin_mean["mean"].mean()),
        "units": "percent",
        "product": product,
        "method": (
            f"monthly 100*sum(snow pixel-days)/sum(valid pixel-days) of daily binary snow ({threshold_text}) "
            "over native MODIS sinusoidal pixels whose centre is in the SCF zone of each band"
        ),
        "valid_definition": (
            "valid = 0 <= NDSI_Snow_Cover <= 100; "
            f"snow = {threshold_text}; "
            "valid_fraction = sum(valid pixel-days) / (zone pixels * image_count); "
            "months without images or without valid pixel-days return NaN"
        ),
        "band_edge_source": "scf_bands.tif (equal non-glacier area model cells)",
        "geometry_scope": scope,
        "exclude_glacier": scope == SCOPE_NON_GLACIER if scope else None,
        "glacier_mask": glacier_mask,
        "modis_zone_sha256": sha,
        "pixel_counts": [int(c) for c in counts],
    }
    if ndsi_snow_threshold is not None:
        result["ndsi_snow_threshold"] = int(ndsi_snow_threshold)
    return result


# Per-window cache of the yearly pixel-day counts
def daily_ndsi_collection_ids(snow_collection_id: str) -> list[str]:
    """Earth Engine collections of a daily NDSI product id (the pixel path needs daily NDSI)."""
    key = str(snow_collection_id or "").strip()
    if key not in DAILY_NDSI_COLLECTIONS:
        raise ValueError(
            f"The MODIS pixel SCF needs a daily NDSI product ({', '.join(DAILY_NDSI_COLLECTIONS)}); "
            f"'{snow_collection_id}' is not supported."
        )
    return list(DAILY_NDSI_COLLECTIONS[key])


def pixel_cache_root(program_path: str | os.PathLike | None = None) -> Path:
    """Folder of the MODIS pixel cache: HYDRO2GO_MODIS_PIXEL_CACHE, <program_path>/cachefolder,
    <HYDRO2GO_DATA_DIR> or <repository>/cachefolder (first that applies)."""
    override = os.environ.get(PIXEL_CACHE_ENV, "").strip()
    if override:
        return Path(to_wsl_path(override))
    if program_path:
        return Path(to_wsl_path(program_path)) / "cachefolder" / PIXEL_CACHE_DIRNAME
    data_dir = os.environ.get(DATA_DIR_ENV, "").strip()
    if data_dir:
        return Path(to_wsl_path(data_dir)) / PIXEL_CACHE_DIRNAME
    return Path(__file__).resolve().parents[2] / "cachefolder" / PIXEL_CACHE_DIRNAME


def _normalize_collections(collections: str | Sequence[str]) -> list[str]:
    if isinstance(collections, str):
        return daily_ndsi_collection_ids(collections) if collections in DAILY_NDSI_COLLECTIONS else [collections]
    return sorted(str(c) for c in collections)


def pixel_cache_key(
    collections: str | Sequence[str],
    band: str,
    threshold: int,
    window: ModisWindow,
    version: int = PIXEL_CACHE_VERSION,
    counts_version: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """(sha256 hex, payload) identifying the cached counts of one window."""
    payload = {
        "collections": _normalize_collections(collections),
        "band": str(band),
        "ndsi_snow_threshold": int(threshold),
        "valid_definition": "0 <= value <= 100",
        "snow_definition": "value > ndsi_snow_threshold",
        "window": list(window.as_tuple()),
        "grid": MODIS_GRID,
        "version": int(version),
    }
    if counts_version:
        payload["counts_version"] = str(counts_version)
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), payload


def _safe_replace(src, dst, retries: int = 8, delay: float = 0.5) -> None:
    """os.replace with retries: on Windows a file another process is reading cannot be replaced."""
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(delay)


def _atomic_write_bytes(path: Path, writer) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.parent / f".{path.stem}.{uuid.uuid4().hex}.tmp{path.suffix}"
    try:
        with open(temp, "wb") as handle:
            writer(handle)
            handle.flush()
            os.fsync(handle.fileno())
        _safe_replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def utc_today() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()


def year_is_final(year: int, fetched: _dt.date | None = None) -> bool:
    """True when counts fetched on ``fetched`` (default: today, UTC) hold the complete year."""
    month, day = PIXEL_CACHE_FINAL_AFTER
    return (fetched or utc_today()) >= _dt.date(int(year) + 1, month, day)


def latest_final_year(today: _dt.date | None = None) -> int:
    """The most recent calendar year that is complete by the year_is_final rule (15 January of the next year)."""
    today = today or utc_today()
    year = today.year
    while not year_is_final(year, today):
        year -= 1
    return year


def resolve_snow_end_year(value: object, today: _dt.date | None = None) -> int:
    """GEE_SNOW_END_YEAR: a year, or blank/None for the latest complete MODIS year (latest_final_year)."""
    if value is None or str(value).strip().lower() in {"", "none", "auto"}:
        return latest_final_year(today)
    try:
        year = int(float(str(value).strip()))
    except ValueError:
        raise ValueError(f"GEE_SNOW_END_YEAR must be a year or None (latest complete year), got {value!r}") from None
    return year


def _npz_member(archive: zipfile.ZipFile, name: str, header_only: bool) -> Any:
    """(shape, dtype) of a .npz member from its .npy header, or the (small) array itself."""
    with archive.open(f"{name}.npy") as handle:
        if not header_only:
            return np.lib.format.read_array(handle, allow_pickle=False)
        version = np.lib.format.read_magic(handle)
        if version == (1, 0):
            shape, _, dtype = np.lib.format.read_array_header_1_0(handle)
        elif version == (2, 0):
            shape, _, dtype = np.lib.format.read_array_header_2_0(handle)
        else:
            raise ValueError(f"unsupported .npy version {version} of {name}")
        return tuple(shape), np.dtype(dtype)


def _env_true(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "y", "on"}


class ModisPixelCache:
    """year_YYYY.npz files (snow, valid uint8[12,H,W]; image_count int32[12]) of one window.

    Unreadable, mismatching or not yet final years count as missing.
    """

    def __init__(
        self,
        window: ModisWindow,
        collections: str | Sequence[str],
        band: str,
        threshold: int,
        root: str | os.PathLike | None = None,
        program_path: str | os.PathLike | None = None,
        refresh: bool | None = None,
        counts_version: str | None = None,
    ) -> None:
        self.window = window
        self.key, self.payload = pixel_cache_key(collections, band, threshold, window,
                                                 counts_version=counts_version)
        self.root = Path(to_wsl_path(root)) if root is not None else pixel_cache_root(program_path)
        self.directory = self.root / f"{window.label()}_{self.key[:16]}"
        self.refresh = _env_true(PIXEL_CACHE_REFRESH_ENV) if refresh is None else bool(refresh)

    @property
    def manifest_path(self) -> Path:
        return self.directory / "manifest.json"

    def year_path(self, year: int) -> Path:
        return self.directory / f"year_{int(year):04d}.npz"

    def ensure(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.manifest_path.exists():
            with open(self.manifest_path, encoding="utf-8") as handle:
                stored = json.load(handle)
            if stored.get("key") != self.key or stored.get("payload") != self.payload:
                raise ValueError(f"MODIS pixel cache {self.directory} belongs to another request; remove it")
        else:
            text = json.dumps({"key": self.key, "payload": self.payload}, indent=2, sort_keys=True)
            _atomic_write_bytes(self.manifest_path, lambda h: h.write(text.encode("utf-8")))
        return self.directory

    def write_year(self, year: int, snow: Any, valid: Any = None, image_count: Any = None,
                   fetched: _dt.date | None = None) -> Path:
        """Store one year; ``snow`` may also be a mapping/tuple holding snow, valid and image_count."""
        if valid is None and image_count is None:
            snow, valid, image_count = _year_arrays(snow, self.window.shape, int(year))
        snow, valid, image_count = _year_arrays((snow, valid, image_count), self.window.shape, int(year))
        for name, arr in (("snow", snow), ("valid", valid)):
            if np.issubdtype(arr.dtype, np.floating) and not np.all(np.isfinite(arr)):
                raise ValueError(f"year {year}: {name} has non-finite values")
            if arr.size and (arr.min() < 0 or arr.max() > 255):
                raise ValueError(f"year {year}: {name} pixel-days outside 0..255 do not fit uint8")
        if np.any(image_count < 0):
            raise ValueError(f"year {year}: negative image_count")
        fetched = fetched or utc_today()
        self.ensure()
        arrays = {
            "snow": snow.astype(np.uint8),
            "valid": valid.astype(np.uint8),
            "image_count": image_count.astype(np.int32),
            "window": np.asarray(self.window.as_tuple(), dtype=np.int64),
            "year": np.asarray(int(year), dtype=np.int64),
            "version": np.asarray(PIXEL_CACHE_VERSION, dtype=np.int64),
            "fetched": np.asarray(fetched.isoformat()),
        }
        path = self.year_path(year)
        _atomic_write_bytes(path, lambda h: np.savez_compressed(h, **arrays))
        return path

    def year_info(self, year: int) -> dict[str, Any] | None:
        """Metadata of a cached year (window, year, version, fetched, final) without loading the counts; None if unusable."""
        path = self.year_path(year)
        if not path.exists():
            return None
        expected = (12,) + tuple(self.window.shape)
        try:
            with zipfile.ZipFile(path) as archive:
                for name in ("snow", "valid"):
                    shape, dtype = _npz_member(archive, name, header_only=True)
                    if shape != expected or dtype != np.uint8:
                        raise ValueError(f"{name} is {dtype} {shape}, expected uint8 {expected}")
                shape, _ = _npz_member(archive, "image_count", header_only=True)
                if shape != (12,):
                    raise ValueError(f"image_count has shape {shape}")
                info = {
                    "window": tuple(int(v) for v in _npz_member(archive, "window", header_only=False)),
                    "year": int(_npz_member(archive, "year", header_only=False)),
                    "version": int(_npz_member(archive, "version", header_only=False)),
                    "fetched": str(_npz_member(archive, "fetched", header_only=False)),
                }
            fetched = _dt.date.fromisoformat(info["fetched"])
        except Exception as exc:  # truncated/corrupt file: fetch again
            warnings.warn(f"Ignoring unreadable MODIS pixel cache {path}: {exc}")
            return None
        if info["window"] != self.window.as_tuple() or info["year"] != int(year) \
                or info["version"] != PIXEL_CACHE_VERSION:
            warnings.warn(f"Ignoring MODIS pixel cache {path}: window/year/version mismatch")
            return None
        info["final"] = year_is_final(int(year), fetched)
        return info

    def read_year(self, year: int, allow_incomplete: bool = False) -> dict[str, Any] | None:
        info = self.year_info(year)
        if info is None or (not info["final"] and not allow_incomplete):
            return None
        path = self.year_path(year)
        try:
            with np.load(path, allow_pickle=False) as data:
                out = {**info, "snow": data["snow"], "valid": data["valid"], "image_count": data["image_count"]}
            _year_arrays(out, self.window.shape, int(year))
        except Exception as exc:  # corrupt data behind a valid header: fetch again
            warnings.warn(f"Ignoring unreadable MODIS pixel cache {path}: {exc}")
            return None
        return out

    def missing_years(self, years: Iterable[int]) -> list[int]:
        """Years without final counts in the cache (metadata only; no count array is loaded)."""
        years = [int(y) for y in years]
        if self.refresh:
            return years
        missing = []
        for year in years:
            info = self.year_info(year)
            if info is None or not info["final"]:
                missing.append(year)
        return missing

    def lazy_archive(self, years: Iterable[int], allow_incomplete: bool = True) -> "CachedYears":
        """Mapping year -> counts that reads one year at a time (for aggregate_monthly_scf)."""
        return CachedYears(self, years, allow_incomplete)

    def load_archive(self, years: Iterable[int]) -> dict[int, dict[str, Any]]:
        archive: dict[int, dict[str, Any]] = {}
        missing = []
        for year in years:
            data = self.read_year(int(year))
            if data is None:
                missing.append(int(year))
            else:
                archive[int(year)] = data
        if missing:
            raise KeyError(f"MODIS pixel cache {self.directory} has no final counts for year(s) {missing}")
        return archive


class CachedYears(collections.abc.Mapping):
    """Read-only mapping year -> cached counts that loads a year only when it is accessed."""

    def __init__(self, cache: ModisPixelCache, years: Iterable[int], allow_incomplete: bool = True) -> None:
        self.cache = cache
        self.years = [int(y) for y in years]
        self.allow_incomplete = bool(allow_incomplete)

    def __getitem__(self, year: Any) -> dict[str, Any]:
        year = int(year)
        if year not in self.years:
            raise KeyError(year)
        data = self.cache.read_year(year, allow_incomplete=self.allow_incomplete)
        if data is None:
            raise RuntimeError(
                f"MODIS pixel cache {self.cache.year_path(year)} cannot be read; delete it or set "
                f"{PIXEL_CACHE_REFRESH_ENV}=1 to download the year again."
            )
        return data

    def __contains__(self, year: object) -> bool:
        try:
            return int(year) in self.years  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False

    def __iter__(self) -> collections.abc.Iterator[int]:
        return iter(self.years)

    def __len__(self) -> int:
        return len(self.years)
