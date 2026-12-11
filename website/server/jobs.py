"""Job validation, creation, listing, access control, result packages and status changes."""

from __future__ import annotations

import csv
import datetime
import io
import json
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import zipfile
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any
from services import advanced_settings
from server import data_paths
from services import own_gmb_settings
from services import delineation_settings
from services import boundary_service
from services import hpc_service
from server import job_state
from services import package_service
from services import preprocess_service
from services import shapefile_service
from server.core import (
    ADMIN_EMAIL,
    AppError,
    BOUNDARY_ESTIMATE_SECONDS,
    CALIBRATION_COMPONENTS,
    DEFAULT_WINTER_MONTHS,
    EXECUTION_ESTIMATE_SECONDS,
    HUGONNET_YEAR_MAX,
    HUGONNET_YEAR_MIN,
    BARANDUN_YEAR_MAX,
    BARANDUN_YEAR_MIN,
    GMB_SOURCES,
    JOBS_DIR,
    JOB_NAME_MAX_LENGTH,
    JOB_NAME_PATTERN,
    JOB_NAME_RE,
    JOB_NAME_RULE_MESSAGE,
    JobInput,
    MAX_ACTIVE_JOBS_PER_USER,
    MAX_RUNOFF_CSV_BYTES,
    MIN_SPINUP_YEARS,
    MODEL_YEAR_MAX,
    MODEL_YEAR_MIN,
    MODIS_SNOW_YEAR_MAX,
    MODIS_SNOW_YEAR_MIN,
    PENDING_UPLOAD_DIR,
    PREVIEW_TTL_SECONDS,
    PUBLIC_PREVIEW_DIR,
    RESULTS_DIR,
    SUPPORTED_LAT_MAX,
    SUPPORTED_LAT_MIN,
    SUPPORTED_LON_MAX,
    SUPPORTED_LON_MIN,
    active_job_limit_message,
    db,
    is_admin_user,
    job_lock,
    job_storage_name,
    make_unique_storage_name,
    now_ts,
    parse_switch,
    parse_winter_months,
    public_base_url,
    row_to_dict,
    update_job_record,
    winter_months_text,
    worker_limits,
)
from server.auth import (
    bearer_token,
    user_from_token,
)
from server.notifications import notify_admin_approval_needed, notify_job_finished


def parse_year_span(field: str, value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})\s*", value)
    if not match:
        raise AppError(HTTPStatus.BAD_REQUEST, f"{field} must use YYYY-YYYY format.", {"field": field})
    start, end = int(match.group(1)), int(match.group(2))
    if start > end:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            f"{field} start year must be less than or equal to end year.",
            {"field": field, "start_year": start, "end_year": end},
        )
    return start, end


def validate_runoff_calibration_period(
    period: tuple[int, int],
    runoff_validation: dict[str, Any],
    field: str = "runoff_calibration_years",
) -> None:
    """Inside the uploaded CSV; whether the model years cover the period is checked with the other groups."""
    runoff_start, runoff_end = period
    csv_start = runoff_validation.get("year_min")
    csv_end = runoff_validation.get("year_max")
    if csv_start is None or csv_end is None:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Runoff CSV has no usable numeric runoff values.",
            {"field": "runoff_file_content"},
        )
    csv_start = int(csv_start)
    csv_end = int(csv_end)
    if runoff_start < csv_start or runoff_end > csv_end:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Runoff calibration period must be within the uploaded runoff CSV year range.",
            {
                "field": field,
                "runoff_start_year": runoff_start,
                "runoff_end_year": runoff_end,
                "csv_start_year": csv_start,
                "csv_end_year": csv_end,
            },
        )


def _forcing_year_limits(data: dict[str, Any]) -> tuple[int, int]:
    """Years the chosen forcing covers, as the page (forcingYearRange). An uploaded forcing has no catalog years
    (it is checked against the model years when it is uploaded); an unknown source is refused later."""
    from hydroforcing.catalog import website_options
    from hydroforcing.temperature_catalog import website_options as temperature_options
    first, last = MODEL_YEAR_MIN, MODEL_YEAR_MAX
    precipitation = {p['key']: p for p in website_options(MODEL_YEAR_MAX)}
    temperatures = {p['key']: p for p in temperature_options(MODEL_YEAR_MAX)}
    for option in (precipitation.get(str(data.get("precipitation_source") or "local").strip()),
                   temperatures.get(str(data.get("temperature_source") or "local").strip())):
        if option:
            first = max(first, option.get('model_first_year', option['first_year']))
            last = min(last, option['last_year'])
    return first, last


# Form labels of the validated fields; an invalid form names the field to change.
FIELD_LABELS = {
    "job_name": "Job Name",
    "model_res": "Model Resolution",
    "outlet": "Outlet longitude/latitude",
    "simulation_years": "Model Start/End Year",
    "spinup_years": "Spin-up Years",
    "enable_auto_calibration": "Enable Automatic Calibration",
    "calibration_run_target": "Run automatic calibration on",
    "calibrate_tr": "Automatic calibration observation groups",
    "runoff_file_name": "Runoff Observation CSV",
    "runoff_file_content": "Runoff Observation CSV",
    "runoff_file_size": "Runoff Observation CSV",
    "runoff_calibration_years": "Total Runoff Calibration Period (TR)",
    "winter_runoff_calibration_years": "Winter Runoff Calibration Period (WR)",
    "snow_calibration_years": "Snow Calibration Period",
    "glacier_gmb_calibration_years": "Glacier GMB Calibration Period",
    "winter_months": "Winter months (WR)",
}


def validate_job_input(data: dict[str, Any]) -> JobInput:
    """Validate a job form; errors name the field to change ("<label>: <problem>")."""
    try:
        return _validate_job_input(data)
    except AppError as exc:
        field = exc.details.get("field")
        if field is None and exc.message.startswith(("Simulation", "Model years")):
            field = "simulation_years"
        if field is None and exc.message.startswith("Outlet"):
            field = "outlet"
        if field is None and exc.message.startswith("Runoff CSV"):
            field = "runoff_file_content"
        label = FIELD_LABELS.get(field)
        if not label:
            raise
        message = exc.message if exc.message.startswith(f"{label}: ") else f"{label}: {exc.message}"
        raise AppError(exc.status, message, {**exc.details, "field": field, "field_label": label}) from exc


def _validate_basics(data: dict[str, Any]) -> dict[str, Any]:
    """Job name, model grid, outlet, model years, spin-up and purpose."""
    job_name = str(data.get("job_name", "")).strip()
    if not JOB_NAME_RE.fullmatch(job_name):
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            JOB_NAME_RULE_MESSAGE,
            {"field": "job_name", "pattern": JOB_NAME_PATTERN, "max_length": JOB_NAME_MAX_LENGTH},
        )

    allowed_model_res = {30, 60, 90, 250, 500, 1000, 2000, 3000, 4000, 5000, 10000}
    try:
        if data.get("model_res") is not None:
            model_res = int(data.get("model_res"))
        else:
            model_res = int(float(data.get("model_resolution_100m")) * 100)
    except (TypeError, ValueError) as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Model resolution must be an integer.", {"field": "model_res"}) from exc
    if model_res not in allowed_model_res:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Model resolution must be one of the supported fixed options.",
            {"field": "model_res", "allowed": sorted(allowed_model_res)},
        )
    resolution = model_res / 100.0

    try:
        lon = float(data.get("outlet_longitude"))
        lat = float(data.get("outlet_latitude"))
    except (TypeError, ValueError) as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Outlet longitude and latitude must be numbers.") from exc
    if not (SUPPORTED_LON_MIN <= lon <= SUPPORTED_LON_MAX) or not (SUPPORTED_LAT_MIN <= lat <= SUPPORTED_LAT_MAX):
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Outlet coordinates are outside the Hydro2Go supported region.",
            {
                "field": "outlet",
                "longitude_min": SUPPORTED_LON_MIN,
                "longitude_max": SUPPORTED_LON_MAX,
                "latitude_min": SUPPORTED_LAT_MIN,
                "latitude_max": SUPPORTED_LAT_MAX,
            },
        )

    try:
        start_year = int(data.get("simulation_start_year"))
        end_year = int(data.get("simulation_end_year"))
    except (TypeError, ValueError) as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Simulation years must be integers.") from exc
    if start_year > end_year:
        raise AppError(HTTPStatus.BAD_REQUEST, "Simulation start year must be less than or equal to end year.")
    if start_year < MODEL_YEAR_MIN or end_year > MODEL_YEAR_MAX:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            f"Model years must be within the ERA5 supported range {MODEL_YEAR_MIN}-{MODEL_YEAR_MAX}.",
            {"field": "simulation_years", "min": MODEL_YEAR_MIN, "max": MODEL_YEAR_MAX},
        )

    # Spin-up years are simulated but not written (at least MIN_SPINUP_YEARS).
    raw_spinup = data.get("spinup_years")
    try:
        spinup_value = float(raw_spinup) if raw_spinup not in (None, "") else 0.0
    except (TypeError, ValueError) as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Spin-up years must be a whole number.",
                       {"field": "spinup_years"}) from exc
    if isinstance(raw_spinup, bool) or not spinup_value.is_integer():
        raise AppError(HTTPStatus.BAD_REQUEST, "Spin-up years must be a whole number.",
                       {"field": "spinup_years"})
    spinup_years = int(spinup_value)
    if spinup_years < MIN_SPINUP_YEARS or start_year + spinup_years > end_year:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Spin-up years must be at least 2 and leave at least one output year.",
            {"field": "spinup_years", "min": MIN_SPINUP_YEARS, "max": end_year - start_year},
        )

    purpose = str(data.get("job_purpose", "")).strip() or "Hydro2Go basin preprocessing task"
    return dict(job_name=job_name, model_resolution_100m=resolution, outlet_longitude=lon, outlet_latitude=lat,
                simulation_start_year=start_year, simulation_end_year=end_year, spinup_years=spinup_years,
                job_purpose=purpose)


