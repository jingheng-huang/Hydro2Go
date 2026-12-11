"""Soil products of the eight SPHY soil maps ([Database] soil_source); root zone 0-30 cm, subsoil 30-100 cm.

- hihydrosoil (default): HiHydroSoil v2.0, 250 m (Simons et al. 2020): SoilGrids 2.0 with the pedotransfer
  functions of Toth et al. (2015); the [Database] root_*_file / sub_*_file paths; field capacity at pF 2.
- soilgrids_sr2006: SoilGrids 2.0 (Poggio et al. 2021) from Earth Engine with Saxton and Rawls (2006)
  (hydroforcing/soilgrids.py), made for the model box; field capacity at 33 kPa and, with
  [Database] soil_gravel_correction = yes, water contents scaled by the fine-earth volume and Ksat lowered.

Water contents [m3/m3]; Ksat [mm/day]; root_wilt at pF 3, root_dry at pF 4.2.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

# The eight [Database] keys of the soil maps, in the order of src/main.py get_all_maps.
SOIL_KEYS = ('root_field_file', 'root_sat_file', 'root_wilt_file', 'root_dry_file', 'root_ksat_file',
             'sub_field_file', 'sub_sat_file', 'sub_ksat_file')


@dataclass(frozen=True)
class SoilProduct:
    key: str
    label: str
    backend: str  # "local" (the [Database] paths) or "gee"
    pedotransfer: str
    field_capacity: str
    citation: str


HIHYDROSOIL = SoilProduct(
    'hihydrosoil', 'HiHydroSoil v2.0', 'local',
    'Toth et al. (2015) EU-PTF on SoilGrids 2.0 (HiHydroSoil v2.0)',
    'pF 2 (10 kPa)',
    'Simons, G.W.H., Koster, R., Droogers, P. (2020). HiHydroSoil v2.0 - A high resolution soil map of '
    'global hydraulic properties. FutureWater Report 213.')
SOILGRIDS_SR2006 = SoilProduct(
    'soilgrids_sr2006', 'SoilGrids 2.0 + Saxton & Rawls (2006)', 'gee',
    'Saxton and Rawls (2006), doi:10.2136/sssaj2005.0117, with density (Eq. 6-10) and gravel (Eq. 19-22) effects',
    '33 kPa (pF 2.5)',
    'Poggio, L. et al. (2021). SoilGrids 2.0: producing soil information for the globe with quantified spatial '
    'uncertainty. SOIL 7, 217-240, doi:10.5194/soil-7-217-2021; Saxton, K.E., Rawls, W.J. (2006). Soil water '
    'characteristic estimates by texture and organic matter for hydrologic solutions. SSSAJ 70, 1569-1578.')

PRODUCTS = (HIHYDROSOIL, SOILGRIDS_SR2006)
DEFAULT = HIHYDROSOIL
DEFAULT_KEY = DEFAULT.key


def keys() -> list[str]:
    return [product.key for product in PRODUCTS]


def resolve(key: str | None) -> SoilProduct | None:
    """Product of a key (blank = default, case-insensitive); None for an unknown key."""
    text = str(key or '').strip().lower()
    if not text:
        return DEFAULT
    return next((product for product in PRODUCTS if product.key == text), None)


def model_map_name(key: str) -> str:
    """Model map of a [Database] soil key: root_field_file -> root_field.map."""
    return key[:-len('_file')] + '.map'


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def manifest(product: SoilProduct, files: dict[str, str], gravel_correction: bool | None = None,
             model_input_folder: str | None = None) -> dict:
    """Record of the soil product of a model (input/soil_source.json): source file names, model maps and their sha256."""
    pedotransfer = product.pedotransfer
    if gravel_correction is False:
        pedotransfer = pedotransfer.replace(' and gravel (Eq. 19-22)', '') + '; gravel correction off'
    record = {
        'soil_source': product.key, 'label': product.label, 'pedotransfer': pedotransfer,
        'field_capacity': product.field_capacity, 'citation': product.citation,
        'units': {'water_content': 'm3/m3', 'ksat': 'mm/day'},
        'depths': {'root': '0-30 cm', 'sub': '30-100 cm'},
        'files': {key: {
            'source_file': os.path.basename(str(files.get(key, '') or '')),
            'model_map': 'input/' + model_map_name(key),
            'sha256': _sha256(Path(model_input_folder) / model_map_name(key)) if model_input_folder else None,
        } for key in SOIL_KEYS},
    }
    if gravel_correction is not None:
        record['gravel_correction'] = bool(gravel_correction)
    return record
