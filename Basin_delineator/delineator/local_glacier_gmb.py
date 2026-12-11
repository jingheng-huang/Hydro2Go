"""Glacier selection (RGI 6.0 / 7.0) and basin glacier mass balance (Hugonnet et al. 2021, Barandun et al. 2021)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
import warnings
from functools import lru_cache
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import shapes
from shapely.geometry import GeometryCollection, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from delineator.config_values import default_database_root, validation_enabled


# Database paths when the configuration does not set them.
_DATABASE_ROOT = Path(default_database_root())
DEFAULT_RGI_V6_SHP = str(_DATABASE_ROOT / "Glacier" / "World" / "RGIV6" / "RGIV6_Merge.gpkg")
DEFAULT_RGI_V6_ATTRIBUTES = str(_DATABASE_ROOT / "Glacier" / "World" / "RGIV6" / "RGIV6_World_G_Attributes.csv")
HUGONNET_SOURCE_NAME = "pergla_cumul_annual.csv"
# Manifest label of period rates [m w.e. yr-1] from the per-glacier cumulative series; error
# methods other than "correlated" append "+err_<method>" (gmb_error_aggregation_method).
_HUGONNET_BASE_AGGREGATION_METHOD = "hugonnet_cumulative_series_periods_area_weighted_mwe"
HUGONNET_GMB_AGGREGATION_METHOD = _HUGONNET_BASE_AGGREGATION_METHOD
RGI_REQUIRED_COLUMNS = ["O1Region", "ID_RGI", "ID_ROW"]
KNOWN_VECTOR_WARNING_PATTERNS = (
    r".*organizePolygons\(\) received an unexpected geometry.*",
    r".*cannot be translated to Simple Geometry.*",
)

class NoModelGlaciersError(ValueError):
    """The SPHY model grid has no glacier, so the model has no GMB observation."""


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(to_wsl_path(path), "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=64)
def _source_hash(path: str, stat_key: tuple[int, ...]) -> str:
    """Hash large immutable inputs once; replacements and in-place edits invalidate it."""
    return file_sha256(path)


def source_content_signature(path: str) -> dict[str, Any]:
    """Content fingerprints of a source, including every shapefile component."""
    source = Path(to_wsl_path(path))
    components = ([source.with_suffix(ext) for ext in ('.shp', '.shx', '.dbf', '.prj', '.cpg', '.qpj')]
                  if source.suffix.lower() == '.shp' else [source])
    records = {}
    for component in components:
        if component.exists():
            stat = component.stat()
            key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            records[component.suffix.lower()] = _source_hash(str(component.resolve()), key)
    return {'exists': source.exists(), 'sha256': records}


def basin_geometry_signature(basin) -> dict[str, str]:
    """Canonical WGS84 geometry; vertex/ring order alone does not invalidate observations."""
    from shapely import normalize
    return {'crs': 'EPSG:4326', 'sha256': hashlib.sha256(normalize(basin).wkb).hexdigest()}


def glacier_csv_row_count(glacier_csv: str) -> int | None:
    """Rows of a SPHY glacier.csv; None when the file does not exist."""
    csv_path = to_wsl_path(glacier_csv)
    if not os.path.exists(csv_path):
        return None
    return int(len(pd.read_csv(csv_path)))


@contextmanager
def atomic_output(path: str):
    """Yield a temporary file name next to ``path``; it replaces ``path`` only if the block succeeds."""
    out_path = to_wsl_path(path)
    directory = os.path.dirname(out_path) or "."
    os.makedirs(directory, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(out_path))
    temp_path = os.path.join(directory, f".{stem}.{uuid.uuid4().hex}.tmp{ext}")
    try:
        yield temp_path
        os.replace(temp_path, out_path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@dataclass
class GMBResult:
    rgi_codes: pd.DataFrame
    gmb: pd.DataFrame
    dropped_missing: pd.DataFrame
    selected_count: int
    retained_count: int
    dropped_area_fraction: float = 0.0  # glacier area (weight) without complete records
    error_table: pd.DataFrame | None = None  # errors of every computed method per period (sheet GMB_err)
    annual: pd.DataFrame | None = None  # one-year rates 2000-2001 ... (sheet GMB_annual, report only)
    source: str = "hugonnet"  # GMB_SOURCES entry the values come from
    # Barandun et al. (2021) annual basin GMB (sheet Barandun_annual), validation only.
    validation_annual: pd.DataFrame | None = None
    # RGI 7.0 model: RGI 6.0 observation area vs model area (sheet inventory_area).
    inventory_area: dict | None = None
    # RGI 7.0 model with GMB_SOURCE = barandun: quality of the Barandun -> RGI 7.0 mapping.
    barandun_mapping: dict | None = None


# Shares of glacier area without complete records: warn above the first, refuse the GMB above the second.
GMB_DROPPED_AREA_WARNING_FRACTION = 0.05
try:
    from config import GMB_MAX_DROPPED_AREA_FRACTION
except ImportError:
    GMB_MAX_DROPPED_AREA_FRACTION = 0.25


def to_wsl_path(path_like: str | os.PathLike[str]) -> str:
    """Absolute path; C:/... becomes /mnt/c/... only under WSL/Linux (as config_values.normalize_path_text)."""
    import sys

    text = str(path_like).strip().strip('"').strip("'").strip().replace("\\", "/")
    match = re.match(r"^([A-Za-z]):/(.*)$", text)
    if match:
        if not sys.platform.startswith("linux"):
            return text
        text = f"/mnt/{match.group(1).lower()}/{match.group(2)}"
    return os.path.abspath(os.path.expanduser(text))


RGI60_ID_RE = re.compile(r"^RGI60-(\d{2})\.(\d{5})$")
RGI70_ID_RE = re.compile(r"^RGI2000-v7\.0-G-(\d{2})-(\d{5})$")
# Glacier inventories of a model (input/glacier_inventory.json): id pattern, id format, label.
# Hugonnet and Barandun GMB are per RGI 6.0 glacier, so an RGI 7.0 model compares basin means.
RGI_INVENTORIES = {
    "rgi6": {"pattern": RGI60_ID_RE, "format": "RGI60-{region:02d}.{number:05d}", "label": "RGI 6.0",
             "prefix": "RGI60-"},
    "rgi7": {"pattern": RGI70_ID_RE, "format": "RGI2000-v7.0-G-{region:02d}-{number:05d}", "label": "RGI 7.0",
             "prefix": "RGI2000-v7.0-G-"},
}
GLACIER_INVENTORY_FILE = "glacier_inventory.json"
# RGI 7.0 ID_ROW = RGI7_ID_ROW_OFFSET + n; RGI 6.0 ID_ROW < 1e6.
RGI7_ID_ROW_OFFSET = 7_000_000


def _check_inventory(inventory: str) -> str:
    key = str(inventory or "").strip().lower()
    if key not in RGI_INVENTORIES:
        raise ValueError(f"Unknown glacier inventory {inventory!r}; use one of {sorted(RGI_INVENTORIES)}.")
    return key


def inventory_of_rgiid(value: Any) -> str | None:
    """'rgi6' / 'rgi7' of an RGIId string, None when it is neither."""
    text = str(value).strip()
    for key, spec in RGI_INVENTORIES.items():
        if spec["pattern"].match(text):
            return key
    return None


def rgiid_from_parts(o1region: Any, id_rgi: Any, inventory: str = "rgi6") -> str:
    """RGIId of O1Region and ID_RGI in ``inventory`` (RGI 6.0 and 7.0 numbers overlap, so it is never guessed)."""
    spec = RGI_INVENTORIES[_check_inventory(inventory)]
    region = int(float(o1region))
    glacier_id = int(float(id_rgi))
    if not (1 <= region <= 19 and 1 <= glacier_id <= 99999):
        raise ValueError(f"O1Region {o1region!r} / ID_RGI {id_rgi!r} is not an {spec['label']} glacier id; the GMB "
                         "observations are per RGI 6.0 glacier (use RGI 6.0 outlines).")
    return spec["format"].format(region=region, number=glacier_id)


def checked_rgi_ids(values: Any, inventory: str = "rgi6") -> list[str]:
    """The RGIId strings as ids of ``inventory`` (RGI60-13.04832, RGI2000-v7.0-G-13-04832); others are an error."""
    key = _check_inventory(inventory)
    spec = RGI_INVENTORIES[key]
    ids = [str(value).strip() for value in values]
    bad = sorted({value for value in ids if not spec["pattern"].match(value)})
    if bad:
        if key == "rgi6":
            raise ValueError(f"RGIId {', '.join(bad[:5])} is not an RGI 6.0 id (RGI60-<region>.<5 digits>); the "
                             "GMB observations are per RGI 6.0 glacier (use RGI 6.0 outlines).")
        raise ValueError(f"RGIId {', '.join(bad[:5])} is not an {spec['label']} id ({spec['prefix']}...); the "
                         f"model glaciers are {spec['label']} glaciers.")
    return ids


def checked_rgi60_ids(values: Any) -> list[str]:
    """The RGIId strings as RGI 6.0 ids (RGI60-13.04832); any other id is an error."""
    return checked_rgi_ids(values, "rgi6")


def _require_rgi6(selected: pd.DataFrame, what: str) -> None:
    """Refuse ids of another inventory than RGI 6.0 (Hugonnet and Barandun GMB are per RGI 6.0 glacier)."""
    for column in ("RGIId", "rgiid"):
        if column in getattr(selected, "columns", []):
            other = sorted({str(v) for v in selected[column].dropna() if inventory_of_rgiid(v) != "rgi6"})
            if other:
                raise ValueError(
                    f"{what} is per RGI 6.0 glacier, but the selection holds {len(other)} other id(s) (e.g. "
                    f"{', '.join(other[:3])}). An RGI 7.0 model compares the basin mean of the RGI 6.0 glaciers "
                    "inside its boundary (GMB basin scale), never single glaciers by number.")


def read_glacier_inventory(input_dir: str) -> dict[str, Any] | None:
    """input/glacier_inventory.json of a model (written by the glacier stage), None when absent."""
    path = os.path.join(to_wsl_path(input_dir), GLACIER_INVENTORY_FILE)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    data["inventory"] = _check_inventory(data.get("inventory"))
    return data


def model_glacier_inventory(input_dir: str) -> str:
    """'rgi6' or 'rgi7' from input/glacier_inventory.json; without it 'rgi6', unless the glacier tables hold RGI 7.0 ids."""
    data = read_glacier_inventory(input_dir)
    if data is not None:
        return data["inventory"]
    folder = to_wsl_path(input_dir)
    relation = os.path.join(folder, "ID_Glacier_Relation_with_RGI.csv")
    signs: list[str] = []
    if os.path.exists(relation) and os.path.getsize(relation):
        table = pd.read_csv(relation)
        ids = table["RGIId"].dropna().astype(str) if "RGIId" in table.columns else pd.Series([], dtype=str)
        if any(inventory_of_rgiid(v) not in (None, "rgi6") for v in ids):
            signs.append("ID_Glacier_Relation_with_RGI.csv has RGI 7.0 ids")
        rows = pd.to_numeric(table.get("ID_ROW", pd.Series([], dtype=float)), errors="coerce")
        if (rows >= RGI7_ID_ROW_OFFSET).any():
            signs.append(f"ID_Glacier_Relation_with_RGI.csv has ID_ROW >= {RGI7_ID_ROW_OFFSET:,}")
    glacier_csv = os.path.join(folder, "glacier.csv")
    if os.path.exists(glacier_csv) and os.path.getsize(glacier_csv):
        table = pd.read_csv(glacier_csv)
        lower = {str(c).strip().lower(): c for c in table.columns}
        if "glac_id" in lower:
            ids = pd.to_numeric(table[lower["glac_id"]], errors="coerce")
            if (ids >= RGI7_ID_ROW_OFFSET).any():
                signs.append(f"glacier.csv has GLAC_ID >= {RGI7_ID_ROW_OFFSET:,}")
    if signs:
        raise ValueError(
            f"{folder} has no {GLACIER_INVENTORY_FILE}, but its glacier tables are not RGI 6.0 ({'; '.join(signs)}). "
            "Rebuild the glacier stage (prepare_glacier = yes) so the inventory is recorded.")
    return "rgi6"


def _normalize_rgi_columns(df: pd.DataFrame, inventory: str = "rgi6") -> pd.DataFrame:
    inventory = _check_inventory(inventory)
    pattern = RGI_INVENTORIES[inventory]["pattern"]
    out = df.copy()
    lower_map = {str(col).strip().lower(): col for col in out.columns}
    rename: dict[str, str] = {}
    for canonical in RGI_REQUIRED_COLUMNS:
        key = canonical.lower()
        if key in lower_map:
            rename[lower_map[key]] = canonical
    if "o1region" in lower_map and "O1Region" not in rename.values():
        rename[lower_map["o1region"]] = "O1Region"
    # An RGIId column wins over a lower-case rgiid column.
    if "RGIId" not in out.columns:
        id_columns = [col for col in out.columns if str(col).strip().lower() == "rgiid"]
        if id_columns:
            rename[id_columns[0]] = "RGIId"
    out = out.rename(columns=rename)
    out = out.loc[:, ~out.columns.duplicated()]

    if "RGIId" in out.columns:
        out["RGIId"] = checked_rgi_ids(out["RGIId"], inventory)
    if "RGIId" not in out.columns and {"O1Region", "ID_RGI"}.issubset(out.columns):
        out["RGIId"] = [
            rgiid_from_parts(region, glacier_id, inventory)
            for region, glacier_id in zip(out["O1Region"], out["ID_RGI"])
        ]
    if "O1Region" not in out.columns and "RGIId" in out.columns:
        out["O1Region"] = [float(pattern.match(v).group(1)) for v in out["RGIId"].astype(str)]
    if "ID_RGI" not in out.columns and "RGIId" in out.columns:
        out["ID_RGI"] = [float(pattern.match(v).group(2)) for v in out["RGIId"].astype(str)]

    missing = [col for col in ["O1Region", "ID_RGI"] if col not in out.columns]
    if missing:
        raise ValueError(f"RGI table missing required columns: {missing}")

    out["O1Region"] = pd.to_numeric(out["O1Region"], errors="coerce").astype("Int64")
    out["ID_RGI"] = pd.to_numeric(out["ID_RGI"], errors="coerce").astype("Int64")
    if "ID_ROW" in out.columns:
        out["ID_ROW"] = pd.to_numeric(out["ID_ROW"], errors="coerce").astype("Int64")
    else:
        out["ID_ROW"] = pd.NA
    out["rgiid"] = [
        rgiid_from_parts(region, glacier_id, inventory)
        for region, glacier_id in zip(out["O1Region"], out["ID_RGI"])
    ]
    if "RGIId" in out.columns and (out["rgiid"] != out["RGIId"]).any():
        bad = out.loc[out["rgiid"] != out["RGIId"], ["RGIId", "rgiid"]].head(5)
        raise ValueError("RGIId does not match O1Region/ID_RGI: "
                         + ", ".join(f"{a} vs {b}" for a, b in bad.itertuples(index=False)))
    return out


HUGONNET_FIRST_YEAR = 2000
HUGONNET_LAST_YEAR = 2020
# Periods shorter than GMB_MIN_RELIABLE_YEARS get a note; Hugonnet et al. (2021) publish rates of
# 5 years and longer, below which the 850 kg m-3 conversion (Huss 2013) does not hold.
GMB_MIN_RELIABLE_YEARS = 10
GMB_MIN_GEODETIC_YEARS = 5
GMB_SHORT_PERIOD_NOTE = (
    "shorter than 10 years: the mean rate depends strongly on single years; use it with care"
)
GMB_SHORT_GEODETIC_PERIOD_NOTE = (
    "interpolated from the elevation time series (Hugonnet et al. 2021 publish rates of 5-year and longer "
    "periods only): the 850 kg m-3 density conversion does not hold and err may be underestimated; "
    "reference only"
)


def parse_gmb_periods(periods: Any, start_year: int | None = None, end_year: int | None = None) -> list[tuple[int, int]]:
    """GMB periods [(start, end), ...] (1 January to 1 January) inside 2000-2020, not overlapping.

    ``periods``: "2000-2015", "2000-2010, 2010-2020", a list of labels or pairs; empty = start_year-end_year.
    """
    if periods is None or (isinstance(periods, str) and not periods.strip()) or (
            not isinstance(periods, str) and len(periods) == 0):
        if start_year is None or end_year is None:
            raise ValueError("No GMB period and no GMB_START_YEAR/GMB_END_YEAR was given.")
        periods = [(start_year, end_year)]
    if isinstance(periods, str):
        periods = [part for part in re.split(r"[,;\s]+", periods.strip()) if part]
    spans: list[tuple[int, int]] = []
    for item in periods:
        if isinstance(item, str):
            years = re.fullmatch(r"\s*(\d{4})\s*-\s*(\d{4})\s*", item)
            if not years:
                raise ValueError(f"GMB period {item!r} is not 'YYYY-YYYY'.")
            span = (int(years.group(1)), int(years.group(2)))
        else:
            span = (int(item[0]), int(item[1]))
        if not HUGONNET_FIRST_YEAR <= span[0] < span[1] <= HUGONNET_LAST_YEAR:
            raise ValueError(f"GMB period {span[0]}-{span[1]} must lie inside {HUGONNET_FIRST_YEAR}-"
                             f"{HUGONNET_LAST_YEAR} with start < end (Hugonnet et al. 2021 series).")
        spans.append(span)
    spans = sorted(set(spans))
    for (s0, e0), (s1, e1) in zip(spans, spans[1:]):
        if s1 < e0:
            raise ValueError(f"GMB periods {s0}-{e0} and {s1}-{e1} overlap; give non-overlapping periods.")
    return spans


def gmb_period_note(start_year: int, end_year: int, geodetic: bool = True) -> str:
    """Note of a short GMB period; empty from GMB_MIN_RELIABLE_YEARS years."""
    years = int(end_year) - int(start_year)
    if years >= GMB_MIN_RELIABLE_YEARS:
        return ""
    if geodetic and years < GMB_MIN_GEODETIC_YEARS:
        return f"{GMB_SHORT_PERIOD_NOTE}; {GMB_SHORT_GEODETIC_PERIOD_NOTE}"
    return GMB_SHORT_PERIOD_NOTE


def _load_rgi_attributes(attributes_csv: str) -> pd.DataFrame:
    csv_path = to_wsl_path(attributes_csv)
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"RGI v6 attribute CSV not found: {csv_path}")
    cols = ["RGIId", "O1Region", "Area", "ID_RGI", "ID_ROW"]
    df = pd.read_csv(csv_path, usecols=lambda col: col in cols)
    return _normalize_rgi_columns(df)


def _area_crs_for_geometry(geometry: BaseGeometry) -> str:
    centroid = geometry.centroid
    lon = float(centroid.x)
    lat = float(centroid.y)
    return f"+proj=laea +lat_0={lat:.8f} +lon_0={lon:.8f} +datum=WGS84 +units=m +no_defs"


def _read_vector_quiet(path: str, **kwargs) -> gpd.GeoDataFrame:
    with warnings.catch_warnings():
        for pattern in KNOWN_VECTOR_WARNING_PATTERNS:
            warnings.filterwarnings("ignore", message=pattern, category=RuntimeWarning)
        return gpd.read_file(path, **kwargs)


def _clean_polygon_geometry(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    out = gdf[gdf.geometry.notna()].copy()
    out = out[~out.geometry.is_empty].copy()
    if out.empty:
        return out
    if hasattr(out.geometry, "make_valid"):
        out["geometry"] = out.geometry.make_valid()
    else:
        out["geometry"] = out.geometry.buffer(0)
    out = out[out.geometry.notna()].copy()
    out = out[~out.geometry.is_empty].copy()
    out = out[out.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    out = out[out.geometry.is_valid].copy()
    return out


def _polygonal_geometry(geometry: BaseGeometry | None) -> BaseGeometry | None:
    if geometry is None or geometry.is_empty:
        return None
    if geometry.geom_type in {"Polygon", "MultiPolygon"}:
        return geometry
    if isinstance(geometry, GeometryCollection):
        parts = [
            geom
            for geom in geometry.geoms
            if geom is not None and not geom.is_empty and geom.geom_type in {"Polygon", "MultiPolygon"}
        ]
        if not parts:
            return None
        return unary_union(parts)
    return None


def _rgi_hits_for_geometry(
    geometry: BaseGeometry,
    rgi_shp: str = DEFAULT_RGI_V6_SHP,
) -> gpd.GeoDataFrame:
    shp_path = to_wsl_path(rgi_shp)
    if not os.path.exists(shp_path):
        raise FileNotFoundError(f"RGI v6 shapefile not found: {shp_path}")

    basin = gpd.GeoDataFrame({"_id": [1]}, geometry=[geometry], crs="EPSG:4326")
    bbox = tuple(basin.total_bounds)
    rgi = _read_vector_quiet(shp_path, bbox=bbox)
    if rgi.empty:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")

    if rgi.crs is None:
        rgi = rgi.set_crs("EPSG:4326")
    rgi = rgi.to_crs("EPSG:4326")
    rgi = _clean_polygon_geometry(rgi)
    if rgi.empty:
        return gpd.GeoDataFrame(columns=["geometry"], geometry="geometry", crs="EPSG:4326")
    return rgi[rgi.geometry.intersects(geometry)].copy()


def select_rgi_by_geometry(
    geometry: BaseGeometry,
    rgi_shp: str = DEFAULT_RGI_V6_SHP,
    attributes_csv: str = DEFAULT_RGI_V6_ATTRIBUTES,
) -> pd.DataFrame:
    """Return RGI v6 glaciers intersecting a basin geometry with intersection-area weights."""
    basin = gpd.GeoDataFrame({"_id": [1]}, geometry=[geometry], crs="EPSG:4326")
    hits = _rgi_hits_for_geometry(geometry, rgi_shp=rgi_shp)
    if hits.empty:
        return pd.DataFrame(columns=["O1Region", "ID_RGI", "ID_ROW", "rgiid", "weight_area"])
    hits = _normalize_rgi_columns(hits)

    area_crs = _area_crs_for_geometry(geometry)
    basin_area = basin.to_crs(area_crs).geometry.iloc[0]
    hits_area = hits.to_crs(area_crs)
    hits["weight_area"] = hits_area.geometry.intersection(basin_area).area
    hits = hits[hits["weight_area"] > 0].copy()

    attrs = _load_rgi_attributes(attributes_csv)[["rgiid", "ID_ROW", "O1Region", "ID_RGI"]]
    hits = hits.drop(columns=["ID_ROW"], errors="ignore").merge(
        attrs,
        on="rgiid",
        how="left",
        suffixes=("", "_attr"),
    )
    for col in ["O1Region", "ID_RGI"]:
        attr_col = f"{col}_attr"
        if attr_col in hits.columns:
            hits[col] = hits[col].fillna(hits[attr_col])
            hits = hits.drop(columns=[attr_col])

    return _finalize_selected_rgi(hits)


def selected_rgi_area_km2(selected_rgi: pd.DataFrame) -> float:
    """Return the selected RGI intersection area in km2."""
    if selected_rgi.empty or "weight_area" not in selected_rgi.columns:
        return 0.0
    weight_area = pd.to_numeric(selected_rgi["weight_area"], errors="coerce").fillna(0.0)
    return float(weight_area.sum() / 1e6)


def non_glacier_geometry(
    geometry: BaseGeometry,
    rgi_shp: str = DEFAULT_RGI_V6_SHP,
    simplify_tolerance_m: float | None = None,
) -> BaseGeometry:
    """Return basin geometry with local RGI v6 glacier polygons removed."""
    basin = gpd.GeoDataFrame({"_id": [1]}, geometry=[geometry], crs="EPSG:4326")
    hits = _rgi_hits_for_geometry(geometry, rgi_shp=rgi_shp)
    if hits.empty:
        return geometry

    area_crs = _area_crs_for_geometry(geometry)
    basin_geom = basin.to_crs(area_crs).geometry.iloc[0]
    glacier_parts: list[BaseGeometry] = []
    for hit_geom in hits.to_crs(area_crs).geometry:
        clipped = _polygonal_geometry(hit_geom.intersection(basin_geom))
        if clipped is not None and not clipped.is_empty:
            glacier_parts.append(clipped)
    if not glacier_parts:
        return geometry

    glacier_union = unary_union(glacier_parts)
    if simplify_tolerance_m is not None and float(simplify_tolerance_m) > 0:
        glacier_union = glacier_union.simplify(float(simplify_tolerance_m), preserve_topology=True)

    without_glacier = _polygonal_geometry(basin_geom.difference(glacier_union))
    if without_glacier is None or without_glacier.is_empty:
        raise ValueError("Non-glacier basin geometry is empty after removing local RGI v6 glaciers.")

    return gpd.GeoSeries([without_glacier], crs=area_crs).to_crs("EPSG:4326").iloc[0]


def _geometry_from_raster_mask(mask: np.ndarray, transform, crs, label: str) -> gpd.GeoDataFrame:
    if not mask.any():
        raise ValueError(f"{label} has no active raster cells to polygonize.")
    if crs is None:
        raise ValueError(f"{label} raster has no CRS; cannot reproject boundary.")

    values = mask.astype("uint8")
    geoms = [shape(geom) for geom, value in shapes(values, mask=mask, transform=transform) if int(value) == 1]
    if not geoms:
        raise ValueError(f"Could not polygonize active cells from {label}.")
    return gpd.GeoDataFrame({"value": [1]}, geometry=[unary_union(geoms)], crs=crs).to_crs("EPSG:4326")


def _write_optional_geometry(gdf: gpd.GeoDataFrame, output_shp: str | None) -> None:
    if output_shp is not None:
        out_path = to_wsl_path(output_shp)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        gdf.to_file(out_path)


def clone_map_boundary_geometry(
    clone_map: str,
    output_shp: str | None = None,
) -> BaseGeometry:
    """Polygonize SPHY clone.map cells with value 1 and return an EPSG:4326 geometry."""
    clone_path = to_wsl_path(clone_map)
    if not os.path.exists(clone_path):
        raise FileNotFoundError(f"SPHY clone.map not found: {clone_path}")

    with rasterio.open(clone_path) as src:
        arr = src.read(1)
        mask = arr == 1
        gdf = _geometry_from_raster_mask(mask, src.transform, src.crs, clone_path)

    _write_optional_geometry(gdf, output_shp)
    return gdf.geometry.iloc[0]


def _clone_active_mod_ids_and_cell_area(clone_map: str) -> tuple[set[int], float]:
    clone_path = to_wsl_path(clone_map)
    if not os.path.exists(clone_path):
        raise FileNotFoundError(f"SPHY clone.map not found: {clone_path}")
    with rasterio.open(clone_path) as src:
        arr = src.read(1)
        cell_area_m2 = abs(float(src.transform.a) * float(src.transform.e))
    active = arr == 1
    if not active.any():
        raise ValueError(f"SPHY clone.map has no active cells with value 1: {clone_path}")
    mod_ids = np.arange(1, arr.size + 1, dtype=np.int64).reshape(arr.shape)
    return set(mod_ids[active].astype(int).tolist()), cell_area_m2


def _clone_glacier_mod_ids_and_cell_area(
    clone_map: str,
    glacier_grid_map: str,
) -> tuple[set[int], float]:
    clone_path = to_wsl_path(clone_map)
    glacier_grid_path = to_wsl_path(glacier_grid_map)
    if not os.path.exists(clone_path):
        raise FileNotFoundError(f"SPHY clone.map not found: {clone_path}")
    if not os.path.exists(glacier_grid_path):
        raise FileNotFoundError(f"SPHY glacier-grid map not found: {glacier_grid_path}")

    with rasterio.open(clone_path) as clone_src, rasterio.open(glacier_grid_path) as glacier_src:
        clone_arr = clone_src.read(1)
        glacier_arr = glacier_src.read(1)
        if clone_arr.shape != glacier_arr.shape:
            raise ValueError(
                "SPHY clone.map and glacier-grid map have different shapes: "
                f"{clone_path} {clone_arr.shape} vs {glacier_grid_path} {glacier_arr.shape}"
            )
        if clone_src.transform != glacier_src.transform:
            raise ValueError("SPHY clone.map and glacier-grid map have different transforms.")
        if glacier_src.crs is not None and clone_src.crs != glacier_src.crs:
            raise ValueError("SPHY clone.map and glacier-grid map have different CRS.")
        cell_area_m2 = abs(float(clone_src.transform.a) * float(clone_src.transform.e))
        glacier_valid = np.isfinite(glacier_arr) & (glacier_arr > 0)
        if glacier_src.nodata is not None:
            glacier_valid &= glacier_arr != glacier_src.nodata
        active = (clone_arr == 1) & glacier_valid
        if not active.any():
            raise NoModelGlaciersError(
                "No SPHY glacier-grid cells (model_ID2.map) lie in active clone.map cells: "
                "the model has no glacier, so no GMB observation can be built."
            )
        mod_ids = set(glacier_arr[active].astype(int).tolist())
    return mod_ids, cell_area_m2


def glacier_csv_has_basin_fraction(glacier_csv: str) -> bool:
    """True when glacier.csv is clipped to the basin polygon (has a BASIN_FRAC column)."""
    csv_path = to_wsl_path(glacier_csv)
    if not os.path.exists(csv_path):
        return False
    columns = pd.read_csv(csv_path, nrows=0).columns
    return any(str(col).strip().lower() == "basin_frac" for col in columns)


def select_rgi_by_glacier_csv(
    glacier_csv: str,
    clone_map: str | None = None,
    glacier_grid_map: str | None = None,
    inventory: str | None = None,
) -> pd.DataFrame:
    """RGI glaciers of the SPHY glacier.csv with weight_area = sum of FRAC_GLAC x BASIN_FRAC x cell area [m2]."""
    csv_path = to_wsl_path(glacier_csv)
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"SPHY glacier.csv not found: {csv_path}")

    inventory = _check_inventory(inventory or model_glacier_inventory(os.path.dirname(csv_path)))
    df = pd.read_csv(csv_path)
    if df.empty:
        raise NoModelGlaciersError(f"SPHY glacier.csv has no glacier rows (glacier-free model): {csv_path}")
    lower_map = {str(col).strip().lower(): col for col in df.columns}
    required = ["glac_id", "o1region", "id_rgi"]
    missing = [col for col in required if col not in lower_map]
    if missing:
        raise ValueError(f"SPHY glacier.csv missing required columns: {missing}")
    if clone_map is not None:
        mod_col = lower_map.get("mod_id")
        if mod_col is None:
            raise ValueError("SPHY glacier.csv missing required column for clone filtering: MOD_ID")
        if glacier_grid_map is not None:
            active_mod_ids, cell_area_m2 = _clone_glacier_mod_ids_and_cell_area(
                clone_map,
                glacier_grid_map,
            )
        else:
            active_mod_ids, cell_area_m2 = _clone_active_mod_ids_and_cell_area(clone_map)
        df = df[pd.to_numeric(df[mod_col], errors="coerce").astype("Int64").isin(active_mod_ids)].copy()
        if df.empty:
            raise NoModelGlaciersError(
                "No SPHY glacier.csv rows intersect active clone.map cells (no glacier inside the model). "
                "If glaciers were expected, check that glacier.csv and clone.map were generated on the same grid."
            )
    else:
        cell_area_m2 = 1.0

    work = pd.DataFrame(
        {
            "ID_ROW": pd.to_numeric(df[lower_map["glac_id"]], errors="coerce"),
            "O1Region": pd.to_numeric(df[lower_map["o1region"]], errors="coerce"),
            "ID_RGI": pd.to_numeric(df[lower_map["id_rgi"]], errors="coerce"),
        }
    )
    frac_col = lower_map.get("frac_glac")
    basin_frac_col = lower_map.get("basin_frac")
    if frac_col is None:
        work["weight_area"] = 1.0
    else:
        # FRAC_GLAC is relative to the in-basin part of the cell (BASIN_FRAC, 1 when absent).
        frac = pd.to_numeric(df[frac_col], errors="coerce").fillna(0.0)
        if basin_frac_col is not None:
            frac = frac * pd.to_numeric(df[basin_frac_col], errors="coerce").fillna(0.0)
        work["weight_area"] = frac * cell_area_m2

    grouped = (
        work.dropna(subset=["ID_ROW", "O1Region", "ID_RGI"])
        .groupby(["O1Region", "ID_RGI", "ID_ROW"], as_index=False)["weight_area"]
        .sum()
    )
    grouped = grouped[grouped["weight_area"] > 0].copy()
    grouped["rgiid"] = [
        rgiid_from_parts(region, glacier_id, inventory)
        for region, glacier_id in zip(grouped["O1Region"], grouped["ID_RGI"])
    ]
    return _finalize_selected_rgi(grouped, inventory)


def _finalize_selected_rgi(df: pd.DataFrame, inventory: str = "rgi6") -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["O1Region", "ID_RGI", "ID_ROW", "rgiid", "weight_area"])
    out = _normalize_rgi_columns(df, inventory)
    if "weight_area" not in out.columns:
        out["weight_area"] = 1.0
    out["weight_area"] = pd.to_numeric(out["weight_area"], errors="coerce").fillna(0.0)
    out = out[out["weight_area"] > 0].copy()
    cols = ["O1Region", "ID_RGI", "ID_ROW", "rgiid", "weight_area"]
    out = out[cols].drop_duplicates(subset=["rgiid"]).sort_values(["O1Region", "ID_RGI"])
    return out.reset_index(drop=True)


# Uncertainty of the basin-mean GMB (GMB_ERROR_AGGREGATION):
#   correlated: area-weighted mean of the glacier errors (upper bound);
#   independent: sqrt(sum (w_i err_i)^2) / sum w_i (lower bound);
#   hugonnet: propagation of Hugonnet et al. (2021, Nature 592, Methods, Eqs. 3-6) as coded in pyddem:
#     sigma_dh(t)^2 = sum_k sum_i sum_j rho_k(d_ij) e_ik(t) e_jk(t) A_i A_j / A^2 with the spherical
#     correlation rho_k for the ranges 0.15, 2, 5, 20, 50 and 200 km (columns err_corr_*); a period
#     adds the variances of both dates; then the outline error (15 m buffer, perc_err_cont), the density
#     850 +/- 60 kg m-3 (Huss 2013) and a 1 % area term of the rate. The rest of err_dh not in err_corr_*
#     is added as independent between glaciers. Inputs: the per-glacier cumulative series
#     (doi:10.6096/13) at the dates nearest 1 January (HUGONNET_CUMUL_CSV).
GMB_ERROR_AGGREGATIONS = ("correlated", "independent", "hugonnet")
DEFAULT_GMB_ERROR_AGGREGATION = "hugonnet"  # as in hydromodel_config.py
DEFAULT_HUGONNET_CUMUL_CSV = str(_DATABASE_ROOT / "Glacier" / "Hugonnet_massdata" / "pergla_cumul_annual.csv")
HUGONNET_CORR_RANGES_M = (150.0, 2000.0, 5000.0, 20000.0, 50000.0, 200000.0)
HUGONNET_ERR_CORR_COLUMNS = tuple(f"err_corr_{int(r)}" for r in HUGONNET_CORR_RANGES_M)
HUGONNET_DENSITY_RATIO = 0.85        # 850 kg m-3 / 1000 kg m-3
HUGONNET_DENSITY_RATIO_ERR = 0.06    # 60 kg m-3 / 1000 kg m-3
HUGONNET_RATE_AREA_ERR_FRACTION = 0.01
PYDDEM_EARTH_RADIUS_M = 6373000.0    # spstats_tools.distance_latlon
HUGONNET_CUMUL_COLUMNS = ("rgiid", "time", "dh", "err_dh", *HUGONNET_ERR_CORR_COLUMNS, "perc_err_cont", "lat", "lon")


def gmb_error_aggregation_method(error_aggregation: str = DEFAULT_GMB_ERROR_AGGREGATION) -> str:
    """Manifest label of the GMB aggregation of an error method."""
    method = _check_error_aggregation(error_aggregation)
    if method == "correlated":
        return _HUGONNET_BASE_AGGREGATION_METHOD
    return f"{_HUGONNET_BASE_AGGREGATION_METHOD}+err_{method}"


def _check_error_aggregation(error_aggregation: str) -> str:
    method = str(error_aggregation).strip().lower()
    if method not in GMB_ERROR_AGGREGATIONS:
        raise ValueError(
            f"GMB_ERROR_AGGREGATION must be one of {GMB_ERROR_AGGREGATIONS}, got {error_aggregation!r}."
        )
    return method


try:
    from config import GMB_ERROR_AGGREGATION
except ImportError:
    GMB_ERROR_AGGREGATION = DEFAULT_GMB_ERROR_AGGREGATION
GMB_ERROR_AGGREGATION = _check_error_aggregation(GMB_ERROR_AGGREGATION)
try:
    from config import HUGONNET_CUMUL_CSV
except ImportError:
    HUGONNET_CUMUL_CSV = DEFAULT_HUGONNET_CUMUL_CSV
HUGONNET_GMB_AGGREGATION_METHOD = gmb_error_aggregation_method(GMB_ERROR_AGGREGATION)


def spherical_correlation(distance: np.ndarray, corr_range: float) -> np.ndarray:
    """Correlation of a spherical variogram with range ``corr_range`` (pyddem kernel_sph)."""
    h = np.asarray(distance, dtype=float) / float(corr_range)
    return np.where(h < 1.0, 1.0 - 1.5 * h + 0.5 * h ** 3, 0.0)


def great_circle_distance_matrix(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Pairwise haversine distances (m) between centroids (pyddem distance_latlon, R = 6373 km)."""
    phi = np.radians(np.asarray(lat, dtype=float))
    lam = np.radians(np.asarray(lon, dtype=float))
    dphi = phi[:, None] - phi[None, :]
    dlam = lam[:, None] - lam[None, :]
    a = np.sin(dphi / 2) ** 2 + np.cos(phi)[:, None] * np.cos(phi)[None, :] * np.sin(dlam / 2) ** 2
    return 2.0 * PYDDEM_EARTH_RADIUS_M * np.arctan2(np.sqrt(a), np.sqrt(np.clip(1.0 - a, 0.0, None)))


