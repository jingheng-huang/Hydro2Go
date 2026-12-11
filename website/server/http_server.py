"""HTTP request handler and server entry point."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
import traceback
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from services import boundary_service
from services import user_boundary_service
from services import package_service
from services import preprocess_service
from server import runtime_config
from server.core import (
    AppError,
    BOUNDARY_QUEUE,
    BOUNDARY_TIMEOUT_SECONDS,
    DATA_DIR,
    HTTP_CLIENT_TIMEOUT_SECONDS,
    JOBS_DIR,
    JOB_QUEUE,
    MAX_ACTIVE_JOBS_PER_USER,
    PUBLIC_PREVIEW_DIR,
    RESULTS_DIR,
    STATIC_DIR,
    WORKER_THREAD_CAP,
    health_details_allowed,
    init_db,
    job_storage_name,
    maintenance_status,
    parse_json_body,
    rate_limit_auth,
    rate_limit_job_submit,
    record_job_submit,
    reject_if_maintenance,
    request_is_admin,
    set_maintenance_mode,
    set_worker_limits,
    validate_admin_request,
    worker_limits,
)
from server.auth import (
    auth_config,
    bearer_token,
    change_password,
    login_user,
    login_with_google,
    logout_user,
    register_user,
    validate_registration,
    request_password_reset,
    require_authenticated_user,
    reset_password,
    user_from_token,
    verify_email,
)
from server.jobs import (
    approve_job,
    cancel_job,
    confirm_boundary,
    create_job,
    delete_job_record,
    ensure_result_package_current,
    geojson_to_shp_zip,
    get_job,
    list_jobs,
    list_jobs_for_request,
    public_job_view,
    reject_job,
    require_job_access,
    request_owns_job,
)
from server import data_paths
from server.workers import (
    enqueue_pending_boundary_jobs,
    enqueue_pending_execution_jobs,
    ensure_boundary_worker_started,
    ensure_cleanup_started,
    ensure_hpc_monitor_started,
    ensure_worker_started,
    recover_interrupted_jobs,
    resume_transient_hpc_monitor_failures,
)
from server.admin import (
    admin_cleanup_caches,
    admin_cleanup_generated_files,
    admin_job_details,
    admin_overview,
    cleanup_admin_local_files,
    cleanup_admin_remote_files,
    delete_admin_job_records,
    retry_admin_job,
)


# Sent with every response. The page loads Google sign-in and map tiles from
# other origins, so the CSP only pins framing, base URI and plugins.
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"),
)
STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".geojson": "application/geo+json",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


def local_chelsa_ready_years() -> list[int]:
    """Years of the local CHELSA precipitation: the merged record, else every complete yearly file."""
    from hydroforcing.local_database import merged_record
    folder = Path(os.environ.get('HYDRO2GO_CHELSA_DIR') or preprocess_service.tp_database_dir() / 'Forcing/CHELSA_prec')
    try:
        merged = merged_record(folder)
    except (OSError, ValueError):
        merged = None
    if merged:
        return merged[1]['years']
    ready = []
    for record_path in folder.glob('CHELSA_prec_*.json'):
        try:
            record = json.loads(record_path.read_text())
            if (record.get('product') == 'chelsa_prec_v21'
                    and record_path.with_suffix('.nc').stat().st_size == record.get('bytes')):
                ready.append(int(record_path.stem.rsplit('_', 1)[1]))
        except (OSError, ValueError):
            continue
    return ready


class Handler(SimpleHTTPRequestHandler):
    server_version = "Hydro2Go/1.0"
    # True while answering HEAD: headers are sent, bodies are not.
    head_only = False
    headers_sent = False

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(HTTP_CLIENT_TIMEOUT_SECONDS)

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def end_headers(self) -> None:
        self.headers_sent = True
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def job_view(self, job: dict[str, Any]) -> dict[str, Any]:
        """Job as returned to the requester: administrators see everything,
        owners get the public view without server paths or HPC targets."""
        return job if request_is_admin(self) else public_job_view(job)

    def write_body(self, data: bytes) -> None:
        if not self.head_only:
            self.wfile.write(data)

    def send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(encoded)))
        self.end_headers()
        self.write_body(encoded)

    def send_compact_json(self, data: Any, max_age: int = 0) -> None:
        """Compact JSON, gzip when the client accepts it (map data such as glacier outlines)."""
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gzipped = len(encoded) > 1024 and "gzip" in (self.headers.get("accept-encoding") or "").lower()
        if gzipped:
            import gzip
            encoded = gzip.compress(encoded, compresslevel=6)
        self.send_response(HTTPStatus.OK)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("cache-control", f"public, max-age={max_age}" if max_age else "no-store")
        self.send_header("vary", "Accept-Encoding")
        if gzipped:
            self.send_header("content-encoding", "gzip")
        self.send_header("content-length", str(len(encoded)))
        self.end_headers()
        self.write_body(encoded)

    def send_error_json(self, exc: AppError) -> None:
        self.send_json({"error": exc.message, "details": exc.details}, exc.status)

    def dispatch(self, route: Any) -> None:
        """Run one route; errors become JSON responses instead of dropped connections."""
        self.headers_sent = False
        try:
            route()
        except AppError as exc:
            if self.headers_sent:
                self.close_connection = True
            else:
                self.send_error_json(exc)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True  # the client went away or stalled
        except Exception:
            sys.stderr.write(
                f"[{self.log_date_time_string()}] [unhandled_error] {self.command} {urlparse(self.path).path}\n"
                + traceback.format_exc()
            )
            if self.headers_sent:
                self.close_connection = True
            else:
                try:
                    self.send_json({"error": "Internal server error.", "details": {}}, HTTPStatus.INTERNAL_SERVER_ERROR)
                except OSError:
                    self.close_connection = True

    def do_GET(self) -> None:  # noqa: N802
        self.dispatch(self.route_get)

    def do_HEAD(self) -> None:  # noqa: N802
        # SimpleHTTPRequestHandler.do_HEAD would serve files from the working
        # directory; route HEAD exactly like GET and only drop the body.
        self.head_only = True
        try:
            self.dispatch(self.route_get)
        finally:
            self.head_only = False

    def do_POST(self) -> None:  # noqa: N802
        self.dispatch(self.route_post)

    def do_DELETE(self) -> None:  # noqa: N802
        self.dispatch(self.route_delete)

    def do_PUT(self) -> None:  # noqa: N802
        # The body is streamed by the route; whatever is left unread after an
        # error must not be parsed as the next request on this connection.
        self.close_connection = True
        self.dispatch(self.route_put)

    def owned_input_upload_job(self, path: str) -> tuple[str, str]:
        """(job id, kind) of /api/jobs/<id>/inputs/<kind>[/...] after the owner check."""
        parts = path.strip("/").split("/")
        job_id, kind = parts[2], parts[4]
        job = require_job_access(self, job_id)
        if not request_owns_job(self, job):
            raise AppError(HTTPStatus.FORBIDDEN, "Only the job owner can upload input data.")
        return job_id, kind

    def route_put(self) -> None:
        parsed = urlparse(self.path)
        if re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+", parsed.path):
            reject_if_maintenance("job_submit")
            job_id, kind = self.owned_input_upload_job(parsed.path)
            from services import user_data_upload
            filename = (parse_qs(parsed.query).get("filename") or [""])[0]
            job = user_data_upload.receive_upload(self, job_id, kind, filename)
            self.send_json({"job": self.job_view(job)}, HTTPStatus.ACCEPTED)
        elif re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+/sessions/[0-9a-f]{32}", parsed.path):
            # One part of a chunked upload.
            reject_if_maintenance("job_submit")
            job_id, kind = self.owned_input_upload_job(parsed.path)
            from services import user_data_upload
            offset = (parse_qs(parsed.query).get("offset") or [""])[0]
            result = user_data_upload.receive_part(self, job_id, kind, parsed.path.rsplit("/", 1)[-1], offset)
            if result.get("job") is not None:
                result["job"] = self.job_view(result["job"])
            self.send_json(result, HTTPStatus.ACCEPTED if result["complete"] else HTTPStatus.OK)
        else:
            raise AppError(HTTPStatus.NOT_FOUND, "Not found")

    def route_get(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+/sessions/[0-9a-f]{32}", path):
            job_id, kind = self.owned_input_upload_job(path)
            from services import user_data_upload
            self.send_json(user_data_upload.session_status(job_id, kind, path.rsplit("/", 1)[-1]))
        elif re.fullmatch(r"/api/jobs/[^/]+/inputs/window", path):
            job = require_job_access(self, path.split("/")[3])
            if not request_owns_job(self, job):
                raise AppError(HTTPStatus.FORBIDDEN, "Only the job owner can upload input data.")
            from services import user_data_upload
            self.send_json(user_data_upload.crop_window(job))
        elif path == "/":
            self.serve_static_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif path == "/health/live":
            self.send_json({"ok": True})
        elif path == "/health" and not health_details_allowed(self):
            # Public health endpoint: status only. Runtime configuration
            # (HPC paths, queues, auth settings) is for local ops/admins.
            self.send_json({
                "ok": True,
                "app": "hydro2go",
                "maintenance": maintenance_status(),
            })
        elif path == "/health":
            self.send_json({
                "ok": True,
                "app": "hydro2go",
                "boundary_mode": boundary_service.boundary_mode(),
                "preprocess_mode": preprocess_service.preprocess_mode(),
                "maintenance": maintenance_status(),
                "queues": {
                    "boundary_queue_size": BOUNDARY_QUEUE.qsize(),
                    "job_queue_size": JOB_QUEUE.qsize(),
                    **worker_limits(),
                    "worker_thread_cap": WORKER_THREAD_CAP,
                    "max_active_jobs_per_user": MAX_ACTIVE_JOBS_PER_USER,
                    "boundary_timeout_seconds": BOUNDARY_TIMEOUT_SECONDS,
                },
                "runtime_config": runtime_config.collect_runtime_config(),
                "package_templates": {
                    "download_refresh_enabled": True,
                    "launcher_templates": all((package_service.LAUNCHER_DIR / name).is_file()
                                              for name in ("hydro2go.py", "run-unix.sh", "Run-Windows.bat")),
                    "runtime_version": package_service.runtime_release()["version"],
                },
                "delineate_environment": boundary_service.check_delineate_environment()
                if boundary_service.boundary_mode() == "delineate"
                else None,
            })
        elif path == "/api/auth/me":
            user = user_from_token(bearer_token(self))
            self.send_json({"authenticated": bool(user), "user": user})
        elif path == "/api/model-parameters":
            from services import advanced_settings
            self.send_json({"parameters": advanced_settings.parameter_defaults()})
        elif path == "/api/temperature-sources":
            from hydroforcing.temperature_catalog import website_options
            self.send_json({"sources": website_options()})
        elif path == "/api/precipitation-sources":
            from hydroforcing.catalog import website_options
            from hydroforcing.availability import ranges
            sources = website_options()
            ready = local_chelsa_ready_years()
            for source in sources:
                if source.get('backend') == 'local':
                    source['local_ready_years'] = ranges(ready)
            self.send_json({"sources": sources})
        elif path == "/api/glaciers":
            # RGI v6 outlines for the target-glacier picker; public inventory data, like the source lists.
            from services import glacier_outlines
            self.send_compact_json(glacier_outlines.glacier_query(parse_qs(parsed.query)), max_age=86400)
        elif path == "/api/auth/config":
            self.send_json(auth_config())
        elif path == "/api/admin/jobs":
            validate_admin_request(self)
            self.send_json({"jobs": list_jobs()})
        elif path == "/api/admin/overview":
            validate_admin_request(self)
            self.send_json(admin_overview())
        elif path.startswith("/api/admin/jobs/") and path.endswith("/details"):
            validate_admin_request(self)
            job_id = path.split("/")[4]
            self.send_json(admin_job_details(job_id))
        elif path == "/api/admin/uploads":
            validate_admin_request(self)
            from services import user_data_upload
            self.send_json(user_data_upload.admin_list())
        elif path == "/api/admin/maintenance":
            validate_admin_request(self)
            self.send_json({"maintenance": maintenance_status()})
        elif path == "/api/jobs":
            jobs = list_jobs_for_request(self)
            self.send_json({"jobs": jobs if request_is_admin(self) else [public_job_view(job) for job in jobs]})
        elif path.startswith("/api/jobs/") and path.endswith("/download"):
            job_id = path.split("/")[3]
            require_job_access(self, job_id)
            self.serve_result_zip(job_id)
        elif path.startswith("/api/jobs/") and path.endswith("/geojson"):
            job_id = path.split("/")[3]
            job = require_job_access(self, job_id)
            self.serve_job_geojson(job)
        elif path.startswith("/api/jobs/") and path.endswith("/download-shp"):
            job_id = path.split("/")[3]
            job = require_job_access(self, job_id)
            self.serve_job_shp(job)
        elif path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            self.send_json({"job": self.job_view(require_job_access(self, job_id))})
        elif path.startswith("/public/previews/"):
            self.serve_public_preview(path)
        elif path.startswith("/static/"):
            rel = path.removeprefix("/static/")
            if rel.endswith("/"):
                rel = f"{rel}index.html"
            self.serve_static_file(STATIC_DIR / rel)
        else:
            raise AppError(HTTPStatus.NOT_FOUND, "Not found")

    def route_post(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        data = parse_json_body(self)
        if path == "/api/auth/register":
            reject_if_maintenance("register")
            # Validate first: only well-formed registrations count against the rate limit.
            validate_registration(data)
            rate_limit_auth(self, data, "register")
            self.send_json(register_user(data), HTTPStatus.CREATED)
        elif path == "/api/auth/login":
            rate_limit_auth(self, data, "login")
            self.send_json(login_user(data))
        elif path == "/api/auth/google":
            rate_limit_auth(self, data, "google")
            self.send_json(login_with_google(data))
        elif path == "/api/auth/logout":
            self.send_json(logout_user(bearer_token(self)))
        elif path == "/api/auth/verify-email":
            reject_if_maintenance("verify_email")
            rate_limit_auth(self, data, "verify_email")
            self.send_json(verify_email(data))
        elif path == "/api/auth/request-password-reset":
            reject_if_maintenance("password_reset")
            rate_limit_auth(self, data, "password_reset_request")
            self.send_json(request_password_reset(data), HTTPStatus.CREATED)
        elif path == "/api/auth/reset-password":
            reject_if_maintenance("password_reset")
            rate_limit_auth(self, data, "password_reset_confirm")
            self.send_json(reset_password(data))
        elif path == "/api/auth/change-password":
            user = require_authenticated_user(self)
            rate_limit_auth(self, {"email": user["email"]}, "password_change")
            self.send_json(change_password(data, user))
        elif path == "/api/jobs":
            reject_if_maintenance("job_submit")
            user = require_authenticated_user(self)
            rate_limit_job_submit(self, user)
            job = create_job(self, data)
            # Counted only now: a form rejected above (400/409) is not a submission.
            record_job_submit(self, user)
            self.send_json({"job": self.job_view(job)}, HTTPStatus.CREATED)
        elif path.startswith("/api/jobs/") and path.endswith("/upload-boundary"):
            job_id = path.split("/")[3]
            job = require_job_access(self, job_id)
            if not request_owns_job(self, job):
                raise AppError(HTTPStatus.FORBIDDEN, "Only the job owner can replace its boundary.")
            from services.user_boundary_service import replace_boundary
            self.send_json({"job": self.job_view(replace_boundary(job_id, data))})
        elif re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+/sessions", path):
            reject_if_maintenance("job_submit")
            job_id, kind = self.owned_input_upload_job(path)
            from services import user_data_upload
            item = user_data_upload.start_session(job_id, kind, str(data.get("filename") or ""), data.get("size"),
                                                  fingerprint=data.get("fingerprint") or "")
            self.send_json({"session": item.token, "offset": 0, "size": item.size,
                            "chunk_bytes": user_data_upload.chunk_bytes()}, HTTPStatus.CREATED)
        elif re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+/revalidate", path):
            reject_if_maintenance("job_submit")
            job_id, kind = self.owned_input_upload_job(path)
            from services import user_data_upload
            job, started = user_data_upload.request_revalidation(job_id, kind)
            if started:
                self.send_json({"job": self.job_view(job)}, HTTPStatus.ACCEPTED)
            else:  # valid for the current boundary: nothing is queued
                self.send_json({"job": self.job_view(job), "already_valid": True})
        elif path.startswith("/api/jobs/") and path.endswith("/confirm"):
            job_id = path.split("/")[3]
            require_job_access(self, job_id)
            self.send_json({"job": self.job_view(confirm_boundary(job_id, enqueue=True))})
        elif path.startswith("/api/jobs/") and path.endswith("/cancel"):
            # The owner stops a queued/running job or withdraws it from admin review.
            job_id = path.split("/")[3]
            job_record = require_job_access(self, job_id)
            if request_is_admin(self) and not request_owns_job(self, job_record):
                # An administrator stopping another user's job through the owner
                # endpoint is recorded as an administrator cancel, not as the owner's.
                job = cancel_job(job_id)
            else:
                job = cancel_job(job_id, "Cancelled by user.", status="user_cancelled")
            self.send_json({"job": self.job_view(job)})
        elif path == "/api/admin/jobs/delete":
            validate_admin_request(self)
            job_ids = data.get("job_ids")
            if not isinstance(job_ids, list):
                raise AppError(HTTPStatus.BAD_REQUEST, "No job records were selected.")
            self.send_json(delete_admin_job_records(job_ids))
        elif path == "/api/admin/cleanup-generated":
            validate_admin_request(self)
            scope = str(data.get("scope") or "expired").strip().lower()
            if scope not in {"expired", "all"}:
                raise AppError(HTTPStatus.BAD_REQUEST, "scope must be expired or all.")
            self.send_json(admin_cleanup_generated_files(scope=scope))
        elif path == "/api/admin/uploads/delete":
            validate_admin_request(self)
            from services import user_data_upload
            if data.get("job_id"):
                self.send_json(user_data_upload.admin_delete_job_uploads(str(data["job_id"])))
            else:
                self.send_json(user_data_upload.admin_delete_orphan(str(data.get("storage") or "")))
        elif path == "/api/admin/cleanup-caches":
            validate_admin_request(self)
            self.send_json(admin_cleanup_caches(data.get("targets")))
        elif path == "/api/admin/jobs/cleanup-local":
            validate_admin_request(self)
            self.send_json(cleanup_admin_local_files(data.get("job_ids")))
        elif path == "/api/admin/jobs/cleanup-remote":
            validate_admin_request(self)
            self.send_json(cleanup_admin_remote_files(data.get("job_ids")))
        elif path.startswith("/api/admin/jobs/") and path.endswith("/retry"):
            validate_admin_request(self)
            job_id = path.split("/")[4]
            self.send_json({"job": retry_admin_job(job_id)})
        elif path.startswith("/api/admin/jobs/") and path.endswith("/approve"):
            validate_admin_request(self)
            job_id = path.split("/")[4]
            enabled = data.get("smart_tune_enabled")
            if not isinstance(enabled, bool):
                raise AppError(HTTPStatus.BAD_REQUEST, "smart_tune_enabled must be a boolean.")
            self.send_json({"job": approve_job(job_id, enqueue=True, smart_tune_enabled=enabled)})
        elif path.startswith("/api/admin/jobs/") and path.endswith("/reject"):
            validate_admin_request(self)
            job_id = path.split("/")[4]
            reason = str(data.get("reason", "")).strip()
            if not reason:
                raise AppError(HTTPStatus.BAD_REQUEST, "Reject reason is required.")
            self.send_json({"job": reject_job(job_id, reason)})
        elif path.startswith("/api/admin/jobs/") and path.endswith("/cancel"):
            validate_admin_request(self)
            job_id = path.split("/")[4]
            reason = str(data.get("reason", "")).strip() or "Cancelled by administrator."
            self.send_json({"job": cancel_job(job_id, reason)})
        elif path == "/api/admin/maintenance":
            validate_admin_request(self)
            self.send_json({"maintenance": set_maintenance_mode(bool(data.get("enabled", False)))})
        elif path == "/api/admin/worker-limits":
            validate_admin_request(self)
            self.send_json({"maintenance": set_worker_limits(data)})
        else:
            raise AppError(HTTPStatus.NOT_FOUND, "Not found")

    def route_delete(self) -> None:
        path = urlparse(self.path).path
        if re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+", path):
            reject_if_maintenance("job_submit")
            job_id, kind = self.owned_input_upload_job(path)
            from services import user_data_upload
            self.send_json({"job": self.job_view(user_data_upload.delete_upload(job_id, kind))})
        elif re.fullmatch(r"/api/jobs/[^/]+/inputs/[a-z]+/sessions/[0-9a-f]{32}", path):
            job_id, kind = self.owned_input_upload_job(path)
            from services import user_data_upload
            user_data_upload.cancel_upload(job_id, kind, path.rsplit("/", 1)[-1])
            self.send_json({"job": self.job_view(get_job(job_id))})
        elif path.startswith("/api/jobs/"):
            job_id = path.rsplit("/", 1)[-1]
            self.send_json(delete_job_record(self, job_id))
        else:
            raise AppError(HTTPStatus.NOT_FOUND, "Not found")

    def serve_static_file(self, path: Path, content_type: str | None = None) -> None:
        target = path.resolve()
        if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR / "index.html":
            raise AppError(HTTPStatus.FORBIDDEN, "Forbidden")
        if not target.is_file():
            raise AppError(HTTPStatus.NOT_FOUND, "Static file not found")
        if content_type is None:
            content_type = STATIC_CONTENT_TYPES.get(target.suffix.lower())
            if content_type is None:
                guessed, _ = mimetypes.guess_type(target.name)
                content_type = guessed or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.write_body(data)

    def serve_job_geojson(self, job: dict[str, Any]) -> None:
        storage_name = job_storage_name(job)
        geojson_path = (JOBS_DIR / storage_name / "boundary" / f"{storage_name}.geojson").resolve()
        if JOBS_DIR.resolve() not in geojson_path.parents or not geojson_path.is_file():
            raise AppError(HTTPStatus.NOT_FOUND, "Boundary GeoJSON not found.")
        data = geojson_path.read_bytes()
        try:
            geojson = json.loads(data)
        except ValueError:
            geojson = None
        # The browser checks a map edit against the outlet the server keeps for it.
        reviewed = user_boundary_service.with_reviewed_outlet(
            geojson, geojson_path.parent, storage_name, job.get("basin_area_km2"))
        if reviewed is not geojson:
            data = json.dumps(reviewed, ensure_ascii=False).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("content-type", "application/geo+json")
        self.send_header("content-length", str(len(data)))
        self.send_header("cache-control", "no-cache")
        self.end_headers()
        self.write_body(data)

    def serve_job_shp(self, job: dict[str, Any]) -> None:
        job_name = job["job_name"]
        storage_name = job_storage_name(job)
        geojson_path = (JOBS_DIR / storage_name / "boundary" / f"{storage_name}.geojson").resolve()
        if JOBS_DIR.resolve() not in geojson_path.parents or not geojson_path.is_file():
            raise AppError(HTTPStatus.NOT_FOUND, "Boundary GeoJSON not found.")
        zip_bytes = geojson_to_shp_zip(geojson_path, job_name)
        self.send_response(HTTPStatus.OK)
        self.send_header("content-type", "application/zip")
        self.send_header("content-disposition", f'attachment; filename="{job_name}_boundary.zip"')
        self.send_header("content-length", str(len(zip_bytes)))
        self.end_headers()
        self.write_body(zip_bytes)

    def serve_public_preview(self, path: str) -> None:
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[0:2] != ["public", "previews"] or parts[3] != "basin_boundary_preview.png":
            raise AppError(HTTPStatus.NOT_FOUND, "Preview not found")
        token = parts[2]
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,64}", token):
            raise AppError(HTTPStatus.NOT_FOUND, "Preview not found")
        preview_path = (PUBLIC_PREVIEW_DIR / token / "basin_boundary_preview.png").resolve()
        if PUBLIC_PREVIEW_DIR.resolve() not in preview_path.parents or not preview_path.is_file():
            raise AppError(HTTPStatus.NOT_FOUND, "Preview not found")
        data = preview_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("content-type", "image/png")
        self.send_header("cache-control", "public, max-age=300")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.write_body(data)

    def serve_result_zip(self, job_id: str) -> None:
        job = get_job(job_id)
        raw_path = job.get("result_zip_path")
        if not raw_path:
            raise AppError(HTTPStatus.NOT_FOUND, "Result package is not available yet.")
        result_path = Path(raw_path).resolve()
        if RESULTS_DIR.resolve() not in result_path.parents or not result_path.is_file():
            raise AppError(HTTPStatus.NOT_FOUND, "Result package was not found.")
        result_path = ensure_result_package_current(job, result_path).resolve()
        filename = result_path.name
        with result_path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            size = stat.st_size
            # Packages are replaced atomically. Pin all range requests to this
            # file version so a rebuild can never splice two ZIPs together.
            etag = f'"{stat.st_ino:x}-{stat.st_mtime_ns:x}-{stat.st_ctime_ns:x}-{size:x}"'
            if self.headers.get("If-Match") not in (None, "*", etag):
                raise AppError(HTTPStatus.PRECONDITION_FAILED, "Result package changed. Restart the download.")
            start, end = 0, size - 1
            status = HTTPStatus.OK
            range_header = self.headers.get("Range") if not self.head_only else None
            if range_header and self.headers.get("If-Range") in (None, etag):
                match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", range_header.strip())
                valid = bool(match and any(match.groups()) and size)
                if valid:
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(int(last), size - 1) if last else size - 1
                        valid = start <= end and start < size
                    else:
                        suffix = int(last)
                        valid = suffix > 0
                        start = max(0, size - suffix)
                if not valid:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("content-range", f"bytes */{size}")
                    self.send_header("content-length", "0")
                    self.send_header("cache-control", "private, no-store")
                    self.end_headers()
                    return
                status = HTTPStatus.PARTIAL_CONTENT
            length = max(0, end - start + 1)
            self.send_response(status)
            self.send_header("content-type", "application/zip")
            self.send_header("content-disposition", f'attachment; filename="{filename}"')
            self.send_header("content-length", str(length))
            self.send_header("accept-ranges", "bytes")
            self.send_header("etag", etag)
            self.send_header("cache-control", "private, no-store")
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("content-range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if not self.head_only:
                stream.seek(start)
                remaining = length
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)


class Hydro2GoHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 64


def acquire_instance_lock(path: Path) -> Any:
    """Exclusive, non-blocking lock on ``path``; the open handle, or None when held elsewhere.

    The lock belongs to the open file and is released when the process exits,
    also after a crash. flock on POSIX (Linux, macOS, WSL), msvcrt on Windows.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()}\n")
    handle.flush()
    return handle


