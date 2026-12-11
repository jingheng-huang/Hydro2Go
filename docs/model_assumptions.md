# SPHY model assumptions and calibration policy

The model assumptions and calibration rules of Hydro2Go, with their code locations, for use in method sections. Model code paths are relative to `mother_template/sphymodel/`. A built model records its code version in `Runmodel/input/build_info.json`, and every run in `output/run_summary.json` (git commit, cfg hash, parameter values).

## 1. Model process assumptions

### 1.1 Snow: no sublimation; evapotranspiration only from the snow-free share
- Location: `ET.py` `ETact`; `utilities/snow_cover.py` `snow_cover_fraction_map`; `modules/snow.py` has no sublimation term.
- Only the snow-free share of the non-glacier part of a cell evaporates: ET = snow-free share × min(ETpot × stress reduction, root-zone water). With the sub-grid relief map `input/dem_std.tif` the snow-covered share is the sub-grid snow-cover fraction of Roesch et al. (2001); without it a cell is fully covered when its local SWE (`SnowStore + SnowWatStore`) reaches the first `snow_threshold_min` value (10 mm) and snow free below.
- The snowpack loses no mass to sublimation. Winter sublimation in High Mountain Asia can reach 10–20 % of snowfall; in the model this water stays in the snowpack, and the precipitation correction factors (PCF/GPCF) and the snow degree-day factor (DDFS) partly compensate for it.
- `et_actual_mm` and `et_potential_mm` (= Kc × ETref × (1 − glacier fraction), not reduced by snow cover) of the water-balance tables are in mm over the basin area.

### 1.2 The precipitation gradient PG only redistributes, it adds no water
- Location: `utilities/nc2map.py` `_normalize_pg_precipitation`.
- Each day every cell gets the factor `exp(dz × PG)` (dz = cell elevation minus forcing-product elevation), and the result is normalised to the basin's daily precipitation volume before PCF/GPCF. PG changes only the distribution of precipitation within the basin; more water can only come from PCF (non-glacier part) and GPCF (glacier part).
- PG is fixed at 0 by default (`default_parameter.csv` row `PG1`, preprocess `[Forcing] p_gradients = [0]`). When calibrated (ticked on the website, shown as % per 100 m = 100 (exp(100 PG) − 1)) it is searched in log space from 1e-5 to 0.003 m⁻¹ (+0.1 % to +35 % per 100 m), starting at 0.0002 (+2 % per 100 m). dz is taken relative to the forcing-cell elevation, which already holds the large-scale orographic signal; the daily normalisation is basin-wide.

### 1.3 Two temperature lapse rates
- `TLAPSE` (`[TGRADIENT]`, from the preprocess cfg `[Forcing] t_lapse_rate`, default −0.0065 °C/m) downscales the forcing temperature from the forcing-product elevation to the model cell elevation (`utilities/nc2map.py`). It is fixed in `default_parameter.csv` (correlated with the temperature offset TEM, which is calibrated); set its `PARTRANS` to `none` to calibrate it between −0.009 and −0.003 °C/m.
- The glacier module converts the model cell temperature to each glacier elevation with the monthly lapse rates of `input/glacier_tlapse.csv`, written on every preprocess run from `[Glacier] glacier_tem_lapse` (12 values in °C per metre, each between −0.012 and 0; `src/funcs/mother_file_process.py` `write_glacier_tlapse_csv`).
- The two are independent: TLAPSE does not change the temperature distribution within the glaciers.
- Reference elevation: `t_model_minus_nc_dem_diff.tif` = model DEM − forcing-product elevation, the product elevation averaged onto the forcing grid and resampled to the model grid with the method of the temperature forcing (`tem_resample_meth`); precipitation uses `prcp_resample_meth` (`src/main.py` `_write_downscale_dem_diff_maps`).

### 1.4 Glacier geometry is updated once a year
- Location: `modules/glacier.py`, every 30 September (`[GLACIER] glacupdate = 30,9`, day,month; for a southern-hemisphere basin use the end of the local ablation season, for example `31,3`). The glacier mass balance (`glacMassBalance_<year>.csv`) is always per calendar year.
- All snow on the glacier turns into ice at the update (no firn layer).
- Area change (`GLACIER_AREA_METHOD` → `[GLACIER] glacier_area_method`, default `delta_h`; `modules/glacier_area.py`). `delta_h` and `va_glacier` never grow the area: glaciers that gain ice do not expand. `row` can (k > 1, capped at a cell fraction of 1).
  - `delta_h` (Huss et al. 2010; Huss and Hock 2015): the net loss of a glacier is spread over its rows with `Δh = (h+a)^γ + b(h+a) + c`, h = (z_max − z)/(z_max − z_min) (0 at the top, 1 at the terminus), with coefficients for small (< 5 km²), medium (5–20 km²) and large (> 20 km²) glaciers. This moves ice between the rows of a glacier and is not an ice-flow simulation. A row whose thickness reaches 0, or that ran out of ice during the year, loses its area. In a net gain the rows thicken by the same amount.
  - `va_glacier`: whole glacier, `A_t = min(A_{t−1}, A_ref (V_t/V_ref)^(1/1.375))` (Bahr et al. 1997); the area is taken from the lowest rows and their ice goes to the remaining rows.
  - `row` (the SPHY scheme): for glaciers with a net loss, cells that gained ice hand their accumulation to the ablating cells in proportion to their ice volume; `k = (V1/V0)^(1/1.375)` per row of the glacier table, applied only to ablating rows.
  - At coarse resolution a glacier has few rows, so its area falls in blocks; use the results for basin totals rather than for the retreat of a single glacier.
