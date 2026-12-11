"""Shared cache of delineated boundaries for boundary-only builds whose config sets BOUNDARY_CACHE_DIR.

Two levels, both giving the files a fresh delineation of the job writes:
- exact: same outlet table values (lat/lng as written, local DEM columns, model_res unless the
  result is a MERIT-Basins boundary), checked before any GIS import; the stored <job>.geojson,
  <job>.delineation.json, OUTPUT.csv and local_networks/<bundle>/ are written under the new job name.
- outlet: same canonical outlet of the MERIT-Basins delineation (Level-2 basin, terminal unit
  catchment, stream pixel of snap_to_mask); the raster catchment, dissolve and hole filling are
  taken from the cache, every other step runs for the new outlet.
Keys hold the build settings and the generation (code, database and package fingerprints).
User boundaries, saved networks, a DEM inside the job folder and failed outlets are never stored;
stored files hold no job name or path. Entries are published by atomic rename under a per-key
lock and checked by SHA-256 on read; any cache error means a normal delineation.
Standard library only (imported by the website).
"""
from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sys
import time
import types
import uuid
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
REPO_ROOT = Path(__file__).resolve().parents[2]
KINDS = ("exact", "outlet")

# Code that determines a boundary-only result (paths relative to the repository root).
# test_boundary_cache checks that every repository module they import is listed here or in CODE_EXCLUDED.
CODE_FILES = (
    "Basin_delineator/delineator/basin_delineation.py",
    "Basin_delineator/delineator/merit_detailed.py",
    "Basin_delineator/delineator/fast_dissolve.py",
    "Basin_delineator/delineator/outlet_table.py",
    "Basin_delineator/delineator/outlet_record.py",
    "Basin_delineator/delineator/config_values.py",
    "Basin_delineator/delineator/local_dem.py",
    "Basin_delineator/delineator/native_merit.py",
    "Basin_delineator/delineator/upstream_constraints.py",
    "Basin_delineator/delineator/conditioning_diagnostics.py",
    "Basin_delineator/delineator/target_sensitivity.py",
    "Basin_delineator/delineator/user_boundary_network.py",
    "src/funcs/local_network_bundle.py",
    "src/funcs/config_values.py",
    "src/funcs/boundary_cache.py",
)
CODE_FILE_GLOBS = ("src/funcs/_vendor/pyflwdir/*.py",)
# Modules of which the delineation uses only these functions.
CODE_FUNCTIONS = {
    "src/funcs/ihu_routing.py": ("_merge_valid_d8", "coverage_fraction"),
}
# Repository modules imported by the files above that do not change the result.
CODE_EXCLUDED = {
    "Basin_delineator/delineator/mapper.py": "HTML viewer map, not written by boundary-only runs",
    "Basin_delineator/delineator/raster_plots.py": "debug plots (PLOTS), not written by boundary-only runs",
    "Basin_delineator/delineator/gee_stats_runner.py": "Earth Engine statistics, skipped by boundary-only runs",
    "src/funcs/stage_manifest.py": "content hash that only decides whether an equal boundary file is rewritten",
    "src/funcs/PCRaster_Processing.py": "exception class of ihu_routing; model build (begin_from_bundle)",
    "src/funcs/Raster_Processing.py": "model build (begin_from_bundle)",
    "src/funcs/ihu_routing.py": "fingerprinted by function (CODE_FUNCTIONS)",
    "src/funcs/basin_fraction.py": "model routing of ihu_routing",
    "src/funcs/clone_cover.py": "model routing of ihu_routing",
    "src/funcs/ihu_nested.py": "model routing of ihu_routing",
    "src/funcs/run_log.py": "warnings of the model routing of ihu_routing",
}
# Python packages (distribution names) whose versions can change a delineation.
RUNTIME_PACKAGES = (
    "numpy", "pandas", "geopandas", "shapely", "pyproj", "rasterio", "pysheds", "pyogrio", "fiona",
    "GDAL", "scipy", "numba", "sigfig", "affine", "pcraster",
)

