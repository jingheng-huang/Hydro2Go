"""Land-cover products of [Database] landuse_file and their crop-coefficient (kc) tables.

Each product has its own class -> kc table in mother_template/sphymodel/fixed_csv, copied into the model as
input/kc.tbl ([LANDUSE] CropFac = kc.tbl). Products (files in <database>/Landuse):

- globcover2009 (default): GlobCover 2009 v2.3, kc.tbl.
- esacci_lc_2015: ESA CCI Land Cover v2.0.7, map of 2015, kc_esacci_lc.tbl.
- c3s_lc_2022: Copernicus C3S Land Cover v2.1.1 (same legend and grid), map of 2022, kc_esacci_lc.tbl.
- worldcover_2021: ESA WorldCover v200 (2021, 10 m; Earth Engine ESA/WorldCover/v200), modal class on a
  3 arc-second grid, kc_worldcover.tbl.
- cgls_lc100_2019: Copernicus CGLS-LC100 v3.0.1, discrete classification of 2019 (Zenodo record 3939050),
  native 100 m grid, kc_cgls_lc100.tbl.

GlobCover and CCI share the UN-LCCS legend but some codes differ in meaning (e.g. 100-130); each table gives a
class the GlobCover kc of the class with the same meaning (mapping: docs/model_assumptions.md 1.14).

A file outside the catalog is read with the GlobCover legend. check_classes() stops the preprocess when
landuse.map holds a class without a kc value; only the declared no-data classes (GlobCover 230) keep kc = 1.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

FIXED_CSV = Path(__file__).resolve().parents[2] / 'mother_template' / 'sphymodel' / 'fixed_csv'
LANDUSE_FOLDER = 'Landuse'  # sub folder of the TP database


@dataclass(frozen=True)
class LandUseProduct:
    key: str
    label: str
    file_name: str  # in <database>/Landuse
    kc_table: str  # in mother_template/sphymodel/fixed_csv
    year: int
    resolution: str
    version: str
    nodata_classes: tuple[int, ...] = ()


GLOBCOVER_2009 = LandUseProduct(
    'globcover2009', 'GlobCover 2009', 'GLOBCOVER_L4_200901_200912_V2.3.tif', 'kc.tbl',
    2009, '300 m', 'v2.3', nodata_classes=(230,))
ESACCI_LC_2015 = LandUseProduct(
    'esacci_lc_2015', 'ESA CCI Land Cover 2015', 'ESACCI-LC-L4-LCCS-Map-300m-P1Y-2015-v2.0.7.tif',
    'kc_esacci_lc.tbl', 2015, '300 m', 'v2.0.7')

C3S_LC_2022 = LandUseProduct(
    'c3s_lc_2022', 'Copernicus Land Cover 2022', 'C3S-LC-L4-LCCS-Map-300m-P1Y-2022-v2.1.1.tif',
    'kc_esacci_lc.tbl', 2022, '300 m', 'v2.1.1')

WORLDCOVER_2021 = LandUseProduct(
    'worldcover_2021', 'ESA WorldCover 2021', 'ESA_WorldCover_v200_2021_mode3s.tif',
    'kc_worldcover.tbl', 2021, '10 m', 'v200')

CGLS_LC100_2019 = LandUseProduct(
    'cgls_lc100_2019', 'Copernicus CGLS-LC100 2019', 'CGLS-LC100_v3.0.1_2019_discrete.tif',
    'kc_cgls_lc100.tbl', 2019, '100 m', 'v3.0.1')

PRODUCTS = (GLOBCOVER_2009, ESACCI_LC_2015, C3S_LC_2022, WORLDCOVER_2021, CGLS_LC100_2019)
DEFAULT = GLOBCOVER_2009
DEFAULT_KEY = DEFAULT.key


def keys() -> list[str]:
    return [product.key for product in PRODUCTS]


def resolve(key: str | None) -> LandUseProduct | None:
    """Product of a catalog key (blank = default); None for an unknown key."""
    text = str(key or '').strip().lower()
    if not text:
        return DEFAULT
    return next((product for product in PRODUCTS if product.key == text), None)


def for_file(path: str | os.PathLike | None) -> LandUseProduct | None:
    """Catalog product of a land-cover file (by file name); None when it is not a catalog file."""
    name = os.path.basename(str(path or '').strip().replace('\\', '/')).lower()
    return next((product for product in PRODUCTS if product.file_name.lower() == name), None)


def legend_for_file(path: str | os.PathLike | None) -> LandUseProduct:
    """Product whose legend and kc table apply to ``path`` (GlobCover for a file outside the catalog)."""
    return for_file(path) or DEFAULT


def database_path(product: LandUseProduct, database_root: str | os.PathLike) -> str:
    return str(Path(database_root) / LANDUSE_FOLDER / product.file_name)


def kc_table_path(product: LandUseProduct, fixed_csv: str | os.PathLike = FIXED_CSV) -> str:
    path = Path(fixed_csv) / product.kc_table
    if not path.is_file():
        raise FileNotFoundError(f'kc table of the land-use product {product.label} is missing: {path}')
    return str(path)


def read_kc_table(path: str | os.PathLike) -> dict[int, float]:
    """{class code: kc} of a two-column PCRaster lookup table."""
    table: dict[int, float] = {}
    with open(path, 'r', encoding='utf-8') as handle:
        for number, line in enumerate(handle, 1):
            fields = line.split()
            if not fields:
                continue
            if len(fields) != 2:
                raise ValueError(f'{path} line {number}: expected "class kc", got {line.strip()!r}')
            code = int(fields[0])
            if code in table:
                raise ValueError(f'{path} line {number}: class {code} is listed twice')
            table[code] = float(fields[1])
    return table


def check_classes(codes: Iterable[int], product: LandUseProduct, kc_table: str | os.PathLike) -> list[int]:
    """Raise when a land-use class has no kc value; return the tolerated no-data classes present.

    ``codes`` are the class codes of the model cells (missing values left out).
    """
    table = read_kc_table(kc_table)
    present = sorted({int(code) for code in codes})
    unknown = [code for code in present if code not in table and code not in product.nodata_classes]
    if unknown:
        raise ValueError(
            f'landuse.map has class code(s) {unknown} without a crop coefficient in {kc_table} '
            f'({product.label} legend). The land-cover file does not match its kc table; '
            'choose the matching landuse_file product or add the classes to the table.')
    return [code for code in present if code in product.nodata_classes]


def cfg_value(value: str) -> str:
    """[Database] landuse_file value for a catalog key (database-relative), else ``value`` unchanged."""
    product = resolve(value) if str(value or '').strip() else None
    if product is None:
        return value
    return '${DATABASE_ROOT}/' + LANDUSE_FOLDER + '/' + product.file_name

