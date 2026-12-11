# Forcing products

`catalog.py` (precipitation) and `temperature_catalog.py` (temperature) list the products that the build
and the website offer. ERA5-Land from the local database is the default for both. Precipitation and
temperature are selected independently.

## Select a product

In `hydromodel_config.py`:

```python
PREPROCESS_CFG_OVERRIDES = {"Database": {"prcp_file": "gee:chirps_v3_rnl", "tem_file": "gee:gldas_21"}}
GEE_PROJECT = "your-earth-engine-project"
```

or in a preprocess configuration:

```ini
[Database]
prcp_file = gee:chirps_v3_rnl
tem_file = gee:gldas_21

[Forcing]
gee_project = your-earth-engine-project
gee_precip_workers = 8
```

Display names (e.g. `GPM IMERG V07`) are accepted too; an unknown `gee:` name is an error. `tem_file`
selects Tmean, Tmin and Tmax together. Earth Engine credentials come from the build settings or from
`HYDRO2GO_GEE_PROJECT`, `HYDRO2GO_GEE_SERVICE_ACCOUNT` and `HYDRO2GO_GEE_PRIVATE_KEY_FILE`; the download
never opens an interactive login.

## Precipitation

| Key | Earth Engine collection | Band | Grid | Daily total |
| --- | --- | --- | --- | --- |
| `imerg_v07` | `NASA/GPM_L3/IMERG_V07` | `precipitation` | 0.1° | 48 half-hour rates × 0.5 h |
| `chirps_v3_rnl` | `UCSB-CHC/CHIRPS/V3/DAILY_RNL` | `precipitation` | 0.05° | daily mm/day |
| `chirps_v3_sat` | `UCSB-CHC/CHIRPS/V3/DAILY_SAT` | `precipitation` | 0.05° | daily mm/day |
| `persiann_cdr` | `NOAA/PERSIANN-CDR` | `precipitation` | 0.25° | daily mm/day |
| `gldas_21` | `NASA/GLDAS/V021/NOAH/G025/T3H` | `Rainf_f_tavg` | 0.25° | 8 three-hour rates × 10,800 s |
| `gsmap_v8` | `JAXA/GPM_L3/GSMaP/v8/operational` | `hourlyPrecipRateGC` | 0.1° | 24 hourly rates × 1 h |
| `cfsv2` | `NOAA/CFSV2/FOR6H_HARMONIZED` | `Precipitation_rate_surface_6_Hour_Average` | fixed CFSR lattice, ~0.31° | 4 six-hour rates × 21,600 s |
| `chelsa_prec_v21` | local database (CHELSA v2.1 daily, 1941–2024) | `prec` | 30 arcsec | daily mm/day |

Subdaily rates are summed over UTC days (GLDAS time stamps mark interval ends). Daily products keep the
day definition of their provider. CHELSA is the uncorrected `prec` variable, read from
`<database>/Forcing/CHELSA_prec/1941-2024_CHELSA_prec_Daily_Prcp.nc` (`HYDRO2GO_CHELSA_DIR` selects
another folder).

Pixels are placed by the affine transform of the asset. Nearest resampling of precipitation uses the
exact inverse transform of the model cell centres. The reference elevation of a product is SRTM
(`CGIAR/SRTM90_V4`) averaged onto its grid and resampled like the precipitation; the precipitation
gradient acts on model DEM minus this reference.

## Temperature

| Key | Earth Engine collection | Complete years | Grid | Daily values |
| --- | --- | --- | --- | --- |
| `gldas_21` | `NASA/GLDAS/V021/NOAH/G025/T3H` | 2001– | 0.25° | mean/min/max of eight 3-hour samples of `Tair_f_inst` |
| `cfsv2` | `NOAA/CFSV2/FOR6H_HARMONIZED` | 1979– | fixed 0.31° lattice | mean of four 6-hour samples; extrema of the four 6-hour intervals |
| `chirts_daily` | `UCSB-CHG/CHIRTS/DAILY` | 1983–2016 | 0.05° | daily Tmin/Tmax; Tmean = (Tmin + Tmax) / 2 |
| `modis_lst` | `MODIS/061/MOD11A1` | 2001– | ~1 km | Terra day/night land surface temperature |

MODIS gives land surface temperature, not 2-m air temperature: both day and night retrievals must exist
with good quality (QC bits 0–1 ≤ 1, bits 2–3 = 0, LST error ≤ 2 K); Tmean is their midpoint and Tmin/Tmax
the ordered pair. Temperature is resampled with `[Forcing] tem_resample_meth` (bilinear by default); the
lapse-rate correction is applied by the model.

## Gaps

Only short gaps of the same product are filled, linearly in time and never across a year boundary:
at most 7 missing days per cell and year (7 consecutive days at most), and for subdaily products at most
1 % of the time steps of a year in runs of at most 12 h. Every requested year, spin-up included, is
checked before the download, and a missing or invalid value on an active model cell stops the build
with date, row and column. Years are never skipped. `availability_snapshot.json` lists, for the website,
the years with complete, repairable and unavailable time stamps.

## Cache and provenance

Downloads are cached and shared by all model resolutions: `HYDRO2GO_PRECIP_CACHE` (default
`HYDRO2GO_DATA_DIR/gee_precipitation` or `cachefolder/gee_precipitation`), `HYDRO2GO_TEMPERATURE_CACHE`
(default `gee_temperature` next to it) and `HYDRO2GO_SOIL_CACHE` (SoilGrids soil maps, `soilgrids_soil`).
Recent or provisional years expire daily; `HYDRO2GO_PRECIP_REFRESH=1` and
`HYDRO2GO_TEMPERATURE_REFRESH=1` force a new download. The model records the product, source inventory,
grids, filled gaps and SRTM reference in `input/forcing/precipitation_source.json` and
`input/forcing/temperature_source.json`.

The precipitation history (`precip_history.csv`) covers the `forcing_cut` years only; extend
`forcing_cut` to earlier years when the groundwater initialisation needs a longer history.
