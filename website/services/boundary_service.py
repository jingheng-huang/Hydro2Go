"""Basin boundary of a job: a synthetic preview (prototype mode) or build_hydromodel.py (delineate mode)."""

from __future__ import annotations

import csv
from services import advanced_settings
from services import delineation_settings
from services import boundary_review
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from server import data_paths
from server.env_loader import env_int
from server import process_control


REPO_ROOT = Path(__file__).resolve().parents[2]
WEBSITE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JOBS_DIR = data_paths.jobs_dir(WEBSITE_ROOT)
DEFAULT_PUBLIC_PREVIEW_DIR = data_paths.public_previews_dir(WEBSITE_ROOT)
DELINEATE_REQUIRED_MODULES = ("geopandas", "pandas", "shapely", "pyproj", "sigfig", "jinja2")
# Running delineation subprocesses by job id (cancel_job stops them), and the
# same bookkeeping hook as preprocess_service.PROCESS_HOOK so a restarted server
# can stop a delineation that outlived a crash.
ACTIVE_PROCESSES: dict[str, subprocess.Popen[Any]] = {}
ACTIVE_LOCK = threading.Lock()
PROCESS_HOOK = None


def _report_process(job_id: str, process: subprocess.Popen[Any] | None, command: list[str] | None = None) -> None:
    hook = PROCESS_HOOK
    if hook is None or not job_id:
        return
    info = None
    if process is not None:
        info = {
            "pid": process.pid,
            "pgid": process_control.process_group_id(process),
            "command": [str(part) for part in (command or [])],
            "host": socket.gethostname(),
            "started_at": int(time.time()),
            "ownership_token": process_control.process_ownership_token(process),
            "cwd": str(REPO_ROOT),
        }
    try:
        hook(job_id, info)
    except Exception as exc:  # bookkeeping must not fail the delineation
        sys.stderr.write(f"[boundary_process_hook_error] {job_id}: {exc}\n")


def cancel_job(job_id: str) -> bool:
    """Stop the running delineation of ``job_id`` with its child processes."""
    with ACTIVE_LOCK:
        process = ACTIVE_PROCESSES.get(job_id)
    if process is None:
        return False
    return process_control.stop_process_tree(process)


