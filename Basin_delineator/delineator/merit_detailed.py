"""
Raster-based delineation with `pysheds` inside the most downstream unit catchment only; the rest of
the watershed comes from the vector unit catchments (hybrid method, Djokic and Ye, 1999).
Adapted from delineator by Matthew Heberger (https://github.com/mheberger/delineator).
"""
import os
import numpy as np
from numpy import floor, ceil
from pysheds.grid import Grid
from shapely.geometry import Polygon, MultiPolygon
from shapely import wkb, ops

from delineator.raster_plots import (plot_accum, plot_catchment, plot_clipped, plot_flowdir, plot_mask, plot_polys,
                                     plot_streams)
from config import MERIT_ACCUM_DIR, MERIT_FDIR_DIR, PLOTS, THRESHOLD_MULTIPLE, THRESHOLD_SINGLE, VERBOSE


class SnappedOutlet:
    """Window, masked flow directions and snapped pour point of snap_pour_point."""

    def __init__(self, **values):
        self.__dict__.update(values)

    def reported_outlet(self):
        """(lat_snap, lng_snap) as delineate_snapped returns them: moved by half a pixel to the pixel centre."""
        halfpix = 0.000416667
        return self.lat_snap - halfpix, self.lng_snap + halfpix


def snap_pour_point(wid: str, basin: int, lat: float, lng: float, catchment_poly: Polygon,
                    bSingleCatchment: bool, skip_plots: bool = False) -> SnappedOutlet | None:
    """
    Snap the outlet to the MERIT-Hydro stream inside the terminal unit catchment; None when it cannot be snapped.

    Args:
        wid: the watershed id, a string
        basin: 2-digit Pfafstetter code for the level 2 basin we're in (tells us what files to open)
        lat: latitude
        lng: longitude
        catchment_poly: a Shapely polygon; we'll use it to clip the flow accumulation raster to get an accurate snap
        bSingleCatchment: is the watershed small, i.e. there is only one unit catchment in it?
            If so, we'll use a lower snap threshold for the outlet.

    The rasters are read in a window around the unit catchment, and cells outside the catchment
    polygon are masked so the outlet cannot snap to a neighbouring river.
    """

    # Get a bounding box for the unit catchment
    bounds = catchment_poly.bounds
    bounds_list = [float(i) for i in bounds]

    # Half a MERIT-Hydro pixel (3 arc-seconds = 1/1200 degree)
    halfpix = 0.000416667

    # Bounding box (xmin, ymin, xmax, ymax) rounded outwards to whole pixels, then moved to the
    # pixel centres that pysheds expects.
    bounds_list[0] = floor(bounds_list[0] * 1200) / 1200 - halfpix
    bounds_list[1] = floor(bounds_list[1] * 1200) / 1200 - halfpix
    bounds_list[2] = ceil( bounds_list[2] * 1200) / 1200 + halfpix
    bounds_list[3] = ceil( bounds_list[3] * 1200) / 1200 + halfpix

    # The bounding box needs to be a tuple for pysheds.
    bounding_box = tuple(bounds_list)

    # Open the flow direction raster *using windowed reading mode*
    fdir_fname = "{}/flowdir{}.tif".format(MERIT_FDIR_DIR, basin)
    if VERBOSE: print("Loading flow direction raster from: {}".format(fdir_fname))
    if VERBOSE: print(" using windowed reading mode with bounding_box = {}".format(repr(bounding_box)))

    if not os.path.isfile(fdir_fname):
        raise Exception("Could not find flow flow direction raster: {}".format(fdir_fname))

    grid = Grid.from_raster(fdir_fname, window=bounding_box, nodata=0)
    fdir = grid.read_raster(fdir_fname, window=bounding_box, nodata=0)
    # Mask the flow directions to the terminal unit catchment, so the pour point cannot snap to a
    # neighbouring watershed (mostly a problem near confluences).
    hexpoly = catchment_poly.wkb_hex
    poly = wkb.loads(hexpoly, hex=True)
    # coerce this into a single-part polygon, in case the geometry is a MultiPolygon
    poly = get_largest(poly)

    # Fill holes in the polygon by taking its exterior; rasterio needs a MultiPolygon.
    filled_poly = Polygon(poly.exterior.coords)

    multi_poly = MultiPolygon([filled_poly])
    polygon_list = list(multi_poly.geoms)

    # Convert the polygon into a pixelized raster "mask".
    mymask = grid.rasterize(polygon_list)

    m, n = grid.shape
    for i in range(0, m):
        for j in range(0, n):
            if int(mymask[i, j]) == 0:
                fdir[i, j] = 0

    # Plot the mask that I created from rasterized vector polygon
    if PLOTS and not skip_plots:
        plot_mask(mymask, catchment_poly, lat, lng, wid)

    # MERIT-Hydro flow directions use the ESRI D8 codes
    dirmap = (64, 128, 1, 2, 4, 8, 16, 32)

    # Plot the flow-direction raster, for debugging
    if PLOTS and not skip_plots:
        plot_flowdir(fdir, lat, lng, wid, dirmap, catchment_poly)

    if VERBOSE: print("Snapping pour point")

    # Open the accumulation raster, again using windowed reading mode.
    accum_fname = '{}/accum{}.tif'.format(MERIT_ACCUM_DIR, basin)
    if not os.path.isfile(accum_fname):
        raise Exception("Could not find accumulation raster: {}".format(accum_fname))

    acc = grid.read_raster(accum_fname, data_name="acc", window=bounding_box, window_crs=grid.crs, nodata=0)

    # Clips the flow direction grid to a new rectangular bounding box.
    # that corresponds to the mask of the unit catchment.
    grid.clip_to(mymask)

    # Accumulation outside the unit catchment polygon set to zero: the pour point snaps to a cell
    # inside the unit catchment.
    m, n = grid.shape
    for i in range(0, m):
        for j in range(0, n):
            if int(mymask[i, j]) == 0:
                acc[i, j] = 0

    # Stream threshold (upstream pixels) of the snap: THRESHOLD_SINGLE for a watershed of one unit
    # catchment, THRESHOLD_MULTIPLE otherwise (a low value there gives wrong topology).
    if bSingleCatchment:
        numpixels = THRESHOLD_SINGLE
    else:
        numpixels = THRESHOLD_MULTIPLE

    if VERBOSE: print("Using threshold of {} for number of upstream pixels.".format(numpixels))

    # Snap the pour point to a point on the accumulation grid where accum (# of upstream pixels)
    # is greater than our threshold
    streams = acc > numpixels
    xy = (lng, lat)
    try:
        [lng_snap, lat_snap] = grid.snap_to_mask(streams, xy)
    except Exception as e:
        if VERBOSE: print(f"Could not snap the pour point. Error: {e}")
        return None

    # Plot the accumulation grid, for debugging
    if PLOTS and not skip_plots:
        plot_accum(acc, lat, lng, lat_snap, lng_snap, wid, catchment_poly)

    # Plot the streams!
    if PLOTS and not skip_plots:
        plot_streams(streams, catchment_poly, lat, lng, lat_snap, lng_snap, wid, numpixels)

    return SnappedOutlet(wid=wid, lat=lat, lng=lng, catchment_poly=catchment_poly, skip_plots=skip_plots,
                         grid=grid, fdir=fdir, dirmap=dirmap, lat_snap=lat_snap, lng_snap=lng_snap)


