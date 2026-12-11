"""RGI 6.0 or RGI 7.0 glacier outlines for the outlet map, read from the GeoPackage in pure Python."""

from __future__ import annotations

import math
import sqlite3
import struct
import threading
from http import HTTPStatus
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from server import data_paths
from server.core import (
    AppError,
    SUPPORTED_LAT_MAX,
    SUPPORTED_LAT_MIN,
    SUPPORTED_LON_MAX,
    SUPPORTED_LON_MIN,
)

MAX_BBOX_DEGREES = 0.5          # longitude and latitude span of one request
MAX_FEATURES = 400              # largest glaciers first when a box holds more
POINT_SEARCH_RADIUS_M = 300.0   # a click this close to an outline selects it
SIMPLIFY_TOLERANCE_M = 20.0     # simplified outlines stay within this distance of the original
MAX_VERTICES = 30_000           # per bbox response; above it the tolerance doubles ...
MAX_TOLERANCE_M = 80.0          # ... up to this
COORDINATE_DECIMALS = 5         # about 1 m
MAX_POINT_CANDIDATES = 200
# The endpoint is public: at most this many queries decode outlines at once (a dense box takes up to ~1 s).
QUERY_SLOTS = threading.BoundedSemaphore(2)
QUERY_WAIT_SECONDS = 15
METERS_PER_DEGREE = 111_320.0


INVENTORIES = {"rgi6": ("RGIV6", "RGIV6_Merge.gpkg", "RGI 6.0"), "rgi7": ("RGIV7", "RGIV7_Merge.gpkg", "RGI 7.0")}


def gpkg_path(inventory: str = "rgi6") -> Path:
    """The inventory the delineation uses (hydromodel_config RGI_V6_SHP / RGI_V7_SHP)."""
    folder, name, _ = INVENTORIES[inventory]
    return data_paths.tp_database_dir() / "Glacier" / "World" / folder / name


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class GlacierInventory:
    """Read-only view of one GeoPackage polygon layer with RGIId/Name/Area."""

    def __init__(self, path: Path | str):
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(str(path))
        self.conn = sqlite3.connect(f"file:{quote(str(path.resolve()))}?mode=ro", uri=True)
        try:
            self._resolve_layer()
        except Exception:
            self.conn.close()
            raise

    def _resolve_layer(self) -> None:
        rows = self.conn.execute(
            "SELECT g.table_name, g.column_name, g.srs_id FROM gpkg_geometry_columns g "
            "JOIN gpkg_contents c ON c.table_name = g.table_name WHERE c.data_type = 'features'"
        ).fetchall()
        for table, column, srs_id in rows:
            names = {row[1] for row in self.conn.execute(f"PRAGMA table_info({_quote_identifier(table)})")}
            if not {"RGIId", "Area"} <= names:
                continue
            if int(srs_id) != 4326:
                raise ValueError(f"{table}: expected EPSG:4326, found SRS {srs_id}.")
            rtree = f"rtree_{table}_{column}"
            if not self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ?", (rtree,)
            ).fetchone():
                raise ValueError(f"{table}: GeoPackage R-tree index {rtree} is missing.")
            pk = next((row[1] for row in self.conn.execute(f"PRAGMA table_info({_quote_identifier(table)})")
                       if row[5] == 1), "fid")
            self.table, self.geometry_column, self.rtree, self.pk = table, column, rtree, pk
            self.has_name = "Name" in names
            return
        raise ValueError("No polygon layer with RGIId and Area columns in the GeoPackage.")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "GlacierInventory":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _candidates(self, west: float, south: float, east: float, north: float,
                    limit: int) -> list[tuple[str, str | None, float | None, bytes]]:
        t, r = _quote_identifier(self.table), _quote_identifier(self.rtree)
        name = f"f.{_quote_identifier('Name')}" if self.has_name else "NULL"
        sql = (
            f"SELECT f.{_quote_identifier('RGIId')}, {name}, f.{_quote_identifier('Area')}, "
            f"f.{_quote_identifier(self.geometry_column)} FROM {r} AS i "
            f"JOIN {t} AS f ON f.{_quote_identifier(self.pk)} = i.id "
            "WHERE i.maxx >= ? AND i.minx <= ? AND i.maxy >= ? AND i.miny <= ? "
            f"ORDER BY f.{_quote_identifier('Area')} DESC, f.{_quote_identifier('RGIId')} LIMIT ?"
        )
        return self.conn.execute(sql, (west, east, south, north, limit)).fetchall()

    def features_in_bbox(self, west: float, south: float, east: float, north: float,
                         max_features: int = MAX_FEATURES,
                         tolerance_m: float = SIMPLIFY_TOLERANCE_M,
                         max_vertices: int = MAX_VERTICES) -> dict[str, Any]:
        rows = self._candidates(west, south, east, north, max_features + 1)
        truncated = len(rows) > max_features
        parsed = [(rgi_id, name, area, polygons) for rgi_id, name, area, blob in rows[:max_features]
                  if (polygons := parse_gpkg_geometry(blob))]
        # Boxes with very long outlines (Karakoram trunk glaciers) are simplified
        # more coarsely, up to MAX_TOLERANCE_M (a pixel or two at zoom 11).
        tolerance = tolerance_m
        while True:
            features = [_feature(rgi_id, name, area, polygons, tolerance) for rgi_id, name, area, polygons in parsed]
            if _vertex_count(features) <= max_vertices or tolerance >= MAX_TOLERANCE_M:
                break
            tolerance = min(tolerance * 2, MAX_TOLERANCE_M)
        return {"type": "FeatureCollection", "features": features, "truncated": truncated,
                "max_features": max_features, "simplify_m": tolerance}

    def feature_at(self, lon: float, lat: float, radius_m: float = POINT_SEARCH_RADIUS_M,
                   tolerance_m: float = SIMPLIFY_TOLERANCE_M) -> dict[str, Any]:
        """Glacier containing the point, else the nearest outline within radius_m."""
        dlat = radius_m / METERS_PER_DEGREE
        dlon = radius_m / (METERS_PER_DEGREE * max(math.cos(math.radians(lat)), 1e-6))
        rows = self._candidates(lon - dlon, lat - dlat, lon + dlon, lat + dlat, MAX_POINT_CANDIDATES)
        best = None
        for rgi_id, name, area, blob in rows:
            polygons = parse_gpkg_geometry(blob)
            if not polygons:
                continue
            distance = point_polygons_distance_m(lon, lat, polygons)
            if distance <= radius_m and (best is None or distance < best[0]
                                         or (distance == best[0] == 0 and (area or 0) < (best[3] or 0))):
                # Inside two (overlapping) outlines: the smaller one is the more specific pick.
                best = (distance, rgi_id, name, area, polygons)
        if best is None:
            return {"feature": None, "distance_m": None, "radius_m": radius_m}
        distance, rgi_id, name, area, polygons = best
        return {"feature": _feature(rgi_id, name, area, polygons, tolerance_m),
                "distance_m": round(distance, 1), "radius_m": radius_m}


