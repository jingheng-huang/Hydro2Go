import datetime
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import sys
import time

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from funcs import PCRaster_Processing
from funcs import Raster_Processing
from funcs import Shp_Processing
from funcs import config_values
from funcs import load_configure
from funcs import mother_file_process
from funcs import landuse_catalog
from funcs import soil_catalog
from funcs import run_log
from funcs import previous_results
from funcs.stage_manifest import (
    content_signature, file_sha256, manifest_diff, is_vector_path, vector_content_sha256)
from forcing import convert_nc
from hydroforcing.user_inputs import COARSE_FORCING_STEP_DEG, forcing_cut_buffer
import pcraster as pcr
from osgeo import gdal, osr
import rasterio
import numpy as np
from pyproj import Transformer
from osgeo import gdalconst
from mother_template.sphymodel.utilities import geo_process
import pandas as pd


class SphyPreprocess():
    def __init__(self, cfg_path=None):
        """Load a preprocess cfg. `cfg_path` defaults to the first CLI argument."""
        if cfg_path is None:
            if len(sys.argv) < 2:
                raise SystemExit("usage: python src/main.py <preprocess.cfg>")
            cfg_path = sys.argv[1]
        if not os.path.isfile(cfg_path):
            raise FileNotFoundError(f"Preprocess cfg not found: {cfg_path}")
        config = config_values.read_cfg(cfg_path)
        self.config = config
        self.cfg_path = os.path.abspath(cfg_path)
        self.source_path = self._resolve_source_path(config.get("General", "program_path", fallback=""))
        self.program_path = self._resolve_project_path(self.source_path)
        # Unknown keys and invalid values stop the run; missing keys take the template default.
        template = load_configure.template_path_for(self.program_path)
        try:
            notes = load_configure.validate_cfg(config, template, cfg_name=os.path.basename(self.cfg_path))
        except load_configure.CfgValidationError as exc:
            raise ValueError(f"{exc}. Template: {template}") from exc
        for note in notes:
            print(note)

        sections = ["General", "Database", "Forcing", "Glacier", "Snow", "Statistic", "Calibration"]

        try:
            for section in sections:
                load_configure.load_config(self, section)
        except Exception as e:
            print(f"Error while loading section [{section}]: {e}")
            raise
        # load_config wrote the raw [General] program_path (blank = auto) over the resolved paths.
        self.source_path = self._resolve_source_path(getattr(self, "program_path", ""))
        self.program_path = self._resolve_project_path(self.source_path)
        if self.config.has_section("ObservationUncertainty"):
            self.observation_uncertainty = {
                key: value
                for key, value in self.config.items("ObservationUncertainty")
                if str(value).strip()
            }
        else:
            self.observation_uncertainty = {}
        # Stored as 1/0: the model cfg and the post-processing read it with getint.
        self.calibration_flag = 1 if cfg_yes_no(getattr(self, 'calibration_flag', 0), default=False,
                                         name='[Calibration] calibration_flag') else 0
        mother_file_process.validate_forcing_correction_factors(self)
        # 12 monthly glacier temperature lapse rates [degC/m]
        self.glacier_tem_lapse = load_configure.glacier_tem_lapse_values(self.glacier_tem_lapse)
        self.snow_max_swe = load_configure.snow_max_swe_value(getattr(self, 'snow_max_swe', 1500))
        self.snow_redistribution = cfg_yes_no(getattr(self, 'snow_redistribution', 'yes'), default=True,
                                              name='[Snow] snow_redistribution')
        self.prepare_glacier = cfg_yes_no(getattr(self, 'prepare_glacier', 'yes'), default=True,
                                          name='[General] prepare_glacier')
        self.prepare_forcing = cfg_yes_no(getattr(self, 'prepare_forcing', 'yes'), default=True,
                                          name='[General] prepare_forcing')
        # ncks (NCO) cuts the forcing: stop before any work when it is missing.
        self.ncks_path = find_ncks()
        if self.prepare_forcing and not self.ncks_path:
            raise EnvironmentError(
                "ncks (NCO) was not found on PATH or next to the Python interpreter "
                f"({os.path.dirname(sys.executable)}); the forcing cut needs it. Activate the conda "
                "environment (or run through run_preprocess.sh), or set prepare_forcing = no to reuse "
                "existing forcing files."
            )
        self._create_folder(self.out_folder)
        self.temp_folder = self._create_folder_skip(os.path.join(self.out_folder, 'temporary'))
        self.model_input_folder  = self._create_folder_skip(os.path.join(self.out_folder, 'input'))
        self.model_output_folder  = self._create_folder_skip(os.path.join(self.out_folder, 'output'))
        self._ensure_downscale_flags_for_pest_parameters()

    @staticmethod
    def _resolve_source_path(program_path):
        """Return the src directory from a project root, src path, or this file."""
        if program_path is None or str(program_path).strip() == "":
            return str(PROJECT_ROOT / "src")
        base = Path(str(program_path).strip()).expanduser().resolve()
        if (base / "main.py").is_file() and (base / "funcs").is_dir():
            return str(base)
        source_path = base / "src"
        if (source_path / "main.py").is_file() and (source_path / "funcs").is_dir():
            return str(source_path)
        raise FileNotFoundError(
            "program_path must point to the project root or the src directory: {}".format(program_path)
        )

    @staticmethod
    def _resolve_project_path(source_path):
        """Return the project root for template and cache resources."""
        source = Path(source_path).expanduser().resolve()
        if source.name == "src":
            return str(source.parent)
        return str(source)

    def _ensure_downscale_flags_for_pest_parameters(self):
        """Switch the P and T downscaling on when PEST calibrates PG or TLAPSE."""
        if not cfg_yes_no(getattr(self, 'prepare_calibration_files', 'yes'), default=True,
                          name='[General] prepare_calibration_files'):
            return
        if self.calibration_flag != 1:
            return

        mother_path = mother_file_process.resolve_mother_path(self.program_path)
        default_parameter_file = mother_file_process.parameter_table_path(self, mother_path)
        updated_par_csv = os.path.join(self.temp_folder, 'preflight_updated_par.csv')
        mother_file_process.update_config_csv(
            default_parameter_file,
            updated_par_csv,
            num_tem=self.tem_bands_num,
            num_pcf=self.prcp_bands_num,
        )
        self.gradient_downscale_flag = mother_file_process.ensure_pg_gradient_flag(
            updated_par_csv,
            self.gradient_downscale_flag,
        )
        self.temperature_downscale_flag = mother_file_process.ensure_tlapse_temperature_flag(
            updated_par_csv,
            self.temperature_downscale_flag,
        )

    # Settings whose names hold one of these words (paths, keys) are left out of build_info.json.
    BUILD_INFO_SKIP_NAME_RE = ('DIR', 'PATH', 'CSV', 'SHP', 'FILE', 'FOLDER', 'KEY', 'PROJECT', 'ACCOUNT')

    def write_build_info(self):
        """input/build_info.json: git hash, build time, dependency versions, config snapshot, cfg copy."""
        import platform

        def git(*args):
            try:
                out = subprocess.run(["git", *args], cwd=self.program_path, capture_output=True, text=True,
                                     timeout=20, check=False)
                return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unknown"
            except (OSError, subprocess.SubprocessError):
                return "unknown"

        def version_of(module_name, attribute="__version__"):
            try:
                module = __import__(module_name)
                return str(getattr(module, attribute, "unknown"))
            except Exception:  # noqa: BLE001
                return "unknown"

        cfg_copy = os.path.join(self.model_input_folder, 'build_preprocess.cfg')
        if os.path.abspath(self.cfg_path) != os.path.abspath(cfg_copy):
            shutil.copyfile(self.cfg_path, cfg_copy)
        default_parameter = mother_file_process.parameter_table_path(
            self, mother_file_process.resolve_mother_path(self.program_path))
        effective_settings = self._effective_build_settings()
        info = {
            "build_time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "git_hash": git("rev-parse", "HEAD"),
            "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "git_dirty": git("status", "--porcelain") not in ("", "unknown"),
            "program_path": self.program_path,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "versions": {
                "pcraster": version_of("pcraster"),
                "gdal": str(getattr(gdal, "__version__", "unknown")),
                "numpy": version_of("numpy"),
                "pandas": version_of("pandas"),
                "geopandas": version_of("geopandas"),
                "rasterio": version_of("rasterio"),
                "xarray": version_of("xarray"),
                "netCDF4": version_of("netCDF4"),
                "shapely": version_of("shapely"),
                "pyproj": version_of("pyproj"),
            },
            "hydromodel_config": {**self._hydromodel_config_snapshot(), **effective_settings},
            "effective_settings": effective_settings,
            "preprocess_cfg": {"source": self.cfg_path, "copy": os.path.basename(cfg_copy),
                               "sha256": file_sha256(self.cfg_path)},
            "default_parameter_csv": {"path": default_parameter,
                                      "sha256": file_sha256(default_parameter) if os.path.exists(default_parameter) else ""},
        }
        with open(os.path.join(self.model_input_folder, 'build_info.json'), 'w', encoding='utf-8') as handle:
            json.dump(info, handle, indent=2, sort_keys=True)
        print(f"build_info.json: git {info['git_hash'][:12]}{' (dirty)' if info['git_dirty'] else ''}, "
              f"pcraster {info['versions']['pcraster']}, gdal {info['versions']['gdal']}")
        return info

    def _effective_build_settings(self):
        """Routing settings this build used, after the automatic rules of the preprocess cfg."""
        settings = {"ROUTING": "ihu"}
        try:
            weighting = bool(self._basin_fraction_enabled())
            settings["BASIN_FRACTION_WEIGHTING"] = weighting
            requested = cfg_yes_no(getattr(self, "clone_cover_polygon", "yes"), default=True,
                                   name='[General] clone_cover_polygon')
            polygons = len(self._ensure_list(getattr(self, "main_and_subbasin_shps", []) or []))
            settings["CLONE_COVER_POLYGON"] = bool(config_values.clone_cover_decision(
                requested, weighting, polygons)[0])
        except (ValueError, TypeError):
            pass
        try:
            res = float(getattr(self, "model_res", ""))
            settings["model_res"] = int(res) if res.is_integer() else res
        except (TypeError, ValueError):
            pass
        if str(getattr(self, "local_network_bundle", "") or "").strip():
            settings["ROUTING"] = "local_network_bundle"
            settings["CLONE_COVER_POLYGON"] = False
        return settings

    def _hydromodel_config_snapshot(self):
        """Literal, non-path settings of the default <program_path>/hydromodel_config.py (ast; nothing is executed)."""
        import ast
        path = os.path.join(self.program_path, 'hydromodel_config.py')
        if not os.path.isfile(path):
            return {}
        try:
            tree = ast.parse(Path(path).read_text(encoding='utf-8'))
        except (OSError, SyntaxError):
            return {}
        snapshot = {}
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                name = getattr(target, 'id', '')
                if not name or not name.isupper() or any(token in name for token in self.BUILD_INFO_SKIP_NAME_RE):
                    continue
                try:
                    snapshot[name] = ast.literal_eval(node.value)
                except (ValueError, SyntaxError):
                    continue
        return snapshot

    def begin(self):
        self.write_build_info()
        local_bundle = str(getattr(self, 'local_network_bundle', '') or '').strip()
        if local_bundle:
            from funcs.local_network_bundle import begin_from_bundle
            begin_from_bundle(self, local_bundle)
            return

        all_basin_shps = self._ensure_list(self.main_and_subbasin_shps)
        self.mainbasin_shp = all_basin_shps[0]
        self.projection = Shp_Processing.VectorInfo(self.mainbasin_shp).get_utm_epsg_code()
        temp_folder = self.temp_folder
        self.clone_cover_polygon_enabled = self._clone_cover_enabled()
        if self._reuse_existing_begin_outputs():
            print("Detected existing basic begin outputs, skipping regeneration.")
            self._mark("reused")
            return
        # No manifest while the outputs are rewritten: a crash leaves nothing that looks valid.
        self._remove_stage_manifest("begin")
        # Basin polygons in UTM; mainbasin.map gives the routing extent.
        reproject_shps = [os.path.join(temp_folder,'mainbasin.shp')] + [os.path.join(temp_folder, f'sub{i}basin.shp') for i in range(1, len(all_basin_shps))]
        for basin_idx, (basin, out_basin) in enumerate(zip(all_basin_shps, reproject_shps)):
            input = basin
            output = out_basin
            Shp_Processing.Vector2Vector(input, output, self.projection).reproject()
            input = output
            output = os.path.join(temp_folder, out_basin.split('.shp')[0]+'.tif')
            convert_to_pcraster = basin_idx == 0
            Shp_Processing.Vector2Raster(
                input,
                output,
                self.projection,
                self.model_res,
                convert_to_pcraster=convert_to_pcraster,
                pcraster_type='Nominal',
            ).rasterize()

        from funcs.ihu_routing import build_ihu_routing
        build_ihu_routing(self, reproject_shps)
        self._create_basic_basin_maps_from_station(temp_folder)

        # box_clone.map: the whole clone rectangle; the static, glacier and forcing inputs are prepared on it.
        output = os.path.join(self.model_input_folder, 'box_clone.map')
        self._write_box_clone(os.path.join(self.model_input_folder, 'clone.map'), output)
        self._set_projection(output)
        self.box_clonemap_file = output
        self.box_clone_shp = os.path.join(self.model_input_folder, 'box_clone.shp')
        self.box_clone84_shp = os.path.join(self.model_input_folder, 'box_clone84.shp')
        PCRaster_Processing.Map2Vector(output, self.box_clone_shp).convert_to_polygons()
        PCRaster_Processing.Map2Vector(output, self.box_clone84_shp, target_crs='EPSG:4326').convert_to_polygons()

        # LDD clipped to the clone and repaired (clipping can leave an unsound LDD)
        input = os.path.join(temp_folder, 'box_ldd_repair.map')
        output = os.path.join(temp_folder, 'ldd_clip.map')
        clonemap = self.clonemap_file
        PCRaster_Processing.PCR2PCR(input, output, 'Ldd', input_nodata= 255, output_nodata= 255, clone_map = clonemap).clip_by_clone()
        input = output
        output = os.path.join(temp_folder, 'ldd.map')
        PCRaster_Processing.PCR2PCR(input, output, 'Ldd').ldd_repair()
        d = self._copy_to_desfolder(output, self.model_input_folder)
        self._set_projection(d)

        # clone84.tif: the basin clone in WGS84
        infile = self.clonemap_file
        outfile  = os.path.join(self.model_input_folder, 'clone84.tif')
        Raster_Processing.Raster2Raster(infile, outfile, f'EPSG: {self.projection}', 'EPSG:4326', t_res=None,
                                            resamp_method=None, extent=None).reproject()
        self.clonemap84_file = os.path.join(self.model_input_folder, 'clone84.tif')
        self._write_stage_manifest("begin", self._begin_manifest())

    @staticmethod
    def _write_box_clone(clone_map, box_clone_map):
        """box_clone.map = Boolean 1 on every cell of the clone grid (the whole rectangle)."""
        pcr.setclone(clone_map)
        pcr.report(pcr.spatial(pcr.boolean(1)), box_clone_map)

    @staticmethod
    def _write_basin_dem(dem_tif, clone_map, out_tif):
        """dem.tif with the cells outside the basin clone set to nodata."""
        with rasterio.open(dem_tif) as src, rasterio.open(clone_map) as clone_src:
            dem = src.read(1, masked=True)
            clone = clone_src.read(1, masked=True)
            nodata = src.nodata if src.nodata is not None else -9999.0
            inside = ~np.ma.getmaskarray(clone) & (np.ma.getdata(clone) == 1)
            data = np.where(inside & ~np.ma.getmaskarray(dem), np.ma.getdata(dem), nodata)
            profile = src.profile.copy()
            profile.update(nodata=nodata, driver='GTiff')
        with rasterio.open(out_tif, 'w', **profile) as dst:
            dst.write(data.astype(profile['dtype']), 1)
        return out_tif

    @staticmethod
    def _write_slope(dem_map, clone_map, slope_map):
        """Slope [m/m, PCRaster slope = tan] on the clone rectangle; clone cells take the slope of the DEM inside the clone only."""
        pcr.setclone(dem_map)
        dem = pcr.scalar(pcr.readmap(dem_map))
        clone = pcr.defined(pcr.readmap(clone_map))
        slope = pcr.cover(pcr.ifthen(clone, pcr.slope(pcr.ifthen(clone, dem))), pcr.slope(dem))
        pcr.report(slope, slope_map)

    def _clone_cover_enabled(self):
        """Whether the clone cover (funcs/clone_cover.py) is used; the decision is logged once."""
        if str(getattr(self, "local_network_bundle", "") or "").strip():
            return False
        requested = cfg_yes_no(getattr(self, "clone_cover_polygon", "yes"), default=True,
                               name='[General] clone_cover_polygon')
        polygons = len(self._ensure_list(getattr(self, "main_and_subbasin_shps", []) or []))
        enabled, reason = config_values.clone_cover_decision(requested, self._basin_fraction_enabled(), polygons)
        if requested and not getattr(self, "_clone_cover_reported", False):
            self._clone_cover_reported = True
            print(config_values.clone_cover_message(enabled, reason))
        return enabled

    BASIN_FRACTION_OUTPUTS = (
        'basin_fraction.map', 'basin_fraction.json',
        'basin_polygon.shp', 'basin_polygon.shx', 'basin_polygon.dbf', 'basin_polygon.prj', 'basin_polygon.cpg',
        'basin_polygon84.shp', 'basin_polygon84.shx', 'basin_polygon84.dbf', 'basin_polygon84.prj',
        'basin_polygon84.cpg',
    )

    def _basin_fraction_enabled(self):
        """[General] basin_fraction_weighting: yes (default) | no."""
        return config_values.parse_bool(getattr(self, "basin_fraction_weighting", "yes"),
                                        '[General] basin_fraction_weighting', default=True)

    def _basin_fraction_active(self):
        enabled = getattr(self, "basin_fraction_enabled", None)
        return self._basin_fraction_enabled() if enabled is None else bool(enabled)

    def _basin_fraction_manifest(self, enabled):
        return {
            "stage": "basin_fraction",
            "version": 1,
            "method": "exact_polygon_coverage",
            "enabled": bool(enabled),
            "clone": self._path_signature(os.path.join(self.model_input_folder, 'clone.map')),
            "basins": [self._path_signature(p, vector=True) for p in self._ensure_list(getattr(self, "main_and_subbasin_shps", []))],
            "projection": self.projection,
            "model_res": self.model_res,
        }

    def create_basin_fraction(self):
        """Exact in-basin fraction f of every clone cell (input/basin_fraction.map), a stage of its own after begin."""
        from funcs import basin_fraction

        enabled = self._basin_fraction_enabled()
        self.basin_fraction_enabled = enabled
        manifest = self._basin_fraction_manifest(enabled)
        outputs = [os.path.join(self.model_input_folder, name) for name in self.BASIN_FRACTION_OUTPUTS]
        if not enabled:
            self._clear_stage_outputs(outputs)
            self._write_stage_manifest("basin_fraction", manifest)
            print("Basin-fraction weighting disabled (basin_fraction_weighting = no); "
                  "boundary cells count as whole cells.")
            self._mark("skipped", "basin_fraction_weighting off")
            return None

        basin_paths = self._ensure_list(getattr(self, "main_and_subbasin_shps", []))
        if not basin_paths:
            raise ValueError("basin_fraction_weighting is on but main_and_subbasin_shps is empty.")
        required = [os.path.join(self.model_input_folder, name)
                    for name in ('basin_fraction.map', 'basin_fraction.json', 'basin_polygon.shp', 'basin_polygon84.shp')]
        reason = self._stage_manifest_reason("basin_fraction", manifest)
        if not all(os.path.exists(path) for path in required):
            reason = "outputs missing"
        if not reason:
            print("Skip basin fraction: existing basin_fraction.map matches the current clone and basin polygons.")
            with open(required[1], "r", encoding="utf-8") as f:
                diagnostics = json.load(f)
            basin_fraction.merge_quality_block(
                os.path.join(self.model_input_folder, 'flow_direction_quality.json'), diagnostics)
            self._mark("reused")
            return diagnostics

        self._mark("rebuilt", reason)
        self._clear_stage_outputs(outputs)
        self._remove_stage_manifest("basin_fraction")
        bridge = {}
        if self._clone_cover_enabled():
            # Clone cover: bridge cells to detached polygon parts have no polygon overlap and get a tiny f.
            from funcs import clone_cover
            cells = clone_cover.bridge_cells(os.path.join(self.model_input_folder, 'flow_direction_quality.json'))
            if cells:
                bridge = dict(bridge_cells=cells, bridge_fraction=clone_cover.BRIDGE_FRACTION)
        elif str(getattr(self, "local_network_bundle", "") or "").strip():
            # Uploaded boundary: bridge cells force detached parts to the chosen outlet.
            from funcs import clone_cover, local_network_bundle
            cells = local_network_bundle.bridge_cells(os.path.join(self.model_input_folder, 'flow_direction_quality.json'))
            if cells:
                bridge = dict(bridge_cells=cells, bridge_fraction=clone_cover.BRIDGE_FRACTION)
        diagnostics = basin_fraction.build_basin_fraction(
            basin_paths, self.projection, os.path.join(self.model_input_folder, 'clone.map'),
            self.model_input_folder, model_res=self.model_res, **bridge)
        if self._clone_cover_enabled():
            from funcs import clone_cover
            covered = diagnostics["model_effective_area_km2"] - diagnostics.get("bridge_area_km2", 0.0)
            if abs(covered / diagnostics["polygon_area_km2"] - 1.0) > clone_cover.BOX_AREA_TOLERANCE:
                raise clone_cover.CloneCoverError(
                    f"clone_cover_polygon = yes, but the f-weighted model area without the bridge cells "
                    f"({covered:.6f} km2) is not the basin polygon area ({diagnostics['polygon_area_km2']:.6f} km2): "
                    "clone.map does not cover the polygon. Remove input/.begin_manifest.json and rerun so the "
                    "routing stage is rebuilt.")
        if diagnostics["cells_f_zero"]:
            run_log.warn(f"{diagnostics['cells_f_zero']} clone cell(s) lie entirely outside the basin "
                         "polygons (f = 0) and contribute no area to runoff or basin means.")
        # Manifest after the products: the clone signature must describe the clone they were built on.
        self._write_stage_manifest("basin_fraction", self._basin_fraction_manifest(enabled))
        return diagnostics

    def _reuse_existing_begin_outputs(self):
        """True when every begin product exists and its manifest matches the current inputs."""
        required_outputs = [
            "station.map",
            "sub_basins.map",
            "clone.map",
            "box_clone.map",
            "box_clone.shp",
            "box_clone84.shp",
            "ldd.map",
            "clone84.tif",
        ]
        missing = [
            filename
            for filename in required_outputs
            if not os.path.exists(os.path.join(self.model_input_folder, filename))
        ]
        if missing:
            print(f"Begin outputs missing: {missing}")
            self._mark("rebuilt", "outputs missing: " + ", ".join(missing))
            return False
        reason = self._stage_manifest_reason("begin", self._begin_manifest())
        if reason:
            print(f"Existing begin outputs do not match current inputs ({reason}); regenerating.")
            self._mark("rebuilt", reason)
            return False

        self.clonemap_file = os.path.join(self.model_input_folder, 'clone.map')
        self.box_clonemap_file = os.path.join(self.model_input_folder, 'box_clone.map')
        self.box_clone_shp = os.path.join(self.model_input_folder, 'box_clone.shp')
        self.box_clone84_shp = os.path.join(self.model_input_folder, 'box_clone84.shp')
        self.clonemap84_file = os.path.join(self.model_input_folder, 'clone84.tif')
        return True

    def prepare_precipitation_source(self):
        """Download or cut a named precipitation product before the static maps need its reference DEM."""
        if getattr(self, '_precipitation_source_prepared', False):
            return
        from hydroforcing.catalog import resolve
        product = resolve(self.prcp_file)
        explicit_folder = None
        if product is None:
            # A file path: the local CHELSA database file or an uploaded file
            if not os.path.isfile(self.prcp_file):
                return
            import netCDF4
            with netCDF4.Dataset(self.prcp_file) as source:
                source_key = getattr(source, 'precipitation_source', None)
            from hydroforcing.catalog import CHELSA
            if source_key != CHELSA.key:
                self._use_upload_provenance('precipitation_provenance', self.prcp_file, source_key)
                return
            from hydroforcing.local_database import merged_record
            explicit_folder = os.path.dirname(os.path.abspath(self.prcp_file))
            merged = merged_record(explicit_folder)
            if not merged or os.path.realpath(merged[0]) != os.path.realpath(self.prcp_file):
                raise ValueError('CHELSA file must have its verified merged database manifest')
            product = CHELSA
        if product.backend == 'local':
            from hydroforcing.chelsa import materialize
            paths = materialize(self._forcing_clip_extent(precipitation=True), int(self.forcing_cut[0]),
                                int(self.forcing_cut[1]), self.dem, folder=explicit_folder)
        else:
            from hydroforcing.gee import materialize
            self._initialize_gee()
            paths = materialize(product.key, self._forcing_clip_extent(precipitation=True),
                                int(self.forcing_cut[0]), int(self.forcing_cut[1]),
                                workers=getattr(self, 'gee_precip_workers', 8))
        self.prcp_file, self.prcp_product_dem_file, self.precipitation_provenance = paths
        self.precipitation_source = product.key
        # Every model cell needs a source value on every requested day; a gap stops here with its dates.
        from hydroforcing.spatial_availability import audit
        audit(self.prcp_file, self.clonemap_file,
              os.path.join(self.model_input_folder, 'precipitation_availability.json'),
              start_year=int(self.forcing_cut[0]), end_year=int(self.forcing_cut[1]))
        self.prcp_outname = product.key + "_prcp_model.nc"
        self._precipitation_source_prepared = True
        print(f"{product.label} precipitation covers {self.forcing_cut[0]}-{self.forcing_cut[1]}; "
              "earlier years are not downloaded.")

    def _initialize_gee(self):
        """Earth Engine login of the downloads ([Database] gee_project, gee_service_account, gee_private_key_file)."""
        from hydroforcing.gee import initialize
        initialize(project=str(getattr(self, 'gee_project', '') or ''),
                   service_account=str(getattr(self, 'gee_service_account', '') or ''),
                   key_file=str(getattr(self, 'gee_private_key_file', '') or ''))

    def prepare_temperature_source(self):
        """Select and acquire one coherent Celsius temperature trio."""
        if getattr(self, '_temperature_source_prepared', False):
            return
        from hydroforcing.temperature_catalog import selection
        product = selection([self.tem_file, self.tmin_file, self.tmax_file])
        if product is None:
            if os.path.isfile(str(self.tem_file)):
                import netCDF4
                with netCDF4.Dataset(self.tem_file) as source:
                    source_key = getattr(source, 'temperature_source', None)
                self._use_upload_provenance('temperature_provenance', self.tem_file, source_key)
            return
        from hydroforcing.temperature import materialize
        self._initialize_gee()
        paths, self.tem_product_dem_file, self.temperature_provenance = materialize(
            product.key, self._forcing_clip_extent(), int(self.forcing_cut[0]), int(self.forcing_cut[1]),
            workers=getattr(self, 'gee_precip_workers', 8), model_clone=self.clonemap_file,
            resampling=self._forcing_resampling()['tem_resample_meth'])
        self.tem_file, self.tmin_file, self.tmax_file = paths
        self.temperature_source = product.key
        self.tem_outname = product.key + '_tmean_model.nc'
        self.tmin_outname = product.key + '_tmin_model.nc'
        self.tmax_outname = product.key + '_tmax_model.nc'
        self._temperature_source_prepared = True
        if product.uncertainty:
            print(f'{product.label}: {product.uncertainty}')

    def _soil_product(self):
        """Soil product of [Database] soil_source."""
        product = soil_catalog.resolve(getattr(self, 'soil_source', ''))
        if product is None:
            raise ValueError(f"[Database] soil_source = {getattr(self, 'soil_source', '')!r} is not one of "
                             f"{', '.join(soil_catalog.keys())}.")
        return product

    def _soil_gravel_correction(self):
        """[Database] soil_gravel_correction (default yes): Saxton & Rawls Eq. 19-22 for the SoilGrids product."""
        return cfg_yes_no(getattr(self, 'soil_gravel_correction', 'yes'), default=True,
                          name='[Database] soil_gravel_correction')

    # How filled_fraction_basin is averaged over the clone cells (input/soil_source.json).
    SOIL_FILLED_BASIN_WEIGHTING = {
        True: 'area-weighted: mean over the clone cells weighted by the in-basin fraction f (input/basin_fraction.map)',
        False: 'area-weighted: mean over the clone cells, whole cells (no input/basin_fraction.map)'}

    def _soil_basin_weights(self, shape):
        """(in-basin fraction f of the clone cells, True), or (None, False) without basin_fraction.map."""
        path = os.path.join(getattr(self, 'model_input_folder', '') or '', 'basin_fraction.map')
        if not os.path.isfile(path):
            return None, False
        with rasterio.open(path) as src:
            weights = src.read(1).astype('float64')
            if src.nodata is not None:
                weights[weights == src.nodata] = 0.0
        if weights.shape != shape:
            return None, False
        weights[~np.isfinite(weights)] = 0.0
        return weights, True

    def _soil_filled_fraction_basin(self, mask_path):
        """(f-weighted basin share of the filled SoilGrids cells or None, weighted by f) from the 250 m gap mask."""
        from rasterio.warp import reproject, Resampling
        clone_path = getattr(self, 'clonemap_file', '') or ''
        if not (os.path.isfile(mask_path) and os.path.isfile(clone_path)):
            return None, False
        with rasterio.open(clone_path) as clone:
            cells = clone.read(1)
            inside = np.isfinite(cells) if clone.nodata is None else (cells != clone.nodata)
            crs = clone.crs or f'EPSG:{self.projection}'
            share = np.full(cells.shape, np.nan, dtype='float32')
            with rasterio.open(mask_path) as src:
                reproject(source=src.read(1).astype('float32'), destination=share, src_transform=src.transform,
                          src_crs=src.crs, dst_transform=clone.transform, dst_crs=crs,
                          resampling=Resampling.average, dst_nodata=np.nan)
        weights, weighted = SphyPreprocess._soil_basin_weights(self, cells.shape)
        if weights is None:
            weights = np.ones(cells.shape, dtype='float64')
        use = inside & np.isfinite(share) & (weights > 0)
        total = float(weights[use].sum())
        if not total:
            return None, weighted
        return round(float((share[use].astype('float64') * weights[use]).sum() / total), 4), weighted

    def _soil_box_extent(self):
        """Geographic extent of the soil maps: the clone rectangle plus two model cells (at least 0.05 degree)."""
        if os.path.exists(getattr(self, 'box_clone84_shp', '') or ''):
            import fiona
            with fiona.open(self.box_clone84_shp) as source:
                west, south, east, north = source.bounds
        else:
            west, south, east, north = self._get_mapinfo(self.clonemap84_file)['extent']
        buffer = max(0.05, 2 * float(self.model_res) / 111000.0)
        return west - buffer, south - buffer, east + buffer, north + buffer

    def prepare_soil_source(self):
        """Build the cached SoilGrids + Saxton and Rawls (2006) soil maps when [Database] soil_source selects them."""
        if getattr(self, '_soil_source_prepared', False):
            return
        product = self._soil_product()
        self.soil_source = product.key
        self.soil_provenance = None
        if product.backend == 'gee':
            from hydroforcing.soilgrids import materialize
            gravel = self._soil_gravel_correction()
            paths, self.soil_provenance = materialize(self._soil_box_extent(), gravel=gravel,
                                                      initialize=self._initialize_gee)
            for key, path in paths.items():
                setattr(self, key, path)
            print(f'{product.label}: field capacity at {product.field_capacity} '
                  '(HiHydroSoil: pF 2, 10 kPa); gravel correction (Eq. 19-22) '
                  + ('on.' if gravel else 'off.'))
        self._soil_source_prepared = True

    def _write_soil_manifest(self):
        """input/soil_source.json: soil product, pedotransfer function, gravel correction and source files."""
        product = self._soil_product()
        record = soil_catalog.manifest(
            product, {key: getattr(self, key, '') for key in soil_catalog.SOIL_KEYS},
            gravel_correction=self._soil_gravel_correction() if product.backend == 'gee' else None,
            model_input_folder=self.model_input_folder)
        if getattr(self, 'soil_provenance', None):
            with open(self.soil_provenance, encoding='utf-8') as handle:
                record['soilgrids'] = json.load(handle)
            mask = record['soilgrids'].get('filled_mask_file')
            if mask:
                share, weighted = self._soil_filled_fraction_basin(
                    os.path.join(os.path.dirname(self.soil_provenance), mask))
                record['soilgrids']['filled_fraction_basin'] = share
                record['soilgrids']['filled_fraction_basin_scope'] = self.SOIL_FILLED_BASIN_WEIGHTING[weighted]
                if share is not None:
                    print(f'SoilGrids gaps filled by inverse-distance interpolation from the surrounding soil cells: {100 * share:.1f} % of the basin '
                          f"({100 * float(record['soilgrids'].get('filled_fraction') or 0):.1f} % of the soil box).")
        with open(os.path.join(self.model_input_folder, 'soil_source.json'), 'w', encoding='utf-8') as handle:
            json.dump(record, handle, indent=2)

    @staticmethod
    def _record_elevation_correction(provenance, flag, reference_file):
        """Uploaded forcing: whether the elevation correction is on and from which reference elevation."""
        if provenance.get('source') != 'user_upload':
            return
        on = str(flag).strip() == '1'
        provenance['elevation_correction'] = {
            'enabled': on,
            'downscale_flag': 1 if on else 0,
            'reference_elevation_file': os.path.basename(str(reference_file)) if on else None,
            'meaning': ('forcing values refer to the reference elevation; lapse rate / precipitation gradient '
                        'applied to the model minus reference elevation') if on else
                       'forcing values taken as valid at the model cell elevation (no elevation adjustment)',
        }

    def _use_upload_provenance(self, attribute, path, source_key):
        """Use upload_source.json next to an uploaded forcing file as its provenance record."""
        sidecar = os.path.join(os.path.dirname(os.path.abspath(path)), 'upload_source.json')
        if source_key == 'user_upload' and os.path.isfile(sidecar):
            setattr(self, attribute, sidecar)

    def get_all_maps(self):
        """Static maps (soil, DEM, land use, latitude, slope) on the clone rectangle."""
        self.prepare_precipitation_source()
        self.prepare_temperature_source()
        self.prepare_soil_source()

        temp_folder = self.temp_folder
        clonemap = self.box_clonemap_file
        maps_manifest = self._maps_manifest()
        reason = self._stage_manifest_reason("maps", maps_manifest)
        existing = [p for p in self._static_map_outputs() if os.path.exists(p)]
        if reason:
            print(f"Existing static maps do not match current inputs ({reason}); regenerating static maps.")
            self._clear_stage_outputs(self._static_map_outputs())
            self._mark("rebuilt", reason)
        elif len(existing) < len(self._static_map_outputs()) - len(self.OPTIONAL_STATIC_MAPS):
            self._mark("rebuilt", "static maps missing")
        else:
            self._mark("reused")
        self._remove_stage_manifest("maps")

        # (source file, output map, kind); the kind sets the resampling and the map type
        allmaps = [
            (self.root_field_file, 'root_field.map', 'soil'),
            (self.root_sat_file, 'root_sat.map', 'soil'),
            (self.root_wilt_file, 'root_wilt.map', 'soil'),
            (self.root_dry_file, 'root_dry.map', 'soil'),
            (self.root_ksat_file, 'root_ksat.map', 'soil'),
            (self.sub_field_file, 'sub_field.map', 'soil'),
            (self.sub_sat_file, 'sub_sat.map', 'soil'),
            (self.sub_ksat_file, 'sub_ksat.map', 'soil'),
            (self.dem, 'dem.map', 'dem'),
            (self.landuse_file, 'landuse.map', 'landuse'),
        ]
        resampling = {
            'landuse': (gdal_resampling_name(self.landuse_resample_meth, 'landuse_resample_meth'), 'Nominal'),
            'soil': (gdal_resampling_name(self.soil_resample_meth, 'soil_resample_meth'), 'Scalar'),
            'dem': (gdal_resampling_name(self.dem_resample_meth, 'dem_resample_meth'), 'Scalar'),
        }
        if resampling['landuse'][0] not in ('near', 'mode'):
            print(
                "Warning: landuse_resample_meth is neither 'mode' nor 'near' (nearest); "
                "class codes may change during resampling."
            )

        for infile, outname, kind in allmaps:
            outmap = os.path.join(temp_folder, outname)
            destination_map = os.path.join(self.model_input_folder, outname)
            if os.path.exists(destination_map):
                print(f"Skip existing map: {destination_map}")
                continue
            resample_method, out_type = resampling[kind]

            # Cut and resample to the model grid; the DEM is averaged and kept as Float32.
            input = infile
            output = outmap.replace('.map', '_box.tif')
            source_crs = self._source_crs(infile)
            a = Raster_Processing.Raster2Raster(
                input, output, source_crs, f'EPSG: {self.projection}',
                self.model_res, resample_method, clonemap,
                convert_to_pcraster=True, pcraster_type='Scalar',
                overview_level='NONE' if kind == 'dem' else 'AUTO',
                output_type=gdal.GDT_Float32 if kind == 'dem' else None,
            )
            a.reproject_resample()

            input = outmap.replace('.map', '_box.map')
            output = outmap
            a = PCRaster_Processing.PCR2PCR(input, output, out_type, clone_map = clonemap, input_nodata = -9999, output_nodata = -9999)
            a.clip_by_clone()
            d = self._copy_to_desfolder(output, self.model_input_folder)
            self._set_projection(d)

        self._check_landuse_classes()
        self._write_soil_manifest()
        self._create_latitude_map_from_clone(clonemap)

        slope_map = os.path.join(self.model_input_folder, 'slope.map')
        if os.path.exists(slope_map):
            print(f"Skip existing map: {slope_map}")
        else:
            input = os.path.join(self.model_input_folder, 'dem.map')
            output = os.path.join(temp_folder, 'slope.map')
            self._write_slope(input, self.clonemap_file, output)
            d = self._copy_to_desfolder(output,self.model_input_folder)
            self._set_projection(d)

        dem_map = os.path.join(self.model_input_folder, 'dem.map' )
        dem_tif = os.path.join(self.model_input_folder, 'dem.tif')
        if os.path.exists(dem_tif):
            print(f"Skip existing tif: {dem_tif}")
            self.model_dem_tif = dem_tif
        else:
            self.model_dem_tif = self._translate_to_tif(dem_map, outputType = gdalconst.GDT_Float64)
            geo_process.let_ras_statistic(self.model_dem_tif)

        infile = os.path.join(self.model_input_folder, 'dem.tif')
        outfile  = os.path.join(self.model_input_folder, 'dem84.tif')
        if os.path.exists(outfile):
            print(f"Skip existing tif: {outfile}")
        else:
            Raster_Processing.Raster2Raster(infile, outfile, f'EPSG: {self.projection}', 'EPSG:4326', t_res=None,
                                            resamp_method=None, extent=None).reproject()
        # Sub-grid elevation spread [m] of every model cell
        dem_std_tif = os.path.join(self.model_input_folder, 'dem_std.tif')
        high_dem = str(getattr(self, 'high_dem', '') or '').strip()
        # Own manifest: a changed high_dem rebuilds only dem_std.tif.
        dem_std_manifest = {
            "stage": "dem_std", "version": 1,
            "high_dem": self._path_signature(high_dem),
            "model_dem": self._path_signature(self.model_dem_tif),
        }
        if os.path.exists(dem_std_tif) and self._stage_manifest_matches("dem_std", dem_std_manifest):
            print(f"Skip existing tif: {dem_std_tif}")
        else:
            self._clear_stage_outputs([dem_std_tif])
            self._remove_stage_manifest("dem_std")
            if high_dem and os.path.exists(high_dem):
                from funcs.subgrid_relief import write_cell_elevation_std
                write_cell_elevation_std(high_dem, self.model_dem_tif, dem_std_tif)
                self._write_stage_manifest("dem_std", dem_std_manifest)
            else:
                print(f"No high-resolution DEM ({high_dem or 'high_dem unset'}); skipping dem_std.tif.")
        self.basindem84 =  os.path.join(self.model_input_folder, 'dem84.tif')
        # The climate elevation bands use the clone cells only.
        self.basindem = self._write_basin_dem(dem_tif, self.clonemap_file, os.path.join(temp_folder, 'dem_basin.tif'))
        self._write_downscale_dem_diff_maps(temp_folder)
        if getattr(self, "clone_cover_polygon_enabled", False):
            # Elevation of the added cells (resampled like every boundary cell), for the diagnostics.
            from funcs import clone_cover
            clone_cover.record_elevations(os.path.join(self.model_input_folder, 'flow_direction_quality.json'),
                                          os.path.join(self.model_input_folder, 'dem.map'))
        self._write_stage_manifest("maps", maps_manifest)

    def _write_downscale_dem_diff_maps(self, temp_folder):
        """model DEM - product DEM [m]: T = T_forcing + tlapse x diff, P = P_forcing x exp(PG x diff) (normalised).

        The product DEM is averaged onto the forcing grid and resampled to the model grid with the
        method of its forcing, so each cell refers to the elevation its forcing value represents.
        """
        resampling = self._forcing_resampling()
        if not getattr(self, 'prepare_forcing', True):
            # Reused forcing: the method recorded when it was built
            recorded = self._read_stage_manifest("forcing")
            if isinstance(recorded, dict) and isinstance(recorded.get("resampling"), dict):
                resampling = {key: recorded["resampling"].get(key, value) for key, value in resampling.items()}
        downscale_maps = (
            (self.gradient_downscale_flag, self.prcp_product_dem_file, self.prcp_file,
             resampling['prcp_resample_meth'], 'prcp_product_dem_on_forcing_grid.tif',
             'p_model_minus_nc_dem_diff.tif', 'p_model_minus_nc_dem'),
            (self.temperature_downscale_flag, self.tem_product_dem_file, self.tem_file,
             resampling['tem_resample_meth'], 'tem_product_dem_on_forcing_grid.tif',
             't_model_minus_nc_dem_diff.tif', 't_model_minus_nc_dem'),
        )
        for flag, nc_dem, forcing_nc, method, aligned_name, outname, attr in downscale_maps:
            if flag != 1:
                continue
            aligned_dem = os.path.join(temp_folder, aligned_name)
            geo_process.align_product_dem_to_forcing_grid(nc_dem, forcing_nc, aligned_dem)
            outfile = os.path.join(self.model_input_folder, outname)
            kwargs = {'valid_mask': getattr(self, 'clonemap_file', None), 'precipitation': True} if attr == 'p_model_minus_nc_dem' else {'valid_mask': getattr(self, 'clonemap_file', None)}
            convert_nc.write_model_minus_product_dem(self.model_dem_tif, aligned_dem, forcing_nc, method, outfile, **kwargs)
            geo_process.let_ras_statistic(outfile)
            print(f"Created {outname} (product DEM resampled with '{method}', as the forcing).")
            setattr(self, attr, outname)

    def _check_landuse_classes(self):
        """Stop when landuse.map has a class without a kc value in the table of its land-use product."""
        product = landuse_catalog.legend_for_file(self.landuse_file)
        table = landuse_catalog.kc_table_path(product, os.path.join(
            mother_file_process.resolve_mother_path(self.program_path), 'sphymodel', 'fixed_csv'))
        dataset = gdal.Open(os.path.join(self.model_input_folder, 'landuse.map'))
        band = dataset.GetRasterBand(1)
        values = band.ReadAsArray()
        nodata = band.GetNoDataValue()
        dataset = None
        valid = np.isfinite(values) if nodata is None else (np.isfinite(values) & (values != nodata))
        codes = np.unique(values[valid]).astype(int)  # a Nominal map: whole class codes
        tolerated = landuse_catalog.check_classes(codes.tolist(), product, table)
        if tolerated:
            print(f"Warning: landuse.map has {product.label} no-data class(es) {tolerated}; "
                  "SPHY uses kc = 1 there.")
        print(f"Land use: {product.label} ({os.path.basename(str(self.landuse_file))}), "
              f"{codes.size} classes, kc table {os.path.basename(table)}.")

    def _create_latitude_map_from_clone(self, clonemap):
        """latitude.map [degrees north] of the model cell centres."""
        destination_map = os.path.join(self.model_input_folder, 'latitude.map')
        if os.path.exists(destination_map):
            print(f"Skip existing map: {destination_map}")
            return

        temp_tif = os.path.join(self.temp_folder, 'latitude_box.tif')
        temp_map = os.path.join(self.temp_folder, 'latitude_box.map')
        nodata = -9999.0

        with rasterio.open(clonemap) as src:
            if src.crs is None:
                raise ValueError(f"Clone map has no CRS; cannot generate latitude.map: {clonemap}")

            profile = src.profile.copy()
            profile.update(
                driver='GTiff',
                dtype='float32',
                count=1,
                nodata=nodata,
                compress='LZW',
            )
            transformer = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
            transform = src.transform
            cols = np.arange(src.width, dtype='float64')
            row_block = 256

            with rasterio.open(temp_tif, 'w', **profile) as dst:
                for row_start in range(0, src.height, row_block):
                    row_stop = min(row_start + row_block, src.height)
                    rows = np.arange(row_start, row_stop, dtype='float64')
                    xs = (
                        transform.c
                        + (cols[None, :] + 0.5) * transform.a
                        + (rows[:, None] + 0.5) * transform.b
                    )
                    ys = (
                        transform.f
                        + (cols[None, :] + 0.5) * transform.d
                        + (rows[:, None] + 0.5) * transform.e
                    )
                    _, latitudes = transformer.transform(xs, ys)
                    data = latitudes.astype('float32')

                    clone_data = src.read(1, window=((row_start, row_stop), (0, src.width)))
                    invalid = np.zeros(clone_data.shape, dtype=bool)
                    if src.nodata is not None:
                        invalid |= clone_data == src.nodata
                    invalid |= clone_data == 0
                    data[invalid] = nodata
                    dst.write(data, 1, window=((row_start, row_stop), (0, src.width)))

        gdal.Translate(temp_map, temp_tif, format='PCRaster', outputType=gdalconst.GDT_Float32)
        PCRaster_Processing.PCR2PCR(
            temp_map,
            os.path.join(self.temp_folder, 'latitude.map'),
            'Scalar',
            clone_map=clonemap,
            input_nodata=nodata,
            output_nodata=nodata,
        ).clip_by_clone()
        d = self._copy_to_desfolder(os.path.join(self.temp_folder, 'latitude.map'), self.model_input_folder)
        self._set_projection(d)

    def create_glacier_maps(self):
        """Glacier stage: model_ID maps and glacier.csv (src/glacier/create_glacier_file.py)."""
        glacierexe = os.path.join(self.source_path, 'glacier', 'create_glacier_file.py')
        # model_res must be a whole multiple of glacier_resolution; stop before the heavy work.
        ratio = float(self.model_res) / float(self.glacier_resolution)
        if abs(ratio - round(ratio)) > 1e-9 or round(ratio) < 1:
            raise ValueError(
                f"model_res ({self.model_res} m) must be a whole multiple of [Glacier] glacier_resolution "
                f"({self.glacier_resolution} m)."
            )
        clone_map = self.box_clonemap_file
        high_dem_tif = self.high_dem
        model_dem =  os.path.join(self.model_input_folder, 'dem.map')
        glacier_shp = self.glaciershp
        dbcover_shp = self.dbcovershp
        ice_depth = self.ice_depth_file
        outpath =  self.model_input_folder
        high_res = self.glacier_resolution
        expected_outputs = [
            os.path.join(outpath, 'model_ID.map'),
            os.path.join(outpath, 'model_ID2.map'),
            os.path.join(outpath, 'glacier.csv'),
            os.path.join(outpath, 'dem_without_gla.tif'),
            os.path.join(outpath, 'dem_without_gla84.tif'),
        ]
        glacier_manifest = self._glacier_manifest()
        if all(os.path.exists(path) for path in expected_outputs):
            grid_matches = self._glacier_outputs_match_model_grid(outpath)
            reason = self._stage_manifest_reason("glacier", glacier_manifest)
            if grid_matches and not reason:
                print("Skip glacier module: all expected glacier outputs already exist and match current inputs.")
                model_id = os.path.join(self.model_input_folder, 'model_ID.map')
                model_id2 = os.path.join(self.model_input_folder, 'model_ID2.map')
                self._set_projection(model_id)
                self._copy_projection(model_id, model_id2)
                self._mark("reused")
                return
            reason = reason or "outputs on another grid"
            print(f"Existing glacier outputs are stale ({reason}); regenerating glacier module.")
            self._clear_stage_outputs(self._glacier_outputs())
            self._mark("rebuilt", reason)
        else:
            self._mark("rebuilt", "glacier outputs missing")
        self._remove_stage_manifest("glacier")
        command = [
            sys.executable, glacierexe, clone_map, high_dem_tif, model_dem,
            glacier_shp, dbcover_shp, ice_depth, outpath, str(high_res), self.program_path
        ]
        if self._basin_fraction_active():
            # Optional argv[10]/argv[11]: clip glaciers to the basin polygon and carry BASIN_FRAC.
            basin_polygon = os.path.join(self.model_input_folder, 'basin_polygon.shp')
            basin_fraction_map = os.path.join(self.model_input_folder, 'basin_fraction.map')
            missing = [p for p in (basin_polygon, basin_fraction_map) if not os.path.exists(p)]
            if missing:
                raise FileNotFoundError(f"Basin-fraction weighting is on but its products are missing: {missing}; "
                                        "run create_basin_fraction() before the glacier stage.")
            command += [basin_polygon, basin_fraction_map]
        try:
            sys.stdout.flush()
            sys.stderr.flush()
            subprocess.run(command, check=True, env=os.environ.copy())
        except subprocess.CalledProcessError as exc:
            self._clear_stage_outputs(self._glacier_outputs())
            raise RuntimeError(
                f"Glacier processing failed (exit code {exc.returncode}); "
                "its outputs were removed so the next run regenerates them."
            ) from exc
        missing_outputs = [f for f in expected_outputs if not os.path.exists(f)]
        if missing_outputs:
            raise RuntimeError(f"Glacier processing finished but outputs are missing: {missing_outputs}")

        model_id = os.path.join(self.model_input_folder, 'model_ID.map')
        model_id2 = os.path.join(self.model_input_folder, 'model_ID2.map')
        self._set_projection(model_id)
        self._copy_projection(model_id, model_id2)
        self._report_glacier_stage(outpath)
        self._write_stage_manifest("glacier", glacier_manifest)

    def _report_glacier_stage(self, outpath):
        """Log the glacier area of the clip, non-default glacier sources and the ice-thickness fill warning."""
        clip = os.path.join(outpath, 'glacier_clip_summary.json')
        if os.path.exists(clip):
            try:
                with open(clip, "r", encoding="utf-8") as handle:
                    summary = json.load(handle)
                rgi = float(summary.get("rgi_intersect_polygon_area_km2") or 0.0)
                model = float(summary.get("clipped", {}).get("model_reference_area_km2") or 0.0)
                lost = float(summary.get("dropped_in_basin_area_km2") or 0.0)
                ratio = summary.get("clipped_vs_rgi_polygon_area_ratio")
                ratio_text = f"{float(ratio):.3f}" if ratio is not None else "n/a"
                print(f"Glacier area: RGI inside the basin polygon {rgi:.1f} km2, in the model {model:.1f} km2 "
                      f"(ratio {ratio_text}), inside the polygon but outside the clone {lost:.1f} km2 "
                      f"({int(summary.get('dropped_in_basin_pixels_outside_clone') or 0)} pixels).")
                if rgi > 0 and lost / rgi > 0.01:
                    run_log.warn(f"{lost:.1f} km2 ({lost / rgi:.1%}) of the RGI glacier area inside the basin "
                                 "polygon lies outside the model clone (IHU cells) and is not simulated.")
            except (OSError, ValueError, TypeError) as exc:
                print(f"Could not read {clip}: {exc}")
        inventory = os.path.join(outpath, 'glacier_inventory.json')
        if os.path.exists(inventory):
            try:
                with open(inventory, "r", encoding="utf-8") as handle:
                    record = json.load(handle)
                debris = (record.get("debris_cover") or {}).get("label", "Scherler et al. 2018")
                if (record.get("inventory") != "rgi6" or record.get("ice_thickness_product") != "Farinotti et al. 2019"
                        or debris != "Scherler et al. 2018"):
                    print(f"Glacier sources: {record.get('inventory_label', record.get('inventory'))} outlines "
                          f"(debris: {debris} intersected with them), ice thickness "
                          f"{record.get('ice_thickness_product')}.")
            except (OSError, ValueError, TypeError) as exc:
                print(f"Could not read {inventory}: {exc}")
        fill = os.path.join(outpath, 'glacier_ice_thickness_fill.json')
        if os.path.exists(fill):
            try:
                with open(fill, "r", encoding="utf-8") as handle:
                    info = json.load(handle)
                fraction = float(info.get("filled_fraction") or 0.0)
                limit = float(info["warning_fraction"])
                if fraction > limit:
                    run_log.warn(f"{info.get('cells_without_thickness')}/{info.get('glacier_cells')} glacier cells "
                                 f"({fraction:.1%}) have no {str(info.get('product') or 'Farinotti')} ice thickness "
                                 "and were filled "
                                 f"({info.get('fill_method')}); the glacier mass balance depends on filled values.")
            except (OSError, ValueError, TypeError, KeyError) as exc:
                print(f"Could not read {fill}: {exc}")

    GLACIER_REUSE_FILES = ('glacier.csv', 'model_ID.map', 'model_ID2.map')

    def check_reused_glacier_products(self):
        """prepare_glacier = no: glacier.csv, model_ID.map, model_ID2.map and the glacier manifest must exist."""
        missing = [name for name in self.GLACIER_REUSE_FILES
                   if not os.path.exists(os.path.join(self.model_input_folder, name))]
        if not os.path.exists(self._stage_manifest_path("glacier")):
            missing.append(os.path.basename(self._stage_manifest_path("glacier")))
        if missing:
            raise FileNotFoundError(
                f"[General] prepare_glacier = no, but the glacier products to reuse are missing in "
                f"{self.model_input_folder}: {', '.join(missing)}. Set prepare_glacier = yes to build them "
                "(a model without glaciers is only the empty glacier.csv that the glacier stage writes)."
            )

    def check_reused_glacier_manifest(self):
        """prepare_glacier = no: .glacier_manifest.json must match every glacier input of the current cfg."""
        self.check_reused_glacier_products()
        reason = self._stage_manifest_reason("glacier", self._glacier_manifest())
        if reason:
            raise ValueError(
                f"[General] prepare_glacier = no, but the existing glacier products were built with other "
                f"inputs: {reason}. Set prepare_glacier = yes to rebuild them with the current cfg, or "
                "restore the previous [Glacier]/[Database] values."
            )
        print("Reused glacier products match the current cfg (.glacier_manifest.json).")

    def check_reused_glacier_inputs(self):
        """prepare_glacier = no: glacier.csv must be clipped (BASIN_FRAC) exactly when basin weighting is on."""
        glacier_csv = os.path.join(self.model_input_folder, 'glacier.csv')
        if not os.path.exists(glacier_csv):
            return
        table = pd.read_csv(glacier_csv)
        if table.empty:
            return
        basin_frac_column = next((col for col in table.columns if str(col).strip().lower() == 'basin_frac'), None)
        if not self._basin_fraction_active():
            if basin_frac_column is not None:
                values = pd.to_numeric(table[basin_frac_column], errors='coerce')
                if bool((values < 1.0 - 1e-9).any()):
                    raise RuntimeError(
                        f"Basin-fraction weighting is off, but the existing {glacier_csv} is clipped to the basin "
                        f"polygon (BASIN_FRAC < 1 in {int((values < 1.0 - 1e-9).sum())} row(s)). Set [General] "
                        "basin_fraction_weighting = yes (the weighting the table was built for) or "
                        "prepare_glacier = yes to rebuild whole-cell glaciers."
                    )
            return
        has_basin_frac = basin_frac_column is not None
        version = None
        manifest_path = self._stage_manifest_path("glacier")
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    version = json.load(f).get("version")
            except (OSError, ValueError):
                version = None
        if has_basin_frac and isinstance(version, int) and version >= GLACIER_MANIFEST_VERSION:
            return
        reason = ("has no BASIN_FRAC column" if not has_basin_frac
                  else f"has glacier manifest version {version!r} (< {GLACIER_MANIFEST_VERSION})")
        raise RuntimeError(
            f"Basin-fraction weighting is on, but the existing {glacier_csv} {reason}. Set [General] "
            "prepare_glacier = yes to rebuild the glacier inputs, or basin_fraction_weighting = no to keep "
            "whole-cell glaciers."
        )

    def _glacier_outputs_match_model_grid(self, outpath):
        """False when existing glacier outputs are not on the current model grid."""
        clone_path = os.path.join(self.model_input_folder, 'clone.map')
        model_id2 = os.path.join(outpath, 'model_ID2.map')
        dem_without_gla = os.path.join(outpath, 'dem_without_gla.tif')
        if not (os.path.exists(clone_path) and os.path.exists(model_id2) and os.path.exists(dem_without_gla)):
            return False

        clone_ds = gdal.Open(clone_path)
        model_id2_ds = gdal.Open(model_id2)
        dem_ds = gdal.Open(dem_without_gla)
        if clone_ds is None or model_id2_ds is None or dem_ds is None:
            return False

        clone_shape = (clone_ds.RasterYSize, clone_ds.RasterXSize)
        clone_transform = clone_ds.GetGeoTransform()
        for label, dataset in [("model_ID2.map", model_id2_ds), ("dem_without_gla.tif", dem_ds)]:
            shape = (dataset.RasterYSize, dataset.RasterXSize)
            if shape != clone_shape:
                print(f"Existing {label} does not match clone.map shape; regenerating glacier module.")
                clone_ds = None
                model_id2_ds = None
                dem_ds = None
                return False
            if dataset.GetGeoTransform() != clone_transform:
                print(f"Existing {label} does not match clone.map transform; regenerating glacier module.")
                clone_ds = None
                model_id2_ds = None
                dem_ds = None
                return False

        clone_ds = None
        model_id2_ds = None
        dem_ds = None
        return True

    SCF_SUPPORT_OUTPUTS = ('scf_bands.tif', 'scf_weights.tif', 'scf_support.json')

    def _statistic_bands_number(self):
        value = getattr(self, 'statistic_bands_number', None)
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            number = 0
        if number < 1:
            raise ValueError(f"[Statistic] statistic_bands_number must be a whole number >= 1, got {value!r}.")
        return number

    def _scf_support_manifest(self):
        """Inputs of the SCF support; model maps by content (later stages rewrite their projection in place)."""
        from funcs import scf_support

        def content(name):
            path = os.path.join(self.model_input_folder, name)
            return {"file": name, "sha256": scf_support.file_sha256(path) if os.path.exists(path) else ""}

        active = self._basin_fraction_active()
        return {
            "stage": "scf_support",
            "version": scf_support.MANIFEST_VERSION,
            "method": scf_support.METHOD,
            "n_bands": self._statistic_bands_number(),
            "sliver": scf_support.SCF_MIN_NONGLAC_FRAC,
            "projection": self.projection,
            "clone": content('clone.map'),
            "dem": content('dem.map'),
            "model_id": content('model_ID.map'),
            "glacier_csv": content('glacier.csv'),
            "basin_fraction": content('basin_fraction.map') if active else {"enabled": False},
            "basin_polygon": content('basin_polygon.shp') if active else {"enabled": False},
            "glaciershp": self._path_signature(getattr(self, 'glaciershp', '')),
        }

    def create_scf_support(self):
        """SCF support: cells, weights and equal non-glacier-area bands shared by the model and the MODIS SCF."""
        from funcs import scf_support

        manifest = self._scf_support_manifest()
        outputs = [os.path.join(self.model_input_folder, name) for name in self.SCF_SUPPORT_OUTPUTS]
        reason = self._stage_manifest_reason("scf_support", manifest)
        if not all(os.path.exists(path) for path in outputs):
            reason = "outputs missing"
        if not reason:
            try:
                support = scf_support.read_scf_support(self.model_input_folder, n_bands=manifest["n_bands"])
            except scf_support.ScfSupportError as exc:
                print(f"Existing SCF support is not usable ({exc}); rebuilding it.")
                reason = f"existing support unusable: {exc}"
            else:
                print(f"Skip SCF support: existing scf_support.json matches the current inputs "
                      f"(id {support['scf_support_id'][:12]}).")
                self._mark("reused")
                return support
        self._mark("rebuilt", reason)
        self._clear_stage_outputs(outputs)
        self._remove_stage_manifest("scf_support")
        support = scf_support.build_scf_support(
            self.model_input_folder, manifest["n_bands"], basin_weighting=self._basin_fraction_active(),
            glaciershp=getattr(self, 'glaciershp', ''), epsg=self.projection)
        self._write_stage_manifest("scf_support", self._scf_support_manifest())
        return support

    def check_observations(self, support):
        """Stop when the observation package was built on another SCF support or glacier table."""
        problems = []
        for check in (lambda: mother_file_process.check_scf_observation_matches_support(self, support),
                      lambda: mother_file_process.check_gmb_observation_manifest(self)):
            try:
                check()
            except ValueError as exc:
                problems.append(str(exc))
        if problems:
            raise ValueError("Observation package out of date:\n  - " + "\n  - ".join(problems))
        print("Observation package matches the current SCF support and glacier table.")

    def check_reused_forcing(self):
        """prepare_forcing = no: the existing forcing must match the cfg (years, inputs, resampling, grid)."""
        ys, ye = int(self.forcing_cut[0]), int(self.forcing_cut[1])
        expected = [os.path.join(self.model_input_folder, 'forcing', name)
                    for name in (self.prcp_outname, self.tem_outname, self.tmax_outname, self.tmin_outname)]
        missing = [os.path.basename(p) for p in expected if not os.path.exists(p)]
        if missing:
            raise FileNotFoundError(
                f"[General] prepare_forcing = no, but the forcing files to reuse are missing in "
                f"{os.path.join(self.model_input_folder, 'forcing')}: {', '.join(missing)}. Set prepare_forcing = yes."
            )
        if not os.path.exists(self._stage_manifest_path("forcing")):
            raise FileNotFoundError(
                f"[General] prepare_forcing = no, but {self._stage_manifest_path('forcing')} is missing, so the "
                "existing forcing cannot be checked against the cfg. Set prepare_forcing = yes to rebuild it."
            )
        reason = self._stage_manifest_reason("forcing", self._forcing_manifest(
            ys, ye, self._forcing_clip_extent(), self._forcing_clip_extent(precipitation=True)))
        if reason:
            raise ValueError(
                f"[General] prepare_forcing = no, but the existing forcing was built with other settings: {reason}. "
                "Set prepare_forcing = yes to rebuild it, or restore the previous [Forcing]/[Database]/forcing_cut values."
            )
        print("Reused forcing matches the current cfg (.forcing_manifest.json).")

    @staticmethod
    def _coordinate_step(values, longitude=False):
        """Grid step [degree] of a 1-D coordinate (median absolute difference), or None."""
        steps = np.abs(np.diff(np.asarray(values, dtype='float64').ravel()))
        if longitude:
            steps = np.minimum(steps, np.abs(360.0 - steps))  # across the 0/360 seam
        steps = steps[np.isfinite(steps) & (steps > 0)]
        return float(np.median(steps)) if steps.size else None

    def _file_grid_step(self, path, uploaded_only=False):
        """Coarsest lon/lat step [degree] of a forcing NetCDF (with uploaded_only: of an uploaded file), or None."""
        import netCDF4
        steps = []
        try:
            with netCDF4.Dataset(path) as ds:
                if uploaded_only and 'user_upload' not in (getattr(ds, 'precipitation_source', None),
                                                           getattr(ds, 'temperature_source', None)):
                    return None
                for wanted, longitude in ((("lon", "longitude", "x"), True), (("lat", "latitude", "y"), False)):
                    var = next((ds.variables[n] for n in ds.variables if n.lower() in wanted
                                and ds.variables[n].ndim == 1 and ds.variables[n].size > 1), None)
                    step = self._coordinate_step(var[:], longitude) if var is not None else None
                    if step:
                        steps.append(step)
        except (OSError, RuntimeError, ValueError, KeyError):
            return None
        return max(steps) if steps else None

    def _uploaded_forcing_grid_step(self):
        """Coarsest lon/lat step [degree] of the uploaded forcing files, or None."""
        steps = []
        for name in ("prcp_file", "tem_file", "tmax_file", "tmin_file"):
            path = str(getattr(self, name, "") or "").strip()
            if not path or not os.path.isfile(path):
                continue
            step = self._file_grid_step(path, uploaded_only=True)
            if step:
                steps.append(step)
        return max(steps) if steps else None

    def _precipitation_grid_step(self):
        """Grid step [degree] of the precipitation file or of the native GEE product; None when unknown."""
        path = str(getattr(self, "prcp_file", "") or "").strip()
        if path and os.path.isfile(path):
            return self._file_grid_step(path)
        from hydroforcing.catalog import resolve
        product = resolve(path)
        if product is not None and product.backend == 'gee':
            from hydroforcing.gee import native_step
            return native_step(product.key, int(self.forcing_cut[0]))
        return None

    def _temperature_grid_step(self):
        """Grid step [degree] of the temperature file or of the native GEE product; None when unknown."""
        path = str(getattr(self, "tem_file", "") or "").strip()
        if path and os.path.isfile(path):
            return self._file_grid_step(path)
        from hydroforcing.temperature_catalog import selection
        product = selection([getattr(self, name, "") for name in ("tem_file", "tmin_file", "tmax_file")])
        if product is None:
            return None
        from hydroforcing.temperature import native_step
        return native_step(product.key, int(self.forcing_cut[0]))

    def _forcing_clip_extent(self, precipitation=False):
        """Lon/lat cut of the forcing (precipitation=True: of the precipitation) around the model extent."""
        info = self._get_mapinfo(self.clonemap84_file)
        extent = info['extent']
        # 0.3 degree buffer; uploaded forcing max(0.3, 1.5 x grid step), so one ring of cell centres
        # outside the model extent stays in the cut.
        buffer = forcing_cut_buffer(self._uploaded_forcing_grid_step())
        # Bilinear/cubic interpolation of a grid coarser than 0.2 degree needs that ring as well.
        method, grid_step = (('prcp_resample_meth', self._precipitation_grid_step) if precipitation
                             else ('tem_resample_meth', self._temperature_grid_step))
        if self._forcing_resampling()[method] in ('bilinear', 'cubic'):
            source_step = grid_step()
            if source_step and source_step > COARSE_FORCING_STEP_DEG:
                buffer = max(buffer, forcing_cut_buffer(source_step))
        # ncks needs one decimal to cut the NetCDF correctly
        return (round(extent[0] - buffer, 1), round(extent[1] - buffer, 1),
                round(extent[2] + buffer, 1), round(extent[3] + buffer, 1))

    def check_forcing_cut_coverage(self, ys, ye):
        """forcing_cut must lie inside the time axis of every raw forcing file."""
        import netCDF4

        problems = []
        for name in ("prcp_file", "tem_file", "tmax_file", "tmin_file"):
            path = str(getattr(self, name, "") or "").strip()
            if not path or not os.path.exists(path):
                continue
            try:
                with netCDF4.Dataset(path) as ds:
                    time_name = next((n for n in ds.variables if n.lower() in ("time", "t")), None)
                    if time_name is None:
                        continue
                    var = ds.variables[time_name]
                    if var.size == 0:
                        continue
                    units = getattr(var, "units", None)
                    calendar = getattr(var, "calendar", "standard")
                    first, last = netCDF4.num2date([var[0], var[-1]], units, calendar)
            except Exception as exc:  # noqa: BLE001
                print(f"Could not read the time axis of {path}: {exc}")
                continue
            if ys < first.year or ye > last.year:
                problems.append(f"{name} = {os.path.basename(path)} covers {first.year}-{last.year}")
            elif ye == last.year and (last.month, last.day) < (12, 31):
                run_log.warn(f"{name} ends on {last.year}-{last.month:02d}-{last.day:02d}; the model year {ye} "
                             "is incomplete in the forcing.")
        if problems:
            raise ValueError(
                f"[General] forcing_cut = [{ys}, {ye}] is outside the raw forcing period: " + "; ".join(problems) +
                ". Choose model years (ys/ye, spinupyears) inside the forcing period."
            )

    def get_forcing(self):
        """Daily precipitation and temperature forcing on the model grid (input/forcing/)."""
        self.prepare_precipitation_source()
        self.prepare_temperature_source()
        prcp_file = self.prcp_file
        prcp_outname = self.prcp_outname
        tem_file = self.tem_file
        tem_outname = self.tem_outname
        tmax_file = self.tmax_file
        tmax_outname = self.tmax_outname
        tmin_file = self.tmin_file
        tmin_outname = self.tmin_outname
        print('Temperature forcing is generated without pre-applied lapse correction; runtime [TGRADIENT] handles downscaling.')
        base_dem_tif = self.model_dem_tif
        ys = int(self.forcing_cut[0])
        ye = int(self.forcing_cut[1])
        final_outpath = os.path.join(self.model_input_folder, 'forcing')
        xmin, ymin, xmax, ymax = self._forcing_clip_extent()
        pxmin, pymin, pxmax, pymax = self._forcing_clip_extent(precipitation=True)

        program_path = self.program_path
        forcing_manifest = self._forcing_manifest(ys, ye, (xmin, ymin, xmax, ymax), (pxmin, pymin, pxmax, pymax))
        expected_forcing = [os.path.join(final_outpath, name) for name in (prcp_outname, tem_outname, tmax_outname, tmin_outname)]
        reason = self._stage_manifest_reason("forcing", forcing_manifest)
        if not all(os.path.exists(path) for path in expected_forcing):
            reason = "forcing files missing"
        if not reason:
            print("Skip forcing generation: existing forcing files match the current inputs, years and grid.")
            self._mark("reused")
            return
        self._mark("rebuilt", reason)
        self.check_forcing_cut_coverage(ys, ye)
        if not self.ncks_path:
            self.ncks_path = find_ncks()
        if not self.ncks_path:
            raise EnvironmentError("ncks (NCO) was not found; the forcing cut needs it (activate the conda environment).")
        # Written to forcing.tmp, which replaces forcing/ only when every worker succeeded.
        outpath = os.path.join(self.model_input_folder, 'forcing.tmp')
        self._clean_and_mk_dir(outpath)
        get_prcp_exe = os.path.join(self.source_path, 'forcing', 'create_prcp.py')
        get_tem_exe = os.path.join(self.source_path, 'forcing', 'create_temperature.py')

        prcp_args = [
            sys.executable, get_prcp_exe, prcp_file, base_dem_tif, outpath,
            prcp_outname, str(ys), str(ye), str(pxmin), str(pxmax), str(pymin),
            str(pymax), program_path,
        ]

        def temperature_args(source, outname):
            return [
                sys.executable, get_tem_exe, source, base_dem_tif, outpath,
                outname, str(ys), str(ye), str(xmin), str(xmax), str(ymin), str(ymax), program_path,
            ]

        forcing_commands = [
            ('temperature', temperature_args(tem_file, tem_outname)),
            ('tmax', temperature_args(tmax_file, tmax_outname)),
            ('tmin', temperature_args(tmin_file, tmin_outname)),
            ('precipitation', prcp_args),
        ]

        resampling = self._forcing_resampling()
        forcing_env = os.environ.copy()
        forcing_env['SPHY_TEM_RESAMPLING'] = resampling['tem_resample_meth']
        forcing_env['SPHY_PRCP_RESAMPLING'] = resampling['prcp_resample_meth']
        forcing_env['SPHY_PRCP_VALID_MASK'] = self.clonemap_file
        forcing_env['SPHY_TEM_VALID_MASK'] = self.clonemap_file
        # ncks next to the interpreter but not on PATH: make it visible to the workers.
        ncks_dir = os.path.dirname(self.ncks_path)
        if ncks_dir and ncks_dir not in forcing_env.get('PATH', '').split(os.pathsep):
            forcing_env['PATH'] = ncks_dir + os.pathsep + forcing_env.get('PATH', '')
        print(f"Forcing resampling: temperature={resampling['tem_resample_meth']}, precipitation={resampling['prcp_resample_meth']}")
        # SPHY_FORCING_WORKERS overrides [General] forcing_workers.
        workers_value = os.environ.get('SPHY_FORCING_WORKERS') or getattr(self, 'forcing_workers', 4) or 4
        try:
            workers = int(workers_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"forcing_workers / SPHY_FORCING_WORKERS must be a whole number, got {workers_value!r}.") from exc
        workers = max(1, min(workers, len(forcing_commands)))
        print(f'Running forcing generation with {workers} worker(s).')
        forcing_start_time = time.perf_counter()

        sys.stdout.flush()
        sys.stderr.flush()
        try:
            if workers == 1:
                for forcing_name, command in forcing_commands:
                    print(f'Start forcing: {forcing_name}')
                    single_start_time = time.perf_counter()
                    subprocess.run(command, check=True, env=forcing_env)
                    elapsed = time.perf_counter() - single_start_time
                    print(f'Completed forcing: {forcing_name} ({elapsed:.1f}s)')
            else:
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    start_times = {}
                    futures = {
                        executor.submit(subprocess.run, command, check=True, env=forcing_env): forcing_name
                        for forcing_name, command in forcing_commands
                    }
                    for future in futures:
                        start_times[future] = time.perf_counter()
                    for future in as_completed(futures):
                        forcing_name = futures[future]
                        try:
                            future.result()
                            elapsed = time.perf_counter() - start_times[future]
                            print(f'Completed forcing: {forcing_name} ({elapsed:.1f}s)')
                        except Exception as exc:
                            raise RuntimeError(f'Failed to generate {forcing_name} forcing.') from exc
            if getattr(self, "precipitation_provenance", None):
                self._write_forcing_provenance(
                    self.precipitation_provenance, os.path.join(outpath, "precipitation_source.json"), base_dem_tif,
                    resampling['prcp_resample_meth'],
                    {'model_reprojection_version': convert_nc.GEE_REPROJECT_VERSION,
                     'model_precipitation_file': prcp_outname},
                    self.gradient_downscale_flag, self.prcp_product_dem_file)
            if getattr(self, "temperature_provenance", None):
                self._write_forcing_provenance(
                    self.temperature_provenance, os.path.join(outpath, "temperature_source.json"), base_dem_tif,
                    resampling['tem_resample_meth'],
                    {'model_temperature_files': dict(tmean=tem_outname, tmin=tmin_outname, tmax=tmax_outname)},
                    self.temperature_downscale_flag, self.tem_product_dem_file)

            produced = [os.path.join(outpath, name) for name in (prcp_outname, tem_outname, tmax_outname, tmin_outname)]
            missing = [os.path.basename(p) for p in produced if not os.path.exists(p)]
            if missing:
                raise RuntimeError(f"Forcing workers finished but these files are missing: {missing}")
        except BaseException:
            shutil.rmtree(outpath, ignore_errors=True)
            print(f"Forcing generation failed; the previous {final_outpath} (if any) was kept.")
            raise
        self._remove_stage_manifest("forcing")
        if os.path.isdir(final_outpath):
            shutil.rmtree(final_outpath)
        os.replace(outpath, final_outpath)
        total_elapsed = time.perf_counter() - forcing_start_time
        print(f'All forcing finished in {total_elapsed:.1f}s')
        self._write_stage_manifest("forcing", forcing_manifest)

    def _write_forcing_provenance(self, source_json, out_json, model_dem, resampling, extra, flag, product_dem):
        """Provenance of a forcing product plus the model grid, resampling, files and elevation correction."""
        with open(source_json, encoding="utf-8") as handle:
            provenance = json.load(handle)
        with rasterio.open(model_dem) as grid:
            provenance['model_grid'] = {'crs': str(grid.crs), 'transform': list(grid.transform)[:6],
                                        'shape': list(grid.shape)}
        provenance['model_resampling'] = resampling
        provenance.update(extra)
        self._record_elevation_correction(provenance, flag, product_dem)
        with open(out_json, 'w', encoding='utf-8') as handle:
            json.dump(provenance, handle, indent=2)

    FORCING_RESAMPLING_METHODS = ('nearest', 'bilinear', 'cubic', 'average')

    def _forcing_resampling(self):
        """[Forcing] tem_resample_meth / prcp_resample_meth with validated defaults ('near' = 'nearest')."""
        methods = {}
        for key, default in (('tem_resample_meth', 'bilinear'), ('prcp_resample_meth', 'nearest')):
            value = str(getattr(self, key, None) or default).strip().lower()
            if value == 'near':
                value = 'nearest'
            if value not in self.FORCING_RESAMPLING_METHODS:
                raise ValueError(
                    f"[Forcing] {key} = {value!r} is not supported; choose one of {self.FORCING_RESAMPLING_METHODS}."
                )
            methods[key] = value
        return methods

    def _forcing_manifest(self, ys, ye, clip_extent, precipitation_clip_extent=None):
        # The precipitation extent is recorded only where it differs from the temperature one.
        wide = (precipitation_clip_extent is not None
                and [float(v) for v in precipitation_clip_extent] != [float(v) for v in clip_extent])
        return {
            "stage": "forcing",
            "precipitation_reprojection": convert_nc.PRECIPITATION_REPROJECT_VERSION,
            **({"gee_reprojection": convert_nc.GEE_REPROJECT_VERSION, "gee_srtm_validation": 1} if getattr(self, "precipitation_source", None) else {}),
            "version": 2,
            "resampling": self._forcing_resampling(),
            "years": [int(ys), int(ye)],
            "clip_extent": [float(v) for v in clip_extent],
            **({"precipitation_clip_extent": [float(v) for v in precipitation_clip_extent]} if wide else {}),
            "model_dem": self._path_signature(getattr(self, "model_dem_tif", "")),
            "inputs": {
                name: self._path_signature(getattr(self, name, ""))
                for name in ("prcp_file", "tem_file", "tmax_file", "tmin_file")
            },
            "outnames": [self.prcp_outname, self.tem_outname, self.tmax_outname, self.tmin_outname],
        }

    def get_sphy_runstuff(self):
        """Write Runmodel/standard_global.cfg (via a temporary file) and, with calibration_flag = 1, Run_calibration."""
        mother_file_process.set_attr(self)
        mother_file_process.copy_scripts2output(self)
        mother_file_process.set_global_attr_reporting(self)
        mother_file_process.set_global_attr_general(self)
        mother_file_process.check_barandun_validation_years(self)
        mother_file_process.check_gmb_inventory_area(self)
        mother_file_process.set_global_attr_glacier(self)
        mother_file_process.set_global_attr_snow(self)
        mother_file_process.set_global_attr_forcing(self)
        mother_file_process.write_precip_history(self)
        mother_file_process.set_forcing_correction_factors(self)
        mother_file_process.set_default_parameters(self)
        mother_file_process.set_global_attr_statistic(self)
        mother_file_process.set_global_attr_observation_uncertainty(self)
        mother_file_process.finalize_global_cfg(self)
        mother_file_process.set_global_attr_calibration(self)

    def _mark(self, status, reason=""):
        """Status of the running stage ("reused" | "rebuilt", reason), read by main() for the stage line."""
        self._stage_status = (status, reason)

    def _take_status(self):
        status = getattr(self, "_stage_status", ("rebuilt", ""))
        self._stage_status = ("rebuilt", "")
        return status

    def _get_mapinfo(self, fi):
        with rasterio.open(fi) as dataset:
            xres, yres = dataset.res
            return {'extent': dataset.bounds, 'crs': str(dataset.crs), 'nrow': dataset.height,
                    'ncol': dataset.width, 'xres': xres, 'yres': yres}

    def _stage_manifest_path(self, stage):
        return os.path.join(self.model_input_folder, f'.{stage}_manifest.json')

    # Files identified by content (SHA-256) up to this size (funcs/stage_manifest.content_signature)
    CONTENT_SIGNATURE_MAX_BYTES = 512 * 1024 * 1024

    def _path_signature(self, path_like, vector=False):
        """Signature of an input file (a .shp with its sidecars): path, size, mtime and, where cheap, content.

        vector=True adds the vector content hash (CRS, geometry, key attributes) of basin boundary files.
        manifest_diff ignores the paths, so a copied or moved build reuses every stage.
        """
        path_text = "" if path_like is None else str(path_like).strip()
        if path_text == "":
            return {"path": "", "exists": False, "files": []}

        path = Path(path_text).expanduser()
        if path.suffix.lower() == ".shp":
            stem = path.with_suffix("")
            candidates = [stem.with_suffix(ext) for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".qpj")]
        else:
            candidates = [path]
        out_folder = str(getattr(self, "out_folder", "") or "").strip()
        out_root = os.path.abspath(out_folder) if out_folder else None

        vector_sha = None
        if vector and is_vector_path(path) and os.path.exists(str(path)):
            vector_sha = vector_content_sha256(str(path))

        files = []
        for candidate in candidates:
            candidate_text = os.path.abspath(str(candidate))
            if os.path.exists(candidate_text):
                stat = os.stat(candidate_text)
                record = {
                    "path": candidate_text,
                    "size": int(stat.st_size),
                    "mtime_ns": int(stat.st_mtime_ns),
                }
                internal = out_root is not None and (candidate_text == out_root or
                                                     candidate_text.startswith(out_root.rstrip(os.sep) + os.sep))
                record.update(content_signature(candidate_text, stat.st_size, internal))
                if vector_sha:
                    record["vector_sha256"] = vector_sha
                files.append(record)
            else:
                files.append({
                    "path": candidate_text,
                    "exists": False,
                })

        return {
            "path": os.path.abspath(path_text),
            "exists": any("size" in item for item in files),
            "files": files,
        }

    def _read_stage_manifest(self, stage):
        manifest_path = self._stage_manifest_path(stage)
        if not os.path.exists(manifest_path):
            return None
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    def _stage_manifest_reason(self, stage, expected):
        """None when the stored manifest of a stage matches ``expected``, else a short reason."""
        existing = self._read_stage_manifest(stage)
        if existing is None:
            return "no manifest" if not os.path.exists(self._stage_manifest_path(stage)) else "manifest unreadable"
        return manifest_diff(existing, expected)

    def _stage_manifest_matches(self, stage, expected):
        return self._stage_manifest_reason(stage, expected) is None

    def _write_stage_manifest(self, stage, manifest):
        """Written after the outputs of a stage, so a manifest always describes complete outputs."""
        with open(self._stage_manifest_path(stage), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)

    def _remove_stage_manifest(self, stage):
        """Drop a stage manifest before the stage rewrites its outputs."""
        path = self._stage_manifest_path(stage)
        if os.path.exists(path):
            os.remove(path)

    @staticmethod
    def _source_crs(path):
        """CRS of a raster as 'EPSG:xxxx' / WKT; EPSG:4326 (with a note) when the file has none."""
        with rasterio.open(path) as src:
            crs = src.crs
        if crs is None:
            print(f"{path} has no CRS; assuming EPSG:4326 (longitude/latitude).")
            return 'EPSG:4326'
        epsg = crs.to_epsg()
        return f'EPSG:{epsg}' if epsg else crs.to_wkt()

    def _clear_stage_outputs(self, paths):
        for path in paths:
            for candidate in (path, f"{path}.aux.xml", f"{path}.xml", f"{path}.ovr"):
                if os.path.isdir(candidate) and not os.path.islink(candidate):
                    shutil.rmtree(candidate)
                elif os.path.exists(candidate):
                    os.remove(candidate)

    def _begin_manifest(self):
        if getattr(self, "local_network_mode", False):
            return {"stage": "begin", "version": 1, "mode": "local_network_bundle",
                    "bundle_identity": self.local_network_identity, "model_res": self.model_res,
                    "projection": self.projection}
        from funcs.ihu_routing import source_pairs
        pairs = source_pairs(self.merit_fdir_dir, self.merit_accum_dir, self._ensure_list(self.main_and_subbasin_shps))
        manifest = {
            "stage": "begin", "version": 1,
            "algorithm": ("center_mask_merit_bridge_source_scale_ihu_nested_v5"
                          if len(self._ensure_list(self.main_and_subbasin_shps)) > 1
                          else "center_mask_merit_bridge_source_scale_ihu_overlap_outlet_v4"),
            "model_res": self.model_res, "projection": self.projection,
            "flow_outlets": getattr(self, "flow_outlets", []),
            "basins": [self._path_signature(p, vector=True) for p in self._ensure_list(self.main_and_subbasin_shps)],
            "merit": [[self._path_signature(p) for p in pair] for pair in pairs],
            "reference": "positive_area_overlap",
            "iou_threshold": float(getattr(self, "basin_quality_iou_threshold", 0.85)),
            "area_tolerance": float(getattr(self, "basin_quality_area_tolerance", 0.25)),
            "area_abs_tolerance_cells": int(getattr(self, "basin_quality_area_abs_tolerance_cells", 10)),
        }
        # Majority-coverage share of the basin check; recorded only when not the default 0.5.
        majority = float(getattr(self, "basin_quality_majority_fraction", 0.5))
        if majority != 0.5:
            manifest["majority_fraction"] = majority
        if self._clone_cover_enabled():
            from funcs import clone_cover
            manifest["clone_cover_polygon"] = clone_cover.VERSION
        return manifest

    # Optional products of the static-map stage
    OPTIONAL_STATIC_MAPS = ('p_model_minus_nc_dem_diff.tif', 't_model_minus_nc_dem_diff.tif', 'dem_std.tif')

    def _static_map_outputs(self):
        names = [
            'root_field.map', 'root_sat.map', 'root_wilt.map', 'root_dry.map', 'root_ksat.map',
            'sub_field.map', 'sub_sat.map', 'sub_ksat.map', 'dem.map', 'landuse.map',
            'latitude.map', 'slope.map', 'dem.tif', 'dem84.tif',
            'p_model_minus_nc_dem_diff.tif', 't_model_minus_nc_dem_diff.tif', 'dem_std.tif',
        ]
        return [os.path.join(self.model_input_folder, name) for name in names]

    def _maps_manifest(self):
        static_inputs = [
            self.root_field_file, self.root_sat_file, self.root_wilt_file, self.root_dry_file,
            self.root_ksat_file, self.sub_field_file, self.sub_sat_file, self.sub_ksat_file,
            self.dem, self.landuse_file,
        ]
        return {
            "stage": "maps",
            "precipitation_reprojection": convert_nc.PRECIPITATION_REPROJECT_VERSION,
            **({"gee_reprojection": convert_nc.GEE_REPROJECT_VERSION, "gee_srtm_validation": 1} if getattr(self, "precipitation_source", None) else {}),
            "version": 1,
            "model_res": self.model_res,
            "projection": self.projection,
            "box_clone": self._path_signature(getattr(self, "box_clonemap_file", "")),
            "inputs": [self._path_signature(path) for path in static_inputs],
            "dem_resample_meth": self.dem_resample_meth,
            "dem_overview_level": "NONE",
            "dem_output_type": "Float32",
            "soil_resample_meth": self.soil_resample_meth,
            # Only a non-default soil product is recorded.
            **({"soil_source": self._soil_product().key, "soil_gravel_correction": self._soil_gravel_correction()}
               if self._soil_product() is not soil_catalog.DEFAULT else {}),
            "landuse_resample_meth": self.landuse_resample_meth,
            "latitude_source": "generated_from_model_grid_cell_centers",
            # No downscale flags: the DEM-difference rasters are rewritten on every run.
            "prcp_product_dem_file": self._path_signature(self.prcp_product_dem_file),
            "tem_product_dem_file": self._path_signature(self.tem_product_dem_file),
            # The product DEMs are averaged onto the forcing grid and resampled like the forcing.
            "product_dem_alignment": "forcing_grid_average_forcing_resampling_v3_exact_precipitation",
            "forcing_resampling": self._forcing_resampling(),
            "prcp_file": self._path_signature(getattr(self, "prcp_file", "")),
            "tem_file": self._path_signature(getattr(self, "tem_file", "")),
        }

    def _glacier_outputs(self):
        names = [
            'model_ID.map', 'model_ID2.map', 'glacier.csv', 'dem_without_gla.tif',
            'dem_without_gla84.tif', 'ID_Glacier_Relation_with_RGI.csv', 'glacier_tlapse.csv',
            'glacier_clip_summary.json', 'glacier_inventory.json',
        ]
        return [os.path.join(self.model_input_folder, name) for name in names]

    def _glacier_manifest(self):
        if self._basin_fraction_active():
            basin_fraction_signature = self._path_signature(os.path.join(self.model_input_folder, 'basin_fraction.map'))
        else:
            basin_fraction_signature = {"enabled": False}
        return {
            "stage": "glacier",
            "version": GLACIER_MANIFEST_VERSION,
            "basin_fraction": basin_fraction_signature,
            "basins": [self._path_signature(p, vector=True) for p in self._ensure_list(getattr(self, "main_and_subbasin_shps", []))],
            "model_res": self.model_res,
            "projection": self.projection,
            "clone": self._path_signature(getattr(self, "box_clonemap_file", "")),
            "model_dem": self._path_signature(os.path.join(self.model_input_folder, 'dem.map')),
            "high_dem": self._path_signature(self.high_dem),
            "glaciershp": self._path_signature(self.glaciershp),
            "dbcovershp": self._path_signature(self.dbcovershp),
            "ice_depth_file": self._path_signature(self.ice_depth_file),
            "glacier_resolution": self.glacier_resolution,
            "glacier_tem_lapse": self.glacier_tem_lapse,
        }

    def _create_basic_basin_maps_from_station(self, temp_folder):
        """station.map, sub_basins.map and clone.map of the model from the stations and the LDD."""
        station_map = os.path.join(temp_folder, 'station.map')
        if not os.path.exists(station_map):
            raise FileNotFoundError(f"Station map '{station_map}' not found.")

        self._set_projection(station_map)
        station_copy = self._copy_to_desfolder(station_map, self.model_input_folder)
        self._set_projection(station_copy)

        ldd_map = os.path.join(temp_folder, 'box_ldd_repair.map')
        subbasins_map = os.path.join(temp_folder, 'sub_basins.map')
        outlet = pcr.readmap(station_map)
        PCRaster_Processing.PCR2PCR(ldd_map, subbasins_map, 'Boolean', input_nodata=255, output_nodata=0, outlet=outlet).get_subbasins()
        self._set_projection(subbasins_map)
        subbasins_copy = self._copy_to_desfolder(subbasins_map, self.model_input_folder)
        self._set_projection(subbasins_copy)

        clone_map = os.path.join(temp_folder, 'clone.map')
        PCRaster_Processing.PCR2PCR(subbasins_map, clone_map, 'Boolean', input_nodata=255, output_nodata=999).reclassify_range(1, 1000, 1)
        self._set_projection(clone_map)
        clone_copy = self._copy_to_desfolder(clone_map, self.model_input_folder)
        self._set_projection(clone_copy)
        self.clonemap_file = clone_copy

        print(f"Basin maps written to {self.model_input_folder}: station.map, sub_basins.map, clone.map "
              f"(copies in {temp_folder}).")

        return {
            'station': station_copy,
            'sub_basins': subbasins_copy,
            'clone': clone_copy,
        }

    def _clean_and_mk_dir(self, dirpath):
        if os.path.isdir(dirpath):
            shutil.rmtree(dirpath)
        elif os.path.lexists(dirpath):
            os.remove(dirpath)
        os.mkdir(dirpath)

    def _translate_to_tif(self, file, outputType=gdalconst.GDT_Float64):
        """GeoTIFF copy of a .map file next to it; other files are returned unchanged."""
        if not file.endswith('.map'):
            return file
        outfile = file.replace('.map', '.tif')
        gdal.Translate(outfile, file, options=gdal.TranslateOptions(outputType=outputType))
        return outfile

    def _set_projection(self, file_path):
        """Set the model projection (EPSG self.projection) on a raster in place."""
        dataset = gdal.Open(file_path, gdal.GA_Update)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(self.projection)
        dataset.SetProjection(srs.ExportToWkt())
        dataset = None

    def _copy_projection(self, reference_path, target_path):
        """Copy projection metadata between rasters on the same grid."""
        reference = gdal.Open(reference_path, gdal.GA_ReadOnly)
        if reference is None:
            raise FileNotFoundError(f"Reference raster not found: {reference_path}")
        projection = reference.GetProjection()
        reference = None
        if not projection:
            raise ValueError(f"Reference raster has no projection: {reference_path}")

        target = gdal.Open(target_path, gdal.GA_Update)
        if target is None:
            raise FileNotFoundError(f"Target raster not found: {target_path}")
        target.SetProjection(projection)
        target = None

    def _copy_to_desfolder(self, file, outpath):
        filename = os.path.basename(file)
        destination = os.path.join(outpath, filename)
        shutil.copy(file, destination)
        return destination

    def _create_folder(self, folder_path, checkexist=True):
        """Create the output folder; an existing one is reused (o) or deleted and recreated (d)."""
        if not folder_path.endswith('/'):
            folder_path += '/'

        if checkexist and os.path.exists(folder_path):
            # SPHY_EXISTING_OUTPUT_ACTION or [General] existing_output_action; without a terminal: reuse
            env_choice = os.environ.get("SPHY_EXISTING_OUTPUT_ACTION", "").strip().lower()
            cfg_choice = ""
            if self.config.has_option("General", "existing_output_action"):
                cfg_choice = self.config.get("General", "existing_output_action").strip().lower()
            choice = env_choice or cfg_choice
            if choice in ("o", "d"):
                user_input = choice
            elif sys.stdin is not None and sys.stdin.isatty():
                print("\n" + "=" * 84)
                print("== OUTPUT FOLDER ALREADY EXISTS ==")
                print("Choose [o] to overwrite files in-place or [d] to delete and recreate the folder.")
                print("If you choose [o], existing products (routing, static maps, glacier, forcing)")
                print("are reused when their stage manifests match the current cfg.")
                print("=" * 84)
                user_input = input(f"The folder {folder_path} already exists. Overwrite files (o) or delete and recreate the folder (d)? [o/d]: ")
            else:
                user_input = "o"
                print("No interactive input detected; defaulting to overwrite/reuse.")

            if user_input.lower() == 'o' or user_input == '':
                print(f"Existing output folder {folder_path}: products are reused when their manifests match "
                      f"({'SPHY_EXISTING_OUTPUT_ACTION' if env_choice else 'existing_output_action'} = o).")
            elif user_input.lower() == 'd':
                self._assert_deletable_model_folder(folder_path)
                shutil.rmtree(folder_path)
                os.makedirs(folder_path)
                print(f"{folder_path} has been deleted and recreated.")
        else:
            try:
                os.makedirs(folder_path, exist_ok=(not checkexist))
                print(f"Created folder: {folder_path}")
            except FileExistsError:
                pass

        return folder_path

    MODEL_FOLDER_MARKERS = ('sphy.py', 'standard_global.cfg', 'input', 'Run_calibration')

    def _assert_deletable_model_folder(self, folder_path):
        """Refuse to delete anything but a model folder (named Runmodel or holding model files).

        The folder must not contain the cfg, the program, the working directory or the home folder.
        """
        target = Path(folder_path).expanduser().resolve()
        protected = [Path(self.cfg_path).resolve().parent, PROJECT_ROOT.resolve(), Path.cwd().resolve(),
                     Path.home().resolve()]
        for path in protected:
            if path == target or target in path.parents:
                raise RuntimeError(
                    f"Refusing to delete {target}: it contains {path}. Check out_folder in {self.cfg_path} "
                    "(a ' #' or ' ;' in a path starts an inline comment)."
                )
        looks_like_model = target.name == 'Runmodel' or any(
            (target / marker).exists() for marker in self.MODEL_FOLDER_MARKERS)
        if not looks_like_model or len(target.parts) < 3:
            raise RuntimeError(
                f"Refusing to delete {target}: it is not a model output folder (named Runmodel or holding "
                f"{', '.join(self.MODEL_FOLDER_MARKERS)}). Check out_folder in {self.cfg_path}."
            )

    def _create_folder_skip(self, folder_path):
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            print(f"Folder '{folder_path}' has been created.")
        else:
            print(f"Folder '{folder_path}' already exists, skipping creation.")
        return os.path.join(folder_path, '')

    def remove_temp_folder(self):
        shutil.rmtree(self.temp_folder)

    def _ensure_list(self, variable):
        """A list from a list, a list literal string, a single value or None."""
        if isinstance(variable, list):
            return variable
        if isinstance(variable, str):
            if variable.strip().startswith('[') and variable.strip().endswith(']'):
                try:
                    import ast
                    processed_list = ast.literal_eval(variable)
                    return processed_list if isinstance(processed_list, list) else [variable]
                except (SyntaxError, ValueError):
                    return [variable]
            return [variable]
        if variable is None:
            return []
        return [variable]