def double_sum_covariance(
    err_corr: np.ndarray,
    weights: np.ndarray,
    distance: np.ndarray,
    ranges: tuple[float, ...] = HUGONNET_CORR_RANGES_M,
) -> np.ndarray:
    """Variance of the weighted mean per range k (Hugonnet et al. 2021, Eq. 6).

    err_corr: (n glaciers, K ranges) glacier-integrated errors; weights: areas
    A_i; distance: (n, n) centroid distances. Returns the K variances
    sum_i sum_j rho_k(d_ij) e_ik e_jk A_i A_j / (sum A)^2.
    """
    err = np.nan_to_num(np.asarray(err_corr, dtype=float), nan=0.0)
    w = np.asarray(weights, dtype=float)
    total = float(w.sum())
    out = np.zeros(len(ranges))
    for k, corr_range in enumerate(ranges):
        ew = err[:, k] * w
        out[k] = float(ew @ spherical_correlation(distance, corr_range) @ ew) / total ** 2
    return out


def _nearest_time_per_year(times: pd.Series, years: list[int]) -> dict[int, pd.Timestamp]:
    """Date of the cumulative series nearest to 1 January of each year (pyddem 'closest date')."""
    unique = pd.DatetimeIndex(sorted(pd.to_datetime(times.dropna().unique())))
    if unique.empty:
        return {}
    out = {}
    for year in years:
        target = pd.Timestamp(f"{int(year)}-01-01")
        out[int(year)] = unique[int(np.argmin(np.abs((unique - target).days)))]
    return out


