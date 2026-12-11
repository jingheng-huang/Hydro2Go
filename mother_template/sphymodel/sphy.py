# The Spatial Processes in HYdrology (SPHY) model:
# A spatially distributed hydrological model 
# Copyright (C) 2013-2019  FutureWater
# Email: sphy@futurewater.nl
#
# Authors (alphabetical order):
# P. Droogers, J. Eekhout, W. Immerzeel, S. Khanal, A. Lutz, G. Simons, W. Terink
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import sys
import os, configparser, csv
from pathlib import Path
import pandas as pd
import warnings
import pcraster as pcr
with warnings.catch_warnings():
	# pcraster/framework/frameworkBase.py contains the invalid escape "\." (SyntaxWarning on Python 3.12+)
	warnings.filterwarnings("ignore", message="invalid escape sequence", category=SyntaxWarning,
	                        module=r".*pcraster[./\\]framework[./\\]frameworkBase")
	import pcraster.framework as pcrm
import json
MODEL_DIR = Path(__file__).resolve().parent
RUNMODEL_ROOT = Path(os.environ.get("SPHY_RUNMODEL_ROOT", MODEL_DIR)).expanduser().resolve()
for import_dir in (MODEL_DIR, RUNMODEL_ROOT):
	import_dir = str(import_dir)
	if import_dir not in sys.path:
		sys.path.insert(0, import_dir)
import utilities.geo_process as geo_process
import utilities.snow_cover as snow_cover
import utilities.DTS_process as DTS_process
import utilities.post_processing as post_processing
import utilities.load_configure as load_configure
import utilities.climate_output as climate_output
import utilities.run_summary as run_summary
import utilities.map_output as map_output
from utilities.nc2map import strip_band_suffix


def _resolve_runmodel_path(value, trailing_slash=False):
	"""Resolve a cfg path relative to the Runmodel root unless it is absolute."""
	text = str(value).strip()
	if not text:
		return text
	path = Path(text).expanduser()
	if not path.is_absolute():
		path = RUNMODEL_ROOT / path
	resolved = str(path.resolve()).replace("\\", "/")
	if trailing_slash and not resolved.endswith("/"):
		resolved += "/"
	return resolved


def _normalize_runtime_paths(config):
	"""Make the relative cfg paths absolute once."""
	path_options = {
		"DIRS": {"inputdir": True, "outputdir": True},
		"CLIMATE": {"precnetcdf": False, "tempnetcdf": False},
		"ETREF": {"tminnetcdf": False, "tmaxnetcdf": False},
		"Calibration": {"observation_file": False, "report_file": False, "calibration_runpath": False},
	}
	for section, options in path_options.items():
		if not config.has_section(section):
			continue
		for option, trailing_slash in options.items():
			if config.has_option(section, option):
				value = config.get(section, option)
				if value.strip():
					config.set(section, option, _resolve_runmodel_path(value, trailing_slash=trailing_slash))


# Read the model configuration file
config = configparser.RawConfigParser()
CONFIG_FILE = Path(sys.argv[1]).expanduser()
if not CONFIG_FILE.is_absolute():
	CONFIG_FILE = Path.cwd() / CONFIG_FILE
CONFIG_FILE = CONFIG_FILE.resolve()
if not config.read(CONFIG_FILE, encoding='utf-8'):
	raise FileNotFoundError("SPHY cfg file not found: {}".format(CONFIG_FILE))
_normalize_runtime_paths(config)

#-fluxes with an optional time series in mm over the upstream area ([REPORTING] <name>_mm_FLAG)
MM_REPORT_FLUXES = ['Prec', 'ETa', 'GMelt', 'QSNOW', 'QROOTR', 'QROOTD', 'QRAIN', 'QGLAC', 'QBASE', 'QBASE1',
	'QBASE2', 'QTOT']