INSTANCE_LOCK: Any = None


def main(argv: list[str] | None = None) -> int:
    global INSTANCE_LOCK
    parser = argparse.ArgumentParser(description="Run the Hydro2Go website.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    # One server per data directory: startup recovery re-queues jobs that were
    # "processing", which is only right when no other instance is running them.
    lock_path = DATA_DIR / "server.lock"
    sync_warning = data_paths.cloud_sync_warning(DATA_DIR)
    if sync_warning:
        sys.stderr.write(f"WARNING: {sync_warning}\n")
    INSTANCE_LOCK = acquire_instance_lock(lock_path)
    if INSTANCE_LOCK is None:
        sys.stderr.write(f"Another Hydro2Go server is already running with this data directory ({lock_path}).\n")
        return 1
    # Bind before any recovery or worker starts, so a port conflict stops here.
    try:
        server = Hydro2GoHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        sys.stderr.write(f"Cannot listen on {args.host}:{args.port}: {exc}\n")
        INSTANCE_LOCK.close()
        INSTANCE_LOCK = None
        return 1
    init_db()
    # Uploads of an earlier server process: clear their locks, kill their validators, remove staging.
    try:
        from services import user_data_upload
        recovered = user_data_upload.recover_uploads(startup=True)
        if any(recovered.values()):
            print(f"Upload recovery: {recovered}")
    except Exception as exc:  # pragma: no cover
        sys.stderr.write(f"[upload_recovery_error] {exc}\n")
    ensure_boundary_worker_started()
    enqueue_pending_boundary_jobs()
    ensure_worker_started()
    recover_interrupted_jobs()
    enqueue_pending_execution_jobs()
    ensure_hpc_monitor_started()
    resume_transient_hpc_monitor_failures()
    ensure_cleanup_started()
    print(f"Hydro2Go website: http://{args.host}:{server.server_port}/")
    print(f"Data directory: {DATA_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        server.server_close()
    return 0
