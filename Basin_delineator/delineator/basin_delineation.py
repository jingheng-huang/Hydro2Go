"""
Watershed delineation of the outlets in OUTLETS_CSV (run through build_hydromodel.py).

The watershed is assembled from the MERIT-Basins unit catchments upstream of the outlet. In
high-resolution mode the most downstream unit catchment is replaced by a raster delineation on
MERIT-Hydro flow directions (merit_detailed.py); low-resolution mode keeps whole unit catchments,
so the boundary includes some area downstream of the outlet.

Adapted from delineator by Matthew Heberger (https://github.com/mheberger/delineator).
"""

from __future__ import annotations

import os
import json
import config as build_config
import pickle
import re
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyproj
import shapely.ops
import shapely.wkb
import sigfig  # for formatting numbers to significant digits
from shapely.geometry import Point, Polygon
from shapely.wkt import loads

from config import (
    FILL,
    FILL_THRESHOLD,
    HIGHRES_CATCHMENTS_DIR,
    HIGH_RES,
    LOWRES_CATCHMENTS_DIR,
    LOW_RES_THRESHOLD,
    MAKE_MAP,
    MAP_FOLDER,
    MAP_RIVERS,
    NUM_STREAM_ORDERS,
    OUTLETS_CSV,
    OUTPUT_CSV,
    OUTPUT_DIR,
    OUTPUT_EXT,
    PICKLE_DIR,
    PLOTS,
    RIVERS_DIR,
    SEARCH_DIST,
    SIMPLIFY,
    SIMPLIFY_TOLERANCE,
    VERBOSE,
)
from config import LEVEL2_BASINS_SHP
from delineator.fast_dissolve import dissolve_geopandas, fill_geopandas
from delineator.outlet_record import write_vector_outlet_record
from delineator.mapper import create_folder_if_not_exists, make_map
from delineator.outlet_table import (
    GROUP_COL,
    NEAREST_DISTANCE_COL,
    OWN_BOUNDARY_COL,
    resolve_runoff_path,
    is_blank_cell,
    local_dem_request,
    keep_one_nearest_match,
    normalize_joined_right_id,
    remove_stale_boundary_files,
    whole_number_columns_as_integers,
    write_boundary_if_changed,
)
from delineator.config_values import default_database_root
from delineator.outlet_table import drop_blank_outlet_rows as _drop_blank_outlet_rows
from delineator.outlet_table import read_outlets_table as _read_outlets_table

if PLOTS:
    import matplotlib.pyplot as plt

if HIGH_RES:
    import delineator.merit_detailed

warnings.simplefilter(action='ignore', category=FutureWarning)

PROJ_WGS84 = 'EPSG:4326'
DELINEATOR_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEVEL2_BASINS_SHP = (
    Path(default_database_root()) / "tp_Basin_delineator" / "MERIT_Level2" / "merit_hydro_vect_level2.shp"
)
LEVEL2_BASINS_SHP = Path(LEVEL2_BASINS_SHP or DEFAULT_LEVEL2_BASINS_SHP)
PLOTS_DIR = DELINEATOR_ROOT / "plots"


@dataclass
class BasinDelineationResult:
    gages_df: pd.DataFrame
    failed: dict[str, str]
    output_csv_filename: str | None


def print_timing(label: str, seconds: float):
    print(f"[Timing] {label}: {seconds:.2f} s")


def plot_output_path(filename: str) -> str:
    """Path of a debug plot in Basin_delineator/plots."""
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    return str(PLOTS_DIR / filename)


def drop_blank_outlet_rows(gages_df: pd.DataFrame) -> pd.DataFrame:
    """Remove spreadsheet rows that contain no outlet id/coordinates."""
    return _drop_blank_outlet_rows(gages_df, label=OUTLETS_CSV, verbose=VERBOSE)


def read_outlets_table(outlets_file: str) -> pd.DataFrame:
    """Outlet table from CSV or Excel (delineator.outlet_table.read_outlets_table)."""
    return _read_outlets_table(outlets_file, verbose=VERBOSE)


def filter_outlets_by_group(gages_df: pd.DataFrame, selected_group: str | None) -> pd.DataFrame:
    """Return only rows matching the requested group value."""
    if selected_group is None:
        return gages_df

    selected_group = str(selected_group).strip()
    if not selected_group:
        raise ValueError("--group cannot be blank.")

    if GROUP_COL not in gages_df.columns:
        raise ValueError("Cannot use --group because OUTLETS_CSV has no 'group' column.")

    group_values = gages_df[GROUP_COL].astype("string").str.strip()
    selected = gages_df[group_values == selected_group].copy()
    if selected.empty:
        available_groups = sorted(
            str(value)
            for value in group_values.dropna().unique().tolist()
            if str(value).strip()
        )
        available_msg = ", ".join(available_groups) if available_groups else "<none>"
        raise ValueError(
            f"Group '{selected_group}' was not found in OUTLETS_CSV. "
            f"Available groups: {available_msg}"
        )

    if VERBOSE:
        print(
            f"Filtering outlets to group '{selected_group}': "
            f"{len(selected)} of {len(gages_df)} row(s)."
        )
    return selected