class BoundaryGenerationError(RuntimeError):
    """Error suitable for returning to the website API."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass
class BoundaryRequest:
    job_id: str
    job_name: str
    share_token: str
    model_resolution_100m: float
    outlet_longitude: float
    outlet_latitude: float
    simulation_start_year: int
    simulation_end_year: int
    public_preview_url: str
    delineation: dict | None = None
    small_basin_delineation: str = "merit"


@dataclass
class BoundaryResult:
    basin_area_km2: float
    estimated_grid_cells: float
    public_preview_path: str
    local_preview_path: str
    job_dir: str
    boundary_dir: str
    mode: str
    log_path: str
    # Boundary cache use (src/funcs/boundary_cache.py): "exact" (same outlet input), "outlet"
    # (same snapped outlet) or "" (delineated).
    cache: str = ""
    elapsed_seconds: float | None = None


def now_ts() -> int:
    return int(time.time())


def boundary_mode() -> str:
    return os.environ.get("HYDRO2GO_BOUNDARY_MODE", "prototype").strip().lower() or "prototype"


def boundary_timeout_seconds() -> int:
    """Delineation time limit [s]: HYDRO2GO_BOUNDARY_TIMEOUT_SECONDS, default 8 minutes."""
    return max(1, env_int("HYDRO2GO_BOUNDARY_TIMEOUT_SECONDS", 8 * 60))


def boundary_timeout_message(timeout_seconds: int | None = None) -> str:
    minutes = (timeout_seconds or boundary_timeout_seconds()) / 60
    minutes_text = f"{int(minutes)}" if float(minutes).is_integer() else f"{minutes:.1f}"
    return (
        f"Boundary generation exceeded the {minutes_text} minute limit. The basin is likely too "
        "large for current resources. Contact the administrator for special needs."
    )


def delineate_python() -> str:
    return os.environ.get("HYDRO2GO_DELINEATE_PYTHON", sys.executable).strip() or sys.executable


def check_delineate_environment(python_bin: str | None = None) -> dict[str, Any]:
    """Return dependency readiness for running build_hydromodel.py."""
    python_bin = python_bin or delineate_python()
    probe = (
        "import importlib.util, json; "
        f"mods={list(DELINEATE_REQUIRED_MODULES)!r}; "
        "print(json.dumps({m: bool(importlib.util.find_spec(m)) for m in mods}))"
    )
    try:
        completed = subprocess.run(
            [python_bin, "-c", probe],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError as exc:
        return {
            "ok": False,
            "python": python_bin,
            "missing": list(DELINEATE_REQUIRED_MODULES),
            "error": str(exc),
        }
    if completed.returncode != 0:
        return {
            "ok": False,
            "python": python_bin,
            "missing": list(DELINEATE_REQUIRED_MODULES),
            "error": completed.stderr.strip() or completed.stdout.strip(),
        }
    try:
        modules = json.loads(completed.stdout.strip())
    except json.JSONDecodeError:
        return {
            "ok": False,
            "python": python_bin,
            "missing": list(DELINEATE_REQUIRED_MODULES),
            "error": completed.stdout.strip() or "Unable to parse dependency probe output.",
        }
    missing = [name for name, present in modules.items() if not present]
    return {
        "ok": not missing,
        "python": python_bin,
        "modules": modules,
        "missing": missing,
    }


def prototype_basin_area_km2(request: BoundaryRequest) -> float:
    """PROTOTYPE ONLY (HYDRO2GO_BOUNDARY_MODE=prototype): a synthetic area, not a delineation."""
    span_years = request.simulation_end_year - request.simulation_start_year + 1
    coord_signal = abs(request.outlet_latitude) * 22.0 + abs(request.outlet_longitude) * 8.0
    area = 900.0 + coord_signal + span_years * 180.0
    return round(max(100.0, min(area, 60000.0)), 2)


def estimated_grid_cells(area_km2: float, resolution_100m: float) -> float:
    resolution_km = resolution_100m * 0.1
    return round(area_km2 / (resolution_km * resolution_km), 2)


def _fonts():
    try:
        return (
            ImageFont.truetype("DejaVuSans-Bold.ttf", 34),
            ImageFont.truetype("DejaVuSans.ttf", 24),
            ImageFont.truetype("DejaVuSans.ttf", 18),
        )
    except OSError:
        return None, None, None


def _prototype_polygon(request: BoundaryRequest, width: int, height: int) -> list[tuple[float, float]]:
    seed = (
        sum(ord(c) for c in request.job_name)
        + int(abs(request.outlet_longitude * 10))
        + int(abs(request.outlet_latitude * 10))
    )
    cx, cy = width // 2, height // 2
    radius_x = 210 + seed % 90
    radius_y = 160 + (seed // 3) % 100
    points = []
    for idx in range(22):
        angle = (math.pi * 2 * idx) / 22.0
        wobble = 0.78 + 0.22 * math.sin(angle * 3 + seed)
        x = cx + math.cos(angle) * radius_x * wobble
        y = cy + math.sin(angle) * radius_y * (1.05 - 0.18 * math.cos(angle * 2 + seed))
        points.append((x, y))
    return points


def make_preview_image(
    path: Path,
    request: BoundaryRequest,
    area_km2: float,
    grid_cells: float,
    geojson_path: Path | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = 1200, 900
    img = Image.new("RGB", (width, height), "#eef3f1")
    draw = ImageDraw.Draw(img)
    font_title, font_body, font_small = _fonts()

    draw.rectangle((70, 70, width - 70, height - 70), outline="#b9c5c0", width=2)
    for gx in range(120, width - 100, 120):
        draw.line((gx, 75, gx, height - 75), fill="#d9e0dd", width=1)
    for gy in range(120, height - 100, 120):
        draw.line((75, gy, width - 75, gy), fill="#d9e0dd", width=1)

    if geojson_path is not None:
        data = json.loads(geojson_path.read_text(encoding="utf-8"))
        geometries = ([feature.get("geometry") for feature in data.get("features", [])]
                      if data.get("type") == "FeatureCollection" else
                      [data.get("geometry")] if data.get("type") == "Feature" else [data])
        polygons = []
        for geometry in geometries:
            if not geometry:
                continue
            if geometry.get("type") == "Polygon":
                polygons.append(geometry["coordinates"])
            elif geometry.get("type") == "MultiPolygon":
                polygons.extend(geometry["coordinates"])
        if not polygons or any(not rings or any(len(ring) < 4 for ring in rings) for rings in polygons):
            raise ValueError("Boundary preview requires polygon geometry.")
        points = [(float(p[0]), float(p[1])) for rings in polygons for ring in rings for p in ring]
        outlet = (request.outlet_longitude, request.outlet_latitude)
        if not all(math.isfinite(v) for point in points + [outlet] for v in point):
            raise ValueError("Boundary preview coordinates must be finite.")
        # Include the actual input point, even if it is outside the catchment.
        # A local equirectangular scale preserves approximate ground aspect.
        cos_lat = max(1e-6, math.cos(math.radians(request.outlet_latitude)))
        xs = [x * cos_lat for x, y in points + [outlet]]
        ys = [y for x, y in points + [outlet]]
        span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
        if span_x <= 0 or span_y <= 0:
            raise ValueError("Boundary preview requires a nonzero polygon extent.")
        scale = min((width - 300) / span_x, (height - 400) / span_y)
        mid_x, mid_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        def pixel(point):
            return (width / 2 + (float(point[0]) * cos_lat - mid_x) * scale,
                    height / 2 - (float(point[1]) - mid_y) * scale)
        for rings in polygons:
            draw.polygon([pixel(p) for p in rings[0]], fill="#cfe6d8", outline="#116149")
            for ring in rings[1:]:
                draw.polygon([pixel(p) for p in ring], fill="#eef3f1", outline="#116149")
        cx, cy = pixel(outlet)
        marker_label = "Input outlet"
    else:
        polygon = _prototype_polygon(request, width, height)
        draw.polygon(polygon, fill="#cfe6d8", outline="#116149")
        cx = sum(p[0] for p in polygon) / len(polygon)
        cy = sum(p[1] for p in polygon) / len(polygon)
        marker_label = "Illustrative marker (prototype)"
    draw.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill="#d84b36", outline="#7f1d12", width=2)
    draw.text((90, height - 150), marker_label, fill="#7f1d12", font=font_small)

    title = f"{request.job_name} basin boundary preview"
    subtitle = (
        f"Outlet: {request.outlet_latitude:.4f}, {request.outlet_longitude:.4f} | "
        f"Area: {area_km2:,.0f} km2 | Grid cells: {grid_cells:,.0f}"
    )
    footer = "Low-resolution public preview. No user data or local paths are included."
    draw.text((90, 95), title, fill="#173832", font=font_title)
    draw.text((90, 142), subtitle, fill="#36514b", font=font_body)
    draw.text((90, height - 105), footer, fill="#5c6c67", font=font_small)
    draw.line((width - 270, height - 130, width - 110, height - 130), fill="#1f4038", width=5)
    draw.text((width - 265, height - 122), "approx. boundary", fill="#1f4038", font=font_small)
    img.save(path, format="PNG", optimize=True)


def _write_shared_artifacts(
    request: BoundaryRequest,
    area_km2: float,
    grid_cells: float,
    mode: str,
    jobs_dir: Path,
    public_preview_dir: Path,
    geojson_path: Path | None = None,
) -> BoundaryResult:
    job_dir = jobs_dir / request.job_name
    boundary_dir = job_dir / "boundary"
    map_dir = boundary_dir / "map"
    local_preview_dir = boundary_dir / "public_preview"
    log_dir = job_dir / "logs"
    metadata_dir = job_dir / "metadata"
    for path in (boundary_dir, map_dir, local_preview_dir, log_dir, metadata_dir):
        path.mkdir(parents=True, exist_ok=True)

    if mode != "prototype" and (geojson_path is None or not geojson_path.is_file()):
        raise BoundaryGenerationError(
            "Delineation produced no boundary geometry; a preview cannot be generated.",
            {"reason": "missing_boundary_geometry", "boundary_dir": str(boundary_dir)},
        )
    # Real outputs contain the selected outlet, snap distance and method.
    # Keep the delineator's evidence intact; only synthesize prototype tables.
    if mode == "prototype":
        (boundary_dir / "outlet.csv").write_text(
            "id,lat,lng,model_res,ys,ye\n"
            f"{request.job_name},{request.outlet_latitude},{request.outlet_longitude},"
            f"{int(round(request.model_resolution_100m * 100))},{request.simulation_start_year},{request.simulation_end_year}\n",
            encoding="utf-8",
        )
        (boundary_dir / "OUTPUT.csv").write_text(
            "id,result,lat,lng,area_calc\n"
            f"{request.job_name},{mode},{request.outlet_latitude},{request.outlet_longitude},{area_km2}\n",
            encoding="utf-8",
        )
    (map_dir / "_viewer.html").write_text(
        f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{request.job_name} preview</title></head>
<body><h1>{request.job_name}</h1><p>{mode} HTML preview.</p>
<img src="../public_preview/basin_boundary_preview.png" style="max-width:100%;height:auto" alt="Basin preview">
</body></html>
""",
        encoding="utf-8",
    )

    public_preview_path = public_preview_dir / request.share_token / "basin_boundary_preview.png"
    local_preview_path = local_preview_dir / "basin_boundary_preview.png"
    make_preview_image(public_preview_path, request, area_km2, grid_cells, geojson_path=geojson_path)
    make_preview_image(local_preview_path, request, area_km2, grid_cells, geojson_path=geojson_path)

    metadata = {
        "job_id": request.job_id,
        "job_name": request.job_name,
        "share_token": request.share_token,
        "mode": mode,
        "basin_area_km2": area_km2,
        "estimated_grid_cells": grid_cells,
        "public_preview_url": request.public_preview_url,
        "created_at": now_ts(),
    }
    metadata_text = json.dumps(metadata, indent=2, ensure_ascii=False)
    (local_preview_dir / "preview_metadata.json").write_text(metadata_text, encoding="utf-8")
    (metadata_dir / "job_metadata.json").write_text(metadata_text, encoding="utf-8")
    log_path = log_dir / "boundary.log"
    if not log_path.exists():
        log_path.write_text(f"{mode} boundary generation completed.\n", encoding="utf-8")

    return BoundaryResult(
        basin_area_km2=area_km2,
        estimated_grid_cells=grid_cells,
        public_preview_path=str(public_preview_path),
        local_preview_path=str(local_preview_path),
        job_dir=str(job_dir),
        boundary_dir=str(boundary_dir),
        mode=mode,
        log_path=str(log_path),
    )


