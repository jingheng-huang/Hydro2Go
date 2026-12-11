"""SPHY model utilities.

Import order matters in the conda environment used for the model: importing
GDAL/xarray (osgeo) before PCRaster makes the interpreter abort at exit
(signal 134). Every entry point imports pcraster first; this package does the
same so that ``import utilities.post_processing`` (or any other submodule)
is safe on its own.
"""
import pcraster  # noqa: F401  (must come before osgeo / xarray)