def extract_hugonnet_cumul_annual(cumul_csv: str, output_csv: str, years: range = range(2000, 2021),
                                  rgi_prefixes: tuple[str, ...] | None = None) -> int:
    """Reduce dh_<regions>_rgi60_pergla_cumul.csv (doi:10.6096/13) to the dates nearest 1 January; returns rows written."""
    times = pd.read_csv(to_wsl_path(cumul_csv), usecols=["time"])["time"]
    keep = {t.strftime("%Y-%m-%d") for t in _nearest_time_per_year(times, list(years)).values()}
    rows = 0
    out_path = to_wsl_path(output_csv)
    with atomic_output(out_path) as temp_path:
        header = True
        for chunk in pd.read_csv(to_wsl_path(cumul_csv), usecols=list(HUGONNET_CUMUL_COLUMNS) + ["area"],
                                 dtype={"rgiid": "string", "time": "string"}, chunksize=1_000_000):
            chunk = chunk[chunk["time"].isin(keep)]
            if rgi_prefixes:
                chunk = chunk[chunk["rgiid"].str.startswith(tuple(rgi_prefixes), na=False)]
            chunk.to_csv(temp_path, mode="w" if header else "a", header=header, index=False)
            header = False
            rows += len(chunk)
    return rows


def read_hugonnet_cumul_components(cumul_csv: str, rgiids: set[str], years: list[int]) -> pd.DataFrame:
    """err_dh, err_corr_*, perc_err_cont and centroid of each glacier at the dates nearest 1 January of ``years``."""
    path = to_wsl_path(cumul_csv)
    if not os.path.exists(path):
        raise FileNotFoundError(
            "The Hugonnet GMB observation needs the Hugonnet et al. (2021) per-glacier cumulative "
            f"series with err_corr_* columns (HUGONNET_CUMUL_CSV), not found: {path}. Download "
            "dh_<regions>_rgi60_pergla_cumul.csv from doi:10.6096/13 and reduce it with "
            "local_glacier_gmb.extract_hugonnet_cumul_annual."
        )
    chunks = []
    for chunk in pd.read_csv(path, usecols=list(HUGONNET_CUMUL_COLUMNS), dtype={"rgiid": "string", "time": "string"},
                             chunksize=1_000_000):
        chunk = chunk[chunk["rgiid"].isin(rgiids)]
        if not chunk.empty:
            chunks.append(chunk)
    if not chunks:
        return pd.DataFrame(columns=[*HUGONNET_CUMUL_COLUMNS, "year"])
    df = pd.concat(chunks, ignore_index=True)
    df["time"] = pd.to_datetime(df["time"])
    nearest = _nearest_time_per_year(df["time"], years)
    parts = []
    for year, when in nearest.items():
        part = df[df["time"] == when].copy()
        if abs((when - pd.Timestamp(f"{year}-01-01")).days) > 45:
            continue  # the series does not reach this year
        part["year"] = year
        parts.append(part)
    if not parts:
        return pd.DataFrame(columns=[*HUGONNET_CUMUL_COLUMNS, "year"])
    return pd.concat(parts, ignore_index=True).drop_duplicates(subset=["rgiid", "year"])


