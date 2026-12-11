"""Paths of the server data, caches and source databases."""

from __future__ import annotations

import ast
import os
from pathlib import Path


WEBSITE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = WEBSITE_ROOT.parent


def _platform_path(raw: str) -> Path:
    expanded = os.path.expanduser(raw)
    if os.name == "nt" and expanded.startswith("/mnt/") and len(expanded) > 6 and expanded[6] == "/":
        drive = expanded[5].upper()
        rest = expanded[7:].replace("/", "\\")
        return Path(f"{drive}:\\{rest}")
    if os.name != "nt" and len(expanded) >= 3 and expanded[1:3] == ":\\":
        drive = expanded[0].lower()
        rest = expanded[3:].replace("\\", "/")
        return Path(f"/mnt/{drive}/{rest}")
    return Path(expanded)


def data_dir(root: Path = WEBSITE_ROOT) -> Path:
    raw = os.environ.get("HYDRO2GO_DATA_DIR", "").strip()
    if not raw:
        return root / "data"
    return _platform_path(raw).resolve()


def jobs_dir(root: Path = WEBSITE_ROOT) -> Path:
    return data_dir(root) / "jobs"


def pending_uploads_dir(root: Path = WEBSITE_ROOT) -> Path:
    return data_dir(root) / "pending_uploads"


def public_previews_dir(root: Path = WEBSITE_ROOT) -> Path:
    return data_dir(root) / "public_previews"


def results_dir(root: Path = WEBSITE_ROOT) -> Path:
    return data_dir(root) / "results"


def db_path(root: Path = WEBSITE_ROOT) -> Path:
    return data_dir(root) / "app.sqlite"


MODIS_PIXEL_CACHE_DIRNAME = "modis_scf_pixels"


def modis_pixel_cache_dir() -> Path:
    """MODIS pixel cache: HYDRO2GO_MODIS_PIXEL_CACHE, else <HYDRO2GO_DATA_DIR>/modis_scf_pixels, else <repo>/cachefolder."""
    override = os.environ.get("HYDRO2GO_MODIS_PIXEL_CACHE", "").strip()
    if override:
        return _platform_path(override).resolve()
    raw = os.environ.get("HYDRO2GO_DATA_DIR", "").strip()
    if raw:
        return _platform_path(raw).resolve() / MODIS_PIXEL_CACHE_DIRNAME
    return (REPO_ROOT / "cachefolder" / MODIS_PIXEL_CACHE_DIRNAME).resolve()


BOUNDARY_CACHE_DIRNAME = "boundary_cache"


def boundary_cache_enabled() -> bool:
    """HYDRO2GO_BOUNDARY_CACHE (default on): shared cache of delineated boundaries."""
    return os.environ.get("HYDRO2GO_BOUNDARY_CACHE", "1").strip().lower() not in {"0", "false", "no", "off"}


def boundary_cache_dir() -> Path:
    """Boundary cache: HYDRO2GO_BOUNDARY_CACHE_DIR, else <HYDRO2GO_DATA_DIR>/boundary_cache, else <repo>/cachefolder."""
    override = os.environ.get("HYDRO2GO_BOUNDARY_CACHE_DIR", "").strip()
    if override:
        return _platform_path(override).resolve()
    raw = os.environ.get("HYDRO2GO_DATA_DIR", "").strip()
    if raw:
        return _platform_path(raw).resolve() / BOUNDARY_CACHE_DIRNAME
    return (REPO_ROOT / "cachefolder" / BOUNDARY_CACHE_DIRNAME).resolve()


def glacier_vector_cache_dir() -> Path:
    """Folder of the projected RGI vector cache of preprocessing.

    Same rule as src/glacier/create_glacier_file._vector_cache_root:
    SPHY_GLACIER_VECTOR_CACHE, else <repo>/cachefolder/glacier_vector.
    """
    override = os.environ.get("SPHY_GLACIER_VECTOR_CACHE", "").strip()
    if override:
        return _platform_path(override).resolve()
    return (REPO_ROOT / "cachefolder" / "glacier_vector").resolve()


def numba_cache_dir() -> Path | None:
    """NUMBA_CACHE_DIR, or None when numba keeps its cache next to the sources."""
    raw = os.environ.get("NUMBA_CACHE_DIR", "").strip()
    return _platform_path(raw).resolve() if raw else None


def tp_database_dir(root: Path = REPO_ROOT) -> Path:
    raw = (os.environ.get("HYDRO2GO_TP_DATABASE_DIR") or "").strip().strip("\"'").strip()
    if raw:
        return _platform_path(raw).resolve()
    return (root / "TP_database_hydro2go").resolve()


def basin_delineator_database_dir(root: Path = REPO_ROOT) -> Path:
    raw = os.environ.get("HYDRO2GO_BASIN_DELINEATOR_DATABASE_DIR", "").strip()
    if raw:
        return _platform_path(raw).resolve()
    return tp_database_dir(root) / "tp_Basin_delineator"


def basin_pickle_dir() -> str:
    raw = os.environ.get("HYDRO2GO_BASIN_PICKLE_DIR", "").strip()
    if not raw:
        return ""
    return str(_platform_path(raw).resolve())


