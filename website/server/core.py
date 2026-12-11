"""Configuration, database access, request helpers and shared job rules."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))

from server import env_loader
from server.env_loader import env_float, env_int

# Load .env before any service module reads its settings at import time.
if os.environ.get("HYDRO2GO_SKIP_ENV_FILE", "").strip().lower() not in {"1", "true", "yes"}:
    env_loader.load_env_file(ROOT / ".env")

from server import data_paths
from services import boundary_service
from services import hpc_service

try:
    import PIL  # noqa: F401  (startup check: preview images need Pillow)
except ImportError as exc:  # pragma: no cover
    raise SystemExit("Pillow is required for preview images. Install pillow first.") from exc


STATIC_DIR = ROOT / "static"
DATA_DIR = data_paths.data_dir(ROOT)
JOBS_DIR = data_paths.jobs_dir(ROOT)
PENDING_UPLOAD_DIR = data_paths.pending_uploads_dir(ROOT)
PUBLIC_PREVIEW_DIR = data_paths.public_previews_dir(ROOT)
RESULTS_DIR = data_paths.results_dir(ROOT)
DB_PATH = data_paths.db_path(ROOT)
# Set HYDRO2GO_ADMIN_EMAIL in .env; with no value the bootstrap-admin shortcut is disabled.
ADMIN_EMAIL = os.environ.get("HYDRO2GO_ADMIN_EMAIL", "").strip().lower()
GOOGLE_OAUTH2_CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"
MAX_GOOGLE_CREDENTIAL_BYTES = 20_000
VERIFICATION_RESEND_COOLDOWN_SECONDS = env_int("HYDRO2GO_VERIFICATION_RESEND_COOLDOWN_SECONDS", 60)
PREVIEW_TTL_SECONDS = env_int("HYDRO2GO_PREVIEW_TTL_SECONDS", 3 * 24 * 60 * 60)
# Retention of generated files (result package, job folder, preview) [s], shown to users as the download period.
ARTIFACT_TTL_SECONDS = env_int("HYDRO2GO_ARTIFACT_TTL_SECONDS", 3 * 24 * 60 * 60)
# A generated boundary the user has not confirmed is rejected after this long.
BOUNDARY_DRAFT_TTL_SECONDS = env_int("HYDRO2GO_BOUNDARY_DRAFT_TTL_SECONDS", 7 * 24 * 60 * 60)
# Job e-mails that could not be delivered are retried this often, this many times.
NOTIFICATION_MAX_ATTEMPTS = max(1, env_int("HYDRO2GO_NOTIFICATION_MAX_ATTEMPTS", 5))
NOTIFICATION_RETRY_SECONDS = max(60, env_int("HYDRO2GO_NOTIFICATION_RETRY_SECONDS", 15 * 60))
JOB_RECORD_TTL_SECONDS = env_int("HYDRO2GO_JOB_RECORD_TTL_SECONDS", 30 * 24 * 60 * 60)
CODE_TTL_SECONDS = env_int("HYDRO2GO_CODE_TTL_SECONDS", 10 * 60)
SESSION_TTL_SECONDS = env_int("HYDRO2GO_SESSION_TTL_SECONDS", 7 * 24 * 60 * 60)
CLEANUP_INTERVAL_SECONDS = env_int("HYDRO2GO_CLEANUP_INTERVAL_SECONDS", 6 * 60 * 60)
MAX_JSON_BODY_BYTES = env_int("HYDRO2GO_MAX_JSON_BODY_BYTES", 20 * 1024 * 1024)
SQLITE_TIMEOUT_SECONDS = max(1, env_int("HYDRO2GO_SQLITE_TIMEOUT_SECONDS", 30))
SQLITE_OPEN_RETRIES = max(1, env_int("HYDRO2GO_SQLITE_OPEN_RETRIES", 3))
HTTP_CLIENT_TIMEOUT_SECONDS = max(5, env_int("HYDRO2GO_HTTP_CLIENT_TIMEOUT_SECONDS", 30))
PASSWORD_PBKDF2_ITERATIONS = env_int("HYDRO2GO_PASSWORD_PBKDF2_ITERATIONS", 260_000)
MAX_RUNOFF_CSV_BYTES = env_int("HYDRO2GO_MAX_RUNOFF_CSV_BYTES", 10 * 1024 * 1024)
AUTO_CAL_GRID_LIMIT = env_int("HYDRO2GO_AUTO_CAL_GRID_LIMIT", 300)
HARD_GRID_LIMIT = env_int("HYDRO2GO_HARD_GRID_LIMIT", 1000)
# 'Local DEM with upstream points' and 'Small basins: Local DEM' build only on the 90 m grid of the
# boundary's own DEM network, where 1000 cells is about 8 km²: these jobs get their own limit.
LOCAL_DEM_GRID_LIMIT = env_int("HYDRO2GO_LOCAL_DEM_GRID_LIMIT", 10000)
# Model grids finer than this are built on the boundary's own network (preprocess_service).
LOCAL_NETWORK_MAX_RESOLUTION_M = 250
MIN_GRID_CELLS = env_float("HYDRO2GO_MIN_GRID_CELLS", 1.0)
# The groundwater stores are reset to steady state after the first spin-up year
# and need one more year to rebuild the seasonal cycle before outputs start.
MIN_SPINUP_YEARS = 2
# Worker limits: environment values are the defaults; administrators can change
# them at runtime (stored in system_settings) up to WORKER_THREAD_CAP.
MAX_BOUNDARY_WORKERS = env_int("HYDRO2GO_MAX_BOUNDARY_WORKERS", 1)
MAX_JOB_WORKERS = env_int("HYDRO2GO_MAX_JOB_WORKERS", 1)
MAX_ACTIVE_WORKERS = env_int("HYDRO2GO_MAX_ACTIVE_WORKERS", 1)
WORKER_THREAD_CAP = max(1, env_int("HYDRO2GO_WORKER_THREAD_CAP", 4))
# Rough per-job durations used only for the queue wait estimate shown to users.
BOUNDARY_ESTIMATE_SECONDS = 3 * 60
EXECUTION_ESTIMATE_SECONDS = 12 * 60
MAX_ACTIVE_JOBS_PER_USER = env_int("HYDRO2GO_MAX_ACTIVE_JOBS_PER_USER", 3)
# Delineation time limit [s] (HYDRO2GO_BOUNDARY_TIMEOUT_SECONDS).
BOUNDARY_TIMEOUT_SECONDS = boundary_service.boundary_timeout_seconds()
# Job names become folder, basin and PEST identifiers: a letter followed by
# letters, digits or underscores.
JOB_NAME_MAX_LENGTH = 16
JOB_NAME_PATTERN = r"[A-Za-z][A-Za-z0-9_]{0,15}"
JOB_NAME_RE = re.compile(JOB_NAME_PATTERN)
JOB_NAME_RULE_MESSAGE = "Job name must start with a letter and use only letters, digits or underscores (max 16)."
MODEL_YEAR_MIN = 1951
MODEL_YEAR_MAX = 2025
# A winter-months range (10-3) must wrap around the new year and span at most
# this many months; longer or non-wrapping winters are written as a list.
MAX_WINTER_RANGE_MONTHS = 6
# Observation datasets used for automatic calibration. Snow cover: MODIS
# Terra+Aqua daily NDSI (the preprocessing default GEE_SNOW_START/END_YEAR);
# glacier mass balance: Hugonnet et al. (2021) 2000-2020, one period = the job window.
MODIS_SNOW_YEAR_MIN = env_int("HYDRO2GO_MODIS_SNOW_YEAR_MIN", 2001)
MODIS_SNOW_YEAR_MAX = env_int("HYDRO2GO_MODIS_SNOW_YEAR_MAX", 2025)
HUGONNET_YEAR_MIN = 2000
HUGONNET_YEAR_MAX = 2020
# A GMB window shorter than this many years gets a warning on the form and a note in the build.
GMB_SHORT_PERIOD_YEARS = 10
# Optional GMB source Barandun et al. (2021): annual values of hydrological years 1999/00-2017/18
# (model periods 2000-2001 ... 2018-2019), RGI region 13 (Tien Shan, Pamir). Outside it, or with
# too little glacier-area coverage, the build uses Hugonnet with a warning.
GMB_SOURCES = ("hugonnet", "barandun")
BARANDUN_YEAR_MIN = 2000
BARANDUN_YEAR_MAX = 2019
# Extent of the Barandun glaciers (degrees): an outlet outside it gets a fallback warning on the form.
BARANDUN_EXTENT = {"lon_min": 68.3, "lon_max": 87.1, "lat_min": 36.8, "lat_max": 45.3}
# Months of the winter-runoff (WR) observation; a job may override them.
DEFAULT_WINTER_MONTHS = (11, 12, 1, 2)
SUPPORTED_LON_MIN = 65.0
SUPPORTED_LON_MAX = 105.0
SUPPORTED_LAT_MIN = 25.0
SUPPORTED_LAT_MAX = 49.0
JOB_QUEUE: queue.Queue[str] = queue.Queue()
BOUNDARY_QUEUE: queue.Queue[str] = queue.Queue()
WORKER_STARTED = False
WORKER_LOCK = threading.Lock()
BOUNDARY_WORKER_STARTED = False
BOUNDARY_WORKER_LOCK = threading.Lock()
CLEANUP_STARTED = False
CLEANUP_LOCK = threading.Lock()

HPC_MONITOR_INTERVAL_SECONDS = hpc_service.hpc_slurm_poll_seconds()
HPC_MONITOR_MAX_WORKERS = max(1, env_int("HYDRO2GO_HPC_MONITOR_MAX_WORKERS", 4))
HPC_MONITOR_LOCK = threading.Lock()
HPC_MONITOR_ACTIVE: set[str] = set()
HPC_MONITOR_THREAD: threading.Thread | None = None


class AppError(Exception):
    def __init__(self, status: HTTPStatus, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.details = details or {}


@dataclass
class JobInput:
    job_name: str
    model_resolution_100m: float
    outlet_longitude: float
    outlet_latitude: float
    simulation_start_year: int
    simulation_end_year: int
    job_purpose: str
    enable_auto_calibration: bool
    precipitation_source: str = "local"
    temperature_source: str = "local"
    # Land-cover product key of src/funcs/landuse_catalog.py ([Database] landuse_file).
    land_use_source: str = "globcover2009"
    # Soil product key of src/funcs/soil_catalog.py ([Database] soil_source).
    soil_source: str = "hihydrosoil"
    # Saxton & Rawls gravel correction of soilgrids_sr2006 ([Database] soil_gravel_correction).
    soil_gravel_correction: bool = True
    # Glacier outlines, ice thickness and debris cover of src/funcs/glacier_catalog.py (data-source drawer).
    glacier_outlines: str = "rgi6"
    ice_thickness: str = "farinotti"
    debris_source: str = "scherler2018"
    dem_source: str = "srtm90"
    calibration_run_target: str = "local"
    runoff_file_name: str = ""
    runoff_file_content: str = ""
    runoff_file_size: int = 0
    runoff_calibration_years: str = ""
    winter_runoff_calibration_years: str = ""
    snow_calibration_years: str = ""
    glacier_gmb_calibration_years: str = ""
    spinup_years: int = 0
    # Winter-runoff months as a normalized comma list, e.g. "11,12,1,2".
    winter_months: str = ",".join(str(month) for month in DEFAULT_WINTER_MONTHS)
    # Which observation groups take part in automatic calibration.
    calibrate_tr: bool = True
    calibrate_wr: bool = True
    calibrate_scf: bool = True
    calibrate_gmb: bool = True
    delineation: dict | None = None
    # Advanced options (website/services/advanced_settings.py).
    small_basin_delineation: str = "merit"
    parameter_overrides: dict | None = None
    # on: uploaded forcing is downscaled from its reference elevation (default); off: taken as is.
    upload_elevation_correction: str = "on"
    # Forcing interpolation: precipitation nearest (default) | bilinear; lapse rate
    # [degC per 100 m, positive], '' = 0.65.
    prcp_resample_meth: str = "nearest"
    tem_resample_meth: str = "bilinear"
    t_lapse_rate_per_100m: str = ""
    # Glacier tab: annual area method; year of fixed geometry, '' = off; smallest clear-sky share of an SCF month, '' = 0.4.
    glacier_area_method: str = "delta_h"
    glacier_freeze_until_year: str = ""
    scf_min_valid_fraction: str = ""
    # Own glacier mass balance table (CSV text) replacing Hugonnet; blank = Hugonnet.
    own_gmb_file_name: str = ""
    own_gmb_content: str = ""
    # GMB observation without an own table: GMB_SOURCES entry.
    gmb_source: str = "hugonnet"


CALIBRATION_COMPONENTS = ("calibrate_tr", "calibrate_wr", "calibrate_scf", "calibrate_gmb")


def parse_winter_months(value: Any) -> list[int]:
    """Winter-runoff months from a wrapping range "10-3" or a list "11,12,1,2"; blank gives the default.

    Same rules as Basin_delineator/delineator/outlet_table.py."""
    if value is None:
        return list(DEFAULT_WINTER_MONTHS)
    if isinstance(value, (list, tuple)):
        text = ",".join(str(item).strip() for item in value)
    elif isinstance(value, float) and not isinstance(value, bool) and value == int(value):
        text = str(int(value))  # 10.0 from a numeric field
    else:
        text = str(value).strip()
    # En/em dashes typed for a range, and "10.0" style numbers.
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    if re.fullmatch(r"\d{1,2}\.0+", text):
        text = text.split(".")[0]
    if not text:
        return list(DEFAULT_WINTER_MONTHS)
    rule = "Winter months must be a range like 10-3 or a list of months 1-12 like 11,12,1,2."
    range_match = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", text)
    if range_match:
        first, last = int(range_match.group(1)), int(range_match.group(2))
        if not (1 <= first <= 12 and 1 <= last <= 12):
            raise AppError(HTTPStatus.BAD_REQUEST, rule, {"field": "winter_months", "value": text})
        if first <= last:
            # Same rule as the preprocessing outlet table: a range is a winter
            # across the new year; other month sets are written as a list.
            raise AppError(HTTPStatus.BAD_REQUEST,
                           "Winter months range must wrap around the new year (like 10-3); "
                           "write other months as a list like " + ",".join(str(m) for m in range(first, last + 1)) + ".",
                           {"field": "winter_months", "value": text})
        months = [first]
        while months[-1] != last:
            months.append(months[-1] % 12 + 1)
        if len(months) > MAX_WINTER_RANGE_MONTHS:
            raise AppError(HTTPStatus.BAD_REQUEST,
                           f"Winter months range spans more than {MAX_WINTER_RANGE_MONTHS} months; "
                           "write the months as a list like " + ",".join(str(m) for m in months) + ".",
                           {"field": "winter_months", "value": text})
        return months
    months: list[int] = []
    for part in (item for item in re.split(r"[,;/\s]+", text) if item):
        if re.fullmatch(r"\d{1,2}\.0+", part):
            part = part.split(".")[0]
        if not re.fullmatch(r"\d{1,2}", part) or not 1 <= int(part) <= 12:
            raise AppError(HTTPStatus.BAD_REQUEST, rule, {"field": "winter_months", "value": text})
        if int(part) in months:
            raise AppError(HTTPStatus.BAD_REQUEST, "Winter months must not list a month twice.",
                           {"field": "winter_months", "value": text})
        months.append(int(part))
    if len(months) == 12:
        raise AppError(HTTPStatus.BAD_REQUEST, "Winter months must not cover the whole year.",
                       {"field": "winter_months", "value": text})
    return months


def winter_months_text(months: list[int] | tuple[int, ...]) -> str:
    return ",".join(str(int(month)) for month in months)


def parse_switch(value: Any, default: bool = True) -> bool:
    """Read a yes/no style switch from JSON or metadata; blank keeps the default."""
    if value is None or isinstance(value, bool):
        return default if value is None else value
    text = str(value).strip().lower()
    if text == "":
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise AppError(HTTPStatus.BAD_REQUEST, "Calibration switches must be yes or no.", {"value": text})


def now_ts() -> int:
    return int(time.time())


def ensure_dirs() -> None:
    data_paths.ensure_runtime_dirs(ROOT)


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        try:
            return bool(super().__exit__(exc_type, exc_value, traceback))
        finally:
            self.close()


def db() -> sqlite3.Connection:
    last_error: sqlite3.OperationalError | None = None
    for attempt in range(SQLITE_OPEN_RETRIES):
        try:
            conn = sqlite3.connect(
                DB_PATH,
                timeout=SQLITE_TIMEOUT_SECONDS,
                factory=ClosingConnection,
            )
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout = {SQLITE_TIMEOUT_SECONDS * 1000}")
            conn.execute("PRAGMA foreign_keys = ON")
            return conn
        except sqlite3.OperationalError as exc:
            last_error = exc
            if attempt + 1 < SQLITE_OPEN_RETRIES:
                time.sleep(0.25 * (attempt + 1))
    assert last_error is not None
    raise last_error


# Columns of the jobs table (see create_jobs_table). update_job_record only
# assigns these; id and metadata_json are managed by the function itself.
JOB_COLUMNS = frozenset({
    "id", "job_name", "storage_name", "status", "user_status", "model_resolution_100m", "model_res",
    "outlet_longitude", "outlet_latitude", "simulation_start_year", "simulation_end_year", "job_purpose",
    "enable_auto_calibration", "basin_area_km2", "estimated_grid_cells", "share_token", "public_preview_url",
    "public_preview_path", "public_preview_expires_at", "result_zip_path", "user_email", "created_at",
    "updated_at", "metadata_json",
})
UPDATABLE_JOB_COLUMNS = JOB_COLUMNS - {"id", "metadata_json"}


def update_job_record(
    job_id: str,
    mutate: Any = None,
    *,
    where: str = "",
    where_params: tuple[Any, ...] = (),
    touch: bool = True,
    **columns: Any,
) -> int:
    """Re-read a job's metadata, apply ``mutate(metadata)`` and write it back in one transaction.

    ``where`` is an extra SQL guard; when it does not match nothing is written and 0 is
    returned. ``columns`` are plain column assignments; ``touch`` also sets updated_at."""
    for name in columns:
        if name not in UPDATABLE_JOB_COLUMNS:
            raise ValueError(f"Unsupported job column: {name}")
    if touch and "updated_at" not in columns:
        columns["updated_at"] = now_ts()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            f"SELECT metadata_json FROM jobs WHERE id = ? {where}", (job_id, *where_params)
        ).fetchone()
        if row is None:
            return 0
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except json.JSONDecodeError:
            metadata = {}
        if not isinstance(metadata, dict):
            metadata = {}
        if mutate is not None:
            mutate(metadata)
        assignments = ["metadata_json = ?"] + [f"{name} = ?" for name in columns]
        params = [json.dumps(metadata, ensure_ascii=False), *columns.values()]
        return conn.execute(
            f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ? {where}",
            (*params, job_id, *where_params),
        ).rowcount


_JOB_LOCKS: dict[str, threading.Lock] = {}
_JOB_LOCKS_GUARD = threading.Lock()


def job_lock(job_id: str) -> threading.Lock:
    """Per-job in-process lock for file operations such as rebuilding a result ZIP."""
    with _JOB_LOCKS_GUARD:
        lock = _JOB_LOCKS.get(job_id)
        if lock is None:
            lock = _JOB_LOCKS[job_id] = threading.Lock()
        return lock


def storage_name_from_parts(job_name: str, token: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", str(job_name).strip()).strip("_") or "job"
    stem = stem[:24]
    suffix = re.sub(r"[^A-Za-z0-9]+", "", str(token)).lower()[:8] or secrets.token_hex(4)
    return f"{stem}_{suffix}"


def make_unique_storage_name(conn: sqlite3.Connection, job_name: str, token: str) -> str:
    base = storage_name_from_parts(job_name, token)
    for attempt in range(20):
        candidate = base if attempt == 0 else f"{base}_{secrets.token_hex(2)}"
        if conn.execute("SELECT 1 FROM jobs WHERE storage_name = ?", (candidate,)).fetchone() is None:
            return candidate
    raise AppError(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not allocate a unique internal job folder.")


def job_storage_name(job: dict[str, Any] | sqlite3.Row) -> str:
    raw = dict(job) if isinstance(job, sqlite3.Row) else job
    metadata = raw.get("metadata") or {}
    if not metadata and raw.get("metadata_json"):
        try:
            metadata = json.loads(str(raw.get("metadata_json") or "{}"))
        except json.JSONDecodeError:
            metadata = {}
    return str(raw.get("storage_name") or metadata.get("storage_name") or storage_name_from_parts(str(raw.get("job_name", "job")), str(raw.get("id", ""))))


def create_jobs_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            job_name TEXT NOT NULL,
            storage_name TEXT UNIQUE NOT NULL,
            status TEXT NOT NULL,
            user_status TEXT NOT NULL,
            model_resolution_100m INTEGER NOT NULL,
            model_res INTEGER NOT NULL,
            outlet_longitude REAL NOT NULL,
            outlet_latitude REAL NOT NULL,
            simulation_start_year INTEGER NOT NULL,
            simulation_end_year INTEGER NOT NULL,
            job_purpose TEXT NOT NULL,
            enable_auto_calibration INTEGER NOT NULL,
            basin_area_km2 REAL NOT NULL,
            estimated_grid_cells REAL NOT NULL,
            share_token TEXT UNIQUE NOT NULL,
            public_preview_url TEXT NOT NULL,
            public_preview_path TEXT NOT NULL,
            public_preview_expires_at INTEGER NOT NULL,
            result_zip_path TEXT,
            user_email TEXT,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            metadata_json TEXT NOT NULL
        )
        """
    )


