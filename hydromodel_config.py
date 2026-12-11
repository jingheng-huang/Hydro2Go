# Hydro2Go settings of build_hydromodel.py (explained in docs/reference.md, "Configuration").
#
# Only `NAME = value` lines: plain values or f"{NAME}/..." texts built from settings above.
# Relative paths are relative to the repository root. `python build_hydromodel.py my_config.py`
# runs another file that holds only the settings that differ; unknown names are an error.

# =============================================================================
# 1. Common settings: outlet table, output folder, data folder, Earth Engine
# =============================================================================

# Outlet table, CSV or Excel (columns: docs/outlet-table.md; template: mother_template/preprocess/outlets_template.csv).
OUTLETS_CSV = ""
# Folder for basin boundaries, summary tables, observations and SPHY models.
OUTPUT_DIR = ""
# Optional full HydroModel output root; blank = OUTPUT_DIR/HydroModel_IsolatedBasins or OUTPUT_DIR/HydroModel.
HYDROMODEL_OUTPUT_DIR = ""
# Root of the database (forcing, soil, glacier and delineation data); the paths of block 5 and
# ${DATABASE_ROOT} in the preprocess cfg are built from it. HYDRO2GO_TP_DATABASE_DIR overrides it.
SPHY_GLOBAL_DATABASE_DIR = "./TP_database_hydro2go"
# Earth Engine project ID.
GEE_PROJECT = ""
# Earth Engine service account; blank = log in with your own Google account (OAuth).
GEE_SERVICE_ACCOUNT = ""
# Key file of the service account; blank or missing file = OAuth login.
GEE_PRIVATE_KEY_FILE = ""

# =============================================================================
# 2. Build method
# =============================================================================

# Delineate small glacier headwaters before vector matching (HIGH_RES only): on native MERIT D8 with
# SMALL_GLACIER_BOUNDARY_SOURCE = "merit", else on the local DEM.
SMALL_GLACIER_DEM = True
# Optional boundary-routing DEM; blank = [Database] dem with PREPROCESS_CFG_OVERRIDES applied.
LOCAL_DELINEATION_DEM = ""
# Boundary source of small glacier headwaters: "merit" (default) or "dem".
SMALL_GLACIER_BOUNDARY_SOURCE = 'merit'
# Weight boundary cells by their in-basin fraction: "yes" (default) or "no".
BASIN_FRACTION_WEIGHTING = "yes"
# Add the polygon cells missing from the clone so the model area equals the polygon area
# (only with weighting on and one basin polygon).
CLONE_COVER_POLYGON = True
# "yes" = one independent model per outlet (HydroModel_IsolatedBasins); "no" = grouped/nested models (HydroModel).
GENERATE_ISOLATED_HYDROMODEL = "yes"
# Timeline of the observation windows (calibration_windows.html/.jpg): False = one figure of all models
# in the HydroModel root; True = one figure per model.
CALIBRATION_WINDOWS_PER_MODEL = False

# =============================================================================
# 3. Observations: snow cover (MODIS via Earth Engine) and glacier mass balance
# =============================================================================

