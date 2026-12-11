"""Routing network inside a given boundary (own upload, map edit or native MERIT boundary)."""
import heapq
import math
from pathlib import Path
import tempfile
import zipfile

import numpy as np


# Largest vertex count of a boundary edited on the website map
MAP_EDIT_MAX_VERTICES = 200_000


def check_edited_boundary(frame):
    """Geometry of a map-edited boundary: closed polygons without holes, self-crossings or overlaps (no repair)."""
    import shapely
    from shapely.validation import explain_validity
    if len(frame) != 1:
        raise ValueError('The edited boundary must be a single polygon or multi-polygon.')
    geometry = frame.geometry.iloc[0]
    if geometry is None or geometry.is_empty or geometry.geom_type not in {'Polygon', 'MultiPolygon'}:
        raise ValueError('The edited boundary must be a single polygon or multi-polygon.')
    parts = [geometry] if geometry.geom_type == 'Polygon' else list(geometry.geoms)
    if any(len(part.interiors) for part in parts):
        raise ValueError('The edited boundary must not contain holes.')
    if sum(len(part.exterior.coords) for part in parts) > MAP_EDIT_MAX_VERTICES:
        raise ValueError('The edited boundary has too many vertices.')
    # Two neighbouring vertices dragged onto the same 6-decimal coordinate are harmless.
    geometry = shapely.remove_repeated_points(geometry)
    parts = [geometry] if geometry.geom_type == 'Polygon' else list(geometry.geoms)
    if any(len(part.exterior.coords) < 4 for part in parts):
        raise ValueError('The edited boundary has too few distinct vertices; a boundary needs at least 3.')
    for part in parts:
        if not part.is_valid:
            raise ValueError('The edited boundary crosses itself; move the vertices so the outline '
                             f'does not cross ({explain_validity(part)}).')
    if not geometry.is_valid:
        raise ValueError('The edited outline overlaps another part of the boundary '
                         f'({explain_validity(geometry)}).')
    return geometry


def read_user_boundary(path, strict=False):
    """WGS84 (Multi)Polygon of a boundary file (ZIP shapefile, .shp, .gpkg, GeoJSON); strict for map edits."""
    import geopandas as gpd
    path = Path(path)
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as tmp:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if sum(m.file_size for m in members) > 100 * 1024 * 1024:
                raise ValueError('The extracted boundary exceeds 100 MB.')
            shapes = [m for m in members if Path(m.filename).suffix.lower() == '.shp'
                      and not m.filename.startswith('__MACOSX/')]
            if len(shapes) != 1:
                raise ValueError('Upload a ZIP containing exactly one Shapefile dataset.')
            selected = Path(shapes[0].filename)
            components = {}
            for member in members:
                name = Path(member.filename)
                if name.parent == selected.parent and name.stem.lower() == selected.stem.lower():
                    suffix = name.suffix.lower()
                    if suffix in {'.shp', '.shx', '.dbf', '.prj', '.cpg'}:
                        if suffix in components:
                            raise ValueError('The ZIP contains duplicate Shapefile components.')
                        target = Path(tmp) / ('boundary' + suffix)
                        target.write_bytes(archive.read(member))
                        components[suffix] = target
            if not {'.shp', '.shx', '.dbf', '.prj'} <= components.keys():
                raise ValueError('The Shapefile ZIP requires .shp, .shx, .dbf and .prj files.')
            frame = gpd.read_file(components['.shp'])
    elif path.suffix.lower() in {'.geojson', '.json', '.shp', '.gpkg'}:
        # .shp and .gpkg come from the outlet column use_own_boundary
        frame = gpd.read_file(path)
    else:
        raise ValueError('Give a Shapefile (.shp or ZIP), GeoPackage or GeoJSON polygon.')
    if frame.empty or frame.crs is None:
        raise ValueError('The boundary must contain polygons and a known coordinate system.')
    if strict:
        frame = gpd.GeoDataFrame(geometry=[check_edited_boundary(frame.to_crs(4326))], crs=4326)
    # The boundary is used as supplied: only make_valid and removal of non-area parts
    from shapely import make_valid
    from shapely.geometry import MultiPolygon
    geometry = make_valid(frame.to_crs(4326).geometry.dropna().make_valid().union_all())
    if geometry.geom_type == 'GeometryCollection':
        parts = [g for g in geometry.geoms if g.geom_type in {'Polygon', 'MultiPolygon'}]
        geometry = make_valid(MultiPolygon([q for g in parts for q in getattr(g, 'geoms', [g])]))
    if geometry.is_empty or geometry.geom_type not in {'Polygon', 'MultiPolygon'}:
        raise ValueError('The uploaded file contains no polygon area.')
    xmin, ymin, xmax, ymax = geometry.bounds
    if not (-180 <= xmin <= xmax <= 180 and -80 < ymin <= ymax < 84):
        raise ValueError('The boundary is outside supported UTM coverage.')
    return geometry


