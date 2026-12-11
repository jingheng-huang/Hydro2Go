# Hydro2Go website

The website builds SPHY models for basins in Central Asia. A user picks an outlet
on the map, checks the delineated basin boundary and downloads a ready-to-run
model package for Windows, macOS or Linux. With automatic calibration switched
on, the package also contains the PEST++ calibration (run on the user's computer),
or an administrator approves a calibration on a Slurm cluster and the package
contains its result. A public instance runs at https://hydro2go.org; the user
guide is the "Quick guide" page of the site (`static/hydro2go_quick_guide.md`).

## Layout

```text
website/
  server/             HTTP server, accounts, jobs, queues and workers, administration, e-mail
  services/           boundary, preprocessing and model build, uploads, result packages, HPC
  static/             browser interface and quick guide
  package_templates/  launcher and runtime of the result packages
  scripts/            start the server, administrator accounts, cleanup
  config.example.env  website settings with their defaults
```

## Run locally

From the repository root, with the conda environment of the repository
(`environment.yml`):

```bash
conda env create -f environment.yml
conda activate hydro2go
python website/scripts/start_server.py --port 8765
```

Open http://127.0.0.1:8765/ and stop the server with Ctrl+C. Without
configuration the server simulates the boundary, the model build and the HPC
submission (a "Test mode" banner says so), so the interface can be tried without
the source database. The page loads its map library (Leaflet), map tiles and
fonts from the internet. State is written to `website/data/`; set
`HYDRO2GO_DATA_DIR=/path/to/folder` before the command to keep it elsewhere.
Without `website/.env` the start-up log shows "remote cleanup is switched off
... no .env file was loaded": only the removal of HPC folders is skipped.

For real jobs, copy the configuration and set at least the runtime modes and the
source database:

```bash
cp website/config.example.env website/.env
# HYDRO2GO_BOUNDARY_MODE=delineate
# HYDRO2GO_PREPROCESS_MODE=run
# HYDRO2GO_TP_DATABASE_DIR=/path/to/TP_database_hydro2go
```

Snow-cover observations for calibration are read from Google Earth Engine
(`HYDRO2GO_GEE_PROJECT`, and a service account with its key file on a server).

## Deploy on a server

1. Linux with the conda environment of the repository and the source database on
   a local disk. Run the server as its own user with
   `HYDRO2GO_DATA_DIR` outside the source tree, e.g. as a systemd service:

   ```ini
   [Service]
   User=hydro2go
   WorkingDirectory=/opt/hydro2go
   ExecStart=/opt/conda/envs/hydro2go/bin/python website/scripts/start_server.py --host 127.0.0.1 --port 8765
   Restart=on-failure
   ```

   One server runs per data folder (`<data>/server.lock`). Jobs interrupted by a
   restart are recovered at the next start.

2. A reverse proxy (nginx, Caddy) terminates HTTPS and forwards to
   `127.0.0.1:8765`. It must accept request bodies of one upload part
   (`client_max_body_size 100m;` in nginx) and pass `X-Forwarded-For`; list its
   address in `HYDRO2GO_TRUSTED_PROXIES` when it does not run on the same host.
   Set `HYDRO2GO_PUBLIC_BASE_URL` to the public address.

3. E-mail: `HYDRO2GO_EMAIL_MODE=smtp`, `HYDRO2GO_EMAIL_FROM` and the
   `HYDRO2GO_SMTP_*` settings. Without it, registration codes cannot be delivered.

4. First administrator: register with the address of `HYDRO2GO_ADMIN_EMAIL`, then

   ```bash
   python website/scripts/grant_admin.py admin@example.org --yes
   ```

   (`scripts/set_admin_password.py --email <address>` creates the account with a
   password instead.) Administrators approve HPC jobs, retry or cancel jobs and
   clear files on the Admin page.

5. HPC calibration (optional): a Slurm cluster reachable by SSH with key login
   from the server user, the conda environment `hydro2go` on the cluster, and
   `HYDRO2GO_HPC_MODE=run`, `HYDRO2GO_HPC_SSH_TARGET`, `HYDRO2GO_HPC_REMOTE_ROOT`,
   `HYDRO2GO_HPC_PARTITION`. Without it, users calibrate on their own computers.

6. Cleanup: the server removes expired previews, packages and job records every
   `HYDRO2GO_CLEANUP_INTERVAL_SECONDS` with `scripts/cleanup_expired.py`; the
   script can also run from cron (`--dry-run` lists what it would remove). It
   also removes boundary cache entries of an old generation (see below).

`GET /health/live` answers while the server runs; `GET /health` from localhost
or an administrator lists the runtime modes and the configuration status
without secret values.

## Configuration

Settings are environment variables, read from the shell or from `website/.env`.
`config.example.env` lists those of the website with their defaults and units;
the caches and download settings of the model build are in
[docs/reference.md](../docs/reference.md#environment-variables).
`scripts/start_server.py --env-file PATH` loads another file first; `website/.env`
still fills the settings it leaves unset, and the periodic cleanup checks its
remote settings against `website/.env`. `--no-env` loads no file.

## Boundary cache

Delineated boundaries are kept in a shared cache (`src/funcs/boundary_cache.py`),
so that an outlet delineated before appears at once. Two levels give the files a
fresh delineation would write:

- **Same outlet input** (coordinates, local DEM settings and, unless the result is
  a MERIT-Basins boundary, model resolution): the stored boundary, delineation
  record, `OUTPUT.csv` and local network bundle are written under the new job
  name before any GIS library is loaded.
- **Same snapped outlet** (same MERIT stream pixel, unit catchment and Level-2
  basin, e.g. a click beside the river): the raster catchment, dissolve and hole
  filling come from the cache; every other step runs for the new click.

Keys hold the build settings and the generation: a fingerprint of the
delineation code (`CODE_FILES` of `boundary_cache.py`), of the database layers
(size and modification time) and of the Python packages. Edited or uploaded
boundaries, saved networks, a DEM inside the job folder and failed outlets are
never stored. `logs/boundary_cache.json` of a job and the server log record the
outcome, the job metadata `boundary.cache` and `boundary.generation_seconds`.

`HYDRO2GO_BOUNDARY_CACHE=0` switches the cache off; `HYDRO2GO_BOUNDARY_CACHE_DIR`
sets its folder (default `<HYDRO2GO_DATA_DIR>/boundary_cache`). An entry is
0.1-1 MB. Entries have no age limit: `scripts/cleanup_expired.py` removes only
entries of an old generation, judged against `v1/generation.json`, which every
cached delineation updates. Give each server its own folder, and do not put it
under a folder with an age-based cleanup. The admin overview shows its size and
entry count; "Clear caches" empties it only when `boundary` is listed.

## Result packages and their runtime

`services/package_service.py` packs the built model with the launcher of
`package_templates/launcher/` and the course notebooks of `teaching/notebooks/`
(`Day*.ipynb` and `h2g.py`, in `notebooks/` of the package). The launcher menu
is 1 run the model, 2 automatic calibration, 3 open the course notebooks,
4 use the calibrated parameters (2 and 4 only in calibration packages). Menu 3
starts Jupyter Notebook of the runtime in `notebooks/`, bound to 127.0.0.1
without a token; further arguments of `hydro2go.py notebooks` go to Jupyter.
A package whose runtime or notebooks differ from the current ones is rebuilt on
its next download.

On first use, the launcher downloads the Python runtime named in
`package_templates/runtime/release.json` (Windows and Apple Silicon) or creates
it with conda from `package_templates/runtime/environment.yml`, packed as
`model/environment.yml` (Linux, Intel Mac). The runtime includes Jupyter and
matplotlib for the notebooks.
`package_templates/runtime/build_runtime.py` builds the runtime archive on the
platform it runs on; it also needs `conda-pack` (and `pefile` on Windows), which
only this step uses. It runs a small notebook in the unpacked runtime and stops
when a path inside the runtime is longer than 150 characters (Windows path
limit). Run it on Windows and on an Apple Silicon Mac:

```bash
python website/package_templates/runtime/build_runtime.py --version 2026.12.1 --out dist \
  --micromamba /path/to/micromamba
```

Publish the archives under `<HYDRO2GO_RUNTIME_BASE_URL>/<version>/` and enter
their file names, sha256 and sizes (`dist/<platform>.json`) in `release.json`.
