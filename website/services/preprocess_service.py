"""Preprocessing and model build of website jobs."""

from __future__ import annotations

import csv
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services import package_service
from services import calibration_settings
from server import data_paths
from services import advanced_settings
from services import own_gmb_settings
from services import delineation_settings
from services import user_data_upload
from services import local_network_handoff
from server import process_control
from server.core import DEFAULT_WINTER_MONTHS, MAX_WINTER_RANGE_MONTHS
from services.boundary_service import boundary_mode


REPO_ROOT = Path(__file__).resolve().parents[2]
WEBSITE_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_CFG = REPO_ROOT / "mother_template" / "preprocess" / "SPHY_preprocess_config_template.cfg"
# Website defaults for build_hydromodel.py, used instead of the repository hydromodel_config.py.
WEBSITE_BUILD_CONFIG = WEBSITE_ROOT / "services" / "website_build_config.py"
RUN_PREPROCESS = REPO_ROOT / "run_preprocess.sh"
ACTIVE_PROCESSES: dict[str, subprocess.Popen[str]] = {}
ACTIVE_LOCK = threading.Lock()
# Called as hook(job_id, info) when a build process starts (info: pid, pgid,
# command, host, started_at) and hook(job_id, None) when it has ended. The
# worker stores it in the job metadata, so a restarted server can stop a build
# that outlived a crash (builds run in their own session) before re-running it.
PROCESS_HOOK = None


def _report_process(job_id: str, process: subprocess.Popen[str] | None, command: list[str] | None = None) -> None:
    hook = PROCESS_HOOK
    if hook is None:
        return
    info = None
    if process is not None:
        info = {
            "pid": process.pid,
            "pgid": process_control.process_group_id(process),  # the process leads its own group
            "command": [str(part) for part in (command or [])],
            "host": socket.gethostname(),
            "started_at": int(time.time()),
            "ownership_token": process_control.process_ownership_token(process),
            "cwd": str(REPO_ROOT),
        }
    try:
        hook(job_id, info)
    except Exception as exc:  # the build itself must not fail because of bookkeeping
        sys.stderr.write(f"[build_process_hook_error] {job_id}: {exc}\n")


class PreprocessError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass
class PreprocessResult:
    mode: str
    cfg_path: str
    log_path: str
    runmodel_dir: str
    result_zip_path: str
    returncode: int = 0


def preprocess_mode() -> str:
    return os.environ.get("HYDRO2GO_PREPROCESS_MODE", "dryrun").strip().lower() or "dryrun"


def preprocess_python() -> str:
    return (
        os.environ.get("HYDRO2GO_PREPROCESS_PYTHON")
        or os.environ.get("HYDRO2GO_DELINEATE_PYTHON")
        or sys.executable
    ).strip()


def tp_database_dir() -> Path:
    return data_paths.tp_database_dir(REPO_ROOT)


def basin_delineator_database_dir() -> Path:
    return data_paths.basin_delineator_database_dir(REPO_ROOT)


def basin_pickle_dir() -> str:
    return data_paths.basin_pickle_dir()


def gee_settings() -> dict[str, str]:
    """Earth Engine project, service account and key file; blank values use the default Earth Engine login."""
    key_file = os.environ.get("HYDRO2GO_GEE_PRIVATE_KEY_FILE", "").strip()
    return {
        "project": os.environ.get("HYDRO2GO_GEE_PROJECT", "").strip(),
        "service_account": os.environ.get("HYDRO2GO_GEE_SERVICE_ACCOUNT", "").strip(),
        # Absolute: a relative path in a job config would be resolved against the job's config folder.
        "private_key_file": os.path.abspath(os.path.expanduser(key_file)) if key_file else "",
    }



def precipitation_source_for_job(job):
    from hydroforcing.catalog import resolve
    metadata = job.get("metadata") or {}
    value = (metadata.get("job_input") or {}).get("precipitation_source", "local")
    if value in ("local", user_data_upload.UPLOAD_SOURCE):  # an upload enters through uploaded_cfg_updates()
        return None
    product = resolve(value)
    if product is None:
        raise PreprocessError(f"Unknown precipitation source: {value}")
    return product


def dem_path_for_job(job):
    from hydroforcing.dem import resolve
    key = ((job.get("metadata") or {}).get("job_input") or {}).get("dem_source") or "srtm90"
    product = resolve(key)
    if product is None and key != user_data_upload.UPLOAD_SOURCE:
        raise PreprocessError(f"Unknown DEM source: {key}")
    if key == "srtm90":
        return data_paths.shared_dem_path(tp_db=tp_database_dir())
    if key == user_data_upload.UPLOAD_SOURCE:
        return Path(user_data_upload.cfg_updates(job)["dem"])
    return Path(job["metadata"]["paths"]["job_dir"]) / "dem" / (key + ".tif")


def prepare_dem(job):
    """Download in the GIS runtime, tracked/cancellable like the model build."""
    key = ((job.get("metadata") or {}).get("job_input") or {}).get("dem_source") or "srtm90"
    if key == user_data_upload.UPLOAD_SOURCE:
        return  # validated when it was uploaded
    output = dem_path_for_job(job)
    if key == "srtm90" or preprocess_mode() != "run":
        return
    log_path = Path(job["metadata"]["paths"]["job_dir"]) / "logs" / "dem.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [preprocess_python(), "-m", "hydroforcing.dem", "--source", key,
               "--boundary", str(_find_boundary_vector(job)), "--output", str(output),
               "--model-res", str(job["model_res"])]
    env = os.environ.copy()
    env["HYDRO2GO_JOB_ID"] = str(job["id"])
    code = _run_build_command(job, command, log_path, env, "DEM download timed out.")
    if code != 0:
        raise PreprocessError("DEM download failed; see dem.log.", {"log_path": str(log_path), "returncode": code})