- Geometry freeze (`GLACIER_FREEZE_UNTIL_YEAR` → `[GLACIER] glacier_freeze_until_year`, default 0 = off): the area stays at the inventory until 1 January of that year, and through the spin-up the ice is reset to the inventory on every update day (this reset is not in the spin-up water balance). Melt, runoff and recharge are simulated throughout.
- The sum of `FRAC_GLAC` of the glacier rows of one cell does not exceed 1: a cell above 1 has its row areas scaled down to 1, with the ice thickness raised so that each row's ice volume is conserved (`limit_cell_glacier_fraction`).
- Rows per surface type (`src/glacier/glacier_table.py` `aggregate_glacier_cells`): `glacier.csv` has one row per (model cell, glacier, DEBRIS), DEBRIS 0 = clean ice and 1 = debris-covered; `GLAC_H`, `ICE_DEPTH` (m w.e.) and `FRAC_GLAC` come from that row's own glacier pixels.

### 1.5 Snow redistribution
- Location: `[SNOW] SnowRedistFLAG = 1`, `SnowMaxSWE = 1500` mm w.e. (from the preprocess cfg `[Snow] snow_redistribution` and `snow_max_swe`); `modules/snow.py` (`RedistributeSnow`, `SnowToOwnGlacier`), `modules/glacier.py` `add_snow`. `SnowMaxSWE` caps the local SWE of the non-glacier part, not the cell mean and not the glacier snow; it is not calibrated.
- Every day solid snow above `SnowMaxSWE` leaves the cell to the next cell down the flow direction. This prevents permanent snow accumulation in high cells. Destinations (computed as cell means, so mass is conserved):
  - downstream non-glacier fraction > 0.01: the non-glacier snowpack of the downstream cell;
  - downstream non-glacier fraction ≤ 0.01: the glacier snowpack of the downstream cell, shared among its glacier rows; it melts with the glacier snow parameters and turns into ice at the annual update (comparable to avalanche feeding);
  - pits such as the outlet: the excess leaves the basin as snowmelt runoff (`runoff_snow_mm`) on days with air temperature above 0 °C, and stays in the cell on colder days.
- A cell with a non-glacier fraction ≤ 0.01 keeps no non-glacier snowpack: its local solid snow moves to the cell's own glacier snowpack every day. This holds whenever the glacier module is on.
- `SnowRedistFLAG = 0`: no redistribution and no pit release.
- With basin-fraction weighting (§1.22) the volume is moved, and snow is only sent to a downstream cell with f > 1e-6.
- Only solid snow is moved; liquid water stays in the source cell. The water-balance tables report `snow_redist_out_mm`, `snow_redist_in_mm`, `snow_redist_to_glacier_mm` and `snow_redist_pit_release_mm` (out = in + to_glacier + pit release).
- Snow starts from `SnowIni = 0`, so cells above the snowline fill towards `SnowMaxSWE` over the first years. `output/snow_spinup_check.csv` lists the snow storage of each spin-up year, and a warning is printed when the lowest storage of the last spin-up year exceeds that of the year before by more than 50 mm or 20 % (`SNOW_SPINUP_MAX_GROWTH_MM`, `SNOW_SPINUP_MAX_GROWTH_FRAC`). The annual minimum is the perennial store that survives the melt season.

### 1.6 Melt temperature of snow and glacier (`[SNOW] MeltTemperature`)
- Location: `utilities/melt_temperature.py` `positive_degrees`, used by `modules/snow.py` and `modules/glacier.py`; the half daily range (Tmax − Tmin)/2 comes from the `[ETREF]` Tmin/Tmax forcing (`TminNetcdf`, `TmaxNetcdf`). Set from the preprocess cfg `[Snow] snow_melt_temperature`.
- `diurnal` (default): melt = DDF × the daily mean of max(T(t), 0) for a sinusoidal daily cycle around the mean T with amplitude A = half range: (T·θ + A·sin θ)/π with θ = arccos(−T/A). It equals max(T, 0) when Tmin ≥ 0 °C and 0 when Tmax ≤ 0 °C, so days with a mean below 0 °C but a positive afternoon also melt. Glacier rows use their lapse-rate temperature with the half range of their cell. No new parameter.
- `mean`: melt = DDF × max(T, 0) with the daily mean T.
- Rain-snow partitioning keeps the daily mean.

### 1.7 Glacier: snow melts first, the remaining degree-days melt ice
- Daily on a glacier row: meltable snow = snow left from the day before + today's snowfall; snowmelt = min(meltable snow, DDFS × degree-days); once the day's melt has removed the snowpack, ice melt = DDFG (DDFDG on debris) × (degree-days − snowmelt / DDFS) (`modules/glacier.py`). Liquid water that refreezes the same day forms new snow but, with `Refreeze = continuous`, does not stop that ice melt.

