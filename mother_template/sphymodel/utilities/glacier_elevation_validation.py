"""Required glacier elevations must be physical values, never missing-data markers."""
import numpy as np


def require_valid_elevations(values, label, model_ids=None, glacier_ids=None):
    """Reject masked/non-finite values and the pipeline's -9999 nodata marker."""
    try:
        masked = np.ma.asarray(values, dtype=float)
    except (ValueError, TypeError) as exc:
        raise ValueError(label + ': elevations must be numeric.') from exc
    data = masked.filled(np.nan)
    invalid = np.ma.getmaskarray(masked) | ~np.isfinite(data) | (data == -9999)
    if not np.any(invalid):
        return
    flat = np.flatnonzero(invalid)
    details = []
    for name, ids in (('MOD_ID', model_ids), ('GLAC_ID', glacier_ids)):
        if ids is not None:
            affected = np.asarray(ids).ravel()[flat]
            details.append(name + '=' + ','.join(str(value) for value in np.unique(affected)[:10]))
    raise ValueError(
        label + ': ' + str(len(flat)) + ' required elevation value(s) are nodata or non-finite'
        + (' (' + '; '.join(details) + ')' if details else '')
        + '. Supply valid DEM elevations; no elevation interpolation or coarse-DEM fallback was applied.'
    )


def validate_glacier_table_elevations(table, label='glacier.csv', active_only=True):
    """Check MOD_H and GLAC_H of the glacier rows (active_only: rows with FRAC_GLAC > 0)."""
    for column in ('MOD_H', 'GLAC_H'):
        if column not in table.columns:
            raise ValueError(label + ': missing required elevation column ' + column)
    active = table
    if active_only and 'FRAC_GLAC' in table.columns:
        active = table.loc[np.asarray(table['FRAC_GLAC'], dtype=float) > 0]
    model_ids = active['MOD_ID'] if 'MOD_ID' in active.columns else active.index
    glacier_ids = active['GLAC_ID'] if 'GLAC_ID' in active.columns else None
    for column in ('MOD_H', 'GLAC_H'):
        require_valid_elevations(active[column], label + ' ' + column, model_ids, glacier_ids)
