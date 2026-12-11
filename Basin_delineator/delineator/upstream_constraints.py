"""Required and excluded upstream points of an outlet on a projected DEM flow grid."""
import numpy as np


class PointConstraintUnavailable(ValueError):
    """The window cannot satisfy or fully evaluate the point constraints."""


def constrain_outlets(flow, valid, transform, candidate_indices, required_points,
                      excluded_points, seed_radius):
    """Candidate outlets downstream of every required and of no excluded point (metre coordinates).

    Each point snaps to the cell of largest upstream area within seed_radius [m]; its whole search disk
    must lie on valid DEM cells.
    """
    if not np.isfinite(seed_radius) or seed_radius <= 0:
        raise ValueError('A finite positive upstream point snap radius is required.')
    required = np.asarray(required_points, dtype=float)
    excluded = np.asarray(excluded_points, dtype=float)
    if required.ndim != 2 or required.shape[1] != 2 or not len(required) or not np.isfinite(required).all():
        raise ValueError('At least one finite required upstream point is required.')
    if excluded.size == 0:
        excluded = np.empty((0, 2), dtype=float)
    if excluded.ndim != 2 or excluded.shape[1] != 2 or not np.isfinite(excluded).all():
        raise ValueError('Excluded upstream points must be finite coordinate pairs.')
    if (transform.b != 0 or transform.d != 0 or transform.a <= 0 or transform.e >= 0
            or not np.isfinite(tuple(transform)).all()):
        raise ValueError('Upstream constraints require an axis-aligned north-up metre grid.')
    valid = np.asarray(valid, dtype=bool)
    if valid.ndim != 2 or valid.shape != tuple(flow.shape):
        raise ValueError('Flow and valid mask must use the same grid.')
    candidates = np.asarray(candidate_indices, dtype=np.int64).ravel()
    if ((candidates < 0).any() or (candidates >= valid.size).any()
            or not valid.ravel()[candidates].all()):
        raise ValueError('Candidate outlets must be valid flow-grid cells.')
    height, width = valid.shape
    left, top = transform * (0, 0)
    right, bottom = transform * (width, height)
    area = flow.upstream_area(unit='m2').ravel()
    allowed = set(int(index) for index in candidates)
    seeds = []
    for role, points in (('required', required), ('excluded', excluded)):
        for number, (x, y) in enumerate(points):
            if not (left + seed_radius <= x <= right - seed_radius
                    and bottom + seed_radius <= y <= top - seed_radius):
                raise PointConstraintUnavailable(f'{role} point {number + 1} search disk is clipped.')
            # Cells of the search disk only
            c0 = max(0, int(np.floor((x - seed_radius - left) / transform.a)))
            c1 = min(width, int(np.ceil((x + seed_radius - left) / transform.a)))
            r0 = max(0, int(np.floor((top - y - seed_radius) / -transform.e)))
            r1 = min(height, int(np.ceil((top - y + seed_radius) / -transform.e)))
            rr, cc = np.mgrid[r0:r1, c0:c1]
            xx = left + (cc + .5) * transform.a
            yy = top + (rr + .5) * transform.e
            distances = np.hypot(xx - x, yy - y)
            disk = distances <= seed_radius
            if np.any(disk & ~valid[r0:r1, c0:c1]):
                raise PointConstraintUnavailable(f'Missing DEM in {role} point {number + 1} search disk.')
            if not disk.any():
                raise PointConstraintUnavailable(f'No DEM cell center within {role} point {number + 1} snap radius.')
            ids = (rr[disk] * width + cc[disk]).astype(np.int64)
            distance = distances[disk]
            order = np.lexsort((ids, distance, -area[ids]))
            seed = int(ids[order[0]])
            row, col = divmod(seed, width)
            sx, sy = transform * (col + .5, row + .5)
            seeds.append(dict(role=role, point_index=number, input_xy=[float(x), float(y)],
                              snapped_xy=[float(sx), float(sy)],
                              snap_distance_m=float(distance[order[0]]),
                              upstream_area_m2=float(area[seed])))
            visited, index = set(), seed
            while 0 <= index < valid.size and valid.ravel()[index] and index not in visited:
                visited.add(index)
                index = int(flow.idxs_ds[index])
            if role == 'required':
                allowed.intersection_update(visited)
            else:
                allowed.difference_update(visited)
    if not allowed:
        raise PointConstraintUnavailable('No outlet meets all required and excluded upstream points within distance cap.')
    return np.asarray(sorted(allowed), dtype=np.int64), dict(
        seed_snap_radius_m=float(seed_radius), seeds=seeds,
        candidate_count_before=int(candidates.size), candidate_count_after=len(allowed))
