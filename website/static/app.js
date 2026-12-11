// Interface text, looked up by t(key).
const TEXT = {
  dem_map_role: "Map click adds",
  dem_map_outlet: "Outlet / search anchor",
  dem_map_required: "Required upstream point (R)",
  dem_map_excluded: "Excluded upstream point (X)",
  dem_map_undo: "Remove last point in this group",
  dem_map_help: "Zoom to the river before adding points. R markers must drain to the outlet; X markers must not. Coordinate fields update automatically.",
  dem_constraints: "Boundary: glacier and upstream river constraints",
  advanced_tab_delineation: "Basin delineation",
  advanced_tab_parameters: "Model parameters",
  advanced_status_default: "Default settings",
  advanced_status_small_dem: "Small basins: local DEM",
  advanced_status_small_off: "Small basins: MERIT-Basins only",
  advanced_status_parameters: "{count} parameter(s) changed",
  small_basin_method: "Small glacier basins",
  small_basin_merit: "MERIT native flow directions (~90 m, default)",
  small_basin_dem: "Local DEM (SRTM 90 m)",
  small_basin_off: "Off: MERIT-Basins vector delineation only",
  small_basin_dem_grid_hint: "Local DEM builds only at a 90 m model resolution, for basins up to {local_dem_grid_limit} model cells (about {local_dem_grid_area_km2} km²); MERIT and Off use the general limit of {hard_grid_limit} cells.",
  gmb_source_label: "GMB observation",
  gmb_source_hugonnet: "Hugonnet et al. (2021): geodetic, global, 2000-2020",
  gmb_source_barandun: "Barandun et al. (2021): annual, Tien Shan and Pamir, 2000-2019",
  gmb_barandun_period: "Barandun annual values used as one period: {period} (hydrological year 1999/00 = model year 2000; err 0.37 m w.e./yr)",
  gmb_barandun_weak: "The Barandun uncertainty of ±0.37 m w.e./yr is about as large as many basin signals (Gunt: −0.31), so this GMB constraint is weak.",
  gmb_barandun_fallback: "Basins without Barandun glaciers, or whose Barandun glaciers hold less than 10 % of the glacier area, use Hugonnet instead (a warning in the build log).",
  gmb_barandun_outside: "The outlet lies outside the Barandun glaciers (Tien Shan and Pamir): this basin will use Hugonnet et al. (2021) instead.",
  err_gmb_barandun_years_range: "Glacier GMB years must be within the Barandun et al. (2021) period {barandun_year_min}-{barandun_year_max}.",
  small_basin_help: "Used when the outlet drains a small glaciated headwater. Both MERIT and the SRTM DEM are 3″ data and can miss sub-km² glacier catchments; if the preview is wrong, upload your own boundary in the review step.",
  parameter_table_help: "Initial values are used by every model run; the range and the Calibrate switch apply to automatic calibration (PEST units, except PG in % per 100 m and TLAPSE in °C per 100 m). Forcing corrections (PCF, GPCF, PG, TEM, TLAPSE) take their initial value from the forcing data. PG is fixed at 0 (no elevation redistribution); ticked, it is calibrated from 0.1 % to 35 % per 100 m (log), starting at 2 %.",
  parameter_col_name: "Parameter",
  parameter_col_unit: "Unit",
  parameter_col_calibrate: "Calibrate",
  parameter_col_initial: "Initial",
  parameter_col_low: "Lower",
  parameter_col_up: "Upper",
  parameter_unit_pg1: "% per 100 m",
  parameter_unit_tlapse: "°C per 100 m (colder when higher)",
  parameter_from_forcing: "from forcing",
  parameter_model_value: "model",
  parameter_table_unavailable: "The parameter table could not be loaded.",
  parameter_range_locked: "The lower and upper bounds are fixed to keep the parameters correct and cannot be changed.",
  parameter_error_number: "{name}: enter a number for the initial value.",
  parameter_error_range: "{name}: the initial value must lie within the range.",
  advanced_options_title: "Advanced options",
  advanced_options_hint: "Optional. The defaults suit most basins.",
  advanced_options_reset: "Restore defaults of this tab",
  advanced_options_done: "Done",
  advanced_status_points: "Upstream point constraints on",
  advanced_status_glacier: "Target glacier on",
  dem_glacier: "MERIT with target glacier",
  dem_glacier_id: "Target glacier (RGI 6.0 or 7.0 ID)",
  dem_glacier_fraction: "Minimum glacier inventory overlap (0–1)",
  dem_glacier_help: "Use native MERIT to find the nearest ice-free outlet whose catchment covers the requested fraction of the target glacier inventory polygon. Coordinates become a search anchor. Some glaciers drain through multiple outlets; unsatisfied constraints stop delineation. This does not independently validate the boundary.",
  dem_glacier_error: "Enter an RGI 6.0 or RGI 7.0 ID, a contribution fraction greater than 0 and at most 1, and a positive outlet search radius.",
  dem_mode: "Boundary method",
  dem_default: "Default outlet delineation",
  dem_points: "Local DEM with upstream points",
  dem_points_help: "Enter points on known upstream river channels, one longitude, latitude pair per line. Required points must drain to the selected outlet; excluded points must not. The outlet coordinates become a search anchor. To retain both a main river and a tributary, add an upstream point on each. Constraints do not independently validate the boundary.",
  dem_required: "Required upstream points",
  dem_excluded: "Excluded upstream points (optional)",
  dem_point_radius: "Point snapping radius (m)",
  dem_outlet_radius: "Maximum outlet search radius (m)",
  dem_resolution_hint: "Glacier targets use native MERIT (~90 m). Upstream-point constraints use the configured DEM. Unsatisfied constraints stop delineation.",
  dem_points_error: "Check upstream coordinates (longitude, latitude per line), add at least one required point, and specify positive snapping and outlet search radii.",
  dem_point_radius_help: "Each point moves to the cell with the largest drainage area within this distance, so that it lands on the channel. Blank = 500 m; 200 to 1000 m suits most points. Too large, and a point near a confluence can jump to the bigger river.",
  dem_outlet_radius_help: "How far from the outlet coordinates the model outlet may be placed. Blank = 1000 m. It must be less than 4000 m, the smallest DEM window of the delineation.",
  dem_points_grid_hint: "Builds only at a 90 m model resolution, for basins up to {local_dem_grid_limit} model cells (about {local_dem_grid_area_km2} km²).",
  dem_glacier_defaults: "Blank contribution = 0.90; blank search radius = 2000 m.",
  err_outlet_search_radius_max: "The maximum outlet search radius must be less than 4000 m (the smallest DEM window of the delineation).",
  app_title: "Hydro2Go",
  app_subtitle: "An automated hydrological modeling platform",
  guest_preview: "Guest preview",
  guest_submit_hint: "Guest mode can preview the interface only. Please log in or register before submitting a job.",
  account: "Account",
  account_access: "Account access",
  email: "Email",
  display_name: "Display name",
  password: "Password",
  register: "Register",
  guest: "Guest",
  login_register: "Login / Register",
  send_code: "Send verification code",
  send_code_countdown: "Resend in {seconds}s",
  verification_code: "Verification code",
  verify_code_step: "Enter the verification code",
  or_continue_google: "Or continue with Google",
  use_email_instead: "Use email instead",
  login: "Login",
  logout: "Logout",
  forgot_password: "Forgot password",
  reset_password: "Reset password",
  new_password: "New password",
  nav_workspace: "New job",
  nav_tasks: "My Jobs",
  nav_guide: "Quick guide",
  nav_admin: "Admin",
  need_help: "Need help?",
  contact_me: "Contact the administrator",
  workflow_parameters: "Parameters",
  workflow_boundary: "Check Boundary",
  workflow_submit: "Submit",
  next_generate_boundary: "Confirm",
  job_name: "Job Name",
  job_name_hint: "Start with a letter; letters, digits and underscores, up to 16 characters. Different users may reuse the same display name.",
  precipitation_source: "Precipitation source",
  temperature_source: "Temperature",
  modis_surface_label: "MODIS surface",
  modis_temperature_uncertainty: "Land surface temperature; day/night observations approximate the mean and range. Cloud gaps and differences from air temperature add uncertainty. Long gaps stop preparation.",
  chirts_temperature_warning: "CHIRTS-daily is much too warm in high mountains: in the Pamir about 12 °C above the station normal at 3600 m. For high basins choose ERA5-Land, GLDAS or CFSv2.",
  satellite_precipitation_warning: "IMERG and GSMaP strongly underestimate snowfall in high, snow-covered mountains: in the Pamir often several times less than stations and other products. For such basins prefer ERA5-Land, CHELSA or GLDAS.",
  resolution: "Model Resolution",
  model_resolution_label: "Model Resolution (recommended: 5 km)",
  local_grid_hint: "Small glacier boundaries use native MERIT (~90 m). The selected model grid preserves the boundary with area fractions and simplified routing; a finer grid adds no source detail.",
  resolution_hint: "5 km is recommended. Do not choose a high resolution unless necessary; it will run much slower and may be rejected during admin review.",
  longitude: "Outlet Longitude",
  latitude: "Outlet Latitude",
  coordinate_map_hint_parenthetical: "(click on map)",
  outlet_map: "Outlet Map",
  outlet_map_hint: "Click a river location on the map, or edit longitude and latitude. Supported region: longitude 65-105, latitude 25-49.",
  outlet_map_guidance: "Place the outlet on a river line. For a small glacier catchment, check the boundary preview; if it is wrong, use the target-glacier option in Advanced options or upload your own boundary.",
  supported_region_label: "Supported region: longitude 65-105, latitude 25-49",
  start_year: "Model Start Year",
  end_year: "Model End Year",
  spinup_years: "Spin-up Years",
  spinup_years_hint: "The model starts in the start year; the first spin-up years are simulated but not written to output. Outputs and calibration periods start in start year + spin-up years. Default 4, minimum 2 (the groundwater stores need a steady-state year plus one year before outputs start); 4 or more use a two-year average. The snow store of high basins usually needs 3-5 spin-up years; the model checks it and reports output/snow_spinup_check.csv.",
  model_years: "Model Years",
  model_start_year_hint: "Model simulation start year. The first spin-up years (default 4, minimum 2) are simulated but not written; outputs and calibration periods start after them.",
  model_end_year_hint: "Model simulation end year. ERA5-Land data are currently available through 2025.",
  admin_notice_title: "Admin Notice",
  admin_notice_body: "Hydro2Go HPC resources are currently limited. Downloading the package and running automatic calibration locally is recommended.",
  data_sources_title: "Default Data Sources",
  data_sources_notice: "Select precipitation, temperature, soil, land-use and glacier products here.",
  data_source_precipitation: "Precipitation",
  data_source_soil: "Soil data",
  data_source_dem: "DEM",
  data_source_upload_option: "Upload my own data…",
  data_source_user_upload: "User upload",
  help_aria_job_name: "Job name help",
  help_aria_resolution: "Model resolution help",
  help_aria_model_years: "Model years help",
  help_aria_spinup_years: "Spin-up years help",
  help_aria_outlet_map: "Outlet map help",
  help_aria_auto_calibration: "Automatic calibration help",
  help_aria_calibration_data: "Calibration data help",
  help_aria_runoff_file: "Runoff file help",
  help_aria_runoff_years: "Runoff years help",
  help_aria_winter_months: "Winter months help",
  help_aria_snow_years: "Snow years help",
  help_aria_gmb_years: "GMB years help",
  help_aria_own_gmb: "Own glacier mass balance help",
  upload_after_boundary: "The file is uploaded and checked after the basin boundary has been generated.",
  upload_format_prcp: "NetCDF (CF conventions), daily, regular longitude/latitude grid in degrees (degrees_east/degrees_north), 2° or finer (0.25° or finer recommended). One variable named pr, prcp, precip, precipitation or tp with units mm/day (daily total; mm, kg m-2 and kg m-2 d-1 are the same; kg m-2 s-1, mm s-1, m s-1, m and m/day are converted). One time step per day, standard calendar, every day of the model years including the spin-up; earlier years help the groundwater spin-up. No missing values around the basin. Cover the basin plus at least 0.3°. Optional: the reference elevation of the data as a 2-D variable orog (m) or z (geopotential, m2 s-2) on the same grid. Up to 2 GB; large files are sent in parts. The data stay on their own grid and are interpolated like ERA5-Land.",
  upload_format_temperature: "NetCDF (CF conventions), daily, regular longitude/latitude grid in degrees, 2° or finer (0.25° or finer recommended). One file with three variables on the same grid: daily mean tas (or tmean, t2m), minimum tasmin (or tmin) and maximum tasmax (or tmax), units degC (K is converted). One time step per day, standard calendar, every day of the model years including the spin-up, no missing values around the basin, cover the basin plus at least 0.3°. Optional: orog (m) or z (m2 s-2) as the reference elevation. Up to 2 GB; large files are sent in parts.",
  upload_format_dem: "Single-band GeoTIFF with a coordinate reference system (CRS), elevations in metres and a nodata value (NaN is fine). Pixel size not coarser than the model grid (glacier cells use the DEM too: about 100 m or finer is best). Must cover the basin plus max(5 km, 4 model cells). Up to 2 GB; large files are sent in parts.",
  upload_format_debris: "A .zip holding one shapefile (.shp, .shx, .dbf and .prj together; one file input sends one file) or a .gpkg with one layer. Polygons only, with a coordinate reference system (CRS). At most 200 MB and 500,000 features. Invalid shapes are repaired; the polygons are reprojected to WGS 84 and cut to the model area. Glacier pixels outside your polygons count as clean ice.",
  upload_format_thickness: "One GeoTIFF with one band, values in metres of ice, with a CRS. NoData is allowed and 0 m counts as no data; values below 0 or above 2000 m are refused. At most 200 MB. Glacier cells without a value are filled from neighbouring cells, as in the default products, and the check tells you the share of glacier area your file covers. No volume rescaling is applied.",
  data_upload_review_title: "Your own input data",
  data_upload_review_hint: "Upload the files you chose in the data sources. Each file is checked against this basin and the model years; the job can be submitted when all are accepted.",
  data_upload_kind_prcp: "Precipitation",
  data_upload_kind_temperature: "Temperature (mean, min, max)",
  data_upload_kind_dem: "DEM",
  data_upload_kind_debris: "Debris cover",
  data_upload_kind_thickness: "Ice thickness",
  data_upload_button: "Upload and check",
  data_upload_recheck: "Check again",
  data_upload_choose_file: "Choose a file first.",
  data_upload_too_large: "The file is larger than {limit}.",
  data_upload_status_missing: "Not uploaded yet.",
  data_upload_status_receiving: "Uploading… {percent}%",
  data_upload_status_validating: "Checking {name}…",
  data_upload_status_valid: "Accepted: {name} ({size}). {summary}",
  data_upload_status_rejected: "Rejected: {name}. {reason}",
  data_upload_status_failed: "The upload failed. {reason}",
  data_upload_status_needs_revalidation: "The boundary changed; {name} must be checked again.",
  data_upload_notes: "Notes: {text}",
  data_upload_previous_kept: "The accepted file {name} stays in use.",
  data_upload_summary_forcing: "{first} to {last}, grid {step}°, {history} year(s) before the model start.",
  data_upload_summary_dem: "Pixel about {size} m, elevations {min}–{max} m.",
  data_upload_summary_debris: "{count} polygon(s) in the model area, {area} km².",
  data_upload_summary_thickness: "{percent}% of the {area} km² of glacier in the model area has a thickness; values {min}–{max} m.",
  data_upload_summary_thickness_none: "No glacier in the model area.",
  data_source_glacier_outlines: "Glacier outlines",
  data_source_debris_glacier: "Debris-covered glacier",
  data_source_ice_thickness: "Glacier ice thickness",
  data_source_land_use: "Land use",
  land_use_globcover2009: "GlobCover 2009 · 300 m (default)",
  land_use_esacci_lc_2015: "ESA CCI Land Cover 2015 · 300 m",
  land_use_c3s_lc_2022: "Copernicus Land Cover 2022 · 300 m",
  land_use_worldcover_2021: "ESA WorldCover 2021 · 10 m",
  land_use_cgls_lc100_2019: "Copernicus CGLS-LC100 2019 · 100 m",
  soil_hihydrosoil: "HiHydroSoil v2.0 · 250 m (default)",
  soil_soilgrids_sr2006: "SoilGrids 2.0 + Saxton & Rawls (2006) · 250 m",
  soil_source_note: "Field capacity is the water content at 33 kPa (Saxton & Rawls), not at pF 2 (10 kPa) as in HiHydroSoil, so it is lower. With the gravel correction (Saxton & Rawls Eq. 19-22) storage is about 30 % lower than HiHydroSoil in stony mountain soils. Cells without SoilGrids values (mostly glacier and bare rock above about 4500 m) are filled from the nearest soil cells.",
  soil_gravel_correction: "Gravel correction (Saxton & Rawls Eq. 19-22, recommended)",
  guide_title: "Quick guide",
  guide_hint: "Choose a chapter on the left.",
  guide_loading: "Loading guide...",
  guide_error: "The guide could not be loaded. Please refresh the page.",
  auto_calibration: "Enable Automatic Calibration",
  auto_calibration_help: "Calibrates the model parameters against the observations and returns the best parameter set. Large basins may be refused, for example above {auto_cal_grid_limit} grid cells.",
  calibration_title: "Automatic Calibration Data",
  calibration_hint: "Total and winter runoff need a runoff observation CSV. Without one, switch both off and calibrate snow cover and glacier mass balance only.",
  calibration_run_target: "Run automatic calibration on",
  calibration_target_local: "My local computer",
  calibration_target_local_hint: "Download a package and run automatic calibration on your own computer. Supports Windows, macOS, and Linux. Starts right after you confirm the boundary; no administrator approval is needed. Recommended for small basins.",
  calibration_target_hpc: "Hydro2Go HPC",
  calibration_target_hpc_hint: "Run on Hydro2Go HPC resources. Faster, but requires administrator approval.",
  runoff_file: "Runoff Observation CSV (m³/s)",
  runoff_years: "Total Runoff Calibration Period (TR)",
  winter_runoff_years: "Winter Runoff Calibration Period (WR)",
  winter_runoff_hint: "Set independently when winter flows are affected by human activities.",
  runoff_range_hint: "CSV column names must be exactly year, month, day, value for daily data, or year, month, value for monthly data; or only date, value with dates as YYYY-MM-DD (YYYY-MM for monthly data). Columns separated by commas or semicolons. Discharge values must be in m³/s (cubic metres per second).",
  runoff_years_hint: "Runoff periods include both years: 2000-2010 = 1 January 2000 to 31 December 2010 (11 years). The period must lie in the output years and end by the model end year.",
  snow_years: "Snow Calibration Period",
  snow_range_hint: "Snow-cover fraction is retrieved from MODIS Collection 6.1 Terra MOD10A1 plus Aqua MYD10A1 daily NDSI_Snow_Cover; available period: {snow_year_min}-{snow_year_max}. Both years are included (2001-2010 = 1 January 2001 to 31 December 2010); the period must also end by the model end year.",
  gmb_years: "Glacier GMB Calibration Period",
  gmb_range_hint: "Glacier geodetic mass-balance observations are from Hugonnet et al. (2021), mass-change rates for {gmb_year_min}-{gmb_year_max}. The selected years are one period from 1 January of the first year to 1 January of the end year, so the end year itself is not included (2000-2020 = the 20 calendar years 2000-2019), unlike the runoff and snow periods; the GMB period may therefore end one year after the model end year. Periods shorter than {gmb_short_period_years} years get a warning.",
  boundary_review_title: "Does this boundary look correct?",
  upload_own_boundary: "Upload my boundary",
  upload_boundary_preview: "Upload and preview",
  boundary_preview_hint: "Check that the outlet is on the intended river, the main glacier area is included and no neighbouring large basin is captured. Small differences along ridges or grid edges are fine. If the extent is wrong, edit the outlet or upload your own boundary.",
  edit_parameters: "Back to edit",
  boundary_discarded_for_edit: "Boundary discarded. Edit the outlet and submit again.",
  confirm: "Confirm boundary",
  submit_confirmed_job: "Boundary is correct, submit job",
  job_submitted: "Job submitted successfully. Check My Jobs for the current status.",
  job_queued: "Job submitted. It is queued because compute resources are limited. Please keep this page open or check My Jobs for updates.",
  job_boundary_processing: "Job submitted. The system is delineating the basin boundary now. You can also check My Jobs for updates.",
  queue_eta: "Estimated wait: about {minutes} minutes.",
  queue_overlay_body_ahead: "{ahead} task(s) are ahead of yours. Your basin will be delineated in about {minutes} minutes. The job is in My Jobs; you may leave this page.",
  queue_jobs_ahead: "Waiting in line: {ahead} task(s) ahead",
  worker_limits_title: "Server workers",
  worker_limits_hint: "How many tasks the website server runs at the same time. Raise only if the server has enough memory.",
  worker_limit_active: "Total running tasks",
  worker_limit_boundary: "Basin delineation",
  worker_limit_job: "Preprocessing / submission",
  worker_limits_save: "Save",
  worker_limits_saved: "Worker limits saved. They apply to the next task that starts.",
  queue_overlay_close: "View My Jobs",
  boundary_queue_title: "Waiting to delineate basin",
  boundary_processing_title: "Delineating basin",
  boundary_ready_title: "Boundary ready",
  boundary_ready_body: "The basin boundary is ready. Please review it and confirm whether it is correct.",
  boundary_failed_title: "Boundary failed",
  err_runoff_file_required: "Upload a runoff observation CSV (m³/s) to calibrate total or winter runoff; without runoff data, switch both runoff groups off and calibrate snow cover and glacier mass balance only.",
  err_calibration_component_required: "Select at least one observation group (TR, WR, snow or GMB) for automatic calibration.",
  err_scf_unavailable: "Snow cover calibration is not available on this server (Earth Engine is not configured); switch snow cover off.",
  use_in_calibration: "Use",
  err_worker_limits: "Each worker limit must be a whole number between 1 and the server cap.",
  gmb_periods_used: "GMB period used",
  gmb_period_span: "{start}-{end} = 1 January {start} to 1 January {end} (calendar years {start}-{last}; the end year is not included)",
  model_years_moved_note: "Model years changed from {old_start}-{old_end} to {start}-{end} to cover the calibration periods.",
  model_years_short_warning: "Warning: the model covers only {years} years ({start}-{end}, spin-up included); at least {min_years} years are recommended.",
  gmb_short_period_warning_neutral: "Warning: {period} is shorter than {gmb_short_period_years} years; the mean mass balance of a short period depends strongly on single years.",
  gmb_short_period_warning: "Warning: {period} is shorter than {gmb_short_period_years} years; the mean mass balance of a short period depends strongly on single years, and Hugonnet et al. (2021) rates of periods under 5 years are interpolated.",
  own_gmb_format: "Format: CSV, one row per glacier. First column RGIId, ids of the chosen glacier outlines: RGI 6.0 (e.g. RGI60-13.10707) or RGI 7.0 (e.g. RGI2000-v7.0-G-13-10707). One column per period: 2010 = the calendar year 2010 (1 January 2010 to 1 January 2011), 2000-2005 = the mean annual balance from 1 January 2000 to 1 January 2005 (2000-2004). Values in m w.e. per year. Optional column <period>_err (e.g. 2010_err): the uncertainty of that value in m w.e. per year. Calibration deadband = ± err exactly (blank = 0, no deadband). Periods shorter than {gmb_short_period_years} years get a warning.",
  own_gmb_label: "Own glacier mass balance (optional)",
  own_gmb_hint: "CSV with one row per glacier: first column the RGI id of the chosen glacier outlines (RGI 6.0 or 7.0), then one column per period (2010 = one calendar year, 2000-2005 = mean of 2000-2004) in m w.e. per year, optional 2010_err columns (the calibration deadband ± err; blank = 0). Each glacier is calibrated separately against its own simulated balance, replacing Hugonnet. Only periods inside the GMB years are used.",
  own_gmb_remove: "Remove this table",
  own_gmb_loaded: "{name}: {count} glacier(s); replaces Hugonnet. Periods inside the GMB years: {periods}",
  own_gmb_none_inside: "{name}: no period lies inside the GMB years",
  own_gmb_invalid: "This file is not a glacier mass balance table (first column RGI 6.0 or RGI 7.0 ids of one inventory, period columns).",
  own_gmb_too_large: "The table exceeds 200 KB.",
  err_gmb_years_no_period: "Glacier GMB years must span at least one year (the end year is exclusive: 2000-2001 is the year 2000).",
  grid_cells: "Grid Cells",
  grid_cells_estimated: "Grid cells (estimated from area)",
  area: "Area",
  jobs: "My Jobs",
  jobs_hint: "Only job status is shown here. Completed jobs provide a download link.",
  refresh: "Refresh",
  admin_title: "Admin review",
  admin_hint: "Monitor queues, HPC jobs, storage, failures, and retention from one view.",
  admin_search: "Search",
  admin_search_placeholder: "Email, job name, or ID",
  admin_status_filter: "Status",
  admin_filter_all: "All statuses",
  admin_select_all: "Select visible jobs",
  admin_delete_selected: "Delete job records",
  admin_delete_selected_confirm: "Delete the selected job records together with their local job files, result packages, previews and HPC project directories? This cannot be undone.",
  admin_no_selection: "Select at least one job record first.",
  admin_deleted_summary: "Deleted {deleted}; skipped {skipped}.",
  admin_cleanup_generated_confirm: "Remove the generated files (job folders, result packages, previews) of all completed/rejected jobs, plus orphan files and caches? Results that users have not downloaded yet are lost. Job records stay until the {record_retention_days}-day record retention ends; active jobs, resumable HPC jobs and user accounts are not touched.",
  admin_cleanup_generated_summary: "Removed files of {deleted} finished job(s), {orphans} orphan item(s), {pycache} cache folder(s).",
  admin_cleanup_local: "Delete local large files",
  admin_cleanup_remote: "Delete HPC directories",
  admin_cleanup_local_confirm: "Delete generated local files for the selected finished jobs? Job records will remain.",
  admin_cleanup_remote_confirm: "Delete HPCCube directories for the selected finished jobs? Job records and local downloads will remain.",
  admin_cleanup_local_summary: "Local files removed for {done} job(s); skipped {skipped}.",
  admin_cleanup_remote_summary: "HPC cleanup queued for {done} job(s); skipped {skipped}.",
  admin_waiting: "Waiting approval",
  admin_queued: "Queued",
  admin_running: "Running",
  admin_failed: "Failed",
  admin_disk_used: "Disk used",
  admin_user_usage: "User storage and active jobs",
  admin_queue_summary: "Queues: boundary {boundary}, execution {execution}, HPC {hpc}",
  admin_storage_summary: "Hydro2Go files {runtime}; results {results}; free disk {free}",
  admin_overview_updated: "Updated {time}",
  admin_user_usage_row: "{jobs} jobs, {active} active, {bytes}",
  admin_job_details: "Job details",
  admin_details: "Details / logs",
  admin_retry: "Retry failed job",
  admin_retry_confirm: "Retry this failed job? If valid Slurm job IDs still exist, monitoring resumes without resubmission; otherwise valid preprocessing output will be reused when possible.",
  admin_retry_submitted: "The failed job was placed back in the execution queue.",
  admin_monitor_resumed: "Monitoring resumed with the existing Slurm job IDs. No new HPC job was submitted.",
  admin_error_summary: "Error summary",
  admin_preprocess_log: "Preprocess log",
  admin_hpc_log: "HPC log",
  admin_boundary_log: "Boundary log",
  admin_preprocess_warnings: "Preprocessing warnings",
  admin_preprocess_warnings_none: "No warnings were recorded.",
  admin_slurm_manager: "Slurm manager",
  admin_slurm_agents: "Slurm agents",
  admin_hpc_state: "HPC state",
  admin_hpc_elapsed: "Elapsed",
  admin_last_checked: "Last checked",
  admin_local_size: "Local job files",
  execution_queue_position: "Execution queue position: {position}",
  hpc_status_detail: "HPC {state}; manager {manager}; agents {agents}; elapsed {elapsed}; checked {checked}",
  hpc_connection_retrying: "HPC connection is temporarily unavailable; monitoring will retry automatically.",
  logged_in_as: "Logged in as",
  logged_out: "Logged out.",
  prototype_code_returned: "Email delivery is not configured. Local test code",
  prototype_email_mode: "This server is in test email mode, so no real email was sent.",
  verification_code_sent: "Verification code has been sent. Please check your email.",
  request_failed: "Request failed",
  no_jobs: "No jobs yet.",
  login_required_short: "Please log in first.",
  boundary_confirmation_required: "Boundary ready",
  boundary_queued: "Boundary queued",
  boundary_generating: "Generating boundary",
  status_boundary_ready_detail: "Boundary is ready. Open it and confirm it to start the job. Only jobs calibrated on Hydro2Go HPC then wait for administrator approval.",
  waiting_admin_approval: "Waiting for Admin Approval",
  processing: "Running",
  completed: "Completed",
  rejected: "Rejected",
  status_label_boundary_failed: "Boundary failed",
  status_label_preprocess_failed: "Preprocessing failed",
  status_label_worker_failed: "Run failed",
  status_label_hpc_failed: "HPC calibration failed",
  status_label_hpc_submission_failed: "HPC submission failed",
  status_label_resource_limited: "Over resource limit",
  status_label_user_cancelled: "Cancelled",
  status_label_admin_cancelled: "Cancelled by administrator",
  status_label_admin_rejected: "Not approved by administrator",
  status_label_draft_expired: "Boundary confirmation expired",
  failed: "Failed",
  expired: "Expired",
  view_boundary: "View boundary",
  download: "Download result",
  download_in_progress: "Downloading. Keep this page open.",
  download_paused: "Download paused. Keep this page open to resume.",
  download_resume: "Resume",
  download_cancel: "Cancel download",
  download_cancelled: "Download cancelled.",
  download_changed: "Package changed. Resume to download the new package from the start.",
  download_interrupted: "Download interrupted.",
  download_saved: "Download sent to your browser.",
  download_expires_in: "Download expires in about {days} day(s). Save the package before it is automatically deleted.",
  download_expired: "The result was not downloaded in time and was deleted after the {result_retention_days}-day retention period. The job record remains available.",
  status_waiting_detail: "The administrator will review this job before it starts.",
  status_boundary_generating_detail: "Generating basin boundary. Please keep this page open or check back in My Jobs.",
  admin_review_large_auto: "Admin note: automatic calibration is above the {auto_cal_grid_limit} grid-cell review threshold.",
  status_running_preprocess_detail: "Estimated time: a few minutes for preprocessing.",
  status_running_auto_detail: "Estimated time: 3-6 hours for automatic calibration. Higher resolution usually takes longer.",
  status_running_local_auto_detail: "Preparing a local automatic-calibration package. After download, run it on your computer.",
  status_completed_detail: "The result package is ready.",
  status_completed_local_auto_detail: "The local automatic-calibration package is ready.",
  running_for: "Running for about {minutes} min",
  terminate: "Terminate job",
  terminate_confirm: "Terminate this running job? The local process and remote HPC process will be stopped when possible.",
  delete_job: "Delete record",
  grid_limit_suggest_coarser: "Use Copy settings and choose a Model Resolution of {suggested} or coarser, or an outlet further upstream.",
  grid_limit_suggest_local_dem: "This boundary method builds only at 90 m: use Copy settings and choose an outlet further upstream, or the default boundary method with a Model Resolution of {suggested} or coarser.",
  grid_limit_suggest_upstream: "Use Copy settings and choose an outlet further upstream.",
  copy_job_settings: "Copy settings to a new job",
  copy_job_done: "Settings of {name} copied into the form under a new name. Check them, upload the runoff file again if it is needed, and submit.",
  delete_job_confirm: "Delete this job record and its local files? This frees the job name for reuse.",
  job_deleted: "Job record deleted.",
  download_shp: "Download SHP",
  approve: "Approve and run",
  reject: "Reject",
  reject_reason_prompt: "Reject reason",
  job_type: "Type",
  registered_email: "Registered Email",
  submitted_at: "Submitted",
  auto_calibration_hpc_short: "Auto calibration - HPC",
  auto_calibration_local_short: "Auto calibration - local",
  preprocess_only: "Preprocess only",
  no: "no",
  csv_ok: "Detected years",
  csv_missing_year: "Could not detect years. Use the columns year, month, value or year, month, day, value, or only date (YYYY-MM-DD) and value.",
  csv_missing_value: "This CSV has no value column. Use the columns year, month, day, value (or year, month, value), or date and value, separated by commas or semicolons. Columns found: {columns}.",
  csv_read_failed: "Could not read this CSV file.",
  processing_title: "Please wait",
  processing_boundary_body: "Hydro2Go is delineating the basin according to the selected model resolution. This usually takes no more than 3 minutes.",
  processing_resolution_hint: "Higher model resolution usually takes longer.",
  submitting: "Generating boundary...",
  boundary_geojson_missing: "Boundary GeoJSON is not available yet.",
  err_valid_email: "A valid email is required.",
  err_password_rule: "Password must be at least 8 characters and contain both letters and numbers.",
  err_email_registered: "Email is already registered.",
  email_registered_login: "This email is already registered. Please log in instead.",
  err_google_not_configured: "Google sign-in is not configured.",
  err_google_credential_required: "Google credential is required.",
  err_google_verify_failed: "Google sign-in could not be verified.",
  err_code_not_found: "Verification code was not found.",
  err_code_expired: "Verification code has expired.",
  err_code_attempts: "Too many verification attempts. Request a new code.",
  err_code_incorrect: "Verification code is incorrect.",
  err_email_code_required: "Email and verification code are required.",
  err_user_not_found: "User was not found.",
  err_email_required: "Email is required.",
  err_email_not_registered: "Email is not registered.",
  err_email_reset_required: "Email and reset code are required.",
  err_email_password_required: "Email and password are required.",
  err_invalid_login: "Invalid email or password.",
  err_email_not_verified: "Email is not verified.",
  err_login_required: "Login is required.",
  err_local_network_grid: "This boundary was traced on a local DEM and can only be built on the same grid. Go back to edit and set Model Resolution to that grid (see the note in the review), or use another boundary method.",
  status_restart_owner: "The server restarted while this job was running. The administrator will check it and start it again.",
  nav_kicker: "WORKSPACE",
  job_name_cut_note: "Job names have at most 16 characters: the rest was cut.",
  err_forcing_years: "the model years {start}-{end}, spin-up included, must lie inside its years {first}-{last}. Change the model years or choose another source.",
  session_expired: "Your session has ended. Please log in again; the form stays as it is.",
  err_runoff_bad_date: "Runoff CSV: line {row} has a date that does not exist ({detail}).",
  err_ihu_quality: "The model grid cannot follow this basin outline closely enough. Choose a finer Model Resolution or an outlet further downstream (a larger basin); with Small glacier basins set to Off, the default MERIT native flow directions may give an outline the grid can follow. Copy settings keeps everything else.",
  err_runoff_group_constant_wr: "Runoff CSV: the winter runoff (WR) in the months {months} of {years} is one constant value ({value} m³/s). The calibration cannot weight a series without variation: upload the observed values, or switch WR off.",
  err_runoff_group_constant_tr: "Runoff CSV: the total runoff (TR) of {years} is one constant value ({value} m³/s). The calibration cannot weight a series without variation: upload the observed values, or switch TR off.",
  err_runoff_group_empty_wr: "Runoff CSV has no value in the winter months {months} of {years} (WR). Choose other years or months, or switch WR off.",
  err_runoff_group_empty_tr: "Runoff CSV has no value in the total runoff (TR) years {years}. Choose other years, or switch TR off.",
  err_runoff_mixed_dates: "Runoff CSV: line {row} has a date in another form than the first rows ({detail}). Use YYYY-MM-DD throughout, or YYYY-MM for monthly data.",
  err_runoff_not_iso: "Runoff CSV: line {row} has a date that is not YYYY-MM-DD ({detail}). Write dates as YYYY-MM-DD (YYYY-MM for monthly data), or use year, month, day columns.",
  err_runoff_dup_date: "Runoff CSV: line {row} repeats a date ({detail}). Each date may appear once.",
  err_runoff_bad_value: "Runoff CSV: the value on line {row} is not a number ({detail}). Leave missing values blank.",
  err_runoff_negative: "Runoff CSV: negative discharge on line {row} ({detail}). Values must be >= 0 m³/s; leave missing values blank, no codes such as -999.",
  err_job_forbidden: "You do not have access to this job.",
  err_job_name: "Job name must start with a letter and use only letters, digits or underscores (max 16).",
  err_resolution_integer: "Model resolution must be an integer.",
  err_resolution_multiple: "Choose one of the supported fixed resolution options.",
  err_coordinates_number: "Outlet longitude and latitude must be numbers.",
  err_coordinates_range: "Outlet coordinates are outside the Hydro2Go supported region: longitude 65-105, latitude 25-49.",
  err_years_integer: "Simulation years must be integers.",
  err_years_order: "Simulation start year must be less than or equal to end year.",
  err_spinup_years: "Spin-up years must be a whole number, at least 2, and leave at least one output year.",
  err_calibration_before_spinup: "the period must start in or after the first output year (start year + spin-up years): {year}.",
  err_model_year_range: "Model years must be within the ERA5-Land supported range 1951-2025.",
  err_purpose_required: "Job purpose is required.",
  err_grid_limit: "This request exceeds the {hard_grid_limit} grid-cell limit. Please email the administrator for special needs.",
  err_grid_too_small: "This basin is smaller than one model grid cell at the selected resolution. Choose a downstream outlet with a larger drainage area or select a finer model resolution.",
  err_job_exists: "Job name already exists. Delete the old record in My Jobs, or choose another name.",
  err_running_delete: "Running jobs cannot be deleted. Ask the administrator to terminate it first.",
  err_runoff_too_large: "Runoff CSV is too large.",
  err_runoff_no_values: "Runoff CSV has no usable numeric runoff values.",
  err_runoff_years_order: "Runoff calibration start year must be less than or equal to end year.",
  err_runoff_years_csv_range: "Runoff calibration years must stay within the uploaded runoff CSV range.",
  err_runoff_years_no_overlap: "No year of the uploaded runoff CSV lies inside the years of the chosen forcing. Choose another forcing or another CSV.",
  err_rate_limit: "Too many requests. Please wait and try again.",
  err_active_job_limit: "Computing resources are limited. Each user can keep at most {active_job_limit} active jobs. Contact the administrator for special needs.",
  err_auto_grid_limit: "Automatic calibration jobs above {auto_cal_grid_limit} grid cells require careful admin review because resources are limited.",
  err_boundary_timeout: "Boundary generation exceeded the {boundary_timeout_minutes} minute limit. The basin is likely too large for current resources. Contact the administrator for special needs.",
  err_maintenance: "Hydro2Go is currently under maintenance. Please try again later.",
  err_admin_login: "Admin login is required.",
  err_reject_reason: "Reject reason is required.",
  err_no_job_selection: "Select at least one job record first.",
  err_not_found: "Not found",
  approve_submit: "Approve and submit",
  smart_tune_on: "Smart Tune is ON.",
  smart_tune_off: "Smart Tune is OFF.",
  smart_tune_enable: "Enable Smart Tune",
  maintenance_title: "Maintenance mode",
  maintenance_enable: "Enable maintenance",
  maintenance_disable: "Disable maintenance",
  maintenance_enabled: "Maintenance is ON. Registration and new job submission are disabled.",
  maintenance_disabled: "Maintenance is OFF. New users and jobs are allowed.",
  maintenance_banner_title: "Website maintenance",
  maintenance_banner_body: "Hydro2Go is currently under maintenance. Registration and new job submission are paused. Administrators can still sign in.",
  check_boundary: "Check boundary",
  maintenance_status_unknown: "Status unknown.",
  create_account: "Create account",
  login_hint: "Sign in to manage and submit your model jobs.",
  register_hint: "Create a Hydro2Go account using your email.",
  recovery_hint: "Verify your email to set a new Hydro2Go password.",
  change_hint: "Confirm your current password to choose a new one.",
  display_name_optional: "Display name (optional)",
  password_rules: "8–128 characters, including a letter (A–Z) and a number.",
  password_rules_met: "Password requirements met.",
  show_password: "Show",
  hide_password: "Hide",
  close_dialog: "Close dialog",
  complete_registration: "Verify and complete registration",
  code_help: "The code expires in 10 minutes. Check spam, and use only the latest code.",
  code_sent_to: "Code sent to {email}.",
  send_reset_code: "Send reset code",
  reset_notice: "If {email} is registered, a code has been sent. Check your inbox and spam folder.",
  confirm_password: "Confirm new password",
  current_password: "Current password",
  change_password: "Change password",
  save_password: "Save password",
  back_to_login: "Back to login",
  no_current_password: "Forgot your current password, or only use Google? Recover by email.",
  password_logout_notice: "Saving signs you out on all devices. Sign in again with your new password.",
  password_saved_login: "Password updated. All devices have been signed out. Please sign in again.",
  registration_complete_login: "Registration complete. Sign in with your password.",
  auth_working: "Please wait…",
  auth_maintenance: "Maintenance: registration and email recovery are temporarily paused. You can still sign in or change your password.",
  confirm_password_mismatch: "The passwords do not match.",
  err_current_password: "Current password is incorrect.",
  err_password_same: "Choose a password different from your current one.",
  err_password_changed: "Your password changed elsewhere. Please sign in again.",
  err_password_long: "Use at most 128 characters.",
  err_required_field: "Please complete this field.",
  err_code_format: "Enter the 6-digit code.",
  unverified_recovery: "Your email is not verified. Use “Forgot password” to verify your email and set a password.",
  winter_months: "Winter months (WR)",
  winter_months_hint: "Months of the winter-runoff (WR) observation used in calibration. Enter a list such as 11,12,1,2 or a range across the new year such as 10-3. An empty field uses the default {default_winter_months}.",
  err_winter_months: "Winter months must be a range across the new year like 10-3 (at most 6 months) or a list of months 1-12 like 11,12,1,2 (each month once, not all 12).",
  err_internal: "Internal server error. Please try again later or contact the administrator.",
  simulated_banner_title: "Test mode",
  simulated_banner_body: "This server does not run the full modelling workflow, so results are for testing only:",
  simulated_boundary: "basin boundaries are synthetic previews, not real delineations",
  simulated_preprocess: "preprocessing only writes the configuration (dry run)",
  simulated_hpc: "HPC calibration only writes a submission plan (dry run)",
  outlet: "Outlet",
  csv_rows: "{count} rows",
  boundary_upload_select: "Select a Shapefile ZIP or GeoJSON up to 10 MB.",
  boundary_upload_generating: "Generating the routing network inside the boundary…",
  boundary_upload_ready: "Your uploaded boundary is ready. Review its outlet and extent, then confirm submission.",
  boundary_upload_suggest_grid: "Try a {suggested} m model grid and upload again. This is an estimate; the actual cell count must be checked again. The supplied polygon is preserved when the grid changes.",
  boundary_edit_zoom_in: "Zoom in to move the vertices.",
  boundary_edit_start: "Edit on map",
  boundary_edit_undo: "Undo",
  boundary_edit_discard: "Discard changes",
  boundary_edit_save: "Save and regenerate",
  boundary_edit_exit: "Exit editing",
  boundary_edit_exit_confirm: "Discard your changes to the boundary?",
  boundary_edit_help: "Drag a vertex to move it, drag a midpoint to add one, click or tap a vertex to delete it. Only the stretches you change are replaced; the rest keeps the full outline (dashed).",
  boundary_edit_status: "{count} vertices shown · area about {area} km² (change about {percent} %)",
  boundary_edit_self_intersects: "The outline crosses itself.",
  boundary_edit_outlet_moves: "The outlet is outside this outline: on saving it moves to the nearest cell of the boundary, and the model routes to that cell.",
  boundary_edit_overlaps_part: "The outline overlaps another part of the boundary.",
  boundary_edit_other_parts: "You edit the largest part; the other parts ({count}) stay as they are.",
  boundary_edit_too_few: "A boundary needs at least 3 vertices.",
  boundary_edit_no_outlet: "The outlet of this boundary is not known, so it cannot be edited on the map. Use “Download SHP”, edit the boundary in a GIS and send it back with “Upload my boundary”.",
  boundary_edit_cells: "{cells} model cells",
  boundary_edit_grid_limit_server: "The edited boundary covers {cells} model cells, more than the limit of {limit}. Make it smaller or choose a coarser grid.",
  boundary_edit_grid_limit: "The edited boundary covers {cells} model cells, more than the limit of {limit}. Make it smaller or choose a coarser grid.",
  boundary_edit_outside_region: "A vertex lies outside the supported region.",
  boundary_edit_holes: "This boundary has holes. The map editor changes outlines without holes, so it cannot edit this one. Use “Download SHP”, edit the boundary in a GIS and send it back with “Upload my boundary”.",
  boundary_edit_unsupported: "This boundary cannot be edited on the map. Use “Download SHP”, edit the boundary in a GIS and send it back with “Upload my boundary”.",
  boundary_edit_loading: "Loading the editing tool…",
  boundary_edit_load_failed: "The editing tool could not load. Upload a boundary file instead.",
  boundary_edit_load_timeout: "The editing tool did not load within 20 s (the network may block cdnjs.cloudflare.com). Try again, or upload a boundary file instead.",
  boundary_edit_routing_note: "The edited boundary is used as drawn, without hydrological checks; all water inside it is routed to your selected outlet on a simplified network.",
  boundary_edit_ready: "Your edited boundary is ready. Review its outlet and extent, then confirm submission.",
  boundary_review_map_edit: "Boundary edited on the map; simplified routing within this extent.",
  err_calibration_after_model_end: "the period must end by the model end year: {year}.",
  err_calibration_years_order: "the start year must be less than or equal to the end year.",
  err_snow_years_range: "snow-cover (MODIS) years must be within {snow_year_min}-{snow_year_max}.",
  err_gmb_years_range: "glacier mass-balance (Hugonnet) years must be within {gmb_year_min}-{gmb_year_max}.",
  fix_field_hint: "Please correct the highlighted field.",
  user_cancel: "Cancel job",
  user_cancel_confirm: "Cancel this job? A running build is stopped and the job is closed; you can submit it again later.",
  user_cancel_done: "The job was cancelled.",
  msg_cancelled_by_user: "Cancelled by you.",
  msg_cancelled_by_owner: "Cancelled by the user.",
  msg_cancelled_by_admin: "Cancelled by the administrator.",
  err_confirm_state: "This job is no longer waiting for boundary confirmation.",
  err_cancel_state: "Only waiting or running jobs can be cancelled.",
  err_job_submit_daily_limit: "Daily job submission limit reached: at most {limit} accepted job submissions per user every 24 hours. Rejected forms do not count. Please try again later or contact the administrator.",
  admin_cleanup_generated_expired: "Clear expired generated files",
  admin_cleanup_generated_expired_confirm: "Remove the generated files (job folders, result packages, previews) of finished jobs whose {result_retention_days}-day download period has ended, plus orphan files and caches? Packages still within the download period are kept.",
  admin_cleanup_generated_all: "Clear all generated files",
  admin_cleanup_generated_skipped: "{count} finished job(s) were kept because their download period has not ended.",
  admin_cleanup_caches: "Clear caches",
  admin_cleanup_caches_confirm: "Remove the RGI glacier vector cache and the numba cache? They are rebuilt by the next jobs. The MODIS snow-cover cache is kept. Not possible while jobs are running.",
  admin_cleanup_caches_summary: "Removed {count} cache item(s), {bytes} freed (MODIS cache kept).",
  admin_cache_summary: "Caches: RGI {glacier}, numba {numba}, MODIS {modis}, boundaries {boundary} ({boundaries})",
  admin_cache_not_configured: "not configured",
  admin_retry_boundary_confirmation: "The job was returned to its owner: the boundary must be confirmed again before it runs.",
  admin_retry_waiting_approval: "The job is back in the approval queue: approve it (with the Smart Tune choice) to submit it to the HPC.",
  admin_retry_boundary_queued: "The basin boundary will be generated again first.",
  admin_warning_orphan_build: "Server restart: the previous build could not be confirmed stopped. Check the host before approving.",
  admin_warning_interrupted_submission: "Server restart during the HPC submission: its Slurm jobs are cancelled before a new submission.",
  admin_warning_resource_override: "Admin override: this job was rejected by a resource limit and retried by the administrator.",
  glacier_pick_on_map: "Pick on map",
  glacier_pick_start: "Pick target glacier on map",
  glacier_pick_stop: "Stop picking",
  glacier_pick_hint: "Click a glacier outline to make it the target glacier; the outlet does not move. Esc or “Stop picking” ends.",
  glacier_pick_tooltip_hint: "click to select",
  glacier_pick_hint_short: "Click a glacier to select it (the outlet stays).",
  glacier_pick_nothing: "No {inventory} glacier within 300 m of this point.",
  glacier_pick_selected: "Target glacier: {glacier}.",
  glacier_map_zoom: "Zoom in (level 11 or closer) to show {inventory} glacier outlines.",
  glacier_map_loading: "Loading glacier outlines…",
  glacier_map_shown: "{count} {inventory} glaciers shown.",
  glacier_map_truncated: "The {count} largest {inventory} glaciers are shown; zoom in for smaller ones.",
  glacier_map_none: "No {inventory} glacier in this view.",
  glacier_map_error: "Glacier outlines could not be loaded: {error}",
  glacier_inventory_unavailable: "The glacier inventory of the chosen outlines is not available on this server.",
  glacier_service_busy: "The glacier outline service is busy; try again shortly.",
  data_upload_file_prcp: "Precipitation file (NetCDF)",
  data_upload_file_temperature: "Temperature file (NetCDF)",
  data_upload_file_dem: "DEM file (GeoTIFF)",
  data_upload_file_debris: "Debris cover file (.zip with a shapefile, or .gpkg)",
  data_upload_file_thickness: "Ice thickness file (GeoTIFF)",
  data_upload_status_queued: "Waiting for another check to finish: {name}…",
  data_upload_cancel: "Cancel",
  data_upload_cancelled: "The upload was cancelled.",
  data_upload_resuming: "Connection interrupted; resuming at {percent}%…",
  data_upload_window_forcing: "Needed area: longitude {west} to {east}°, latitude {south} to {north}°. Cropping a large file to it keeps it small (files above {limit} are sent in parts):",
  data_upload_window_dem: "Needed area: longitude {west} to {east}°, latitude {south} to {north}°. Crop a large DEM to it:",
  data_upload_window_0_360: "Longitudes 0–360:",
  data_upload_reference_upload: "Reference elevation: {name} from the file.",
  upload_error_proxy_too_large: "The request was too large for the server connection. Reload the page and upload again (large files are sent in parts).",
  upload_error_network: "The connection was interrupted.",
  upload_error_file_too_large: "The file is larger than {limit}.",
  upload_error_job_quota: "The uploads of one job may use at most {limit}.",
  upload_error_user_quota: "The uploads of all your jobs may use at most {limit}; delete old jobs or uploads first.",
  upload_error_site_quota: "The server holds the maximum amount of uploaded data now; try again later.",
  upload_error_disk_full: "The server does not have enough free disk space now; try again later.",
  upload_error_upload_in_progress: "Another upload of this job is still in progress.",
  upload_error_not_in_review: "Files can only be uploaded while the boundary waits for confirmation.",
  upload_error_bad_extension: "This file type is not accepted here.",
  upload_error_empty_file: "The file is empty.",
  upload_error_not_chosen: "This job does not use an uploaded file for this input.",
  upload_error_length_required: "The browser did not send the file size.",
  upload_error_session_unknown: "The upload was interrupted for too long; start it again.",
  upload_error_size_mismatch: "The file changed during the upload; start it again.",
  upload_error_upload_incomplete: "The upload ended before the whole file arrived.",
  upload_error_bad_part: "A part of the upload has the wrong size.",
  upload_error_part_in_progress: "Another part of this upload is still being received.",
  upload_check_bad_signature: "The file is not a {format} file.",
  upload_check_hdf5_external: "The file refers to data in other files ({where}); save it again so that it contains its data itself (nccopy in.nc out.nc).",
  data_upload_session_open: "An unfinished upload is open on the server ({percent}% received). Choose the same file and press Resume, or cancel it.",
  data_upload_resume: "Resume",
  data_upload_resume_wrong_file: "This is not the file of the unfinished upload ({size}); choose the same file or cancel the upload.",
  data_upload_already_valid: "The file is already valid for this boundary.",
  upload_error_too_many_sessions: "Finish or cancel your other uploads first.",
  upload_error_server_busy: "The server receives too many uploads now; try again in a few minutes.",
  upload_error_storage_unavailable: "The upload storage is not available now; try again later.",
  upload_error_check_in_progress: "Another of your files is being checked; try again when it has finished.",
  upload_error_upload_publishing: "The checked file is being stored now; remove it afterwards if you do not want it.",
  upload_check_hdf5_structure: "The file structure is not accepted (too many groups and variables, or a group linked twice); save it again with nccopy.",
  upload_check_hdf5_attribute: "The file has very large attributes ({attribute}); remove them (ncatted) and upload again.",
  upload_check_hdf5_dtype: "{where} holds {dtype} data; forcing variables must be numbers.",
  upload_check_revalidation_failed: "The automatic check against the new boundary could not run; press \"Check again\".",
  upload_check_hdf5_filter: "{where} uses an unsupported compression ({filter}); recompress it with \"nccopy -d 4 in.nc out.nc\".",
  upload_check_chunk_too_large: "{where} is stored in very large chunks ({mb} MB); rechunk it with \"nccopy -d 4 -c time/32,lat/256,lon/256 in.nc out.nc\".",
  upload_check_grid_too_large: "The grid is too large to check; crop the file to the needed area shown below.",
  upload_check_too_much_decompression: "Reading the file would decompress more than {gb} GB; rechunk it (nccopy -d 4 -c time/32,lat/256,lon/256) or crop it to the needed area.",
  upload_check_grid_too_coarse: "The grid step ({step}°) is coarser than {limit}°; regrid the data to {limit}° or finer.",
  upload_check_variable_names: "Expected exactly one 3-D variable named {expected}; found: {found}.",
  upload_check_temperature_variables: "The file needs three variables: tas (or tmean, t2m), tasmin (or tmin) and tasmax (or tmax); found: {found}.",
  upload_check_value_out_of_range: "{variable}: value {value} on {date} lies outside {low}..{high}; check the units.",
  upload_check_axis_not_regular: "The {axis} grid is not regular.",
  upload_check_axis_not_monotonic: "The {axis} coordinates must be strictly increasing or decreasing.",
  upload_check_axis_missing: "The {axis} axis is missing or wrongly named (lat/latitude, lon/longitude, time).",
  upload_check_projected_grid: "A regular longitude/latitude grid in degrees is required, not a projected grid.",
  upload_check_time_units: "The time axis needs CF units such as \"days since 1990-01-01\".",
  upload_check_calendar: "Calendar {calendar} is not accepted; use the standard calendar.",
  upload_check_time_duplicate: "The time axis is not daily: {date} appears twice.",
  upload_check_time_order: "The time axis is not increasing at {date}.",
  upload_check_time_gap: "The time axis has a gap: {date} is followed by {next}.",
  upload_check_time_coverage: "The file covers {first} to {last}; the model years need every day from {need_first} to {need_last}.",
  upload_check_units_missing: "Variable {variable} has no units attribute.",
  upload_check_precipitation_units: "Precipitation units {units} are not accepted; use mm/day.",
  upload_check_temperature_units: "Temperature units {units} are not accepted; use degC or K.",
  upload_check_coverage: "The file does not cover the model area (longitude {west} to {east}°, latitude {south} to {north}°); extend it by at least one grid cell.",
  upload_check_missing_value: "{variable}: missing value on {date} at longitude {lon}, latitude {lat}; the model area must be complete in the model years.",
  upload_check_temperature_grids: "The three temperature variables must use the same grid and time axis.",
  upload_check_temperature_order: "tmin ≤ tmean ≤ tmax fails for {share}% of the cell-days; check the variable names.",
  upload_check_orography_ambiguous: "The file has more than one reference elevation variable; keep one.",
  upload_check_orography_grid: "The reference elevation {variable} must be 2-D on the grid of the forcing.",
  upload_check_orography_units: "The reference elevation {variable} needs units m (or m2 s-2 for geopotential z).",
  upload_check_orography_missing: "The reference elevation {variable} has missing values in the model area.",
  upload_check_dem_bands: "The DEM must have one band; this file has {count}.",
  upload_check_dem_crs: "The DEM has no coordinate reference system (CRS).",
  upload_check_debris_zip_unsafe: "The ZIP has an unsafe entry (a path leaving the archive or a link).",
  upload_check_debris_zip_members: "The ZIP has more than {limit} files.",
  upload_check_debris_zip_encrypted: "The ZIP is password-protected.",
  upload_check_debris_zip_too_large: "The unpacked ZIP exceeds {limit} MB.",
  upload_check_debris_zip_shapefile: "The ZIP must hold exactly one shapefile; it holds {count}.",
  upload_check_debris_zip_components: "The shapefile in the ZIP lacks {missing}: .shp, .shx, .dbf and .prj must all be there.",
  upload_check_debris_zip_damaged: "The ZIP is damaged.",
  upload_check_debris_layers: "The file must have exactly one layer with geometry; it has {count}.",
  upload_check_debris_features: "The file has {count} features; at most {limit} are accepted.",
  upload_check_debris_crs: "The file has no coordinate reference system (CRS).",
  upload_check_debris_not_polygons: "Only polygons are accepted; the file also holds {found}.",
  upload_check_debris_empty: "The file holds no polygons.",
  upload_check_debris_coordinates: "The coordinates do not fit the CRS of the file.",
  upload_check_debris_geometry: "The polygons could not be repaired.",
  upload_check_debris_boundary_outside: "The changed boundary reaches beyond the area kept from your file; upload the file again.",
  upload_check_thickness_bands: "The ice thickness file must have one band; this file has {count}.",
  upload_check_thickness_crs: "The ice thickness file has no coordinate reference system (CRS).",
  upload_check_thickness_rotated: "Rotated grids are not accepted.",
  upload_check_thickness_dtype: "The ice thickness must be real numbers; this file holds {dtype}.",
  upload_check_thickness_file_pixels: "The file has {count} pixels; at most {limit} are accepted. Cut it to your basin.",
  upload_check_thickness_too_large: "The area the model needs has {count} pixels in this file; at most {limit} are accepted (use a coarser file).",
  upload_check_thickness_no_overlap: "The file does not overlap the model area (longitude {west} to {east}°, latitude {south} to {north}°).",
  upload_check_thickness_range: "Values {low}..{high} lie outside 0..2000 m: the file must hold metres of ice, with gaps as NoData.",
  upload_check_thickness_no_glacier_data: "The file has no thickness above 0 m over the glaciers of the model area.",
  upload_check_thickness_outlines_missing: "The glacier outlines are not available on this server.",
  upload_check_thickness_boundary_outside: "The changed boundary reaches beyond the area kept from your file; upload the file again.",
  upload_check_dem_rotated: "Rotated DEM grids are not accepted.",
  upload_check_dem_coarse: "The DEM pixel size (about {size} m) is coarser than the model grid ({model_res} m).",
  upload_check_dem_coverage: "The DEM does not cover the needed area (longitude {west} to {east}°, latitude {south} to {north}°).",
  upload_check_dem_missing: "{share}% of the DEM cells around the basin are missing (at most 1% allowed).",
  upload_check_dem_range: "DEM values {low}..{high} are not elevations in metres.",
  upload_check_dem_too_large: "The DEM window has too many pixels; use a coarser DEM.",
  upload_check_timeout: "Checking the file took too long.",
  upload_check_job_changed: "The job changed while the file was checked.",
  upload_check_validator_failed: "The file could not be checked.",
  upload_check_too_much_memory: "The file needs more memory to be checked than the server allows; crop it to the needed area.",
  upload_check_storage_failed: "The accepted file could not be stored; upload it again.",
  upload_check_interrupted: "The upload was interrupted (server restart); upload the file again.",
  upload_check_session_expired: "The upload was not finished in time and expired.",
  upload_check_cancelled: "The upload was cancelled.",
  upload_check_job_quota: "The checked files do not fit the job's upload limit.",
  upload_check_disk_full: "The server does not have enough free disk space now.",
  upload_check_upload_incomplete: "The upload did not complete.",
  upload_note_reference_elevation_default: "No reference elevation in the file: the model assumes the values belong to the SRTM mean elevation of each forcing cell (for reanalysis data this can differ by hundreds of metres, i.e. a few K). Add the product's orography as orog (m) or z (m2 s-2) on the same grid.",
  upload_note_grid_coarse: "The grid is coarse ({step}°); few cells describe the basin.",
  upload_note_negative_precipitation_clipped: "{count} tiny negative precipitation values were set to 0.",
  upload_note_tight_extent: "The file ends within {degrees}° of the model area.",
  upload_note_no_history: "The file starts with the model years; years before them would help the groundwater spin-up.",
  upload_note_missing_before_start: "{variable}: {share}% of the values before the model years are missing.",
  upload_note_precipitation_total: "The mean annual precipitation is {mm} mm; check the units.",
  upload_note_temperature_order_minor: "tmin ≤ tmean ≤ tmax fails for {share}% of the cell-days (within tolerance).",
  upload_note_dem_glacier_coarse: "The DEM (about {size} m) is coarser than the glacier sub-grid ({glacier_res} m).",
  upload_note_dem_no_nodata: "The DEM has no nodata value.",
  upload_note_debris_repaired: "{count} invalid polygon(s) were repaired.",
  upload_note_debris_none_in_box: "No polygon lies in the model area: the glaciers of this basin then count as clean ice.",
  upload_note_thickness_coarse: "The pixel size (about {size} m) is coarser than the glacier sub-grid ({glacier_res} m).",
  upload_note_thickness_no_glaciers: "No glacier lies in the model area: the file is not used.",
  upload_note_thickness_low_coverage: "Only {share}% of the glacier area in the model box has a thickness in your file; the rest is filled from neighbouring cells.",
  upload_note_dem_missing_minor: "{share}% of the DEM cells around the basin are missing.",
  upload_elevation_correction: "Elevation correction of uploaded forcing",
  upload_elevation_correction_on: "On: lapse rate and precipitation gradient from the reference elevation (default)",
  upload_elevation_correction_off: "Off: the values are already valid at the model cell elevation",
  upload_elevation_correction_help: "Only for uploaded precipitation or temperature. On, the model adjusts the uploaded values from their reference elevation (the orog/z variable of the file, else the SRTM mean of each forcing cell) to each model cell. Choose off only for data already downscaled to the model terrain; PG and TLAPSE of that input cannot be calibrated then.",
  advanced_status_elevation_off: "Uploaded forcing without elevation correction",
  glacier_data_heading: "Glacier data",
  glacier_outlines_rgi6: "RGI 6.0 (default)",
  glacier_outlines_rgi7: "RGI 7.0",
  glacier_outlines_note: "The Hugonnet and Barandun GMB observations are per RGI 6.0 glacier, so an RGI 7.0 model is compared with them for the whole basin. An area difference above 10 % gets a warning on the job, 8-10 % a note. An own glacier mass balance table then lists RGI 7.0 ids. The target glacier of the boundary can be an RGI 6.0 or RGI 7.0 glacier; the map shows the chosen outlines.",
  ice_thickness_farinotti: "Farinotti et al. 2019 (default)",
  ice_thickness_iceboost: "IceBoost v2",
  ice_thickness_rgi7_note: "RGI 7.0 outlines take only IceBoost v2 (its RGI 7.0 version). Farinotti et al. 2019 is based on RGI 6.0, and an own ice thickness is not tied to RGI 7.0, so they do not match RGI 7.0 and cannot be chosen.",
  ice_thickness_note: "IceBoost v2 has no training data in RGI regions 14 and 15 (South Asia West and East) and little in region 13 (Central Asia), so its thickness there is less constrained.",
  own_gmb_inventory_mismatch: "The table's glacier ids must match the glacier outlines: RGI60-… ids need RGI 6.0, RGI2000-v7.0-G-… ids need RGI 7.0. Change the outlines in the data sources, or the table.",
  glacier_area_warning: "Glacier area warning: the model glaciers ({model} km²) differ by {difference} from the RGI 6.0 area of the GMB observation ({observed} km²), more than 10 %. The simulated and observed basin GMB describe different glacier areas; consider RGI 6.0 outlines for this basin.",
  glacier_area_near: "Glacier area note: the model glaciers ({model} km²) differ by {difference} from the RGI 6.0 area of the GMB observation ({observed} km²), close to the 10 % warning limit.",
  glacier_fill_notice: "Ice thickness note: {percent} of the glacier cells ({cells} of {total}) have no {product} value and were filled from neighbouring cells; the glacier mass balance depends on these filled values.",
  barandun_map_open: "Show the Barandun coverage on a map",
  barandun_map_title: "Barandun et al. (2021) coverage",
  barandun_map_hint: "The blue dashed line runs {margin} km around the {count} glaciers with Barandun data. Only glaciers of {smallest} km² or larger have data, about {share} % of the glacier area inside the line, so being inside is not enough: a basin whose Barandun glaciers hold less than 10 % of its glacier area uses Hugonnet instead. The red dot is your outlet; the boundary review shows your basin with this line.",
  barandun_map_unavailable: "The coverage map could not be loaded. Barandun covers parts of the Tien Shan and Pamir (RGI region 13).",
  barandun_review_note: "Blue dashed line: the area of the Barandun glaciers. A basin whose Barandun glaciers hold less than 10 % of its glacier area uses Hugonnet instead.",
  data_upload_status_removed: "{name} was deleted because the job had no activity for 3 days. Upload it again to continue.",
  data_upload_status_removed_admin: "{name} was deleted by the administrator. Upload it again to continue.",
  data_upload_retention: "Uploaded files are deleted when the job has completed, or after {days} days without activity (a failed job keeps them for that time). Results are not affected.",
  data_uploads_removed_note: "Uploaded input files deleted: {files}.",
  back_to_edit_uploads_confirm: "Going back to edit deletes this boundary and the files you uploaded for it: {files}. You will have to upload them again. Go back to edit?",
  admin_uploads: "Uploaded input data",
  admin_uploads_summary: "{bytes} stored of {limit}. Deleted automatically when the job completes or after {days} days without activity.",
  admin_uploads_storage_problem: "The upload storage is not available ({problem}): nothing is deleted now.",
  admin_uploads_none: "No uploaded input data is stored.",
  admin_upload_delete: "Delete",
  admin_upload_delete_confirm: "Delete the uploaded input data of {name}? This cannot be undone. A retry that has to build again is then refused.",
  admin_upload_deleted: "Deleted the uploaded data of {name}: {bytes} freed.",
  admin_upload_last_activity: "last activity",
  admin_upload_orphan: "belongs to no job",
  admin_upload_cleanup_next_sweep: "deleted at the next clean-up",
  admin_upload_cleanup_recently_active: "deleted after {time} if nothing happens",
  admin_upload_cleanup_job_active: "kept: the job waits for approval, is queued or running",
  admin_upload_cleanup_upload_in_progress: "kept: an upload is being received or checked",
  admin_upload_cleanup_local_build_unconfirmed: "kept: the build could not be confirmed stopped",
  admin_upload_cleanup_hpc_may_still_run: "kept: Slurm jobs may still be running",
  forcing_interpolation_heading: "Forcing interpolation",
  prcp_resample_meth: "Precipitation interpolation",
  prcp_resample_nearest: "Nearest neighbour: keeps the source cell values (default)",
  prcp_resample_bilinear: "Bilinear: smoother across source cell edges",
  prcp_resample_help: "Applies to every precipitation source, uploaded files included. Bilinear does not keep the source cell totals exactly; it helps most when the source grid is much coarser than the model grid. The reference elevation of the precipitation gradient uses the same method.",
  tem_resample_meth: "Temperature interpolation",
  tem_resample_bilinear: "Bilinear: smooth across source cell edges (default)",
  tem_resample_nearest: "Nearest neighbour: keeps the source cell values",
  tem_resample_help: "Applies to every temperature source, uploaded files included. The reference elevation of the lapse-rate correction uses the same method.",
  t_lapse_rate_per_100m: "Temperature lapse rate (°C per 100 m, positive)",
  t_lapse_rate_help: "How much colder it gets per 100 m higher: enter a positive number, no minus sign. Blank = 0.65 (default); allowed 0.3 to 0.9. Used by every run while TLAPSE is fixed; when TLAPSE is calibrated it is the starting value. Glacier cells keep their own monthly lapse rate. Not available for uploaded temperature with the elevation correction off.",
  err_t_lapse_rate_range: "Temperature lapse rate must be a positive number from 0.3 to 0.9 °C per 100 m.",
  err_t_lapse_rate_tlapse_range: "The temperature lapse rate {rate} °C per 100 m lies outside the TLAPSE calibration range of this job ({low} to {up} °C per 100 m).",
  err_t_lapse_rate_upload_off: "The temperature lapse rate has no effect on uploaded temperature with the elevation correction off; leave it blank or turn the correction on.",
  advanced_status_prcp_bilinear: "Precipitation bilinear",
  advanced_status_tem_nearest: "Temperature nearest neighbour",
  advanced_status_t_lapse_rate: "Lapse rate {rate} °C per 100 m",
  advanced_tab_glacier: "Glacier",
  glacier_geometry_heading: "Glacier geometry",
  glacier_area_method: "Annual glacier area change",
  glacier_area_delta_h: "Δh curves, Huss et al. 2010 (default)",
  glacier_area_va_glacier: "Volume-area scaling of the whole glacier",
  glacier_area_row: "Volume-area scaling of each glacier row (SPHY scheme)",
  glacier_area_method_help: "Area never grows in any method. Δh spreads the net loss of a glacier over its rows with empirical curves; at coarse grids the area falls in blocks, so use it for basin totals, not for the retreat of one glacier.",
  glacier_freeze_until_year: "Keep the glacier geometry fixed until the year",
  glacier_freeze_help: "Blank = off (default). Area stays at the inventory until 1 January of this year, and through the spin-up the ice does too; melt, runoff and recharge are still simulated. Allowed from the simulation start year to the year after the simulation end year.",
  scf_observation_heading: "Snow cover observation",
  scf_min_valid_fraction: "Smallest clear-sky share of a month",
  scf_min_valid_fraction_help: "Months with a smaller clear-sky share are left out of the snow cover calibration. Blank = 0.4 (default); allowed 0 to 0.9; 0 keeps every month. Used only when snow cover is calibrated.",
  err_glacier_freeze_year: "The glacier freeze year must be a whole year from the simulation start year to the year after the simulation end year.",
  err_scf_min_valid_fraction: "The snow cover clear-sky share must be a number from 0 to 0.9.",
  advanced_status_area_va_glacier: "Glacier area: whole-glacier scaling",
  advanced_status_area_row: "Glacier area: per-row scaling",
  advanced_status_glacier_freeze: "Glacier geometry fixed until {year}",
  advanced_status_scf_valid: "Snow cover clear-sky share {value}"
};

// Russian interface text; the keys of TEXT.
const TEXT_RU = {
  dem_map_role: "Клик по карте добавляет",
  dem_map_outlet: "Точка выхода / центр поиска",
  dem_map_required: "Обязательная верхняя точка (R)",
  dem_map_excluded: "Исключённая верхняя точка (X)",
  dem_map_undo: "Удалить последнюю точку этой группы",
  dem_map_help: "Перед добавлением точек приблизьте карту к реке. Точки R должны стекать к точке выхода, точки X — нет. Поля координат обновляются автоматически.",
  dem_constraints: "Граница: ограничения по леднику и верхним участкам реки",
  advanced_tab_delineation: "Выделение бассейна",
  advanced_tab_parameters: "Параметры модели",
  advanced_status_default: "Настройки по умолчанию",
  advanced_status_small_dem: "Малые бассейны: локальная ЦМР",
  advanced_status_small_off: "Малые бассейны: только MERIT-Basins",
  advanced_status_parameters: "Изменено параметров: {count}",
  small_basin_method: "Малые ледниковые бассейны",
  small_basin_merit: "Исходные направления стока MERIT (~90 м, по умолчанию)",
  small_basin_dem: "Локальная ЦМР (SRTM 90 м)",
  small_basin_off: "Выкл.: только векторное выделение MERIT-Basins",
  small_basin_dem_grid_hint: "Локальная ЦМР строит модель только с разрешением 90 м, для бассейнов до {local_dem_grid_limit} ячеек модели (около {local_dem_grid_area_km2} км²); MERIT и «Выкл.» используют общий предел {hard_grid_limit} ячеек.",
  gmb_source_label: "Наблюдения GMB",
  gmb_source_hugonnet: "Hugonnet et al. (2021): геодезические, глобальные, 2000-2020",
  gmb_source_barandun: "Barandun et al. (2021): годовые, Тянь-Шань и Памир, 2000-2019",
  gmb_barandun_period: "Годовые значения Barandun используются как один период: {period} (гидрологический год 1999/00 = год модели 2000; err 0.37 м в.э./год)",
  gmb_barandun_weak: "Неопределённость Barandun ±0,37 м в.э./год примерно равна сигналу многих бассейнов (Gunt: −0,31), поэтому ограничение по GMB слабое.",
  gmb_barandun_fallback: "Бассейны без ледников Barandun или с ледниками Barandun менее 10 % площади оледенения используют Hugonnet (с предупреждением в журнале сборки).",
  gmb_barandun_outside: "Точка выхода находится вне ледников Barandun (Тянь-Шань и Памир): для этого бассейна будет использован Hugonnet et al. (2021).",
  err_gmb_barandun_years_range: "Годы GMB ледников должны быть в пределах периода Barandun et al. (2021) {barandun_year_min}-{barandun_year_max}.",
  small_basin_help: "Используется, когда точка выхода замыкает небольшой ледниковый верхний водосбор. MERIT и ЦМР SRTM имеют разрешение 3″ и могут пропускать ледниковые водосборы меньше 1 км²; если предпросмотр неверен, загрузите свою границу на шаге проверки.",
  parameter_table_help: "Начальные значения используются в каждом запуске модели; диапазон и переключатель «Калибровать» относятся к автокалибровке (единицы PEST, кроме PG в % на 100 м и TLAPSE в °C на 100 м). Поправки метеоданных (PCF, GPCF, PG, TEM, TLAPSE) берут начальное значение из метеоданных. PG фиксирован на 0 (без перераспределения по высоте); если отмечен, калибруется от 0,1 % до 35 % на 100 м (log), начиная с 2 %.",
  parameter_col_name: "Параметр",
  parameter_col_unit: "Единица",
  parameter_col_calibrate: "Калибровать",
  parameter_col_initial: "Начальное",
  parameter_col_low: "Нижняя граница",
  parameter_col_up: "Верхняя граница",
  parameter_unit_pg1: "% на 100 м",
  parameter_unit_tlapse: "°C на 100 м (выше холоднее)",
  parameter_from_forcing: "из метеоданных",
  parameter_model_value: "в модели",
  parameter_table_unavailable: "Не удалось загрузить таблицу параметров.",
  parameter_range_locked: "Нижняя и верхняя границы зафиксированы для корректности параметров и не могут быть изменены.",
  parameter_error_number: "{name}: введите число для начального значения.",
  parameter_error_range: "{name}: начальное значение должно быть внутри диапазона.",
  advanced_options_title: "Дополнительные параметры",
  advanced_options_hint: "Необязательно. Значения по умолчанию подходят для большинства бассейнов.",
  advanced_options_reset: "Сбросить эту вкладку",
  advanced_options_done: "Готово",
  advanced_status_points: "Ограничения по верхним точкам включены",
  advanced_status_glacier: "Целевой ледник включён",
  dem_glacier: "MERIT с целевым ледником",
  dem_glacier_id: "Целевой ледник (ID RGI 6.0 или 7.0)",
  dem_glacier_fraction: "Минимальное перекрытие с каталогом ледников (0–1)",
  dem_glacier_help: "По исходным данным MERIT ищется ближайшая точка выхода вне ледника, водосбор которой покрывает заданную долю полигона целевого ледника из каталога. Координаты становятся центром поиска. Некоторые ледники стекают через несколько точек выхода; при невыполнимых ограничениях выделение останавливается. Это не является независимой проверкой границы.",
  dem_glacier_error: "Введите ID RGI 6.0 или RGI 7.0, долю больше 0 и не больше 1 и положительный радиус поиска точки выхода.",
  dem_mode: "Метод построения границы",
  dem_default: "Выделение по точке выхода (по умолчанию)",
  dem_points: "Локальная ЦМР с верхними точками",
  dem_points_help: "Введите точки на известных верхних участках русел, по одной паре долгота, широта в строке. Обязательные точки должны стекать к выбранной точке выхода, исключённые — нет. Координаты точки выхода становятся центром поиска. Чтобы сохранить и главную реку, и приток, добавьте верхнюю точку на каждом. Ограничения не являются независимой проверкой границы.",
  dem_required: "Обязательные верхние точки",
  dem_excluded: "Исключённые верхние точки (необязательно)",
  dem_point_radius: "Радиус привязки точек (м)",
  dem_outlet_radius: "Максимальный радиус поиска точки выхода (м)",
  dem_resolution_hint: "Для целевого ледника используется исходный MERIT (~90 м). Ограничения по верхним точкам используют заданную ЦМР. При невыполнимых ограничениях выделение останавливается.",
  dem_points_error: "Проверьте координаты верхних точек (долгота, широта в строке), добавьте хотя бы одну обязательную точку и укажите положительные радиусы привязки и поиска точки выхода.",
  dem_point_radius_help: "Каждая точка переносится в ячейку с наибольшей площадью водосбора в пределах этого расстояния, чтобы попасть на русло. Пусто = 500 м; для большинства точек подходит 200–1000 м. При слишком большом радиусе точка у слияния может перескочить на более крупную реку.",
  dem_outlet_radius_help: "Насколько далеко от координат точки выхода может оказаться точка выхода модели. Пусто = 1000 м. Значение должно быть меньше 4000 м — наименьшего окна ЦМР при выделении.",
  dem_points_grid_hint: "Модель строится только с разрешением 90 м, для бассейнов до {local_dem_grid_limit} ячеек модели (около {local_dem_grid_area_km2} км²).",
  dem_glacier_defaults: "Пустая доля = 0,90; пустой радиус поиска = 2000 м.",
  err_outlet_search_radius_max: "Максимальный радиус поиска точки выхода должен быть меньше 4000 м (наименьшее окно ЦМР при выделении).",
  app_title: "Hydro2Go",
  app_subtitle: "Автоматизированная платформа для гидрологического моделирования",
  guest_preview: "Гостевой просмотр",
  guest_submit_hint: "В гостевом режиме можно только просматривать интерфейс. Для отправки задачи войдите или зарегистрируйтесь.",
  account: "Аккаунт",
  account_access: "Доступ к аккаунту",
  email: "Электронная почта",
  display_name: "Имя",
  password: "Пароль",
  register: "Регистрация",
  guest: "Гость",
  login_register: "Вход / Регистрация",
  send_code: "Отправить код подтверждения",
  send_code_countdown: "Повторно через {seconds} с",
  verification_code: "Код подтверждения",
  verify_code_step: "Введите код подтверждения",
  or_continue_google: "Или войдите через Google",
  use_email_instead: "Использовать email",
  login: "Войти",
  logout: "Выйти",
  forgot_password: "Забыли пароль",
  reset_password: "Сбросить пароль",
  new_password: "Новый пароль",
  nav_workspace: "Новая задача",
  nav_tasks: "Мои задачи",
  nav_guide: "Руководство",
  nav_admin: "Администратор",
  need_help: "Нужна помощь?",
  contact_me: "Связаться с администратором",
  workflow_parameters: "Параметры",
  workflow_boundary: "Проверить границу",
  workflow_submit: "Отправка",
  next_generate_boundary: "Подтвердить",
  job_name: "Название задачи",
  job_name_hint: "Начинается с буквы; латинские буквы, цифры и подчёркивания, до 16 символов. Разные пользователи могут использовать одинаковое отображаемое имя.",
  precipitation_source: "Источник осадков",
  temperature_source: "Температура",
  modis_surface_label: "MODIS поверхность",
  modis_temperature_uncertainty: "Температура поверхности; дневные и ночные наблюдения приближенно задают среднее и диапазон. Облака и отличие от температуры воздуха создают неопределенность. Длительные пропуски останавливают подготовку.",
  chirts_temperature_warning: "CHIRTS-daily сильно завышает температуру в высоких горах: на Памире на высоте 3600 м примерно на 12 °C выше нормы метеостанции. Для высокогорных бассейнов выберите ERA5-Land, GLDAS или CFSv2.",
  satellite_precipitation_warning: "IMERG и GSMaP сильно занижают снегопады в высоких заснеженных горах: на Памире часто в несколько раз меньше, чем на станциях и в других продуктах. Для таких бассейнов лучше ERA5-Land, CHELSA или GLDAS.",
  resolution: "Разрешение модели",
  model_resolution_label: "Разрешение модели (рекомендуется 5 км)",
  local_grid_hint: "Малые ледниковые бассейны выделяются по MERIT (~90 м). Сетка модели сохраняет границу с долями площади и упрощённым стоком.",
  resolution_hint: "Рекомендуется 5 км. Не выбирайте высокое разрешение без необходимости: расчет будет намного медленнее и может быть отклонен при проверке администратором.",
  longitude: "Долгота точки выхода",
  latitude: "Широта точки выхода",
  coordinate_map_hint_parenthetical: "(можно выбрать на карте)",
  outlet_map: "Карта точки выхода",
  outlet_map_hint: "Нажмите на реку на карте или уточните координаты. Поддерживаемый диапазон: долгота 65-105, широта 25-49.",
  outlet_map_guidance: "Ставьте точку выхода на линию реки. Для малого ледникового водосбора проверьте предпросмотр границы; если она неверна, используйте ограничение по целевому леднику в дополнительных параметрах или загрузите свою границу.",
  supported_region_label: "Поддерживаемый регион: долгота 65-105, широта 25-49",
  start_year: "Год начала модели",
  end_year: "Год конца модели",
  spinup_years: "Годы разгона",
  spinup_years_hint: "Модель стартует в год начала; первые годы разгона рассчитываются, но не записываются. Вывод начинается с года начала + годы разгона. Нужно не менее 2 лет, чтобы запасы подземных вод вышли на стационарный режим до начала вывода; при 4 и более годах используется двухлетнее среднее. Снежному запасу высокогорных бассейнов обычно нужно 3-5 лет разгона; модель проверяет это и записывает output/snow_spinup_check.csv.",
  model_years: "Годы модели",
  model_start_year_hint: "Год начала моделирования. Первые годы разгона (по умолчанию 4, минимум 2) рассчитываются, но не записываются; вывод и периоды калибровки начинаются после них.",
  model_end_year_hint: "Год окончания моделирования. Данные ERA5-Land сейчас доступны до 2025 года.",
  admin_notice_title: "Сообщение администратора",
  admin_notice_body: "Ресурсы Hydro2Go HPC сейчас ограничены. Рекомендуется скачать пакет и выполнить автокалибровку локально.",
  data_sources_title: "Источники данных по умолчанию",
  data_sources_notice: "Выберите продукты осадков, температуры, почвы, землепользования и ледников.",
  data_source_precipitation: "Осадки",
  data_source_soil: "Почвенные данные",
  data_source_dem: "DEM",
  data_source_upload_option: "Загрузить свои данные…",
  data_source_user_upload: "Загружено пользователем",
  help_aria_job_name: "Справка: имя задачи",
  help_aria_resolution: "Справка: разрешение модели",
  help_aria_model_years: "Справка: годы модели",
  help_aria_spinup_years: "Справка: годы разгона",
  help_aria_outlet_map: "Справка: карта замыкающего створа",
  help_aria_auto_calibration: "Справка: автоматическая калибровка",
  help_aria_calibration_data: "Справка: данные для калибровки",
  help_aria_runoff_file: "Справка: файл стока",
  help_aria_runoff_years: "Справка: годы стока",
  help_aria_winter_months: "Справка: зимние месяцы",
  help_aria_snow_years: "Справка: годы снежного покрова",
  help_aria_gmb_years: "Справка: годы GMB",
  help_aria_own_gmb: "Справка: собственный баланс массы ледников",
  upload_after_boundary: "Файл загружается и проверяется после построения границы бассейна.",
  upload_format_prcp: "NetCDF (соглашения CF), суточные данные, регулярная сетка долготы/широты в градусах (degrees_east/degrees_north), 2° или мельче (рекомендуется 0,25° или мельче). Одна переменная pr, prcp, precip, precipitation или tp в mm/day (суточная сумма; mm, kg m-2 и kg m-2 d-1 равнозначны; kg m-2 s-1, mm s-1, m s-1, m и m/day пересчитываются). Один шаг в сутки, стандартный календарь, все дни лет модели включая раскрутку; более ранние годы помогают раскрутке подземных вод. Без пропусков около бассейна. Охват: бассейн плюс не менее 0,3°. Дополнительно: опорная высота данных как двумерная переменная orog (m) или z (геопотенциал, m2 s-2) на той же сетке. До 2 ГБ; большие файлы передаются частями. Данные остаются на своей сетке и интерполируются как ERA5-Land.",
  upload_format_temperature: "NetCDF (соглашения CF), суточные данные, регулярная сетка долготы/широты в градусах, 2° или мельче (рекомендуется 0,25° или мельче). Один файл с тремя переменными на одной сетке: средняя tas (или tmean, t2m), минимальная tasmin (или tmin) и максимальная tasmax (или tmax) в degC (K пересчитывается). Один шаг в сутки, стандартный календарь, все дни лет модели включая раскрутку, без пропусков около бассейна, охват: бассейн плюс не менее 0,3°. Дополнительно: orog (m) или z (m2 s-2) как опорная высота. До 2 ГБ; большие файлы передаются частями.",
  upload_format_dem: "Одноканальный GeoTIFF с системой координат (CRS), высоты в метрах и значение nodata (NaN допустим). Пиксель не грубее сетки модели (ячейки ледников тоже используют ЦМР: лучше около 100 м или мельче). Должна покрывать бассейн плюс max(5 км, 4 ячейки модели). До 2 ГБ; большие файлы передаются частями.",
  upload_format_debris: "Файл .zip с одним шейп-файлом (.shp, .shx, .dbf и .prj вместе; за один раз выбирается один файл) или .gpkg с одним слоем. Только полигоны, с системой координат (CRS). Не более 200 МБ и 500 000 объектов. Некорректные полигоны исправляются, данные перепроецируются в WGS 84 и обрезаются по области модели. Пиксели ледников вне полигонов считаются чистым льдом.",
  upload_format_thickness: "Один GeoTIFF с одним каналом, значения в метрах льда, с системой координат (CRS). NoData допускается, 0 м считается отсутствием данных; значения ниже 0 или выше 2000 м отклоняются. Не более 200 МБ. Ячейки ледников без значения заполняются из соседних ячеек, как в продуктах по умолчанию, а проверка покажет долю площади ледников, покрытую файлом. Масштабирование по объёму не применяется.",
  data_upload_review_title: "Ваши входные данные",
  data_upload_review_hint: "Загрузите файлы, выбранные в источниках данных. Каждый файл проверяется для этого бассейна и лет модели; задание можно отправить, когда все файлы приняты.",
  data_upload_kind_prcp: "Осадки",
  data_upload_kind_temperature: "Температура (средняя, минимальная, максимальная)",
  data_upload_kind_dem: "ЦМР",
  data_upload_kind_debris: "Моренный покров",
  data_upload_kind_thickness: "Толщина льда",
  data_upload_button: "Загрузить и проверить",
  data_upload_recheck: "Проверить снова",
  data_upload_choose_file: "Сначала выберите файл.",
  data_upload_too_large: "Файл больше {limit}.",
  data_upload_status_missing: "Ещё не загружен.",
  data_upload_status_receiving: "Загрузка… {percent}%",
  data_upload_status_validating: "Проверка {name}…",
  data_upload_status_valid: "Принят: {name} ({size}). {summary}",
  data_upload_status_rejected: "Отклонён: {name}. {reason}",
  data_upload_status_failed: "Загрузка не удалась. {reason}",
  data_upload_status_needs_revalidation: "Граница изменилась; {name} нужно проверить снова.",
  data_upload_notes: "Примечания: {text}",
  data_upload_previous_kept: "Используется принятый файл {name}.",
  data_upload_summary_forcing: "С {first} по {last}, сетка {step}°, лет до начала модели: {history}.",
  data_upload_summary_dem: "Пиксель около {size} м, высоты {min}–{max} м.",
  data_upload_summary_debris: "Полигонов в области модели: {count}, {area} км².",
  data_upload_summary_thickness: "{percent}% из {area} км² ледников в области модели имеют толщину; значения {min}–{max} м.",
  data_upload_summary_thickness_none: "В области модели нет ледников.",
  data_source_glacier_outlines: "Контуры ледников",
  data_source_debris_glacier: "Ледники, покрытые мореной",
  data_source_ice_thickness: "Толщина льда",
  data_source_land_use: "Землепользование",
  land_use_globcover2009: "GlobCover 2009 · 300 м (по умолчанию)",
  land_use_esacci_lc_2015: "ESA CCI Land Cover 2015 · 300 м",
  land_use_c3s_lc_2022: "Copernicus Land Cover 2022 · 300 м",
  land_use_worldcover_2021: "ESA WorldCover 2021 · 10 м",
  land_use_cgls_lc100_2019: "Copernicus CGLS-LC100 2019 · 100 м",
  soil_hihydrosoil: "HiHydroSoil v2.0 · 250 м (по умолчанию)",
  soil_soilgrids_sr2006: "SoilGrids 2.0 + Saxton & Rawls (2006) · 250 м",
  soil_source_note: "Полевая влагоёмкость — влажность при 33 кПа (Saxton & Rawls), а не при pF 2 (10 кПа), как в HiHydroSoil, поэтому она ниже. С поправкой на щебень (Saxton & Rawls, ур. 19–22) в каменистых горных почвах запас воды примерно на 30 % меньше, чем в HiHydroSoil. Ячейки без значений SoilGrids (в основном ледники и скалы выше ~4500 м) заполняются по ближайшим почвенным ячейкам.",
  soil_gravel_correction: "Поправка на щебень (Saxton & Rawls, ур. 19–22, рекомендуется)",
  guide_title: "Руководство",
  guide_hint: "Выберите раздел слева.",
  guide_loading: "Загрузка руководства...",
  guide_error: "Не удалось загрузить руководство. Обновите страницу.",
  auto_calibration: "Автокалибровка",
  auto_calibration_help: "Калибрует параметры модели по наблюдениям и возвращает лучший набор параметров. Большие бассейны могут быть отклонены, например более {auto_cal_grid_limit} ячеек.",
  calibration_title: "Данные для автокалибровки",
  calibration_hint: "Для общего и зимнего стока нужен CSV с наблюдениями стока. Без него отключите обе группы и калибруйте только снежный покров и баланс массы ледников.",
  calibration_run_target: "Где запускать автокалибровку",
  calibration_target_local: "Мой компьютер",
  calibration_target_local_hint: "Скачайте пакет и запустите автокалибровку на своем компьютере. Поддерживаются Windows, macOS и Linux. Подготовка начинается сразу после подтверждения границы, одобрение администратора не требуется. Рекомендуется для небольших бассейнов.",
  calibration_target_hpc: "Hydro2Go HPC",
  calibration_target_hpc_hint: "Запуск на ресурсах Hydro2Go HPC. Быстрее, но требуется одобрение администратора.",
  runoff_file: "CSV наблюдений стока (м³/с)",
  runoff_years: "Период калибровки общего стока (TR)",
  winter_runoff_years: "Период калибровки зимнего стока (WR)",
  winter_runoff_hint: "Задайте отдельный период при антропогенном влиянии на зимний сток.",
  runoff_range_hint: "Названия колонок CSV должны быть точно year, month, day, value для суточных данных или year, month, value для месячных; либо только date, value с датами YYYY-MM-DD (YYYY-MM для месячных). Колонки разделяются запятыми или точками с запятой. Расход указывается в м³/с (кубических метрах в секунду).",
  runoff_years_hint: "Период стока включает оба года: 2000-2010 = с 1 января 2000 по 31 декабря 2010 (11 лет). Период должен лежать в выходных годах и заканчиваться не позже года окончания модели.",
  snow_years: "Период калибровки снега",
  snow_range_hint: "Доля снежного покрова берется из MODIS Collection 6.1 (Terra MOD10A1 и Aqua MYD10A1, суточный NDSI_Snow_Cover); доступный период: {snow_year_min}-{snow_year_max}. Оба года включаются (2001-2010 = с 1 января 2001 по 31 декабря 2010); период также должен заканчиваться не позже года окончания модели.",
  gmb_years: "Период калибровки баланса массы ледников",
  gmb_range_hint: "Наблюдения геодезического баланса массы ледников взяты из Hugonnet et al. (2021): скорости изменения массы за {gmb_year_min}-{gmb_year_max}. Выбранные годы образуют один период с 1 января первого года до 1 января последнего, поэтому последний год не включается (2000-2020 = 20 календарных лет 2000-2019), в отличие от периодов стока и снега; поэтому период может заканчиваться на год позже года окончания модели. Периоды короче {gmb_short_period_years} лет получают предупреждение.",
  boundary_review_title: "Граница бассейна выглядит правильно?",
  upload_own_boundary: "Загрузить свою границу",
  upload_boundary_preview: "Загрузить и просмотреть",
  boundary_preview_hint: "Проверьте, что точка выхода стоит на нужной реке, основная площадь ледников включена и соседний крупный бассейн не захвачен. Небольшие отличия вдоль хребтов или краёв сетки допустимы. Если граница неверна, измените точку выхода или загрузите свою границу.",
  edit_parameters: "Вернуться к редактированию",
  boundary_discarded_for_edit: "Граница удалена. Измените точку выхода и отправьте снова.",
  confirm: "Подтвердить границу",
  submit_confirmed_job: "Граница верна, отправить задачу",
  job_submitted: "Задача отправлена. Проверьте статус в разделе Мои задачи.",
  job_queued: "Задача отправлена и поставлена в очередь из-за ограниченных ресурсов. Оставьте страницу открытой или проверяйте Мои задачи.",
  job_boundary_processing: "Задача отправлена. Сейчас система выделяет границу бассейна. Статус также доступен в разделе Мои задачи.",
  queue_eta: "Ожидание примерно {minutes} мин.",
  queue_overlay_body_ahead: "Перед вашей задачей {ahead} задач(и). Бассейн будет выделен примерно через {minutes} мин. Задача уже в разделе Мои задачи; можно уйти со страницы.",
  queue_jobs_ahead: "В очереди: впереди {ahead} задач(и)",
  worker_limits_title: "Рабочие процессы сервера",
  worker_limits_hint: "Сколько задач сервер сайта выполняет одновременно. Увеличивайте только при достаточной памяти.",
  worker_limit_active: "Всего одновременно",
  worker_limit_boundary: "Выделение бассейна",
  worker_limit_job: "Предобработка / отправка",
  worker_limits_save: "Сохранить",
  worker_limits_saved: "Сохранено. Применяется к следующей запускаемой задаче.",
  queue_overlay_close: "Мои задачи",
  boundary_queue_title: "Ожидание выделения бассейна",
  boundary_processing_title: "Выделение бассейна",
  boundary_ready_title: "Граница готова",
  boundary_ready_body: "Граница бассейна готова. Проверьте ее и подтвердите корректность.",
  boundary_failed_title: "Ошибка границы",
  err_runoff_file_required: "Для калибровки общего или зимнего стока загрузите CSV наблюдений стока (м³/с); без данных о стоке отключите обе группы стока и калибруйте только снежный покров и баланс массы ледников.",
  err_calibration_component_required: "Выберите хотя бы одну группу наблюдений (TR, WR, снег или баланс массы) для автокалибровки.",
  err_scf_unavailable: "Калибровка снежного покрова недоступна на этом сервере (Earth Engine не настроен); отключите её.",
  use_in_calibration: "Использовать",
  err_worker_limits: "Каждое значение должно быть целым от 1 до предела сервера.",
  gmb_periods_used: "Используемый период баланса массы",
  gmb_period_span: "{start}-{end} = с 1 января {start} до 1 января {end} (календарные годы {start}-{last}; последний год не включается)",
  model_years_moved_note: "Годы модели изменены с {old_start}-{old_end} на {start}-{end}, чтобы охватить периоды калибровки.",
  model_years_short_warning: "Предупреждение: модель охватывает только {years} лет ({start}-{end}, включая разгон); рекомендуется не менее {min_years} лет.",
  gmb_short_period_warning_neutral: "Предупреждение: {period} короче {gmb_short_period_years} лет; средний баланс массы короткого периода сильно зависит от отдельных лет.",
  gmb_short_period_warning: "Предупреждение: {period} короче {gmb_short_period_years} лет; средний баланс массы короткого периода сильно зависит от отдельных лет, а скорости Hugonnet et al. (2021) для периодов короче 5 лет интерполированы.",
  own_gmb_format: "Формат: CSV, одна строка на ледник. Первый столбец RGIId — ID выбранных контуров ледников: RGI 6.0 (например RGI60-13.10707) или RGI 7.0 (например RGI2000-v7.0-G-13-10707). Один столбец на период: 2010 = календарный 2010 год (с 1 января 2010 по 1 января 2011), 2000-2005 = средний годовой баланс с 1 января 2000 по 1 января 2005 (2000-2004). Значения в м в.э. в год. Необязательный столбец <период>_err (например 2010_err): погрешность этого значения в м в.э. в год. Зона нечувствительности калибровки = ровно ± err (пусто = 0, без зоны). Периоды короче {gmb_short_period_years} лет получают предупреждение.",
  own_gmb_label: "Свой баланс массы ледников (необязательно)",
  own_gmb_hint: "CSV, одна строка на ледник: первый столбец — ID RGI выбранных контуров (6.0 или 7.0), затем по столбцу на период (2010 = один календарный год, 2000-2005 = среднее за 2000-2004) в м в.э. в год, необязательные столбцы 2010_err (зона нечувствительности калибровки ± err; пусто = 0). Каждый ледник калибруется отдельно по своему смоделированному балансу вместо Hugonnet. Используются только периоды внутри лет GMB.",
  own_gmb_remove: "Удалить эту таблицу",
  own_gmb_loaded: "{name}: ледников: {count}; заменяет Hugonnet. Периоды внутри лет GMB: {periods}",
  own_gmb_none_inside: "{name}: ни один период не лежит внутри лет GMB",
  own_gmb_invalid: "Этот файл не является таблицей баланса массы ледников (первый столбец — ID RGI 6.0 или RGI 7.0 одного каталога, столбцы периодов).",
  own_gmb_too_large: "Таблица больше 200 КБ.",
  err_gmb_years_no_period: "Период баланса массы ледников должен охватывать хотя бы один год (последний год не включается: 2000-2001 = 2000 год).",
  grid_cells: "Ячейки сетки",
  grid_cells_estimated: "Ячейки сетки (оценка по площади)",
  area: "Площадь",
  jobs: "Мои задачи",
  jobs_hint: "Здесь показаны параметры, статус и ссылка на скачивание после завершения.",
  refresh: "Обновить",
  admin_title: "Проверка администратором",
  admin_hint: "Администратор может одобрять, останавливать и очищать записи задач.",
  admin_search: "Поиск",
  admin_search_placeholder: "Email, название задачи или ID",
  admin_status_filter: "Статус",
  admin_filter_all: "Все статусы",
  admin_select_all: "Выбрать все удаляемые записи",
  admin_delete_selected: "Удалить выбранные записи и файлы",
  admin_delete_selected_confirm: "Удалить выбранные записи задач вместе с локальными файлами, пакетами результатов, предпросмотрами и каталогами проектов на HPC? Это действие необратимо.",
  admin_no_selection: "Сначала выберите хотя бы одну запись.",
  admin_deleted_summary: "Удалено: {deleted}; пропущено: {skipped}.",
  admin_cleanup_generated_confirm: "Удалить созданные файлы (папки задач, пакеты результатов, предпросмотры) всех завершенных/отклоненных задач, а также лишние файлы и кеш? Нескачанные результаты будут потеряны. Записи задач сохраняются до конца срока хранения записей ({record_retention_days} дн.); активные задачи, возобновляемые задачи HPC и аккаунты не затрагиваются.",
  admin_cleanup_generated_summary: "Удалены файлы завершенных задач: {deleted}; лишних элементов: {orphans}; папок кеша: {pycache}.",
  admin_cleanup_local: "Удалить большие локальные файлы",
  admin_cleanup_remote: "Удалить каталоги HPC",
  admin_cleanup_local_confirm: "Удалить созданные локальные файлы выбранных завершённых задач? Записи задач сохранятся.",
  admin_cleanup_remote_confirm: "Удалить каталоги HPCCube выбранных завершённых задач? Записи задач и локальные загрузки сохранятся.",
  admin_cleanup_local_summary: "Локальные файлы удалены для задач: {done}; пропущено: {skipped}.",
  admin_cleanup_remote_summary: "Очистка HPC поставлена в очередь для задач: {done}; пропущено: {skipped}.",
  admin_waiting: "Ожидает одобрения",
  admin_queued: "В очереди",
  admin_running: "Выполняется",
  admin_failed: "Ошибка",
  admin_disk_used: "Занято на диске",
  admin_user_usage: "Хранилище и активные задачи пользователей",
  admin_queue_summary: "Очереди: границы {boundary}, выполнение {execution}, HPC {hpc}",
  admin_storage_summary: "Файлы Hydro2Go {runtime}; результаты {results}; свободно на диске {free}",
  admin_overview_updated: "Обновлено {time}",
  admin_user_usage_row: "задач: {jobs}, активных: {active}, {bytes}",
  admin_job_details: "Сведения о задаче",
  admin_details: "Сведения / журналы",
  admin_retry: "Повторить неудачную задачу",
  admin_retry_confirm: "Повторить эту неудачную задачу? Если действующие ID задач Slurm ещё существуют, мониторинг возобновится без повторной отправки; иначе по возможности будут повторно использованы готовые результаты предобработки.",
  admin_retry_submitted: "Неудачная задача снова поставлена в очередь выполнения.",
  admin_monitor_resumed: "Мониторинг возобновлён с существующими ID задач Slurm. Новая задача HPC не отправлялась.",
  admin_error_summary: "Сводка ошибок",
  admin_preprocess_log: "Журнал предобработки",
  admin_hpc_log: "Журнал HPC",
  admin_boundary_log: "Журнал границы",
  admin_preprocess_warnings: "Предупреждения предобработки",
  admin_preprocess_warnings_none: "Предупреждений не зафиксировано.",
  admin_slurm_manager: "Менеджер Slurm",
  admin_slurm_agents: "Агенты Slurm",
  admin_hpc_state: "Состояние HPC",
  admin_hpc_elapsed: "Прошло",
  admin_last_checked: "Последняя проверка",
  admin_local_size: "Локальные файлы задачи",
  execution_queue_position: "Позиция в очереди выполнения: {position}",
  hpc_status_detail: "HPC {state}; manager {manager}; agents {agents}; прошло {elapsed}; проверено {checked}",
  hpc_connection_retrying: "Соединение с HPC временно недоступно; мониторинг повторится автоматически.",
  logged_in_as: "Вошли как",
  logged_out: "Вы вышли.",
  prototype_code_returned: "Email не настроен. Локальный тестовый код",
  prototype_email_mode: "Сервер работает в тестовом режиме email, реальное письмо не отправлено.",
  verification_code_sent: "Код подтверждения отправлен. Проверьте email.",
  request_failed: "Запрос не выполнен.",
  no_jobs: "Задач пока нет.",
  login_required_short: "Сначала войдите.",
  boundary_confirmation_required: "Граница готова",
  boundary_queued: "Граница в очереди",
  boundary_generating: "Создание границы",
  status_boundary_ready_detail: "Граница готова. Откройте и подтвердите ее, чтобы запустить задачу. Одобрения администратора затем ждут только задачи с калибровкой на Hydro2Go HPC.",
  waiting_admin_approval: "Ожидает одобрения",
  processing: "Выполняется",
  completed: "Завершено",
  rejected: "Отклонено",
  status_label_boundary_failed: "Ошибка построения границы",
  status_label_preprocess_failed: "Ошибка предобработки",
  status_label_worker_failed: "Сбой выполнения",
  status_label_hpc_failed: "Ошибка калибровки на HPC",
  status_label_hpc_submission_failed: "Ошибка отправки на HPC",
  status_label_resource_limited: "Превышен лимит ресурсов",
  status_label_user_cancelled: "Отменено",
  status_label_admin_cancelled: "Отменено администратором",
  status_label_admin_rejected: "Не одобрено администратором",
  status_label_draft_expired: "Срок подтверждения границы истёк",
  failed: "Ошибка",
  expired: "Истекло",
  view_boundary: "Показать границу",
  download: "Скачать результат",
  download_in_progress: "Загрузка. Не закрывайте страницу.",
  download_paused: "Загрузка приостановлена. Не закрывайте страницу для продолжения.",
  download_resume: "Продолжить",
  download_cancel: "Отменить загрузку",
  download_cancelled: "Загрузка отменена.",
  download_changed: "Архив изменился. Продолжите для загрузки нового архива с начала.",
  download_interrupted: "Загрузка прервана.",
  download_saved: "Файл передан браузеру для сохранения.",
  download_expires_in: "Ссылка истекает примерно через {days} дн. Сохраните пакет до автоматического удаления.",
  download_expired: "Результат не был скачан вовремя и удален после {result_retention_days}-дневного срока хранения. Запись задачи сохранена.",
  status_waiting_detail: "Администратор проверит задачу перед запуском.",
  status_boundary_generating_detail: "Создается граница бассейна. Оставьте страницу открытой или проверьте Мои задачи позже.",
  admin_review_large_auto: "Примечание: автокалибровка выше порога проверки {auto_cal_grid_limit} ячеек.",
  status_running_preprocess_detail: "Оценка времени: несколько минут для предварительной обработки.",
  status_running_auto_detail: "Оценка времени: 3-6 часов для автокалибровки. Чем выше разрешение, тем дольше.",
  status_running_local_auto_detail: "Готовится пакет для локальной автокалибровки. После скачивания запустите его на своем компьютере.",
  status_completed_detail: "Пакет результатов готов.",
  status_completed_local_auto_detail: "Пакет для локальной автокалибровки готов.",
  running_for: "Выполняется около {minutes} мин",
  terminate: "Остановить задачу",
  terminate_confirm: "Остановить эту задачу? Локальный и удаленный процессы будут остановлены при возможности.",
  delete_job: "Удалить запись",
  grid_limit_suggest_coarser: "Нажмите «Скопировать настройки в новую задачу» и выберите разрешение модели {suggested} или грубее либо точку выхода выше по течению.",
  grid_limit_suggest_local_dem: "Этот способ выделения строит модель только с разрешением 90 м: нажмите «Скопировать настройки в новую задачу» и выберите точку выхода выше по течению или способ по умолчанию с разрешением {suggested} или грубее.",
  grid_limit_suggest_upstream: "Нажмите «Скопировать настройки в новую задачу» и выберите точку выхода выше по течению.",
  copy_job_settings: "Скопировать настройки в новую задачу",
  copy_job_done: "Настройки {name} скопированы в форму под новым именем. Проверьте их, при необходимости снова загрузите файл стока и отправьте.",
  delete_job_confirm: "Удалить эту запись задачи и локальные файлы? После удаления имя задачи можно использовать снова.",
  job_deleted: "Запись задачи удалена.",
  download_shp: "Скачать SHP",
  approve: "Одобрить и запустить",
  reject: "Отклонить",
  reject_reason_prompt: "Причина отклонения",
  job_type: "Тип",
  registered_email: "Эл. почта регистрации",
  submitted_at: "Отправлено",
  auto_calibration_hpc_short: "Автокалибровка - HPC",
  auto_calibration_local_short: "Автокалибровка - локально",
  preprocess_only: "Только предварительная обработка",
  no: "нет",
  csv_ok: "Найдены годы",
  csv_missing_year: "Не удалось определить годы. Используйте колонки year, month, value или year, month, day, value либо только date (YYYY-MM-DD) и value.",
  csv_missing_value: "В этом CSV нет колонки value. Используйте колонки year, month, day, value (или year, month, value) либо date и value, разделённые запятыми или точками с запятой. Найденные колонки: {columns}.",
  csv_read_failed: "Не удалось прочитать CSV.",
  processing_title: "Пожалуйста, подождите",
  processing_boundary_body: "Hydro2Go выделяет бассейн с учетом выбранного разрешения модели. Обычно это занимает не более 3 минут.",
  processing_resolution_hint: "Чем выше разрешение модели, тем дольше обычно выполняется расчет.",
  submitting: "Создание границы...",
  boundary_geojson_missing: "GeoJSON границы пока недоступен.",
  err_valid_email: "Требуется корректный email.",
  err_password_rule: "Пароль должен быть не короче 8 символов и содержать буквы и цифры.",
  err_email_registered: "Этот email уже зарегистрирован.",
  email_registered_login: "Этот email уже зарегистрирован. Войдите вместо повторной регистрации.",
  err_google_not_configured: "Вход через Google не настроен.",
  err_google_credential_required: "Требуются учетные данные Google.",
  err_google_verify_failed: "Не удалось проверить вход через Google.",
  err_code_not_found: "Код подтверждения не найден.",
  err_code_expired: "Срок действия кода истек.",
  err_code_attempts: "Слишком много попыток. Запросите новый код.",
  err_code_incorrect: "Код подтверждения неверен.",
  err_email_code_required: "Требуются email и код подтверждения.",
  err_user_not_found: "Пользователь не найден.",
  err_email_required: "Требуется email.",
  err_email_not_registered: "Email не зарегистрирован.",
  err_email_reset_required: "Требуются email и код сброса.",
  err_email_password_required: "Требуются email и пароль.",
  err_invalid_login: "Неверный email или пароль.",
  err_email_not_verified: "Email не подтвержден.",
  err_login_required: "Требуется вход.",
  err_local_network_grid: "Эта граница построена по локальной DEM, и модель можно собрать только на той же сетке. Вернитесь к редактированию и задайте это разрешение (см. примечание в проверке) или выберите другой способ.",
  status_restart_owner: "Сервер перезапустился во время выполнения задачи. Администратор проверит её и запустит снова.",
  nav_kicker: "РАБОЧАЯ ОБЛАСТЬ",
  job_name_cut_note: "Название задачи не длиннее 16 символов: остальное обрезано.",
  err_forcing_years: "годы модели {start}-{end}, включая разгон, должны лежать в его годах {first}-{last}. Измените годы модели или выберите другой источник.",
  session_expired: "Сеанс завершён. Войдите снова; форма останется без изменений.",
  err_runoff_bad_date: "CSV стока: в строке {row} дата, которой не существует ({detail}).",
  err_ihu_quality: "Сетка модели не может достаточно точно повторить контур этого бассейна. Выберите более мелкое разрешение модели или точку выхода ниже по течению (бассейн больше); если «Малые ледниковые бассейны» выключены, верните исходные направления стока MERIT — их контур сетка может повторить лучше. «Скопировать настройки в новую задачу» сохранит остальные настройки.",
  err_runoff_group_constant_wr: "CSV стока: зимний сток (WR) в месяцы {months} за {years} — одно постоянное значение ({value} м³/с). Калибровка не может задать вес ряду без изменений: загрузите наблюдённые значения или отключите WR.",
  err_runoff_group_constant_tr: "CSV стока: общий сток (TR) за {years} — одно постоянное значение ({value} м³/с). Калибровка не может задать вес ряду без изменений: загрузите наблюдённые значения или отключите TR.",
  err_runoff_group_empty_wr: "В CSV стока нет значений в зимние месяцы {months} за {years} (WR). Выберите другие годы или месяцы либо отключите WR.",
  err_runoff_group_empty_tr: "В CSV стока нет значений за годы общего стока (TR) {years}. Выберите другие годы или отключите TR.",
  err_runoff_mixed_dates: "CSV стока: в строке {row} дата в другом формате, чем в первых строках ({detail}). Используйте везде YYYY-MM-DD, для месячных данных — YYYY-MM.",
  err_runoff_not_iso: "CSV стока: в строке {row} дата не в формате YYYY-MM-DD ({detail}). Запишите даты как YYYY-MM-DD (для месячных данных YYYY-MM) или используйте колонки year, month, day.",
  err_runoff_dup_date: "CSV стока: в строке {row} дата повторяется ({detail}). Каждая дата может встречаться один раз.",
  err_runoff_bad_value: "CSV стока: значение в строке {row} не является числом ({detail}). Оставляйте пропуски пустыми.",
  err_runoff_negative: "CSV стока: отрицательный расход в строке {row} ({detail}). Значения должны быть >= 0 м³/с; оставляйте пропуски пустыми, без кодов вроде -999.",
  err_job_forbidden: "У вас нет доступа к этой задаче.",
  err_job_name: "Название задачи должно начинаться с буквы и содержать только латинские буквы, цифры и подчёркивания (не более 16).",
  err_resolution_integer: "Разрешение модели должно быть целым числом.",
  err_resolution_multiple: "Выберите один из поддерживаемых вариантов разрешения.",
  err_coordinates_number: "Долгота и широта точки выхода должны быть числами.",
  err_coordinates_range: "Точка выхода вне поддерживаемого региона Hydro2Go: долгота 65-105, широта 25-49.",
  err_years_integer: "Годы моделирования должны быть целыми числами.",
  err_years_order: "Год начала моделирования должен быть меньше или равен году окончания.",
  err_spinup_years: "Число лет разгона должно быть целым, не меньше 2, и оставлять хотя бы один год вывода.",
  err_calibration_before_spinup: "период должен начинаться не раньше первого года вывода (год начала + годы разгона): {year}.",
  err_model_year_range: "Годы модели должны быть в поддерживаемом диапазоне ERA5-Land: 1951-2025.",
  err_purpose_required: "Требуется цель задачи.",
  err_grid_limit: "Задача превышает лимит {hard_grid_limit} ячеек. Напишите администратору для особых случаев.",
  err_grid_too_small: "Бассейн меньше одной ячейки модели при выбранном разрешении. Выберите outlet ниже по течению или более детальное разрешение модели.",
  err_job_exists: "Имя задачи уже существует. Удалите старую запись в разделе Мои задачи или выберите другое имя.",
  err_running_delete: "Выполняющиеся задачи нельзя удалить. Попросите администратора сначала остановить задачу.",
  err_runoff_too_large: "CSV со стоком слишком большой.",
  err_runoff_no_values: "В CSV стока нет пригодных числовых значений.",
  err_runoff_years_order: "Начальный год калибровки стока должен быть не больше конечного.",
  err_runoff_years_csv_range: "Годы калибровки стока должны быть внутри диапазона загруженного CSV.",
  err_runoff_years_no_overlap: "Ни один год загруженного CSV стока не входит в годы выбранных данных форсинга. Выберите другие данные форсинга или другой CSV.",
  err_rate_limit: "Слишком много запросов. Подождите и попробуйте снова.",
  err_active_job_limit: "Ресурсы ограничены. У пользователя может быть максимум {active_job_limit} активные задачи.",
  err_auto_grid_limit: "Автокалибровка с более чем {auto_cal_grid_limit} ячейками требует внимательной проверки администратора.",
  err_boundary_timeout: "Генерация границы превысила {boundary_timeout_minutes} мин. Бассейн, вероятно, слишком большой для текущих ресурсов.",
  err_maintenance: "Hydro2Go сейчас на обслуживании. Попробуйте позже.",
  err_admin_login: "Требуется вход администратора.",
  err_reject_reason: "Требуется причина отклонения.",
  err_no_job_selection: "Сначала выберите хотя бы одну запись задачи.",
  err_not_found: "Не найдено.",
  approve_submit: "Одобрить и отправить",
  smart_tune_on: "Smart Tune включён.",
  smart_tune_off: "Smart Tune выключен.",
  smart_tune_enable: "Включить Smart Tune",
  maintenance_title: "Режим обслуживания",
  maintenance_enable: "Включить обслуживание",
  maintenance_disable: "Выключить обслуживание",
  maintenance_enabled: "Обслуживание включено. Регистрация и новые задачи отключены.",
  maintenance_disabled: "Обслуживание выключено. Регистрация и новые задачи разрешены.",
  maintenance_banner_title: "Сайт на обслуживании",
  maintenance_banner_body: "Hydro2Go сейчас на обслуживании. Регистрация и новые задачи приостановлены, но администратор может войти.",
  check_boundary: "Проверить границу",
  maintenance_status_unknown: "Статус неизвестен.",
  create_account: "Создать аккаунт",
  login_hint: "Войдите для отправки задач и просмотра результатов.",
  register_hint: "Создайте аккаунт Hydro2Go с помощью email.",
  recovery_hint: "Подтвердите email, чтобы задать новый пароль Hydro2Go.",
  change_hint: "Введите текущий пароль и выберите новый.",
  display_name_optional: "Имя (необязательно)",
  password_rules: "8–128 символов, включая латинскую букву и цифру.",
  password_rules_met: "Пароль соответствует требованиям.",
  show_password: "Показать",
  hide_password: "Скрыть",
  close_dialog: "Закрыть окно",
  complete_registration: "Подтвердить и завершить регистрацию",
  code_help: "Код действует 10 минут. Проверьте спам. После повторной отправки используйте последний код.",
  code_sent_to: "Код отправлен на {email}.",
  send_reset_code: "Отправить код сброса",
  reset_notice: "Если {email} зарегистрирован, код отправлен. Проверьте входящие и спам.",
  confirm_password: "Повторите новый пароль",
  current_password: "Текущий пароль",
  change_password: "Изменить пароль",
  save_password: "Сохранить пароль",
  back_to_login: "Вернуться ко входу",
  no_current_password: "Забыли пароль или входите через Google? Восстановить по email.",
  password_logout_notice: "Все устройства выйдут из аккаунта. Войдите снова с новым паролем.",
  password_saved_login: "Пароль обновлён. Все сеансы завершены. Войдите снова.",
  registration_complete_login: "Регистрация завершена. Войдите с вашим паролем.",
  auth_working: "Подождите…",
  auth_maintenance: "Обслуживание: регистрация и восстановление по email приостановлены. Вход и смена пароля доступны.",
  confirm_password_mismatch: "Пароли не совпадают.",
  err_current_password: "Текущий пароль неверен.",
  err_password_same: "Новый пароль должен отличаться от текущего.",
  err_password_changed: "Пароль изменён в другом сеансе. Войдите снова.",
  err_password_long: "Не более 128 символов.",
  err_required_field: "Заполните это поле.",
  err_code_format: "Введите шестизначный код.",
  unverified_recovery: "Email не подтверждён. Используйте восстановление пароля для подтверждения email.",
  winter_months: "Зимние месяцы (WR)",
  winter_months_hint: "Месяцы зимнего стока (WR), используемые при калибровке. Укажите список, например 11,12,1,2, или диапазон через Новый год, например 10-3. Если поле пустое, используется значение по умолчанию {default_winter_months}.",
  err_winter_months: "Зимние месяцы задаются диапазоном через Новый год, например 10-3 (не более 6 месяцев), или списком месяцев 1-12, например 11,12,1,2 (каждый месяц один раз, не все 12).",
  err_internal: "Внутренняя ошибка сервера. Повторите позже или свяжитесь с администратором.",
  simulated_banner_title: "Тестовый режим",
  simulated_banner_body: "Этот сервер не выполняет полный процесс моделирования, результаты только для тестирования:",
  simulated_boundary: "границы бассейнов — синтетические предпросмотры, а не реальное выделение",
  simulated_preprocess: "предобработка только записывает конфигурацию (пробный запуск)",
  simulated_hpc: "калибровка на HPC только записывает план отправки (пробный запуск)",
  outlet: "Точка выхода",
  csv_rows: "строк: {count}",
  boundary_upload_select: "Выберите ZIP с Shapefile или GeoJSON размером до 10 МБ.",
  boundary_upload_generating: "Строится сеть стока внутри границы…",
  boundary_upload_ready: "Загруженная граница готова. Проверьте точку выхода и охват, затем подтвердите отправку.",
  boundary_upload_suggest_grid: "Попробуйте сетку модели {suggested} м и загрузите снова. Это оценка; число ячеек нужно проверить заново. Загруженный полигон при смене сетки сохраняется.",
  boundary_edit_zoom_in: "Приблизьте карту, чтобы перемещать вершины.",
  boundary_edit_start: "Изменить на карте",
  boundary_edit_undo: "Отменить",
  boundary_edit_discard: "Сбросить изменения",
  boundary_edit_save: "Сохранить и пересчитать",
  boundary_edit_exit: "Выйти из редактирования",
  boundary_edit_exit_confirm: "Отменить изменения границы?",
  boundary_edit_help: "Перетащите вершину, чтобы сдвинуть её; перетащите середину стороны, чтобы добавить вершину; нажмите на вершину, чтобы удалить её. Заменяются только изменённые участки, остальная часть сохраняет полный контур (пунктир).",
  boundary_edit_status: "Показано вершин: {count} · площадь около {area} км² (изменение около {percent} %)",
  boundary_edit_self_intersects: "Контур пересекает сам себя.",
  boundary_edit_outlet_moves: "Точка выхода вне этого контура: при сохранении она переместится в ближайшую ячейку границы, и модель направит сток в эту ячейку.",
  boundary_edit_overlaps_part: "Контур перекрывает другую часть границы.",
  boundary_edit_other_parts: "Вы редактируете самую большую часть; остальные части ({count}) не меняются.",
  boundary_edit_too_few: "Нужно не менее 3 вершин.",
  boundary_edit_no_outlet: "Точка выхода этой границы неизвестна, поэтому её нельзя изменить на карте. Нажмите «Скачать SHP», измените границу в ГИС и отправьте её через «Загрузить свою границу».",
  boundary_edit_cells: "ячеек модели: {cells}",
  boundary_edit_grid_limit_server: "Изменённая граница покрывает {cells} ячеек модели — больше предела {limit}. Уменьшите границу или выберите более грубую сетку.",
  boundary_edit_grid_limit: "Изменённая граница занимает {cells} ячеек модели — больше предела {limit}. Уменьшите её или выберите более грубую сетку.",
  boundary_edit_outside_region: "Вершина находится вне поддерживаемой области.",
  boundary_edit_holes: "В границе есть отверстия. Редактор на карте меняет только контуры без отверстий, поэтому эту границу изменить нельзя. Нажмите «Скачать SHP», измените границу в ГИС и отправьте её через «Загрузить свою границу».",
  boundary_edit_unsupported: "Эту границу нельзя изменить на карте. Нажмите «Скачать SHP», измените границу в ГИС и отправьте её через «Загрузить свою границу».",
  boundary_edit_loading: "Загружается инструмент редактирования…",
  boundary_edit_load_failed: "Не удалось загрузить инструмент редактирования. Загрузите файл границы.",
  boundary_edit_load_timeout: "Инструмент редактирования не загрузился за 20 с (сеть может блокировать cdnjs.cloudflare.com). Повторите попытку или загрузите файл границы.",
  boundary_edit_routing_note: "Изменённая граница используется как нарисована, без гидрологической проверки; весь сток внутри неё направляется к выбранной точке выхода по упрощённой сети.",
  boundary_edit_ready: "Изменённая граница готова. Проверьте точку выхода и охват, затем подтвердите отправку.",
  boundary_review_map_edit: "Граница изменена на карте; внутри неё используется упрощённая сеть стока.",
  err_calibration_after_model_end: "период должен заканчиваться не позже года окончания модели: {year}.",
  err_calibration_years_order: "начальный год должен быть не больше конечного.",
  err_snow_years_range: "годы снежного покрова (MODIS) должны быть в пределах {snow_year_min}-{snow_year_max}.",
  err_gmb_years_range: "годы баланса массы ледников (Hugonnet) должны быть в пределах {gmb_year_min}-{gmb_year_max}.",
  fix_field_hint: "Исправьте выделенное поле.",
  user_cancel: "Отменить задачу",
  user_cancel_confirm: "Отменить эту задачу? Запущенная сборка будет остановлена, задача закрыта; позже ее можно отправить снова.",
  user_cancel_done: "Задача отменена.",
  msg_cancelled_by_user: "Отменено вами.",
  msg_cancelled_by_owner: "Отменено пользователем.",
  msg_cancelled_by_admin: "Отменено администратором.",
  err_confirm_state: "Эта задача больше не ожидает подтверждения границы.",
  err_cancel_state: "Отменить можно только ожидающие или выполняющиеся задачи.",
  err_job_submit_daily_limit: "Достигнут дневной лимит: не более {limit} принятых отправок задач на пользователя за 24 часа (отклоненные формы не считаются). Повторите позже или свяжитесь с администратором.",
  admin_cleanup_generated_expired: "Очистить просроченные файлы",
  admin_cleanup_generated_expired_confirm: "Удалить созданные файлы (папки задач, пакеты результатов, предпросмотры) завершенных задач, срок скачивания которых ({result_retention_days} дн.) истек, а также лишние файлы и кеш? Пакеты в пределах срока сохраняются.",
  admin_cleanup_generated_all: "Очистить все созданные файлы",
  admin_cleanup_generated_skipped: "Сохранено завершенных задач в пределах срока скачивания: {count}.",
  admin_cleanup_caches: "Очистить кеш",
  admin_cleanup_caches_confirm: "Удалить кеш векторов ледников RGI и кеш numba? Следующие задачи создадут их заново. Кеш снежного покрова MODIS сохраняется. Недоступно, пока выполняются задачи.",
  admin_cleanup_caches_summary: "Удалено элементов кеша: {count}; освобождено {bytes} (кеш MODIS сохранен).",
  admin_cache_summary: "Кеш: RGI {glacier}, numba {numba}, MODIS {modis}, границы {boundary} ({boundaries})",
  admin_cache_not_configured: "не настроен",
  admin_retry_boundary_confirmation: "Задача возвращена владельцу: перед запуском границу нужно подтвердить заново.",
  admin_retry_waiting_approval: "Задача снова в очереди на одобрение: одобрите ее (с выбором Smart Tune), чтобы отправить на HPC.",
  admin_retry_boundary_queued: "Сначала граница бассейна будет создана заново.",
  admin_warning_orphan_build: "Перезапуск сервера: предыдущую сборку не удалось подтвердить остановленной. Проверьте хост перед одобрением.",
  admin_warning_interrupted_submission: "Перезапуск сервера во время отправки на HPC: перед новой отправкой ее задания Slurm отменяются.",
  admin_warning_resource_override: "Решение администратора: задача была отклонена лимитом ресурсов и повторена администратором.",
  glacier_pick_on_map: "Выбрать на карте",
  glacier_pick_start: "Выбрать целевой ледник на карте",
  glacier_pick_stop: "Завершить выбор",
  glacier_pick_hint: "Нажмите на контур ледника, чтобы сделать его целевым; точка выхода не сдвигается. Esc или «Завершить выбор» — выход.",
  glacier_pick_tooltip_hint: "нажмите, чтобы выбрать",
  glacier_pick_hint_short: "Нажмите на ледник, чтобы выбрать его (точка выхода не сдвигается).",
  glacier_pick_nothing: "В пределах 300 м от этой точки нет ледника {inventory}.",
  glacier_pick_selected: "Целевой ледник: {glacier}.",
  glacier_map_zoom: "Приблизьте карту (масштаб 11 и крупнее), чтобы показать контуры ледников {inventory}.",
  glacier_map_loading: "Загрузка контуров ледников…",
  glacier_map_shown: "Показано ледников {inventory}: {count}.",
  glacier_map_truncated: "Показаны {count} крупнейших ледников {inventory}; приблизьте карту, чтобы увидеть меньшие.",
  glacier_map_none: "В этой области нет ледников {inventory}.",
  glacier_map_error: "Не удалось загрузить контуры ледников: {error}",
  glacier_inventory_unavailable: "На этом сервере нет каталога ледников выбранных контуров.",
  glacier_service_busy: "Сервис контуров ледников занят; повторите попытку чуть позже.",
  data_upload_file_prcp: "Файл осадков (NetCDF)",
  data_upload_file_temperature: "Файл температуры (NetCDF)",
  data_upload_file_dem: "Файл ЦМР (GeoTIFF)",
  data_upload_file_debris: "Файл моренного покрова (.zip с шейп-файлом или .gpkg)",
  data_upload_file_thickness: "Файл толщины льда (GeoTIFF)",
  data_upload_status_queued: "Ожидание завершения другой проверки: {name}…",
  data_upload_cancel: "Отмена",
  data_upload_cancelled: "Загрузка отменена.",
  data_upload_resuming: "Соединение прервано; продолжение с {percent}%…",
  data_upload_window_forcing: "Нужная область: долгота от {west} до {east}°, широта от {south} до {north}°. Обрезка большого файла по ней уменьшает его (файлы больше {limit} передаются частями):",
  data_upload_window_dem: "Нужная область: долгота от {west} до {east}°, широта от {south} до {north}°. Обрезка большой ЦМР:",
  data_upload_window_0_360: "Для долгот 0–360:",
  data_upload_reference_upload: "Опорная высота: {name} из файла.",
  upload_error_proxy_too_large: "Запрос слишком велик для соединения с сервером. Обновите страницу и загрузите снова (большие файлы передаются частями).",
  upload_error_network: "Соединение прервано.",
  upload_error_file_too_large: "Файл больше {limit}.",
  upload_error_job_quota: "Загрузки одного задания могут занимать не более {limit}.",
  upload_error_user_quota: "Загрузки всех ваших заданий могут занимать не более {limit}; сначала удалите старые задания или загрузки.",
  upload_error_site_quota: "На сервере сейчас максимальный объём загруженных данных; попробуйте позже.",
  upload_error_disk_full: "На сервере сейчас недостаточно свободного места; попробуйте позже.",
  upload_error_upload_in_progress: "Другая загрузка этого задания ещё выполняется.",
  upload_error_not_in_review: "Файлы можно загружать, только пока граница ждёт подтверждения.",
  upload_error_bad_extension: "Этот тип файла здесь не принимается.",
  upload_error_empty_file: "Файл пуст.",
  upload_error_not_chosen: "Для этого входа задание не использует загруженный файл.",
  upload_error_length_required: "Браузер не передал размер файла.",
  upload_error_session_unknown: "Загрузка прервалась слишком надолго; начните её заново.",
  upload_error_size_mismatch: "Файл изменился во время загрузки; начните заново.",
  upload_error_upload_incomplete: "Загрузка закончилась до получения всего файла.",
  upload_error_bad_part: "Часть загрузки имеет неверный размер.",
  upload_error_part_in_progress: "Другая часть этой загрузки ещё принимается.",
  upload_check_bad_signature: "Файл не является файлом {format}.",
  upload_check_hdf5_external: "Файл ссылается на данные в других файлах ({where}); сохраните его заново, чтобы данные были внутри файла (nccopy in.nc out.nc).",
  data_upload_session_open: "На сервере открыта незавершённая загрузка (получено {percent}%). Выберите тот же файл и нажмите «Продолжить» или отмените её.",
  data_upload_resume: "Продолжить",
  data_upload_resume_wrong_file: "Это не файл незавершённой загрузки ({size}); выберите тот же файл или отмените загрузку.",
  data_upload_already_valid: "Файл уже прошёл проверку для этой границы.",
  upload_error_too_many_sessions: "Сначала завершите или отмените другие загрузки.",
  upload_error_server_busy: "Сервер сейчас принимает слишком много загрузок; попробуйте через несколько минут.",
  upload_error_storage_unavailable: "Хранилище загрузок сейчас недоступно; попробуйте позже.",
  upload_error_check_in_progress: "Другой ваш файл сейчас проверяется; попробуйте после окончания проверки.",
  upload_error_upload_publishing: "Проверенный файл сейчас сохраняется; при необходимости удалите его после этого.",
  upload_check_hdf5_structure: "Структура файла не принимается (слишком много групп и переменных или группа связана дважды); пересохраните его через nccopy.",
  upload_check_hdf5_attribute: "В файле очень большие атрибуты ({attribute}); удалите их (ncatted) и загрузите снова.",
  upload_check_hdf5_dtype: "{where} содержит данные типа {dtype}; переменные форсинга должны быть числовыми.",
  upload_check_revalidation_failed: "Автоматическая проверка для новой границы не выполнилась; нажмите «Проверить снова».",
  upload_check_hdf5_filter: "{where} использует неподдерживаемое сжатие ({filter}); пересожмите командой \"nccopy -d 4 in.nc out.nc\".",
  upload_check_chunk_too_large: "{where} хранится очень большими блоками ({mb} МБ); перестройте блоки: \"nccopy -d 4 -c time/32,lat/256,lon/256 in.nc out.nc\".",
  upload_check_grid_too_large: "Сетка слишком велика для проверки; обрежьте файл по нужной области, указанной ниже.",
  upload_check_too_much_decompression: "Чтение файла потребовало бы распаковать более {gb} ГБ; перестройте блоки (nccopy -d 4 -c time/32,lat/256,lon/256) или обрежьте файл.",
  upload_check_grid_too_coarse: "Шаг сетки ({step}°) грубее {limit}°; переинтерполируйте данные на {limit}° или мельче.",
  upload_check_variable_names: "Нужна ровно одна трёхмерная переменная с именем {expected}; найдено: {found}.",
  upload_check_temperature_variables: "Нужны три переменные: tas (или tmean, t2m), tasmin (или tmin) и tasmax (или tmax); найдено: {found}.",
  upload_check_value_out_of_range: "{variable}: значение {value} за {date} вне диапазона {low}..{high}; проверьте единицы.",
  upload_check_axis_not_regular: "Сетка {axis} нерегулярна.",
  upload_check_axis_not_monotonic: "Координаты {axis} должны строго возрастать или убывать.",
  upload_check_axis_missing: "Ось {axis} отсутствует или названа неверно (lat/latitude, lon/longitude, time).",
  upload_check_projected_grid: "Нужна регулярная сетка долготы/широты в градусах, а не проекция.",
  upload_check_time_units: "Оси времени нужны единицы CF, например \"days since 1990-01-01\".",
  upload_check_calendar: "Календарь {calendar} не принимается; используйте стандартный календарь.",
  upload_check_time_duplicate: "Ось времени не суточная: {date} встречается дважды.",
  upload_check_time_order: "Ось времени не возрастает в {date}.",
  upload_check_time_gap: "В оси времени пропуск: после {date} идёт {next}.",
  upload_check_time_coverage: "Файл охватывает период с {first} по {last}; для лет модели нужны все дни с {need_first} по {need_last}.",
  upload_check_units_missing: "У переменной {variable} нет атрибута units.",
  upload_check_precipitation_units: "Единицы осадков {units} не принимаются; используйте mm/day.",
  upload_check_temperature_units: "Единицы температуры {units} не принимаются; используйте degC или K.",
  upload_check_coverage: "Файл не покрывает область модели (долгота от {west} до {east}°, широта от {south} до {north}°); расширьте его хотя бы на одну ячейку.",
  upload_check_missing_value: "{variable}: пропуск {date} в точке долгота {lon}, широта {lat}; в годы модели область модели должна быть полной.",
  upload_check_temperature_grids: "Три переменные температуры должны иметь одну сетку и ось времени.",
  upload_check_temperature_order: "Условие tmin ≤ tmean ≤ tmax нарушено для {share}% ячеек-дней; проверьте имена переменных.",
  upload_check_orography_ambiguous: "В файле несколько переменных опорной высоты; оставьте одну.",
  upload_check_orography_grid: "Опорная высота {variable} должна быть двумерной на сетке метеоданных.",
  upload_check_orography_units: "Опорной высоте {variable} нужны единицы m (или m2 s-2 для геопотенциала z).",
  upload_check_orography_missing: "В опорной высоте {variable} есть пропуски в области модели.",
  upload_check_dem_bands: "ЦМР должна иметь один канал; в этом файле их {count}.",
  upload_check_dem_crs: "У ЦМР нет системы координат (CRS).",
  upload_check_debris_zip_unsafe: "В ZIP есть небезопасная запись (путь за пределы архива или ссылка).",
  upload_check_debris_zip_members: "В ZIP больше {limit} файлов.",
  upload_check_debris_zip_encrypted: "ZIP защищён паролем.",
  upload_check_debris_zip_too_large: "Распакованный ZIP превышает {limit} МБ.",
  upload_check_debris_zip_shapefile: "В ZIP должен быть ровно один шейп-файл; их {count}.",
  upload_check_debris_zip_components: "В шейп-файле в ZIP нет {missing}: нужны все файлы .shp, .shx, .dbf и .prj.",
  upload_check_debris_zip_damaged: "ZIP повреждён.",
  upload_check_debris_layers: "В файле должен быть ровно один слой с геометрией; их {count}.",
  upload_check_debris_features: "В файле {count} объектов; допускается не более {limit}.",
  upload_check_debris_crs: "У файла нет системы координат (CRS).",
  upload_check_debris_not_polygons: "Принимаются только полигоны; в файле есть также {found}.",
  upload_check_debris_empty: "В файле нет полигонов.",
  upload_check_debris_coordinates: "Координаты не соответствуют системе координат файла.",
  upload_check_debris_geometry: "Не удалось исправить полигоны.",
  upload_check_debris_boundary_outside: "Изменённая граница выходит за сохранённую из файла область; загрузите файл снова.",
  upload_check_thickness_bands: "В файле толщины льда должен быть один канал; их {count}.",
  upload_check_thickness_crs: "У файла толщины льда нет системы координат (CRS).",
  upload_check_thickness_rotated: "Повёрнутые сетки не принимаются.",
  upload_check_thickness_dtype: "Толщина льда должна быть вещественным числом; в файле {dtype}.",
  upload_check_thickness_file_pixels: "В файле {count} пикселей; допускается не более {limit}. Обрежьте его по бассейну.",
  upload_check_thickness_too_large: "Нужная модели область занимает в файле {count} пикселей; допускается не более {limit} (используйте более грубый файл).",
  upload_check_thickness_no_overlap: "Файл не пересекается с областью модели (долгота от {west} до {east}°, широта от {south} до {north}°).",
  upload_check_thickness_range: "Значения {low}..{high} вне диапазона 0..2000 м: в файле должны быть метры льда, а пропуски — как NoData.",
  upload_check_thickness_no_glacier_data: "В файле нет толщины выше 0 м над ледниками области модели.",
  upload_check_thickness_outlines_missing: "На этом сервере нет контуров ледников.",
  upload_check_thickness_boundary_outside: "Изменённая граница выходит за сохранённую из файла область; загрузите файл заново.",
  upload_check_dem_rotated: "Повёрнутые сетки ЦМР не принимаются.",
  upload_check_dem_coarse: "Размер пикселя ЦМР (около {size} м) грубее сетки модели ({model_res} м).",
  upload_check_dem_coverage: "ЦМР не покрывает нужную область (долгота от {west} до {east}°, широта от {south} до {north}°).",
  upload_check_dem_missing: "Около бассейна отсутствует {share}% ячеек ЦМР (допускается не более 1%).",
  upload_check_dem_range: "Значения ЦМР {low}..{high} не являются высотами в метрах.",
  upload_check_dem_too_large: "В окне ЦМР слишком много пикселей; используйте более грубую ЦМР.",
  upload_check_timeout: "Проверка файла заняла слишком много времени.",
  upload_check_job_changed: "Задание изменилось во время проверки файла.",
  upload_check_validator_failed: "Файл не удалось проверить.",
  upload_check_too_much_memory: "Для проверки файла нужно больше памяти, чем разрешено на сервере; обрежьте его по нужной области.",
  upload_check_storage_failed: "Принятый файл не удалось сохранить; загрузите его снова.",
  upload_check_interrupted: "Загрузка прервана (перезапуск сервера); загрузите файл снова.",
  upload_check_session_expired: "Загрузка не была завершена вовремя и истекла.",
  upload_check_cancelled: "Загрузка отменена.",
  upload_check_job_quota: "Проверенные файлы не помещаются в лимит загрузок задания.",
  upload_check_disk_full: "На сервере сейчас недостаточно свободного места.",
  upload_check_upload_incomplete: "Загрузка не завершена.",
  upload_note_reference_elevation_default: "В файле нет опорной высоты: модель считает, что значения относятся к средней высоте SRTM в каждой ячейке метеоданных (для реанализа разница может достигать сотен метров, т. е. нескольких K). Добавьте орографию продукта как orog (m) или z (m2 s-2) на той же сетке.",
  upload_note_grid_coarse: "Сетка грубая ({step}°); бассейн описывают немногие ячейки.",
  upload_note_negative_precipitation_clipped: "{count} очень малых отрицательных значений осадков заменены на 0.",
  upload_note_tight_extent: "Файл заканчивается ближе {degrees}° от области модели.",
  upload_note_no_history: "Файл начинается с лет модели; более ранние годы помогли бы раскрутке подземных вод.",
  upload_note_missing_before_start: "{variable}: до лет модели отсутствует {share}% значений.",
  upload_note_precipitation_total: "Средние годовые осадки {mm} мм; проверьте единицы.",
  upload_note_temperature_order_minor: "Условие tmin ≤ tmean ≤ tmax нарушено для {share}% ячеек-дней (в пределах допуска).",
  upload_note_dem_glacier_coarse: "ЦМР (около {size} м) грубее подсетки ледников ({glacier_res} м).",
  upload_note_dem_no_nodata: "У ЦМР не задано значение nodata.",
  upload_note_debris_repaired: "Исправлено некорректных полигонов: {count}.",
  upload_note_debris_none_in_box: "В области модели нет полигонов: ледники этого бассейна считаются чистым льдом.",
  upload_note_thickness_coarse: "Размер пикселя (около {size} м) грубее подсетки ледников ({glacier_res} м).",
  upload_note_thickness_no_glaciers: "В области модели нет ледников: файл не используется.",
  upload_note_thickness_low_coverage: "Только {share}% площади ледников в области модели имеют толщину в вашем файле; остальное заполняется из соседних ячеек.",
  upload_note_dem_missing_minor: "Около бассейна отсутствует {share}% ячеек ЦМР.",
  upload_elevation_correction: "Высотная поправка загруженных метеоданных",
  upload_elevation_correction_on: "Вкл.: градиент температуры и осадков от опорной высоты (по умолчанию)",
  upload_elevation_correction_off: "Выкл.: значения уже относятся к высоте ячейки модели",
  upload_elevation_correction_help: "Только для загруженных осадков или температуры. Если включено, модель пересчитывает загруженные значения от их опорной высоты (переменная orog/z файла, иначе средняя высота SRTM в ячейке метеоданных) к каждой ячейке модели. Выключайте только для данных, уже приведённых к рельефу модели; тогда PG и TLAPSE этого входа калибровать нельзя.",
  advanced_status_elevation_off: "Загруженные метеоданные без высотной поправки",
  glacier_data_heading: "Данные о ледниках",
  glacier_outlines_rgi6: "RGI 6.0 (по умолчанию)",
  glacier_outlines_rgi7: "RGI 7.0",
  glacier_outlines_note: "Наблюдения GMB Hugonnet и Barandun даны по ледникам RGI 6.0, поэтому модель RGI 7.0 сравнивается с ними по всему бассейну. При разнице площадей более 10 % в задаче показывается предупреждение, при 8–10 % — примечание. Собственная таблица баланса массы тогда содержит ID RGI 7.0. Целевой ледник границы может быть ледником RGI 6.0 или RGI 7.0; на карте показаны выбранные контуры.",
  ice_thickness_farinotti: "Farinotti et al. 2019 (по умолчанию)",
  ice_thickness_iceboost: "IceBoost v2",
  ice_thickness_rgi7_note: "Контуры RGI 7.0 сочетаются только с IceBoost v2 (его версией RGI 7.0). Farinotti et al. 2019 основан на RGI 6.0, а собственная толщина льда не привязана к RGI 7.0, поэтому они не подходят к RGI 7.0 и недоступны.",
  ice_thickness_note: "У IceBoost v2 нет обучающих данных в регионах RGI 14 и 15 (Южная Азия, запад и восток) и мало в регионе 13 (Центральная Азия), поэтому толщина там определена хуже.",
  own_gmb_inventory_mismatch: "ID ледников в таблице должны соответствовать контурам ледников: ID RGI60-… требуют RGI 6.0, ID RGI2000-v7.0-G-… — RGI 7.0. Измените контуры в источниках данных или таблицу.",
  glacier_area_warning: "Предупреждение о площади ледников: ледники модели ({model} км²) отличаются на {difference} от площади RGI 6.0 наблюдения GMB ({observed} км²), более 10 %. Модельный и наблюдённый GMB бассейна относятся к разным площадям ледников; для этого бассейна рассмотрите контуры RGI 6.0.",
  glacier_area_near: "Примечание о площади ледников: ледники модели ({model} км²) отличаются на {difference} от площади RGI 6.0 наблюдения GMB ({observed} км²), что близко к порогу предупреждения 10 %.",
  glacier_fill_notice: "Примечание о толщине льда: {percent} ячеек ледников ({cells} из {total}) не имеют значения {product} и заполнены по соседним ячейкам; баланс массы ледников зависит от этих значений.",
  barandun_map_open: "Показать охват Barandun на карте",
  barandun_map_title: "Охват Barandun et al. (2021)",
  barandun_map_hint: "Синяя пунктирная линия проходит в {margin} км вокруг {count} ледников с данными Barandun. Данные есть только для ледников от {smallest} км², это около {share} % площади ледников внутри линии, поэтому положения внутри линии недостаточно: бассейн, где ледники Barandun занимают менее 10 % площади его ледников, использует Hugonnet. Красная точка — ваша точка выхода; при проверке границы бассейн показывается вместе с этой линией.",
  barandun_map_unavailable: "Не удалось загрузить карту охвата. Barandun охватывает части Тянь-Шаня и Памира (регион RGI 13).",
  barandun_review_note: "Синяя пунктирная линия: область ледников Barandun. Бассейн, где ледники Barandun занимают менее 10 % площади его ледников, использует Hugonnet.",
  data_upload_status_removed: "{name} удалён, так как задача не проявляла активности 3 дня. Загрузите файл снова, чтобы продолжить.",
  data_upload_status_removed_admin: "{name} удалён администратором. Загрузите файл снова, чтобы продолжить.",
  data_upload_retention: "Загруженные файлы удаляются после завершения задачи или через {days} дн. без активности (неудавшаяся задача хранит их это время). На результаты это не влияет.",
  data_uploads_removed_note: "Удалённые загруженные входные файлы: {files}.",
  back_to_edit_uploads_confirm: "Возврат к редактированию удалит эту границу и загруженные для неё файлы: {files}. Их придётся загрузить снова. Вернуться к редактированию?",
  admin_uploads: "Загруженные входные данные",
  admin_uploads_summary: "Хранится {bytes} из {limit}. Удаляются автоматически после завершения задачи или через {days} дн. без активности.",
  admin_uploads_storage_problem: "Хранилище загрузок недоступно ({problem}): сейчас ничего не удаляется.",
  admin_uploads_none: "Загруженных входных данных нет.",
  admin_upload_delete: "Удалить",
  admin_upload_delete_confirm: "Удалить загруженные входные данные {name}? Это необратимо. Повтор, которому нужна новая сборка, будет отклонён.",
  admin_upload_deleted: "Загруженные данные {name} удалены: освобождено {bytes}.",
  admin_upload_last_activity: "последняя активность",
  admin_upload_orphan: "не относится ни к одной задаче",
  admin_upload_cleanup_next_sweep: "будет удалено при следующей очистке",
  admin_upload_cleanup_recently_active: "будет удалено после {time}, если не будет активности",
  admin_upload_cleanup_job_active: "хранится: задача ждёт одобрения, в очереди или выполняется",
  admin_upload_cleanup_upload_in_progress: "хранится: идёт приём или проверка загрузки",
  admin_upload_cleanup_local_build_unconfirmed: "хранится: не удалось подтвердить остановку сборки",
  admin_upload_cleanup_hpc_may_still_run: "хранится: задания Slurm могут ещё выполняться",
  forcing_interpolation_heading: "Интерполяция метеоданных",
  prcp_resample_meth: "Интерполяция осадков",
  prcp_resample_nearest: "Ближайший сосед: сохраняет значения исходных ячеек (по умолчанию)",
  prcp_resample_bilinear: "Билинейная: плавнее на границах исходных ячеек",
  prcp_resample_help: "Применяется ко всем источникам осадков, включая загруженные файлы. Билинейная интерполяция не сохраняет точно суммы исходных ячеек; она полезна, когда исходная сетка намного грубее модельной. Опорная высота градиента осадков интерполируется тем же методом.",
  tem_resample_meth: "Интерполяция температуры",
  tem_resample_bilinear: "Билинейная: плавно на границах исходных ячеек (по умолчанию)",
  tem_resample_nearest: "Ближайший сосед: сохраняет значения исходных ячеек",
  tem_resample_help: "Применяется ко всем источникам температуры, включая загруженные файлы. Опорная высота поправки на градиент интерполируется тем же методом.",
  t_lapse_rate_per_100m: "Вертикальный градиент температуры (°C на 100 м, положительный)",
  t_lapse_rate_help: "На сколько холоднее на каждые 100 м выше: введите положительное число, без минуса. Пусто = 0,65 (по умолчанию), допустимо от 0,3 до 0,9. Используется во всех запусках, пока TLAPSE фиксирован; при калибровке TLAPSE это начальное значение. Ледниковые ячейки сохраняют свой месячный градиент. Недоступно для загруженной температуры при выключенной высотной поправке.",
  err_t_lapse_rate_range: "Вертикальный градиент температуры должен быть положительным числом от 0,3 до 0,9 °C на 100 м.",
  err_t_lapse_rate_tlapse_range: "Градиент температуры {rate} °C на 100 м вне диапазона калибровки TLAPSE этого задания ({low} до {up} °C на 100 м).",
  err_t_lapse_rate_upload_off: "Для загруженной температуры при выключенной высотной поправке градиент не действует; оставьте поле пустым или включите поправку.",
  advanced_status_prcp_bilinear: "Осадки: билинейная",
  advanced_status_tem_nearest: "Температура: ближайший сосед",
  advanced_status_t_lapse_rate: "Градиент {rate} °C на 100 м",
  advanced_tab_glacier: "Ледник",
  glacier_geometry_heading: "Геометрия ледника",
  glacier_area_method: "Годовое изменение площади ледника",
  glacier_area_delta_h: "Кривые Δh, Huss et al. 2010 (по умолчанию)",
  glacier_area_va_glacier: "Масштабирование объём–площадь для всего ледника",
  glacier_area_row: "Масштабирование объём–площадь для каждой строки таблицы (схема SPHY)",
  glacier_area_method_help: "Площадь ни в одном методе не растёт. Δh распределяет чистую потерю ледника по его строкам с помощью эмпирических кривых; на грубой сетке площадь падает блоками, поэтому метод подходит для сумм по бассейну, а не для отступания отдельного ледника.",
  glacier_freeze_until_year: "Сохранять геометрию ледника до года",
  glacier_freeze_help: "Пусто = выключено (по умолчанию). Площадь остаётся по каталогу до 1 января этого года, а в период разгона сохраняется и лёд; таяние, сток и питание по-прежнему моделируются. Допустимо от начального года моделирования до года, следующего за конечным.",
  scf_observation_heading: "Наблюдения за снежным покровом",
  scf_min_valid_fraction: "Наименьшая доля ясного неба за месяц",
  scf_min_valid_fraction_help: "Месяцы с меньшей долей ясного неба не участвуют в калибровке снежного покрова. Пусто = 0,4 (по умолчанию); допустимо от 0 до 0,9; 0 сохраняет все месяцы. Используется только при калибровке снежного покрова.",
  err_glacier_freeze_year: "Год сохранения геометрии ледника должен быть целым годом от начального года моделирования до года, следующего за конечным.",
  err_scf_min_valid_fraction: "Доля ясного неба для снежного покрова должна быть числом от 0 до 0,9.",
  advanced_status_area_va_glacier: "Площадь ледника: масштабирование всего ледника",
  advanced_status_area_row: "Площадь ледника: масштабирование по строкам",
  advanced_status_glacier_freeze: "Геометрия ледника сохраняется до {year}",
  advanced_status_scf_valid: "Доля ясного неба для снега {value}"
};
const TEXTS = {en: TEXT, ru: TEXT_RU};

const MESSAGE_KEYS = {
  "The glacier freeze year must be a whole year from the simulation start year to the year after the simulation end year.": "err_glacier_freeze_year",
  "The snow cover clear-sky share must be a number from 0 to 0.9.": "err_scf_min_valid_fraction",
  "Temperature lapse rate must be a positive number from 0.3 to 0.9 °C per 100 m.": "err_t_lapse_rate_range",
  "The temperature lapse rate has no effect on uploaded temperature with the elevation correction off; leave it blank or turn the correction on.": "err_t_lapse_rate_upload_off",
  "The RGI 6.0 glacier inventory is not available on this server.": "glacier_inventory_unavailable",
  "The RGI 7.0 glacier inventory is not available on this server.": "glacier_inventory_unavailable",
  "The glacier outline service is busy; try again shortly.": "glacier_service_busy",
  "Spin-up years must be a whole number.": "err_spinup_years",
  "Spin-up years must be at least 2 and leave at least one output year.": "err_spinup_years",
  "Current password is incorrect.": "err_current_password",
  "New password must differ from the current password.": "err_password_same",
  "Password changed elsewhere. Please sign in again.": "err_password_changed",
  "Password must not exceed 128 characters.": "err_password_long",
  "A valid email is required.": "err_valid_email",
  "Password must be at least 8 characters and contain both letters and numbers.": "err_password_rule",
  "Email is already registered.": "err_email_registered",
  "Google OAuth is not configured.": "err_google_not_configured",
  "Google credential is required.": "err_google_credential_required",
  "Google credential could not be verified.": "err_google_verify_failed",
  "Google credential audience does not match this site.": "err_google_verify_failed",
  "Google email is not verified.": "err_google_verify_failed",
  "Google credential is missing email or subject.": "err_google_verify_failed",
  "Verification code was not found.": "err_code_not_found",
  "Verification code has expired.": "err_code_expired",
  "Too many verification attempts. Request a new code.": "err_code_attempts",
  "Verification code is incorrect.": "err_code_incorrect",
  "Email and verification code are required.": "err_email_code_required",
  "User was not found.": "err_user_not_found",
  "Email is required.": "err_email_required",
  "Email is not registered.": "err_email_not_registered",
  "Email and reset code are required.": "err_email_reset_required",
  "Email and password are required.": "err_email_password_required",
  "Invalid email or password.": "err_invalid_login",
  "Email is not verified.": "err_email_not_verified",
  "Login is required.": "err_login_required",
  "You do not have access to this job.": "err_job_forbidden",
  "Job name must start with a letter and use only letters, digits or underscores (max 16).": "err_job_name",
  "Model resolution must be an integer.": "err_resolution_integer",
  "Model resolution must be a positive integer and a multiple of 50.": "err_resolution_multiple",
  "Model resolution must be one of the supported fixed options.": "err_resolution_multiple",
  "Outlet longitude and latitude must be numbers.": "err_coordinates_number",
  "Outlet coordinates are outside the supported WGS84 range.": "err_coordinates_range",
  "Outlet coordinates are outside the Hydro2Go supported region.": "err_coordinates_range",
  "Simulation years must be integers.": "err_years_integer",
  "Simulation start year must be less than or equal to end year.": "err_years_order",
  "Model years must be within the ERA5 supported range 1951-2025.": "err_model_year_range",
  "Job purpose is required.": "err_purpose_required",
  "Runoff observation CSV is required for automatic calibration.": "err_runoff_file_required",
  "Select at least one observation group for automatic calibration.": "err_calibration_component_required",
  "Snow cover calibration is not available on this server (Earth Engine is not configured); switch snow cover off.": "err_scf_unavailable",
  "Worker limits must be between 1 and the worker thread cap.": "err_worker_limits",
  "Worker limits must be whole numbers.": "err_worker_limits",
  "Glacier GMB years must span at least one year (the end year is exclusive: 2000-2001 is the year 2000).": "err_gmb_years_no_period",
  "Runoff observation CSV content is required for automatic calibration.": "err_runoff_file_required",
  "The maximum outlet search radius must be less than 4000 m (the smallest DEM window of the delineation).": "err_outlet_search_radius_max",
  "This boundary was traced on a local DEM and can only be built on the same grid. Go back to edit and set Model Resolution to that grid (see the note in the review), or use another boundary method.": "err_local_network_grid",
  "Runoff CSV must contain a value column.": "err_runoff_file_required",
  "Runoff CSV must contain year/month/day columns or a date column.": "err_runoff_file_required",
  "Runoff CSV must contain year/month/value columns, with day optional.": "err_runoff_file_required",
  "Runoff CSV must contain year, month (day optional) and value columns, or only a date column (YYYY-MM-DD) and a value column.": "csv_missing_year",
  "Runoff CSV is too large.": "err_runoff_too_large",
  "Runoff CSV has no usable numeric runoff values.": "err_runoff_no_values",
  "runoff_calibration_years start year must be less than or equal to end year.": "err_runoff_years_order",
  "Runoff calibration period must be within the uploaded runoff CSV year range.": "err_runoff_years_csv_range",
  "No year of the uploaded runoff CSV lies inside the years of the chosen forcing.": "err_runoff_years_no_overlap",
  "This job exceeds the 1000 grid-cell limit. Please contact the administrator by email for special requests.": "err_grid_limit",
  "This basin is smaller than one model grid cell at the selected resolution. Please choose a downstream outlet with a larger drainage area or select a finer model resolution.": "err_grid_too_small",
  "Job name already exists. Please choose another name.": "err_job_exists",
  "Job name already exists. Delete the old job record or choose another name.": "err_job_exists",
  "Running jobs cannot be deleted. Ask the administrator to terminate it first.": "err_running_delete",
  "Too many requests. Please wait and try again.": "err_rate_limit",
  "Only a job whose boundary is waiting for confirmation can be confirmed.": "err_confirm_state",
  "Only waiting or running jobs can be terminated.": "err_cancel_state",
  "Cancelled by user.": "msg_cancelled_by_user",
  "Cancelled by administrator.": "msg_cancelled_by_admin",
  "Terminated by administrator.": "msg_cancelled_by_admin",
  "Daily job submission limit reached: at most 20 accepted job submissions per user every 24 hours. Rejected forms do not count. Please try again later or contact the administrator.": "err_job_submit_daily_limit",
  "You already have a waiting or running job. Delete old records or wait until it finishes.": "err_active_job_limit",
  "Computing resources are limited. Each user can keep at most 3 active jobs. Contact the administrator for special needs.": "err_active_job_limit",
  "Automatic calibration jobs above 300 grid cells are currently rejected because computing resources are limited.": "err_auto_grid_limit",
  "Automatic calibration jobs above 300 grid cells require careful admin review because resources are limited.": "err_auto_grid_limit",
  "Boundary generation exceeded the 8 minute limit. The basin is likely too large for current resources. Contact the administrator for special needs.": "err_boundary_timeout",
  "Hydro2Go is currently under maintenance. Please try again later.": "err_maintenance",
  "Admin login is required.": "err_admin_login",
  "Reject reason is required.": "err_reject_reason",
  "No job records were selected.": "err_no_job_selection",
  "Not found": "err_not_found",
  "Calibration years must end by the model end year.": "err_calibration_after_model_end",
  "Calibration years must start after the spin-up years (outputs start in 2001).": "err_calibration_before_spinup",
  "Snow calibration years must be within the MODIS snow-cover period 2001-2025.": "err_snow_years_range",
  "Glacier GMB years must be within the Hugonnet period 2000-2020.": "err_gmb_years_range",
  "Winter months must be a range like 10-3 or a list of months 1-12 like 11,12,1,2.": "err_winter_months",
  "Winter months range must wrap around the new year (like 10-3); write other months as a list like 3,4,5.": "err_winter_months",
  "Winter months range spans more than 6 months; write the months as a list like 9,10,11,12,1,2,3,4.": "err_winter_months",
  "Winter months must not list a month twice.": "err_winter_months",
  "Winter months must not cover the whole year.": "err_winter_months",
  "Internal server error.": "err_internal"
};
// Server messages carry numbers from its settings (limits, years); match them
// with the digits masked so a changed limit still finds its translation.
const MESSAGE_KEYS_BY_SHAPE = Object.fromEntries(
  Object.entries(MESSAGE_KEYS).map(([message, key]) => [message.replace(/\d+/g, "#"), key])
);

function browserLanguage() {
  const preferred = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || ""];
  for (const tag of preferred) {
    const code = String(tag || "").toLowerCase();
    if (code.startsWith("ru")) return "ru";
    if (code.startsWith("en")) return "en";
  }
  return "en";
}

function storedLanguage() {
  try {
    const saved = localStorage.getItem("hydro2go_language");
    return saved && TEXTS[saved] ? saved : "";
  } catch (err) {
    return "";
  }
}

let language = storedLanguage() || browserLanguage();
let sessionToken = localStorage.getItem("hydro2go_session_token") || "";
let currentUser = null;
let currentJob = null;
let boundaryReviewJob = null;
let boundaryReviewVersion = 0;
let leafletMap = null;
// Extent of the boundary under review; refitted after the map container gets its size.
let reviewFitBounds = null;
// True once the user dragged or zoomed the review map: later resizes then keep their view.
let reviewViewMoved = false;
let reviewFitting = false;

function fitBoundaryReview() {
  if (!leafletMap) return;
  leafletMap.invalidateSize();
  if (!reviewFitBounds) return;
  reviewFitting = true;
  leafletMap.fitBounds(reviewFitBounds, {padding: [30, 30], animate: false});
  reviewFitting = false;
}
let geojsonLayer = null;
let markerLayer = null;
let inputMap = null;
let inputMarker = null;
let inputConstraintMarkers = null;
let inputSupportedRegion = null;
let boundarySupportedRegion = null;
let runoffFileReady = false;
let runoffFilePayload = null;
let runoffCsvYearRange = null;
const RUNOFF_PREFIXES = ["runoff", "winterRunoff"];
let isBusy = false;
let activeView = "workspace";
let guestMode = false;
let postLoginView = "workspace";
let authConfig = {google_oauth_enabled: false, google_client_id: "", email_mode: "dryrun", maintenance: {enabled: false}};
let googleInitialized = false;
let emailAuthExpanded = false;
let authBusy = false;
let authMode = "login";
let authReturnFocus = null;
let registrationEmailSent = "";
let recoveryEmailSent = "";
const verificationCooldownDeadlines = {register: 0, reset: 0};
let verificationCooldownTimer = null;
let boundaryPollTimer = null;
let boundaryPollInFlight = false;
let boundaryOverlayJobId = "";
let boundaryOverlayDismissed = false;
// Job whose "submitted, delineating the boundary" notice is shown above My Jobs.
let boundaryNoticeJobId = "";
let boundaryNoticeUserStatus = "";  // set for a confirmed job: the notice lasts while it keeps this status
let adminDeleteBusy = false;
let adminCleanupBusy = false;
let adminStatusFilter = "all";
let adminSearchText = "";
let adminJobsCache = [];
let guideMarkdownLoaded = false;
let guideSections = [];
let activeGuideSection = "";

const RIVER_TILE_URL = "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png";
const RIVER_TILE_ATTRIBUTION = "Map data: © OpenStreetMap contributors, SRTM | Map style: © OpenTopoMap";
let MAX_RUNOFF_CSV_BYTES = 10 * 1024 * 1024;
let DEFAULT_DOWNLOAD_TTL_DAYS = 3;
const GUIDE_MARKDOWN_URL = "/static/hydro2go_quick_guide.md";
let SUPPORTED_REGION = {
  west: 65.0,
  south: 25.0,
  east: 105.0,
  north: 49.0
};

// Numbers shown in messages; replaced by the server settings (applyServerLimits).
const MESSAGE_VALUES = {
  active_job_limit: 3,
  hard_grid_limit: 1000,
  local_dem_grid_limit: 10000,
  local_dem_grid_area_km2: 81,
  auto_cal_grid_limit: 300,
  boundary_timeout_minutes: 8,
  result_retention_days: 3,
  record_retention_days: 30,
  snow_year_min: 2001,
  snow_year_max: 2025,
  gmb_year_min: 2000,
  gmb_year_max: 2020,
  barandun_year_min: 2000,
  barandun_year_max: 2019,
  gmb_short_period_years: 10,
  default_winter_months: "11,12,1,2"
};
// Extent of the Barandun et al. (2021) glaciers (core.BARANDUN_EXTENT).
let BARANDUN_EXTENT = {lon_min: 68.3, lon_max: 87.1, lat_min: 36.8, lat_max: 45.3};

function t(key) {
  const text = (TEXTS[language] || TEXT)[key] || TEXT[key] || key;
  // Fill setting placeholders; others ({seconds}, {email}, ...) are left for the caller.
  return String(text).replace(/\{(\w+)\}/g, (match, name) => (
    Object.prototype.hasOwnProperty.call(MESSAGE_VALUES, name) ? String(MESSAGE_VALUES[name]) : match
  ));
}

// Form field of a validation error: its label (i18n key) and the input to highlight.
const FIELD_LABEL_KEYS = {
  job_name: "job_name",
  precipitation_source: "precipitation_source",
  temperature_source: "temperature_source",
  dem_source: "data_source_dem",
  land_use_source: "data_source_land_use",
  soil_source: "data_source_soil",
  glacier_outlines: "data_source_glacier_outlines",
  debris_source: "data_source_debris_glacier",
  ice_thickness: "data_source_ice_thickness",
  model_res: "resolution",
  outlet: "outlet_map",
  simulation_years: "start_year",
  simulation_end_year: "end_year",
  spinup_years: "spinup_years",
  enable_auto_calibration: "auto_calibration",
  calibration_run_target: "calibration_run_target",
  calibrate_tr: "calibration_title",
  runoff_file_name: "runoff_file",
  runoff_file_content: "runoff_file",
  runoff_file_size: "runoff_file",
  runoff_calibration_years: "runoff_years",
  winter_runoff_calibration_years: "winter_runoff_years",
  snow_calibration_years: "snow_years",
  glacier_gmb_calibration_years: "gmb_years",
  winter_months: "winter_months"
};
const FIELD_INPUT_IDS = {
  job_name: "jobName",
  precipitation_source: "precipitationSource",
  temperature_source: "temperatureSource",
  dem_source: "demSource",
  land_use_source: "landUseSource",
  soil_source: "soilSource",
  glacier_outlines: "glacierOutlines",
  debris_source: "debrisSource",
  ice_thickness: "iceThickness",
  model_res: "resolution",
  outlet: "longitude",
  simulation_years: "startYear",
  simulation_end_year: "endYear",
  spinup_years: "spinupYears",
  calibrate_tr: "calibrateTr",
  runoff_file_name: "runoffFile",
  runoff_file_content: "runoffFile",
  runoff_file_size: "runoffFile",
  runoff_calibration_years: "runoffStartYear",
  winter_runoff_calibration_years: "winterRunoffStartYear",
  snow_calibration_years: "snowStartYear",
  glacier_gmb_calibration_years: "gmbStartYear",
  winter_months: "winterMonths"
};
const PREFIX_FIELDS = {
  runoff: "runoff_calibration_years",
  winterRunoff: "winter_runoff_calibration_years",
  snow: "snow_calibration_years",
  gmb: "glacier_gmb_calibration_years"
};

// text: a string or a function returning it (redrawn on a language switch).
function fieldErrorText(field, text) {
  const labelKey = FIELD_LABEL_KEYS[field];
  const message = typeof text === "function" ? text() : text;
  return labelKey ? `${t(labelKey)}: ${message}` : message;
}

function clearInvalidFields() {
  document.querySelectorAll(".field-invalid").forEach((node) => node.classList.remove("field-invalid"));
}

function markInvalidField(field) {
  clearInvalidFields();
  const id = FIELD_INPUT_IDS[field];
  const input = id ? el(id) : null;
  if (!input) return;
  const panel = el("calibrationPanel");
  if (panel && panel.contains(input)) panel.classList.remove("hidden");
  if (el("dataSourcePanel")?.contains(input)) setDataSourcePanelOpen(true);
  input.classList.add("field-invalid");
  input.addEventListener("input", () => input.classList.remove("field-invalid"), {once: true});
  try {
    input.scrollIntoView({block: "center", behavior: "smooth"});
    input.focus({preventScroll: true});
  } catch (err) {
    // Older browsers: the message still names the field.
  }
}

// Blocks the submission: names the field in the message and highlights it.
function showFieldError(field, text) {
  setMessage("jobError", () => `${fieldErrorText(field, text)} ${t("fix_field_hint")}`, "error");
  markInvalidField(field);
  return false;
}

// Server messages carry the English field label as a prefix (details.field_label);
// the browser shows the translated label instead.
function localizeServerMessage(message, details = {}) {
  let text = String(message || "");
  const label = details.field_label;
  if (label && text.startsWith(`${label}: `)) text = text.slice(label.length + 2);
  const localized = localizeMessage(text);
  return interpolate(localized, {year: details.year ?? details.output_start_year ?? details.model_end_year ?? ""});
}

function localizeMessage(message) {
  if (message && message.startsWith("Email delivery failed:")) return message;
  const tlapse = /^The temperature lapse rate (\S+) °C per 100 m lies outside the TLAPSE calibration range of this job \((\S+) to (\S+) °C per 100 m\)\.$/.exec(message || "");
  if (tlapse) {
    return t("err_t_lapse_rate_tlapse_range").replace("{rate}", tlapse[1]).replace("{low}", tlapse[2]).replace("{up}", tlapse[3]);
  }
  const runoffRow = /^Runoff CSV has (a date that does not exist|the same date twice, again|a value that is not a number|a negative discharge|a date in another form than the first rows|a date that is not YYYY-MM-DD) on line (\d+): (.*?)\.(?: .*)?$/.exec(message || "");
  if (runoffRow) {
    const rowKey = {"a date that does not exist": "err_runoff_bad_date", "the same date twice, again": "err_runoff_dup_date",
      "a value that is not a number": "err_runoff_bad_value", "a negative discharge": "err_runoff_negative",
      "a date in another form than the first rows": "err_runoff_mixed_dates",
      "a date that is not YYYY-MM-DD": "err_runoff_not_iso"}[runoffRow[1]];
    return t(rowKey).replace("{row}", runoffRow[2]).replace("{detail}", runoffRow[3]);
  }
  // A runoff group the calibration cannot weight (jobs.refuse_unweightable_runoff).
  const runoffGroup = /^Runoff CSV has (no value|one constant value \((\S+) m3\/s\)) in the (?:winter runoff \(WR\) months (\S+) of|total runoff \(TR\) years) (\d{4}-\d{4})[.:]/.exec(message || "");
  if (runoffGroup) {
    const wr = runoffGroup[3] !== undefined;
    const keyOf = runoffGroup[2] === undefined ? "err_runoff_group_empty" : "err_runoff_group_constant";
    return interpolate(t(`${keyOf}_${wr ? "wr" : "tr"}`), {value: runoffGroup[2], months: runoffGroup[3], years: runoffGroup[4]});
  }
  const key = MESSAGE_KEYS[message] || (message ? MESSAGE_KEYS_BY_SHAPE[String(message).replace(/\d+/g, "#")] : "");
  return key ? t(key) : message || t("request_failed");
}

function el(id) {
  return document.getElementById(id);
}

function value(id) {
  return el(id).value;
}

function numberValue(id) {
  return Number(value(id));
}

// A message given as a function (() => t("key")) is drawn again when the language or the server limits change
// (redrawTranslatedMessages); a plain text (e.g. a server error) stays as it is.
const translatedMessages = new Map();

function setMessage(id, text, type = "") {
  const node = el(id);
  if (typeof text === "function") translatedMessages.set(id, text);
  else translatedMessages.delete(id);
  node.textContent = (typeof text === "function" ? text() : text) || "";
  node.classList.toggle("error", type === "error");
  node.classList.toggle("ok", type === "ok");
}

function redrawTranslatedMessages() {
  translatedMessages.forEach((render, id) => {
    const node = el(id);
    if (node) node.textContent = render() || "";
  });
}

function setAuthBusy(next) {
  authBusy = Boolean(next);
  el("authModal").setAttribute("aria-busy", String(authBusy));
  el("authBusyStatus").classList.toggle("hidden", !authBusy);
  el("authModal").querySelectorAll("input, button").forEach((node) => { node.disabled = authBusy; });
  el("verificationCode").disabled = authBusy || !registrationEmailSent;
  updateVerificationCooldownUi();
}

function verificationCooldownRemaining(kind = "register") {
  return Math.max(0, Math.ceil((verificationCooldownDeadlines[kind] - Date.now()) / 1000));
}

function updateVerificationCooldownUi() {
  const maintenance = Boolean(authConfig.maintenance && authConfig.maintenance.enabled);
  [["registerBtn", "register", "send_code"], ["requestPasswordResetBtn", "reset", "send_reset_code"]].forEach(([id, kind, key]) => {
    const button = el(id);
    const remaining = verificationCooldownRemaining(kind);
    button.disabled = authBusy || maintenance || remaining > 0;
    button.textContent = remaining > 0 ? t("send_code_countdown").replace("{seconds}", String(remaining)) : t(key);
  });
  el("verifyEmailBtn").disabled = authBusy || maintenance;
  el("resetPasswordBtn").disabled = authBusy || maintenance;
  if (!verificationCooldownRemaining() && !verificationCooldownRemaining("reset") && verificationCooldownTimer) {
    window.clearInterval(verificationCooldownTimer);
    verificationCooldownTimer = null;
  }
}

function startVerificationCooldown(seconds = 60, kind = "register") {
  verificationCooldownDeadlines[kind] = Date.now() + Math.max(0, Math.ceil(Number(seconds) || 0)) * 1000;
  if (!verificationCooldownTimer) verificationCooldownTimer = window.setInterval(updateVerificationCooldownUi, 1000);
  updateVerificationCooldownUi();
}

function normalizedAuthEmail(id) { return value(id).trim().toLowerCase(); }

function passwordRequirementsMet(password) {
  return [...password].length >= 8 && [...password].length <= 128 && /[A-Za-z]/.test(password) && /[0-9]/.test(password);
}

function updatePasswordHints() {
  [["registerPassword", "registerPasswordHint"], ["newPassword", "resetPasswordHint"], ["changeNewPassword", "changePasswordHint"]].forEach(([id, hint]) => {
    const valid = passwordRequirementsMet(value(id));
    el(hint).textContent = t(valid ? "password_rules_met" : "password_rules");
    el(hint).classList.toggle("ok", valid);
  });
  document.querySelectorAll("[data-password-toggle]").forEach((button) => {
    const shown = el(button.dataset.passwordToggle).type === "text";
    button.textContent = t(shown ? "hide_password" : "show_password");
    button.setAttribute("aria-pressed", String(shown));
  });
}

function validateAuthFields(ids, newPasswordId = "", confirmId = "") {
  for (const id of ids) {
    const input = el(id);
    let message = "";
    if (!input.value) message = t("err_required_field");
    else if (input.type === "email" && !input.validity.valid) message = t("err_valid_email");
    else if (["verificationCode", "resetCode"].includes(id) && !/^[0-9]{6}$/.test(input.value)) message = t("err_code_format");
    else if (id === newPasswordId && !passwordRequirementsMet(input.value)) message = t("password_rules");
    else if (id === confirmId && input.value !== value(newPasswordId)) message = t("confirm_password_mismatch");
    input.setAttribute("aria-invalid", String(Boolean(message)));
    if (message) {
      setMessage("authResult", message, "error");
      input.focus();
      return false;
    }
  }
  return true;
}

function clearAuthSecrets() {
  el("authModal").querySelectorAll('input[autocomplete="current-password"], input[autocomplete="new-password"], input[autocomplete="one-time-code"]').forEach((input) => {
    input.value = "";
    if (input.autocomplete !== "one-time-code") input.type = "password";
    input.removeAttribute("aria-invalid");
  });
  registrationEmailSent = "";
  recoveryEmailSent = "";
  el("registrationCodeStep").classList.add("hidden");
  el("resetPasswordForm").classList.add("hidden");
  el("verificationCode").disabled = true;
  setMessage("verificationSendStatus", "");
  setMessage("resetSendStatus", "");
  updatePasswordHints();
}

function isAdminUser(user = currentUser) {
  // The server decides (users.role); this only shows or hides the admin view.
  return Boolean(user && user.role === "admin");
}

function setBusy(next, messageKey = "processing_boundary_body") {
  isBusy = next;
  const overlay = el("processingOverlay");
  if (overlay) {
    overlay.classList.toggle("hidden", !next);
    setOverlayFinished(false);
    const title = overlay.querySelector("h2");
    if (title) title.textContent = t("processing_title");
    const textNode = el("processingOverlayText");
    if (textNode) textNode.textContent = t(messageKey);
  }
  const queueClose = el("queueOverlayCloseBtn");
  if (queueClose) queueClose.classList.add("hidden");
  document.querySelectorAll("button, input, select, textarea").forEach((node) => {
    node.disabled = next;
  });
  // Inputs that are disabled by a rule stay disabled afterwards.
  if (!next && typeof updateLapseRateState === "function") updateLapseRateState();
}

function queueEstimateMinutes(job) {
  const seconds = Number(job && job.queue && job.queue.estimated_wait_seconds);
  if (Number.isFinite(seconds) && seconds > 0) return Math.max(1, Math.round(seconds / 60));
  const position = boundaryQueuePosition(job);
  return Math.max(3, (position - 1) * 3);
}

function jobsAhead(job) {
  const ahead = Number(job && job.queue && job.queue.jobs_ahead);
  return Number.isFinite(ahead) && ahead > 0 ? ahead : Math.max(0, boundaryQueuePosition(job) - 1);
}

function boundaryQueuePosition(job) {
  const boundary = (job && job.metadata && job.metadata.boundary) || {};
  const position = Number((job && job.queue && job.queue.boundary_position) || boundary.queue_position || 1);
  return Number.isFinite(position) && position > 0 ? position : 1;
}

function hasBoundaryQueueDelay(job) {
  if (!job || job.status !== "boundary_queued") return false;
  // Boundary delineation shares the server worker slot with other users' running jobs.
  if (job.queue && typeof job.queue.waiting_for_resources === "boolean") return job.queue.waiting_for_resources;
  return boundaryQueuePosition(job) > 1;
}

function isBoundaryBeingProcessed(job) {
  return Boolean(job && (job.status === "boundary_generating" || (job.status === "boundary_queued" && !hasBoundaryQueueDelay(job))));
}

function boundaryOverlayContent(job) {
  if (job && job.user_status === "boundary_confirmation_required") {
    return {
      title: t("boundary_ready_title"),
      body: t("boundary_ready_body")
    };
  }
  if (isBoundaryBeingProcessed(job)) {
    return {
      title: t("boundary_processing_title"),
      body: t("processing_boundary_body")
    };
  }
  if (job && job.user_status === "rejected") {
    return {
      title: job.status === "boundary_failed" || !stoppedStatusLabelKey(job) ? t("boundary_failed_title") : jobStatusLabel(job),
      body: jobStatusDetail(job)
    };
  }
  if (hasBoundaryQueueDelay(job)) {
    return {
      title: t("boundary_queue_title"),
      body: interpolate(t("queue_overlay_body_ahead"), {
        ahead: jobsAhead(job),
        minutes: queueEstimateMinutes(job || {})
      })
    };
  }
  return {
    title: t("boundary_processing_title"),
    body: t("processing_boundary_body")
  };
}

// A job that left the boundary stage for good: nothing is being computed for the overlay any more.
function isBoundaryWorkOver(job) {
  return Boolean(job && ["rejected", "waiting_admin_approval", "completed"].includes(job.user_status));
}

// Stops (or restarts) the spinner and the progress bar of the processing overlay.
function setOverlayFinished(finished, failed = false) {
  const overlay = el("processingOverlay");
  if (!overlay) return;
  overlay.classList.toggle("processing-finished", Boolean(finished));
  overlay.classList.toggle("processing-failed", Boolean(finished && failed));
  overlay.setAttribute("aria-busy", String(!finished));
}

// The green "job submitted, delineating the boundary" notice of My Jobs belongs to a running
// boundary job; it is removed when that job stops, fails or moves on.
function boundarySubmissionNoticeTexts() {
  const texts = [];
  Object.values(TEXTS).forEach((table) => {
    ["job_queued", "job_boundary_processing", "job_submitted"].forEach((key) => {
      if (table[key]) texts.push(table[key]);
    });
  });
  return texts;
}

// Only a submission notice is removed; a newer message (e.g. "job cancelled") stays.
function clearSubmissionNoticeText() {
  const node = el("jobsNotice");
  if (node && boundarySubmissionNoticeTexts().includes(node.textContent)) setMessage("jobsNotice", "");
}

function clearBoundarySubmissionNotice(job) {
  if (!job || !boundaryNoticeJobId || String(job.id) !== String(boundaryNoticeJobId)) return false;
  const stillDelineating = job.user_status === "processing" &&
    (job.status === "boundary_queued" || job.status === "boundary_generating");
  if (boundaryNoticeUserStatus ? job.user_status === boundaryNoticeUserStatus : stillDelineating) return false;
  boundaryNoticeJobId = "";
  boundaryNoticeUserStatus = "";
  clearSubmissionNoticeText();
  return true;
}

function updateBoundaryOverlay(job) {
  const overlay = el("processingOverlay");
  if (!overlay) return;
  overlay.classList.remove("hidden");
  setOverlayFinished(isBoundaryWorkOver(job), Boolean(job && job.user_status === "rejected"));
  const content = boundaryOverlayContent(job);
  const title = overlay.querySelector("h2");
  if (title) title.textContent = content.title;
  const textNode = el("processingOverlayText");
  if (textNode) textNode.textContent = content.body;
  const hint = overlay.querySelector(".processing-subhint");
  if (hint) hint.textContent = t("processing_resolution_hint");
  const queueClose = el("queueOverlayCloseBtn");
  if (queueClose) {
    queueClose.classList.remove("hidden");
    queueClose.disabled = false;
  }
}

function showQueueOverlay(job) {
  boundaryOverlayJobId = job && job.id ? job.id : "";
  boundaryOverlayDismissed = false;
  updateBoundaryOverlay(job);
}

function hideQueueOverlay() {
  const overlay = el("processingOverlay");
  if (overlay) overlay.classList.add("hidden");
  const queueClose = el("queueOverlayCloseBtn");
  if (queueClose) queueClose.classList.add("hidden");
  boundaryOverlayDismissed = true;
}

function stopBoundaryPolling() {
  if (boundaryPollTimer) {
    window.clearInterval(boundaryPollTimer);
    boundaryPollTimer = null;
  }
}

async function pollBoundaryJob(jobId) {
  if (!jobId || boundaryPollInFlight) return;
  boundaryPollInFlight = true;
  try {
    const data = await requestJson(`/api/jobs/${jobId}`);
    const job = data.job;
    if (activeView === "tasks") updateJobCardInList(job);
    clearBoundarySubmissionNotice(job);
    if (!boundaryOverlayDismissed && boundaryOverlayJobId === job.id) updateBoundaryOverlay(job);
    if (job.user_status === "boundary_confirmation_required") {
      stopBoundaryPolling();
      if (!boundaryOverlayDismissed && boundaryOverlayJobId === job.id) {
        updateBoundaryOverlay(job);
        window.setTimeout(() => {
          if (!boundaryOverlayDismissed && boundaryOverlayJobId === job.id) {
            hideQueueOverlay();
            showBoundary(job);
          }
        }, 600);
      }
    } else if (["rejected", "waiting_admin_approval", "completed"].includes(job.user_status)) {
      stopBoundaryPolling();
      if (!boundaryOverlayDismissed && boundaryOverlayJobId === job.id) updateBoundaryOverlay(job);
    }
  } catch (err) {
    stopBoundaryPolling();
    if (!boundaryOverlayDismissed) {
      // Nothing is polled any more: the spinner must not keep turning.
      setOverlayFinished(true, true);
      const textNode = el("processingOverlayText");
      if (textNode) textNode.textContent = err.message || t("request_failed");
    }
  } finally {
    boundaryPollInFlight = false;
  }
}

function startBoundaryPolling(jobId) {
  stopBoundaryPolling();
  pollBoundaryJob(jobId);
  boundaryPollTimer = window.setInterval(() => pollBoundaryJob(jobId), 3000);
}

function updateAuthModeUi() {
  const panels = {login: "loginForm", register: "registerForm", recovery: "recoveryPanel", change: "changePasswordForm"};
  Object.entries(panels).forEach(([mode, id]) => el(id).classList.toggle("hidden", authMode !== mode));
  const standard = authMode === "login" || authMode === "register";
  el("authTabs").classList.toggle("hidden", !standard);
  el("backToLoginBtn").classList.toggle("hidden", standard || authMode === "change");
  el("googleSignInPanel").classList.toggle("hidden", !standard || !authConfig.google_oauth_enabled);
  el("authModalTitle").textContent = t({login: "login", register: "create_account", recovery: "forgot_password", change: "change_password"}[authMode]);
  el("authModalHint").textContent = t({login: "login_hint", register: "register_hint", recovery: "recovery_hint", change: "change_hint"}[authMode]);
  el("changePasswordEmail").textContent = currentUser ? currentUser.email : "";
  document.querySelectorAll("[data-auth-tab]").forEach((button) => {
    const selected = button.dataset.authTab === authMode;
    button.classList.toggle("active", selected);
    button.setAttribute("aria-selected", String(selected));
    button.tabIndex = selected ? 0 : -1;
  });
}

function setAuthTab(tab, focus = true) {
  authMode = tab;
  setEmailAuthExpanded(true);
  updateAuthModeUi();
  setMessage("authResult", "");
  el("authModal").querySelectorAll('[aria-invalid="true"]').forEach((input) => input.removeAttribute("aria-invalid"));
  updateVerificationCooldownUi();
  if (focus && !el("authModal").classList.contains("hidden")) {
    el({login: "email", register: "registerEmail", recovery: "resetEmail", change: "currentPassword"}[tab]).focus();
  }
}

function setEmailAuthExpanded(next) {
  emailAuthExpanded = true;
  el("emailAuthPanel").classList.remove("hidden");
  el("emailAuthToggleBtn").classList.add("hidden");
}

function openAuthModal(tab = "login") {
  closeHelpPopovers();
  if (el("authModal").classList.contains("hidden")) authReturnFocus = document.activeElement;
  el("authModal").classList.remove("hidden");
  el("appShell").inert = true;
  document.body.classList.add("auth-modal-open");
  setAuthTab(tab);
}

function closeAuthModal(force = false) {
  if (authBusy && !force) return;
  el("authModal").classList.add("hidden");
  el("appShell").inert = false;
  document.body.classList.remove("auth-modal-open");
  clearAuthSecrets();
  const fallback = currentUser ? el("openChangePasswordBtn") : el("openAuthBtn");
  (authReturnFocus && authReturnFocus.getClientRects().length ? authReturnFocus : fallback).focus();
}

function authModalKeydown(event) {
  if (event.key === "Escape") {
    event.preventDefault();
    closeAuthModal();
    return;
  }
  if (event.key !== "Tab") return;
  const focusable = [...el("authModal").querySelectorAll('button:not(:disabled), input:not(:disabled), iframe, [tabindex="0"]')]
    .filter((node) => node.getClientRects().length > 0 && node.tabIndex !== -1);
  const first = focusable[0], last = focusable[focusable.length - 1];
  if (!first) { event.preventDefault(); return; }
  if (event.shiftKey && (document.activeElement === first || !focusable.includes(document.activeElement))) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && (document.activeElement === last || !focusable.includes(document.activeElement))) {
    event.preventDefault(); first.focus();
  }
}

function enterApp(view = "workspace", asGuest = false) {
  guestMode = Boolean(asGuest && !sessionToken);
  el("appShell").classList.remove("hidden");
  setView(view);
  updateAuthUi();
}

function applyInitialRoute() {
  const hash = String(window.location.hash || "").toLowerCase();
  if (hash === "#guest" && !sessionToken) {
    enterApp("workspace", true);
  } else if (hash === "#jobs") {
    enterApp("tasks", false);
  } else if (hash === "#guide") {
    enterApp("guide", false);
  } else if (hash === "#admin" && isAdminUser()) {
    enterApp("admin", false);
  } else if (currentUser) {
    enterApp("workspace", false);
  } else {
    enterApp("workspace", false);
  }
}

function openBoundaryReviewModal() {
  el("boundaryReviewModal").classList.remove("hidden");
  setTimeout(() => {
    if (leafletMap) leafletMap.invalidateSize();
  }, 120);
}

function closeBoundaryReviewModal() {
  stopBoundaryEdit();
  boundaryReviewJob = null;
  boundaryReviewVersion += 1;
  el("boundaryReviewModal").classList.add("hidden");
  if (leafletMap && leafletMap.scrollWheelZoom) leafletMap.scrollWheelZoom.disable();
}

function closeHelpPopovers(exceptPopover = null) {
  document.querySelectorAll(".help-popover").forEach((popover) => {
    if (popover !== exceptPopover) {
      popover.classList.add("hidden");
      popover.style.left = "";
      popover.style.top = "";
    }
  });
}

function setDataSourcePanelOpen(open) {
  const drawer = el("dataSourceDrawer");
  const toggle = el("dataSourceToggle");
  const panel = el("dataSourcePanel");
  if (!drawer || !toggle || !panel) return;
  const nextOpen = Boolean(open);
  drawer.classList.toggle("open", nextOpen);
  toggle.setAttribute("aria-expanded", String(nextOpen));
  panel.setAttribute("aria-hidden", String(!nextOpen));
}

function slugifyGuideHeading(text, index) {
  const slug = String(text)
    .toLowerCase()
    .replace(/`/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || `section-${index + 1}`;
}

function parseGuideMarkdown(markdown) {
  const sections = [];
  let current = null;
  String(markdown).split(/\r?\n/).forEach((line) => {
    const heading = line.match(/^##\s+(.+?)\s*$/);
    if (heading) {
      const title = heading[1].trim();
      current = {id: slugifyGuideHeading(title, sections.length), title, body: ""};
      sections.push(current);
      return;
    }
    if (current && !line.match(/^#\s+/)) {
      current.body += `${line}\n`;
    }
  });
  return sections.length ? sections : [{id: "guide", title: t("guide_title"), body: markdown}];
}

function renderGuideInline(text) {
  return String(text)
    .split(/(`[^`]+`)/g)
    .map((part) => {
      if (part.startsWith("`") && part.endsWith("`")) {
        return `<code>${escapeHtml(part.slice(1, -1))}</code>`;
      }
      return escapeHtml(part).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    })
    .join("");
}

// Image paths are relative to the guide file (as on GitHub) and must stay in /static/; http(s) URLs pass.
function guideImageSrc(src) {
  const value = String(src || "").trim();
  if (/^https?:\/\//i.test(value)) return value;
  if (!value) return "";
  const base = new URL(GUIDE_MARKDOWN_URL, "http://localhost");
  let resolved;
  try {
    resolved = new URL(value, base);
  } catch (err) {
    return "";
  }
  if (resolved.origin !== base.origin || !resolved.pathname.startsWith("/static/")) return "";
  return resolved.pathname;
}

function renderGuideMarkdown(markdown) {
  const lines = String(markdown).trim().split(/\r?\n/);
  const html = [];
  let listType = "";
  let paragraph = [];
  let quoteLines = [];
  let codeFence = false;
  let codeLines = [];

  const flushParagraph = () => {
    if (!paragraph.length) return;
    html.push(`<p>${renderGuideInline(paragraph.join(" "))}</p>`);
    paragraph = [];
  };
  const closeList = () => {
    if (!listType) return;
    html.push(`</${listType}>`);
    listType = "";
  };
  const flushQuote = () => {
    if (!quoteLines.length) return;
    const blocks = [];
    let block = [];
    quoteLines.forEach((line) => {
      if (!line.trim()) {
        if (block.length) {
          blocks.push(block);
          block = [];
        }
        return;
      }
      block.push(line.trim());
    });
    if (block.length) blocks.push(block);
    if (blocks.length) {
      html.push(`<blockquote>${blocks.map((lines) => `<p>${renderGuideInline(lines.join(" "))}</p>`).join("")}</blockquote>`);
    }
    quoteLines = [];
  };
  const openList = (type) => {
    flushParagraph();
    flushQuote();
    if (listType === type) return;
    closeList();
    listType = type;
    html.push(`<${type}>`);
  };

  lines.forEach((line) => {
    if (line.trim().startsWith("```")) {
      if (codeFence) {
        html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        codeFence = false;
        codeLines = [];
      } else {
        flushParagraph();
        closeList();
        flushQuote();
        codeFence = true;
      }
      return;
    }
    if (codeFence) {
      codeLines.push(line);
      return;
    }
    if (!line.trim()) {
      flushParagraph();
      closeList();
      flushQuote();
      return;
    }

    const heading3 = line.match(/^###\s+(.+?)\s*$/);
    const heading4 = line.match(/^####\s+(.+?)\s*$/);
    const image = line.match(/^!\[([^\]]*)\]\(([^)]+)\)\s*$/);
    const quote = line.match(/^>\s?(.*)$/);
    const unordered = line.match(/^-\s+(.+?)\s*$/);
    const ordered = line.match(/^\d+\.\s+(.+?)\s*$/);

    if (heading3 || heading4) {
      flushParagraph();
      closeList();
      flushQuote();
      const level = heading3 ? "h3" : "h4";
      const headingText = (heading3 || heading4)[1];
      const className = heading3 && headingText.trim().toLowerCase() === "overview of the workflow"
        ? ' class="guide-major-heading"'
        : "";
      html.push(`<${level}${className}>${renderGuideInline(headingText)}</${level}>`);
    } else if (image) {
      const src = guideImageSrc(image[2]);
      flushParagraph();
      closeList();
      flushQuote();
      if (src) {
        html.push(`
          <figure class="guide-figure">
            <img src="${escapeHtml(src)}" alt="${escapeHtml(image[1])}" loading="lazy">
            ${image[1] ? `<figcaption>${escapeHtml(image[1])}</figcaption>` : ""}
          </figure>
        `);
      }
    } else if (quote) {
      flushParagraph();
      closeList();
      quoteLines.push(quote[1]);
    } else if (unordered) {
      openList("ul");
      html.push(`<li>${renderGuideInline(unordered[1])}</li>`);
    } else if (ordered) {
      openList("ol");
      html.push(`<li>${renderGuideInline(ordered[1])}</li>`);
    } else {
      flushQuote();
      paragraph.push(line.trim());
    }
  });

  if (codeFence) html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
  flushParagraph();
  closeList();
  flushQuote();
  return html.join("");
}

function setGuideSection(sectionId) {
  const section = guideSections.find((item) => item.id === sectionId) || guideSections[0];
  if (!section) return;
  activeGuideSection = section.id;
  document.querySelectorAll("[data-guide-section]").forEach((button) => {
    const active = button.dataset.guideSection === section.id;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  el("guideContent").innerHTML = `
    <div class="guide-section-kicker">${escapeHtml(section.title)}</div>
    <h2>${escapeHtml(section.title)}</h2>
    ${renderGuideMarkdown(section.body)}
  `;
}

function setGuideSidebarExpanded(expanded) {
  const toggle = el("guideToggleBtn");
  const chapters = el("sidebarGuideChapters");
  if (!toggle || !chapters) return;
  const nextExpanded = Boolean(expanded);
  toggle.setAttribute("aria-expanded", String(nextExpanded));
  chapters.hidden = !nextExpanded;
}

function isGuideSidebarExpanded() {
  const chapters = el("sidebarGuideChapters");
  return Boolean(chapters && !chapters.hidden);
}

function renderSidebarGuideNav() {
  const nav = el("sidebarGuideChapters");
  if (!nav) return;
  nav.innerHTML = guideSections.map((section, index) => `
    <button class="sidebar-guide-chapter" type="button" data-guide-section="${escapeHtml(section.id)}" aria-selected="false">
      <span>${String(index + 1).padStart(2, "0")}</span>
      <strong>${escapeHtml(section.title)}</strong>
    </button>
  `).join("");
  nav.querySelectorAll("[data-guide-section]").forEach((button) => {
    button.addEventListener("click", () => setGuideSection(button.dataset.guideSection));
  });
}

async function loadGuide() {
  setGuideSidebarExpanded(true);
  if (guideMarkdownLoaded) {
    setGuideSection(activeGuideSection || (guideSections[0] && guideSections[0].id));
    return;
  }
  el("guideContent").innerHTML = `<p class="form-message">${escapeHtml(t("guide_loading"))}</p>`;
  try {
    const response = await fetch(GUIDE_MARKDOWN_URL, {cache: "no-cache"});
    if (!response.ok) throw new Error(`Guide request failed: ${response.status}`);
    guideSections = parseGuideMarkdown(await response.text());
    guideMarkdownLoaded = true;
    renderSidebarGuideNav();
    setGuideSection(guideSections[0] && guideSections[0].id);
  } catch (err) {
    console.error(err);
    el("guideContent").innerHTML = `<p class="form-message error">${escapeHtml(t("guide_error"))}</p>`;
  }
}

function positionHelpPopover(button, popover) {
  const margin = 14;
  const gap = 10;
  popover.style.left = "0px";
  popover.style.top = "0px";
  const buttonRect = button.getBoundingClientRect();
  const popoverRect = popover.getBoundingClientRect();
  let left = buttonRect.right + gap;
  if (left + popoverRect.width > window.innerWidth - margin) {
    left = buttonRect.left - popoverRect.width - gap;
  }
  if (left < margin) left = margin;
  let top = buttonRect.top - 8;
  if (top + popoverRect.height > window.innerHeight - margin) {
    top = window.innerHeight - popoverRect.height - margin;
  }
  if (top < margin) top = margin;
  popover.style.left = `${Math.round(left)}px`;
  popover.style.top = `${Math.round(top)}px`;
}

function renderTexts() {
  document.documentElement.lang = language;
  document.querySelectorAll("[data-language]").forEach((button) => {
    button.classList.toggle("active", button.dataset.language === language);
  });
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
    node.placeholder = t(node.dataset.i18nPlaceholder);
  });
  document.querySelector(".side-nav")?.setAttribute("data-kicker", t("nav_kicker"));
  updateAuthUi();
  updateVerificationCooldownUi();
  updateSupportedRegionLabels();
  updateGlacierPickerUi();
  document.querySelectorAll("[data-i18n-aria-label]").forEach((node) => node.setAttribute("aria-label", t(node.dataset.i18nAriaLabel)));
  updateAuthModeUi();
  updatePasswordHints();
  updateModeBanner();
  updateAdvancedOptionsStatus();
  redrawTranslatedMessages();
  updateGmbPeriodsNote();
  // The boundary review details are written in the page language: rebuild them.
  if (boundaryEdit) {
    boundaryEdit.textsChanged = true;  // the details are rebuilt when the editor closes
    refreshBoundaryEdit();
  } else if (boundaryReviewJob && !el("boundaryReviewModal").classList.contains("hidden")) {
    showBoundary(boundaryReviewJob);
  }
}

function updateAuthUi() {
  const loggedIn = Boolean(currentUser);
  const admin = isAdminUser(currentUser);
  el("openAuthBtn").classList.toggle("hidden", loggedIn);
  el("logoutBtn").classList.toggle("hidden", !loggedIn);
  el("openChangePasswordBtn").classList.toggle("hidden", !loggedIn);
  if (el("adminNavBtn")) el("adminNavBtn").classList.toggle("hidden", !admin);
  const name = loggedIn ? String(currentUser.display_name || "").trim() : "";
  el("signedInEmail").textContent = loggedIn ? currentUser.email : "";
  el("signedInEmail").classList.toggle("hidden", !loggedIn || !name || name === currentUser.email);
  el("signedInText").title = el("signedInEmail").title = loggedIn ? currentUser.email : "";
  if (loggedIn) {
    el("signedInText").textContent = name || currentUser.email;
  } else if (guestMode) {
    el("signedInText").textContent = t("guest_preview");
  } else {
    el("signedInText").textContent = t("guest");
  }
  if (!admin && activeView === "admin") setView("workspace");
  updateMaintenanceUi(authConfig.maintenance);
}

function updateMaintenanceUi(status = null) {
  const maintenance = status || authConfig.maintenance || {enabled: false};
  const enabled = Boolean(maintenance.enabled);
  const statusText = el("maintenanceStatusText");
  const toggle = el("maintenanceToggleBtn");
  const banner = el("maintenanceBanner");
  if (statusText) statusText.textContent = enabled ? t("maintenance_enabled") : t("maintenance_disabled");
  if (toggle) toggle.textContent = enabled ? t("maintenance_disable") : t("maintenance_enable");
  if (banner) banner.classList.toggle("hidden", !enabled);
  document.body.classList.toggle("maintenance-on", enabled);
  el("authMaintenanceNotice").classList.toggle("hidden", !enabled);
  updateVerificationCooldownUi();
}

function authHeaders(baseHeaders = {}) {
  const headers = {...baseHeaders};
  if (sessionToken) headers.authorization = `Bearer ${sessionToken}`;
  return headers;
}

async function requestJson(url, options = {}) {
  const headers = authHeaders(options.headers || {});
  if (options.body) headers["content-type"] = "application/json";
  const response = await fetch(url, {...options, headers});
  let data = {};
  try {
    data = await response.json();
  } catch (err) {
    data = {error: response.statusText || t("request_failed")};
  }
  if (!response.ok) {
    const details = data.details || {};
    if (response.status === 401 && sessionToken && data.error === "Login is required.") sessionEnded();
    const error = new Error(fieldErrorText(details.field, interpolate(localizeServerMessage(data.error, details), details)));
    error.status = response.status;
    error.details = details;
    throw error;
  }
  return data;
}

async function loadAuthConfig() {
  try {
    authConfig = await requestJson("/api/auth/config");
  } catch (err) {
    authConfig = {google_oauth_enabled: false, google_client_id: "", email_mode: "dryrun", maintenance: {enabled: false}};
  }
  applyServerLimits(authConfig.limits);
  renderTexts();  // re-render texts with the server's limits and years
  updateMaintenanceUi(authConfig.maintenance);
  updateGoogleSignInUi();
  // The footer link appears when the server names an administrator address (HYDRO2GO_ADMIN_EMAIL).
  const contact = String(authConfig.contact_email || "");
  el("contactLink").href = contact ? `mailto:${contact}` : "#";
  el("contactFooter").hidden = !contact;
}

// Banner while the server only simulates boundaries, preprocessing or HPC runs.
function updateModeBanner(modes = authConfig.modes) {
  const banner = el("simulatedModeBanner");
  if (!banner) return;
  const simulated = (modes && Array.isArray(modes.simulated)) ? modes.simulated : [];
  banner.classList.toggle("hidden", simulated.length === 0);
  if (!simulated.length) return;
  const list = el("simulatedModeList");
  if (list) {
    list.textContent = "";
    for (const part of simulated) {
      const item = document.createElement("li");
      item.textContent = t(`simulated_${part}`);
      list.appendChild(item);
    }
  }
}

// The server (app.py input_limits) is the single source of validation limits.
function applyServerLimits(limits) {
  if (!limits || typeof limits !== "object") return;
  if (Number.isFinite(limits.max_runoff_csv_bytes)) MAX_RUNOFF_CSV_BYTES = limits.max_runoff_csv_bytes;
  if (Number.isFinite(limits.min_spinup_years)) MIN_SPINUP_YEARS = limits.min_spinup_years;
  if (Number.isFinite(limits.model_year_min)) MODEL_YEAR_MIN = limits.model_year_min;
  if (Number.isFinite(limits.model_year_max)) MODEL_YEAR_MAX = limits.model_year_max;
  if (Number.isFinite(limits.job_name_max_length)) JOB_NAME_MAX_LENGTH = limits.job_name_max_length;
  for (const name of Object.keys(MESSAGE_VALUES)) {
    const value = name === "default_winter_months" ? limits[name] : Number(limits[name]);
    if (name === "default_winter_months" ? typeof value === "string" && value : Number.isFinite(value)) {
      MESSAGE_VALUES[name] = value;
    }
  }
  if (Number.isFinite(limits.result_retention_days)) DEFAULT_DOWNLOAD_TTL_DAYS = limits.result_retention_days;
  if (limits.barandun_extent && typeof limits.barandun_extent === "object") BARANDUN_EXTENT = limits.barandun_extent;
  if (limits.glacier_sources_available && typeof limits.glacier_sources_available === "object") {
    glacierSourcesAvailable = limits.glacier_sources_available;
    updateGlacierSources();
  }
  for (const [prefix, min, max] of [
    ["snow", MESSAGE_VALUES.snow_year_min, MESSAGE_VALUES.snow_year_max],
    ["gmb", ...gmbYearLimits()]
  ]) {
    for (const suffix of ["StartYear", "EndYear"]) {
      const input = el(prefix + suffix);
      if (input) { input.min = min; input.max = max; }
    }
  }
  const winterMonths = el("winterMonths");
  if (winterMonths) winterMonths.placeholder = MESSAGE_VALUES.default_winter_months;
  if (limits.region && ["west", "east", "south", "north"].every((k) => Number.isFinite(limits.region[k]))) {
    SUPPORTED_REGION = {...SUPPORTED_REGION, ...limits.region};
    updateSupportedRegionLabels();
  }
  const jobName = el("jobName");
  if (jobName) jobName.maxLength = JOB_NAME_MAX_LENGTH;
  for (const id of ["startYear", "endYear"]) {
    const input = el(id);
    if (input) { input.min = MODEL_YEAR_MIN; input.max = MODEL_YEAR_MAX; }
  }
}

const taskSmartTuneChoices = new Map();

async function loadMaintenanceStatus() {
  if (!isAdminUser()) return;
  try {
    const data = await requestJson("/api/admin/maintenance");
    authConfig.maintenance = data.maintenance;
    updateMaintenanceUi(data.maintenance);
    updateWorkerLimitsUi(data.maintenance);
  } catch (err) {
    const statusText = el("maintenanceStatusText");
    if (statusText) statusText.textContent = err.message || t("maintenance_status_unknown");
  }
}

function updateWorkerLimitsUi(status = null) {
  const maintenance = status || authConfig.maintenance || {};
  const cap = Number(maintenance.worker_thread_cap) || 4;
  [["workerLimitActive", "max_active_workers"], ["workerLimitBoundary", "max_boundary_workers"], ["workerLimitJob", "max_job_workers"]].forEach(([id, key]) => {
    const input = el(id);
    if (!input) return;
    input.max = String(cap);
    if (document.activeElement !== input && maintenance[key]) input.value = String(maintenance[key]);
  });
}

async function saveWorkerLimits() {
  if (!isAdminUser()) return;
  const payload = {
    max_active_workers: numberValue("workerLimitActive"),
    max_boundary_workers: numberValue("workerLimitBoundary"),
    max_job_workers: numberValue("workerLimitJob")
  };
  try {
    const data = await requestJson("/api/admin/worker-limits", {method: "POST", body: JSON.stringify(payload)});
    authConfig.maintenance = data.maintenance;
    updateWorkerLimitsUi(data.maintenance);
    setMessage("workerLimitsStatus", () => t("worker_limits_saved"), "ok");
  } catch (err) {
    setMessage("workerLimitsStatus", err.message || t("request_failed"), "error");
  }
}

async function toggleMaintenance() {
  if (!isAdminUser()) return;
  const enabled = !(authConfig.maintenance && authConfig.maintenance.enabled);
  try {
    const data = await requestJson("/api/admin/maintenance", {
      method: "POST",
      body: JSON.stringify({enabled})
    });
    authConfig.maintenance = data.maintenance;
    updateMaintenanceUi(data.maintenance);
  } catch (err) {
    alert(err.message || t("request_failed"));
  }
}

function loadGoogleScript() {
  return new Promise((resolve, reject) => {
    if (window.google && window.google.accounts && window.google.accounts.id) {
      resolve();
      return;
    }
    const existing = document.querySelector("script[data-google-identity]");
    if (existing) {
      existing.addEventListener("load", resolve, {once: true});
      existing.addEventListener("error", reject, {once: true});
      return;
    }
    const script = document.createElement("script");
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.dataset.googleIdentity = "true";
    script.addEventListener("load", resolve, {once: true});
    script.addEventListener("error", reject, {once: true});
    document.head.appendChild(script);
  });
}

async function updateGoogleSignInUi() {
  const panel = el("googleSignInPanel");
  if (!panel) return;
  panel.classList.toggle("hidden", !authConfig.google_oauth_enabled || !["login", "register"].includes(authMode));
  setEmailAuthExpanded(true);
  if (!authConfig.google_oauth_enabled || googleInitialized) return;
  try {
    await loadGoogleScript();
    window.google.accounts.id.initialize({
      client_id: authConfig.google_client_id,
      callback: handleGoogleCredential
    });
    window.google.accounts.id.renderButton(el("googleSignInButton"), {
      theme: "outline",
      size: "large",
      width: Math.min(340, Math.max(200, window.innerWidth - 80)),
      text: "continue_with"
    });
    googleInitialized = true;
  } catch (err) {
    panel.classList.add("hidden");
  }
}

function verificationNotice(data) {
  if (data.prototype_code) {
    return `${t("prototype_email_mode")} ${t("prototype_code_returned")}: ${data.prototype_code}`;
  }
  return t("verification_code_sent");
}

async function register() {
  if (authBusy || el("registerBtn").disabled) return;
  if (!validateAuthFields(["registerEmail", "registerPassword"], "registerPassword")) return;
  const email = normalizedAuthEmail("registerEmail");
  setAuthBusy(true);
  setMessage("authResult", "");
  setMessage("verificationSendStatus", "");
  try {
    const data = await requestJson("/api/auth/register", {
      method: "POST", body: JSON.stringify({email, display_name: value("displayName"), password: value("registerPassword"), preferred_language: language})
    });
    registrationEmailSent = email;
    el("registrationCodeStep").classList.remove("hidden");
    el("verificationCode").value = data.prototype_code || "";
    setMessage("verificationSendStatus", () => (data.prototype_code ? verificationNotice(data) : t("code_sent_to").replace("{email}", email)), "ok");
    startVerificationCooldown(data.resend_cooldown_seconds ?? 60);
  } catch (err) {
    const retryAfter = Number(err.details && err.details.retry_after_seconds);
    if (err.status === 429 && retryAfter > 0) startVerificationCooldown(retryAfter);
    if (err.message === t("err_email_registered")) {
      el("email").value = email;
      setAuthTab("login", false);
      setMessage("authResult", () => t("email_registered_login"), "error");
    } else setMessage("verificationSendStatus", err.message, "error");
  } finally {
    setAuthBusy(false);
    if (registrationEmailSent && authMode === "register") el("verificationCode").focus();
    else if (authMode === "login") el("password").focus();
  }
}

async function verifyEmail() {
  if (authBusy || el("verifyEmailBtn").disabled || !registrationEmailSent) return;
  if (!validateAuthFields(["verificationCode"])) return;
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    const data = await requestJson("/api/auth/verify-email", {method: "POST", body: JSON.stringify({email: registrationEmailSent, code: value("verificationCode")})});
    if (data.token) {
      clearAuthSecrets();
      await finishSignIn(data);
      return;
    }
    el("email").value = registrationEmailSent;
    clearAuthSecrets();
    setAuthTab("login", false);
    setMessage("authResult", () => t("registration_complete_login"), "ok");
  } catch (err) {
    setMessage("authResult", err.message, "error");
  } finally {
    setAuthBusy(false);
    if (authMode === "login") el("password").focus();
  }
}

async function finishSignIn(data) {
  sessionToken = data.token;
  currentUser = data.user;
  guestMode = false;
  localStorage.setItem("hydro2go_session_token", sessionToken);
  updateAuthUi();
  const signedInEmail = currentUser.email;
  setMessage("authResult", () => `${t("logged_in_as")}: ${signedInEmail}`, "ok");
  closeAuthModal(true);
  if (el("appShell") && el("appShell").classList.contains("hidden")) enterApp(postLoginView || "workspace", false);
  await loadJobs();
}

async function login() {
  if (authBusy || !validateAuthFields(["email", "password"])) return;
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    const data = await requestJson("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({email: value("email"), password: value("password")})
    });
    await finishSignIn(data);
  } catch (err) {
    setMessage("authResult", err.message === t("err_email_not_verified") ? t("unverified_recovery") : err.message, "error");
  } finally {
    setAuthBusy(false);
  }
}

async function handleGoogleCredential(response) {
  if (authBusy) return;
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    const data = await requestJson("/api/auth/google", {
      method: "POST",
      body: JSON.stringify({credential: response.credential, preferred_language: language})
    });
    sessionToken = data.token;
    currentUser = data.user;
    guestMode = false;
    localStorage.setItem("hydro2go_session_token", sessionToken);
    updateAuthUi();
    closeAuthModal(true);
    if (el("appShell") && el("appShell").classList.contains("hidden")) enterApp(postLoginView || "workspace", false);
    await loadJobs();
  } catch (err) {
    setMessage("authResult", err.message, "error");
  } finally {
    setAuthBusy(false);
  }
}

async function logout() {
  try {
    if (sessionToken) {
      await requestJson("/api/auth/logout", {method: "POST", body: JSON.stringify({})});
    }
  } catch (err) {
    // Local logout still clears an expired session.
  }
  for (const state of resultDownloads.values()) {
    state.cancelled = true;
    if (state.controller) state.controller.abort();
  }
  resultDownloads.clear();
  renderDownloadStatus();
  sessionToken = "";
  currentUser = null;
  guestMode = false;
  localStorage.removeItem("hydro2go_session_token");
  updateAuthUi();
  setMessage("authResult", () => t("logged_out"));
  renderJobs([]);
  enterApp("workspace", false);
}

async function loadMe() {
  if (!sessionToken) {
    updateAuthUi();
    return;
  }
  try {
    const data = await requestJson("/api/auth/me");
    currentUser = data.authenticated ? data.user : null;
    if (!currentUser) {
      sessionToken = "";
      localStorage.removeItem("hydro2go_session_token");
    }
  } catch (err) {
    sessionToken = "";
    currentUser = null;
    localStorage.removeItem("hydro2go_session_token");
  }
  updateAuthUi();
}

// The server no longer knows this session (expired, or signed out in another tab): show the page as signed
// out and offer the login at once, instead of "Login is required" beside a Logout button. The form stays.
function sessionEnded() {
  sessionToken = "";
  currentUser = null;
  localStorage.removeItem("hydro2go_session_token");
  updateAuthUi();
  openAuthModal("login");
  setMessage("authResult", () => t("session_expired"), "error");
}

function openRecovery() {
  el("resetEmail").value = currentUser ? currentUser.email : value("email");
  if (recoveryEmailSent !== normalizedAuthEmail("resetEmail")) invalidateRecovery();
  setAuthTab("recovery");
}

function invalidateRecovery() {
  recoveryEmailSent = "";
  el("resetPasswordForm").classList.add("hidden");
  ["resetCode", "newPassword", "confirmResetPassword"].forEach((id) => { el(id).value = ""; });
  setMessage("resetSendStatus", "");
  updatePasswordHints();
}

async function requestPasswordReset() {
  if (authBusy || el("requestPasswordResetBtn").disabled || !validateAuthFields(["resetEmail"])) return;
  const email = normalizedAuthEmail("resetEmail");
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    const data = await requestJson("/api/auth/request-password-reset", {method: "POST", body: JSON.stringify({email})});
    recoveryEmailSent = email;
    el("resetPasswordForm").classList.remove("hidden");
    el("resetCode").value = data.prototype_code || "";
    setMessage("resetSendStatus", () => (data.prototype_code ? verificationNotice(data) : t("reset_notice").replace("{email}", email)), "ok");
    startVerificationCooldown(data.resend_cooldown_seconds ?? 60, "reset");
  } catch (err) {
    const retryAfter = Number(err.details && err.details.retry_after_seconds);
    if (err.status === 429 && retryAfter > 0) startVerificationCooldown(retryAfter, "reset");
    setMessage("authResult", err.message, "error");
  } finally {
    setAuthBusy(false);
    if (recoveryEmailSent) el("resetCode").focus();
  }
}

function passwordUpdateComplete(email) {
  for (const state of resultDownloads.values()) {
    state.cancelled = true;
    if (state.controller) state.controller.abort();
  }
  resultDownloads.clear();
  renderDownloadStatus();
  sessionToken = "";
  currentUser = null;
  guestMode = false;
  localStorage.removeItem("hydro2go_session_token");
  updateAuthUi();
  renderJobs([]);
  clearAuthSecrets();
  el("email").value = email;
  setAuthTab("login", false);
  setMessage("authResult", () => t("password_saved_login"), "ok");
}

async function resetPassword() {
  if (authBusy || el("resetPasswordBtn").disabled || !recoveryEmailSent) return;
  if (!validateAuthFields(["resetCode", "newPassword", "confirmResetPassword"], "newPassword", "confirmResetPassword")) return;
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    await requestJson("/api/auth/reset-password", {method: "POST", body: JSON.stringify({email: recoveryEmailSent, code: value("resetCode"), new_password: value("newPassword")})});
    passwordUpdateComplete(recoveryEmailSent);
  } catch (err) {
    setMessage("authResult", err.message, "error");
  } finally {
    setAuthBusy(false);
    if (authMode === "login") el("password").focus();
  }
}

async function changePassword() {
  if (authBusy || !currentUser) return;
  if (!validateAuthFields(["currentPassword", "changeNewPassword", "confirmChangePassword"], "changeNewPassword", "confirmChangePassword")) return;
  if (value("currentPassword") === value("changeNewPassword")) {
    setMessage("authResult", () => t("err_password_same"), "error");
    el("changeNewPassword").focus();
    return;
  }
  const email = currentUser.email;
  setAuthBusy(true);
  setMessage("authResult", "");
  try {
    await requestJson("/api/auth/change-password", {method: "POST", body: JSON.stringify({current_password: value("currentPassword"), new_password: value("changeNewPassword")})});
    passwordUpdateComplete(email);
  } catch (err) {
    if (err.status === 401) {
      passwordUpdateComplete(email);
      setMessage("authResult", () => t("err_login_required"), "error");
    } else setMessage("authResult", err.message, "error");
  } finally {
    setAuthBusy(false);
    if (authMode === "login") el("password").focus();
  }
}

let MIN_SPINUP_YEARS = 2;
let MODEL_YEAR_MIN = 1951;
let MODEL_YEAR_MAX = 2025;
let JOB_NAME_MAX_LENGTH = 16;
const CALIBRATION_COMPONENTS = [
  {id: "calibrateTr", key: "calibrate_tr", prefix: "runoff"},
  {id: "calibrateWr", key: "calibrate_wr", prefix: "winterRunoff"},
  {id: "calibrateScf", key: "calibrate_scf", prefix: "snow"},
  {id: "calibrateGmb", key: "calibrate_gmb", prefix: "gmb"}
];

function componentEnabled(prefix) {
  const item = CALIBRATION_COMPONENTS.find((c) => c.prefix === prefix);
  return !item || el(item.id).checked;
}

function runoffFileNeeded() {
  return componentEnabled("runoff") || componentEnabled("winterRunoff");
}

function calibrationYears() {
  const switches = {};
  CALIBRATION_COMPONENTS.forEach((c) => { switches[c.key] = el(c.id).checked; });
  return {
    runoff_calibration_years: `${value("runoffStartYear")}-${value("runoffEndYear")}`,
    winter_runoff_calibration_years: `${value("winterRunoffStartYear")}-${value("winterRunoffEndYear")}`,
    snow_calibration_years: `${value("snowStartYear")}-${value("snowEndYear")}`,
    glacier_gmb_calibration_years: `${value("gmbStartYear")}-${value("gmbEndYear")}`,
    winter_months: winterMonthsValue(),
    ...switches
  };
}

function winterMonthsValue() {
  const input = el("winterMonths");
  const text = (input && input.value.trim()) || MESSAGE_VALUES.default_winter_months;
  // A hidden (no automatic calibration) or disabled (WR off) field cannot be
  // corrected by the user, so an invalid leftover falls back to the default.
  const editable = el("autoCalibration") && el("autoCalibration").checked && el("calibrateWr") && el("calibrateWr").checked;
  return editable || parseWinterMonths(text) ? text : MESSAGE_VALUES.default_winter_months;
}

// Same rules as the server (core.parse_winter_months): "10-3" wraps over the
// new year, "11,12,1,2" lists months; each month once and not all twelve.
function parseWinterMonths(text) {
  const value = String(text || "").trim().replace(/[\u2013\u2014]/g, "-");
  if (!value) return null;
  const range = value.match(/^(\d{1,2})\s*-\s*(\d{1,2})$/);
  let months = [];
  if (range) {
    // Same rules as the preprocessing outlet table: a range is a winter across
    // the new year (10-3) of at most 6 months; other month sets are lists.
    const first = Number(range[1]);
    const last = Number(range[2]);
    if (first < 1 || first > 12 || last < 1 || last > 12 || first <= last) return null;
    months = [first];
    while (months[months.length - 1] !== last) months.push(months[months.length - 1] % 12 + 1);
    if (months.length > 6) return null;
  } else {
    const parts = value.split(/[,;/\s]+/).filter(Boolean);
    for (const part of parts) {
      if (!/^\d{1,2}$/.test(part)) return null;
      const month = Number(part);
      if (month < 1 || month > 12 || months.includes(month)) return null;
      months.push(month);
    }
  }
  return months.length && months.length < 12 ? months : null;
}

// Warning text for a GMB period [start, end) shorter than gmb_short_period_years, else "".
// The interpolation reason holds for Hugonnet only (Barandun and own tables give the years).
function gmbShortPeriodWarning(start, end) {
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return "";
  const key = gmbSource() === "hugonnet" ? "gmb_short_period_warning" : "gmb_short_period_warning_neutral";
  return end - start < Number(MESSAGE_VALUES.gmb_short_period_years)
    ? t(key).replace("{period}", `${start}-${end}`) : "";
}

// Own glacier mass balance table: {name, content, glaciers, periods: [[start, end), ...]}; null = Hugonnet.
let ownGmbPayload = null;

// Light client-side reading for the status line; the server validates the table fully.
function csvRows(text) {
  // Comma-separated cells; double quotes may enclose a cell (with "" for a quote).
  return text.replace(/^\ufeff/, "").split(/\r?\n/).map(line => {
    const cells = [];
    let cell = "", quoted = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (quoted && c === '"' && line[i + 1] === '"') { cell += '"'; i++; }
      else if (c === '"') quoted = !quoted;
      else if (c === "," && !quoted) { cells.push(cell.trim()); cell = ""; }
      else cell += c;
    }
    cells.push(cell.trim());
    return cells;
  }).filter(cells => cells.some(Boolean));
}

function parseOwnGmbTable(name, content) {
  const rows = csvRows(content);
  if (rows.length < 2) throw new Error(t("own_gmb_invalid"));
  const columns = rows[0].map(h => h.match(/^(\d{4})(?:\s*-\s*(\d{4}))?$/));
  const inventoryOf = id => /^RGI60-\d{2}\.\d{5}$/i.test(id) ? "rgi6" : (/^RGI2000-v7\.0-G-\d{2}-\d{5}$/i.test(id) ? "rgi7" : "");
  const glaciers = rows.slice(1).filter(r => inventoryOf(r[0]));
  const inventories = new Set(glaciers.map(r => inventoryOf(r[0])));
  if (!glaciers.length || glaciers.length !== rows.length - 1 || inventories.size !== 1 || !columns.some(Boolean)) throw new Error(t("own_gmb_invalid"));
  const periods = [];
  glaciers.forEach(r => columns.forEach((m, i) => {
    if (m && r[i]) periods.push([Number(m[1]), m[2] ? Number(m[2]) : Number(m[1]) + 1]);
  }));
  return {name, content, glaciers: glaciers.length, periods, inventory: [...inventories][0]};
}

// GMB observation: an own table replaces the chosen source (Hugonnet or Barandun).
function gmbSource() {
  return ownGmbPayload ? "own" : ((el("gmbSource") && el("gmbSource").value) || "hugonnet");
}

// [first, last] GMB years of the source (period boundaries, 1 January).
function gmbYearLimits() {
  const source = gmbSource();
  if (source === "own") return [MODEL_YEAR_MIN, MODEL_YEAR_MAX + 1];
  if (source === "barandun") return [MESSAGE_VALUES.barandun_year_min, MESSAGE_VALUES.barandun_year_max];
  return [MESSAGE_VALUES.gmb_year_min, MESSAGE_VALUES.gmb_year_max];
}

function outletInsideBarandun() {
  const lon = numberValue("longitude"), lat = numberValue("latitude");
  return !Number.isFinite(lon) || !Number.isFinite(lat) || (lon >= BARANDUN_EXTENT.lon_min &&
    lon <= BARANDUN_EXTENT.lon_max && lat >= BARANDUN_EXTENT.lat_min && lat <= BARANDUN_EXTENT.lat_max);
}

function applyGmbYearLimits() {
  const [min, max] = gmbYearLimits();
  ["gmbStartYear", "gmbEndYear"].forEach(id => {
    if (!el(id)) return;
    el(id).min = min;
    el(id).max = max;
  });
  updateGmbPeriodsNote();
}

function setOwnGmb(payload) {
  ownGmbPayload = payload;
  el("clearOwnGmbBtn")?.classList.toggle("hidden", !payload);
  if (el("gmbSource")) el("gmbSource").disabled = Boolean(payload);
  applyGmbYearLimits();
  updateGlacierSources();
}

// Glacier outlines and ice thickness (data-source drawer): notes, and an own GMB table must list ids of the
// chosen outlines (the server refuses a mismatch too); the target-glacier map shows the chosen outlines.
let glacierSourcesAvailable = {rgi7: true, iceboost: true};

function updateGlacierSources() {
  const outlines = el("glacierOutlines"), thickness = el("iceThickness");
  if (!outlines || !thickness) return;
  const rgi7 = Array.from(outlines.options).find(option => option.value === "rgi7");
  const iceboost = Array.from(thickness.options).find(option => option.value === "iceboost");
  // RGI 7.0 needs the RGI 7.0 IceBoost mosaic, so it cannot be chosen when IceBoost is missing here.
  if (rgi7) rgi7.disabled = !glacierSourcesAvailable.rgi7 || !glacierSourcesAvailable.iceboost;
  if (iceboost) iceboost.disabled = !glacierSourcesAvailable.iceboost;
  if (rgi7?.disabled && outlines.value === "rgi7") outlines.value = "rgi6";
  if (iceboost?.disabled && thickness.value === "iceboost") thickness.value = "farinotti";
  const usesRgi7 = outlines.value === "rgi7";
  // With RGI 7.0 only IceBoost matches: every other thickness option is greyed out (src/funcs/glacier_catalog
  // MATCHING_THICKNESS; the server refuses the combination too).
  Array.from(thickness.options).forEach(option => {
    const mismatch = usesRgi7 && option.value !== "iceboost";
    option.disabled = mismatch || (option.value === "iceboost" && !glacierSourcesAvailable.iceboost);
    option.title = mismatch ? t("ice_thickness_rgi7_note") : "";
  });
  if (usesRgi7 && thickness.value !== "iceboost") {
    thickness.value = "iceboost";
    if (typeof updateDataUploadRows === "function") updateDataUploadRows();
  }
  if (el("iceThicknessRgi7Note")) el("iceThicknessRgi7Note").hidden = !usesRgi7;
  if (el("glacierOutlinesNote")) el("glacierOutlinesNote").hidden = !usesRgi7;
  if (el("iceThicknessNote")) el("iceThicknessNote").hidden = thickness.value !== "iceboost";
  if (el("ownGmbInventoryNote")) el("ownGmbInventoryNote").hidden = !ownGmbInventoryMismatch();
  if (typeof scheduleGlacierOutlines === "function" && inputMap) scheduleGlacierOutlines();
}

function ownGmbInventoryMismatch() {
  return Boolean(ownGmbPayload) && ownGmbPayload.inventory !== (value("glacierOutlines") || "rgi6");
}

function updateGmbPeriodsNote() {
  const note = el("gmbPeriodsNote");
  if (!note) return;
  if (ownGmbPayload) {
    const start = numberValue("gmbStartYear"), end = numberValue("gmbEndYear");
    const inside = ownGmbPayload.periods.filter(([s, e]) => s >= start && e <= end);
    const labels = [...new Set(inside.map(([s, e]) => `${s}-${e}`))].sort();
    const text = labels.length
      ? t("own_gmb_loaded").replace("{name}", ownGmbPayload.name).replace("{count}", ownGmbPayload.glaciers).replace("{periods}", labels.join(", "))
      : t("own_gmb_none_inside").replace("{name}", ownGmbPayload.name);
    const short = inside.map(([s, e]) => gmbShortPeriodWarning(s, e)).find(Boolean) || "";
    note.textContent = short;
    setMessage("ownGmbStatus", text, labels.length ? "ok" : "error");
    return;
  }
  setMessage("ownGmbStatus", "");
  if (gmbSource() === "barandun") {
    const start = numberValue("gmbStartYear"), end = numberValue("gmbEndYear");
    note.textContent = [t("gmb_barandun_period").replace("{period}", `${start}-${end}`),
      gmbShortPeriodWarning(start, end)].filter(Boolean).join(" ");
    note.classList.toggle("error", false);
    el("barandunMapBtn")?.classList.remove("hidden");
    setMessage("gmbSourceNote", outletInsideBarandun() ? `${t("gmb_barandun_weak")} ${t("gmb_barandun_fallback")}` : t("gmb_barandun_outside"),
      outletInsideBarandun() ? "" : "error");
    return;
  }
  el("barandunMapBtn")?.classList.add("hidden");
  setMessage("gmbSourceNote", "");
  const start = numberValue("gmbStartYear"), end = numberValue("gmbEndYear");
  const valid = Number.isFinite(start) && Number.isFinite(end) && end > start;
  note.textContent = valid ? [`${t("gmb_periods_used")}: ${interpolate(t("gmb_period_span"), {start, end, last: end - 1})}`,
    gmbShortPeriodWarning(start, end)]
    .filter(Boolean).join(" ") : t("err_gmb_years_no_period");
  note.classList.toggle("error", !valid);
}

function updateCalibrationComponentToggles() {
  CALIBRATION_COMPONENTS.forEach((c) => {
    const enabled = el(c.id).checked;
    const card = el(c.id).closest(".year-card");
    if (card) card.classList.toggle("disabled", !enabled);
    [c.prefix + "StartYear", c.prefix + "EndYear"].forEach((id) => { el(id).disabled = !enabled; });
  });
  const winterMonths = el("winterMonths");
  if (winterMonths) winterMonths.disabled = !el("calibrateWr").checked;
  if (!runoffFileNeeded()) setMessage("runoffStatus", "", "");
}

function selectedCalibrationRunTarget() {
  const selected = document.querySelector('input[name="calibrationRunTarget"]:checked');
  return selected ? selected.value : "local";
}

function supportedLeafletBounds(paddingDegrees = 0) {
  return [
    [SUPPORTED_REGION.south - paddingDegrees, SUPPORTED_REGION.west - paddingDegrees],
    [SUPPORTED_REGION.north + paddingDegrees, SUPPORTED_REGION.east + paddingDegrees]
  ];
}

function isWithinSupportedRegion(lat, lng) {
  return (
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    lng >= SUPPORTED_REGION.west &&
    lng <= SUPPORTED_REGION.east &&
    lat >= SUPPORTED_REGION.south &&
    lat <= SUPPORTED_REGION.north
  );
}

function parseConstraintPoints(id, required = false) {
  const lines = value(id).trim().split(/\n/).filter((line) => line.trim());
  if (required && !lines.length) throw new Error(t("dem_points_error"));
  return lines.map((line) => {
    const tokens = line.trim().split(/[,\uFF0C\s]+/);
    const pair = tokens.map(Number);
    if (tokens.length !== 2 || pair.some((v) => !Number.isFinite(v)) ||
        Math.abs(pair[0]) > 180 || pair[1] <= -80 || pair[1] >= 84) {
      throw new Error(t("dem_points_error"));
    }
    return pair;
  });
}

function syncConstraintPointMarkers() {
  if (!inputMap || !window.L) return;
  if (!inputConstraintMarkers) inputConstraintMarkers = L.layerGroup().addTo(inputMap);
  inputConstraintMarkers.clearLayers();
  if (value("delineationMode") !== "upstream_points") return;
  for (const [id, prefix, color] of [["requiredUpstreamPoints", "R", "#087f5b"], ["excludedUpstreamPoints", "X", "#a52371"]]) {
    let points;
    try { points = parseConstraintPoints(id); } catch { continue; }
    points.forEach(([lon, lat], index) => {
      L.marker([lat, lon], {icon: L.divIcon({
        className: "constraint-point-marker",
        html: `<span style="background:${color}">${prefix}${index + 1}</span>`,
        iconSize: [30, 24], iconAnchor: [15, 12]
      }), title: `${prefix}${index + 1}: ${lon}, ${lat}`}).addTo(inputConstraintMarkers);
    });
  }
}

function editConstraintMapPoint(lat, lng, removeLast = false) {
  const role = value("constraintMapRole");
  if (value("delineationMode") !== "upstream_points" || role === "outlet") {
    if (!removeLast) setOutletCoordinates(lat, lng, true);
    return;
  }
  if (!removeLast && !isWithinSupportedRegion(lat, lng)) {
    setMessage("jobError", () => t("err_coordinates_range"), "error");
    return;
  }
  const id = role === "required" ? "requiredUpstreamPoints" : "excludedUpstreamPoints";
  let points;
  try { points = parseConstraintPoints(id); } catch (err) {
    setMessage("jobError", err.message, "error");
    return;
  }
  if (removeLast) points.pop();
  else points.push([lng, lat]);
  el(id).value = points.map(([lon, latitude]) => `${lon.toFixed(6)}, ${latitude.toFixed(6)}`).join("\n");
  setMessage("jobError", "");
  syncConstraintPointMarkers();
}

// Glacier picker for the target-glacier boundary method: outlines of the chosen inventory
// (data sources, Glacier outlines: RGI 6.0 or 7.0) on the outlet map from GET /api/glaciers (zoom >= GLACIER_MIN_ZOOM, at most
// GLACIER_MAX_SPAN degrees around the map centre); in pick mode a click selects
// a glacier for #targetGlacierId and never moves the outlet.
const GLACIER_MIN_ZOOM = 11;
const GLACIER_PICK_ZOOM = 12;
const GLACIER_MAX_SPAN = 0.5;
const glacierPicker = {
  pickMode: false, fromDialog: false, layer: null, hint: null, timer: null, controller: null,
  key: "", state: "idle", count: 0, truncated: false, error: "", note: "", known: new Map(),
};

function glacierModeActive() {
  return value("delineationMode") === "glacier_target";
}

function glacierSummaryText(props) {
  if (!props) return "";
  const area = Number(props.area_km2);
  return [props.rgi_id, props.name, Number.isFinite(area) ? `${area.toFixed(area < 1 ? 3 : 2)} km²` : ""]
    .filter(Boolean).join(" · ");
}

// Request box: the visible map clipped to GLACIER_MAX_SPAN around its centre and to the supported region.
function glacierRequestBox(map) {
  const bounds = map.getBounds();
  const center = map.getCenter();
  const half = GLACIER_MAX_SPAN / 2 - 0.005;
  const clip = (low, high, mid, min, max) => [Math.max(low, mid - half, min), Math.min(high, mid + half, max)];
  const [west, east] = clip(bounds.getWest(), bounds.getEast(), center.lng, SUPPORTED_REGION.west, SUPPORTED_REGION.east);
  const [south, north] = clip(bounds.getSouth(), bounds.getNorth(), center.lat, SUPPORTED_REGION.south, SUPPORTED_REGION.north);
  if (!(west < east && south < north)) return null;
  // Rounded outwards to 0.01 degree (still within the span cap) so small pans reuse the cached response.
  const down = v => Math.floor(v * 100) / 100, up = v => Math.ceil(v * 100) / 100;
  return [down(west), down(south), up(east), up(north)].map(v => Number(v.toFixed(2)));
}

function glacierStyle(feature) {
  const selected = feature && feature.id === value("targetGlacierId").trim();
  return selected
    ? {color: "#c2255c", weight: 3, fillColor: "#f06595", fillOpacity: 0.35}
    : {color: "#1971c2", weight: 1.2, fillColor: "#74c0fc", fillOpacity: glacierPicker.pickMode ? 0.28 : 0.15};
}

function ensureGlacierLayer() {
  if (glacierPicker.layer || !inputMap || !window.L) return glacierPicker.layer;
  glacierPicker.layer = L.geoJSON(null, {
    style: glacierStyle,
    onEachFeature(feature, layer) {
      layer.bindTooltip(() => glacierSummaryText(feature.properties) +
        (glacierPicker.pickMode ? `: ${t("glacier_pick_tooltip_hint")}` : ""), {sticky: true});
      layer.on("click", (event) => {
        if (!glacierPicker.pickMode) return;  // normal mode: the click reaches the map and moves the outlet
        L.DomEvent.stopPropagation(event);
        selectTargetGlacier(feature);
      });
    },
  }).addTo(inputMap);
  return glacierPicker.layer;
}

function clearGlacierOutlines() {
  if (glacierPicker.controller) glacierPicker.controller.abort();
  glacierPicker.controller = null;
  glacierPicker.key = "";
  if (glacierPicker.layer) glacierPicker.layer.clearLayers();
}

function scheduleGlacierOutlines() {
  clearTimeout(glacierPicker.timer);
  glacierPicker.timer = setTimeout(refreshGlacierOutlines, 250);
}

async function refreshGlacierOutlines() {
  if (!inputMap || !window.L || !glacierModeActive()) {
    clearGlacierOutlines();
    glacierPicker.state = "idle";
    updateGlacierPickerUi();
    return;
  }
  if (inputMap.getZoom() < GLACIER_MIN_ZOOM) {
    clearGlacierOutlines();
    glacierPicker.state = "zoom";
    updateGlacierPickerUi();
    return;
  }
  const box = glacierRequestBox(inputMap);
  if (!box) {
    clearGlacierOutlines();
    glacierPicker.state = "none";
    updateGlacierPickerUi();
    return;
  }
  const key = `${glacierInventory()}:${box.join(",")}`;
  if (key === glacierPicker.key) return;
  if (glacierPicker.controller) glacierPicker.controller.abort();
  const controller = window.AbortController ? new AbortController() : null;
  glacierPicker.controller = controller;
  glacierPicker.key = key;
  glacierPicker.state = "loading";
  updateGlacierPickerUi();
  try {
    const data = await requestGlaciers(`bbox=${box.join(",")}`, controller);
    if (glacierPicker.controller !== controller) return;
    renderGlacierOutlines(data);
  } catch (err) {
    if (glacierPicker.controller !== controller || (err && err.name === "AbortError")) return;
    glacierPicker.key = "";
    glacierPicker.state = "error";
    glacierPicker.error = err.message || t("request_failed");
    updateGlacierPickerUi();
  }
}

function glacierInventory() {
  return value("glacierOutlines") === "rgi7" ? "rgi7" : "rgi6";
}

// A picker text with the label of the outlines shown ({inventory}: RGI 6.0 or RGI 7.0).
function glacierText(key) {
  return t(key).replace("{inventory}", glacierInventory() === "rgi7" ? "RGI 7.0" : "RGI 6.0");
}

async function requestGlaciers(query, controller) {
  const response = await fetch(`/api/glaciers?${query}&inventory=${glacierInventory()}`, controller ? {signal: controller.signal} : {});
  let data = {};
  try { data = await response.json(); } catch (err) { data = {error: response.statusText}; }
  if (!response.ok) throw new Error(localizeServerMessage(data.error, data.details || {}) || t("request_failed"));
  return data;
}

function renderGlacierOutlines(data) {
  const layer = ensureGlacierLayer();
  if (!layer) return;
  const features = Array.isArray(data.features) ? data.features : [];
  layer.clearLayers();
  features.forEach(feature => glacierPicker.known.set(feature.id, feature.properties));
  layer.addData({type: "FeatureCollection", features});
  glacierPicker.state = features.length ? "shown" : "none";
  glacierPicker.count = features.length;
  glacierPicker.truncated = Boolean(data.truncated);
  updateGlacierPickerUi();
}

function restyleGlacierOutlines() {
  if (glacierPicker.layer) glacierPicker.layer.setStyle(glacierStyle);
  const selected = value("targetGlacierId").trim();
  if (glacierPicker.layer) {
    glacierPicker.layer.eachLayer(layer => {
      if (layer.feature && layer.feature.id === selected && layer.bringToFront) layer.bringToFront();
    });
  }
}

function selectTargetGlacier(feature) {
  const props = feature.properties || {};
  glacierPicker.known.set(feature.id, props);
  const input = el("targetGlacierId");
  input.value = props.rgi_id || feature.id;
  input.dispatchEvent(new Event("input", {bubbles: true}));
  input.dispatchEvent(new Event("change", {bubbles: true}));
  glacierPicker.note = "";
  setMessage("advancedOptionsError", "");
  const reopen = glacierPicker.fromDialog;
  setGlacierPickMode(false);
  restyleGlacierOutlines();
  if (reopen) {
    openAdvancedOptions();
    const fraction = el("targetGlacierFraction");
    (fraction.value === "" ? fraction : input).focus();
  }
}

// A click between outlines (or before they are loaded): the glacier containing it, or the nearest within 300 m.
async function pickGlacierAt(lat, lng) {
  if (!isWithinSupportedRegion(lat, lng)) {
    glacierPicker.note = t("err_coordinates_range");
    updateGlacierPickerUi();
    return;
  }
  glacierPicker.note = t("glacier_map_loading");
  updateGlacierPickerUi();
  try {
    const data = await requestGlaciers(`lon=${lng.toFixed(5)}&lat=${lat.toFixed(5)}`, null);
    if (!glacierPicker.pickMode) return;
    if (!data.feature) {
      glacierPicker.note = glacierText("glacier_pick_nothing");
      updateGlacierPickerUi();
      return;
    }
    const layer = ensureGlacierLayer();
    let drawn = false;
    if (layer) layer.eachLayer(item => { if (item.feature && item.feature.id === data.feature.id) drawn = true; });
    if (layer && !drawn) layer.addData(data.feature);
    selectTargetGlacier(data.feature);
  } catch (err) {
    glacierPicker.note = t("glacier_map_error").replace("{error}", err.message || t("request_failed"));
    updateGlacierPickerUi();
  }
}

function setGlacierPickMode(on, options = {}) {
  const active = Boolean(on) && glacierModeActive() && Boolean(inputMap);
  glacierPicker.pickMode = active;
  glacierPicker.fromDialog = active && Boolean(options.fromDialog);
  glacierPicker.note = "";
  if (inputMap) {
    inputMap.getContainer().classList.toggle("glacier-pick-mode", active);
    if (active && !glacierPicker.hint && window.L) {
      glacierPicker.hint = L.control({position: "topright"});
      glacierPicker.hint.onAdd = () => {
        const node = L.DomUtil.create("div", "glacier-pick-hint");
        node.setAttribute("role", "note");
        return node;
      };
    }
    if (glacierPicker.hint) {
      if (active) glacierPicker.hint.addTo(inputMap);
      else glacierPicker.hint.remove();
    }
    if (active && inputMap.getZoom() < GLACIER_MIN_ZOOM) {
      const outlet = outletLatLngFromInputs();
      inputMap.setView(outlet || inputMap.getCenter(), GLACIER_PICK_ZOOM);
    }
  }
  restyleGlacierOutlines();
  updateGlacierPickerUi();
  if (active) scheduleGlacierOutlines();
}

function updateGlacierPickerUi() {
  const active = glacierModeActive();
  el("glacierMapTools").classList.toggle("hidden", !active);
  const id = value("targetGlacierId").trim();
  const props = glacierPicker.known.get(id);
  el("targetGlacierSummary").textContent = props ? glacierSummaryText(props) : "";
  const toggle = el("glacierPickToggle");
  toggle.dataset.i18n = glacierPicker.pickMode ? "glacier_pick_stop" : "glacier_pick_start";
  toggle.textContent = t(toggle.dataset.i18n);
  toggle.setAttribute("aria-pressed", String(glacierPicker.pickMode));
  const parts = [];
  if (id) parts.push(t("glacier_pick_selected").replace("{glacier}", props ? glacierSummaryText(props) : id));
  const mapState = {
    zoom: glacierText("glacier_map_zoom"),
    loading: t("glacier_map_loading"),
    none: glacierText("glacier_map_none"),
    error: t("glacier_map_error").replace("{error}", glacierPicker.error),
    shown: glacierText(glacierPicker.truncated ? "glacier_map_truncated" : "glacier_map_shown").replace("{count}", glacierPicker.count),
  }[glacierPicker.state];
  if (mapState) parts.push(mapState);
  if (glacierPicker.pickMode) parts.push(t("glacier_pick_hint"));
  if (glacierPicker.note) parts.push(glacierPicker.note);
  el("glacierMapStatus").textContent = parts.join(" ");
  const hint = glacierPicker.hint && glacierPicker.hint.getContainer && glacierPicker.hint.getContainer();
  if (hint) {
    hint.textContent = [t("glacier_pick_hint_short"), glacierPicker.state === "zoom" ? glacierText("glacier_map_zoom") : "",
      glacierPicker.note].filter(Boolean).join(" ");
  }
}

// Boundary method changed: outlines only for the target-glacier method; pick mode ends otherwise.
function syncGlacierPicker() {
  if (!glacierModeActive() && glacierPicker.pickMode) setGlacierPickMode(false);
  if (glacierModeActive()) scheduleGlacierOutlines();
  else refreshGlacierOutlines();
  updateGlacierPickerUi();
}

let restoredDelineationExtras = {};
// A model with fewer years gets a warning on the form.
const MODEL_YEARS_RECOMMENDED = 10;
// false once the snow/GMB period was entered or restored (refreshObservationYearsForModelYears).
const observationYearsAuto = {snow: true, gmb: true};

// Rows of /api/model-parameters (default_parameter.csv); empty until loaded.
let modelParameterDefaults = [];
// Overrides restored from a job before the table was loaded.
let pendingParameterOverrides = {};

// Advanced options live in a dialog; the form row summarizes what is not default.
function updateAdvancedOptionsStatus() {
  const parts = [];
  const small = value("smallBasinDelineation") || "merit";
  if (small !== "merit") parts.push(t(small === "dem" ? "advanced_status_small_dem" : "advanced_status_small_off"));
  const key = {upstream_points: "advanced_status_points", glacier_target: "advanced_status_glacier"}[value("delineationMode")];
  if (key) parts.push(t(key));
  if ((value("uploadElevationCorrection") || "on") === "off") parts.push(t("advanced_status_elevation_off"));
  if ((value("prcpResampleMeth") || "nearest") === "bilinear") parts.push(t("advanced_status_prcp_bilinear"));
  if ((value("temResampleMeth") || "bilinear") === "nearest") parts.push(t("advanced_status_tem_nearest"));
  const lapse = (value("tLapseRatePer100m") || "").trim();
  if (lapse && Number(lapse.replace(",", ".")) !== 0.65) parts.push(t("advanced_status_t_lapse_rate").replace("{rate}", lapse));
  const areaMethod = value("glacierAreaMethod") || "delta_h";
  if (areaMethod !== "delta_h") parts.push(t(areaMethod === "row" ? "advanced_status_area_row" : "advanced_status_area_va_glacier"));
  const freezeYear = (value("glacierFreezeUntilYear") || "").trim();
  if (freezeYear && freezeYear !== "0") parts.push(t("advanced_status_glacier_freeze").replace("{year}", freezeYear));
  const scfShare = (value("scfMinValidFraction") || "").trim();
  if (scfShare && Number(scfShare.replace(",", ".")) !== 0.4) parts.push(t("advanced_status_scf_valid").replace("{value}", scfShare));
  let count = Object.keys(pendingParameterOverrides).length;
  try { if (modelParameterDefaults.length) count = Object.keys(parameterOverridesPayload()).length; } catch (err) { count = 0; }
  if (count) parts.push(t("advanced_status_parameters").replace("{count}", count));
  el("advancedOptionsStatus").textContent = parts.length ? parts.join(" · ") : t("advanced_status_default");
  el("advancedOptionsStatus").classList.toggle("is-custom", parts.length > 0);
}

// Rows shown in a more intuitive unit than the PEST value they hold; the payload stays in PEST values.
// PG1: P * exp(PG * dz), so % per 100 m = 100 (exp(100 PG) - 1). TLAPSE: how much colder per 100 m,
// a positive number, so its table bounds are the PEST bounds swapped. digits: of the table's own values.
const PARAMETER_DISPLAY = {
  pg1: {unit: "parameter_unit_pg1", digits: 2,
    show: (row, pest) => 100 * Math.expm1(100 * pest), read: (row, shown) => Math.log1p(shown / 100) / 100},
  tlapse: {unit: "parameter_unit_tlapse", digits: 2, swapped: true,
    show: (row, pest) => -100 * (pest * row.scale + row.offset), read: (row, shown) => (-shown / 100 - row.offset) / row.scale},
};

// The cell that shows a PEST field (and the reverse): low and up change places on a swapped row.
function parameterCellField(row, field) {
  return PARAMETER_DISPLAY[row.name]?.swapped && field !== "initial" ? (field === "low" ? "up" : "low") : field;
}

function parameterToTable(row, pest) {
  const display = PARAMETER_DISPLAY[row.name];
  if (!display) return pest;
  const own = [row, row.when_calibrated].some(base => base && [base.initial, base.low, base.up].includes(pest));
  return Number(display.show(row, pest).toPrecision(own ? display.digits : 6));
}

// A table value that reads as the default or a bound shown for it is exactly that value, not its rounded unit.
function parameterFromTable(row, shown, base) {
  const display = PARAMETER_DISPLAY[row.name];
  if (!display || !Number.isFinite(shown)) return shown;
  const bounds = [row, row.when_calibrated].flatMap(item => (item ? [item.low, item.up] : []));
  const exact = [base, ...bounds].find((pest) => shown === parameterToTable(row, pest));
  return exact !== undefined ? exact : Number(display.read(row, shown).toPrecision(10));
}

// Default initial/low/up of a row: a row fixed by default that is ticked is calibrated with
// its when_calibrated values (advanced_settings.CALIBRATED_WHEN_TICKED).
function parameterBase(row, calibrate) {
  return calibrate && !row.calibrate && row.when_calibrated ? row.when_calibrated : row;
}

// Ticking (unticking) such a row shows its calibration (fixed) values; a value the user typed stays.
// Unticking a row whose value comes from the forcing settings (pg1, tem1, pcf1, ...) restores its
// fixed values: its bounds have no effect on a fixed run.
function applyTickedParameterDefaults(box) {
  const row = modelParameterDefaults.find(item => item.name === box.dataset.name);
  if (!row) return;
  const restore = row.initial_from_forcing && !box.checked;
  if (!row.when_calibrated && !restore) return;
  const from = parameterBase(row, !box.checked);
  const to = parameterBase(row, box.checked);
  const cell = key => document.querySelector(`#parameterTable [data-name="${row.name}"][data-field="${parameterCellField(row, key)}"]`);
  for (const key of ["low", "up"]) if (cell(key)) cell(key).textContent = parameterToTable(row, to[key]);
  const input = cell("initial");
  if (input && (restore || Number(input.value) === parameterToTable(row, from.initial))) input.value = parameterToTable(row, to.initial);
}

// Changed rows only: {name: {initial?, calibrate?}}; the range of a row is fixed. Throws on an invalid row.
function parameterOverridesPayload() {
  if (!modelParameterDefaults.length) return {...pendingParameterOverrides};
  const result = {};
  for (const row of modelParameterDefaults) {
    const cell = field => document.querySelector(`#parameterTable [data-name="${row.name}"][data-field="${field}"]`);
    const calibrate = cell("calibrate").checked;
    const base = parameterBase(row, calibrate);
    const change = {};
    if (!row.initial_from_forcing) {
      const input = cell("initial");
      const initial = input.value.trim() === "" ? NaN : parameterFromTable(row, Number(input.value), base.initial);
      if (!Number.isFinite(initial)) throw new Error(t("parameter_error_number").replace("{name}", row.label));
      if (initial < base.low || initial > base.up) throw new Error(t("parameter_error_range").replace("{name}", row.label));
      if (initial !== base.initial) change.initial = initial;
    }
    if (calibrate !== row.calibrate) change.calibrate = calibrate;
    if (Object.keys(change).length) result[row.name] = change;
  }
  return result;
}

function renderParameterTable(overrides = {}) {
  const body = document.querySelector("#parameterTable tbody");
  if (!body) return;
  body.replaceChildren();
  for (const row of modelParameterDefaults) {
    const change = overrides[row.name] || {};
    const tr = document.createElement("tr");
    tr.dataset.name = row.name;
    const name = document.createElement("td");
    name.textContent = row.label;
    name.title = `${row.description} (${row.name})`;
    const unit = document.createElement("td");
    unit.textContent = row.unit;
    const display = PARAMETER_DISPLAY[row.name];
    if (display) {
      unit.dataset.i18n = display.unit;  // follows a language switch
      unit.textContent = t(display.unit);
    } else if (row.scale !== 1 || row.offset !== 0) {
      // The table holds PEST values; show how they map to the model unit.
      const scaled = row.scale === 1 ? "x" : `${row.scale}·x`;
      const shift = row.offset ? ` ${row.offset < 0 ? "−" : "+"} ${Math.abs(row.offset)}` : "";
      const label = document.createElement("span");
      label.dataset.i18n = "parameter_model_value";  // follows a language switch
      label.textContent = t("parameter_model_value");
      unit.append(" (", label, ` = ${scaled}${shift})`);
    }
    const calibrate = document.createElement("td");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = change.calibrate ?? row.calibrate;
    Object.assign(box.dataset, {name: row.name, field: "calibrate"});
    box.setAttribute("aria-label", `${row.label} calibrate`);
    calibrate.append(box);
    tr.append(name, unit, calibrate);
    const base = parameterBase(row, box.checked);
    const initialTd = document.createElement("td");
    const input = document.createElement("input");
    const shownRange = [base.low, base.up].map(v => parameterToTable(row, v)).sort((a, b) => a - b);
    input.type = "number";
    input.step = "any";
    input.min = shownRange[0];
    input.max = shownRange[1];
    input.value = parameterToTable(row, change.initial ?? base.initial);
    Object.assign(input.dataset, {name: row.name, field: "initial"});
    input.setAttribute("aria-label", `${row.label} initial`);
    if (row.initial_from_forcing) {
      input.disabled = true;
      input.title = t("parameter_from_forcing");
    }
    initialTd.append(input);
    tr.append(initialTd);
    // The range is shown, not editable (advanced_settings refuses low and up).
    for (const key of ["low", "up"]) {
      const td = document.createElement("td");
      const bound = document.createElement("span");
      bound.className = "parameter-bound";
      bound.textContent = parameterToTable(row, base[parameterCellField(row, key)]);
      Object.assign(bound.dataset, {name: row.name, field: key});
      td.append(bound);
      tr.append(td);
    }
    body.append(tr);
  }
  markChangedParameterRows();
}

function markChangedParameterRows() {
  for (const row of modelParameterDefaults) {
    const tr = document.querySelector(`#parameterTable tr[data-name="${row.name}"]`);
    if (!tr) continue;
    const changed = [...tr.querySelectorAll("input[data-field]")].some(input => input.dataset.field === "calibrate"
      ? input.checked !== row.calibrate
      : !input.disabled && Number(input.value) !== parameterToTable(row, row.initial));
    tr.classList.toggle("changed", changed);
  }
}

function restoreParameterOverrides(overrides) {
  pendingParameterOverrides = {...(overrides || {})};
  if (modelParameterDefaults.length) renderParameterTable(pendingParameterOverrides);
}

function restoreBoundaryEditForm(job) {
  // The job is discarded: the form now holds the only copy of these settings.
  jobFormDirty = true;
  const metadata = job.metadata || {};
  const input = {...metadata, ...(metadata.job_input || {})};
  // The CSV still chosen on this page stays when it is the one this job was submitted with; a file of another
  // job is never reused, and a browser cannot restore a file input from the server.
  const sentRunoff = metadata.pending_runoff_upload || metadata.runoff_upload || {};
  const sameRunoff = Boolean(runoffFilePayload && runoffFilePayload.name === metadata.runoff_file_name
    && Number(runoffFilePayload.size) === Number(sentRunoff.runoff_file_size));
  if (!sameRunoff) { runoffFileReady = false; runoffFilePayload = null; runoffCsvYearRange = null; }
  setMessage("modelYearsMovedNote", "");
  const fields = {jobName: job.job_name, longitude: job.outlet_longitude,
    latitude: job.outlet_latitude, resolution: job.model_res || job.model_resolution_100m * 100,
    startYear: job.simulation_start_year, endYear: job.simulation_end_year,
    precipitationSource: input.precipitation_source || "local",
    temperatureSource: input.temperature_source || "local",
    demSource: input.dem_source || "srtm90",
    landUseSource: input.land_use_source || "globcover2009",
    soilSource: input.soil_source || "hihydrosoil",
    glacierOutlines: input.glacier_outlines || "rgi6",
    debrisSource: input.debris_source || "scherler2018",
    iceThickness: input.ice_thickness || "farinotti",
    spinupYears: input.spinup_years ?? 0, purpose: job.job_purpose || ""};
  Object.entries(fields).forEach(([id, val]) => { if (el(id) && val != null) el(id).value = val; });
  el("precipitationSource")?.dispatchEvent(new Event("change"));
  el("temperatureSource")?.dispatchEvent(new Event("change"));
  if (el("soilGravelCorrection")) el("soilGravelCorrection").checked = input.soil_gravel_correction !== false;
  el("soilSource")?.dispatchEvent(new Event("change"));
  const d = input.delineation || {};
  restoredDelineationExtras = {};
  for (const key of ["delineation_resolution_m", "delineation_window_radii_m"]) {
    if (d[key] != null) restoredDelineationExtras[key] = d[key];
  }
  el("delineationMode").value = d.delineation_mode || "gauge";
  el("smallBasinDelineation").value = input.small_basin_delineation || "merit";
  el("uploadElevationCorrection").value = input.upload_elevation_correction || "on";
  el("prcpResampleMeth").value = input.prcp_resample_meth || "nearest";
  el("temResampleMeth").value = input.tem_resample_meth || "bilinear";
  el("tLapseRatePer100m").value = input.t_lapse_rate_per_100m || "";
  updateLapseRateState();
  el("glacierAreaMethod").value = input.glacier_area_method || "delta_h";
  el("glacierFreezeUntilYear").value = input.glacier_freeze_until_year || "";
  el("scfMinValidFraction").value = input.scf_min_valid_fraction || "";
  restoreParameterOverrides(input.parameter_overrides);
  el("requiredUpstreamPoints").value = (d.required_upstream_points || []).map(p => p.join(", ")).join("\n");
  el("excludedUpstreamPoints").value = (d.excluded_upstream_points || []).map(p => p.join(", ")).join("\n");
  el("upstreamPointSnapRadius").value = d.upstream_point_snap_radius_m ?? "";
  el("outletSearchRadius").value = d.outlet_search_radius_m ?? "";
  el("targetGlacierId").value = d.target_glacier_id || "";
  el("targetGlacierFraction").value = d.target_min_fraction ?? "";
  el("glacierOutletSearchRadius").value = d.outlet_search_radius_m ?? "";
  el("delineationMode").dispatchEvent(new Event("change"));
  updateAdvancedOptionsStatus();
  el("autoCalibration").checked = Boolean(job.enable_auto_calibration);
  CALIBRATION_COMPONENTS.forEach(c => { el(c.id).checked = input[c.key] ?? true; });
  for (const [key, prefix] of [["runoff_calibration_years", "runoff"],
      ["winter_runoff_calibration_years", "winterRunoff"], ["snow_calibration_years", "snow"],
      ["glacier_gmb_calibration_years", "gmb"]]) {
    const parts = String(input[key] || "").match(/^(\d{4})-(\d{4})$/);
    if (parts) { el(prefix + "StartYear").value = parts[1]; el(prefix + "EndYear").value = parts[2]; }
    if (parts && prefix in observationYearsAuto) observationYearsAuto[prefix] = false;
    if (parts && RUNOFF_PREFIXES.includes(prefix)) runoffYearsAuto = false;
  }
  el("winterMonths").value = input.winter_months || MESSAGE_VALUES.default_winter_months;
  try {
    if (el("gmbSource")) el("gmbSource").value = input.gmb_source || "hugonnet";
    setOwnGmb(input.own_gmb_content ? parseOwnGmbTable(input.own_gmb_file_name || "own_gmb.csv", input.own_gmb_content) : null);
  } catch (err) { setOwnGmb(null); }
  el(input.calibration_run_target === "hpc" ? "calibrationRunHpc" : "calibrationRunLocal").checked = true;
  if (!sameRunoff) el("runoffFile").value = "";
  updateCalibrationComponentToggles(); updateCalibrationToggle(); updateGmbPeriodsNote(); updateModelYearsWarning();
  updateOutletMarker(true);
}

// Values used for blank fields of the boundary method (shown as placeholders).
const DELINEATION_DEFAULTS = {upstreamPointSnapRadius: 500, outletSearchRadius: 1000,
  targetGlacierFraction: 0.9, glacierOutletSearchRadius: 2000};
// The delineator's smallest DEM window (local_dem.delineate_local_dem): an outlet search radius must stay inside it.
const OUTLET_SEARCH_RADIUS_LIMIT_M = 4000;

function delineationNumber(id) {
  const text = String(value(id) ?? "").trim();
  return text === "" ? DELINEATION_DEFAULTS[id] : Number(text);
}

function delineationPayload() {
  if (value("delineationMode") === "glacier_target") {
    const id = value("targetGlacierId").trim();
    const fraction = delineationNumber("targetGlacierFraction");
    const search = delineationNumber("glacierOutletSearchRadius");
    if (!/^(RGI60-\d{2}\.\d{5}|RGI2000-v7\.0-G-\d{2}-\d{5})$/.test(id) || !Number.isFinite(fraction) || fraction <= 0 || fraction > 1 || !Number.isFinite(search) || search <= 0) {
      throw new Error(t("dem_glacier_error"));
    }
    return {delineation_mode: "glacier_target", target_glacier_id: id,
      target_min_fraction: fraction, outlet_search_radius_m: search,
      delineation_resolution_m: [30, 60, 90].includes(numberValue("resolution")) ? numberValue("resolution") : 90, ...restoredDelineationExtras};
  }
  if (value("delineationMode") !== "upstream_points") return {};
  const snap = delineationNumber("upstreamPointSnapRadius");
  const search = delineationNumber("outletSearchRadius");
  if (!Number.isFinite(snap) || snap <= 0 || !Number.isFinite(search) || search <= 0) {
    throw new Error(t("dem_points_error"));
  }
  if (search >= OUTLET_SEARCH_RADIUS_LIMIT_M) throw new Error(t("err_outlet_search_radius_max"));
  return {
    delineation_mode: "upstream_points",
    required_upstream_points: parseConstraintPoints("requiredUpstreamPoints", true),
    excluded_upstream_points: parseConstraintPoints("excludedUpstreamPoints", false),
    upstream_point_snap_radius_m: snap,
    outlet_search_radius_m: search,
    delineation_resolution_m: [30, 60, 90].includes(numberValue("resolution")) ? numberValue("resolution") : 90,
    ...restoredDelineationExtras
  };
}

// Temperature lapse rate in degC per 100 m: "" (default 0.65) or a positive number from 0.3 to 0.9
// (advanced_settings.normalize_t_lapse_rate); a decimal comma is accepted.
function lapseRatePayload() {
  const input = el("tLapseRatePer100m");
  // By the rule, not input.disabled: setBusy disables every input while a job is submitted.
  if (!input || lapseRateNotApplicable()) return "";
  const text = String(input.value || "").trim().replace(",", ".");
  if (!text) return "";
  const number = Number(text);
  if (!Number.isFinite(number) || number < 0.3 || number > 0.9) throw new Error(t("err_t_lapse_rate_range"));
  return text;
}

// Uploaded temperature with the elevation correction off: temperature_downscale_flag = 0, so a
// lapse rate cannot act and the input is disabled (the server refuses it as well).
function lapseRateNotApplicable() {
  return (value("temperatureSource") || "local") === "upload" && (value("uploadElevationCorrection") || "on") === "off";
}

function updateLapseRateState() {
  const input = el("tLapseRatePer100m");
  if (!input) return;
  const off = lapseRateNotApplicable();
  input.disabled = off;
  if (off) input.value = "";
}

// Year of fixed glacier geometry: "" (off) or a year; the server checks it against the simulation years
// (advanced_settings.check_glacier_freeze_year).
function glacierFreezePayload() {
  const text = String(value("glacierFreezeUntilYear") || "").trim();
  if (!text || text === "0") return "";
  if (!/^\d{4}$/.test(text)) throw new Error(t("err_glacier_freeze_year"));
  return text;
}

// Smallest clear-sky share of an SCF month: "" (default 0.4) or a number from 0 to 0.9; a decimal comma is accepted.
function scfValidFractionPayload() {
  const text = String(value("scfMinValidFraction") || "").trim().replace(",", ".");
  if (!text) return "";
  const number = Number(text);
  if (!Number.isFinite(number) || number < 0 || number > 0.9) throw new Error(t("err_scf_min_valid_fraction"));
  return text;
}

function jobPayload() {
  const modelRes = numberValue("resolution");
  const runoffFile = el("runoffFile").files && el("runoffFile").files[0];
  return {
    precipitation_source: value("precipitationSource") || "local",
    temperature_source: value("temperatureSource") || "local",
    dem_source: value("demSource") || "srtm90",
    land_use_source: value("landUseSource") || "globcover2009",
    soil_source: value("soilSource") || "hihydrosoil",
    soil_gravel_correction: el("soilGravelCorrection") ? el("soilGravelCorrection").checked : true,
    glacier_outlines: value("glacierOutlines") || "rgi6",
    debris_source: value("debrisSource") || "scherler2018",
    ice_thickness: value("iceThickness") || "farinotti",
    job_name: value("jobName"),
    own_gmb_file_name: ownGmbPayload ? ownGmbPayload.name : "",
    own_gmb_content: ownGmbPayload ? ownGmbPayload.content : "",
    gmb_source: value("gmbSource") || "hugonnet",
    delineation: delineationPayload(),
    small_basin_delineation: value("smallBasinDelineation") || "merit",
    parameter_overrides: parameterOverridesPayload(),
    upload_elevation_correction: value("uploadElevationCorrection") || "on",
    prcp_resample_meth: value("prcpResampleMeth") || "nearest",
    tem_resample_meth: value("temResampleMeth") || "bilinear",
    t_lapse_rate_per_100m: lapseRatePayload(),
    glacier_area_method: value("glacierAreaMethod") || "delta_h",
    glacier_freeze_until_year: glacierFreezePayload(),
    scf_min_valid_fraction: scfValidFractionPayload(),
    model_res: modelRes,
    model_resolution_100m: modelRes / 100,
    outlet_longitude: numberValue("longitude"),
    outlet_latitude: numberValue("latitude"),
    simulation_start_year: numberValue("startYear"),
    simulation_end_year: numberValue("endYear"),
    spinup_years: numberValue("spinupYears"),
    job_purpose: value("purpose"),
    enable_auto_calibration: el("autoCalibration").checked,
    calibration_run_target: el("autoCalibration").checked ? selectedCalibrationRunTarget() : "none",
    runoff_file_name: runoffFileReady && runoffFile ? runoffFile.name : "",
    runoff_file_content: runoffFileReady && runoffFilePayload ? runoffFilePayload.content : "",
    runoff_file_size: runoffFileReady && runoffFilePayload ? runoffFilePayload.size : 0,
    ...calibrationYears()
  };
}

function forcingYearsText(option, start, end) {
  return interpolate(t("err_forcing_years"), {start, end, first: option.dataset.firstYear, last: option.dataset.lastYear});
}

function validateJobBeforeBoundary() {
  const startYear = numberValue("startYear");
  const endYear = numberValue("endYear");
  const lat = numberValue("latitude");
  const lng = numberValue("longitude");
  clearInvalidFields();
  try { delineationPayload(); parameterOverridesPayload(); lapseRatePayload(); glacierFreezePayload(); scfValidFractionPayload(); } catch (err) {
    openAdvancedOptions();
    setMessage("advancedOptionsError", err.message, "error");
    setMessage("jobError", err.message, "error");
    return false;
  }
  if (!isWithinSupportedRegion(lat, lng)) {
    return showFieldError("outlet", () => t("err_coordinates_range"));
  }
  if (startYear < MODEL_YEAR_MIN || endYear > MODEL_YEAR_MAX) {
    return showFieldError(startYear < MODEL_YEAR_MIN ? "simulation_years" : "simulation_end_year", () => t("err_model_year_range"));
  }
  const temperatureOption = el("temperatureSource")?.selectedOptions[0];
  if (temperatureOption?.dataset.firstYear && (startYear < Number(temperatureOption.dataset.firstYear) || endYear > Number(temperatureOption.dataset.lastYear))) {
    return showFieldError("temperature_source", () => forcingYearsText(temperatureOption, startYear, endYear));
  }
  const sourceOption = el("precipitationSource")?.selectedOptions[0];
  if (sourceOption?.dataset.firstYear && (startYear < Number(sourceOption.dataset.firstYear) || endYear > Number(sourceOption.dataset.lastYear))) {
    return showFieldError("precipitation_source", () => forcingYearsText(sourceOption, startYear, endYear));
  }
  if (startYear > endYear) {
    return showFieldError("simulation_years", () => t("err_years_order"));
  }
  // Same rule as the server (MIN_SPINUP_YEARS): the groundwater reset needs two spin-up years.
  const spinupYears = numberValue("spinupYears") || 0;
  if (!Number.isInteger(spinupYears) || spinupYears < MIN_SPINUP_YEARS || startYear + spinupYears > endYear) {
    return showFieldError("spinup_years", () => t("err_spinup_years"));
  }
  if (el("autoCalibration").checked && !CALIBRATION_COMPONENTS.some((c) => el(c.id).checked)) {
    return showFieldError("calibrate_tr", () => t("err_calibration_component_required"));
  }
  if (el("autoCalibration").checked && runoffFileNeeded() && !runoffFileReady) {
    // A chosen file that was refused keeps its reason: "upload a CSV" would not help.
    const chosen = el("runoffFile").files && el("runoffFile").files.length;
    const reason = chosen && el("runoffStatus").textContent.trim();
    if (reason) return showFieldError("runoff_file_name", reason);
    setMessage("runoffStatus", () => t("err_runoff_file_required"), "error");
    return showFieldError("runoff_file_name", () => t("err_runoff_file_required"));
  }
  if (el("autoCalibration").checked && !validateRunoffCalibrationYears(true)) {
    return false;
  }
  return true;
}

function outletLatLngFromInputs() {
  const lat = numberValue("latitude");
  const lng = numberValue("longitude");
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return null;
  if (!isWithinSupportedRegion(lat, lng)) return null;
  return [lat, lng];
}

function addRiverTiles(map) {
  L.tileLayer(RIVER_TILE_URL, {
    attribution: RIVER_TILE_ATTRIBUTION,
    maxZoom: 17
  }).addTo(map);
}

function createSupportedRegionDecoration(map) {
  const bounds = supportedLeafletBounds();
  const rectangle = L.rectangle(bounds, {
    color: "#0ea5e9",
    weight: 10.5,
    opacity: 0.95,
    dashArray: "22 14",
    fillColor: "#0ea5e9",
    fillOpacity: 0.045,
    interactive: false,
    className: "supported-region-rect"
  }).addTo(map);

  const control = L.control({position: "bottomleft"});
  control.onAdd = () => {
    const node = L.DomUtil.create("div", "supported-region-control");
    node.textContent = t("supported_region_label");
    return node;
  };
  control.addTo(map);

  return {rectangle, control};
}

function updateSupportedRegionLabels() {
  [inputSupportedRegion, boundarySupportedRegion].forEach((decoration) => {
    if (!decoration) return;
    const controlNode = decoration.control && decoration.control.getContainer();
    if (controlNode) controlNode.textContent = t("supported_region_label");
  });
}

function setOutletCoordinates(lat, lng, pan = false) {
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
  if (!isWithinSupportedRegion(lat, lng)) {
    setMessage("jobError", () => t("err_coordinates_range"), "error");
    return;
  }
  setMessage("jobError", "", "");
  el("latitude").value = lat.toFixed(4);
  el("longitude").value = lng.toFixed(4);
  updateOutletMarker(pan);
}

function updateOutletMarker(pan = false) {
  if (!inputMap || !window.L) return;
  const latLng = outletLatLngFromInputs();
  if (!latLng) return;
  if (!inputMarker) {
    inputMarker = L.marker(latLng, {
      icon: L.divIcon({
        className: "",
        html: '<div class="outlet-marker"></div>',
        iconSize: [24, 24],
        iconAnchor: [12, 24]
      })
    }).addTo(inputMap);
  } else {
    inputMarker.setLatLng(latLng);
  }
  if (pan) inputMap.setView(latLng, Math.max(inputMap.getZoom(), 7));
}

function refreshInputMapLayout(attempt = 0) {
  if (!inputMap) return;
  const container = inputMap.getContainer();
  const rect = container ? container.getBoundingClientRect() : null;
  if ((!rect || rect.width <= 0 || rect.height <= 0) && attempt < 6) {
    setTimeout(() => refreshInputMapLayout(attempt + 1), 80);
    return;
  }
  inputMap.invalidateSize();
  inputMap.fitBounds(supportedLeafletBounds(), {padding: [24, 24], animate: false});
  updateOutletMarker(false);
}

function ensureInputMap() {
  if (inputMap || !window.L || !el("outletMap")) return;
  const initial = outletLatLngFromInputs() || [37.492, 71.557];
  const maxBounds = supportedLeafletBounds(3);
  inputMap = L.map("outletMap", {
    scrollWheelZoom: true,
    maxBounds,
    maxBoundsViscosity: 1.0
  }).setView(initial, 6);
  addRiverTiles(inputMap);
  inputSupportedRegion = createSupportedRegionDecoration(inputMap);
  inputMap.on("click", (event) => {
    jobFormDirty = true;
    if (glacierPicker.pickMode) {
      pickGlacierAt(event.latlng.lat, event.latlng.lng);  // picking a glacier never moves the outlet
      return;
    }
    editConstraintMapPoint(event.latlng.lat, event.latlng.lng);
  });
  inputMap.on("moveend", () => { if (glacierModeActive()) scheduleGlacierOutlines(); });
  refreshInputMapLayout();
  syncConstraintPointMarkers();
}

async function submitJob() {
  if (isBusy) return;
  if (guestMode || !sessionToken) {
    setMessage("jobError", () => t(guestMode ? "guest_submit_hint" : "login_required_short"), "error");
    openAuthModal("login");
    return;
  }
  if (!validateJobBeforeBoundary()) return;
  // Read the form before setBusy disables its inputs.
  let body;
  try {
    body = JSON.stringify(jobPayload());
  } catch (err) {
    setMessage("jobError", err.message, "error");
    return;
  }
  setMessage("jobError", () => t("submitting"));
  setBusy(true, "processing_boundary_body");
  let submittedJob = null;
  try {
    const data = await requestJson("/api/jobs", {method: "POST", body});
    currentJob = data.job;
    submittedJob = data.job;
    jobFormDirty = false;
    closeBoundaryReviewModal();
  } catch (err) {
    setMessage("jobError", err.message, "error");
    if (err.details && err.details.field) markInvalidField(err.details.field);
  } finally {
    setBusy(false);
  }
  if (submittedJob) {
    await loadJobs("jobsList", false);
    setView("tasks");
    const noticeKey = hasBoundaryQueueDelay(submittedJob) ? "job_queued" : "job_boundary_processing";
    setMessage("jobsNotice", () => t(noticeKey), "ok");
    boundaryNoticeJobId = submittedJob.id;
    boundaryNoticeUserStatus = "";
    showQueueOverlay(submittedJob);
    startBoundaryPolling(submittedJob.id);
  }
}

function resolutionLabel(job) {
  const meters = Number(job.model_res || value("resolution"));
  if (meters < 1000) return `${meters.toLocaleString()} m`;
  return `${(meters / 1000).toLocaleString()} km`;
}

// A delineated boundary's count is area / cell area; an uploaded or edited one is counted
// cell by cell (every cell it covers in part), as the map editor counts.
function jobCellsAreCounted(job) {
  return job.metadata?.boundary?.source === "user_upload";
}

// The outlet the model uses: the input point moved onto the network or the boundary grid, once known.
function jobModelOutlet(job) {
  const outlet = job.metadata?.boundary?.model_outlet;
  return Array.isArray(outlet) && outlet.length === 2 ? outlet.map(Number) : [Number(job.outlet_longitude), Number(job.outlet_latitude)];
}

function fillBoundarySummary(job) {
  const counted = jobCellsAreCounted(job);
  const cellsLabel = el("summaryGridCellsLabel");
  if (cellsLabel) {
    cellsLabel.dataset.i18n = counted ? "grid_cells" : "grid_cells_estimated";
    cellsLabel.textContent = t(cellsLabel.dataset.i18n);
  }
  el("summaryGridCells").textContent = (counted ? "" : "≈ ") + pageNumber(Math.round(Number(job.estimated_grid_cells || 0)));
  el("summaryArea").textContent = `${pageNumber(Number(job.basin_area_km2 || 0), {maximumFractionDigits: 1})} km²`;
  el("summaryResolution").textContent = resolutionLabel(job);
  el("summaryOutlet").textContent = jobModelOutlet(job).map((v) => v.toFixed(4)).join(", ");
  const previewUrl = el("previewUrl");
  if (previewUrl) previewUrl.value = job.public_preview_url || "";
}

// Extent of the Barandun glaciers: static/barandun_extent.geojson.
const BARANDUN_LINE_STYLE = {color: "#1d5fd1", weight: 2, dashArray: "8 6", fill: false, interactive: false};
let barandunExtent = null;
let barandunMap = null;
let barandunMapLine = null;
let barandunMapOutlet = null;
let barandunReviewLine = null;

function loadBarandunExtent() {
  barandunExtent ||= fetch("/static/barandun_extent.geojson").then((response) => {
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }).catch((err) => { barandunExtent = null; throw err; });
  return barandunExtent;
}

function barandunMapHintText(properties) {
  return interpolate(t("barandun_map_hint"), {
    count: Number(properties.glaciers || 0).toLocaleString(),
    margin: properties.margin_km,
    smallest: properties.smallest_glacier_km2,
    share: Math.round(100 * Number(properties.share_of_glacier_area_inside || 0))
  });
}

async function openBarandunMap() {
  el("barandunMapModal").classList.remove("hidden");
  el("closeBarandunMapBtn").focus();
  setMessage("barandunMapError", "");
  el("barandunMapHint").textContent = t("barandun_review_note");
  let extent;
  try {
    extent = await loadBarandunExtent();
  } catch (err) {
    setMessage("barandunMapError", () => t("barandun_map_unavailable"), "error");
    return;
  }
  el("barandunMapHint").textContent = barandunMapHintText(extent.properties || {});
  if (el("barandunMapModal").classList.contains("hidden")) return;
  if (!window.L) {
    setMessage("barandunMapError", () => t("barandun_map_unavailable"), "error");
    return;
  }
  if (!barandunMap) {
    barandunMap = L.map("barandunMap", {scrollWheelZoom: true});
    addRiverTiles(barandunMap);
    barandunMapLine = L.geoJSON(extent, {style: BARANDUN_LINE_STYLE}).addTo(barandunMap);
  }
  barandunMap.invalidateSize();
  barandunMap.fitBounds(barandunMapLine.getBounds(), {padding: [12, 12], animate: false});
  // Before the job exists the basin is only known by its outlet; the boundary review shows the basin with this line.
  if (barandunMapOutlet) barandunMap.removeLayer(barandunMapOutlet);
  barandunMapOutlet = null;
  const lat = numberValue("latitude"), lon = numberValue("longitude");
  if (Number.isFinite(lat) && Number.isFinite(lon)) {
    barandunMapOutlet = L.circleMarker([lat, lon], {radius: 6, color: "#a83a34", fillColor: "#a83a34", fillOpacity: 0.9})
      .bindTooltip(t("outlet")).addTo(barandunMap);
  }
}

function closeBarandunMap() {
  el("barandunMapModal").classList.add("hidden");
  el("gmbSource")?.focus();
}

// Boundary review of a job that chose Barandun: the line with the generated basin.
async function showBarandunOnReview(job, reviewVersion) {
  const input = job.metadata?.job_input || {};
  const chosen = input.gmb_source === "barandun" && input.calibrate_gmb !== false && !input.own_gmb_file_name
    && job.enable_auto_calibration;
  if (barandunReviewLine) leafletMap.removeLayer(barandunReviewLine);
  barandunReviewLine = null;
  if (el("boundaryBarandunNote")) el("boundaryBarandunNote").hidden = !chosen;
  if (!chosen) return;
  try {
    const extent = await loadBarandunExtent();
    if (reviewVersion !== boundaryReviewVersion) return;
    barandunReviewLine = L.geoJSON(extent, {style: BARANDUN_LINE_STYLE}).addTo(leafletMap);
  } catch (err) {
    if (el("boundaryBarandunNote")) el("boundaryBarandunNote").hidden = true;
  }
}

function ensureMap() {
  if (leafletMap || !window.L) return;
  // The wheel scrolls the dialog (small windows keep the summary below the map);
  // it zooms the map only after a click on it, until the pointer leaves the map.
  // The +/- buttons, double click and pinch always zoom.
  leafletMap = L.map("boundaryMap", {
    scrollWheelZoom: false,
    maxBounds: supportedLeafletBounds(3),
    maxBoundsViscosity: 1.0
  }).setView([37.492, 71.557], 5);
  leafletMap.on("click", () => leafletMap.scrollWheelZoom.enable());
  leafletMap.on("mouseout", () => leafletMap.scrollWheelZoom.disable());
  leafletMap.on("dragstart zoomstart", () => { if (!reviewFitting) reviewViewMoved = true; });
  // A dialog opened in a hidden tab or window has no map size yet: fit again when it gets one.
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (el("boundaryMap").clientWidth && !reviewViewMoved) fitBoundaryReview();
    }).observe(el("boundaryMap"));
  }
  document.addEventListener?.("visibilitychange", () => {
    if (document.visibilityState === "visible" && !reviewViewMoved) fitBoundaryReview();
  });
  addRiverTiles(leafletMap);
  boundarySupportedRegion = createSupportedRegionDecoration(leafletMap);
}

let outletReviewLayer = null;

async function showBoundary(job) {
  if (isBusy) return;
  stopBoundaryEdit();
  boundaryReviewGeojson = null;
  el("editBoundaryOnMapBtn")?.classList.add("hidden");
  if (!boundaryReviewJob || boundaryReviewJob.id !== job.id) {
    // A file chosen or uploaded for another job must not appear as this job's boundary.
    el("replacementBoundaryFile").value = "";
    setMessage("boundaryUploadNotice", "");
  }
  boundaryReviewJob = job;
  const reviewVersion = ++boundaryReviewVersion;
  setMessage("boundaryError", "");
  el("outletReviewDetails").textContent = "";
  el("outletReviewDetails").classList.add("hidden");
  if (outletReviewLayer && leafletMap) leafletMap.removeLayer(outletReviewLayer);
  outletReviewLayer = null;
  fillBoundarySummary(job);
  const boundaryDownload = el("downloadReviewBoundary");
  if (boundaryDownload) {
    boundaryDownload.href = `/api/jobs/${encodeURIComponent(job.id)}/download-shp`;
    boundaryDownload.classList.toggle("hidden", job.status === "boundary_failed");
  }
  openBoundaryReviewModal();
  // The confirm/edit actions only apply while the owner still has to confirm the boundary;
  // everyone else (and every later state) sees the boundary read-only.
  const canDecide = canUploadReplacementBoundary(job);
  el("confirmBoundaryBtn").disabled = job.user_status !== "boundary_confirmation_required" || !dataUploadsReady(job);
  document.querySelectorAll("#boundaryReviewModal .boundary-modal-actions, #boundaryReviewModal .boundary-confirm-callout")
    .forEach((node) => node.classList.toggle("hidden", !canDecide));
  renderDataUploadReview(job);
  ensureMap();
  if (!leafletMap) {
    setMessage("boundaryError", () => t("boundary_geojson_missing"), "error");
    return;
  }
  reviewFitBounds = null;
  // The modal may still be laying out: fit again once the map has its final size.
  setTimeout(fitBoundaryReview, 100);
  if (geojsonLayer) {
    leafletMap.removeLayer(geojsonLayer);
    geojsonLayer = null;
  }
  if (markerLayer) {
    leafletMap.removeLayer(markerLayer);
    markerLayer = null;
  }
  markerLayer = L.circleMarker([job.outlet_latitude, job.outlet_longitude], {
    radius: 6,
    color: "#a83a34",
    fillColor: "#a83a34",
    fillOpacity: 0.9
  }).addTo(leafletMap);
  showBarandunOnReview(job, reviewVersion);
  try {
    const response = await fetch(`/api/jobs/${job.id}/geojson`, {
      headers: sessionToken ? {authorization: `Bearer ${sessionToken}`} : {}
    });
    if (reviewVersion !== boundaryReviewVersion) return;
    if (!response.ok) {
      setMessage("boundaryError", () => t("boundary_geojson_missing"), "error");
      leafletMap.setView([job.outlet_latitude, job.outlet_longitude], 7);
      return;
    }
    const geojson = await response.json();
    if (reviewVersion !== boundaryReviewVersion) return;
    const review = geojson.delineation_review;
    if (review && Array.isArray(review.selected_outlet)) {
      outletReviewLayer = L.layerGroup().addTo(leafletMap);
      const selectedLabel = "Selected outlet (green)";
      L.circleMarker([...review.selected_outlet].reverse(), {radius: 7, color: "#087f5b"})
        .bindTooltip(selectedLabel).addTo(outletReviewLayer);
      let details = `${selectedLabel}: ${review.selected_outlet.map(v => Number(v).toFixed(6)).join(", ")}`;
      if (Number.isFinite(review.selected_area_km2)) details += `\n${Number(review.selected_area_km2).toFixed(2)} km²`;
      const mapEdit = job.metadata?.boundary?.input_method === "map_edit";
      if (review.boundary_source === "user_upload") {
        if (mapEdit) details += "\n" + t("boundary_review_map_edit");
        else details += "\nUser-uploaded boundary; simplified routing within this extent.";
      }
      if (review.boundary_source === "native_merit") {
        details += "\nBoundary traced from native MERIT flow directions (~90 m); simplified single-outlet routing within the confirmed boundary.";
        if (review.partial_glacier_review_required === true) {
          const dominant = review.glacier_inventory_overlap?.[0];
          if (dominant) details += `\nCheck the main glacier: about ${(dominant.fraction * 100).toFixed(1)}% of ${dominant.id} inventory area is covered. Glaciers may drain to several outlets; upload a boundary if the extent is wrong.`;
        }
      }
      if (Array.isArray(review.constraint_points) && review.constraint_points.length) {
        details += "\nConstraint snapping (hollow: input; filled: used point):";
        for (const point of review.constraint_points) {
          const required = point.role === "required";
          const label = `${required ? "R" : "X"}${point.point_index + 1}`;
          const color = required ? "#087f5b" : "#a52371";
          L.circleMarker([...point.input_wgs84].reverse(), {radius: 7, color, fillOpacity: 0, weight: 1})
            .bindTooltip(`${label} ${"input"}`).addTo(outletReviewLayer);
          L.circleMarker([...point.snapped_wgs84].reverse(), {radius: 4, color, fillOpacity: 1})
            .bindTooltip(`${label} ${"used point"}`).addTo(outletReviewLayer);
          details += `\n${label} ${(required ? "required" : "excluded")}: ${Number(point.snap_distance_m).toFixed(1)} m`;
        }
        details += "\nCheck that filled points remain on the intended channels; satisfied constraints do not verify channel identity.";
      }
      if (Number.isFinite(review.native_model_resolution_m) && review.native_model_resolution_m > 0) {
        const nativeGrid = review.native_model_resolution_m;
        if (["user_upload", "native_merit"].includes(review.boundary_source)) {
          details += `\nSimplified routing saved; modeling requires a ${nativeGrid} m grid.`;
        } else {
          details += `\nOriginal flow network saved; modeling requires a ${nativeGrid} m grid.`;
        }
        if (Number(job.model_res) !== nativeGrid) {
          details += " Return to edit the model resolution and regenerate the boundary before building.";
        }
      }
      const coverage = review.target_glacier_coverage;
      if (review.boundary_source === "user_upload") {
        if (mapEdit) details += "\n" + t("boundary_edit_routing_note");
        else details += "\nThe uploaded boundary is used as supplied, without checks; all water inside it is forced to leave through your selected outlet.";
        if (review.bridge_cells > 0) {
          details += ` (Detached parts reach the outlet through ${review.bridge_cells} connecting cells.)`;
        }
      }
      if (coverage && Number.isFinite(coverage.fraction) && Number.isFinite(coverage.required_fraction)) {
        details += `\nTarget glacier inventory area covered: ${(coverage.fraction * 100).toFixed(2)}% (required ${(coverage.required_fraction * 100).toFixed(1)}%). Check the uncovered portion on the map; one glacier can drain to multiple outlets.`;
      }
      const nearest = review.input_nearest_cell;
      if (nearest && ["different_branches", "separate_drainage"].includes(nearest.relation_to_selected)) {
        const label = "Nearest cell to input (orange)";
        L.circleMarker([...nearest.outlet].reverse(), {radius: 6, color: "#be6b12", fillOpacity: 0.3})
          .bindTooltip(label).addTo(outletReviewLayer);
        details += `\nOutlet snapping selected a different drainage branch. ${label} drains ${Number(nearest.area_km2).toFixed(3)} km². Check the target glacier or add upstream-point constraints; the nearest cell is not necessarily the observed channel.`;
        if (nearest.incomplete) details += "\nThe nearest-cell catchment is incomplete or its completeness is unverified.";
      }
      if (review.candidate) {
        const c = review.candidate;
        const label = "Nearby candidate (purple, not applied)";
        L.circleMarker([...c.outlet].reverse(), {radius: 8, color: "#a52371", fillOpacity: 0.3})
          .bindTooltip(label).addTo(outletReviewLayer);
        details += `\n${label}: ${c.outlet.map(v => Number(v).toFixed(6)).join(", ")}\n${Number(c.candidate_area_km2).toFixed(2)} km² · ${"from input"} ${Math.round(c.candidate_distance_m)} m`;
        if (c.incomplete) details += " (candidate catchment incomplete)";
        if (c.constraints_not_checked) details += "\nThis candidate has not been checked against upstream-point or target-glacier constraints.";
        details += "\nCheck the intended river; a larger catchment is not necessarily correct.";
      }
      if (Array.isArray(review.coverage_sensitivity) && review.coverage_sensitivity.length) {
        details += "\n\nEffect of required glacier coverage on outlet selection:";
        for (const row of review.coverage_sensitivity) {
          const threshold = `${(row.required_fraction * 100).toFixed(1)}%`;
          if (row.status === "no_candidate_in_final_window") {
            details += `\n${threshold}: ${"no candidate in this window"}`;
          } else {
            details += `\n${threshold}: ${Number(row.area_km2).toFixed(3)} km² · ${"actual coverage"} ${(row.target_fraction * 100).toFixed(2)}% · ${Math.round(row.distance_m)} m`;
            if (row.is_selected_outlet) details += " (current outlet)";
            if (row.incomplete) details += " (incomplete catchment)";
          }
        }
        details += "\nOther candidates have not independently passed window stability and downstream checks. Increasing coverage may cross a confluence; these results do not verify the physical boundary.";
      }
      el("outletReviewDetails").textContent = details;
      el("outletReviewDetails").classList.remove("hidden");
    }

    geojsonLayer = L.geoJSON(geojson, {
      style: {color: "#2f67b3", weight: 3, fillColor: "#2f67b3", fillOpacity: 0.14}
    }).addTo(leafletMap);
    boundaryReviewGeojson = geojson;
    el("editBoundaryOnMapBtn")?.classList.toggle("hidden", !canUploadReplacementBoundary(job));
    const reviewBounds = geojsonLayer.getBounds();
    if (review && review.candidate) reviewBounds.extend([...review.candidate.outlet].reverse());
    if (review && Array.isArray(review.constraint_points)) {
      review.constraint_points.forEach(p => {
        reviewBounds.extend([...p.input_wgs84].reverse());
        reviewBounds.extend([...p.snapped_wgs84].reverse());
      });
    }
    reviewFitBounds = reviewBounds;
    reviewViewMoved = false;
    fitBoundaryReview();
  } catch (err) {
    if (reviewVersion !== boundaryReviewVersion) return;
    setMessage("boundaryError", err.message || t("boundary_geojson_missing"), "error");
    leafletMap.setView([job.outlet_latitude, job.outlet_longitude], 7);
  }
}

// ---- Boundary editing on the map ------------------------------------------

// A number formatted for the page language (not the browser's locale).
function pageNumber(number, options = {}) {
  return Number(number).toLocaleString(language === "ru" ? "ru-RU" : "en-US", options);
}
// The owner may move, add and delete vertices of the boundary under review. The
// editor (Leaflet.Editable) is loaded on first use only. The map shows a
// simplified outline; on saving, only the stretches the user changed replace the
// original outline, everything else keeps its full precision. The result goes
// through the boundary upload (input_method map_edit, checked strictly there).
// A boundary of several parts is edited in its largest part; the others are saved as they were.
const EDITABLE_SCRIPT = {
  src: "https://cdnjs.cloudflare.com/ajax/libs/leaflet-editable/1.3.0/Leaflet.Editable.min.js",
  integrity: "sha512-NFg8vNcpxHpNAoqbPmbx1caK1OiEhjEiHh/amBa9YpIR6b7dcXDJRLLKXdV1cYg9ZRWjSSweE11ydISBCoQ0Vw=="
};
const BOUNDARY_EDIT_MAX_VERTICES = 300;  // draggable markers shown at once
const BOUNDARY_EDIT_VIEW_PAD = 0.25;     // part of the view width around it that also gets the fine vertices
const BOUNDARY_EDIT_VIEW_TOLERANCE_PX = 3;  // a shown outline may differ this much from the original: keeps the handles apart
const BOUNDARY_EDIT_OUTSIDE_SHARE = 0.2; // share of the markers for the outline outside the view
const BOUNDARY_EDIT_HISTORY = 50;        // undo steps
const EARTH_RADIUS_M = 6371008.8;
let editableScriptPromise = null;
let boundaryReviewGeojson = null;  // GeoJSON of the boundary under review
let boundaryEdit = null;           // editing state while the editor is open

// A blocked CDN often leaves the request hanging rather than failing: give up after this.
const BOUNDARY_EDIT_LOAD_TIMEOUT_MS = 20000;

function loadEditableScript() {
  if (window.L && window.L.Editable) return Promise.resolve();
  if (!editableScriptPromise) {
    editableScriptPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      const timer = setTimeout(() => {
        script.onload = script.onerror = null;
        script.remove();
        const err = new Error("Leaflet.Editable did not load in time");
        err.timeout = true;
        reject(err);
      }, BOUNDARY_EDIT_LOAD_TIMEOUT_MS);
      script.src = EDITABLE_SCRIPT.src;
      script.integrity = EDITABLE_SCRIPT.integrity;
      script.crossOrigin = "anonymous";
      script.referrerPolicy = "no-referrer";
      script.onload = () => {
        clearTimeout(timer);
        if (window.L && window.L.Editable) resolve(); else reject(new Error("Leaflet.Editable missing"));
      };
      script.onerror = () => {
        clearTimeout(timer);
        script.remove();
        reject(new Error("Leaflet.Editable could not be loaded"));
      };
      document.head.appendChild(script);
    }).catch((err) => {
      editableScriptPromise = null;  // try again on the next click
      throw err;
    });
  }
  return editableScriptPromise;
}

function editGeometries(geojson) {
  const features = geojson?.type === "FeatureCollection" ? geojson.features || [] : [geojson];
  return features.map((feature) => (feature?.type === "Feature" ? feature.geometry : feature));
}

function editPolygons(geometry) {
  return geometry?.type === "MultiPolygon" ? geometry.coordinates
    : geometry?.type === "Polygon" ? [geometry.coordinates] : [];
}

// Why a boundary cannot be edited on the map: i18n key. A boundary with holes is edited in a GIS and
// uploaded.
function editRingProblem(geojson) {
  const holes = editGeometries(geojson).some((geometry) => editPolygons(geometry).some((rings) => rings.length > 1));
  return holes ? "boundary_edit_holes" : "boundary_edit_unsupported";
}

// The parts of a boundary without holes, or null: ring = the outer ring ([lon, lat], not closed) of the
// largest part, others = the outer rings of the other parts (closed, as they came), saved unchanged.
function editPartsFromGeoJSON(geojson) {
  const geometries = editGeometries(geojson);
  if (geometries.length !== 1) return null;
  const polygons = editPolygons(geometries[0]);
  if (!polygons.length || polygons.some((rings) => rings.length !== 1)) return null;
  const parts = polygons.map(([closed]) => {
    const ring = closed.map(([lon, lat]) => [Number(lon), Number(lat)]);
    const first = ring[0], last = ring[ring.length - 1];
    if (ring.length > 1 && first[0] === last[0] && first[1] === last[1]) ring.pop();
    return {closed, ring};
  });
  if (parts.some(({ring}) => ring.length < 3 || !ring.every(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat)))) return null;
  const area = ({ring}) => ringAreaKm2(projectLonLat(ring, ringMeanLatitude(ring)));
  const largest = parts.reduce((best, part) => (area(part) > area(best) ? part : best));
  return {ring: largest.ring, others: parts.filter((part) => part !== largest).map((part) => part.closed)};
}

function ringMeanLatitude(ring) {
  return ring.reduce((sum, point) => sum + point[1], 0) / ring.length;
}

// Equirectangular metres at one latitude: enough for display, tolerances and topology checks.
function projectLonLat(points, lat0) {
  const k = Math.PI / 180 * EARTH_RADIUS_M;
  const c = Math.cos(lat0 * Math.PI / 180);
  return points.map(([lon, lat]) => [lon * k * c, lat * k]);
}

function segmentDistance2(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const length2 = dx * dx + dy * dy;
  let s = length2 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2 : 0;
  s = Math.max(0, Math.min(1, s));
  const x = a[0] + s * dx - p[0], y = a[1] + s * dy - p[1];
  return x * x + y * y;
}

// Douglas-Peucker on a closed ring: indices of the kept vertices, in order.
function simplifyRingIndices(points, tolerance) {
  const n = points.length;
  if (n <= 3) return points.map((_, i) => i);
  let far = 1;
  let best = -1;
  for (let i = 1; i < n; i++) {
    const d = segmentDistance2(points[i], points[0], points[0]);
    if (d > best) { best = d; far = i; }
  }
  const keep = new Uint8Array(n);
  keep[0] = 1;
  keep[far] = 1;
  const at = (i) => points[i % n];
  const tolerance2 = tolerance * tolerance;
  const stack = [[0, far], [far, n]];  // index n is vertex 0 again
  while (stack.length) {
    const [a, b] = stack.pop();
    let index = -1;
    let max = tolerance2;
    for (let i = a + 1; i < b; i++) {
      const d = segmentDistance2(at(i), at(a), at(b));
      if (d > max) { max = d; index = i; }
    }
    if (index >= 0) {
      keep[index] = 1;
      stack.push([a, index], [index, b]);
    }
  }
  const kept = [];
  for (let i = 0; i < n; i++) if (keep[i]) kept.push(i);
  if (kept.length < 3) {
    // A ring needs three vertices: add the one farthest from the 0-far line.
    let index = -1;
    let max = -1;
    for (let i = 0; i < n; i++) {
      const d = segmentDistance2(points[i], points[0], points[far]);
      if (!keep[i] && d > max) { max = d; index = i; }
    }
    kept.push(index);
    kept.sort((x, y) => x - y);
  }
  return kept;
}

// Vertices shown for editing: the smallest tolerance that keeps at most maxVertices.
function simplifyRingForEdit(ring, maxVertices = BOUNDARY_EDIT_MAX_VERTICES) {
  if (ring.length <= maxVertices) return ring.map((_, i) => i);
  const points = projectLonLat(ring, ringMeanLatitude(ring));
  let tolerance = 10;
  let kept = simplifyRingIndices(points, tolerance);
  while (kept.length > maxVertices) {
    tolerance *= 1.5;
    kept = simplifyRingIndices(points, tolerance);
  }
  return kept;
}

// Douglas-Peucker on a stretch of the ring from index a to b (b may pass the end of the ring):
// adds the kept indices between them to kept.
function simplifyStretch(points, a, b, tolerance, kept) {
  const n = points.length;
  const tolerance2 = tolerance * tolerance;
  const stack = [[a, b]];
  while (stack.length) {
    const [p, q] = stack.pop();
    let index = -1;
    let max = tolerance2;
    for (let i = p + 1; i < q; i++) {
      const d = segmentDistance2(points[i % n], points[p % n], points[q % n]);
      if (d > max) { max = d; index = i; }
    }
    if (index >= 0) {
      kept.push(index);
      stack.push([p, index], [index, q]);
    }
  }
  return kept;
}

// The interior indices of these stretches with the smallest tolerance (from start) that keeps at most budget.
function fitStretches(points, stretches, budget, start) {
  const run = (tolerance) => stretches.reduce((kept, [a, b]) => simplifyStretch(points, a, b, tolerance, kept), []);
  let kept = run(start);
  if (kept.length <= budget) return kept;
  let low = Math.log(start), high = Math.log(Math.max(start * 2, 2e7));  // more than any ring
  for (let step = 0; step < 12; step++) {
    const middle = (low + high) / 2;
    const attempt = run(Math.exp(middle));
    if (attempt.length <= budget) { kept = attempt; high = middle; } else low = middle;
  }
  return kept.length <= budget ? kept : run(Math.exp(high));
}

// The vertices to show for the current view, with the edits kept. Stretches the user changed stay as they
// are; along the unchanged outline the markers go to the part in view, and the outline outside it gets
// few. current, shown: as in mergeEditedRing; inView(lon, lat); pixelMetres: map metres per pixel, no
// finer than that. Returns {shown, current} giving the same merged ring, or null: nothing to change.
function reshapeEditVertices(original, shown, current, inView, pixelMetres = 0, maxVertices = BOUNDARY_EDIT_MAX_VERTICES) {
  const n = original.length;
  if (n <= maxVertices) return null;
  const position = new Map(shown.map((index, k) => [index, k]));
  const anchors = [];
  current.forEach((v, k) => {
    if (v.orig != null && position.has(v.orig) && original[v.orig][0] === v.lng && original[v.orig][1] === v.lat) anchors.push(k);
  });
  if (anchors.length < 2) return null;
  const stretches = anchors.map((k0, a) => {
    const k1 = anchors[(a + 1) % anchors.length];
    const i0 = current[k0].orig, i1 = current[k1].orig;
    const between = k1 > k0 ? current.slice(k0 + 1, k1) : current.slice(k0 + 1).concat(current.slice(0, k1));
    const gap = (position.get(i1) - position.get(i0) + shown.length) % shown.length;
    return {i0, i1, between, gap, unchanged: !between.length && gap === 1};
  });
  const firstEdited = stretches.findIndex((stretch) => !stretch.unchanged);
  // Runs of unchanged outline [from, to] (to may pass the end of the ring), in order with the edited stretches.
  const runs = [];
  const sequence = [];
  if (firstEdited < 0) {
    const from = stretches[0].i0, middle = from + Math.floor(n / 2);
    [[from, middle], [middle, from + n]].forEach((run) => { runs.push(run); sequence.push({run}); });
  } else {
    stretches.slice(firstEdited).concat(stretches.slice(0, firstEdited)).forEach((stretch) => {
      const last = sequence[sequence.length - 1];
      if (!stretch.unchanged) {
        sequence.push({stretch});
      } else if (last?.run) {
        last.run[1] += (stretch.i1 - stretch.i0 + n) % n;
      } else {
        const run = [stretch.i0, stretch.i0 + (stretch.i1 - stretch.i0 + n) % n];
        runs.push(run);
        sequence.push({run});
      }
    });
  }
  // Split the runs where the outline enters or leaves the view; those points are kept.
  const visible = (i) => { const [lon, lat] = original[i % n]; return inView(lon, lat); };
  const pieces = {inside: [], outside: []};
  const cuts = [];
  runs.forEach(([from, to]) => {
    let start = from, state = visible(from);
    for (let i = from + 1; i <= to; i++) {
      const now = visible(i);
      if (now !== state || i === to) {
        (state ? pieces.inside : pieces.outside).push([start, i]);
        if (i !== to) cuts.push(i);
        start = i;
        state = now;
      }
    }
  });
  const required = sequence.reduce((count, {stretch}) => count + 1 + (stretch ? stretch.between.length : 0), 0) + cuts.length;
  const budget = maxVertices - required;
  if (budget < 0) return null;
  const points = projectLonLat(original, ringMeanLatitude(original));
  const start = Math.max(pixelMetres, 1);
  const outsideBudget = pieces.inside.length ? Math.floor(budget * BOUNDARY_EDIT_OUTSIDE_SHARE) : budget;
  const outside = fitStretches(points, pieces.outside, outsideBudget, start * 4);
  const inside = fitStretches(points, pieces.inside, budget - outside.length, start);
  const chosen = [...cuts, ...outside, ...inside].sort((a, b) => a - b);
  // Build the new vertex list.
  const vertex = (i) => ({lng: original[i % n][0], lat: original[i % n][1], orig: i % n});
  const next = [];
  const nextShown = new Set();
  sequence.forEach(({run, stretch}) => {
    const [from, to] = run || [stretch.i0, stretch.i0];
    next.push(vertex(from));
    nextShown.add(from % n);
    if (run) {
      chosen.forEach((i) => {
        if (i > from && i < to) {
          next.push(vertex(i));
          nextShown.add(i % n);
        }
      });
    } else {
      next.push(...stretch.between);
      // What was shown inside an edited stretch stays known (a deleted vertex counts as a change).
      for (let g = 1; g < stretch.gap; g++) nextShown.add(shown[(position.get(stretch.i0) + g) % shown.length]);
    }
  });
  if (next.length < 3) return null;
  const nextSorted = [...nextShown].sort((a, b) => a - b);
  if (nextSorted.join() === [...shown].sort((a, b) => a - b).join()) return null;
  return {shown: nextSorted, current: next};
}

function ringAreaKm2(points) {
  let twice = 0;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    twice += points[j][0] * points[i][1] - points[i][0] * points[j][1];
  }
  return Math.abs(twice) / 2 / 1e6;
}

function orientation(a, b, c) {
  return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
}

function onSegment(p, a, b, scale) {
  if (Math.abs(orientation(a, b, p)) > 1e-9 * scale) return false;
  return Math.min(a[0], b[0]) <= p[0] && p[0] <= Math.max(a[0], b[0])
    && Math.min(a[1], b[1]) <= p[1] && p[1] <= Math.max(a[1], b[1]);
}

function segmentsIntersect(a, b, c, d) {
  const scale = Math.hypot(b[0] - a[0], b[1] - a[1]) * Math.hypot(d[0] - c[0], d[1] - c[1]) || 1;
  const o1 = orientation(a, b, c), o2 = orientation(a, b, d);
  const o3 = orientation(c, d, a), o4 = orientation(c, d, b);
  if (((o1 > 0 && o2 < 0) || (o1 < 0 && o2 > 0)) && ((o3 > 0 && o4 < 0) || (o3 < 0 && o4 > 0))) return true;
  return onSegment(c, a, b, scale) || onSegment(d, a, b, scale) || onSegment(a, c, d, scale) || onSegment(b, c, d, scale);
}

// Does the closed ring cross or touch itself? Only the listed segments (i -> i+1)
// are tested against all others, so the cost stays at edited segments x ring size.
function ringSelfIntersects(points, segments = null) {
  const n = points.length;
  const list = segments ? [...new Set(segments)] : points.map((_, i) => i);
  for (const i of list) {
    const a = points[i], b = points[(i + 1) % n];
    const minX = Math.min(a[0], b[0]), maxX = Math.max(a[0], b[0]);
    const minY = Math.min(a[1], b[1]), maxY = Math.max(a[1], b[1]);
    for (let j = 0; j < n; j++) {
      if (j === i) continue;
      const c = points[j], d = points[(j + 1) % n];
      if (Math.max(c[0], d[0]) < minX || Math.min(c[0], d[0]) > maxX
        || Math.max(c[1], d[1]) < minY || Math.min(c[1], d[1]) > maxY) continue;
      const scale = Math.hypot(b[0] - a[0], b[1] - a[1]) * Math.hypot(d[0] - c[0], d[1] - c[1]) || 1;
      if (j === (i + 1) % n) {
        // Shared vertex b = c: only folding back along the same line (a spike) is a crossing.
        if (onSegment(d, a, b, scale) || onSegment(a, c, d, scale)) return true;
      } else if (i === (j + 1) % n) {
        if (onSegment(c, a, b, scale) || onSegment(b, c, d, scale)) return true;
      } else if (segmentsIntersect(a, b, c, d)) {
        return true;
      }
    }
  }
  return false;
}

function pointInRing(p, points) {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i], [xj, yj] = points[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// Merge the edited outline back into the original ring. current: [{lng, lat, orig}],
// orig = index into original of a vertex shown for editing (null for added ones).
// Between two neighbouring shown vertices that are unchanged, the original vertices
// return; every other stretch is replaced by the edited vertices (6 decimals).
// Returns the ring and the indices of its edited segments (i -> i+1).
function mergeEditedRing(original, shown, current) {
  const n = original.length;
  const position = new Map(shown.map((index, k) => [index, k]));
  const untouched = (v) => v.orig != null && position.has(v.orig)
    && original[v.orig][0] === v.lng && original[v.orig][1] === v.lat;
  const anchors = [];
  current.forEach((v, k) => { if (untouched(v)) anchors.push(k); });
  const round = (v) => [Math.round(v.lng * 1e6) / 1e6, Math.round(v.lat * 1e6) / 1e6];
  const out = [];  // [point, segment to the next point is edited]
  if (anchors.length < 2) {
    current.forEach((v) => out.push([round(v), true]));
  } else {
    anchors.forEach((k0, a) => {
      const k1 = anchors[(a + 1) % anchors.length];
      const i0 = current[k0].orig, i1 = current[k1].orig;
      const between = k1 > k0 ? current.slice(k0 + 1, k1) : current.slice(k0 + 1).concat(current.slice(0, k1));
      const neighbours = (position.get(i1) - position.get(i0) + shown.length) % shown.length === 1;
      if (!between.length && neighbours) {
        out.push([original[i0], false]);
        for (let i = (i0 + 1) % n; i !== i1; i = (i + 1) % n) out.push([original[i], false]);
      } else {
        out.push([original[i0], true]);
        between.forEach((v) => out.push([round(v), true]));
      }
    });
  }
  // Drop repeated points (a vertex dragged onto its neighbour); the merged segment stays edited.
  const ring = [];
  const edited = [];
  out.forEach(([point, flag]) => {
    const previous = ring[ring.length - 1];
    if (previous && previous[0] === point[0] && previous[1] === point[1]) {
      edited[edited.length - 1] = edited[edited.length - 1] || flag;
    } else {
      ring.push(point);
      edited.push(flag);
    }
  });
  while (ring.length > 1 && ring[0][0] === ring[ring.length - 1][0] && ring[0][1] === ring[ring.length - 1][1]) {
    ring.pop();
    const flag = edited.pop();
    edited[edited.length - 1] = edited[edited.length - 1] || flag;
  }
  const segments = [];
  edited.forEach((flag, i) => { if (flag) segments.push(i); });
  return {ring, edited: segments};
}

// The server's model grid for an edited boundary (user_boundary_network.build_polygon_network):
// cells of model_res metres on the UTM zone of the polygon centroid, lines at multiples of the
// resolution; a cell belongs to the basin when the polygon covers part of its area. The same rule
// is applied here, to show the cell count and stop what the server would refuse.
const WGS84_A = 6378137;
const WGS84_F = 1 / 298.257223563;
const BOUNDARY_EDIT_MAX_GRID_BOX = 2_000_000;  // cells of the bounding box counted in the browser

// Transverse Mercator (Krüger series, sub-millimetre within a UTM zone), as pyproj's UTM.
function utmProjector(zone, south) {
  const n = WGS84_F / (2 - WGS84_F);
  const A = WGS84_A / (1 + n) * (1 + n * n / 4 + n ** 4 / 64);
  const alpha = [n / 2 - 2 * n * n / 3 + 5 * n ** 3 / 16 + 41 * n ** 4 / 180,
    13 * n * n / 48 - 3 * n ** 3 / 5 + 557 * n ** 4 / 1440,
    61 * n ** 3 / 240 - 103 * n ** 4 / 140,
    49561 * n ** 4 / 161280];
  const e = 2 * Math.sqrt(n) / (1 + n);
  const lon0 = (zone * 6 - 183) * Math.PI / 180;
  const k0 = 0.9996;
  return ([lon, lat]) => {
    const phi = lat * Math.PI / 180, dl = lon * Math.PI / 180 - lon0;
    const s = Math.sin(phi);
    const tau = Math.sinh(Math.atanh(s) - e * Math.atanh(e * s));
    const xi = Math.atan2(tau, Math.cos(dl));
    const eta = Math.atanh(Math.sin(dl) / Math.sqrt(1 + tau * tau));
    let x = eta, y = xi;
    alpha.forEach((a, j) => {
      const k = 2 * (j + 1);
      x += a * Math.cos(k * xi) * Math.sinh(k * eta);
      y += a * Math.sin(k * xi) * Math.cosh(k * eta);
    });
    return [500000 + k0 * A * x, (south ? 10000000 : 0) + k0 * A * y];
  };
}

// Projected vertices by UTM zone. The untouched stretches of an edited ring are the original
// vertex arrays themselves, so only edited vertices are projected again after a change.
const utmProjectionCache = new Map();

function cachedUtmProjector(zone, south) {
  const key = zone * (south ? -1 : 1);
  if (!utmProjectionCache.has(key)) utmProjectionCache.set(key, {project: utmProjector(zone, south), points: new WeakMap()});
  const {project, points} = utmProjectionCache.get(key);
  return (point) => {
    let xy = points.get(point);
    if (!xy) {
      xy = project(point);
      points.set(point, xy);
    }
    return xy;
  };
}

// Planar centroid of a ring in degrees (shapely's centroid of the geographic polygon).
function ringCentroid(ring) {
  let twice = 0, cx = 0, cy = 0;
  const [x0, y0] = ring[0];  // shifted for precision
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0] - x0, yi = ring[i][1] - y0, xj = ring[j][0] - x0, yj = ring[j][1] - y0;
    const cross = xj * yi - xi * yj;
    twice += cross;
    cx += (xj + xi) * cross;
    cy += (yj + yi) * cross;
  }
  if (!twice) return [x0, y0];
  return [x0 + cx / (3 * twice), y0 + cy / (3 * twice)];
}

// The ring on the server's UTM grid, with the number of cells it covers (null when the box is too large).
function modelGridOf(ring, resolution) {
  const [clon, clat] = ringCentroid(ring);
  const zone = Math.min(60, Math.floor((clon + 180) / 6) + 1);
  const points = ring.map(cachedUtmProjector(zone, clat < 0));
  const n = points.length;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of points) {
    if (p[0] < minX) minX = p[0];
    if (p[0] > maxX) maxX = p[0];
    if (p[1] < minY) minY = p[1];
    if (p[1] > maxY) maxY = p[1];
  }
  const i0 = Math.floor(minX / resolution), i1 = Math.floor(maxX / resolution);
  const j0 = Math.floor(minY / resolution), j1 = Math.floor(maxY / resolution);
  const columns = i1 - i0 + 1, rows = j1 - j0 + 1;
  const grid = {points, resolution, count: null};
  if (columns * rows > BOUNDARY_EDIT_MAX_GRID_BOX) return grid;
  // Cell of each vertex, and the row whose centre lies just below it (typed arrays: fast for 200k).
  const cellX = new Int32Array(n), cellY = new Int32Array(n), rowBelow = new Int32Array(n);
  for (let k = 0; k < n; k++) {
    cellX[k] = Math.floor(points[k][0] / resolution);
    cellY[k] = Math.floor(points[k][1] / resolution);
    rowBelow[k] = Math.floor(points[k][1] / resolution - 0.5);
  }
  const crossed = new Uint8Array(columns * rows);
  const rowCrossings = Array.from({length: rows}, () => []);
  for (let k = 0; k < n; k++) {
    const m = k + 1 === n ? 0 : k + 1;
    if (cellX[k] === cellX[m] && cellY[k] === cellY[m]) {
      crossed[(cellY[k] - j0) * columns + (cellX[k] - i0)] = 1;  // the edge stays in one cell
    } else {
      // Cells whose interior the edge passes through hold part of the polygon.
      const a = points[k], b = points[m];
      const ax = a[0], ay = a[1], dx = b[0] - ax, dy = b[1] - ay;
      const ts = [0, 1];
      if (dx) for (let g = Math.min(cellX[k], cellX[m]) + 1; g <= Math.max(cellX[k], cellX[m]); g++) ts.push((g * resolution - ax) / dx);
      if (dy) for (let g = Math.min(cellY[k], cellY[m]) + 1; g <= Math.max(cellY[k], cellY[m]); g++) ts.push((g * resolution - ay) / dy);
      ts.sort((p, q) => p - q);
      for (let q = 1; q < ts.length; q++) {
        if (ts[q] - ts[q - 1] <= 1e-12) continue;
        const t = (ts[q] + ts[q - 1]) / 2;
        const i = Math.floor((ax + t * dx) / resolution) - i0, j = Math.floor((ay + t * dy) / resolution) - j0;
        if (i >= 0 && i < columns && j >= 0 && j < rows) crossed[j * columns + i] = 1;
      }
    }
    if (rowBelow[k] !== rowBelow[m]) {
      // Every other cell lies wholly inside or outside: its centre decides (crossings per row).
      const a = points[k], b = points[m];
      for (let j = Math.min(rowBelow[k], rowBelow[m]) + 1; j <= Math.max(rowBelow[k], rowBelow[m]); j++) {
        const yc = (j + 0.5) * resolution;
        if (j >= j0 && j <= j1 && (a[1] > yc) !== (b[1] > yc)) rowCrossings[j - j0].push(a[0] + (yc - a[1]) * (b[0] - a[0]) / (b[1] - a[1]));
      }
    }
  }
  let count = 0;
  for (let j = 0; j < rows; j++) {
    const cross = rowCrossings[j].sort((p, q) => p - q);
    let c = 0;
    for (let i = 0; i < columns; i++) {
      const xc = (i0 + i + 0.5) * resolution;
      while (c < cross.length && cross[c] < xc) c++;
      if (crossed[j * columns + i] || c % 2) count++;
    }
  }
  grid.count = count;
  return grid;
}

// Does an edited segment of the ring cross the outline of another part, or does one part lie inside
// the other? Touching at a point is allowed (local DEMs often leave single cells joined at a corner);
// the server checks the exact geometry.
function ringOverlapsOtherPart(points, edited, others) {
  const n = points.length;
  const crosses = (a, b, c, d) => {
    const o1 = orientation(a, b, c), o2 = orientation(a, b, d), o3 = orientation(c, d, a), o4 = orientation(c, d, b);
    return ((o1 > 0 && o2 < 0) || (o1 < 0 && o2 > 0)) && ((o3 > 0 && o4 < 0) || (o3 < 0 && o4 > 0));
  };
  // A vertex in the other ring, and not on its outline (where parts may touch).
  const inside = (p, ring) => {
    if (!pointInRing(p, ring)) return false;
    return !ring.some((c, k) => segmentDistance2(p, c, ring[(k + 1) % ring.length]) < 1e-4);
  };
  return others.some((other) => {
    const ring = other.slice(0, -1);
    if (ring.some((p) => inside(p, points)) || points.some((p) => inside(p, ring))) return true;
    return edited.some((i) => {
      const a = points[i], b = points[(i + 1) % n];
      return other.some((c, k) => k + 1 < other.length && crosses(a, b, c, other[k + 1]));
    });
  });
}

// Problems (i18n keys) of an edited ring, the approximate area and the model cells of the boundary
// (null: not counted here), and whether the outlet is outside it, so it will move to the nearest cell.
// model: {resolution, cellLimit} of the job. others: the parts not edited (closed rings).
function checkEditedRing(ring, edited, outlet, model, inRegion = () => true, others = []) {
  const problems = [];
  if (ring.length < 3) return {problems: ["boundary_edit_too_few"], areaKm2: 0, cells: null, outletOutside: false};
  const lat0 = ringMeanLatitude(ring);
  const points = projectLonLat(ring, lat0);
  const otherPoints = others.map((other) => projectLonLat(other, lat0));
  const areaKm2 = otherPoints.reduce((sum, other) => sum + ringAreaKm2(other.slice(0, -1)), ringAreaKm2(points));
  const editedVertices = new Set(edited.flatMap((i) => [i, (i + 1) % ring.length]));
  if ([...editedVertices].some((i) => !inRegion(ring[i][1], ring[i][0]))) problems.push("boundary_edit_outside_region");
  if (edited.length && ringSelfIntersects(points, edited)) problems.push("boundary_edit_self_intersects");
  if (edited.length && ringOverlapsOtherPart(points, edited, otherPoints)) problems.push("boundary_edit_overlaps_part");
  const grid = modelGridOf(ring, model.resolution);
  const outletPoint = outlet && projectLonLat([outlet], lat0)[0];
  const outletOutside = Boolean(outlet) && ![points, ...otherPoints].some((part) => pointInRing(outletPoint, part));
  // The server counts these cells plus any bridge cells, so more than the limit here is refused there.
  const atLeast = grid.count ?? Math.ceil(areaKm2 * 1e6 / model.resolution ** 2);
  if (model.cellLimit > 0 && atLeast > model.cellLimit) problems.push("boundary_edit_grid_limit");
  const otherCells = others.reduce((sum, other) => sum + (modelGridOf(other.slice(0, -1), model.resolution).count ?? 0), 0);
  return {problems, areaKm2, cells: grid.count == null ? null : grid.count + otherCells, outletOutside};
}

function ringToGeoJSON(ring, others = []) {
  const outer = ring.concat([ring[0]]);
  return JSON.stringify({type: "FeatureCollection", features: [{
    type: "Feature", properties: {},
    geometry: others.length ? {type: "MultiPolygon", coordinates: [[outer], ...others.map((other) => [other])]}
      : {type: "Polygon", coordinates: [outer]}
  }]});
}

// The outlet shown in the review (green): the server moves it to the nearest cell of the edited
// boundary (at any distance), so it may lie outside the new outline. The job's own
// point is only a search anchor for a glacier target or upstream points. null: not known here,
// the server decides.
function boundaryEditOutlet(geojson) {
  const point = geojson?.delineation_review?.selected_outlet;
  if (!Array.isArray(point) || point.length !== 2) return null;
  const [lon, lat] = point.map(Number);
  return Number.isFinite(lon) && Number.isFinite(lat) ? [lon, lat] : null;
}

// The job's model grid as the server checks an edited boundary (user_boundary_service).
function boundaryEditModel(job) {
  const resolution = Number(job.model_res) || 0;
  return {resolution, cellLimit: Number(MESSAGE_VALUES[usesLocalDemGrid(job) ? "local_dem_grid_limit" : "hard_grid_limit"]) || 0};
}

// 'Local DEM with upstream points' or 'Small basins: local DEM' on a grid built from the boundary's own
// network (finer than 250 m): these jobs have their own grid-cell limit (core.uses_local_dem_grid).
function usesLocalDemGrid(job) {
  const input = (job.metadata || {}).job_input || {};
  return Number(job.model_res) < 250 && ((input.delineation || {}).delineation_mode === "upstream_points"
    || input.small_basin_delineation === "dem");
}

function boundaryEditState() {
  return boundaryEdit.polygon.getLatLngs()[0].map((ll) => ({lng: ll.lng, lat: ll.lat, orig: ll._h2gOrig ?? null}));
}

function sameBoundaryEditState(a, b) {
  return a.length === b.length && a.every((v, i) => v.lng === b[i].lng && v.lat === b[i].lat && v.orig === b[i].orig);
}

// Undo steps hold the vertices with the indices they were shown with (the view changes both).
function boundaryEditSnapshot(vertices, shown) {
  return {vertices, shown};
}

function applyBoundaryEditState(snapshot) {
  boundaryEdit.shown = snapshot.shown;
  const latlngs = snapshot.vertices.map((v) => {
    const ll = L.latLng(v.lat, v.lng);
    ll._h2gOrig = v.orig;
    return ll;
  });
  boundaryEdit.polygon.setLatLngs([latlngs]);
  if (boundaryEdit.polygon.editor) boundaryEdit.polygon.editor.reset();
}

function boundaryEditMerged() {
  return mergeEditedRing(boundaryEdit.ring, boundaryEdit.shown, boundaryEditState());
}

// The vertices to show for the map view: finer in view after zooming in (and panning). Undo steps keep
// their own vertices; no undo step is added.
function reshowBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit || edit.saving || edit.dragging || !leafletMap || typeof leafletMap.getBounds !== "function") return;
  const bounds = leafletMap.getBounds();
  const west = bounds.getWest(), east = bounds.getEast(), south = bounds.getSouth(), north = bounds.getNorth();
  const padX = (east - west) * BOUNDARY_EDIT_VIEW_PAD, padY = (north - south) * BOUNDARY_EDIT_VIEW_PAD;
  const inView = (lon, lat) => lon >= west - padX && lon <= east + padX && lat >= south - padY && lat <= north + padY;
  const width = leafletMap.getSize?.().x || 0;
  const metres = (east - west) * Math.PI / 180 * EARTH_RADIUS_M * Math.cos((north + south) / 2 * Math.PI / 180);
  const next = reshapeEditVertices(edit.ring, edit.shown, boundaryEditState(), inView, width ? BOUNDARY_EDIT_VIEW_TOLERANCE_PX * metres / width : 0);
  if (!next) return;
  edit.last = boundaryEditSnapshot(next.current, next.shown);
  applyBoundaryEditState(edit.last);
}

// Vertex handles closer than about their own size cannot be grabbed: hide them until the user zooms in.
function updateBoundaryEditDensity() {
  const edit = boundaryEdit;
  if (!edit || !leafletMap || typeof leafletMap.latLngToContainerPoint !== "function") return;
  const handle = window.L && L.Browser && L.Browser.mobile && L.Browser.touch ? 22 : 8;
  const points = edit.polygon.getLatLngs()[0].map((ll) => leafletMap.latLngToContainerPoint(ll));
  const gaps = points.map((p, i) => {
    const q = points[(i + 1) % points.length];
    return Math.hypot(q.x - p.x, q.y - p.y);
  }).sort((a, b) => a - b);
  edit.crowded = (gaps[Math.floor(gaps.length / 2)] || 0) < handle;  // median spacing
  el("boundaryMap").classList.toggle("boundary-edit-crowded", edit.crowded);
}

function refreshBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit) return;
  const merged = boundaryEditMerged();
  const job = edit.job;
  const check = checkEditedRing(merged.ring, merged.edited, edit.outlet, boundaryEditModel(job), isWithinSupportedRegion, edit.others);
  const changed = merged.edited.length > 0;
  const percent = edit.areaKm2 ? (check.areaKm2 / edit.areaKm2 - 1) * 100 : 0;
  const status = interpolate(t("boundary_edit_status"), {
    count: pageNumber(edit.polygon.getLatLngs()[0].length),
    area: pageNumber(check.areaKm2, {maximumFractionDigits: 1}),
    percent: `${percent >= 0 ? "+" : ""}${percent.toFixed(1)}`
  });
  const model = boundaryEditModel(job);
  const problems = check.problems.map((key) => (key === "boundary_edit_grid_limit"
    ? interpolate(t(key), {cells: check.cells == null ? "> " + pageNumber(model.cellLimit) : pageNumber(check.cells), limit: pageNumber(model.cellLimit)})
    : t(key)));
  const cells = check.cells == null ? [] : [interpolate(t("boundary_edit_cells"), {cells: pageNumber(check.cells)})];
  // One separator between the parts: the status has no closing full stop of its own.
  const notes = [
    ...(edit.others.length ? [interpolate(t("boundary_edit_other_parts"), {count: pageNumber(edit.others.length)})] : []),
    ...(check.outletOutside ? [t("boundary_edit_outlet_moves")] : []),
    ...(edit.crowded ? [t("boundary_edit_zoom_in")] : []),
  ];
  el("boundaryEditStatus").textContent = [status, ...cells, ...problems, ...notes].join(" · ");
  el("boundaryEditStatus").classList.toggle("error", problems.length > 0);
  const invalid = changed && problems.length > 0;
  edit.polygon.setStyle({color: invalid ? "#c0392b" : "#2f67b3", fillColor: invalid ? "#c0392b" : "#2f67b3"});
  el("boundaryEditSaveBtn").disabled = isBusy || edit.saving || !changed || problems.length > 0;
  el("boundaryEditUndoBtn").disabled = isBusy || edit.saving || !edit.history.length;
  el("boundaryEditDiscardBtn").disabled = isBusy || edit.saving || !changed;
  el("boundaryEditExitBtn").disabled = edit.saving;
}

// One undo step per finished change (a drag, an added or a deleted vertex).
function checkpointBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit || edit.saving) return;
  edit.dragging = false;
  const state = boundaryEditState();
  if (!sameBoundaryEditState(state, edit.last.vertices)) {
    edit.history.push(edit.last);
    if (edit.history.length > BOUNDARY_EDIT_HISTORY) edit.history.shift();
    edit.last = boundaryEditSnapshot(state, edit.shown);
  }
  refreshBoundaryEdit();
}

function undoBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit || edit.saving || !edit.history.length) return;
  edit.last = edit.history.pop();
  applyBoundaryEditState(edit.last);
  reshowBoundaryEdit();
  updateBoundaryEditDensity();
  refreshBoundaryEdit();
}

function discardBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit || edit.saving) return;
  edit.history = [];
  edit.last = edit.initial;
  applyBoundaryEditState(edit.initial);
  reshowBoundaryEdit();
  updateBoundaryEditDensity();
  refreshBoundaryEdit();
}

function setBoundaryEditMode(editing) {
  el("boundaryEditBar").classList.toggle("hidden", !editing);
  document.querySelectorAll("#boundaryReviewModal .boundary-modal-actions")
    .forEach((node) => node.classList.toggle("hidden", editing));
}

async function startBoundaryEdit() {
  const job = boundaryReviewJob;
  if (!job || isBusy || boundaryEdit || !leafletMap || !geojsonLayer || !canUploadReplacementBoundary(job)) return;
  const parts = editPartsFromGeoJSON(boundaryReviewGeojson);
  // The server starts from this outlet for the edited boundary; without it a save is refused there.
  if (parts && !boundaryEditOutlet(boundaryReviewGeojson)) {
    setMessage("boundaryUploadNotice", () => t("boundary_edit_no_outlet"), "error");
    return;
  }
  if (!parts) {
    const key = editRingProblem(boundaryReviewGeojson);
    setMessage("boundaryUploadNotice", () => t(key), "error");
    return;
  }
  const {ring, others} = parts;
  const button = el("editBoundaryOnMapBtn");
  button.disabled = true;
  setMessage("boundaryUploadNotice", () => t("boundary_edit_loading"), "info");
  try {
    await loadEditableScript();
  } catch (err) {
    setMessage("boundaryUploadNotice", () => t(err.timeout ? "boundary_edit_load_timeout" : "boundary_edit_load_failed"), "error");
    return;
  } finally {
    button.disabled = false;
  }
  if (boundaryReviewJob !== job || boundaryEdit || isBusy) return;
  setMessage("boundaryUploadNotice", "");
  if (!leafletMap.editTools) leafletMap.editTools = new L.Editable(leafletMap);
  const shown = simplifyRingForEdit(ring);
  const initial = boundaryEditSnapshot(shown.map((index) => ({lng: ring[index][0], lat: ring[index][1], orig: index})), shown);
  const polygon = L.polygon([], {color: "#2f67b3", weight: 3, fillColor: "#2f67b3", fillOpacity: 0.12}).addTo(leafletMap);
  boundaryEdit = {
    job, ring, others, shown, polygon, initial, last: initial, history: [], saving: false, dragging: false, textsChanged: false,
    outlet: boundaryEditOutlet(boundaryReviewGeojson),
    areaKm2: others.reduce((sum, other) => sum + ringAreaKm2(projectLonLat(other, ringMeanLatitude(ring)).slice(0, -1)),
      ringAreaKm2(projectLonLat(ring, ringMeanLatitude(ring))))
  };
  applyBoundaryEditState(initial);
  polygon.enableEdit(leafletMap);
  polygon.on("editable:vertex:dragend editable:vertex:deleted", checkpointBoundaryEdit);
  polygon.on("editable:vertex:dragstart", () => { if (boundaryEdit) boundaryEdit.dragging = true; });
  // A vertex added from a midpoint is dragged right away: one step when the pointer is released.
  polygon.on("editable:vertex:new", () => {
    if (boundaryEdit) boundaryEdit.dragging = true;
    const later = () => setTimeout(checkpointBoundaryEdit, 0);
    ["mouseup", "touchend", "pointerup"].forEach((type) => document.addEventListener(type, later, {once: true, capture: true}));
  });
  geojsonLayer.setStyle({color: "#111827", weight: 2, opacity: 0.85, dashArray: "6 5", fillOpacity: 0});
  if (leafletMap.doubleClickZoom) leafletMap.doubleClickZoom.disable();  // a tap deletes a vertex
  if (leafletMap.on) leafletMap.on("moveend", onBoundaryEditView);  // also after a zoom
  setBoundaryEditMode(true);
  reshowBoundaryEdit();
  updateBoundaryEditDensity();
  refreshBoundaryEdit();
}

// Leave the editor without saving (also when the dialog closes or shows another boundary).
function stopBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit) return;
  boundaryEdit = null;
  if (edit.polygon.editEnabled && edit.polygon.editEnabled()) edit.polygon.disableEdit();
  if (leafletMap) {
    leafletMap.removeLayer(edit.polygon);
    if (leafletMap.doubleClickZoom) leafletMap.doubleClickZoom.enable();
    if (leafletMap.off) leafletMap.off("moveend", onBoundaryEditView);
  }
  el("boundaryMap")?.classList.remove("boundary-edit-crowded");
  if (geojsonLayer) geojsonLayer.setStyle({color: "#2f67b3", weight: 3, opacity: 1, dashArray: null, fillColor: "#2f67b3", fillOpacity: 0.14});
  setBoundaryEditMode(false);
  return edit;
}

function onBoundaryEditView() {
  reshowBoundaryEdit();
  updateBoundaryEditDensity();
  refreshBoundaryEdit();
}

function boundaryEditChanged() {
  return Boolean(boundaryEdit && boundaryEditMerged().edited.length);
}

function exitBoundaryEdit() {
  if (!boundaryEdit || boundaryEdit.saving) return;
  if (boundaryEditChanged() && !window.confirm(t("boundary_edit_exit_confirm"))) return;
  const edit = stopBoundaryEdit();
  // The review details are rebuilt after renderTexts.
  if (edit.textsChanged && boundaryReviewJob) showBoundary(boundaryReviewJob);
}

function requestCloseBoundaryReview() {
  if (boundaryEdit && (boundaryEdit.saving || (boundaryEditChanged() && !window.confirm(t("boundary_edit_exit_confirm"))))) return;
  closeBoundaryReviewModal();
}

async function saveBoundaryEdit() {
  const edit = boundaryEdit;
  if (!edit || isBusy || edit.saving) return;
  const merged = boundaryEditMerged();
  const job = edit.job;
  const check = checkEditedRing(merged.ring, merged.edited, edit.outlet, boundaryEditModel(job), isWithinSupportedRegion, edit.others);
  if (!merged.edited.length || check.problems.length) return;
  edit.saving = true;
  if (edit.polygon.editEnabled && edit.polygon.editEnabled()) edit.polygon.disableEdit();
  refreshBoundaryEdit();
  const text = ringToGeoJSON(merged.ring, edit.others);
  const saved = await submitReplacementBoundary("map_edit.geojson", async () => btoa(text),
    {input_method: "map_edit"}, "boundary_edit_ready");
  if (!saved && boundaryEdit === edit) {
    // Keep the changes and the undo steps: the user can correct them and save again.
    edit.saving = false;
    edit.polygon.enableEdit(leafletMap);
    refreshBoundaryEdit();
  }
}

function onBoundaryEditKey(event) {
  if (!boundaryEdit || !(event.ctrlKey || event.metaKey) || event.shiftKey || String(event.key).toLowerCase() !== "z") return;
  if (event.target && ["INPUT", "TEXTAREA"].includes(event.target.tagName)) return;
  event.preventDefault();
  undoBoundaryEdit();
}
// ---- end of boundary editing on the map ------------------------------------

function openAdvancedOptions() {
  setMessage("advancedOptionsError", "");
  el("advancedOptionsModal").classList.remove("hidden");
  el("delineationMode").focus();
}

function closeAdvancedOptions() {
  el("advancedOptionsModal").classList.add("hidden");
  el("openAdvancedOptionsBtn").focus();
}

async function uploadReplacementBoundary() {
  if (!boundaryReviewJob || isBusy || !canUploadReplacementBoundary(boundaryReviewJob)) return;
  const file = el("replacementBoundaryFile").files[0];
  if (!file || file.size > 10 * 1024 * 1024) {
    setMessage("boundaryUploadNotice", () => t("boundary_upload_select"), "error");
    return;
  }
  await submitReplacementBoundary(file.name, () => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(new Error("Could not read the boundary file."));
    reader.readAsDataURL(file);
  }), {}, "boundary_upload_ready");
}

// Shared by the file upload and the map editor: send the boundary, then review the new one.
// Returns true when the new boundary is shown; on failure the editor keeps its changes.
async function submitReplacementBoundary(filename, encode, extra, readyKey) {
  isBusy = true;
  el("uploadBoundaryBtn").disabled = true;
  el("confirmBoundaryBtn").disabled = true;
  setMessage("boundaryUploadNotice", () => t("boundary_upload_generating"), "info");
  try {
    const encoded = await encode();
    const data = await requestJson(`/api/jobs/${encodeURIComponent(boundaryReviewJob.id)}/upload-boundary`, {
      method: "POST", body: JSON.stringify({filename, content_base64: encoded, ...extra})
    });
    boundaryReviewJob = data.job;
    isBusy = false;
    stopBoundaryEdit();
    await showBoundary(boundaryReviewJob);
    setMessage("boundaryUploadNotice", () => t(readyKey), "ok");
    return true;
  } catch (err) {
    const code = err.details && err.details.code;
    let message = code === "self_intersection" ? t("boundary_edit_self_intersects")
      : code === "part_overlap" ? t("boundary_edit_overlaps_part")
      : code === "too_few" ? t("boundary_edit_too_few")
      : code === "no_outlet" ? t("boundary_edit_no_outlet")
      : code === "grid_limit" ? interpolate(t("boundary_edit_grid_limit_server"), {
        cells: Number(err.details.estimated_grid_cells).toLocaleString(),
        limit: Number(err.details.hard_grid_limit).toLocaleString()})
      : err.message;
    const suggested = Number(err.details && err.details.suggested_model_resolution_m);
    if (Number.isFinite(suggested) && suggested > Number(boundaryReviewJob.model_res)) {
      message += " " + interpolate(t("boundary_upload_suggest_grid"), {suggested});
    }
    setMessage("boundaryUploadNotice", message, "error");
    return false;
  } finally {
    isBusy = false;
    el("uploadBoundaryBtn").disabled = false;
    el("confirmBoundaryBtn").disabled = boundaryReviewJob.user_status !== "boundary_confirmation_required"
      || !dataUploadsReady(boundaryReviewJob);
    renderDataUploadReview(boundaryReviewJob);
  }
}

// ---- User-uploaded input data (DEM, precipitation, temperature, debris cover, ice thickness) ----------
// The drawer keeps the chosen file; it is sent once the boundary exists, because
// the server checks it against the basin and years. Files up to one part go in
// one PUT; larger ones as an upload session of parts that resumes from the confirmed offset.
const DATA_UPLOAD_KINDS = [
  {kind: "prcp", select: "precipitationSource", field: "precipitation_source", accept: ".nc,.nc4", limit: 2 * 1024 ** 3},
  {kind: "temperature", select: "temperatureSource", field: "temperature_source", accept: ".nc,.nc4", limit: 2 * 1024 ** 3},
  {kind: "dem", select: "demSource", field: "dem_source", accept: ".tif,.tiff", limit: 2 * 1024 ** 3},
  {kind: "debris", select: "debrisSource", field: "debris_source", accept: ".zip,.gpkg", limit: 200 * 1024 ** 2},
  {kind: "thickness", select: "iceThickness", field: "ice_thickness", accept: ".tif,.tiff", limit: 200 * 1024 ** 2},
];
const DEFAULT_UPLOAD_CHUNK_BYTES = 90 * 1024 * 1024;
// A failed part is retried (the session asked for its confirmed offset first) with a back-off of 2, 4, 8, 16,
// then 30 s for at most 10 min of waiting in a row; any part that arrives starts the budget again.
const UPLOAD_RETRY_LIMIT_MS = 10 * 60 * 1000;
const UPLOAD_GATEWAY_STATUSES = [502, 503, 504, 520, 521, 522, 523, 524];
// Network errors, proxy gateway errors, a part cut off on the way, and a part the server is
// still reading after the browser gave up on it (409 part_in_progress, until the server's read timeout).
function uploadRetryable(response) {
  const reason = response.data?.details?.reason;
  return response.status === 0 || UPLOAD_GATEWAY_STATUSES.includes(response.status)
    || (response.status === 400 && reason === "upload_incomplete")
    || (response.status === 409 && reason === "part_in_progress");
}
const dataUploadProgress = new Map();  // "<job>:<kind>" -> percent while the browser sends the file

// Unsaved input of the new-job form: leaving the page (browser Back, closing the tab) asks first.
// Only what the user did counts (trusted events, map clicks), not values the page fills in itself,
// so an untouched form leaves without a question. A submitted job holds its settings.
let jobFormDirty = false;

function noteJobFormInput(event) {
  if (event.isTrusted && event.target && event.target.id !== "constraintMapRole") jobFormDirty = true;
}

function leavingLosesInput() {
  return jobFormDirty || dataUploadProgress.size > 0;
}
const dataUploadActive = new Map();    // "<job>:<kind>" -> {xhr, session, cancelled}
const dataUploadCancelledHere = new Set();  // "<job>:<kind>" the user cancelled on this page (until the next upload)
const dataUploadRefused = new Map();   // "<job>:<kind>" -> why the server refused the last send (it keeps no record)
const dataUploadAutoStarted = new Set();
const dataUploadWindows = new Map();   // job id -> crop window (GET .../inputs/window) or null while loading

function updateDataUploadRows() {
  DATA_UPLOAD_KINDS.forEach(({kind, select}) => {
    const row = el(`${kind}UploadRow`);
    if (row) row.hidden = el(select)?.value !== "upload";
  });
}

function requiredDataUploads(job) {
  const input = job?.metadata?.job_input || {};
  return DATA_UPLOAD_KINDS.filter(({field}) => input[field] === "upload");
}

function dataUploadsReady(job) {
  const uploads = job?.metadata?.data_uploads || {};
  return !job?.metadata?.data_upload_in_progress
    && requiredDataUploads(job).every(({kind}) => uploads[kind]?.status === "valid");
}

function interpolateText(text, values) {
  return String(text).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
}

function hasText(key) {
  return Object.prototype.hasOwnProperty.call(TEXT, key);
}

function uploadFileLimit(job, kind) {
  const limits = job?.metadata?.data_upload_limits?.file_bytes || {};
  return Number(limits[kind]) || DATA_UPLOAD_KINDS.find((item) => item.kind === kind).limit;
}

function uploadChunkBytes(job) {
  return Number(job?.metadata?.data_upload_limits?.chunk_bytes) || DEFAULT_UPLOAD_CHUNK_BYTES;
}

// [start, end) byte ranges of the parts of a file from ``offset``, each at most ``chunk`` bytes.
function uploadParts(size, chunk, offset = 0) {
  const parts = [];
  const step = Math.max(1, Math.floor(chunk));
  for (let start = Math.max(0, offset); start < size; start += step) parts.push([start, Math.min(size, start + step)]);
  return parts;
}

// One coded message of the server or the validator in the page language; the server text is the fallback.
function codedText(prefix, code, params, fallback) {
  const key = `${prefix}${code}`;
  if (!code || !hasText(key)) return fallback;
  const values = {...(params || {})};
  if (values.limit_bytes) values.limit = formatBytes(values.limit_bytes);
  return interpolateText(t(key), values);
}

function reportMessages(report, kind) {
  const details = report?.[`${kind}_details`];
  const texts = report?.[`${kind}s`] || [];
  if (!Array.isArray(details) || !details.length) return texts.join(" ");
  return details.map((item) => codedText(kind === "error" ? "upload_check_" : "upload_note_", item.code, item.params, item.text)).join(" ");
}

// Message of a failed upload request: a proxy's 413 is an HTML page (no JSON), a server error carries details.reason.
function uploadErrorText(status, data, fallback) {
  if (status === 413 && !(data && data.error)) return t("upload_error_proxy_too_large");
  if (status === 0) return t("upload_error_network");
  const details = (data && data.details) || {};
  return codedText("upload_error_", details.reason, details,
    localizeServerMessage((data && data.error) || fallback || t("request_failed"), details));
}

function dataUploadSummary(kind, report) {
  const summary = report?.summary || {};
  if (kind === "dem") {
    const size = Math.round(Math.max(...(summary.pixel_size_m || [0])));
    const range = summary.elevation_range_m || ["?", "?"];
    return interpolateText(t("data_upload_summary_dem"), {size, min: Math.round(range[0]), max: Math.round(range[1])});
  }
  if (kind === "debris") {
    return interpolateText(t("data_upload_summary_debris"), {count: summary.polygons_in_model_box ?? "?", area: summary.area_km2_in_model_box ?? "?"});
  }
  if (kind === "thickness") {
    if (summary.glacier_coverage_percent == null) return t("data_upload_summary_thickness_none");
    const range = summary.thickness_range_m || ["?", "?"];
    return interpolateText(t("data_upload_summary_thickness"), {percent: summary.glacier_coverage_percent, area: summary.glacier_area_km2_in_model_box ?? "?", min: range[0], max: range[1]});
  }
  const text = interpolateText(t("data_upload_summary_forcing"), {
    first: summary.first_date || "?", last: summary.last_date || "?",
    step: Number.isFinite(Number((summary.grid_step_degrees || [])[0])) ? Number(Number(summary.grid_step_degrees[0]).toFixed(4)) : "?", history: Math.max(0, Number(summary.history_years_before_start || 0)),
  });
  return summary.reference_elevation?.source === "upload"
    ? `${text} ${interpolateText(t("data_upload_reference_upload"), {name: summary.reference_elevation.variable || "orog"})}` : text;
}

function dataUploadBusy(job) {
  return [...dataUploadProgress.keys()].some((key) => key.startsWith(`${job.id}:`));
}

function dataUploadStatus(job, kind) {
  const metadata = job?.metadata || {};
  const current = (metadata.data_uploads || {})[kind];
  const attempt = (metadata.data_upload_attempts || {})[kind];
  const progress = dataUploadProgress.get(`${job.id}:${kind}`);
  if (progress !== undefined) return {text: interpolateText(t("data_upload_status_receiving"), {percent: progress}), type: "info", sending: true};
  const values = (record) => ({name: record.file_name || "", size: formatBytes(record.size)});
  const open = metadata.data_upload_session;
  if (open && open.kind === kind && !dataUploadActive.has(`${job.id}:${kind}`)) {
    // a session of an earlier page (reload): resume with the same file or cancel it
    const percent = Math.min(100, Math.floor(100 * Number(open.offset || 0) / Math.max(1, Number(open.size) || 1)));
    return {text: interpolateText(t("data_upload_session_open"), {percent}), type: "info", busy: true, open};
  }
  if (attempt && attempt.status === "queued" && metadata.data_upload_in_progress) {
    return {text: interpolateText(t("data_upload_status_queued"), values(attempt)), type: "info", busy: true};
  }
  if (attempt && ["receiving", "validating"].includes(attempt.status) && metadata.data_upload_in_progress) {
    return {text: interpolateText(t("data_upload_status_validating"), values(attempt)), type: "info", busy: true};
  }
  const newer = attempt && (!current || Number(attempt.uploaded_at || 0) > Number(current.uploaded_at || 0)
    || (attempt && current && attempt.sha256 !== current.sha256));
  if (attempt && newer && ["rejected", "failed"].includes(attempt.status)) {
    const kept = current?.status === "valid" ? ` ${interpolateText(t("data_upload_previous_kept"), values(current))}` : "";
    // A cancel is no failure: the server records a cancelled session, or a single request that did not complete.
    const code = attempt.report?.error_details?.[0]?.code;
    if (attempt.status === "failed" && (code === "cancelled"
        || (code === "upload_incomplete" && dataUploadCancelledHere.has(`${job.id}:${kind}`)))) {
      return {text: t("data_upload_cancelled") + kept, type: ""};
    }
    const reason = reportMessages(attempt.report, "error");
    const key = attempt.status === "rejected" ? "data_upload_status_rejected" : "data_upload_status_failed";
    const text = interpolateText(t(key), {...values(attempt), reason});
    return {text: text + kept, type: "error"};
  }
  if (current?.status === "valid") {
    const warnings = reportMessages(current.report, "warning");
    const text = interpolateText(t("data_upload_status_valid"), {...values(current), summary: dataUploadSummary(kind, current.report)});
    return {text: warnings ? `${text} ${interpolateText(t("data_upload_notes"), {text: warnings})}` : text, type: "ok"};
  }
  if (current?.status === "needs_revalidation") {
    const text = interpolateText(t("data_upload_status_needs_revalidation"), values(current));
    const failed = attempt && ["failed", "rejected"].includes(attempt.status)
      && Number(attempt.finished_at || 0) >= Number(current.finished_at || 0) ? reportMessages(attempt.report, "error") : "";
    return {text: failed ? `${text} ${failed}` : text, type: "error", recheck: true};
  }
  const removed = (metadata.data_uploads_removed || {})[kind];
  const refused = dataUploadRefused.get(`${job.id}:${kind}`);
  if (refused) return {text: interpolateText(t("data_upload_status_failed"), {reason: refused}), type: "error"};
  if (removed) return {text: interpolateText(t(removed.reason === "admin" ? "data_upload_status_removed_admin" : "data_upload_status_removed"), {name: removed.file_name || ""}), type: "error"};
  return {text: t("data_upload_status_missing"), type: ""};
}

// The lon/lat window an upload must cover, with crop commands (loaded once per job).
function dataUploadWindowNode(job, kind) {
  if (kind === "debris" || kind === "thickness") return null;  // what lies outside the model area is simply cut off
  const window = dataUploadWindows.get(job.id);
  if (window === undefined) {
    dataUploadWindows.set(job.id, null);
    requestJson(`/api/jobs/${encodeURIComponent(job.id)}/inputs/window`)
      .then((data) => { dataUploadWindows.set(job.id, data); refreshDataUploadJob(boundaryReviewJob || job); })
      .catch(() => dataUploadWindows.delete(job.id));
  }
  if (!window || !Array.isArray(window.forcing_window) || !window.commands) return null;
  const box = document.createElement("details");
  box.className = "data-upload-window";
  const summary = document.createElement("summary");
  const [west, south, east, north] = kind === "dem" ? window.dem_window : window.forcing_window;
  summary.textContent = interpolateText(t(kind === "dem" ? "data_upload_window_dem" : "data_upload_window_forcing"),
    {west, south, east, north, limit: formatBytes(uploadChunkBytes(job))});
  box.append(summary);
  const commands = kind === "dem" ? ["gdal"] : ["ncks", "cdo", "ncks_0_360"];
  commands.forEach((name) => {
    const code = document.createElement("code");
    code.textContent = window.commands[name];
    const line = document.createElement("p");
    if (name === "ncks_0_360") line.append(t("data_upload_window_0_360"), " ");
    line.append(code);
    box.append(line);
  });
  return box;
}

function renderDataUploadReview(job) {
  const section = el("dataUploadReview");
  const list = el("dataUploadReviewList");
  if (!section || !list) return;
  const kinds = requiredDataUploads(job);
  const editable = canUploadReplacementBoundary(job) && job.user_status === "boundary_confirmation_required";
  section.classList.toggle("hidden", !kinds.length || !editable);
  if (!kinds.length) return;
  if (el("dataUploadRetention")) {
    const days = Number(job.metadata?.data_upload_limits?.idle_seconds || 3 * 86400) / 86400;
    el("dataUploadRetention").textContent = interpolateText(t("data_upload_retention"), {days: Number(days.toFixed(1))});
  }
  list.replaceChildren(...kinds.map(({kind, accept}) => {
    const status = dataUploadStatus(job, kind);
    const row = document.createElement("div");
    row.className = "data-upload-review-row";
    const label = document.createElement("strong");
    label.textContent = t(`data_upload_kind_${kind}`);
    const input = document.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.id = `${kind}ReviewUploadFile`;
    input.setAttribute("aria-label", t(`data_upload_file_${kind}`));
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = t("data_upload_button");
    button.disabled = Boolean(status.busy || job.metadata?.data_upload_in_progress || dataUploadBusy(job));
    button.addEventListener("click", () => {
      const file = input.files[0] || el(`${kind}UploadFile`)?.files[0];
      if (!file) return setMessage(`${kind}ReviewUploadStatus`, t("data_upload_choose_file"), "error");
      uploadDataFile(job, kind, file);
    });
    const format = document.createElement("p");
    format.className = "data-upload-format";
    format.textContent = t(`upload_format_${kind}`);
    const line = document.createElement("p");
    line.id = `${kind}ReviewUploadStatus`;
    line.className = "data-upload-status";
    line.setAttribute("role", "status");
    line.textContent = status.text;
    line.classList.toggle("error", status.type === "error");
    line.classList.toggle("ok", status.type === "ok");
    row.append(label, input, button);
    if (status.sending) {
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.id = `${kind}UploadCancel`;
      cancel.textContent = t("data_upload_cancel");
      cancel.addEventListener("click", () => cancelDataUpload(job, kind));
      row.append(cancel);
    }
    if (status.open) {
      const resume = document.createElement("button");
      resume.type = "button";
      resume.id = `${kind}UploadResume`;
      resume.textContent = t("data_upload_resume");
      resume.addEventListener("click", () => {
        const file = input.files[0] || el(`${kind}UploadFile`)?.files[0];
        if (!file) return setMessage(`${kind}ReviewUploadStatus`, t("data_upload_choose_file"), "error");
        uploadDataFile(job, kind, file, status.open);
      });
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.id = `${kind}UploadCancel`;
      cancel.textContent = t("data_upload_cancel");
      cancel.addEventListener("click", () => cancelOpenDataUpload(job, kind, status.open.session));
      row.append(resume, cancel);
    }
    if (status.recheck) {
      const recheck = document.createElement("button");
      recheck.type = "button";
      recheck.textContent = t("data_upload_recheck");
      recheck.disabled = button.disabled;
      recheck.addEventListener("click", () => recheckDataUpload(job, kind));
      row.append(recheck);
    }
    row.append(line, format);
    const window = dataUploadWindowNode(job, kind);
    if (window) row.append(window);
    return row;
  }));
  if (el("confirmBoundaryBtn") && job.user_status === "boundary_confirmation_required") {
    el("confirmBoundaryBtn").disabled = !dataUploadsReady(job);
  }
  if (editable && job.metadata?.data_upload_in_progress && !job.metadata?.data_upload_session && !dataUploadBusy(job)) {
    pollDataUploads(job.id);
  }
  // A file chosen in the data-source drawer is sent once, when the boundary is first shown.
  if (editable && !job.metadata?.data_upload_in_progress && !dataUploadBusy(job)) {
    const next = kinds.find(({kind}) => !(job.metadata?.data_uploads || {})[kind]
      && !(job.metadata?.data_upload_attempts || {})[kind] && el(`${kind}UploadFile`)?.files[0]
      && !dataUploadAutoStarted.has(`${job.id}:${kind}`));
    if (next) {
      dataUploadAutoStarted.add(`${job.id}:${next.kind}`);
      uploadDataFile(job, next.kind, el(`${next.kind}UploadFile`).files[0]);
    }
  }
}

function refreshDataUploadJob(job) {
  if (boundaryReviewJob && boundaryReviewJob.id === job.id) {
    boundaryReviewJob = job;
    renderDataUploadReview(job);
  }
}

// One request with upload progress; resolves {status, data} (status 0: network error or abort).
function sendUploadRequest(method, url, body, active, {headers = {}, onProgress} = {}) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    active.xhr = xhr;
    xhr.open(method, url);
    Object.entries(authHeaders(headers)).forEach(([name, value]) => xhr.setRequestHeader(name, value));
    if (onProgress && xhr.upload) {
      xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress(event.loaded); };
    }
    const done = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch (err) { data = {}; }
      resolve({status: xhr.status || 0, data});
    };
    xhr.onload = done;
    xhr.onerror = done;
    xhr.onabort = done;
    xhr.send(body);
  });
}

const uploadPause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// SHA-256 (hex) of the first and the last MiB of a file and its size: a resume after a reload checks that the
// chosen file is the one of the open session, not only one of the same size. "" where Web Crypto is missing.
async function uploadFingerprint(file) {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle || typeof file?.slice !== "function") return "";
  try {
    const mib = 1024 * 1024;
    const head = new Uint8Array(await file.slice(0, Math.min(mib, file.size)).arrayBuffer());
    const tail = new Uint8Array(await file.slice(Math.max(0, file.size - mib), file.size).arrayBuffer());
    const size = new TextEncoder().encode(`:${file.size}`);
    const all = new Uint8Array(head.length + tail.length + size.length);
    all.set(head, 0);
    all.set(tail, head.length);
    all.set(size, head.length + tail.length);
    const digest = new Uint8Array(await subtle.digest("SHA-256", all));
    return [...digest].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  } catch (err) {
    return "";
  }
}

// ``resume``: an open session of an earlier page {session, size, offset}; the same file continues from the
// server's confirmed offset.
async function uploadDataFile(job, kind, file, resume = null) {
  const limit = uploadFileLimit(job, kind);
  if (file.size > limit) {
    dataUploadRefused.set(`${job.id}:${kind}`, interpolateText(t("data_upload_too_large"), {limit: formatBytes(limit)}));
    setMessage(`${kind}ReviewUploadStatus`, interpolateText(t("data_upload_too_large"), {limit: formatBytes(limit)}), "error");
    return;
  }
  const chunkSize = uploadChunkBytes(job);
  const fingerprint = (file.size > chunkSize || resume) && globalThis.crypto?.subtle ? await uploadFingerprint(file) : "";
  if (resume && (Number(resume.size) !== file.size
      || (resume.fingerprint && fingerprint && resume.fingerprint !== fingerprint))) {
    const size = resume.file_name ? `${resume.file_name}, ${formatBytes(resume.size)}` : formatBytes(resume.size);
    setMessage(`${kind}ReviewUploadStatus`, interpolateText(t("data_upload_resume_wrong_file"), {size}), "error");
    return;
  }
  const key = `${job.id}:${kind}`;
  const active = {xhr: null, session: "", cancelled: false};
  dataUploadActive.set(key, active);
  dataUploadCancelledHere.delete(key);
  dataUploadRefused.delete(key);
  dataUploadProgress.set(key, 0);
  renderDataUploadReview(job);
  const base = `/api/jobs/${encodeURIComponent(job.id)}/inputs/${kind}`;
  const showProgress = (sent) => {
    dataUploadProgress.set(key, Math.min(100, Math.floor(100 * sent / Math.max(1, file.size))));
    const line = el(`${kind}ReviewUploadStatus`);
    if (line) line.textContent = interpolateText(t("data_upload_status_receiving"), {percent: dataUploadProgress.get(key)});
  };
  const chunk = uploadChunkBytes(job);
  let result = null;
  if (file.size <= chunk && !resume) {
    result = await sendUploadRequest("PUT", `${base}?filename=${encodeURIComponent(file.name)}`, file, active,
      {headers: {"content-type": "application/octet-stream"}, onProgress: showProgress});
  } else {
    const opened = resume
      ? await sendUploadRequest("GET", `${base}/sessions/${resume.session}`, null, active)
      : await sendUploadRequest("POST", `${base}/sessions`, JSON.stringify({filename: file.name, size: file.size, fingerprint}),
        active, {headers: {"content-type": "application/json"}});
    if (opened.status !== (resume ? 200 : 201)) {
      result = opened;
    } else {
      active.session = opened.data.session;
      let offset = Number(opened.data.offset) || 0;
      let retries = 0;
      let waited = 0;
      let streakStart = 0;
      while (offset < file.size && !active.cancelled) {
        const [start, end] = uploadParts(file.size, opened.data.chunk_bytes || chunk, offset)[0];
        const part = await sendUploadRequest("PUT", `${base}/sessions/${active.session}?offset=${start}`, file.slice(start, end),
          active, {headers: {"content-type": "application/octet-stream", "content-range": `bytes ${start}-${end - 1}/${file.size}`},
            onProgress: (sent) => showProgress(start + sent)});
        if (active.cancelled) break;
        if (part.status >= 200 && part.status < 300) {
          offset = Number(part.data.offset);
          retries = 0;
          waited = 0;
          streakStart = 0;
          if (part.data.complete) { result = part; break; }
          continue;
        }
        const confirmed = Number(part.data?.details?.offset);
        if (part.status === 409 && part.data?.details?.reason === "wrong_offset" && Number.isFinite(confirmed)) {
          offset = confirmed;  // the server has more (or less) than we thought: continue from there
          continue;
        }
        if (!uploadRetryable(part)) { result = part; break; }
        // wait, then ask for the confirmed offset; a query that fails the same way is retried as well
        let state = part;
        if (!streakStart) streakStart = Date.now();
        while (!active.cancelled) {
          if (waited >= UPLOAD_RETRY_LIMIT_MS || Date.now() - streakStart >= UPLOAD_RETRY_LIMIT_MS) break;
          retries += 1;
          const pause = Math.min(30000, 2000 * 2 ** Math.min(retries - 1, 4));  // 2, 4, 8, 16, 30 s
          waited += pause;
          const line = el(`${kind}ReviewUploadStatus`);
          if (line) line.textContent = interpolateText(t("data_upload_resuming"), {percent: dataUploadProgress.get(key) || 0});
          await uploadPause(pause);
          if (active.cancelled) break;
          state = await sendUploadRequest("GET", `${base}/sessions/${active.session}`, null, active);
          if (state.status === 200 || !uploadRetryable(state)) break;
        }
        if (active.cancelled) break;
        if (state.status === 200) { offset = Number(state.data.offset); continue; }
        result = state;  // the session ended (expired, cancelled elsewhere) or the time limit is used up
        break;
      }
    }
  }
  dataUploadProgress.delete(key);
  dataUploadActive.delete(key);
  if (active.cancelled) {
    renderDataUploadReview(boundaryReviewJob || job);
    setMessage(`${kind}ReviewUploadStatus`, t("data_upload_cancelled"), "");
    return;
  }
  if (result && result.status >= 200 && result.status < 300 && result.data.job) {
    refreshDataUploadJob(result.data.job);
    pollDataUploads(job.id);
    return;
  }
  // the current job shows whether the server still holds the session ("resume" / "cancel") or not
  let latest = null;
  try {
    latest = (await requestJson(`/api/jobs/${encodeURIComponent(job.id)}`)).job || null;
  } catch (err) {
    latest = null;
  }
  if (latest && boundaryReviewJob && boundaryReviewJob.id === latest.id) boundaryReviewJob = latest;
  renderDataUploadReview(boundaryReviewJob || latest || job);
  const reason = uploadErrorText(result ? result.status : 0, result ? result.data : {}, "");
  dataUploadRefused.set(`${job.id}:${kind}`, reason);
  setMessage(`${kind}ReviewUploadStatus`, interpolateText(t("data_upload_status_failed"), {reason}), "error");
}

async function cancelDataUpload(job, kind) {
  const active = dataUploadActive.get(`${job.id}:${kind}`);
  if (!active) return;
  active.cancelled = true;
  dataUploadCancelledHere.add(`${job.id}:${kind}`);
  if (active.xhr) active.xhr.abort();
  if (active.session) {
    try {
      const data = await requestJson(`/api/jobs/${encodeURIComponent(job.id)}/inputs/${kind}/sessions/${active.session}`, {method: "DELETE"});
      if (data.job) refreshDataUploadJob(data.job);
    } catch (err) {
      // The session expires on the server by itself.
    }
  }
}

async function cancelOpenDataUpload(job, kind, session) {
  try {
    const data = await requestJson(`/api/jobs/${encodeURIComponent(job.id)}/inputs/${kind}/sessions/${session}`, {method: "DELETE"});
    if (data.job) refreshDataUploadJob(data.job);
    setMessage(`${kind}ReviewUploadStatus`, t("data_upload_cancelled"), "");
  } catch (err) {
    setMessage(`${kind}ReviewUploadStatus`, err.message, "error");
  }
}

async function recheckDataUpload(job, kind) {
  try {
    const data = await requestJson(`/api/jobs/${encodeURIComponent(job.id)}/inputs/${kind}/revalidate`, {method: "POST", body: "{}"});
    refreshDataUploadJob(data.job);
    if (data.already_valid) {
      setMessage(`${kind}ReviewUploadStatus`, t("data_upload_already_valid"), "ok");
      return;
    }
    pollDataUploads(job.id);
  } catch (err) {
    setMessage(`${kind}ReviewUploadStatus`, err.message, "error");
  }
}

const dataUploadPolls = new Set();
async function pollDataUploads(jobId) {
  if (dataUploadPolls.has(jobId)) return;
  dataUploadPolls.add(jobId);
  try {
    // a check may wait in the queue for long: poll until it ends, every 2 s, after 30 min every 10 s; a failed
    // request (gateway error, network gone for a moment) waits longer, up to 60 s, and polling goes on
    let failures = 0;
    for (let i = 0; ; i += 1) {
      const pause = failures ? Math.min(60000, 2000 * 2 ** failures) : (i < 900 ? 2000 : 10000);
      await new Promise((resolve) => setTimeout(resolve, pause));
      let data;
      try {
        data = await requestJson(`/api/jobs/${encodeURIComponent(jobId)}`);
        failures = 0;
      } catch (err) {
        if ([401, 403, 404].includes(err.status)) return;  // signed out or the job is gone
        failures += 1;
        continue;
      }
      const done = !data.job?.metadata?.data_upload_in_progress;
      if (done) dataUploadPolls.delete(jobId);  // the render below may start the next automatic upload
      refreshDataUploadJob(data.job);
      if (done) return;
    }
  } finally {
    dataUploadPolls.delete(jobId);
  }
}

async function confirmBoundary(jobId = boundaryReviewJob && boundaryReviewJob.id) {
  if (!jobId || isBusy) return;
  isBusy = true;
  const reviewVersion = boundaryReviewVersion;
  setMessage("boundaryError", "");
  const confirmButton = el("confirmBoundaryBtn");
  if (confirmButton) confirmButton.disabled = true;
  try {
    const data = await requestJson(`/api/jobs/${jobId}/confirm`, {
      method: "POST",
      body: JSON.stringify({})
    });
    currentJob = data.job;
    if (reviewVersion === boundaryReviewVersion) closeBoundaryReviewModal();
    setView("tasks");
    await loadJobs("jobsList", false);
    setMessage("jobsNotice", () => t("job_submitted"), "ok");
    boundaryNoticeJobId = jobId;
    boundaryNoticeUserStatus = data.job.user_status;
  } catch (err) {
    setMessage("boundaryError", err.message, "error");
  } finally {
    isBusy = false;
    if (confirmButton) confirmButton.disabled = false;
  }
}

function statusKey(status) {
  if (status === "boundary_confirmation_required") return "boundary_confirmation_required";
  if (status === "waiting_admin_approval") return "waiting_admin_approval";
  if (status === "completed") return "completed";
  if (status === "rejected" || status === "admin_rejected" || String(status || "").endsWith("_failed")) return "rejected";
  return "processing";
}

function jobVisualStatus(job) {
  if (job && job.status === "boundary_queued") return hasBoundaryQueueDelay(job) ? "boundary_queued" : "boundary_generating";
  if (job && job.status === "boundary_generating") return "boundary_generating";
  return statusKey(job && job.user_status);
}

function jobStatusClass(job) {
  const visual = jobVisualStatus(job);
  if (visual === "boundary_queued" || visual === "boundary_generating") return "processing";
  return visual;
}

function calibrationRunTarget(job) {
  if (!job || !job.enable_auto_calibration) return "none";
  const metadata = job.metadata || {};
  const raw = job.calibration_run_target ||
    metadata.calibration_run_target ||
    (metadata.job_input && metadata.job_input.calibration_run_target) ||
    "hpc";
  return String(raw).trim().toLowerCase() === "local" ? "local" : "hpc";
}

function isLocalAutoCalibration(job) {
  return Boolean(job && job.enable_auto_calibration && calibrationRunTarget(job) === "local");
}

function jobTypeLabel(job) {
  if (!job.enable_auto_calibration) return t("preprocess_only");
  return isLocalAutoCalibration(job) ? t("auto_calibration_local_short") : t("auto_calibration_hpc_short");
}

// Stopped jobs (user_status "rejected") are named after what stopped them
// (job.status), not with the generic "Rejected".
const STOPPED_STATUS_LABELS = [
  "boundary_failed", "preprocess_failed", "worker_failed", "hpc_failed", "hpc_submission_failed",
  "resource_limited", "user_cancelled", "admin_cancelled", "admin_rejected", "draft_expired"
];

function stoppedStatusLabelKey(job) {
  if (!job || statusKey(job.user_status) !== "rejected") return "";
  const status = String(job.status || "");
  return STOPPED_STATUS_LABELS.includes(status) ? `status_label_${status}` : "";
}

function jobStatusLabel(job) {
  return t(stoppedStatusLabelKey(job) || jobVisualStatus(job));
}

function interpolate(template, values) {
  return String(template).replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");
}

function downloadExpiryText(job) {
  const expiresAt = Number(job.result_expires_at || 0);
  if (!expiresAt) return interpolate(t("download_expires_in"), {days: DEFAULT_DOWNLOAD_TTL_DAYS});
  const remainingMs = (expiresAt * 1000) - Date.now();
  if (remainingMs <= 0) return t("download_expired");
  const days = Math.max(1, Math.ceil(remainingMs / (24 * 60 * 60 * 1000)));
  return interpolate(t("download_expires_in"), {days});
}

function formatTimestamp(seconds) {
  const value = Number(seconds || 0);
  if (!value) return "-";
  try {
    return new Date(value * 1000).toLocaleString();
  } catch (_) {
    return "-";
  }
}

function formatBytes(bytes) {
  let value = Math.max(0, Number(bytes || 0));
  const units = ["B", "KB", "MB", "GB", "TB"];
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 10 || unit === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unit]}`;
}

function hpcStatusDetail(job) {
  const metadata = (job && job.metadata) || {};
  const hpc = metadata.hpc || {};
  const monitor = hpc.monitor || {};
  if (!hpc.manager_job_id && !hpc.agent_array_job_id && !monitor.state) return "";
  const detail = interpolate(t("hpc_status_detail"), {
    state: monitor.state || "submitted",
    manager: monitor.manager_state || hpc.manager_job_id || "-",
    agents: monitor.agent_state || hpc.agent_array_job_id || "-",
    elapsed: monitor.elapsed || "-",
    checked: formatTimestamp(monitor.last_checked_at)
  });
  return monitor.state === "unreachable" ? `${detail} · ${t("hpc_connection_retrying")}` : detail;
}

function downloadNoticeHtml(job, admin = false) {
  if (admin || job.user_status !== "completed") return "";
  const expired = !job.result_zip_path;
  return `
    <div class="download-note ${expired ? "expired" : "active"}">
      <strong>${expired ? t("expired") : t("download")}</strong>
      <span>${escapeHtml(expired ? t("download_expired") : downloadExpiryText(job))}</span>
    </div>
  `;
}

function elapsedRuntimeText(job) {
  const metadata = job.metadata || {};
  const queuedAt = Number(
    (metadata.execution && metadata.execution.queued_at) ||
    (metadata.preprocess && metadata.preprocess.queued_at) ||
    job.updated_at ||
    job.created_at ||
    0
  );
  if (!queuedAt) return "";
  const minutes = Math.max(1, Math.floor((Date.now() / 1000 - queuedAt) / 60));
  return interpolate(t("running_for"), {minutes});
}

// The admin list carries the owner's e-mail on every job; a user's own list only holds their jobs.
function isJobOwner(job, user = currentUser) {
  if (!job || !job.user_email) return true;
  return Boolean(user && user.email && String(user.email).toLowerCase() === String(job.user_email).toLowerCase());
}

// "Cancelled by you" is the owner's wording; an administrator (or any other viewer) reads "Cancelled by the user".
function cancelReasonText(job) {
  const cancel = (job.metadata && job.metadata.cancel) || {};
  const byOwner = job.status === "user_cancelled" || cancel.by === "user";
  if (byOwner && job.status !== "admin_cancelled" && !isJobOwner(job)) return t("msg_cancelled_by_owner");
  return localizeMessage(cancel.reason);
}

function jobStatusDetail(job, admin = false) {
  const status = statusKey(job.user_status);
  const warnings = (job.metadata && job.metadata.admin_review_warnings) || [];
  const largeAutoWarning = warnings.some((warning) => warning.type === "large_auto_calibration");
  if (status === "boundary_confirmation_required") {
    if (warnings.some((warning) => warning.type === "resource_limit_override")) {
      return `${t("status_boundary_ready_detail")} · ${t("admin_warning_resource_override")}`;
    }
    return t("status_boundary_ready_detail");
  }
  if (status === "waiting_admin_approval") {
    const notes = [t("status_waiting_detail")];
    if (largeAutoWarning) notes.push(t("admin_review_large_auto"));
    const restarted = warnings.filter((warning) => warning.type === "orphan_build_unconfirmed" || warning.type === "interrupted_hpc_submission");
    if (restarted.length && !admin) notes.push(t("status_restart_owner"));
    if (admin && warnings.some((warning) => warning.type === "orphan_build_unconfirmed")) notes.push(t("admin_warning_orphan_build"));
    if (admin && warnings.some((warning) => warning.type === "interrupted_hpc_submission")) notes.push(t("admin_warning_interrupted_submission"));
    return notes.join(" · ");
  }
  if (status === "completed") {
    if (!job.result_zip_path) return t("download_expired");
    const ready = t(isLocalAutoCalibration(job) ? "status_completed_local_auto_detail" : "status_completed_detail");
    // The owner's card shows the download period in its download note (downloadNoticeHtml) below.
    return admin ? `${ready} ${downloadExpiryText(job)}` : ready;
  }
  if (status === "processing") {
    if (job.status === "boundary_queued") {
      if (!hasBoundaryQueueDelay(job)) return t("status_boundary_generating_detail");
      return `${interpolate(t("queue_jobs_ahead"), {ahead: jobsAhead(job)})} · ${interpolate(t("queue_eta"), {minutes: queueEstimateMinutes(job)})}`;
    }
    if (job.status === "boundary_generating") return t("status_boundary_generating_detail");
    if (job.status === "execution_queued") {
      if (job.queue && job.queue.waiting_for_resources) {
        return `${interpolate(t("queue_jobs_ahead"), {ahead: jobsAhead(job)})} · ${interpolate(t("queue_eta"), {minutes: queueEstimateMinutes(job)})}`;
      }
      const position = Number(job.queue && job.queue.execution_position) || 1;
      return interpolate(t("execution_queue_position"), {position});
    }
    if (job.status === "hpc_monitoring" || job.status === "hpc_finalizing") {
      const detail = hpcStatusDetail(job);
      if (detail) return detail;
    }
    const estimate = job.enable_auto_calibration
      ? (isLocalAutoCalibration(job) ? t("status_running_local_auto_detail") : t("status_running_auto_detail"))
      : t("status_running_preprocess_detail");
    const elapsed = elapsedRuntimeText(job);
    return elapsed ? `${estimate} · ${elapsed}` : estimate;
  }
  const metadata = job.metadata || {};
  if (metadata.cancel && metadata.cancel.reason) return cancelReasonText(job);
  if (metadata.reject_reason) return metadata.reject_reason;
  if (metadata.resource_limit && metadata.resource_limit.message) return resourceLimitText(job);
  if (metadata.boundary_error && metadata.boundary_error.message) return metadata.boundary_error.message;
  if (metadata.preprocess_error && metadata.preprocess_error.message) return buildFailureText(metadata.preprocess_error.message);
  if (metadata.hpc_error && metadata.hpc_error.message) return metadata.hpc_error.message;
  if (metadata.worker_error && metadata.worker_error.message) return metadata.worker_error.message;
  return jobStatusLabel(job);
}

// A job over a resource limit; the grid-cell limit is the one of this job (a local DEM job has its own),
// followed by what to change: a coarser grid (core.suggested_model_resolution) or a smaller basin.
function resourceLimitText(job) {
  const limit = (job.metadata || {}).resource_limit || {};
  const own = Number(limit.hard_grid_limit);
  const key = MESSAGE_KEYS[limit.message] || MESSAGE_KEYS_BY_SHAPE[String(limit.message).replace(/\d+/g, "#")];
  if (key !== "err_grid_limit" || !own) return localizeMessage(limit.message);
  const text = interpolateText((TEXTS[language] || TEXT).err_grid_limit, {hard_grid_limit: own});
  const cells = Number(limit.estimated_grid_cells || job.estimated_grid_cells);
  const res = Number(limit.model_resolution_m || job.model_res);
  // A local DEM method builds only at 90 m: a coarser grid needs the default method and the general limit.
  const localDem = usesLocalDemGrid(job);
  const suggested = suggestedModelResolution(res, cells, localDem ? Number(MESSAGE_VALUES.hard_grid_limit) : own);
  const hint = !suggested ? "grid_limit_suggest_upstream" : localDem ? "grid_limit_suggest_local_dem" : "grid_limit_suggest_coarser";
  return `${text} ${interpolate(t(hint), {suggested: suggested ? resolutionLabel({model_res: suggested}) : ""})}`;
}

const MODEL_RESOLUTIONS_M = [30, 60, 90, 250, 500, 1000, 2000, 3000, 4000, 5000, 10000];

function suggestedModelResolution(res, cells, limit) {
  if (!(res > 0 && cells > 0 && limit > 0)) return null;
  const estimate = res * Math.sqrt(cells / limit) * 1.1;
  return MODEL_RESOLUTIONS_M.find((size) => size >= estimate) || null;
}

// A failed build: the advice the server gives for a known build message (process_control.USER_REASONS)
// in the page language, other reasons as they are.
const BUILD_FAILURE_KEYS = [
  ["The model grid cannot follow this basin outline closely enough.", "err_ihu_quality"],
];

function buildFailureText(message) {
  const known = BUILD_FAILURE_KEYS.find(([start]) => String(message).startsWith(start));
  return known ? t(known[1]) : message;
}

// Data source label of the job card.
function inputSourceLabel(job, kind, fallback) {
  const input = (job.metadata || {}).job_input || {};
  if (input[`${kind}_source`] === "upload") return t("data_source_user_upload");
  return input[`${kind}_source_label`] || fallback;
}

function precipitationLabel(job) {
  const input = (job.metadata || {}).job_input || {};
  const source = input.precipitation_source || "local";
  if (source === "upload") return t("data_source_user_upload");
  const option = Array.from(el("precipitationSource")?.options || []).find(item => item.value === source);
  return (input.precipitation_source_label || option?.textContent.split(" · ")[0] || (source === "local" ? "ERA5-Land" : source)).replace(/\s*\((?:local|cloud)\)/gi, "");
}

// RGI 7.0 model against the RGI 6.0 GMB observation: warning above 10 %, note at 8-10 % (build record).
function glacierAreaNoticeHtml(job) {
  const notice = job.metadata?.preprocess?.glacier_area_notice;
  if (!notice || !["warning", "near_threshold"].includes(notice.level)) return "";
  const warning = notice.level === "warning";
  const text = interpolate(t(warning ? "glacier_area_warning" : "glacier_area_near"), {
    difference: `${(100 * Number(notice.difference_fraction)).toFixed(1)} %`,
    model: Number(notice.model_km2).toFixed(1),
    observed: Number(notice.rgi6_obs_km2).toFixed(1)
  });
  return `<span class="job-area-notice${warning ? " is-warning" : ""}" role="status">${escapeHtml(text)}</span>`;
}

// Glacier cells without an ice thickness value that the build filled (above 10 % of the glacier cells).
function glacierFillNoticeHtml(job) {
  const notice = job.metadata?.preprocess?.glacier_fill_notice;
  if (!notice) return "";
  const text = interpolate(t("glacier_fill_notice"), {
    percent: `${(100 * Number(notice.filled_fraction)).toFixed(1)} %`,
    cells: Number(notice.cells_without_thickness).toLocaleString(),
    total: Number(notice.glacier_cells).toLocaleString(),
    product: String(notice.product || "")
  });
  return `<span class="job-area-notice" role="status">${escapeHtml(text)}</span>`;
}
// Uploaded input data the clean-up has deleted (kept in the record so the owner can see why it is gone).
function uploadsRemovedHtml(job) {
  const removed = job.metadata?.data_uploads_removed;
  const names = Object.values(removed && typeof removed === "object" ? removed : {}).map(item => item.file_name).filter(Boolean);
  if (!names.length) return "";
  return `<span class="job-area-notice">${escapeHtml(interpolate(t("data_uploads_removed_note"), {files: names.join(", ")}))}</span>`;
}

function jobMetaHtml(job, admin = false) {
  const adminFields = admin
    ? `
      <span>${t("registered_email")}: ${escapeHtml(job.user_email || "-")}</span>
      <span>${t("submitted_at")}: ${escapeHtml(formatTimestamp(job.created_at))}</span>
    `
    : "";
  return `
    <div class="job-meta">
      <span>${t("area")}: ${Number(job.basin_area_km2 || 0).toLocaleString()} km2</span>
      <span>${t(jobCellsAreCounted(job) ? "grid_cells" : "grid_cells_estimated")}: ${jobCellsAreCounted(job) ? "" : "≈ "}${Math.round(Number(job.estimated_grid_cells || 0)).toLocaleString()}</span>
      <span>${t("resolution")}: ${resolutionLabel(job)}</span>
      <span>${t("outlet")}: ${jobModelOutlet(job).map((v) => v.toFixed(3)).join(", ")}</span>
      <span>${t("model_years")}: ${Number(job.simulation_start_year)}-${Number(job.simulation_end_year)}${Number((job.metadata || {}).spinup_years) > 0 ? ` (${t("spinup_years")}: ${Number(job.metadata.spinup_years)})` : ""}</span>
      <span>${t("job_type")}: ${jobTypeLabel(job)}</span>
      <span>${t("precipitation_source")}: ${escapeHtml(precipitationLabel(job))}</span>
      <span>${t("temperature_source")}: ${escapeHtml(inputSourceLabel(job, "temperature", "ERA5-Land"))}</span>
      <span>${t("data_source_dem")}: ${escapeHtml(inputSourceLabel(job, "dem", "SRTM v4.1 · 90 m"))}</span>
      <span>${t("data_source_land_use")}: ${escapeHtml((job.metadata?.job_input?.land_use_source_label) || "GlobCover 2009")}</span>
      <span>${t("data_source_soil")}: ${escapeHtml((job.metadata?.job_input?.soil_source_label) || "HiHydroSoil v2.0")}</span>
      <span>${t("glacier_data_heading")}: ${escapeHtml(job.metadata?.job_input?.glacier_outlines_label || "RGI 6.0")} · ${escapeHtml(job.metadata?.job_input?.ice_thickness === "upload" ? t("data_source_user_upload") : (job.metadata?.job_input?.ice_thickness_label || "Farinotti et al. 2019"))}</span>
      <span>${t("data_source_debris_glacier")}: ${escapeHtml(inputSourceLabel(job, "debris", "Scherler et al. 2018"))}</span>
      ${glacierAreaNoticeHtml(job)}
      ${glacierFillNoticeHtml(job)}
      ${uploadsRemovedHtml(job)}
      ${job.enable_auto_calibration && job.metadata?.smart_tune_policy ? `<span>${t(job.metadata.smart_tune_policy.enabled ? "smart_tune_on" : "smart_tune_off")}</span>` : ""}
      ${adminFields}
    </div>
  `;
}

function renderJobs(jobs, targetId = "jobsList", admin = false) {
  const container = el(targetId);
  container.innerHTML = "";
  const allJobs = jobs || [];
  const visibleJobs = admin ? allJobs.filter(matchesAdminFilter) : allJobs;
  if (!visibleJobs || !visibleJobs.length) {
    container.textContent = t("no_jobs");
    if (admin) updateAdminSelectionState();
    return;
  }
  visibleJobs.forEach((job) => container.appendChild(renderJobCard(job, admin)));
  if (admin) updateAdminSelectionState();
}

function updateJobCardInList(job, targetId = "jobsList", admin = false) {
  const container = el(targetId);
  if (!container || !job || !job.id) return;
  const existing = Array.from(container.children).find(
    (child) => child.dataset && child.dataset.jobId === String(job.id)
  );
  if (!existing) return;
  existing.replaceWith(renderJobCard(job, admin));
}

function matchesAdminFilter(job) {
  const statusMatches = !adminStatusFilter || adminStatusFilter === "all"
    || (adminStatusFilter === "processing" && jobVisualStatus(job) === "processing")
    || statusKey(job && job.user_status) === adminStatusFilter;
  if (!statusMatches) return false;
  if (!adminSearchText) return true;
  const haystack = `${job.job_name || ""} ${job.user_email || ""} ${job.id || ""}`.toLowerCase();
  return haystack.includes(adminSearchText);
}

// The owner's job list as last loaded (job names in use).
let userJobsCache = [];

// Any job keeps its record (and name): its settings go into the form under a new name.
function copyJobSettings(job) {
  restoreBoundaryEditForm(job);
  const base = String(job.job_name).replace(/_\d+$/, "").slice(0, 13);
  const taken = new Set(userJobsCache.map(j => String(j.job_name).toLowerCase()));
  let n = 2;
  while (taken.has(`${base}_${n}`.toLowerCase())) n += 1;
  el("jobName").value = `${base}_${n}`;
  updateJobNameNote();
  setView("workspace");
  setMessage("jobError", () => t("copy_job_done").replace("{name}", job.job_name), "ok");
}

function canDeleteJobRecord(job) {
  return job && job.user_status !== "processing";
}

// The owner can stop a queued/running job or withdraw it from admin review;
// an unconfirmed boundary is simply deleted instead.
function canCancelJob(job) {
  return Boolean(job && (job.user_status === "processing" || job.user_status === "waiting_admin_approval"));
}

async function cancelOwnJob(jobId) {
  if (!confirm(t("user_cancel_confirm"))) return;
  try {
    await requestJson(`/api/jobs/${jobId}/cancel`, {method: "POST", body: JSON.stringify({})});
    if (activeView === "tasks") await loadJobs("jobsList", false);
    setMessage("jobsNotice", () => t("user_cancel_done"), "ok");
  } catch (err) {
    alert(err.message || t("request_failed"));
  }
}

function renderJobCard(job, admin = false) {
  const card = document.createElement("article");
  const status = jobStatusClass(job);
  const removable = admin || canDeleteJobRecord(job);
  card.className = admin ? "job-card admin-job-card" : "job-card";
  card.dataset.jobId = String(job.id);
  const typePill = `<span class="pill ${job.enable_auto_calibration ? "processing" : "completed"}">${jobTypeLabel(job)}</span>`;
  card.innerHTML = `
    <div class="job-header">
      <div class="job-title">
        ${admin ? `<label class="admin-job-select"><input type="checkbox" class="admin-job-checkbox" value="${escapeHtml(job.id)}" ${removable ? "" : "disabled"}><span></span></label>` : ""}
        <h3>${escapeHtml(job.job_name)}</h3>
        ${typePill}
      </div>
      <span class="pill ${status}">${jobStatusLabel(job)}</span>
    </div>
    <div class="job-status-bar ${status}">
      <strong>${jobStatusLabel(job)}</strong>
      <span>${escapeHtml(jobStatusDetail(job, admin))}</span>
    </div>
    ${jobMetaHtml(job, admin)}
    ${admin && hpcStatusDetail(job) ? `<div class="admin-hpc-inline">${escapeHtml(hpcStatusDetail(job))}</div>` : ""}
    ${downloadNoticeHtml(job, admin)}
    <div class="actions"></div>
  `;
  const actions = card.querySelector(".actions");
  const boundaryReady = Boolean(job.public_preview_path) && job.status !== "boundary_queued" && job.status !== "boundary_generating";
  if (admin && boundaryReady) {
    addAction(actions, t("view_boundary"), () => showBoundary(job));
  }
  if (!admin && job.user_status === "boundary_confirmation_required") {
    addAction(actions, t("view_boundary"), () => showBoundary(job));
  }
  if (!admin && job.status === "boundary_failed" && isJobOwner(job)) {
    addAction(actions, t("upload_own_boundary"), () => showBoundary(job));
  }
  if (!admin && job.user_status === "completed" && job.result_zip_path) {
    addAction(actions, t("download"), () => downloadJob(job.id), "primary");
  }
  if (!admin && canCancelJob(job)) {
    addAction(actions, t("user_cancel"), () => cancelOwnJob(job.id), "danger");
  }
  if (!admin && isJobOwner(job)) {
    addAction(actions, t("copy_job_settings"), () => copyJobSettings(job));
  }
  if (!admin && canDeleteJobRecord(job)) {
    addAction(actions, t("delete_job"), () => deleteJob(job.id), "danger");
  }
  if (admin && job.user_status === "waiting_admin_approval") {
    const choice = document.createElement("label");
    choice.className = "admin-select-all";
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    const key = String(job.id);
    toggle.checked = taskSmartTuneChoices.has(key) ? taskSmartTuneChoices.get(key) : (job.metadata?.smart_tune_policy?.enabled ?? true);
    toggle.addEventListener("change", () => taskSmartTuneChoices.set(key, toggle.checked));
    choice.append(toggle, document.createTextNode(t("smart_tune_enable")));
    actions.appendChild(choice);
    addAction(actions, t("approve_submit"), () => approveJob(job.id, toggle.checked), "success");
    addAction(actions, t("reject"), () => rejectJob(job.id));
  }
  if (admin && job.user_status === "processing") {
    addAction(actions, t("terminate"), () => terminateJob(job.id), "danger");
  }
  if (admin) {
    addAction(actions, t("admin_details"), () => showAdminJobDetails(job.id));
  }
  if (admin && job.user_status === "rejected") {
    addAction(actions, t("admin_retry"), () => retryAdminJob(job.id), "success");
  }
  if (admin && removable) {
    addAction(actions, t("delete_job"), () => deleteAdminJobs([job.id]), "danger");
  }
  const checkbox = card.querySelector(".admin-job-checkbox");
  if (checkbox) checkbox.addEventListener("change", updateAdminSelectionState);
  actions.classList.toggle("hidden", !actions.children.length);
  return card;
}

function addAction(container, text, handler, className = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = text;
  if (className) button.classList.add(className);
  button.addEventListener("click", handler);
  container.appendChild(button);
}

function filenameFromDisposition(disposition, fallback) {
  const valueText = String(disposition || "");
  const utfMatch = valueText.match(/filename\*=UTF-8''([^;]+)/i);
  if (utfMatch) return decodeURIComponent(utfMatch[1]);
  const match = valueText.match(/filename="?([^";]+)"?/i);
  return match ? match[1] : fallback;
}

// Keep verified chunks only for this page/session. A retry resumes at the last
// complete chunk; refreshing the page intentionally starts a new download.
const resultDownloads = new Map();
const RESULT_CHUNK_BYTES = 1024 * 1024;

function renderDownloadStatus() {
  const panel = el("downloadStatus");
  if (!panel) return;
  panel.replaceChildren();
  for (const [jobId, state] of resultDownloads) {
    const row = document.createElement("p");
    const progress = state.total ? `${Math.floor(state.offset / state.total * 100)}%` : "0%";
    row.append(document.createTextNode(`${state.filename || jobId}: ${progress}. ${t(state.active ? "download_in_progress" : "download_paused")}`));
    if (state.error) row.append(document.createTextNode(` ${state.error}`));
    if (!state.active) addAction(row, t("download_resume"), () => downloadJob(jobId));
    addAction(row, t("download_cancel"), () => {
      state.cancelled = true;
      if (state.controller) state.controller.abort();
      resultDownloads.delete(jobId);
      renderDownloadStatus();
    });
    panel.appendChild(row);
  }
}

async function fetchResultChunk(jobId, state) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const controller = new AbortController();
    state.controller = controller;
    const timer = window.setTimeout(() => controller.abort(), 60000);
    try {
      if (state.cancelled || state.token !== sessionToken) throw new Error(t("download_cancelled"));
      const headers = {...authHeaders(), Range: `bytes=${state.offset}-${state.offset + RESULT_CHUNK_BYTES - 1}`};
      if (state.etag) headers["If-Match"] = state.etag;
      const response = await fetch(`/api/jobs/${jobId}/download`, {headers, signal: controller.signal});
      if (response.status !== 206) {
        const error = new Error(t(response.status === 412 ? "download_changed" : "request_failed"));
        error.permanent = response.status < 500;
        if (response.status === 412 || response.status === 200 || response.status === 416) error.restart = true;
        if (response.body) await response.body.cancel();
        throw error;
      }
      const range = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(response.headers.get("content-range") || "");
      const etag = response.headers.get("etag");
      const start = range && Number(range[1]);
      const end = range && Number(range[2]);
      const total = range && Number(range[3]);
      if (!range || !etag || !Number.isSafeInteger(total) || start !== state.offset || end < start || end >= total ||
          end - start + 1 > RESULT_CHUNK_BYTES || (state.etag && state.etag !== etag) ||
          (state.total && state.total !== total)) {
        if (response.body) await response.body.cancel();
        const error = new Error(t("download_changed"));
        error.permanent = true;
        error.restart = true;
        throw error;
      }
      const bytes = await response.arrayBuffer();
      if (bytes.byteLength !== end - start + 1) throw new Error(t("download_interrupted"));
      if (state.cancelled || state.token !== sessionToken) throw new Error(t("download_cancelled"));
      state.parts.push(bytes);
      state.offset = end + 1;
      state.total = total;
      state.etag = etag;
      state.filename = filenameFromDisposition(response.headers.get("content-disposition"), `${jobId}_results.zip`);
      return;
    } catch (err) {
      if (err.restart) {
        state.parts = []; state.offset = 0; state.total = 0; state.etag = "";
      }
      if (state.cancelled || state.token !== sessionToken || err.permanent || attempt === 2) throw err;
    } finally {
      window.clearTimeout(timer);
    }
    await new Promise(resolve => window.setTimeout(resolve, 1000 * (attempt + 1)));
  }
}

async function downloadBoundaryArchive(jobId) {
  try {
    const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}/download-shp`, {
      headers: authHeaders()
    });
    if (!response.ok) {
      let data = {};
      try {
        data = await response.json();
      } catch (err) {
        data = {error: response.statusText || t("request_failed")};
      }
      throw new Error(localizeMessage(data.error));
    }
    const blob = await response.blob();
    const filename = filenameFromDisposition(response.headers.get("content-disposition"), `${jobId}_results.zip`);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (err) {
    alert(err.message || t("request_failed"));
  }
}

async function downloadJob(jobId) {
  let state = resultDownloads.get(jobId);
  if (state?.active) return;
  if (!state || state.token !== sessionToken) {
    state = {parts: [], offset: 0, total: 0, etag: "", token: sessionToken};
    resultDownloads.set(jobId, state);
  }
  state.active = true;
  state.error = "";
  renderDownloadStatus();
  try {
    do {
      await fetchResultChunk(jobId, state);
      renderDownloadStatus();
    } while (state.offset < state.total);
    const blob = new Blob(state.parts, {type: "application/zip"});
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = state.filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    resultDownloads.delete(jobId);
    setMessage("jobsNotice", () => t("download_saved"), "ok");
  } catch (err) {
    if (!state.cancelled) state.error = err.message || t("download_interrupted");
  } finally {
    state.active = false;
    renderDownloadStatus();
  }
}

async function deleteJob(jobId) {
  if (!confirm(t("delete_job_confirm"))) return;
  try {
    await requestJson(`/api/jobs/${jobId}`, {method: "DELETE"});
    if (activeView === "tasks") await loadJobs("jobsList", false);
    if (activeView === "workspace") setMessage("jobError", () => t("job_deleted"), "ok");
  } catch (err) {
    alert(err.message || t("request_failed"));
  }
}

// The owner decides about their own boundary, an administrator included (the admin list carries
// user_email, so another user's job stays read-only there).
function canDiscardBoundaryForEdit(job) {
  return Boolean(job && job.user_status === "boundary_confirmation_required" && isJobOwner(job));
}

function canUploadReplacementBoundary(job) {
  return Boolean(job && isJobOwner(job) && (job.user_status === "boundary_confirmation_required"
    || (job.status === "boundary_failed" && job.user_status === "rejected")));
}

// Uploaded input files (also one still being sent) that discarding the job deletes.
function uploadedFileNames(job) {
  const metadata = job?.metadata || {};
  const names = Object.values(metadata.data_uploads || {}).map((record) => record && record.file_name);
  if (metadata.data_upload_session) names.push(metadata.data_upload_session.file_name);
  return [...new Set(names.filter(Boolean))];
}

async function returnToEditBoundary() {
  if (isBusy) return;
  const job = boundaryReviewJob;
  if (!job) return;
  isBusy = true;
  const shouldDiscard = canDiscardBoundaryForEdit(job);
  const editButton = el("editBoundaryBtn");
  if (editButton) editButton.disabled = true;
  try {
    if (shouldDiscard) {
      // The files of this boundary are deleted with it: name them first (the review may be older than an upload).
      let latest = job;
      try { latest = (await requestJson(`/api/jobs/${job.id}`)).job || job; } catch (err) { /* the review's copy */ }
      const files = uploadedFileNames(latest);
      if (files.length && !confirm(interpolate(t("back_to_edit_uploads_confirm"), {files: files.join(", ")}))) return;
      await requestJson(`/api/jobs/${job.id}`, {method: "DELETE"});
      restoreBoundaryEditForm(job);
      currentJob = null;
      closeBoundaryReviewModal();
      if (activeView === "tasks") await loadJobs("jobsList", false);
      setView("workspace");
      setMessage("jobError", () => t("boundary_discarded_for_edit"), "ok");
    } else if (activeView !== "admin") {
      closeBoundaryReviewModal();
      setView("workspace");
    }
  } catch (err) {
    if (shouldDiscard) {
      setMessage("boundaryError", err.message || t("request_failed"), "error");
    } else {
      alert(err.message || t("request_failed"));
    }
  } finally {
    isBusy = false;
    if (editButton) editButton.disabled = false;
    window.scrollTo({top: 0, behavior: "smooth"});
  }
}

function selectedAdminJobIds() {
  return Array.from(document.querySelectorAll("#adminList .admin-job-checkbox:checked"))
    .map((checkbox) => checkbox.value);
}

function updateAdminSelectionState() {
  const checkboxes = Array.from(document.querySelectorAll("#adminList .admin-job-checkbox:not(:disabled)"));
  const selected = selectedAdminJobIds();
  const selectAll = el("adminSelectAll");
  if (selectAll) {
    selectAll.checked = Boolean(checkboxes.length) && selected.length === checkboxes.length;
    selectAll.indeterminate = selected.length > 0 && selected.length < checkboxes.length;
    selectAll.disabled = !checkboxes.length;
  }
  const deleteButton = el("adminDeleteSelectedBtn");
  if (deleteButton) deleteButton.disabled = adminDeleteBusy || !selected.length;
  ["adminCleanupLocalBtn", "adminCleanupRemoteBtn"].forEach((id) => {
    const button = el(id);
    if (button) button.disabled = adminCleanupBusy || !selected.length;
  });
}

async function deleteAdminJobs(jobIds = selectedAdminJobIds()) {
  if (adminDeleteBusy) return;
  const ids = Array.from(new Set(jobIds)).filter(Boolean);
  if (!ids.length) {
    setMessage("adminActionNotice", () => t("admin_no_selection"), "error");
    return;
  }
  if (!confirm(t("admin_delete_selected_confirm"))) return;
  adminDeleteBusy = true;
  updateAdminSelectionState();
  try {
    const data = await requestJson("/api/admin/jobs/delete", {
      method: "POST",
      body: JSON.stringify({job_ids: ids})
    });
    setMessage(
      "adminActionNotice",
      interpolate(t("admin_deleted_summary"), {deleted: data.deleted_count, skipped: data.skipped_count}),
      data.deleted_count ? "ok" : "error"
    );
    await loadAdminData();
    if (activeView === "tasks") await loadJobs("jobsList", false);
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  } finally {
    adminDeleteBusy = false;
    updateAdminSelectionState();
  }
}

let adminCleanupGeneratedBusy = false;

async function cleanupGeneratedFiles(scope) {
  if (adminCleanupGeneratedBusy) return;
  const all = scope === "all";
  if (!confirm(t(all ? "admin_cleanup_generated_confirm" : "admin_cleanup_generated_expired_confirm"))) return;
  adminCleanupGeneratedBusy = true;
  try {
    const data = await requestJson("/api/admin/cleanup-generated", {
      method: "POST",
      body: JSON.stringify({scope: all ? "all" : "expired"})
    });
    const kept = (data.skipped || []).filter((item) => item.reason === "within_retention").length;
    const summary = interpolate(t("admin_cleanup_generated_summary"), {
      deleted: Number(data.finished_count || 0),
      orphans: Number(data.orphan_job_dirs || 0) + Number(data.orphan_pending_dirs || 0)
        + Number(data.orphan_previews || 0) + Number(data.orphan_results || 0),
      pycache: Number(data.pycache_dirs || 0)
    });
    setMessage("adminActionNotice", kept ? `${summary} ${interpolate(t("admin_cleanup_generated_skipped"), {count: kept})}` : summary, "ok");
    await loadAdminData();
    if (activeView === "tasks") await loadJobs("jobsList", false);
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  } finally {
    adminCleanupGeneratedBusy = false;
  }
}

let adminCleanupCachesBusy = false;

// Empties the RGI vector and numba caches; the MODIS pixel cache is kept (slow to fetch again).
async function cleanupCaches() {
  if (adminCleanupCachesBusy) return;
  if (!confirm(t("admin_cleanup_caches_confirm"))) return;
  adminCleanupCachesBusy = true;
  try {
    const data = await requestJson("/api/admin/cleanup-caches", {
      method: "POST",
      body: JSON.stringify({targets: ["glacier_vector", "numba"]})
    });
    setMessage("adminActionNotice", interpolate(t("admin_cleanup_caches_summary"), {
      count: Number(data.removed_count || 0),
      bytes: formatBytes(data.freed_bytes)
    }), "ok");
    await loadAdminData();
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  } finally {
    adminCleanupCachesBusy = false;
  }
}

async function cleanupSelectedFiles(kind) {
  if (adminCleanupBusy) return;
  const ids = selectedAdminJobIds();
  if (!ids.length) {
    setMessage("adminActionNotice", () => t("admin_no_selection"), "error");
    return;
  }
  const remote = kind === "remote";
  if (!confirm(t(remote ? "admin_cleanup_remote_confirm" : "admin_cleanup_local_confirm"))) return;
  adminCleanupBusy = true;
  updateAdminSelectionState();
  try {
    const data = await requestJson(`/api/admin/jobs/cleanup-${remote ? "remote" : "local"}`, {
      method: "POST",
      body: JSON.stringify({job_ids: ids})
    });
    const counts = {
      done: remote ? Number(data.queued_count || 0) : Number(data.cleaned_count || 0),
      skipped: Number(data.skipped_count || 0)
    };
    setMessage(
      "adminActionNotice",
      () => interpolate(t(remote ? "admin_cleanup_remote_summary" : "admin_cleanup_local_summary"), counts),
      "ok"
    );
    await loadAdminData();
    if (activeView === "tasks") await loadJobs("jobsList", false);
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  } finally {
    adminCleanupBusy = false;
    updateAdminSelectionState();
  }
}

function renderAdminOverview(data) {
  const counts = data.counts || {};
  el("adminWaitingCount").textContent = Number(counts.waiting_approval || 0).toLocaleString();
  el("adminQueuedCount").textContent = Number(counts.queued || 0).toLocaleString();
  el("adminRunningCount").textContent = Number(counts.running || 0).toLocaleString();
  el("adminFailedCount").textContent = Number(counts.failed || 0).toLocaleString();
  const disk = data.disk || {};
  el("adminDiskUsed").textContent = `${formatBytes(disk.used)} / ${formatBytes(disk.total)}`;
  const queues = data.queues || {};
  el("adminQueueSummary").textContent = interpolate(t("admin_queue_summary"), {
    boundary: queues.boundary || 0,
    execution: queues.execution || 0,
    hpc: queues.hpc_monitoring || 0
  });
  el("adminStorageSummary").textContent = interpolate(t("admin_storage_summary"), {
    runtime: formatBytes(disk.runtime_bytes),
    results: formatBytes(disk.results_bytes),
    free: formatBytes(disk.free)
  });
  const cacheSummary = el("adminCacheSummary");
  cacheSummary.textContent = interpolate(t("admin_cache_summary"), {
    glacier: formatBytes(disk.glacier_cache_bytes),
    numba: formatBytes(disk.numba_cache_bytes),
    modis: formatBytes(disk.modis_cache_bytes),
    boundary: formatBytes(disk.boundary_cache_bytes),
    boundaries: Number(disk.boundary_cache_entries || 0).toLocaleString()
  });
  cacheSummary.title = [
    `RGI: ${disk.glacier_cache_dir || "-"}`,
    `numba: ${disk.numba_cache_dir || t("admin_cache_not_configured")}`,
    `MODIS: ${disk.modis_cache_dir || "-"}`,
    `Boundaries: ${disk.boundary_cache_dir || "-"}`
  ].join("\n");
  el("adminOverviewUpdated").textContent = interpolate(t("admin_overview_updated"), {
    time: formatTimestamp(data.generated_at)
  });
  const users = el("adminUserUsageList");
  users.innerHTML = "";
  (data.users || []).forEach((user) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "admin-user-usage-row";
    row.innerHTML = `<strong>${escapeHtml(user.email || "-")}</strong><span>${escapeHtml(interpolate(t("admin_user_usage_row"), {
      jobs: user.jobs || 0,
      active: user.active_jobs || 0,
      bytes: formatBytes(user.bytes)
    }))}</span>`;
    row.addEventListener("click", () => {
      adminSearchText = String(user.email || "").toLowerCase();
      el("adminSearchInput").value = user.email || "";
      renderJobs(adminJobsCache, "adminList", true);
    });
    users.appendChild(row);
  });
  if (!(data.users || []).length) users.textContent = t("no_jobs");
}

async function loadAdminOverview() {
  if (!isAdminUser()) return;
  try {
    renderAdminOverview(await requestJson("/api/admin/overview"));
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  }
}

async function loadAdminData() {
  await Promise.all([loadMaintenanceStatus(), loadJobs("adminList", true), loadAdminOverview(), loadAdminUploads()]);
}

// Uploaded input data: list and delete (user_data_upload.admin_list; the clean-up runs by itself).
async function loadAdminUploads() {
  if (!isAdminUser()) return;
  try {
    renderAdminUploads(await requestJson("/api/admin/uploads"));
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  }
}

function adminUploadCleanupText(item) {
  if (item.cleanup === "recently_active") {
    return interpolate(t("admin_upload_cleanup_recently_active"), {time: formatTimestamp(item.deletes_at)});
  }
  return t(`admin_upload_cleanup_${item.cleanup}`);
}

function renderAdminUploads(data) {
  const list = el("adminUploadsList");
  if (!list) return;
  const uploads = data.uploads || [], orphans = data.orphans || [];
  el("adminUploadsSummary").textContent = [
    interpolate(t("admin_uploads_summary"), {
      bytes: formatBytes(data.stored_bytes), limit: formatBytes(data.site_limit_bytes),
      days: Number((Number(data.idle_seconds || 0) / 86400).toFixed(1))
    }),
    data.storage_problem ? interpolate(t("admin_uploads_storage_problem"), {problem: data.storage_problem}) : ""
  ].filter(Boolean).join(" ");
  const row = (title, details, payload, enabled = true) => {
    const node = document.createElement("div");
    node.className = "admin-user-usage-row admin-upload-row";
    const name = document.createElement("strong");
    name.textContent = title;
    const info = document.createElement("span");
    info.textContent = details;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "danger";
    button.textContent = t("admin_upload_delete");
    button.disabled = !enabled;
    button.addEventListener("click", () => deleteAdminUpload(payload, title));
    node.append(name, info, button);
    return node;
  };
  list.replaceChildren(
    ...uploads.map((item) => row(item.job_name, [
      item.owner,
      `${item.user_status}`,
      (item.kinds || []).map(k => `${t(`data_upload_kind_${k.kind}`)}: ${k.file_name} (${formatBytes(k.bytes)})`).join("; "),
      `${t("admin_upload_last_activity")}: ${formatTimestamp(item.last_activity)}`,
      adminUploadCleanupText(item)
    ].join(" · "), {job_id: item.job_id}, item.can_delete)),
    ...orphans.map((item) => row(item.storage, `${t("admin_upload_orphan")} · ${formatBytes(item.bytes)}`, {storage: item.storage}))
  );
  if (!uploads.length && !orphans.length) {
    const empty = document.createElement("span");
    empty.textContent = t("admin_uploads_none");
    list.append(empty);
  }
}

let adminUploadDeleteBusy = false;

async function deleteAdminUpload(payload, title) {
  if (adminUploadDeleteBusy || !confirm(interpolate(t("admin_upload_delete_confirm"), {name: title}))) return;
  adminUploadDeleteBusy = true;
  try {
    const data = await requestJson("/api/admin/uploads/delete", {method: "POST", body: JSON.stringify(payload)});
    setMessage("adminActionNotice", interpolate(t("admin_upload_deleted"), {name: title, bytes: formatBytes(data.freed_bytes)}), "ok");
    await loadAdminUploads();
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  } finally {
    adminUploadDeleteBusy = false;
  }
}

function adminErrorText(job) {
  const metadata = (job && job.metadata) || {};
  const cleanupError = metadata.artifact_cleanup && metadata.artifact_cleanup.remote_cleanup_error;
  const candidates = [metadata.hpc_error, metadata.preprocess_error, metadata.boundary_error, metadata.worker_error, cleanupError];
  const error = candidates.find((value) => value && (value.message || typeof value === "string"));
  if (!error) return metadata.reject_reason || "-";
  return typeof error === "string" ? error : JSON.stringify(error, null, 2);
}

async function showAdminJobDetails(jobId) {
  try {
    const data = await requestJson(`/api/admin/jobs/${jobId}/details`);
    const job = data.job || {};
    const hpc = ((job.metadata || {}).hpc) || {};
    const monitor = hpc.monitor || {};
    el("adminJobModalTitle").textContent = `${t("admin_job_details")}: ${job.job_name || job.id}`;
    el("adminJobModalSubtitle").textContent = `${job.user_email || "-"} · ${job.id || "-"}`;
    el("adminHpcDetails").innerHTML = `
      <div><span>${t("admin_hpc_state")}</span><strong>${escapeHtml(monitor.state || "-")}</strong></div>
      <div><span>${t("admin_slurm_manager")}</span><strong>${escapeHtml(hpc.manager_job_id || "-")} / ${escapeHtml(monitor.manager_state || "-")}</strong></div>
      <div><span>${t("admin_slurm_agents")}</span><strong>${escapeHtml(hpc.agent_array_job_id || "-")} / ${escapeHtml(monitor.agent_state || "-")}</strong></div>
      <div><span>${t("admin_hpc_elapsed")}</span><strong>${escapeHtml(monitor.elapsed || "-")}</strong></div>
      <div><span>${t("admin_last_checked")}</span><strong>${escapeHtml(formatTimestamp(monitor.last_checked_at))}</strong></div>
      <div><span>${t("admin_local_size")}</span><strong>${escapeHtml(formatBytes(data.local_bytes))}</strong></div>`;
    el("adminErrorSummary").textContent = adminErrorText(job);
    el("adminPreprocessLog").textContent = (data.logs && data.logs.preprocess) || "-";
    el("adminHpcLog").textContent = (data.logs && data.logs.hpc) || "-";
    el("adminBoundaryLog").textContent = (data.logs && data.logs.boundary) || "-";
    // WARNING lines of the preprocessing run (Runmodel/input/preprocess_summary.json).
    const warnings = Array.isArray(data.preprocess_warnings) ? data.preprocess_warnings : [];
    el("adminPreprocessWarnings").innerHTML = warnings.length
      ? warnings.map((item) => `<li>${escapeHtml(String(item))}</li>`).join("")
      : `<li>${escapeHtml(data.preprocess_summary_available ? t("admin_preprocess_warnings_none") : "-")}</li>`;
    el("adminJobModal").classList.remove("hidden");
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  }
}

async function retryAdminJob(jobId) {
  if (!confirm(t("admin_retry_confirm"))) return;
  try {
    const data = await requestJson(`/api/admin/jobs/${jobId}/retry`, {method: "POST", body: JSON.stringify({})});
    const job = data.job || {};
    const action = ((job.metadata || {}).retry_action || {}).action || "";
    const key = job.status === "hpc_monitoring" ? "admin_monitor_resumed"
      : action === "boundary_confirmation_required" ? "admin_retry_boundary_confirmation"
      : action === "waiting_admin_approval" ? "admin_retry_waiting_approval"
      : action === "boundary_queued" ? "admin_retry_boundary_queued"
      : "admin_retry_submitted";
    setMessage("adminActionNotice", t(key), "ok");
    await loadAdminData();
  } catch (err) {
    setMessage("adminActionNotice", err.message || t("request_failed"), "error");
  }
}

async function loadJobs(targetId = "jobsList", admin = false) {
  const container = el(targetId);
  if (admin && !isAdminUser()) {
    container.textContent = t("err_admin_login");
    return;
  }
  if (!admin && guestMode && !sessionToken) {
    renderJobs([], targetId, false);
    return;
  }
  if (!admin && !sessionToken) {
    container.textContent = t("login_required_short");
    return;
  }
  try {
    const data = await requestJson(admin ? "/api/admin/jobs" : "/api/jobs");
    if (admin) adminJobsCache = data.jobs || [];
    else userJobsCache = data.jobs || [];
    renderJobs(data.jobs, targetId, admin);
    if (!admin) (data.jobs || []).forEach(clearBoundarySubmissionNotice);
    // The job of the notice was deleted, or no job is left: "job submitted" describes nothing on the page.
    if (!admin && (!(data.jobs || []).length || (boundaryNoticeJobId && !data.jobs.some((job) => String(job.id) === String(boundaryNoticeJobId))))) {
      boundaryNoticeJobId = "";
      boundaryNoticeUserStatus = "";
      clearSubmissionNoticeText();
    }
  } catch (err) {
    container.textContent = err.message;
  }
}

async function approveJob(jobId, smartTuneEnabled) {
  try {
    await requestJson(`/api/admin/jobs/${jobId}/approve`, {method: "POST", body: JSON.stringify({smart_tune_enabled: smartTuneEnabled})});
    taskSmartTuneChoices.delete(String(jobId));
    await loadAdminData();
  } catch (err) {
    alert(err.message);
  }
}

async function rejectJob(jobId) {
  const reason = prompt(t("reject_reason_prompt"));
  if (!reason) return;
  try {
    await requestJson(`/api/admin/jobs/${jobId}/reject`, {
      method: "POST",
      body: JSON.stringify({reason})
    });
    await loadAdminData();
  } catch (err) {
    alert(err.message);
  }
}

async function terminateJob(jobId) {
  if (!confirm(t("terminate_confirm"))) return;
  try {
    await requestJson(`/api/admin/jobs/${jobId}/cancel`, {
      method: "POST",
      body: JSON.stringify({reason: "Terminated by administrator."})
    });
    await loadAdminData();
    if (activeView === "tasks") await loadJobs("jobsList", false);
  } catch (err) {
    alert(err.message);
  }
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function setView(view) {
  if (view === "admin" && !isAdminUser()) {
    setMessage("jobError", () => t("err_admin_login"), "error");
    view = "workspace";
  }
  activeView = view;
  document.querySelectorAll(".view").forEach((node) => node.classList.add("hidden"));
  el(`${view}View`).classList.remove("hidden");
  document.querySelectorAll(".nav-button").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === view);
  });
  if (view === "tasks") loadJobs("jobsList", false);
  setGuideSidebarExpanded(view === "guide");
  if (view === "guide") loadGuide();
  if (view === "admin") {
    loadAdminData();
  }
  if (view === "workspace") {
    ensureInputMap();
    setTimeout(() => {
      if (inputMap) refreshInputMapLayout();
      if (leafletMap) leafletMap.invalidateSize();
    }, 100);
  }
}

function parseCsvLine(line, separator = ",") {
  const values = [];
  let current = "";
  let quoted = false;
  for (let i = 0; i < line.length; i += 1) {
    const char = line[i];
    if (char === '"') {
      quoted = !quoted;
    } else if (char === separator && !quoted) {
      values.push(current.trim().replace(/^"|"$/g, ""));
      current = "";
    } else {
      current += char;
    }
  }
  values.push(current.trim().replace(/^"|"$/g, ""));
  return values;
}

// Delimiter from the header line, as the server and the build: ',' unless only ';' or tabs separate the names.
function csvSeparator(header) {
  return [",", ";", "\t"].find((separator) => header.includes(separator)) || ",";
}

// Layouts: year, month[, day], value (other columns ignored), or exactly date (YYYY-MM-DD / YYYY-MM) and value.
function detectYearsFromCsv(text) {
  const lines = text.split(/\r?\n/).filter((line) => line.trim());
  if (lines.length < 2) throw new Error(t("csv_missing_year"));
  const separator = csvSeparator(lines[0].replace(/^\ufeff/, ""));
  const headers = parseCsvLine(lines[0].replace(/^\ufeff/, ""), separator).map((header) => header.trim().toLowerCase());
  const valueIndex = headers.indexOf("value");
  if (valueIndex === -1) throw new Error(t("csv_missing_value").replace("{columns}", headers.join(" | ").slice(0, 120)));
  const yearIndex = headers.indexOf("year");
  const monthIndex = headers.indexOf("month");
  const dateIndex = yearIndex === -1 || monthIndex === -1 ? headers.indexOf("date") : -1;
  if ((yearIndex === -1 || monthIndex === -1) && (dateIndex === -1 || headers.filter(Boolean).length !== 2)) {
    throw new Error(t("csv_missing_year"));
  }
  const years = [];
  let validRows = 0;
  lines.slice(1).forEach((line) => {
    const cells = parseCsvLine(line, separator);
    const rawRunoffValue = valueIndex >= 0 ? String(cells[valueIndex] || "").trim() : "";
    if (!rawRunoffValue) return;
    const runoffValue = Number(rawRunoffValue);
    if (!Number.isFinite(runoffValue)) return;
    let year = null;
    if (dateIndex >= 0) {
      const iso = /^(\d{4})-\d{1,2}(?:-\d{1,2})?$/.exec(String(cells[dateIndex] || "").trim());
      year = iso ? Number(iso[1]) : null;
    } else if (yearIndex >= 0 && cells[yearIndex]) {
      year = Number(cells[yearIndex]);
    }
    if (Number.isInteger(year) && year > 1800 && year < 2200) {
      years.push(year);
      validRows += 1;
    }
  });
  if (!years.length) throw new Error(t("err_runoff_no_values"));
  return {min: Math.min(...years), max: Math.max(...years), count: validRows};
}

function modelYearRange() {
  return {min: numberValue("startYear"), max: numberValue("endYear")};
}

// Years the chosen forcing covers (the model years with spin-up must lie inside; server: _forcing_year_limits).
// An uploaded forcing has no catalog years: it is checked against the model years when it is uploaded.
function forcingYearRange() {
  const options = ["precipitationSource", "temperatureSource"].map(id => el(id)?.selectedOptions?.[0]).filter(Boolean);
  return {
    min: Math.max(MODEL_YEAR_MIN, ...options.map(o => Number(o.dataset.firstYear || MODEL_YEAR_MIN))),
    max: Math.min(MODEL_YEAR_MAX, ...options.map(o => Number(o.dataset.lastYear || MODEL_YEAR_MAX)))
  };
}

// Years a runoff calibration period may use: inside the uploaded CSV and inside the forcing years, the
// same rule the server applies. The model years move to cover a period (extendModelYearsForPeriods).
function runoffAllowedYearRange() {
  if (!runoffCsvYearRange) return null;
  const forcing = forcingYearRange();
  return {
    min: Math.max(runoffCsvYearRange.min, forcing.min),
    max: Math.min(runoffCsvYearRange.max, forcing.max),
    csvMin: runoffCsvYearRange.min,
    csvMax: runoffCsvYearRange.max
  };
}

// True while the runoff period fields still hold the values filled in from the
// uploaded CSV; they then follow changes of the model years. Once the user edits
// them they are never changed silently: validation reports a bad period instead.
let runoffYearsAuto = true;

// The period a CSV fills in: its years inside the model output years. A CSV with no such year (moveModel,
// when it is chosen or the forcing changes): all its years inside the forcing years, after the spin-up
// years when it has later ones; the model years then move. Otherwise null: the fields stay as they are.
function runoffDefaultPeriod(range, moveModel) {
  const model = modelYearRange();
  const spinup = numberValue("spinupYears") || 0;
  const first = Math.max(range.min, model.min + spinup);
  const last = Math.min(range.max, model.max);
  if (first <= last) return [first, last];
  if (!moveModel) return null;
  return [Math.max(range.min, Math.min(range.max, forcingYearRange().min + spinup)), range.max];
}

// reset=true fills the runoff period fields with the default period;
// reset=false only updates the min/max hints and leaves the values alone.
function applyRunoffYearRange(reset = false, moveModel = false) {
  const range = runoffAllowedYearRange();
  if (!range) return null;
  if (range.min > range.max) {
    el("runoffRangeHint").textContent = `${range.csvMin}-${range.csvMax}`;
    // An uploaded CSV that is not needed (runoff groups off) must not block or alarm.
    if (runoffFileNeeded()) setMessage("runoffStatus", () => t("err_runoff_years_no_overlap"), "error");
    return null;
  }
  const period = reset ? runoffDefaultPeriod(range, moveModel) : null;
  for (const prefix of RUNOFF_PREFIXES) {
    ["StartYear", "EndYear"].forEach((suffix, index) => {
      const input = el(prefix + suffix);
      input.min = range.min;
      input.max = range.max;
      if (period) input.value = period[index];
    });
  }
  if (reset) runoffYearsAuto = true;
  el("runoffRangeHint").textContent = `${range.min}-${range.max}`;
  return range;
}

// A new CSV fills the periods, except entered (or restored) ones it can serve.
function setRunoffYearRange(range) {
  runoffCsvYearRange = range;
  const allowed = runoffAllowedYearRange();
  const keep = !runoffYearsAuto && RUNOFF_PREFIXES.filter(componentEnabled).every((prefix) => numberValue(prefix + "StartYear") >= allowed.min
    && numberValue(prefix + "EndYear") <= allowed.max);
  const applied = applyRunoffYearRange(!keep, true);
  if (applied) extendModelYearsForPeriods(RUNOFF_PREFIXES);
  return applied;
}

// Only a period inside its dataset moves the model years, not a typing error or a year being typed.
function periodInsideDataset(prefix, start, end) {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start > end) return false;
  if (prefix === "snow") return start >= MESSAGE_VALUES.snow_year_min && end <= MESSAGE_VALUES.snow_year_max;
  if (prefix === "gmb") {
    const [min, max] = gmbYearLimits();
    return end > start && start >= Number(min) && end <= Number(max);
  }
  const range = runoffAllowedYearRange();
  return Boolean(range) && start >= range.csvMin && end <= range.csvMax;
}

// A calibration period outside the output years moves the model years, inside the forcing years, with a note:
// the end year to the last period year (a GMB period excludes its end year), the start year to the first
// period year minus the spin-up. They never shrink, and years the user types do not move a period back.
function extendModelYearsForPeriods(prefixes) {
  if (!el("autoCalibration").checked) return false;
  const oldStart = numberValue("startYear"), oldEnd = numberValue("endYear");
  if (!Number.isInteger(oldStart) || !Number.isInteger(oldEnd) || oldStart <= 0 || oldEnd <= 0) return false;
  const periods = prefixes.filter(componentEnabled)
    .map((prefix) => ({prefix, start: numberValue(prefix + "StartYear"), end: numberValue(prefix + "EndYear")}))
    .filter(({prefix, start, end}) => periodInsideDataset(prefix, start, end));
  if (!periods.length) return false;
  const forcing = forcingYearRange();
  const first = Math.min(...periods.map((period) => period.start)) - (numberValue("spinupYears") || 0);
  const last = Math.max(...periods.map((period) => (period.prefix === "gmb" ? period.end - 1 : period.end)));
  const start = Math.min(oldStart, Math.max(first, forcing.min));
  const end = Math.max(oldEnd, Math.min(last, forcing.max));
  if (start === oldStart && end === oldEnd) return false;
  el("startYear").value = start;
  el("endYear").value = end;
  setMessage("modelYearsMovedNote", () => interpolate(t("model_years_moved_note"),
    {old_start: oldStart, old_end: oldEnd, start, end}), "ok");
  refreshRunoffRange();
  refreshObservationYearsForModelYears();
  updateModelYearsWarning();
  return true;
}

// showMessage: block the submission with a field error (focuses the field).
// live: only show the message under the form (used while the user edits).
// Neither changes the entered years; the checks run in the server's order so
// the browser shows the message the server would return.
function validateRunoffCalibrationYears(showMessage = true, live = false) {
  if (!el("autoCalibration").checked) return true;
  const fail = (field, text) => {
    if (live) {
      setMessage("jobError", () => fieldErrorText(field, text), "error");
      return false;
    }
    return showMessage ? showFieldError(field, text) : false;
  };
  const runoffPrefixes = RUNOFF_PREFIXES.filter(componentEnabled);
  const range = runoffPrefixes.length ? applyRunoffYearRange(false) : null;
  if (runoffPrefixes.length && !range) {
    return fail("runoff_file_name", () => t("err_runoff_years_no_overlap"));
  }
  const enabledPrefixes = ["runoff", "winterRunoff", "snow", "gmb"].filter(componentEnabled);
  for (const prefix of enabledPrefixes) {
    const start = numberValue(prefix + "StartYear");
    const end = numberValue(prefix + "EndYear");
    if (!Number.isFinite(start) || !Number.isFinite(end) || start > end) {
      return fail(PREFIX_FIELDS[prefix], () => t("err_calibration_years_order"));
    }
  }
  // The checks run in the server's order: inside the dataset first, then inside the model years.
  for (const prefix of runoffPrefixes) {
    const start = numberValue(prefix + "StartYear");
    const end = numberValue(prefix + "EndYear");
    if (start < range.csvMin || end > range.csvMax) {
      return fail(PREFIX_FIELDS[prefix], () => `${t("err_runoff_years_csv_range")} (${range.csvMin}-${range.csvMax})`);
    }
  }
  if (componentEnabled("snow") && (numberValue("snowStartYear") < MESSAGE_VALUES.snow_year_min ||
      numberValue("snowEndYear") > MESSAGE_VALUES.snow_year_max)) {
    return fail("snow_calibration_years", () => t("err_snow_years_range"));
  }
  if (componentEnabled("gmb") && ownGmbInventoryMismatch()) {
    return fail("glacier_outlines", () => t("own_gmb_inventory_mismatch"));
  }
  if (componentEnabled("gmb") && ownGmbPayload) {
    const start = numberValue("gmbStartYear"), end = numberValue("gmbEndYear");
    if (!ownGmbPayload.periods.some(([s, e]) => s >= start && e <= end)) {
      const name = ownGmbPayload.name;
      return fail("glacier_gmb_calibration_years", () => t("own_gmb_none_inside").replace("{name}", name));
    }
  } else if (componentEnabled("gmb") && gmbSource() === "barandun") {
    if (numberValue("gmbStartYear") < MESSAGE_VALUES.barandun_year_min ||
        numberValue("gmbEndYear") > MESSAGE_VALUES.barandun_year_max) {
      return fail("glacier_gmb_calibration_years", () => t("err_gmb_barandun_years_range"));
    }
  } else if (componentEnabled("gmb") && (numberValue("gmbStartYear") < MESSAGE_VALUES.gmb_year_min ||
      numberValue("gmbEndYear") > MESSAGE_VALUES.gmb_year_max)) {
    return fail("glacier_gmb_calibration_years", () => t("err_gmb_years_range"));
  } else if (componentEnabled("gmb") && !(numberValue("gmbEndYear") > numberValue("gmbStartYear"))) {
    return fail("glacier_gmb_calibration_years", () => t("err_gmb_years_no_period"));
  }
  // Every calibration period must lie in the output years after spin-up and
  // end by the model end year (the build refuses observations after ye).
  const outputStartYear = numberValue("startYear") + (numberValue("spinupYears") || 0);
  const modelEndYear = numberValue("endYear");
  for (const prefix of enabledPrefixes) {
    const field = PREFIX_FIELDS[prefix];
    if (numberValue(prefix + "StartYear") < outputStartYear) {
      return fail(field, () => interpolate(t("err_calibration_before_spinup"), {year: outputStartYear}));
    }
    // A GMB window "2000-2020" holds rates to 2019-12-31: it may end one year after the model end.
    const lastAllowedYear = prefix === "gmb" ? modelEndYear + 1 : modelEndYear;
    if (numberValue(prefix + "EndYear") > lastAllowedYear) {
      return fail(field, () => interpolate(t("err_calibration_after_model_end"), {year: lastAllowedYear}));
    }
  }
  if (componentEnabled("winterRunoff") && !parseWinterMonths(winterMonthsValue())) {
    return fail("winter_months", () => t("err_winter_months"));
  }
  return true;
}

async function handleRunoffFile(event) {
  const file = event.target.files && event.target.files[0];
  runoffFileReady = false;
  runoffFilePayload = null;
  runoffCsvYearRange = null;
  if (!file) {
    setMessage("runoffStatus", () => t("err_runoff_file_required"), "error");
    return;
  }
  if (file.size > MAX_RUNOFF_CSV_BYTES) {
    setMessage("runoffStatus", () => t("err_runoff_too_large"), "error");
    return;
  }
  try {
    const text = await file.text();
    const range = detectYearsFromCsv(text);
    const allowedRange = setRunoffYearRange(range);
    runoffFilePayload = {name: file.name, size: file.size, content: text};
    runoffFileReady = Boolean(allowedRange);
    if (allowedRange) {
      setMessage("runoffStatus", () => runoffCsvStatusText(range), "ok");
    }
  } catch (err) {
    runoffFileReady = false;
    runoffFilePayload = null;
    runoffCsvYearRange = null;
    setMessage("runoffStatus", err.message || t("csv_read_failed"), "error");
  }
}

function runoffCsvStatusText(range) {
  return `${t("csv_ok")}: ${range.min}-${range.max}; ${interpolate(t("csv_rows"), {count: range.count.toLocaleString()})}`;
}

// Periods still at their CSV defaults follow the model years; periods the
// user entered stay as entered.
function refreshRunoffRange(moveModel = false) {
  if (!runoffCsvYearRange) return null;
  const range = applyRunoffYearRange(runoffYearsAuto, moveModel);
  runoffFileReady = Boolean(range && runoffFilePayload);
  if (!range) return null;
  const csvRange = runoffCsvYearRange;
  setMessage("runoffStatus", () => runoffCsvStatusText(csvRange), "ok");
  return range;
}

function refreshRunoffRangeForModelYears() {
  refreshRunoffRange();
}

// Another forcing changes the years a CSV can serve; periods at their defaults move the model years again.
function refreshRunoffRangeForForcing() {
  const auto = runoffYearsAuto;
  if (refreshRunoffRange(true) && auto) extendModelYearsForPeriods(RUNOFF_PREFIXES);
}

// Snow-cover and GMB periods still at their defaults follow the output years
// (start year + spin-up years to end year) within the dataset years, like the
// runoff periods of an uploaded CSV; periods the user entered stay as entered
// (observationYearsAuto). The GMB end year is exclusive: it follows the model
// end year + 1, so the last model year is in the period.
function updateModelYearsWarning() {
  const start = numberValue("startYear"), end = numberValue("endYear");
  const years = end - start + 1;
  const short = Number.isInteger(start) && Number.isInteger(end) && years > 0 && years < MODEL_YEARS_RECOMMENDED;
  setMessage("modelYearsWarning", short
    ? () => interpolate(t("model_years_short_warning"), {years, start, end, min_years: MODEL_YEARS_RECOMMENDED})
    : "", short ? "error" : "");
}

function refreshObservationYearsForModelYears() {
  const first = numberValue("startYear") + numberValue("spinupYears");
  const last = numberValue("endYear");
  if (!Number.isInteger(first) || !Number.isInteger(last)) return;
  for (const prefix of ["snow", "gmb"]) {
    if (!observationYearsAuto[prefix]) continue;
    const [min, max] = prefix === "gmb" ? gmbYearLimits()
      : [MESSAGE_VALUES[`${prefix}_year_min`], MESSAGE_VALUES[`${prefix}_year_max`]];
    const start = Math.max(first, Number(min));
    const end = Math.min(prefix === "gmb" ? last + 1 : last, Number(max));
    if (prefix === "gmb" ? start >= end : start > end) continue;  // no overlap: validation names the field
    el(prefix + "StartYear").value = start;
    el(prefix + "EndYear").value = end;
  }
  updateGmbPeriodsNote();
}

function updateCalibrationToggle() {
  const enabled = el("autoCalibration").checked;
  el("calibrationPanel").classList.toggle("hidden", !enabled);
  document.querySelector(".switch-row").classList.toggle("active", enabled);
  if (enabled && runoffFileNeeded() && !runoffFileReady) {
    setMessage("runoffStatus", () => t("err_runoff_file_required"), "error");
  } else if (!enabled || (!runoffFileNeeded() && !runoffFileReady)) {
    setMessage("runoffStatus", "");
  }
}

function updateJobNameNote() {
  const atLimit = value("jobName").length >= Number(el("jobName").maxLength);
  setMessage("jobNameNote", atLimit ? () => t("job_name_cut_note") : "");
}

function bindEvents() {
  for (const id of ["workspaceView", "advancedOptionsModal"]) {
    el(id).addEventListener("input", noteJobFormInput);
    el(id).addEventListener("change", noteJobFormInput);
  }
  window.addEventListener("beforeunload", (event) => {
    if (!leavingLosesInput()) return;
    event.preventDefault();
    event.returnValue = "";
  });
  document.querySelectorAll("[data-language]").forEach((button) => {
    button.addEventListener("click", () => {
      language = button.dataset.language;
      localStorage.setItem("hydro2go_language", language);
      renderTexts();
      el("precipitationSource")?.dispatchEvent(new Event("change"));
      el("temperatureSource")?.dispatchEvent(new Event("change"));
      if (boundaryReviewJob) fillBoundarySummary(boundaryReviewJob);
      loadJobs();
    });
  });
  document.querySelectorAll(".nav-button[data-view]").forEach((button) => {
    button.addEventListener("click", () => {
      const nextView = button.dataset.view;
      if (nextView === "guide" && activeView === "guide") {
        setGuideSidebarExpanded(!isGuideSidebarExpanded());
        return;
      }
      setView(nextView);
    });
  });
  document.querySelectorAll("[data-auth-tab]").forEach((button) => {
    button.addEventListener("click", () => setAuthTab(button.dataset.authTab));
  });
  el("emailAuthToggleBtn").addEventListener("click", () => setEmailAuthExpanded(true));
  el("openAuthBtn").addEventListener("click", () => openAuthModal("login"));
  el("closeAuthBtn").addEventListener("click", () => closeAuthModal());
  el("closeBoundaryBtn").addEventListener("click", requestCloseBoundaryReview);
  el("boundaryReviewModal").addEventListener("click", (event) => {
    if (event.target === el("boundaryReviewModal")) requestCloseBoundaryReview();
  });
  el("loginForm").addEventListener("submit", (event) => { event.preventDefault(); login(); });
  el("registerForm").addEventListener("submit", (event) => {
    event.preventDefault();
    if (registrationEmailSent) verifyEmail(); else register();
  });
  el("registerBtn").addEventListener("click", (event) => { event.preventDefault(); register(); });
  el("resetRequestForm").addEventListener("submit", (event) => { event.preventDefault(); requestPasswordReset(); });
  el("resetPasswordForm").addEventListener("submit", (event) => { event.preventDefault(); resetPassword(); });
  el("changePasswordForm").addEventListener("submit", (event) => { event.preventDefault(); changePassword(); });
  el("forgotPasswordBtn").addEventListener("click", openRecovery);
  el("changePasswordRecoveryBtn").addEventListener("click", openRecovery);
  el("backToLoginBtn").addEventListener("click", () => { clearAuthSecrets(); setAuthTab("login"); });
  el("openChangePasswordBtn").addEventListener("click", () => openAuthModal("change"));
  el("authModal").addEventListener("keydown", authModalKeydown);
  el("authTabs").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) || authBusy) return;
    event.preventDefault();
    const mode = event.key === "Home" ? "login" : event.key === "End" ? "register" : authMode === "login" ? "register" : "login";
    setAuthTab(mode, false);
    el(mode === "login" ? "authLoginTab" : "authRegisterTab").focus();
  });
  el("authModal").querySelectorAll("input").forEach((input) => input.addEventListener("input", () => {
    input.removeAttribute("aria-invalid");
    setMessage("authResult", "");
    updatePasswordHints();
  }));
  document.querySelectorAll("[data-password-toggle]").forEach((button) => button.addEventListener("click", () => {
    const input = el(button.dataset.passwordToggle);
    input.type = input.type === "password" ? "text" : "password";
    updatePasswordHints();
  }));
  ["registerEmail", "registerPassword", "displayName"].forEach((id) => {
    el(id).addEventListener("input", () => {
      registrationEmailSent = "";
      el("verificationCode").value = "";
      el("verificationCode").disabled = true;
      el("registrationCodeStep").classList.add("hidden");
      setMessage("verificationSendStatus", "");
    });
  });
  el("resetEmail").addEventListener("input", invalidateRecovery);
  el("logoutBtn").addEventListener("click", logout);
  el("submitJobBtn").addEventListener("click", submitJob);
  if (el("dataSourceToggle")) {
    el("dataSourceToggle").addEventListener("click", (event) => {
      event.stopPropagation();
      const drawer = el("dataSourceDrawer");
      setDataSourcePanelOpen(!(drawer && drawer.classList.contains("open")));
    });
  }
  if (el("dataSourceClose")) {
    el("dataSourceClose").addEventListener("click", (event) => {
      event.stopPropagation();
      setDataSourcePanelOpen(false);
    });
  }
  setDataSourcePanelOpen(true);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setDataSourcePanelOpen(false);
  });
  el("queueOverlayCloseBtn").addEventListener("click", hideQueueOverlay);
  el("confirmBoundaryBtn").addEventListener("click", () => confirmBoundary());
  el("downloadReviewBoundary").addEventListener("click", (event) => {
    event.preventDefault();
    if (boundaryReviewJob) downloadBoundaryArchive(boundaryReviewJob.id);
  });
  el("uploadBoundaryBtn").addEventListener("click", uploadReplacementBoundary);
  el("editBoundaryOnMapBtn").addEventListener("click", startBoundaryEdit);
  el("boundaryEditUndoBtn").addEventListener("click", undoBoundaryEdit);
  el("boundaryEditDiscardBtn").addEventListener("click", discardBoundaryEdit);
  el("boundaryEditExitBtn").addEventListener("click", exitBoundaryEdit);
  el("boundaryEditSaveBtn").addEventListener("click", saveBoundaryEdit);
  document.addEventListener("keydown", onBoundaryEditKey);
  DATA_UPLOAD_KINDS.forEach(({select}) => el(select)?.addEventListener("change", updateDataUploadRows));
  updateDataUploadRows();
  el("editBoundaryBtn").addEventListener("click", returnToEditBoundary);
  el("refreshBtn").addEventListener("click", () => loadJobs("jobsList", false));
  el("adminRefreshBtn").addEventListener("click", () => {
    loadAdminData();
  });
  el("adminStatusFilter").addEventListener("change", () => {
    adminStatusFilter = el("adminStatusFilter").value;
    renderJobs(adminJobsCache, "adminList", true);
  });
  el("adminSearchInput").addEventListener("input", () => {
    adminSearchText = el("adminSearchInput").value.trim().toLowerCase();
    renderJobs(adminJobsCache, "adminList", true);
  });
  el("adminDeleteSelectedBtn").addEventListener("click", () => deleteAdminJobs());
  el("adminCleanupLocalBtn").addEventListener("click", () => cleanupSelectedFiles("local"));
  el("adminCleanupRemoteBtn").addEventListener("click", () => cleanupSelectedFiles("remote"));
  el("adminCleanupGeneratedExpiredBtn").addEventListener("click", () => cleanupGeneratedFiles("expired"));
  el("adminCleanupGeneratedAllBtn").addEventListener("click", () => cleanupGeneratedFiles("all"));
  el("adminCleanupCachesBtn").addEventListener("click", cleanupCaches);
  el("adminSelectAll").addEventListener("change", () => {
    const checked = el("adminSelectAll").checked;
    document.querySelectorAll("#adminList .admin-job-checkbox:not(:disabled)").forEach((checkbox) => {
      checkbox.checked = checked;
    });
    updateAdminSelectionState();
  });
  el("maintenanceToggleBtn").addEventListener("click", toggleMaintenance);
  el("workerLimitsSaveBtn").addEventListener("click", saveWorkerLimits);
  el("closeAdminJobModalBtn").addEventListener("click", () => el("adminJobModal").classList.add("hidden"));
  el("adminJobModal").addEventListener("click", (event) => {
    if (event.target === el("adminJobModal")) el("adminJobModal").classList.add("hidden");
  });
  const resizeConstraintMap = () => requestAnimationFrame(() => {
    if (inputMap) inputMap.invalidateSize();
  });
  el("openAdvancedOptionsBtn").addEventListener("click", openAdvancedOptions);
  el("closeAdvancedOptionsBtn").addEventListener("click", closeAdvancedOptions);
  el("advancedOptionsModal").addEventListener("click", (event) => {
    if (event.target === el("advancedOptionsModal")) closeAdvancedOptions();
  });
  el("advancedOptionsModal").addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAdvancedOptions();
  });
  el("doneAdvancedOptionsBtn").addEventListener("click", () => {
    try { delineationPayload(); parameterOverridesPayload(); lapseRatePayload(); glacierFreezePayload(); scfValidFractionPayload(); } catch (err) {
      setMessage("advancedOptionsError", err.message, "error");
      return;
    }
    closeAdvancedOptions();
    updateAdvancedOptionsStatus();
    resizeConstraintMap();
  });
  // Restore defaults of the open tab only.
  el("resetAdvancedOptionsBtn").addEventListener("click", () => {
    if (!el("parameterAdvanced").classList.contains("hidden")) {
      restoreParameterOverrides({});
      el("uploadElevationCorrection").value = "on";
      el("prcpResampleMeth").value = "nearest";
      el("temResampleMeth").value = "bilinear";
      el("tLapseRatePer100m").value = "";
      updateLapseRateState();
    } else if (!el("glacierAdvanced").classList.contains("hidden")) {
      el("glacierAreaMethod").value = "delta_h";
      el("glacierFreezeUntilYear").value = "";
      el("scfMinValidFraction").value = "";
    } else {
      ["requiredUpstreamPoints", "excludedUpstreamPoints", "upstreamPointSnapRadius", "outletSearchRadius",
        "targetGlacierId", "targetGlacierFraction", "glacierOutletSearchRadius"].forEach((id) => { el(id).value = ""; });
      restoredDelineationExtras = {};
      el("smallBasinDelineation").value = "merit";
      el("delineationMode").value = "gauge";
      el("delineationMode").dispatchEvent(new Event("change"));
    }
    setMessage("advancedOptionsError", "");
    updateAdvancedOptionsStatus();
  });
  document.querySelectorAll("[data-advanced-tab]").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll("[data-advanced-tab]").forEach((other) => {
        const active = other === tab;
        other.setAttribute("aria-selected", String(active));
        el(other.dataset.advancedTab).classList.toggle("hidden", !active);
      });
    });
  });
  el("smallBasinDelineation").addEventListener("change", updateAdvancedOptionsStatus);
  el("glacierAreaMethod").addEventListener("change", updateAdvancedOptionsStatus);
  for (const id of ["glacierFreezeUntilYear", "scfMinValidFraction"]) {
    el(id).addEventListener("input", () => { setMessage("advancedOptionsError", ""); updateAdvancedOptionsStatus(); });
  }
  for (const id of ["glacierOutlines", "iceThickness"]) {
    el(id).addEventListener("change", updateGlacierSources);
  }
  el("uploadElevationCorrection").addEventListener("change", () => { updateLapseRateState(); updateAdvancedOptionsStatus(); });
  el("temperatureSource")?.addEventListener("change", () => { updateLapseRateState(); updateAdvancedOptionsStatus(); });
  el("prcpResampleMeth").addEventListener("change", updateAdvancedOptionsStatus);
  el("temResampleMeth").addEventListener("change", updateAdvancedOptionsStatus);
  el("tLapseRatePer100m").addEventListener("input", () => { setMessage("advancedOptionsError", ""); updateAdvancedOptionsStatus(); });
  el("parameterTable").addEventListener("input", event => {
    if (event.target.dataset && event.target.dataset.field === "calibrate") applyTickedParameterDefaults(event.target);
    markChangedParameterRows();
    setMessage("advancedOptionsError", "");
  });
  el("jobName").addEventListener("input", updateJobNameNote);
  el("resolution").addEventListener("change", () => {
    delete restoredDelineationExtras.delineation_resolution_m;
  });
  el("delineationMode").addEventListener("change", () => {
    el("delineationGlacierFields").classList.toggle("hidden", value("delineationMode") !== "glacier_target");
    el("delineationPointFields").classList.toggle("hidden", value("delineationMode") !== "upstream_points");
    const active = value("delineationMode") === "upstream_points";
    el("constraintMapTools").classList.toggle("hidden", !active);
    if (!active) el("constraintMapRole").value = "outlet";
    el("undoConstraintPoint").disabled = value("constraintMapRole") === "outlet";
    syncConstraintPointMarkers();
    syncGlacierPicker();
    updateAdvancedOptionsStatus();
    resizeConstraintMap();
  });
  el("pickGlacierOnMapBtn").addEventListener("click", () => {
    closeAdvancedOptions();
    ensureInputMap();
    resizeConstraintMap();
    el("outletMap").scrollIntoView?.({block: "center", behavior: "smooth"});
    setGlacierPickMode(true, {fromDialog: true});
  });
  el("glacierPickToggle").addEventListener("click", () => setGlacierPickMode(!glacierPicker.pickMode));
  el("targetGlacierId").addEventListener("input", () => { restyleGlacierOutlines(); updateGlacierPickerUi(); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && glacierPicker.pickMode && el("advancedOptionsModal").classList.contains("hidden")) {
      setGlacierPickMode(false);
    }
  });
  el("constraintMapRole").addEventListener("change", () => {
    el("undoConstraintPoint").disabled = value("constraintMapRole") === "outlet";
  });
  el("undoConstraintPoint").addEventListener("click", () => editConstraintMapPoint(null, null, true));
  ["requiredUpstreamPoints", "excludedUpstreamPoints"].forEach((id) => {
    el(id).addEventListener("input", syncConstraintPointMarkers);
  });
  ["longitude", "latitude"].forEach((id) => {
    el(id).addEventListener("input", () => updateOutletMarker(false));
    el(id).addEventListener("change", () => updateOutletMarker(true));
  });
  ["startYear", "endYear", "spinupYears"].forEach((id) => {
    el(id).addEventListener("input", () => {
      setMessage("jobError", "");
      setMessage("modelYearsMovedNote", "");
      refreshRunoffRangeForModelYears();
      refreshObservationYearsForModelYears();
      updateModelYearsWarning();
    });
    el(id).addEventListener("change", () => {
      setMessage("jobError", "");
      refreshRunoffRangeForModelYears();
      if (runoffCsvYearRange) validateRunoffCalibrationYears(false, true);
    });
  });
  ["runoffStartYear", "runoffEndYear", "winterRunoffStartYear", "winterRunoffEndYear"].forEach((id) => {
    el(id).addEventListener("input", () => {
      runoffYearsAuto = false;
      setMessage("jobError", "");
      validateRunoffCalibrationYears(false);
    });
    // When the edit is committed the model years move to cover the period; say what is
    // still wrong instead of changing the value.
    el(id).addEventListener("change", () => {
      setMessage("jobError", "");
      extendModelYearsForPeriods([id.replace(/(Start|End)Year$/, "")]);
      validateRunoffCalibrationYears(false, true);
    });
  });
  // Periods still at their snow/GMB defaults follow the model years and never move them.
  const enteredPeriods = (prefixes) => prefixes.filter((prefix) => !observationYearsAuto[prefix]);
  el("autoCalibration").addEventListener("change", () => {
    updateCalibrationToggle();
    extendModelYearsForPeriods(enteredPeriods(["runoff", "winterRunoff", "snow", "gmb"]));
  });
  CALIBRATION_COMPONENTS.forEach((c) => el(c.id).addEventListener("change", () => {
    updateCalibrationComponentToggles();
    extendModelYearsForPeriods(enteredPeriods([c.prefix]));
  }));
  updateCalibrationComponentToggles();
  ["gmbStartYear", "gmbEndYear"].forEach((id) => el(id).addEventListener("input", updateGmbPeriodsNote));
  el("gmbSource").addEventListener("change", () => {
    applyGmbYearLimits();
    refreshObservationYearsForModelYears();
    if (value("gmbSource") === "barandun") openBarandunMap();
  });
  el("barandunMapBtn").addEventListener("click", openBarandunMap);
  el("closeBarandunMapBtn").addEventListener("click", closeBarandunMap);
  el("barandunMapModal").addEventListener("click", (event) => {
    if (event.target === el("barandunMapModal")) closeBarandunMap();
  });
  el("barandunMapModal").addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeBarandunMap();
  });
  ["longitude", "latitude"].forEach((id) => el(id).addEventListener("input", updateGmbPeriodsNote));
  for (const prefix of ["snow", "gmb"]) {
    ["StartYear", "EndYear"].forEach((suffix) => el(prefix + suffix).addEventListener("input", () => {
      observationYearsAuto[prefix] = false;
    }));
    ["StartYear", "EndYear"].forEach((suffix) => el(prefix + suffix).addEventListener("change", () => {
      setMessage("jobError", "");
      extendModelYearsForPeriods([prefix]);
      updateGmbPeriodsNote();
    }));
  }
  updateGmbPeriodsNote();
  document.querySelectorAll('input[name="calibrationRunTarget"]').forEach((input) => {
    input.addEventListener("change", () => setMessage("jobError", ""));
  });
  document.querySelectorAll(".help-button").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      const popover = button.parentElement && button.parentElement.querySelector(".help-popover");
      if (!popover) return;
      const wasHidden = popover.classList.contains("hidden");
      closeHelpPopovers(popover);
      popover.classList.toggle("hidden", !wasHidden);
      if (wasHidden) positionHelpPopover(button, popover);
    });
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".help-wrap")) closeHelpPopovers();
  });
  el("runoffFile").addEventListener("change", handleRunoffFile);
  el("ownGmbFile").addEventListener("change", async (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    try {
      if (file.size > 200 * 1024) throw new Error(t("own_gmb_too_large"));
      setOwnGmb(parseOwnGmbTable(file.name, await file.text()));
    } catch (err) {
      setOwnGmb(null);
      setMessage("ownGmbStatus", err.message, "error");
    }
  });
  el("clearOwnGmbBtn").addEventListener("click", () => {
    el("ownGmbFile").value = "";
    setOwnGmb(null);
  });
}

bindEvents();
renderTexts();
updateCalibrationToggle();
loadAuthConfig();
enterApp("workspace", false);
loadMe().then(applyInitialRoute);

window.setInterval(() => {
  if (isBusy) return;
  if (activeView === "tasks" && sessionToken) loadJobs("jobsList", false);
  if (activeView === "admin" && isAdminUser()) loadAdminData();
}, 30000);

// Catalog is shared with backend validation and CLI source resolution.
async function loadPrecipitationSources() {
  const select = el("precipitationSource");
  if (!select) return;
  try {
    const response = await fetch("/api/precipitation-sources");
    if (!response.ok) throw new Error("Could not load precipitation sources");
    const {sources} = await response.json();
    select.replaceChildren(...sources.map(source => {
      const option = document.createElement("option");
      option.value = source.key;
      option.dataset.firstYear = source.model_first_year || source.first_year;
      option.dataset.lastYear = source.last_year;
      const resolution = source.resolution.split("→").pop().trim();
      option.textContent = `${source.label} · ${resolution} · ${source.model_first_year || source.first_year}–${source.last_year}`;
      option.title = option.textContent;
      return option;
    }), uploadSourceOption());
    const update = () => {
      updateForcingYearBounds();
      const note = el("precipitationNote");
      if (note) {
        note.hidden = !["imerg_v07", "gsmap_v8"].includes(select.value);
        note.textContent = note.hidden ? "" : t("satellite_precipitation_warning");
      }
    };
    select.addEventListener("change", update);
    update();
  } catch (error) {
    setMessage("jobError", error.message, "error");
  }
}
loadPrecipitationSources();

async function loadModelParameters() {
  try {
    const response = await fetch("/api/model-parameters");
    if (!response.ok) throw new Error(response.statusText);
    modelParameterDefaults = (await response.json()).parameters || [];
    renderParameterTable(pendingParameterOverrides);
  } catch (err) {
    setMessage("advancedOptionsError", () => t("parameter_table_unavailable"), "error");
  }
  updateAdvancedOptionsStatus();
}
loadModelParameters();

function updateForcingYearBounds() {
  const {min, max} = forcingYearRange();
  if (el("startYear")) { el("startYear").min = min; el("startYear").max = max; }
  if (el("endYear")) { el("endYear").min = min; el("endYear").max = max; }
  refreshRunoffRangeForForcing();
}
// "Upload my own data" at the end of a built-in source list (checked when uploaded).
function uploadSourceOption() {
  const option = document.createElement("option");
  option.value = "upload";
  option.dataset.i18n = "data_source_upload_option";
  option.textContent = t("data_source_upload_option");
  return option;
}

async function loadTemperatureSources() {
  const select = el("temperatureSource");
  if (!select) return;
  try {
    const response = await fetch("/api/temperature-sources");
    if (!response.ok) throw new Error("Could not load temperature sources");
    const {sources} = await response.json();
    select.replaceChildren(...sources.map(source => {
      const option = document.createElement("option");
      option.value = source.key;
      option.dataset.firstYear = source.model_first_year || source.first_year;
      option.dataset.lastYear = source.last_year;
      option.dataset.label = source.label;
      option.dataset.resolution = source.resolution;
      const label = source.key === "modis_lst" ? t("modis_surface_label") : source.label;
      option.textContent = `${label} · ${source.resolution} · ${source.model_first_year || source.first_year}–${source.last_year}`;
      option.title = source.uncertainty || option.textContent;
      return option;
    }), uploadSourceOption());
    const update = () => {
      const modis = Array.from(select.options).find(option => option.value === "modis_lst");
      if (modis) modis.textContent = `${t("modis_surface_label")} · ${modis.dataset.resolution} · ${modis.dataset.firstYear}–${modis.dataset.lastYear}`;
      updateForcingYearBounds();
      const note = el("temperatureUncertainty");
      if (note) {
        const noteKey = {modis_lst: "modis_temperature_uncertainty", chirts_daily: "chirts_temperature_warning"}[select.value];
        note.hidden = !noteKey;
        note.textContent = noteKey ? t(noteKey) : "";
      }
    };
    select.addEventListener("change", update);
    update();
  } catch (error) {
    setMessage("jobError", error.message, "error");
  }
}
loadTemperatureSources();

// The SoilGrids + Saxton & Rawls note (33 kPa field capacity, gravel correction) and the
// gravel-correction switch are shown only for that product.
function updateSoilSourceNote() {
  const hidden = value("soilSource") !== "soilgrids_sr2006";
  for (const id of ["soilSourceNote", "soilGravelOption"]) {
    if (el(id)) el(id).hidden = hidden;
  }
}
el("soilSource")?.addEventListener("change", updateSoilSourceNote);
updateSoilSourceNote();