def _validate_calibration(data: dict[str, Any], basics: dict[str, Any]) -> dict[str, Any]:
    """Calibration switches, target, observation windows and the uploaded observations."""
    start_year, end_year = basics["simulation_start_year"], basics["simulation_end_year"]
    spinup_years = basics["spinup_years"]
    try:
        # bool("false") is True, so parse the switch instead of casting it.
        auto = parse_switch(data.get("enable_auto_calibration"), False)
    except AppError as exc:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "enable_auto_calibration must be true or false.",
            {"field": "enable_auto_calibration"},
        ) from exc
    # The UI preselects "My local computer"; API clients get the same default.
    calibration_run_target = str(data.get("calibration_run_target") or "local").strip().lower()
    if not auto:
        calibration_run_target = "none"
    elif calibration_run_target not in {"hpc", "local"}:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "calibration_run_target must be hpc or local.",
            {"field": "calibration_run_target"},
        )
    runoff_file_name = str(data.get("runoff_file_name", "")).strip()
    runoff_file_content = str(data.get("runoff_file_content", ""))
    try:
        runoff_file_size = int(data.get("runoff_file_size") or len(runoff_file_content.encode("utf-8")))
    except (TypeError, ValueError):
        runoff_file_size = len(runoff_file_content.encode("utf-8"))
    runoff_years = str(data.get("runoff_calibration_years", "")).strip()
    winter_runoff_years = str(data.get("winter_runoff_calibration_years") or runoff_years).strip()
    snow_years = str(data.get("snow_calibration_years", "")).strip()
    gmb_years = str(data.get("glacier_gmb_calibration_years", "")).strip()
    switches = {name: parse_switch(data.get(name), True) for name in CALIBRATION_COMPONENTS}
    own_gmb_file_name = str(data.get("own_gmb_file_name", "")).strip()[:120]
    own_gmb_content = str(data.get("own_gmb_content", ""))
    own_gmb = bool(auto and switches["calibrate_gmb"] and own_gmb_content.strip())
    if not own_gmb:
        own_gmb_file_name, own_gmb_content = "", ""
    gmb_source = str(data.get("gmb_source") or "hugonnet").strip().lower()
    if gmb_source not in GMB_SOURCES:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown glacier mass balance source.", {"field": "gmb_source"})
    # Months of the winter-runoff observation (WR); blank keeps the default.
    winter_months = winter_months_text(parse_winter_months(data.get("winter_months")))
    if auto:
        output_start_year = start_year + spinup_years
        if not any(switches.values()):
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Select at least one observation group for automatic calibration.",
                {"field": "calibrate_tr"},
            )
        if switches["calibrate_scf"] and preprocess_service.preprocess_mode() == "run" and not preprocess_service.gee_settings()["project"]:
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Snow cover calibration is not available on this server (Earth Engine is not configured); switch snow cover off.",
                {"field": "calibrate_scf"},
            )
        needs_runoff = switches["calibrate_tr"] or switches["calibrate_wr"]
        if needs_runoff and not runoff_file_name:
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Runoff observation CSV is required for automatic calibration.",
                {"field": "runoff_file_name"},
            )
        if needs_runoff and not runoff_file_content.strip():
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Runoff observation CSV content is required for automatic calibration.",
                {"field": "runoff_file_content"},
            )
        if runoff_file_size > MAX_RUNOFF_CSV_BYTES:
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Runoff CSV is too large.",
                {"field": "runoff_file_size", "max_mb": round(MAX_RUNOFF_CSV_BYTES / (1024 * 1024), 2)},
            )
        # Only enabled groups get (and validate) a window. Switched-off groups
        # keep a blank window: the preprocessing outlet table accepts blank
        # windows for calibrate_*=no, and a placeholder window would ask the
        # snow/GMB steps for years outside the MODIS/Hugonnet record (e.g. a
        # pre-2000 model with snow and GMB calibration off).
        enabled_fields = (
            ("runoff_calibration_years", "calibrate_tr"),
            ("winter_runoff_calibration_years", "calibrate_wr"),
            ("snow_calibration_years", "calibrate_scf"),
            ("glacier_gmb_calibration_years", "calibrate_gmb"),
        )
        years = {
            "runoff_calibration_years": runoff_years,
            "winter_runoff_calibration_years": winter_runoff_years,
            "snow_calibration_years": snow_years,
            "glacier_gmb_calibration_years": gmb_years,
        }
        periods = {}
        for field, switch in enabled_fields:
            if not switches[switch]:
                years[field] = ""
                continue
            periods[field] = parse_year_span(field, years[field])
        if "snow_calibration_years" in periods:
            snow_start, snow_end = periods["snow_calibration_years"]
            if snow_start < MODIS_SNOW_YEAR_MIN or snow_end > MODIS_SNOW_YEAR_MAX:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Snow calibration years must be within the MODIS snow-cover period "
                    f"{MODIS_SNOW_YEAR_MIN}-{MODIS_SNOW_YEAR_MAX}.",
                    {"field": "snow_calibration_years", "min": MODIS_SNOW_YEAR_MIN, "max": MODIS_SNOW_YEAR_MAX},
                )
        if own_gmb:
            try:
                own_gmb_settings.validate(own_gmb_content, periods.get("glacier_gmb_calibration_years"))
            except ValueError as exc:
                raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "own_gmb_content"}) from exc
        elif "glacier_gmb_calibration_years" in periods and gmb_source == "barandun":
            gmb_start, gmb_end = periods["glacier_gmb_calibration_years"]
            if gmb_start < BARANDUN_YEAR_MIN or gmb_end > BARANDUN_YEAR_MAX:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Glacier GMB years must be within the Barandun et al. (2021) period "
                    f"{BARANDUN_YEAR_MIN}-{BARANDUN_YEAR_MAX}.",
                    {"field": "glacier_gmb_calibration_years", "min": BARANDUN_YEAR_MIN, "max": BARANDUN_YEAR_MAX},
                )
        elif "glacier_gmb_calibration_years" in periods:
            gmb_start, gmb_end = periods["glacier_gmb_calibration_years"]
            if gmb_start < HUGONNET_YEAR_MIN or gmb_end > HUGONNET_YEAR_MAX:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Glacier GMB years must be within the Hugonnet period "
                    f"{HUGONNET_YEAR_MIN}-{HUGONNET_YEAR_MAX}.",
                    {"field": "glacier_gmb_calibration_years", "min": HUGONNET_YEAR_MIN, "max": HUGONNET_YEAR_MAX},
                )
        if "glacier_gmb_calibration_years" in periods and not own_gmb:
            gmb_start, gmb_end = periods["glacier_gmb_calibration_years"]
            if gmb_end <= gmb_start:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Glacier GMB years must span at least one year (the end year is exclusive: 2000-2001 is the "
                    "year 2000).",
                    {"field": "glacier_gmb_calibration_years"},
                )
        runoff_years = years["runoff_calibration_years"]
        winter_runoff_years = years["winter_runoff_calibration_years"]
        snow_years = years["snow_calibration_years"]
        gmb_years = years["glacier_gmb_calibration_years"]
        if needs_runoff:
            runoff_validation, runoff_values = _parse_runoff_csv(runoff_file_content)
            forcing_first, forcing_last = _forcing_year_limits(data)
            year_min, year_max = runoff_validation.get("year_min"), runoff_validation.get("year_max")
            if year_min is not None and year_max is not None and (int(year_max) < forcing_first
                                                                  or int(year_min) > forcing_last):
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "No year of the uploaded runoff CSV lies inside the years of the chosen forcing.",
                    {"field": "runoff_file_name", "min": forcing_first, "max": forcing_last},
                )
            if "runoff_calibration_years" in periods:
                validate_runoff_calibration_period(periods["runoff_calibration_years"], runoff_validation)
            if "winter_runoff_calibration_years" in periods:
                validate_runoff_calibration_period(periods["winter_runoff_calibration_years"], runoff_validation,
                                                   "winter_runoff_calibration_years")
            refuse_unweightable_runoff(runoff_values, periods, parse_winter_months(winter_months))

        # Inside the dataset first (above), then inside the model years: the page moves the model years to a
        # period it can serve, so what remains here is a period the model years were typed away from.
        for field, (period_start, period_end) in periods.items():
            if period_start < output_start_year:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Calibration years must start after the spin-up years "
                    f"(outputs start in {output_start_year}).",
                    {"field": field, "output_start_year": output_start_year, "spinup_years": spinup_years,
                     "year": output_start_year},
                )
            # A GMB window "2000-2020" holds rates to 2019-12-31, so its last
            # year may be one after the model end year; the other windows
            # must end by the model end year.
            last_allowed = end_year + 1 if field == "glacier_gmb_calibration_years" else end_year
            if period_end > last_allowed:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    "Calibration years must end by the model end year.",
                    {"field": field, "model_end_year": end_year, "year": last_allowed},
                )
    return dict(enable_auto_calibration=auto, calibration_run_target=calibration_run_target,
                runoff_file_name=runoff_file_name, runoff_file_content=runoff_file_content,
                runoff_file_size=runoff_file_size, runoff_calibration_years=runoff_years,
                winter_runoff_calibration_years=winter_runoff_years, snow_calibration_years=snow_years,
                glacier_gmb_calibration_years=gmb_years, own_gmb_file_name=own_gmb_file_name,
                own_gmb_content=own_gmb_content, gmb_source=gmb_source, winter_months=winter_months, **switches)


def _validate_sources(data: dict[str, Any], basics: dict[str, Any], calibration: dict[str, Any]) -> dict[str, Any]:
    """Forcing, DEM, land use, soil and glacier data products."""
    start_year, end_year = basics["simulation_start_year"], basics["simulation_end_year"]
    own_gmb_content = calibration["own_gmb_content"]
    own_gmb = bool(own_gmb_content)
    from hydroforcing.catalog import website_options
    from services.user_data_upload import UPLOAD_SOURCE
    source = str(data.get("precipitation_source") or "local").strip()
    options = {p['key']: p for p in website_options(MODEL_YEAR_MAX)}
    if source not in options and source != UPLOAD_SOURCE:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown precipitation source.", {"field": "precipitation_source"})
    # An uploaded file is checked against the model years when it is uploaded.
    selected = options.get(source)
    if selected and (start_year < selected['first_year'] or end_year > selected['last_year']):
        raise AppError(HTTPStatus.BAD_REQUEST,
                       f"{selected['label']} supports model years {selected['first_year']}-{selected['last_year']} "
                       "(including spin-up); actual data completeness is checked during preparation.",
                       {"field": "simulation_years", "min": selected['first_year'], "max": selected['last_year']})
    from hydroforcing.temperature_catalog import website_options as temperature_options
    temperature_source = str(data.get("temperature_source") or "local").strip()
    temperatures = {p['key']: p for p in temperature_options(MODEL_YEAR_MAX)}
    if temperature_source not in temperatures and temperature_source != UPLOAD_SOURCE:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown temperature source.", {"field": "temperature_source"})
    selected_temperature = temperatures.get(temperature_source) or {'first_year': start_year, 'last_year': end_year}
    temperature_first = selected_temperature.get('model_first_year', selected_temperature['first_year'])
    if start_year < temperature_first or end_year > selected_temperature['last_year']:
        raise AppError(HTTPStatus.BAD_REQUEST,
                       f"{selected_temperature['label']} supports complete model years {temperature_first}-{selected_temperature['last_year']} (including spin-up).",
                       {"field": "simulation_years", "min": temperature_first, "max": selected_temperature['last_year']})
    from hydroforcing.dem import resolve as resolve_dem
    dem_source = str(data.get("dem_source") or "srtm90").strip()
    if resolve_dem(dem_source) is None and dem_source != UPLOAD_SOURCE:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown DEM source.", {"field": "dem_source"})
    from src.funcs import landuse_catalog
    land_use_source = str(data.get("land_use_source") or landuse_catalog.DEFAULT_KEY).strip()
    if land_use_source not in landuse_catalog.keys():
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown land use source.", {"field": "land_use_source"})
    from src.funcs import soil_catalog
    soil_source = str(data.get("soil_source") or soil_catalog.DEFAULT_KEY).strip()
    if soil_source not in soil_catalog.keys():
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown soil source.", {"field": "soil_source"})
    try:
        soil_gravel_correction = parse_switch(data.get("soil_gravel_correction"), True)
    except AppError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "soil_gravel_correction must be true or false.",
                       {"field": "soil_gravel_correction"}) from exc
    from src.funcs import glacier_catalog
    try:
        glacier_outlines = glacier_catalog.check_outlines(data.get("glacier_outlines"))
    except ValueError:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown glacier outlines.", {"field": "glacier_outlines"}) from None
    try:
        glacier_catalog.catalog_thickness(data.get("ice_thickness"))
        ice_thickness = str(data.get("ice_thickness") or glacier_catalog.DEFAULT_THICKNESS).strip().lower()
    except ValueError:
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown ice thickness product.", {"field": "ice_thickness"}) from None
    try:
        glacier_catalog.check_combination(glacier_outlines, ice_thickness)
    except ValueError:
        raise AppError(HTTPStatus.BAD_REQUEST,
                       "This ice thickness does not match RGI 7.0 outlines: with RGI 7.0 choose IceBoost v2.",
                       {"field": "ice_thickness", "code": "ice_thickness_outlines"}) from None
    if own_gmb:
        # The table's glacier ids must be ids of the chosen outlines (Basin_delineator/delineator/own_gmb.py).
        try:
            table_inventory = own_gmb_settings.inventory(own_gmb_content)
        except ValueError as exc:
            raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "own_gmb_content"}) from exc
        if table_inventory != glacier_outlines:
            labels = glacier_catalog.OUTLINE_LABELS
            raise AppError(HTTPStatus.BAD_REQUEST,
                           f"The glacier mass balance table lists {labels[table_inventory]} glacier ids, but the "
                           f"glacier outlines are {labels[glacier_outlines]}: give the {labels[glacier_outlines]} ids "
                           f"of the glaciers, or choose {labels[table_inventory]} outlines.",
                           {"field": "glacier_outlines", "code": "own_gmb_inventory"})
    debris_source = str(data.get("debris_source") or glacier_catalog.DEFAULT_DEBRIS).strip()
    if debris_source not in (glacier_catalog.DEFAULT_DEBRIS, UPLOAD_SOURCE):
        raise AppError(HTTPStatus.BAD_REQUEST, "Unknown debris cover source.", {"field": "debris_source"})
    if glacier_catalog.missing_files(glacier_outlines, glacier_catalog.catalog_thickness(ice_thickness),
                                     str(data_paths.tp_database_dir())):
        raise AppError(HTTPStatus.BAD_REQUEST, "The chosen glacier data is not available on this server.",
                       {"field": "glacier_outlines", "code": "glacier_source_unavailable"})
    return dict(precipitation_source=source, temperature_source=temperature_source, dem_source=dem_source,
                land_use_source=land_use_source, soil_source=soil_source,
                soil_gravel_correction=soil_gravel_correction, glacier_outlines=glacier_outlines,
                ice_thickness=ice_thickness, debris_source=debris_source)


