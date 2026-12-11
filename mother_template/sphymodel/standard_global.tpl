[MODULES]
# Glacier module (1 = on); snow, groundwater and routing are always on.
GlacFLAG	= 1

[DIRS]
inputdir =  $INPUT_LOCATION
outputdir = $OUTPUT_LOCATION

[TIMING]
startyear = $START_YEAR
startmonth = 1
startday = 1
endyear = $END_YEAR
endmonth = 12
endday = 31
spinupyears = $SPIN_UP

[GENERAL]
mask = clone.map
dem = dem.map
Slope = slope.map
locations = station.map
# In-basin fraction f of each cell (PCRaster scalar, 0-1); blank = every clone cell counts whole.
# States stay mm over the in-basin part of a cell.
basin_fraction =

[SOIL]
# Water contents: volume fractions [-]; RootKsat, SubKsat: saturated conductivity [mm d-1].
RootFieldMap 	= root_field.map
RootSatMap		= root_sat.map
RootDryMap 		= root_dry.map
RootWiltMap 	= root_wilt.map
RootKsat 		= root_ksat.map
SubFieldMap 	= sub_field.map
SubSatMap		= sub_sat.map
SubKsat 		= sub_ksat.map

[SOIL_INIT]
# Blank RootWater/SubWater = field capacity.
RootWater		=
SubWater		=
CapRise 		= @CAP_INIT@
RootDrain 		= @ROOTD_INIT@

# Multipliers of the soil maps. The water contents are clipped to their physical range and
# order (utilities/geo_process.adjust_soil_maps) and are not calibrated.
[SOIL_CAL]
RootFieldFrac = 1
RootSatFrac = 1
RootDryFrac = 1
RootWiltFrac = 1
RootKsatFrac = @RKSATF@
SubSatFrac = 1
SubFieldFrac = 1
SubKsatFrac = @SKSATF@

[SOILPARS]
# Root-zone and subsoil thickness [mm]; CapRiseMax: maximum capillary rise [mm d-1].
RootDepthFlat 	= @ROOT_HEIT@
SubDepthFlat 	= @SUB_HEIT@
CapRiseMax 		= @CAP_MAX@

[GROUNDW_PARS]
# alphaGw1/alphaGw2: recession of the fast/slow layer [d-1]; GwDepth [mm]; deltaGw: recharge delay [d];
# BaseThresh1: fast-layer storage below which there is no baseflow [mm]; YieldGw [-];
# SplitGW: recharge share of the slow layer [-].
alphaGw1 = @ALPHA1_GW@
GwDepth			= @GW_HEIGHT@
deltaGw 		= @DELTA_GW@
BaseThresh1 		= @BASE_TH1@
alphaGw2 		= @ALPHA2_GW@
YieldGw			= @YIELD_GW@
SplitGW = @SPLIT_GW@

[GROUNDW_INIT]
GwRecharge 		= @GWRE_INIT@
Base1R 			= @BASE1_INIT@
Gw1 				= @GW1_INIT@
Base2R 			= @BASE2_INIT@
Gw2 				= @GW2_INIT@
# 1 = after the first spin-up year (the first two when spinupyears >= 4) set GwRecharge,
# Base1R/Base2R and Gw1/Gw2 to the steady state of the mean percolation of those years.
# With spinupyears >= 3 the slow layer is set again on 1 January of the last spin-up year from
# input/precip_history.csv. Needs TIMING/spinupyears >= 2.
GwSpinupResetFLAG = 1

[WATER_BALANCE_OUTPUT]
# WaterBalanceCSVFLAG: output/water_balance/water_balance_<period>.csv, basin means of every flux
# and state [mm]; WaterBalanceMapFLAG: water_balance_maps_<period>.nc. Periods: D, M, Y (e.g. M+Y).
# ClimateCSVFLAG: daily climate.csv and climate_bands.csv (basin, non-glacier and glacier P, T,
# Tmax, Tmin); ClimateMapFLAG: climate_maps_<period>.nc. The calibration template sets them to 0
# unless [Calibration] calibration_run_diagnostics = yes.
ClimateCSVFLAG = 1
ClimateMapFLAG = 0
ClimateMapFreq = M+Y
WaterBalanceOutputFLAG = 1
WaterBalanceMapFLAG = 0
WaterBalanceMapFreq = M+Y
WaterBalanceCSVFLAG = 1
WaterBalanceCSVFreq = M+Y