def validate(gages_df: pd.DataFrame) -> bool:
    """Check the id, lat and lng columns of the outlet table; True when valid."""
    cols = gages_df.columns
    required_cols = ['id', 'lat', 'lng']
    for col in required_cols:
        if col not in cols:
            raise Exception(f"Missing column in CSV file: {col}")

    if gages_df.empty:
        raise Exception("OUTLETS_CSV has no valid outlet rows after blank rows are removed.")

    blank_ids = gages_df["id"].map(is_blank_cell)
    if blank_ids.any():
        rows = ", ".join(str(idx + 2) for idx in gages_df.index[blank_ids].tolist()[:20])
        raise Exception(f"Every watershed outlet must have an id in the CSV file. Blank id row(s): {rows}")

    # Check that lat, lng are numeric
    fields = ['lat', 'lng']
    for field in fields:
        gages_df[field] = pd.to_numeric(gages_df[field], errors='coerce')
        invalid = gages_df[field].isna()
        if invalid.any():
            bad_ids = ", ".join(str(value) for value in gages_df.loc[invalid, "id"].head(20).tolist())
            raise Exception(f"In outlets CSV, the column {field} contains blank or non-numeric values for id(s): {bad_ids}")

    # Check that the ids are all unique after blank rows and blank ids are handled.
    if gages_df['id'].duplicated().any():
        duplicates = ", ".join(str(value) for value in gages_df.loc[gages_df['id'].duplicated(keep=False), 'id'].unique()[:20])
        raise Exception(f"Each id in your CSV file must be unique. Duplicate id(s): {duplicates}")

    # Check that all the lats are in the right range
    lats = gages_df["lat"].tolist()
    lngs = gages_df["lng"].tolist()

    if not all(lat > -60 for lat in lats):
        raise Exception("All latitudes must be greater than -60°")

    if not all(lat < 85 for lat in lats):
        raise Exception("All latitudes must be less than 85°")

    if not all(lng > -180 for lng in lngs):
        raise Exception("All longitudes must be greater than -180°")

    if not all(lng < 180 for lng in lngs):
        raise Exception("All longitudes must be less than 180°")

    return True


def validate_search_distance():
    """Check SEARCH_DIST (degrees, 0-0.25), the search distance for the nearest unit catchment."""
    if not isinstance(SEARCH_DIST, int) and not isinstance(SEARCH_DIST, float):
       raise Exception(f"SEARCH_DIST must be a number. We got {SEARCH_DIST}")

    if SEARCH_DIST < 0.0:
        raise Exception("SEARCH distance in configfile must be a positive number.")

    if SEARCH_DIST > 0.25:
        raise Exception("SEARCH_DIST is unrealistically high. It should be in decimal degrees, and must be less "
                        f"than 0.25. In configfile, you entered {SEARCH_DIST}")


def get_area(poly: Polygon) -> float:
    """Area [km2] of a lon/lat polygon."""
    # Albers equal-area projection with the polygon's latitude range as standard parallels
    albers = pyproj.CRS.from_proj4(
        f"+proj=aea +lat_1={poly.bounds[1]} +lat_2={poly.bounds[3]} +ellps=WGS84 +units=m"
    )
    transformer = pyproj.Transformer.from_crs("EPSG:4326", albers, always_xy=True)
    projected_poly = shapely.ops.transform(transformer.transform, poly)
    return projected_poly.area / 1e6  # km2


