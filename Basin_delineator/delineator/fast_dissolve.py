"""
Fast "dissolve all" of many polygons: a rectangle around all features is clipped by the layer,
which gives one polygon without internal rings. Adapted from delineator by Matthew Heberger
(https://github.com/mheberger/delineator).
"""

import geopandas as gpd
from shapely.geometry import Polygon, MultiPolygon


def buffer(poly: Polygon) -> Polygon:
    """Buffer out and back in to remove slivers and dangles."""
    dist = 0.00001
    return poly.buffer(dist, join_style=2).buffer(-dist, join_style=2)


def close_holes(poly: Polygon or MultiPolygon, area_max: float) -> Polygon or MultiPolygon:
    """Fill the holes of a (Multi)Polygon up to area_max [square degrees]; 0 fills every hole."""

    if isinstance(poly, Polygon):
        if area_max == 0:
            if poly.interiors:
                return Polygon(list(poly.exterior.coords))
            else:
                return poly

        else:
            list_interiors = []

            for interior in poly.interiors:
                p = Polygon(interior)
                if p.area > area_max:
                    list_interiors.append(interior)

            return Polygon(poly.exterior.coords, holes=list_interiors)

    elif isinstance(poly, MultiPolygon):
        result_polygons = []
        for sub_poly in poly.geoms:
            new_sub_poly = close_holes(sub_poly, area_max)
            result_polygons.append(new_sub_poly)
        return MultiPolygon(result_polygons)
    else:
        raise ValueError("Unsupported geometry type")


def fill_geopandas(gdf: gpd.GeoDataFrame, area_max: float) -> gpd.GeoDataFrame:
    filled = gdf.geometry.apply(lambda p: close_holes(p, area_max))
    return filled


def dissolve_geopandas(df: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """One polygon from all polygons of df (faster than GeoPandas dissolve)."""

    [left, bottom, right, top] = df.total_bounds
    left -= 1
    right += 1
    top += 1
    bottom -= 1

    lat_point_list = [left, right, right, left, left]
    lon_point_list = [top, top, bottom, bottom, top]
    polygon_geom = Polygon(zip(lat_point_list, lon_point_list))
    rect = gpd.GeoDataFrame(index=[0], crs=df.crs, geometry=[polygon_geom])
    clipped = gpd.clip(rect, df)
    # Removes artifacts of small topology errors in MERIT-Basins
    clipped = clipped.geometry.apply(lambda p: buffer(p))

    return clipped