def cfg_yes_no(value, default=False, name='cfg value'):
    """yes/no of a cfg switch: blank or missing gives ``default``; typos raise (config_values.parse_bool)."""
    return config_values.parse_bool(value, name, default=default)


def find_ncks():
    """Path of the NCO ``ncks`` executable: PATH first, then the folder of the Python interpreter."""
    found = shutil.which("ncks")
    if found:
        return found
    python_bin = os.path.dirname(os.path.abspath(sys.executable))
    for name in ("ncks", "ncks.exe"):
        candidate = os.path.join(python_bin, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def gdal_resampling_name(value, key='resample_meth'):
    """GDAL resampling name of a static-map setting; 'nearest' is accepted for 'near'."""
    text = str(value or '').strip().lower()
    if text == 'nearest':
        return 'near'
    if not text:
        raise ValueError(f"[Database] {key} is blank; use near (nearest), bilinear, cubic, average or mode.")
    return text


# Version of .glacier_manifest.json; models with an older glacier manifest are rebuilt.
GLACIER_MANIFEST_VERSION = 7

BOOTSTRAP_ENV = "SPHY_PREPROCESS_BOOTSTRAP"


def is_bootstrap_pass():
    """True in the observation bootstrap pass (set by Basin_delineator/delineator/sphy_runner.py)."""
    return os.environ.get(BOOTSTRAP_ENV, "").strip().lower() in ("1", "yes", "true", "y")


def run_stage(log, name, function, *args, status_from=None, **kwargs):
    """Run one stage, print its one-line status (reused | rebuilt (reason) | seconds) and return its result."""
    start = time.perf_counter()
    first_warning = len(getattr(log, "warnings", []) or [])
    try:
        result = function(*args, **kwargs)
    except BaseException as exc:
        log.stage(name, "failed", f"{type(exc).__name__}: {exc}", time.perf_counter() - start)
        raise
    outcome = status_from() if status_from else None
    status, reason = outcome if isinstance(outcome, tuple) and len(outcome) == 2 else ("done", "")
    log.stage(name, status, reason, time.perf_counter() - start)
    # Warnings of a stage are kept with the build; a reused stage repeats them (run_log).
    record = getattr(log, "record_stage_warnings", None)
    if record is not None:
        record(name, status, first_warning)
    return result


def main(cfg_path=None):
    """Run the whole preprocess for one cfg (CLI: python src/main.py <cfg>)."""
    log = run_log.LOG
    build = SphyPreprocess(cfg_path)
    if hasattr(log, "use_stage_warnings") and isinstance(getattr(build, "model_input_folder", None), str) \
            and os.path.isdir(build.model_input_folder):
        log.use_stage_warnings(build.model_input_folder)
    prepare_glacier, prepare_forcing = build.prepare_glacier, build.prepare_forcing
    input_folder = getattr(build, "model_input_folder", None)
    had_routing_grid = (isinstance(input_folder, str) and input_folder != ""
                        and os.path.exists(os.path.join(input_folder, ".begin_manifest.json")))
    run_stage(log, "begin (routing grid)", build.begin, status_from=build._take_status)
    # A rebuilt routing grid sets the results of the previous model aside (below).
    routing_rebuilt = had_routing_grid and bool(log.stages) and log.stages[-1].get("status") == "rebuilt"
    run_stage(log, "basin_fraction", build.create_basin_fraction, status_from=build._take_status)
    if not prepare_glacier:
        # Reused glacier inputs are checked before the long stages start.
        run_stage(log, "glacier products check", lambda: (build.check_reused_glacier_products(),
                                                          build.check_reused_glacier_inputs()),
                  status_from=lambda: ("checked", "prepare_glacier = no"))

    run_stage(log, "static maps", build.get_all_maps, status_from=build._take_status)

    if prepare_glacier:
        run_stage(log, "glacier", build.create_glacier_maps, status_from=build._take_status)
    else:
        run_stage(log, "glacier", build.check_reused_glacier_manifest,
                  status_from=lambda: ("reused", "prepare_glacier = no, manifest matches the cfg"))
    support = run_stage(log, "scf_support", build.create_scf_support, status_from=build._take_status)
    # Observation package against the products, before the forcing and the model cfg
    if is_bootstrap_pass():
        log.stage("observation check", "skipped",
                  "observation bootstrap pass; the observations are built next and checked in the final pass")
    elif build.calibration_flag == 0 and not str(getattr(build, 'observation_file', '') or '').strip():
        log.stage("observation check", "skipped", "plain model: observations disabled")
    else:
        run_stage(log, "observation check", build.check_observations, support,
                  status_from=lambda: ("checked", ""))

    if prepare_forcing:
        run_stage(log, "forcing", build.get_forcing, status_from=build._take_status)
    elif is_bootstrap_pass():
        # The model years are known only with the observations: the final pass builds the forcing.
        log.stage("forcing", "skipped", "observation bootstrap pass; the final pass builds or checks the forcing")
    else:
        run_stage(log, "forcing", build.check_reused_forcing,
                  status_from=lambda: ("reused", "prepare_forcing = no, manifest matches the cfg"))

    if is_bootstrap_pass():
        # Provisional model years and no forcing: the model cfg is written only by the final pass.
        log.stage("model files (standard_global.cfg, Run_calibration)", "skipped",
                  "observation bootstrap pass; the final pass writes the model files")
        return _finish_preprocess(build, log, prepare_glacier, prepare_forcing)
    run_stage(log, "model files (standard_global.cfg, Run_calibration)", build.get_sphy_runstuff,
              status_from=lambda: ("written", "" if build.calibration_flag else "calibration_flag = 0: no Run_calibration"))
    # A changed model (inputs, cfg, runtime code or observations) sets the previous results aside.
    identity = _set_previous_results_aside(build, routing_rebuilt)
    if identity is not None:
        previous_results.write_identity(build.model_input_folder, identity)
    if not cfg_yes_no(getattr(build, 'prepare_calibration_files', 'yes'), default=True, name='[General] prepare_calibration_files'):
        print("Generated the SPHY run files only ([General] prepare_calibration_files = no): "
              "Runmodel/Run_calibration was not touched and no PEST files were regenerated.")

    return _finish_preprocess(build, log, prepare_glacier, prepare_forcing)


def _set_previous_results_aside(build, routing_rebuilt):
    """Archive results when effective inputs, configuration, runtime or observations changed."""
    out_folder, input_folder = getattr(build, "out_folder", None), getattr(build, "model_input_folder", None)
    if not isinstance(out_folder, str) or not isinstance(input_folder, str) or not os.path.isdir(input_folder):
        return None
    observation_file = getattr(build, "observation_file", "")
    windows = getattr(build, "observation_sheetname_date", "")
    identity, _ = previous_results.archive_if_model_changed(
        out_folder, input_folder,
        observation_file if isinstance(observation_file, str) else "",
        windows if isinstance(windows, (str, dict)) else "",
        routing_rebuilt=routing_rebuilt)
    return identity


def _finish_preprocess(build, log, prepare_glacier, prepare_forcing):
    """Remove the temporary folder, write preprocess_summary.json and print the summary."""
    build.remove_temp_folder()
    input_folder = getattr(build, 'model_input_folder', None)
    if isinstance(input_folder, str) and os.path.isdir(input_folder):
        summary_path = os.path.join(input_folder, 'preprocess_summary.json')
        log.write(summary_path, {"cfg": str(getattr(build, 'cfg_path', '')), "out_folder": str(getattr(build, 'out_folder', '')),
                                 "prepare_glacier": prepare_glacier, "prepare_forcing": prepare_forcing,
                                 "calibration_flag": int(getattr(build, 'calibration_flag', 0) or 0),
                                 **({"barandun_validation": build.barandun_validation}
                                    if getattr(build, 'barandun_validation', None) else {})})
        print(f"Summary written to {summary_path}")
    print("\n".join(log.summary_lines()))
    return build


if __name__ == "__main__":
    main()
