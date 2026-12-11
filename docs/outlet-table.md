# Outlet table

[Quick start](../README.md) · [Full reference](reference.md)

One row represents one outlet. Copy the [CSV template](../mother_template/preprocess/outlets_template.csv), or save the same columns in Excel. Headers are case-insensitive; empty rows are ignored.

## 1. Locate the basin

| Field | Example | Required |
| --- | --- | --- |
| `id` | `Gunt` | Unique name; text IDs keep leading zeros |
| `lat` | `37.492` | WGS84 latitude |
| `lng` | `71.557` | WGS84 longitude |
| `prepare_sphy_observations` | `yes` | `yes` builds a model; `no` or blank delineates only |

## 2. Set up the model

Fill these for every row that builds a model.

| Field | Example | Rule |
| --- | --- | --- |
| `model_res` | `1000` | Grid size in metres; a multiple of the glacier resolution |
| `winter_months` | `11,12,1,2` | Months of the winter runoff; keep this cell as text in Excel |
| `runoff_data_path` | `observations/Gunt.csv` | Required when TR or WR is calibrated; discharge in m³/s |
| `group` | `Pamir` | Required for grouped models; otherwise blank |

Relative runoff paths start from the outlet table's folder. A supplied path must exist even when runoff calibration is off. Outlets in one model must agree on resolution, winter months and SCF bands.

## 3. Choose observations

**Blank calibration switches mean yes.** To build without runoff observations, set both `calibrate_tr` and `calibrate_wr` to `no`.

| Observation | Switch | Optional year window |
| --- | --- | --- |
| Total runoff | `calibrate_tr` | `runoff_yrs` |
| Winter runoff | `calibrate_wr` | `wr_yrs` |
| Snow cover | `calibrate_scf` | `scf_yrs` |
| Glacier mass balance | `calibrate_gmb` | `gmb_yrs` |

Leave **all active windows blank** for automatic periods, or fill every active window as `2001-2015`; a partial set is rejected. GMB end years are exclusive: `2000-2015` ends in 2014.