def hugonnet_basin_error(
    components_t0: pd.DataFrame,
    components_t1: pd.DataFrame,
    weights: pd.Series,
    dmdtda: float,
    dt_years: float,
    ranges: tuple[float, ...] = HUGONNET_CORR_RANGES_M,
) -> dict[str, float]:
    """1-sigma error of the basin-mean mass change rate [m w.e. yr-1] and its parts (each source alone).

    Parts: dh_corr (Eq. 6 double sum), resid_indep, area (outline buffer), density, area_rate, err (total).
    """
    ids = list(weights.index)
    w = weights.loc[ids].to_numpy(dtype=float)
    total = float(w.sum())
    c0 = components_t0.loc[ids]
    c1 = components_t1.loc[ids]
    corr_cols = [f"err_corr_{int(r)}" for r in ranges]
    distance = great_circle_distance_matrix(c1["lat"].to_numpy(), c1["lon"].to_numpy())

    var_corr = 0.0
    var_resid = 0.0
    for comp in (c0, c1):
        e = comp[corr_cols].to_numpy(dtype=float)
        var_corr += float(double_sum_covariance(e, w, distance, ranges).sum())
        rest = np.clip(comp["err_dh"].to_numpy(dtype=float) ** 2 - np.nansum(e ** 2, axis=1), 0.0, None)
        var_resid += float(np.nansum(rest * w ** 2)) / total ** 2

    rho, rho_err = HUGONNET_DENSITY_RATIO, HUGONNET_DENSITY_RATIO_ERR
    dh = float(dmdtda) / rho * float(dt_years)                     # basin cumulative elevation change (m)
    pc = float(np.nansum(c0["perc_err_cont"].to_numpy(dtype=float) * w)) / total / 100.0
    var_dh = var_corr + var_resid
    var_dv = var_dh + (dh * pc) ** 2
    var_dm = rho ** 2 * var_dv + (rho_err * dh) ** 2
    area_rate = HUGONNET_RATE_AREA_ERR_FRACTION * abs(float(dmdtda))
    err = float(np.sqrt(var_dm / dt_years ** 2 + area_rate ** 2))
    return {
        "err": err,
        "dh_corr": rho * np.sqrt(var_corr) / dt_years,
        "resid_indep": rho * np.sqrt(var_resid) / dt_years,
        "area": rho * abs(dh) * pc / dt_years,
        "density": rho_err * abs(dh) / dt_years,
        "area_rate": area_rate,
        "outline_error_fraction": pc,
    }