### 1.8 Continuous refreezing of the snowpack liquid water (`[SNOW] Refreeze`, `CFR`)
- Location: `modules/snow.py` (`FreezeDegrees`, `ContinuousRefreeze`), `modules/glacier.py`, `utilities/melt_temperature.py` `negative_degrees`. Set from the preprocess cfg `[Snow] snow_refreeze` (default `continuous`); `CFR` is the parameter-table row `cfr` (fixed at 0.05, range 0.001–0.1; HBV-light default, Seibert and Vis 2012).
- Every day, on the non-glacier and the glacier snowpack: (1) melt as in §1.6 and §1.7; (2) melt and rain on the snowpack join the liquid store; (3) refreeze = CFR × DDFS × the degrees below 0 °C of the day, at most the liquid water present; the degrees below 0 °C are the negative part of the same daily cycle as the melt; the refrozen water becomes snow; (4) the liquid store holds up to SnowSC × the solid snow, the rest is the snowpack outflow, split into rain and snowmelt as in §1.10. Outflow and refreezing change continuously with temperature, with no switch at 0 °C.
- `snow_refreeze = sphy` keeps the original SPHY scheme: below a daily mean of 0 °C the whole liquid store refreezes and that day's melt runs off (`CFR` is not used).

### 1.9 Non-glacier snow: today's snowfall melts first
- Location: `modules/snow.py`; `rootzone.py` `RootRunoff`.
- As on glaciers: meltable snow = snow left from the day before + today's snowfall; snowmelt = min(meltable snow, DDFS × degree-days).
- Rain keeps the start-of-day split: rain on a snowpack enters its liquid store, rain on bare ground goes to the root zone (§1.10). The snowpack outflow reaches the soil on the whole non-glacier part; where it meets rain on bare ground, both share the infiltration capacity and the free space of the root zone in proportion to their amounts.

### 1.10 Rain on snow counts as rain runoff
- Location: `modules/snow.py` `SnowWatRainSplit`; root-zone split in `sphy.py`.
- Rain on an existing snowpack mixes with meltwater in the snowpack's liquid store; the snowpack outflow is split by the rain share of that store: the rain part counts as rain runoff (`RainR`, `runoff_rain_mm`), the rest as snowmelt. Refrozen liquid water (§1.8) becomes snow, its rain part too. On glaciers all runoff counts as glacier runoff (`GlacR`).
- This only changes the attribution to runoff components; total runoff and the water balance are unchanged.

### 1.11 Snowmelt is a gross melt; solid snow budget
- Location: `modules/snow.py`, `modules/glacier.py`, `modules/water_balance_output.py`.
- `snowmelt_mm` is the gross melt of the solid snow stores: `snowmelt_nonglacier_mm` + `snowmelt_on_glacier_mm` (snow on the glacier part, not ice melt, which is `glacier_melt_mm`) + `snow_redist_pit_release_mm`. Refrozen liquid water (`snow_refreeze_mm`) melts again later, so `snowmelt_mm` can exceed `snowfall_mm`.
- `storage_change_snow_mm` is the change of the whole snow storage (solid + liquid, non-glacier and glacier snowpack), `storage_change_snow_solid_mm` that of the solid part. At the annual glacier update the glacier snowpack becomes ice (`glacier_snow_to_ice_mm`).
- Budget (basin means): `snowfall + snow_refreeze − snowmelt − glacier_snow_to_ice = storage_change_snow_solid`.

### 1.12 Groundwater spin-up check
- Location: `modules/groundwater.py`, output `output/groundwater_spinup_check.csv`.
- Two groundwater layers: a fast layer (`alphaGw1`) and a slow layer (`alphaGw2`); `SplitGW` sends a fraction of the recharge to the slow layer. After the first spin-up year (the first two when `spinupyears` ≥ 4) the stores are set to the steady state of the mean percolation of those years (`spinup_reset`, `[GROUNDW_INIT] GwSpinupResetFLAG = 1`); the remaining spin-up years rebuild the seasonal cycle, so at least 2 spin-up years are needed.
- Slow-layer initialisation: with 3 or more spin-up years, `spinup_reset_slow` sets the slow layer (Base2R, Gw2) on 1 January of the last spin-up year from the recharge history. Its baseflow is an exponential filter of the recharge, applied year by year from the first year of `input/precip_history.csv` (1951 with the default ERA5-Land file): before the spin-up the recharge is estimated as SplitGW × (spin-up percolation / spin-up precipitation) × that year's basin precipitation of `input/precip_history.csv` (written by the preprocessing, `write_precip_history`: every year of the forcing file, i.e. the whole record for ERA5-Land and uploads, the `forcing_cut` years for Earth Engine products and CHELSA); during the spin-up the simulated percolation is used. Gw2 = Base2R / (1 − exp(−alphaGw2)). The fast layer and the recharge-delay store keep their state. Without the history file the slow layer is set to the equilibrium of the mean spin-up percolation. The percolation includes glacier percolation, so the recharge of colder decades before the spin-up is slightly overestimated in strongly glacierised basins.
- Check: in steady state the annual baseflow equals the annual recharge. The baseflow of the last spin-up year is compared with that year's recharge and with the mean spin-up recharge; a warning is printed when it is more than 10 % away from both (`GW_SPINUP_BALANCE_TOLERANCE`). A particularly dry or wet last spin-up year can mask the drift of the slow stores.
- Recession ranges (`default_parameter.csv`): `alphaGw1` 1/60 to 1 d⁻¹ (e-folding time 1–60 d), `alphaGw2` 0.0005 to 1/60 d⁻¹ (60–2000 d), both in log space; the bounds meet at 60 d, so the fast layer is never slower than the slow one. Runoff hardly distinguishes very slow `alphaGw2` values.
- The recharge delay `deltaGw` is fixed at 1 d: an exponential delay is a linear store in series with the groundwater layers and cannot be told apart from them by discharge.