def delineate_basins(
    skip_scf: bool = False,
    skip_gmb: bool = False,
    selected_group: str | None = None,
    boundary_only: bool = False,
    boundary_cache=None,
) -> BasinDelineationResult:
    """Delineate every outlet of OUTLETS_CSV: boundary files, OUTPUT.csv, FAILED.csv and the map viewer.

    boundary_cache: a funcs.boundary_cache.BoundaryCacheSession or None; with it the dissolved
    high-resolution MERIT-Basins watershed of a snapped outlet delineated before comes from the cache.
    """

    if boundary_only and not OUTPUT_EXT:
        raise ValueError("Boundary-only mode requires OUTPUT_EXT (shp, gpkg or geojson).")

    t_delineate_start = time.perf_counter()
    output_csv_filename = None

    # Numbers in WKT, rounded to 5 decimals in GeoJSON outputs
    simpledec = re.compile(r"\d*\.\d+")

    def mround(match):
        return "{:.5f}".format(float(match.group()))

    def addnode(B, node):
        """Append node and, recursively, every upstream unit catchment (up1-up4) to the COMID list B."""
        B.append(node)

        up1 = rivers_gdf['up1'].loc[node]
        if up1 != 0:
            addnode(B, up1)

        up2 = rivers_gdf['up2'].loc[node]
        if up2 != 0:
            addnode(B, up2)

        up3 = rivers_gdf['up3'].loc[node]
        if up3 != 0:
            addnode(B, up3)

        up4 = rivers_gdf['up4'].loc[node]
        if up4 != 0:
            addnode(B, up4)


    def plot_basins(suffix: str):
        """Debug plot of the unit catchments of the watershed."""
        [fig, ax] = plt.subplots(1, 1, figsize=(10, 8))

        # Plot each unit catchment with a different color
        for x in subbasins_gdf.index:
            color = np.random.rand(3, )
            subbasins_gdf.loc[[x]].plot(facecolor=color, edgecolor=color, alpha=0.5, ax=ax)

        # Plot the gage point
        gages_joined.iloc[[i]].plot(ax=ax, c='red', edgecolors='black')

        if suffix == "post" and HIGH_RES:
            plt.scatter(x=lng_snap, y=lat_snap, c='cyan', edgecolors='black')
            plt.title(f"Showing the {len(subbasins_gdf)-1} upstream unit catchments and split terminal unit catchment")
        else:
            plt.title(f"Found {len(subbasins_gdf)} unit catchments for watershed id = {wid}")

        plt.savefig(plot_output_path(f"{wid}_vector_unit_catchments_{suffix}.png"))
        plt.close(fig)

    # Check the input table before creating any output folder.
    if not os.path.isfile(OUTLETS_CSV):
        raise Exception(f"Could not find your outlets file (OUTLETS_CSV in the config file): {OUTLETS_CSV}")

    folder_exists = create_folder_if_not_exists(OUTPUT_DIR)
    if not folder_exists:
        raise Exception(f"Could not create the output folder (OUTPUT_DIR in the config file): {OUTPUT_DIR}")
    # A FAILED.csv of an earlier run must not survive a run without failures.
    stale_failfile = Path(OUTPUT_DIR) / "FAILED.csv"
    if stale_failfile.exists():
        stale_failfile.unlink()

    if PICKLE_DIR != "":
        folder_exists = create_folder_if_not_exists(PICKLE_DIR)
        if not folder_exists:
            raise Exception(f"Could not create the pickle folder (PICKLE_DIR in the config file): {PICKLE_DIR}")

    if MAKE_MAP and not boundary_only:
        folder_exists = create_folder_if_not_exists(MAP_FOLDER)
        if not folder_exists:
            raise Exception(f"Could not create the map folder (MAP_FOLDER in the config file): {MAP_FOLDER}")

    if VERBOSE: print(f"Reading your outlets data in: {OUTLETS_CSV}")
    gages_df = read_outlets_table(OUTLETS_CSV)
    gages_df = filter_outlets_by_group(gages_df, selected_group)

    validate(gages_df)
    target_requests = {}
    for _, row in gages_df.iterrows():
        try:
            target_requests[row['id']] = local_dem_request(row)
        except ValueError as exc:
            raise ValueError(f"Outlet {row['id']}: {exc}") from exc
    if any(target_requests.values()) and not HIGH_RES:
        raise ValueError('Explicit local DEM delineation requires HIGH_RES=True.')
    # use_own_boundary: the user's polygon replaces the delineation of that outlet.
    own_boundaries = {}
    for _, row in gages_df.iterrows():
        value = row.get(OWN_BOUNDARY_COL)
        if value is None or is_blank_cell(value):
            continue
        path = Path(resolve_runoff_path(value))
        if not path.is_file():
            raise FileNotFoundError(f"Outlet {row['id']}: {OWN_BOUNDARY_COL} file not found: {path}")
        if target_requests.get(row['id']):
            raise ValueError(f"Outlet {row['id']}: {OWN_BOUNDARY_COL} cannot be combined with a delineation mode.")
        own_boundaries[row['id']] = path

    n_gages = len(gages_df)

    if not boundary_only:
        from delineator.gee_stats_runner import apply_gee_stats, initialize_gee_if_enabled

        initialize_gee_if_enabled(verbose=VERBOSE)

    # Outlet snapped to the raster stream network (high-resolution mode)
    if HIGH_RES:
        gages_df['lat_snap'] = np.nan
        gages_df['lng_snap'] = np.nan
        gages_df['snap_dist'] = 0

    coordinates = [Point(xy) for xy in zip(gages_df['lng'], gages_df['lat'])]
    points_gdf = gpd.GeoDataFrame(gages_df, crs=PROJ_WGS84, geometry=coordinates)

    failed = {}
    successful_ids = set()
    gages_df.set_index('id', inplace=True)
    gages_df['area_calc'] = 0.0
    gages_df['result'] = "failed"
    user_bundle = None
    saved_network = getattr(build_config, 'PREPROCESS_CFG_OVERRIDES', {}).get('General', {}).get('local_network_bundle')
    if saved_network:
        from funcs.local_network_bundle import load_local_network_bundle
        candidate = load_local_network_bundle(saved_network)
        if len(gages_df) != 1:
            raise ValueError('A saved boundary network requires one independent model outlet.')
        # A confirmed saved network is used as it is, whatever the boundary source settings.
        user_bundle = candidate
    if own_boundaries or (HIGH_RES and (user_bundle is not None or getattr(build_config, 'SMALL_GLACIER_DEM', False)
                                         or any(target_requests.values()))):
        from delineator.local_dem import (try_small_glacier, delineate_requested_local_dem,
                                  export_accepted_network)
        for wid, row in gages_df.iterrows():
            request = target_requests[wid]
            if user_bundle is not None:
                from delineator.local_dem import LocalCatchment
                meta = user_bundle['manifest']['delineation']
                geometry = gpd.GeoSeries([user_bundle['polygon']], crs=user_bundle['crs']).to_crs(4326).iloc[0]
                local = LocalCatchment(geometry, *meta['snapped_outlet'], dict(meta))
                diagnostic = dict(meta, accepted=True, local_network_bundle=dict(
                    path=user_bundle['root'], identity=user_bundle['identity'],
                    resolution_m=user_bundle['resolution']))
            elif wid in own_boundaries:
                from delineator.local_dem import configured_dem_path
                from delineator.user_boundary_network import build_user_boundary_network
                try:
                    local = build_user_boundary_network(
                        own_boundaries[wid], configured_dem_path(build_config), float(row['lng']),
                        float(row['lat']), resolution=float(row['model_res']))
                    diagnostic = local.diagnostics
                except Exception as exc:
                    local = None
                    diagnostic = dict(method='user_boundary', accepted=False, reason=str(exc))
                    failed[wid] = f"{OWN_BOUNDARY_COL} could not be used: {exc}"
            elif request is not None:
                try:
                    if request['mode'] == 'glacier_target' and getattr(build_config, 'SMALL_GLACIER_BOUNDARY_SOURCE', 'merit') == 'merit':
                        from delineator.native_merit import delineate_native_glacier_target
                        local = delineate_native_glacier_target(build_config, float(row['lng']),
                            float(row['lat']), request, retain_network=True,
                            model_resolution=float(row['model_res']))
                    else:
                        local = delineate_requested_local_dem(build_config, float(row['lng']),
                                                             float(row['lat']), request,
                                                             retain_network=True)
                    diagnostic = local.diagnostics
                except Exception as exc:
                    local = None
                    diagnostic = dict(method=request['mode'], accepted=False,
                                      request=request, reason=str(exc))
                    diagnostic['failure_diagnostics'] = getattr(exc, 'diagnostics', {})
                    failed[wid] = f"Explicit {request['mode']} failed: {exc}"
            elif getattr(build_config, 'SMALL_GLACIER_DEM', False):
                try:
                    local, diagnostic = try_small_glacier(build_config, float(row['lng']),
                        float(row['lat']), retain_network=True, model_resolution=float(row['model_res']))
                except Exception as exc:
                    local = None
                    diagnostic = dict(method='small_glacier_boundary', accepted=False,
                                      requires_boundary_correction=True, reason=str(exc),
                                      failure_diagnostics=getattr(exc, 'diagnostics', {}))
                if diagnostic.get('requires_boundary_correction'):
                    failed[wid] = diagnostic['reason']
            else:
                continue
            if local is not None and user_bundle is None:
                diagnostic['local_network_bundle'] = export_accepted_network(
                    local, build_config, OUTPUT_DIR)
            (Path(OUTPUT_DIR) / f'{wid}.delineation.json').write_text(
                json.dumps(diagnostic, indent=2), encoding='utf-8')
            if local is None:
                continue
            context = diagnostic.get('outlet_context') or {}
            if context.get('relation_to_selected') in ('different_branches', 'separate_drainage'):
                print(
                    f"Local DEM outlet review for {wid}: a nearby candidate belongs to "
                    f"{context['relation_to_selected']} and drains "
                    f"{context['candidate_area_km2']:.3f} km² "
                    f"({context['area_ratio']:.2f} times the selected catchment). "
                    "The selected outlet was not changed. Check the intended river; "
                    f"see {wid}.delineation.json."
                )
            up_area = local.diagnostics['area_km2']
            label = {'native_merit': 'Native MERIT', 'user_upload': 'Own boundary'}.get(
                diagnostic.get('boundary_source'), 'Local DEM')
            local_gdf = gpd.GeoDataFrame({'id': [wid], 'area_calc': [up_area],
                                        'result': [label]}, geometry=[local.geometry], crs=PROJ_WGS84)
            gages_df.at[wid, 'result'] = label.lower()
            gages_df.at[wid, 'area_calc'] = up_area
            gages_df.at[wid, 'lng_snap'] = local.longitude
            gages_df.at[wid, 'lat_snap'] = local.latitude
            gages_df.at[wid, 'snap_dist'] = local.diagnostics['snap_distance_m']
            if not boundary_only:
                apply_gee_stats(wid=wid, basin_poly=local.geometry, up_area=up_area,
                    gages_df=gages_df, mybasin_gdf=local_gdf, skip_scf=skip_scf,
                    skip_gmb=skip_gmb, verbose=VERBOSE)
            if OUTPUT_EXT:
                write_boundary_if_changed(local_gdf, f'{OUTPUT_DIR}/{wid}.{OUTPUT_EXT}')
            if MAKE_MAP and not boundary_only:
                (Path(MAP_FOLDER) / f'{wid}.js').write_text(
                    f"gage_coords = [{row['lat']}, {row['lng']}];\n"
                    f"snapped_coords = [{local.latitude}, {local.longitude}];\n"
                    'basin = ' + local_gdf.to_json(), encoding='utf-8')
                # No MERIT river overlay for a DEM result
                (Path(MAP_FOLDER) / f'{wid}_rivers.js').write_text(
                    'rivers = {"type":"FeatureCollection","features":[]};', encoding='utf-8')
            successful_ids.add(wid)
            interpretation = ('native MERIT boundary with simplified model routing'
                if diagnostic.get('boundary_source') == 'native_merit' else
                'used as supplied, all water forced to the outlet'
                if diagnostic.get('boundary_source') == 'user_upload' and user_bundle is None else
                'confirmed saved boundary network' if user_bundle is not None else 'stable expanded window')
            print(f'{label}: {wid}, {up_area:.3f} km², outlet moved '
                  f'{local.diagnostics["snap_distance_m"]:.1f} m; {interpretation}.')
        # Outlets handled above, including failed ones, are not delineated again from MERIT-Basins.
        points_gdf = points_gdf[~points_gdf['id'].isin(successful_ids | set(failed))].copy()

    if points_gdf.empty:
        gages_basins_join = points_gdf.copy()
        gages_basins_join['BASIN'] = pd.Series(dtype=float)
    else:
        if VERBOSE: print("Finding out which Level 2 megabasin(s) your points are in")
        merit_basins_shp = str(LEVEL2_BASINS_SHP)
        megabasins_gdf = gpd.read_file(merit_basins_shp)
        megabasins_gdf.to_crs(PROJ_WGS84, inplace=True)
        if megabasins_gdf.empty or "BASIN" not in megabasins_gdf.columns:
            raise Exception("An error occurred loading the Level 2 basins shapefile")

        # Level 2 (PFAF_2) basin of every outlet
        if SEARCH_DIST == 0:
            gages_basins_join = gpd.sjoin(points_gdf, megabasins_gdf, how="left", predicate='intersects')

        else:
            # Nearest basin; the warning about distances in degrees is expected
            with warnings.catch_warnings():
                warnings.simplefilter(action='ignore', category=UserWarning)
                gages_basins_join = gpd.sjoin_nearest(points_gdf, megabasins_gdf, how='left', max_distance=SEARCH_DIST,
                                                      distance_col=NEAREST_DISTANCE_COL)
        gages_basins_join = normalize_joined_right_id(
            gages_basins_join, megabasins_gdf.index.name, "index_right")
        gages_basins_join = keep_one_nearest_match(gages_basins_join, "index_right", "Level 2 basins")

    pd.options.mode.chained_assignment = None

    missing_basin_rows = gages_basins_join[gages_basins_join["BASIN"].isna()]
    for wid in missing_basin_rows["id"].tolist():
        failed[wid] = "Point not located in any Level 2 basin."
    gages_basins_join = gages_basins_join[~gages_basins_join["BASIN"].isna()].copy()

    basins_df = gages_basins_join.groupby("BASIN").id.nunique()
    basins = basins_df.index.tolist()

    if VERBOSE: print(f"Your watershed outlets are in {len(basins)} basin(s)")

    gages_counter = 0

    # Each Level 2 basin shapefile is read once for all its outlets
    for basin in basins:
        gages_in_basin = gages_basins_join[gages_basins_join["BASIN"] == basin]
        num_gages_in_basin = len(gages_in_basin)
        if VERBOSE: print("\nBeginning delineation for %s outlet point(s) in Level 2 Basin #%s." % (num_gages_in_basin, basin))

        t_basin_load_start = time.perf_counter()
        if HIGH_RES:
            catchments_gdf = load_gdf("catchments", basin, True)
            catchments_lowres_gdf = None
        else:
            catchments_gdf = load_gdf("catchments", basin, False)

        # The network topology (up1-up4) is in the MERIT-Basins rivers file
        if VERBOSE: print('Reading data table for rivers in basin %s' % basin)
        rivers_gdf = load_gdf("rivers", basin, True)
        print_timing(f"Basin #{basin} data loading", time.perf_counter() - t_basin_load_start)

        # Unit catchment (COMID) of every outlet
        if VERBOSE: print(f"Performing spatial join on {num_gages_in_basin} outlet points in basin #{basin}")
        gages_in_basin.drop(['index_right'], axis=1, inplace=True)
        validate_search_distance()
        if SEARCH_DIST == 0:
            gages_joined = gpd.sjoin(gages_in_basin, catchments_gdf, how="left", predicate="intersects")
        else:
            with warnings.catch_warnings():
                warnings.simplefilter(action='ignore', category=UserWarning)
                gages_joined = gpd.sjoin_nearest(gages_in_basin, catchments_gdf, how="left", max_distance=SEARCH_DIST,
                                                 distance_col=NEAREST_DISTANCE_COL)
        gages_joined = normalize_joined_right_id(gages_joined, catchments_gdf.index.name, "COMID")
        gages_joined = keep_one_nearest_match(gages_joined, "COMID", "unit catchments")

        # A left join keeps unmatched outlets with COMID NaN
        missing_comid_rows = gages_joined[gages_joined["COMID"].isna()]
        for wid in missing_comid_rows["id"].tolist():
            failed[wid] = f"Could not assign to a unit catchment in Level 2 basin #{basin}"
        gages_joined = gages_joined[~gages_joined["COMID"].isna()].copy()

        num_gages_in_basin = len(gages_joined)
        if num_gages_in_basin == 0:
            continue

        for i in range(0, num_gages_in_basin):
            t_watershed_start = time.perf_counter()
            t_parts = {}
            gages_counter += 1

            # High-res mode per watershed: large watersheds switch to low resolution
            bool_high_res = HIGH_RES

            wid = gages_joined['id'].iloc[i]
            lat = gages_joined['lat'].iloc[i]
            lng = gages_joined['lng'].iloc[i]
            if VERBOSE: print(f"\n* Delineating watershed {gages_counter} of {n_gages}, with outlet id = {wid}")

            # Terminal unit catchment: the one that contains the outlet
            terminal_comid = gages_joined['COMID'].iloc[i]
            if pd.isna(terminal_comid):
                failed[wid] = f"Could not assign to a unit catchment in Level 2 basin #{basin}"
                continue
            if isinstance(terminal_comid, (float, np.floating)) and terminal_comid.is_integer():
                terminal_comid = int(terminal_comid)
            if terminal_comid not in rivers_gdf.index:
                failed[wid] = f"Matched COMID {terminal_comid} is not present in rivers table for Level 2 basin #{basin}"
                continue

            # Upstream area of the terminal unit catchment in MERIT-Basins [km2]
            up_area = rivers_gdf.loc[terminal_comid].uparea

            # B: COMIDs of the unit catchments of the watershed
            t_part_start = time.perf_counter()
            B = []
            addnode(B, terminal_comid)
            if VERBOSE: print(f"  found {len(B)} unit catchments in the watershed")
            t_parts['assemble_upstream_network'] = time.perf_counter() - t_part_start

            if HIGH_RES and up_area > LOW_RES_THRESHOLD:
                if VERBOSE: print(f"Watershed for id = {wid} is larger than LOW_RES_THRESHOLD = {LOW_RES_THRESHOLD}. "
                                  "SWITCHING TO LOW-RESOLUTION MODE.")
                bool_high_res = False
                if catchments_lowres_gdf is None:
                    catchments_lowres_gdf = load_gdf("catchments", basin, False)

                subbasins_gdf = catchments_lowres_gdf.loc[B]
            else:
                subbasins_gdf = catchments_gdf.loc[B]

            if PLOTS and not boundary_only:
                plot_basins("pre")

            t_part_start = time.perf_counter()
            outlet_key = None
            cached_basin_gs = None
            if bool_high_res:
                if VERBOSE: print("Performing detailed raster-based delineation for "
                                  "the downstream portion of the watershed")
                assert terminal_comid == B[0]
                catchment_poly = subbasins_gdf.loc[terminal_comid].geometry
                bSingleCatchment = len(B) == 1
                snapped = delineator.merit_detailed.snap_pour_point(wid, basin, lat, lng, catchment_poly,
                                                                    bSingleCatchment, skip_plots=boundary_only)
                if snapped is None:
                    failed[wid] = "An error occured in pysheds detailed delineation."
                    continue
                if boundary_cache is not None:
                    # Cache key: the canonical outlet (Level-2 basin, terminal unit catchment, snapped stream pixel)
                    outlet_key = boundary_cache.outlet_key(basin, terminal_comid, bSingleCatchment,
                                                           snapped.lng_snap, snapped.lat_snap)
                    cached_basin_gs = _cached_basin(boundary_cache.outlet_get(outlet_key), subbasins_gdf.crs)
                if cached_basin_gs is not None:
                    lat_snap, lng_snap = snapped.reported_outlet()
                    print(f"Boundary from cache (same snapped outlet: Level-2 basin {basin}, unit catchment "
                          f"{terminal_comid}, stream pixel {snapped.lng_snap:.6f}, {snapped.lat_snap:.6f}); "
                          "raster delineation, dissolve and hole filling skipped.")
                else:
                    split_catchment_poly, lat_snap, lng_snap = delineator.merit_detailed.delineate_snapped(snapped)
                    if split_catchment_poly is None:
                        failed[wid] = "An error occured in pysheds detailed delineation."
                        continue
                    else:
                        split_gdf = gpd.GeoDataFrame(index=[0], crs='epsg:4326', geometry=[split_catchment_poly])
                        split_geom = split_gdf.loc[0, 'geometry']
                        subbasins_gdf.loc[terminal_comid, 'geometry'] = split_geom
            t_parts['detailed_delineation'] = time.perf_counter() - t_part_start

            if PLOTS and not boundary_only:
                plot_basins("post")

            t_part_start = time.perf_counter()
            if cached_basin_gs is not None:
                mybasin_gs = cached_basin_gs
            else:
                if VERBOSE: print(f"Dissolving {len(subbasins_gdf)} polygons...")
                mybasin_gs = dissolve_geopandas(subbasins_gdf)
                t_parts['dissolve_only'] = time.perf_counter() - t_part_start

                if FILL:
                    if VERBOSE: print("Filling interior holes...")
                    t_fill_start = time.perf_counter()
                    # FILL_THRESHOLD is in MERIT-Hydro pixels; PIXEL_AREA in square degrees
                    PIXEL_AREA = 0.000000695
                    area_max = FILL_THRESHOLD * PIXEL_AREA
                    mybasin_gs = fill_geopandas(mybasin_gs, area_max=area_max)
                    t_parts['fill_holes'] = time.perf_counter() - t_fill_start

                if SIMPLIFY:
                    if VERBOSE: print("Simplifying geometry...")
                    t_simplify_start = time.perf_counter()
                    # Douglas-Peucker simplification
                    mybasin_gs = mybasin_gs.simplify(tolerance=SIMPLIFY_TOLERANCE)
                    t_parts['simplify'] = time.perf_counter() - t_simplify_start
                if outlet_key is not None:
                    boundary_cache.outlet_put(outlet_key, _basin_payload(mybasin_gs), {
                        "level2_basin": basin, "terminal_comid": terminal_comid, "unit_catchments": len(B),
                        "snapped_pixel": [float(snapped.lng_snap), float(snapped.lat_snap)]})
            t_parts['dissolve_and_postprocess'] = time.perf_counter() - t_part_start

            mybasin_gdf = gpd.GeoDataFrame(geometry=mybasin_gs)
            mybasin_gdf['id'] = wid
            basin_poly = mybasin_gdf.geometry.values[0]
            up_area = get_area(basin_poly)
            if bool_high_res:
                mybasin_gdf['result'] = "High Res"
                gages_df.at[wid, 'result'] = "high res"

            else:
                mybasin_gdf['result'] = "Low Res"
                gages_df.at[wid, 'result'] = "low res"

                snapped_outlet = rivers_gdf.loc[terminal_comid].geometry.coords[0]
                lat_snap = snapped_outlet[1]
                lng_snap = snapped_outlet[0]

            # Snap distance [m]
            geod = pyproj.Geod(ellps='WGS84')
            snap_dist = geod.inv(lng, lat, lng_snap, lat_snap)[2]
            gages_df.at[wid, 'snap_dist'] = sigfig.round(snap_dist, 2)
            gages_df.at[wid, 'lat_snap'] = round(lat_snap, 3)
            gages_df.at[wid, 'lng_snap'] = round(lng_snap, 3)

            up_area = sigfig.round(up_area, 3)
            mybasin_gdf['area_calc'] = up_area
            gages_df.at[wid, 'area_calc'] = up_area

            if not boundary_only:
                t_parts.update(
                    apply_gee_stats(
                        wid=wid,
                        basin_poly=basin_poly,
                        up_area=up_area,
                        gages_df=gages_df,
                        mybasin_gdf=mybasin_gdf,
                        skip_scf=skip_scf,
                        skip_gmb=skip_gmb,
                        verbose=VERBOSE,
                    )
                )

            if VERBOSE: print(f' Writing output for watershed {wid}')
            t_part_start = time.perf_counter()
            outfile = f"{OUTPUT_DIR}/{wid}.{OUTPUT_EXT}"

            # Vertices rounded to 5 decimals in text formats
            if OUTPUT_EXT.lower() in ['geojson', 'kml']:
                mybasin_gdf.geometry = mybasin_gdf.geometry.apply(lambda x: loads(re.sub(simpledec, mround, x.wkt)))

            if OUTPUT_EXT != "":
                if not write_boundary_if_changed(mybasin_gdf, outfile) and VERBOSE:
                    print(f' Boundary of watershed {wid} is unchanged; kept {outfile}')
            successful_ids.add(wid)
            write_vector_outlet_record(Path(OUTPUT_DIR) / f'{wid}.delineation.json', [lng, lat],
                                       [lng_snap, lat_snap], snap_dist, up_area, bool_high_res)

            # Map viewer data as .js files (browsers do not load local GeoJSON files)
            if MAKE_MAP and not boundary_only:
                watershed_js = f"{MAP_FOLDER}/{wid}.js"
                with open(watershed_js, 'w', encoding='utf-8') as f:
                    s = f"gage_coords = [{lat}, {lng}];\n"
                    f.write(s)
                    s = f"snapped_coords = [{lat_snap}, {lng_snap}];\n"
                    f.write(s)

                    f.write("basin = ")
                    f.write(mybasin_gdf.to_json())

                if MAP_RIVERS:
                    myrivers_gdf = rivers_gdf.loc[B]

                    myrivers_gdf = myrivers_gdf[['lengthkm', 'order', 'geometry']]

                    # Only the NUM_STREAM_ORDERS highest stream orders
                    max_order = myrivers_gdf.order.max()
                    min_order = max_order - NUM_STREAM_ORDERS
                    myrivers_gdf = myrivers_gdf[myrivers_gdf.order >= min_order]
                    myrivers_gdf = myrivers_gdf.round(1)
                    myrivers_gdf.geometry = myrivers_gdf.geometry.apply(lambda x: loads(re.sub(simpledec, mround, x.wkt)))
                    rivers_js = f"{MAP_FOLDER}/{wid}_rivers.js"
                    with open(rivers_js, 'w', encoding='utf-8') as f:
                        f.write("rivers = ")
                        f.write(myrivers_gdf.to_json())

            t_parts['write_outputs'] = time.perf_counter() - t_part_start
            print_timing(f"Watershed {wid} total", time.perf_counter() - t_watershed_start)
            for part_name, part_seconds in t_parts.items():
                print_timing(f"  - {wid}.{part_name}", part_seconds)

    # Every outlet without a completed boundary counts as failed (its old boundary files are removed).
    for wid in gages_df.index:
        if wid not in successful_ids:
            failed.setdefault(wid, "No watershed boundary was completed for this outlet.")
            gages_df.at[wid, "result"] = "failed"

    # OUTPUT.csv: id, result, area_calc, ...
    if OUTPUT_CSV:
        output_csv_filename = f"{OUTPUT_DIR}/OUTPUT.csv"
        whole_number_columns_as_integers(gages_df).to_csv(output_csv_filename)

    if len(failed) > 0:
        print(f"### FAILED to find watersheds for {len(failed)} locations. Check FAILED.csv for info.")
        for wid in failed:
            for path in remove_stale_boundary_files(OUTPUT_DIR, wid):
                print(f"Removed the boundary of an earlier run for failed outlet {wid}: {path}")

        failfile = f"{OUTPUT_DIR}/FAILED.csv"
        with open(failfile, 'w', encoding='utf-8') as f:
            f.write("ID, EXPLANATION\n")
            for k, v in failed.items():
                f.write(f'{k},"{v}"\n')

    if MAKE_MAP and not boundary_only:
        if VERBOSE:
            print("* Creating viewer.html *")
        make_map(gages_df.copy())

    if VERBOSE:
        print(f"Delineation finished; results in {output_csv_filename or OUTPUT_DIR}")
    print_timing("Total basin delineation", time.perf_counter() - t_delineate_start)
    return BasinDelineationResult(
        gages_df=gages_df,
        failed=failed,
        output_csv_filename=output_csv_filename,
    )