# Settings a boundary-only delineation never reads; every other upper-case setting is part of the key.
EXCLUDED_SETTINGS = frozenset({
    "OUTLETS_CSV", "OUTPUT_DIR", "MAP_FOLDER", "HYDROMODEL_OUTPUT_DIR", "CONFIG_FILE", "CONFIG_DIR",
    "PROJECT_CFG", "BOUNDARY_CACHE_DIR", "BOUNDARY_CACHE_REPORT",
    "GENERATE_ISOLATED_HYDROMODEL", "CALIBRATION_WINDOWS_PER_MODEL", "CALIBRATION_SAVE_SIMU",
    "CALC_GEE_STATS", "CALC_LOCAL_GMB", "HUGONNET_CUMUL_CSV", "BARANDUN_CSV", "RGI_V6_ATTRIBUTES_CSV",
    "RGI_V7_ATTRIBUTES_CSV", "RGI7_RGI6_LINKS_CSV", "SOIL_SOURCE", "SOIL_GRAVEL_CORRECTION",
    "GLACIER_OUTLINES", "ICE_THICKNESS", "GLACIER_AREA_METHOD", "GLACIER_FREEZE_UNTIL_YEAR",
    "VALIDATION", "SPHY_SMART_TUNE_ENABLED", "MAKE_MAP", "MAP_RIVERS", "NUM_STREAM_ORDERS", "PLOTS",
    "VERBOSE",
})
EXCLUDED_SETTING_PREFIXES = ("GEE_", "GMB_", "SCF_")

# Database layers read by the delineation: every file of these folders, and these files with their
# side files (same stem, other extension).
DATA_FOLDER_SETTINGS = ("MERIT_FDIR_DIR", "MERIT_ACCUM_DIR", "HIGHRES_CATCHMENTS_DIR",
                        "LOWRES_CATCHMENTS_DIR", "RIVERS_DIR")
DATA_FILE_SETTINGS = ("LEVEL2_BASINS_SHP", "RGI_V6_SHP", "RGI_V7_SHP", "LOCAL_DELINEATION_DEM")
PREPROCESS_TEMPLATE = REPO_ROOT / "mother_template" / "preprocess" / "SPHY_preprocess_config_template.cfg"

# Outlet tables written by the website (boundary_service): the only ones cached.
OUTLET_COLUMNS = ("id", "lat", "lng", "model_res", "ys", "ye")
DELINEATION_COLUMNS = (
    "delineation_mode", "target_glacier_id", "target_min_fraction", "required_upstream_points",
    "excluded_upstream_points", "upstream_point_snap_radius_m", "outlet_search_radius_m",
    "delineation_resolution_m", "delineation_window_radii_m",
)
JOB_NAME_RE = re.compile(r"[A-Za-z0-9_-]+")
BUNDLE_NAME_RE = re.compile(r"[0-9a-f]{32}")

PH_JOB = "@@H2G_JOB@@"
PH_DIR = "@@H2G_BOUNDARY_DIR@@"
PH_DIR_RESOLVED = "@@H2G_BOUNDARY_DIR_RESOLVED@@"
PH_BUNDLE = "@@H2G_BUNDLE@@"
CSV_PLACEHOLDERS = {"id": PH_JOB, "model_res": "@@H2G_MODEL_RES@@", "ys": "@@H2G_YS@@", "ye": "@@H2G_YE@@"}
PLACEHOLDERS = (PH_JOB, PH_DIR, PH_DIR_RESOLVED, PH_BUNDLE, *CSV_PLACEHOLDERS.values())


