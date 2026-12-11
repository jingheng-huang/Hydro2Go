# Hydro2Go course

A five-day course on glacio-hydrological modelling with [Hydro2Go](https://hydro2go.org).
Each day has a Jupyter notebook that works on a Hydro2Go model package: learning
objectives, hands-on model runs, evaluation against discharge, MODIS snow cover
fraction and glacier mass balance, and take-home points.

| Day | Notebook | Content |
|---|---|---|
| 1 | `Day1_first_run.ipynb` | model package and configuration file, meteorological forcing, observations, default simulation |
| 2 | `Day2_sensitivity.ipynb` | one-at-a-time parameter sensitivity, manual calibration, start of the automatic calibration |
| 3 | `Day3_validation_and_results.ipynb` | calibrated model, calibration and validation periods, runoff components, water balance, what-if scenario |
| 4 | `Day4_uncertainty.ipynb` | behavioural parameter sets, parameter and structural uncertainty |
| 5 | `Day5_group_project.ipynb` | the complete workflow on the group's own catchment |

The theory (hydrological models, SPHY processes and their equations) is in the
slides in `theory/`.

## Folders

- `notebooks/`: the notebooks and `h2g.py`, the functions they call. Every model
  package the website builds holds a copy of this folder (`notebooks/` of the package).
- `theory/`: lecture slides (PDF).

## What is needed

1. A Hydro2Go model package (from https://hydro2go.org or from the teacher). Unzip
   the whole package (Windows: right-click > Extract All; never start anything inside
   the zip) into a short folder that no cloud service syncs, one folder per package:
   e.g. `C:\Hydro2Go\<package>` on Windows, `~/Hydro2Go/<package>` on macOS and
   Linux. OneDrive, iCloud or Dropbox folders clash with the many files the model
   writes, and Windows limits the length of file paths. The group package of Day 5
   goes next to it.
2. A web browser and, at the first start, internet: the launcher of the package
   downloads the Python runtime of the model (about 185-230 MB), which includes Jupyter
   and matplotlib.

## Start

1. Start the launcher of the package:

   | Computer | Start |
   |---|---|
   | Windows | double-click `Run-Windows.bat` (if SmartScreen warns: "More info", then "Run anyway") |
   | macOS | double-click `Run-macOS.command` (the first time: right-click > Open) |
   | Linux | `./run-linux.sh` in a terminal |

2. Type **3** ("Open the course notebooks") and press Enter. The notebooks of the
   package open in the web browser; otherwise open the address
   `http://127.0.0.1:8888/tree` shown in the window.
3. Open the notebook of the day and run the cells from top to bottom with
   **Shift + Enter**. The first code cell, `h2g.use()`, chooses the package the
   notebook is in.

Keep the launcher window open while you work; Ctrl+C in that window (twice on macOS
and Linux) stops Jupyter. On Day 5, open the notebooks from the launcher of the
group's package.

## Good to know

- Every model run has a name (`default`, `calibrated`, `DDFS=7`, ...); its output is
  kept in `results/course_runs/<name>/` of the package. `h2g.run(rerun=True)` runs
  it again.
- `h2g.copy_settings("my_test")` writes the configuration file `my_test.cfg` into the
  package; `h2g.run_file("my_test")` runs it. `model_settings.cfg` is not changed.
- `h2g.use("../../Other_package")` works on another unzipped package (relative to
  the notebook, or a full path).
- Figures are saved with `save="name.png"` in `results/course_figures/`.
- Observations are black, simulations red; in comparisons the default simulation
  is grey.
- Acceptance criteria of a parameter set: NSE of total runoff ≥ 0.75, NSE of winter
  runoff > 0.5, MAE of the MODIS snow cover fraction < 25 %, and
  |simulated − observed glacier mass balance| ≤ 2.58 σ (σ: uncertainty of the
  geodetic observation; `GMB_SIGMA_FACTOR` in `h2g.py`).

## For teachers

- The notebooks and `h2g.py` read names, periods, calibration windows and
  observations from the package; nothing is tied to one catchment.
- The website copies `Day*.ipynb` and `h2g.py` of `notebooks/` into every package
  (`website/services/package_service.py`); a package with other notebooks is
  rebuilt on its next download.
- For a classroom without internet, start the launcher of a package once on every
  computer beforehand (type `q` at the menu), or put the runtime file next to the
  launcher (see `README.txt` of the package).