def _vertex_count(features: list[dict[str, Any]]) -> int:
    total = 0
    for feature in features:
        geometry = feature["geometry"]
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        total += sum(len(ring) for rings in polygons for ring in rings)
    return total


def _feature(rgi_id: str, name: Any, area: Any, polygons: list, tolerance_m: float) -> dict[str, Any]:
    simplified = [rings for rings in (simplify_polygon(p, tolerance_m) for p in polygons) if rings]
    name = str(name).strip() if name not in (None, "") else None
    geometry = ({"type": "Polygon", "coordinates": simplified[0]} if len(simplified) == 1
                else {"type": "MultiPolygon", "coordinates": simplified})
    return {
        "type": "Feature",
        "id": rgi_id,
        "properties": {"rgi_id": rgi_id, "name": name,
                       "area_km2": round(float(area), 3) if area is not None else None},
        "geometry": geometry,
    }


# --- GeoPackage / WKB decoding ----------------------------------------------

_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def parse_gpkg_geometry(blob: bytes | None) -> list[list[list[tuple[float, float]]]]:
    """GeoPackage geometry blob -> [polygon [ring [(x, y), ...]]]; [] when empty."""
    if blob is None:
        return []
    blob = bytes(blob)
    if len(blob) < 8 or blob[:2] != b"GP":
        raise ValueError("Not a GeoPackage geometry blob.")
    flags = blob[3]
    if flags & 0x20:
        raise ValueError("Extended GeoPackage geometries are not supported.")
    envelope = (flags >> 1) & 0x07
    if envelope not in _ENVELOPE_BYTES:
        raise ValueError(f"Invalid GeoPackage envelope code {envelope}.")
    if flags & 0x10:
        return []
    offset = 8 + _ENVELOPE_BYTES[envelope]
    polygons, _ = _read_wkb(blob, offset)
    return polygons


