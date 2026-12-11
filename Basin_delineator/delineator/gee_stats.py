"""Basin statistics from Google Earth Engine (GEE): DEM mean and MODIS snow-cover fraction (SCF).

Pixel route (SPHY models): `fetch_monthly_pixel_counts` returns monthly snow and clear-sky
pixel-day counts of every native MODIS pixel of a window (computePixels); masking is local
(modis_pixels.py). Region route (delineation-only basins): `basin_snow_stats_by_collection`
reduces a basin polygon on the native MODIS grid.
"""

from __future__ import annotations

import concurrent.futures
import datetime as _dt
import math
import os
import re
import threading
import time
from collections.abc import Mapping
from typing import Any, Callable, Dict, Iterable, List, Sequence, Tuple

import ee
import numpy as np
import pandas as pd


# Daily NDSI products; a pixel is snow when NDSI_Snow_Cover exceeds the threshold
# (GEE_SNOW_NDSI_THRESHOLD of hydromodel_config.py).
MODIS_TERRA_AQUA_DAILY_NDSI_COLLECTION = "MODIS/061/MOD10A1+MYD10A1"
MODIS_DAILY_NDSI_SNOW_THRESHOLD = 40
MODIS_TERRA_DAILY_NDSI = "MODIS/061/MOD10A1"
MODIS_AQUA_DAILY_NDSI = "MODIS/061/MYD10A1"
MODIS_DAILY_NDSI_COLLECTIONS = (MODIS_TERRA_DAILY_NDSI, MODIS_AQUA_DAILY_NDSI)
MODIS_DAILY_NDSI_BAND = "NDSI_Snow_Cover"

# Native MODIS sinusoidal grid of MOD10A1/MYD10A1 as reported by Earth Engine: sphere radius,
# pixel size and upper-left origin [m]; modis_pixels.py uses the same grid.
MODIS_SPHERE_RADIUS_M = 6371007.181
MODIS_PIXEL_WIDTH_M = 463.3127165279165
MODIS_PIXEL_HEIGHT_M = 463.3127165279167
MODIS_GRID_ORIGIN_X_M = -20015109.354
MODIS_GRID_ORIGIN_Y_M = 10007554.677003
MODIS_GRID_COLUMNS = 86400
MODIS_GRID_ROWS = 43200
# Tolerances [m]: pixel size (drift < 0.1 mm across the grid); origin, radius and window offsets.
MODIS_GRID_SIZE_TOLERANCE_M = 1e-9
MODIS_GRID_TOLERANCE_M = 1e-3
# Earth Engine transform order [scaleX, shearX, translateX, shearY, scaleY, translateY].
MODIS_GRID_TRANSFORM = (
    MODIS_PIXEL_WIDTH_M, 0.0, MODIS_GRID_ORIGIN_X_M,
    0.0, -MODIS_PIXEL_HEIGHT_M, MODIS_GRID_ORIGIN_Y_M,
)
# Reduction scale [m] of a region request without the native grid (the daily products use the native grid).
MODIS_NATIVE_SCALE_M = MODIS_PIXEL_WIDTH_M
# Earth Engine codes of the MODIS sinusoidal sphere.
_MODIS_SINUSOIDAL_CRS_CODES = {"SR-ORG:6974", "SR-ORG:6842"}
# Reduction-grid labels for SCF manifests.
MODIS_PIXEL_REDUCTION_GRID = "MODIS native sinusoidal (computePixels)"
MODIS_REGION_REDUCTION_GRID = "MODIS native sinusoidal (reduceRegion crs/crsTransform)"
# Pixel-cache key of the count definition: snow = NDSI > threshold, valid = 0..100, uint8 sums.
MODIS_PIXEL_COUNTS_VERSION = "gee_computepixels_snow_valid_v1"

# computePixels limits: responses above ~32 MB are split into row strips; at most 32768 pixels a side.
_COMPUTE_PIXELS_MAX_BYTES = int(os.environ.get("HYDRO2GO_GEE_PIXELS_MAX_BYTES") or 32 * 1024 * 1024)
_COMPUTE_PIXELS_MAX_SIDE = 32768
_MIN_SPLIT_ROWS = 16
_PIXEL_FETCH_WORKERS = 8

# Transient errors are retried with exponential backoff; capacity errors make the caller split the request.
_TRANSIENT_GEE_ERROR_TOKENS = (
    "503", "502", "504", "500 internal", "internal error", "backend error", "service unavailable",
    "temporarily unavailable", "deadline exceeded", "deadline_exceeded", "connection reset",
    "connection aborted", "remote end closed", "read timed out", "unavailable", "try again",
    "429", "too many requests", "too many concurrent", "rate limit", "rate exceeded",
    "quota exceeded", "gateway",
)
_CAPACITY_GEE_ERROR_TOKENS = (
    "memory", "too many pixels", "computation timed out", "capacity", "request size",
    "payload size", "response size", "too large",
)
_TIMEOUT_GEE_ERROR_TOKENS = ("deadline", "timed out", "timeout")
_GEE_RETRY_ATTEMPTS = int(os.environ.get("HYDRO2GO_GEE_RETRIES", "4") or 4)
_GEE_RETRY_BASE_DELAY_S = float(os.environ.get("HYDRO2GO_GEE_RETRY_DELAY", "5") or 5)


def _is_capacity_gee_error(exc: BaseException) -> bool:
    """Request too heavy for one Earth Engine call: split it instead of retrying."""
    text = str(exc).lower()
    return any(token in text for token in _CAPACITY_GEE_ERROR_TOKENS)


def _is_transient_gee_error(exc: BaseException) -> bool:
    if _is_capacity_gee_error(exc):
        return False
    text = str(exc).lower()
    return any(token in text for token in _TRANSIENT_GEE_ERROR_TOKENS)


def _should_split_pixel_request(exc: BaseException) -> bool:
    """Capacity errors, and timeouts that persisted through the retries."""
    text = str(exc).lower()
    return _is_capacity_gee_error(exc) or any(token in text for token in _TIMEOUT_GEE_ERROR_TOKENS)


def _call_with_retry(call: Callable[[], Any], label: str, attempts: int | None,
                     base_delay: float | None, sleep) -> Any:
    attempts = max(1, int(_GEE_RETRY_ATTEMPTS if attempts is None else attempts))
    delay = float(_GEE_RETRY_BASE_DELAY_S if base_delay is None else base_delay)
    for attempt in range(1, attempts + 1):
        try:
            return call()
        except Exception as exc:  # ee.EEException, HttpError, socket errors
            if attempt >= attempts or not _is_transient_gee_error(exc):
                raise
            wait = delay * (2 ** (attempt - 1))
            print(f"  ! transient Earth Engine error in {label} (attempt {attempt}/{attempts}); "
                  f"retrying in {wait:.0f} s: {exc}")
            sleep(wait)


def get_info_with_retry(obj: Any, label: str = "Earth Engine request",
                        attempts: int | None = None, base_delay: float | None = None,
                        sleep=time.sleep) -> Any:
    """obj.getInfo() retried on transient errors after base_delay, 2*base_delay, ... seconds."""
    return _call_with_retry(obj.getInfo, label, attempts, base_delay, sleep)


def compute_pixels_with_retry(request: Dict[str, Any], label: str = "computePixels",
                              attempts: int | None = None, base_delay: float | None = None,
                              sleep=time.sleep) -> Any:
    """ee.data.computePixels(request) retried like get_info_with_retry; capacity errors are raised."""
    return _call_with_retry(lambda: ee.data.computePixels(request), label, attempts, base_delay, sleep)


_GEE_PROJECT_HELP = (
    "Register a Cloud project for Earth Engine at "
    "https://code.earthengine.google.com/register, then set GEE_PROJECT in "
    "hydromodel_config.py to that project ID. "
    "See 'Google Earth Engine setup' in docs/reference.md."
)