[LANDUSE]

LandUse         = landuse.map
# Crop coefficient per land-use class
CropFac			= kc.tbl

[GLACIER]
# report_total_control = 1 with glacid_flag = 1 writes the daily glacvars of the glaciers in
# STATISTIC/choose_glacid_file.
report_total_control = 0
# glacier_maps = 1 writes output/glacier_maps.nc (glacier fraction, area, ice volume, ice thickness)
# on the first output day and after every annual update.
glacier_maps = 0
glactable = glacier.csv
modelid = model_ID.map
# DDFG/DDFDG: degree-day factor of clean/debris-covered ice [mm degC-1 d-1]; GlacF: share of glacier melt,
# rain and snowpack outflow that runs off [-] (the rest percolates to groundwater).
ddfg = @DDF_SNOW@ * @ICE_RATIO@
ddfdg = @DDF_SNOW@ * @ICE_RATIO@ * @DEB_RATIO@
glacf = @GLAR_F@
# Annual glacier geometry update as day,month: 30,9 = end of the northern-hemisphere mass-balance
# year; southern hemisphere e.g. 31,3. The glacier mass balance is per calendar year.
glacupdate = 30,9
glacier_tlapse_file = $TLAPSECSV
glacid_flag = 0
glacvars = GLAC_T,Rain_GLAC,Snow_GLAC,ActSnowMelt_GLAC,SnowStore_GLAC,SnowWatStore_GLAC,TotalSnowStore_GLAC,SnowR_GLAC,GlacMelt,GlacR,GlacPerc
glacretreat = 1
# Annual area change: delta_h (Huss et al., 2010), va_glacier (volume-area scaling of the whole
# glacier) or row (volume-area scaling of each glacier-table row). delta_h and va_glacier never grow
# the area; row can (k > 1, capped at a cell fraction of 1).
glacier_area_method = delta_h
# Area and, during the spin-up, ice stay at the inventory until 1 January of this year; 0 = off.
glacier_freeze_until_year = 0
# 1 = glacTable_<date>.csv, the glacier table after every annual update.
glacier_table_output = 0
# Calendar-year mass balance per glacier: csv (glacMassBalance_<year>.csv) or netcdf
# (glacier_mass_balance.nc).
glacier_mass_balance_format = csv

[SNOW]
# TCrit/TRain: lower/upper end of the rain-snow transition [degC]; SnowSC: liquid water the snowpack holds
# [fraction of the solid snow]; DDFS: snow degree-day factor [mm degC-1 d-1]; CFR: refreezing coefficient [-].
TCrit 			= @TS_SNOW@
TRain			= 2.0
SnowSC			= @SNOW_CP@
DDFS			= @DDF_SNOW@
# Melt temperature of snow and glacier melt: diurnal = mean of max(T, 0) over a sinusoidal cycle
# around the daily mean, amplitude (Tmax-Tmin)/2; mean = max(daily mean, 0).
MeltTemperature	= diurnal
# Refreezing of the snowpack liquid water: continuous = CFR x DDFS x degrees below 0 degC of the
# day; sphy = below a daily mean of 0 degC the whole liquid store refreezes (CFR not used).
Refreeze		= continuous
CFR				= @CFR@
# Gravitational snow redistribution: solid snow above SnowMaxSWE [mm w.e. over the non-glacier
# part of a cell] moves one cell down the flow direction per day (onto the glacier snowpack when
# the downstream cell is >= 99 % glacier) and leaves as snowmelt runoff at a pit on days above 0 degC.
SnowRedistFLAG	= 1
SnowMaxSWE		= 1500

[SNOW_INIT]
SnowIni			= 0
SnowWatStore 	= 0

[CLIMATE]
# Correction factors per elevation band (p_elevation_min/max, t_elevation_min/max [m]): PCF (precnetcdfinput)
# and GPCF (glacier_precnetcdfinput) multiply P [-]; TEM (tempnetcdfinput) is added to T [degC].
precnetcdf = $PRCP_FILE
precnetcdfinput =  $P_LIST,Band1
glacier_precnetcdfinput = $GP_LIST,Band1
p_elevation_min =  $PRCP_MINBAND_LIST
p_elevation_max =  $PRCP_MAXBAND_LIST

