"""Glacier outlines, ice thickness and debris cover of the glacier stage ([Database] glaciershp, ice_depth_file, ...).

Settings GLACIER_OUTLINES and ICE_THICKNESS (website: data-source panel of a job):

- outlines ``rgi6`` (default): RGI 6.0 (RGI Consortium 2017); ``rgi7``: RGI 7.0 (RGI 7.0 Consortium 2023,
  doi:10.5067/f6jmovy5navz), ID_ROW = 7,000,000 + n.
- ice thickness ``farinotti`` (default): Farinotti et al. (2019), doi:10.3929/ethz-b-000315707, RGI 6.0-based;
  ``iceboost``: IceBoost v2.0 (Maffezzoli et al. 2026, doi:10.5281/zenodo.20463551), 100 m mosaic of the
  chosen outlines, rescaled per glacier to the published volumes.
- debris cover: Scherler et al. (2018), intersected with the chosen outlines.

A website job may upload its own ice thickness or debris cover ([Database] ice_depth_file / dbcovershp of
the job, never rescaled). RGI 7.0 outlines take only IceBoost (MATCHING_THICKNESS). GMB observations stay
RGI 6.0 (Hugonnet et al. 2021, Barandun et al. 2021). The defaults add nothing to the generated cfg.
"""
from __future__ import annotations

# [Database] keys of the glacier stage.
GLACIER_PATH_KEYS = ('glaciershp', 'gla_id_relation_with_rgi_file', 'ice_depth_file', 'dbcovershp')
OUTLINES = ('rgi6', 'rgi7')
THICKNESS = ('farinotti', 'iceboost')
DEFAULT_OUTLINES = 'rgi6'
DEFAULT_THICKNESS = 'farinotti'
OUTLINE_LABELS = {'rgi6': 'RGI 6.0', 'rgi7': 'RGI 7.0'}
THICKNESS_LABELS = {'farinotti': 'Farinotti et al. 2019', 'iceboost': 'IceBoost v2.0'}
UPLOAD_THICKNESS = 'upload'
DEFAULT_DEBRIS = 'scherler2018'
DEBRIS_LABEL = 'Scherler et al. 2018'

ROOT = '${DATABASE_ROOT}'
_OUTLINE_PATHS = {
    'rgi6': {'glaciershp': f'{ROOT}/Glacier/World/RGIV6/RGIV6_Merge.gpkg',
             'gla_id_relation_with_rgi_file': f'{ROOT}/Glacier/World/RGIV6/RGIV6_World_G_Attributes.csv'},
    'rgi7': {'glaciershp': f'{ROOT}/Glacier/World/RGIV7/RGIV7_Merge.gpkg',
             'gla_id_relation_with_rgi_file': f'{ROOT}/Glacier/World/RGIV7/RGIV7_World_G_Attributes.csv'},
}
_THICKNESS_PATHS = {
    ('farinotti', 'rgi6'): f'{ROOT}/Glacier/World/Depth/Farinotti_et_al/world_glacier_depth100m.tif',
    ('farinotti', 'rgi7'): f'{ROOT}/Glacier/World/Depth/Farinotti_et_al/world_glacier_depth100m.tif',
    ('iceboost', 'rgi6'): f'{ROOT}/Glacier/World/Depth/IceBoost_v2/iceboost_v2_rgi62_TP_100m.tif',
    ('iceboost', 'rgi7'): f'{ROOT}/Glacier/World/Depth/IceBoost_v2/iceboost_v2_rgi70G_TP_100m.tif',
}
DBCOVER_PATH = f'{ROOT}/Glacier/World/DB_COVER/RGIV6/dbcover.gpkg'  # Scherler et al. (2018), both outlines
RGI7_RGI6_LINKS_PATH = f'{ROOT}/Glacier/World/RGIV7/rgi7_rgi6_links_TP.csv'  # Barandun with RGI 7.0 outlines