class Uncacheable(Exception):
    """The run or its outputs may not be stored or restored."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(value) -> str:
    return _sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def code_files(repo_root: Path = REPO_ROOT) -> list[str]:
    files = set(CODE_FILES) | set(CODE_FUNCTIONS)
    for pattern in CODE_FILE_GLOBS:
        files.update(path.relative_to(repo_root).as_posix() for path in Path(repo_root).glob(pattern))
    return sorted(files)


def _function_sources(path: Path, names) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    found = {node.name: ast.get_source_segment(text, node) for node in tree.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names}
    missing = sorted(set(names) - set(found))
    if missing:
        raise Uncacheable(f"{path.name} has no function(s) {', '.join(missing)}")
    return found


def code_fingerprint(repo_root: Path = REPO_ROOT) -> dict[str, str]:
    """{relative path: sha256} of the code files (of the listed function sources for CODE_FUNCTIONS)."""
    root = Path(repo_root)
    result = {}
    for relative in code_files(root):
        path = root / relative
        if relative in CODE_FUNCTIONS:
            result[relative] = _digest(_function_sources(path, CODE_FUNCTIONS[relative]))
        else:
            result[relative] = _sha256(path.read_bytes())
    return result


def runtime_fingerprint() -> dict[str, object]:
    from importlib import metadata
    versions = {}
    for name in RUNTIME_PACKAGES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return {"python": platform.python_version(), "implementation": platform.python_implementation(),
            "platform": sys.platform, "machine": platform.machine(), "packages": versions}


def _plain(value):
    if type(value).__module__ == "numpy" and hasattr(value, "item"):
        value = value.item()  # numpy scalar as Python scalar: same text across numpy versions
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(item) for item in value)
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return repr(value)


def settings_identity(config) -> dict[str, object]:
    """Every upper-case setting of the loaded config except EXCLUDED_SETTINGS, as plain JSON values."""
    values = {}
    for name, value in vars(config).items():
        if (not name.isupper() or name.startswith("_") or name in EXCLUDED_SETTINGS
                or name.startswith(EXCLUDED_SETTING_PREFIXES)
                or isinstance(value, types.ModuleType) or callable(value)):
            continue
        values[name] = _plain(value)
    return dict(sorted(values.items()))


def _stat_entry(path: Path):
    try:
        stat = path.stat()
    except OSError:
        return [str(path), None, None]
    return [str(path), stat.st_size, stat.st_mtime_ns]


def _with_side_files(path: Path) -> list[Path]:
    path = Path(path)
    try:
        siblings = [p for p in path.parent.iterdir() if p.is_file() and p.name.startswith(path.stem + ".")]
    except OSError:
        siblings = []
    return sorted(set(siblings) | {path})


def dem_candidates(config) -> list[Path]:
    """Every DEM that local_dem.configured_dem_path may use (a superset)."""
    import configparser
    paths = []
    routing = str(getattr(config, "LOCAL_DELINEATION_DEM", "") or "").strip()
    if routing:
        paths.append(Path(routing))
    database = str(getattr(config, "SPHY_GLOBAL_DATABASE_DIR", "") or "")
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    parser.read(PREPROCESS_TEMPLATE)
    template_dem = parser.get("Database", "dem", fallback=str(Path(database) / "Dem/SRTMV4.1_TP_dem90m.tif"))
    overrides = (getattr(config, "PREPROCESS_CFG_OVERRIDES", {}) or {}).get("Database", {}) or {}
    for raw in (template_dem, overrides.get("dem"), overrides.get("high_dem")):
        if raw:
            paths.append(Path(str(raw).replace("${DATABASE_ROOT}", database)))
    return paths


def data_fingerprint(config) -> list:
    """[path, size, mtime_ns] of every database file the delineation may read (no content hash)."""
    entries = []
    for name in DATA_FOLDER_SETTINGS:
        folder = str(getattr(config, name, "") or "").strip()
        if not folder:
            entries.append([name, None, None])
            continue
        root = Path(folder)
        files = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        entries.append([name, str(root), len(files)])
        entries.extend(_stat_entry(p) for p in files)
    files = []
    for name in DATA_FILE_SETTINGS:
        raw = str(getattr(config, name, "") or "").strip()
        if raw:
            files.extend(_with_side_files(Path(raw)))
    for dem in dem_candidates(config):
        files.extend(_with_side_files(dem))
    entries.extend(_stat_entry(p) for p in sorted(set(files)))
    return entries


def generation(config, repo_root: Path = REPO_ROOT) -> dict[str, object]:
    parts = {"schema": SCHEMA_VERSION, "code": _digest(code_fingerprint(repo_root)),
             "data": _digest(data_fingerprint(config)), "runtime": _digest(runtime_fingerprint())}
    parts["id"] = _digest(parts)
    return parts


# Store layout: <root>/v<schema>/<kind>/<key[:2]>/<key>/ with <key>.lock next to it.
def store_root(cache_dir) -> Path:
    return Path(cache_dir) / f"v{SCHEMA_VERSION}"


def entry_dir(cache_dir, kind: str, key: str) -> Path:
    if kind not in KINDS or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("invalid cache entry")
    return store_root(cache_dir) / kind / key[:2] / key


def _lock_path(entry: Path) -> Path:
    return entry.parent / (entry.name + ".lock")


@contextmanager
def key_lock(entry: Path, timeout: float = 30.0):
    """Exclusive per-key lock (flock on POSIX, msvcrt on Windows); yields whether it was acquired."""
    path = _lock_path(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    acquired = False
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
        yield acquired
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _discard(path: Path) -> None:
    """Remove an entry folder, renamed aside first so that no reader sees it half removed."""
    if not path.exists():
        return
    trash = store_root_of(path) / "tmp" / f"trash-{uuid.uuid4().hex}"
    trash.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(path, trash)
    except OSError:
        trash = path
    shutil.rmtree(trash, ignore_errors=True)


def store_root_of(entry: Path) -> Path:
    return Path(entry).parents[2]


def read_entry(entry: Path, kind: str, key: str) -> dict | None:
    """entry.json of a complete entry whose files match their recorded size and SHA-256, else None."""
    try:
        meta = json.loads((entry / "entry.json").read_text(encoding="utf-8"))
        if (meta.get("schema") != SCHEMA_VERSION or meta.get("kind") != kind or meta.get("key") != key
                or not isinstance(meta.get("files"), list)):
            return None
        for item in meta["files"]:
            path = entry / "files" / item["path"]
            if (".." in Path(item["path"]).parts or not path.is_file()
                    or path.stat().st_size != item["size"] or _sha256(path.read_bytes()) != item["sha256"]):
                return None
        return meta
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_pending(cache_dir, kind: str, key: str, meta: dict, files: dict[str, bytes]) -> Path:
    pending = store_root(cache_dir) / "tmp" / f"{kind}-{key[:12]}-{uuid.uuid4().hex}"
    (pending / "files").mkdir(parents=True)
    records = []
    for relative, data in sorted(files.items()):
        path = pending / "files" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records.append({"path": relative, "size": len(data), "sha256": _sha256(data)})
    meta = dict(meta, schema=SCHEMA_VERSION, kind=kind, key=key, files=records, created_at=int(time.time()))
    (pending / "entry.json").write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    return pending


def publish(cache_dir, kind: str, key: str, meta: dict, files: dict[str, bytes]) -> str:
    """Store an entry atomically: stored, exists (a valid entry was there) or busy."""
    final = entry_dir(cache_dir, kind, key)
    pending = _write_pending(cache_dir, kind, key, meta, files)
    try:
        final.parent.mkdir(parents=True, exist_ok=True)
        with key_lock(final) as acquired:
            if not acquired:
                return "busy"
            if final.exists():
                if read_entry(final, kind, key) is not None:
                    return "exists"
                _discard(final)  # corrupt or incomplete: replaced
            os.rename(pending, final)
            return "stored"
    finally:
        if pending.exists():
            shutil.rmtree(pending, ignore_errors=True)


def lookup(cache_dir, kind: str, key: str) -> tuple[Path, dict] | None:
    """(entry folder, entry.json) of a valid entry; a corrupt entry is removed."""
    entry = entry_dir(cache_dir, kind, key)
    if not entry.exists():
        return None
    meta = read_entry(entry, kind, key)
    if meta is not None:
        try:
            os.utime(entry / "entry.json")  # last use, for the statistics
        except OSError:
            pass
        return entry, meta
    with key_lock(entry, timeout=5.0) as acquired:
        if acquired and entry.exists() and read_entry(entry, kind, key) is None:
            _discard(entry)
    return None


def write_generation_marker(cache_dir, gen: dict) -> None:
    root = store_root(cache_dir)
    path = root / "generation.json"
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("id") == gen["id"]:
            return
    except (OSError, ValueError):
        pass
    root.mkdir(parents=True, exist_ok=True)
    temp = root / f".generation.{uuid.uuid4().hex}.tmp"
    temp.write_text(json.dumps(dict(gen, recorded_at=int(time.time())), indent=1), encoding="utf-8")
    os.replace(temp, path)


def current_generation(cache_dir) -> str | None:
    try:
        return json.loads((store_root(cache_dir) / "generation.json").read_text(encoding="utf-8")).get("id")
    except (OSError, ValueError):
        return None


def _entries(cache_dir):
    root = store_root(cache_dir)
    for kind in KINDS:
        base = root / kind
        if not base.is_dir():
            continue
        for shard in sorted(base.iterdir()):
            if not shard.is_dir():
                continue
            for entry in sorted(shard.iterdir()):
                if entry.is_dir():
                    yield kind, entry


def _folder_size(path: Path) -> int:
    total = 0
    for root, _, names in os.walk(path):
        for name in names:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def statistics(cache_dir) -> dict[str, object]:
    """Entries, bytes and entries of an old generation per level."""
    result = {"path": str(cache_dir), "generation": current_generation(cache_dir), "bytes": 0}
    for kind in KINDS:
        result[kind] = {"entries": 0, "bytes": 0, "stale": 0}
    gen = result["generation"]
    for kind, entry in _entries(cache_dir):
        size = _folder_size(entry)
        result[kind]["entries"] += 1
        result[kind]["bytes"] += size
        try:
            entry_gen = json.loads((entry / "entry.json").read_text(encoding="utf-8")).get("generation", {}).get("id")
        except (OSError, ValueError, AttributeError):
            entry_gen = None
        if gen is not None and entry_gen != gen:
            result[kind]["stale"] += 1
    result["bytes"] = _folder_size(cache_dir) if Path(cache_dir).is_dir() else 0
    return result


def remove_stale_entries(cache_dir, dry_run: bool = False) -> dict[str, int]:
    """Delete entries of another generation than generation.json, unreadable entries and interrupted writes."""
    # No age limit: only an old code, database or package generation makes an entry unreachable.
    removed = {"entries": 0, "bytes": 0, "temporary": 0}
    gen = current_generation(cache_dir)
    root = store_root(cache_dir)
    if gen is None or not root.is_dir():
        return removed
    for kind, entry in list(_entries(cache_dir)):
        try:
            meta = json.loads((entry / "entry.json").read_text(encoding="utf-8"))
            entry_gen = meta.get("generation", {}).get("id")
        except (OSError, ValueError, AttributeError):
            meta, entry_gen = None, None
        if entry_gen == gen:
            continue
        if meta is None and time.time() - entry.stat().st_mtime < 3600:
            continue  # may be renamed into place right now
        size = _folder_size(entry)
        if not dry_run:
            with key_lock(entry, timeout=5.0) as acquired:
                if not acquired:
                    continue
                _discard(entry)
            _lock_path(entry).unlink(missing_ok=True)
        removed["entries"] += 1
        removed["bytes"] += size
    tmp = root / "tmp"
    if tmp.is_dir():
        for child in tmp.iterdir():
            # A temporary entry folder lives during one store only: one older than an hour is an interrupted write.
            if time.time() - child.stat().st_mtime > 3600:
                if not dry_run:
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
                removed["temporary"] += 1
    return removed


# Exact level: job name, job folder and bundle name of the outputs replaced by placeholders.
def _json_text(value: str) -> str:
    return json.dumps(value)[1:-1]


def _dir_forms(boundary_dir: Path) -> list[tuple[str, str]]:
    raw = str(Path(boundary_dir).absolute())
    resolved = str(Path(boundary_dir).resolve())
    forms = [(resolved, PH_DIR_RESOLVED)]
    if raw != resolved:
        forms.append((raw, PH_DIR))
    return forms


def _template_paths(text: str, boundary_dir: Path, bundle: str | None) -> str:
    if bundle:  # a random 32-digit hex name: every occurrence is the bundle folder
        text = text.replace(bundle, PH_BUNDLE)
    for value, placeholder in _dir_forms(boundary_dir):  # resolved first: it may contain the raw form
        text = text.replace(_json_text(value), placeholder)
    return text


def _render_paths(text: str, boundary_dir: Path, bundle: str | None) -> str:
    raw = str(Path(boundary_dir).absolute())
    resolved = str(Path(boundary_dir).resolve())
    text = text.replace(PH_DIR_RESOLVED, _json_text(resolved)).replace(PH_DIR, _json_text(raw))
    if bundle:
        text = text.replace(PH_BUNDLE, bundle)
    return text


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _forbidden(text: str, name: str, boundary_dir: Path) -> str | None:
    """The job name or job folder if it is still in a templated text."""
    job_dir = Path(boundary_dir).parent
    for needle in (name, str(job_dir.absolute()), str(job_dir.resolve())):
        if needle and needle in text:
            return needle
    return None


def _template_geojson(text: str, name: str, boundary_dir: Path) -> str:
    token = json.dumps(name)
    templated = _template_paths(text.replace(token, json.dumps(PH_JOB)), boundary_dir, None)
    leaked = _forbidden(templated, name, boundary_dir)
    if leaked:
        raise Uncacheable(f"the boundary file contains {leaked!r} outside its name fields")
    data = json.loads(templated)
    expected = int(data.get("name") == PH_JOB) + sum(
        1 for feature in data.get("features", []) if (feature.get("properties") or {}).get("id") == PH_JOB)
    if sum(1 for value in _strings(data) if PH_JOB in value) != expected or expected == 0:
        raise Uncacheable("the job name appears in unexpected fields of the boundary file")
    if any(p in templated for p in (PH_DIR, PH_DIR_RESOLVED)):
        raise Uncacheable("the boundary file contains the job folder")
    return templated


def _template_diagnostic(text: str, name: str, boundary_dir: Path, bundle: str | None) -> str:
    templated = _template_paths(text, boundary_dir, bundle)
    leaked = _forbidden(templated, name, boundary_dir)
    if leaked:
        raise Uncacheable(f"the delineation record contains {leaked!r}")
    json.loads(templated)
    return templated


def _csv_rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


def _csv_text(rows) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def _template_output_csv(text: str, name: str, outlet: dict[str, str], boundary_dir: Path) -> str:
    rows = _csv_rows(text)
    if _csv_text(rows) != text or len(rows) != 2 or len(rows[0]) != len(rows[1]):
        raise Uncacheable("OUTPUT.csv is not a one-outlet table in the standard CSV layout")
    header, row = rows[0], list(rows[1])
    for column, placeholder in CSV_PLACEHOLDERS.items():
        if column not in header:
            raise Uncacheable(f"OUTPUT.csv has no {column} column")
        index = header.index(column)
        expected = name if column == "id" else outlet[column]
        if row[index] != expected:
            raise Uncacheable(f"OUTPUT.csv {column} {row[index]!r} is not the outlet table value {expected!r}")
        row[index] = placeholder
    templated = _csv_text([header, row])
    leaked = _forbidden(templated, name, boundary_dir)
    if leaked:
        raise Uncacheable(f"OUTPUT.csv contains {leaked!r}")
    return templated


def _render_output_csv(text: str, name: str, outlet: dict[str, str]) -> str:
    header, row = _csv_rows(text)
    values = {placeholder: (name if column == "id" else outlet[column])
              for column, placeholder in CSV_PLACEHOLDERS.items()}
    return _csv_text([header, [values.get(cell, cell) for cell in row]])


def _bundle_of(diagnostic: dict, boundary_dir: Path) -> str | None:
    reference = diagnostic.get("local_network_bundle")
    if not reference:
        return None
    path = Path(str(reference.get("path", "")))
    if path.parent != Path(boundary_dir).resolve() / "local_networks" or not BUNDLE_NAME_RE.fullmatch(path.name):
        raise Uncacheable("the local network bundle is not a bundle of this boundary run")
    return path.name


def template_outputs(boundary_dir, name: str, outlet: dict[str, str]) -> tuple[dict[str, bytes], dict]:
    """{entry file: templated bytes} of a finished delineation, and facts about the result."""
    boundary_dir = Path(boundary_dir)
    if not JOB_NAME_RE.fullmatch(name):
        raise Uncacheable("job name with characters outside [A-Za-z0-9_-]")
    if (boundary_dir / "FAILED.csv").exists():
        raise Uncacheable("the delineation failed")
    diag_path = boundary_dir / f"{name}.delineation.json"
    geojson_path = boundary_dir / f"{name}.geojson"
    if not geojson_path.is_file() or not (boundary_dir / "OUTPUT.csv").is_file() or not diag_path.is_file():
        raise Uncacheable("boundary, delineation record or OUTPUT.csv is missing")
    diag_text = diag_path.read_text(encoding="utf-8")
    diagnostic = json.loads(diag_text)
    if not isinstance(diagnostic, dict) or diagnostic.get("accepted") is False:
        raise Uncacheable("the delineation record is not an accepted result")
    if diagnostic.get("boundary_source") == "user_upload" or diagnostic.get("method") == "user_boundary":
        raise Uncacheable("user-supplied boundary")
    bundle = _bundle_of(diagnostic, boundary_dir)
    files = {
        "boundary.geojson": _template_geojson(geojson_path.read_text(encoding="utf-8"), name, boundary_dir),
        "delineation.json": _template_diagnostic(diag_text, name, boundary_dir, bundle),
        "OUTPUT.csv": _template_output_csv((boundary_dir / "OUTPUT.csv").read_text(encoding="utf-8"),
                                           name, outlet, boundary_dir),
    }
    files = {key: value.encode("utf-8") for key, value in files.items()}
    if bundle:
        folder = boundary_dir / "local_networks" / bundle
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            data = path.read_bytes()
            for needle in (name, str(boundary_dir.parent.absolute()), str(boundary_dir.parent.resolve())):
                if needle.encode("utf-8") in data:
                    raise Uncacheable(f"bundle file {path.name} contains {needle!r}")
            files["bundle/" + path.relative_to(folder).as_posix()] = data
    originals = {f"{name}.geojson": geojson_path.read_bytes(), f"{name}.delineation.json": diag_text.encode("utf-8"),
                 "OUTPUT.csv": (boundary_dir / "OUTPUT.csv").read_bytes()}
    if any(b"@@H2G_" in data for data in originals.values()):
        raise Uncacheable("an output contains the cache placeholder marker")
    # Rendering for the same job must give the original bytes.
    rendered = render_outputs(files, boundary_dir, name, outlet, bundle)
    for relative, data in originals.items():
        if rendered[relative] != data:
            raise Uncacheable(f"{relative} does not round-trip through the template")
    facts = {"method": diagnostic.get("method"), "boundary_source": diagnostic.get("boundary_source"),
             "bundle": bool(bundle), "model_resolution_independent": diagnostic.get("method") == "merit_basins"}
    return files, facts


def render_outputs(files: dict[str, bytes], boundary_dir, name: str, outlet: dict[str, str],
                   bundle: str | None) -> dict[str, bytes]:
    """{path relative to the boundary folder: bytes} for job ``name`` (bundle: its new folder name)."""
    if not JOB_NAME_RE.fullmatch(name):
        raise Uncacheable("job name with characters outside [A-Za-z0-9_-]")
    boundary_dir = Path(boundary_dir)
    out = {}
    geojson = files["boundary.geojson"].decode("utf-8").replace(json.dumps(PH_JOB), json.dumps(name))
    out[f"{name}.geojson"] = geojson.encode("utf-8")
    out[f"{name}.delineation.json"] = _render_paths(files["delineation.json"].decode("utf-8"),
                                                     boundary_dir, bundle).encode("utf-8")
    out["OUTPUT.csv"] = _render_output_csv(files["OUTPUT.csv"].decode("utf-8"), name, outlet).encode("utf-8")
    for key, data in files.items():
        if key.startswith("bundle/"):
            out[f"local_networks/{bundle}/" + key[len("bundle/"):]] = data
    for relative, data in out.items():
        if not relative.startswith("local_networks/") and any(p.encode() in data for p in PLACEHOLDERS):
            raise Uncacheable(f"{relative} keeps a placeholder after rendering")
    return out


def write_outputs(boundary_dir, rendered: dict[str, bytes]) -> list[Path]:
    """Place the rendered files; on failure no new file is left behind."""
    boundary_dir = Path(boundary_dir)
    pending = boundary_dir / f".boundary-cache-{uuid.uuid4().hex}"
    placed: list[Path] = []
    try:
        for relative, data in rendered.items():
            path = pending / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # As in delineate_basins: a FAILED.csv of an earlier run must not survive.
        (boundary_dir / "FAILED.csv").unlink(missing_ok=True)
        bundles = sorted({relative.split("/")[1] for relative in rendered if relative.startswith("local_networks/")})
        for bundle in bundles:
            target = boundary_dir / "local_networks" / bundle
            target.parent.mkdir(parents=True, exist_ok=True)
            os.rename(pending / "local_networks" / bundle, target)
            placed.append(target)
        for relative in rendered:
            if relative.startswith("local_networks/"):
                continue
            os.replace(pending / relative, boundary_dir / relative)
            placed.append(boundary_dir / relative)
        return placed
    except BaseException:
        for path in placed:
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(pending, ignore_errors=True)


def read_outlet_table(path) -> dict[str, str]:
    """The one row of a website outlet table as raw strings."""
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise Uncacheable(f"outlet table unreadable: {exc}") from exc
    if len(rows) != 2:
        raise Uncacheable("the outlet table must hold exactly one outlet")
    header, row = rows
    if tuple(header) not in (OUTLET_COLUMNS, OUTLET_COLUMNS + DELINEATION_COLUMNS) or len(row) != len(header):
        raise Uncacheable("outlet table columns differ from the website table (e.g. use_own_boundary)")
    return dict(zip(header, row))


class BoundaryCacheSession:
    """Cache use of one boundary-only run; public methods log cache errors and never raise them."""

    def __init__(self, config, log=print):
        self.config = config
        self.log = log
        self.started = time.perf_counter()
        self.cache_dir = Path(str(getattr(config, "BOUNDARY_CACHE_DIR", "") or "").strip())
        self.report_path = str(getattr(config, "BOUNDARY_CACHE_REPORT", "") or "").strip()
        self.report = {"exact": "not_checked", "outlet": "not_checked"}
        self.boundary_dir = Path(str(config.OUTPUT_DIR))
        self.outlet = read_outlet_table(config.OUTLETS_CSV)
        self.name = self.outlet["id"]
        if not JOB_NAME_RE.fullmatch(self.name):
            raise Uncacheable("job name with characters outside [A-Za-z0-9_-]")
        overrides = getattr(config, "PREPROCESS_CFG_OVERRIDES", {}) or {}
        if (overrides.get("General") or {}).get("local_network_bundle"):
            raise Uncacheable("a saved (user-confirmed) boundary network is used")
        job_dir = self.boundary_dir.resolve().parent
        for dem in dem_candidates(config):
            try:
                inside = job_dir in dem.resolve().parents
            except OSError:
                inside = False
            if inside:
                raise Uncacheable("the DEM is a file of the job (user DEM)")
        if str(getattr(config, "OUTPUT_EXT", "")).lower() != "geojson":
            raise Uncacheable("only GeoJSON boundary outputs are cached")
        self.generation = generation(config)
        self.settings = settings_identity(config)
        write_generation_marker(self.cache_dir, self.generation)

    @classmethod
    def open(cls, config, log=print):
        """A session, or None without BOUNDARY_CACHE_DIR or for a run that is not cacheable."""
        if not str(getattr(config, "BOUNDARY_CACHE_DIR", "") or "").strip():
            return None
        try:
            return cls(config, log)
        except Uncacheable as exc:
            log(f"Boundary cache not used: {exc}.")
            cls._write_report(getattr(config, "BOUNDARY_CACHE_REPORT", ""),
                              {"exact": "not_cacheable", "outlet": "not_cacheable", "reason": str(exc)})
        except Exception as exc:  # the cache never stops a delineation
            log(f"Boundary cache not used (error: {type(exc).__name__}: {exc}).")
            cls._write_report(getattr(config, "BOUNDARY_CACHE_REPORT", ""),
                              {"exact": "error", "outlet": "error", "reason": f"{type(exc).__name__}: {exc}"})
        return None

    def _exact_key(self, with_model_res: bool) -> str:
        outlet = {column: self.outlet[column] for column in self.outlet if column not in ("id", "ys", "ye")}
        if not with_model_res:
            outlet.pop("model_res")
        return _digest({"kind": "exact", "generation": self.generation["id"], "settings": self.settings,
                        "outlet": outlet})

    def outlet_key(self, basin, comid, single_catchment: bool, longitude: float, latitude: float) -> str:
        return _digest({"kind": "outlet", "generation": self.generation["id"], "settings": self.settings,
                        "level2_basin": _plain(basin), "terminal_comid": _plain(comid),
                        "single_unit_catchment": bool(single_catchment),
                        "snapped_pixel": [repr(float(longitude)), repr(float(latitude))]})

    def restore_exact(self) -> bool:
        """Write the stored result of this outlet input; True on a hit."""
        started = time.perf_counter()
        try:
            for with_model_res in (False, True):
                key = self._exact_key(with_model_res)
                found = lookup(self.cache_dir, "exact", key)
                if found is None:
                    continue
                entry, meta = found
                if meta.get("facts", {}).get("model_resolution_independent") is with_model_res:
                    continue  # stored under the other key layout
                files = {item["path"]: (entry / "files" / item["path"]).read_bytes() for item in meta["files"]}
                bundle = uuid.uuid4().hex if meta.get("facts", {}).get("bundle") else None
                rendered = render_outputs(files, self.boundary_dir, self.name, self.outlet, bundle)
                write_outputs(self.boundary_dir, rendered)
                seconds = time.perf_counter() - started
                self.report.update(exact="hit", outlet="skipped", key=key[:16], seconds=round(seconds, 3))
                self.log(f"Boundary from cache (same outlet input, entry {key[:16]}) in {seconds:.2f} s; "
                         "delineation skipped.")
                return True
            self.report["exact"] = "miss"
        except Exception as exc:
            self.report["exact"] = "error"
            self.report["exact_error"] = f"{type(exc).__name__}: {exc}"
            self.log(f"Boundary cache: stored result could not be used ({type(exc).__name__}: {exc}); "
                     "delineating.")
        return False

    def store_exact(self, failed=None) -> None:
        try:
            if failed:
                self.report["exact_store"] = "skipped: delineation failed"
                return
            files, facts = template_outputs(self.boundary_dir, self.name, self.outlet)
            key = self._exact_key(not facts["model_resolution_independent"])
            meta = {"generation": self.generation, "facts": facts}
            status = publish(self.cache_dir, "exact", key, meta, files)
            self.report["exact_store"] = status
            self.log(f"Boundary cache: result {status} (entry {key[:16]}).")
        except Uncacheable as exc:
            self.report["exact_store"] = f"skipped: {exc}"
            self.log(f"Boundary cache: result not stored ({exc}).")
        except Exception as exc:
            self.report["exact_store"] = f"error: {type(exc).__name__}: {exc}"
            self.log(f"Boundary cache: result not stored (error: {type(exc).__name__}: {exc}).")

    def outlet_get(self, key: str) -> dict | None:
        try:
            found = lookup(self.cache_dir, "outlet", key)
            if found is None:
                self.report["outlet"] = "miss"
                return None
            entry, meta = found
            payload = json.loads((entry / "files" / "basin.json").read_text(encoding="utf-8"))
            self.report["outlet"] = "hit"
            self.report["outlet_key"] = key[:16]
            return payload
        except Exception as exc:
            self.report["outlet"] = "error"
            self.log(f"Boundary cache: outlet entry unusable ({type(exc).__name__}: {exc}); delineating.")
            return None

    def outlet_put(self, key: str, payload: dict, description: dict) -> None:
        try:
            data = json.dumps(payload, sort_keys=True).encode("utf-8")
            status = publish(self.cache_dir, "outlet", key,
                             {"generation": self.generation, "outlet": _plain(description)}, {"basin.json": data})
            self.report["outlet_store"] = status
        except Exception as exc:
            self.report["outlet_store"] = f"error: {type(exc).__name__}: {exc}"
            self.log(f"Boundary cache: outlet entry not stored ({type(exc).__name__}: {exc}).")

    @staticmethod
    def _write_report(path, report: dict) -> None:
        if not str(path or "").strip():
            return
        try:
            target = Path(str(path))
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            temp.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(temp, target)
        except OSError:
            pass

    def finish(self) -> None:
        self.report["total_seconds"] = round(time.perf_counter() - self.started, 3)
        self.report["generation"] = self.generation["id"][:16]
        self._write_report(self.report_path, self.report)
