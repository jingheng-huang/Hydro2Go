"""Checks of a build before delineation and Earth Engine requests: database paths, PREPROCESS_CFG_OVERRIDES,
outlet table, forcing coverage, high_dem and model_res (prepare_SPHYpreprocessCFG.py repeats the per-model checks)."""

from __future__ import annotations

import datetime as _dt
import functools
import json
import math
import os
from pathlib import Path
from typing import Any, Iterable, Mapping

from hydroforcing.catalog import resolve as precipitation_product, coverage as precipitation_coverage
from hydroforcing.temperature_catalog import resolve as temperature_product, coverage as temperature_coverage, selection as temperature_selection

from delineator.config_values import default_database_root, new_cfg_parser, normalize_path_text

REPO_ROOT = Path(__file__).resolve().parents[2]
PREPROCESS_TEMPLATE = REPO_ROOT / "mother_template" / "preprocess" / "SPHY_preprocess_config_template.cfg"
DATABASE_ROOT_TOKEN = "${DATABASE_ROOT}"
DEFAULT_DATABASE_ROOT = default_database_root()

# [Database] keys of the preprocess template that name input files.
FORCING_KEYS = ("prcp_file", "tem_file", "tmax_file", "tmin_file")
DATABASE_FILE_KEYS = FORCING_KEYS + (
    "tem_product_dem_file", "prcp_product_dem_file",
    "dem", "high_dem",
    "glaciershp", "dbcovershp", "ice_depth_file", "gla_id_relation_with_rgi_file",
    "root_field_file", "root_sat_file", "root_wilt_file", "root_dry_file", "root_ksat_file",
    "sub_field_file", "sub_sat_file", "sub_ksat_file", "landuse_file",
)
SOIL_KEYS = ("root_field_file", "root_sat_file", "root_wilt_file", "root_dry_file", "root_ksat_file",
             "sub_field_file", "sub_sat_file", "sub_ksat_file")
GLACIER_KEYS = ("high_dem", "glaciershp", "dbcovershp", "ice_depth_file", "gla_id_relation_with_rgi_file")
# The forcing box is cut with this buffer (degrees) around the model grid (src/main.py get_forcing).
FORCING_CUT_BUFFER_DEG = 0.3


class PreflightError(ValueError):
    """A configuration problem found before the expensive build steps."""


_WARNED: set[str] = set()


def warn_once(message: str) -> None:
    """Print a warning once per process."""
    if message not in _WARNED:
        _WARNED.add(message)
        print("Warning: " + message)


def _blank(value: object) -> bool:
    return value is None or str(value).strip() == ""


# ---------------------------------------------------------------------------
# Preprocess cfg template and per-project overrides
# ---------------------------------------------------------------------------

