"""Precipitation products shared by the build, the preflight and the website (no GIS imports).

Grid sizes are display hints; acquisition reads the asset projection. Subdaily
timestamps mark interval starts, except GLDAS (interval ends).
"""
from dataclasses import dataclass
from datetime import date
import os
import re

@dataclass(frozen=True)
class Product:
    key: str
    label: str
    collection: str
    band: str
    first_year: int
    resolution: str
    interval_hours: float = 24
    multiplier: float = 1          # source value x multiplier = mm per interval (mm/h x 0.5 h; kg m-2 s-1 x 10800 s)
    end_stamped: bool = False      # timestamps mark the interval end (GLDAS)
    latitude_limit: float = 60
    backend: str = "gee"
    last_year: int | None = None
    day_definition: str = "00:00-24:00 UTC; supplied daily products retain provider day definition"

    @property
    def samples_per_day(self):
        return round(24 / self.interval_hours)

PRODUCTS = (
    Product('imerg_v07', 'GPM IMERG V07', 'NASA/GPM_L3/IMERG_V07', 'precipitation', 1998, '0.1°', interval_hours=.5, multiplier=.5),
    Product('chirps_v3_rnl', 'CHIRPS v3 Daily RNL', 'UCSB-CHC/CHIRPS/V3/DAILY_RNL', 'precipitation', 1981, '0.05°'),
    Product('chirps_v3_sat', 'CHIRPS v3 Daily SAT', 'UCSB-CHC/CHIRPS/V3/DAILY_SAT', 'precipitation', 1998, '0.05°'),
    Product('persiann_cdr', 'PERSIANN-CDR', 'NOAA/PERSIANN-CDR', 'precipitation', 1983, '0.25°'),
    Product('gldas_21', 'GLDAS 2.1', 'NASA/GLDAS/V021/NOAH/G025/T3H', 'Rainf_f_tavg', 2000, '0.25°', interval_hours=3, multiplier=10800,
            end_stamped=True),
    Product('gsmap_v8', 'GSMaP V8', 'JAXA/GPM_L3/GSMaP/v8/operational', 'hourlyPrecipRateGC', 1998, '0.1°', interval_hours=1, multiplier=1),
    Product('cfsv2', 'CFSv2', 'NOAA/CFSV2/FOR6H_HARMONIZED', 'Precipitation_rate_surface_6_Hour_Average', 1979, '~0.2°–0.31° → 0.31°',
            interval_hours=6, multiplier=21600),
)

CHELSA = Product('chelsa_prec_v21', 'CHELSA v2.1 prec',
                 'https://os.unil.cloud.switch.ch/chelsa02/chelsa/global/daily/prec/',
                 'prec', 1941, '30 arcsec (~1 km)', backend='local', last_year=2024)
ALL_PRODUCTS = PRODUCTS + (CHELSA,)

def _token(value):
    return re.sub(r'[^a-z0-9]', '', str(value).lower())

_ALIASES = {_token(name): p for p in ALL_PRODUCTS for name in (p.key, p.label, p.collection)}
_ALIASES.update({_token('CHELSA'): CHELSA, _token('CHELSA prec'): CHELSA, _token('GLDAS 2.1 precipitation'): PRODUCTS[4], _token('GPM IMERG'): PRODUCTS[0]})

def resolve(value):
    """Product of a registered name, None for a file path; an unknown "gee:" name is an error."""
    value = str(value or '').strip()
    explicit = value.lower().startswith('gee:')
    product = _ALIASES.get(_token(value[4:] if explicit else value))
    if explicit and (product is None or product.backend != 'gee'):
        raise ValueError(f'Unknown GEE precipitation source {value!r}; choose ' + ', '.join(p.key for p in PRODUCTS))
    return product

def source_value(value):
    p = resolve(value)
    return ('gee:' + p.key if p.backend == 'gee' else p.key) if p else str(value)

def coverage(product):
    """Offline coverage envelope; the download checks every requested sample."""
    return {'path': source_value(product.key), 'start': date(product.first_year, 1, 1), 'end': date(product.last_year or date.today().year - 1, 12, 31),
            'lon': (-180., 180.), 'lat': (-product.latitude_limit, product.latitude_limit)}

def website_options(max_year=2025):
    from .availability import snapshot_summary
    disabled = {key.strip() for key in os.environ.get("HYDRO2GO_DISABLED_PRECIPITATION_SOURCES", "").split(",") if key.strip()}
    return [{'key': 'local', 'label': 'ERA5-Land', 'first_year': 1951, 'last_year': max_year,
             'resolution': '0.1°'}] + [dict(key=p.key, label=p.label, first_year=p.first_year, model_first_year=max(1951, p.first_year), backend=p.backend,
                                         last_year=min(max_year, p.last_year or date.today().year-1), resolution=p.resolution,
                                         availability=snapshot_summary(p.key, min(max_year, date.today().year-1)))
                                    for p in ALL_PRODUCTS if p.key not in disabled]