# True = DEM and snow-cover statistics from Earth Engine for the delineation summary; SPHY model observations
# are built regardless.
CALC_GEE_STATS = True
# Snow dataset: MODIS/061/MOD10A1+MYD10A1 (default), MODIS/061/MOD10A1 or MODIS/061/MYD10A1.
GEE_SNOW_COLLECTION = "MODIS/061/MOD10A1+MYD10A1"
# Band of the snow dataset.
GEE_SNOW_BAND = "NDSI_Snow_Cover"
# First year of the MODIS snow statistics.
GEE_SNOW_START_YEAR = 2001
# Last year; None = the latest complete MODIS year.
GEE_SNOW_END_YEAR = None
# Number of SCF elevation bands (outlet column scf_bands overrides it per model); keep 1 at coarse resolutions.
GEE_SNOW_ELEV_BANDS = 1
# A pixel counts as snow when NDSI_Snow_Cover is above this value (0-100).
GEE_SNOW_NDSI_THRESHOLD = 40
# Months with a smaller clear-sky share than this are left blank in the SCF observation (0 keeps every month).
SCF_MIN_VALID_FRACTION = 0.4
# True = SCF of the non-glacier area; False = SCF of the whole basin.
SCF_EXCLUDE_GLACIER = True
# True = local Hugonnet glacier mass-balance (GMB) workbook for the delineation summary; SPHY model
# observations are built regardless.
CALC_LOCAL_GMB = True
# GMB period of a model with a blank gmb_yrs outlet column (years inside 2000-2020).
GMB_START_YEAR = 2000
# End of that period (exclusive: 1 January).
GMB_END_YEAR = 2020
# Largest share of glacier area with incomplete Hugonnet records before the GMB observation is refused (0-1).
GMB_MAX_DROPPED_AREA_FRACTION = 0.25
# GMB observation: "hugonnet" (Hugonnet et al. 2021, 2000-2020) or "barandun" (Barandun et al. 2021, annual
# 2000-2018, RGI region 13); a basin with too few Barandun glaciers uses Hugonnet with a warning.
GMB_SOURCE = "hugonnet"
# 1-sigma error of the basin-mean Hugonnet GMB (deadband +/- 2.58 err): "correlated" (upper bound),
# "independent" (lower bound) or "hugonnet" (spatially correlated propagation, Hugonnet et al. 2021, Methods Eqs. 3-6).
GMB_ERROR_AGGREGATION = "hugonnet"
# True = report (never calibrate) the validation periods of the *_val_yrs outlet columns and the
# Barandun et al. (2021) annual GMB; False = no validation.
VALIDATION = True

# =============================================================================
# 4. Preprocess overrides
# =============================================================================

# Preprocess cfg keys to change for every model: {section: {key: value}},
# e.g. {"Glacier": {"glacier_resolution": "50"}}.
PREPROCESS_CFG_OVERRIDES = {}
# Soil product: "hihydrosoil" (HiHydroSoil v2.0) or "soilgrids_sr2006" (SoilGrids 2.0 with the
# pedotransfer functions of Saxton and Rawls 2006).
SOIL_SOURCE = "hihydrosoil"
# soilgrids_sr2006 only: gravel correction of Saxton and Rawls (2006, Eq. 19-22).
SOIL_GRAVEL_CORRECTION = True
# Glacier outlines: "rgi6" (RGI 6.0) or "rgi7" (RGI 7.0, needs ICE_THICKNESS = "iceboost"); debris cover
# from Scherler et al. (2018). The Hugonnet GMB observation uses the RGI 6.0 glaciers inside the boundary.
GLACIER_OUTLINES = "rgi6"
# Ice thickness: "farinotti" (Farinotti et al. 2019) or "iceboost" (IceBoost v2.0, Maffezzoli et al. 2026).
ICE_THICKNESS = "farinotti"
# Annual glacier area change: "delta_h" (Huss et al. 2010), "va_glacier" (volume-area scaling per glacier)
# or "row" (volume-area scaling per row of the glacier table).
GLACIER_AREA_METHOD = "delta_h"
# Glacier area (and ice during the spin-up) stays at the inventory until 1 January of this year; 0 = off.
GLACIER_FREEZE_UNTIL_YEAR = 0
# Smart Tune switch written to every preprocess cfg: True, False or None (keep the template value).
SPHY_SMART_TUNE_ENABLED = None
# Outputs saved per calibration run: "no" (only the report row), "compact" (comparison files and the
# parameter cfg, < 0.2 MB) or "full" (also glacier tables, runoff components and daily SCF, ~16 MB).
CALIBRATION_SAVE_SIMU = "no"
# Optional INI overlay (template: mother_template/preprocess/project_template.cfg); blank = none, --project overrides it.
PROJECT_CFG = ""

# =============================================================================
# 5. Advanced (usually left unchanged)
# =============================================================================

