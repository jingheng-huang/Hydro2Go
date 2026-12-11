"""GIS subprocess that builds the routing network of a user boundary."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import sys
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--upload', required=True)
    parser.add_argument('--dem', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--name', required=True)
    parser.add_argument('--longitude', type=float, required=True)
    parser.add_argument('--latitude', type=float, required=True)
    parser.add_argument('--resolution', type=float, required=True)
    # A boundary edited on the website map: simple polygons without holes, no silent repair.
    parser.add_argument('--strict-geometry', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.name):
        raise ValueError('Invalid boundary storage name.')
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / 'src'))
    from funcs.proj_data import ensure_proj_data
    ensure_proj_data()  # the website starts this worker without an activated environment
    # PCRaster must load before GDAL in the macOS GIS environment.
    import pcraster  # noqa: F401
    sys.path.insert(0, str(root / 'Basin_delineator'))
    sys.path.insert(0, str(root / 'website'))
    import geopandas as gpd
    from delineator.user_boundary_network import build_user_boundary_network
    from funcs.local_network_bundle import export_local_network_bundle
    from services.boundary_review import attach_review
    upload = Path(args.upload).resolve()
    dem = Path(args.dem).resolve()
    # The outlet goes to the nearest cell of the boundary, at any distance; the routing ends there.
    result = build_user_boundary_network(upload, dem, args.longitude,
                                         args.latitude, args.resolution,
                                         strict=args.strict_geometry)
    folder = Path(args.output).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    stat = dem.stat()
    provenance = dict(dem_path=str(dem), dem_size_bytes=stat.st_size,
                      dem_mtime_ns=stat.st_mtime_ns,
                      source_verification='path_and_stat_only_not_raster_content_hash',
                      uploaded_boundary_sha256=hashlib.sha256(upload.read_bytes()).hexdigest())
    bundle = export_local_network_bundle(result, folder / 'local_networks' / uuid.uuid4().hex,
                                         provenance=provenance)
    diagnostic = dict(result.diagnostics, accepted=True,
                      local_network_bundle=dict(path=bundle['root'], identity=bundle['identity'],
                                                resolution_m=bundle['resolution']))
    geojson = folder / (args.name + '.geojson')
    gpd.GeoDataFrame(geometry=[result.geometry], crs=4326).to_file(geojson, driver='GeoJSON')
    (folder / (args.name + '.delineation.json')).write_text(
        json.dumps(diagnostic, indent=2, allow_nan=False), encoding='utf-8')
    attach_review(geojson)
    print(json.dumps(dict(area_km2=diagnostic['area_km2'],
                         snapped_outlet=diagnostic['snapped_outlet'],
                         resolution_m=bundle['resolution'], boundary_source='user_upload')))


if __name__ == '__main__':
    main()