def _validate_advanced(data: dict[str, Any], basics: dict[str, Any], sources: dict[str, Any]) -> dict[str, Any]:
    """Delineation and advanced options (website/services/advanced_settings.py)."""
    start_year, end_year = basics["simulation_start_year"], basics["simulation_end_year"]
    source, temperature_source = sources["precipitation_source"], sources["temperature_source"]
    from services.user_data_upload import UPLOAD_SOURCE
    try:
        delineation = delineation_settings.check_new_request(delineation_settings.normalize(data.get("delineation")))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "delineation"}) from exc
    try:
        small_basin = advanced_settings.normalize_small_basin(data.get("small_basin_delineation"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "small_basin_delineation"}) from exc
    try:
        parameter_overrides = advanced_settings.normalize_parameter_overrides(data.get("parameter_overrides"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "parameter_overrides"}) from exc
    try:
        elevation_correction = advanced_settings.normalize_elevation_correction(data.get("upload_elevation_correction"))
        advanced_settings.check_elevation_correction(
            elevation_correction, {"precipitation_source": source, "temperature_source": temperature_source},
            parameter_overrides, UPLOAD_SOURCE)
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "upload_elevation_correction"}) from exc
    try:
        prcp_resample_meth = advanced_settings.normalize_prcp_resampling(data.get("prcp_resample_meth"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "prcp_resample_meth"}) from exc
    try:
        tem_resample_meth = advanced_settings.normalize_tem_resampling(data.get("tem_resample_meth"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "tem_resample_meth"}) from exc
    try:
        t_lapse_rate_per_100m = advanced_settings.normalize_t_lapse_rate(data.get("t_lapse_rate_per_100m"))
        advanced_settings.check_forcing_downscaling(
            t_lapse_rate_per_100m, {"precipitation_source": source, "temperature_source": temperature_source},
            elevation_correction, UPLOAD_SOURCE)
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "t_lapse_rate_per_100m"}) from exc
    try:
        glacier_area_method = advanced_settings.normalize_glacier_area_method(data.get("glacier_area_method"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "glacier_area_method"}) from exc
    try:
        glacier_freeze_until_year = advanced_settings.normalize_glacier_freeze_year(data.get("glacier_freeze_until_year"))
        advanced_settings.check_glacier_freeze_year(glacier_freeze_until_year, start_year, end_year)
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "glacier_freeze_until_year"}) from exc
    try:
        scf_min_valid_fraction = advanced_settings.normalize_scf_min_valid_fraction(data.get("scf_min_valid_fraction"))
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, str(exc), {"field": "scf_min_valid_fraction"}) from exc
    return dict(delineation=delineation, small_basin_delineation=small_basin,
                parameter_overrides=parameter_overrides, upload_elevation_correction=elevation_correction,
                prcp_resample_meth=prcp_resample_meth, tem_resample_meth=tem_resample_meth,
                t_lapse_rate_per_100m=t_lapse_rate_per_100m, glacier_area_method=glacier_area_method,
                glacier_freeze_until_year=glacier_freeze_until_year, scf_min_valid_fraction=scf_min_valid_fraction)


def _validate_job_input(data: dict[str, Any]) -> JobInput:
    basics = _validate_basics(data)
    calibration = _validate_calibration(data, basics)
    sources = _validate_sources(data, basics, calibration)
    return JobInput(**basics, **calibration, **sources, **_validate_advanced(data, basics, sources))


def safe_upload_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip())
    cleaned = cleaned.strip("._-") or "runoff.csv"
    if not cleaned.lower().endswith(".csv"):
        cleaned += ".csv"
    return cleaned[:120]


LOCAL_NETWORK_GRID_MESSAGE = ("This boundary was traced on a local DEM and can only be built on the same grid. "
                              "Go back to edit and set Model Resolution to that grid (see the note in the review), or use another boundary method.")


RUNOFF_LAYOUT_MESSAGE = ("Runoff CSV must contain year, month (day optional) and value columns, "
                         "or only a date column (YYYY-MM-DD) and a value column.")
# A date cell of the date, value layout: YYYY-MM-DD, or YYYY-MM for monthly data (the ISO dates the build reads).
_RUNOFF_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?")


def _runoff_csv_separator(text: str) -> str:
    """Delimiter from the header line, as the build (runoff_parse._csv_separator): ',' unless only ';' or tabs."""
    header = text.split("\n", 1)[0]
    return next((separator for separator in (",", ";", "\t") if separator in header), ",")


def _runoff_row_date(cells: list[str]) -> tuple[int, int, int] | None:
    """(year, month, day) of a CSV row (day 1 for monthly rows), None when it is not a real date.

    Same rules as Basin_delineator/delineator/runoff_parse.py, without pandas."""
    if len(cells) == 1:
        match = _RUNOFF_ISO_DATE.fullmatch(cells[0])
        if not match:
            return None
        cells = [part for part in match.groups() if part is not None]
    try:
        numbers = [float(cell) for cell in cells]
        if any(number != int(number) for number in numbers):
            return None
        year, month, day = [int(number) for number in numbers] + [1] * (3 - len(numbers))
        datetime.date(year, month, day)
    except (ValueError, OverflowError):
        return None
    return year, month, day


def validate_runoff_csv_content(text: str) -> dict[str, Any]:
    return _parse_runoff_csv(text)[0]


def _parse_runoff_csv(text: str) -> tuple[dict[str, Any], list[tuple[int, int, float]]]:
    """(summary, (year, month, value) of each row with a value) of a runoff CSV; refuses what the build would."""
    if len(text.encode("utf-8")) > MAX_RUNOFF_CSV_BYTES:
        raise AppError(
            HTTPStatus.BAD_REQUEST,
            "Runoff CSV is too large.",
            {"max_mb": round(MAX_RUNOFF_CSV_BYTES / (1024 * 1024), 2)},
        )
    try:
        sample = text.lstrip("\ufeff")
        reader = csv.DictReader(io.StringIO(sample), delimiter=_runoff_csv_separator(sample))
        raw_fields = reader.fieldnames or []
        normalized = {field.strip().lower(): field for field in raw_fields if field is not None}
        if "value" not in normalized:
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Runoff CSV must contain a value column.",
                {"detected_columns": raw_fields},
            )
        has_supported_year_columns = all(key in normalized for key in ("year", "month", "value"))
        # The build reads one date column only when the table has no other column.
        has_date_column = "date" in normalized and len([field for field in raw_fields if field and field.strip()]) == 2
        if not has_supported_year_columns and not has_date_column:
            raise AppError(HTTPStatus.BAD_REQUEST, RUNOFF_LAYOUT_MESSAGE, {"detected_columns": raw_fields})
        years: list[int] = []
        values: list[tuple[int, int, float]] = []
        row_count = 0
        valid_value_rows = 0
        date_fields = ((normalized["year"], normalized["month"], normalized.get("day")) if has_supported_year_columns
                       else (normalized["date"],))
        value_field = normalized["value"]
        seen_dates: set[tuple[int, int, int]] = set()
        date_forms: set[int] = set()  # dashes of the date cells: YYYY-MM (1) or YYYY-MM-DD (2)
        for row in reader:
            row_count += 1
            if row_count > 500000:
                raise AppError(HTTPStatus.BAD_REQUEST, "Runoff CSV has too many rows.")
            line = row_count + 1  # the line in a spreadsheet: the header is line 1
            date_cells = [str(row.get(field) or "").strip() for field in date_fields if field]
            if not any(date_cells) and not str(row.get(value_field) or "").strip():
                continue  # a blank line
            if not has_supported_year_columns and not _RUNOFF_ISO_DATE.fullmatch(date_cells[0]):
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    f"Runoff CSV has a date that is not YYYY-MM-DD on line {line}: {date_cells[0]}. "
                    "Write dates as YYYY-MM-DD (YYYY-MM for monthly data), or use year, month, day columns.",
                    {"row": line},
                )
            date = _runoff_row_date(date_cells)
            if date is None:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    f"Runoff CSV has a date that does not exist on line {line}: {', '.join(date_cells)}.",
                    {"row": line},
                )
            if date in seen_dates:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    f"Runoff CSV has the same date twice, again on line {line}: {', '.join(date_cells)}.",
                    {"row": line},
                )
            seen_dates.add(date)
            if not has_supported_year_columns:
                date_forms.add(date_cells[0].count("-"))
                if len(date_forms) > 1:
                    raise AppError(
                        HTTPStatus.BAD_REQUEST,
                        f"Runoff CSV has a date in another form than the first rows on line {line}: {date_cells[0]}. "
                        "Use YYYY-MM-DD throughout, or YYYY-MM for monthly data.",
                        {"row": line},
                    )
            value = str(row.get(value_field) or "").strip()
            if not value:
                continue
            try:
                number = float(value)
            except ValueError:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    f"Runoff CSV has a value that is not a number on line {line}: {value[:40]}. Leave missing values blank.",
                    {"row": line},
                ) from None
            if number < 0:
                raise AppError(
                    HTTPStatus.BAD_REQUEST,
                    f"Runoff CSV has a negative discharge on line {line}: {value[:40]}. Values must be >= 0 m3/s; leave missing values blank.",
                    {"row": line},
                )
            valid_value_rows += 1
            years.append(date[0])
            values.append((date[0], date[1], number))
        if row_count == 0:
            raise AppError(HTTPStatus.BAD_REQUEST, "Runoff CSV has no data rows.")
        if valid_value_rows == 0:
            raise AppError(HTTPStatus.BAD_REQUEST, "Runoff CSV has no usable numeric runoff values.")
    except AppError:
        raise
    except Exception as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Runoff CSV could not be parsed.", {"error": str(exc)}) from exc
    year_min = min(years) if years else None
    year_max = max(years) if years else None
    return {
        "columns": raw_fields,
        "row_count": row_count,
        "valid_value_rows": valid_value_rows,
        "year_min": year_min,
        "year_max": year_max,
    }, values