def constrained_ldd(elevation, mask, outlet, cell_size):
    """PCRaster LDD that routes every masked cell to the outlet, preferring downhill paths.

    A detached part is joined through the fewest bridge cells outside the mask (listed in the diagnostics).
    """
    z = np.asarray(elevation, dtype=float)
    mask = np.asarray(mask, dtype=bool)
    if z.ndim != 2 or mask.shape != z.shape or not mask.any():
        raise ValueError('A nonempty 2-D boundary mask matching the DEM is required.')
    if not np.isfinite(z[mask]).all():
        raise ValueError('The user boundary includes missing DEM elevations.')
    if not math.isfinite(cell_size) or cell_size <= 0:
        raise ValueError('A positive cell size in metres is required.')
    r0, c0 = outlet
    if not (0 <= r0 < z.shape[0] and 0 <= c0 < z.shape[1] and mask[r0, c0]):
        raise ValueError('The selected outlet must lie in the user boundary mask.')
    ldd, distance = _route_to_outlet(z, mask, outlet, cell_size, bridges=False)
    bridge = np.zeros(mask.shape, dtype=bool)
    if not np.isfinite(distance[mask]).all():
        ldd, distance = _route_to_outlet(z, mask, outlet, cell_size, bridges=True)
        if not np.isfinite(distance[mask]).all():
            raise ValueError('A detached part of the boundary cannot be connected to the outlet without '
                             'crossing cells outside the DEM coverage; upload that part as a separate basin.')
        offsets = {code: (-dr, -dc) for dr, dc, code in NEIGHBORS}
        done = np.zeros(mask.shape, dtype=bool)
        done[r0, c0] = True
        for r, c in zip(*np.nonzero(mask)):
            path = []
            while not done[r, c]:
                path.append((r, c))
                dr, dc = offsets[int(ldd[r, c])]
                r, c = r + dr, c + dc
            for cell in path:
                done[cell] = True
                bridge[cell] = not mask[cell]
        ldd[~(mask | bridge)] = 255
    return ldd, dict(method='user_boundary_constrained_routing_v1',
                     interpretation='synthetic_network_for_user_supplied_boundary',
                     domain_cells=int(mask.sum() + bridge.sum()), outlet_row=int(r0),
                     outlet_col=int(c0), uphill_penalty=10,
                     bridge_cells=[[int(r), int(c)] for r, c in zip(*np.nonzero(bridge))],
                     geographic_validation='user_supplied_not_independently_verified')


# PCRaster direction from the upstream neighbor to the settled cell.
NEIGHBORS = [(-1,-1,3),(-1,0,2),(-1,1,1),(0,-1,6),
             (0,1,4),(1,-1,9),(1,0,8),(1,1,7)]


def _route_to_outlet(z, mask, outlet, cell_size, bridges):
    """Least-cost tree to the outlet; with bridges, fewest outside cells first."""
    r0, c0 = outlet
    distance = np.full(z.shape, np.inf)
    crossings = np.full(z.shape, np.iinfo(np.int64).max)
    ldd = np.full(z.shape, 255, dtype=np.uint8)
    distance[r0, c0] = 0
    crossings[r0, c0] = 0
    ldd[r0, c0] = 5
    queue = [(0, 0., r0, c0)]
    while queue:
        hops, cost, r, c = heapq.heappop(queue)
        if (hops, cost) != (crossings[r, c], distance[r, c]):
            continue
        for dr, dc, code in NEIGHBORS:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < z.shape[0] and 0 <= nc < z.shape[1]):
                continue
            # Bridge cells join the model, so they need a DEM elevation (no-data cells are NaN).
            if not (mask[nr, nc] or (bridges and math.isfinite(z[nr, nc]))):
                continue
            length = cell_size * math.hypot(dr, dc)
            # Uphill flow costs 10 times the rise [m] but stays possible
            candidate = cost + length + 10 * max(0., z[r, c] - z[nr, nc])
            step = hops + (not mask[nr, nc])
            if (step, candidate) < (crossings[nr, nc], distance[nr, nc]):
                crossings[nr, nc] = step
                distance[nr, nc] = candidate
                ldd[nr, nc] = code
                heapq.heappush(queue, (step, candidate, nr, nc))
    return ldd, distance


def build_user_boundary_network(boundary_path, dem_path, longitude, latitude,
                                resolution=90, snap_radius=None, strict=False):
    """Network of an own boundary file draining to the cell nearest the outlet (snap_radius [m], None = any)."""
    return build_polygon_network(read_user_boundary(boundary_path, strict), dem_path,
                                 longitude, latitude, resolution, snap_radius)