tempnetcdf = $TAIR_FILE
tempnetcdfinput  = $TEM_LIST,Band1

t_elevation_min = $TEM_MINBAND_LIST
t_elevation_max = $TEM_MAXBAND_LIST


[PGRADIENT]
# Precipitation-gradient downscaling P x exp((model DEM - forcing DEM) x PG), PG in 1/m
# (0.0002 is about +22 % per 1000 m), normalized to the daily basin precipitation.
gradient_downscale_flag = $P_GRADIENT_FLAG
p_model_minus_nc_dem =  $DEM_DIFF
gradients = $PG_LIST

[TGRADIENT]
# Temperature lapse-rate correction tlapse x (model DEM - forcing DEM) [degC m-1].
temperature_downscale_flag = $T_GRADIENT_FLAG
t_model_minus_nc_dem = $T_DEM_DIFF
tlapse = $TLAPSE

[ETREF]
# Reference evapotranspiration [mm d-1]: Hargreaves-Samani (1985) from Tmean, Tmin, Tmax and the latitude
# [degrees]; Gsc: solar constant [MJ m-2 min-1].
Lat           	= latitude.map
Gsc 			= 0.0820
TminNetcdf      = $TMIN_FILE
TmaxNetcdf      = $TMAX_FILE

[ROUTING]

flowdir			= ldd.map
# kx: recession coefficient of the linear-reservoir routing [-] (0-1).
kx				= @KX_ROUTE@

[ROUT_INIT]
# Initial routed runoff [m3/s], a number or a map.
qra_init = 0
rootrra_init = 0
rootdra_init = 0
rainra_init = 0
basera_init = 0
base1ra_init = 0
base2ra_init = 0
snowra_init = 0
snowwithglacra_init = 0
glacra_init = 0
glacnosnowra_init = 0
glacicemeltra_init = 0

[STATISTIC]

# SWE threshold(s) of the simulated snow cover [mm SWE], applied to the
# non-glacier SWE (SnowStore + SnowWatStore) of each cell: a number, or [low, high] for an interval.
snow_threshold_min = $SNOW_THRESHOLD_MIN

# SCF support written by the preprocessing: scf_bands = elevation band of every clone cell,
# scf_weights = band 1 in-basin non-glacier area, band 2 in-basin glacier area (cell-area units);
# bands_lower / bands_upper = band edges [m].
scf_bands =
scf_weights =
bands_lower =
bands_upper =
glamass_statistic_flag =
choose_glacid_file =
# Glacier mass balance of single glaciers (simu_GMB_glaciers.csv): GLAC_IDs or RGI ids as a list,
# separated by commas or spaces, or a file in the input folder with one id per line. Blank = none.
gmb_glacier_ids =

wintermonth =

[REPORTING]
# Reporting table: map, avg and timeseries outputs per variable (D daily, M monthly, Y annual,
# F end of run, MS/YS/MA/YA multi-year means, joined with +, or NONE).
RepTab          = $REPORT_TABLE

# Format of the map outputs: netcdf (one CF NetCDF per output family and period) or pcraster.
map_format = netcdf

# Time series of the fluxes in mm over the upstream area of each station (1=Y, 0=N).
mm_rep_FLAG = 0
QTOT_mm_FLAG = 1
QSNOW_mm_FLAG = 1
QROOTR_mm_FLAG = 1
QROOTD_mm_FLAG = 1
QRAIN_mm_FLAG = 1
GMelt_mm_FLAG = 1
QGLAC_mm_FLAG = 1
QBASE_mm_FLAG = 1
QBASE1_mm_FLAG = 1
QBASE2_mm_FLAG = 1
Prec_mm_FLAG = 1
ETa_mm_FLAG = 1
wbal_TSS_FLAG = 0

[ObservationUncertainty]
# Zero-penalty observation deadbands for PEST, written by the preprocessing. SCF is on the
# 0-100 scale (SCF = 25% means +/-25 percentage points); for other observations percent values
# are relative to the observed values, plain numbers are absolute.
# Defaults: SCF = 15; GMB = k x err of observation.xlsx (k = 2.58 Hugonnet, 1 Barandun or own table); runoff = 0.