def init_gee(project: str = "", service_account: str = "", key_file: str = "") -> None:
    """Initialize Earth Engine with a service-account key file, else with an OAuth login."""
    if key_file and not os.path.isfile(key_file):
        print(
            f"GEE key file not found: {key_file}\n"
            "Falling back to personal Earth Engine login (OAuth)."
        )
        service_account = key_file = ""

    if service_account and key_file:
        credentials = ee.ServiceAccountCredentials(service_account, key_file)
        ee.Initialize(credentials, project=project or None)
        return

    project = str(project or "").strip()
    if not project:
        raise ValueError(
            "GEE_PROJECT is empty. Earth Engine login needs a Google Cloud project.\n"
            + _GEE_PROJECT_HELP
        )

    try:
        ee.Initialize(project=project)
    except Exception:
        # gcloud's OAuth client is blocked for Earth Engine scopes; use Earth Engine's own
        # client ("localhost", or "notebook" without a local browser).
        ee.Authenticate(auth_mode=os.environ.get("HYDRO2GO_GEE_AUTH_MODE", "localhost"))
        try:
            ee.Initialize(project=project)
        except Exception as exc:
            raise RuntimeError(
                f"Could not initialize Earth Engine with GEE_PROJECT = {project!r}: {exc}\n"
                + _GEE_PROJECT_HELP
            ) from exc


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def grouped_reducer_values(group: Dict[str, Any], stat: str, expected: int) -> List[float]:
    """The n values of `stat` in one group of a grouped, repeated reducer; NaNs for an empty group."""
    if not group:
        return [float("nan")] * expected
    if stat not in group:
        raise ValueError(
            f"Earth Engine grouped reducer output has no '{stat}' key; keys: {sorted(group)}"
        )
    value = group[stat]
    if isinstance(value, (list, tuple)):
        if len(value) != expected:
            raise ValueError(
                f"Earth Engine grouped reducer '{stat}' has {len(value)} values, expected {expected}"
            )
        return [_safe_float(v) for v in value]
    if expected == 1:
        return [_safe_float(value)]
    raise ValueError(f"Earth Engine grouped reducer '{stat}' is scalar but {expected} values were expected")


def _percentile_steps_and_names(n_bands: int) -> Tuple[List[float], List[str]]:
    if int(n_bands) <= 0:
        raise ValueError("n_bands must be a positive integer")
    steps = [float(value) for value in np.linspace(0, 100, int(n_bands) + 1)[1:-1]]
    names = [f"p{idx}" for idx in range(1, len(steps) + 1)]
    return steps, names


def _region_grid_kwargs(scale: float | None, grid_kwargs: Dict[str, Any] | None) -> Dict[str, Any]:
    """reduceRegion grid arguments: the native MODIS grid without bestEffort, else `scale` with bestEffort."""
    if grid_kwargs:
        return dict(grid_kwargs)
    return {"scale": scale, "bestEffort": True}


def _dem_band_edges_from_percentiles(
    dem_image,
    dem_band: str,
    geom,
    n_bands: int,
    scale: int,
    max_pixels: float,
    tile_scale: int | None = None,
    grid_kwargs: Dict[str, Any] | None = None,
) -> Tuple[List[float], List[float], pd.DataFrame]:
    percentile_steps, percentile_names = _percentile_steps_and_names(n_bands)
    if percentile_steps:
        reducer = ee.Reducer.percentile(percentile_steps, percentile_names).combine(
            reducer2=ee.Reducer.minMax(),
            sharedInputs=True,
        )
    else:
        reducer = ee.Reducer.minMax()
    reduce_kwargs = {
        "reducer": reducer,
        "geometry": geom,
        "maxPixels": max_pixels,
        **_region_grid_kwargs(scale, grid_kwargs),
    }
    if tile_scale is not None:
        reduce_kwargs["tileScale"] = tile_scale
    dem_stats = get_info_with_retry(dem_image.reduceRegion(**reduce_kwargs), "DEM band edges")

    dem_min = _safe_float(dem_stats.get(f"{dem_band}_min"))
    dem_max = _safe_float(dem_stats.get(f"{dem_band}_max"))
    edges = [dem_min]
    for name in percentile_names:
        edges.append(_safe_float(dem_stats.get(f"{dem_band}_{name}")))
    edges.append(dem_max)

    lower = [float(edges[idx]) for idx in range(int(n_bands))]
    upper = [float(edges[idx + 1]) for idx in range(int(n_bands))]
    band_info_df = pd.DataFrame(
        [{"mindem": lower[idx], "maxdem": upper[idx]} for idx in range(len(lower))]
    )
    return lower, upper, band_info_df


def _dem_band_info_and_masks(
    dem_image,
    dem_band: str,
    geom,
    n_bands: int,
    scale: int,
    max_pixels: float,
    tile_scale: int | None = None,
    band_edges: Tuple[List[float], List[float]] | None = None,
    grid_kwargs: Dict[str, Any] | None = None,
) -> Tuple[List[Any], pd.DataFrame, int]:
    """Per-band GEE masks and the band table; bands from band_edges (lower, upper) [m], else DEM percentiles."""
    if band_edges is not None:
        lower_bounds = [float(v) for v in band_edges[0]]
        upper_bounds = [float(v) for v in band_edges[1]]
        if len(lower_bounds) != len(upper_bounds) or len(lower_bounds) != int(n_bands):
            raise ValueError(
                f"band_edges must hold {int(n_bands)} lower and upper values, got "
                f"{len(lower_bounds)} and {len(upper_bounds)}"
            )
        band_info_df = pd.DataFrame(
            [{"mindem": lower_bounds[idx], "maxdem": upper_bounds[idx], "source": "model_dem_equal_count"}
             for idx in range(len(lower_bounds))]
        )
    else:
        lower_bounds, upper_bounds, band_info_df = _dem_band_edges_from_percentiles(
            dem_image,
            dem_band,
            geom,
            int(n_bands),
            scale,
            max_pixels,
            tile_scale=tile_scale,
            grid_kwargs=grid_kwargs,
        )
        band_info_df["source"] = "gee_dem_percentiles"

    masks = []
    band_count = len(lower_bounds)
    for idx, (lower_value, upper_value) in enumerate(zip(lower_bounds, upper_bounds)):
        lower = ee.Number(lower_value)
        upper = ee.Number(upper_value)
        if idx < band_count - 1:
            masks.append(dem_image.gte(lower).And(dem_image.lt(upper)))
        else:
            masks.append(dem_image.gte(lower).And(dem_image.lte(upper)))
    return masks, band_info_df, band_count


def basin_dem_mean(
    geometry,
    dem_image_id: str,
    dem_band: str,
    scale: int = 30,
    max_pixels: float = 1e13,
) -> float:
    """Return mean DEM (m) for a shapely geometry."""
    print("starting GEE STATS DEM")
    geom = ee.Geometry(geometry.__geo_interface__)

    dem_image = ee.Image(dem_image_id).select(dem_band).clip(geom)
    dem_stats = get_info_with_retry(dem_image.reduceRegion(
        reducer=ee.Reducer.mean(),
        geometry=geom,
        scale=scale,
        maxPixels=max_pixels,
        bestEffort=True,
    ), "basin DEM mean")
    return _safe_float(dem_stats.get(dem_band) if dem_stats else None)


def _empty_monthly_timeline(start_year: int, end_year: int) -> pd.DataFrame:
    all_months = pd.date_range(start=f"{start_year}-01-01", end=f"{end_year}-12-31", freq="MS")
    return pd.DataFrame(
        {
            "year": all_months.year,
            "month": all_months.month,
            "date": all_months.strftime("%Y-%m"),
        }
    )


