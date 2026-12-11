# Hydro2Go

Hydro2Go is an online platform for teaching and applying hydrological modeling in Central Asia.
From a river outlet it delineates the catchment, prepares the model inputs from global datasets or
user uploads, builds a SPHY model with snow, glacier and groundwater processes, and calibrates it
with PEST++ GLM against discharge, MODIS snow-cover fraction and glacier mass balance. This
repository holds the build pipeline, the model, the calibration tools, the website
(https://hydro2go.org) and the teaching notebooks.

## Install

```bash
conda env create -f environment.yml
conda activate hydro2go
```

The build reads the input database (`TP_database_hydro2go`, see
[Required data](docs/reference.md#required-data-tp_database_hydro2go)) and Google Earth Engine
([setup](docs/reference.md#google-earth-engine-setup)). Download the database (about 130 GB) from
[this link](https://www.dropbox.com/scl/fo/elej4bssc53587b10e950/ANNzdga5TtPYjzpJCE1NLqo?rlkey=mjzbz14moyu27swz7rr7ss3gz&dl=0) and put it in the repository root as `TP_database_hydro2go/` (or set `HYDRO2GO_TP_DATABASE_DIR` to its path).

## Configure

Edit [hydromodel_config.py](hydromodel_config.py):

| Setting | Value |
| --- | --- |
| `OUTLETS_CSV` | Outlet table, CSV or Excel ([template](mother_template/preprocess/outlets_template.csv), [columns](docs/outlet-table.md)) |
| `OUTPUT_DIR` | Folder for boundaries, observations and models |
| `SPHY_GLOBAL_DATABASE_DIR` | Root of the input database |
| `GEE_PROJECT` | Google Earth Engine project ID |
| `GEE_SERVICE_ACCOUNT`, `GEE_PRIVATE_KEY_FILE` | Service account; blank = personal login (`earthengine authenticate --auth_mode=localhost`) |

All other settings: [Configuration](docs/reference.md#configuration).

## Build

```bash
python build_hydromodel.py                    # hydromodel_config.py
python build_hydromodel.py my_config.py       # settings that differ from hydromodel_config.py
python build_hydromodel.py --boundary-only    # basin boundaries only
```

Each outlet with `prepare_sphy_observations = yes` gets observations and a model in
`<OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/`.

## Run the model

```bash
cd <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/Runmodel
bash run_model-linux.sh          # Linux and macOS
```

## Calibrate locally (PEST++ GLM)

```bash
cd <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/Runmodel/Run_calibration
PEST_SUBMIT_BACKEND=local PEST_AGENTS_NUM=6 bash run_calibration-linux.sh
```

The same script runs on Linux and macOS and submits to Slurm where `sbatch` exists. Smart Tune, the
default calibration path, adds weighting rounds until the targets are met
([Smart Tune](docs/smart_tune_adaptive.md)). A full calibration takes hours: one model run of a 5 km
model takes 1.2–2.1 min on a laptop, and there is no short test calibration on Linux or macOS.
`bash clean-linux.sh` (`clean-macos.sh`) stops a running local calibration and resets the folder; it
lists the files and asks for `yes` first.

## Rank runs and use the calibrated parameters

From the repository root:

```bash
python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>
```

prints the best run per observation and the likely overall best runs. `--write-config` writes the
model configuration of the likely best run (`--write-config 2`: the second, `--write-config run628`:
run 628) to `Runmodel/standard_global_run<run>.cfg`; run the model with it from `Runmodel/`:

```bash
python src/rank_calibration_runs.py <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin> --write-config
cd <OUTPUT_DIR>/HydroModel_IsolatedBasins/<basin>/Runmodel
bash run_model-linux.sh standard_global_run<run>.cfg
```

Smart Tune also writes the configuration of its selected run to
`Run_calibration/smart_tune_final_config.cfg`.

See [After the build](docs/reference.md#after-the-build-test-run-calibration-ranking-calibrated-run).

## Website

[website/README.md](website/README.md)

## Teaching

Five course notebooks (`teaching/notebooks/`) come with every model package downloaded from the website; menu 3 of the package launcher opens them. Lecture slides are in `teaching/theory/`. See [teaching/README.md](teaching/README.md).

## Documentation

- [Reference](docs/reference.md): settings, data, observations, outputs, calibration
- [Outlet table](docs/outlet-table.md)
- [Model assumptions](docs/model_assumptions.md)
- [Smart Tune](docs/smart_tune_adaptive.md)
- [Forcing products](hydroforcing/README.md)

## License

GPL-3.0-or-later ([LICENSE](LICENSE)). The model is based on SPHY by FutureWater (GPL-3.0-or-later).
Bundled third-party code and programs: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