def _write_prototype_geojson(request: BoundaryRequest, boundary_dir: Path, area_km2: float) -> Path:
    """Write a rectangular GeoJSON polygon centred on the outlet for prototype mode."""
    import math as _math
    import json as _json
    side_km = _math.sqrt(max(area_km2, 1.0)) / 2.0
    cos_lat = _math.cos(_math.radians(request.outlet_latitude)) or 1e-6
    dlon = side_km / (111.0 * cos_lat)
    dlat = side_km / 111.0
    lon0, lat0 = request.outlet_longitude, request.outlet_latitude
    ring = [
        [round(lon0 - dlon, 6), round(lat0 - dlat, 6)],
        [round(lon0 + dlon, 6), round(lat0 - dlat, 6)],
        [round(lon0 + dlon, 6), round(lat0 + dlat, 6)],
        [round(lon0 - dlon, 6), round(lat0 + dlat, 6)],
        [round(lon0 - dlon, 6), round(lat0 - dlat, 6)],
    ]
    fc = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"id": request.job_name, "source": "website_prototype"},
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        }],
    }
    geojson_path = boundary_dir / f"{request.job_name}.geojson"
    boundary_dir.mkdir(parents=True, exist_ok=True)
    geojson_path.write_text(_json.dumps(fc, indent=2, ensure_ascii=False), encoding="utf-8")
    return geojson_path