# Daily NDSI products (MOD10A1 / MYD10A1)
def daily_ndsi_collection_ids(snow_collection_id: str | Sequence[str]) -> List[str]:
    """Earth Engine collections of a daily NDSI product key (Terra, Aqua or both) or of a list of ids."""
    if not isinstance(snow_collection_id, str):
        ids = [str(value).strip() for value in snow_collection_id]
        if not ids or not all(ids):
            raise ValueError(f"Empty daily NDSI collection list: {snow_collection_id!r}")
        return ids
    products = {
        MODIS_TERRA_AQUA_DAILY_NDSI_COLLECTION: list(MODIS_DAILY_NDSI_COLLECTIONS),
        MODIS_TERRA_DAILY_NDSI: [MODIS_TERRA_DAILY_NDSI],
        MODIS_AQUA_DAILY_NDSI: [MODIS_AQUA_DAILY_NDSI],
    }
    key = snow_collection_id.strip()
    if key not in products:
        raise ValueError(
            f"Snow collection {snow_collection_id!r} is not a daily MODIS NDSI product. "
            f"Pixel-level SCF needs one of: {', '.join(sorted(products))}."
        )
    return products[key]


def _daily_ndsi_collection(
    collection_ids: Sequence[str],
    snow_band: str,
    geom,
    start_year: int,
    end_year: int,
    end_date: str | None = None,
):
    """Daily images of [start_year, end_year] (end_date exclusive caps it), merged and sorted by time."""
    start = f"{int(start_year)}-01-01"
    end = f"{int(end_year) + 1}-01-01"
    if end_date:
        end = min(end, _dt.date.fromisoformat(str(end_date)).isoformat())
    merged = None
    for collection_id in collection_ids:
        collection = ee.ImageCollection(collection_id)
        if geom is not None:
            collection = collection.filterBounds(geom)
        collection = (
            collection
            .filterDate(start, max(start, end))
            .select(snow_band)
        )
        merged = collection if merged is None else merged.merge(collection)
    return merged.sort("system:time_start")


def _snow_valid_counts(img, snow_band: str = MODIS_DAILY_NDSI_BAND,
                       ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD):
    """uint8 bands snow (valid and NDSI > threshold) and valid (0 <= NDSI <= 100); masked pixels are 0."""
    img = ee.Image(img).select(snow_band)
    valid = img.gte(0).And(img.lte(100))
    snow = img.gt(int(ndsi_snow_threshold)).And(valid)
    return ee.Image.cat(snow.rename("snow"), valid.rename("valid")).unmask(0).toUint8()


def _zero_counts_image():
    """snow/valid zeros (same bands and type as _snow_valid_counts) for empty months."""
    return ee.Image.cat(
        ee.Image.constant(0).rename("snow"),
        ee.Image.constant(0).rename("valid"),
    ).toUint8()


def _month_bounds(year: int, month: int) -> Tuple[str, str]:
    year, month = int(year), int(month)
    start = f"{year:04d}-{month:02d}-01"
    end = f"{year + 1:04d}-01-01" if month == 12 else f"{year:04d}-{month + 1:02d}-01"
    return start, end


# Days after its end during which a year can still gain daily images (modis_pixels.PIXEL_CACHE_FINAL_AFTER).
_OPEN_YEAR_LAG_DAYS = 14


def _utc_today() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()


def open_years(years: Iterable[int], today: _dt.date | None = None) -> List[int]:
    """Years of `years` that may still gain daily images (the current year and early January)."""
    today = today or _utc_today()
    return sorted(int(year) for year in years
                  if today < _dt.date(int(year) + 1, 1, 1) + _dt.timedelta(days=_OPEN_YEAR_LAG_DAYS))


# A collection whose latest image lags another's by more days than this has stopped producing images.
INACTIVE_COLLECTION_LAG_DAYS = 30


def daily_ndsi_end_info(
    collections: str | Sequence[str],
    years: Iterable[int],
    *,
    today: _dt.date | None = None,
) -> Dict[str, Any] | None:
    """Exclusive end date after the last image day of every active collection; None when all years are complete.

    Image counts and pixel counts then see the same images.
    """
    years = [int(year) for year in years]
    if not open_years(years, today):
        return None
    ids = daily_ndsi_collection_ids(collections)
    request = ee.Dictionary({
        collection_id: ee.ImageCollection(collection_id).aggregate_max("system:time_start")
        for collection_id in ids
    })
    raw = get_info_with_retry(request, "MODIS latest image dates")
    if not isinstance(raw, Mapping):
        raise ValueError(f"Unexpected Earth Engine answer for the latest MODIS images: {raw!r}")
    days: Dict[str, _dt.date] = {}
    for collection_id in ids:
        value = raw.get(collection_id)
        if value is None:
            raise ValueError(f"Earth Engine returned no image date for {collection_id}.")
        days[collection_id] = _dt.datetime.fromtimestamp(float(value) / 1000.0, tz=_dt.timezone.utc).date()
    requested_end = _dt.date(max(years) + 1, 1, 1)
    latest = max(days.values())
    inactive = {
        collection_id: day for collection_id, day in days.items()
        if (latest - day).days > INACTIVE_COLLECTION_LAG_DAYS and day < requested_end
    }
    active = [collection_id for collection_id in ids if collection_id not in inactive]
    end = min(days[collection_id] for collection_id in active) + _dt.timedelta(days=1)
    for collection_id, day in inactive.items():
        print(f"Warning: {collection_id} has no image after {day.isoformat()} while "
              f"{', '.join(active)} continue(s) to {latest.isoformat()}; treating it as no longer producing "
              "images (satellite stopped?). Its images up to that day are used; the end date follows the "
              "other collection(s).")
    print(f"MODIS daily images used up to {(end - _dt.timedelta(days=1)).isoformat()} "
          f"(last day in {', '.join(active)}); later images are left to the next run.")
    return {
        "end_date": end.isoformat(),
        "requested_end": requested_end.isoformat(),
        "last_image_date": {collection_id: day.isoformat() for collection_id, day in days.items()},
        "collections_active": active,
        "collections_inactive": {collection_id: day.isoformat() for collection_id, day in inactive.items()},
    }


def daily_ndsi_end_date(
    collections: str | Sequence[str],
    years: Iterable[int],
    *,
    today: _dt.date | None = None,
) -> str | None:
    """end_date of daily_ndsi_end_info ("YYYY-MM-DD", exclusive), or None."""
    info = daily_ndsi_end_info(collections, years, today=today)
    return None if info is None else str(info["end_date"])


def _monthly_snow_valid_sum(collection, year: int, month: int, snow_band: str, ndsi_snow_threshold: int):
    """Σ snow and Σ valid pixel-days of one calendar month; zeros for a month without images."""
    month_ic = collection.filterDate(*_month_bounds(year, month))
    return ee.Image(ee.Algorithms.If(
        month_ic.size().gt(0),
        month_ic.map(lambda img: _snow_valid_counts(img, snow_band, ndsi_snow_threshold)).sum(),
        _zero_counts_image(),
    ))


# Native MODIS grid: projection check, window grid, per-pixel monthly counts
_PROJECTION_CACHE: Dict[Tuple[Tuple[str, ...], str], Dict[str, Any]] = {}
_PROJECTION_LOCK = threading.Lock()
_NUMBER = r"([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)"


