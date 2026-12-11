"""Glacier inventory (RGI 6.0 / 7.0, from the RGIId of the outlines) and ice thickness product (GDAL metadata) of the glacier stage."""
import fiona
import numpy as np
from osgeo import gdal

# RGIId formats of the inventories (as local_glacier_gmb.RGI_INVENTORIES); RGI 7.0 ID_ROW = 7,000,000 + n.
RGI_ID_FORMATS = {"rgi6": ("RGI60-", "RGI60-{:02d}.{:05d}", "RGI 6.0"),
                  "rgi7": ("RGI2000-v7.0-G-", "RGI2000-v7.0-G-{:02d}-{:05d}", "RGI 7.0")}
RGI7_ID_ROW_OFFSET = 7_000_000
DEFAULT_ICE_THICKNESS_PRODUCT = "Farinotti et al. 2019"


def inventory_of_rgiid(value):
    text = str(value or "").strip()
    if text.startswith("RGI2000-v7.0-G-"):
        return "rgi7"
    if text.startswith("RGI60-"):
        return "rgi6"
    return None


def outline_inventory(shp_path):
    """'rgi6' or 'rgi7' from the first RGIId of the outlines; without RGIId 'rgi6' (RGI 7.0 ID_ROW values are an error)."""
    with fiona.open(shp_path, 'r') as src:
        for feat in src:
            props = dict(feat.get('properties', {}) or {})
            lower = {str(k).lower(): k for k in props}
            if 'rgiid' in lower and props.get(lower['rgiid']):
                inventory = inventory_of_rgiid(props[lower['rgiid']])
                if inventory is None:
                    raise ValueError(f"{shp_path}: RGIId {props[lower['rgiid']]!r} is neither RGI 6.0 nor RGI 7.0.")
                return inventory
            if 'id_row' in lower and props.get(lower['id_row']) is not None:
                if int(float(props[lower['id_row']])) >= RGI7_ID_ROW_OFFSET:
                    raise ValueError(f"{shp_path} has RGI 7.0 ID_ROW values but no RGIId field.")
    return "rgi6"


def ice_thickness_product(path):
    """Product name of the ice thickness raster (GDAL metadata ICE_THICKNESS_PRODUCT), default Farinotti."""
    try:
        ds = gdal.Open(str(path))
        meta = (ds.GetMetadata() or {}) if ds is not None else {}
    except RuntimeError:
        meta = {}
    return meta.get("ICE_THICKNESS_PRODUCT") or DEFAULT_ICE_THICKNESS_PRODUCT


ICE_DEPTH_NODATA = -9999.0


def nan_to_nodata(path):
    """Set NaN of the resampled ice thickness to ICE_DEPTH_NODATA, so the gap fill (arr == nodata) finds them."""
    ds = gdal.Open(path, gdal.GA_Update)
    band = ds.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    arr = band.ReadAsArray()
    nan_nodata = nodata is not None and np.isnan(nodata)
    if not (nan_nodata or (np.issubdtype(arr.dtype, np.floating) and np.isnan(arr).any())):
        ds = None
        return
    arr = arr.astype(np.float64) if not np.issubdtype(arr.dtype, np.floating) else arr
    arr[np.isnan(arr)] = ICE_DEPTH_NODATA
    if nodata is not None and not nan_nodata:
        arr[arr == nodata] = ICE_DEPTH_NODATA
    band.WriteArray(arr)
    band.SetNoDataValue(ICE_DEPTH_NODATA)
    band.FlushCache()
    ds = None
    print(f"Ice thickness: NaN set to nodata {ICE_DEPTH_NODATA:g} before the gap fill ({path}).")
