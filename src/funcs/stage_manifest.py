"""Comparison of preprocess stage manifests (stage reuse in src/main.py and observation_package.py).

A file record is {"path", "size", "mtime_ns"[, "sha256"[, "external"]][, "vector_sha256"]} (or {"path",
"exists": False}); a signature is {"path", "exists", "files": [records]}. Records match by file name, then by
vector_sha256 (CRS, geometry and key attributes of a boundary file) when both have it, else by SHA-256 when both
have it, else by size and mtime; paths are never compared, so a moved model folder still matches.
SHA-256 is recorded for products of the output folder up to PRODUCT_CONTENT_SIGNATURE_MAX_BYTES and for external
inputs below EXTERNAL_CONTENT_SIGNATURE_MAX_BYTES (marked "external").
"""
import hashlib
import json
import os


def file_sha256(path, block_size=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


# Size limits [bytes] of the content (SHA-256) signature.
PRODUCT_CONTENT_SIGNATURE_MAX_BYTES = 512 * 1024 * 1024
EXTERNAL_CONTENT_SIGNATURE_MAX_BYTES = 50 * 1024 * 1024


def content_signature(path, size, internal):
    """Fields to add to a file record: {"sha256"} for a product of the output folder,
    {"sha256", "external": True} for a small external input, {} for larger files."""
    if internal:
        return {"sha256": file_sha256(path)} if size <= PRODUCT_CONTENT_SIGNATURE_MAX_BYTES else {}
    if size < EXTERNAL_CONTENT_SIGNATURE_MAX_BYTES:
        return {"sha256": file_sha256(path), "external": True}
    return {}


VECTOR_SUFFIXES = (".gpkg", ".shp", ".geojson")
VECTOR_SIDECAR_SUFFIXES = (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj")
# Attributes that identify a basin boundary besides its geometry.
VECTOR_KEY_ATTRIBUTES = ("id",)
_VECTOR_SHA_CACHE = {}


def _attribute_text(value):
    """Stable text of one attribute value (NaN/None -> null, integral floats -> int)."""
    if value is None:
        return "null"
    try:
        if value != value:  # NaN / NaT
            return "null"
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (AttributeError, ValueError):
            pass
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)
    return str(value)


def geodataframe_content_sha256(frame, attributes=VECTOR_KEY_ATTRIBUTES):
    """SHA-256 of a GeoDataFrame: CRS, per-feature geometry WKB and attributes.

    ``attributes`` is a tuple of column names (missing ones are skipped) or
    "all" for every non-geometry column (sorted by name).
    """
    geometry_name = frame.geometry.name
    if attributes == "all":
        columns = sorted(str(c) for c in frame.columns if c != geometry_name)
    else:
        columns = [c for c in attributes if c in frame.columns]
    digest = hashlib.sha256()
    crs = frame.crs
    crs_text = ""
    if crs is not None:
        epsg = crs.to_epsg()
        crs_text = f"EPSG:{epsg}" if epsg else crs.to_wkt()
    digest.update(json.dumps({"crs": crs_text, "columns": columns, "features": len(frame)}).encode("utf-8"))
    for index in range(len(frame)):
        geometry = frame.geometry.iloc[index]
        wkb = b"" if geometry is None or geometry.is_empty else geometry.wkb
        digest.update(len(wkb).to_bytes(8, "little"))
        digest.update(wkb)
        values = [_attribute_text(frame[c].iloc[index]) for c in columns]
        digest.update(json.dumps(values).encode("utf-8"))
    return digest.hexdigest()


def vector_content_sha256(path, attributes=VECTOR_KEY_ATTRIBUTES):
    """geodataframe_content_sha256 of a vector file, or None when it cannot be read.

    Independent of the file bytes (GeoPackage timestamps, .dbf date). Cached per
    (path, size, mtime) of the file and its shapefile sidecars.
    """
    path = os.path.abspath(str(path))
    stem, suffix = os.path.splitext(path)
    parts = [path] if suffix.lower() != ".shp" else [stem + ext for ext in VECTOR_SIDECAR_SUFFIXES]
    try:
        stamp = tuple((os.path.getsize(p), os.stat(p).st_mtime_ns) for p in parts if os.path.exists(p))
    except OSError:
        return None
    key = (path, stamp, attributes if isinstance(attributes, str) else tuple(attributes))
    if key not in _VECTOR_SHA_CACHE:
        try:
            import warnings
            import geopandas
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                frame = geopandas.read_file(path)
            _VECTOR_SHA_CACHE[key] = geodataframe_content_sha256(frame, attributes)
        except Exception:
            _VECTOR_SHA_CACHE[key] = None
    return _VECTOR_SHA_CACHE[key]


def is_vector_path(path):
    return os.path.splitext(str(path))[1].lower() in VECTOR_SUFFIXES


def is_product_record(record):
    """A record of a preprocess product (content-signed, not marked external)."""
    return "sha256" in record and not record.get("external")


def _is_file_record(value):
    return isinstance(value, dict) and "path" in value and "files" not in value


def _is_signature(value):
    return isinstance(value, dict) and "files" in value and isinstance(value["files"], list)


def _record_name(record):
    return os.path.basename(str(record.get("path", "")))


def _file_records_equal(a, b):
    """Two file records: same name and existence; content (SHA-256) when both have it, else size + mtime."""
    exists_a, exists_b = "size" in a, "size" in b
    if exists_a != exists_b or _record_name(a) != _record_name(b):
        return False
    if not exists_a:
        return True
    if a.get("vector_sha256") and b.get("vector_sha256"):
        return a["vector_sha256"] == b["vector_sha256"]
    if "sha256" in a and "sha256" in b:
        return a["sha256"] == b["sha256"]
    return (a.get("size"), a.get("mtime_ns")) == (b.get("size"), b.get("mtime_ns"))


def _signature_identity(signature):
    """Path-free identity of a signature (for cache keys)."""
    return [{"name": _record_name(r), **({"vector_sha256": r["vector_sha256"]} if r.get("vector_sha256") else
                                        {"sha256": r["sha256"]} if "sha256" in r else
                                        {"size": r.get("size"), "mtime_ns": r.get("mtime_ns")})}
            for r in signature.get("files", [])]


def manifest_diff(existing, expected, prefix=""):
    """First difference between two manifests as text, or None when they match."""
    if _is_file_record(existing) and _is_file_record(expected):
        return None if _file_records_equal(existing, expected) else f"{prefix or _record_name(expected)} changed"
    if _is_signature(existing) and _is_signature(expected):
        if bool(existing.get("exists")) != bool(expected.get("exists")):
            return f"{prefix}: file {'appeared' if expected.get('exists') else 'disappeared'}"
        if len(existing["files"]) != len(expected["files"]):
            return f"{prefix}: file set changed"
        for old, new in zip(existing["files"], expected["files"]):
            if not _file_records_equal(old, new):
                return f"{prefix}: {_record_name(new)} changed"
        return None
    if isinstance(existing, dict) and isinstance(expected, dict):
        keys_old = set(existing)
        keys_new = set(expected)
        if keys_old != keys_new:
            added = sorted(keys_new - keys_old)
            removed = sorted(keys_old - keys_new)
            return (f"{prefix + ': ' if prefix else ''}manifest keys differ"
                    + (f" (new: {', '.join(added)})" if added else "")
                    + (f" (dropped: {', '.join(removed)})" if removed else ""))
        for key in sorted(keys_new):
            label = f"{prefix}.{key}" if prefix else str(key)
            reason = manifest_diff(existing[key], expected[key], label)
            if reason:
                return reason
        return None
    if isinstance(existing, list) and isinstance(expected, list):
        if len(existing) != len(expected):
            return f"{prefix}: {len(existing)} -> {len(expected)} items"
        for index, (old, new) in enumerate(zip(existing, expected)):
            reason = manifest_diff(old, new, f"{prefix}[{index}]")
            if reason:
                return reason
        return None
    if existing != expected:
        return f"{prefix}: {existing!r} -> {expected!r}"
    return None