def temperature_source_for_job(job):
    from hydroforcing.temperature_catalog import resolve
    value = ((job.get("metadata") or {}).get("job_input") or {}).get("temperature_source", "local")
    if value in ("local", user_data_upload.UPLOAD_SOURCE):
        return None
    product = resolve(value)
    if product is None:
        raise PreprocessError(f"Unknown temperature source: {value}")
    return product


def land_use_source_for_job(job):
    """Land-cover product of a job; None for the default (GlobCover 2009, the template landuse_file)."""
    from src.funcs import landuse_catalog
    value = ((job.get("metadata") or {}).get("job_input") or {}).get("land_use_source") or landuse_catalog.DEFAULT_KEY
    product = landuse_catalog.resolve(value)
    if product is None:
        raise PreprocessError(f"Unknown land use source: {value}")
    return None if product is landuse_catalog.DEFAULT else product


def soil_source_for_job(job):
    """Soil product of a job; None for the default (HiHydroSoil v2.0, the template soil files)."""
    from src.funcs import soil_catalog
    value = ((job.get("metadata") or {}).get("job_input") or {}).get("soil_source") or soil_catalog.DEFAULT_KEY
    product = soil_catalog.resolve(value)
    if product is None:
        raise PreprocessError(f"Unknown soil source: {value}")
    return None if product is soil_catalog.DEFAULT else product


def soil_gravel_correction_for_job(job) -> bool:
    """Saxton & Rawls gravel correction of a job's SoilGrids soil (default on)."""
    value = ((job.get("metadata") or {}).get("job_input") or {}).get("soil_gravel_correction")
    return value is None or str(value).strip().lower() not in {"0", "false", "no", "off"}


def glacier_choice_for_job(job) -> tuple[str, str]:
    """(glacier outlines, ice thickness) of a job (src/funcs/glacier_catalog.py)."""
    from src.funcs import glacier_catalog
    job_input = (job.get("metadata") or {}).get("job_input") or {}
    try:
        return (glacier_catalog.check_outlines(job_input.get("glacier_outlines")),
                glacier_catalog.catalog_thickness(job_input.get("ice_thickness")))
    except ValueError as exc:
        raise PreprocessError(str(exc)) from exc


def glacier_cfg_updates(job) -> dict[str, str]:
    """[Database] glacier paths of a job's non-default choice, absolute ({} for RGI 6.0 + Farinotti)."""
    from src.funcs import glacier_catalog
    outlines, thickness = glacier_choice_for_job(job)
    changed = glacier_catalog.cfg_updates(outlines, thickness)
    paths = glacier_catalog.database_paths(outlines, thickness, root=str(tp_database_dir()))
    return {key: paths[key] for key in changed}


def glacier_area_notice(runmodel_dir) -> dict[str, Any] | None:
    """Notice on the glacier area difference between the model outlines and the RGI 6.0 GMB observation, or None."""
    if not runmodel_dir:
        return None
    for path in sorted((Path(runmodel_dir).parent / "observations").glob("glacier_gmb_*.manifest.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8")).get("inventory_area")
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("level") in ("warning", "near_threshold"):
            return {key: record.get(key) for key in ("level", "difference_fraction", "warning_fraction",
                                                     "rgi6_obs_km2", "model_km2", "model_inventory")}
    return None


