"""Observation packages and the generated SPHY preprocess cfg files."""

from __future__ import annotations

import os
import ast
import re
import json
from pathlib import Path

import config
from config import (
    GEE_SNOW_ELEV_BANDS,
    GEE_SNOW_END_YEAR,
    GEE_SNOW_START_YEAR,
    GENERATE_ISOLATED_HYDROMODEL,
    GMB_END_YEAR,
    GMB_START_YEAR,
    OUTPUT_DIR,
)

SCF_EXCLUDE_GLACIER = getattr(config, "SCF_EXCLUDE_GLACIER", True)
GEE_SNOW_COLLECTION = getattr(config, "GEE_SNOW_COLLECTION", "MODIS/061/MOD10A1+MYD10A1")
HYDROMODEL_OUTPUT_DIR = getattr(config, "HYDROMODEL_OUTPUT_DIR", "")

from delineator.config_values import clone_cover_decision, normalize_path_text, parse_bool, read_cfg  # noqa: E402
from delineator.help_prepare_observations import prepare_observations  # noqa: E402
from funcs import scf_support as sphy_scf_support  # noqa: E402  (src/ is on sys.path via help_prepare_observations)
from funcs.stage_manifest import _file_records_equal, file_sha256, is_product_record, vector_content_sha256  # noqa: E402
from delineator.modis_pixels import SCOPE_NON_GLACIER, SCOPE_WHOLE_BASIN, resolve_snow_end_year  # noqa: E402
from delineator.outlet_table import PREPARE_COL, normalize_outlet_columns  # noqa: E402
from delineator.prepare_SPHYpreprocessCFG import _calibration_choice, prepare_SPHYpreprocessCFG  # noqa: E402
from delineator.scf_tools import support_collection_ids  # noqa: E402
from delineator.sphy_runner import run_generated_preprocess_cfgs  # noqa: E402

# None or blank: the latest complete MODIS year.
GEE_SNOW_END_YEAR = resolve_snow_end_year(GEE_SNOW_END_YEAR)

SPHY_GLACIER_PRODUCTS = (
    "clone.map",
    "glacier.csv",
    "model_ID.map",
    "model_ID2.map",
    "dem_without_gla.tif",
    "dem_without_gla84.tif",
)
# SCF support written by the preprocess stage create_scf_support after the glacier stage.
SCF_SUPPORT_PRODUCTS = (
    "scf_bands.tif",
    "scf_weights.tif",
    "scf_support.json",
)


# Glacier manifest version written by src/main.py.
GLACIER_MANIFEST_VERSION = 7


def _basin_fraction_expected(general) -> bool:
    """Mirror of SphyPreprocess._basin_fraction_enabled for a generated cfg."""
    setting = str(general.get("basin_fraction_weighting", "yes") or "yes").strip().lower()
    if setting in {"on", "off"}:
        return setting == "on"
    return parse_bool(setting, "[General] basin_fraction_weighting")


def required_glacier_products(cfg_path: str) -> tuple[str, ...]:
    """Glacier-stage products observations need; basin_fraction.map when weighting is on."""
    cfg = read_cfg(cfg_path)
    if cfg.has_section("General") and _basin_fraction_expected(cfg["General"]):
        return SPHY_GLACIER_PRODUCTS + ("basin_fraction.map",)
    return SPHY_GLACIER_PRODUCTS


def required_sphy_products(cfg_path: str) -> tuple[str, ...]:
    """SPHY products observations need: glacier-stage products and the SCF support."""
    return required_glacier_products(cfg_path) + SCF_SUPPORT_PRODUCTS