def refuse_unweightable_runoff(values: list[tuple[int, int, float]], periods: dict[str, tuple[int, int]],
                               winter_months: list[int]) -> None:
    """Same rule as the build, which weights each runoff group by the variance of its values inside its window
    (mother_template calibration._calculate_base_observation_weight): no value, or two or more values that are
    all equal, cannot be weighted and fail the build. One value is allowed (fixed weight)."""
    groups = (("runoff_calibration_years", None), ("winter_runoff_calibration_years", set(winter_months)))
    for field, months in groups:
        if field not in periods:
            continue
        start, end = periods[field]
        inside = [value for year, month, value in values
                  if start <= year <= end and (months is None or month in months)]
        where = (f"winter runoff (WR) months {winter_months_text(winter_months)} of {start}-{end}" if months
                 else f"total runoff (TR) years {start}-{end}")
        group = "WR" if months else "TR"
        if not inside:
            raise AppError(HTTPStatus.BAD_REQUEST,
                           f"Runoff CSV has no value in the {where}. Choose other years or months, or switch {group} off.",
                           {"field": field})
        if len(inside) > 1 and len(set(inside)) == 1:
            raise AppError(HTTPStatus.BAD_REQUEST,
                           f"Runoff CSV has one constant value ({inside[0]:g} m3/s) in the {where}: the calibration "
                           f"cannot weight a series without variation. Upload the observed values, or switch {group} off.",
                           {"field": field})


def save_runoff_upload(job: JobInput, job_dir: str) -> dict[str, Any] | None:
    # No runoff file when only snow / glacier groups are calibrated.
    if not job.enable_auto_calibration or not job.runoff_file_content.strip():
        return None
    validation = validate_runoff_csv_content(job.runoff_file_content)
    upload_dir = Path(job_dir) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    filename = safe_upload_name(job.runoff_file_name)
    path = upload_dir / filename
    path.write_text(job.runoff_file_content.lstrip("\ufeff"), encoding="utf-8")
    return {
        "runoff_file_name": job.runoff_file_name,
        "stored_file_name": filename,
        "runoff_file_path": str(path),
        "runoff_file_size": path.stat().st_size,
        "validation": validation,
    }


def save_pending_runoff_upload(job_id: str, job: JobInput) -> dict[str, Any] | None:
    if not job.enable_auto_calibration or not job.runoff_file_content.strip():
        return None
    validation = validate_runoff_csv_content(job.runoff_file_content)
    upload_dir = PENDING_UPLOAD_DIR / job_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    filename = safe_upload_name(job.runoff_file_name)
    path = upload_dir / filename
    path.write_text(job.runoff_file_content.lstrip("\ufeff"), encoding="utf-8")
    return {
        "runoff_file_name": job.runoff_file_name,
        "stored_file_name": filename,
        "pending_file_path": str(path),
        "runoff_file_size": path.stat().st_size,
        "validation": validation,
    }


def move_pending_runoff_upload(job: JobInput, job_dir: str, pending_upload: dict[str, Any] | None) -> dict[str, Any] | None:
    if not job.enable_auto_calibration or (not pending_upload and not job.runoff_file_content.strip()):
        return None
    if not pending_upload:
        return save_runoff_upload(job, job_dir)
    pending_path = Path(str(pending_upload.get("pending_file_path", ""))).resolve()
    if PENDING_UPLOAD_DIR.resolve() not in pending_path.parents or not pending_path.is_file():
        raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, "Pending runoff upload was not found.")
    upload_dir = Path(job_dir) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    filename = safe_upload_name(str(pending_upload.get("stored_file_name") or job.runoff_file_name))
    target = upload_dir / filename
    shutil.move(str(pending_path), target)
    parent = pending_path.parent
    if parent.exists() and parent != PENDING_UPLOAD_DIR:
        try:
            parent.rmdir()
        except OSError:
            pass
    return {
        "runoff_file_name": pending_upload.get("runoff_file_name") or job.runoff_file_name,
        "stored_file_name": filename,
        "runoff_file_path": str(target),
        "runoff_file_size": target.stat().st_size,
        "validation": pending_upload.get("validation") or validate_runoff_csv_content(target.read_text(encoding="utf-8")),
    }


def public_url_for(handler: SimpleHTTPRequestHandler, share_token: str) -> str:
    return f"{base_url_for(handler)}/public/previews/{share_token}/basin_boundary_preview.png"


def prepare_calibration_for_job(job: JobInput) -> str:
    if job.enable_auto_calibration:
        return "yes"
    return "no"


def calibration_flag_for_job(job: JobInput) -> str:
    if not job.enable_auto_calibration:
        return "0"
    # HYDRO2GO_HPC_RUN_MODE=sphy_smoke replaces the HPC calibration by one SPHY run;
    # packages calibrated on the user's own computer keep their PEST files.
    if job.calibration_run_target == "hpc" and hpc_service.smoke_run():
        return "0"
    return "1"


def calibration_run_target_from_metadata(metadata: dict[str, Any], enable_auto_calibration: bool = False) -> str:
    if not enable_auto_calibration:
        return "none"
    raw = (
        metadata.get("calibration_run_target")
        or (metadata.get("job_input") or {}).get("calibration_run_target")
        or "hpc"
    )
    target = str(raw).strip().lower()
    if target in {"local", "hpc"}:
        return target
    return "hpc"


def calibration_run_target_for_job(job: dict[str, Any]) -> str:
    return calibration_run_target_from_metadata(
        job.get("metadata") or {},
        bool(job.get("enable_auto_calibration")),
    )


def is_local_auto_calibration(job: dict[str, Any]) -> bool:
    return bool(job.get("enable_auto_calibration")) and calibration_run_target_for_job(job) == "local"


def is_hpc_auto_calibration(job: dict[str, Any]) -> bool:
    return bool(job.get("enable_auto_calibration")) and calibration_run_target_for_job(job) == "hpc"


def geojson_to_shp_zip(geojson_path: Path, job_name: str) -> bytes:
    """Zipped shapefile of the boundary; a missing or invalid boundary is a 404."""
    try:
        return shapefile_service.geojson_to_shp_zip(geojson_path, job_name)
    except shapefile_service.ShapefileError as exc:
        raise AppError(HTTPStatus.NOT_FOUND, exc.message, exc.details) from exc


def result_package_required_entries(job: dict[str, Any]) -> set[str]:
    package_root = str(job["job_name"])
    model_root = f"{package_root}/{package_service.MODEL_FOLDER}"
    required = {
        f"{package_root}/README.txt",
        f"{package_root}/Run-Windows.bat",
        f"{package_root}/Run-macOS.command",
        f"{package_root}/run-linux.sh",
        f"{model_root}/hydro2go.py",
        f"{model_root}/runtime.env",
        f"{model_root}/environment.yml",
    }
    if package_service.is_local_autocalibration_package(job):
        required.update({
            f"{model_root}/Runmodel/Run_calibration/clean-linux.sh",
            f"{model_root}/Runmodel/Run_calibration/clean-macos.sh",
            f"{model_root}/Runmodel/Run_calibration/clean-windows.cmd",
        })
    required.update(package_service.basinboundary_entry_names(job))
    required.update(package_service.notebook_entry_names(package_root))
    return required


def result_package_has_required_entries(result_path: Path, job: dict[str, Any]) -> bool:
    """True when the package has every required entry, the current runtime.env and the current course notebooks."""
    try:
        with zipfile.ZipFile(result_path) as zf:
            names = set(zf.namelist())
            if not result_package_required_entries(job).issubset(names):
                return False
            runtime_env = zf.read(f"{job['job_name']}/{package_service.MODEL_FOLDER}/runtime.env").decode("utf-8", "replace")
            notebooks_current = all(zf.read(f"{job['job_name']}/{package_service.NOTEBOOK_FOLDER}/{path.name}")
                                    == path.read_bytes() for path in package_service.course_notebook_files())
    except (zipfile.BadZipFile, KeyError, OSError):
        return False
    current = package_service.runtime_env_text()
    return notebooks_current and runtime_env.replace("\r\n", "\n") == current


def ensure_result_package_current(job: dict[str, Any], result_path: Path) -> Path:
    # One rebuild per job at a time; build_result_package writes a temporary
    # file and os.replace()s it, so a download already streaming the previous
    # package keeps reading a complete file.
    with job_lock(str(job["id"])):
        if result_package_has_required_entries(result_path, job):
            return result_path
        metadata = job.get("metadata") or {}
        job_dir_value = (metadata.get("paths") or {}).get("job_dir")
        if not job_dir_value:
            return result_path
        job_dir = Path(str(job_dir_value))
        if not job_dir.is_dir():
            return result_path
        package_service.build_job_package(job, result_path, job_dir)
    return result_path


def base_url_for(handler: SimpleHTTPRequestHandler) -> str:
    """Site address for links: HYDRO2GO_PUBLIC_BASE_URL, else the request host (local runs)."""
    configured = public_base_url()
    if configured:
        return configured
    host = handler.headers.get("host") or "127.0.0.1:8765"
    scheme = "https" if handler.headers.get("x-forwarded-proto", "").lower() == "https" else "http"
    return f"{scheme}://{host}"


def enforce_user_job_name_available(job_name: str, current_user: dict[str, Any] | None) -> None:
    if current_user is None:
        return
    with db() as conn:
        row = conn.execute(
            """
            SELECT id
            FROM jobs
            WHERE user_email = ?
              AND lower(job_name) = lower(?)
            LIMIT 1
            """,
            (current_user["email"], job_name),
        ).fetchone()
    if row is not None:
        raise AppError(
            HTTPStatus.CONFLICT,
            "Job name already exists. Delete the old job record or choose another name.",
            {"existing_job_id": row["id"], "can_delete_existing": True},
        )