def glacier_fill_notice(runmodel_dir) -> dict[str, Any] | None:
    """Glacier cells without an ice thickness value that the build filled, for the job owner: above the
    warning share of the build (glacier_ice_thickness_fill.json; the same warning is in the build log)."""
    from src.funcs import glacier_catalog
    if not runmodel_dir:
        return None
    try:
        record = json.loads((Path(runmodel_dir) / "input" / "glacier_ice_thickness_fill.json").read_text(encoding="utf-8"))
        fraction, limit = float(record.get("filled_fraction") or 0), float(record.get("warning_fraction") or 0.10)
        if fraction <= limit:
            return None
        product = record.get("product", "farinotti")
        return {"filled_fraction": fraction, "glacier_cells": int(record["glacier_cells"]),
                "cells_without_thickness": int(record["cells_without_thickness"]),
                "product": glacier_catalog.THICKNESS_LABELS.get(product, product)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def uploaded_cfg_updates(job):
    """[Database] paths of the job's validated uploads (DEM, precipitation, temperature trio)."""
    return user_data_upload.cfg_updates(job, shared_dem=data_paths.shared_dem_path(tp_db=tp_database_dir()))


def preprocess_database_cfg_updates() -> dict[str, str]:
    db = tp_database_dir()
    era5 = db / "Forcing" / "ERA5"
    return {
        "prcp_file": str(era5 / "1951-2025_TP_Daily_Prcp_Fill.nc"),
        "tem_file": str(era5 / "1951-2025_TP_Daily_Tair_Fill.nc"),
        "tmax_file": str(era5 / "1951-2025_TP_Daily_Tmax_Fill.nc"),
        "tmin_file": str(era5 / "1951-2025_TP_Daily_Tmin_Fill.nc"),
        "tem_product_dem_file": str(era5 / "era5_elevation.tif"),
        "prcp_product_dem_file": str(era5 / "era5_elevation.tif"),
        "merit_fdir_dir": str(basin_delineator_database_dir() / "MERIT_Flowdir"),
        "merit_accum_dir": str(basin_delineator_database_dir() / "MERIT_Flowacc"),
        "dem": str(data_paths.shared_dem_path(tp_db=db)),
        "high_dem": str(data_paths.shared_dem_path(tp_db=db)),
        "glaciershp": str(db / "Glacier" / "World" / "RGIV6" / "RGIV6_Merge.gpkg"),
        "dbcovershp": str(db / "Glacier" / "World" / "DB_COVER" / "RGIV6" / "dbcover.gpkg"),
        "ice_depth_file": str(db / "Glacier" / "World" / "Depth" / "Farinotti_et_al" / "world_glacier_depth100m.tif"),
        "gla_id_relation_with_rgi_file": str(db / "Glacier" / "World" / "RGIV6" / "RGIV6_World_G_Attributes.csv"),
        "root_field_file": str(db / "Soil" / "WCpF2_M_250m_TOPSOIL.tif"),
        "root_sat_file": str(db / "Soil" / "WCsat_M_250m_TOPSOIL.tif"),
        "root_wilt_file": str(db / "Soil" / "WCpF3_M_250m_TOPSOIL.tif"),
        "root_dry_file": str(db / "Soil" / "WCpF4.2_M_250m_TOPSOIL.tif"),
        "root_ksat_file": str(db / "Soil" / "Ksat_M_250m_TOPSOIL.tif"),
        "sub_field_file": str(db / "Soil" / "WCpF2_M_250m_SUBSOIL.tif"),
        "sub_sat_file": str(db / "Soil" / "WCsat_M_250m_SUBSOIL.tif"),
        "sub_ksat_file": str(db / "Soil" / "Ksat_M_250m_SUBSOIL.tif"),
        "landuse_file": str(db / "Landuse" / "GLOBCOVER_L4_200901_200912_V2.3.tif"),
    }


def cancel_job(job_id: str) -> bool:
    """Stop the running build of ``job_id`` with all its child processes."""
    with ACTIVE_LOCK:
        process = ACTIVE_PROCESSES.get(job_id)
    if process is None:
        return False
    return process_control.stop_process_tree(process)


def _set_cfg_value(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^([ \t]*{re.escape(key)}[ \t]*)=[ \t]*.*$", re.MULTILINE)
    new_text, count = pattern.subn(lambda match: f"{match.group(1)}= {value}", text, count=1)
    if count:
        return new_text
    return text.rstrip() + f"\n{key} = {value}\n"


def _find_boundary_vector(job: dict[str, Any]) -> Path:
    boundary_dir = Path(job["metadata"]["paths"]["boundary_dir"])
    storage_name = str(job.get("storage_name") or job.get("metadata", {}).get("storage_name") or job["job_name"])
    boundary = boundary_dir / f"{storage_name}.geojson"
    if boundary.is_file():
        return boundary
    if boundary_mode() != "prototype":
        # Never build a model on a made-up basin: the delineated boundary must exist.
        raise PreprocessError(
            "Boundary file is missing; the basin boundary must be generated again before preprocessing.",
            {"boundary_dir": str(boundary_dir), "candidates": [boundary.name]},
        )
    prototype_geojson = boundary
    lon = float(job["outlet_longitude"])
    lat = float(job["outlet_latitude"])
    delta = 0.03
    prototype_geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"id": job["job_name"], "source": "website_prototype"},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[
                                [lon - delta, lat - delta],
                                [lon + delta, lat - delta],
                                [lon + delta, lat + delta],
                                [lon - delta, lat + delta],
                                [lon - delta, lat - delta],
                            ]],
                        },
                    }
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return prototype_geojson