### 1.13 Groundwater level (GWL output)
- Location: `modules/groundwater.py`; reporting-table row `GWL`.
- GWL = −((RootDepthFlat + SubDepthFlat + GwDepth)/1000 − H_gw) m, with H_gw = (Gw1 + Gw2)/(1000 × YieldGw), a negative depth below the surface implied by the groundwater storage. Diagnostic only: it does not feed the water balance, and its absolute value depends on the initial storages, the column depth and YieldGw. Compare level anomalies with well data, not levels.

### 1.14 Crop coefficient Kc
- Location: `fixed_csv/kc.tbl` (GlobCover 2009 class → Kc); `ETpot = ETref × Kc` in `ET.py`, applied only to the snow-free share of the non-glacier part (§1.1) and limited by soil-moisture stress.
- Values follow FAO-56: bare areas (200) and the non-glacier part of permanent snow and ice (220) 0.2 (Kc_min); sparse vegetation (150) 0.3 and herbaceous (140) 0.5 (FAO-56 Eq. 98 with cover 0.1 / 0.3); water bodies (210) 1.05; forests and croplands 1.0; shrubland (130) 0.7. The other classes (mixed 110–120 = 0.7/0.4, wetlands 160–180 = 0.6, urban 190 = 1.0) are interpolated between neighbouring classes; check them in basins where they cover a large area.
- ESA CCI LC and C3S LC (`kc_esacci_lc.tbl`), ESA WorldCover (`kc_worldcover.tbl`) and CGLS-LC100 (`kc_cgls_lc100.tbl`) give each class the GlobCover value of the class with the same meaning (a CCI subclass that of its parent):

  | Classes | GlobCover class | Kc |
  | --- | --- | --- |
  | CCI 10-12 / 20 / 30 / 40 cropland and mosaics | 14 / 11 / 20 / 30 | 1.0 |
  | CCI 50-90 forests | 40-100 | 1.0 |
  | CCI 100 / 110 mosaics | 110 / 120 | 0.7 / 0.4 |
  | CCI 120-122 shrubland | 130 | 0.7 |
  | CCI 130 grassland, 140 lichens and mosses | 140 | 0.5 |
  | CCI 150-153 sparse vegetation | 150 | 0.3 |
  | CCI 160-180 flooded vegetation | 160-180 | 0.6 |
  | CCI 190 urban / 200-202 bare / 210 water / 220 snow and ice | 190 / 200 / 210 / 220 | 1.0 / 0.2 / 1.05 / 0.2 |
  | WorldCover / CGLS 10, 111-126 tree cover | 40-100 | 1.0 |
  | WorldCover / CGLS 20 shrubland | 130 | 0.7 |
  | WorldCover / CGLS 30 grassland, 100 moss and lichen | 140 | 0.5 |
  | WorldCover / CGLS 40 cropland, 50 built-up | 11, 14 / 190 | 1.0 |
  | WorldCover / CGLS 60 bare or sparse vegetation | 200 | 0.2 |
  | WorldCover / CGLS 70 snow and ice | 220 | 0.2 |
  | WorldCover / CGLS 80 water, CGLS 200 sea | 210 | 1.05 |
  | WorldCover / CGLS 90 wetland, WorldCover 95 mangroves | 180 / 170 | 0.6 |
 The preprocessing stops when the land-cover map holds a class without a value in the table of its product.

### 1.15 Glacier contribution and ice-only output
- Location: `modules/glacier.py`, `sphy.py`; reporting `fixed_csv/reporting_for_run.csv` (`GIceTot`); `modules/water_balance_output.py` (`runoff_glacier_ice_mm`).
- The glacier contribution is the glacier-area runoff GlacR = GlacF × (ice melt + glacier snowmelt + rain on the glacier). The (1 − GlacF) share percolates to groundwater and leaves as baseflow (`runoff_baseflow_mm`).
- Ice only: the routed series `GIceTotDTS.csv` = GlacF × ice melt, written with the run-mode reporting table (`Runmodel/standard_global.cfg`) and the calibration table `reporting_for_cali.csv`. The water-balance column `runoff_glacier_ice_mm` is the same quantity as a basin mean and part of `runoff_glacier_mm`.
- Order: GIceTot ≤ GNoSnTot (ice melt + rain on snow-free ice) ≤ GTot (all glacier runoff). Papers should state which definition is reported.

### 1.16 Root zone: drainage and percolation share the excess above field capacity
- Location: `rootzone.py` `RootDrainage`, `RootPercolation`; `sphy.py`.
- Daily potentials: lateral drainage from Ksat × slope, percolation = excess × (1 − exp(−1/TT)), at most the free space of the subsoil. Where together they exceed the excess above field capacity, both are scaled by excess / (drainage + percolation), so the excess is shared in their ratio.

### 1.17 Wet stress of the evapotranspiration is continuous
- Location: `ET.py` `ETredWet`, `ETact` (`ROOT_WET_FILL = 0.75`).
- ET = min(ETpot × dry reduction × wet reduction, root water). The wet reduction (oxygen shortage, Feddes et al. 1978) is 1 up to field capacity + 0.75 × (saturation − field capacity) and falls linearly to 0 at saturation. 0.75 is the Feddes point h2 = −25 cm of a loam (van Genuchten parameters of Carsel and Parrish 1988). A continuous reduction keeps the model differentiable for PEST.