def _glacier_period_rates(c0: pd.DataFrame, c1: pd.DataFrame, dt_years: float) -> tuple[pd.Series, pd.Series]:
    """Per-glacier rate and 1-sigma error [m w.e. yr-1] between two dates (pyddem aggregate_df_int_time)."""
    rho, rho_err = HUGONNET_DENSITY_RATIO, HUGONNET_DENSITY_RATIO_ERR
    dh = c1["dh"] - c0["dh"]
    pc = c0["perc_err_cont"] / 100.0
    err_dh = np.sqrt(c1["err_dh"] ** 2 + c0["err_dh"] ** 2)
    err_dv = np.sqrt(err_dh ** 2 + (dh * pc) ** 2)
    err_dm = np.sqrt((rho * err_dv) ** 2 + (rho_err * dh) ** 2)
    return rho * dh / dt_years, np.sqrt(err_dm ** 2 + (pc * rho * dh) ** 2) / dt_years


def _period_rows(components: pd.DataFrame, weights: pd.Series, period_start: int, period_end: int,
                 error_method: str, strict: bool) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(GMB row, error-table row) of one period from the cumulative components, or None (strict=False only)."""
    c0 = components[components["year"] == period_start].set_index("rgiid")
    c1 = components[components["year"] == period_end].set_index("rgiid")
    ids = weights.index[weights.index.isin(c0.index[c0[["dh", "err_dh"]].notna().all(axis=1)])
                        & weights.index.isin(c1.index[c1[["dh", "err_dh"]].notna().all(axis=1)])]
    total = float(weights.sum())
    covered = float(weights.loc[ids].sum())
    missing_fraction = 1.0 - covered / total if total > 0 else 1.0
    if ids.empty or missing_fraction > float(GMB_MAX_DROPPED_AREA_FRACTION):
        if not strict:
            return None
        raise ValueError(
            f"Hugonnet GMB {period_start}-{period_end}: {missing_fraction:.1%} of the weighted glacier area has no "
            f"cumulative dh/err_dh at both dates in HUGONNET_CUMUL_CSV (limit GMB_MAX_DROPPED_AREA_FRACTION = "
            f"{GMB_MAX_DROPPED_AREA_FRACTION:.0%}).")
    dt = float(period_end - period_start)
    val_g, err_g = _glacier_period_rates(c0.loc[ids], c1.loc[ids], dt)
    w = weights.loc[ids]
    value = float((val_g * w).sum() / w.sum())
    errors = {
        "correlated": float((err_g * w).sum() / w.sum()),
        "independent": float(np.sqrt(((err_g * w) ** 2).sum()) / w.sum()),
    }
    label = f"{period_start}-{period_end}"
    note = gmb_period_note(period_start, period_end)
    error_row: dict[str, Any] = {"period": label, "value": value, "err_correlated": errors["correlated"],
                                 "err_independent": errors["independent"], "glacier_area_fraction": 1.0 - missing_fraction}
    if error_method == "hugonnet":
        block = pd.DataFrame({"rgiid": ids, "weight_area": w.to_numpy(), "err_dmdtda": err_g.to_numpy()})
        parts = _hugonnet_period_error(block, components, period_start, period_end, value)
        errors["hugonnet"] = parts["err"]
        error_row.update({"err_hugonnet": parts["err"],
                          **{f"hugonnet_{key}": val for key, val in parts.items() if key != "err"}})
    error_row["err_method"] = error_method
    error_row["note"] = note
    return {"period": label, "value": value, "err": errors[error_method], "years": int(dt), "note": note}, error_row


def aggregate_hugonnet_gmb(
    selected_rgi: pd.DataFrame,
    periods: Any,
    error_aggregation: str | None = None,
    hugonnet_cumul_csv: str | None = None,
    annual: bool = True,
) -> GMBResult:
    """Basin-mean Hugonnet GMB [m w.e. yr-1] of the periods: area-weighted glacier rates and their 1-sigma error.

    Glaciers without dh/err_dh at a period date are dropped; ``annual`` adds one-year rates (report only).
    """
    error_method = _check_error_aggregation(error_aggregation or GMB_ERROR_AGGREGATION)
    hugonnet_cumul_csv = hugonnet_cumul_csv or HUGONNET_CUMUL_CSV
    period_specs = parse_gmb_periods(periods)
    _require_rgi6(selected_rgi, "The Hugonnet et al. (2021) GMB")
    selected = _finalize_selected_rgi(selected_rgi)
    selected_count = len(selected)
    if selected.empty:
        raise NoModelGlaciersError("No RGI v6 glaciers were selected for Hugonnet GMB aggregation (no glacier area).")

    period_years = sorted({y for spec in period_specs for y in spec})
    years = sorted(set(period_years) | (set(range(HUGONNET_FIRST_YEAR, HUGONNET_LAST_YEAR + 1)) if annual else set()))
    path = to_wsl_path(hugonnet_cumul_csv)
    if not os.path.exists(path):
        raise FileNotFoundError(
            "The Hugonnet GMB observation needs the Hugonnet et al. (2021) per-glacier cumulative series "
            f"(HUGONNET_CUMUL_CSV), not found: {path}. Download dh_<regions>_rgi60_pergla_cumul.csv from "
            "doi:10.6096/13 and reduce it with local_glacier_gmb.extract_hugonnet_cumul_annual.")
    components = read_hugonnet_cumul_components(path, set(selected["rgiid"].astype(str)), years)
    if components.empty:
        raise ValueError(
            "None of the selected RGI v6 glaciers were found in the Hugonnet cumulative series "
            f"{path}; check that HUGONNET_CUMUL_CSV covers the RGI regions of the basin.")

    # A glacier is used when it has dh/err_dh at every date of the calibration periods.
    complete = None
    for year in period_years:
        part = components[components["year"] == year]
        ok = set(part.loc[part[["dh", "err_dh"]].notna().all(axis=1), "rgiid"].astype(str))
        complete = ok if complete is None else complete & ok
    complete = complete or set()
    is_complete = selected["rgiid"].astype(str).isin(complete)
    retained = selected[is_complete].copy()
    dropped = pd.DataFrame({
        "rgiid": selected.loc[~is_complete, "rgiid"].astype(str),
        "O1Region": selected.loc[~is_complete, "O1Region"],
        "ID_RGI": selected.loc[~is_complete, "ID_RGI"],
        "ID_ROW": selected.loc[~is_complete, "ID_ROW"],
        "missing_periods": ",".join(f"{a}-{b}" for a, b in period_specs),
    })
    if retained.empty:
        raise ValueError(
            "All selected glaciers were dropped because the Hugonnet cumulative series has no dh/err_dh at "
            f"the dates of the GMB periods {', '.join(f'{a}-{b}' for a, b in period_specs)}.")

    weights = retained.set_index("rgiid")["weight_area"].astype(float)
    period_rows: list[dict[str, Any]] = []
    error_rows: list[dict[str, Any]] = []
    for period_start, period_end in period_specs:
        row, error_row = _period_rows(components, weights, period_start, period_end, error_method, strict=True)
        period_rows.append(row)
        error_rows.append(error_row)
    annual_rows: list[dict[str, Any]] = []
    if annual:
        for year in range(HUGONNET_FIRST_YEAR, HUGONNET_LAST_YEAR):
            rows = _period_rows(components, weights, year, year + 1, error_method, strict=False)
            if rows is not None:
                annual_rows.append({**rows[0], "glacier_area_fraction": rows[1]["glacier_area_fraction"]})

    gmb = pd.DataFrame(period_rows, columns=["period", "value", "err", "years", "note"])
    error_table = pd.DataFrame(error_rows)
    annual_table = pd.DataFrame(annual_rows, columns=["period", "value", "err", "years", "note",
                                                      "glacier_area_fraction"])
    rgi_codes = retained[["O1Region", "ID_RGI", "ID_ROW"]].copy()
    for col in RGI_REQUIRED_COLUMNS:
        rgi_codes[col] = pd.to_numeric(rgi_codes[col], errors="coerce").astype("Int64")
    rgi_codes = rgi_codes.sort_values(["O1Region", "ID_RGI"]).reset_index(drop=True)
    total_weight = float(pd.to_numeric(selected["weight_area"], errors="coerce").fillna(0.0).sum())
    retained_weight = float(weights.sum())
    dropped_fraction = (total_weight - retained_weight) / total_weight if total_weight > 0 else 0.0
    return GMBResult(
        rgi_codes=rgi_codes,
        gmb=gmb,
        dropped_missing=dropped.reset_index(drop=True),
        selected_count=selected_count,
        retained_count=len(retained),
        dropped_area_fraction=max(0.0, dropped_fraction),
        error_table=error_table,
        annual=annual_table,
    )


def _hugonnet_period_error(
    block: pd.DataFrame,
    components: pd.DataFrame,
    period_start: int,
    period_end: int,
    value: float,
) -> dict[str, float]:
    """Hugonnet-type error of one period; glaciers without cumulative components enter as independent."""
    weights = block.set_index("rgiid")["weight_area"].astype(float)
    weights = weights[weights > 0]
    c0 = components[components["year"] == period_start].set_index("rgiid")
    c1 = components[components["year"] == period_end].set_index("rgiid")
    needed = ["err_dh", *HUGONNET_ERR_CORR_COLUMNS, "perc_err_cont", "lat", "lon"]
    ok0 = c0.index[c0[needed].notna().all(axis=1)]
    ok1 = c1.index[c1[needed].notna().all(axis=1)]
    covered = weights.index[weights.index.isin(ok0) & weights.index.isin(ok1)]
    missing = weights.index.difference(covered)
    total = float(weights.sum())
    covered_weight = float(weights.loc[covered].sum())
    missing_fraction = 1.0 - covered_weight / total if total > 0 else 1.0
    if covered.empty or missing_fraction > float(GMB_MAX_DROPPED_AREA_FRACTION):
        raise ValueError(
            f"GMB_ERROR_AGGREGATION = 'hugonnet': {len(missing)} glaciers ({missing_fraction:.1%} of the weighted "
            f"area) have no cumulative err_corr_* components for {period_start}-{period_end} in HUGONNET_CUMUL_CSV."
        )
    parts = hugonnet_basin_error(c0.loc[covered], c1.loc[covered], weights.loc[covered], value,
                                 float(period_end - period_start))
    # Covered-glacier parts scaled to the whole basin; glaciers without components added as independent.
    scale = covered_weight / total
    for key in ("dh_corr", "resid_indep"):
        parts[key] *= scale
    err_missing = 0.0
    if len(missing):
        err_glacier = block.set_index("rgiid").loc[missing, "err_dmdtda"].astype(float)
        err_missing = float(np.sqrt(((err_glacier * weights.loc[missing]) ** 2).sum())) / total
    var_total = (parts["dh_corr"] ** 2 + parts["resid_indep"] ** 2 + parts["area"] ** 2
                 + parts["density"] ** 2 + parts["area_rate"] ** 2 + err_missing ** 2)
    parts["err"] = float(np.sqrt(var_total))
    parts["missing_indep"] = err_missing
    parts["missing_area_fraction"] = missing_fraction
    return parts


def write_gmb_workbook(
    output_xlsx: str,
    result: GMBResult,
    manifest: dict[str, Any] | None = None,
) -> None:
    out_path = to_wsl_path(output_xlsx)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    # Remove the old manifest first, so a failed write leaves no matching manifest.
    stale_manifest = manifest_path_for(out_path)
    if os.path.exists(stale_manifest):
        os.remove(stale_manifest)
    with atomic_output(out_path) as temp_path, pd.ExcelWriter(temp_path) as writer:
        result.rgi_codes.to_excel(writer, sheet_name="RGIcode", index=False)
        result.gmb.to_excel(writer, sheet_name="GMB", index=False)
        if result.error_table is not None and not result.error_table.empty:
            result.error_table.to_excel(writer, sheet_name="GMB_err", index=False)
        if result.annual is not None and not result.annual.empty:
            result.annual.to_excel(writer, sheet_name="GMB_annual", index=False)
        if result.validation_annual is not None and not result.validation_annual.empty:
            result.validation_annual.to_excel(writer, sheet_name=BARANDUN_VALIDATION_SHEET, index=False)
        if result.inventory_area:
            pd.DataFrame([result.inventory_area]).to_excel(writer, sheet_name=INVENTORY_AREA_SHEET, index=False)
        if result.barandun_mapping:
            pd.DataFrame([result.barandun_mapping]).to_excel(writer, sheet_name=BARANDUN_RGI7_SHEET, index=False)
    if manifest is not None:
        write_json_manifest(manifest_path_for(out_path), manifest)


# RGI 7.0 models: the observation is the GMB of the RGI 6.0 glaciers inside the model boundary, the
# simulation the mean of all model glaciers; the inventory area difference is reported, not added to err.
INVENTORY_AREA_SHEET = "inventory_area"
GMB_BASIN_SCALE_METHOD = "rgi6_basin_scale"
GMB_INVENTORY_AREA_NOTE_FRACTION = 0.08
try:
    from config import GMB_INVENTORY_AREA_WARNING_FRACTION
except ImportError:
    GMB_INVENTORY_AREA_WARNING_FRACTION = 0.10


def model_gmb_boundary_geometry(input_dir: str) -> tuple[BaseGeometry, str]:
    """(EPSG:4326 boundary, label) of the RGI 6.0 observation glaciers: the basin polygon inside the clone, else the clone."""
    folder = to_wsl_path(input_dir)
    clone = clone_map_boundary_geometry(os.path.join(folder, "clone.map"))
    polygon = os.path.join(folder, "basin_polygon.shp")
    if glacier_csv_has_basin_fraction(os.path.join(folder, "glacier.csv")) and os.path.exists(polygon):
        basin = _read_vector_quiet(polygon)
        basin = basin.set_crs("EPSG:4326") if basin.crs is None else basin.to_crs("EPSG:4326")
        geometry = _polygonal_geometry(unary_union(list(basin.geometry)).intersection(clone))
        if geometry is None or geometry.is_empty:
            raise ValueError(f"{polygon} does not overlap the clone cells.")
        return geometry, "basin_polygon.shp inside clone.map (BASIN_FRAC glacier.csv)"
    return clone, "clone.map cells (whole-cell glacier.csv)"


def inventory_area_record(model_selection: pd.DataFrame, observation_selection: pd.DataFrame,
                          model_inventory: str = "rgi7") -> dict[str, Any]:
    """RGI 6.0 observation area (inside the boundary) vs the model reference area of the model glaciers."""
    model_km2 = float(pd.to_numeric(model_selection["weight_area"]).sum()) / 1e6
    obs_km2 = float(pd.to_numeric(observation_selection["weight_area"]).sum()) / 1e6
    difference = model_km2 / obs_km2 - 1.0 if obs_km2 > 0 else float("nan")
    level = ("warning" if abs(difference) > GMB_INVENTORY_AREA_WARNING_FRACTION
             else "near_threshold" if abs(difference) >= GMB_INVENTORY_AREA_NOTE_FRACTION else "ok")
    return {"observation_inventory": "rgi6", "model_inventory": model_inventory,
            "rgi6_obs_km2": round(obs_km2, 3), "model_km2": round(model_km2, 3),
            "rgi6_obs_glaciers": int(len(observation_selection)), "model_glaciers": int(len(model_selection)),
            "difference_fraction": round(difference, 4), "warning_fraction": GMB_INVENTORY_AREA_WARNING_FRACTION,
            "level": level}


def report_inventory_area(label: str, record: dict[str, Any]) -> str:
    """Print the area line (always), a WARNING above the limit, a note close to it; return the line."""
    model_label = RGI_INVENTORIES[record["model_inventory"]]["label"]
    line = (f"GMB inventory ({label}): observation RGI 6.0 (Hugonnet) {record['rgi6_obs_km2']:.1f} km2 "
            f"({record['rgi6_obs_glaciers']} glaciers inside the model boundary), model {model_label} "
            f"{record['model_km2']:.1f} km2 ({record['model_glaciers']} glaciers), "
            f"{record['difference_fraction']:+.1%}.")
    print(line)
    limit = record["warning_fraction"]
    if record["level"] == "warning":
        print(f"WARNING: {label}: the {model_label} glacier area differs by {record['difference_fraction']:+.1%} from "
              f"the RGI 6.0 area of the GMB observation (more than {limit:.0%}); the simulated basin GMB and the "
              "observed one describe different glacier areas. Consider RGI 6.0 outlines for this basin.")
    elif record["level"] == "near_threshold":
        print(f"{label}: the inventory area difference {record['difference_fraction']:+.1%} is near the "
              f"warning threshold ({limit:.0%}).")
    return line


# Barandun et al. (2021) with RGI 7.0 outlines: the Barandun RGI 6.0 subset is compared with the RGI 7.0
# glaciers S7 that overlap it by at least BARANDUN_RGI7_MIN_FRACTION of their area (RGI 7.0 - 6.0 link
# table). S7 is used within BARANDUN_RGI7_LIMITS: area difference q_A, overlap share q_O and share q_F
# overlapping other RGI 6.0 glaciers; otherwise the Hugonnet basin mean is used.
BARANDUN_RGI7_SHEET = "barandun_rgi7_mapping"
BARANDUN_RGI7_MIN_FRACTION = 0.5
BARANDUN_RGI7_LIMITS = {"q_area_abs_max": 0.10, "q_overlap_min": 0.80, "q_foreign_max": 0.10}
DEFAULT_RGI7_RGI6_LINKS_CSV = str(_DATABASE_ROOT / "Glacier" / "World" / "RGIV7" / "rgi7_rgi6_links_TP.csv")
try:
    from config import RGI7_RGI6_LINKS_CSV
except ImportError:
    RGI7_RGI6_LINKS_CSV = DEFAULT_RGI7_RGI6_LINKS_CSV


def map_barandun_to_rgi7(barandun_rgi6: pd.DataFrame, model_selection: pd.DataFrame,
                         links_csv: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """(S7 rows of model_selection, quality record) of the basin's Barandun RGI 6.0 glaciers; record["passed"]."""
    path = to_wsl_path(links_csv or RGI7_RGI6_LINKS_CSV)
    if not os.path.exists(path):
        raise FileNotFoundError(f"RGI 7.0 - RGI 6.0 link table (RGI7_RGI6_LINKS_CSV) not found: {path}")
    links = pd.read_csv(path, usecols=["rgi7_id", "rgi6_id", "overlap_area_km2", "rgi7_area_fraction",
                                       "rgi6_area_fraction"])
    b6 = set(barandun_rgi6["rgiid"].astype(str))
    model_ids = set(model_selection["rgiid"].astype(str))
    # q_O denominator: whole area of every Barandun glacier (in-boundary area without any link).
    b6_all = links[links["rgi6_id"].isin(b6)]
    b6_area = (b6_all["overlap_area_km2"] / b6_all["rgi6_area_fraction"]).groupby(b6_all["rgi6_id"]).first()
    unlinked = barandun_rgi6[~barandun_rgi6["rgiid"].astype(str).isin(b6_area.index)]
    b6_area_km2 = float(b6_area.sum()) + float(pd.to_numeric(unlinked["weight_area"]).sum()) / 1e6
    links = links[links["rgi7_id"].isin(model_ids)].copy()
    links["rgi7_area_km2"] = links["overlap_area_km2"] / links["rgi7_area_fraction"]
    links["in_b6"] = links["rgi6_id"].isin(b6)
    area7 = links.groupby("rgi7_id")["rgi7_area_km2"].first()
    overlap_b6 = links[links["in_b6"]].groupby("rgi7_id")["overlap_area_km2"].sum()
    fraction = (overlap_b6 / area7.reindex(overlap_b6.index)).fillna(0.0)
    s7_ids = sorted(fraction[fraction >= BARANDUN_RGI7_MIN_FRACTION].index)
    s7 = model_selection[model_selection["rgiid"].astype(str).isin(s7_ids)].copy()
    in_s7 = links["rgi7_id"].isin(s7_ids)
    area_b6 = float(pd.to_numeric(barandun_rgi6["weight_area"]).sum())
    area_s7 = float(pd.to_numeric(s7["weight_area"]).sum())
    q_area = area_s7 / area_b6 - 1.0 if area_b6 > 0 else float("nan")
    q_overlap = float(links.loc[in_s7 & links["in_b6"], "overlap_area_km2"].sum()) / b6_area_km2 \
        if b6_area_km2 > 0 else 0.0
    s7_whole = float(area7.reindex(s7_ids).sum())
    q_foreign = float(links.loc[in_s7 & ~links["in_b6"], "overlap_area_km2"].sum()) / s7_whole if s7_whole else 1.0
    limits = BARANDUN_RGI7_LIMITS
    passed = bool(len(s7) and abs(q_area) <= limits["q_area_abs_max"] and q_overlap >= limits["q_overlap_min"]
                  and q_foreign <= limits["q_foreign_max"])
    record = {"barandun_rgi6_glaciers": len(b6), "rgi7_glaciers": int(len(s7)),
              "barandun_rgi6_km2": round(area_b6 / 1e6, 3), "rgi7_model_km2": round(area_s7 / 1e6, 3),
              "q_area": round(q_area, 4), "q_overlap": round(q_overlap, 4), "q_foreign": round(q_foreign, 4),
              "min_fraction": BARANDUN_RGI7_MIN_FRACTION, **limits, "passed": passed}
    return s7.reset_index(drop=True), record