def _cfg_yes(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


# [Glacier] glacier_resolution of the preprocess template (metres).
TEMPLATE_GLACIER_RESOLUTION = 100


def glacier_resolution_for(model_res: int) -> int:
    """Glacier sub-grid resolution [m]: 100 m, or the largest divisor of the model grid up to 100 m (250 m grid: 50 m)."""
    model_res = int(model_res)
    if model_res in {30, 60, 90}:
        return model_res // 3
    for candidate in range(TEMPLATE_GLACIER_RESOLUTION, 0, -1):
        if model_res % candidate == 0:
            return candidate
    return TEMPLATE_GLACIER_RESOLUTION


def write_preprocess_cfg(job: dict[str, Any], cfg_path: Path, runmodel_dir: Path) -> Path:
    if not TEMPLATE_CFG.is_file():
        raise PreprocessError("SPHY preprocess cfg template was not found.", {"template": str(TEMPLATE_CFG)})
    boundary_vector = _find_boundary_vector(job)
    policy = job["metadata"].get("preprocess_policy", {})
    ys = int(job["simulation_start_year"])
    ye = int(job["simulation_end_year"])
    enable_auto_calibration = bool(job.get("enable_auto_calibration"))
    prepare_calibration_files = (
        "yes"
        if enable_auto_calibration and _cfg_yes(policy.get("prepare_calibration_files"), default=False)
        else "no"
    )
    # run_preprocess() routes automatic-calibration jobs to the
    # build_hydromodel workflow, so this cfg never asks for calibration files.
    calibration_flag = "0" if prepare_calibration_files == "no" else str(policy.get("calibration_flag", "1"))
    observation_file = ""
    observation_sheetname_date: dict[str, list[str]] = {}
    simufiles_to_compare: list[list[str]] = []
    spinup_years = _job_spinup_years(job)
    calculate_components_period = [ys + spinup_years, ye]
    text = TEMPLATE_CFG.read_text(encoding="utf-8")
    updates = preprocess_database_cfg_updates()
    updates.update(dem=str(dem_path_for_job(job)), high_dem=str(dem_path_for_job(job)))
    product = precipitation_source_for_job(job)
    if product:
        updates["prcp_file"] = ("gee:" + product.key if product.backend == "gee" else product.key)
    temperature = temperature_source_for_job(job)
    if temperature:
        updates.update({key: "gee:" + temperature.key for key in ("tem_file", "tmin_file", "tmax_file")})
    land_use = land_use_source_for_job(job)
    if land_use:
        from src.funcs import landuse_catalog
        updates["landuse_file"] = landuse_catalog.database_path(land_use, tp_database_dir())
    soil = soil_source_for_job(job)
    if soil:
        updates["soil_source"] = soil.key
        if not soil_gravel_correction_for_job(job):
            updates["soil_gravel_correction"] = "no"
    updates.update(glacier_cfg_updates(job))
    updates.update(uploaded_cfg_updates(job))
    updates.update(advanced_settings.elevation_correction_flags(
        (job.get("metadata") or {}).get("job_input"), user_data_upload.UPLOAD_SOURCE))
    updates.update(advanced_settings.forcing_downscaling_updates((job.get("metadata") or {}).get("job_input")))
    updates.update(advanced_settings.glacier_area_cfg_updates((job.get("metadata") or {}).get("job_input")))
    gee = gee_settings()
    updates.update(gee_project=gee["project"], gee_service_account=gee["service_account"],
                   gee_private_key_file=gee["private_key_file"])
    updates.update({
        "program_path": str(REPO_ROOT),
        "out_folder": str(runmodel_dir),
        "main_and_subbasin_shps": json.dumps([str(boundary_vector)]),
        "model_res": str(int(job["model_res"])),
        "ys": str(ys),
        "ye": str(ye),
        "spinupyears": str(spinup_years),
        "forcing_cut": json.dumps([ys, min(2025, max(ys, ye))]),
        "prepare_glacier": str(policy.get("prepare_glacier", "yes")),
        "prepare_forcing": str(policy.get("prepare_forcing", "yes")),
        "prepare_calibration_files": prepare_calibration_files,
        # auto: parallel.py sizes the agents from the adjustable parameters (+ 1 in GLM); the
        # package launcher passes the user's number (default parameters + 1, at most CPU cores - 1).
        "agents_num": "auto",
        "glacier_resolution": str(glacier_resolution_for(int(job["model_res"]))),
        "glamass_statistic_flag": "0",
        "basin_quality_iou_threshold": "0.85",
        "basin_quality_area_tolerance": "0.25",
        "basin_quality_area_abs_tolerance_cells": "10",
        "basin_quality_majority_fraction": "0.5",
        "choose_rgi_id_zone_file": "",
        "statistic_bands_number": "1",
        "wintermonth": json.dumps(job_winter_months(job)),
        "observation_file": observation_file,
        "observation_sheetname_date": json.dumps(observation_sheetname_date),
        "simufiles_to_compare": json.dumps(simufiles_to_compare),
        "calculate_components_period": json.dumps(calculate_components_period),
        "calibration_flag": calibration_flag,
        "comment": "website_preprocess",
    })
    updates.update(_confirmed_local_network_settings(job))
    overrides = ((job.get("metadata") or {}).get("job_input") or {}).get("parameter_overrides")
    if overrides:
        # Plain runs use the initial values of the job parameter table too.
        updates["parameter_csv"] = str(advanced_settings.write_parameter_csv(
            overrides, Path(job["metadata"]["paths"]["job_dir"]) / "config" / "parameter.csv"))
    for key, value in updates.items():
        text = _set_cfg_value(text, key, value)
    # A template key that is not in preprocess_database_cfg_updates() keeps its
    # ${DATABASE_ROOT} placeholder: point it at the configured database root.
    text = "".join(
        line if line.lstrip().startswith(("#", ";")) else line.replace("${DATABASE_ROOT}", str(tp_database_dir()))
        for line in text.splitlines(keepends=True))
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(text, encoding="utf-8")
    return cfg_path


OUTLET_TABLE_COLUMNS = [
    "id", "lat", "lng", "prepare_sphy_observations", "runoff_data_path", "group",
    "runoff_yrs", "wr_yrs", "scf_yrs", "gmb_yrs",
    "ys", "ye", "spinupyears", "forcing_cut", "model_res",
    "winter_months", "scf_bands", "calibrate_tr", "calibrate_wr", "calibrate_scf", "calibrate_gmb",
    "use_own_gmb_obs", "use_own_boundary", "notes",
]


def _parse_winter_months(value: Any) -> list[int] | None:
    """Stored winter months ("11,12,1,2", "10-3" or a list); None if not usable."""
    if isinstance(value, (list, tuple)):
        text = ",".join(str(item) for item in value)
    elif isinstance(value, float) and not isinstance(value, bool) and value == int(value):
        text = str(int(value))
    else:
        text = str(value or "").strip()
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    if re.fullmatch(r"\d{1,2}\.0+", text):
        text = text.split(".")[0]
    if not text:
        return None
    range_match = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", text)
    if range_match:
        # Same rules as Basin_delineator/delineator/outlet_table.parse_winter_months: a
        # range wraps around the new year and spans at most 6 months.
        first, last = int(range_match.group(1)), int(range_match.group(2))
        if not (1 <= first <= 12 and 1 <= last <= 12) or first <= last:
            return None
        months = [first]
        while months[-1] != last:
            months.append(months[-1] % 12 + 1)
        return months if len(months) <= MAX_WINTER_RANGE_MONTHS else None
    parts = [part.split(".")[0] if re.fullmatch(r"\d{1,2}\.0+", part) else part
             for part in re.split(r"[,;/\s]+", text) if part]
    if not parts or any(not re.fullmatch(r"\d{1,2}", part) or not 1 <= int(part) <= 12 for part in parts):
        return None
    months = [int(part) for part in parts]
    return months if len(set(months)) == len(months) else None


def job_winter_months(job: dict[str, Any]) -> list[int]:
    metadata = job.get("metadata") or {}
    raw = (metadata.get("job_input") or {}).get("winter_months") or metadata.get("winter_months")
    months = _parse_winter_months(raw)
    if raw not in (None, "", []) and months is None:
        raise PreprocessError("winter_months must be a range like 10-3 or a list like 11,12,1,2.",
                              {"field": "winter_months", "value": raw})
    return months or list(DEFAULT_WINTER_MONTHS)


def _job_storage_name(job: dict[str, Any]) -> str:
    return str(job.get("storage_name") or job.get("metadata", {}).get("storage_name") or job["job_name"])


def _runoff_upload_path(job: dict[str, Any]) -> Path:
    runoff_upload = (job.get("metadata") or {}).get("runoff_upload") or {}
    runoff_path = Path(str(runoff_upload.get("runoff_file_path") or ""))
    if not runoff_path.is_file():
        raise PreprocessError(
            "Runoff observation upload is required for automatic calibration.",
            {"runoff_file_path": str(runoff_path)},
        )
    return runoff_path


def _job_calibration_switches(job: dict[str, Any]) -> dict[str, str]:
    """yes/no per observation group (TR, WR, SCF, GMB); missing metadata means yes."""
    metadata = job.get("metadata") or {}
    inputs = metadata.get("job_input") or {}
    switches = {}
    for name in ("calibrate_tr", "calibrate_wr", "calibrate_scf", "calibrate_gmb"):
        value = inputs.get(name, metadata.get(name, True))
        if isinstance(value, str):
            value = value.strip().lower() not in {"0", "false", "no", "off"}
        switches[name] = "yes" if value is None or bool(value) else "no"
    return switches


def _job_spinup_years(job: dict[str, Any]) -> int:
    """Years after the model start that are simulated but not written to output."""
    metadata = job.get("metadata") or {}
    value = metadata.get("spinup_years", (metadata.get("job_input") or {}).get("spinup_years", 0))
    try:
        years = int(value or 0)
    except (TypeError, ValueError) as exc:
        raise PreprocessError("spinup_years must be a whole number.", {"value": value}) from exc
    if years < 0:
        raise PreprocessError("spinup_years must not be negative.", {"value": years})
    return years


def _metadata_year_range(job: dict[str, Any], key: str, default: str) -> str:
    metadata = job.get("metadata") or {}
    value = metadata.get(key) or (metadata.get("job_input") or {}).get(key) or default
    text = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{4}", text):
        raise PreprocessError(f"{key} must use YYYY-YYYY format.", {"field": key, "value": text})
    return text


def _confirmed_local_network_settings(job):
    metadata = job.get('metadata') or {}
    try:
        return local_network_handoff.confirmed_settings(
            (metadata.get('paths') or {}).get('boundary_dir'), _job_storage_name(job),
            job['model_res'], required=bool(delineation_settings.from_job(job)) or int(job['model_res']) < 250,
            dem_path=data_paths.shared_dem_path())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise PreprocessError(str(exc), {'reason': 'local_network_handoff', 'field': 'model_res'}) from exc


def _write_autocalibration_build_config(job: dict[str, Any], job_dir: Path) -> Path:
    template = WEBSITE_BUILD_CONFIG
    if not template.is_file():
        raise PreprocessError("website_build_config.py was not found.", {"path": str(template)})

    storage_name = _job_storage_name(job)
    config_dir = job_dir / "config"
    build_output_dir = job_dir / "delineation"
    map_dir = build_output_dir / "map"
    config_dir.mkdir(parents=True, exist_ok=True)
    build_output_dir.mkdir(parents=True, exist_ok=True)
    map_dir.mkdir(parents=True, exist_ok=True)

    switches = _job_calibration_switches(job)
    # The runoff file is only needed when total or winter runoff is calibrated.
    needs_runoff = "yes" in (switches["calibrate_tr"], switches["calibrate_wr"])
    runoff_path = _runoff_upload_path(job) if needs_runoff else ""
    # Absolute database roots and every path built from them (shared with boundary_service).
    database_block = data_paths.database_override_block(
        template, REPO_ROOT, tp_db=tp_database_dir(), delineator_db=basin_delineator_database_dir())
    gee = gee_settings()
    sim_start = int(job["simulation_start_year"])
    sim_end = int(job["simulation_end_year"])
    model_years = f"{sim_start}-{sim_end}"
    # Switched-off groups get a blank window (allowed by the outlet table for
    # calibrate_*=no) and do not set the snow/GMB dataset years, so e.g. a
    # pre-2000 model without snow/GMB calibration never asks MODIS/Hugonnet
    # for years they do not cover.
    runoff_years = (_metadata_year_range(job, "runoff_calibration_years", model_years)
                    if switches["calibrate_tr"] == "yes" else "")
    winter_runoff_years = (
        _metadata_year_range(job, "winter_runoff_calibration_years", runoff_years or model_years)
        if switches["calibrate_wr"] == "yes" else ""
    )
    snow_years = (_metadata_year_range(job, "snow_calibration_years", model_years)
                  if switches["calibrate_scf"] == "yes" else "")
    gmb_years = (_metadata_year_range(job, "glacier_gmb_calibration_years", model_years)
                 if switches["calibrate_gmb"] == "yes" else "")
    extra_settings = "HIGH_RES = True\n" if delineation_settings.from_job(job) else ""
    local_settings = _confirmed_local_network_settings(job)
    if local_settings and not extra_settings:
        extra_settings = "HIGH_RES = True\n"
    dem = str(dem_path_for_job(job))
    section_settings = {'Database': {'dem': dem, 'high_dem': dem}}
    extra_settings += f"LOCAL_DELINEATION_DEM = {str(data_paths.shared_dem_path())!r}\n"
    if local_settings:
        # Only local_network_bundle is a user key of [General]: the per-model cfg
        # generator derives flow_outlets from the bundle and writes the generated
        # keys from the build settings, which preflight refuses as overrides.
        section_settings['General'] = {'local_network_bundle': local_settings['local_network_bundle']}
        extra_settings += (f"BASIN_FRACTION_WEIGHTING = {local_settings['basin_fraction_weighting']!r}\n"
                           f"CLONE_COVER_POLYGON = {local_settings['clone_cover_polygon'] == 'yes'}\n")
    product = precipitation_source_for_job(job)
    glacier_resolution = glacier_resolution_for(int(job["model_res"]))
    if glacier_resolution != TEMPLATE_GLACIER_RESOLUTION:
        section_settings['Glacier'] = {'glacier_resolution': str(glacier_resolution)}
    if product:
        section_settings.setdefault('Database', {})['prcp_file'] = ('gee:' + product.key if product.backend == 'gee' else product.key)
    temperature = temperature_source_for_job(job)
    if temperature:
        section_settings.setdefault("Database", {}).update({key: "gee:" + temperature.key for key in ("tem_file", "tmin_file", "tmax_file")})
    land_use = land_use_source_for_job(job)
    if land_use:
        from src.funcs import landuse_catalog
        section_settings.setdefault("Database", {})["landuse_file"] = landuse_catalog.database_path(land_use, tp_database_dir())
    soil = soil_source_for_job(job)
    if soil:
        section_settings.setdefault("Database", {})["soil_source"] = soil.key
        if not soil_gravel_correction_for_job(job):
            section_settings["Database"]["soil_gravel_correction"] = "no"
    glacier_outlines, ice_thickness = glacier_choice_for_job(job)
    if (glacier_outlines, ice_thickness) != ("rgi6", "farinotti"):
        # The command-line settings (build_hydromodel._apply_glacier_sources); the defaults write nothing.
        extra_settings += f"GLACIER_OUTLINES = {glacier_outlines!r}\nICE_THICKNESS = {ice_thickness!r}\n"
    uploaded = uploaded_cfg_updates(job)
    if uploaded:
        section_settings.setdefault("Database", {}).update(uploaded)
    flags = advanced_settings.elevation_correction_flags((job.get("metadata") or {}).get("job_input"),
                                                         user_data_upload.UPLOAD_SOURCE)
    flags.update(advanced_settings.forcing_downscaling_updates((job.get("metadata") or {}).get("job_input")))
    if flags:
        section_settings.setdefault("Forcing", {}).update(flags)
    job_input = (job.get("metadata") or {}).get("job_input") or {}
    extra_settings += advanced_settings.small_basin_config_lines(job_input.get("small_basin_delineation"))
    extra_settings += advanced_settings.glacier_config_lines(job_input)
    if job_input.get("parameter_overrides"):
        # Job copy of default_parameter.csv with the user's initial values and ranges.
        parameter_csv = advanced_settings.write_parameter_csv(
            job_input["parameter_overrides"], config_dir / "parameter.csv")
        section_settings['Calibration'] = {'parameter_csv': str(parameter_csv)}
    # The HPC result step downloads the selected run's files of calibration_simu_files into
    # Autocalibration_Result, so every calibration run keeps the compact set.
    section_settings.setdefault('Calibration', {})['calibration_save_simu'] = 'compact'
    if switches["calibrate_gmb"] == "yes":
        own_gmb = bool((job_input.get("own_gmb_content") or "").strip())
        gmb_source = "own" if own_gmb else str(job_input.get("gmb_source") or "hugonnet")
        if gmb_source == "barandun":
            # Falls back to Hugonnet (with a warning in the build log) outside the Barandun coverage.
            extra_settings += "GMB_SOURCE = 'barandun'\n"
    if section_settings:
        extra_settings += f'PREPROCESS_CFG_OVERRIDES = {section_settings!r}\n'
    if snow_years:
        snow_start, snow_end = [int(x) for x in snow_years.split("-")]
        extra_settings += f"GEE_SNOW_START_YEAR = {snow_start}\nGEE_SNOW_END_YEAR = {snow_end}\n"
    if gmb_years:
        gmb_start, gmb_end = [int(x) for x in gmb_years.split("-")]
        extra_settings += f"GMB_START_YEAR = {gmb_start}\nGMB_END_YEAR = {gmb_end}\n"

    delineation = delineation_settings.from_job(job)
    # The user's glacier mass balance table replaces Hugonnet (GMB calibrated only).
    own_gmb_content = ((job.get("metadata") or {}).get("job_input") or {}).get("own_gmb_content") or ""
    own_gmb_path = (str(own_gmb_settings.write(own_gmb_content, config_dir / "own_gmb.csv"))
                    if switches["calibrate_gmb"] == "yes" and own_gmb_content.strip() else "")
    outlet_csv = config_dir / "autocalibration_outlet.csv"
    with outlet_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([*OUTLET_TABLE_COLUMNS, *(delineation_settings.COLUMNS if delineation else ())])
        writer.writerow([
            storage_name, job["outlet_latitude"], job["outlet_longitude"],
            "yes", runoff_path, storage_name,
            runoff_years, winter_runoff_years, snow_years, gmb_years,
            sim_start, sim_end, _job_spinup_years(job),
            "model",  # the forcing follows the years the user chose, whatever its source
            int(job["model_res"]),
            ",".join(map(str, job_winter_months(job))),
            "",  # scf_bands: blank keeps the build config default (GEE_SNOW_ELEV_BANDS)
            switches["calibrate_tr"], switches["calibrate_wr"], switches["calibrate_scf"], switches["calibrate_gmb"],
            own_gmb_path,
            "",  # use_own_boundary: an uploaded boundary arrives as a confirmed local network bundle
            "",
            *(delineation_settings.csv_values(delineation) if delineation else ()),
        ])

    config_path = config_dir / "autocalibration_build_config.py"
    text = template.read_text(encoding="utf-8")
    overrides = f'''

# ---- Website local/HPC autocalibration overrides ----
# Template: website/services/website_build_config.py (not the repository hydromodel_config.py).
SPHY_SMART_TUNE_ENABLED = {calibration_settings.smart_tune_enabled(job)!r}
OUTLETS_CSV = {str(outlet_csv)!r}
OUTPUT_DIR = {str(build_output_dir)!r}
HYDROMODEL_OUTPUT_DIR = {str(job_dir.parent)!r}
MAP_FOLDER = {str(map_dir)!r}
GENERATE_ISOLATED_HYDROMODEL = "yes"
CALIBRATION_WINDOWS_PER_MODEL = True
OUTPUT_EXT = "shp"
OUTPUT_CSV = True
MAKE_MAP = False
MAP_RIVERS = False
CALC_GEE_STATS = False
CALC_LOCAL_GMB = False
{database_block}PICKLE_DIR = {basin_pickle_dir()!r}
GEE_PROJECT = {gee["project"]!r}
GEE_SERVICE_ACCOUNT = {gee["service_account"]!r}
GEE_PRIVATE_KEY_FILE = {gee["private_key_file"]!r}
{extra_settings}PLOTS = False
VERBOSE = True
'''
    config_path.write_text(text + overrides, encoding="utf-8")
    return config_path


def preprocess_timeout_seconds() -> int:
    try:
        return max(60, int(os.environ.get("HYDRO2GO_PREPROCESS_TIMEOUT_SECONDS", "7200")))
    except ValueError:
        return 7200


def _run_build_command(job: dict[str, Any], command: list[str], log_path: Path, env: dict[str, str],
                       timeout_message: str) -> int:
    """Run a build command in its own process group with its output in ``log_path``; returns the exit code."""
    job_id = str(job["id"])
    # Unbuffered Python output keeps the lines of the build and of the
    # processes it starts in the order they were printed.
    env = {**env, "PYTHONUNBUFFERED": "1"}
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    with log_path.open("wb") as log_handle:
        log_handle.write(("$ " + " ".join(command) + "\n\n").encode("utf-8"))
        log_handle.flush()
        process = process_control.start_process(
            command,
            cwd=str(REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
        )
        with ACTIVE_LOCK:
            ACTIVE_PROCESSES[job_id] = process
        _report_process(job_id, process, command)
        timed_out = False
        try:
            process.wait(timeout=preprocess_timeout_seconds())
        except subprocess.TimeoutExpired:
            timed_out = True
            cancel_job(job_id)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        finally:
            tree_stopped = process_control.finish_process_tree(process)
            if tree_stopped:
                with ACTIVE_LOCK:
                    if ACTIVE_PROCESSES.get(job_id) is process:
                        ACTIVE_PROCESSES.pop(job_id, None)
                _report_process(job_id, None)
        if not tree_stopped:
            log_handle.write(b"\n[build_process_unconfirmed] Process group could not be confirmed stopped.\n")
            raise PreprocessError(
                "The build process group could not be confirmed stopped; retry is blocked until it ends.",
                {"reason": "build_process_unconfirmed", "log_path": str(log_path),
                 "command": command, "returncode": process.returncode, "timed_out": timed_out},
            )
        log_handle.write(f"\n[elapsed_seconds] {time.time() - start:.1f}\n".encode("utf-8"))
        if timed_out:
            log_handle.write(
                f"[timeout] stopped after HYDRO2GO_PREPROCESS_TIMEOUT_SECONDS={preprocess_timeout_seconds()}\n".encode("utf-8"))
    if timed_out:
        raise PreprocessError(timeout_message, {"log_path": str(log_path), "command": command})
    return int(process.returncode)


def run_autocalibration_preprocess(job: dict[str, Any], results_dir: Path) -> PreprocessResult:
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    storage_name = _job_storage_name(job)
    basin_dir = job_dir.parent / storage_name
    runmodel_dir = basin_dir / "Runmodel"
    cfg_path = basin_dir / f"{storage_name}preprocess.cfg"
    log_path = job_dir / "logs" / "preprocess.log"
    result_zip_path = results_dir / f"{storage_name}.zip"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    result_zip_path.parent.mkdir(parents=True, exist_ok=True)

    prepare_dem(job)
    config_path = _write_autocalibration_build_config(job, job_dir)
    mode = preprocess_mode()
    if mode == "dryrun":
        log_path.write_text(
            json.dumps(
                {
                    "mode": "dryrun",
                    "message": "Autocalibration build config generated. Set HYDRO2GO_PREPROCESS_MODE=run to execute build_hydromodel.py.",
                    "config_path": str(config_path),
                    "runmodel_dir": str(runmodel_dir),
                    "python": preprocess_python(),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        zip_path = package_service.build_result_package(job, result_zip_path, runmodel_dir=runmodel_dir)
        return PreprocessResult("dryrun", str(cfg_path), str(log_path), str(runmodel_dir), zip_path)

    if mode != "run":
        raise PreprocessError("Unsupported HYDRO2GO_PREPROCESS_MODE.", {"mode": mode})

    command = [preprocess_python(), str(REPO_ROOT / "build_hydromodel.py"), str(config_path)]
    if _cfg_yes(os.environ.get("HYDRO2GO_SKIP_SCF"), default=False):
        command.append("--skip-scf")
    if _cfg_yes(os.environ.get("HYDRO2GO_SKIP_GMB"), default=False):
        command.append("--skip-gmb")
    env = os.environ.copy()
    env["PYTHON"] = preprocess_python()
    env["HYDRO2GO_JOB_ID"] = str(job["id"])
    env.setdefault("SPHY_EXISTING_OUTPUT_ACTION", "o")
    returncode = _run_build_command(job, command, log_path, env, "Autocalibration build workflow timed out.")
    if returncode != 0:
        raise PreprocessError(
            process_control.failure_message("Autocalibration build workflow", returncode, log_path),
            {"log_path": str(log_path), "returncode": returncode, "command": command,
             "failure_reason": process_control.failure_reason_from_log(log_path)},
        )
    if not runmodel_dir.is_dir() or not cfg_path.is_file():
        raise PreprocessError(
            "Autocalibration build workflow did not create the expected Runmodel/cfg outputs.",
            {"runmodel_dir": str(runmodel_dir), "cfg_path": str(cfg_path), "log_path": str(log_path)},
        )

    zip_path = package_service.build_result_package(job, result_zip_path, runmodel_dir=runmodel_dir)
    return PreprocessResult("run", str(cfg_path), str(log_path), str(runmodel_dir), zip_path, returncode)


def run_preprocess(job: dict[str, Any], results_dir: Path) -> PreprocessResult:
    job_dir = Path(job["metadata"]["paths"]["job_dir"])
    storage_name = _job_storage_name(job)
    runmodel_dir = job_dir / "Runmodel"
    preprocess_dir = job_dir / "preprocess"
    cfg_path = preprocess_dir / f"{storage_name}preprocess.cfg"
    log_path = job_dir / "logs" / "preprocess.log"
    result_zip_path = results_dir / f"{storage_name}.zip"
    policy = job["metadata"].get("preprocess_policy", {})
    if bool(job.get("enable_auto_calibration")) and _cfg_yes(policy.get("prepare_calibration_files"), default=False):
        return run_autocalibration_preprocess(job, results_dir)

    prepare_dem(job)
    write_preprocess_cfg(job, cfg_path, runmodel_dir)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    mode = preprocess_mode()
    if mode == "dryrun":
        log_path.write_text(
            json.dumps(
                {
                    "mode": "dryrun",
                    "message": "Preprocess cfg generated. Set HYDRO2GO_PREPROCESS_MODE=run to execute run_preprocess.sh.",
                    "cfg_path": str(cfg_path),
                    "runmodel_dir": str(runmodel_dir),
                    "python": preprocess_python(),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        zip_path = package_service.build_result_package(job, result_zip_path, runmodel_dir=runmodel_dir)
        return PreprocessResult("dryrun", str(cfg_path), str(log_path), str(runmodel_dir), zip_path)

    if mode != "run":
        raise PreprocessError("Unsupported HYDRO2GO_PREPROCESS_MODE.", {"mode": mode})
    if not RUN_PREPROCESS.is_file():
        raise PreprocessError("run_preprocess.sh was not found.", {"path": str(RUN_PREPROCESS)})

    env = os.environ.copy()
    env["PYTHON"] = preprocess_python()
    env["HYDRO2GO_JOB_ID"] = str(job["id"])
    env.setdefault("SPHY_EXISTING_OUTPUT_ACTION", "o")
    command = ["bash", str(RUN_PREPROCESS), str(cfg_path)]
    returncode = _run_build_command(job, command, log_path, env, "run_preprocess.sh timed out.")
    if returncode != 0:
        raise PreprocessError(
            process_control.failure_message("run_preprocess.sh", returncode, log_path),
            {"log_path": str(log_path), "returncode": returncode, "command": command,
             "failure_reason": process_control.failure_reason_from_log(log_path)},
        )
    zip_path = package_service.build_result_package(job, result_zip_path, runmodel_dir=runmodel_dir)
    return PreprocessResult("run", str(cfg_path), str(log_path), str(runmodel_dir), zip_path, returncode)