def generate_prototype_boundary(
    request: BoundaryRequest,
    jobs_dir: Path = DEFAULT_JOBS_DIR,
    public_preview_dir: Path = DEFAULT_PUBLIC_PREVIEW_DIR,
) -> BoundaryResult:
    area_km2 = prototype_basin_area_km2(request)
    grid_cells = estimated_grid_cells(area_km2, request.model_resolution_100m)
    boundary_dir = jobs_dir / request.job_name / "boundary"
    geojson_path = _write_prototype_geojson(request, boundary_dir, area_km2)
    return _write_shared_artifacts(
        request, area_km2, grid_cells, "prototype", jobs_dir, public_preview_dir,
        geojson_path=geojson_path,
    )


def _template_config_path() -> Path:
    configured = os.environ.get("HYDRO2GO_DELINEATE_CONFIG_TEMPLATE", "").strip()
    configured_path = Path(configured).expanduser().resolve() if configured else None
    if configured_path and configured_path.is_file():
        return configured_path
    # Website defaults, not the repository hydromodel_config.py.
    candidates = [
        WEBSITE_ROOT / "services" / "website_build_config.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    checked = [str(path) for path in ([configured_path] if configured_path else []) + candidates]
    raise FileNotFoundError("No delineate config template found. Checked: " + ", ".join(checked))


def boundary_cache_lines(report_path: Path) -> str:
    """BOUNDARY_CACHE_* build settings of a boundary job; '' when the cache is switched off."""
    # Edited and uploaded boundaries (user_boundary_service) never use these lines; the build refuses the
    # cache for other outlet tables, a saved network or a DEM inside the job folder.
    if not data_paths.boundary_cache_enabled():
        return ""
    return (f"BOUNDARY_CACHE_DIR = {str(data_paths.boundary_cache_dir())!r}\n"
            f"BOUNDARY_CACHE_REPORT = {str(report_path)!r}\n")


def _write_delineate_config(template: Path, output_config: Path, request: BoundaryRequest, boundary_dir: Path,
                            cache_lines: str = "") -> None:
    text = template.read_text(encoding="utf-8")
    map_dir = boundary_dir / "map"
    outlet_csv = boundary_dir / "outlet.csv"
    # Absolute database roots and every path built from them (shared with preprocess_service).
    database_block = data_paths.database_override_block(template, REPO_ROOT)
    override = f'''

# ---- Website boundary-only overrides ----
OUTLETS_CSV = {str(outlet_csv)!r}
OUTPUT_DIR = {str(boundary_dir)!r}
MAP_FOLDER = {str(map_dir)!r}
OUTPUT_EXT = "geojson"
OUTPUT_CSV = True
MAKE_MAP = True
MAP_RIVERS = True
CALC_GEE_STATS = False
CALC_LOCAL_GMB = False
{database_block}PICKLE_DIR = {data_paths.basin_pickle_dir()!r}
PLOTS = False
VERBOSE = True
'''
    if delineation_settings.normalize(request.delineation):
        override += "\nHIGH_RES = True\n"
    override += "\n" + advanced_settings.small_basin_config_lines(request.small_basin_delineation)
    if cache_lines:
        override += "\n" + cache_lines
    output_config.write_text(text + override, encoding="utf-8")


def _read_area_from_output_csv(path: Path) -> float | None:
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw = row.get("area_calc") or row.get("area")
            if raw:
                try:
                    return float(str(raw).replace(",", ""))
                except ValueError:
                    return None
    return None


def _local_delineation_failure(boundary_dir: Path, name: str):
    path = boundary_dir / f'{name}.delineation.json'
    if not path.is_file():
        return None
    diagnostic = json.loads(path.read_text(encoding='utf-8'))
    if diagnostic.get('accepted') is not False or (diagnostic.get('method') not in {'glacier_target', 'upstream_points'}
                                                  and not diagnostic.get('requires_boundary_correction')):
        return None
    attempts = (diagnostic.get('failure_diagnostics') or {}).get('attempts') or []
    last = attempts[-1] if attempts else {}
    required = last.get('required_target_fraction', (diagnostic.get('request') or {}).get('minimum_fraction'))
    maximum = last.get('maximum_fraction_within_cap', last.get('max_target_fraction_proxy'))
    radius = (diagnostic.get('request') or {}).get('search_radius_m')
    if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (required, maximum, radius)):
        message = (f'Glacier boundary coverage requirement was not met: required {required:.1%}, '
                   f'maximum approximately {maximum:.1%} within {radius:g} m. Review the outlet or upload a boundary.')
    else:
        reason = str(last.get('reason') or diagnostic.get('reason') or 'Constraints were not met.')[:300]
        message = 'Boundary delineation failed: ' + reason + ' Review the outlet or upload a boundary.'
    return message, diagnostic


