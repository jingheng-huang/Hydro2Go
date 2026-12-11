"""Cut daily temperature NetCDF to the model years and window and resample it to the model grid.

Arguments: raw_nc model_dem outpath outname ys ye xmin xmax ymin ymax program_path
Values are not changed: the lapse-rate correction is applied by the model ([TGRADIENT]).
"""

import os
import sys
from pathlib import Path

import numpy as np

import convert_nc

raw_nc, model_dem_tif, outpath, outname, ys, ye, xmin, xmax, ymin, ymax, program_path = sys.argv[1:12]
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

base_tif = geo_process.translate_to_tif(model_dem_tif)

user_choose_nc = os.path.join(outpath, str(np.random.random_sample()) + 'user_choose_junk.nc')
cut_cache = os.environ.get('SPHY_FORCING_CUT_CACHE', '').strip() or os.path.join(program_path, 'cachefolder', 'forcing_cuts')
convert_nc.cut_nc_nco(ys, ye, xmin, xmax, ymin, ymax, raw_nc, user_choose_nc, cache_dir=cut_cache)
print('Cut done, please wait...')

# Bilinear by default for the smooth temperature field; main.py passes [Forcing] tem_resample_meth.
randomnum = str(np.random.random_sample())
tem_resampling = os.environ.get('SPHY_TEM_RESAMPLING', 'bilinear').strip() or 'bilinear'
convert_nc.reproject_temperature_nc(user_choose_nc, base_tif, outpath, randomnum + 'junk.nc', source_srs=source_srs,
                                    resampling_method=tem_resampling,
                                    valid_mask=os.environ.get('SPHY_TEM_VALID_MASK') or None)
os.rename(os.path.join(outpath, randomnum + 'junk.nc'), os.path.join(outpath, outname))
os.remove(user_choose_nc)

# Exit at once: some macOS NetCDF/GDAL builds abort during interpreter shutdown.
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
