"""Website defaults for build_hydromodel.py (boundary and automatic-calibration jobs).

The website copies this file into every job and appends the job settings. It
defines every setting of the repository hydromodel_config.py, so that file never
reaches a website job."""

# ---- Model build ------------------------------------------------------------
SMALL_GLACIER_DEM = True
# Optional boundary-routing DEM, independent of model dem/high_dem overrides.
LOCAL_DELINEATION_DEM = ""
SMALL_GLACIER_BOUNDARY_SOURCE = 'merit'
BASIN_FRACTION_WEIGHTING = "yes"
CLONE_COVER_POLYGON = True

# Per-job values; the website always overrides them.
OUTLETS_CSV = ""
OUTPUT_DIR = ""
GENERATE_ISOLATED_HYDROMODEL = "yes"
HYDROMODEL_OUTPUT_DIR = ""
# The HydroModel root is the jobs folder of every user: each job draws its own figure.
CALIBRATION_WINDOWS_PER_MODEL = True

# Database paths; the website overrides them from HYDRO2GO_TP_DATABASE_DIR /
# HYDRO2GO_BASIN_DELINEATOR_DATABASE_DIR.
BASIN_DELINEATOR_DATABASE_DIR = "./TP_database_hydro2go/tp_Basin_delineator"
MERIT_FDIR_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Flowdir"
MERIT_ACCUM_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Flowacc"
HIGHRES_CATCHMENTS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Basin"
LOWRES_CATCHMENTS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/Simple_Basin"
RIVERS_DIR = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_River"
LEVEL2_BASINS_SHP = f"{BASIN_DELINEATOR_DATABASE_DIR}/MERIT_Level2/merit_hydro_vect_level2.shp"
PICKLE_DIR = ""

# ---- Google Earth Engine (credentials come only from HYDRO2GO_GEE_* env vars) --
CALC_GEE_STATS = True
GEE_PROJECT = ""
GEE_SERVICE_ACCOUNT = ""
GEE_PRIVATE_KEY_FILE = ""
GEE_DEM_IMAGE = "CGIAR/SRTM90_V4"
GEE_DEM_BAND = "elevation"
GEE_SCALE = 30
GEE_MAX_PIXELS = 1e13
GEE_SNOW_COLLECTION = "MODIS/061/MOD10A1+MYD10A1"
GEE_SNOW_BAND = "NDSI_Snow_Cover"
# Dataset period; a job that calibrates snow cover overrides it with its window.
GEE_SNOW_START_YEAR = 2001
GEE_SNOW_END_YEAR = 2025
GEE_SNOW_ELEV_BANDS = 1
GEE_SNOW_NDSI_THRESHOLD = 40
SCF_MIN_VALID_FRACTION = 0.4
SCF_EXCLUDE_GLACIER = True

# ---- Glacier mass balance (Hugonnet et al. 2021 or Barandun et al. 2021) ------
CALC_LOCAL_GMB = True
# Dataset period; a job that calibrates GMB overrides it with its window.
GMB_START_YEAR = 2000
GMB_END_YEAR = 2020
GMB_MAX_DROPPED_AREA_FRACTION = 0.25
GMB_ERROR_AGGREGATION = "hugonnet"
# A job that chooses Barandun et al. (2021) sets "barandun" (Hugonnet fallback outside its coverage).
GMB_SOURCE = "hugonnet"
# No validation on the website (no *_val_yrs windows, no Barandun et al. 2021 validation table, no
# val_ columns, no GMB-B lane): users validate the full model run of their downloaded package themselves.
VALIDATION = False

# ---- SPHY observation and preprocess generation -------------------------------
SPHY_GLOBAL_DATABASE_DIR = "./TP_database_hydro2go"
HUGONNET_CUMUL_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/Hugonnet_massdata/pergla_cumul_annual.csv"
BARANDUN_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/Barandun/Barandun2021_annual_mb.csv"
RGI_V6_SHP = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV6/RGIV6_Merge.gpkg"
RGI_V6_ATTRIBUTES_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV6/RGIV6_World_G_Attributes.csv"
RGI_V7_SHP = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/RGIV7_Merge.gpkg"
RGI_V7_ATTRIBUTES_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/RGIV7_World_G_Attributes.csv"
RGI7_RGI6_LINKS_CSV = f"{SPHY_GLOBAL_DATABASE_DIR}/Glacier/World/RGIV7/rgi7_rgi6_links_TP.csv"
PREPROCESS_CFG_OVERRIDES = {}
# Set per job from the Smart Tune policy (True/False).
SPHY_SMART_TUNE_ENABLED = None
# No project.cfg overlay: every per-job value is appended by the website.
PROJECT_CFG = ""
# Soil product; a job's choice arrives as PREPROCESS_CFG_OVERRIDES[Database][soil_source].
SOIL_SOURCE = "hihydrosoil"
# A job's choice arrives as PREPROCESS_CFG_OVERRIDES[Database][soil_gravel_correction].
SOIL_GRAVEL_CORRECTION = True
# Glacier outlines / ice thickness: defaults RGI 6.0 + Farinotti; a job that chooses others (advanced options)
# appends GLACIER_OUTLINES / ICE_THICKNESS to its build config.
GLACIER_OUTLINES = "rgi6"
ICE_THICKNESS = "farinotti"
# Annual glacier area change: delta_h, va_glacier or row. A job's choice is added below this file's settings.
GLACIER_AREA_METHOD = "delta_h"
# Year of fixed glacier geometry; 0 = off.
GLACIER_FREEZE_UNTIL_YEAR = 0
GMB_INVENTORY_AREA_WARNING_FRACTION = 0.10
# Website jobs always save compact run outputs (PREPROCESS_CFG_OVERRIDES[Calibration][calibration_save_simu]).
CALIBRATION_SAVE_SIMU = "no"

# ---- Output products ----------------------------------------------------------
OUTPUT_EXT = "shp"
OUTPUT_CSV = True
MAKE_MAP = True
MAP_FOLDER = "map"
MAP_RIVERS = True

# ---- Delineation ----------------------------------------------------------------
HIGH_RES = True
VERBOSE = True
PLOTS = False
LOW_RES_THRESHOLD = 5000000
SEARCH_DIST = 0.025
FILL = True
FILL_THRESHOLD = 0
SIMPLIFY = False
SIMPLIFY_TOLERANCE = 0.0008
NUM_STREAM_ORDERS = 3
THRESHOLD_SINGLE = 500
THRESHOLD_MULTIPLE = 5000