def init_db() -> None:
    ensure_dirs()
    with db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                email_verified INTEGER NOT NULL DEFAULT 0,
                preferred_language TEXT NOT NULL DEFAULT 'en',
                created_at INTEGER NOT NULL,
                last_login_at INTEGER,
                google_sub TEXT,
                auth_provider TEXT NOT NULL DEFAULT 'password'
            );

            CREATE TABLE IF NOT EXISTS verification_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                purpose TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                used_at INTEGER,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                email TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                last_seen_at INTEGER,
                FOREIGN KEY (user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS rate_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL,
                identifier TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_rate_limits_scope_identifier_created_at
            ON rate_limits(scope, identifier, created_at);

            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            );
            """
        )
        create_jobs_table(conn)


def admin_email_bootstrap_enabled() -> bool:
    return env_loader.env_flag("HYDRO2GO_BOOTSTRAP_ADMIN_EMAIL")


def allow_prototype_codes() -> bool:
    return env_loader.env_flag("HYDRO2GO_ALLOW_PROTOTYPE_CODES")


def parse_json_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    try:
        length = int(handler.headers.get("content-length", "0") or 0)
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Invalid Content-Length header.") from exc
    if length > MAX_JSON_BODY_BYTES:
        raise AppError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "JSON body is too large.")
    raw = handler.rfile.read(length) if length else b"{}"
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, "Invalid JSON body") from exc
    if not isinstance(data, dict):
        raise AppError(HTTPStatus.BAD_REQUEST, "JSON body must be an object")
    return data


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    out["enable_auto_calibration"] = bool(out["enable_auto_calibration"])
    out["result_expires_at"] = (out["updated_at"] + ARTIFACT_TTL_SECONDS) if out.get("result_zip_path") else None
    out["metadata"] = json.loads(out.pop("metadata_json"))
    out["storage_name"] = job_storage_name(out)
    out["calibration_run_target"] = calibration_run_target_for_job(out)
    return out


def trusted_proxy_addresses() -> set[str]:
    raw = os.environ.get("HYDRO2GO_TRUSTED_PROXIES", "127.0.0.1,::1")
    return {item.strip() for item in raw.split(",") if item.strip()}


def peer_address(handler: SimpleHTTPRequestHandler) -> str:
    address = getattr(handler, "client_address", None)
    if isinstance(address, tuple) and address:
        return str(address[0])
    return "unknown"


def request_is_proxied(handler: SimpleHTTPRequestHandler) -> bool:
    return bool(handler.headers.get("cf-connecting-ip") or handler.headers.get("x-forwarded-for"))


def client_ip(handler: SimpleHTTPRequestHandler) -> str:
    """Client address for rate limiting.

    Forwarding headers count only from a trusted proxy (HYDRO2GO_TRUSTED_PROXIES);
    the last X-Forwarded-For entry is the one that proxy appended.
    """
    peer = peer_address(handler)
    if peer in trusted_proxy_addresses():
        cf_ip = handler.headers.get("cf-connecting-ip", "").strip()
        if cf_ip:
            return cf_ip
        forwarded = handler.headers.get("x-forwarded-for", "")
        if forwarded:
            last_hop = forwarded.split(",")[-1].strip()
            if last_hop:
                return last_hop
    return peer


def normalized_email_from_data(data: dict[str, Any]) -> str:
    return str(data.get("email", "")).strip().lower() or "unknown"


def check_rate_limit(scope: str, identifier: str, limit: int, window_seconds: int,
                     record: bool = True, message: str = "") -> None:
    """Raise 429 when ``identifier`` reached ``limit`` events in ``window_seconds``; ``record`` counts this one."""
    if limit <= 0 or window_seconds <= 0:
        return
    identifier = identifier.strip().lower() or "unknown"
    ts = now_ts()
    cutoff = ts - window_seconds
    with db() as conn:
        conn.execute(
            "DELETE FROM rate_limits WHERE scope = ? AND identifier = ? AND created_at <= ?",
            (scope, identifier, cutoff),
        )
        rate_row = conn.execute(
            """
            SELECT COUNT(*) AS count, MIN(created_at) AS oldest_created_at
            FROM rate_limits
            WHERE scope = ? AND identifier = ? AND created_at > ?
            """,
            (scope, identifier, cutoff),
        ).fetchone()
        if rate_row["count"] >= limit:
            oldest_created_at = int(rate_row["oldest_created_at"] or ts)
            retry_after_seconds = max(1, oldest_created_at + window_seconds - ts)
            raise AppError(
                HTTPStatus.TOO_MANY_REQUESTS,
                message or "Too many requests. Please wait and try again.",
                {
                    "scope": scope,
                    "limit": limit,
                    "window_seconds": window_seconds,
                    "retry_after_seconds": retry_after_seconds,
                },
            )
        if record:
            conn.execute(
                "INSERT INTO rate_limits (scope, identifier, created_at) VALUES (?, ?, ?)",
                (scope, identifier, ts),
            )


def record_rate_limit_event(scope: str, identifier: str) -> None:
    identifier = identifier.strip().lower() or "unknown"
    with db() as conn:
        conn.execute(
            "INSERT INTO rate_limits (scope, identifier, created_at) VALUES (?, ?, ?)",
            (scope, identifier, now_ts()),
        )


def rate_limit_auth(handler: SimpleHTTPRequestHandler, data: dict[str, Any], action: str) -> None:
    ip = client_ip(handler)
    email = normalized_email_from_data(data)
    if action in {"register", "password_reset_request"} and VERIFICATION_RESEND_COOLDOWN_SECONDS > 0:
        check_rate_limit(
            f"{action}_cooldown:ip",
            ip,
            1,
            VERIFICATION_RESEND_COOLDOWN_SECONDS,
        )
        if email != "unknown":
            check_rate_limit(
                f"{action}_cooldown:email",
                email,
                1,
                VERIFICATION_RESEND_COOLDOWN_SECONDS,
            )
    limits = {
        "register": ((5, 3600), (3, 3600)),
        "verify_email": ((20, 3600), (10, 3600)),
        "login": ((30, 3600), (12, 3600)),
        "google": ((60, 3600), (30, 3600)),
        "password_reset": ((5, 3600), (3, 3600)),
        "password_reset_request": ((5, 3600), (3, 3600)),
        "password_reset_confirm": ((20, 3600), (10, 3600)),
        "password_change": ((30, 3600), (10, 3600)),
    }
    ip_limit, email_limit = limits.get(action, ((20, 3600), (10, 3600)))
    check_rate_limit(f"{action}:ip", ip, ip_limit[0], ip_limit[1])
    if email != "unknown":
        check_rate_limit(f"{action}:email", email, email_limit[0], email_limit[1])


JOB_SUBMIT_IP_LIMIT = (100, 3600)
JOB_SUBMIT_USER_LIMIT = (20, 24 * 3600)


def job_submit_limit_message(limit: int) -> str:
    return (
        f"Daily job submission limit reached: at most {limit} accepted job submissions per user every 24 hours. "
        "Rejected forms do not count. Please try again later or contact the administrator."
    )


def _rate_limited_job_submitter(user: dict[str, Any]) -> bool:
    email = str(user.get("email", "")).strip().lower()
    return not (is_admin_user(user) or (ADMIN_EMAIL and email == ADMIN_EMAIL))


def rate_limit_job_submit(handler: SimpleHTTPRequestHandler, user: dict[str, Any]) -> None:
    """Refuse a submission once the limits are reached; nothing is counted yet.

    A submission is counted by record_job_submit only after create_job accepted
    it, so forms rejected with 400/409 do not use up the daily allowance.
    """
    if not _rate_limited_job_submitter(user):
        return
    email = str(user.get("email", "")).strip().lower()
    check_rate_limit("job_submit:ip", client_ip(handler), *JOB_SUBMIT_IP_LIMIT, record=False)
    check_rate_limit("job_submit:user", email, *JOB_SUBMIT_USER_LIMIT, record=False,
                     message=job_submit_limit_message(JOB_SUBMIT_USER_LIMIT[0]))


def record_job_submit(handler: SimpleHTTPRequestHandler, user: dict[str, Any]) -> None:
    if not _rate_limited_job_submitter(user):
        return
    record_rate_limit_event("job_submit:ip", client_ip(handler))
    record_rate_limit_event("job_submit:user", str(user.get("email", "")).strip().lower())


def public_base_url() -> str:
    """Public site address (HYDRO2GO_PUBLIC_BASE_URL) without a trailing slash, or ''."""
    return os.environ.get("HYDRO2GO_PUBLIC_BASE_URL", "").strip().rstrip("/")


def setting_value(key: str, default: str = "") -> str:
    with db() as conn:
        row = conn.execute("SELECT value FROM system_settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_setting_value(key: str, value: str) -> None:
    with db() as conn:
        conn.execute(
            """
            INSERT INTO system_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, value, now_ts()),
        )