def active_job_count_for_user(email: str) -> int:
    with db() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM jobs
            WHERE user_email = ?
              AND user_status IN ('boundary_confirmation_required', 'waiting_admin_approval', 'processing')
            """,
            (email,),
        ).fetchone()
    return int(row["count"])


def boundary_queue_position(job_id: str) -> int:
    job = get_job(job_id)
    with db() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM jobs
            WHERE user_status = 'processing'
              AND status IN ('boundary_queued', 'boundary_generating')
              AND (created_at < ? OR (created_at = ? AND id <= ?))
            """,
            (job["created_at"], job["created_at"], job_id),
        ).fetchone()
    if job["status"] in {"boundary_queued", "boundary_generating"}:
        return max(1, int(row["count"]))
    return max(1, int(row["count"]) + 1)


def enforce_active_job_limit(current_user: dict[str, Any] | None) -> None:
    if current_user is None or is_admin_user(current_user):
        return
    if active_job_count_for_user(str(current_user["email"])) >= MAX_ACTIVE_JOBS_PER_USER:
        raise AppError(
            HTTPStatus.CONFLICT,
            active_job_limit_message(),
            {"active_job_limit": MAX_ACTIVE_JOBS_PER_USER, "admin_email": ADMIN_EMAIL},
        )


def job_input_metadata(job: JobInput) -> dict[str, Any]:
    from hydroforcing.catalog import resolve
    from hydroforcing.dem import resolve as resolve_dem
    product = resolve(job.precipitation_source)
    from hydroforcing.temperature_catalog import resolve as resolve_temperature
    temperature = resolve_temperature(job.temperature_source)
    from src.funcs.landuse_catalog import resolve as resolve_land_use
    land_use = resolve_land_use(job.land_use_source)
    from src.funcs.soil_catalog import resolve as resolve_soil
    soil = resolve_soil(job.soil_source)
    from src.funcs import glacier_catalog
    from services.user_data_upload import UPLOAD_SOURCE
    upload_label = "User upload"
    dem_product = resolve_dem(job.dem_source)
    return {
        "precipitation_source_label": (upload_label if job.precipitation_source == UPLOAD_SOURCE
                                       else product.label if product else "ERA5-Land"),
        "precipitation_source": job.precipitation_source,
        "temperature_source": job.temperature_source,
        "temperature_source_label": (upload_label if job.temperature_source == UPLOAD_SOURCE
                                     else temperature.label if temperature else "ERA5-Land"),
        "temperature_uncertainty": temperature.uncertainty if temperature else "",
        "dem_source": job.dem_source,
        "dem_source_label": dem_product.label if dem_product else upload_label,
        "land_use_source": job.land_use_source,
        "land_use_source_label": land_use.label if land_use else job.land_use_source,
        "soil_source": job.soil_source,
        "soil_source_label": soil.label if soil else job.soil_source,
        "soil_gravel_correction": bool(job.soil_gravel_correction),
        "glacier_outlines": job.glacier_outlines,
        "glacier_outlines_label": glacier_catalog.OUTLINE_LABELS[glacier_catalog.check_outlines(job.glacier_outlines)],
        "ice_thickness": job.ice_thickness,
        "ice_thickness_label": (upload_label if job.ice_thickness == UPLOAD_SOURCE else
                                glacier_catalog.THICKNESS_LABELS[glacier_catalog.check_thickness(job.ice_thickness)]),
        "debris_source": job.debris_source,
        "debris_source_label": upload_label if job.debris_source == UPLOAD_SOURCE else glacier_catalog.DEBRIS_LABEL,
        "delineation": delineation_settings.normalize(job.delineation),
        "small_basin_delineation": advanced_settings.normalize_small_basin(job.small_basin_delineation),
        "parameter_overrides": advanced_settings.normalize_parameter_overrides(job.parameter_overrides),
        "upload_elevation_correction": advanced_settings.normalize_elevation_correction(job.upload_elevation_correction),
        "prcp_resample_meth": advanced_settings.normalize_prcp_resampling(job.prcp_resample_meth),
        "tem_resample_meth": advanced_settings.normalize_tem_resampling(job.tem_resample_meth),
        "t_lapse_rate_per_100m": advanced_settings.normalize_t_lapse_rate(job.t_lapse_rate_per_100m),
        "glacier_area_method": advanced_settings.normalize_glacier_area_method(job.glacier_area_method),
        "glacier_freeze_until_year": advanced_settings.normalize_glacier_freeze_year(job.glacier_freeze_until_year),
        "scf_min_valid_fraction": advanced_settings.normalize_scf_min_valid_fraction(job.scf_min_valid_fraction),
        "own_gmb_file_name": job.own_gmb_file_name,
        "own_gmb_content": job.own_gmb_content,
        "gmb_source": job.gmb_source,
        "calibration_run_target": job.calibration_run_target,
        "runoff_file_name": job.runoff_file_name,
        "runoff_calibration_years": job.runoff_calibration_years,
        "winter_runoff_calibration_years": job.winter_runoff_calibration_years,
        "snow_calibration_years": job.snow_calibration_years,
        "glacier_gmb_calibration_years": job.glacier_gmb_calibration_years,
        "spinup_years": job.spinup_years,
        "winter_months": job.winter_months,
        **{name: getattr(job, name) for name in CALIBRATION_COMPONENTS},
    }


def job_input_from_row(job: dict[str, Any]) -> JobInput:
    metadata = job.get("metadata") or {}
    inputs = metadata.get("job_input") or {}
    return JobInput(
        precipitation_source=str(inputs.get("precipitation_source") or "local"),
        temperature_source=str(inputs.get("temperature_source") or "local"),
        land_use_source=str(inputs.get("land_use_source") or "globcover2009"),
        soil_source=str(inputs.get("soil_source") or "hihydrosoil"),
        soil_gravel_correction=parse_switch(inputs.get("soil_gravel_correction"), True),
        glacier_outlines=str(inputs.get("glacier_outlines") or "rgi6"),
        ice_thickness=str(inputs.get("ice_thickness") or "farinotti"),
        debris_source=str(inputs.get("debris_source") or "scherler2018"),
        dem_source=str(inputs.get("dem_source") or "srtm90"),
        job_name=str(job["job_name"]),
        delineation=delineation_settings.from_job(job),
        small_basin_delineation=str(inputs.get("small_basin_delineation") or "merit"),
        parameter_overrides=inputs.get("parameter_overrides") or {},
        upload_elevation_correction=str(inputs.get("upload_elevation_correction") or "on"),
        prcp_resample_meth=str(inputs.get("prcp_resample_meth") or "nearest"),
        tem_resample_meth=str(inputs.get("tem_resample_meth") or "bilinear"),
        t_lapse_rate_per_100m=str(inputs.get("t_lapse_rate_per_100m") or ""),
        glacier_area_method=str(inputs.get("glacier_area_method") or "delta_h"),
        glacier_freeze_until_year=str(inputs.get("glacier_freeze_until_year") or ""),
        scf_min_valid_fraction=str(inputs.get("scf_min_valid_fraction") or ""),
        own_gmb_file_name=str(inputs.get("own_gmb_file_name") or ""),
        own_gmb_content=str(inputs.get("own_gmb_content") or ""),
        gmb_source=str(inputs.get("gmb_source") or "hugonnet"),
        model_resolution_100m=float(job["model_resolution_100m"]),
        outlet_longitude=float(job["outlet_longitude"]),
        outlet_latitude=float(job["outlet_latitude"]),
        simulation_start_year=int(job["simulation_start_year"]),
        simulation_end_year=int(job["simulation_end_year"]),
        job_purpose=str(job.get("job_purpose") or "Hydro2Go basin preprocessing task"),
        enable_auto_calibration=bool(job["enable_auto_calibration"]),
        calibration_run_target=calibration_run_target_from_metadata(metadata, bool(job["enable_auto_calibration"])),
        runoff_file_name=str(inputs.get("runoff_file_name") or metadata.get("runoff_file_name") or ""),
        runoff_calibration_years=str(inputs.get("runoff_calibration_years") or metadata.get("runoff_calibration_years") or ""),
        winter_runoff_calibration_years=str(inputs.get("winter_runoff_calibration_years") or metadata.get("winter_runoff_calibration_years") or inputs.get("runoff_calibration_years") or metadata.get("runoff_calibration_years") or ""),
        snow_calibration_years=str(inputs.get("snow_calibration_years") or metadata.get("snow_calibration_years") or ""),
        glacier_gmb_calibration_years=str(inputs.get("glacier_gmb_calibration_years") or metadata.get("glacier_gmb_calibration_years") or ""),
        spinup_years=int(inputs.get("spinup_years") or metadata.get("spinup_years") or 0),
        winter_months=job_winter_months_text(job),
        **{name: parse_switch(inputs.get(name, metadata.get(name)), True) for name in CALIBRATION_COMPONENTS},
    )


def job_winter_months_text(job: dict[str, Any]) -> str:
    """Stored winter months of a job; jobs created before the field existed use the default."""
    metadata = job.get("metadata") or {}
    raw = (metadata.get("job_input") or {}).get("winter_months") or metadata.get("winter_months")
    try:
        return winter_months_text(parse_winter_months(raw))
    except AppError:
        return winter_months_text(DEFAULT_WINTER_MONTHS)