# Database paths, built from SPHY_GLOBAL_DATABASE_DIR; replace a line with a full path to read one input elsewhere.
# Delineation data root (MERIT-Hydro and MERIT-Basins).
BASIN_DELINEATOR_DATABASE_DIR = f"{SPHY_GLOBAL_DATABASE_DIR}/tp_Basin_delineator"
# MERIT-Hydro flow direction rasters.
MERIT_FDIR_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Flowdir"
# MERIT-Hydro flow accumulation rasters.
MERIT_ACCUM_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Flowacc"
# MERIT-Basins catchment shapefiles.
HIGHRES_CATCHMENTS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Basin"
# Simplified catchment shapefiles.
LOWRES_CATCHMENTS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/Simple_Basin"
# MERIT-Basins river shapefiles.
RIVERS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_River"
# Level 2 basin index that routes each outlet to its catchment and river files.
LEVEL2_BASINS_SHP = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Level2/merit_hydro_vect_level2.shp"
# Hugonnet et al. (2021) per-glacier cumulative elevation change (dh, err_dh) at 1 January of each year.
HUGONNET_CUMUL_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/Hugonnet_massdata/pergla_cumul_annual.csv"
# Barandun et al. (2021) annual glacier-wide mass balance of RGI region 13 (GMB_SOURCE = "barandun").
BARANDUN_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/Barandun/Barandun2021_annual_mb.csv"
# RGI v6 glacier outlines.
RGI_V6_SHP = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV6/RGIV6_Merge.gpkg"
# RGI v6 glacier attributes.
RGI_V6_ATTRIBUTES_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV6/RGIV6_World_G_Attributes.csv"
# RGI 7.0 glacier outlines and attributes (GLACIER_OUTLINES = "rgi7").
RGI_V7_SHP = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/RGIV7_Merge.gpkg"
RGI_V7_ATTRIBUTES_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/RGIV7_World_G_Attributes.csv"
# RGI 7.0 - RGI 6.0 link table (Barandun et al. 2021 GMB with RGI 7.0 outlines).
RGI7_RGI6_LINKS_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/rgi7_rgi6_links_TP.csv"
# RGI 7.0 models: warn when the model glacier area differs from the RGI 6.0 area of the GMB observation by more.
GMB_INVENTORY_AREA_WARNING_FRACTION = 0.10
# Folder for pickle caches of the delineation; blank = none.
PICKLE_DIR = ""

# Earth Engine DEM image of the basin statistics.
GEE_DEM_IMAGE = "CGIAR/SRTM90_V4"
# Band of the DEM image.
GEE_DEM_BAND = "elevation"
# Reduction scale in metres of the basin DEM statistics.
GEE_SCALE = 30
# Pixel limit of one Earth Engine reduction (1e13 is the maximum).
GEE_MAX_PIXELS = 1e13

# Format of the basin boundary files: "gpkg", "geojson", "shp" or "" (none; SPHY models need one).
OUTPUT_EXT = "gpkg"
# True = write the delineation summary OUTPUT.csv.
OUTPUT_CSV = True
# True = write a local browser map of the results.
MAKE_MAP = True
# Folder of the map files (relative to the folder of the config file that is run).
MAP_FOLDER = "map"
# True = show rivers on the map.
MAP_RIVERS = True

# True = high-resolution delineation.
HIGH_RES = True
# True = print status messages.
VERBOSE = True
# True = debug plots of every watershed (slow).
PLOTS = False
# Basin area in km2 above which the delineation uses the low-resolution mode.
LOW_RES_THRESHOLD = 5000000
# Search distance in degrees for the nearest catchment when the outlet is outside every catchment.
SEARCH_DIST = 0.025
# True = fill holes inside the watershed.
FILL = True
# Fill holes below this number of 3-arcsecond pixels; 0 = all holes.
FILL_THRESHOLD = 0
# True = simplify the watershed boundary.
SIMPLIFY = False
# Simplification tolerance in degrees.
SIMPLIFY_TOLERANCE = 0.0008
# Number of stream orders drawn on the map.
NUM_STREAM_ORDERS = 3
# Upstream pixels that define a stream when the watershed is one MERIT unit catchment.
THRESHOLD_SINGLE = 500
# Upstream pixels that define a stream when the watershed spans several unit catchments (also the
# small-glacier probe limit).
THRESHOLD_MULTIPLE = 5000