def maintenance_mode_enabled() -> bool:
    env_value = os.environ.get("HYDRO2GO_MAINTENANCE_MODE", "").strip().lower()
    if env_value in {"1", "true", "yes", "on"}:
        return True
    return setting_value("maintenance_mode", "0").strip().lower() in {"1", "true", "yes", "on"}


def maintenance_status() -> dict[str, Any]:
    enabled = maintenance_mode_enabled()
    return {
        "enabled": enabled,
        "message": (
            "Hydro2Go is currently under maintenance. Registration and new job submission are paused. Administrators can still sign in."
            if enabled
            else "Hydro2Go is accepting registration and new job submission."
        ),
        **worker_limits(),
        "worker_thread_cap": WORKER_THREAD_CAP,
        "max_active_jobs_per_user": MAX_ACTIVE_JOBS_PER_USER,
        "boundary_timeout_seconds": BOUNDARY_TIMEOUT_SECONDS,
    }


def set_maintenance_mode(enabled: bool) -> dict[str, Any]:
    set_setting_value("maintenance_mode", "1" if enabled else "0")
    return maintenance_status()


WORKER_LIMIT_DEFAULTS = {
    "max_active_workers": MAX_ACTIVE_WORKERS,
    "max_boundary_workers": MAX_BOUNDARY_WORKERS,
    "max_job_workers": MAX_JOB_WORKERS,
}
_WORKER_LIMITS_CACHE: tuple[float, dict[str, int]] | None = None
_WORKER_LIMITS_CACHE_LOCK = threading.Lock()


