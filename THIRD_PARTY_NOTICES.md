# Third-party notices

Hydro2Go is distributed under the GNU General Public License v3.0 or later (`LICENSE`).
It bundles the following third-party code and programs.

| Component | Location | Source | License |
| --- | --- | --- | --- |
| SPHY (Spatial Processes in HYdrology) model, Copyright (C) 2013-2019 FutureWater | `mother_template/sphymodel/` (files with the FutureWater header) | https://github.com/FutureWater/SPHY | GPL-3.0-or-later (header of each file) |
| pyflwdir 0.5.11, Copyright (c) Deltares | `src/funcs/_vendor/pyflwdir/` | https://github.com/Deltares/pyflwdir | MIT (`src/funcs/_vendor/pyflwdir/LICENSE`) |
| delineator, Copyright (c) Matthew Heberger (adapted) | `Basin_delineator/delineator/` (`basin_delineation.py`, `merit_detailed.py`, `fast_dissolve.py`, `mapper.py`, `raster_plots.py`, `viewer_template.html`) | https://github.com/mheberger/delineator | MIT (`Basin_delineator/LICENSE`) |
| PEST++ GLM (`pestpp-glm_linux`, `pestpp-glm_mac`, `pestpp-glm_windows.exe`) | `mother_template/calibration_template/` | https://github.com/pestpp/pestpp | Public domain in the United States (USGS) and CC0 1.0 Universal elsewhere |
| TSPROC (Time-Series PROCessor), U.S. Geological Survey; original program by John Doherty (Watermark Numerical Computing), rewrite by Stephen Westenbroek (USGS). `tsproc_linux`: TSPROC 1.0.4, commit 73c1b15, with the default PEST control-data lines written to `pest.pst` changed in `src/tsp_output.F90` (RLAMFAC 10, PHIREDLAM 0.01, `lamforgive`, RELPARMAX/FACPARMAX 10, NOPTMAX 50), statically linked (GCC 7.5.0 runtime, GCC Runtime Library Exception). `tsproc_mac`: development source of 2013-03-08, binary literals wrapped in INT() for current gfortran, GCC 15.2.0 runtime linked statically. `tsproc_windows32.exe`, `tsproc_windows64.exe`: unmodified USGS builds of TSPROC 1.0.4. TSPROC contains code by Arjen Markus and Michael Baudin (FLIBS), Brian Cade and John Heasley (compute_hi) and Brainerd, Goldberg and Adams as modified by Alan Miller (quicksort) | `mother_template/calibration_template/` | https://github.com/smwesten-usgs/tsproc | USGS Software User Rights Notice (http://water.usgs.gov/software/help/notice/) |
