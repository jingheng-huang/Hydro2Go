"""PROJ data folder of the running Python environment, for processes started without an activated environment."""
import os
import sys
from pathlib import Path


def ensure_proj_data():
    """Point PROJ_DATA/PROJ_LIB at <sys.prefix>/share/proj when unset; call before importing GDAL."""
    if os.environ.get('PROJ_DATA') or os.environ.get('PROJ_LIB'):
        return
    for folder in (Path(sys.prefix) / 'share' / 'proj', Path(sys.prefix) / 'Library' / 'share' / 'proj'):
        if (folder / 'proj.db').is_file():
            os.environ['PROJ_DATA'] = os.environ['PROJ_LIB'] = str(folder)
            return