def delineate_snapped(snapped: SnappedOutlet) -> (object or None, float, float):
    """
    Pixel-scale delineation of the part of the terminal unit catchment upstream of the snapped outlet.

    Returns:
        poly: a shapely polygon representing the part of the terminal unit catchment that is upstream of the
            outlet point
        lat_snap:  latitude of the outlet, snapped to the river centerline in the accumulation raster
        lng_snap: longitude of the outlet, snapped to the river centerline in the accumulation raster
    """
    wid, lat, lng = snapped.wid, snapped.lat, snapped.lng
    catchment_poly, skip_plots = snapped.catchment_poly, snapped.skip_plots
    grid, fdir, dirmap = snapped.grid, snapped.fdir, snapped.dirmap
    lat_snap, lng_snap = snapped.lat_snap, snapped.lng_snap
    halfpix = 0.000416667

    # Finally, here is the raster based watershed delineation with pysheds!
    if VERBOSE: print("Delineating catchment")
    try:
        catch = grid.catchment(fdir=fdir,
                               x=lng_snap,
                               y=lat_snap,
                               dirmap=dirmap,
                               xytype='coordinate',
                               recursionlimit=15000)

        # Clip the grid to the catchment (needed before polygonize)
        grid.clip_to(catch)
        clipped_catch = grid.view(catch, dtype=np.uint8)
    except Exception as e:
        if VERBOSE: print(f"ERROR: something went wrong during pysheds grid.catchment(). Error: {e}")
        return None, lat_snap, lng_snap

    # Convert high-precision raster subcatchment to a polygon using pysheds method .polygonize()
    if VERBOSE: print("Converting to polygon")
    shapes = grid.polygonize(clipped_catch)

    # pysheds can return several polygons (dangles, holes): they are dissolved and only the
    # largest part is kept, which loses at most a few pixels.
    shapely_polygons = []

    shape_count = 0

    # Snapped outlet moved by half a pixel to the pixel centre
    lng_snap += halfpix
    lat_snap -= halfpix

    # Convert the result from pysheds into a list of shapely polygons
    for shape, _value in shapes:
        pysheds_polygon = shape

        shape_count += 1
        shapely_polygon = Polygon([[p[0], p[1]] for p in pysheds_polygon['coordinates'][0]])
        shapely_polygons.append(shapely_polygon)

    if shape_count > 1:
        # The union can still be a MultiPolygon
        result_polygon = ops.unary_union(shapely_polygons)

        if result_polygon.geom_type == "MultiPolygon":
            if PLOTS and not skip_plots:
                polygons = list(result_polygon.geoms)
                plot_polys(polygons, wid)

            result_polygon = get_largest(result_polygon)
    else:
        # If pysheds generated a single polygon, that is our answer
        result_polygon = shapely_polygons[0]

    if PLOTS and not skip_plots:
        plot_catchment(catch, catchment_poly, result_polygon, lat, lng, lat_snap, lng_snap, wid, dirmap)
        plot_clipped(fdir, clipped_catch, catchment_poly, lat, lng, lat_snap, lng_snap, wid, result_polygon)

    return result_polygon, lat_snap, lng_snap


def get_largest(input_poly: MultiPolygon or Polygon) -> Polygon:
    """
    Largest part of a MultiPolygon (by area); a Polygon is returned unchanged.

    Args:
        input_poly: A Shapely Polygon or MultiPolygon

    Returns:
        a shapely Polygon
    """
    if input_poly.geom_type == "MultiPolygon":
        areas = []
        polygons = list(input_poly.geoms)

        for poly in polygons:
            areas.append(poly.area)

        max_index = areas.index(max(areas))

        return polygons[max_index]
    else:
        return input_poly