def choose_glacier_df(rgi_codes: pd.DataFrame) -> pd.DataFrame:
    """choose_glac_id.csv: O1Region, ID_RGI of the GMB glaciers, and RGIId when they are not RGI 6.0 glaciers."""
    ids = rgi_codes["rgiid"] if "rgiid" in rgi_codes.columns else pd.Series([], dtype=str)
    with_id = any(inventory_of_rgiid(v) != "rgi6" for v in ids.dropna())
    out = rgi_codes[["O1Region", "ID_RGI"] + (["rgiid"] if with_id else [])].copy()
    if with_id:
        out = out.rename(columns={"rgiid": "RGIId"})
    out["O1Region"] = pd.to_numeric(out["O1Region"], errors="coerce").astype("Int64")
    out["ID_RGI"] = pd.to_numeric(out["ID_RGI"], errors="coerce").astype("Int64")
    return out.dropna().drop_duplicates().sort_values(["O1Region", "ID_RGI"]).reset_index(drop=True)


def manifest_path_for(product_path: str) -> str:
    path = Path(product_path)
    return str(path.with_name(f"{path.stem}.manifest.json"))


def write_json_manifest(path: str, manifest: dict[str, Any]) -> None:
    out_path = to_wsl_path(path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=True, sort_keys=True)
        f.write("\n")