To calibrate with **your own glacier mass balance** instead of Hugonnet et al. (2021), put the path of a table in `use_own_gmb_obs` (see [use_own_gmb_obs](#use_own_gmb_obs)).

## 4. Optional settings

| Field | Blank means | Example |
| --- | --- | --- |
| `ys`, `ye` | Model years from the observations and spin-up | `1995`, `2015` |
| `spinupyears` | 4 years; minimum 2 | `5` |
| `forcing_cut` | Cut the forcing from `ys` to the last whole year of the forcing record | `model`, `1990-2025` |
| `scf_bands` | `GEE_SNOW_ELEV_BANDS` | `1` |
| `runoff_val_yrs`, `wr_val_yrs`, `scf_val_yrs`, `gmb_val_yrs` | No validation window | `2016-2020` |
| `use_own_boundary` | Delineate the basin | `boundaries/Gunt.gpkg` |
| `notes` | No effect on the build | `Khorog gauge` |

## Before running

- Keep `winter_months` as text in Excel and quote comma-separated lists in CSV (`"11,12,1,2"`).
- Model years must cover observations plus spin-up and fit within the forcing record.
- Read the printed **Resolved periods** to check the years actually selected.

[Automatic periods and observation checks](reference.md#automatic-window-mode-and-resolved-periods) · [Model outputs](reference.md#spin-up-and-model-outputs)

<details>
<summary>Detailed field rules</summary>

### id

Unique basin name, used for boundary files, model folders and station numbering. Read as text, so leading zeros are kept. It must be a valid file name (no path separators).

### lat, lng

Outlet coordinates in decimal degrees (WGS84). Place the point on the river.

### prepare_sphy_observations

`yes` builds observations and a SPHY model for this outlet; `no` or blank only delineates the basin. Accepts yes/no, true/false, y/n, 1/0; anything else stops the run.

### runoff_data_path

Path of the runoff observation file, absolute or relative to the folder of the outlet table. Required, and the file must exist, for every outlet with `calibrate_tr` or `calibrate_wr` = `yes` or blank. It may stay blank when both are `no`; a path given anyway must exist. CSV or XLSX with the columns `year, month, day, value`, `year, month, value`, or one date column plus `value`, discharge in m³/s (see [Runoff observation checks](reference.md#runoff-observation-checks)).

### group

Outlets sharing one model (nested stations). Needed when `GENERATE_ISOLATED_HYDROMODEL = "no"`; blank for independent models.

### runoff_yrs, wr_yrs, scf_yrs, gmb_yrs

Calibration windows `xxxx-xxxx` for total runoff, winter runoff, snow cover and glacier mass balance. Fill all windows of the calibrated groups, or leave them all blank for the automatic window ([reference](reference.md#automatic-window-mode-and-resolved-periods)); a partial fill is rejected. Groups switched off with `calibrate_* = no` may stay blank.

`gmb_yrs` is one GMB period from 1 January of the first year to 1 January of the second (`2000-2010` = the calendar years 2000–2009), any years inside 2000–2020. A period shorter than 10 years gets a warning, kept in the GMB sheet and in `Runmodel/input/gmb_deadband.csv`: the mean depends strongly on single years, and Hugonnet et al. (2021) publish rates of 5-year and longer periods only. Blank `gmb_yrs` (automatic mode) = `GMB_START_YEAR`–`GMB_END_YEAR`.

### runoff_val_yrs, wr_val_yrs, scf_val_yrs, gmb_val_yrs

Optional validation windows in the same format; they need the explicit calibration windows and must not overlap the calibration window of the same group. The model years are extended to cover them, and every calibration run reports the same metrics for these years as `val_<metric>` columns (`val_TR1_NSE`, `val_WR1_Bias`, `val_scf1_raw_mae`, `val_gmb_mean_adjusted_mae`, ...). Validation columns never enter the calibration: no PEST weight, not in the objective, ignored by the rank screening.

A model whose Barandun et al. (2021) glaciers hold at least 10 % of its glacier area also reports `val_barandun_gmb_r`, `val_barandun_gmb_sd_ratio` and `val_barandun_gmb_mean_diff`: the simulated annual basin GMB against the Barandun annual values (`Runmodel/input/gmb_annual_barandun.csv`). With the GMB source Hugonnet these are all Barandun years (2000–2018); with `GMB_SOURCE = "barandun"` only the years outside `gmb_yrs`, so validation never uses calibration data. Only years inside the model output years are compared; years outside them are listed in a warning (raise `ye` to include them).

`VALIDATION = True` in `hydromodel_config.py` (default) switches all of this on. With `VALIDATION = False` a filled `*_val_yrs` column is an error and no Barandun validation is written.

After each setup the build writes `calibration_windows.html` (hover shows the years) and `calibration_windows.jpg` into the HydroModel root (with `CALIBRATION_WINDOWS_PER_MODEL = True` into each model folder): one timeline per model with the calibration and validation windows of every group, the groups switched off (dashed), the Barandun validation years and the end of the model run. Redraw them with `python src/funcs/calibration_windows_figure.py <HydroModel root>`.

### ys, ye

Force the model start and end year. Blank: `ys` = first observation year − `spinupyears`, `ye` = last observation year (a GMB period `2015-2020` ends on 31 December 2019). A forced `ys` or `ye` is never moved: if the outputs (`ys + spinupyears`) would start after the first observation year, or `ye` lies before the last observation year, the build stops. Both must lie within the forcing record.

### spinupyears

Spin-up years before outputs start (blank = 4, minimum 2; the snow store often needs 3–5); see [Spin-up and model outputs](reference.md#spin-up-and-model-outputs).

### forcing_cut

Years of the forcing cut into the model input. Blank: from `ys` to the last whole year of the forcing record, so a later, longer run (a larger `ye`) reuses the cut forcing. `model`: only `ys`–`ye` (smallest files). `xxxx-xxxx`: that range; it must contain the model years and lie within the forcing record. The model itself always runs `ys`–`ye`. Outlets sharing one model must agree.

### model_res

Grid size in metres, for example 1000, 2000, 5000 or 10000: a whole multiple of `[Glacier] glacier_resolution` of the preprocess cfg (default 100 m). For 250 m set `PREPROCESS_CFG_OVERRIDES = {"Glacier": {"glacier_resolution": "50"}}` (the website does this automatically). Outlets sharing one model must agree. Boundary cells are weighted by their in-basin fraction (see [Basin-fraction weighting](reference.md#basin-fraction-weighting-of-boundary-cells)).

### winter_months

Months of the winter-runoff (WR) observation: a list such as `11,12,1,2` (recommended), or a range across the new year of at most 6 months, such as `10-3` or `11-2`. Any other set of months must be written as a list (`3,4,5`). Excel turns `10-3` into a date; format the cell as text or use the list form (the build names the cell when this happens). Outlets sharing one model must agree.

### scf_bands

Number of SCF elevation bands of this model (blank = `GEE_SNOW_ELEV_BANDS`), written as `[Statistic] statistic_bands_number`. Outlets sharing one model must agree. Useful when one table holds models at several resolutions.

### calibrate_tr, calibrate_wr, calibrate_scf, calibrate_gmb

`yes` or blank includes the observation group in the calibration; `no` excludes it (see [Choose calibration observations](reference.md#choose-calibration-observations)).

### use_own_gmb_obs

Path of a glacier mass balance table (CSV or `.xlsx`; relative paths start from the outlet table's folder). Blank = the basin mean `gmb_mean` of `GMB_SOURCE`. Used only with `calibrate_gmb` = yes; outlets sharing one model must give the same file. One row per glacier, one column per period:

```
RGIId,2010,2010_err,2011,2000-2005,2000-2005_err
RGI60-13.10707,-0.52,0.2,-0.61,,
RGI60-13.14830,,,,-0.35,0.15
```

- First column: the glacier id in the model's outlines, each glacier once: RGI 6.0 (`RGI60-13.10707`) or RGI 7.0 (`RGI2000-v7.0-G-13-10707`, with `GLACIER_OUTLINES = "rgi7"`). The glacier must be inside the model; otherwise the build stops and names it.
- `YYYY` is one calendar year (1 January–31 December, the model's glacier year); `Y0-Y1` is the mean annual balance of the years Y0..Y1−1. Values in m w.e. per year; blank = no observation.
- `<period>_err`: optional uncertainty (m w.e. per year), used as the calibration deadband ± err; blank = 0, no deadband. Columns `name` and `notes` are ignored.
- A glacier can have only one period per start year.

Each glacier becomes its own observation group `gmb1`, `gmb2`, … (table order), compared with its simulated balance (`output/simu_GMB_glaciers_period.csv`). `gmb_yrs` (or the automatic window) keeps the periods inside the window; a glacier without such a period is left out with a note. The PEST weight of each group is divided by √(number of glaciers), so all glaciers together count as one GMB observation, and the Smart Tune `gmb_mean` target applies to every glacier (`gmb1_adjusted_mae <= 0.2`, …).

### use_own_boundary

Path of your own basin boundary (Shapefile `.shp` or ZIP, GeoPackage or GeoJSON; any coordinate system; relative paths start from the outlet table's folder). The polygon replaces the delineation of this outlet and is used as supplied (only invalid geometry is repaired). All water inside it leaves through the boundary cell nearest the row's `lat`/`lng`; detached parts reach that outlet through the fewest "bridge" cells. The build writes the routing network on the `model_res` grid, and the SPHY preprocessing uses it, as for a boundary uploaded on the website. Such an outlet must be an independent model (no `group`, `GENERATE_ISOLATED_HYDROMODEL = "yes"`) and cannot be combined with a local DEM delineation mode.

### Local DEM delineation

Optional columns that delineate a row with an explicit rule instead of the MERIT-Basins catchments (they need `HIGH_RES = True`; ordinary rows leave them blank). Coordinates and radii are JSON arrays inside quoted CSV cells. The result and its diagnostics are written to `<OUTPUT_DIR>/<id>.delineation.json`.

- `delineation_mode = glacier_target`: the input point is a search anchor. The outlet is the nearest ice-free cell within `outlet_search_radius_m` whose catchment drains at least `target_min_fraction` (0–1] of the glacier `target_glacier_id` (an RGI 6.0 or RGI 7.0 id). It uses the native MERIT flow directions (`SMALL_GLACIER_BOUNDARY_SOURCE = "merit"`) or the local DEM (`"dem"`).
- `delineation_mode = upstream_points`: the outlet is the nearest cell within `outlet_search_radius_m` downstream of every point of `required_upstream_points` and of none of `excluded_upstream_points` (`[[lon, lat], ...]`), each point snapped within `upstream_point_snap_radius_m`. It uses the local DEM (`LOCAL_DELINEATION_DEM`, else `[Database] dem`).
- On the local DEM, `delineation_resolution_m` (default 90 m) is the grid size and `delineation_window_radii_m` (increasing radii in metres) replaces the default search windows. A catchment is accepted only when it has the same cells in two successive windows and touches neither a window edge nor missing data.

```csv
id,lat,lng,delineation_mode,target_glacier_id,target_min_fraction,outlet_search_radius_m
example,41.74875,78.2479166667,glacier_target,RGI60-13.07076,0.95,1000
```

### notes

Free text for your own records; not read by the workflow.

</details>
