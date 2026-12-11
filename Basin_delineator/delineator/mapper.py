"""Leaflet map viewer (_viewer.html) of the delineated watersheds.

Adapted from delineator by Matthew Heberger (https://github.com/mheberger/delineator).
"""
import pandas as pd
from jinja2 import Template
from config import MAP_FOLDER, VERBOSE
import os
from pathlib import Path


def create_folder_if_not_exists(folder_path: str) -> bool:
    """Create the folder if missing; False when it cannot be created."""
    try:
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            if VERBOSE: print(f"Created folder: {folder_path}")
        return True

    except Exception as e:
        print(f"Error creating folder: {e}")
        return False


def make_map(df: pd.DataFrame) -> bool:
    """Write MAP_FOLDER/_viewer.html from the result table (columns id, result, lat, lng, area_calc, ...)."""
    cols_sorted = ['id', 'result', 'lat', 'lng', 'lat_snap', 'lng_snap', 'snap_dist', 'area_calc']

    df['id'] = df.index
    cols = df.columns.tolist()
    cols_sorted = [col for col in cols_sorted if col in cols]

    df = df[cols_sorted]

    if 'area_reported' in cols:
        df['area_reported'] = df['area_reported'].map('{:,.0f}'.format)

    df['area_calc'] = df['area_calc'].map('{:,.0f}'.format)
    df['lat'] = df['lat'].map('{:,.3f}'.format)
    df['lng'] = df['lng'].map('{:,.3f}'.format)

    if 'lat_snap' in cols:
        df['lat_snap'] = df['lat_snap'].map('{:,.3f}'.format)
        df['lng_snap'] = df['lng_snap'].map('{:,.3f}'.format)
        df.replace("nan", "", inplace=True)

    # Failed rows have no geometry to show
    df = df[df.result != 'failed']

    template_file = Path(__file__).with_name("viewer_template.html")
    with open(template_file, 'r', encoding='utf-8') as f:
        template_str = f.read()

    template = Template(template_str)

    # Column titles of the table
    columns = df.columns.to_list()
    col_names = {
        'id': 'id',
        'name': 'Name',
        'result': 'Result',
        'lat': 'Lat',
        'lng': 'Lng',
        'lat_snap': 'Lat snap',
        'lng_snap': 'Lng snap',
        'snap_dist': 'Snap dist (m)',
        'area_reported': 'Area est. (km<sup>2</sup>)',
        'area_calc': 'Area calc. (km<sup>2</sup>)',
        'perc_diff': "Perc. diff."
    }

    pretty_columns = [col_names[c] for c in columns]

    html = template.render(
        rows=df.to_dict(orient='records'),
        columns=pretty_columns,
        cols=columns
    )

    create_folder_if_not_exists(MAP_FOLDER)

    viewer_fname = f"{MAP_FOLDER}/_viewer.html"
    f = open(viewer_fname, 'w', encoding='utf-8')
    f.write(html)
    f.close()

    return True