def _crs_figure(text: str) -> Tuple[str | None, Any, bool]:
    """(kind, value, explicit) of the Earth figure in a WKT/PROJ string: sphere radius or ellipsoid axes.

    explicit: set by +R, +a/+b or semi_major/semi_minor, which override the GEOGCS SPHEROID.
    """
    match = re.search(r"\+R=" + _NUMBER, text)
    if match:
        return "sphere", float(match.group(1)), True
    for major_pattern, minor_pattern in (
        (r"\+a=" + _NUMBER, r"\+b=" + _NUMBER),
        (r'PARAMETER\[\s*"semi_major"\s*,\s*' + _NUMBER, r'PARAMETER\[\s*"semi_minor"\s*,\s*' + _NUMBER),
    ):
        major = re.search(major_pattern, text, re.IGNORECASE)
        if major:
            minor = re.search(minor_pattern, text, re.IGNORECASE)
            a = float(major.group(1))
            b = float(minor.group(1)) if minor else a
            return ("sphere", a, True) if a == b else ("ellipsoid", (a, b), True)
    spheroid = re.search(r'(?:SPHEROID|ELLIPSOID)\[\s*"[^"]*"\s*,\s*' + _NUMBER + r"\s*,\s*" + _NUMBER,
                         text, re.IGNORECASE)
    if spheroid:
        a, inverse_flattening = float(spheroid.group(1)), float(spheroid.group(2))
        if inverse_flattening == 0:
            return "sphere", a, False
        return "ellipsoid", (a, inverse_flattening), False
    return None, None, False


def _check_modis_crs(collection_id: str, crs_code: str, crs_wkt: str) -> None:
    if crs_wkt:
        text = crs_wkt.lower()
        if "sinusoidal" not in text and "+proj=sinu" not in text:
            raise ValueError(
                f"Earth Engine projection of {collection_id} is not sinusoidal: {crs_wkt[:200]}. "
                "Pixel-level SCF expects the native MODIS sinusoidal grid."
            )
        kind, value, explicit = _crs_figure(crs_wkt)
        if kind == "sphere" and abs(value - MODIS_SPHERE_RADIUS_M) > MODIS_GRID_TOLERANCE_M:
            raise ValueError(
                f"Earth Engine projection of {collection_id} uses sphere radius {value} m; the local "
                f"MODIS grid expects {MODIS_SPHERE_RADIUS_M} m (tolerance {MODIS_GRID_TOLERANCE_M} m)."
            )
        if kind == "ellipsoid" and explicit:
            raise ValueError(
                f"Earth Engine projection of {collection_id} sets an ellipsoid {value}; the local "
                f"MODIS grid expects the sphere of radius {MODIS_SPHERE_RADIUS_M} m."
            )
        if kind != "sphere":
            # Only a GEOGCS spheroid or nothing: the verified transform aligns the arrays.
            print(f"  ! Earth Engine projection of {collection_id} states no MODIS sphere radius "
                  f"({kind or 'none'}: {value}); relying on the verified grid transform.")
        return
    if crs_code.upper() not in _MODIS_SINUSOIDAL_CRS_CODES:
        raise ValueError(
            f"Earth Engine projection of {collection_id} is {crs_code!r}, not the MODIS sinusoidal "
            f"grid ({', '.join(sorted(_MODIS_SINUSOIDAL_CRS_CODES))}); pixel-level SCF cannot use it."
        )


def _check_modis_transform(collection_id: str, transform: Any) -> List[float]:
    try:
        values = [float(v) for v in transform]
    except (TypeError, ValueError):
        values = []
    if len(values) != 6:
        raise ValueError(
            f"Earth Engine projection of {collection_id} has no 6-element transform: {transform!r}."
        )
    size_idx = (0, 1, 3, 4)
    size_dev = max(abs(values[i] - MODIS_GRID_TRANSFORM[i]) for i in size_idx)
    origin_dev = max(abs(values[i] - MODIS_GRID_TRANSFORM[i]) for i in (2, 5))
    deviation = max(size_dev, origin_dev)
    if size_dev > MODIS_GRID_SIZE_TOLERANCE_M or origin_dev > MODIS_GRID_TOLERANCE_M:
        raise ValueError(
            f"Earth Engine grid of {collection_id} {values} differs from the local MODIS grid "
            f"{list(MODIS_GRID_TRANSFORM)} by up to {deviation:.6g} m (tolerance "
            f"{MODIS_GRID_SIZE_TOLERANCE_M} m for the pixel size, {MODIS_GRID_TOLERANCE_M} m for the "
            "origin). The local pixelization (modis_pixels.py) would not line "
            "up with the MODIS pixels; check the MODIS grid constants before fetching SCF."
        )
    return values


