"""Cut daily precipitation NetCDF to the model years and window and resample it to the model grid.

Arguments: raw_nc base_map outpath outname ys ye xmin xmax ymin ymax program_path
"""

import os
import random
import string
import sys
from pathlib import Path

import numpy as np

import convert_nc

raw_nc, base_map, outpath, outname, ys, ye, xmin, xmax, ymin, ymax, program_path = sys.argv[1:12]
source_srs = 'EPSG:4326'


def _append_template_utilities(path):
    base = Path(str(path).strip()).expanduser().resolve()
    for candidate in (base / "mother_template" / "sphymodel" / "utilities",
                      base.parent / "mother_template" / "sphymodel" / "utilities"):
        if candidate.is_dir():
            sys.path.append(str(candidate))
            return
    raise FileNotFoundError("mother_template/sphymodel utilities folder was not found from program_path: {}".format(path))


_append_template_utilities(program_path)
import geo_process  # noqa: E402

base_tif = geo_process.translate_to_tif(base_map)

user_choose_nc = os.path.join(outpath, str(np.random.random_sample()) + 'user_choose_junk.nc')
cut_cache = os.environ.get('SPHY_FORCING_CUT_CACHE', '').strip() or os.path.join(program_path, 'cachefolder', 'forcing_cuts')
convert_nc.cut_nc_nco(ys, ye, xmin, xmax, ymin, ymax, raw_nc, user_choose_nc, cache_dir=cut_cache)
print('cut done, please wait..')

# Nearest by default keeps the cell totals of the source; main.py passes [Forcing] prcp_resample_meth.
suffix = ''.join(random.choice(string.ascii_letters) for x in range(5))
prcp_resampling = os.environ.get('SPHY_PRCP_RESAMPLING', 'nearest').strip() or 'nearest'
convert_nc.reproject_nc(user_choose_nc, source_srs, base_tif, outpath, suffix + 'junk.nc', resampling_method=prcp_resampling,
                        valid_mask=os.environ.get('SPHY_PRCP_VALID_MASK') or None, precipitation=True)
os.rename(os.path.join(outpath, suffix + 'junk.nc'), os.path.join(outpath, outname))
os.remove(user_choose_nc)

# Exit at once: some macOS NetCDF/GDAL builds abort during interpreter shutdown.
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