def mark_boundary_failed(job_id: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    def record(metadata: dict[str, Any]) -> None:
        metadata["boundary_error"] = {"message": message, "failed_at": now_ts(), "details": details or {}}

    # A cancel/reject that landed while the boundary was generated is kept.
    if update_job_record(job_id, record, where="AND user_status != 'rejected'",
                         status="boundary_failed", user_status="rejected"):
        notify_job_finished(job_id)
    return get_job(job_id)


def reject_resource_limited_job(job_id: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    def record(metadata: dict[str, Any]) -> None:
        metadata["resource_limit"] = {"message": message, "checked_at": now_ts(), **details}

    columns: dict[str, Any] = {"status": "resource_limited", "user_status": "rejected"}
    basin_area_km2 = details.get("basin_area_km2")
    estimated_grid_cells = details.get("estimated_grid_cells")
    if isinstance(basin_area_km2, (int, float)) and isinstance(estimated_grid_cells, (int, float)):
        columns.update(basin_area_km2=float(basin_area_km2), estimated_grid_cells=float(estimated_grid_cells))
    if update_job_record(job_id, record, where="AND user_status != 'rejected'", **columns):
        notify_job_finished(job_id)
    return get_job(job_id)


def add_admin_review_warning(job_id: str, warning: dict[str, Any]) -> dict[str, Any]:
    def record(metadata: dict[str, Any]) -> None:
        warnings = metadata.get("admin_review_warnings") or []
        warnings.append({"created_at": now_ts(), **warning})
        metadata["admin_review_warnings"] = warnings

    update_job_record(job_id, record)
    return get_job(job_id)


def complete_boundary_generation(job_id: str, boundary: boundary_service.BoundaryResult, runoff_upload: dict[str, Any] | None) -> dict[str, Any]:
    from services import user_boundary_service
    model_outlet = user_boundary_service.reviewed_outlet(Path(boundary.boundary_dir), job_storage_name(get_job(job_id)))

    def record(metadata: dict[str, Any]) -> None:
        metadata["paths"] = {
            "job_dir": boundary.job_dir,
            "boundary_dir": boundary.boundary_dir,
            "public_preview_path": boundary.public_preview_path,
            "local_preview_path": boundary.local_preview_path,
            "boundary_log_path": boundary.log_path,
        }
        metadata["boundary_mode"] = boundary.mode
        metadata["boundary"] = metadata.get("boundary", {})
        metadata["boundary"].update({
            "completed_at": now_ts(),
            "mode": boundary.mode,
            "basin_area_km2": boundary.basin_area_km2,
            "estimated_grid_cells": boundary.estimated_grid_cells,
            "model_outlet": model_outlet,
            # boundary cache use and generation time [s]
            "cache": getattr(boundary, "cache", ""),
            "generation_seconds": getattr(boundary, "elapsed_seconds", None),
        })
        metadata["runoff_upload"] = runoff_upload
        metadata.pop("pending_runoff_upload", None)

    # Guarded: a job cancelled while its boundary was generated stays cancelled.
    update_job_record(
        job_id,
        record,
        where="AND user_status = 'processing'",
        status="waiting_boundary_confirmation",
        user_status="boundary_confirmation_required",
        basin_area_km2=boundary.basin_area_km2,
        estimated_grid_cells=boundary.estimated_grid_cells,
        public_preview_path=boundary.public_preview_path,
        public_preview_expires_at=now_ts() + PREVIEW_TTL_SECONDS,
    )
    return get_job(job_id)


def create_job(handler: SimpleHTTPRequestHandler, data: dict[str, Any]) -> dict[str, Any]:
    current_user = getattr(handler, "current_user", None)
    if not isinstance(current_user, dict):
        current_user = None
    job = validate_job_input(data)
    enforce_active_job_limit(current_user)
    enforce_user_job_name_available(job.job_name, current_user)
    job_id = secrets.token_urlsafe(10)
    share_token = secrets.token_urlsafe(18)
    preview_url = public_url_for(handler, share_token)
    pending_runoff_upload = save_pending_runoff_upload(job_id, job)
    status = "boundary_queued"
    user_status = "processing"
    ts = now_ts()
    with db() as conn:
        storage_name = make_unique_storage_name(conn, job.job_name, job_id)
    metadata = {
        "storage_name": storage_name,
        "display_job_name": job.job_name,
        "paths": {},
        "boundary": {
            "queued_at": ts,
            "mode": boundary_service.boundary_mode(),
        },
        "boundary_mode": boundary_service.boundary_mode(),
        "job_input": job_input_metadata(job),
        "calibration_run_target": job.calibration_run_target,
        "runoff_file_name": job.runoff_file_name,
        "pending_runoff_upload": pending_runoff_upload,
        "runoff_upload": None,
        "runoff_calibration_years": job.runoff_calibration_years,
        "winter_runoff_calibration_years": job.winter_runoff_calibration_years,
        "snow_calibration_years": job.snow_calibration_years,
        "glacier_gmb_calibration_years": job.glacier_gmb_calibration_years,
        "spinup_years": job.spinup_years,
        "winter_months": job.winter_months,
        "preprocess_policy": {
            "prepare_glacier": "yes",
            "prepare_forcing": "yes",
            "prepare_calibration_files": prepare_calibration_for_job(job),
            "calibration_flag": calibration_flag_for_job(job),
        },
        "submitted_by": {
            "email": current_user["email"],
            "display_name": current_user["display_name"],
        } if current_user else None,
    }
    with db() as conn:
        try:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, job_name, storage_name, status, user_status, model_resolution_100m,
                    model_res, outlet_longitude, outlet_latitude,
                    simulation_start_year, simulation_end_year, job_purpose,
                    enable_auto_calibration, basin_area_km2, estimated_grid_cells,
                    share_token, public_preview_url, public_preview_path,
                    public_preview_expires_at, user_email, created_at, updated_at, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    job.job_name,
                    storage_name,
                    status,
                    user_status,
                    job.model_resolution_100m,
                    int(round(job.model_resolution_100m * 100)),
                    job.outlet_longitude,
                    job.outlet_latitude,
                    job.simulation_start_year,
                    job.simulation_end_year,
                    job.job_purpose,
                    1 if job.enable_auto_calibration else 0,
                    0.0,
                    0.0,
                    share_token,
                    preview_url,
                    "",
                    ts + PREVIEW_TTL_SECONDS,
                    current_user["email"] if current_user else None,
                    ts,
                    ts,
                    json.dumps(metadata, ensure_ascii=False),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise AppError(HTTPStatus.CONFLICT, "Could not reserve a unique internal job folder. Please retry.") from exc
    enqueue_boundary_generation(job_id)
    return get_job(job_id)


def list_jobs(user_email: str | None = None) -> list[dict[str, Any]]:
    with db() as conn:
        if user_email is None:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at ASC",
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE user_email = ? ORDER BY created_at DESC",
                (user_email,),
            ).fetchall()
    return enrich_job_queue_positions([row_to_dict(row) for row in rows])


def enrich_job_queue_positions(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with db() as conn:
        execution_rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'execution_queued' AND user_status = 'processing'
            ORDER BY updated_at ASC, created_at ASC, id ASC
            """
        ).fetchall()
        boundary_rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE status IN ('boundary_generating', 'boundary_queued')
              AND user_status = 'processing'
            ORDER BY
                CASE WHEN status = 'boundary_generating' THEN 0 ELSE 1 END,
                created_at ASC,
                id ASC
            """
        ).fetchall()
        # Jobs that currently hold a server worker slot, and all queued jobs in
        # the order the shared slot will serve them (both queues compete for it).
        running_rows = conn.execute(
            """
            SELECT id, status FROM jobs
            WHERE status IN ('boundary_generating', 'processing') AND user_status = 'processing'
            """
        ).fetchall()
        waiting_rows = conn.execute(
            """
            SELECT id, status FROM jobs
            WHERE status IN ('boundary_queued', 'execution_queued') AND user_status = 'processing'
            ORDER BY updated_at ASC, created_at ASC, id ASC
            """
        ).fetchall()
    execution_positions = {str(row["id"]): index for index, row in enumerate(execution_rows, 1)}
    boundary_positions = {str(row["id"]): index for index, row in enumerate(boundary_rows, 1)}
    waiting_order = {str(row["id"]): index for index, row in enumerate(waiting_rows)}
    active_limit = worker_limits()["max_active_workers"]

    def estimate(status: str) -> int:
        return BOUNDARY_ESTIMATE_SECONDS if status.startswith("boundary") else EXECUTION_ESTIMATE_SECONDS

    running_seconds = sum(estimate(str(row["status"])) for row in running_rows)
    for job in jobs:
        queue_info = {
            "execution_position": execution_positions.get(str(job["id"])),
            "boundary_position": boundary_positions.get(str(job["id"])),
        }
        index = waiting_order.get(str(job["id"]))
        if index is not None:
            ahead_rows = waiting_rows[:index]
            slots_free = max(0, active_limit - len(running_rows))
            ahead_seconds = running_seconds + sum(estimate(str(row["status"])) for row in ahead_rows)
            queue_info.update(
                running_jobs=len(running_rows),
                waiting_ahead=len(ahead_rows),
                jobs_ahead=len(running_rows) + len(ahead_rows),
                # The job only starts once every slot ahead of it has been served.
                waiting_for_resources=len(ahead_rows) >= slots_free,
                active_worker_limit=active_limit,
                estimated_wait_seconds=int(ahead_seconds / active_limit) if len(ahead_rows) >= slots_free else 0,
            )
        job["queue"] = queue_info
    return jobs


def list_jobs_for_request(handler: SimpleHTTPRequestHandler) -> list[dict[str, Any]]:
    user = user_from_token(bearer_token(handler))
    if user is None:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Login is required.")
    # "My Jobs" shows a user's own jobs, an administrator included; every job is
    # listed by /api/admin/jobs (the administrator token still lists everything).
    return list_jobs(user["email"])


def request_owns_job(handler: SimpleHTTPRequestHandler, job: dict[str, Any]) -> bool:
    """True when the signed-in user (not an admin token) is the owner of ``job``."""
    user = user_from_token(bearer_token(handler))
    return bool(user and job.get("user_email") and job.get("user_email") == user["email"])


def get_job(job_id: str) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise AppError(HTTPStatus.NOT_FOUND, "Job not found")
    return enrich_job_queue_positions([row_to_dict(row)])[0]


# Metadata keys returned to the job owner. Everything else (server paths,
# ssh targets and commands, upload locations, process ids, recovery history,
# submitter details) stays on the server; administrators see the full record.
PUBLIC_METADATA_KEYS = (
    "display_job_name", "boundary_mode", "job_input", "calibration_run_target", "runoff_file_name",
    "runoff_calibration_years", "winter_runoff_calibration_years", "snow_calibration_years",
    "glacier_gmb_calibration_years", "spinup_years", "winter_months",
    "calibrate_tr", "calibrate_wr", "calibrate_scf", "calibrate_gmb",
    "smart_tune_policy", "reject_reason",
)
# Nested error/progress records: only these fields are shown.
PUBLIC_NESTED_FIELDS = {
    "boundary": ("queued_at", "started_at", "completed_at", "confirmed_at", "mode", "basin_area_km2",
                 "estimated_grid_cells", "queue_position", "estimated_wait_seconds", "input_method", "source", "model_outlet"),
    "execution": ("queued_at", "started_at", "mode"),
    "preprocess": ("queued_at", "mode", "completed_at", "returncode", "glacier_area_notice", "glacier_fill_notice"),
    "boundary_error": ("message", "failed_at"),
    "preprocess_error": ("message", "failed_at"),
    "hpc_error": ("message", "failed_at", "transient"),
    "worker_error": ("message", "failed_at"),
    "artifact_cleanup": ("local_completed_at", "completed_at", "reason", "retention_seconds"),
    "runoff_upload": ("runoff_file_name", "stored_file_name", "runoff_file_size", "validation"),
    # Only who/when/why: the stop bookkeeping (remote project folder, stopped
    # process flags) is for administrators.
    "cancel": ("reason", "cancelled_at", "by"),
    "resource_limit": ("message", "checked_at", "basin_area_km2", "estimated_grid_cells", "hard_grid_limit",
                       "model_resolution_m", "suggested_model_resolution_m",
                       "min_grid_cells", "boundary_timeout_seconds", "elapsed_seconds", "admin_email"),
}
PUBLIC_HPC_MONITOR_FIELDS = ("state", "terminal", "successful", "manager_state", "agent_state", "elapsed",
                             "report_ready", "last_checked_at", "error", "consecutive_errors")


# Absolute paths in free text. A folder name may contain single spaces when
# another separator follows it ("/Users/ana maria/My Folder/x.py" is one
# path); the last component has none. Masking too much is the safe side.
_PATH_SEGMENT = r"[\w.\-~]+"
_PATH_FOLDER = r"[\\/]" + _PATH_SEGMENT + r"(?: " + _PATH_SEGMENT + r")*(?=[\\/])"
_PATH_LAST = r"[\\/]" + _PATH_SEGMENT + r"[\\/]?"
_PUBLIC_PATH_RE = re.compile(
    "|".join((
        # a quoted absolute path or file URL, whatever it contains
        r"""(?P<quote>["'])(?:file:/|[A-Za-z]:[\\/]|\\\\|~?/)[^"'\n]*(?P=quote)""",
        # file:///srv/app/x
        r"""(?<![\w])file:/+[^\s'"<>]*""",
        # UNC: \\server\share\folder
        r"(?<![\w\\<])\\\\" + _PATH_SEGMENT + r"(?:" + _PATH_FOLDER + r")*" + _PATH_LAST,
        # Windows drive: C:\Program Files\x, D:/data
        r"(?<![\w<])[A-Za-z]:(?:" + _PATH_FOLDER + r")*" + _PATH_LAST,
        # POSIX: /srv/jobs/x (two components or more)
        r"(?<![\w/\\<])(?:" + _PATH_FOLDER + r")+" + _PATH_LAST,
    )))


def _mask_path(match: re.Match[str]) -> str:
    quote = match.group("quote")
    return f"{quote}<path>{quote}" if quote else "<path>"


_PUBLIC_SSH_TARGET_RE = re.compile(r"[\w.\-]+@[\w.\-]+(?::[^\s'\"]*)?")


def public_text(value: Any) -> Any:
    """Free text (error messages, reasons) as shown to a job owner: absolute
    paths become <path> and user@host targets become <host>; the contact
    address of the administrator stays readable."""
    if not isinstance(value, str):
        return value
    text = _PUBLIC_PATH_RE.sub(_mask_path, value)

    def host(match: re.Match[str]) -> str:
        token = match.group(0)
        return token if ADMIN_EMAIL and token.rstrip(".").lower() == ADMIN_EMAIL.lower() else "<host>"

    return _PUBLIC_SSH_TARGET_RE.sub(host, text)


def _public_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _public_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_public_value(item) for item in value]
    return public_text(value)