def generated_template_keys(template_path: str | os.PathLike = PREPROCESS_TEMPLATE) -> dict[str, set[str]]:
    """Keys below '# ==== generated ====' per section (written per model by the build)."""
    generated: dict[str, set[str]] = {}
    section = None
    in_generated = False
    with open(template_path, "r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip()
                in_generated = False
                continue
            if line.startswith("#"):
                if "==== generated ====" in line:
                    in_generated = True
                elif "==== user settings ====" in line:
                    in_generated = False
                continue
            if in_generated and section and "=" in line:
                generated.setdefault(section, set()).add(line.split("=", 1)[0].strip().lower())
    return generated


def normalize_preprocess_overrides(
    overrides: object,
    template_path: str | os.PathLike = PREPROCESS_TEMPLATE,
) -> dict[str, dict[str, str]]:
    """PREPROCESS_CFG_OVERRIDES = {section: {key: value}} checked against the template (case-insensitive);
    unknown and generated keys are errors."""
    if overrides in (None, ""):
        return {}
    if not isinstance(overrides, Mapping):
        raise PreflightError(
            "PREPROCESS_CFG_OVERRIDES must be a dictionary {section: {key: value}}, "
            f"got {type(overrides).__name__}."
        )
    parser = new_cfg_parser()
    with open(template_path, "r", encoding="utf-8") as handle:
        parser.read_file(handle, source=str(template_path))
    sections = {name.lower(): name for name in parser.sections()}
    generated = {name.lower(): keys for name, keys in generated_template_keys(template_path).items()}
    result: dict[str, dict[str, str]] = {}
    for section, values in overrides.items():
        canonical = sections.get(str(section).strip().lower())
        if canonical is None:
            raise PreflightError(
                f"PREPROCESS_CFG_OVERRIDES: unknown section [{section}]; "
                f"the template has {sorted(parser.sections())}."
            )
        if not isinstance(values, Mapping):
            raise PreflightError(f"PREPROCESS_CFG_OVERRIDES[{section!r}] must be a dictionary {{key: value}}.")
        known = {key.lower() for key in parser[canonical]}
        for key, value in values.items():
            name = str(key).strip().lower()
            if name not in known:
                raise PreflightError(
                    f"PREPROCESS_CFG_OVERRIDES: [{canonical}] has no key {key!r} in the preprocess template."
                )
            if name in generated.get(canonical.lower(), set()):
                raise PreflightError(
                    f"PREPROCESS_CFG_OVERRIDES: [{canonical}] {key} is generated per model by the build "
                    "and cannot be overridden (use the outlet table or hydromodel_config.py setting instead)."
                )
            if isinstance(value, bool):
                value = "yes" if value else "no"
            result.setdefault(canonical, {})[name] = str(value)
    return result


def configured_preprocess_overrides() -> dict[str, dict[str, str]]:
    """PREPROCESS_CFG_OVERRIDES of the loaded hydromodel config, validated."""
    import sys

    cfg = sys.modules.get("config")
    return normalize_preprocess_overrides(getattr(cfg, "PREPROCESS_CFG_OVERRIDES", {}) if cfg else {})


def configured_database_root(cfg: Any = None) -> str:
    """SPHY_GLOBAL_DATABASE_DIR of ``cfg`` (default: the loaded hydromodel config)."""
    import sys

    if cfg is None:
        cfg = sys.modules.get("config")
    text = str(getattr(cfg, "SPHY_GLOBAL_DATABASE_DIR", "") or "").strip() if cfg else ""
    if not text:
        return DEFAULT_DATABASE_ROOT
    return os.path.abspath(os.path.expanduser(normalize_path_text(text))).rstrip("/")


def load_preprocess_template(
    database_root: str | None = None,
    overrides: Mapping[str, Mapping[str, str]] | None = None,
    template_path: str | os.PathLike = PREPROCESS_TEMPLATE,
):
    """Template values as the generated cfg will see them: root resolved, overrides applied."""
    root = (database_root or DEFAULT_DATABASE_ROOT).rstrip("/")
    parser = new_cfg_parser()
    with open(template_path, "r", encoding="utf-8") as handle:
        parser.read_file(handle, source=str(template_path))
    for section in parser.sections():
        for key, value in parser[section].items():
            if DATABASE_ROOT_TOKEN in value:
                parser[section][key] = value.replace(DATABASE_ROOT_TOKEN, root)
    for section, values in (overrides or {}).items():
        for key, value in values.items():
            parser[section][key] = str(value).replace(DATABASE_ROOT_TOKEN, root)
    return parser


def template_database_paths(parser, prepare_glacier: bool = True) -> dict[str, str]:
    """{[Database] key: path} of the input files the SPHY preprocess will read."""
    paths: dict[str, str] = {}
    for key in DATABASE_FILE_KEYS:
        if key == "tem_product_dem_file" and temperature_selection([parser.get("Database", k, fallback="") for k in ("tem_file", "tmin_file", "tmax_file")]):
            continue
        if key == "prcp_product_dem_file" and precipitation_product(parser.get("Database", "prcp_file", fallback="")):
            continue  # GEE precipitation uses SRTM materialized on its own native grid.
        if key in GLACIER_KEYS and not prepare_glacier:
            continue
        if key in SOIL_KEYS and parser.get("Database", "soil_source", fallback="").strip().lower() == "soilgrids_sr2006":
            continue  # made from SoilGrids by the preprocess (src/funcs/soil_catalog.py)
        value = parser.get("Database", key, fallback="").strip()
        if value:
            paths[key] = value
    return paths


_OUTLINE_PREFIX = {"rgi6": ("RGI60-", "RGI 6.0"), "rgi7": ("RGI2000-v7.0-G-", "RGI 7.0")}
_FARINOTTI_FILE = "world_glacier_depth100m.tif"  # Farinotti et al. (2019), src/funcs/glacier_catalog.py


def _website_upload(path: str) -> bool:
    """True for a website upload (upload_source.json next to it), already checked against the job's outlines."""
    try:
        record = json.loads((Path(path).parent / "upload_source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and record.get("source") == "user_upload"


def glacier_source_problems(parser) -> tuple[list[str], list[str]]:
    """(errors, warnings): ice thickness (GDAL metadata ICE_THICKNESS_OUTLINES) against the RGI version of glaciershp.

    Farinotti et al. (2019) or an RGI 6.0 IceBoost mosaic with RGI 7.0 outlines is an error; a raster without
    outline metadata with RGI 7.0 outlines is a warning.
    """
    errors, warnings_ = [], []
    shp = os.path.expanduser(normalize_path_text(parser.get("Database", "glaciershp", fallback="").strip()))
    label = None
    if shp and os.path.exists(shp):
        try:
            import pyogrio
            first = pyogrio.read_dataframe(shp, columns=["RGIId"], read_geometry=False, max_features=1)
            rgiid = str(first["RGIId"].iloc[0]) if len(first) else ""
        except Exception as exc:  # unreadable outlines are reported by the glacier stage itself
            rgiid = ""
            warnings_.append(f"glacier outlines {shp}: RGIId not read ({exc})")
        label = next((lab for prefix, lab in _OUTLINE_PREFIX.values() if rgiid.startswith(prefix)), None)
        if rgiid and label is None:
            errors.append(f"preprocess cfg [Database] glaciershp = {shp} has RGIId {rgiid}, neither RGI 6.0 nor 7.0")
    depth = os.path.expanduser(normalize_path_text(parser.get("Database", "ice_depth_file", fallback="").strip()))
    if label and depth and os.path.exists(depth):
        try:
            from osgeo import gdal
            ds = gdal.Open(depth)
            meta = (ds.GetMetadata() or {}) if ds is not None else {}
            ds = None
        except Exception:
            meta = {}
        depth_outlines = meta.get("ICE_THICKNESS_OUTLINES", "").strip()
        if depth_outlines and depth_outlines != label:
            errors.append(f"preprocess cfg [Database] ice_depth_file = {depth} is the {depth_outlines} ice thickness, "
                          f"but the outlines glaciershp = {shp} are {label}")
        if label == "RGI 7.0" and not depth_outlines and not _website_upload(depth):
            fill = "filled from neighbouring cells (input/glacier_ice_thickness_fill.json)"
            if os.path.basename(depth) == _FARINOTTI_FILE:
                errors.append(f"preprocess cfg [Database] ice_depth_file = {depth} is Farinotti et al. (2019), which "
                              f"is RGI 6.0-based and does not match the RGI 7.0 outlines glaciershp = {shp}; use the "
                              "RGI 7.0 IceBoost v2.0 mosaic (ICE_THICKNESS = \"iceboost\").")
            else:
                product = meta.get("ICE_THICKNESS_PRODUCT", "").strip() or "unknown product"
                warnings_.append(f"Ice thickness {depth} ({product}) records no outlines (GDAL metadata "
                                 "ICE_THICKNESS_OUTLINES), so it may not cover the RGI 7.0 outlines; glacier cells "
                                 f"without ice thickness are {fill}.")
    return errors, warnings_


# ---------------------------------------------------------------------------
# Paths of hydromodel_config.py
# ---------------------------------------------------------------------------

def _exists(path: str) -> bool:
    return os.path.exists(os.path.expanduser(normalize_path_text(path)))


def missing_paths(named_paths: Iterable[tuple[str, str]]) -> list[str]:
    """'KEY = path' lines of the entries that are blank or do not exist."""
    problems = []
    for key, path in named_paths:
        if key == "prcp_file" and precipitation_product(path):
            continue
        if key in ("tem_file", "tmin_file", "tmax_file") and temperature_product(path):
            continue
        if _blank(path):
            problems.append(f"{key} is blank")
        elif not _exists(str(path)):
            problems.append(f"{key} = {path}")
    return problems


def config_database_paths(config: Any, observations: bool, boundary_only: bool, *,
                          local_dem_only: bool = False) -> list[tuple[str, str]]:
    """(config key, path) pairs that the requested build stages read."""
    get = lambda name, default="": getattr(config, name, default)  # noqa: E731
    pairs = [("OUTLETS_CSV", get("OUTLETS_CSV"))]
    high_res = bool(get("HIGH_RES", True))
    if not local_dem_only:
        pairs += [("LEVEL2_BASINS_SHP", get("LEVEL2_BASINS_SHP")), ("RIVERS_DIR", get("RIVERS_DIR"))]
        if high_res:
            pairs += [("HIGHRES_CATCHMENTS_DIR", get("HIGHRES_CATCHMENTS_DIR")),
                      ("MERIT_FDIR_DIR", get("MERIT_FDIR_DIR")), ("MERIT_ACCUM_DIR", get("MERIT_ACCUM_DIR"))]
        else:
            pairs.append(("LOWRES_CATCHMENTS_DIR", get("LOWRES_CATCHMENTS_DIR")))
    if boundary_only:
        return pairs
    glacier_products = bool(get("CALC_LOCAL_GMB", True)) or bool(get("CALC_GEE_STATS", True)) or observations
    if glacier_products:
        pairs += [("RGI_V6_SHP", get("RGI_V6_SHP")), ("RGI_V6_ATTRIBUTES_CSV", get("RGI_V6_ATTRIBUTES_CSV"))]
    if bool(get("CALC_LOCAL_GMB", True)) or observations:
        pairs.append(("HUGONNET_CUMUL_CSV", get("HUGONNET_CUMUL_CSV")))
        if str(get("GMB_SOURCE", "hugonnet")).strip().lower() == "barandun":
            pairs.append(("BARANDUN_CSV", get("BARANDUN_CSV")))
    if observations:
        pairs.append(("SPHY_GLOBAL_DATABASE_DIR", get("SPHY_GLOBAL_DATABASE_DIR")))
        if not high_res or local_dem_only:
            pairs += [("MERIT_FDIR_DIR", get("MERIT_FDIR_DIR")), ("MERIT_ACCUM_DIR", get("MERIT_ACCUM_DIR"))]
    return pairs


# ---------------------------------------------------------------------------
# Forcing and DEM coverage
# ---------------------------------------------------------------------------

def _coordinate_range(dataset, names) -> tuple[float, float] | None:
    """Outer cell edges (centre -/+ half a cell) of a regular coordinate axis."""
    import numpy as np

    for name in names:
        if name in dataset.variables:
            values = np.asarray(dataset.variables[name][:], dtype=float).ravel()
            if values.size == 0:
                return None
            half = float(np.median(np.abs(np.diff(np.sort(values))))) / 2.0 if values.size > 1 else 0.0
            return float(values.min()) - half, float(values.max()) + half
    return None


@functools.lru_cache(maxsize=16)
def netcdf_coverage(path: str) -> dict[str, Any]:
    """First/last calendar day and lon/lat range of a forcing NetCDF (reads coordinates only)."""
    import netCDF4

    with netCDF4.Dataset(path, "r") as ds:
        if "time" not in ds.variables:
            raise PreflightError(f"Forcing NetCDF has no time variable: {path}")
        time_var = ds.variables["time"]
        units = getattr(time_var, "units", None)
        if not units:
            raise PreflightError(f"Forcing NetCDF time variable has no units: {path}")
        calendar = getattr(time_var, "calendar", "standard")
        count = len(time_var)
        if count == 0:
            raise PreflightError(f"Forcing NetCDF time axis is empty: {path}")
        first, last = netCDF4.num2date([time_var[0], time_var[count - 1]], units=units, calendar=calendar)
        lon = _coordinate_range(ds, ("longitude", "lon", "x"))
        lat = _coordinate_range(ds, ("latitude", "lat", "y"))
    return {
        "path": path,
        "start": _dt.date(first.year, first.month, first.day),
        "end": _dt.date(last.year, last.month, last.day),
        "lon": lon,
        "lat": lat,
    }


def forcing_coverage(forcing_paths: Mapping[str, str], database_root: str | None = None) -> dict[str, Any]:
    """Common time span and lon/lat box of all forcing files ({key: path})."""
    forcing_paths = dict(forcing_paths)
    original_temperature_path = forcing_paths.get("tem_file", "")
    selected_temperature = temperature_selection([forcing_paths.get(k, '') for k in ("tem_file", "tmin_file", "tmax_file")])
    if selected_temperature:
        for k in ("tem_file", "tmin_file", "tmax_file"):
            forcing_paths[k] = 'gee:' + selected_temperature.key
    missing = missing_paths(forcing_paths.items())
    if missing:
        raise PreflightError("Forcing file(s) not found (preprocess cfg [Database]): " + "; ".join(missing))
    infos = {key: (precipitation_coverage(precipitation_product(path))
                   if key == "prcp_file" and precipitation_product(path)
                   else temperature_coverage(temperature_product(path))
                   if key in ("tem_file", "tmin_file", "tmax_file") and temperature_product(path)
                   else netcdf_coverage(os.path.abspath(normalize_path_text(path))))
             for key, path in forcing_paths.items()}
    product = precipitation_product(forcing_paths.get("prcp_file", ""))
    if product and product.backend == "local":
        reference_root = Path(database_root or os.environ.get("HYDRO2GO_TP_DATABASE_DIR") or DEFAULT_DATABASE_ROOT) / "Forcing" / "CHELSA_prec"
        if not selected_temperature and original_temperature_path:
            reference_root = Path(original_temperature_path).resolve().parents[1] / "CHELSA_prec"
        root = Path(os.environ.get("HYDRO2GO_CHELSA_DIR") or reference_root)
        from hydroforcing.local_database import merged_record
        merged = merged_record(root)
        if merged:
            ready = merged[1]['years']
            ready_grid = merged[1]['grid']
        else:
            ready = []
            for year in range(product.first_year, product.last_year + 1):
                path = root / f"CHELSA_prec_{year}.nc"
                manifest = path.with_suffix(".json")
                if not path.exists() or not manifest.exists():
                    continue
                try:
                    record = json.loads(manifest.read_text())
                    if record.get("product") == product.key and record.get("bytes") == path.stat().st_size:
                        ready.append(year)
                        ready_grid = record["grid"]
                except (OSError, ValueError):
                    continue
        if not ready:
            raise PreflightError(f"The local CHELSA prec database has no complete years: {root}")
        info = infos["prcp_file"]
        info.update(start=_dt.date(min(ready), 1, 1), end=_dt.date(max(ready), 12, 31), available_years=ready)
        grid = ready_grid; transform = grid['affineTransform']; size = grid['dimensions']
        info['lon'] = (transform['translateX'], transform['translateX'] + size['width'] * transform['scaleX'])
        info['lat'] = (transform['translateY'] + size['height'] * transform['scaleY'], transform['translateY'])
    start = max(info["start"] for info in infos.values())
    end = min(info["end"] for info in infos.values())
    lons = [info["lon"] for info in infos.values() if info["lon"]]
    lats = [info["lat"] for info in infos.values() if info["lat"]]
    lon = (max(v[0] for v in lons), min(v[1] for v in lons)) if lons else None
    lat = (max(v[0] for v in lats), min(v[1] for v in lats)) if lats else None
    return {"start": start, "end": end, "lon": lon, "lat": lat, "files": infos}


def forcing_year_span(coverage: Mapping[str, Any]) -> tuple[int, int]:
    """Whole calendar years covered by the forcing (first year starting on 1 Jan, last ending on 31 Dec)."""
    start, end = coverage["start"], coverage["end"]
    first = start.year if (start.month, start.day) == (1, 1) else start.year + 1
    last = end.year if (end.month, end.day) == (12, 31) else end.year - 1
    return first, last


def check_model_years(ys: int, ye: int, coverage: Mapping[str, Any], target: str) -> None:
    """Model years ys..ye (whole years) must lie inside the forcing record."""
    for info in coverage["files"].values():
        if "available_years" in info:
            missing = sorted(set(range(int(ys), int(ye) + 1)) - set(info["available_years"]))
            if missing:
                raise PreflightError(f"CHELSA prec local years not ready: {missing}; no years are skipped")
    first, last = forcing_year_span(coverage)
    if int(ys) < first or int(ye) > last:
        files = ", ".join(sorted(os.path.basename(info["path"]) for info in coverage["files"].values()))
        raise PreflightError(
            f"Model years {int(ys)}-{int(ye)} of '{target}' are outside the forcing record "
            f"{coverage['start']:%Y-%m-%d}..{coverage['end']:%Y-%m-%d} ({files}); whole years "
            f"{first}-{last} are available. Set ys >= {first} / ye <= {last} in the outlet table "
            "(the automatic ys is the first observation year - spinupyears, the automatic ye the last "
            "observation year), or shorten the observation windows (runoff_yrs, ...) or spinupyears."
        )


def check_extent_in_forcing(bounds: tuple[float, float, float, float], coverage: Mapping[str, Any],
                            label: str, buffer: float = FORCING_CUT_BUFFER_DEG) -> None:
    """Error when bounds (lon_min, lat_min, lon_max, lat_max) [deg] leave the forcing cell edges; warning when
    they are closer than buffer [deg] to them (smaller forcing cut)."""
    lon, lat = coverage.get("lon"), coverage.get("lat")
    if not lon or not lat:
        return
    lon_min, lat_min, lon_max, lat_max = bounds
    grid = f"lon {lon[0]:.3f}..{lon[1]:.3f}, lat {lat[0]:.3f}..{lat[1]:.3f}"
    if lon_min < lon[0] or lon_max > lon[1] or lat_min < lat[0] or lat_max > lat[1]:
        raise PreflightError(
            f"{label} (lon {lon_min:.3f}..{lon_max:.3f}, lat {lat_min:.3f}..{lat_max:.3f}) is not inside "
            f"the forcing grid (cell edges {grid})."
        )
    if buffer and (lon_min - buffer < lon[0] or lon_max + buffer > lon[1]
                   or lat_min - buffer < lat[0] or lat_max + buffer > lat[1]):
        warn_once(
            f"{label} lies within {buffer} degrees of the forcing grid edge ({grid}); the forcing cut "
            "around it is smaller than usual (the values are unaffected inside the grid)."
        )


def check_high_dem(path: str, bounds: tuple[float, float, float, float], label: str,
                   max_cells: int = 1_000_000, sample: bool = True,
                   source_key: str = "high_dem") -> list[str]:
    """Error when high_dem does not cover bounds (lon/lat); warnings for a missing nodata value and, with
    sample=True, the nodata share of the box (read with at most max_cells cells)."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import Window, from_bounds

    warnings: list[str] = []
    path = os.path.abspath(normalize_path_text(path))
    with rasterio.open(path) as src:
        box = tuple(bounds)
        if src.crs is not None and not src.crs.is_geographic:
            box = transform_bounds("EPSG:4326", src.crs, *bounds, densify_pts=21)
        left, bottom, right, top = src.bounds
        if box[0] < left or box[2] > right or box[1] < bottom or box[3] > top:
            raise PreflightError(
                f"{source_key} {path} (bounds {left:.3f}, {bottom:.3f}, {right:.3f}, {top:.3f}) does not cover "
                f"{label} ({box[0]:.3f}, {box[1]:.3f}, {box[2]:.3f}, {box[3]:.3f}); elevations "
                "outside it would read as missing."
            )
        if src.nodata is None:
            warnings.append(
                f"{source_key} {os.path.basename(path)} has no nodata value; gaps in it would read as "
                "ordinary elevations (e.g. 0 m)."
            )
        if not sample:
            return warnings
        window = from_bounds(*box, transform=src.transform).round_offsets().round_lengths()
        height, width = max(1, int(window.height)), max(1, int(window.width))
        window = Window(int(window.col_off), int(window.row_off), width, height)
        scale = max(1.0, math.sqrt(height * width / float(max_cells)))
        out_shape = (max(1, int(height / scale)), max(1, int(width / scale)))
        data = src.read(1, window=window, out_shape=out_shape, masked=True)
        missing = float(np.ma.getmaskarray(data).mean()) if data.size else 0.0
        if missing > 0:
            warnings.append(f"{source_key} {os.path.basename(path)}: {missing:.1%} of {label} (sampled) is nodata.")
    return warnings


def check_resolution_multiple(model_res: object, glacier_resolution: object, target: str) -> None:
    """The glacier table needs model_res to be a whole multiple of glacier_resolution."""
    try:
        res = float(model_res)
        glacier = float(glacier_resolution)
    except (TypeError, ValueError):
        raise PreflightError(
            f"model_res {model_res!r} / glacier_resolution {glacier_resolution!r} of '{target}' must be numbers."
        ) from None
    if glacier <= 0 or not math.isfinite(glacier):
        raise PreflightError(f"[Glacier] glacier_resolution must be a positive number, got {glacier_resolution!r}.")
    ratio = res / glacier
    if abs(ratio - round(ratio)) > 1e-9 or round(ratio) < 1:
        raise PreflightError(
            f"model_res {res:g} m of '{target}' is not a whole multiple of the preprocess cfg [Glacier] "
            f"glacier_resolution {glacier:g} m; choose e.g. {max(1, round(ratio)) * glacier:g} m or set "
            "glacier_resolution through PREPROCESS_CFG_OVERRIDES."
        )


# ---------------------------------------------------------------------------
# Whole-build preflight
# ---------------------------------------------------------------------------

def _prepare_rows(gages_df):
    """Rows with prepare_sphy_observations = yes."""
    from delineator.config_values import parse_bool
    from delineator.outlet_table import PREPARE_COL

    if PREPARE_COL not in gages_df.columns:
        print(f"Warning: the outlet table has no {PREPARE_COL} column; no SPHY observations/models are built.")
        return gages_df.iloc[0:0]
    flags = [parse_bool(value, f"{PREPARE_COL} of outlet {oid}", default=False)
             for oid, value in zip(gages_df["id"], gages_df[PREPARE_COL])]
    return gages_df[flags]


def _runoff_problems(row) -> list[str]:
    """Error when a non-blank runoff_data_path does not exist (the file is read even when TR and WR are not calibrated)."""
    from delineator.config_values import parse_bool
    from delineator.outlet_table import RUNOFF_PATH_COL, is_blank_cell, resolve_runoff_path

    if RUNOFF_PATH_COL not in row.index or is_blank_cell(row[RUNOFF_PATH_COL]):
        return []
    calibrated = [
        parse_bool(row.get(f"calibrate_{kind}", ""), f"calibrate_{kind} of outlet {row['id']}", default=True)
        for kind in ("tr", "wr")
    ]
    path = resolve_runoff_path(row[RUNOFF_PATH_COL])
    if os.path.isfile(path):
        return []
    hint = ("" if any(calibrated) else
            " (calibrate_tr and calibrate_wr are no: leave runoff_data_path blank or name an existing file)")
    return [f"outlet {row['id']}: runoff_data_path not found: {path}{hint}"]


def _outlet_content_problems(row) -> list[str]:
    """Content errors of one prepare_sphy_observations=yes row, with the parsers of the later stages."""
    from delineator import prepare_SPHYpreprocessCFG as cfg_stage
    from delineator.outlet_table import (FORCING_CUT_COL, GMB_YRS_COL, MODEL_RES_COL, RUNOFF_PATH_COL, RUNOFF_YRS_COL, SCF_YRS_COL,
                                 SPINUP_COL, WINTER_MONTHS_COL, WR_YRS_COL, YE_COL, YS_COL, is_blank_cell,
                                 parse_winter_months, resolve_runoff_path)
    from delineator.runoff_parse import parse_runoff_file

    oid = str(row["id"])
    problems: list[str] = []

    def filled(col):
        return col in row.index and not is_blank_cell(row[col]) and \
            str(row[col]).strip().lower() not in {"nan", "<na>", "none", "null"}

    def check(col, parser):
        try:
            parser(row[col])
        except (ValueError, TypeError) as exc:
            problems.append(f"outlet {oid}: {exc}")

    for col, example in ((WINTER_MONTHS_COL, "for example 10-3 or 11,12,1,2"),
                         (MODEL_RES_COL, "grid size in metres, for example 1000, 5000 or 10000")):
        if col in row.index and not filled(col):
            problems.append(f"outlet {oid}: {col} is blank; every prepare_sphy_observations=yes row "
                            f"needs it ({example})")
    if filled(WINTER_MONTHS_COL):
        check(WINTER_MONTHS_COL, parse_winter_months)
    if filled(MODEL_RES_COL):
        check(MODEL_RES_COL, cfg_stage._model_resolution)
    for col in (YS_COL, YE_COL):
        if filled(col):
            check(col, lambda value, col=col: _whole_year(value, col))
    if filled(SPINUP_COL):
        check(SPINUP_COL, lambda value: cfg_stage._target_spinup_years(row.to_frame().T, oid))
    if filled(FORCING_CUT_COL):
        check(FORCING_CUT_COL, cfg_stage._parse_forcing_cut_cell)
    for col in (RUNOFF_YRS_COL, WR_YRS_COL, SCF_YRS_COL, GMB_YRS_COL):
        if filled(col):
            check(col, lambda value, col=col: cfg_stage._parse_year_range_cell(value, col))
    if filled(RUNOFF_PATH_COL):
        path = resolve_runoff_path(row[RUNOFF_PATH_COL])
        if os.path.isfile(path):  # a missing file is reported by _runoff_problems
            try:
                parse_runoff_file(path)
            except Exception as exc:  # any unreadable layout is a table problem, not a traceback
                problems.append(f"outlet {oid}: {exc}")
    return problems


def _whole_year(value: object, col: str) -> int:
    """ys / ye cell: a four-digit year (1995 or 1995.0 from a spreadsheet)."""
    text = str(value).strip()
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{col} must be a four-digit year, got: {text!r}") from None
    if not math.isfinite(number) or number != int(number) or not 1000 <= number <= 9999:
        raise ValueError(f"{col} must be a four-digit year, got: {text!r}")
    return int(number)


def _offline_scf_smoke() -> bool:
    """HYDRO2GO_OFFLINE_SCF_SMOKE: synthetic SCF values instead of MODIS (tests only)."""
    return os.environ.get("HYDRO2GO_OFFLINE_SCF_SMOKE", "").strip().lower() in {"1", "true", "yes", "y", "on"}


def gee_needed(config: Any, prepare_rows, skip_scf: bool = False) -> str | None:
    """Why the build needs Earth Engine (GEE forcing, CALC_GEE_STATS or a MODIS SCF observation), or None."""
    from delineator.config_values import parse_bool

    overrides = getattr(config, "PREPROCESS_CFG_OVERRIDES", {}) or {}
    source = overrides.get("Database", {}).get("prcp_file", "")
    if precipitation_product(source) and precipitation_product(source).backend == "gee":
        return f"GEE precipitation: {source}"
    temperature = temperature_selection([overrides.get("Database", {}).get(k, "") for k in ("tem_file", "tmin_file", "tmax_file")])
    if temperature:
        return f"GEE temperature: {temperature.label}"
    if parse_bool(getattr(config, "CALC_GEE_STATS", True), "CALC_GEE_STATS", default=True):
        return "CALC_GEE_STATS = True"
    if prepare_rows is None or len(prepare_rows) == 0 or _offline_scf_smoke() or skip_scf:
        return None
    for _, row in prepare_rows.iterrows():
        if parse_bool(row.get("calibrate_scf", ""), f"calibrate_scf of outlet {row['id']}", default=True):
            return f"calibrate_scf of outlet {row['id']} (MODIS SCF observation)"
    return None


def _default_gee_init(**kwargs) -> None:
    from delineator.gee_stats import init_gee

    init_gee(**kwargs)


def check_gee_connectivity(config: Any, gee_init=None) -> None:
    """Initialize Earth Engine with the configured credentials; a failure is a PreflightError."""
    init = gee_init or _default_gee_init
    project = str(getattr(config, "GEE_PROJECT", "") or "").strip()
    try:
        init(project=project,
             service_account=str(getattr(config, "GEE_SERVICE_ACCOUNT", "") or "").strip(),
             key_file=str(getattr(config, "GEE_PRIVATE_KEY_FILE", "") or "").strip())
    except Exception as exc:  # ee.EEException, RuntimeError, ValueError, network errors
        raise PreflightError(
            f"Earth Engine could not be initialized (GEE_PROJECT = {project!r}): {exc}\n"
            "Fix GEE_PROJECT / GEE_SERVICE_ACCOUNT / GEE_PRIVATE_KEY_FILE in hydromodel_config.py (or your own config file), "
            "or set CALC_GEE_STATS = False and calibrate_scf = no when Earth Engine is not needed."
        ) from exc


def _raise_path_problems(problems: list[str], outlet_problems: list[str], config: Any = None) -> None:
    parts = []
    if problems:
        config_dir = str(getattr(config, "CONFIG_DIR", "") or "").strip() or "the folder of the config file"
        parts.append("Configured database path(s) not found (relative paths are resolved relative to "
                     f"{config_dir}):\n  " + "\n  ".join(problems)
                     + "\nThe input database is not part of the repository: download it as README.md (Install) "
                     "describes and set SPHY_GLOBAL_DATABASE_DIR, or HYDRO2GO_TP_DATABASE_DIR, to its folder.")
    if outlet_problems:
        parts.append("Outlet table problems:\n  " + "\n  ".join(outlet_problems))
    if parts:
        raise PreflightError("\n".join(parts))


def run_build_preflight(config: Any, gages_df, boundary_only: bool = False,
                        skip_sphy_forcing: bool = False, skip_sphy_glacier: bool = False,
                        skip_scf: bool = False, gee_init=None) -> dict[str, Any]:
    """Check the paths and inputs of a build; raises PreflightError listing every problem.

    Skipped stages (skip_sphy_forcing / skip_sphy_glacier) need no database files. Earth Engine is
    initialized here when the build needs it (gee_init replaces delineator.gee_stats.init_gee in tests).
    """
    from delineator.outlet_table import MODEL_RES_COL, YE_COL, YS_COL, local_dem_request

    prepare_rows = _prepare_rows(gages_df) if not boundary_only else gages_df.iloc[0:0]
    observations = not prepare_rows.empty
    requests = []
    request_errors = []
    for _, row in gages_df.iterrows():
        try:
            requests.append(local_dem_request(row))
        except ValueError as exc:
            request_errors.append(f"outlet {row.get('id', '?')}: {exc}")
    if request_errors:
        raise PreflightError('Invalid delineation request:\n  ' + '\n  '.join(request_errors))
    has_targets = any(requests)
    targets_only = bool(requests) and all(request is not None for request in requests)
    paths = config_database_paths(config, observations, boundary_only, local_dem_only=targets_only)
    if has_targets:
        if not bool(getattr(config, 'HIGH_RES', True)):
            raise PreflightError('Explicit local DEM delineation requires HIGH_RES=True.')
        from delineator.local_dem import configured_dem_path
        paths += [('target DEM', str(configured_dem_path(config)))]
        # The inventory of each target id: RGI60-... needs RGI_V6_SHP, RGI2000-v7.0-G-... RGI_V7_SHP.
        from delineator.outlet_table import target_glacier_inventory
        inventories = {target_glacier_inventory(request['glacier_id']) for request in requests
                       if request and request['mode'] == 'glacier_target'}
        for key in ('RGI_V6_SHP', 'RGI_V7_SHP'):
            if ('rgi6' if key == 'RGI_V6_SHP' else 'rgi7') in inventories:
                paths.append((key, getattr(config, key, '')))
    problems = missing_paths(paths)
    key_file = str(getattr(config, "GEE_PRIVATE_KEY_FILE", "") or "").strip()
    if key_file and not _exists(key_file) and not boundary_only:
        print(f"Warning: GEE_PRIVATE_KEY_FILE = {key_file} does not exist; Earth Engine will use the OAuth login.")
    report: dict[str, Any] = {"observations": observations, "local_dem_requests_only": targets_only}
    if not observations:
        _raise_path_problems(problems, [], config)
        if not boundary_only:
            _probe_gee(config, prepare_rows, skip_scf, gee_init, report)
        return report

    if str(getattr(config, "OUTPUT_EXT", "") or "").strip() == "":
        problems.append(
            "OUTPUT_EXT is blank, but prepare_sphy_observations=yes needs the basin boundary files; "
            "set OUTPUT_EXT = \"shp\" or \"gpkg\""
        )
    from delineator.config_values import parse_bool

    overrides = normalize_preprocess_overrides(getattr(config, "PREPROCESS_CFG_OVERRIDES", {}))
    template = load_preprocess_template(configured_database_root(config), overrides)
    # CLONE_COVER_POLYGON only applies to independent models (prepare_SPHYpreprocessCFG._clone_cover_setting).
    try:
        parse_bool(getattr(config, "CLONE_COVER_POLYGON", True), "CLONE_COVER_POLYGON", default=True)
    except ValueError as exc:
        problems.append(str(exc).rstrip("."))
    prepare_glacier = not skip_sphy_glacier and parse_bool(
        template.get("General", "prepare_glacier", fallback="yes"), "[General] prepare_glacier", default=True)
    prepare_forcing = not skip_sphy_forcing and parse_bool(
        template.get("General", "prepare_forcing", fallback="yes"), "[General] prepare_forcing", default=True)
    db_paths = template_database_paths(template, prepare_glacier=prepare_glacier)
    forcing_paths = {key: db_paths.pop(key) for key in FORCING_KEYS if key in db_paths}
    problems += [f"preprocess cfg [Database] {item}" for item in missing_paths(db_paths.items())]
    if prepare_glacier:
        glacier_problems, glacier_warnings = glacier_source_problems(template)
        problems += glacier_problems
        for text in glacier_warnings:
            warn_once(text)
    landuse_warning = landuse_product_warning(db_paths.get("landuse_file", ""))
    if landuse_warning:
        warn_once(landuse_warning)
    selected_temperature = temperature_selection([forcing_paths.get(k, "") for k in ("tem_file", "tmin_file", "tmax_file")])
    if selected_temperature:
        for k in ("tem_file", "tmin_file", "tmax_file"):
            forcing_paths[k] = "gee:" + selected_temperature.key
    missing_forcing = missing_paths(forcing_paths.items())
    if prepare_forcing:
        problems += [f"preprocess cfg [Database] {item}" for item in missing_forcing]
    elif missing_forcing:
        # Read again by the static-map stage (downscaling DEM difference) when maps are rebuilt.
        warn_once("prepare_forcing = no and forcing file(s) not found: " + "; ".join(missing_forcing)
                  + ". A rebuild of the static maps with downscaling on still needs them.")
    outlet_problems: list[str] = []
    for _, row in prepare_rows.iterrows():
        outlet_problems += _runoff_problems(row)
        outlet_problems += _outlet_content_problems(row)
    _raise_path_problems(problems, outlet_problems, config)

    coverage = None
    if prepare_forcing:
        coverage = forcing_coverage(forcing_paths, database_root=configured_database_root(config))
        first, last = forcing_year_span(coverage)
        report["forcing_years"] = (first, last)
        print(f"Preflight: forcing covers {coverage['start']:%Y-%m-%d}..{coverage['end']:%Y-%m-%d} "
              f"(whole years {first}-{last}).")
    glacier_resolution = template.get("Glacier", "glacier_resolution", fallback="100")
    for _, row in prepare_rows.iterrows():
        oid = str(row["id"])
        for col in (YS_COL, YE_COL):
            if coverage is None:
                break
            if col in row.index and not _blank(row[col]) and str(row[col]).strip().lower() not in {"nan", "<na>"}:
                year = int(float(str(row[col]).strip()))
                if not first <= year <= last:
                    problems.append(f"outlet {oid}: {col} = {year} is outside the forcing years {first}-{last}")
        if MODEL_RES_COL in row.index and not _blank(row[MODEL_RES_COL]) and \
                str(row[MODEL_RES_COL]).strip().lower() not in {"nan", "<na>"}:
            try:
                check_resolution_multiple(row[MODEL_RES_COL], glacier_resolution, oid)
            except PreflightError as exc:
                problems.append(str(exc))
        lat, lng = float(row["lat"]), float(row["lng"])
        if coverage is not None:
            try:
                check_extent_in_forcing((lng, lat, lng, lat), coverage, f"outlet {oid}", buffer=0.0)
            except PreflightError as exc:
                problems.append(str(exc))
        if prepare_glacier and "high_dem" in db_paths:
            try:
                messages = check_high_dem(db_paths["high_dem"], (lng, lat, lng, lat), f"outlet {oid}", sample=False)
            except PreflightError as exc:
                # Only glaciers need high_dem; the per-model check stops a glaciated model.
                messages = [f"{exc} Glaciers of this outlet would get wrong elevations."]
            for message in messages:
                if message not in report.setdefault("warnings", []):
                    report["warnings"].append(message)
                    warn_once(message)
    if problems:
        raise PreflightError("Build preflight failed:\n  " + "\n  ".join(problems))
    _probe_gee(config, prepare_rows, skip_scf, gee_init, report)
    return report


def landuse_product_warning(path: str) -> str:
    """Warning for a [Database] landuse_file outside the land-cover catalog (blank when it is a catalog file)."""
    from src.funcs import landuse_catalog

    if _blank(path) or landuse_catalog.for_file(path) is not None:
        return ""
    return (f"[Database] landuse_file {path} is not a catalog land-cover product "
            f"({', '.join(p.file_name for p in landuse_catalog.PRODUCTS)}); its classes are read with the "
            "GlobCover 2009 legend (kc.tbl), and a class without a kc value stops the static-map stage.")


def _probe_gee(config: Any, prepare_rows, skip_scf: bool, gee_init, report: dict[str, Any]) -> None:
    """Initialize Earth Engine when the build needs it."""
    reason = gee_needed(config, prepare_rows, skip_scf)
    report["gee"] = reason
    if reason is None:
        return
    check_gee_connectivity(config, gee_init)
    print(f"Preflight: Earth Engine initialized ({reason}).")
