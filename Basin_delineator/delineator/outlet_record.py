"""<id>.delineation.json of a MERIT-Basins vector delineation (unrounded snapped outlet)."""
import json
from pathlib import Path

# Records of a small-glacier probe that was tried before the vector delineation and not used.
PROBE_METHODS = {'native_merit_probe', 'local_dem_probe'}


def write_vector_outlet_record(path, input_outlet, snapped_outlet, snap_distance_m, area_km2, high_res):
    """Write the record (unrounded outlet); an unused probe record written earlier is kept under "probe"."""
    path = Path(path)
    record = dict(method='merit_basins', boundary_source='merit_basins',
                  resolution='high' if high_res else 'low',
                  input_outlet=[float(v) for v in input_outlet],
                  snapped_outlet=[float(v) for v in snapped_outlet],
                  snap_distance_m=float(snap_distance_m), area_km2=float(area_km2))
    try:
        previous = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        previous = None
    if isinstance(previous, dict) and previous.get('method') in PROBE_METHODS:
        record['probe'] = previous
    path.write_text(json.dumps(record, indent=2), encoding='utf-8')
    return record