def _basin_payload(basin_gs: gpd.GeoSeries) -> dict:
    """Dissolved basin GeoSeries as JSON (exact WKB) for the boundary cache."""
    return {"index": [value.item() if hasattr(value, "item") else value for value in basin_gs.index],
            "name": basin_gs.name, "wkb": [shapely.wkb.dumps(geom, hex=True) for geom in basin_gs.values]}


def _cached_basin(payload: dict | None, crs) -> gpd.GeoSeries | None:
    """GeoSeries of a _basin_payload, or None for a missing or unreadable entry."""
    if not payload:
        return None
    try:
        return gpd.GeoSeries([shapely.wkb.loads(value, hex=True) for value in payload["wkb"]],
                             index=payload["index"], crs=crs, name=payload.get("name"))
    except Exception as exc:  # an unreadable entry means a normal delineation
        print(f"Boundary cache: outlet entry unreadable ({exc}); delineating.")
        return None


def get_pickle_filename(geotype: str, basin: int, high_resolution: bool) -> str:
    """PICKLE_DIR/{catchments|rivers}_<level 2 basin>_{hires|lores}.pkl"""

    if high_resolution:
        resolution_str = 'hires'
    else:
        resolution_str = 'lores'
    fname = f'{PICKLE_DIR}/{geotype}_{basin}_{resolution_str}.pkl'
    return fname


