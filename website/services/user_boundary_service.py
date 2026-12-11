"""Replacement boundary uploaded or drawn by the job owner."""
import base64
import json
import math
from pathlib import Path
import shutil
import subprocess
import uuid

# input_method of a boundary edited on the website map (file uploads: 'file').
MAP_EDIT = 'map_edit'


NO_OUTLET = 'The current boundary has no selected outlet; upload a boundary file instead.'


def reviewed_outlet(root, name):
    """The snapped_outlet of <name>.delineation.json under review, [lon, lat], or None."""
    from services.boundary_review import _point
    try:
        diagnostic = json.loads((root / (name + '.delineation.json')).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        diagnostic = None
    if isinstance(diagnostic, dict) and diagnostic.get('accepted') is not False:
        outlet = diagnostic.get('snapped_outlet')
        if _point(outlet):
            return [float(outlet[0]), float(outlet[1])]
    return None


def current_outlet(root, name):
    """reviewed_outlet, or a 409 (code no_outlet) when the boundary has none."""
    from http import HTTPStatus
    from server.core import AppError
    outlet = reviewed_outlet(root, name)
    if outlet is None:
        raise AppError(HTTPStatus.CONFLICT, NO_OUTLET, {'code': 'no_outlet'})
    return outlet


def with_reviewed_outlet(geojson, root, name, area_km2=None):
    """The boundary GeoJSON with delineation_review.selected_outlet set when known.

    A GeoJSON without a review block gets the outlet the server keeps for a map edit (reviewed_outlet).
    """
    if not isinstance(geojson, dict) or isinstance(geojson.get('delineation_review'), dict):
        return geojson
    outlet = reviewed_outlet(root, name)
    if outlet is None:
        return geojson
    review = {'selected_outlet': outlet, 'geographic_validation': 'not_independently_verified'}
    if isinstance(area_km2, (int, float)) and not isinstance(area_km2, bool) and math.isfinite(area_km2) and area_km2 > 0:
        review['selected_area_km2'] = float(area_km2)
    return dict(geojson, delineation_review=review)


def worker_failure(log_text, input_method):
    """The error returned for a failed worker run (map edits get the worker's own reason)."""
    from http import HTTPStatus
    from server.core import AppError
    # The log (traceback, server paths) stays on the server; the user gets the worker's own reason.
    details = {}
    lines = [line[len('ValueError: '):] for line in log_text.splitlines() if line.startswith('ValueError: ')]
    reason = lines[-1].strip() if lines else ''
    if input_method != MAP_EDIT:
        from server.jobs import public_text
        return AppError(HTTPStatus.BAD_REQUEST, public_text(reason) or 'The uploaded boundary could not be processed.', details)
    if 'crosses itself' in reason:
        details['code'] = 'self_intersection'
    elif 'overlaps another part' in reason:
        details['code'] = 'part_overlap'
    elif 'too few distinct vertices' in reason:
        details['code'] = 'too_few'
    return AppError(HTTPStatus.BAD_REQUEST, reason or 'The edited boundary could not be processed.', details)


def replace_boundary(job_id, data):
    from http import HTTPStatus
    from server.core import AppError, update_job_record, job_storage_name, JOBS_DIR, PUBLIC_PREVIEW_DIR, grid_limit_for, hard_grid_limit_message, now_ts, suggested_model_resolution, PREVIEW_TTL_SECONDS
    from server.jobs import get_job, job_input_from_row, move_pending_runoff_upload
    from services import boundary_service
    from server import data_paths
    from services import user_data_upload
    if not isinstance(data, dict):
        raise AppError(HTTPStatus.BAD_REQUEST, 'Boundary upload must be an object.')
    suffix = Path(str(data.get('filename', ''))).suffix.lower()
    if suffix not in {'.zip', '.geojson', '.json'}:
        raise AppError(HTTPStatus.BAD_REQUEST, 'Upload a Shapefile ZIP or GeoJSON.')
    input_method = data.get('input_method')
    if input_method not in (None, MAP_EDIT):
        raise AppError(HTTPStatus.BAD_REQUEST, 'Unknown boundary input method.')
    if input_method == MAP_EDIT and suffix != '.geojson':
        raise AppError(HTTPStatus.BAD_REQUEST, 'A boundary edited on the map must be sent as GeoJSON.')
    encoded = data.get('content_base64')
    if not isinstance(encoded, str) or len(encoded) > 14 * 1024 * 1024:
        raise AppError(HTTPStatus.BAD_REQUEST, 'Boundary upload exceeds 10 MB.')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise AppError(HTTPStatus.BAD_REQUEST, 'Invalid boundary upload encoding.') from exc
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise AppError(HTTPStatus.BAD_REQUEST, 'Boundary upload must be nonempty and at most 10 MB.')
    job = get_job(job_id)
    name = job_storage_name(job)
    root = (JOBS_DIR / name / 'boundary').resolve()
    if JOBS_DIR.resolve() not in root.parents:
        raise AppError(HTTPStatus.BAD_REQUEST, 'Invalid boundary job directory.')
    allowed = "AND (user_status = 'boundary_confirmation_required' OR (status = 'boundary_failed' AND user_status = 'rejected'))"
    guard = allowed + " AND COALESCE(json_extract(metadata_json, '$.boundary_upload_in_progress'), 0) = 0"
    token = uuid.uuid4().hex
    if not update_job_record(job_id, lambda m: m.update(boundary_upload_in_progress=token), where=guard):
        raise AppError(HTTPStatus.CONFLICT, 'Boundary replacement requires a job awaiting confirmation with no upload in progress.')
    stage = root / 'uploaded_revisions' / token
    backups = {}
    published = False
    moved_runoff = None
    moved_bundle = None
    pending_runoff = (job.get('metadata') or {}).get('pending_runoff_upload')
    try:
        stage.mkdir(parents=True, exist_ok=True)
        upload = stage / ('source' + suffix)
        upload.write_bytes(raw)
        # A map edit keeps the outlet of the boundary under review, never a client-sent or anchor point.
        longitude, latitude = (current_outlet(root, name) if input_method == MAP_EDIT
                               else (job['outlet_longitude'], job['outlet_latitude']))
        command = [boundary_service.delineate_python(), str(Path(__file__).with_name('user_boundary_worker.py')),
                   '--upload', str(upload), '--dem', str(data_paths.shared_dem_path()),
                   '--output', str(stage), '--name', name,
                   '--longitude', str(longitude), '--latitude', str(latitude),
                   '--resolution', str(job['model_res'])]
        if input_method == MAP_EDIT:
            # Stricter than a file upload: no silent repair. The outlet moves to the nearest cell, as for a file.
            command.append('--strict-geometry')
        with (stage / 'processing.log').open('w') as log:
            run = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=180)
        if run.returncode:
            raise worker_failure((stage / 'processing.log').read_text(errors='replace'), input_method)
        fresh = get_job(job_id)
        if ((fresh['status'], fresh['user_status']) != (job['status'], job['user_status'])
                or fresh['metadata'].get('boundary_upload_in_progress') != token):
            raise AppError(HTTPStatus.CONFLICT, 'The job changed while the boundary was processed.')
        diag_path = stage / (name + '.delineation.json')
        diagnostic = json.loads(diag_path.read_text())
        cells = diagnostic['domain_cells']
        # The boundary of a local DEM job is built on a network at the model grid, like its own.
        grid_limit = grid_limit_for((job.get('metadata') or {}).get('job_input') or {}, float(job['model_res']))
        if cells > grid_limit:
            details = {'estimated_grid_cells': cells, 'hard_grid_limit': grid_limit,
                       'suggested_model_resolution_m': suggested_model_resolution(float(job['model_res']), cells, grid_limit),
                       'resolution_suggestion_is_estimate': True}
            if input_method == MAP_EDIT:
                details['code'] = 'grid_limit'
            raise AppError(HTTPStatus.BAD_REQUEST, hard_grid_limit_message(grid_limit), details)
        request = boundary_service.BoundaryRequest(
            job_id, job['job_name'], job['share_token'], job['model_resolution_100m'],
            *diagnostic['snapped_outlet'], job['simulation_start_year'],
            job['simulation_end_year'], job.get('public_preview_url', ''))
        preview = stage / 'basin_boundary_preview.png'
        boundary_service.make_preview_image(preview, request, diagnostic['area_km2'],
                                            cells, geojson_path=stage/(name+'.geojson'))
        bundle = Path(diagnostic['local_network_bundle']['path'])
        destination = root / 'local_networks' / bundle.name
        destination.parent.mkdir(exist_ok=True)
        shutil.move(str(bundle), destination)
        moved_bundle = destination
        diagnostic['local_network_bundle']['path'] = str(destination)
        diag_path.write_text(json.dumps(diagnostic, indent=2))
        targets = [root/(name+'.geojson'), root/(name+'.delineation.json'),
                   root/'public_preview/basin_boundary_preview.png',
                   PUBLIC_PREVIEW_DIR/job['share_token']/'basin_boundary_preview.png']
        backups = {path: path.read_bytes() if path.is_file() else None for path in targets}
        # No build is allowed during publication; restore all old files on failure.
        for filename in [name + '.geojson', name + '.delineation.json']:
            shutil.copyfile(stage / filename, root / (filename + '.uploading'))
            (root / (filename + '.uploading')).replace(root / filename)
        for folder in [root/'public_preview', PUBLIC_PREVIEW_DIR/job['share_token']]:
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(preview, folder/'basin_boundary_preview.png.uploading')
            (folder/'basin_boundary_preview.png.uploading').replace(folder/'basin_boundary_preview.png')
        if pending_runoff:
            moved_runoff = move_pending_runoff_upload(job_input_from_row(job), str(root.parent), pending_runoff)
        revalidate_kinds = []

        def complete(metadata):
            metadata.pop('boundary_upload_in_progress', None)
            # Uploaded DEM/forcing were checked against the previous basin.
            revalidate_kinds[:] = user_data_upload.mark_boundary_changed(metadata)
            boundary = metadata.setdefault('boundary', {})
            boundary.update(source='user_upload', input_method=input_method or 'file',
                            area_km2=diagnostic['area_km2'], uploaded_revision=stage.name,
                            model_outlet=[float(value) for value in diagnostic['snapped_outlet']])
            boundary.pop('confirmed_at', None)
            metadata.pop('boundary_error', None)
            metadata.setdefault('paths', {}).update(job_dir=str(root.parent), boundary_dir=str(root))
            if moved_runoff:
                metadata['runoff_upload'] = moved_runoff
                metadata.pop('pending_runoff_upload', None)
        changed = update_job_record(job_id, complete, where=allowed,
                          status='waiting_boundary_confirmation', user_status='boundary_confirmation_required',
                          basin_area_km2=diagnostic['area_km2'], estimated_grid_cells=cells,
                          public_preview_path=str(PUBLIC_PREVIEW_DIR/job['share_token']/'basin_boundary_preview.png'),
                          public_preview_expires_at=now_ts()+PREVIEW_TTL_SECONDS)
        if not changed:
            raise AppError(HTTPStatus.CONFLICT, 'The job changed before boundary publication completed.')
        published = True
        user_data_upload.revalidate_after_boundary_change(job_id, revalidate_kinds)
        return get_job(job_id)
    finally:
        if not published:
            if moved_runoff and pending_runoff:
                original = Path(pending_runoff['pending_file_path'])
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(moved_runoff['runoff_file_path'], original)
            for path, previous in backups.items():
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(previous)
            # A failed or refused upload leaves nothing behind (a published one keeps its revision folder).
            if moved_bundle is not None:
                shutil.rmtree(moved_bundle, ignore_errors=True)
            shutil.rmtree(stage, ignore_errors=True)
        def release(metadata):
            if metadata.get('boundary_upload_in_progress') == token:
                metadata.pop('boundary_upload_in_progress', None)
        update_job_record(job_id, release)
