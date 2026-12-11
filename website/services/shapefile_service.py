"""GeoJSON to shapefile conversion for boundary downloads (standard library only)."""

from __future__ import annotations

import io
import json
import struct
import time
import zipfile
from pathlib import Path
from typing import Any


class ShapefileError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


def _shp_file_header(file_len_words: int, xmin: float, ymin: float, xmax: float, ymax: float) -> bytes:
    buf = io.BytesIO()
    buf.write(struct.pack(">i", 9994))
    buf.write(b"\x00" * 20)
    buf.write(struct.pack(">i", file_len_words))
    buf.write(struct.pack("<i", 1000))
    buf.write(struct.pack("<i", 5))
    buf.write(struct.pack("<8d", xmin, ymin, xmax, ymax, 0.0, 0.0, 0.0, 0.0))
    return buf.getvalue()


def _pack_shp_polygon(rings: list[Any]) -> bytes:
    parts: list[int] = []
    points: list[tuple[float, float]] = []
    for ring in rings:
        parts.append(len(points))
        for xy in ring:
            points.append((float(xy[0]), float(xy[1])))
    if not points:
        return b""

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    buf = io.BytesIO()
    buf.write(struct.pack("<i", 5))
    buf.write(struct.pack("<4d", min(xs), min(ys), max(xs), max(ys)))
    buf.write(struct.pack("<ii", len(parts), len(points)))
    for part in parts:
        buf.write(struct.pack("<i", part))
    for x, y in points:
        buf.write(struct.pack("<2d", x, y))
    return buf.getvalue()


def _make_dbf(ids: list[str]) -> bytes:
    field_len = min(254, max(1, max((len(item) for item in ids), default=1)))
    now = time.localtime()
    header_size = 32 + 32 + 1
    record_size = 1 + field_len
    hdr = bytearray(32)
    hdr[0] = 3
    hdr[1], hdr[2], hdr[3] = now.tm_year % 100, now.tm_mon, now.tm_mday
    struct.pack_into("<I", hdr, 4, len(ids))
    struct.pack_into("<H", hdr, 8, header_size)
    struct.pack_into("<H", hdr, 10, record_size)

    fld = bytearray(32)
    fld[:2] = b"ID"
    fld[11] = ord("C")
    fld[16] = field_len

    records = bytearray()
    for id_val in ids:
        records += b" " + id_val[:field_len].encode("ascii", errors="replace").ljust(field_len)
    return bytes(hdr) + bytes(fld) + b"\r" + bytes(records) + b"\x1a"


def geojson_to_shp_members(geojson_path: Path, job_name: str) -> dict[str, bytes]:
    """Convert GeoJSON polygon features to shapefile member bytes."""
    try:
        with open(geojson_path, encoding="utf-8") as handle:
            fc = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ShapefileError("Boundary GeoJSON could not be read.", {"path": str(geojson_path)}) from exc

    shp_recs: list[bytes] = []
    record_ids: list[str] = []
    all_pts: list[tuple[float, float]] = []
    for feat in fc.get("features", []):
        geom = feat.get("geometry") or {}
        props = feat.get("properties") or {}
        feat_id = str(props.get("id", job_name))
        gtype = geom.get("type", "")
        if gtype == "Polygon":
            rec = _pack_shp_polygon(geom.get("coordinates") or [])
            if rec:
                shp_recs.append(rec)
                record_ids.append(feat_id)
                for ring in geom.get("coordinates") or []:
                    all_pts.extend((float(xy[0]), float(xy[1])) for xy in ring)
        elif gtype == "MultiPolygon":
            for poly in geom.get("coordinates") or []:
                rec = _pack_shp_polygon(poly)
                if rec:
                    shp_recs.append(rec)
                    record_ids.append(feat_id)
                    for ring in poly:
                        all_pts.extend((float(xy[0]), float(xy[1])) for xy in ring)

    if not shp_recs:
        raise ShapefileError("No polygon geometry found in boundary GeoJSON.", {"path": str(geojson_path)})

    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    shp_parts: list[bytes] = []
    shx_buf = io.BytesIO()
    offset_words = 50
    for index, rec in enumerate(shp_recs):
        content_len_words = len(rec) // 2
        shp_parts.append(struct.pack(">ii", index + 1, content_len_words) + rec)
        shx_buf.write(struct.pack(">ii", offset_words, content_len_words))
        offset_words += 4 + content_len_words

    shp_body = b"".join(shp_parts)
    shx_body = shx_buf.getvalue()
    shp_data = _shp_file_header((100 + len(shp_body)) // 2, xmin, ymin, xmax, ymax) + shp_body
    shx_data = _shp_file_header((100 + len(shx_body)) // 2, xmin, ymin, xmax, ymax) + shx_body
    prj = (
        'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
        'SPHEROID["WGS_1984",6378137.0,298.257223563]],'
        'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]'
    ).encode("ascii")
    return {
        f"{job_name}.shp": shp_data,
        f"{job_name}.shx": shx_data,
        f"{job_name}.dbf": _make_dbf(record_ids),
        f"{job_name}.prj": prj,
    }


def geojson_to_shp_zip(geojson_path: Path, job_name: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for filename, data in geojson_to_shp_members(geojson_path, job_name).items():
            zf.writestr(filename, data)
    return out.getvalue()