def _choice(value, allowed, default, name):
    text = str(value if value is not None else '').strip().lower() or default
    if text not in allowed:
        raise ValueError(f"{name} = {value!r} is not one of {', '.join(allowed)}.")
    return text


def check_outlines(value) -> str:
    return _choice(value, OUTLINES, DEFAULT_OUTLINES, 'GLACIER_OUTLINES')


def check_thickness(value) -> str:
    return _choice(value, THICKNESS, DEFAULT_THICKNESS, 'ICE_THICKNESS')


# Ice thickness that matches the outlines: Farinotti et al. (2019) and uploads are not tied to RGI 7.0.
MATCHING_THICKNESS = {'rgi6': ('farinotti', 'iceboost', UPLOAD_THICKNESS), 'rgi7': ('iceboost',)}


def check_combination(outlines, thickness) -> None:
    """Raise ValueError when the ice thickness (catalog key or 'upload') does not match the outlines."""
    outlines = check_outlines(outlines)
    key = str(thickness or DEFAULT_THICKNESS).strip().lower()
    if key not in MATCHING_THICKNESS[outlines]:
        label = THICKNESS_LABELS.get(key, 'An uploaded ice thickness' if key == UPLOAD_THICKNESS else key)
        raise ValueError(f"{label} does not match {OUTLINE_LABELS[outlines]} outlines: with RGI 7.0 outlines use "
                         "IceBoost v2.0 (its RGI 7.0 version), ICE_THICKNESS = \"iceboost\".")


def catalog_thickness(value) -> str:
    """The catalog choice of a website job: an upload replaces the catalog path through the job's own cfg override."""
    return DEFAULT_THICKNESS if str(value or '').strip().lower() == UPLOAD_THICKNESS else check_thickness(value)


def database_paths(outlines, thickness, root: str | None = None) -> dict[str, str]:
    """All four [Database] glacier paths of a choice (``${DATABASE_ROOT}`` replaced when ``root`` is given)."""
    outlines, thickness = check_outlines(outlines), check_thickness(thickness)
    paths = dict(_OUTLINE_PATHS[outlines])
    paths['ice_depth_file'] = _THICKNESS_PATHS[(thickness, outlines)]
    paths['dbcovershp'] = DBCOVER_PATH
    if root is not None:
        paths = {key: value.replace(ROOT, str(root).rstrip('/')) for key, value in paths.items()}
    return paths


def cfg_updates(outlines, thickness) -> dict[str, str]:
    """[Database] paths of a non-default choice that differ from the template; {} for the defaults."""
    outlines, thickness = check_outlines(outlines), check_thickness(thickness)
    if (outlines, thickness) == (DEFAULT_OUTLINES, DEFAULT_THICKNESS):
        return {}
    default = database_paths(DEFAULT_OUTLINES, DEFAULT_THICKNESS)
    return {key: value for key, value in database_paths(outlines, thickness).items() if value != default[key]}


def missing_files(outlines, thickness, root: str) -> list[str]:
    """Database files a non-default choice reads that are not under ``root`` ([] for the defaults)."""
    import os
    outlines, thickness = check_outlines(outlines), check_thickness(thickness)
    needed = list(cfg_updates(outlines, thickness).values())
    if outlines == 'rgi7':
        needed.append(RGI7_RGI6_LINKS_PATH)
    paths = [path.replace(ROOT, str(root).rstrip('/')) for path in needed]
    return [path for path in paths if not os.path.isfile(path)]


def ice_thickness_product(outlines, thickness) -> str:
    """Label of the ice thickness product, as the GDAL metadata ICE_THICKNESS_PRODUCT of the prepared files."""
    outlines, thickness = check_outlines(outlines), check_thickness(thickness)
    if thickness == 'farinotti':
        return THICKNESS_LABELS['farinotti']
    return f"{THICKNESS_LABELS['iceboost']} ({OUTLINE_LABELS[outlines]})"