class sphy(pcrm.DynamicModel):
	def __init__(self):
		# Print model info
		print('The Spatial Processes in HYdrology (SPHY) model is')
		print('developed and owned by FutureWater, Wageningen, The Netherlands')
		print('Version 3.0, released June 2019')
		# *************************************************************************************************

		# [CLIMATE]
		self.demtiff = os.path.join(config.get('DIRS', 'inputdir'),  'dem.tif')

		self.tem_corfactors = strip_band_suffix(config.get('CLIMATE', 'tempnetcdfinput'))
		self.Televation_min = json.loads(config.get('CLIMATE', 't_elevation_min'))
		self.Televation_max = json.loads(config.get('CLIMATE', 't_elevation_max'))

		# [P and PGRADIENT]
		self.prcp_correction_factors = strip_band_suffix(config.get('CLIMATE', 'precnetcdfinput'))
		self.glacier_prcp_correction_factors = strip_band_suffix(config.get('CLIMATE', 'glacier_precnetcdfinput'))
		self.pgradient_flag =  config.getint('PGRADIENT', 'gradient_downscale_flag')
		self.Pelevation_min = json.loads(config.get('CLIMATE', 'p_elevation_min'))
		self.Pelevation_max = json.loads(config.get('CLIMATE', 'p_elevation_max'))
		self.prcp_gradients = config.get('PGRADIENT', 'gradients').strip()

		#-model DEM minus forcing DEM [m] for the precipitation gradient
		self.p_dem_diff = os.path.join(config.get('DIRS', 'inputdir'), config.get('PGRADIENT', 'p_model_minus_nc_dem'))

		# [TGRADIENT]
		self.tgradient_flag = config.getint('TGRADIENT', 'temperature_downscale_flag')
		self.temp_lapse_rate = config.get('TGRADIENT', 'tlapse').strip()
		self.t_dem_diff = os.path.join(config.get('DIRS', 'inputdir'), config.get('TGRADIENT', 't_model_minus_nc_dem'))

		#  [GLACIER]
		self.report_control = config.getint('GLACIER', 'report_total_control')

		# *************************************************************************************************
		#-Missing value definition
		self.MV= -9999
		# Read the modules to be used
		self.GlacFLAG = config.getint('MODULES','GlacFLAG')
		self.config = config
		#-Format of every map output ([REPORTING] map_format: netcdf or pcraster)
		map_output.init(self, config)
		self.ClimateCSVFLAG = config.getint('WATER_BALANCE_OUTPUT', 'ClimateCSVFLAG')
		climate_output.init_maps(self, config)
		self.WaterBalanceOutputFLAG = config.getint('WATER_BALANCE_OUTPUT', 'WaterBalanceOutputFLAG')
		# import the required modules
		import datetime, calendar, ET, rootzone, subzone
		import utilities.reporting as reporting
		import utilities.timecalc as timecalc
		import utilities.nc2map as nc2map
		from math import pi

		#-standard python modules
		self.datetime = datetime
		self.calendar = calendar
		self.pi = pi
		#-FW defined modules
		self.reporting = reporting
		self.timecalc = timecalc
		self.nc2map = nc2map
		self.ET = ET
		self.rootzone = rootzone
		self.subzone = subzone
		del datetime, calendar, pi, reporting, timecalc, ET, rootzone, subzone
		#-Water-balance outputs
		import modules.water_balance_output
		self.water_balance_output = modules.water_balance_output
		del modules.water_balance_output
		if self.WaterBalanceOutputFLAG == 1:
			self.water_balance_output.init(self, config)

		#-read the input and output directories from the configuration file
		self.inpath = config.get('DIRS', 'inputdir')
		self.inpath = os.path.join(self.inpath, '')
		self.outpath = config.get('DIRS', 'outputdir')
		self.outpath = os.path.join(self.outpath, '')
		#-remove the diagnostics of a previous run: they are only written when their conditions hold
		for filename in ['precipitation_gradient_report.txt', 'groundwater_spinup_check.csv',
				'snow_spinup_check.csv', 'run_summary.json']:
			DTS_process.remove_file_or_directory(os.path.join(self.outpath, filename ))
		climate_output.remove_outputs(self.outpath)
		post_processing.remove_previous_outputs(self.outpath)
		#-set the timing criteria
		sy = config.getint('TIMING', 'startyear')
		sm = config.getint('TIMING', 'startmonth')
		sd = config.getint('TIMING', 'startday')
		ey = config.getint('TIMING', 'endyear')
		em = config.getint('TIMING', 'endmonth')
		ed = config.getint('TIMING', 'endday')
		self.startdate = self.datetime.datetime(sy,sm,sd)
		self.enddate = self.datetime.datetime(ey,em,ed)
		self.dateAfterUpdate = self.startdate - self.datetime.timedelta(days=1)  #-only required for glacier retreat (create dummy value here to introduce the variable)

		#-set date input for reporting
		self.startYear = sy
		self.endYear = ey
		self.spinUpYears = config.getint('TIMING', 'spinupyears')
		self.simYears = self.endYear - self.startYear - self.spinUpYears + 1
		#-Outputs (maps, time series, CSV diagnostics) start after the spin-up years.
		self.outputStartYear = self.startYear + self.spinUpYears
		if self.simYears < 1:
			raise ValueError('TIMING/spinupyears leaves no output years before endyear.')

		#-read name of reporting table
		self.RepTab = config.get('REPORTING','RepTab')
		#-set the option to calculate the fluxes in mm for the upstream area
		self.mm_rep_FLAG = config.getint('REPORTING','mm_rep_FLAG')

		#-set the option to calculate the fluxes per component in mm for the upstream area
		for i in MM_REPORT_FLUXES:
			var = i + '_mm_FLAG'
			setattr(self, var, config.getint('REPORTING', var))

		#-set the option to calculate the timeseries of the water balance
		self.wbal_TSS_FLAG = config.getint('REPORTING','wbal_TSS_FLAG')

		#-setting clone map
		self.clonefile = os.path.join(self.inpath, config.get('GENERAL','mask'))
		pcr.setclone(self.clonefile)
		self.clone = pcr.ifthen(pcr.readmap(self.clonefile), pcr.boolean(1))

		self.cellArea = pcr.cellvalue(pcr.cellarea(),1)[0]
		#-Basin-fraction weighting of boundary cells ([GENERAL] basin_fraction): states and fluxes are mm
		# over the in-basin part of a cell; aggregation and routing use CellAreaEff = cell area x F.
		self.BasinFrac, self.BasinFracActive, self.BasinFrac_np = load_configure.read_basin_fraction(self, pcr, config)
		if self.BasinFracActive:
			self.CellAreaEff = pcr.cellarea() * self.BasinFrac
			raw_km2 = pcr.cellvalue(pcr.maptotal(pcr.ifthen(self.clone, pcr.cellarea())), 1)[0] / 1e6
			eff_km2 = pcr.cellvalue(pcr.maptotal(self.CellAreaEff), 1)[0] / 1e6
			print('Basin-fraction weighting on: model area raw {:.1f} km2, effective (f-weighted) {:.1f} km2 ({:+.2%}).'.format(
				raw_km2, eff_km2, eff_km2 / raw_km2 - 1 if raw_km2 > 0 else 0.0))
		else:
			self.CellAreaEff = pcr.cellarea()

		#-read general maps
		self.DEM = pcr.readmap(self.inpath + config.get('GENERAL','dem'))
		snow_cover.init_scf_statistics(self, config)
		self.Slope = pcr.readmap(self.inpath + config.get('GENERAL','Slope'))
		self.Locations = pcr.readmap(self.inpath + config.get('GENERAL','locations'))
		self.Locations = pcr.nominal(self.Locations)

		#-read soil calibration fractions
		self.RootFieldFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'RootFieldFrac')
		self.RootSatFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'RootSatFrac')
		self.RootDryFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'RootDryFrac')
		self.RootWiltFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'RootWiltFrac')
		self.RootKsatFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'RootKsatFrac')

		self.SubKsatFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'SubKsatFrac')
		self.SubFieldFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'SubFieldFrac')
		self.SubSatFrac = load_configure.read_map_or_float(self, pcr, config, 'SOIL_CAL', 'SubSatFrac')

		#-read soil maps
		self.RootFieldMap = pcr.readmap(self.inpath + config.get('SOIL','RootFieldMap')) * self.RootFieldFrac
		self.RootSatMap = pcr.readmap(self.inpath + config.get('SOIL','RootSatMap')) * self.RootSatFrac
		self.RootDryMap = pcr.readmap(self.inpath + config.get('SOIL','RootDryMap')) * self.RootDryFrac
		self.RootWiltMap = pcr.readmap(self.inpath + config.get('SOIL','RootWiltMap')) * self.RootWiltFrac
		self.RootKsat = pcr.readmap(self.inpath + config.get('SOIL','RootKsat')) * self.RootKsatFrac
		self.SubSatMap = pcr.readmap(self.inpath + config.get('SOIL','SubSatMap')) * self.SubSatFrac
		self.SubFieldMap = pcr.readmap(self.inpath + config.get('SOIL','SubFieldMap')) * self.SubFieldFrac
		self.SubKsat = pcr.readmap(self.inpath + config.get('SOIL','SubKsat')) * self.SubKsatFrac
		self.RootDrainVel = self.RootKsat * self.Slope

		#-keep the soil water contents within physically plausible bounds and order
		self.RootFieldMap, self.RootSatMap, self.RootDryMap, self.RootWiltMap, self.SubSatMap, self.SubFieldMap = \
			geo_process.adjust_soil_maps(self.RootFieldMap, self.RootSatMap, self.RootDryMap, self.RootWiltMap, self.SubSatMap, self.SubFieldMap)

		#-Read and set the soil parameters
		pars = ['CapRiseMax','RootDepthFlat','SubDepthFlat']
		for i in pars:
			setattr(self, i, load_configure.read_map_or_float(self, pcr, config, 'SOILPARS', i))

		#-groundwater storage as third and fourth storage layer
		import modules.groundwater
		self.groundwater = modules.groundwater
		del modules.groundwater
		self.groundwater.init(self, pcr, config)

		#-calculate soil properties
		self.RootField = self.RootFieldMap * self.RootDepthFlat
		self.RootSat = self.RootSatMap * self.RootDepthFlat
		self.RootDry = self.RootDryMap * self.RootDepthFlat
		self.RootWilt = self.RootWiltMap * self.RootDepthFlat
		self.SubSat = self.SubSatMap * self.SubDepthFlat
		self.SubField = self.SubFieldMap * self.SubDepthFlat
		self.RootTT = pcr.max((self.RootSat - self.RootField) / self.RootKsat, 0.0001)
		self.SubTT = pcr.max((self.SubSat - self.SubField) / self.SubKsat, 0.0001)

		#-read land use map and kc table
		self.LandUse = pcr.readmap(self.inpath + config.get('LANDUSE','LandUse'))
		self.kc_table = self.inpath + config.get('LANDUSE','CropFac')
		self.Kc = pcr.lookupscalar(self.kc_table, self.LandUse)
		#-land-use codes absent from the kc table get kc = 1
		kc_missing = pcr.ifthen(self.clone, pcr.ifthenelse(pcr.defined(self.Kc), pcr.scalar(0), pcr.scalar(1)))
		kc_missing_cells = int(round(pcr.cellvalue(pcr.maptotal(kc_missing), 1)[0]))
		if kc_missing_cells:
			print('Warning: {} cell(s) have land-use codes missing from {}; using kc = 1 there.'.format(
				kc_missing_cells, self.kc_table))
			self.Kc = pcr.cover(self.Kc, pcr.scalar(1))

		#-read and set glacier maps and parameters if glacier module is used
		if self.GlacFLAG:
			import modules.glacier
			self.glacier = modules.glacier
			del modules.glacier
			self.glacier.init(self, pcr, config, pd)

		#-read and set snow maps and parameters
		import modules.snow
		self.snow = modules.snow
		del modules.snow
		self.snow.init(self, pcr, config)

		#-climate forcing (NetCDF) and reference evapotranspiration (Hargreaves)
		self.nc2map.getConfigNetcdf(self, config, 'Prec', 'CLIMATE')
		self.nc2map.getConfigNetcdf(self, config, 'Temp', 'CLIMATE')
		self.Lat = pcr.readmap(self.inpath + config.get('ETREF','Lat'))
		self.nc2map.getConfigNetcdf(self, config, 'Tmin', 'ETREF')
		self.nc2map.getConfigNetcdf(self, config, 'Tmax', 'ETREF')
		self.Gsc = config.getfloat('ETREF', 'Gsc')
		import hargreaves
		self.Hargreaves = hargreaves
		del hargreaves

		#-every NetCDF forcing must cover the simulation period day by day
		self.nc2map.validate_netcdf_time_axes(self)

		#-read and set routing maps and parameters
		import modules.routing
		self.routing = modules.routing
		del modules.routing
		self.routing.init(self, pcr, config)

		#-set the global option for radians
		pcr.setglobaloption('radians')

	def output_active(self):
		"""True once the spin-up years are over and outputs should be written."""
		return self.curdate.year >= self.outputStartYear

	@staticmethod
	def mix_shares(pcr, store, rain_share, snow_share, inflow, inflow_rain_share, inflow_snow_share):
		"""Rain and snow shares of a well-mixed store after adding an inflow."""
		total = store + inflow
		new_rain = (store * rain_share + inflow * inflow_rain_share) / pcr.max(total, 1e-12)
		new_snow = (store * snow_share + inflow * inflow_snow_share) / pcr.max(total, 1e-12)
		keep = total <= 0
		return (pcr.ifthenelse(keep, rain_share, pcr.min(pcr.max(new_rain, 0), 1)),
			pcr.ifthenelse(keep, snow_share, pcr.min(pcr.max(new_snow, 0), 1)))

	#-initial section
	def initial(self):
		#-timer
		self.counter = 0
		#-initial date
		self.curdate = self.startdate

		#-initial soil properties
		#-initial rootwater content
		if not config.get('SOIL_INIT','RootWater'):
			self.RootWater = self.RootField
		else:
			self.RootWater = load_configure.read_map_or_float(self, pcr, config, 'SOIL_INIT', 'RootWater')
		#-initial water content in subsoil
		if not config.get('SOIL_INIT','SubWater'):
			self.SubWater = self.SubField
		else:
			self.SubWater = load_configure.read_map_or_float(self, pcr, config, 'SOIL_INIT', 'SubWater')
		#-Rain and snowmelt shares (0-1) of root-zone and subsoil water, each store well mixed; used to
		# split root-zone drainage into rain and snow runoff. Initial soil water counts 50/50.
		self.RootRainShare = pcr.scalar(0.5)
		self.RootSnowShare = pcr.scalar(0.5)
		self.SubRainShare = pcr.scalar(0.5)
		self.SubSnowShare = pcr.scalar(0.5)
		self.CapRiseRainShare = pcr.scalar(0.5)
		self.CapRiseSnowShare = pcr.scalar(0.5)
		#-initial capillary rise
		self.CapRise = load_configure.read_map_or_float(self, pcr, config, 'SOIL_INIT', 'CapRise')
		#-initial drainage from rootzone
		self.RootDrain = load_configure.read_map_or_float(self, pcr, config, 'SOIL_INIT', 'RootDrain')

		#-initial groundwater properties
		self.groundwater.initial(self, pcr, config)

		#-initial snow properties
		self.snow.initial(self, pcr, config)

		#-initial glacier properties
		if self.GlacFLAG:
			self.glacier.initial(self, pcr, pd)
		else:
			self.GlacFrac = pcr.scalar(0)

		if self.WaterBalanceOutputFLAG == 1:
			self.water_balance_output.initial(self, pcr)

		#-initial routed total runoff and of individual components
		self.routing.initial(self, pcr, config)

		#-time series of the fluxes in mm over the upstream area
		for i in MM_REPORT_FLUXES:
			if self.mm_rep_FLAG == 1 and getattr(self, i + '_mm_FLAG'):
				setattr(self, i + 'SubBasinTSS', pcrm.TimeoutputTimeseries(self.reporting.tss_output_prefix(self, i + 'SubBasinTSS'), self, self.Locations, noHeader=False))

		#-WATER BALANCE
		self.oldSoilWaterBalance = (self.RootWater + self.SubWater) * (1-self.GlacFrac)
		self.oldGw = self.Gw
		#-CapRise is added to the root zone at the next time step: a one-day transfer store
		self.oldCapRiseStorage = self.CapRise * (1-self.GlacFrac)
		if self.wbal_TSS_FLAG:
			self.wbalTSS = pcrm.TimeoutputTimeseries(self.reporting.tss_output_prefix(self, "wbalTSS"), self, self.Locations, noHeader=True)
			self.wbalTotTSS = pcrm.TimeoutputTimeseries(self.reporting.tss_output_prefix(self, "wbalTotTSS"), self, self.Locations, noHeader=True)
		self.waterbalanceTot = pcr.scalar(0.)

		#-read reporting options from csv file
		self.reporting.initial(self, csv, pcrm)

	def dynamic(self):
		self.counter+=1
		print(str(self.curdate.day)+'-'+str(self.curdate.month)+'-'+str(self.curdate.year)+'  t = '+str(self.counter))

		#-glacier fraction at the start of the day (the annual glacier update follows the fluxes)
		self.StartStepGlacFrac = self.GlacFrac

		#-Snow and rain fraction settings for non-glacier part of model cell
		NonGlacFrac = pcr.max(pcr.scalar(1 - self.GlacFrac), 0)
		#-rain on a snowpack (SnowFrac) enters the snowpack, rain on snow-free ground (RainFrac) the root zone
		SnowFrac = pcr.ifthenelse(self.SnowStore > 0, NonGlacFrac, 0)
		RainFrac = pcr.ifthenelse(self.SnowStore == 0, NonGlacFrac, 0)
		#-solid snow storage at the start of the day [mm over the cell]
		if self.WaterBalanceOutputFLAG == 1:
			SnowSolidOld = self.SnowStore * NonGlacFrac + (self.glacier.cell_total(self, pcr, 'SnowStore_GLAC') if self.GlacFLAG else 0)
		#-snow-free share (0-1) of the non-glacier part, used only for ET
		SnowFreeFrac = 1 - snow_cover.snow_cover_fraction_map(self, pcr, self.SnowStore + self.SnowWatStore)

		#-Read the precipitation and temperature forcing
		Precip = self.nc2map.netcdf2pcrDynamic(self, pcr, 'Prec')
		Temp = self.nc2map.netcdf2pcrDynamic(self, pcr, 'Temp' )
		#-Report Precip
		self.reporting.reporting(self, pcr, 'TotPrec', Precip)
		self.reporting.reporting(self, pcr, 'TotPrecF', Precip * (1-self.GlacFrac))
		#-Report temperature
		self.reporting.reporting(self, pcr, 'TotTair', Temp)
		#-Reference evapotranspiration (Hargreaves)
		TempMin = self.nc2map.netcdf2pcrDynamic(self, pcr, 'Tmin')
		TempMax = self.nc2map.netcdf2pcrDynamic(self, pcr, 'Tmax' )
		ETref = self.Hargreaves.Hargreaves(pcr, self.Hargreaves.extrarad(self, pcr), Temp, TempMax, TempMin)
		#-half the daily temperature range [degC] ([SNOW] MeltTemperature = diurnal)
		self.TempHalfRange = pcr.max(TempMax - TempMin, 0) / 2
		self.reporting.reporting(self, pcr, 'TotETref', ETref)
		self.reporting.reporting(self, pcr, 'TotETrefF', ETref * (1-self.GlacFrac))

		#-mm time series of the non-glacier precipitation P x (1 - glacier fraction)
		if self.mm_rep_FLAG == 1 and self.Prec_mm_FLAG == 1:
			self.PrecSubBasinTSS.sample(self.reporting.upstream_mean(self, pcr, Precip * (1-self.GlacFrac)))

		#-Snow, rain, and glacier calculations for glacier fraction of cell
		if self.GlacFLAG:
			Rain_GLAC, Snow_GLAC, ActSnowMelt_GLAC, SnowR_GLAC, GlacMelt, GlacPerc, self.GlacR, GlacIceR = self.glacier.dynamic(self, pcr, Temp, Precip)
		#-If glacier module is not used, then
		else:
			Rain_GLAC = 0
			Snow_GLAC = 0
			ActSnowMelt_GLAC = 0
			self.TotalSnowStore_GLAC = 0
			SnowR_GLAC = 0
			self.GlacR = 0
			self.GlacIceMeltR = 0
			GlacIceR = 0
			GlacMelt = 0
			GlacPerc = 0

		#-Snow and rain for the non-glacier part of the cell
		Rain, self.SnowR_noinfil, OldTotalSnowStore = self.snow.dynamic(self, pcr, Temp, Precip, Snow_GLAC, ActSnowMelt_GLAC, SnowFrac, RainFrac)
		snow_cover.update_scf_statistics(self, pcr)
		#-Report Rain
		self.reporting.reporting(self, pcr, 'TotRain', Rain)
		self.reporting.reporting(self, pcr, 'TotRainF', Rain * (1-self.GlacFrac) + Rain_GLAC)  # for entire cell
		#-water-balance precipitation: PCF-corrected on the non-glacier part, GPCF-corrected on the glacier part
		BalancePrecip = Precip * (1-self.GlacFrac) + Rain_GLAC + Snow_GLAC
		self.reporting.reporting(self, pcr, 'TotPrecWB', BalancePrecip)
		if self.ClimateCSVFLAG == 1:
			climate_output.report(self, pcr, Precip, Rain_GLAC + Snow_GLAC, Temp, TempMax, TempMin)
		if self.ClimateMapFLAG == 1:
			climate_output.report_maps(self, pcr, BalancePrecip, Temp, TempMax, TempMin)
		self.reporting.report_catchment_climate(self, pcr, Rain_GLAC + Snow_GLAC, BalancePrecip, Temp)

		#-Potential evapotranspiration
		ETpot = self.ET.ETpot(ETref, self.Kc)
		#-Report ETpot (TotETpotF: over the snow-free non-glacier part of the cell)
		self.reporting.reporting(self, pcr, 'TotETpot', ETpot)
		self.reporting.reporting(self, pcr, 'TotETpotF', ETpot * SnowFreeFrac * NonGlacFrac)

		#-Rootzone calculations
		#-capillary rise keeps the rain/snow/initial composition of the subsoil
		self.RootRainShare, self.RootSnowShare = self.mix_shares(pcr, self.RootWater,
			self.RootRainShare, self.RootSnowShare, self.CapRise, self.CapRiseRainShare, self.CapRiseSnowShare)
		self.RootWater = self.RootWater + self.CapRise
		#-Rootzone runoff and infiltration of rain and snowpack outflow [mm over the non-glacier soil]
		RootRunoff_rain, RootRunoff_snowpack, Infil_rain_local, Infil_snowpack_local = \
			self.rootzone.RootRunoff(self, pcr, RainFrac, Rain, self.SnowR_noinfil)
		Infil_local = Infil_rain_local + Infil_snowpack_local
		#-the rain share of the snowpack outflow (rain on snow) is rain, not snow
		SnowpackRainShare = self.SnowpackOutflowRainShare
		RootRunoff_snowpack_rain = RootRunoff_snowpack * SnowpackRainShare
		RootRunoff_snow = RootRunoff_snowpack - RootRunoff_snowpack_rain
		Infil_snowpack_rain_local = Infil_snowpack_local * SnowpackRainShare
		Infil_snow_local = Infil_snowpack_local - Infil_snowpack_rain_local
		#-the snowpack outflow comes from the whole non-glacier part
		SnowpackOutFrac = NonGlacFrac
		Infil_rain = Infil_rain_local * RainFrac + Infil_snowpack_rain_local * SnowpackOutFrac
		Infil_snow = Infil_snow_local * SnowpackOutFrac
		Infil = Infil_rain + Infil_snow
		Infil_rain_origin_local = Infil_rain_local + Infil_snowpack_rain_local
		#-infiltrated rain and snowmelt update the root-zone shares
		RootWaterBefore = self.RootWater
		self.RootWater = self.RootWater + Infil_local
		self.RootRainShare, self.RootSnowShare = self.mix_shares(pcr, RootWaterBefore,
			self.RootRainShare, self.RootSnowShare, Infil_local,
			pcr.ifthenelse(Infil_local > 0, Infil_rain_origin_local / pcr.max(Infil_local, 1e-12), 0),
			pcr.ifthenelse(Infil_local > 0, Infil_snow_local / pcr.max(Infil_local, 1e-12), 0))

		#-Actual evapotranspiration
		etreddry = pcr.max(pcr.min((self.RootWater - self.RootDry) / (self.RootWilt - self.RootDry), 1), 0)
		self.reporting.reporting(self, pcr, 'PlantStress', 1 - etreddry)
		#-ETact is local (mm over the non-glacier part); snow-covered ground does not evaporate
		ETact = self.ET.ETact(pcr, ETpot, self.RootWater, self.RootSat, etreddry, SnowFreeFrac, self.RootField)
		#-Report the actual evapotranspiration
		self.reporting.reporting(self, pcr, 'TotETact', ETact)
		#-Actual evapotranspiration as a cell mean [mm over the cell]
		ActETact = ETact * NonGlacFrac
		#-Report the actual evapotranspiration, corrected for the non-glacier fraction
		self.reporting.reporting(self, pcr, 'TotETactF', ActETact)
		if self.mm_rep_FLAG == 1 and self.ETa_mm_FLAG == 1:
			self.ETaSubBasinTSS.sample(self.reporting.upstream_mean(self, pcr, ActETact))
		#-Update rootwater content
		self.RootWater = pcr.max(self.RootWater - ETact, 0)

		#-Calculate drainage (potential, not yet limited to the excess above field capacity)
		temp_RootDrain = self.rootzone.RootDrainage(pcr, self.RootWater, self.RootDrain, self.RootField, self.RootSat, self.RootDrainVel, self.RootTT)
		#-Calculate percolation
		temp_rootperc = self.rootzone.RootPercolation(pcr, self.RootWater, self.SubWater, self.RootField, self.RootTT, self.SubSat)
		#-Total sum of water able to leave the soil
		RootOut = temp_RootDrain + temp_rootperc
		#-Calculate new values for drainage and percolation (to be used when RootOut > RootExcess):
		# the excess is shared in proportion to the two potentials
		newdrain, newperc = self.rootzone.CalcFrac(pcr, self.RootWater, self.RootField, temp_RootDrain, temp_rootperc)
		#-Determine whether the new values need to be used
		rootexcess = pcr.max(self.RootWater - self.RootField, 0)
		self.RootDrain = pcr.ifthenelse(RootOut > rootexcess, newdrain, temp_RootDrain)
		rootperc = pcr.ifthenelse(RootOut > rootexcess, newperc, temp_rootperc)
		#-Update the RootWater content
		self.RootWater = self.RootWater - (self.RootDrain + rootperc)

		#-Report rootzone percolation, corrected for fraction
		self.reporting.reporting(self, pcr, 'TotRootPF', rootperc * (1 - self.GlacFrac))
		#-Report rootwater content
		self.reporting.reporting(self, pcr, 'StorRootW', self.RootWater * (1-self.GlacFrac))

		#-Sub soil calculations
		self.SubRainShare, self.SubSnowShare = self.mix_shares(pcr, self.SubWater,
			self.SubRainShare, self.SubSnowShare, rootperc, self.RootRainShare, self.RootSnowShare)
		self.SubWater = self.SubWater + rootperc
		#-Capillary rise
		self.CapRise = self.subzone.CapilRise(pcr, self.SubField, self.SubWater, self.CapRiseMax, self.RootWater, self.RootSat, self.RootField)
		#-Report capillary rise, corrected for fraction
		self.reporting.reporting(self, pcr, 'TotCapRF', self.CapRise * (1-self.GlacFrac))
		#-Update sub soil water content
		self.SubWater = self.SubWater - self.CapRise
		self.CapRiseRainShare = self.SubRainShare
		self.CapRiseSnowShare = self.SubSnowShare
		#-Subsoil percolation to groundwater, as a cell mean over the non-glacier part
		subperc = self.subzone.SubPercolation(pcr, self.SubWater, self.SubField, self.SubTT)
		ActSubPerc = subperc * (1-self.GlacFrac)
		#-Report the subzone percolation, corrected for the fraction
		self.reporting.reporting(self, pcr, 'TotSubPF', ActSubPerc)
		#-Update sub soil water content
		self.SubWater = self.SubWater - subperc
		#-Report subsoil water content
		self.reporting.reporting(self, pcr, 'StorSubW', self.SubWater * (1-self.GlacFrac))

		#-Rootzone runoff; rain-on-snow outflow that does not infiltrate is rain runoff
		self.RootRR_rain = RootRunoff_rain * RainFrac + RootRunoff_snowpack_rain * SnowpackOutFrac
		self.RootRR_snow = RootRunoff_snow  * SnowpackOutFrac
		#-redistributed snow released at a pit leaves as snowmelt runoff without infiltration
		self.RootRR_snow = self.RootRR_snow + self.SnowRedistRelease
		self.RootRR = self.RootRR_rain + self.RootRR_snow
		#-Rootzone drainage
		self.RootDR = self.RootDrain * (1-self.GlacFrac)
		#-Report rootzone drainage, corrected for fraction
		self.reporting.reporting(self, pcr, 'TotRootDF', self.RootDR)
		#-Rain runoff
		self.RainR = self.RootRR_rain + self.RootDR * self.RootRainShare
		#-Report rain runoff
		self.reporting.reporting(self, pcr, 'TotRainRF', self.RainR)

		#-Snow runoff (non-glacier part; glacier runoff is reported separately)
		self.SnowR = self.RootRR_snow + self.RootDR * self.RootSnowShare
		#-Report Snow runoff
		self.reporting.reporting(self, pcr, 'TotSnowRF', self.SnowR)
		self.SnowWithGlacR = self.SnowR + SnowR_GLAC
		self.reporting.reporting(self, pcr, 'TotSnowWithGlacRF', self.SnowWithGlacR)
		#-Report infiltration
		self.reporting.reporting(self, pcr, 'Infil', Infil)
		self.reporting.reporting(self, pcr, 'Infilsnow', Infil_snow)

		#-Groundwater
		self.groundwater.dynamic(self, pcr, ActSubPerc, GlacPerc)

		#-Report Total runoff
		TotR = self.BaseR + self.RainR + self.SnowR + self.GlacR
		self.reporting.reporting(self, pcr, 'TotRF', TotR)

		#-Report Gla runoff
		self.reporting.reporting(self, pcr, 'TotGlacRF', self.GlacR)
		self.GlacNoSnowR = GlacIceR
		self.reporting.reporting(self, pcr, 'TotGlacNoSnowRF', self.GlacNoSnowR)

		#-Routing
		self.routing.dynamic(self, pcr, TotR)

		#-Glacier reporting and the annual glacier geometry update
		if self.GlacFLAG:
			self.glacier.dynamic_reporting(self, pcr, pd)

		#-Water balance
		startGlacFrac = self.StartStepGlacFrac
		startNonGlacFrac = 1 - startGlacFrac
		currentNonGlacFrac = 1 - self.GlacFrac
		soilLocalStorage = self.RootWater + self.SubWater
		currentSoilHydroStorage = soilLocalStorage * startNonGlacFrac
		currentSoilWaterBalance = soilLocalStorage * currentNonGlacFrac
		#-soil-storage change on the glacier fraction of the day's fluxes; the jump of the annual
		# glacier-area update is reported separately (dAreaChange)
		dSoil = currentSoilHydroStorage - self.oldSoilWaterBalance
		dAreaChangeSoil = currentSoilWaterBalance - currentSoilHydroStorage
		dSnow = self.TotalSnowStore - OldTotalSnowStore
		snowLocalStorage = self.SnowStore + self.SnowWatStore
		dAreaChangeSnow = snowLocalStorage * (currentNonGlacFrac - startNonGlacFrac)
		self.TotalSnowStore = self.TotalSnowStore + dAreaChangeSnow
		capRiseHydroStorage = self.CapRise * startNonGlacFrac
		capRiseStorage = self.CapRise * currentNonGlacFrac
		dCapRise = capRiseHydroStorage - self.oldCapRiseStorage
		dAreaChangeCapRise = capRiseStorage - capRiseHydroStorage
		dAreaChange = dAreaChangeSoil + dAreaChangeSnow + dAreaChangeCapRise
		dGlacier = pcr.scalar(0)
		if self.GlacFLAG:
			#-glacier ice [mm w.e. over the cell]
			iceDepth = self.glacier.cell_ice_mm(self, pcr)
			dGlacier = iceDepth - self.oldIceDepth
			self.oldIceDepth = iceDepth
		dGW = self.Gw - self.oldGw
		dS = dSoil + dGW + dSnow + dGlacier + dCapRise
		dSActual = dS + dAreaChange

		#-water balance per time step
		gw_delay_storage_change = (ActSubPerc + GlacPerc) - self.GwRecharge
		WBRunoff = TotR
		waterbalance = BalancePrecip - ActETact - WBRunoff - dS - gw_delay_storage_change
		waterbalance_with_area_change = waterbalance - dAreaChange
		self.reporting.reporting(self, pcr, 'WBInput', BalancePrecip)
		self.reporting.reporting(self, pcr, 'WBRunoff', WBRunoff)
		self.reporting.reporting(self, pcr, 'WBdSnow', dSnow)
		self.reporting.reporting(self, pcr, 'WBdSoil', dSoil)
		self.reporting.reporting(self, pcr, 'WBdGW', dGW)
		self.reporting.reporting(self, pcr, 'WBdGlacier', dGlacier)
		self.reporting.reporting(self, pcr, 'WBdCapRise', dCapRise)
		self.reporting.reporting(self, pcr, 'WBdAreaChange', dAreaChange)
		self.reporting.reporting(self, pcr, 'WBdAreaSoil', dAreaChangeSoil)
		self.reporting.reporting(self, pcr, 'WBdAreaSnow', dAreaChangeSnow)
		self.reporting.reporting(self, pcr, 'WBdAreaCapRise', dAreaChangeCapRise)
		self.reporting.reporting(self, pcr, 'WBGwDelay', gw_delay_storage_change)
		self.reporting.reporting(self, pcr, 'WBdStorage', dS)
		self.reporting.reporting(self, pcr, 'WBdStorageActual', dSActual)
		self.reporting.reporting(self, pcr, 'WBResidual', waterbalance)
		self.reporting.reporting(self, pcr, 'WBResidualWithAreaChange', waterbalance_with_area_change)
		self.reporting.reporting(self, pcr, 'wbal', waterbalance)
		if self.WaterBalanceOutputFLAG == 1:
			#-storage states of the day [mm over the cell]
			wbStates = self.water_balance_output.storages(self, pcr, self.TotalSnowStore,
				currentSoilWaterBalance, capRiseStorage,
				self.oldIceDepth if self.GlacFLAG else pcr.scalar(0))
			#-start-of-day glacier fraction, as in BalancePrecip
			RainCell = Rain * (1-startGlacFrac) + Rain_GLAC
			#-solid snowpack budget (basin mean): snowfall + snow_refreeze - snowmelt - glacier_snow_to_ice
			# = storage_change_snow_solid
			zero = pcr.scalar(0)
			glacSnowToIce = pcr.scalar(self.GlacSnowToIce) if self.GlacFLAG else zero
			snowRefreeze = self.SnowRefreezeCell + (pcr.scalar(self.GlacSnowLiquidToIce) if self.GlacFLAG else zero)
			dSnowSolid = (self.SnowStore * startNonGlacFrac
				+ (self.glacier.cell_total(self, pcr, 'SnowStore_GLAC') if self.GlacFLAG else zero) - SnowSolidOld)
			redistOut, redistIn = self.SnowRedistOut, self.SnowRedistIn
			redistGlac, redistPit = self.SnowRedistToGlacier, self.SnowRedistRelease
			self.water_balance_output.report(self, pcr, {
				'precip': BalancePrecip,
				'rain': RainCell,
				'snowfall': BalancePrecip - RainCell,
				'snowmelt': self.SnowMeltCell,
				'glacier_melt': pcr.scalar(GlacMelt),
				'et_actual': ActETact,
				'et_potential': ETpot * NonGlacFrac,
				'runoff_total': WBRunoff,
				'runoff_rain': self.RainR,
				'runoff_snow': self.SnowR,
				'runoff_glacier': pcr.scalar(self.GlacR),
				'runoff_baseflow': self.BaseR,
				'runoff_glacier_ice': pcr.scalar(self.GlacIceMeltR),
				'tws_land_change': dS + gw_delay_storage_change,
				'storage_change_total': dS,
				'storage_change_total_incl_area': dSActual,
				'storage_change_snow': dSnow,
				'storage_change_soil': dSoil,
				'storage_change_groundwater': dGW,
				'storage_change_glacier_ice': dGlacier,
				'storage_change_capillary': dCapRise,
				'storage_change_gw_delay': gw_delay_storage_change,
				'area_shift_total': dAreaChange,
				'area_shift_soil': dAreaChangeSoil,
				'area_shift_snow': dAreaChangeSnow,
				'area_shift_capillary': dAreaChangeCapRise,
				'balance_residual': waterbalance,
				'balance_residual_incl_area': waterbalance_with_area_change,
				'snow_redist_net': redistIn + redistGlac - redistOut,
				'snow_redist_out': redistOut,
				'snow_redist_in': redistIn,
				'snow_redist_to_glacier': redistGlac,
				'snow_redist_pit_release': redistPit,
				'snowmelt_nonglacier': self.SnowMeltLand,
				'snowmelt_on_glacier': pcr.scalar(self.SnowMeltGlacier),
				'snow_refreeze': snowRefreeze,
				'glacier_snow_to_ice': glacSnowToIce,
				'storage_change_snow_solid': dSnowSolid,
			}, states=wbStates)

		#-total water balance
		self.waterbalanceTot = self.waterbalanceTot + waterbalance
		#-report water balance and accumulated water balance
		if self.wbal_TSS_FLAG:
			self.wbalTSS.sample(self.reporting.upstream_mean(self, pcr, waterbalance))
			self.wbalTotTSS.sample(self.reporting.upstream_mean(self, pcr, self.waterbalanceTot))
		# set old state variables
		self.oldSoilWaterBalance = currentSoilWaterBalance
		self.oldGw = self.Gw
		self.oldCapRiseStorage = capRiseStorage
		waterbalance = None; del waterbalance; dS = None; del dS;
		#-End of water balance calculations

		#-update current date
		self.curdate = self.curdate + self.datetime.timedelta(days=1)

# END OF SPHY CLASS

SPHY = sphy()
timesteps = SPHY.timecalc.timesteps(SPHY)
RunSPHY= pcrm.DynamicFramework(SPHY,lastTimeStep= timesteps,firstTimestep= 1)
RunSPHY.run()
SPHY.nc2map.close_forcing_datasets(SPHY)
snow_cover.close_scf_statistics(SPHY)
map_output.close_all(SPHY)

#-convert the TSS outputs to CSV files
post_processing.tss_to_csv(SPHY)
#-statistics of the run
post_processing.get_results_statistics(SPHY,config)
#-time series for PEST: SIMU.OUT
post_processing.get_Model_tss_for_pest(SPHY,config)
#-PEST statistics, after SIMU.OUT exists
post_processing.write_pest_statistics(SPHY,config)
#-output/run_summary.json: period, stations, areas, flags, parameters, cfg hash and code version
run_summary.write(SPHY, config, CONFIG_FILE, MODEL_DIR)
