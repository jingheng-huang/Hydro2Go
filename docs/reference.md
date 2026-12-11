# Hydro2Go reference

[Quick start](../README.md) · [Outlet table guide](outlet-table.md) · [Model assumptions](model_assumptions.md) · [Smart Tune](smart_tune_adaptive.md)

`build_hydromodel.py` delineates basins from outlet points, prepares the calibration observations and builds SPHY models with their PEST++ calibration folders. The Hydro2Go website runs the same workflow for users who only pick an outlet (`website/README.md`).

1. From the repository root, create the environment once and activate it:

   ```bash
   conda env create -f environment.yml
   conda activate hydro2go
   ```

2. Open `hydromodel_config.py` and set the outlet table (`OUTLETS_CSV`, see [Outlet table](#outlet-table)), the output folder (`OUTPUT_DIR`) and the Earth Engine project (`GEE_PROJECT`, see [Google Earth Engine setup](#google-earth-engine-setup)). Check that the database is in place ([Required data](#required-data-tp_database_hydro2go)).

3. Run from the repository root:

   ```bash
   python build_hydromodel.py
   ```

   Outlets with `prepare_sphy_observations = yes` get observations and a SPHY model; the other rows are only delineated.

Other entry points:

```bash
python build_hydromodel.py my_config.py                 # own config file
python build_hydromodel.py --project my_project.cfg     # project.cfg overlay
python build_hydromodel.py my_config.py --boundary-only # basin boundaries only
python build_hydromodel.py --help                       # all options
```

What to do with a built model is in [After the build](#after-the-build-test-run-calibration-ranking-calibrated-run).

**Platform.** The build runs the SPHY preprocessing through bash, so it needs Linux, macOS or Windows with WSL. On native Windows only the model packages downloaded from the website run (`Run-Windows.bat`).

Contents: [Configuration](#configuration) · [Input data products](#input-data-products) · [Google Earth Engine](#google-earth-engine-setup) · [Required data](#required-data-tp_database_hydro2go) · [Outlet table](#outlet-table) · [Observations](#choose-calibration-observations) · [Model outputs](#spin-up-and-model-outputs) · [Basin-fraction weighting](#basin-fraction-weighting-of-boundary-cells) · [Forcing](#forcing-resampling) · [After the build](#after-the-build-test-run-calibration-ranking-calibrated-run) · [Calibration](#calibration) · [Environment variables](#environment-variables) · [Caches and cleanup](#caches-and-cleanup) · [Versions](#versions-and-reproducibility) · [Update model code](#update-model-code-only)

## Configuration

Settings come from up to three layers; a later layer wins.

1. **`hydromodel_config.py`**, the settings file. It holds only comments and `NAME = value` lines: a plain value (text, number, `True`/`False`/`None`, list, dict) or a text built from settings above it, written `f"{SPHY_GLOBAL_DATABASE_DIR}/..."`. An `import`, an `if` or a function call stops the build with the line number. Blocks: common settings, build method, observations, preprocess overrides, advanced settings.
2. **A custom config file** (`python build_hydromodel.py my_config.py`), optional. It may hold only the settings that differ; every other setting keeps the value of `hydromodel_config.py`. It may contain Python code and may start with `from hydromodel_config import *`. A setting name that `hydromodel_config.py` does not define (for example `OUTLETS_CVS`) stops the build and names the closest setting.
3. **`project.cfg`**, an optional INI overlay for the values that change from project to project. Copy `mother_template/preprocess/project_template.cfg` and pass `--project my_project.cfg` (or set `PROJECT_CFG`; the command line wins). Blank keys keep the config value; an unknown section or key is an error.

   ```ini
   [paths]
   database_root = /data/TP_database_hydro2go
   outlets = outlets_pamir.csv
   output_dir = /data/hydro2go_out/pamir
   cache_dir = /data/hydro2go_cache

   [gee]
   project = my-gee-project

   [snow]
   snow_max_swe = 1500

   [calibration]
   smart_tune = yes
   ```

   Sections: `[paths]`, `[gee]`, `[build]`, `[observations]`, `[forcing]`, `[glacier]`, `[snow]`, `[calibration]`. The keys of `[forcing]`, `[glacier]` and `[snow]` are keys of the preprocess cfg template and are written into every generated preprocess cfg. `[paths] cache_dir` sets the three cache folders (see [Caches and cleanup](#caches-and-cleanup)) unless their environment variables are set.

Relative paths resolve against the folder of the file they are written in (the repository root for `hydromodel_config.py`); `LOCAL_DELINEATION_DEM` is the exception and resolves against the working directory. `MAP_FOLDER` is created next to the config file that is run.

Main settings:

- **Database paths.** `SPHY_GLOBAL_DATABASE_DIR` is the database root; the MERIT, RGI, Hugonnet and Barandun paths of block 5 are built from it (the MERIT paths through `BASIN_DELINEATOR_DATABASE_DIR`). Changing the root in any layer moves all of them; a path set explicitly is kept. The root also replaces `${DATABASE_ROOT}` in the preprocess cfg template. The environment variable `HYDRO2GO_TP_DATABASE_DIR` replaces the default root.
- **`PREPROCESS_CFG_OVERRIDES`** = `{section: {key: value}}` changes user settings of `mother_template/preprocess/SPHY_preprocess_config_template.cfg` in every generated preprocess cfg, for example `{"Glacier": {"glacier_resolution": "50"}}`. Keys generated per model (years, paths, observation windows) cannot be overridden; an unknown section or key is an error.
- **Build method.** The flow network is the MERIT Hydro flow direction upscaled to the model grid with the Iterative Hydrography Upscaling method (IHU; Eilander et al., 2021). `GENERATE_ISOLATED_HYDROMODEL`: `yes` builds one independent model per outlet (`HydroModel_IsolatedBasins`), `no` builds grouped or nested models from the outlet column `group` (`HydroModel`). `BASIN_FRACTION_WEIGHTING` and `CLONE_COVER_POLYGON`: see [Basin-fraction weighting](#basin-fraction-weighting-of-boundary-cells).
- **Small glacier headwaters.** With `SMALL_GLACIER_DEM = True` (default) an outlet whose catchment is smaller than `THRESHOLD_MULTIPLE` native MERIT pixels and has glaciers nearby is delineated on the native 3-arcsecond MERIT D8 grid (`SMALL_GLACIER_BOUNDARY_SOURCE = "merit"`, default) or on a local DEM (`"dem"`: `LOCAL_DELINEATION_DEM`, else `[Database] dem`). The decision and its diagnostics are written to `<OUTPUT_DIR>/<id>.delineation.json`. Outlet rows can also request a local delineation explicitly ([outlet-table.md](outlet-table.md#local-dem-delineation)).
- **Output and delineation keys**: `HYDROMODEL_OUTPUT_DIR` (blank = `OUTPUT_DIR/HydroModel_IsolatedBasins` or `OUTPUT_DIR/HydroModel`; `--hydroout` wins), `CALIBRATION_WINDOWS_PER_MODEL`, `PICKLE_DIR`, `OUTPUT_EXT` (`gpkg` default, `shp`, `geojson` or `""`; shapefiles cut attribute names to 10 characters), `OUTPUT_CSV`, `MAKE_MAP`, `MAP_FOLDER`, `MAP_RIVERS`, `NUM_STREAM_ORDERS`, the DEM statistics of `OUTPUT.csv` (`CALC_GEE_STATS`, `GEE_DEM_IMAGE`, `GEE_DEM_BAND`, `GEE_SCALE`, `GEE_MAX_PIXELS`) and the MERIT delineation controls (`HIGH_RES`, `LOW_RES_THRESHOLD`, `SEARCH_DIST`, `FILL`, `FILL_THRESHOLD`, `SIMPLIFY`, `SIMPLIFY_TOLERANCE`, `THRESHOLD_SINGLE`, `THRESHOLD_MULTIPLE`, `VERBOSE`, `PLOTS`). Each has a one-line comment in the file.
- **Glacier settings.** `GLACIER_OUTLINES` (`rgi6` or `rgi7`), `ICE_THICKNESS` (`farinotti` or `iceboost`; RGI 7.0 needs `iceboost`), `GLACIER_AREA_METHOD` (`delta_h`, `va_glacier` or `row`, see [model assumptions §1.4](model_assumptions.md#14-glacier-geometry-is-updated-once-a-year)) and `GLACIER_FREEZE_UNTIL_YEAR` (0 = off). `[Glacier] glacier_tem_lapse` takes exactly 12 monthly lapse rates in °C per metre, each between −0.012 and 0; every preprocess run writes them to `Runmodel/input/glacier_tlapse.csv`. `[Glacier] glacier_resolution` (default 100 m) is the pixel size of the glacier statistics; `model_res` must be a whole multiple of it.
- **Snow settings** (`[Snow]` of the preprocess cfg, `project.cfg [snow]`): `snow_max_swe` (default 1500 mm w.e., the largest local SWE of the non-glacier snowpack before snow is redistributed), `snow_redistribution` (`yes`/`no`), `snow_melt_temperature` (`diurnal`, default, or `mean`; [§1.6](model_assumptions.md#16-melt-temperature-of-snow-and-glacier-snow-melttemperature)) and `snow_refreeze` (`continuous`, default, or `sphy`; [§1.8](model_assumptions.md#18-continuous-refreezing-of-the-snowpack-liquid-water-snow-refreeze-cfr)). They become `[SNOW] SnowMaxSWE`, `SnowRedistFLAG`, `MeltTemperature` and `Refreeze` of the model cfg.
- **Observation settings** (block 3): the MODIS snow product and years (`GEE_SNOW_*`, `SCF_MIN_VALID_FRACTION`, `SCF_EXCLUDE_GLACIER`, see [SCF](#snow-cover-fraction-scf-observations)) and the glacier mass balance (`CALC_LOCAL_GMB`, `GMB_START_YEAR`, `GMB_END_YEAR`, `GMB_SOURCE`, `GMB_ERROR_AGGREGATION`, `GMB_MAX_DROPPED_AREA_FRACTION`, see [GMB](#glacier-mass-balance-gmb-observations)); in block 5, `GMB_INVENTORY_AREA_WARNING_FRACTION` (RGI 7.0 models: warn when the model glacier area differs from the RGI 6.0 area of the observation by more). `VALIDATION = True` reports the validation windows of the outlet table ([outlet-table.md](outlet-table.md#runoff_val_yrs-wr_val_yrs-scf_val_yrs-gmb_val_yrs)).
- **Calibration settings.** `SPHY_SMART_TUNE_ENABLED` (`True`/`False` writes `smart-tune-weight` into every preprocess cfg; `None` keeps the template value `yes`), `CALIBRATION_SAVE_SIMU` (see [PEST runs](#pest-runs)).
- **Yes/no values** (outlet columns `prepare_sphy_observations` and `calibrate_*`, yes/no keys of the preprocess cfg and `project.cfg`) accept yes/no, true/false, y/n or 1/0 in any case; anything else stops the run. The preprocess cfg allows inline comments (`key = value  # note`), so folder and file names must not contain ` #` or ` ;`.
- **Skipping stages.** `--skip-sphy-glacier`, `--skip-sphy-forcing` and `--skip-sphy-calibration-files` write `prepare_glacier`, `prepare_forcing` and `prepare_calibration_files = no` into the generated preprocess cfg. A skipped glacier or forcing stage reuses the existing products only when they exist together with their manifests and the manifests match the cfg; otherwise the run stops and asks for `yes`. `--skip-scf` and `--skip-gmb` reuse an observation workbook only when its manifest still matches.
- **Strict preprocess cfg.** Every generated or hand-written preprocess cfg is checked against the template: an unknown section or key is an error (with the closest known name), and `out_folder`, `model_res`, `ys`, `ye`, `spinupyears` (a whole number of at least 2) and `forcing_cut` are required. `python src/funcs/preflight_checks.py <cfg>` runs the check alone.
- **Static-map resampling.** `[Database] dem_resample_meth` and `soil_resample_meth` default to `average` (a model cell holds the mean of the source pixels inside it), `landuse_resample_meth` to `mode` (the area-dominant class). Resampling methods accept `near` and `nearest`.
- **Preprocessing one model again.** `bash run_preprocess.sh <preprocess cfg>` runs the SPHY preprocessing (`src/main.py`) of one generated preprocess cfg; `PYTHON` selects the interpreter.

Before any delineation or Earth Engine request the build checks the configured database paths (naming the config key; files of skipped stages excepted), the runoff files of the outlet table, the overrides and, for SPHY models, the forcing record against the model years and the basin extent, the coverage of the glacier DEM and `model_res` against `glacier_resolution`. When Earth Engine is needed it is initialised once at this point, so a wrong `GEE_PROJECT` stops the build before anything is delineated. Outlets that fail to delineate are listed in `FAILED.csv` and stop the build before observations are prepared.

The preprocessing prints one line per stage (`stage forcing: rebuilt (model_dem: dem.tif changed) | 3.1 s`) and ends with a summary and the list of warnings, also written to `Runmodel/input/preprocess_summary.json`. A stage is reused when its inputs are unchanged: files inside the model folder are compared by content (SHA-256), external inputs by name, size and modification time, and boundary files by geometry, so a copied or moved build folder reuses everything. The forcing is written to a temporary folder and replaces `input/forcing` only when every file succeeded, so a failed run leaves the previous model usable.

### Input data products

The datasets the build can use, and where each is chosen. "Database" means a file of [Required data](#required-data-tp_database_hydro2go); "Earth Engine" means it is downloaded for the model box with your `GEE_PROJECT`.

| Input | Products | Setting |
| --- | --- | --- |
| Elevation | SRTM v4.1 (database, default); Copernicus GLO-30, NASADEM, ALOS AW3D30 (Earth Engine); own GeoTIFF | `[Database] dem` and `high_dem`. `python -m hydroforcing.dem --source copernicus30\|nasadem30\|alos30 --boundary <basin.gpkg> --output dem.tif --model-res <m>` writes a 1-arcsecond GeoTIFF for a basin (credentials from `HYDRO2GO_GEE_PROJECT`, `HYDRO2GO_GEE_SERVICE_ACCOUNT`, `HYDRO2GO_GEE_PRIVATE_KEY_FILE`) |
| Flow direction | MERIT Hydro | `MERIT_FDIR_DIR`, `MERIT_ACCUM_DIR` |
| Soil | HiHydroSoil v2.0 (database, default); SoilGrids 2.0 + Saxton and Rawls (2006) (Earth Engine) | `SOIL_SOURCE` = `hihydrosoil` or `soilgrids_sr2006`, `SOIL_GRAVEL_CORRECTION`; `project.cfg [paths] soil`, `soil_gravel_correction` |
| Land cover | GlobCover 2009 (default), ESA CCI LC v2.0.7 (2015), C3S LC v2.1.1 (2022), ESA WorldCover v200 (2021), CGLS-LC100 v3.0.1 (2019) | `project.cfg [paths] land_use` = `globcover2009`, `esacci_lc_2015`, `c3s_lc_2022`, `worldcover_2021`, `cgls_lc100_2019`, or `[Database] landuse_file` |
| Glacier outlines | RGI 6.0 (default), RGI 7.0 | `GLACIER_OUTLINES` |
| Debris cover | Scherler et al. (2018); own polygons | `[Database] dbcovershp` |
| Ice thickness | Farinotti et al. (2019) (default), IceBoost v2.0; own GeoTIFF | `ICE_THICKNESS`, or `[Database] ice_depth_file` |
| Precipitation | ERA5-Land (database, default); CHELSA v2.1 (database, optional file); CHIRPS v3 RNL, CHIRPS v3 SAT, GPM IMERG V07, GSMaP V8, PERSIANN-CDR, GLDAS 2.1, CFSv2 (Earth Engine); own daily NetCDF | `[Database] prcp_file` = a NetCDF path, `chelsa_prec_v21`, or `gee:chirps_v3_rnl`, `gee:chirps_v3_sat`, `gee:imerg_v07`, `gee:gsmap_v8`, `gee:persiann_cdr`, `gee:gldas_21`, `gee:cfsv2` |
| Air temperature | ERA5-Land (database, default); CHIRTS-daily, MODIS Terra LST, GLDAS 2.1, CFSv2 (Earth Engine); own daily NetCDF | `[Database] tem_file` = a NetCDF path (with `tmax_file`, `tmin_file`), or `gee:chirts_daily`, `gee:modis_lst`, `gee:gldas_21`, `gee:cfsv2` (Tmean, Tmin and Tmax together) |

Each land-cover product has its own class → crop-coefficient table in `mother_template/sphymodel/fixed_csv/` (`kc.tbl`, `kc_esacci_lc.tbl`, `kc_worldcover.tbl`, `kc_cgls_lc100.tbl`), copied into the model as `input/kc.tbl`; a class without a value stops the static-map stage. Another land-cover file is read with the GlobCover legend. The Earth Engine forcing products, their gap filling and caches are described in [hydroforcing/README.md](../hydroforcing/README.md). An own ice thickness or debris file is used as supplied (gaps filled like the catalog products, no volume rescaling); IceBoost is rescaled per glacier to the published volumes.

SoilGrids 2.0 (`soilgrids_sr2006`) takes sand, clay, organic carbon, bulk density and coarse fragments (0–100 cm) and applies the Saxton and Rawls (2006) pedotransfer functions with the density (Eq. 6–10) and, with `SOIL_GRAVEL_CORRECTION = True` (default), the gravel (Eq. 19–22) effects. Root zone 0–30 cm and subsoil 30–100 cm as in HiHydroSoil (thickness-weighted water contents, harmonic mean of Ksat). Field capacity is at 33 kPa instead of the 10 kPa of HiHydroSoil, and the gravel correction lowers storage and Ksat in stony soils, so the soil holds less water than with HiHydroSoil. Cells without SoilGrids values (water, rock and ice) take the nearest soil profile; `input/soil_source.json` records the product, the gravel choice, the filled shares and the hash of every soil map.

## Google Earth Engine setup

DEM statistics, snow-cover fraction (SCF) observations and the Earth Engine data products are downloaded from Google Earth Engine, so each user needs their own access. Earth Engine is free for research and non-commercial use.

1. Register at <https://code.earthengine.google.com/register> with a Google account and a Cloud project for non-commercial use. Note the project ID (for example `my-gee-project`).

2. Log in once (with the environment activated):

   ```bash
   earthengine authenticate --auth_mode=localhost
   ```

   This opens a browser and stores the login on your computer; without it the first run opens the login. Keep `--auth_mode=localhost`: with the Google Cloud CLI installed, plain `earthengine authenticate` uses its login, which Google blocks. On a machine without a browser use `--auth_mode=notebook` (or `HYDRO2GO_GEE_AUTH_MODE=notebook`).

3. Put the project in `hydromodel_config.py` and leave the service-account settings blank:

   ```python
   GEE_PROJECT = "my-gee-project"
   GEE_SERVICE_ACCOUNT = ""
   GEE_PRIVATE_KEY_FILE = ""
   ```

A service account (`GEE_SERVICE_ACCOUNT` plus a JSON key in `GEE_PRIVATE_KEY_FILE`) is only needed for unattended runs such as a server; keep the key file outside the repository. If the key file does not exist, the personal login is used. An empty or unregistered `GEE_PROJECT` stops the run with a message pointing here.

`CALC_GEE_STATS = False` skips the DEM statistics and the SCF of delineation-only basins. The SCF of a SPHY model needs Earth Engine only for MODIS years not yet in the pixel cache: Earth Engine returns per-pixel monthly snow and clear-sky counts for a window of the native MODIS grid around the basin (one request per year), and masking and aggregation are done locally. `calibrate_scf = no` skips SCF.

## Required data (TP_database_hydro2go)

The build reads a local database, by default `TP_database_hydro2go/` in the repository root (move it with `HYDRO2GO_TP_DATABASE_DIR` or `SPHY_GLOBAL_DATABASE_DIR`). It covers High Mountain Asia and Central Asia; raster and vector layers are clipped to about 59–109° E, 19–50° N. With the default DEM (SRTM, 65–105° E, 25–50° N) and ERA5-Land forcing (60–108° E, 20–49° N) a basin must lie within 65–105° E, 25–49° N. Download it from [this link](https://www.dropbox.com/scl/fo/elej4bssc53587b10e950/ANNzdga5TtPYjzpJCE1NLqo?rlkey=mjzbz14moyu27swz7rr7ss3gz&dl=0) (about 130 GB); its `README.md` and manifest describe the sources, citations and licences of every file.

| Path (cfg key / config setting) | Content |
| --- | --- |
| `Forcing/ERA5/1951-2025_TP_Daily_Prcp_Fill.nc` (`prcp_file`) | Daily precipitation (mm), ERA5-Land, 0.1°, 1951–2025. Cells without ERA5-Land values are filled by extrapolation. |
| `Forcing/ERA5/1951-2025_TP_Daily_{Tair,Tmax,Tmin}_Fill.nc` (`tem_file`, `tmax_file`, `tmin_file`) | Daily mean, maximum and minimum air temperature (°C), ERA5-Land, 0.1°, 1951–2025. |
| `Forcing/ERA5/era5_elevation.tif` (`tem_product_dem_file`, `prcp_product_dem_file`) | ERA5-Land orography on the forcing grid, the reference elevation of the lapse-rate and precipitation-gradient downscaling. |
| `Forcing/CHELSA_prec/1941-2024_CHELSA_prec_Daily_Prcp.nc` (`prcp_file = chelsa_prec_v21`; optional) | CHELSA v2.1 daily precipitation, 30 arc-seconds, 1941–2024 (`HYDRO2GO_CHELSA_DIR` selects another folder). |
| `Dem/SRTMV4.1_TP_dem90m.tif` (`dem`, `high_dem`) | SRTM v4.1, 3 arc-seconds; model elevations (averaged onto the model grid) and glacier elevations (glacier grid). |
| `Glacier/World/RGIV6/RGIV6_Merge.gpkg`, `RGIV6_World_G_Attributes.csv` (`glaciershp`, `gla_id_relation_with_rgi_file`; `RGI_V6_SHP`, `RGI_V6_ATTRIBUTES_CSV`) | RGI 6.0 outlines and attributes. |
| `Glacier/World/RGIV7/RGIV7_Merge.gpkg`, `RGIV7_World_G_Attributes.csv`, `rgi7_rgi6_links_TP.csv` (`RGI_V7_SHP`, `RGI_V7_ATTRIBUTES_CSV`, `RGI7_RGI6_LINKS_CSV`) | RGI 7.0 outlines, attributes and links to RGI 6.0 (`GLACIER_OUTLINES = "rgi7"`). |
| `Glacier/World/DB_COVER/RGIV6/dbcover.gpkg` (`dbcovershp`) | Debris-cover polygons (Scherler et al. 2018). Glaciers without a polygon are clean ice. |
| `Glacier/World/Depth/Farinotti_et_al/world_glacier_depth100m.tif` (`ice_depth_file`) | Ice thickness (Farinotti et al. 2019), about 100 m. |
| `Glacier/World/Depth/IceBoost_v2/iceboost_v2_rgi62_TP_100m.tif`, `iceboost_v2_rgi70G_TP_100m.tif` (`ice_depth_file`) | IceBoost v2.0 ice thickness for RGI 6.0 and RGI 7.0 outlines (`ICE_THICKNESS = "iceboost"`). |
| `Glacier/Hugonnet_massdata/pergla_cumul_annual.csv` (`HUGONNET_CUMUL_CSV`) | Per-glacier cumulative elevation change of Hugonnet et al. (2021) at the dates nearest 1 January, 2000–2020, with the error terms; source of the default GMB observation. |
| `Glacier/Barandun/Barandun2021_annual_mb.csv` (`BARANDUN_CSV`) | Annual mass balance of 1222 RGI 6.0 glaciers of RGI region 13 (Barandun et al. 2021), hydrological years 1999/00–2017/18; `GMB_SOURCE = "barandun"` and the Barandun validation. |
| `Soil/{WCpF2,WCsat,WCpF3,WCpF4.2,Ksat}_M_250m_TOPSOIL.tif`, `Soil/{WCpF2,WCsat,Ksat}_M_250m_SUBSOIL.tif` (`root_*_file`, `sub_*_file`) | HiHydroSoil v2.0, 250 m: water content at pF 2, saturation, pF 3 and pF 4.2 and saturated conductivity of the root zone; pF 2, saturation and conductivity of the subsoil. |
| `Landuse/GLOBCOVER_L4_200901_200912_V2.3.tif`, `ESACCI-LC-L4-LCCS-Map-300m-P1Y-2015-v2.0.7.tif`, `C3S-LC-L4-LCCS-Map-300m-P1Y-2022-v2.1.1.tif`, `ESA_WorldCover_v200_2021_mode3s.tif`, `CGLS-LC100_v3.0.1_2019_discrete.tif` (`landuse_file`) | The five land-cover products of [Input data products](#input-data-products). |
| `tp_Basin_delineator/MERIT_Flowdir`, `MERIT_Flowacc` (`MERIT_FDIR_DIR`, `MERIT_ACCUM_DIR`) | MERIT Hydro flow direction and accumulation (delineation and IHU routing). |
| `tp_Basin_delineator/MERIT_Basin`, `MERIT_River`, `Simple_Basin`, `MERIT_Level2/merit_hydro_vect_level2.shp` (`HIGHRES_CATCHMENTS_DIR`, `RIVERS_DIR`, `LOWRES_CATCHMENTS_DIR`, `LEVEL2_BASINS_SHP`) | MERIT-Basins unit catchments and rivers of the Pfafstetter level-2 basins 28, 29, 31, 32, 36 and 42–49, simplified catchments, and the level-2 index. |

A model basin must lie inside the forcing grid and its years inside the forcing record. The basin DEM statistics (`CGIAR/SRTM90_V4`) and the daily MODIS snow cover come from Earth Engine and are not stored in the database.

## Outlet table

See the [Outlet table guide](outlet-table.md) for the columns and their rules. Start from the [CSV template](../mother_template/preprocess/outlets_template.csv).

### Automatic window mode and resolved periods

With all window columns blank the build derives one common window per model:

1. For every outlet whose runoff is calibrated, the years from the first to the last year with a valid discharge value. The common runoff window is the overlap of these records, or their union when they do not overlap.
2. Intersected with `GEE_SNOW_START_YEAR`–`GEE_SNOW_END_YEAR` when SCF is calibrated (`GEE_SNOW_END_YEAR = None` = the latest complete MODIS year; a year is complete from 15 January of the next year).
3. Intersected with `GMB_START_YEAR`–`GMB_END_YEAR − 1` when GMB is calibrated.

Total runoff, winter runoff and SCF are calibrated inside this window. GMB uses the period `GMB_START_YEAR`–`GMB_END_YEAR` split into the Hugonnet periods that overlap the window, and the model years are extended to cover them. Groups with `calibrate_* = no` do not restrict the window. The model years follow from the observations: `ys` = first observation year − `spinupyears`, `ye` = last observation year. The forcing is cut from `ys` to the last whole year of the forcing record, so later runs can extend `ye` without a new cut (outlet column `forcing_cut`).

Before writing each preprocess cfg the build prints `Resolved periods for '<model>'`: model years with spin-up and output years, the runoff and winter-runoff windows, the SCF window, the GMB periods as `[start, end)`, and the period of the runoff components (`calculate_components_period`). A group that is switched off is printed as `not calibrated (calibrate_xx=no)`.

### Choose calibration observations

The outlet columns `calibrate_tr`, `calibrate_wr`, `calibrate_scf` and `calibrate_gmb` choose the observation groups: `yes` or blank includes a group, `no` excludes it.

- `calibrate_tr = no` / `calibrate_wr = no` keep the runoff observation with weight zero; it is reported but not calibrated.
- `calibrate_scf = no` / `calibrate_gmb = no` skip the observation entirely (no Earth Engine SCF request, no GMB workbook), so its period (MODIS from 2001, GMB 2000–2020) no longer limits the model years.
- Outlets sharing one model must agree on `calibrate_scf` and `calibrate_gmb`.

Other observation choices: an own glacier mass balance table per model (`use_own_gmb_obs`, [outlet-table.md](outlet-table.md#use_own_gmb_obs)), an own basin boundary (`use_own_boundary`, [outlet-table.md](outlet-table.md#use_own_boundary)) and an own parameter table (`project.cfg [calibration] parameter_csv` or `[Calibration] parameter_csv` of the preprocess cfg; blank = `default_parameter.csv`).

**Winter recession coefficient (`rec<i>`).** When a daily winter runoff WR<i> is calibrated, the build also derives the multi-year mean winter recession coefficient k from the observed discharge of the winter months and adds it as group `rec<i>` (compared with `output/simu_recession.csv`, written in calibration runs). The group is left out, with a printed reason, when fewer than 3 winters pass the quality control or their coefficient of variation exceeds 0.5. Smart Tune never changes its weight. Definition and weight: [model assumptions §2.2](model_assumptions.md#22-mean-winter-recession-coefficient-k).

### Update calibration choices only

After editing the `calibrate_*` columns:

```bash
python build_hydromodel.py --update-calibration-only --dry-run
python build_hydromodel.py --update-calibration-only
```

This updates the calibration settings and weights of existing models (with backups) without rebuilding inputs, and redraws `calibration_windows.html`/`.jpg`. Re-enabled groups recover their saved weights or get an initial weight. An SCF or GMB group built with `no` has no observation and needs a rebuild. `--hydroout` selects another model folder and `--folder-contains <text>` selects basins. A `Run_calibration` folder with a Smart Tune state refuses changed objectives; clean it first.

### Runoff observation checks

The runoff file (`runoff_data_path`) holds discharge in m³/s in a `value` column plus `year, month, day` (daily), `year, month` (monthly) or one date column; no other columns are allowed. CSV files may be separated by commas, semicolons or tabs. A date column must be unambiguous: ISO `YYYY-MM-DD` (or `YYYY-MM` for monthly data), real Excel dates, or `YYYYMMDD`; `DD/MM/YYYY` or `MM/DD/YYYY` only when a day above 12 proves the order. A date column with one date per month is read as monthly data. Invalid dates stop the preparation and name the rows.

Blank and negative values (including codes such as −999 or −9999) and non-numeric cells are missing; 0 is a valid discharge. Positive values of 9998 or more far above the rest of the record only raise a warning, so replace such codes by a blank. `observations/runoff_data_summary.txt` reports per basin how the dates were read, the missing values and codes, the missing share of the calibration window (a warning above 50 %), the mean discharge, the basin area and the specific runoff; a specific runoff outside 10–4000 mm/yr is flagged as a probable unit error.

### Snow-cover fraction (SCF) observations

Observed and simulated SCF of band i cover the same area: the in-basin non-glacier area of the model cells of band i ([model assumptions §2.1](model_assumptions.md#21-scf)).

- **Bands.** The preprocess stage `create_scf_support` splits the model cells into `GEE_SNOW_ELEV_BANDS` bands (outlet column `scf_bands`) of equal in-basin non-glacier area and writes `Runmodel/input/scf_bands.tif`, `scf_weights.tif` and `scf_support.json` (with its `scf_support_id`). A band without non-glacier area stops the preprocessing, so keep 1 band (at most 3) at coarse resolutions such as 10 km.
- **Observation.** Daily MODIS `NDSI_Snow_Cover` of Terra and Aqua (`GEE_SNOW_COLLECTION = "MODIS/061/MOD10A1+MYD10A1"`; either satellite alone is accepted). A pixel-day is snow when `NDSI_Snow_Cover > GEE_SNOW_NDSI_THRESHOLD` (default 40) and clear-sky when the value is 0–100. Band i averages the 500 m pixels whose centre lies inside the basin polygon, outside the glacier outlines (`SCF_EXCLUDE_GLACIER = True`) and inside a model cell of band i. Monthly SCF = 100 · Σ snow / Σ clear-sky pixel-days. Months with a clear-sky share below `SCF_MIN_VALID_FRACTION` (default 0.4) are left blank in `observation.xlsx`; `snowcoverfraction.xlsx` keeps the raw monthly values. Delineation-only basins use the same daily product over the basin polygon.
- **Terra and Aqua** images are pooled: every daily image of either satellite adds its pixel-days to the monthly sums. When one collection ends more than 30 days before the other, the current year uses the remaining satellite with a warning (`collections_inactive` in the manifest).
- **Pixel cache.** The monthly counts are cached per MODIS window and year (`HYDRO2GO_MODIS_PIXEL_CACHE`); other resolutions, band numbers and `SCF_EXCLUDE_GLACIER` settings of the same basin need no new request. A year that is not complete yet is recorded as `incomplete_years` and downloaded again later.
- **Checks.** The workbook manifest (`snowcoverfraction.manifest.json`) records the `scf_support_id`, MODIS window, band edges, pixel counts, glacier file and snow settings; any change recalculates the workbook from the cache. The preprocessing stops when the observation was built for another `scf_support_id` while SCF is calibrated. `observations/scf_pixel_check.json` compares model and MODIS area per band.
- **Simulation and calibration.** SPHY writes `SCF_TSS_Monthly_without_glacier.csv` (percent): per band the share of non-glacier area whose SWE reaches the thresholds `snow_threshold_min = [10, 100]` mm (`<band>` the mean of the two, `<band>_min`/`<band>_max` the high- and low-threshold values). Calibration compares the mean column with the observation ± a deadband of 15 percentage points (`[ObservationUncertainty] SCF`): the residual is 0 inside the deadband and the distance to its nearest edge outside. `output/scf_metadata.json` describes the columns.

### Glacier mass balance (GMB) observations

- **Hugonnet et al. (2021)** (`GMB_SOURCE = "hugonnet"`, default): the basin mean `gmb_mean` of the glacier-wide balances of the RGI 6.0 glaciers inside the boundary, weighted by their model glacier area, for each period of the outlet column `gmb_yrs` (1 January to 1 January, inside 2000–2020) or of the automatic window. It is built from the per-glacier cumulative series, so any years are possible; a period shorter than 10 years gets a warning, because Hugonnet et al. publish rates of 5-year and longer periods only. Glaciers with incomplete records are dropped (refused above `GMB_MAX_DROPPED_AREA_FRACTION` of the glacier area, default 0.25). The 1-sigma error `err` of the basin mean follows `GMB_ERROR_AGGREGATION`: `hugonnet` (default, the spatially correlated error propagation of Hugonnet et al. 2021), `correlated` (upper bound) or `independent` (lower bound); the sheet `GMB_err` of the workbook lists all three.
- **Barandun et al. (2021)** (`GMB_SOURCE = "barandun"`, `project.cfg [observations] gmb_source`): the area-weighted annual mass balance of the basin's Barandun glaciers (RGI region 13, hydrological year Y compared with calendar year Y, periods inside 2000–2019, err = 0.37 m w.e./yr). A basin whose Barandun glaciers hold less than 10 % of its glacier area uses Hugonnet with a warning.
- **Own table** (`use_own_gmb_obs`): one observation group per glacier, see [outlet-table.md](outlet-table.md#use_own_gmb_obs).
- **Deadband.** The calibration ignores misfits within ± 2.58 × err (Hugonnet, the 99 % interval), ± 0.37 (Barandun) or ± err of an own table. The build records err, the factor and the source in `Runmodel/input/gmb_deadband.csv` ([model assumptions §3.2](model_assumptions.md#32-observation-deadband-observationuncertainty)).
- The GMB observation and the model share the same glacier table (`glacier.csv`, recorded by hash); the preprocessing stops when they differ.

### Glacier table and glacier-free basins

`glacier.csv` has one row per model cell, glacier and surface type (`DEBRIS` 0 clean ice, 1 debris-covered) with the mean elevation (`GLAC_H`), ice depth (`ICE_DEPTH`, m w.e.) and fraction (`FRAC_GLAC`) of its own glacier pixels. Glacier pixels inside the basin polygon but in a model cell outside the clone are left out; the glacier stage prints the area concerned and writes it as `dropped_in_basin_area_km2` to `input/glacier_clip_summary.json` (a warning above 1 %).

A basin without glaciers builds normally: `glacier.csv` is empty, the model runs with `GlacFLAG = 0`, no GMB observation is made and the glacier parameters are fixed.

## Model

### Spin-up and model outputs

The model starts `spinupyears` years before the first observation year (outlet column, default 4, minimum 2). Groundwater starts near steady state: after the first spin-up year (the first two with 4 or more spin-up years) the stores are set to the steady state of the mean percolation of those years, and with 3 or more spin-up years the slow layer is set again on 1 January of the last spin-up year from the recharge history (`input/precip_history.csv`: the whole forcing record for ERA5-Land and uploads, the `forcing_cut` years for Earth Engine products and CHELSA; [§1.12](model_assumptions.md#112-groundwater-spin-up-check)). `output/groundwater_spinup_check.csv` compares baseflow and recharge per spin-up year and a warning is printed when the last spin-up year is more than 10 % out of balance.

Snow starts from zero and fills up over the first years; the snow store usually needs 3–5 spin-up years. `output/snow_spinup_check.csv` lists the non-glacier snow storage per spin-up year, and the log warns when the lowest storage of the last spin-up year (the perennial store) exceeds that of the year before by more than 50 mm or 20 %; add spin-up years in that case.

A model run writes to `Runmodel/output/`:

- **Routed series** of the reporting table (`QAllDTS.csv` discharge in m³/s and the runoff components, with `_month`/`_year` aggregates). Column `value{k}` is station k of `input/station.map`. `GIceTotDTS.csv` is the routed glacier ice-melt runoff only, part of the glacier runoff `GTot` ([§1.15](model_assumptions.md#115-glacier-contribution-and-ice-only-output)).
- **Water balance** `water_balance/water_balance_<daily|monthly|annual>.csv` (`[WATER_BALANCE_OUTPUT] WaterBalanceCSVFLAG`, `WaterBalanceCSVFreq` D/M/Y): basin means in mm, every column name ending in `_mm`. Fluxes (period sums): `precip`, `rain`, `snowfall`, `snowmelt`, `glacier_melt`, `et_actual`, `et_potential`, `runoff_total` = `runoff_rain` + `runoff_snow` + `runoff_glacier` + `runoff_baseflow` (`runoff_glacier_ice` is part of `runoff_glacier`), the storage changes and `balance_residual` = `precip − et_actual − runoff_total − tws_land_change`; states (last day of the period): `swe`, `soil_water`, `capillary_store`, `groundwater`, `gw_delay_store`, `glacier_ice` and their sum `tws_land`, the water in the routing store `routing_store` and `tws` = `tws_land` + `routing_store`; snow redistribution and solid-snow budget columns ([§1.11](model_assumptions.md#111-snowmelt-is-a-gross-melt-solid-snow-budget)). `water_balance_metadata.json` gives the formula of every column.
- **Climate** `climate.csv` and `climate_bands.csv` (`ClimateCSVFLAG`): the corrected daily forcing the model used, basin, non-glacier and glacier parts; `climate_metadata.json` defines the columns.
- **Glacier mass balance** `glacMassBalance_<year>.csv` per calendar year and glacier (`[GLACIER] glacier_mass_balance_format = netcdf` writes one `glacier_mass_balance.nc` instead), and `simu_GMB*.csv` for the observation periods. `[STATISTIC] gmb_glacier_ids` (GLAC_IDs or RGI ids) adds `simu_GMB_glaciers.csv` for single glaciers.
- **SCF** `SCF_TSS_Monthly_without_glacier.csv` and `SCF_TSS_Monthly_with_glacier.csv` (see [SCF](#snow-cover-fraction-scf-observations)).
- **Maps** (`[REPORTING] map_format = netcdf`, default; `pcraster` writes one `.map` file per variable and period): `maps_<daily|monthly|annual>.nc` and `maps_summary.nc` from the map and avg columns of the reporting table, `water_balance/water_balance_maps_<period>.nc` (`WaterBalanceMapFLAG`), `climate_maps_<period>.nc` (`ClimateMapFLAG`) and `glacier_maps.nc` (`[GLACIER] glacier_maps = 1`). Every NetCDF file holds the model projection and the in-basin fraction `basin_fraction`; they open in xarray, QGIS or Panoply.
- **`run_summary.json`**: period, stations with their basins and areas, grid and areas, module switches, glacier area at start and end, snow settings, parameter values, the SHA-256 of the cfg, the git commit of the code and the build record.

The reporting table (`[REPORTING] RepTab`, `fixed_csv/reporting_for_run.csv` in `Runmodel/standard_global.cfg`, the lighter `reporting_for_cali.csv` in `Run_calibration/standard_global.tpl`) chooses per variable the map, avg and time-series outputs: D daily, M monthly, Y annual, F end of run, MS/YS/MA/YA multi-year statistics, joined with `+`, or `NONE` (time series take no F). Amounts are summed over a period, storages take the value on the last day, and temperatures and discharges the period mean.

Calibration runs switch the climate and water-balance outputs off; `[Calibration] calibration_run_diagnostics = yes` keeps their CSV files in every PEST run.

Evapotranspiration comes only from the snow-free share of the non-glacier part of a cell, and the model has no sublimation ([§1.1](model_assumptions.md#11-snow-no-sublimation-evapotranspiration-only-from-the-snow-free-share)). Rain on a snowpack counts as rain runoff ([§1.10](model_assumptions.md#110-rain-on-snow-counts-as-rain-runoff)). Snow redistribution moves solid snow above `SnowMaxSWE` one cell down the flow direction per day ([§1.5](model_assumptions.md#15-snow-redistribution)).

The model stops on a cfg value it cannot use instead of replacing it: a non-numeric `[SNOW] TRain`, a `[ROUT_INIT]` value that is neither a number nor a map, a basin-fraction map with a cell at or below 0 inside the clone, and a missing map of a forcing series.

### Basin-fraction weighting of boundary cells

A model cell on the basin boundary lies only partly inside the basin polygon, so counting whole cells overstates the basin area, more so at coarse resolution. With weighting on, every cell carries its in-basin fraction f = area(cell ∩ P) / area(cell), where P is the union of the model's basin polygons. Interior cells have f = 1, boundary cells 0 < f < 1. States and fluxes stay in mm over the in-basin part of a cell; aggregation and routing use f × cell area (discharge, basin means, snow-redistribution volumes, glacier areas, GMB weights and the SCF support). The run log prints the raw and the weighted model area.

- **Setting.** `BASIN_FRACTION_WEIGHTING` (`[General] basin_fraction_weighting`): `yes` (default) or `no`. The model cfg then holds `[GENERAL] basin_fraction = basin_fraction.map`; a blank key counts every cell whole.
- **Outputs** in `Runmodel/input/`: `basin_fraction.map` (f), `basin_polygon.shp` and `basin_polygon84.shp` (P), `basin_fraction.json` (polygon, raw and weighted area, boundary cells, each station's catchment against its polygon).
- **Glaciers** are clipped to P on the glacier grid: `FRAC_GLAC` is a fraction of the in-basin part of the cell, and `BASIN_FRAC` holds f, so a row's glacier area is `FRAC_GLAC × BASIN_FRAC × cell area`. The GMB observation uses the same weights.
- **Limitation.** f refers to the union P. In a nested model a cell that straddles the boundary of a sub-basin counts wholly for the sub-catchment its flow direction assigns it to; the sub-station area error is reported in `basin_fraction.json` (warning above 5 %) but not corrected.

#### Clone cover: make the clone cover the whole polygon (`CLONE_COVER_POLYGON`)

The IHU clone is the catchment of the coarse flow network, so a few cells that overlap the basin polygon can be outside it and their part of the polygon is not simulated. `CLONE_COVER_POLYGON = True` (default; `project.cfg [build] clone_cover_polygon`) adds every such cell after the IHU quality check, each with a flow direction to a cell already in the model, so no loop forms and no existing direction, pit or station changes. A polygon part that touches neither the model nor an added cell is connected through "bridge" cells with f = 1e-5, and the build prints a warning naming them. The weighted model area then equals the polygon area at every resolution.

It is used only for a model with one basin polygon (independent basin) and weighting on; other models are built without it and the log says why (`Clone cover: not applied: ...`). The added cells, their f, elevation and receiving cell are listed in the block `clone_cover` of `Runmodel/input/flow_direction_quality.json`. Changing the switch changes the clone, `glacier.csv` and the SCF support, so the observations must be rebuilt and the model recalibrated.

### Forcing resampling

`[Forcing] tem_resample_meth` (default `bilinear`) and `prcp_resample_meth` (default `nearest`) control how the forcing grids are resampled to the model grid. Temperature is smooth, so bilinear avoids blocky cell edges before the lapse-rate downscaling; nearest keeps the source cell totals of precipitation. Changing either regenerates the forcing files. Bilinear or cubic resampling of a grid coarser than 0.2° (GLDAS, CFSv2) cuts the forcing with a margin of max(0.3°, 1.5 × grid step) instead of 0.3°, so one ring of source cell centres stays outside the model box.

Elevation downscaling uses `input/t_model_minus_nc_dem_diff.tif` and `p_model_minus_nc_dem_diff.tif`: model DEM minus the forcing-product elevation, resampled with the same method as the forcing it belongs to. At run time `T = T_forcing + TLAPSE × dz` and `P = P_forcing × exp(PG × dz)` (normalised to the basin total, [§1.2](model_assumptions.md#12-the-precipitation-gradient-pg-only-redistributes-it-adds-no-water)). `[Forcing] t_lapse_rate` is the lapse rate in °C per metre (default −0.0065); it is fixed in the parameter table by default. Glacier cells use the monthly `[Glacier] glacier_tem_lapse` for the glacier elevations.

The model forcing files (`Runmodel/input/forcing/*_model.nc`) are uncompressed NetCDF-3, written one year at a time: classic format (readable by GDAL and QGIS) when the data fit in 2 GiB, otherwise 64-bit-data (CDF-5). Every model day is matched to the forcing by its calendar date. Forcing files stored with one chunk per day are cut through a cache (`cachefolder/forcing_cuts/`, `SPHY_FORCING_CUT_CACHE`) that later builds of the same window reuse.

### Model assumptions and calibration policy

[model_assumptions.md](model_assumptions.md) lists the process simplifications, the preprocessing rules, the SCF support, the observation weights and deadbands, the parameters and the Smart Tune policy, with code references, for use in method sections.

## After the build: test run, calibration, ranking, calibrated run

A built model lives in `<OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/` (or `HydroModel/<group>/`): the preprocess cfg, `observations/` and `Runmodel/`. `Runmodel/` holds a copy of the model code, `input/`, `standard_global.cfg` and, for calibration, `Run_calibration/`. A model folder is self-contained: `Runmodel/` can be copied to another machine with the `hydro2go` environment and run or calibrated there.

1. **Test run** with the starting parameters:

   ```bash
   cd <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/Runmodel
   bash run_model-linux.sh          # Linux, macOS, WSL; reads standard_global.cfg
   ```

   `SPHY_PYTHON=/path/to/python` selects the interpreter. Check the log for spin-up warnings, `output/water_balance/` for the residual and `output/run_summary.json` for the station columns. A test run reports no fit statistics: NSE and bias of every observation group appear in `Runmodel/calibration_run_report.csv` once calibration runs.

2. **Calibration on this computer** (no cluster needed):

   ```bash
   cd Run_calibration
   PEST_SUBMIT_BACKEND=local PEST_AGENTS_NUM=6 bash run_calibration-linux.sh
   ```

   `PEST_SUBMIT_BACKEND` is `auto` by default: Slurm when `sbatch` exists, otherwise `local`, which starts the PEST++ GLM manager and its workers on this machine (Linux and macOS; `run_calibration-windows.cmd` on Windows). A full calibration takes hours (one model run of a 5 km model takes 1.2–2.1 min on a laptop); only Windows has a short test calibration (`PEST_WINDOWS_QUICK_DEFAULTS`). Keep `PEST_AGENTS_NUM` (number of parallel model runs) at or below the number of cores; without it `agents_num = auto` uses the adjustable parameters + 1 (11 for the default parameter table). On a Slurm cluster run the same script; it submits the manager and the workers with `sbatch` (set `[Calibration] partition` or `PEST_PARTITION` if the cluster needs a partition). Smart Tune then runs its extra rounds automatically ([Smart Tune](#smart-tune)). `bash clean-linux.sh` (`clean-macos.sh`, `clean-windows.cmd`) stops a running local calibration and returns the folder to a fresh state; it lists the files to delete and asks for `yes` (without a terminal it stops).

   Every model run of the calibration appends one row to `Runmodel/calibration_run_report.csv` (parameters and the statistics of every observation group; `calibration_run_report_columns.json` describes the columns). When a later build changes the routing grid, the inputs, the model code or the observations, the build deletes the report, `calibration_simu_files/` and `output/` so the rebuilt model starts clean, and prints one line.

3. **Rank the runs** from the repository root (`cd` back from `Run_calibration`):

   ```bash
   python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>
   ```

   prints the best run per observation and the likely overall best runs ([Ranking](#ranking-and-calibrated-parameters)). Runs are named by `RunRecordRow`.

4. **Use the calibrated parameters.** `--write-config` writes `Runmodel/standard_global.cfg` with the parameter values of one run to `Runmodel/standard_global_run<RunRecordRow>.cfg`; all other settings are kept:

   ```bash
   python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin> --write-config          # likely best run
   python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin> --write-config 2        # second likely best
   python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin> --write-config run628   # RunRecordRow 628
   cd <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/Runmodel
   bash run_model-linux.sh standard_global_run628.cfg
   ```

   The model then runs with the outputs of `standard_global.cfg` (run-mode reporting table, water-balance and climate tables) into `Runmodel/output/`. `--output <file>` writes elsewhere; `--output .../Runmodel/standard_global.cfg` makes the run the model configuration and keeps the previous file once as `standard_global.before_calibration.cfg`. This works after every calibration, with or without Smart Tune. Smart Tune also writes the configuration of its selected run to `Run_calibration/smart_tune_final_config.cfg` (`smart-tune-install-final = yes` copies it over `standard_global.cfg`, backup `standard_global.before_smart_tune.cfg`; [Smart Tune](#smart-tune)).

`rank_calibration_runs.py` must run from a complete copy of this repository: it reads `mother_template/sphymodel/` (Smart Tune defaults, parameter table).

## Calibration

Automatic calibration uses PEST++ GLM through `Run_calibration/run_calibration-linux.sh` (`run_calibration-windows.cmd`) and the Smart Tune outer loop.

### Parameter table

`mother_template/sphymodel/fixed_csv/default_parameter.csv` defines the calibration parameters and their ranges. Columns: `names` (model parameter), `sections` (cfg section), `unit`, `description`, `model_low` and `model_up` (range in model units), then the PEST columns `NAME`, `PARTRANS` (`log`, `none` or `fixed`), `changeway`, `initial`, `low`, `up`, `group`, `scale`, `offset` (model value = PEST value × scale + offset). Only the PEST columns are written to `Run_calibration/parameter.csv`. For example `TEM1` = 8 with offset −8 is a correction of 0 °C. Ten parameters are calibrated by default ([§3.4](model_assumptions.md#34-parameters-and-ranges)).

The per-band forcing corrections `PCF`, `GPCF`, `PG` and `TEM` are stored once as band-1 rows; the build copies them to every band. The `[Forcing]` values of the preprocess cfg (`prcp_correction_factors`, `glacier_prcp_correction_factors`, `p_gradients`, `t_deltas`, `t_lapse_rate`) become the PEST starting values when they lie inside the range; otherwise the CSV value is kept and both are printed.

The website shows the table in its advanced options with the initial value and the calibrate switch editable; the bounds are read-only. `PG1` is shown as % per 100 m (100 (exp(100 PG) − 1)) and `TLAPSE` as a positive °C per 100 m. The job's `parameter.csv` always holds PEST values.

### Observation weights

`utilities/calibration.py` computes all observation weights (formulas in [§3.1](model_assumptions.md#31-observation-weights)); the PEST preflight uses the same function, and a weight that cannot be computed stops it. `recalculate_weights = yes` in `run_calibration-*` rewrites the weights in `tsprocpest.dat` and `standard_global.tpl` together and is refused while a Smart Tune state exists.

### Smart Tune

Smart Tune is the default calibration path: after the first PEST++ GLM round it raises the PEST weight of one observation group per extra round until the targets are met or the budget is used ([smart_tune_adaptive.md](smart_tune_adaptive.md)).

- Switches: `smart-tune-weight` (default `yes`), `smart-tune-max-rounds` (11 extra rounds), `smart-tune-noptmax` (4 iterations per round) and `smart-tune-install-final` (default `no`) in `[Calibration]` of the preprocess cfg, `project.cfg [calibration]` or `SPHY_SMART_TUNE_ENABLED`. The other `smart-tune-*` keys take the values of `mother_template/sphymodel/utilities/smart_tune_defaults.py`.
- Default targets: TR1 NSE ≥ 0.90, WR1 NSE ≥ 0.75, `gmb_mean_adjusted_mae` ≤ 0.2 m w.e./yr and `scf1_adjusted_mae` ≤ 5 percentage points; runoff floors TR1 NSE ≥ 0.75 and WR1 NSE ≥ 0.50. With several SCF bands the `scf1` entries are copied to every band.
- Smart Tune tunes the runoff of station 1 (TR1, WR1) and stops with an error when other runoff stations have positive weight; set their weights to zero to exclude them, or calibrate without Smart Tune (`smart-tune-weight = no`).
- At the end `Run_calibration/smart_tune_final_config.cfg` is written; `smart-tune-install-final = yes` also copies it over `Runmodel/standard_global.cfg`.
- The clean scripts call `smart_tune_weight.py restore-base` first: it restores the observation weights and the `parameter.csv` initials from before Smart Tune and removes the state, so a cleaned folder starts a fresh calibration. They then stop the local PEST++ processes of this folder, delete everything not listed in `Run_calibration/clean_keep_list.txt`, and ask whether `Runmodel/calibration_simu_files/<Run_calibration>` should be deleted too (`PEST_CLEAN_SIMU_FILES=yes|no` answers without asking).

### PEST runs

- **Preflight.** Before PEST starts, `utilities/calibration_runtime_checks.py` checks the run folder. Pure format repairs are applied and printed as `FIXED`; anything that would change the meaning of the calibration is an `ERROR` and nothing is rewritten: forcing files that do not cover the run years, a parameter with `low > up`, with `low = up` while not `fixed`, or a `log` parameter with `low ≤ 0`, a calibrated `PG` or `TLAPSE` without its downscale flag, and a components period outside the output years. A start value outside its range is clipped with a warning.
- **GLM settings** (`pest++option.py`): NOPTMAX 8 for the first round (Smart Tune rounds use `smart-tune-noptmax`), lambdas 0.01–1000, `maxsing` = max(30, adjustable parameters), `max_run_fail` 3 (retries of one failed parameter set). The `PEST_GLM_*` variables change them ([Environment variables](#environment-variables)).
- **Saved outputs.** By default a calibration writes only its report (`[Calibration] calibration_save_simu = no`). `compact` saves the compared series and `<RunRecordRow>_parameters.cfg` of every run to `Runmodel/calibration_simu_files/<Run_calibration>/` (about 10 KB per output year and run); `full` also saves glacier tables, runoff components, daily SCF and the water balance. Set it with `CALIBRATION_SAVE_SIMU` or `project.cfg [calibration] save_simu`.
- The output files read by PEST are deleted before each model run and a failed conversion raises an error, so a failed run never passes the previous run's outputs to PEST.
- All `Run_calibration*` folders of a model append to one `Runmodel/calibration_run_report.csv`, so their runs are ranked together.
- Diagnostic report columns (not in the objective): for every total-runoff group the seasonal volume biases `<obs>_DJF_Bias`, `_MAM_Bias`, `_JJA_Bias`, `_SON_Bias` (%); for every SCF group `<obs>_AMJ_bias` (April–June signed error before the deadband); `icec<k>`, the share of glacier ice-melt runoff, next to `rainc<k>`, `snowc<k>`, `glac<k>`, `basec<k>`; and the melt switch `MeltTemperature`.
- On Slurm, `PEST_SBATCH_TIME` (default `50:10:00`) and `PEST_SBATCH_MEM` set `--time` and `--mem` of the manager, worker and Smart Tune continuation jobs; a blank partition submits without `--partition`.

### Ranking and calibrated parameters

- `python src/rank_calibration_runs.py <path>` reads one or many `calibration_run_report.csv` files (a report, a `Runmodel` folder or a folder of models) and prints the best run per observation and the likely overall best runs. Default screening criteria: TR NSE ≥ 0.75, WR NSE ≥ 0.50, every GMB period inside its deadband (`gmb_mean_adjusted_mae` = 0) and a raw monthly SCF mean absolute error of every band ≤ 25 percentage points (`--min-tr-nse`, `--min-wr-nse`, `--max-gmb-mae`, `--max-scf-raw-mae`; `--no-thresholds` switches them off). WR is dropped from screening and ranking when fewer than 25 % of the sets that pass the other criteria reach the WR floor (`--min-wr-pass-share`).
- For GMB and SCF the report has `<obs>_raw_bias` / `<obs>_adjusted_bias` (signed mean error, simulated − observed, before / after the deadband) and `<obs>_raw_mae` / `<obs>_adjusted_mae` (mean absolute error). The criteria use the MAE, because months of opposite sign cancel in the bias.
- `--write-config [N | run<RunRecordRow>]` writes `standard_global.cfg` with the parameter values of likely-best candidate N (default 1) or of one run to `Runmodel/standard_global_run<RunRecordRow>.cfg` (`--output` another file, one report only; `--dry-run` lists the changes). The values are the template `standard_global.tpl` filled with the report row, written as the launcher of the website packages does.
- `--update-parameter` writes a likely-best run (`--likely-best N`, default 1) into the `initial` column of `parameter.csv` in PEST space and aborts if an adjustable parameter is missing from the report; `--dry-run` previews, `--targetpath` selects another `parameter.csv` or folder.
- In a model package of the website the launcher option "Use the calibrated parameters" writes the parameter values of the newest calibration result into `model_settings.cfg`: the Smart Tune final configuration, the selected run of an HPC calibration, or the rank-1 run of a local calibration (ranked with this script).

## Environment variables

All are optional. Set them in the shell that starts the command (`VAR=value command`).

Build and preprocessing:

| Variable | Meaning | Default |
| --- | --- | --- |
| `HYDRO2GO_TP_DATABASE_DIR` | Root of the input database; replaces `SPHY_GLOBAL_DATABASE_DIR` of `hydromodel_config.py` (a root set by a custom config or `project.cfg` wins) | `<repository>/TP_database_hydro2go` |
| `HYDRO2GO_DATA_DIR` | Data root of the website; also moves the MODIS pixel, Earth Engine forcing and SoilGrids caches | unset |
| `SPHY_FORCING_WORKERS` | Parallel forcing jobs (`[General] forcing_workers`) | 4 |
| `SPHY_EXISTING_OUTPUT_ACTION` | `o` reuse or `d` delete an existing `Runmodel` folder; wins over `[General] existing_output_action`; `d` deletes only a folder named `Runmodel` or one that holds model files | `o` in `build_hydromodel.py`; with `run_preprocess.sh` alone the cfg key, else ask in a terminal, else reuse |
| `SPHY_FORCING_CUT_CACHE` | Folder of the forcing cut cache; `off` disables it | `cachefolder/forcing_cuts` |
| `SPHY_GLACIER_VECTOR_CACHE` | Folder of the prepared glacier vector cache | `cachefolder/glacier_vector` |
| `HYDRO2GO_MODIS_PIXEL_CACHE` | Folder of the MODIS pixel-count cache | `<HYDRO2GO_DATA_DIR>/modis_scf_pixels`, else `cachefolder/modis_scf_pixels` |
| `HYDRO2GO_MODIS_PIXEL_CACHE_REFRESH` | `1` downloads the requested years again | off |
| `HYDRO2GO_PRECIP_CACHE`, `HYDRO2GO_TEMPERATURE_CACHE`, `HYDRO2GO_SOIL_CACHE` | Caches of the Earth Engine precipitation, temperature and SoilGrids products; the temperature cache defaults to a folder next to the precipitation cache | `<HYDRO2GO_DATA_DIR>/...`, else `cachefolder/gee_precipitation`, `gee_temperature`, `soilgrids_soil` |
| `HYDRO2GO_PRECIP_REFRESH`, `HYDRO2GO_TEMPERATURE_REFRESH` | `1` downloads the Earth Engine forcing again | off |
| `HYDRO2GO_CHELSA_DIR` | Folder of the CHELSA precipitation file | `<database>/Forcing/CHELSA_prec` |
| `HYDRO2GO_GEE_PROJECT`, `HYDRO2GO_GEE_SERVICE_ACCOUNT`, `HYDRO2GO_GEE_PRIVATE_KEY_FILE` | Earth Engine credentials of the forcing and DEM downloads when the cfg gives none | unset |
| `HYDRO2GO_GEE_AUTH_MODE` | Earth Engine login mode (`localhost`, `notebook`) | `localhost` |
| `HYDRO2GO_GEE_SCF_BATCH` | `month` = one SCF request per month on the region route (basins without a SPHY model) | `year` |
| `HYDRO2GO_GEE_RETRIES`, `HYDRO2GO_GEE_RETRY_DELAY` | Retries of a failed Earth Engine request and the first pause in seconds | 4, 5 |
| `HYDRO2GO_GEE_PIXELS_MAX_BYTES` | Largest pixel response before a request is split | 32 MiB |

Model run and calibration:

| Variable | Meaning | Default |
| --- | --- | --- |
| `SPHY_PYTHON`, then `PYTHON` | Python interpreter of the run, calibration and clean scripts (`PYTHON` also of `run_preprocess.sh`) | `python`, then `python3` |
| `SPHY_RUNMODEL_ROOT` | The `Runmodel` folder (model code and utilities); set by the launchers | folder of the script |
| `SPHY_CACHE_DIR` | Folder of the parsed observation sheets; used only when it belongs to the user and nobody else can write it | `~/.cache/sphy` |
| `SPHY_CONDA_ENV` | Conda environment activated in Slurm jobs | `hydro2go` |
| `TSPROC_BIN` | TSPROC program to use | the one in `Run_calibration` |
| `PEST_SUBMIT_BACKEND` | `auto`, `slurm` or `local` | `auto` (`local` without `sbatch`) |
| `PEST_PARTITION` | Slurm partition | `[Calibration] partition` |
| `PEST_AGENTS_NUM`, `PEST_PORT_NUMBER`, `PEST_SENDING_JOBS` | Number of parallel model runs, port and whether to submit (`no` = prepare the folders and job scripts without starting PEST++), overriding the top of `run_calibration-linux.sh` | script values |
| `PEST_CREATE_PESTPST`, `PEST_RECALCULATE_WEIGHTS` | Rebuild `pest.pst`; recalculate the observation weights | yes, no |
| `PEST_NOPTMAX_OVERRIDE` | NOPTMAX of this round (set by Smart Tune continuation rounds) | 8 |
| `PEST_GLM_NUM_REALS`, `PEST_GLM_LAMBDAS`, `PEST_GLM_LAMBDA_SCALE_FAC`, `PEST_GLM_MAXSING` | GLM posterior draws, lambda list, line-search factors, SVD truncation | 1; 0.01,0.1,1,10,100,1000; 0.75,1.0,1.1; max(30, adjustable parameters) |
| `PEST_MAX_RUN_FAIL` | Retries of one failed parameter set | 3 |
| `PEST_PANTHER_ECHO` | PANTHER echo | true |
| `PEST_MANAGER_SUBMIT` | How the manager starts on Slurm: `sbatch` or `nohup` | sbatch |
| `PEST_SBATCH_TIME`, `PEST_SBATCH_MEM` | Slurm `--time` and `--mem` of manager, worker and continuation jobs | 50:10:00; not requested |
| `PEST_JOB_NAME_PREFIX` | Prefix of the Slurm job names | empty |
| `PEST_MAX_AUTO_AGENTS`, `PEST_GLM_JACOBIAN_BATCH_FACTOR`, `PEST_GLM_LAMBDA_EDGE_BUFFER`, `PEST_GLM_INCLUDE_LAMBDA_BATCH_IN_AUTO` | `agents_num = auto`: upper limit, multiple of the parameter count, spare workers, whether the lambda batch counts | none, 1, 6, no |
| `PEST_AGENT_MANAGER_WAIT_SECONDS`, `PEST_SUBMIT_RETRIES`, `PEST_SUBMIT_RETRY_SECONDS` | Seconds a worker waits for the manager; `sbatch` retries and pause | 1800, 3, 5 |
| `PEST_LOCAL_MANAGER_STARTUP_SECONDS`, `PEST_LOCAL_PROGRESS_INTERVAL_SECONDS`, `PEST_LOCAL_AGENT_EXIT_SECONDS` | Local backend: wait before the workers start; progress print interval; time the workers get to exit after the manager | 10, 30, 120 |
| `PEST_SMART_TUNE_SUBMIT_NEXT` | `no` = the after-round step does not submit the next round | yes |
| `PEST_WINDOWS_QUICK_DEFAULTS` | `yes` = short test calibration on Windows (NOPTMAX 1, one lambda, at most 5 workers) | no |
| `PEST_CLEAN_SIMU_FILES` | `yes`/`no` answers whether the clean scripts delete `calibration_simu_files/<Run_calibration>` | ask (keep without an answer) |
| `SMART_TUNE_CLEAN_KEEP_TUNED` | `yes` cleans although `restore-base` failed | no |
| `HYDRO2GO_SUPPRESS_CLEAN_PAUSE`, `HYDRO2GO_SUPPRESS_PEST_PAUSE` | `1` = no pause at the end of `clean-windows.cmd`, `run_calibration-windows.cmd` | unset |

`SPHY_PREPROCESS_BOOTSTRAP`, `SPHY_TEM_RESAMPLING`, `SPHY_PRCP_RESAMPLING`, `SPHY_PRCP_VALID_MASK` and `SPHY_TEM_VALID_MASK` are set by the build itself. The website has its own variables, listed in `website/config.example.env` and described in `website/README.md`.

## Caches and cleanup

Everything below is generated and can be removed by hand when disk space is needed; none of it is tracked by git. The workflow never deletes the `cachefolder` caches, `PICKLE_DIR` or the observation sheet cache; a changed model deletes `calibration_simu_files/` and `output/`, and the clean scripts delete simulations on request.

| Folder | Content | If you remove it |
| --- | --- | --- |
| `cachefolder/forcing_cuts/` (`SPHY_FORCING_CUT_CACHE`) | Basin windows cut from day-chunked forcing files | The next build cuts again |
| `cachefolder/glacier_vector/` (`SPHY_GLACIER_VECTOR_CACHE`) | Glacier and debris polygons prepared for the glacier stage | Prepared again (slower first build per basin) |
| `cachefolder/modis_scf_pixels/` (`HYDRO2GO_MODIS_PIXEL_CACHE`) | Monthly MODIS pixel counts per window and year | Earth Engine is asked again |
| `cachefolder/gee_precipitation/`, `gee_temperature/`, `soilgrids_soil/` | Earth Engine forcing and SoilGrids products | Downloaded again |
| `PICKLE_DIR` (blank by default) | Pickled MERIT catchment and river tables | The delineation reads the MERIT files again |
| `~/.cache/sphy/observation_sheets/` (`SPHY_CACHE_DIR`) | Parsed observation sheets | Parsed again |
| `Runmodel/calibration_simu_files/<Run_calibration>/` | Saved outputs of the calibration runs | Gone; the report keeps the parameters and statistics of every run. The clean scripts offer to delete it |
| `Runmodel/calibration_run_report.csv.index.json`, `.csv.lock` | Row index and append lock of the report | Rebuilt on the next run |
| `Runmodel/Run_calibration/manager`, worker folders, logs | Working folders of a calibration | Use the clean scripts, which keep the inputs and restore the Smart Tune base |
| `Runmodel/output/` | Results of the last model run | Run the model again |

`[paths] cache_dir` of a `project.cfg` moves the three `cachefolder` caches of the build to one place. Do not delete `TP_database_hydro2go/` or `Runmodel/input/` of a model you still need.

## Versions and reproducibility

- `environment.yml` pins every package to the minor version the code is tested with.
- Every preprocess run writes `Runmodel/input/build_info.json`: build time, git commit, branch and whether the working tree had uncommitted changes (`unknown` in a copy without git history, such as a downloaded archive), Python and package versions, the build settings and the values the build used (`effective_settings`), and the SHA-256 of the preprocess cfg (copied as `input/build_preprocess.cfg`) and of `default_parameter.csv`.
- Every model run writes `Runmodel/output/run_summary.json` with the git commit of the code, the SHA-256 and parameter values of the cfg and the build record.
- The observation manifests record what the observations were built from (`scf_support_id`, MODIS window, active MODIS collections, the SHA-256 of `glacier.csv` for GMB).

To report or repeat a result, keep `build_info.json`, `run_summary.json` and the cfg with it.

## Update model code only

Copy the current model and `Run_calibration` code, including Smart Tune, into existing model folders without rebuilding inputs (uses the model folder of your configuration):

```bash
python build_hydromodel.py --update-code-only --dry-run   # preview
python build_hydromodel.py --update-code-only
```

Inputs, settings, parameters and results are kept; changed files are backed up.