def worker_limits(fresh: bool = False) -> dict[str, int]:
    """Current worker limits: admin setting, else environment default, clamped to [1, cap]."""
    global _WORKER_LIMITS_CACHE
    with _WORKER_LIMITS_CACHE_LOCK:
        cached = _WORKER_LIMITS_CACHE
        if not fresh and cached and time.monotonic() - cached[0] < 2.0:
            return dict(cached[1])
    limits = {}
    for key, default in WORKER_LIMIT_DEFAULTS.items():
        try:
            value = int(setting_value(key, str(default)))
        except (TypeError, ValueError):
            value = default
        limits[key] = min(WORKER_THREAD_CAP, max(1, value))
    with _WORKER_LIMITS_CACHE_LOCK:
        _WORKER_LIMITS_CACHE = (time.monotonic(), limits)
    return dict(limits)


def set_worker_limits(values: dict[str, Any]) -> dict[str, Any]:
    updates = {}
    for key in WORKER_LIMIT_DEFAULTS:
        if key not in values or values[key] in (None, ""):
            continue
        try:
            value = int(values[key])
        except (TypeError, ValueError) as exc:
            raise AppError(HTTPStatus.BAD_REQUEST, "Worker limits must be whole numbers.", {"field": key}) from exc
        if not 1 <= value <= WORKER_THREAD_CAP:
            raise AppError(
                HTTPStatus.BAD_REQUEST,
                "Worker limits must be between 1 and the worker thread cap.",
                {"field": key, "min": 1, "max": WORKER_THREAD_CAP},
            )
        updates[key] = value
    if not updates:
        raise AppError(HTTPStatus.BAD_REQUEST, "No worker limit was provided.")
    for key, value in updates.items():
        set_setting_value(key, str(value))
    worker_limits(fresh=True)
    for limiter in (ACTIVE_LIMITER, BOUNDARY_LIMITER, JOB_LIMITER):
        limiter.notify()
    return maintenance_status()