def modis_projection_info(
    collections: str | Sequence[str] = MODIS_DAILY_NDSI_COLLECTIONS,
    band: str = MODIS_DAILY_NDSI_BAND,
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Native projection of the MODIS snow collections, checked against the local grid; cached per process.

    Returns {"crs", "crs_code", "crs_wkt", "transform" (Earth Engine order), "collections", "band"}.
    """
    ids = daily_ndsi_collection_ids(collections)
    key = (tuple(ids), str(band))
    with _PROJECTION_LOCK:
        cached = None if refresh else _PROJECTION_CACHE.get(key)
    if cached is not None:
        return {**cached, "transform": list(cached["transform"]), "collections": list(cached["collections"])}

    request = ee.Dictionary({
        collection_id: ee.Image(ee.ImageCollection(collection_id).first()).select(band).projection()
        for collection_id in ids
    })
    raw = get_info_with_retry(request, "MODIS projection")
    if not isinstance(raw, Mapping):
        raise ValueError(f"Unexpected Earth Engine projection answer: {raw!r}")
    verified = []
    for collection_id in ids:
        projection = raw.get(collection_id)
        if not isinstance(projection, Mapping):
            raise ValueError(f"Earth Engine returned no projection for {collection_id}: {projection!r}")
        crs_code = str(projection.get("crs") or "").strip()
        crs_wkt = str(projection.get("wkt") or "").strip()
        if not crs_code and not crs_wkt:
            raise ValueError(f"Earth Engine projection of {collection_id} has no CRS: {dict(projection)!r}")
        _check_modis_crs(collection_id, crs_code, crs_wkt)
        transform = _check_modis_transform(collection_id, projection.get("transform"))
        verified.append((crs_code, crs_wkt, transform))
    crs_code, crs_wkt, transform = verified[0]
    info = {
        "crs": crs_code or crs_wkt,
        "crs_code": crs_code,
        "crs_wkt": crs_wkt,
        "transform": transform,
        "collections": list(ids),
        "band": str(band),
    }
    with _PROJECTION_LOCK:
        _PROJECTION_CACHE[key] = info
    print(f"MODIS grid verified for {', '.join(ids)}: {info['crs'][:60]} {transform}")
    return {**info, "transform": list(transform), "collections": list(ids)}


def modis_reduce_region_kwargs(projection: Mapping[str, Any]) -> Dict[str, Any]:
    """reduceRegion arguments that reduce exactly on the native MODIS grid (no scale)."""
    return {"crs": ee.Projection(projection["crs"]), "crsTransform": list(projection["transform"])}


def _affine_values(value: Any) -> Tuple[float, ...]:
    """(a, b, c, d, e, f) = (scaleX, shearX, translateX, shearY, scaleY, translateY)."""
    if all(hasattr(value, name) for name in "abcdef"):  # rasterio / affine.Affine
        return tuple(float(getattr(value, name)) for name in "abcdef")
    if isinstance(value, Mapping) and "scaleX" in value:  # Earth Engine PixelGrid affineTransform
        return tuple(float(value.get(name, 0.0)) for name in
                     ("scaleX", "shearX", "translateX", "shearY", "scaleY", "translateY"))
    values = [float(v) for v in value]
    if len(values) not in (6, 9):
        raise ValueError(f"MODIS window affine must have 6 values (a, b, c, d, e, f), got {value!r}")
    return tuple(values[:6])


def _window_fields(window: Any) -> Tuple[int, int, int, int]:
    """(col0, row0, width, height) of a window on the global MODIS grid; an optional affine is checked."""
    if isinstance(window, Mapping):
        fields = window
    elif hasattr(window, "col0") or hasattr(window, "col_off"):  # dataclass, namedtuple, rasterio Window
        fields = {name: getattr(window, name, None)
                  for name in ("col0", "col_off", "row0", "row_off", "width", "height", "transform", "affine")}
    elif isinstance(window, (tuple, list)) and len(window) in (4, 5):
        fields = dict(zip(("col0", "row0", "width", "height", "transform"), window))
    else:
        raise ValueError(f"Unsupported MODIS window: {window!r}")

    def get(*names):
        return next((fields[name] for name in names if fields.get(name) is not None), None)

    raw = [get("col0", "col_off"), get("row0", "row_off"), get("width"), get("height")]
    if any(value is None for value in raw):
        raise ValueError(f"MODIS window needs col0, row0, width and height: {window!r}")
    col0, row0, width, height = (int(value) for value in raw)
    if any(int(value) != float(value) for value in raw):
        raise ValueError(f"MODIS window offsets and size must be integers: {window!r}")
    if col0 < 0 or row0 < 0 or width <= 0 or height <= 0 \
            or col0 + width > MODIS_GRID_COLUMNS or row0 + height > MODIS_GRID_ROWS:
        raise ValueError(
            f"MODIS window col0={col0} row0={row0} width={width} height={height} is not inside the "
            f"{MODIS_GRID_COLUMNS} x {MODIS_GRID_ROWS} MODIS grid."
        )
    affine = get("transform", "affine")
    if affine is not None:
        a, b, c, d, e, f = _affine_values(affine)
        expected = (MODIS_PIXEL_WIDTH_M, 0.0, MODIS_GRID_ORIGIN_X_M + col0 * MODIS_PIXEL_WIDTH_M,
                    0.0, -MODIS_PIXEL_HEIGHT_M, MODIS_GRID_ORIGIN_Y_M - row0 * MODIS_PIXEL_HEIGHT_M)
        deviation = max(abs(x - y) for x, y in zip((a, b, c, d, e, f), expected))
        if deviation > MODIS_GRID_TOLERANCE_M:
            raise ValueError(
                f"MODIS window affine {(a, b, c, d, e, f)} is not col0={col0}, row0={row0} on the MODIS "
                f"grid (expected {expected}; deviation {deviation:.6g} m)."
            )
    return col0, row0, width, height


def _pixel_grid(projection: Mapping[str, Any], col0: int, row0: int, width: int, height: int) -> Dict[str, Any]:
    scale_x, shear_x, translate_x, shear_y, scale_y, translate_y = (float(v) for v in projection["transform"])
    grid: Dict[str, Any] = {
        "dimensions": {"width": int(width), "height": int(height)},
        "affineTransform": {
            "scaleX": scale_x,
            "shearX": shear_x,
            "translateX": translate_x + int(col0) * scale_x,
            "shearY": shear_y,
            "scaleY": scale_y,
            "translateY": translate_y + int(row0) * scale_y,
        },
    }
    if projection.get("crs_code"):
        grid["crsCode"] = projection["crs_code"]
    else:
        grid["crsWkt"] = projection.get("crs_wkt") or projection["crs"]
    return grid


def modis_pixel_grid(window: Any, projection: Mapping[str, Any]) -> Dict[str, Any]:
    """computePixels grid (crs, affine, dimensions) of a MODIS window: the native pixels, no resampling."""
    return _pixel_grid(projection, *_window_fields(window))


def monthly_image_counts(
    start_year: int,
    end_year: int,
    collections: str | Sequence[str] = MODIS_DAILY_NDSI_COLLECTIONS,
    band: str = MODIS_DAILY_NDSI_BAND,
    *,
    end_date: str | None = None,
) -> Dict[int, np.ndarray]:
    """Daily images per calendar month, {year: int32[12]}, of the collection fetch_monthly_pixel_counts sums."""
    start_year, end_year = int(start_year), int(end_year)
    if end_year < start_year:
        raise ValueError(f"end_year {end_year} is before start_year {start_year}")
    ids = daily_ndsi_collection_ids(collections)
    collection = _daily_ndsi_collection(ids, band, None, start_year, end_year, end_date)
    months = [(year, month) for year in range(start_year, end_year + 1) for month in range(1, 13)]
    sizes = ee.List([collection.filterDate(*_month_bounds(year, month)).size() for year, month in months])
    values = get_info_with_retry(sizes, f"MODIS image counts {start_year}-{end_year}")
    if not isinstance(values, (list, tuple)) or len(values) != len(months):
        raise ValueError(f"Expected {len(months)} monthly image counts from Earth Engine, got {values!r}")
    counts = np.asarray([int(value) for value in values], dtype=np.int32).reshape(-1, 12)
    return {year: counts[index].copy() for index, year in enumerate(range(start_year, end_year + 1))}


def _pixel_band_names(month: int) -> Tuple[str, str]:
    return f"snow_{int(month):02d}", f"valid_{int(month):02d}"


def _monthly_pixel_count_image(collection, year: int, months: Sequence[int], snow_band: str,
                               ndsi_snow_threshold: int):
    """One uint8 image with bands snow_MM, valid_MM for each requested month."""
    images = [
        _monthly_snow_valid_sum(collection, year, month, snow_band, ndsi_snow_threshold)
        .rename(list(_pixel_band_names(month)))
        for month in months
    ]
    # unmask(0, False): no masked pixel anywhere in the requested grid.
    return ee.Image.cat(*images).unmask(0, False).toUint8()


def _row_strips(height: int, width: int, n_bands: int, max_bytes: int) -> List[Tuple[int, int]]:
    """Row ranges whose uint8 response (width x rows x bands bytes) stays below max_bytes."""
    rows = max(1, min(_COMPUTE_PIXELS_MAX_SIDE, int(max_bytes) // max(1, int(width) * int(n_bands))))
    count = math.ceil(int(height) / rows)
    edges = [round(index * int(height) / count) for index in range(count + 1)]
    return [(edges[index], edges[index + 1]) for index in range(count)]


def _pixel_band(array: np.ndarray, name: str, band_names: Sequence[str], height: int, width: int) -> np.ndarray:
    """One band of a computePixels NUMPY_NDARRAY answer as uint8 [height, width]."""
    if array.dtype.names:
        if name not in array.dtype.names:
            raise ValueError(f"computePixels answer lacks band {name!r}; bands: {array.dtype.names}")
        values = np.asarray(array[name])
    else:  # plain [rows, cols, bands] array in request order
        values = np.asarray(array)[..., list(band_names).index(name)]
    if values.shape != (height, width):
        raise ValueError(f"computePixels band {name} has shape {values.shape}, expected {(height, width)}")
    if values.dtype != np.uint8:
        if values.size and (np.nanmin(values) < 0 or np.nanmax(values) > 255):
            raise ValueError(f"computePixels band {name} is outside the uint8 range")
        values = values.astype(np.uint8)
    return values


class _PixelFetch:
    """Fixed inputs of one window-year fetch (shared by the split requests)."""

    def __init__(self, collection, year, band, threshold, projection, col0, row0, width, label):
        self.collection = collection
        self.year = int(year)
        self.band = band
        self.threshold = int(threshold)
        self.projection = projection
        self.col0 = int(col0)
        self.row0 = int(row0)
        self.width = int(width)
        self.label = label
        self.requests = 0


def _fetch_pixel_block(job: _PixelFetch, months: List[int], row_start: int, row_stop: int
                       ) -> Tuple[np.ndarray, np.ndarray]:
    """snow, valid uint8 [months, rows, width]; capacity errors split by half-years, months, then rows."""
    height = row_stop - row_start
    names = [name for month in months for name in _pixel_band_names(month)]
    request = {
        "expression": _monthly_pixel_count_image(job.collection, job.year, months, job.band, job.threshold),
        "fileFormat": "NUMPY_NDARRAY",
        "grid": _pixel_grid(job.projection, job.col0, job.row0 + row_start, job.width, height),
    }
    label = (f"{job.label} {job.year} months {months[0]:02d}-{months[-1]:02d} "
             f"rows {row_start}-{row_stop}")
    try:
        job.requests += 1
        array = compute_pixels_with_retry(request, label)
    except Exception as exc:
        if not _should_split_pixel_request(exc):
            raise
        if len(months) > 1:
            parts = [months[:6], months[6:]] if len(months) > 6 else [[month] for month in months]
            print(f"  ! Earth Engine capacity/timeout error for {label}; splitting into "
                  f"{len(parts)} requests by month: {exc}")
            blocks = [_fetch_pixel_block(job, part, row_start, row_stop) for part in parts]
            return (np.concatenate([block[0] for block in blocks], axis=0),
                    np.concatenate([block[1] for block in blocks], axis=0))
        if height > _MIN_SPLIT_ROWS:
            middle = row_start + height // 2
            print(f"  ! Earth Engine capacity/timeout error for {label}; splitting the rows in two: {exc}")
            top = _fetch_pixel_block(job, months, row_start, middle)
            bottom = _fetch_pixel_block(job, months, middle, row_stop)
            return np.concatenate([top[0], bottom[0]], axis=1), np.concatenate([top[1], bottom[1]], axis=1)
        raise
    array = np.asarray(array)
    snow = np.stack([_pixel_band(array, _pixel_band_names(m)[0], names, height, job.width) for m in months])
    valid = np.stack([_pixel_band(array, _pixel_band_names(m)[1], names, height, job.width) for m in months])
    return snow, valid


def _checked_image_count(image_count: Any, year: int) -> np.ndarray:
    counts = np.asarray(image_count, dtype=np.int64).reshape(-1)
    if counts.shape != (12,) or (counts < 0).any():
        raise ValueError(f"image_count of {year} must be 12 non-negative integers, got {image_count!r}")
    if counts.max() > 255:
        raise ValueError(
            f"{year} has up to {int(counts.max())} daily images in one month; uint8 pixel-day counts "
            "hold at most 255 (check the collection list for duplicates)."
        )
    return counts.astype(np.int32)


def fetch_monthly_pixel_counts(
    window: Any,
    year: int,
    collections: str | Sequence[str] = MODIS_DAILY_NDSI_COLLECTIONS,
    band: str = MODIS_DAILY_NDSI_BAND,
    threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
    *,
    image_count: Sequence[int] | None = None,
    end_date: str | None = None,
    projection: Mapping[str, Any] | None = None,
    max_bytes: int | None = None,
    label: str = "MODIS pixel counts",
) -> Dict[str, np.ndarray]:
    """Monthly snow and clear-sky pixel-day counts of every native MODIS pixel of a window in one year.

    window: (col0, row0, width, height [, affine]) on the global MODIS grid; image_count and end_date
    must come from the same monthly_image_counts call. Returns {"snow": uint8[12, H, W],
    "valid": uint8[12, H, W], "image_count": int32[12]}, rows north to south.
    """
    year = int(year)
    ids = daily_ndsi_collection_ids(collections)
    col0, row0, width, height = _window_fields(window)
    if width > _COMPUTE_PIXELS_MAX_SIDE:
        raise ValueError(f"MODIS window is {width} pixels wide; computePixels allows {_COMPUTE_PIXELS_MAX_SIDE}.")
    projection = dict(projection) if projection is not None else modis_projection_info(ids, band)
    if image_count is None:
        if end_date is None:
            end_date = daily_ndsi_end_date(ids, [year])
        image_count = monthly_image_counts(year, year, ids, band, end_date=end_date)[year]
    image_count = _checked_image_count(image_count, year)

    limit = int(max_bytes or _COMPUTE_PIXELS_MAX_BYTES)
    strips = _row_strips(height, width, 24, limit)
    job = _PixelFetch(_daily_ndsi_collection(ids, band, None, year, year, end_date), year, band, threshold,
                      projection, col0, row0, width, label)
    snow = np.zeros((12, height, width), dtype=np.uint8)
    valid = np.zeros((12, height, width), dtype=np.uint8)
    for row_start, row_stop in strips:
        block_snow, block_valid = _fetch_pixel_block(job, list(range(1, 13)), row_start, row_stop)
        snow[:, row_start:row_stop] = block_snow
        valid[:, row_start:row_stop] = block_valid

    if (snow > valid).any():
        raise ValueError(f"{label} {year}: snow pixel-days exceed clear-sky pixel-days; inconsistent answer.")
    month_max = valid.reshape(12, -1).max(axis=1)
    too_many = np.flatnonzero(month_max > image_count)
    if too_many.size:
        month = int(too_many[0]) + 1
        raise ValueError(
            f"{label} {year}-{month:02d}: a pixel has {int(month_max[month - 1])} clear-sky days but the "
            f"month has {int(image_count[month - 1])} images; the collection or the grid is inconsistent."
        )
    print(f"  * {label} {year}: {height} x {width} pixels, {job.requests} computePixels request(s)",
          flush=True)
    return {"snow": snow, "valid": valid, "image_count": image_count}


def fetch_monthly_pixel_counts_for_years(
    window: Any,
    years: Iterable[int],
    collections: str | Sequence[str] = MODIS_DAILY_NDSI_COLLECTIONS,
    band: str = MODIS_DAILY_NDSI_BAND,
    threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
    *,
    max_workers: int = _PIXEL_FETCH_WORKERS,
    image_counts: Mapping[int, Sequence[int]] | None = None,
    end_date: str | None = None,
    projection: Mapping[str, Any] | None = None,
    on_result: Callable[[int, Dict[str, np.ndarray]], None] | None = None,
    keep_results: bool = True,
    max_bytes: int | None = None,
    label: str = "MODIS pixel counts",
) -> Dict[int, Dict[str, np.ndarray]]:
    """fetch_monthly_pixel_counts for several years in threads; on_result(year, counts) runs as each completes."""
    years = sorted({int(year) for year in years})
    if not years:
        return {}
    ids = daily_ndsi_collection_ids(collections)
    _window_fields(window)
    projection = dict(projection) if projection is not None else modis_projection_info(ids, band)
    if image_counts is None:
        if end_date is None:
            end_date = daily_ndsi_end_date(ids, years)
        image_counts = monthly_image_counts(years[0], years[-1], ids, band, end_date=end_date)
    missing = [year for year in years if year not in image_counts]
    if missing:
        raise ValueError(f"image_counts lacks years {missing}")
    workers = max(1, min(int(max_workers), len(years)))
    print(f"Fetching MODIS pixel counts for {len(years)} year(s) with {workers} worker(s)")
    results: Dict[int, Dict[str, np.ndarray]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(
                fetch_monthly_pixel_counts, window, year, ids, band, threshold,
                image_count=image_counts[year], end_date=end_date, projection=projection,
                max_bytes=max_bytes, label=label,
            ): year
            for year in years
        }
        try:
            for future in concurrent.futures.as_completed(futures):
                year = futures[future]
                counts = future.result()
                if on_result is not None:
                    on_result(year, counts)
                if keep_results:
                    results[year] = counts
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return results


def _basin_monthly_scf_daily_ndsi_binary(
    geometry,
    dem_image_id: str,
    dem_band: str,
    snow_collection_id: str,
    snow_band: str,
    collection_ids: list[str],
    method_label: str,
    start_year: int = 2001,
    end_year: int = 2025,
    n_bands: int = 5,
    scale: float | None = None,
    max_pixels: float = 1e13,
    max_workers: int = 8,
    band_edges: Tuple[List[float], List[float]] | None = None,
    ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
) -> Dict[str, Any]:
    """Monthly SCF [%] of a basin polygon from daily NDSI on the native MODIS grid (`scale` is ignored).

    SCF of a zone = 100 * sum of snow pixel-days / sum of valid pixel-days;
    valid_fraction = valid pixel-days / (zone pixels * images of the month).
    """

    print("starting GEE STATS DEM")
    geom = ee.Geometry(geometry.__geo_interface__)
    dem_image = ee.Image(dem_image_id).select(dem_band).clip(geom)
    grid_kwargs = modis_reduce_region_kwargs(modis_projection_info(collection_ids, snow_band))

    # All elevation zones are reduced in one request.
    band_masks, band_info_df, n_bands = _dem_band_info_and_masks(
        dem_image,
        dem_band,
        geom,
        n_bands,
        scale,
        max_pixels,
        band_edges=band_edges,
        grid_kwargs=grid_kwargs,
    )

    zone_image = ee.Image(0).rename("zone").updateMask(dem_image.mask())
    for idx, mask in enumerate(band_masks, start=1):
        zone_image = zone_image.where(mask, idx)
    zone_image = zone_image.toInt()

    def _zone_pixel_counts() -> dict[int, float]:
        pixel_stats = get_info_with_retry(
            ee.Image(1)
            .rename("pixel")
            .updateMask(dem_image.mask())
            .addBands(zone_image)
            .reduceRegion(
                reducer=ee.Reducer.count().group(groupField=1, groupName="zone"),
                geometry=geom,
                maxPixels=max_pixels,
                **grid_kwargs,
            ),
            "SCF zone pixel counts",
        )
        counts: dict[int, float] = {}
        for group in (pixel_stats or {}).get("groups", []):
            zone = group.get("zone")
            if zone is None:
                continue
            counts[int(zone)] = _safe_float(group.get("count"))
        return counts

    zone_pixel_counts = _zone_pixel_counts()
    basin_pixel_count = sum(
        count for count in zone_pixel_counts.values() if pd.notna(count)
    )

    base_ic = _daily_ndsi_collection(
        collection_ids,
        snow_band,
        geom,
        start_year,
        end_year,
    )
    total_images = get_info_with_retry(base_ic.size(), "snow image count")
    if total_images == 0:
        raise ValueError(
            f"No snow images found for collection '{snow_collection_id}' in {start_year}-{end_year}."
        )

    print(
        "Processing daily NDSI SCF "
        f"for {start_year}-{end_year}: images={total_images}, zones={n_bands}"
    )

    band_rows = {idx: [] for idx in range(1, n_bands + 1)}
    basin_rows = []

    def _daily_counts(img):
        # Unmasked 0/1 flags; the zone image (DEM mask) limits the reduction.
        return _snow_valid_counts(img, snow_band, ndsi_snow_threshold)

    def _empty_month_row(year: int, month: int) -> dict[str, float | int]:
        return {
            "year": year,
            "month": month,
            "mean": float("nan"),
            "valid_fraction": float("nan"),
            "image_count": 0.0,
        }

    grouped_reducer = ee.Reducer.sum().repeat(2).group(groupField=2, groupName="zone")
    # Zero counts for months without any image.
    zero_counts = _zero_counts_image()

    def _is_capacity_error(exc: Exception) -> bool:
        text = str(exc).lower()
        return any(token in text for token in ("memory", "too many", "computation timed out", "capacity", "quota"))

    def _fetch_month(task, tile_scale=None):
        """One month per request (fallback path); tile_scale lowers GEE memory per tile."""
        year, month = task
        start_date = f"{year}-{month:02d}-01"
        end_date = f"{year + 1}-01-01" if month == 12 else f"{year}-{month + 1:02d}-01"
        month_ic = base_ic.filterDate(start_date, end_date)
        image_count = int(get_info_with_retry(month_ic.size(), f"image count {year}-{month:02d}"))
        if image_count == 0:
            return [(year, month, 0, {})]
        monthly_counts = month_ic.map(_daily_counts).sum()
        reduce_kwargs = dict(reducer=grouped_reducer, geometry=geom, maxPixels=max_pixels, **grid_kwargs)
        if tile_scale is not None:
            reduce_kwargs["tileScale"] = tile_scale
        try:
            grouped = get_info_with_retry(monthly_counts.addBands(zone_image).reduceRegion(**reduce_kwargs),
                                          f"SCF {year}-{month:02d}")
        except ee.EEException as exc:
            if tile_scale is None and _is_capacity_error(exc):
                print(f"  ! GEE capacity error for {year}-{month:02d}; retrying with tileScale=4: {exc}")
                return _fetch_month(task, tile_scale=4)
            raise
        return [(year, month, image_count, grouped)]

    def _fetch_year(task):
        """One request per year: the 12 monthly reductions are built server-side."""
        (year,) = task

        def per_month(month):
            month = ee.Number(month)
            start = ee.Date.fromYMD(year, month, 1)
            month_ic = base_ic.filterDate(start, start.advance(1, "month"))
            # Same expression as the monthly path, so both give identical results.
            monthly_counts = ee.Image(ee.Algorithms.If(
                month_ic.size().gt(0), month_ic.map(_daily_counts).sum(), zero_counts))
            grouped = monthly_counts.addBands(zone_image).reduceRegion(
                reducer=grouped_reducer,
                geometry=geom,
                maxPixels=max_pixels,
                **grid_kwargs,
            )
            return ee.Dictionary({
                "month": month,
                "image_count": month_ic.size(),
                "groups": ee.Dictionary(grouped).get("groups", ee.List([])),
            })

        try:
            results = get_info_with_retry(ee.List.sequence(1, 12).map(per_month), f"SCF year {year}")
        except ee.EEException as exc:
            if not _is_capacity_error(exc):
                raise
            # Large basins can exceed the memory of a yearly request: one request per month.
            print(f"  ! GEE capacity error for year {year}; falling back to monthly requests: {exc}")
            return [row for month in range(1, 13) for row in _fetch_month((year, month))]
        out = []
        for item in results:
            month = int(item["month"])
            image_count = int(item.get("image_count") or 0)
            grouped = {"groups": item.get("groups") or []} if image_count else {}
            out.append((year, month, image_count, grouped))
        return out

    batch = os.environ.get("HYDRO2GO_GEE_SCF_BATCH", "year").strip().lower()
    if batch == "month":
        tasks = [(year, month) for year in range(start_year, end_year + 1) for month in range(1, 13)]
        fetch = _fetch_month
    else:
        tasks = [(year,) for year in range(start_year, end_year + 1)]
        fetch = _fetch_year
    worker_count = max(1, min(8, int(max_workers)))
    print(f"Fetching {len(tasks)} {batch}ly NDSI reduction request(s) with {worker_count} workers")
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        # map preserves the chronological order; aggregation stays on this thread.
        for year, month, image_count, grouped in (row for rows in executor.map(fetch, tasks) for row in rows):
            if month == 12:
                print(f"  * Completed daily NDSI year {year}", flush=True)
            if image_count == 0:
                for idx in range(1, n_bands + 1):
                    band_rows[idx].append(_empty_month_row(year, month))
                basin_rows.append(_empty_month_row(year, month))
                continue

            groups = grouped.get("groups", []) if grouped else []
            zone_lookup = {
                int(group.get("zone")): group
                for group in groups
                if group.get("zone") is not None
            }
            basin_snow_sum = 0.0
            basin_valid_sum = 0.0

            for idx in range(1, n_bands + 1):
                group = zone_lookup.get(idx, {})
                snow_sum, valid_sum = grouped_reducer_values(group, "sum", 2)
                mean = (snow_sum / valid_sum * 100.0) if pd.notna(valid_sum) and valid_sum > 0 else float("nan")
                pixel_count = zone_pixel_counts.get(idx, float("nan"))
                valid_fraction = (
                    valid_sum / (pixel_count * image_count)
                    if pd.notna(valid_sum)
                    and pd.notna(pixel_count)
                    and pixel_count > 0
                    and image_count > 0
                    else float("nan")
                )
                band_rows[idx].append(
                    {
                        "year": year,
                        "month": month,
                        "mean": mean,
                        "valid_fraction": valid_fraction,
                        "image_count": float(image_count),
                    }
                )
                if pd.notna(snow_sum):
                    basin_snow_sum += snow_sum
                if pd.notna(valid_sum):
                    basin_valid_sum += valid_sum

            basin_mean = (
                basin_snow_sum / basin_valid_sum * 100.0
                if basin_valid_sum > 0
                else float("nan")
            )
            basin_valid_fraction = (
                basin_valid_sum / (basin_pixel_count * image_count)
                if basin_pixel_count > 0 and image_count > 0
                else float("nan")
            )
            basin_rows.append(
                {
                    "year": year,
                    "month": month,
                    "mean": basin_mean,
                    "valid_fraction": basin_valid_fraction,
                    "image_count": float(image_count),
                }
            )

    timeline = _empty_monthly_timeline(start_year, end_year)
    band_frames = {
        f"band{idx}": timeline.merge(
            pd.DataFrame(rows),
            on=["year", "month"],
            how="left",
        )
        for idx, rows in band_rows.items()
    }
    basin_mean_df = timeline.merge(
        pd.DataFrame(basin_rows),
        on=["year", "month"],
        how="left",
    )
    scf_mean = basin_mean_df["mean"].mean()

    return {
        "bands": band_frames,
        "basin_mean": basin_mean_df,
        "band_info": band_info_df,
        "scf_mean": scf_mean,
        "product": snow_collection_id,
        "method": method_label,
        "units": "percent",
        "ndsi_snow_threshold": int(ndsi_snow_threshold),
        "reduction_grid": MODIS_REGION_REDUCTION_GRID,
        "valid_definition": (
            "valid = 0 <= NDSI_Snow_Cover <= 100; "
            f"snow = NDSI_Snow_Cover > {int(ndsi_snow_threshold)}; "
            "months with zero total valid coverage return NaN; "
            "monthly mean = sum of snow pixel-days / sum of valid pixel-days"
        ),
    }


def basin_monthly_scf_myd10a1(
    geometry,
    dem_image_id: str,
    dem_band: str,
    snow_collection_id: str,
    snow_band: str,
    start_year: int = 2001,
    end_year: int = 2025,
    n_bands: int = 5,
    scale: float | None = None,
    max_pixels: float = 1e13,
    band_edges: Tuple[List[float], List[float]] | None = None,
    ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
) -> Dict[str, Any]:
    """Region-route SCF from Aqua MYD10A1 on the native MODIS grid (`scale` is ignored)."""
    return _basin_monthly_scf_daily_ndsi_binary(
        geometry,
        dem_image_id=dem_image_id,
        dem_band=dem_band,
        snow_collection_id=snow_collection_id,
        snow_band=snow_band,
        collection_ids=[snow_collection_id],
        method_label=(
            "monthly mean of daily binary snow "
            f"(NDSI_Snow_Cover > {int(ndsi_snow_threshold)}) "
            "from MYD10A1, output as percent"
        ),
        start_year=start_year,
        end_year=end_year,
        n_bands=n_bands,
        scale=scale,
        max_pixels=max_pixels,
        band_edges=band_edges,
        ndsi_snow_threshold=ndsi_snow_threshold,
    )


def basin_monthly_scf_mod10a1(
    geometry,
    dem_image_id: str,
    dem_band: str,
    snow_collection_id: str,
    snow_band: str,
    start_year: int = 2001,
    end_year: int = 2025,
    n_bands: int = 5,
    scale: float | None = None,
    max_pixels: float = 1e13,
    band_edges: Tuple[List[float], List[float]] | None = None,
    ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
) -> Dict[str, Any]:
    """Region-route SCF from Terra MOD10A1 on the native MODIS grid (`scale` is ignored)."""
    return _basin_monthly_scf_daily_ndsi_binary(
        geometry,
        dem_image_id=dem_image_id,
        dem_band=dem_band,
        snow_collection_id=snow_collection_id,
        snow_band=snow_band,
        collection_ids=[MODIS_TERRA_DAILY_NDSI],
        method_label=(
            "monthly mean of daily binary snow "
            f"(NDSI_Snow_Cover > {int(ndsi_snow_threshold)}) "
            "from MOD10A1, output as percent"
        ),
        start_year=start_year,
        end_year=end_year,
        n_bands=n_bands,
        scale=scale,
        max_pixels=max_pixels,
        band_edges=band_edges,
        ndsi_snow_threshold=ndsi_snow_threshold,
    )


def basin_monthly_scf_mod10a1_myd10a1(
    geometry,
    dem_image_id: str,
    dem_band: str,
    snow_collection_id: str,
    snow_band: str,
    start_year: int = 2001,
    end_year: int = 2025,
    n_bands: int = 5,
    scale: float | None = None,
    max_pixels: float = 1e13,
    band_edges: Tuple[List[float], List[float]] | None = None,
    ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
) -> Dict[str, Any]:
    """Region-route SCF from Terra MOD10A1 plus Aqua MYD10A1 on the native MODIS grid (`scale` is ignored)."""
    return _basin_monthly_scf_daily_ndsi_binary(
        geometry,
        dem_image_id=dem_image_id,
        dem_band=dem_band,
        snow_collection_id=snow_collection_id,
        snow_band=snow_band,
        collection_ids=list(MODIS_DAILY_NDSI_COLLECTIONS),
        method_label=(
            "monthly mean of daily binary snow "
            f"(NDSI_Snow_Cover > {int(ndsi_snow_threshold)}) "
            "from Terra MOD10A1 plus Aqua MYD10A1, output as percent"
        ),
        start_year=start_year,
        end_year=end_year,
        n_bands=n_bands,
        scale=scale,
        max_pixels=max_pixels,
        band_edges=band_edges,
        ndsi_snow_threshold=ndsi_snow_threshold,
    )


def basin_snow_stats_by_collection(
    geometry,
    dem_image_id: str,
    dem_band: str,
    snow_collection_id: str,
    snow_band: str,
    start_year: int = 2001,
    end_year: int = 2025,
    n_bands: int = 5,
    scale: float | None = None,
    max_pixels: float = 1e13,
    band_edges: Tuple[List[float], List[float]] | None = None,
    ndsi_snow_threshold: int = MODIS_DAILY_NDSI_SNOW_THRESHOLD,
) -> Dict[str, Any]:
    """Monthly SCF [%] per elevation band and basin from the region-route handler of `snow_collection_id`."""
    collection_key = (snow_collection_id or "").strip()
    collection_handlers = {
        MODIS_TERRA_DAILY_NDSI: basin_monthly_scf_mod10a1,
        MODIS_AQUA_DAILY_NDSI: basin_monthly_scf_myd10a1,
        MODIS_TERRA_AQUA_DAILY_NDSI_COLLECTION: basin_monthly_scf_mod10a1_myd10a1,
    }
    if collection_key not in collection_handlers:
        supported = ", ".join(sorted(collection_handlers))
        raise ValueError(
            f"Unsupported GEE snow collection '{snow_collection_id}'. Supported collections: {supported}"
        )
    return collection_handlers[collection_key](
        geometry,
        dem_image_id=dem_image_id,
        dem_band=dem_band,
        snow_collection_id=snow_collection_id,
        snow_band=snow_band,
        start_year=start_year,
        end_year=end_year,
        n_bands=n_bands,
        scale=MODIS_NATIVE_SCALE_M if scale is None else scale,
        max_pixels=max_pixels,
        band_edges=band_edges,
        ndsi_snow_threshold=ndsi_snow_threshold,
    )


def scf_reduction_grid(snow_collection_id: str) -> str:
    """Reduction grid of the region route for `snow_collection_id` (SCF manifest value)."""
    daily_ndsi_collection_ids(snow_collection_id)
    return MODIS_REGION_REDUCTION_GRID