### 1.18 Routing
- Location: `modules/routing.py`. Runoff is accumulated to the outlet with `accuflux` and lagged with a single linear reservoir `Q_t = (1 − kx)·Q_acc + kx·Q_{t−1}`. `kx` (0.01–0.99) represents both hillslope and channel travel time; there is no wave celerity or channel length.

### 1.19 Gaps in the ice-thickness data
- Location: `src/glacier/create_glacier_file.py`. Glacier pixels without an ice-thickness value are filled from the surrounding valid pixels with `gdal.FillNodata` (inverse-distance weighting, search radius 100 pixels). `input/glacier_ice_thickness_fill.json` records the filled share; a warning is printed above 10 %.

### 1.20 Coverage of the Hugonnet mass-balance observation
- Location: `Basin_delineator/delineator/local_glacier_gmb.py`. A glacier without a record in a required period is dropped; a warning is printed when the dropped share of the glacier area exceeds 5 %, and the observation is refused above `GMB_MAX_DROPPED_AREA_FRACTION` (default 25 %).

### 1.21 Retained degrees of freedom
- PCF, GPCF and TEM are free parameters in every elevation band (GPCF = PCF is not imposed); PG and TLAPSE are fixed by default. Papers should report the identifiability of these parameters.
- `TCrit = 0` and `TRain = 2` °C are fixed.
- The snowpack liquid-water holding capacity `SnowSC = 0.1` is fixed (HBV's CWH, Seibert 2005); runoff hardly responds to it.

### 1.22 Area weighting: boundary cells count with their in-basin fraction
- Location: `src/funcs/basin_fraction.py`; `src/main.py` `create_basin_fraction`; in the model `utilities/load_configure.py` `read_basin_fraction`, `utilities/reporting.py`, `modules/routing.py`, `modules/glacier.py`; `src/glacier/create_glacier_file.py`; `Basin_delineator/delineator/local_glacier_gmb.py` `select_rgi_by_glacier_csv`.
- Definition: f = area(cell ∩ P) / area(cell), where P is the union of all basin polygons of the model in the model projection, by exact vector intersection. Interior cells have f = 1, boundary cells 0 < f < 1.
- Reason: counting whole cells overstates the basin area, increasingly with the cell size; with f the model area matches the polygon area.
- Switch: `BASIN_FRACTION_WEIGHTING` in `hydromodel_config.py` → `[General] basin_fraction_weighting = yes | no` in the preprocess cfg (default yes) → `[GENERAL] basin_fraction = basin_fraction.map` in the model cfg (blank = every cell counts whole).
- States and fluxes remain mm over the in-basin part of the cell; aggregation and routing use f × cell area: outlet discharge and upstream areas, basin means of the water-balance and climate tables, snow-redistribution volumes, glacier areas and GMB weights, and the SCF support (§2.1).
- Glaciers are clipped to P on the glacier grid by pixel centre. `FRAC_GLAC` is a fraction of the in-basin part of the cell and `BASIN_FRAC` holds f, so the glacier area of a row is `FRAC_GLAC × BASIN_FRAC × cell area`; the Hugonnet weight of a glacier is the same area. The model stops when `glacier.csv` and the weighting setting do not match.
- Glaciers outside the clone: glacier pixels inside P whose model cell is not in the clone do not enter the model (reported as `dropped_in_basin_area_km2` in `input/glacier_clip_summary.json`, a warning above 1 %); clone cover removes this gap for independent basins.
- Limitation: in a nested model a cell that crosses a sub-basin boundary belongs wholly to the sub-catchment its flow direction assigns it to; the sub-station area error is reported (warning above 5 %), not corrected.
- Clone cover (`CLONE_COVER_POLYGON`, `src/funcs/clone_cover.py`, default on; only for one basin polygon and weighting on): after the IHU quality check every cell with a positive overlap with P that is not in the clone is added, attached from the clone outwards with a flow direction to a neighbour already in the model. The neighbour is, in order: the cell the polygon part drains to on the 250 m IHU network, another cell that network drains to, or the neighbour sharing the longest edge with the polygon part. No loop forms and no existing direction, pit or station changes. A detached part of P is connected along the shortest path of neighbouring cells; path cells outside P become bridge cells with f = 1e-5 (`BRIDGE_FRACTION`), and a warning names them. The checks of the new network (no loop, stations unchanged, catchments only grow, weighted area equals the area of P) are assertions that stop the build. An added cell is mostly outside the basin while its elevation, soil and forcing describe the whole cell, as for every boundary cell; the `clone_cover` block of `input/flow_direction_quality.json` lists f and elevation of each added cell.

### 1.23 Preprocessing and consistency rules
- Elevation bands: edges are kept at 2 decimals, with the outermost edges rounded outward, so every cell lies inside a band (`src/funcs/elevation_bands.py`). Cells outside every band take the PCF, TEM and PG of the nearest band cell (`utilities/nc2map.py`).
- DEM-difference maps: nodata cells inside the model take the value of the nearest valid cell, so the lapse-rate and PG corrections never see −9999 m (`utilities/nc2map.py` `_read_dem_diff`).
- Forcing: the model forcing files are uncompressed NetCDF-3 written one year at a time (classic format up to 2 GiB, otherwise CDF-5; `src/forcing/convert_nc.py` `forcing_nc_format`). Every model day is matched to the forcing by its calendar date (`utilities/nc2map.py` `_forcing_time_index`). The preflight checks the basin against the forcing cell edges; a basin closer than the 0.3° cut buffer to the grid edge gets a warning (`Basin_delineator/delineator/preflight.py`).
- Model years: `ys` = first observation year − `spinupyears`, `ye` = last observation year; a GMB period `2015-2020` ends on 31 December 2019. A forced `ys` or `ye` is never moved; the build stops when it leaves an observation uncovered (`Basin_delineator/delineator/prepare_SPHYpreprocessCFG.py`). `forcing_cut` blank = [`ys`, last whole year of the forcing record], `model` = [`ys`, `ye`], or an explicit range; the model runs `ys`..`ye`.
- Automatic window (`automatic_window_limits`): per outlet with calibrated runoff the years from the first to the last year with a valid discharge value; over the outlets of a model their overlap, or their union when they do not overlap; intersected with the MODIS years when SCF is calibrated and with `GMB_START_YEAR`–`GMB_END_YEAR − 1` when GMB is calibrated. GMB uses every period overlapping the window and the model years are extended to cover it.
- Reused stages: `prepare_glacier = no` and `prepare_forcing = no` reuse products only when their files and manifests exist and match the cfg; a difference is an error (`src/main.py` `check_reused_glacier_manifest`, `check_reused_forcing`). The preprocess cfg is validated against the template (`src/funcs/load_configure.py` `validate_cfg`).
- Static maps: DEM and soil maps are resampled with `average` (a cell holds the mean of its source pixels), land use with `mode` (the area-dominant class; minority classes disappear in coarse cells).
- GMB observation and `glacier.csv` must match: the preprocessing stops when the observed GMB was built from a different `glacier.csv` (SHA-256 in the GMB manifest, or observed glacier IDs missing from it) while GMB is calibrated, and warns otherwise; rebuild the observations with `build_hydromodel.py --skip-scf` (`src/funcs/mother_file_process.py`).
- Station IDs are 1..N in basin order and map one-to-one onto the outlets; a basin without an outlet or two basins snapping to the same outlet cell stop the build; the IHU routing also stops when the exported flow network does not reproduce every station's catchment (`src/funcs/ihu_routing.py`).
- Glacier-free basins build normally: empty `glacier.csv`, `GlacFLAG = 0`, no GMB observation, glacier parameters fixed. Glaciers without a debris polygon are clean ice.

## 2. Consistency between observation and simulation

### 2.1 SCF
- Location: `src/funcs/scf_support.py` (preprocess stage `create_scf_support`); `Basin_delineator/delineator/modis_pixels.py` (MODIS grid, pixel zones, cache); `Basin_delineator/delineator/gee_stats.py` `fetch_monthly_pixel_counts`; simulation in `utilities/snow_cover.py`.
- Support: both sides use the in-basin non-glacier area of each model cell. The observation takes the MODIS pixels in P outside the glacier outlines; the simulation weights each cell by w_land = f · (1 − g0), with g0 = Σ `FRAC_GLAC` of the cell's glacier rows (capped at 1). Cells with 1 − g0 ≤ 0.01 get w_land = 0 (`SNOW_MIN_NONGLAC_FRAC` in `modules/snow.py`). The weights keep the inventory glacier geometry for the whole run, like the fixed glacier mask of the observation.
- Bands: `create_scf_support` runs after the glacier stage and splits the cells into N = `statistic_bands_number` bands of equal in-basin non-glacier area (w_land-weighted percentiles of cell elevation). A MODIS pixel takes the band of its model cell, not of its own elevation. A band without non-glacier area stops the preprocessing. `input/scf_weights.tif` holds w_land and w_glac = f · g0; `input/scf_support.json` holds the edges, band statistics and `scf_support_id`, a SHA-256 of the rasters, grid, glacier mask and settings.
- Observation: daily MODIS `NDSI_Snow_Cover` (Terra `MOD10A1` and Aqua `MYD10A1`, or either alone). A pixel-day is snow when `NDSI_Snow_Cover > GEE_SNOW_NDSI_THRESHOLD` (default 40) and clear-sky when the value is 0–100. Pixels count by their centre: inside P, outside the glacier outlines (`SCF_EXCLUDE_GLACIER = True`) and inside a cell of band i with w_land > 0. Monthly SCF = 100 · Σ snow / Σ clear-sky pixel-days; months with a clear-sky share below `SCF_MIN_VALID_FRACTION` (default 0.4) are not calibrated.
- Terra and Aqua are pooled as independent images (about 62 images per month while both fly). The monthly value weights each pixel by its clear-sky days, whereas the simulation weights cells by area; often-cloudy pixels, usually high and snowy, count less in the observation, which can make it lower by a few percentage points. The deadband (§3.2) covers part of this.
- End of a satellite record: a collection whose last image lags another's by more than 30 days counts as ended; the year then uses the remaining satellite with a warning (`collections_inactive` in the workbook manifest).
- Earth Engine receives no glacier or band polygons: it returns per-pixel monthly snow and clear-sky counts for a window of the native MODIS sinusoidal grid (`ee.data.computePixels`, one request per year). Masking and aggregation are local, and the counts are cached per window and year.
- Simulation: SCF_i(t) = Σ w_land · 1[SWE_land ≥ t] / Σ w_land over the cells of band i, with SWE_land = `SnowStore + SnowWatStore` of the non-glacier part; the monthly value is the mean of the daily values. `snow_threshold_min = [10, 100]` gives two thresholds; `<band>_min` / `<band>_max` are the smaller and larger fraction, `<band>` their mean. With `SCF_EXCLUDE_GLACIER = False` observation and simulation include the glacier part (`SCF_TSS_Monthly_with_glacier.csv`).
- Calibration uses the mean column `<band>`: each month the model value is compared with the observation ± deadband (§3.2); the residual is 0 inside the deadband and otherwise the distance to its nearest edge (`utilities/calibration.py` `apply_observation_uncertainty`). `<band>_min` / `<band>_max` are output only.
- Structural difference: the simulated SCF is the area share of cells whose SWE exceeds a threshold, the observed SCF a mean over 500 m pixels. A coarse cell is counted as covered or not, while MODIS sees its partly covered slopes, so the two differ even with a perfect snow simulation; the deadband absorbs part of this. The sub-grid fraction of Roesch et al. (2001) is written as a `_subgrid` column for comparison only.
- Consistency: the SCF workbook manifest records `scf_support_id`, the MODIS window and pixel hash, band edges, pixel counts, the glacier file and the snow settings; any change recalculates the workbook from the cache. The final preprocess pass stops when the observation manifest records another `scf_support_id` while SCF is calibrated (`src/funcs/mother_file_process.py` `check_scf_observation_matches_support`).
- Limitations: glacier-edge pixels; inventory outlines of about 2000 against MODIS from 2001; coarse bands at 10 km with N > 1 (keep N = 1, at most 3); the clear-sky weighting and the structural difference above.

### 2.2 Mean winter recession coefficient k
- Location: `utilities/winter_recession.py`; `Basin_delineator/delineator/prepare_SPHYpreprocessCFG.py` `add_recession_observations`.
- Purpose: the slow groundwater recession (`alphaGw2`) is poorly constrained by daily winter runoff, whose variance is dominated by the tail of the melt season. The multi-year mean winter recession coefficient k is a separate signature for it.
- Definition: the winters are the `winter_months` of the WR window (a winter may span the new year); only winters completely inside the window count. Per winter, ln Q is fitted against the day number on the declining days only (Q_t < Q_{t−1}, both observed); k = −slope (d⁻¹).
- Quality control per winter: valid days ≥ 75 % of the winter, ≥ 30 declining days, ≥ 40 % of the valid days declining, R² ≥ 0.5, k > 0. With 5 or more passing winters, winters farther than 3.5 robust standard deviations (1.4826 × MAD; Iglewicz and Hoaglin 1993) from the median are dropped. `k_obs` is the mean of the kept winters, `se_k = sd / √n`. With fewer than 3 kept winters or a coefficient of variation above 0.5 the group is not created.
- The build writes the sheets `rec<i>`, `rec<i>_winters` (QC of every winter) and `rec<i>_days` (the declining days used) to `observation.xlsx`. Every calibration run fits the simulated discharge on exactly these days and writes `output/simu_recession.csv`.
- Report: `rec<i>_bias = k_sim − k_obs` and `rec<i>_z = bias / max(se_k, 0.1 × k_obs)` in `calibration_run_report.csv`. k is not a Smart Tune target.

## 3. Calibration policy

### 3.1 Observation weights
- Location: `utilities/calibration.py` `calculate_observation_weight`. Preprocessing and the PEST preflight (`utilities/calibration_runtime_checks.py`) use the same function, without default values: a weight that cannot be computed stops the preflight.
- Base weight: `w = sqrt(scale / (var × n))`, so each observation group's initial contribution to phi is about `scale` (default 1). The variance and n are computed on exactly the observations PEST sees.
- SCF: each band is multiplied by `0.7 / sqrt(N_scf)` (`SCF_OBSERVATION_WEIGHT_SCALE`), so all bands together count as one weak constraint.
- Winter runoff WR: multiplied by `sqrt(n_months/12)` (n_months = distinct calendar months of the WR sheet in its window; Nov–Feb gives `sqrt(4/12)`) and by `sqrt(shared years / TR years)`, the shared years being the WR years inside the TR window; WR without shared years keeps the factor 1.
- Winter recession `rec<i>` (§2.2): `w = 0.15 / max(se_k, 0.1 × k_obs)` (`RECESSION_WEIGHT_SCALE`, `RECESSION_SE_FLOOR_FRACTION`), so the group phi is `0.15² z²`; it stays below total runoff.
- GMB: standard-deviation floor 0.25 m w.e./yr (`GMB_OBSERVATION_SIGMA_FLOOR`) and effective sample size floor 10 (`GMB_OBSERVATION_MIN_EFFECTIVE_COUNT`), so a few multi-year records do not get an excessive weight. The glacier groups of an own GMB table are each multiplied by `1/sqrt(number of glaciers)`.
- A non-GMB group with a single value gets the fixed base weight 0.2.
- Two GMB periods with the same representative date (for example 2000–2010 and 2000–2020) are rejected.

### 3.2 Observation deadband (`[ObservationUncertainty]`)
- SCF: `SCF = 15` by default; each month the mean model SCF may differ from MODIS by up to 15 percentage points without entering the objective function.
- GMB: the deadband is fixed by the GMB source the build used: Hugonnet et al. (2021) ± 2.58 × err (they publish 1-sigma errors, so this is the 99 % interval); Barandun et al. (2021) ± 0.37 m w.e./yr; an own table ± its err (blank err = 0, no deadband). An explicit `[ObservationUncertainty] GMB` overrides it. err, the factor and the source are recorded in `Runmodel/input/gmb_deadband.csv`. A group without a deadband can never be met exactly, so the rank screening skips it and it only ranks the sets.
- Hugonnet basin err (`GMB_ERROR_AGGREGATION`): the default `hugonnet` propagates the glacier errors as Hugonnet et al. (2021) did for regions (Methods Eqs. 3–6): a double sum of covariances of the glacier-integrated elevation-change errors with spherical correlations of range 0.15, 2, 5, 20, 50 and 200 km between outline centroids, at the start and the end date of the period; the outline-area error (15 m buffer) and the density error (850 ± 60 kg m⁻³) are correlated over the basin, plus a 1 % area term. The non-correlated rest of each glacier error is added as independent between glaciers. `correlated` (area-weighted mean of the glacier errors) is an upper bound, `independent` a lower bound.
- Barandun: the observation is the area-weighted annual mass balance of the basin's Barandun glaciers; err = 0.37 m w.e./yr is taken as fully correlated, so it is also 0.37 for a period mean. This band is about as large as many basin signals, so the GMB constraint is weak with this source.
- TR and WR have no deadband.

### 3.3 Smart Tune outer weight adjustment
- Location: `utilities/smart_tune_weight.py`; defaults in `utilities/smart_tune_defaults.py`; policy in [smart_tune_adaptive.md](smart_tune_adaptive.md).
- Targets: TR1 NSE ≥ 0.90, WR1 NSE ≥ 0.75, `gmb_mean_adjusted_mae` ≤ 0.2 m w.e./yr, `scf1_adjusted_mae` ≤ 5 percentage points (mean absolute errors after the deadband); runoff floors TR1 NSE ≥ 0.75 and WR1 NSE ≥ 0.50. With several SCF bands the `scf1` entries are copied to every band; with an own GMB table the `gmb_mean` entries to every glacier group.
- Between PEST++ GLM rounds the weight of one observation group is multiplied by √2 per round (at most 8 times its initial weight), for at most 11 extra rounds with NOPTMAX 4. The winter recession group keeps its weight.
- The final objective function depends on the weighting path; papers should report the final group weights, the number of rounds used and whether the floors were reached.
- There is no final model run; the end writes the selected solutions and `Run_calibration/smart_tune_final_config.cfg` ([smart_tune_adaptive.md](smart_tune_adaptive.md)); `smart-tune-install-final = yes` also overwrites `Runmodel/standard_global.cfg`.

### 3.4 Parameters and ranges
- Single source: `fixed_csv/default_parameter.csv`. The columns `unit`, `description`, `model_low`, `model_up` (= `low`/`up` × `scale` + `offset`) precede `NAME`; only the PEST columns from `NAME` on go to `Run_calibration/parameter.csv`. PCF, GPCF, PG and TEM are expanded from the band-1 row to every band.
- Calibrated by default (10): `pcf1`, `gpcf1` (log), `tem1` (linear), `ddf_snow` (2–7 mm °C⁻¹ d⁻¹, linear), `root_heit` (50–2000 mm, log), `split_gw` (linear), `alpha1_gw`, `alpha2_gw` (log, §1.12), `glar_f` (0.2–1, linear), `kx_route` (linear). Fixed: among others `rksatf` = 1, `ice_ratio` = 1.5 (DDFG = 1.5 × DDFS), `deb_ratio` = 0.5 (DDFDG = 0.5 × DDFG), `cfr` = 0.05, `pg1` = 0 (§1.2), `tlapse` (§1.3) and `delta_gw` = 1 d (§1.12).
- Transforms: positive parameters that span decades or act as factors use `PARTRANS = log`; weights and fractions in 0–1 (`kx_route`, `split_gw`, `glar_f`) and `ddf_snow` are searched linearly. `TEM` and `TLAPSE` are linear with an offset that keeps the PEST value positive: TEM = PEST − 8 (PEST 1–15 = −7 to +7 °C), TLAPSE = PEST × 0.001 − 0.01 (−0.009 to −0.003 °C/m).
- A calibrated PG sets the gradient downscale flag to 1 and a calibrated TLAPSE the temperature downscale flag (`src/main.py` `_ensure_downscale_flags_for_pest_parameters`).
- Start values: the `[Forcing]` values of the preprocess cfg become the PEST start values when they lie inside the range; otherwise the CSV value is kept and both are printed.
- Selecting runs: `src/rank_calibration_runs.py` accepts a parameter set with absolute criteria: TR NSE ≥ 0.75, WR NSE ≥ 0.50, every GMB period inside its deadband (`gmb_mean_adjusted_mae` = 0) and a raw monthly SCF mean absolute error of every band ≤ 25 percentage points. WR is dropped from the screening when fewer than 25 % of the sets passing the other criteria reach its floor. For every GMB and SCF group the report has `<obs>_raw_bias` / `<obs>_adjusted_bias` (signed mean error before / after the deadband) and `<obs>_raw_mae` / `<obs>_adjusted_mae` (mean absolute error); decisions use the MAE, since months of opposite sign cancel in the bias. The PEST objective uses the per-month squared residuals.