DATABASE_ROOT_SETTINGS = ("SPHY_GLOBAL_DATABASE_DIR", "BASIN_DELINEATOR_DATABASE_DIR")
BUILD_SETTINGS_FILES = (WEBSITE_ROOT / "services" / "website_build_config.py", REPO_ROOT / "hydromodel_config.py")


def _built_path_settings(path: Path) -> list[tuple[str, str, str]]:
    """[(name, root setting, suffix)] of the ``NAME = f"{ROOT}/suffix"`` lines of a settings file."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, ValueError):
        return []
    built = []
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.JoinedStr) and node.value.values):
            continue
        first, rest = node.value.values[0], node.value.values[1:]
        if not (isinstance(first, ast.FormattedValue) and isinstance(first.value, ast.Name)):
            continue
        if not all(isinstance(part, ast.Constant) and isinstance(part.value, str) for part in rest):
            continue
        built.append((node.targets[0].id, first.value.id, "".join(part.value for part in rest)))
    return built


def database_path_settings(template: Path | None = None, root: Path = REPO_ROOT,
                           tp_db: Path | None = None, delineator_db: Path | None = None) -> dict[str, str]:
    """{setting: absolute path} of the database roots and of every path built from them.

    The built paths are the ``NAME = f"{ROOT}/..."`` lines of the job template, of
    website_build_config.py and of hydromodel_config.py."""
    values = {
        "SPHY_GLOBAL_DATABASE_DIR": str(Path(tp_db or tp_database_dir(root)).resolve()),
        "BASIN_DELINEATOR_DATABASE_DIR": str(Path(delineator_db or basin_delineator_database_dir(root)).resolve()),
    }
    files = ([Path(template)] if template else []) + list(BUILD_SETTINGS_FILES)
    for path in files:
        for name, base, suffix in _built_path_settings(path):
            if name in values or base not in values:
                continue
            relative = suffix.replace("\\", "/").strip("/")
            values[name] = str(Path(values[base]).joinpath(*[part for part in relative.split("/") if part]))
    return values


def database_override_block(template: Path | None = None, root: Path = REPO_ROOT,
                            tp_db: Path | None = None, delineator_db: Path | None = None) -> str:
    """``NAME = '<absolute path>'`` lines of database_path_settings(), for the end of a job build config."""
    block = "".join(f"{name} = {value!r}\n" for name, value in database_path_settings(template, root, tp_db, delineator_db).items())
    if os.environ.get('HYDRO2GO_DEM_FILE', '').strip():
        dem = str(shared_dem_path(root, tp_db))
        block += ("PREPROCESS_CFG_OVERRIDES = {**globals().get('PREPROCESS_CFG_OVERRIDES', {}), "
                  "'Database': {**globals().get('PREPROCESS_CFG_OVERRIDES', {}).get('Database', {}), "
                  f"'dem': {dem!r}, 'high_dem': {dem!r}}}}}\n")
    return block


def shared_dem_path(root: Path = REPO_ROOT, tp_db: Path | None = None) -> Path:
    """Configured elevation source for model maps and polygon routing."""
    value = os.environ.get('HYDRO2GO_DEM_FILE', '').strip()
    if value:
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError('HYDRO2GO_DEM_FILE must be an absolute path.')
        if not path.is_file():
            raise ValueError('HYDRO2GO_DEM_FILE does not name an existing file.')
        return path.resolve()
    import configparser
    db = Path(tp_db or tp_database_dir(root)).resolve()
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=('#', ';'))
    parser.read(Path(root) / 'mother_template/preprocess/SPHY_preprocess_config_template.cfg')
    raw = parser.get('Database', 'dem', fallback=str(db / 'Dem/SRTMV4.1_TP_dem90m.tif'))
    return Path(raw.replace('${DATABASE_ROOT}', str(db))).expanduser().resolve()


# Folder names of file-synchronisation services. SQLite (WAL) and the
# single-instance flock do not work across machines that share such a folder,
# and the sync client may create "conflicted copy" files of the database.
CLOUD_SYNC_FOLDER_MARKERS = ("dropbox", "icloud", "mobile documents", "onedrive", "google drive", "googledrive")


def cloud_sync_warning(path: Path) -> str:
    """A warning when ``path`` lies inside a cloud-synchronised folder, else ''."""
    try:
        parts = [part.lower() for part in Path(path).expanduser().resolve().parts]
    except OSError:
        parts = [part.lower() for part in Path(path).parts]
    for part in parts:
        for marker in CLOUD_SYNC_FOLDER_MARKERS:
            # The folder itself ("Dropbox", "Dropbox (Personal)", "OneDrive - Org"),
            # not any name that merely mentions the service.
            if part == marker or part.startswith((marker + " ", marker + "(", marker + "-")):
                return (
                    f"The data directory {path} is inside a cloud-synchronised folder ({part}). "
                    "The SQLite database and the single-instance lock are not safe there: set "
                    "HYDRO2GO_DATA_DIR to a local folder outside Dropbox/iCloud/OneDrive."
                )
    return ""


def ensure_runtime_dirs(root: Path = WEBSITE_ROOT) -> None:
    for path in (
        data_dir(root),
        jobs_dir(root),
        pending_uploads_dir(root),
        public_previews_dir(root),
        results_dir(root),
    ):
        path.mkdir(parents=True, exist_ok=True)