def public_job_view(job: dict[str, Any]) -> dict[str, Any]:
    """The job as shown to its owner: status, queue, basin size, calibration
    settings and one-line errors, without server paths or HPC details."""
    metadata = job.get("metadata") or {}
    public: dict[str, Any] = {}
    for key in PUBLIC_METADATA_KEYS:
        if key in metadata:
            public[key] = metadata[key]
    for key, fields in PUBLIC_NESTED_FIELDS.items():
        value = metadata.get(key)
        if isinstance(value, dict):
            public[key] = {field: value[field] for field in fields if field in value}
    warnings = metadata.get("admin_review_warnings")
    if isinstance(warnings, list):
        public["admin_review_warnings"] = [
            {field: item[field] for field in ("type", "message", "created_at") if field in item}
            for item in warnings if isinstance(item, dict)
        ]
    hpc = metadata.get("hpc")
    if isinstance(hpc, dict):
        monitor = hpc.get("monitor") if isinstance(hpc.get("monitor"), dict) else {}
        public["hpc"] = {
            "submitted_at": hpc.get("submitted_at"),
            "completed_at": hpc.get("completed_at"),
            "monitor": {field: monitor[field] for field in PUBLIC_HPC_MONITOR_FIELDS if field in monitor},
        }
    from services import user_data_upload
    public.update(user_data_upload.public_view(metadata))
    view = {key: value for key, value in job.items() if key not in {"metadata", "result_zip_path", "public_preview_path"}}
    # Error messages and reasons are free text written by scripts and tools:
    # strip server/HPC paths and ssh targets from every string.
    view["metadata"] = _public_value(public)
    # The UI only needs to know whether a package exists; the server path stays private.
    view["result_zip_path"] = Path(str(job["result_zip_path"])).name if job.get("result_zip_path") else None
    view["public_preview_path"] = bool(job.get("public_preview_path"))
    return view


def require_job_access(handler: SimpleHTTPRequestHandler, job_id: str) -> dict[str, Any]:
    # Authenticate before the lookup so anonymous requests cannot probe job IDs.
    user = user_from_token(bearer_token(handler))
    if user is None:
        raise AppError(HTTPStatus.UNAUTHORIZED, "Login is required.")
    job = get_job(job_id)
    if is_admin_user(user):
        return job
    if job.get("user_email") != user["email"]:
        raise AppError(HTTPStatus.FORBIDDEN, "You do not have access to this job.")
    handler.current_user = user
    return job


def remove_path_inside_base(path: Path, base: Path) -> bool:
    target = path.resolve()
    root = base.resolve()
    if target == root or root not in target.parents:
        return False
    if target.is_dir():
        shutil.rmtree(target)
        return True
    if target.exists():
        target.unlink()
        return True
    return False


def remote_project_dir_for_job(job: dict[str, Any]) -> str:
    hpc = job.get("metadata", {}).get("hpc") or {}
    remote_dir = str(hpc.get("remote_project_dir") or "").rstrip("/")
    if not remote_dir:
        root = hpc_service.remote_root()
        if root:
            remote_dir = f"{root}/{job_storage_name(job)}"
    return remote_dir


def queue_remote_job_cleanup(job: dict[str, Any], action: str) -> str:
    remote_dir = remote_project_dir_for_job(job)
    if not remote_dir:
        return ""

    snapshot = json.loads(json.dumps(job, ensure_ascii=False))
    job_id = str(job["id"])

    def worker() -> None:
        try:
            if action == "cancel":
                confirmed = bool(hpc_service.cancel_remote_project(snapshot))

                def record(metadata: dict[str, Any]) -> None:
                    cancel = metadata.get("cancel") or {}
                    cancel["remote_cancel_confirmed"] = confirmed
                    cancel["remote_cancel_checked_at"] = now_ts()
                    metadata["cancel"] = cancel

                update_job_record(job_id, record, touch=False)
            elif action == "remove":
                if job_state.remote_may_still_run(str(snapshot.get("status") or ""), snapshot.get("metadata") or {}) \
                        and not hpc_service.cancel_remote_project(snapshot):
                    return  # Slurm jobs may still run there: keep the folder.
                hpc_service.remove_remote_project(snapshot)
        except Exception as exc:  # pragma: no cover
            sys.stderr.write(f"[remote_{action}_error] {job_id}: {exc}\n")

    threading.Thread(target=worker, daemon=True).start()
    return remote_dir


def queue_admin_remote_cleanup(job: dict[str, Any]) -> str:
    remote_dir = remote_project_dir_for_job(job)
    if not remote_dir:
        return ""
    job_id = str(job["id"])

    def record_queued(metadata: dict[str, Any]) -> None:
        cleanup = metadata.get("artifact_cleanup") or {}
        cleanup["remote_cleanup_queued_at"] = now_ts()
        cleanup["remote_project_dir"] = remote_dir
        cleanup.pop("remote_cleanup_error", None)
        metadata["artifact_cleanup"] = cleanup

    # updated_at drives retention, so maintenance bookkeeping does not touch it.
    update_job_record(job_id, record_queued, touch=False)
    snapshot = json.loads(json.dumps(job, ensure_ascii=False))

    def worker() -> None:
        success = False
        error = ""
        try:
            # Stop Slurm jobs that may still run in the folder first; keep the
            # folder when that cannot be confirmed.
            if job_state.remote_may_still_run(str(snapshot.get("status") or ""), snapshot.get("metadata") or {}) \
                    and not hpc_service.cancel_remote_project(snapshot):
                error = "HPC jobs of this project may still be running; the directory was kept."
            else:
                success = hpc_service.remove_remote_project(snapshot)
                if not success:
                    error = "HPCCube directory removal did not complete successfully."
        except Exception as exc:  # pragma: no cover
            error = str(exc)
        def record_result(metadata: dict[str, Any]) -> None:
            cleanup = metadata.get("artifact_cleanup") or {}
            if success:
                cleanup["remote_completed_at"] = now_ts()
                cleanup.pop("remote_cleanup_error", None)
            else:
                cleanup["remote_cleanup_error"] = error
                cleanup["remote_cleanup_failed_at"] = now_ts()
            metadata["artifact_cleanup"] = cleanup

        try:
            # The record may already be deleted (batch delete); then nothing is written.
            update_job_record(job_id, record_result, touch=False)
        except Exception as exc:  # pragma: no cover
            sys.stderr.write(f"[remote_cleanup_error] {job_id}: {exc}\n")

    threading.Thread(target=worker, name=f"hydro2go-remote-cleanup-{job_id}", daemon=True).start()
    return remote_dir


RESULT_ARTIFACT_SUFFIXES = (
    '.zip', '_preprocess_results.zip', '_hpc_submission.zip', '_full_job_results.zip',
    '_public_preview_bundle.zip', '_share_manifest.json',
)


def job_artifact_candidates(job: dict[str, Any] | sqlite3.Row,
                            roots: dict[str, Path] | None = None) -> list[tuple[Path, Path]]:
    """Local paths of a job's products (storage name and recorded paths) with the base folder of each."""
    record = dict(job)
    metadata = record.get('metadata') or {}
    if not isinstance(metadata, dict):
        metadata = {}
    if not metadata and record.get('metadata_json'):
        try:
            metadata = json.loads(str(record['metadata_json']))
        except (ValueError, TypeError):
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
    if roots is None:
        from services import user_data_upload
        roots = {
            'jobs': JOBS_DIR, 'pending': PENDING_UPLOAD_DIR,
            'previews': PUBLIC_PREVIEW_DIR, 'results': RESULTS_DIR,
            'uploads': user_data_upload.owned_storage_base(),
        }
    storage = job_storage_name({**record, 'metadata': metadata})
    recorded_paths = metadata.get('paths') or {}
    recorded_job_dir = recorded_paths.get('job_dir') if isinstance(recorded_paths, dict) else None
    paths: list[tuple[Path, Path]] = [(roots['jobs'] / storage, roots['jobs'])]
    if roots.get('uploads') is not None:  # accepted uploads outside the job folder (HYDRO2GO_UPLOAD_STORAGE_DIR)
        paths.append((Path(roots['uploads']) / storage, Path(roots['uploads'])))
    for field, root in (('id', 'pending'), ('share_token', 'previews')):
        if record.get(field):
            paths.append((roots[root] / str(record[field]), roots[root]))
    if recorded_job_dir:
        paths.append((Path(str(recorded_job_dir)), roots['jobs']))
    if record.get('result_zip_path'):
        paths.append((Path(str(record['result_zip_path'])), roots['results']))
    if record.get('public_preview_path'):
        paths.append((Path(str(record['public_preview_path'])).parent, roots['previews']))
    paths.extend((roots['results'] / (storage + suffix), roots['results']) for suffix in RESULT_ARTIFACT_SUFFIXES)
    return paths