def load_gdf(geotype: str, basin: int, high_resolution: bool) -> gpd.GeoDataFrame:
    """MERIT-Basins catchments or rivers of a Level 2 basin (11-91), from the pickle cache when present."""
    if PICKLE_DIR != '':
        pickle_fname = get_pickle_filename(geotype, basin, high_resolution)
        if os.path.isfile(pickle_fname):
            if VERBOSE: print(f"Fetching BASIN # {basin} catchment data from pickle file.")
            gdf = pickle.load(open(pickle_fname, "rb"))
            return gdf

    if geotype == "catchments":
        if high_resolution:
            directory = HIGHRES_CATCHMENTS_DIR
        else:
            directory = LOWRES_CATCHMENTS_DIR
        shapefile = f"{directory}/cat_pfaf_{basin}_MERIT_Hydro_v07_Basins_v01.shp"
    elif geotype == "rivers":
        shapefile = f"{RIVERS_DIR}/riv_pfaf_{basin}_MERIT_Hydro_v07_Basins_v01.shp"

    if not os.path.isfile(shapefile):
        raise Exception(f"Could not find the file: {shapefile}")

    if VERBOSE: print(f"Reading geodata in {shapefile}")
    gdf = gpd.read_file(shapefile)
    gdf.set_index('COMID', inplace=True)

    # Some MERIT-Basins shapefiles have no .prj file
    gdf.set_crs(PROJ_WGS84, inplace=True, allow_override=True)

    save_pickle(geotype, gdf, basin, high_resolution)
    return gdf


def save_pickle(geotype: str, gdf: gpd.GeoDataFrame, basin: int, high_resolution: bool):
    """Cache a GeoDataFrame read from a shapefile in PICKLE_DIR."""
    if PICKLE_DIR != '':
        pickle_fname = get_pickle_filename(geotype, basin, high_resolution)
        if not os.path.isfile(pickle_fname):
            if VERBOSE: print(f"Saving GeoDataFrame to pickle file: {pickle_fname}")
            try:
                with open(pickle_fname, "wb") as handle:
                    pickle.dump(gdf, handle)
            except OSError as exc:
                warnings.warn(f"Could not save pickle file to: {pickle_fname} ({exc})", stacklevel=2)
