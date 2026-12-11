# Hydro2Go Quick Guide

## Background

Hydro2Go builds a ready-to-run hydrological model for a basin in High Mountain Asia, mainly Central Asia. The server delineates the basin, clips and resamples the terrain, soil, land-cover, glacier and climate data, configures the model and packages it with a launcher that installs the Python runtime on first start. The package runs on Windows, macOS and Linux and can calibrate the model on your computer.

### Hydrological model

> The model is **Spatial Processes in HYdrology (SPHY)**, a spatially distributed model widely used for cryosphere hydrology in High Mountain Asia.
>
> **Reference:** Terink, W., Lutz, A. F., Simons, G. W. H., Immerzeel, W. W., & Droogers, P. (2015). SPHY v2.0: Spatial Processes in HYdrology. Geoscientific Model Development, 8(7), 2009-2034. https://doi.org/10.5194/gmd-8-2009-2015

### Overview of the workflow

1. Choose the outlet on the map, the model resolution and the model years.
2. Check the delineated basin boundary and confirm it.
3. Download the model package; run the model or its calibration on your computer.
4. Or request calibration on the Hydro2Go cluster (needs administrator approval) and download the calibrated model.

![Hydro2Go workflow](guide_assets/hydro2go_workflow.jpg)

## How to use

### 1. Job settings

- `Job Name`: a letter, then letters, digits or underscores, at most 16 characters.
- Outlet: click the river on the map, or type longitude and latitude. Place it on the river channel: the outlet decides the basin.
- `Model Resolution`: grid size of the model. A finer grid gives more detail and a longer run. A basin may have at most 1000 model cells.
- `Model Start Year`, `Model End Year` and `Spin-up Years`: the model runs from the start year; outputs begin after the spin-up years (at least 2; 4 by default). Fewer than 10 model years gets a warning.
- `Default Data Sources`: the datasets of the model (precipitation, temperature, elevation, soil, land cover, glacier outlines, ice thickness, debris cover). The defaults suit most basins.
  - `MODIS Terra LST` is land surface temperature from clear-sky views. In cloudy mountain basins whole weeks can be missing, and the build then stops with a message about the gaps. Choose ERA5-Land, GLDAS 2.1 or CFSv2 there.
  - In high mountains `CHIRTS-daily` is much too warm, and `GPM IMERG V07` and `GSMaP V8` miss much of the snowfall. For high, snow-covered basins use ERA5-Land, GLDAS or CFSv2 for temperature and ERA5-Land, CHELSA or GLDAS for precipitation.
  - RGI 7.0 outlines go only with IceBoost v2 ice thickness. IceBoost has no training data in RGI regions 14 and 15 and little in 13.
- `Upload my own data`: precipitation and temperature (daily NetCDF on a longitude/latitude grid, 2° or finer), elevation (GeoTIFF), debris cover (`.zip` with one shapefile, or `.gpkg`) and ice thickness (single-band GeoTIFF in metres). The accepted variable names and units are shown next to the choice. Upload the files in the boundary review; each file is checked against the basin and the model years. Files of up to 2 GB (debris and thickness: 200 MB) are accepted; the review shows the window a file must cover and commands to cut a larger file. Add the orography of the forcing as `orog` (m) or `z` (m2 s-2) so that the elevation correction starts from the right height. Uploaded files are deleted when the job has completed, or after 3 days without activity.

![Create a job](guide_assets/website1.png)

### 2. Automatic calibration

- `Enable Automatic Calibration`, then choose where it runs: `My local computer` (the package includes the calibration; no approval needed) or `Hydro2Go HPC` (the calibration runs on the cluster after administrator approval).
- `Runoff Observation CSV`: discharge in m³/s, with the columns `year, month, day, value` (daily) or `year, month, value` (monthly), or only `date, value` with dates `YYYY-MM-DD` or `YYYY-MM`. Commas or semicolons separate the columns; use a decimal point; leave missing values blank (no -999); give each date once. The values of a calibrated group must vary within its years.
- Observation groups: total runoff (TR), winter runoff (WR), snow cover and glacier mass balance (GMB). Switch each one on or off with `Use`.
- Calibration periods must lie in the output years (after the spin-up) and end by the model end year. A period that reaches outside them moves the model years, and the page says what changed. Runoff and snow periods include both years; snow cover covers 2001-2025. A GMB period runs from 1 January of the first year to 1 January of the end year (`2000-2020` is 2000-2019) and may end one year after the model end year; shorter than 10 years gets a warning.
- `Winter months (WR)`: a list such as `11,12,1,2` (default) or a range across the new year such as `10-3`.
- `GMB observation`: Hugonnet et al. (2021), geodetic, all glaciers, 2000-2020 (default); Barandun et al. (2021), annual, Tien Shan and Pamir, 2000-2019, ± 0.37 m w.e. per year (the map shows the covered glaciers; a basin with little coverage uses Hugonnet); or your own table with one row per glacier (RGI id) and one column per period in m w.e. per year, with optional `_err` columns. A simulated GMB within the uncertainty of the observation counts as a perfect fit.

### 3. Advanced options

