"""Simulated snow cover of the model run: SCF support and band SCF, Roesch sub-grid cover, the snow factor of ET,
the daily and monthly SCF files and their metadata (docs/model_assumptions.md 2.1)."""
import ast
import json
import os
import numpy as np
# Import pcraster before osgeo.gdal: the reverse order aborts the
# interpreter at exit (libc++ 'mutex lock failed', exit code 134).
import pcraster as pcr
from osgeo import gdal

from .geo_process import write_list_to_csv

gdal.UseExceptions()


def load_clone_domain_mask(inputdir, configured_path=None):
    """Load the active model clone cells as a boolean domain mask."""
    if configured_path:
        configured_path = configured_path.strip()
    if configured_path:
        if os.path.isabs(configured_path):
            clone_path = configured_path
        else:
            clone_path = os.path.join(inputdir, configured_path)
    else:
        clone_path = os.path.join(inputdir, "clone.map")

    ds = gdal.Open(clone_path)
    if ds is None:
        raise FileNotFoundError("Clone map not found: {}".format(clone_path))
    band = ds.GetRasterBand(1)
    arr = np.array(band.ReadAsArray())
    nodata = band.GetNoDataValue()
    ds = None
    mask = np.isfinite(arr) & (arr == 1)
    if nodata is not None:
        mask &= arr != nodata
    return mask


# Simulated SCF (%) per band: w-weighted share of cells with SWE >= threshold, land (w = F(1-g0)) and glacier (w = F g0) parts;
# monthly SCF = mean of daily values. Definition: docs/model_assumptions.md 2.1.
SCF_SLIVER_NONGLAC_FRAC = 0.01  # = modules/snow.py SNOW_MIN_NONGLAC_FRAC
SCF_WEIGHT_TOLERANCE = 1e-6
SCF_STALE_MESSAGE = "scf_weights stale: rerun preprocessing"


def _config_option(config, section, option):
    try:
        return config.get(section, option)
    except Exception:
        return None


def _input_path(inputdir, configured, default_name):
    name = (configured or "").strip() or default_name
    return name if os.path.isabs(name) else os.path.join(inputdir, name)