def scf_support_change_reason(cfg_path: str) -> str | None:
    """Why input/scf_support.json cannot serve the observations of this cfg (band count, rasters, model maps), or None."""
    input_dir = Path(cfg_path).parent / "Runmodel" / "input"
    missing = [name for name in SCF_SUPPORT_PRODUCTS if not (input_dir / name).exists()]
    if missing:
        return "SCF support not built yet (missing " + ", ".join(missing) + ")"
    try:
        support = json.loads((input_dir / "scf_support.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"scf_support.json unreadable: {exc}"
    cfg = read_cfg(cfg_path)
    wanted = cfg.get("Statistic", "statistic_bands_number", fallback="").strip() if cfg.has_section("Statistic") else ""
    n_bands = int(float(wanted)) if wanted else None
    if n_bands is not None and str(support.get("n_bands")) != str(n_bands):
        return f"SCF support has {support.get('n_bands')} band(s), statistic_bands_number = {wanted}"
    reason = sphy_scf_support.support_change_reason(input_dir, n_bands=n_bands)
    return f"SCF support not usable: {reason}" if reason else None


def observations_enabled(config_df) -> bool:
    """Observations and SPHY models are built when any outlet has prepare_sphy_observations=yes."""
    return _has_prepare_yes_rows(config_df)


def isolated_hydromodel_enabled() -> bool:
    return parse_bool(GENERATE_ISOLATED_HYDROMODEL, "GENERATE_ISOLATED_HYDROMODEL")


def hydromodel_dirname() -> str:
    if isolated_hydromodel_enabled():
        return "HydroModel_IsolatedBasins"
    return "HydroModel"


def hydromodel_mode_label() -> str:
    if isolated_hydromodel_enabled():
        return "isolated basins"
    return "standard grouped basins"


def _as_bool(value: object, name: str = "SCF_EXCLUDE_GLACIER") -> bool:
    return parse_bool(value, name)


def _normalize_output_root(path_like: str) -> str:
    text = normalize_path_text(path_like)
    if re.match(r"^[A-Za-z]:/", text):
        return text
    return os.path.abspath(os.path.expanduser(text))


def _blank_path(value: object) -> bool:
    if value is None:
        return True
    return str(value).strip() == ""


def _has_prepare_yes_rows(config_df) -> bool:
    config_df = normalize_outlet_columns(config_df)
    if PREPARE_COL not in config_df.columns:
        print(f"Warning: the outlet table has no {PREPARE_COL} column; no observations or SPHY models are built.")
        return False
    ids = config_df["id"] if "id" in config_df.columns else config_df.index
    flags = [parse_bool(value, f"{PREPARE_COL} of outlet {oid}", default=False)
             for oid, value in zip(ids, config_df[PREPARE_COL])]
    return any(flags)


def _check_scf_collection(config_df) -> None:
    """Refuse a non-daily snow product before any preprocess pass when a model calibrates SCF."""
    if not hasattr(config_df, "columns"):
        return
    config_df = normalize_outlet_columns(config_df)
    if PREPARE_COL not in config_df.columns:
        return
    for _, row in config_df.iterrows():
        if not parse_bool(row[PREPARE_COL], f"{PREPARE_COL} of outlet {row.get('id')}", default=False):
            continue
        if _calibration_choice(row, "scf") == "yes":
            support_collection_ids(GEE_SNOW_COLLECTION)
            return


def _current_file_record(item: dict, directory, product_dir) -> dict:
    """Current record of the file a manifest record describes; preprocess products are looked up in product_dir."""
    recorded = str(item.get("path", ""))
    if directory is None:
        directory = product_dir if is_product_record(item) else os.path.dirname(recorded)
    path = os.path.join(str(directory), os.path.basename(recorded))
    if not os.path.exists(path):
        return {"path": path, "exists": False}
    stat = os.stat(path)
    record = {"path": path, "size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}
    if "sha256" in item:
        record["sha256"] = file_sha256(path)
    if item.get("vector_sha256"):
        # Basin boundary: geometry and key attributes, not the file bytes.
        stem, suffix = os.path.splitext(path)
        vector_path = stem + ".shp" if suffix.lower() in (".shx", ".dbf", ".prj", ".cpg", ".qpj") else path
        vector_sha = vector_content_sha256(vector_path)
        if vector_sha:
            record["vector_sha256"] = vector_sha
    return record


def _local_bundle_change_reason(general, folder, manifest, directory):
    """Local imports must match their validated bundle and downstream products."""
    try:
        import numpy as np
        import rasterio
        from funcs.local_network_bundle import load_local_network_bundle
        bundle = load_local_network_bundle(directory)
        if manifest.get("mode") != "local_network_bundle" or manifest.get("bundle_identity") != bundle["identity"]:
            return "local network bundle identity changed"
        if float(general["model_res"]) != bundle["resolution"]:
            return "local network model resolution changed"
        for name, expected, missing in [("clone.map", bundle["clone"], 0),
                                        ("ldd.map", bundle["ldd"], 255),
                                        ("station.map", bundle["station"], 0)]:
            with rasterio.open(folder / name) as src:
                if src.crs != bundle["crs"] or src.transform != bundle["transform"]:
                    return "local network output grid changed: " + name
                if not np.array_equal(src.read(1, masked=True).filled(missing), expected):
                    return "local network output changed: " + name
        # A matching bundle still needs the preprocess validation of its dependent products.
        return "local network import: bootstrap configuration and glacier validation required"
    except Exception as exc:
        return "local network bundle or outputs invalid: " + str(exc)


def routing_grid_change_reason(cfg_path: str) -> str | None:
    """Why the glacier products of this cfg cannot be reused (routing grid inputs changed), or None."""
    cfg = read_cfg(cfg_path)
    general = cfg["General"]
    folder = Path(cfg_path).parent / "Runmodel" / "input"
    begin_path = folder / ".begin_manifest.json"
    glacier_path = folder / ".glacier_manifest.json"
    if not begin_path.exists():
        return f"no routing manifest yet ({begin_path.name} missing)"
    try:
        manifest = json.loads(begin_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"routing manifest unreadable: {exc}"
    local_bundle = str(general.get("local_network_bundle", "") or "").strip()
    if local_bundle:
        return _local_bundle_change_reason(general, folder, manifest, local_bundle)
    if float(general["model_res"]) != float(manifest["model_res"]):
        return f"model_res {manifest['model_res']} -> {general['model_res']}"
    try:
        basin_paths = ast.literal_eval(general["main_and_subbasin_shps"])
    except (ValueError, SyntaxError) as exc:
        return f"main_and_subbasin_shps unreadable: {exc}"
    expected_algorithm = ("center_mask_merit_bridge_source_scale_ihu_nested_v5" if len(basin_paths) > 1
                          else "center_mask_merit_bridge_source_scale_ihu_overlap_outlet_v4")
    if manifest.get("algorithm") != expected_algorithm:
        return f"routing algorithm {manifest.get('algorithm')!r} -> {expected_algorithm!r}"
    if json.loads(general.get("flow_outlets", "[]")) != manifest.get("flow_outlets", []):
        return "flow_outlets changed"
    # File names, not absolute paths, so a moved build keeps its manifests.
    basin_names = [os.path.basename(str(p)) for p in basin_paths]
    if basin_names != [os.path.basename(str(item.get("path", ""))) for item in manifest.get("basins", [])]:
        return "basin shapefile list changed"
    for key, setting, default in (("iou_threshold", "basin_quality_iou_threshold", .85),
                                   ("area_tolerance", "basin_quality_area_tolerance", .25),
                                   ("area_abs_tolerance_cells", "basin_quality_area_abs_tolerance_cells", 10)):
        if key not in manifest:
            return f"routing manifest lacks {key}"
        if float(manifest[key]) != float(general.get(setting, default)):
            return f"{setting} {manifest[key]} -> {general.get(setting, default)}"
    # Recorded only when it differs from the default 0.5.
    majority = float(general.get("basin_quality_majority_fraction", 0.5) or 0.5)
    if float(manifest.get("majority_fraction", 0.5)) != majority:
        return f"basin_quality_majority_fraction {manifest.get('majority_fraction', 0.5)} -> {majority}"
    # Recorded only when the clone cover is used (same decision as SphyPreprocess._clone_cover_enabled).
    cover, _ = clone_cover_decision(
        parse_bool(general.get("clone_cover_polygon", "yes") or "yes", "[General] clone_cover_polygon"),
        _basin_fraction_expected(general), len(basin_paths))
    if bool(manifest.get("clone_cover_polygon", False)) != cover:
        return f"clone_cover_polygon {bool(manifest.get('clone_cover_polygon', False))} -> {cover}"
    if cover:
        from funcs import clone_cover
        if manifest.get("clone_cover_polygon") != clone_cover.VERSION:
            return f"clone cover version {manifest.get('clone_cover_polygon')!r} -> {clone_cover.VERSION}"
    pairs = manifest.get("merit", [])
    if not glacier_path.exists():
        return f"glacier products not built yet ({glacier_path.name} missing)"
    try:
        glacier = json.loads(glacier_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"glacier manifest unreadable: {exc}"
    version = glacier.get("version")
    if not isinstance(version, int) or version < GLACIER_MANIFEST_VERSION:
        return f"glacier manifest version {version!r} -> {GLACIER_MANIFEST_VERSION}"
    fraction_path = folder / ".basin_fraction_manifest.json"
    if not fraction_path.exists():
        return f"basin fraction not built yet ({fraction_path.name} missing)"
    try:
        fraction = json.loads(fraction_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"basin fraction manifest unreadable: {exc}"
    expected_fraction = _basin_fraction_expected(general)
    if bool(fraction.get("enabled")) != expected_fraction:
        return f"basin_fraction_weighting enabled {bool(fraction.get('enabled'))} -> {expected_fraction}"
    # (signature, folder that holds the files now): a moved build or database is not a change.
    located = [(signature, os.path.dirname(os.path.abspath(str(path))))
               for signature, path in zip(manifest.get("basins", []), basin_paths)]
    located += [(item, general[key]) for pair in pairs
                for item, key in zip(pair, ("merit_fdir_dir", "merit_accum_dir"))]
    located += [(item, None) for item in (glacier["clone"], glacier["model_dem"])]
    located += [(item, None) for item in (fraction.get("clone"), glacier.get("basin_fraction"))
                if isinstance(item, dict) and item.get("files")]
    for signature, directory in located:
        for item in signature.get("files", []):
            current = _current_file_record(item, directory, folder)
            if _file_records_equal(item, current):
                continue
            name = os.path.basename(current["path"])
            if "size" not in item:
                return f"{name} appeared after the routing grid was built"
            if "size" not in current:
                return f"{name} no longer exists"
            return f"{name} was modified after the routing grid was built"
    return None


# Reason of an IHU target whose products are current: the bootstrap pass only checks them.
IHU_VERIFY_REASON = "IHU routing: the bootstrap pass re-verifies the begin/static/glacier manifests"


def _verify_only(reasons: list[str]) -> bool:
    return reasons == [IHU_VERIFY_REASON]


def glacier_products_status(cfg_path: str) -> tuple[bool, list[str]]:
    """(needs a bootstrap preprocess pass, reasons) for one generated cfg."""
    input_dir = Path(cfg_path).parent / "Runmodel" / "input"
    reasons: list[str] = []
    missing = [name for name in required_glacier_products(cfg_path) if not (input_dir / name).exists()]
    if missing:
        reasons.append("missing " + ", ".join(missing))
    change = routing_grid_change_reason(cfg_path)
    if change:
        reasons.append(change)
    scf_change = scf_support_change_reason(cfg_path)
    if scf_change:
        reasons.append(scf_change)
    if not reasons:
        # IHU re-enters the bootstrap so the stage manifests verify every source input.
        reasons.append(IHU_VERIFY_REASON)
    return bool(reasons), reasons


def _missing_sphy_glacier_products(cfg_paths: list[str]) -> list[str]:
    """Targets whose glacier-stage products are absent or stale, with the reason."""
    missing: list[str] = []
    for cfg_path in cfg_paths:
        input_dir = Path(cfg_path).parent / "Runmodel" / "input"
        for filename in required_glacier_products(cfg_path):
            if not (input_dir / filename).exists():
                missing.append(str(input_dir / filename))
        change = routing_grid_change_reason(cfg_path)
        if change:
            missing.append(f"{input_dir} (routing/grid changed: {change}; rebuild glacier inputs before observations)")
    return missing


def _cfgs_missing_sphy_glacier_products(cfg_paths: list[str], verify_only: list[str] | None = None) -> list[str]:
    """Targets that need the bootstrap pass; those that only need a manifest check also go to verify_only."""
    cfgs_to_run: list[str] = []
    for cfg_path in cfg_paths:
        needs_run, reasons = glacier_products_status(cfg_path)
        target = Path(cfg_path).parent.name
        if needs_run and _verify_only(reasons):
            print(f"Glacier products for '{target}': check ({IHU_VERIFY_REASON}; valid products are reused)")
            cfgs_to_run.append(cfg_path)
            if verify_only is not None:
                verify_only.append(cfg_path)
        elif needs_run:
            print(f"Glacier products for '{target}': rebuild ({'; '.join(reasons)})")
            cfgs_to_run.append(cfg_path)
        else:
            print(f"Glacier products for '{target}': reuse (inputs unchanged)")
    return cfgs_to_run


def _observation_folder_conflicts(cfg_paths: list[str]) -> list[str]:
    conflicts: list[str] = []
    product_names = {
        "observation.xlsx",
        "choose_glac_id.csv",
        "choose_glac_id_all_region.csv",
        "snowcoverfraction.xlsx",
    }
    for cfg_path in cfg_paths:
        cfg = read_cfg(cfg_path)
        if not cfg.get("Calibration", "observation_file", fallback="").strip():
            continue  # plain runs have no observation package
        obs_dir = Path(cfg_path).parent / "observations"
        manifest_path = obs_dir / "observation_boundary_manifest.json"
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
            except json.JSONDecodeError:
                conflicts.append(f"{manifest_path} (invalid JSON)")
                continue
            flag = str(manifest.get("Prepare_SPHY_observations", "")).strip().lower()
            if flag != "yes":
                conflicts.append(f"{obs_dir} (manifest says Prepare_SPHY_observations={flag!r})")
            elif "scf_exclude_glacier" not in manifest:
                conflicts.append(f"{obs_dir} (manifest has no scf_exclude_glacier; regenerate in a new folder)")
            elif _as_bool(manifest.get("scf_exclude_glacier"), "manifest scf_exclude_glacier") != _as_bool(SCF_EXCLUDE_GLACIER):
                conflicts.append(
                    f"{obs_dir} (manifest scf_exclude_glacier={manifest.get('scf_exclude_glacier')!r}, "
                    f"config SCF_EXCLUDE_GLACIER={SCF_EXCLUDE_GLACIER!r})"
                )
            else:
                expected_scope = SCOPE_NON_GLACIER if _as_bool(SCF_EXCLUDE_GLACIER) else SCOPE_WHOLE_BASIN
                scope = str(manifest.get("scf_scope", "")).strip()
                if scope != expected_scope:
                    conflicts.append(
                        f"{obs_dir} (manifest scf_scope={manifest.get('scf_scope')!r}, "
                        f"expected {expected_scope!r})"
                    )
            continue
        if not obs_dir.is_dir():
            continue
        existing = {path.name for path in obs_dir.iterdir()}
        has_gmb = any(name.startswith("glacier_gmb_") and name.endswith(".xlsx") for name in existing)
        if existing.intersection(product_names) or has_gmb:
            conflicts.append(str(obs_dir))
    return conflicts


def hydromodel_root(hydroout: str | None = None) -> str:
    if hydroout is not None and not _blank_path(hydroout):
        return _normalize_output_root(hydroout)
    if not _blank_path(HYDROMODEL_OUTPUT_DIR):
        return _normalize_output_root(HYDROMODEL_OUTPUT_DIR)
    return _normalize_output_root(os.path.join(OUTPUT_DIR, hydromodel_dirname()))


def prepare_observation_package(
    config_df,
    skip_sphy_glacier: bool = False,
    skip_sphy_forcing: bool = False,
    skip_sphy_calibration_files: bool = False,
    skip_scf: bool = False,
    skip_gmb: bool = False,
    hydroout: str | None = None,
) -> list[str]:
    if not observations_enabled(config_df):
        return []
    _check_scf_collection(config_df)

    cfg_overrides = {}
    import config as model_config
    smart_tune = getattr(model_config, "SPHY_SMART_TUNE_ENABLED", None)
    if smart_tune is not None:
        if not isinstance(smart_tune, bool):
            raise ValueError("SPHY_SMART_TUNE_ENABLED must be a boolean.")
        cfg_overrides["smart-tune-weight"] = "yes" if smart_tune else "no"
    if skip_sphy_glacier:
        cfg_overrides["prepare_glacier"] = "no"
    if skip_sphy_forcing:
        cfg_overrides["prepare_forcing"] = "no"
    if skip_sphy_calibration_files:
        cfg_overrides["prepare_calibration_files"] = "no"

    selected_hydromodel_dirname = hydromodel_dirname()
    selected_hydromodel_root = hydromodel_root(hydroout)
    print(
        "HydroModel output mode: "
        f"{hydromodel_mode_label()} -> {selected_hydromodel_root}"
    )

    bootstrap_cfgs: list[str] = []
    routing_changed = False
    if _has_prepare_yes_rows(config_df):
        bootstrap_cfgs = prepare_SPHYpreprocessCFG(
            config_df=config_df,
            output_dir=OUTPUT_DIR,
            hydromodel_dirname=selected_hydromodel_dirname,
            hydromodel_root=selected_hydromodel_root,
            isolated_basins=isolated_hydromodel_enabled(),
            statistic_bands_number=GEE_SNOW_ELEV_BANDS,
            modis_start_year=GEE_SNOW_START_YEAR,
            modis_end_year=GEE_SNOW_END_YEAR,
            gmb_start_year=GMB_START_YEAR,
            gmb_end_year=GMB_END_YEAR,
            cfg_overrides={
                # --skip-sphy-glacier: only a missing SCF support is built from the existing glacier.csv.
                "prepare_glacier": "no" if skip_sphy_glacier else "yes",
                "prepare_forcing": "no",
                "prepare_calibration_files": "no",
                "calibration_flag": "0",
                "glamass_statistic_flag": "0",
                "choose_rgi_id_zone_file": "",
            },
            require_observations=False,
        )
        conflicts = _observation_folder_conflicts(bootstrap_cfgs)
        if conflicts:
            preview = "\n  ".join(conflicts[:20])
            raise RuntimeError(
                "prepare_sphy_observations=yes would write SPHY-boundary SCF/GMB, but existing "
                "observation products have no matching yes-boundary manifest or are marked with "
                "a different mode. Use a new HydroModel output folder or clean the old target "
                f"observation folders first:\n  {preview}"
            )
        change_reasons = {path: routing_grid_change_reason(path) for path in bootstrap_cfgs}
        routing_changed = any(reason for reason in change_reasons.values())
        for path, reason in change_reasons.items():
            if reason:
                print(f"Routing grid of '{Path(path).parent.name}' changed: {reason}")
        missing_before = _missing_sphy_glacier_products(bootstrap_cfgs)
        if missing_before and skip_sphy_glacier:
            preview = "\n  ".join(missing_before[:20])
            raise FileNotFoundError(
                "prepare_sphy_observations=yes requires SPHY clone.map and glacier.csv before "
                "SCF/GMB observations can be generated, but glacier preprocessing was skipped. "
                "Run once without --skip-sphy-glacier or use a HydroModel "
                f"folder with matching routing/grid inputs. Missing or stale products:\n  {preview}"
            )
        if skip_sphy_glacier:
            scf_cfgs = []
            for path in bootstrap_cfgs:
                reason = scf_support_change_reason(path)
                if reason:
                    print(f"SCF support of '{Path(path).parent.name}': rebuild ({reason})")
                    scf_cfgs.append(path)
            if scf_cfgs:
                print(
                    "--skip-sphy-glacier: running the bootstrap SPHY preprocess pass without the glacier "
                    f"stage (prepare_glacier = no) to build the SCF support of {len(scf_cfgs)} target(s)."
                )
                run_generated_preprocess_cfgs(scf_cfgs, bootstrap=True)
        else:
            verify_only_cfgs: list[str] = []
            bootstrap_cfgs_to_run = _cfgs_missing_sphy_glacier_products(bootstrap_cfgs, verify_only_cfgs)
            if not bootstrap_cfgs_to_run:
                print(
                    "prepare_sphy_observations=yes detected, and all required SPHY "
                    "glacier products already exist; skipping bootstrap preprocess pass."
                )
            else:
                if len(verify_only_cfgs) == len(bootstrap_cfgs_to_run):
                    print(
                        "prepare_sphy_observations=yes detected; running the SPHY bootstrap preprocess pass "
                        f"to check the begin/static/glacier manifests of {len(bootstrap_cfgs_to_run)} IHU "
                        "target(s); products that are still valid are reused."
                    )
                else:
                    print(
                        "prepare_sphy_observations=yes detected; running a glacier-only SPHY "
                        "preprocess pass before observation generation for "
                        f"{len(bootstrap_cfgs_to_run)} target(s)."
                    )
                run_generated_preprocess_cfgs(bootstrap_cfgs_to_run, bootstrap=True)

    if routing_changed and (skip_scf or skip_gmb):
        print("Routing/grid inputs changed (see reasons above); regenerating SCF/GMB instead of reusing observations from the previous grid.")
        skip_scf = False
        skip_gmb = False
    prepare_observations(
        config_df=config_df,
        output_dir=OUTPUT_DIR,
        hydromodel_dirname=selected_hydromodel_dirname,
        hydromodel_root=selected_hydromodel_root,
        isolated_basins=isolated_hydromodel_enabled(),
        gmb_start_year=GMB_START_YEAR,
        gmb_end_year=GMB_END_YEAR,
        skip_scf=skip_scf,
        skip_gmb=skip_gmb,
    )
    if bootstrap_cfgs:
        cfg_overrides["prepare_glacier"] = "no"
    return prepare_SPHYpreprocessCFG(
        config_df=config_df,
        output_dir=OUTPUT_DIR,
        hydromodel_dirname=selected_hydromodel_dirname,
        hydromodel_root=selected_hydromodel_root,
        isolated_basins=isolated_hydromodel_enabled(),
        statistic_bands_number=GEE_SNOW_ELEV_BANDS,
        modis_start_year=GEE_SNOW_START_YEAR,
        modis_end_year=GEE_SNOW_END_YEAR,
        gmb_start_year=GMB_START_YEAR,
        gmb_end_year=GMB_END_YEAR,
        cfg_overrides=cfg_overrides,
        require_observations=True,
    )