- `Model parameters`: initial values and the `Calibrate` switch of each parameter. The bounds are fixed. Values are in PEST units, PG in % per 100 m, TLAPSE in °C per 100 m.
- `Forcing interpolation`: precipitation nearest neighbour (default) or bilinear; temperature bilinear (default) or nearest neighbour; the temperature lapse rate in °C per 100 m (blank = 0.65, from 0.3 to 0.9).
- `Glacier`: the annual glacier area change (Δh curves of Huss et al. 2010 by default, or volume-area scaling), a year until which the glacier geometry stays fixed, and the smallest clear-sky share of a month used for the snow-cover calibration (default 0.4).
- `Basin delineation`: small glacier basins (MERIT flow directions by default, local DEM, or off) and the boundary method (outlet, local DEM with upstream points, or MERIT with a target glacier). A boundary traced on the local DEM is built at 90 m and may have up to 10000 cells (about 81 km²). `Point snapping radius` (blank = 500 m) moves each upstream point to the main channel nearby.
- `Restore defaults of this tab` resets only the open tab.

### 4. Check the boundary

- `Confirm` delineates the basin. You can leave the page; the job appears under `My Jobs`.
- When the job shows `Boundary ready`, open it, check the outlet and the outline, and click `Boundary is correct, submit job`. Otherwise go back, move the outlet and submit again.
- `Edit on map`: drag, add or delete vertices, then `Save and regenerate`. The outline must be a closed polygon that does not cross itself; at most 300 vertices can be dragged at a time, so zoom in for small corrections. The outlet moves to the nearest cell of the edited boundary.
- `Download SHP` and `Upload my boundary` (a `.zip` with `.shp`, `.shx`, `.dbf` and `.prj`, or GeoJSON, at most 10 MB) let you edit the boundary in a GIS. An uploaded boundary is used as drawn.

### 5. Follow the job

- `Boundary queued` or `Generating boundary`: the basin is being delineated.
- `Boundary ready`: review and confirm the boundary.
- `Waiting for Admin Approval`: an HPC calibration waits for the administrator.
- `Running`: the model is being built or calibrated.
- `Completed`: download the package. Packages are kept for 3 days.
- `Rejected` or a failure label: the card gives the reason, e.g. a basin above the cell limit or missing data.

With e-mail enabled on the site, you get an e-mail when the boundary is ready and when the job ends.

### 6. The model package

Unzip the whole package (Windows: right-click > `Extract All`; never start anything inside the zip) into a short folder that no cloud service syncs, one folder per package, e.g. `C:\Hydro2Go\<package>` on Windows or `~/Hydro2Go/<package>` on macOS and Linux. OneDrive, iCloud or Dropbox folders clash with the many files the model writes, and Windows limits the length of file paths. The zip can be deleted afterwards. The top folder holds the launchers, `model_settings.cfg`, `results`, the course notebooks (`notebooks`) and `README.txt`; everything else is in `model`.

![The package](guide_assets/guide-step-3-download-package.png)

#### Run the model

Start the launcher and type `1`:

- Windows: double-click `Run-Windows.bat`
- macOS: double-click `Run-macOS.command`
- Linux: run `./run-linux.sh` in a terminal

The first start prepares the Python runtime once (Windows and Apple Silicon: a download of about 185-230 MB; Linux and Intel Macs: installed from `model/environment.yml`). It needs no administrator rights and is shared by all Hydro2Go packages.

If macOS blocks `Run-macOS.command`, open it once, then click `Open Anyway` in `System Settings` > `Privacy & Security` and confirm `Open`. If the file is not executable, run `chmod +x Run-macOS.command` in the package folder.

To change the model, edit `model_settings.cfg` and run it again.

![Run the model](guide_assets/guide-step-5-run-model.png)

#### Calibrate on your computer

Type `2`. Choose how many model runs start at a time (one CPU core each; Enter takes the number of calibrated parameters + 1, at most the CPU cores - 1). In a terminal, `./run-linux.sh calibrate 8` or `Run-Windows.bat calibrate 8` does the same. A calibration can take hours.

Type `4` to copy the calibrated parameters into `model_settings.cfg` and run the model with them. The package of an HPC calibration already holds the selected parameters.

The website does not validate the model. Run the calibrated model over other years (`startyear` and `endyear` in `[TIMING]` of `model_settings.cfg`, within the forcing years of the package) and compare it with your own observations.

![Calibrate on your computer](guide_assets/guide-step-6-local-calibration.png)

#### Open the course notebooks

Every package holds the notebooks of the Hydro2Go course (`notebooks/Day1_first_run.ipynb` to `Day5_group_project.ipynb`). Type `3`: Jupyter starts with the runtime of the package and opens the notebooks in the web browser (otherwise open the address `http://127.0.0.1:8888/tree` shown in the window). Each notebook works on the package it is in. Keep the launcher window open while you work; Ctrl+C in that window (twice on macOS and Linux) stops Jupyter.

#### Results and settings

- Model output: `results/model_output`, with `run_summary.json` and the spin-up checks `groundwater_spinup_check.csv` and `snow_spinup_check.csv`.
- Calibration summary: `results/calibration`; the run report is `model/Runmodel/calibration_run_report.csv`.
- Parameter ranges of the calibration: `model/Runmodel/Run_calibration/parameter.csv`; PEST++ settings: `pest++option.py` in the same folder; calibration settings (Smart Tune rounds, NOPTMAX): `[Calibration]` of `model/Runmodel/Run_calibration/standard_global.tpl`.
- After copying the parameters (`4`), `clean-macos.sh`, `clean-linux.sh` or `clean-windows.cmd` in `Run_calibration` deletes the working copies of the calibration.
