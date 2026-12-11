"""Read a confirmed local-network bundle of a boundary without GIS libraries."""
import hashlib
import json
import math
from pathlib import Path

FILES = {'clone.map', 'ldd.map', 'station.map', 'boundary.gpkg',
         'clone.map.aux.xml', 'ldd.map.aux.xml', 'station.map.aux.xml'}


def confirmed_settings(boundary_dir, storage_name, model_resolution, required=False, dem_path=None):
    if boundary_dir is None:
        if required:
            raise ValueError('Regenerate and confirm the local DEM boundary before building the model.')
        return {}
    root = Path(boundary_dir).resolve()
    diagnostic_path = root / (storage_name + '.delineation.json')
    if diagnostic_path.parent != root:
        raise ValueError('Invalid boundary storage name.')
    if not diagnostic_path.is_file():
        if required:
            raise ValueError('Regenerate and confirm the local DEM boundary before building the model.')
        return {}
    diagnostic = json.loads(diagnostic_path.read_text(encoding='utf-8'))
    reference = diagnostic.get('local_network_bundle')
    if not reference:
        if required or diagnostic.get('accepted') is True:
            raise ValueError('Local DEM boundary has no saved network; regenerate its preview before building.')
        return {}
    directory = Path(reference['path']).resolve()
    if (root / 'local_networks').resolve() != root / 'local_networks' or directory.parent != root / 'local_networks':
        raise ValueError('Local network bundle is outside this boundary job.')
    raw = (directory / 'manifest.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != reference.get('identity'):
        raise ValueError('Confirmed local network manifest has changed; regenerate the boundary preview.')
    manifest = json.loads(raw)
    if dem_path is not None:
        provenance = manifest.get('provenance') or {}
        source = Path(dem_path).resolve()
        recorded = provenance.get('dem_path')
        if not recorded or Path(recorded).resolve() != source:
            raise ValueError('The configured DEM differs from the confirmed boundary DEM; regenerate and confirm the boundary.')
        stat = source.stat()
        if stat.st_size != provenance.get('dem_size_bytes') or stat.st_mtime_ns != provenance.get('dem_mtime_ns'):
            raise ValueError('The boundary DEM file has changed; regenerate and confirm the boundary.')
    for source in (manifest.get('provenance') or {}).get('merit_direction_sources', []):
        path = Path(source['path'])
        if not path.is_file():
            raise ValueError('The native MERIT source is unavailable; regenerate the boundary.')
        stat = path.stat()
        if stat.st_size != source['size_bytes'] or stat.st_mtime_ns != source['mtime_ns']:
            raise ValueError('The native MERIT source has changed; regenerate and confirm the boundary.')
    if type(manifest.get('version')) is not int or manifest['version'] not in (1, 2) or set(manifest.get('files', {})) != FILES:
        raise ValueError('Unsupported confirmed local network bundle.')
    for name, expected in manifest['files'].items():
        path = directory / name
        if path.resolve().parent != directory or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Confirmed local network file has changed: ' + name)
    native = float(manifest['delineation']['resolution_m'])
    if not math.isfinite(native) or native <= 0 or native != float(reference['resolution_m']):
        raise ValueError('Invalid confirmed local network resolution.')
    if native != float(model_resolution):
        raise ValueError(f'Local DEM model requires {native:g} m model resolution to preserve the confirmed network; coarse-grid transfer is not yet enabled.')
    outlet = manifest['delineation']['snapped_outlet']
    if (not isinstance(outlet, list) or len(outlet) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in outlet)
            or not -180 <= outlet[0] <= 180 or not -90 <= outlet[1] <= 90):
        raise ValueError('Invalid confirmed local network outlet.')
    return dict(local_network_bundle=str(directory), flow_outlets=json.dumps([outlet]),
                clone_cover_polygon='no', basin_fraction_weighting='yes')