class FifoLimiter:
    """Counting limiter whose limit is read at run time; waiters are served first-come first-served."""

    def __init__(self, limit_key: str):
        self.limit_key = limit_key
        self.active = 0
        self._next_ticket = 0
        self._serving = 0
        self._cond = threading.Condition()

    def limit(self) -> int:
        return worker_limits()[self.limit_key]

    def notify(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def __enter__(self) -> "FifoLimiter":
        with self._cond:
            ticket = self._next_ticket
            self._next_ticket += 1
            # Re-check every few seconds so an admin raising the limit takes effect.
            while ticket != self._serving or self.active >= self.limit():
                self._cond.wait(timeout=3.0)
            self._serving += 1
            self.active += 1
            self._cond.notify_all()
        return self

    def __exit__(self, *exc: Any) -> None:
        with self._cond:
            self.active -= 1
            self._cond.notify_all()


ACTIVE_LIMITER = FifoLimiter("max_active_workers")
BOUNDARY_LIMITER = FifoLimiter("max_boundary_workers")
JOB_LIMITER = FifoLimiter("max_job_workers")


def reject_if_maintenance(action: str) -> None:
    if maintenance_mode_enabled():
        raise AppError(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "Hydro2Go is currently under maintenance. Please try again later.",
            {"action": action},
        )


def is_admin_user(user: dict[str, Any] | None) -> bool:
    return bool(user and user.get("role") == "admin")


def health_details_allowed(handler: SimpleHTTPRequestHandler) -> bool:
    """Full /health output for direct local requests or administrators."""
    if peer_address(handler) in {"127.0.0.1", "::1"} and not request_is_proxied(handler):
        return True
    try:
        validate_admin_request(handler)
    except AppError:
        return False
    return True


def validate_admin_request(handler: SimpleHTTPRequestHandler) -> None:
    if is_admin_user(user_from_token(bearer_token(handler))):
        return
    raise AppError(HTTPStatus.UNAUTHORIZED, "Admin login is required.")


def request_is_admin(handler: SimpleHTTPRequestHandler) -> bool:
    """True for a signed-in administrator (no error raised)."""
    current = getattr(handler, "current_user", None)
    if isinstance(current, dict):
        return is_admin_user(current)
    return is_admin_user(user_from_token(bearer_token(handler)))


def boundary_timeout_minutes() -> int | float:
    minutes = BOUNDARY_TIMEOUT_SECONDS / 60
    return int(minutes) if float(minutes).is_integer() else round(minutes, 1)


def retention_days(seconds: int) -> int | float:
    days = seconds / 86400
    return int(days) if float(days).is_integer() else round(days, 1)


def active_job_limit_message() -> str:
    return (
        "Computing resources are limited. Each user can keep at most "
        f"{MAX_ACTIVE_JOBS_PER_USER} active jobs. Contact the administrator for special needs."
    )


def hard_grid_limit_message(limit: int | None = None) -> str:
    return (
        f"This job exceeds the {HARD_GRID_LIMIT if limit is None else limit} grid-cell limit. Please contact the administrator "
        "by email for special requests."
    )


MODEL_RESOLUTIONS_M = (30, 60, 90, 250, 500, 1000, 2000, 3000, 4000, 5000, 10000)


def suggested_model_resolution(model_res_m: float, cells: float, limit: int) -> int | None:
    """The finest model grid likely to bring a basin under the limit. An area-scaling estimate, not a
    guarantee: edge-cell counts change with grid alignment and are checked again."""
    if limit <= 0:
        return None
    estimate = float(model_res_m) * math.sqrt(float(cells) / limit) * 1.1
    return next((size for size in MODEL_RESOLUTIONS_M if size >= estimate), None)


def uses_local_dem_grid(job_input: Any, model_res_m: float) -> bool:
    """Whether a job asks for one of the two local DEM methods on a grid built from the boundary's own network.

    job_input: the JobInput or its stored dict (metadata job_input)."""
    get = job_input.get if isinstance(job_input, dict) else lambda key: getattr(job_input, key, None)
    delineation = get("delineation") or {}
    return (float(model_res_m) < LOCAL_NETWORK_MAX_RESOLUTION_M
            and (delineation.get("delineation_mode") == "upstream_points"
                 or str(get("small_basin_delineation") or "").lower() == "dem"))


def local_dem_network_in(boundary_dir: Path, storage_name: str) -> bool:
    """Whether the generated boundary came from a local DEM network (not MERIT: a small-basin probe
    that found no small basin leaves the MERIT-Basins outline)."""
    try:
        diagnostic = json.loads((Path(boundary_dir) / f"{storage_name}.delineation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(diagnostic, dict) and bool(diagnostic.get("local_network_bundle"))
            and diagnostic.get("boundary_source") is None)


def grid_limit_for(job_input: Any, model_res_m: float, boundary_dir: Path | None = None,
                   storage_name: str | None = None) -> int:
    """Grid-cell limit of a job: LOCAL_DEM_GRID_LIMIT for the two local DEM methods, else HARD_GRID_LIMIT.
    With a boundary folder, the generated boundary must also have come from the local DEM."""
    if not uses_local_dem_grid(job_input, model_res_m):
        return HARD_GRID_LIMIT
    if boundary_dir is not None and not local_dem_network_in(boundary_dir, str(storage_name)):
        return HARD_GRID_LIMIT
    return LOCAL_DEM_GRID_LIMIT


def auto_cal_grid_warning_message() -> str:
    return (
        f"Automatic calibration is above the {AUTO_CAL_GRID_LIMIT} grid-cell review threshold. "
        "Admin should review resources before approval."
    )


def glacier_sources_available() -> dict[str, bool]:
    """Whether this server holds the data of the optional glacier products (the form disables the others)."""
    from src.funcs import glacier_catalog
    db = str(data_paths.tp_database_dir())
    return {"rgi7": not glacier_catalog.missing_files("rgi7", "farinotti", db),
            "iceboost": not glacier_catalog.missing_files("rgi6", "iceboost", db)
            and not glacier_catalog.missing_files("rgi7", "iceboost", db)}


def input_limits() -> dict[str, Any]:
    """Validation limits shared with the frontend so both sides use one definition."""
    return {
        "job_name_pattern": JOB_NAME_PATTERN,
        "job_name_max_length": JOB_NAME_MAX_LENGTH,
        "model_year_min": MODEL_YEAR_MIN,
        "model_year_max": MODEL_YEAR_MAX,
        "min_spinup_years": MIN_SPINUP_YEARS,
        "max_runoff_csv_bytes": MAX_RUNOFF_CSV_BYTES,
        "snow_year_min": MODIS_SNOW_YEAR_MIN,
        "snow_year_max": MODIS_SNOW_YEAR_MAX,
        "gmb_year_min": HUGONNET_YEAR_MIN,
        "gmb_year_max": HUGONNET_YEAR_MAX,
        "gmb_short_period_years": GMB_SHORT_PERIOD_YEARS,
        "barandun_year_min": BARANDUN_YEAR_MIN,
        "barandun_year_max": BARANDUN_YEAR_MAX,
        "barandun_extent": BARANDUN_EXTENT,
        "glacier_sources_available": glacier_sources_available(),
        "default_winter_months": winter_months_text(DEFAULT_WINTER_MONTHS),
        # Used to fill the numbers in user-facing messages.
        "active_job_limit": MAX_ACTIVE_JOBS_PER_USER,
        "hard_grid_limit": HARD_GRID_LIMIT,
        "local_dem_grid_limit": LOCAL_DEM_GRID_LIMIT,
        # about: the 90 m cells of a local DEM model
        "local_dem_grid_area_km2": round(LOCAL_DEM_GRID_LIMIT * 0.09 ** 2),
        "auto_cal_grid_limit": AUTO_CAL_GRID_LIMIT,
        "boundary_timeout_seconds": BOUNDARY_TIMEOUT_SECONDS,
        "boundary_timeout_minutes": boundary_timeout_minutes(),
        "result_retention_days": retention_days(ARTIFACT_TTL_SECONDS),
        "record_retention_days": retention_days(JOB_RECORD_TTL_SECONDS),
        "region": {
            "west": SUPPORTED_LON_MIN,
            "east": SUPPORTED_LON_MAX,
            "south": SUPPORTED_LAT_MIN,
            "north": SUPPORTED_LAT_MAX,
        },
    }


def bearer_token(*args, **kwargs):
    """Defined in auth.py; bound at call time so the modules stay acyclic."""
    from server.auth import bearer_token as _target
    return _target(*args, **kwargs)


def user_from_token(*args, **kwargs):
    """Defined in auth.py; bound at call time so the modules stay acyclic."""
    from server.auth import user_from_token as _target
    return _target(*args, **kwargs)


def calibration_run_target_for_job(*args, **kwargs):
    """Defined in jobs.py; bound at call time so the modules stay acyclic."""
    from server.jobs import calibration_run_target_for_job as _target
    return _target(*args, **kwargs)