def _read_wkb(data: bytes, offset: int) -> tuple[list, int]:
    order = data[offset]
    if order not in (0, 1):
        raise ValueError("Invalid WKB byte order.")
    endian = "<" if order == 1 else ">"
    (raw_type,) = struct.unpack_from(endian + "I", data, offset + 1)
    offset += 5
    # EWKB flags (Z 0x80000000, M 0x40000000, SRID 0x20000000) and ISO 1000/2000/3000 codes.
    dims = 2
    if raw_type & 0x80000000:
        dims += 1
    if raw_type & 0x40000000:
        dims += 1
    if raw_type & 0x20000000:
        offset += 4
    base = raw_type & 0x0FFFFFFF
    iso, base = divmod(base, 1000)
    dims += {0: 0, 1: 1, 2: 1, 3: 2}.get(iso, 0)
    if base == 3:
        rings, offset = _read_polygon(data, offset, endian, dims)
        return [rings], offset
    if base == 6:
        (count,) = struct.unpack_from(endian + "I", data, offset)
        offset += 4
        polygons = []
        for _ in range(count):
            part, offset = _read_wkb(data, offset)
            polygons.extend(part)
        return polygons, offset
    raise ValueError(f"Unsupported WKB geometry type {raw_type}.")


def _read_polygon(data: bytes, offset: int, endian: str, dims: int) -> tuple[list, int]:
    (ring_count,) = struct.unpack_from(endian + "I", data, offset)
    offset += 4
    rings = []
    step = 8 * dims
    for _ in range(ring_count):
        (n,) = struct.unpack_from(endian + "I", data, offset)
        offset += 4
        values = struct.unpack_from(endian + "d" * (n * dims), data, offset)
        offset += n * step
        rings.append([(values[i], values[i + 1]) for i in range(0, n * dims, dims)])
    return rings, offset


# --- geometry helpers --------------------------------------------------------