def read_json_manifest(path: str) -> dict[str, Any] | None:
    manifest_path = to_wsl_path(path)
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _values_match(stored: Any, wanted: Any, tolerance: float | None) -> bool:
    if tolerance is None:
        return stored == wanted
    if isinstance(wanted, (list, tuple)):
        if not isinstance(stored, (list, tuple)) or len(stored) != len(wanted):
            return False
        return all(_values_match(a, b, tolerance) for a, b in zip(stored, wanted))
    try:
        return abs(float(stored) - float(wanted)) <= tolerance
    except (TypeError, ValueError):
        return stored == wanted


def product_manifest_matches(
    product_path: str,
    expected: dict[str, Any],
    tolerances: dict[str, float] | None = None,
) -> bool:
    """Every expected key matches the product manifest (numbers of ``tolerances`` keys within tolerance)."""
    manifest = read_json_manifest(manifest_path_for(product_path))
    if manifest is None:
        return False
    tolerances = tolerances or {}
    return all(
        key in manifest and _values_match(manifest.get(key), value, tolerances.get(key))
        if key in tolerances else manifest.get(key) == value
        for key, value in expected.items()
    )


def warn_dropped_glaciers(label: str, result: GMBResult) -> None:
    """Report glaciers without complete Hugonnet records; refuse a badly covered GMB."""
    dropped_count = len(result.dropped_missing)
    if result.source == "barandun":
        print(f"Info: {label}: Barandun et al. (2021) GMB from {result.retained_count}/{result.selected_count} "
              f"glaciers, {1.0 - result.dropped_area_fraction:.1%} of the weighted glacier area.")
        return
    if dropped_count == 0:
        return
    examples = ", ".join(result.dropped_missing["rgiid"].astype(str).head(10).tolist())
    fraction = float(result.dropped_area_fraction)
    message = (
        f"{label}: dropped {dropped_count}/{result.selected_count} selected glaciers "
        f"({fraction:.1%} of the weighted glacier area) because the Hugonnet cumulative series has no "
        f"dh/err_dh at a GMB period date. Examples: {examples}"
    )
    if fraction > float(GMB_MAX_DROPPED_AREA_FRACTION):
        raise ValueError(
            message + f". This exceeds GMB_MAX_DROPPED_AREA_FRACTION = {GMB_MAX_DROPPED_AREA_FRACTION:.0%}; "
            "the observed GMB would not represent the basin. Shorten the GMB period or raise the limit."
        )
    level = "WARNING" if fraction > GMB_DROPPED_AREA_WARNING_FRACTION else "Info"
    print(f"{level}: {message}")


# GMB source: Hugonnet et al. (2021) or Barandun et al. (2021, Geophys. Res. Lett. 48, e2020GL092084;
# doi:10.5281/zenodo.4782116): annual mass balance of 1222 glaciers of RGI region 13, hydrological years
# 1999/00-2017/18. Hydrological year Y is compared with the calendar period Y-(Y+1); err = 0.37 m w.e.
# yr-1, fully correlated. The Barandun validation uses the years outside the calibration periods.
GMB_SOURCES = ("hugonnet", "barandun")
DEFAULT_GMB_SOURCE = "hugonnet"
DEFAULT_BARANDUN_CSV = str(_DATABASE_ROOT / "Glacier" / "Barandun" / "Barandun2021_annual_mb.csv")
BARANDUN_SOURCE_NAME = "Barandun2021_annual_mb.csv"
BARANDUN_ERR = 0.37
BARANDUN_FIRST_YEAR = 2000   # calendar period 2000-2001 = hydrological year 1999/00
BARANDUN_END_YEAR = 2019     # exclusive: last period 2018-2019 = hydrological year 2017/18
BARANDUN_AGGREGATION_METHOD = "barandun_annual_area_weighted_mwe_err_0.37_correlated"
# Smallest share of the basin's glacier area in Barandun glaciers; below it Hugonnet is used.
BARANDUN_MIN_AREA_FRACTION = 0.1


class BarandunCoverageError(ValueError):
    """The basin has no or too few Barandun glaciers; the build uses Hugonnet instead."""


def _check_gmb_source(source: str) -> str:
    name = str(source).strip().lower()
    if name not in GMB_SOURCES:
        raise ValueError(f"GMB_SOURCE must be one of {GMB_SOURCES}, got {source!r}.")
    return name


try:
    from config import GMB_SOURCE
except ImportError:
    GMB_SOURCE = DEFAULT_GMB_SOURCE
GMB_SOURCE = _check_gmb_source(GMB_SOURCE)
try:
    from config import BARANDUN_CSV
except ImportError:
    BARANDUN_CSV = DEFAULT_BARANDUN_CSV


def gmb_source_name(source: str | None = None) -> str:
    """Data file name of a GMB source (manifest gmb_source)."""
    return BARANDUN_SOURCE_NAME if _check_gmb_source(source or GMB_SOURCE) == "barandun" else HUGONNET_SOURCE_NAME


def gmb_aggregation_method(source: str | None = None) -> str:
    """Manifest label of the aggregation of a GMB source."""
    if _check_gmb_source(source or GMB_SOURCE) == "barandun":
        return BARANDUN_AGGREGATION_METHOD
    return HUGONNET_GMB_AGGREGATION_METHOD


def gmb_source_manifest(source: str | None = None, calibration_periods: Any = None) -> dict[str, Any]:
    """Manifest entries of the GMB source, data files, error method and Barandun validation years."""
    source = _check_gmb_source(source or GMB_SOURCE)
    entries: dict[str, Any] = {
        "gmb_source": gmb_source_name(source),
        "gmb_aggregation_method": gmb_aggregation_method(source),
        "hugonnet_cumul_source": source_content_signature(HUGONNET_CUMUL_CSV),
        "gmb_error_aggregation": GMB_ERROR_AGGREGATION,
    }
    if source == "barandun" or os.path.exists(to_wsl_path(BARANDUN_CSV)):
        entries["barandun_source"] = source_content_signature(BARANDUN_CSV)
        entries["barandun_min_area_fraction"] = BARANDUN_MIN_AREA_FRACTION
    if not validation_enabled():
        entries["barandun_validation"] = "off: VALIDATION = False"
    elif source == "barandun" and calibration_periods is not None:
        entries["barandun_validation"] = barandun_validation_label(calibration_periods)
    return entries