def build_polygon_network(geographic, dem_path, longitude, latitude,
                          resolution=90, snap_radius=180):
    """Network of a WGS84 polygon on a UTM model grid of resolution [m]; outlet within snap_radius [m] (None = any)."""
    import geopandas as gpd
    from affine import Affine
    from osgeo import gdal
    from pyproj import Transformer
    from shapely.geometry import Point, MultiLineString
    from funcs.ihu_routing import coverage_fraction
    from .local_dem import LocalCatchment
    if not math.isfinite(resolution) or resolution <= 0:
        raise ValueError('A positive model resolution is required.')
    if snap_radius is not None and (not math.isfinite(snap_radius) or snap_radius < 0):
        raise ValueError('Outlet snap radius must be finite and nonnegative.')
    if not (-180 <= longitude <= 180 and -80 < latitude < 84):
        raise ValueError('The outlet must be a valid longitude/latitude coordinate.')
    if (geographic is None or geographic.is_empty or not geographic.is_valid
            or geographic.geom_type not in {'Polygon', 'MultiPolygon'}):
        raise ValueError('A valid nonempty polygon is required for constrained routing.')
    center = geographic.centroid
    zone = min(60, int((center.x + 180) // 6) + 1)
    epsg = (32600 if center.y >= 0 else 32700) + zone
    polygon = gpd.GeoSeries([geographic], crs=4326).to_crs(epsg).iloc[0]
    x0, y0, x1, y1 = polygon.bounds
    bounds = (math.floor(x0/resolution)*resolution-resolution,
              math.floor(y0/resolution)*resolution-resolution,
              math.ceil(x1/resolution)*resolution+resolution,
              math.ceil(y1/resolution)*resolution+resolution)
    cells = round((bounds[2]-bounds[0])/resolution) * round((bounds[3]-bounds[1])/resolution)
    if cells > 2_000_000:
        raise ValueError('The user boundary grid exceeds two million cells; choose a coarser grid.')
    gdal.UseExceptions()
    ds = gdal.Warp('', str(dem_path), format='MEM', dstSRS=f'EPSG:{epsg}',
                   outputBounds=bounds, xRes=resolution, yRes=resolution,
                   resampleAlg='bilinear', overviewLevel='NONE', errorThreshold=0,
                   dstNodata=-9999, outputType=gdal.GDT_Float32)
    if ds is None:
        raise ValueError('The configured DEM cannot be read.')
    elevation = ds.ReadAsArray().astype(float)
    elevation[elevation == -9999] = np.nan  # no data: never a bridge cell
    transform = Affine.from_gdal(*ds.GetGeoTransform())
    ds = None
    fraction = coverage_fraction(polygon, elevation.shape, transform)
    mask = fraction > 0
    if not mask.any() or not np.isfinite(elevation[mask]).all():
        raise ValueError('The configured DEM does not cover the complete user boundary.')
    rr, cc = np.nonzero(mask)
    forward = Transformer.from_crs(4326, epsg, always_xy=True)
    inverse = Transformer.from_crs(epsg, 4326, always_xy=True)
    x, y = forward.transform(longitude, latitude)
    parts = [polygon] if polygon.geom_type == 'Polygon' else list(polygon.geoms)
    outer_boundary = MultiLineString([part.exterior for part in parts])
    boundary_distance = float(outer_boundary.distance(Point(x, y)))
    xx = transform.c + (cc+.5)*resolution
    yy = transform.f - (rr+.5)*resolution
    distance = np.hypot(xx-x, yy-y)
    i = int(np.argmin(distance))
    if snap_radius is not None and distance[i] > snap_radius:
        raise ValueError('The outlet is outside the allowed snap distance from the user boundary grid.')
    outlet = (int(rr[i]), int(cc[i]))
    ldd, diagnostic = constrained_ldd(elevation, mask, outlet, resolution)
    clone = ldd != 255
    station = np.zeros(mask.shape, dtype=np.int32)
    station[outlet] = 1
    lon, lat = inverse.transform(xx[i], yy[i])
    diagnostic.update(resolution_m=float(resolution), area_km2=polygon.area/1e6,
                      input_outlet=[longitude, latitude], snapped_outlet=[lon, lat],
                      snap_distance_m=float(distance[i]), input_point_role='user_boundary_outlet',
                      input_distance_to_outer_boundary_m=boundary_distance,
                      boundary_source='user_upload', basin_fraction_weighting='yes')
    return LocalCatchment(geographic, lon, lat, diagnostic,
                          dict(clone=clone, ldd=ldd, station=station,
                               transform=transform, crs=epsg))
