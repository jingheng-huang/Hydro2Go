# Bundled pyflwdir

`pyflwdir/` holds the unmodified Python source of Deltares pyflwdir 0.5.11 under its MIT license
(`pyflwdir/LICENSE`). `pyflwdir/VENDOR.json` records the provenance and the SHA-256 hash of every file.
All upstream modules are kept: the package `__init__.py` imports each of them.

The preprocessing imports this copy (`from funcs._vendor import pyflwdir`), never an installed
top-level `pyflwdir`, so the routing does not depend on the installed version. The runtime
dependencies affine, numba, numpy and scipy come from `environment.yml`.

Polygon clipping, the projected bridge grid (at most 250 m), connectivity repair, outlet selection,
quality checks and the PCRaster conversion are in `funcs/ihu_routing.py`; the upstream source is not
patched. When the bundled release is replaced, also change the routing algorithm name in `src/main.py`, `funcs/ihu_routing.py`
and `Basin_delineator/delineator/observation_package.py` so that cached model grids are rebuilt.
