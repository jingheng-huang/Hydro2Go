"""Lightweight discovery for the single-file CHELSA database (no GIS imports)."""
from pathlib import Path
import json

KEY = 'chelsa_prec_v21'
MERGED_NAME = '1941-2024_CHELSA_prec_Daily_Prcp.nc'


def merged_record(folder):
    path = Path(folder) / MERGED_NAME
    manifest = path.with_suffix('.json')
    if not path.exists() or not manifest.exists():
        return None
    record = json.loads(manifest.read_text())
    if (record.get('product') != KEY or record.get('bytes') != path.stat().st_size
            or record.get('status') != 'verified' or not record.get('years')):
        raise ValueError(f'CHELSA merged database is not verified: {path}')
    return path, record
