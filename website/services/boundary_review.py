"""Validated subset of the delineation diagnostics shown in the boundary review."""
import json
import math
from pathlib import Path


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _point(value):
    return (isinstance(value, list) and len(value) == 2 and all(_number(v) for v in value)
            and -180 <= value[0] <= 180 and -90 <= value[1] <= 90)


def review_metadata(diagnostic):
    if not isinstance(diagnostic, dict) or not _point(diagnostic.get('snapped_outlet')):
        return None
    area = diagnostic.get('area_km2')
    if not _number(area) or area <= 0:
        return None
    result = {'selected_outlet': diagnostic['snapped_outlet'], 'selected_area_km2': area,
              'geographic_validation': 'not_independently_verified'}
    if diagnostic.get('boundary_source') == 'native_merit':
        result.update(boundary_source='native_merit',
                      routing_interpretation='synthetic_network_for_native_merit_boundary')
        if _point(diagnostic.get('native_merit_outlet')):
            result['native_merit_outlet'] = diagnostic['native_merit_outlet']
        rows = diagnostic.get('glacier_inventory_overlap')
        if isinstance(rows, list):
            clean = [dict(id=r['id'], fraction=min(r['fraction'], 1)) for r in rows[:12]
                     if isinstance(r, dict) and isinstance(r.get('id'), str)
                     and _number(r.get('fraction')) and 0 <= r['fraction'] <= 1+1e-8]
            if clean:
                result['glacier_inventory_overlap'] = clean
                result['partial_glacier_review_required'] = diagnostic.get('partial_glacier_review_required') is True
    if diagnostic.get('boundary_source') == 'user_upload':
        result['boundary_source'] = 'user_upload'
        result['routing_interpretation'] = 'synthetic_network_for_user_supplied_boundary'
        distance = diagnostic.get('input_distance_to_outer_boundary_m')
        if _number(distance) and distance >= 0:
            result['input_distance_to_outer_boundary_m'] = distance
        cells = diagnostic.get('bridge_cells')
        if isinstance(cells, list) and cells:
            result['bridge_cells'] = len(cells)
    fraction = diagnostic.get('target_glacier_fraction')
    required = diagnostic.get('target_min_fraction')
    if (_number(fraction) and 0 <= fraction <= 1 + 1e-8
            and _number(required) and 0 < required <= 1):
        result['target_glacier_coverage'] = {
            'fraction': min(fraction, 1), 'required_fraction': required,
            'interpretation': 'inventory_polygon_overlap_not_hydrologic_contribution'}
    constraints = diagnostic.get('upstream_point_constraints')
    if isinstance(constraints, dict) and isinstance(constraints.get('seeds'), list):
        points = []
        for seed in constraints['seeds']:
            if (not isinstance(seed, dict) or seed.get('role') not in {'required', 'excluded'}
                    or type(seed.get('point_index')) is not int or seed['point_index'] < 0
                    or not _point(seed.get('input_wgs84')) or not _point(seed.get('snapped_wgs84'))
                    or not _number(seed.get('snap_distance_m')) or seed['snap_distance_m'] < 0):
                continue
            points.append({k: seed[k] for k in (
                'role', 'point_index', 'input_wgs84', 'snapped_wgs84', 'snap_distance_m')})
        if points:
            result['constraint_points'] = points
    sensitivity = diagnostic.get('target_coverage_sensitivity')
    if isinstance(sensitivity, dict) and sensitivity.get('method') == 'sampled_nearest_eligible_coverage_v1':
        rows = sensitivity.get('rows')
        clean = []
        for row in rows[:8] if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not _number(row.get('required_fraction')) or not 0 < row['required_fraction'] <= 1:
                continue
            item = {'required_fraction': row['required_fraction'], 'status': row.get('status')}
            if item['status'] == 'no_candidate_in_final_window':
                clean.append(item)
            elif (item['status'] == 'candidate' and _point(row.get('outlet'))
                  and _number(row.get('area_km2')) and row['area_km2'] > 0
                  and _number(row.get('target_fraction')) and 0 <= row['target_fraction'] <= 1 + 1e-8
                  and _number(row.get('distance_m')) and row['distance_m'] >= 0):
                item.update({k: row[k] for k in ('outlet', 'area_km2', 'target_fraction', 'distance_m')})
                item['incomplete'] = row.get('touches_edge') is not False or row.get('touches_nodata') is not False
                item['is_selected_outlet'] = row.get('is_selected_outlet') is True
                clean.append(item)
        if clean:
            result['coverage_sensitivity'] = clean
    bundle = diagnostic.get('local_network_bundle')
    if isinstance(bundle, dict) and _number(bundle.get('resolution_m')) and bundle['resolution_m'] > 0:
        result['native_model_resolution_m'] = bundle['resolution_m']
    context = diagnostic.get('outlet_context')
    nearest = context.get('input_nearest_cell') if isinstance(context, dict) else None
    if (isinstance(nearest, dict) and _point(nearest.get('outlet'))
            and _number(nearest.get('distance_m')) and nearest['distance_m'] >= 0
            and _number(nearest.get('area_km2')) and nearest['area_km2'] > 0
            and nearest.get('relation_to_selected') in {
                'same_cell', 'selected_downstream', 'selected_upstream',
                'different_branches', 'separate_drainage'}):
        result['input_nearest_cell'] = {k: nearest[k] for k in (
            'outlet', 'distance_m', 'area_km2', 'relation_to_selected')}
        result['input_nearest_cell']['incomplete'] = nearest.get('incomplete') is not False
    if (isinstance(context, dict) and context.get('relation_to_selected') != 'same_cell'
            and _point(context.get('candidate_outlet'))):
        fields = ['candidate_area_km2', 'candidate_distance_m', 'search_radius_m']
        if all(_number(context.get(k)) and context[k] > 0 for k in fields):
            result['candidate'] = {k: context[k] for k in fields}
            result['candidate']['outlet'] = context['candidate_outlet']
            result['candidate']['incomplete'] = context.get('candidate_incomplete') is True
            result['candidate']['constraints_not_checked'] = bool(
                diagnostic.get('upstream_point_constraints') or diagnostic.get('target_glacier_id')
                or diagnostic.get('target_min_fraction') is not None)
    return result


def attach_review(geojson_path):
    """Enrich a newly generated boundary; never change its geometry."""
    geojson_path = Path(geojson_path)
    diagnostic_path = geojson_path.with_suffix('.delineation.json')
    if not diagnostic_path.is_file() or not geojson_path.is_file():
        return
    try:
        review = review_metadata(json.loads(diagnostic_path.read_text(encoding='utf-8')))
    except (ValueError, OSError):
        return
    if review is None:
        return
    data = json.loads(geojson_path.read_text(encoding='utf-8'))
    data['delineation_review'] = review
    geojson_path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