def _read_scf_raster(path, label):
    """All bands of an SCF support raster as float64 arrays (nodata -> NaN)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"{label} not found: {path}. The SPHY preprocess writes the SCF support "
            "(input/scf_bands.tif, input/scf_weights.tif); rerun preprocessing."
        )
    ds = gdal.Open(path)
    arrays = []
    for index in range(1, ds.RasterCount + 1):
        band = ds.GetRasterBand(index)
        arr = np.array(band.ReadAsArray(), dtype=float)
        nodata = band.GetNoDataValue()
        if nodata is not None:
            arr[arr == nodata] = np.nan
        arrays.append(arr)
    ds = None
    return arrays


def load_scf_support(clone_mask, n_bands, bands_path, weights_path, basin_fraction=None):
    """Read and check the SCF support; basin_fraction (when given) must equal w_land + w_glac.

    Returns bands, weights, band totals and the cells, bands and weights of the positive-weight cells.
    """
    clone = np.asarray(clone_mask, dtype=bool)
    n_bands = int(n_bands)
    if n_bands < 1:
        raise ValueError("[STATISTIC] bands_lower is empty; rerun preprocessing.")
    bands_raw = _read_scf_raster(bands_path, "SCF band map")[0]
    weight_bands = _read_scf_raster(weights_path, "SCF weight map")
    if len(weight_bands) != 2:
        raise ValueError(
            f"{weights_path}: expected 2 bands (w_land, w_glac), found {len(weight_bands)}; "
            "rerun preprocessing."
        )
    for path, arr in ((bands_path, bands_raw), (weights_path, weight_bands[0])):
        if arr.shape != clone.shape:
            raise ValueError(
                f"{path}: grid {arr.shape} does not match the clone {clone.shape}; rerun preprocessing."
            )

    band_values = bands_raw[clone]
    bad = ~np.isfinite(band_values)
    bad[~bad] = (band_values[~bad] < 1) | (band_values[~bad] != np.round(band_values[~bad]))
    if bad.any():
        raise ValueError(
            f"{bands_path}: {int(bad.sum())} clone cell(s) have no SCF band (expected 1..{n_bands}); "
            "rerun preprocessing."
        )
    present = np.unique(band_values).astype(int)
    if present.size and (present.max() > n_bands or present.size != n_bands):
        raise ValueError(
            f"{bands_path} has SCF bands {present.tolist()} but [STATISTIC] bands_lower has "
            f"{n_bands} band(s); rerun preprocessing."
        )
    bands = np.zeros(clone.shape, dtype=np.int64)
    bands[clone] = band_values.astype(np.int64)

    weights = []
    for label, raw in (("w_land", weight_bands[0]), ("w_glac", weight_bands[1])):
        inside = raw[clone]
        bad = ~(np.isfinite(inside) & (inside >= 0))
        if bad.any():
            raise ValueError(
                f"{weights_path}: {label} is missing or negative in {int(bad.sum())} clone cell(s); "
                "rerun preprocessing."
            )
        weights.append(np.where(clone, np.nan_to_num(raw), 0.0))
    w_land, w_glac = weights

    band_index = bands[clone] - 1
    land_total = np.bincount(band_index, weights=w_land[clone], minlength=n_bands)[:n_bands]
    glac_total = np.bincount(band_index, weights=w_glac[clone], minlength=n_bands)[:n_bands]
    empty = [index + 1 for index in range(n_bands) if not land_total[index] > 0]
    if empty:
        raise ValueError(
            f"SCF band(s) {empty} of {bands_path} have no non-glacier weight (sum w_land = 0); "
            "lower statistic_bands_number and rerun preprocessing."
        )

    if basin_fraction is not None:
        frac = np.asarray(basin_fraction, dtype=float)
        if frac.shape != clone.shape:
            raise ValueError(f"Basin fraction grid {frac.shape} does not match the clone {clone.shape}.")
        frac = np.where(clone, np.nan_to_num(frac), 0.0)
        tol = SCF_WEIGHT_TOLERANCE
        regular = np.abs(w_land + w_glac - frac) <= tol
        sliver = (w_land <= 0) & (w_glac >= (1.0 - SCF_SLIVER_NONGLAC_FRAC) * frac - tol) & (w_glac <= frac + tol)
        bad = clone & ~(regular | sliver)
        if bad.any():
            diff = np.abs(w_land + w_glac - frac)[bad]
            raise ValueError(
                f"{SCF_STALE_MESSAGE}: w_land + w_glac of {weights_path} differs from the basin "
                f"fraction ([GENERAL] basin_fraction) in {int(bad.sum())} clone cell(s) "
                f"(max |diff| {diff.max():.3g})."
            )

    flat_bands = bands.ravel()
    support = {
        "n_bands": n_bands,
        "clone": clone,
        "bands": bands,
        "w_land": w_land,
        "w_glac": w_glac,
        "land_total": land_total,
        "glac_total": glac_total,
    }
    for prefix, w in (("land", w_land), ("glac", w_glac)):
        cells = np.flatnonzero(clone & (w > 0))
        support[prefix + "_cells"] = cells
        support[prefix + "_band"] = flat_bands[cells] - 1
        support[prefix + "_weight"] = w.ravel()[cells]
        support[prefix + "_sigma"] = None
    return support


def _band_sum(band, weight, n_bands):
    return np.bincount(band, weights=weight, minlength=n_bands)[:n_bands]


def _band_percent(numerator, totals):
    out = np.full(len(totals), np.nan, dtype=float)
    return np.divide(numerator * 100.0, totals, out=out, where=np.asarray(totals) > 0)


def band_threshold_scf(parts, totals, threshold):
    """SCF [%] of each band for one SWE threshold: sum(weight x [swe >= threshold]) x 100 / totals."""
    totals = np.asarray(totals, dtype=float)
    covered = np.zeros(totals.shape, dtype=float)
    threshold = float(threshold)
    for part in parts:
        band, weight, swe = part[0], part[1], part[2]
        with np.errstate(invalid="ignore"):
            snow = np.asarray(swe, dtype=float) >= threshold
        covered += _band_sum(band, np.where(snow, weight, 0.0), totals.size)
    return _band_percent(covered, totals)


def band_subgrid_scf(parts, n_bands):
    """Weighted mean sub-grid SCF (%) of each band; cells without sigma_z are left out."""
    numerator = np.zeros(n_bands, dtype=float)
    denominator = np.zeros(n_bands, dtype=float)
    for band, weight, swe, sigma in parts:
        if sigma is None:
            continue
        fraction = subgrid_snow_cover_fraction(swe, sigma)
        valid = np.isfinite(fraction)
        numerator += _band_sum(band, weight * np.where(valid, fraction, 0.0), n_bands)
        denominator += _band_sum(band, np.where(valid, weight, 0.0), n_bands)
    return _band_percent(numerator, denominator)


def _write_csv_header(outfile, header):
    if os.path.exists(outfile):
        os.remove(outfile)
    write_list_to_csv(header, outfile)


def _new_scf_accumulator(size):
    return {
        "sum": np.zeros(size, dtype=float),
        "count": np.zeros(size, dtype=int),
    }


def _add_scf_accumulator(accumulator, values):
    values = np.asarray(values, dtype=float)
    valid = np.isfinite(values)
    accumulator["sum"][valid] += values[valid]
    accumulator["count"][valid] += 1


def _mean_scf_accumulator(accumulator):
    out = np.full(accumulator["sum"].shape, np.nan, dtype=float)
    return np.divide(
        accumulator["sum"],
        accumulator["count"],
        out=out,
        where=accumulator["count"] > 0,
    )


def _parse_scf_thresholds(raw_value):
    value = raw_value
    if isinstance(raw_value, str):
        text = raw_value.strip()
        try:
            value = json.loads(text)
        except Exception:
            try:
                value = ast.literal_eval(text)
            except Exception:
                value = text

    if isinstance(value, (list, tuple, np.ndarray)):
        if len(value) != 2:
            raise ValueError(
                "snow_threshold_min must be a scalar or a two-value list [low, high]."
            )
        thresholds = [float(item) for item in value]
    else:
        thresholds = [float(value)]

    if not all(np.isfinite(threshold) and threshold >= 0 for threshold in thresholds):
        raise ValueError("snow_threshold_min values must be finite and non-negative.")

    if len(thresholds) == 2:
        low, high = sorted(thresholds)
        if low == high:
            thresholds = [low]
        else:
            thresholds = [low, high]
    return thresholds


def _new_scf_stat_accumulators(size, include_interval, include_subgrid=False):
    accumulators = {"mean": _new_scf_accumulator(size)}
    if include_interval:
        accumulators["min"] = _new_scf_accumulator(size)
        accumulators["max"] = _new_scf_accumulator(size)
    if include_subgrid:
        accumulators["subgrid"] = _new_scf_accumulator(size)
    return accumulators


def _add_scf_stat_accumulators(accumulators, stats):
    for name, accumulator in accumulators.items():
        _add_scf_accumulator(accumulator, stats[name])


def _mean_scf_stat_accumulators(accumulators):
    return {
        name: _mean_scf_accumulator(accumulator)
        for name, accumulator in accumulators.items()
    }


def _scf_header(date_columns, band_count, include_interval, include_subgrid=False):
    band_columns = [str(i) for i in range(1, band_count + 1)]
    interval_columns = []
    if include_interval:
        for band in band_columns:
            interval_columns.extend([f"{band}_min", f"{band}_max"])
    subgrid_columns = [f"{band}_subgrid" for band in band_columns] if include_subgrid else []
    return date_columns + band_columns + interval_columns + subgrid_columns


def _scf_row_values(stats, band_count, include_interval, include_subgrid=False):
    values = list(np.asarray(stats["mean"], dtype=float))
    if include_interval:
        for index in range(band_count):
            values.append(float(stats["min"][index]))
            values.append(float(stats["max"][index]))
    if include_subgrid:
        values.extend(float(v) for v in stats["subgrid"])
    return values


# Sub-grid snow cover (Roesch et al., 2001): f = 0.95 tanh(100 S) sqrt(1000 S / (1000 S + eps + 0.15 sigma_z)),
# S snow water equivalent [m], sigma_z standard deviation of the sub-grid elevation [m].
ROESCH_EPSILON = 1e-10


def subgrid_snow_cover_fraction(swe_mm, sigma_z_m):
    """Cell snow cover fraction (0-1) from SWE (mm) and sub-grid elevation spread (m)."""
    swe_m = np.maximum(np.asarray(swe_mm, dtype=float), 0.0) / 1000.0
    sigma = np.maximum(np.asarray(sigma_z_m, dtype=float), 0.0)
    depth = 1000.0 * swe_m
    return 0.95 * np.tanh(100.0 * swe_m) * np.sqrt(depth / (depth + ROESCH_EPSILON + 0.15 * sigma))


def load_subgrid_relief(inputdir, grid_shape):
    """Sub-grid relief input/dem_std.tif [m]; None when absent, an error when unreadable or off the grid."""
    path = os.path.join(inputdir, "dem_std.tif")
    if not os.path.exists(path):
        return None
    unreadable = (f"{path} cannot be read as a raster (damaged or not a GeoTIFF). Re-run the preprocessing to "
                  "write it again, or delete the file to run without the sub-grid snow-cover fraction "
                  "(ET then uses the SWE threshold).")
    try:
        # With gdal.UseExceptions() a damaged file raises RuntimeError; without it Open returns None.
        ds = gdal.Open(path)
        if ds is None:
            raise RuntimeError("gdal.Open returned no dataset")
        band = ds.GetRasterBand(1)
        values = band.ReadAsArray()
        if values is None:
            raise RuntimeError("the raster band could not be read")
        arr = np.array(values, dtype=float)
        nodata = band.GetNoDataValue()
    except RuntimeError as exc:
        raise ValueError(f"{unreadable} GDAL: {exc}") from exc
    finally:
        ds = None
    if arr.shape != tuple(grid_shape):
        raise ValueError(
            f"{path} has shape {arr.shape} but the model grid is {tuple(grid_shape)}: it belongs to another "
            "build. Re-run the preprocessing, or delete the file to run without the sub-grid snow-cover "
            "fraction (ET then uses the SWE threshold).")
    if nodata is not None:
        arr[arr == nodata] = np.nan
    arr[arr < 0] = np.nan
    return arr


def et_snow_cover_method(model):
    """One-line name of the snow-cover factor ET uses (printed at init, run_summary.json)."""
    if getattr(model, "scf_subgrid_relief", None) is not None:
        return "sub-grid SCF (dem_std.tif)"
    return "threshold {:g} mm (dem_std.tif missing)".format(float(getattr(model, "scf_threshold_min", 10.0)))


def snow_cover_fraction_map(model, pcr, swe_local):
    """Snow-covered share (0-1) of the non-glacier part for ET; swe_local [mm] = SnowStore + SnowWatStore.

    Roesch et al. (2001) with the sub-grid relief input/dem_std.tif, else 1 where swe_local >= the first
    [STATISTIC] snow_threshold_min value.
    """
    threshold = float(getattr(model, "scf_threshold_min", 10.0))
    swe_local = pcr.spatial(pcr.scalar(swe_local))  # a number on the first day (SNOW_INIT)
    covered = pcr.ifthenelse(swe_local >= threshold, pcr.scalar(1), pcr.scalar(0))
    relief = getattr(model, "scf_subgrid_relief", None)
    if relief is None:
        return covered
    swe = np.asarray(pcr.pcr2numpy(swe_local, np.nan), dtype=float)
    valid = np.isfinite(relief) & np.isfinite(swe)
    fraction = subgrid_snow_cover_fraction(np.where(valid, swe, 0.0), np.where(valid, relief, 0.0))
    fraction = np.where(valid, np.clip(fraction, 0.0, 1.0), -9999.0)
    roesch = pcr.numpy2pcr(pcr.Scalar, fraction, -9999.0)
    return pcr.cover(pcr.ifthen(model.clone, roesch), covered)


SCF_METADATA_FILE = "scf_metadata.json"


def _write_scf_metadata(model):
    """Column definitions of the SCF_TSS_*.csv files (units, weights, thresholds)."""
    support = model.scf_support
    band_count = support["n_bands"]
    cell_km2 = float(getattr(model, "cellArea", 0.0) or 0.0) / 1e6
    columns = {}
    for band in range(1, band_count + 1):
        label = "elevation band {} ({:g}-{:g} m)".format(band, model.scf_bands_min[band - 1], model.scf_bands_max[band - 1])
        if model.scf_threshold_interval:
            columns[str(band)] = "{}: mean of the SCF (%) at the SWE thresholds {} mm".format(
                label, model.scf_threshold_values)
            columns["{}_min".format(band)] = "{}: SCF (%) at the SWE threshold {:g} mm (lower bound)".format(
                label, max(model.scf_threshold_values))
            columns["{}_max".format(band)] = "{}: SCF (%) at the SWE threshold {:g} mm (upper bound)".format(
                label, min(model.scf_threshold_values))
        else:
            columns[str(band)] = "{}: SCF (%) at the SWE threshold {:g} mm".format(label, model.scf_threshold_values[0])
        if model.scf_include_subgrid:
            columns["{}_subgrid".format(band)] = (
                "{}: weighted mean of the Roesch sub-grid snow-cover fraction (%), diagnostic only".format(label))
    metadata = {
        "files": {
            "SCF_TSS_Daily_without_glacier.csv": "daily SCF of the non-glacier area (weights w_land)",
            "SCF_TSS_Daily_with_glacier.csv": "daily SCF of the non-glacier plus glacier area (w_land + w_glac)",
            "SCF_TSS_Monthly_without_glacier.csv": "monthly mean of the daily rows (without glacier)",
            "SCF_TSS_Monthly_with_glacier.csv": "monthly mean of the daily rows (with glacier)",
        },
        "units": "percent of the band area (0-100); year, month, day are the model date",
        "definition": "a cell (its non-glacier or glacier part) counts as snow covered when its local SWE "
                      "(SnowStore + SnowWatStore, or the glacier snowpack per glacier area) >= the threshold; "
                      "SCF = sum(weight x covered) / sum(weight) per band; the mean column averages the SCF of "
                      "the two thresholds, _min uses the high threshold and _max the low one",
        "weights": "input/scf_weights.tif: w_land = F x (1 - g0), w_glac = F x g0, with F the basin fraction "
                   "(1 without basin-fraction weighting) and g0 the glacier fraction of the cell in glacier.csv; "
                   "fixed to the RGI geometry for the whole run, the same support as the MODIS observation",
        "thresholds_mm": model.scf_threshold_values,
        "bands_lower_m": model.scf_bands_min,
        "bands_upper_m": model.scf_bands_max,
        "band_area_km2": {"non_glacier": [float(v) * cell_km2 for v in support["land_total"]],
                          "glacier": [float(v) * cell_km2 for v in support["glac_total"]]},
        "subgrid": bool(model.scf_include_subgrid),
        "output_start_year": model.scf_start_year,
        "columns": columns,
    }
    with open(os.path.join(model.outpath, SCF_METADATA_FILE), "w") as handle:
        json.dump(metadata, handle, indent=2)


def init_scf_statistics(model, config):
    """Daily and monthly SCF statistics on the SCF support ([STATISTIC] scf_bands, scf_weights, bands_lower)."""
    model.scf_threshold_values = _parse_scf_thresholds(
        config.get("STATISTIC", "snow_threshold_min")
    )
    model.scf_threshold_min = model.scf_threshold_values[0]
    model.scf_threshold_interval = len(model.scf_threshold_values) == 2
    model.scf_bands_min = json.loads(config.get("STATISTIC", "bands_lower"))
    model.scf_bands_max = json.loads(config.get("STATISTIC", "bands_upper"))
    if len(model.scf_bands_min) != len(model.scf_bands_max):
        raise ValueError("[STATISTIC] bands_lower and bands_upper must have the same length.")
    model.scf_clone_domain_mask = load_clone_domain_mask(model.inpath, _config_option(config, "GENERAL", "mask"))

    model.scf_bands_path = _input_path(
        model.inpath, _config_option(config, "STATISTIC", "scf_bands"), "scf_bands.tif")
    model.scf_weights_path = _input_path(
        model.inpath, _config_option(config, "STATISTIC", "scf_weights"), "scf_weights.tif")
    basin_fraction = model.BasinFrac_np if getattr(model, "BasinFracActive", False) else None
    model.scf_support = load_scf_support(
        model.scf_clone_domain_mask,
        len(model.scf_bands_min),
        model.scf_bands_path,
        model.scf_weights_path,
        basin_fraction=basin_fraction,
    )
    model.scf_weights_checked = False
    support = model.scf_support
    band_count = support["n_bands"]

    model.scf_subgrid_relief = load_subgrid_relief(model.inpath, model.scf_clone_domain_mask.shape)
    model.scf_include_subgrid = model.scf_subgrid_relief is not None
    model.et_snow_cover_method = et_snow_cover_method(model)
    print("ET snow-cover factor: " + model.et_snow_cover_method)
    if model.scf_include_subgrid:
        relief = model.scf_subgrid_relief.ravel()
        for prefix in ("land", "glac"):
            support[prefix + "_sigma"] = relief[support[prefix + "_cells"]]

    cell_km2 = float(getattr(model, "cellArea", 0.0) or 0.0) / 1e6
    print("SCF support ({}, {}): {} band(s), non-glacier area {:.1f} km2 in {} cell(s), glacier area {:.1f} km2.".format(
        os.path.basename(model.scf_bands_path), os.path.basename(model.scf_weights_path), band_count,
        support["land_total"].sum() * cell_km2, support["land_cells"].size, support["glac_total"].sum() * cell_km2))

    model.scf_monthly_without_glacier = _new_scf_stat_accumulators(
        band_count,
        model.scf_threshold_interval,
        model.scf_include_subgrid,
    )
    model.scf_monthly_with_glacier = _new_scf_stat_accumulators(
        band_count,
        model.scf_threshold_interval,
        model.scf_include_subgrid,
    )

    model.scf_daily_without_glacier_file = os.path.join(model.outpath, "SCF_TSS_Daily_without_glacier.csv")
    model.scf_daily_with_glacier_file = os.path.join(model.outpath, "SCF_TSS_Daily_with_glacier.csv")
    model.scf_monthly_without_glacier_file = os.path.join(model.outpath, "SCF_TSS_Monthly_without_glacier.csv")
    model.scf_monthly_with_glacier_file = os.path.join(model.outpath, "SCF_TSS_Monthly_with_glacier.csv")
    model.scf_start_year = model.startYear + model.spinUpYears

    os.makedirs(model.outpath, exist_ok=True)
    daily_header = _scf_header(
        ["year", "month", "day"],
        band_count,
        model.scf_threshold_interval,
        model.scf_include_subgrid,
    )
    monthly_header = _scf_header(
        ["year", "month"],
        band_count,
        model.scf_threshold_interval,
        model.scf_include_subgrid,
    )
    for outfile in [
        model.scf_daily_without_glacier_file,
        model.scf_daily_with_glacier_file,
    ]:
        _write_csv_header(outfile, daily_header)
    for outfile in [
        model.scf_monthly_without_glacier_file,
        model.scf_monthly_with_glacier_file,
    ]:
        _write_csv_header(outfile, monthly_header)
    _write_scf_metadata(model)


def _write_monthly_scf(model, year, month):
    without_glacier = _mean_scf_stat_accumulators(model.scf_monthly_without_glacier)
    with_glacier = _mean_scf_stat_accumulators(model.scf_monthly_with_glacier)
    band_count = model.scf_support["n_bands"]
    subgrid = getattr(model, "scf_include_subgrid", False)
    without_row = [year, month] + _scf_row_values(
        without_glacier,
        band_count,
        model.scf_threshold_interval,
        subgrid,
    )
    with_row = [year, month] + _scf_row_values(
        with_glacier,
        band_count,
        model.scf_threshold_interval,
        subgrid,
    )
    write_list_to_csv(without_row, model.scf_monthly_without_glacier_file)
    write_list_to_csv(with_row, model.scf_monthly_with_glacier_file)
    model.scf_monthly_without_glacier = _new_scf_stat_accumulators(
        band_count,
        model.scf_threshold_interval,
        subgrid,
    )
    model.scf_monthly_with_glacier = _new_scf_stat_accumulators(
        band_count,
        model.scf_threshold_interval,
        subgrid,
    )


def _daily_scf_values(model, parts, totals):
    """SCF statistics [%] of one day; parts: (band, weight, swe, sigma) per part, totals: band weight sums."""
    threshold_values = [
        band_threshold_scf(parts, totals, threshold)
        for threshold in model.scf_threshold_values
    ]
    stacked = np.asarray(threshold_values, dtype=float)
    if stacked.shape[0] == 1:
        stats = {"mean": stacked[0]}
    else:
        stats = {
            "mean": np.nanmean(stacked, axis=0),
            "min": np.nanmin(stacked, axis=0),
            "max": np.nanmax(stacked, axis=0),
        }
    if getattr(model, "scf_include_subgrid", False):
        stats["subgrid"] = band_subgrid_scf(parts, len(totals))
    return stats


def _map_values(pcr, value, shape):
    """A PCRaster map (or a number) as a float64 array; missing values -> NaN."""
    if isinstance(value, (int, float, np.integer, np.floating)):
        return np.full(shape, float(value))
    return np.asarray(pcr.pcr2numpy(value, np.nan), dtype=float)


def scf_land_swe(model, pcr, shape):
    """SWE_land = SnowStore + SnowWatStore (local mm of the non-glacier part)."""
    snow = getattr(model, "SnowStore", 0.0)
    water = getattr(model, "SnowWatStore", 0.0)
    if isinstance(snow, (int, float)) or isinstance(water, (int, float)):
        return _map_values(pcr, snow, shape) + _map_values(pcr, water, shape)
    #-PCRaster sum (float32), as in TotalSnowStore
    return _map_values(pcr, snow + water, shape)


def scf_glacier_swe(model, pcr, shape, land_swe):
    """SWE_glac = TotalSnowStore_GLAC / GlacFrac (land SWE where GlacFrac = 0)."""
    glacier_snow = _map_values(pcr, getattr(model, "TotalSnowStore_GLAC", 0.0), shape)
    glacier_frac = _map_values(pcr, getattr(model, "GlacFrac", 0.0), shape)
    has_glacier = np.isfinite(glacier_frac) & (glacier_frac > 0)
    out = np.array(land_swe, dtype=float, copy=True)
    out[has_glacier] = glacier_snow[has_glacier] / glacier_frac[has_glacier]
    return out


def check_scf_weights_current(model, pcr):
    """Raise when w_glac differs from F * GlacFrac (glacier.csv changed after preprocessing)."""
    support = model.scf_support
    clone = support["clone"]
    frac = getattr(model, "BasinFrac_np", None)
    frac = np.where(clone, 1.0, 0.0) if frac is None else np.nan_to_num(np.asarray(frac, dtype=float))
    glacier_frac = np.nan_to_num(_map_values(pcr, getattr(model, "GlacFrac", 0.0), clone.shape))
    diff = np.abs(support["w_glac"] - frac * glacier_frac)[clone]
    bad = diff > SCF_WEIGHT_TOLERANCE
    if bad.any():
        raise ValueError(
            f"{SCF_STALE_MESSAGE}: w_glac of {getattr(model, 'scf_weights_path', 'scf_weights.tif')} differs "
            f"from basin fraction x model glacier fraction (glacier.csv) in {int(bad.sum())} clone cell(s) "
            f"(max |diff| {diff.max():.3g})."
        )


def cell_scf_maps(model, pcr):
    """Per-cell snow cover of the day (0-1) as maps: threshold scf and sub-grid scf_subgrid (None without relief)."""
    support = model.scf_support
    shape = support["clone"].shape
    land_swe = scf_land_swe(model, pcr, shape).ravel()
    cells = support["land_cells"]
    swe = land_swe[cells]
    scf = np.full(land_swe.shape, -9999.0)
    with np.errstate(invalid="ignore"):
        scf[cells] = np.mean([(swe >= float(t)).astype(float) for t in model.scf_threshold_values], axis=0)
    maps = [pcr.numpy2pcr(pcr.Scalar, scf.reshape(shape), -9999.0), None]
    sigma = support.get("land_sigma")
    if sigma is not None:
        fraction = subgrid_snow_cover_fraction(swe, sigma)
        sub = np.full(land_swe.shape, -9999.0)
        sub[cells] = np.where(np.isfinite(fraction), np.clip(fraction, 0.0, 1.0), -9999.0)
        maps[1] = pcr.numpy2pcr(pcr.Scalar, sub.reshape(shape), -9999.0)
    return maps


def update_scf_statistics(model, pcr):
    """Write daily SCF and append monthly means derived from daily SCF."""
    if not getattr(model, "scf_weights_checked", False):
        #-without the glacier module the glacier weights take the land SWE: nothing to compare
        if getattr(model, "GlacFLAG", 1):
            check_scf_weights_current(model, pcr)
        elif model.scf_support["glac_cells"].size:
            print("SCF: GlacFLAG = 0, scf_weights.tif glacier area is scored with the land SWE "
                  "(scf_weights glacier check skipped).")
        model.scf_weights_checked = True
    #-per-cell snow cover of the day for the water-balance maps
    if getattr(model, "WaterBalanceMapFLAG", 0) and model.output_active():
        model.ScfCellToday = cell_scf_maps(model, pcr)
    if model.curdate.year < model.scf_start_year:
        return

    support = model.scf_support
    shape = support["clone"].shape
    land_swe = scf_land_swe(model, pcr, shape).ravel()
    land = (support["land_band"], support["land_weight"], land_swe[support["land_cells"]], support["land_sigma"])
    without_glacier = _daily_scf_values(model, [land], support["land_total"])
    parts = [land]
    if support["glac_cells"].size:
        glacier_swe = scf_glacier_swe(model, pcr, shape, land_swe.reshape(shape)).ravel()
        parts.append((support["glac_band"], support["glac_weight"], glacier_swe[support["glac_cells"]],
                      support["glac_sigma"]))
    with_glacier = _daily_scf_values(model, parts, support["land_total"] + support["glac_total"])
    band_count = support["n_bands"]

    date_values = [model.curdate.year, model.curdate.month, model.curdate.day]
    subgrid = getattr(model, "scf_include_subgrid", False)
    _append_scf_daily_row(
        model,
        model.scf_daily_without_glacier_file,
        date_values + _scf_row_values(without_glacier, band_count, model.scf_threshold_interval, subgrid),
    )
    _append_scf_daily_row(
        model,
        model.scf_daily_with_glacier_file,
        date_values + _scf_row_values(with_glacier, band_count, model.scf_threshold_interval, subgrid),
    )

    _add_scf_stat_accumulators(model.scf_monthly_without_glacier, without_glacier)
    _add_scf_stat_accumulators(model.scf_monthly_with_glacier, with_glacier)

    month_last_day = model.calendar.monthrange(model.curdate.year, model.curdate.month)[1]
    if model.curdate.day == month_last_day:
        _write_monthly_scf(model, model.curdate.year, model.curdate.month)


def _append_scf_daily_row(model, outfile, value):
    """Append to the daily SCF files through handles kept open for the run."""
    handles = model.__dict__.setdefault('_ScfDailyHandles', {})
    handle = handles.get(outfile)
    if handle is None:
        handle = handles[outfile] = open(outfile, 'at')
    print(*value, sep=',', file=handle)


def close_scf_statistics(model):
    for handle in getattr(model, '_ScfDailyHandles', {}).values():
        handle.close()
    model._ScfDailyHandles = {}