def barandun_validation_years(calibration_periods: Any) -> list[int]:
    """Barandun et al. (2021) years outside the GMB calibration periods (a period a-b holds the years a ... b-1)."""
    calibration = {year for start, end in parse_gmb_periods(calibration_periods) for year in range(start, end)}
    return [year for year in range(BARANDUN_FIRST_YEAR, BARANDUN_END_YEAR) if year not in calibration]


def _year_runs(years: list[int]) -> list[tuple[int, int]]:
    """Contiguous runs (first, last) of sorted years."""
    runs: list[list[int]] = []
    for year in years:
        if runs and year == runs[-1][1] + 1:
            runs[-1][1] = year
        else:
            runs.append([year, year])
    return [(a, b) for a, b in runs]


def barandun_validation_label(calibration_periods: Any) -> str:
    """Manifest text of the Barandun validation years of the source Barandun (years inclusive)."""
    cal = ", ".join(f"{a}-{b}" for a, b in parse_gmb_periods(calibration_periods))
    years = barandun_validation_years(calibration_periods)
    if not years:
        return f"none: every Barandun et al. (2021) year lies in the GMB calibration periods {cal}"
    runs = ", ".join(f"{a}..{b}" if a != b else f"{a}" for a, b in _year_runs(years))
    return f"years {runs} (outside the GMB calibration periods {cal})"


def read_barandun_annual(barandun_csv: str, rgiids: set[str] | None = None) -> pd.DataFrame:
    """Barandun table as rows rgiid, year, value [m w.e. yr-1]; NaN values dropped."""
    path = to_wsl_path(barandun_csv)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Barandun et al. (2021) GMB table (BARANDUN_CSV) not found: {path}.")
    table = pd.read_csv(path, dtype={"RGIId": str})
    if "RGIId" not in table.columns:
        raise ValueError(f"{path} has no RGIId column (expected RGIId, 2000, ..., 2018).")
    table["RGIId"] = checked_rgi60_ids(table["RGIId"])
    if rgiids is not None:
        table = table[table["RGIId"].isin(rgiids)]
    year_columns = [column for column in table.columns if re.fullmatch(r"\d{4}", str(column))]
    long = table.melt(id_vars="RGIId", value_vars=year_columns, var_name="year", value_name="value")
    long["year"] = long["year"].astype(int)
    long["value"] = pd.to_numeric(long["value"], errors="coerce")
    return long.dropna(subset=["value"]).rename(columns={"RGIId": "rgiid"}).reset_index(drop=True)


def _barandun_basin_series(values: pd.DataFrame, weights: pd.Series) -> pd.DataFrame:
    """Basin-mean annual GMB: per year the area-weighted mean of the glaciers with a value that year."""
    rows = []
    total = float(weights.sum())
    for year, block in values.groupby("year"):
        w = weights.reindex(block["rgiid"]).to_numpy(dtype=float)
        rows.append({"year": int(year), "value": float(np.sum(block["value"].to_numpy() * w) / np.sum(w)),
                     "glacier_area_fraction": float(np.sum(w)) / total if total > 0 else 0.0})
    return pd.DataFrame(rows, columns=["year", "value", "glacier_area_fraction"])


def aggregate_barandun_gmb(
    selected_rgi: pd.DataFrame,
    periods: Any,
    barandun_csv: str | None = None,
    min_area_fraction: float = BARANDUN_MIN_AREA_FRACTION,
    calibration_periods: Any = None,
) -> GMBResult:
    """Basin-mean Barandun et al. (2021) GMB of the periods: mean of the area-weighted annual basin values.

    BarandunCoverageError without enough Barandun glaciers or without a period inside the series.
    """
    period_specs = parse_gmb_periods(periods)
    selected, values, weights, coverage = _barandun_glaciers(selected_rgi, barandun_csv, min_area_fraction)
    covered_ids = list(weights.index)
    clipped = [(max(a, BARANDUN_FIRST_YEAR), min(b, BARANDUN_END_YEAR)) for a, b in period_specs]
    clipped = [(a, b) for a, b in clipped if a < b]
    if clipped != period_specs:
        labels = ", ".join(f"{a}-{b}" for a, b in period_specs)
        kept = ", ".join(f"{a}-{b}" for a, b in clipped) or "none"
        print(f"Barandun et al. (2021) GMB covers {BARANDUN_FIRST_YEAR}-{BARANDUN_END_YEAR}; periods {labels} -> {kept}.")
    if not clipped:
        raise BarandunCoverageError(f"no GMB period overlaps {BARANDUN_FIRST_YEAR}-{BARANDUN_END_YEAR}")
    series = _barandun_basin_series(values, weights).set_index("year")
    period_rows = []
    for start, end in clipped:
        years = list(range(start, end))
        missing = [year for year in years if year not in series.index]
        if missing:
            raise BarandunCoverageError(f"no Barandun value in the basin for {missing}")
        period_rows.append({"period": f"{start}-{end}", "value": float(series.loc[years, "value"].mean()),
                            "err": BARANDUN_ERR, "years": end - start,
                            "note": gmb_period_note(start, end, geodetic=False)})
    annual = _barandun_annual_table(series, coverage)
    calibration_periods = periods if calibration_periods is None else calibration_periods
    validation_years = set(barandun_validation_years(calibration_periods))
    validation = annual[[int(str(p)[:4]) in validation_years for p in annual["period"]]].reset_index(drop=True)
    if not validation_enabled():
        validation = None
    elif validation.empty:
        print("GMB_SOURCE = 'barandun': no Barandun et al. (2021) validation (GMB-B lane, val_barandun_gmb_* "
              f"columns): {barandun_validation_label(calibration_periods)}.")
        validation = None
    else:
        print("GMB_SOURCE = 'barandun': the Barandun et al. (2021) validation (GMB-B lane, "
              f"val_barandun_gmb_* columns) uses only the {barandun_validation_label(calibration_periods)}.")
    is_covered = selected["rgiid"].astype(str).isin(covered_ids)
    retained = selected[is_covered]
    dropped = pd.DataFrame({"rgiid": selected.loc[~is_covered, "rgiid"].astype(str),
                            "O1Region": selected.loc[~is_covered, "O1Region"],
                            "ID_RGI": selected.loc[~is_covered, "ID_RGI"],
                            "ID_ROW": selected.loc[~is_covered, "ID_ROW"],
                            "missing_periods": "not in the Barandun table"})
    rgi_codes = retained[["O1Region", "ID_RGI", "ID_ROW"]].copy()
    for col in RGI_REQUIRED_COLUMNS:
        rgi_codes[col] = pd.to_numeric(rgi_codes[col], errors="coerce").astype("Int64")
    error_table = pd.DataFrame([{**row, "err_method": "barandun_correlated", "glacier_area_fraction": coverage}
                                for row in period_rows])
    return GMBResult(
        rgi_codes=rgi_codes.sort_values(["O1Region", "ID_RGI"]).reset_index(drop=True),
        gmb=pd.DataFrame(period_rows, columns=["period", "value", "err", "years", "note"]),
        dropped_missing=dropped.reset_index(drop=True),
        selected_count=len(selected),
        retained_count=len(retained),
        dropped_area_fraction=1.0 - coverage,
        error_table=error_table,
        annual=annual,
        source="barandun",
        validation_annual=validation,
    )


def _barandun_glaciers(selected_rgi: pd.DataFrame, barandun_csv: str | None, min_area_fraction: float):
    """(selection, Barandun values, weights of the covered glaciers, covered area share)."""
    _require_rgi6(selected_rgi, "The Barandun et al. (2021) GMB")
    selected = _finalize_selected_rgi(selected_rgi)
    if selected.empty:
        raise NoModelGlaciersError("No RGI v6 glaciers were selected for the GMB aggregation (no glacier area).")
    values = read_barandun_annual(barandun_csv or BARANDUN_CSV, set(selected["rgiid"].astype(str)))
    weights_all = selected.set_index("rgiid")["weight_area"].astype(float)
    covered_ids = sorted(set(values["rgiid"]))
    if not covered_ids:
        raise BarandunCoverageError("none of the basin's glaciers is in the Barandun et al. (2021) table "
                                    "(RGI region 13, Tien Shan and Pamir, 1222 glaciers)")
    coverage = float(weights_all.reindex(covered_ids).sum()) / float(weights_all.sum())
    if coverage < min_area_fraction:
        raise BarandunCoverageError(
            f"the {len(covered_ids)} Barandun et al. (2021) glaciers hold {coverage:.1%} of the basin's glacier "
            f"area, below {min_area_fraction:.0%}")
    return selected, values, weights_all.reindex(covered_ids), coverage


def _barandun_annual_table(series: pd.DataFrame, coverage: float) -> pd.DataFrame:
    """One-year rows period, value, err, years, note, glacier_area_fraction (of the basin's glacier area)."""
    return pd.DataFrame([{"period": f"{year}-{year + 1}", "value": row["value"], "err": BARANDUN_ERR, "years": 1,
                          "note": "", "glacier_area_fraction": row["glacier_area_fraction"] * coverage}
                         for year, row in series.iterrows()],
                        columns=["period", "value", "err", "years", "note", "glacier_area_fraction"])


BARANDUN_VALIDATION_SHEET = "Barandun_annual"


def barandun_validation_annual(selected_rgi: pd.DataFrame, barandun_csv: str | None = None) -> pd.DataFrame | None:
    """Barandun et al. (2021) annual basin GMB for validation, or None without the table or enough coverage."""
    path = barandun_csv or BARANDUN_CSV
    if not os.path.exists(to_wsl_path(path)):
        return None
    try:
        _, values, weights, coverage = _barandun_glaciers(selected_rgi, path, BARANDUN_MIN_AREA_FRACTION)
    except (BarandunCoverageError, NoModelGlaciersError):
        return None
    return _barandun_annual_table(_barandun_basin_series(values, weights).set_index("year"), coverage)


def aggregate_basin_gmb(selected_rgi: pd.DataFrame, periods: Any, source: str | None = None,
                        label: str = "basin", calibration_periods: Any = None) -> GMBResult:
    """GMB of GMB_SOURCE (or ``source``); Barandun without enough coverage falls back to Hugonnet."""
    if _check_gmb_source(source or GMB_SOURCE) == "barandun":
        try:
            return aggregate_barandun_gmb(selected_rgi, periods, calibration_periods=calibration_periods)
        except BarandunCoverageError as exc:
            print(f"WARNING: {label}: GMB_SOURCE = 'barandun' but {exc}; the GMB observation uses Hugonnet et al. "
                  "(2021) instead.")
    result = aggregate_hugonnet_gmb(selected_rgi, periods)
    result.validation_annual = barandun_validation_annual(selected_rgi) if validation_enabled() else None
    return result