def generate_delineate_boundary(
    request: BoundaryRequest,
    jobs_dir: Path = DEFAULT_JOBS_DIR,
    public_preview_dir: Path = DEFAULT_PUBLIC_PREVIEW_DIR,
) -> BoundaryResult:
    started = time.monotonic()
    env_status = check_delineate_environment()
    if not env_status["ok"]:
        raise BoundaryGenerationError(
            "The selected Python environment cannot run build_hydromodel.py. "
            "Set HYDRO2GO_DELINEATE_PYTHON to the Python executable from the hydro2go environment.",
            env_status,
        )

    job_dir = jobs_dir / request.job_name
    boundary_dir = job_dir / "boundary"
    config_dir = job_dir / "config"
    log_dir = job_dir / "logs"
    for path in (boundary_dir, config_dir, log_dir):
        path.mkdir(parents=True, exist_ok=True)

    # Both preview and model build serialize the same persisted constraints.
    delineation = delineation_settings.normalize(request.delineation)
    with (boundary_dir / "outlet.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "lat", "lng", "model_res", "ys", "ye", *(delineation_settings.COLUMNS if delineation else ())])
        writer.writerow([
            request.job_name, request.outlet_latitude, request.outlet_longitude,
            int(round(request.model_resolution_100m * 100)), request.simulation_start_year,
            request.simulation_end_year, *(delineation_settings.csv_values(delineation) if delineation else ()),
        ])

    config_path = config_dir / "boundary_config.py"
    cache_report = log_dir / "boundary_cache.json"
    cache_report.unlink(missing_ok=True)
    _write_delineate_config(_template_config_path(), config_path, request, boundary_dir,
                            boundary_cache_lines(cache_report))
    log_path = log_dir / "boundary.log"
    command = [
        env_status["python"],
        str(REPO_ROOT / "build_hydromodel.py"),
        str(config_path),
        "--boundary-only",
        "--skip-scf",
        "--skip-gmb",
    ]
    timeout = boundary_timeout_seconds()
    job_id = str(request.job_id or "")
    # Output goes straight to the log (visible while it runs); the process
    # leads its own group so cancel/crash recovery can stop its whole tree.
    with log_path.open("wb") as log_handle:
        log_handle.write(("$ " + " ".join(command) + "\n\n").encode("utf-8"))
        log_handle.flush()
        process = process_control.start_process(
            command,
            cwd=str(REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            # Unbuffered Python output keeps the log lines in order.
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        with ACTIVE_LOCK:
            ACTIVE_PROCESSES[job_id] = process
        _report_process(job_id, process, command)
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            process_control.stop_process_tree(process)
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
            raise BoundaryGenerationError(
                "The boundary process group could not be confirmed stopped; retry is blocked until it ends.",
                {"reason": "build_process_unconfirmed", "log_path": str(log_path),
                 "command": command, "returncode": process.returncode, "timed_out": timed_out},
            )
        if timed_out:
            log_handle.write(f"\nBoundary generation exceeded {timeout} seconds.\n".encode("utf-8"))
    if timed_out:
        raise BoundaryGenerationError(
            boundary_timeout_message(timeout),
            {
                "reason": "boundary_timeout",
                "timeout_seconds": timeout,
                "log_path": str(log_path),
                "command": command,
            },
        )
    completed = subprocess.CompletedProcess(command, int(process.returncode))
    if completed.returncode != 0:
        raise BoundaryGenerationError(
            # A readable reason for the job owner; the log path stays in the details (administrators).
            process_control.failure_message("build_hydromodel.py", completed.returncode, log_path),
            {
                "log_path": str(log_path),
                "reason": "build_failed",
                "failure_reason": process_control.failure_reason_from_log(log_path),
                "command": command,
                "returncode": completed.returncode,
            },
        )

    local_failure = _local_delineation_failure(boundary_dir, request.job_name)
    if local_failure:
        message, diagnostic = local_failure
        raise BoundaryGenerationError(message, {'reason': 'local_delineation_failed',
                                                 'diagnostic': diagnostic, 'log_path': str(log_path)})
    area_km2 = _read_area_from_output_csv(boundary_dir / "OUTPUT.csv")
    if area_km2 is None:
        raise BoundaryGenerationError(
            "Delineation finished but OUTPUT.csv has no area_calc for the basin.",
            {"output_csv": str(boundary_dir / "OUTPUT.csv")},
        )
    grid_cells = estimated_grid_cells(area_km2, request.model_resolution_100m)
    geojson_path = boundary_dir / f"{request.job_name}.geojson"
    boundary_review.attach_review(geojson_path)
    result = _write_shared_artifacts(
        request,
        round(area_km2, 2),
        grid_cells,
        "delineate",
        jobs_dir,
        public_preview_dir,
        geojson_path=geojson_path,
    )
    result.cache = _cache_outcome(cache_report)
    result.elapsed_seconds = round(time.monotonic() - started, 2)
    how = {"exact": "boundary from cache (same outlet input)",
           "outlet": "boundary from cache (same snapped outlet)"}.get(result.cache, "delineated")
    sys.stderr.write(f"[boundary] job {request.job_id or request.job_name}: {how} in {result.elapsed_seconds:.2f} s\n")
    return result


def _cache_outcome(report_path: Path) -> str:
    """exact, outlet or '' from the boundary cache report of the build (logs/boundary_cache.json)."""
    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if report.get("exact") == "hit":
        return "exact"
    if report.get("outlet") == "hit":
        return "outlet"
    return ""


def generate_boundary(
    request: BoundaryRequest,
    jobs_dir: Path = DEFAULT_JOBS_DIR,
    public_preview_dir: Path = DEFAULT_PUBLIC_PREVIEW_DIR,
) -> BoundaryResult:
    if boundary_mode() == "delineate":
        return generate_delineate_boundary(request, jobs_dir=jobs_dir, public_preview_dir=public_preview_dir)
    if delineation_settings.normalize(request.delineation):
        raise BoundaryGenerationError("Glacier and point constraints require real DEM delineation; prototype mode cannot evaluate them.", {"reason": "constraints_require_delineation"})
    return generate_prototype_boundary(request, jobs_dir=jobs_dir, public_preview_dir=public_preview_dir)
