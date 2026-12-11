"""Local-DEM delineation settings shared by the boundary preview and the model build (standard library only)."""
import json
import math
import re

COLUMNS = (
    'delineation_mode', 'target_glacier_id', 'target_min_fraction', 'required_upstream_points', 'excluded_upstream_points',
    'upstream_point_snap_radius_m', 'outlet_search_radius_m',
    'delineation_resolution_m', 'delineation_window_radii_m',
)

# Smallest DEM window of the local DEM delineation (Basin_delineator local_dem.delineate_local_dem):
# an outlet search radius as large always fails there ("Every DEM window must contain ...").
OUTLET_SEARCH_RADIUS_LIMIT_M = 4000.0
OUTLET_SEARCH_RADIUS_MESSAGE = ('The maximum outlet search radius must be less than 4000 m '
                                '(the smallest DEM window of the delineation).')


def check_new_request(settings):
    """Refuse a new upstream-point request that cannot succeed. Not part of normalize: stored jobs stay readable."""
    if (settings.get('delineation_mode') == 'upstream_points' and 'delineation_window_radii_m' not in settings
            and settings['outlet_search_radius_m'] >= OUTLET_SEARCH_RADIUS_LIMIT_M):
        raise ValueError(OUTLET_SEARCH_RADIUS_MESSAGE)
    return settings


def normalize(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError('Delineation settings must be an object.')
    if not value:
        return {}
    unknown = set(value) - set(COLUMNS)
    if unknown:
        raise ValueError('Unknown delineation settings: ' + ', '.join(sorted(unknown)))
    mode = str(value.get('delineation_mode', 'gauge')).strip().lower()
    if mode == 'gauge':
        if any(v not in (None, '') for k, v in value.items() if k != 'delineation_mode'):
            raise ValueError('Point constraints require upstream_points mode.')
        return {}
    if mode not in ('upstream_points', 'glacier_target'):
        raise ValueError('Website delineation mode must be gauge, upstream_points or glacier_target.')
    result = {'delineation_mode': mode}
    if mode == 'upstream_points':
        if any(value.get(k) not in (None, '') for k in ('target_glacier_id', 'target_min_fraction')):
            raise ValueError('Glacier target and point constraints cannot be combined.')
        for key in ('required_upstream_points', 'excluded_upstream_points'):
            points = value.get(key, [])
            if isinstance(points, str):
                try:
                    points = json.loads(points)
                except ValueError as exc:
                    raise ValueError(f'{key} must be a JSON coordinate array.') from exc
            if not isinstance(points, list) or (key.startswith('required') and not points):
                raise ValueError(f'{key} must be a coordinate array; required points cannot be empty.')
            parsed = []
            for pair in points:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2 or any(isinstance(x, bool) for x in pair):
                    raise ValueError(f'{key} must contain [longitude, latitude] pairs.')
                try:
                    lon, lat = map(float, pair)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f'{key} contains invalid coordinates.') from exc
                if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -80 < lat < 84):
                    raise ValueError(f'{key} contains coordinates outside UTM coverage.')
                parsed.append([lon, lat])
            result[key] = parsed
    else:
        if any(value.get(k) not in (None, '') for k in ('required_upstream_points', 'excluded_upstream_points', 'upstream_point_snap_radius_m')):
            raise ValueError('Glacier target and point constraints cannot be combined.')
        glacier_id = str(value.get('target_glacier_id', '')).strip()
        if not any(re.fullmatch(p, glacier_id) for p in (r'RGI60-\d{2}\.\d{5}', r'RGI2000-v7\.0-G-\d{2}-\d{5}')):
            raise ValueError('A valid RGI 6.0 or RGI 7.0 target_glacier_id is required '
                             '(RGI60-13.07076 or RGI2000-v7.0-G-13-07076).')
        raw_fraction = value.get('target_min_fraction')
        try:
            fraction = float(raw_fraction)
        except (TypeError, ValueError) as exc:
            raise ValueError('target_min_fraction must be in (0, 1].') from exc
        if isinstance(raw_fraction, bool) or not math.isfinite(fraction) or not 0 < fraction <= 1:
            raise ValueError('target_min_fraction must be in (0, 1].')
        result.update(target_glacier_id=glacier_id, target_min_fraction=fraction)
    for key in ('upstream_point_snap_radius_m', 'outlet_search_radius_m', 'delineation_resolution_m'):
        if key == 'upstream_point_snap_radius_m' and mode != 'upstream_points':
            continue
        raw = value.get(key, 90 if key == 'delineation_resolution_m' else None)
        try:
            number = float(raw)
        except (ValueError, TypeError) as exc:
            raise ValueError(f'{key} must be explicitly set to a positive number.') from exc
        if isinstance(raw, bool) or not math.isfinite(number) or number <= 0:
            raise ValueError(f'{key} must be finite and positive.')
        result[key] = number
    radii = value.get('delineation_window_radii_m')
    if radii not in (None, ''):
        try:
            radii = json.loads(radii) if isinstance(radii, str) else radii
            if not isinstance(radii, list) or len(radii) < 2 or any(isinstance(r, bool) for r in radii):
                raise ValueError()
            radii = list(map(float, radii))
            if (any(not math.isfinite(r) or r <= result['outlet_search_radius_m'] for r in radii)
                    or any(b - a < result['delineation_resolution_m'] for a, b in zip(radii, radii[1:]))):
                raise ValueError()
        except (ValueError, TypeError) as exc:
            raise ValueError('Window radii require at least two increasing values beyond the outlet search radius, separated by at least one DEM cell.') from exc
        result['delineation_window_radii_m'] = radii
    return result


def from_job(job):
    metadata = job.get('metadata') or {}
    return normalize((metadata.get('job_input') or {}).get('delineation'))


def csv_values(settings):
    normalized = normalize(settings)
    return [json.dumps(normalized[key], allow_nan=False) if isinstance(normalized.get(key), list)
            else normalized.get(key, '') for key in COLUMNS]