def artifact_owner_records(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """Every record can own artifacts, including active jobs and jobs of other users."""
    query = ('SELECT id, job_name, storage_name, share_token, public_preview_path, '
             'result_zip_path, metadata_json FROM jobs')
    if conn is None:
        with db() as connection:
            return artifact_owner_records(connection)
    # cleanup_expired also uses this on its own connection/data directory.
    cursor = conn.execute(query)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def owned_job_artifact_paths(job: dict[str, Any] | sqlite3.Row,
                             owners: list[dict[str, Any]] | None = None,
                             roots: dict[str, Path] | None = None) -> list[tuple[Path, Path]]:
    """Paths cleanup may remove: the job's products that no other job's paths overlap."""
    record = dict(job)
    owners = artifact_owner_records() if owners is None else owners
    claims: list[Path] = []
    for owner in owners:
        if str(owner.get('id')) == str(record.get('id')):
            continue
        for path, _ in job_artifact_candidates(owner, roots):
            try:
                claims.append(path.resolve())
            except (OSError, RuntimeError):
                continue
    candidates: dict[Path, Path] = {}
    for path, base in job_artifact_candidates(record, roots):
        try:
            candidates[path.resolve()] = base
        except (OSError, RuntimeError):
            continue
    return [(path, base) for path, base in candidates.items()
            if not any(path == other or path in other.parents or other in path.parents for other in claims)]


def remove_job_artifacts(job: dict[str, Any], include_remote: bool = True) -> list[str]:
    removed: list[str] = []
    candidates = owned_job_artifact_paths(job)
    seen: set[Path] = set()
    for path, base in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if remove_path_inside_base(resolved, base):
            removed.append(str(resolved))
    if include_remote:
        remote_dir = queue_admin_remote_cleanup(job)
        if remote_dir:
            removed.append(f"{remote_dir} (remote cleanup queued)")
    return removed


def delete_job_record(handler: SimpleHTTPRequestHandler, job_id: str) -> dict[str, Any]:
    from server.job_lifecycle import job_lifecycle_lock
    with job_lifecycle_lock(job_id) as acquired:
        if not acquired:
            raise AppError(HTTPStatus.CONFLICT, 'This job is being cleaned or retried.')
        return _delete_job_record_locked(handler, job_id)


def _delete_job_record_locked(handler: SimpleHTTPRequestHandler, job_id: str) -> dict[str, Any]:
    job = require_job_access(handler, job_id)
    from server.job_lifecycle import has_unconfirmed_local_build
    if job["user_status"] == "processing" or has_unconfirmed_local_build(job.get('metadata') or {}):
        raise AppError(
            HTTPStatus.CONFLICT,
            "Running jobs cannot be deleted. Ask the administrator to terminate it first.",
        )
    from services import user_data_upload
    user_data_upload.cancel_job_uploads(job_id)  # sessions and checks end now and free their space
    removed_paths = remove_job_artifacts(job)
    with db() as conn:
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    return {
        "deleted": True,
        "job_id": job_id,
        "job_name": job["job_name"],
        "removed_paths": removed_paths,
    }


def update_job_status(job_id: str, status: str, user_status: str, result_zip_path: str | None = None) -> dict[str, Any]:
    with db() as conn:
        if result_zip_path is None:
            conn.execute(
                "UPDATE jobs SET status = ?, user_status = ?, updated_at = ? WHERE id = ?",
                (status, user_status, now_ts(), job_id),
            )
        else:
            conn.execute(
                "UPDATE jobs SET status = ?, user_status = ?, result_zip_path = ?, updated_at = ? WHERE id = ?",
                (status, user_status, result_zip_path, now_ts(), job_id),
            )
    return get_job(job_id)


def _refuse_grid_of_local_network(job: dict[str, Any]) -> None:
    """A boundary from a local DEM network builds only on the grid it was traced on: say so before the job
    is started and failed, while the review can still go back to edit the resolution."""
    try:
        preprocess_service._confirmed_local_network_settings(job)
    except preprocess_service.PreprocessError as exc:
        if "model resolution" in exc.message:
            raise AppError(HTTPStatus.CONFLICT, LOCAL_NETWORK_GRID_MESSAGE, {"reason": "local_network_grid"}) from exc


def confirm_boundary(job_id: str, enqueue: bool = False) -> dict[str, Any]:
    job = get_job(job_id)
    if (job.get('metadata') or {}).get('boundary_upload_in_progress'):
        raise AppError(HTTPStatus.CONFLICT, 'Wait for the uploaded boundary to finish processing before confirming.')
    if job["user_status"] != "boundary_confirmation_required":
        raise AppError(HTTPStatus.CONFLICT, "Only a job whose boundary is waiting for confirmation can be confirmed.",
                       {"status": job["status"], "user_status": job["user_status"]})
    from services import user_data_upload
    problems = user_data_upload.upload_problems(job)
    if problems:
        raise AppError(HTTPStatus.CONFLICT, " ".join(problems), {"reason": "data_upload_missing"})
    _refuse_grid_of_local_network(job)
    # Every transition below only applies to a job still waiting for this
    # confirmation, so a double click or a cancel in between changes nothing.
    guard = "AND user_status = 'boundary_confirmation_required'"

    def record_confirmed(metadata: dict[str, Any]) -> None:
        if metadata.get('boundary_upload_in_progress'):
            raise AppError(HTTPStatus.CONFLICT, 'Wait for the uploaded boundary to finish processing before confirming.')
        problems = user_data_upload.upload_problems({**job, "metadata": metadata})
        if problems:
            raise AppError(HTTPStatus.CONFLICT, " ".join(problems), {"reason": "data_upload_missing"})
        boundary = metadata.get("boundary") or {}
        boundary["confirmed_at"] = now_ts()
        metadata["boundary"] = boundary

    # Only calibration on the Hydro2Go HPC needs administrator approval. A local
    # automatic-calibration job only builds a package the user runs on their own
    # computer, so it starts right away like a preprocess-only job.
    if not is_hpc_auto_calibration(job):
        if enqueue:
            return enqueue_preprocess(job_id, from_user_status="boundary_confirmation_required",
                                      mutate=record_confirmed)
        if not update_job_record(job_id, record_confirmed, where=guard, status="processing", user_status="processing"):
            return get_job(job_id)
        return run_preprocess_for_job(job_id)
    if not update_job_record(job_id, record_confirmed, where=guard,
                             status="waiting_admin_approval", user_status="waiting_admin_approval"):
        return get_job(job_id)
    notify_admin_approval_needed(job_id)
    return get_job(job_id)


def approve_job(job_id: str, enqueue: bool = False, smart_tune_enabled: bool = True) -> dict[str, Any]:
    from server.job_lifecycle import job_lifecycle_lock
    with job_lifecycle_lock(job_id) as acquired:
        if not acquired:
            raise AppError(HTTPStatus.CONFLICT, 'This job is being cleaned or retried.')
        return _approve_job_locked(job_id, enqueue, smart_tune_enabled)


def _approve_job_locked(job_id: str, enqueue: bool, smart_tune_enabled: bool) -> dict[str, Any]:
    job = get_job(job_id)
    if job["user_status"] != "waiting_admin_approval":
        raise AppError(HTTPStatus.CONFLICT, "Job is not waiting for admin approval.")
    if not isinstance(smart_tune_enabled, bool):
        raise AppError(HTTPStatus.BAD_REQUEST, "smart_tune_enabled must be a boolean.")
    from server.workers import confirm_job_build_stopped, UNCONFIRMED_ORPHAN_BUILD
    if confirm_job_build_stopped(job) in UNCONFIRMED_ORPHAN_BUILD:
        raise AppError(HTTPStatus.CONFLICT, 'The previous local build could not be confirmed stopped.')
    def record(metadata: dict[str, Any]) -> None:
        metadata["smart_tune_policy"] = {
            "enabled": smart_tune_enabled, "submit_next": smart_tune_enabled,
            "captured_at": now_ts(), "source": "admin_approval",
        }

    changed = update_job_record(
        job_id,
        record,
        where="AND user_status = 'waiting_admin_approval'",
        status="execution_queued" if enqueue else "processing",
        user_status="processing",
    )
    if changed != 1:
        raise AppError(HTTPStatus.CONFLICT, "Job is not waiting for admin approval.")
    if enqueue:
        return enqueue_approved_job(job_id)
    return run_approved_job(job_id)


def reject_job(job_id: str, reason: str) -> dict[str, Any]:
    get_job(job_id)  # 404 for unknown jobs

    def record(metadata: dict[str, Any]) -> None:
        metadata["reject_reason"] = reason

    # Running jobs are stopped with cancel_job (which also stops processes).
    changed = update_job_record(
        job_id,
        record,
        where="AND user_status IN ('waiting_admin_approval', 'boundary_confirmation_required')",
        status="admin_rejected",
        user_status="rejected",
    )
    if changed != 1:
        raise AppError(HTTPStatus.CONFLICT, "Only jobs waiting for review can be rejected.")
    notify_job_finished(job_id)
    return get_job(job_id)


def cancel_job(job_id: str, reason: str = "Cancelled by administrator.",
               status: str = "admin_cancelled") -> dict[str, Any]:
    """Stop a queued/running job or withdraw one from admin review.

    ``status`` is admin_cancelled (administrator) or user_cancelled (owner);
    both end the job as user_status rejected.
    """
    job = get_job(job_id)
    if job["user_status"] not in {"processing", "waiting_admin_approval"}:
        raise AppError(HTTPStatus.CONFLICT, "Only waiting or running jobs can be terminated.")

    def record(metadata: dict[str, Any]) -> None:
        metadata["cancel"] = {"reason": reason, "cancelled_at": now_ts(), "by": "user" if status == "user_cancelled" else "admin"}

    # Record the cancel first (guarded, so a job that finished in the meantime
    # keeps its final state), then stop the processes: a worker that sees its
    # process die then finds the job already cancelled and keeps that state.
    if not update_job_record(
        job_id,
        record,
        where="AND user_status IN ('processing', 'waiting_admin_approval')",
        status=status,
        user_status="rejected",
    ):
        return get_job(job_id)
    stopped_local_preprocess = preprocess_service.cancel_job(job_id)
    stopped_local_boundary = boundary_service.cancel_job(job_id)
    stopped_local_hpc = hpc_service.cancel_job(job_id)
    remote_cancel_dir = queue_remote_job_cleanup(job, "cancel")

    def record_stopped(metadata: dict[str, Any]) -> None:
        cancel = metadata.get("cancel") or {}
        cancel.update({
            "stopped_local_preprocess": stopped_local_preprocess,
            "stopped_local_boundary": stopped_local_boundary,
            "stopped_local_hpc": stopped_local_hpc,
            "remote_cancel_queued": bool(remote_cancel_dir),
            "remote_project_dir": remote_cancel_dir,
        })
        metadata["cancel"] = cancel

    update_job_record(job_id, record_stopped, touch=False)
    notify_job_finished(job_id)
    return get_job(job_id)


def enqueue_approved_job(*args, **kwargs):
    """Defined in workers.py; bound at call time so the modules stay acyclic."""
    from server.workers import enqueue_approved_job as _target
    return _target(*args, **kwargs)


def enqueue_boundary_generation(*args, **kwargs):
    """Defined in workers.py; bound at call time so the modules stay acyclic."""
    from server.workers import enqueue_boundary_generation as _target
    return _target(*args, **kwargs)


def enqueue_preprocess(*args, **kwargs):
    """Defined in workers.py; bound at call time so the modules stay acyclic."""
    from server.workers import enqueue_preprocess as _target
    return _target(*args, **kwargs)


def run_approved_job(*args, **kwargs):
    """Defined in workers.py; bound at call time so the modules stay acyclic."""
    from server.workers import run_approved_job as _target
    return _target(*args, **kwargs)


def run_preprocess_for_job(*args, **kwargs):
    """Defined in workers.py; bound at call time so the modules stay acyclic."""
    from server.workers import run_preprocess_for_job as _target
    return _target(*args, **kwargs)
