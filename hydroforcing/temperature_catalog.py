"""Temperature products (air or land surface); one selection sets Tmean, Tmin and Tmax."""
from dataclasses import dataclass
from datetime import date
import os
import re

@dataclass(frozen=True)
class TemperatureProduct:
    key: str
    label: str
    collection: str
    bands: tuple[str, ...]
    first_year: int
    resolution: str
    mode: str
    interval_hours: int = 24
    last_year: int | None = None
    complete_first_year: int | None = None
    latitude_limit: float = 60
    end_stamped: bool = False
    day_definition: str = '00:00-24:00 UTC'
    uncertainty: str = ''

    @property
    def band(self):
        return self.bands[0]

    @property
    def samples_per_day(self):
        return 24 // self.interval_hours

PRODUCTS = (
    TemperatureProduct('gldas_21', 'GLDAS 2.1', 'NASA/GLDAS/V021/NOAH/G025/T3H',
        ('Tair_f_inst',), 2000, '0.25°', 'sampled_kelvin', 3, complete_first_year=2001,
        uncertainty='Daily extrema are extrema of 3-hour samples and may underestimate the actual daily range.'),
    TemperatureProduct('cfsv2', 'CFSv2', 'NOAA/CFSV2/FOR6H_HARMONIZED',
        ('Temperature_height_above_ground', 'Minimum_temperature_height_above_ground_6_Hour_Interval',
         'Maximum_temperature_height_above_ground_6_Hour_Interval'),
        1979, '0.31°', 'interval_kelvin', 6,
        uncertainty='Daily mean is approximated from four 6-hour forecast-end instantaneous samples; extrema use the four 6-hour intervals.'),
    TemperatureProduct('chirts_daily', 'CHIRTS-daily', 'UCSB-CHG/CHIRTS/DAILY',
        ('minimum_temperature', 'maximum_temperature'), 1983, '0.05°', 'daily_extrema', last_year=2016,
        day_definition='Provider daily labels retained; supplied 24-hour extrema, day boundary not independently established',
        uncertainty='Daily mean is approximated as (Tmin + Tmax) / 2.'),
    TemperatureProduct('modis_lst', 'MODIS Terra LST', 'MODIS/061/MOD11A1',
        ('LST_Day_1km', 'LST_Night_1km', 'QC_Day', 'QC_Night'),
        2000, '~1 km', 'surface_pair', complete_first_year=2001,
        day_definition='Provider MODIS daily labels; day/night satellite overpass observations, not continuous UTC-day statistics',
        uncertainty='Land/snow surface temperature, not 2-m air temperature. Clear-sky day/night observations approximate the mean and range; they are not daily air-temperature extrema. Clouds, snow and observation time introduce uncertainty.'),
)

def _token(value):
    return re.sub(r'[^a-z0-9]', '', str(value).lower())

_ALIASES = {_token(name): p for p in PRODUCTS for name in (p.key, p.label, p.collection)}
_ALIASES.update({_token('CHIRTS'): PRODUCTS[2], _token('MODIS'): PRODUCTS[3]})

def resolve(value):
    value = str(value or '').strip()
    explicit = value.lower().startswith('gee:')
    product = _ALIASES.get(_token(value[4:] if explicit else value))
    if explicit and product is None:
        raise ValueError(f'Unknown GEE temperature source {value!r}; choose ' + ', '.join(p.key for p in PRODUCTS))
    return product

def coverage(product):
    return {'path': 'gee:' + product.key,
            'start': date(product.complete_first_year or product.first_year, 1, 1),
            'end': date(product.last_year or date.today().year-1, 12, 31),
            'lon': (-180., 180.), 'lat': (-product.latitude_limit, product.latitude_limit)}

def website_options(max_year=2025):
    disabled = {key.strip() for key in os.environ.get('HYDRO2GO_DISABLED_TEMPERATURE_SOURCES', '').split(',') if key.strip()}
    return [dict(key='local', label='ERA5-Land', first_year=1951, last_year=max_year, resolution='0.1°', uncertainty='')] + [
        dict(key=p.key, label=p.label, first_year=p.first_year,
             model_first_year=max(1951, p.complete_first_year or p.first_year),
             last_year=min(max_year, p.last_year or date.today().year-1), resolution=p.resolution,
             uncertainty=p.uncertainty, surface_temperature=p.mode == 'surface_pair')
        for p in PRODUCTS if p.key not in disabled]

def selection(values):
    """Product named in any of the three fields; two different products are an error."""
    products = [resolve(value) for value in values]
    named = {p.key for p in products if p}
    if len(named) > 1:
        raise ValueError('Tmean, Tmin and Tmax must use one temperature product; conflicting named sources: ' + ', '.join(sorted(named)))
    return next((p for p in products if p), None)