def simplify_ring(ring: list[tuple[float, float]], tolerance_m: float) -> list[list[float]] | None:
    """Douglas-Peucker simplification with tolerance_m [m]; None when the ring collapses."""
    n = len(ring)
    if n < 4:
        return None
    lat0 = sum(p[1] for p in ring) / n
    kx = METERS_PER_DEGREE * math.cos(math.radians(lat0))
    ky = METERS_PER_DEGREE
    pts = [(x * kx, y * ky) for x, y in ring]
    keep = [False] * n
    keep[0] = keep[-1] = True
    # A closed ring starts and ends at the same vertex: split it at the vertex farthest from it.
    x0, y0 = pts[0]
    far = max(range(1, n - 1), key=lambda i: (pts[i][0] - x0) ** 2 + (pts[i][1] - y0) ** 2)
    keep[far] = True
    tol2 = tolerance_m * tolerance_m
    stack = [(0, far), (far, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        ax, ay = pts[a]
        dx, dy = pts[b][0] - ax, pts[b][1] - ay
        length2 = dx * dx + dy * dy
        worst, index = -1.0, -1
        for i in range(a + 1, b):
            px, py = pts[i][0] - ax, pts[i][1] - ay
            t = 0.0 if length2 == 0 else max(0.0, min(1.0, (px * dx + py * dy) / length2))
            qx, qy = t * dx - px, t * dy - py
            d2 = qx * qx + qy * qy
            if d2 > worst:
                worst, index = d2, i
        if worst > tol2:
            keep[index] = True
            stack.extend(((a, index), (index, b)))
    kept = [ring[i] for i in range(n) if keep[i]]
    if len(kept) < 4:
        return None
    out: list[list[float]] = []
    for x, y in kept:
        pair = [round(x, COORDINATE_DECIMALS), round(y, COORDINATE_DECIMALS)]
        if not out or out[-1] != pair:
            out.append(pair)
    if out[0] != out[-1]:
        out.append(list(out[0]))
    return out if len(out) >= 4 else None


def simplify_polygon(rings: list, tolerance_m: float) -> list | None:
    if not rings:
        return None
    exterior = simplify_ring(rings[0], tolerance_m)
    if exterior is None:
        # A tiny glacier: keep the outline, only rounded, rather than lose it.
        exterior = simplify_ring(rings[0], 0.0)
        if exterior is None:
            return None
    holes = [h for h in (simplify_ring(r, tolerance_m) for r in rings[1:]) if h]
    return [exterior, *holes]


def _point_in_ring(x: float, y: float, ring: Iterable[tuple[float, float]]) -> bool:
    inside = False
    ring = list(ring)
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def point_in_polygons(x: float, y: float, polygons: list) -> bool:
    for rings in polygons:
        if rings and _point_in_ring(x, y, rings[0]) and not any(_point_in_ring(x, y, h) for h in rings[1:]):
            return True
    return False


def point_polygons_distance_m(lon: float, lat: float, polygons: list) -> float:
    """0 inside, else the distance to the nearest outline edge (local equirectangular metres)."""
    if point_in_polygons(lon, lat, polygons):
        return 0.0
    kx = METERS_PER_DEGREE * math.cos(math.radians(lat))
    ky = METERS_PER_DEGREE
    best = math.inf
    for rings in polygons:
        for ring in rings:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                ax, ay = (x1 - lon) * kx, (y1 - lat) * ky
                bx, by = (x2 - lon) * kx, (y2 - lat) * ky
                dx, dy = bx - ax, by - ay
                length2 = dx * dx + dy * dy
                t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
                px, py = ax + t * dx, ay + t * dy
                best = min(best, px * px + py * py)
    return math.sqrt(best)


# --- request handling --------------------------------------------------------

def _number(raw: str, field: str) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise AppError(HTTPStatus.BAD_REQUEST, f"{field} must be a number.", {"field": field}) from None
    if not math.isfinite(value):
        raise AppError(HTTPStatus.BAD_REQUEST, f"{field} must be a number.", {"field": field})
    return value


def _check_region(west: float, south: float, east: float, north: float) -> None:
    if west < SUPPORTED_LON_MIN or east > SUPPORTED_LON_MAX or south < SUPPORTED_LAT_MIN or north > SUPPORTED_LAT_MAX:
        raise AppError(HTTPStatus.BAD_REQUEST, "Outside the supported region (longitude 65-105, latitude 25-49).",
                       {"code": "outside_region"})


def _open_inventory(inventory_key: str = "rgi6") -> GlacierInventory:
    try:
        return GlacierInventory(gpkg_path(inventory_key))
    except (FileNotFoundError, sqlite3.Error, ValueError):
        raise AppError(HTTPStatus.SERVICE_UNAVAILABLE,
                       f"The {INVENTORIES[inventory_key][2]} glacier inventory is not available on this server.",
                       {"code": "glacier_inventory_unavailable"}) from None


def _run_query(action, inventory_key: str = "rgi6") -> dict[str, Any]:
    if not QUERY_SLOTS.acquire(timeout=QUERY_WAIT_SECONDS):
        raise AppError(HTTPStatus.SERVICE_UNAVAILABLE, "The glacier outline service is busy; try again shortly.",
                       {"code": "glacier_service_busy"})
    try:
        with _open_inventory(inventory_key) as inventory:
            return action(inventory)
    finally:
        QUERY_SLOTS.release()


def glacier_query(params: dict[str, list[str]]) -> dict[str, Any]:
    """GET /api/glaciers?bbox=west,south,east,north  or  ?lon=..&lat=.."""
    one = {key: (values[0] if values else "") for key, values in params.items()}
    inventory_key = (one.get("inventory") or "rgi6").strip().lower()
    if inventory_key not in INVENTORIES:
        raise AppError(HTTPStatus.BAD_REQUEST, "inventory must be rgi6 or rgi7.", {"field": "inventory"})
    if "bbox" in one:
        parts = one["bbox"].split(",")
        if len(parts) != 4:
            raise AppError(HTTPStatus.BAD_REQUEST, "bbox must be west,south,east,north.", {"field": "bbox"})
        west, south, east, north = (_number(p, "bbox") for p in parts)
        if not (west < east and south < north):
            raise AppError(HTTPStatus.BAD_REQUEST, "bbox must be west,south,east,north.", {"field": "bbox"})
        if east - west > MAX_BBOX_DEGREES + 1e-9 or north - south > MAX_BBOX_DEGREES + 1e-9:
            raise AppError(HTTPStatus.BAD_REQUEST, f"bbox may span at most {MAX_BBOX_DEGREES} degrees; zoom in.",
                           {"code": "bbox_too_large", "max_degrees": MAX_BBOX_DEGREES})
        _check_region(west, south, east, north)
        return _run_query(lambda inventory: inventory.features_in_bbox(west, south, east, north), inventory_key)
    if "lon" in one or "lat" in one:
        lon, lat = _number(one.get("lon"), "lon"), _number(one.get("lat"), "lat")
        _check_region(lon, lat, lon, lat)
        return _run_query(lambda inventory: inventory.feature_at(lon, lat), inventory_key)
    raise AppError(HTTPStatus.BAD_REQUEST, "Give bbox=west,south,east,north or lon and lat.", {"field": "bbox"})
