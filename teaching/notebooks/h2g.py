"""h2g: the helper functions of the Hydro2Go course notebooks (Day 1 to Day 5).

The notebooks call these functions with one line each. You do not need to read
this file, but you may: it only uses the files of the model package.

  1. the package       use(), package_contents(), catchment_summary(), path()
  2. inputs            plot_forcing(), plot_observations()
  3. the configuration show_settings(), parameters(), copy_settings(), open_settings(), run_file()
  4. run the model     run(), run_calibrated(), experiment(), compare(), plot_sensitivity()
  5. read and score    simulated(), water_balance(), scores(), scores_by_period(), check_criteria()
  6. figures           plot_discharge(), plot_monthly(), plot_snow_cover(), plot_glacier_mass_balance(),
                       plot_components(), plot_water_balance()
  7. calibration       calibration_setup(), calibration_summary(), plot_parameter_change(), calibration_runs(),
                       criteria(), plot_criteria(), plot_parameter_ranges(), plot_component_ranges()

The glacier mass balance criterion is |simulated - observed| <= GMB_SIGMA_FACTOR x sigma (2.58 sigma), with
sigma the uncertainty (column "err") of the geodetic observation in observation.xlsx.

Every model run gets a name ("default", "calibrated", "DDFS=7", ...). Its
output is kept in <package>/results/course_runs/<name>/, so a run is never
repeated when its settings did not change. The functions of part 4 change
model_settings.cfg only while a run is going on and put it back afterwards.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

# The map libraries of the Hydro2Go runtime look for their data next to the runtime's Python.
for _var, _sub in (("PROJ_DATA", "proj"), ("GDAL_DATA", "gdal")):
    for _root in (Path(sys.base_prefix) / "share", Path(sys.base_prefix) / "Library" / "share"):
        if (_root / _sub).is_dir():
            os.environ.setdefault(_var, str(_root / _sub))

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

# ------------------------------------------------------------------ one style for all figures
plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"],
    "font.size": 11, "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.labelsize": 11, "xtick.labelsize": 10, "ytick.labelsize": 10, "legend.fontsize": 10,
    "figure.dpi": 110, "savefig.dpi": 200, "savefig.bbox": "tight", "figure.facecolor": "white",
    "axes.grid": True, "grid.color": "#d9d9d9", "grid.linewidth": 0.6, "axes.axisbelow": True,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.8,
    "legend.frameon": False, "figure.constrained_layout.use": True, "lines.solid_capstyle": "round",
    "mathtext.default": "regular"})

OBS_COLOR, SIM_COLOR, DEFAULT_COLOR = "black", "#d62728", "#9a9a9a"
RUN_COLORS = [SIM_COLOR, "#0072b2", "#009e73", "#e69f00", "#7b61a8"]  # the simulation is red; more runs get more colours
LOW_COLOR, HIGH_COLOR = "#0072b2", SIM_COLOR                         # Day 2: lower value blue, higher value red
COMPONENTS = {"rain": "#3b8bd0", "snow": "#a9d3f0", "glacier": "#7b61a8", "baseflow": "#c9a26b"}
COMPONENT_LABELS = {"rain": "rainfall runoff", "snow": "snowmelt runoff", "glacier": "glacier melt runoff", "baseflow": "baseflow"}
Q_UNIT, GMB_UNIT = "m³ s⁻¹", "m w.e. yr⁻¹"
CAL_SHADE, VAL_SHADE = "#dbe9f6", "#e6e6e6"
MONTHS = list("JFMAMJJASOND")
MIN_YEARS = 3  # snow cover: least number of cloud-free MODIS months behind a calendar-month mean
# Course criterion for the glacier mass balance: |simulated - observed| <= 2.58 sigma (99 % interval; sigma: "err" of the
# observation), the same factor as the calibration deadband for Hugonnet et al. (2021).
GMB_SIGMA_FACTOR = 2.58
GMB_BAND = f"observed ± {GMB_SIGMA_FACTOR:g} σ"
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"

pd.set_option("display.max_colwidth", None, "display.width", 200, "display.max_rows", 80)


class CourseError(Exception):
    """A problem the student can solve; shown as one short message."""


def _short_message(shell, etype, value, tb, tb_offset=None):
    print(f"\n*** {value}\n", file=sys.stderr)


try:  # in a notebook, show a CourseError as one line instead of a long traceback
    if not os.environ.get("HYDRO2GO_COURSE_BATCH"):
        get_ipython().set_custom_exc((CourseError,), _short_message)  # noqa: F821
except NameError:
    pass


def _table(frame, index=False, digits=None, wide=()):
    """A table with left-aligned text, as the notebooks show it."""
    try:
        styler = frame.style
        if not index:
            styler = styler.hide(axis="index")
        if digits is not None:
            styler = styler.format(precision=digits, na_rep="")
        text = [c for c in frame.columns if frame[c].dtype == object]
        styler = styler.set_properties(subset=text, **{"text-align": "left"})
        styler = styler.set_table_styles([{"selector": "th", "props": [("text-align", "left")]}])
        if not wide and text:  # the column with the longest text may wrap
            longest = max(text, key=lambda c: frame[c].astype(str).str.len().max())
            wide = (longest,) if frame[longest].astype(str).str.len().max() > 40 else ()
        narrow = [c for c in frame.columns if c not in wide]
        if wide:  # the long text may wrap, the short columns stay on one line
            styler = styler.set_properties(subset=narrow, **{"white-space": "nowrap"})
            styler = styler.set_properties(subset=list(wide), **{"white-space": "normal", "min-width": "14em"})
        return styler
    except Exception:  # no jinja2: the plain table
        return frame


# ============================================================ 1. the package

def _is_package(folder: Path) -> bool:
    return (folder / "model_settings.cfg").is_file() and (folder / "model" / "hydro2go.py").is_file()


def _own_package() -> Path:
    """The package that holds the notebooks: the folder above notebooks/ (or above the folder Jupyter runs in)."""
    for start in (Path.cwd(), Path(__file__).resolve().parent):
        for folder in (start, *start.parents):
            if _is_package(folder):
                return folder
    raise CourseError("These notebooks are not inside a Hydro2Go package.\n"
                      "    Open them from the launcher of a package (type 3), or give the folder of a package:\n"
                      "    h2g.use(\"path/to/the/package\"), the folder that holds model_settings.cfg and the launchers.")


class Package:
    def __init__(self, folder=None):
        if folder is None:
            self.root = _own_package()
            # relative to the notebook (".." from notebooks/): no personal folder appears in a notebook
            self.given = os.path.relpath(self.root) if self.root.anchor == Path.cwd().anchor else str(self.root)
        else:
            self.given = str(folder).strip()  # as written in the notebook
            self.root = Path(self.given).expanduser().resolve()
        self.settings = self.root / "model_settings.cfg"
        self.launcher = self.root / "model" / "hydro2go.py"
        if not _is_package(self.root):
            raise CourseError(f"'{self.given}' is not an unzipped Hydro2Go package (no model_settings.cfg found there).\n"
                              "    Give h2g.use() the folder that holds model_settings.cfg, README.txt and the launchers\n"
                              "    (a path relative to this notebook), or h2g.use() for the package of this notebook.")
        self.name = self.root.name
        self.runmodel = self.root / "model" / "Runmodel"
        self.input = self.runmodel / "input"
        self.calibration = self.runmodel / "Run_calibration"
        self.runs = self.root / "results" / "course_runs"
        self.figures = self.root / "results" / "course_figures"
        self.cache = {}


_package = None


def _p() -> Package:
    if _package is None:
        raise CourseError("No package yet. Run the first code cell (h2g.use()).")
    return _package


def use(folder=None):
    """Choose the model package all other functions work on.

    use()                 the package that holds this notebook (its notebooks/ folder)
    use("../../Other")    another unzipped package: its folder, relative to this notebook (or a full path)
    """
    global _package
    _package = Package(folder)
    backup = _package.settings.with_name("model_settings.course_backup.cfg")
    if backup.is_file():  # a run was interrupted: put the settings back
        shutil.copy2(backup, _package.settings)
        backup.unlink()
    saved = sorted(f.name for f in _package.runs.iterdir() if (f / "QAllDTS.csv").is_file()) if _package.runs.is_dir() else []
    print(f"Package: {_package.name}   " + ("(the package that holds this notebook)" if folder is None
                                            else f"(folder: {_package.given})"))
    print("Saved simulations: " + (", ".join(saved) if saved else "none yet"))


def path(relative=""):
    """The full path of a file of the package, e.g. h2g.path("model_settings.cfg")."""
    return _p().root / relative


def _read(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def _option_line(lines, option):
    hits = [i for i, line in enumerate(lines) if re.match(rf"\s*{re.escape(option)}\s*=", line, re.IGNORECASE)]
    if len(hits) != 1:
        raise CourseError(f"model_settings.cfg has {len(hits)} lines '{option} = ...' (one is needed). Check the spelling.")
    return hits[0]


def get_setting(text, option):
    """The value of 'option = value' in the text of a settings file."""
    lines = text.splitlines()
    return lines[_option_line(lines, option)].split("=", 1)[1].strip()


def set_setting(text, option, value):
    """The settings text with a new value for one option; every other line stays as it is.
    A value in brackets keeps its form: [1.0],Band1 becomes [0.8],Band1."""
    lines = text.splitlines(keepends=True)
    i = _option_line(lines, option)
    left, old = lines[i].split("=", 1)
    end, old = old[len(old.rstrip()):], old.strip()
    if old.startswith("[") and "]" in old:
        cut = old.index("]") + 1
        new = re.sub(NUMBER, str(value), old[:cut]) + old[cut:]
    else:
        new = str(value)
    lines[i] = f"{left}= {new}{end}"
    return "".join(lines)


def _setting(option, default=None):
    """One value of model_settings.cfg as it is now; default when the option is missing."""
    try:
        return get_setting(_read(_p().settings), option)
    except CourseError:
        return default


def _number(value):
    found = re.search(NUMBER, str(value))
    return float(found.group()) if found else np.nan


def _calibration_setting(option):
    """One value of [Calibration] in the calibration template, e.g. the windows of the observations."""
    template = _p().calibration / "standard_global.tpl"
    if not template.is_file():
        return None
    found = re.search(rf"^{re.escape(option)}\s*=\s*(.+)$", _read(template), re.MULTILINE)
    if not found:
        return None
    try:
        return ast.literal_eval(found.group(1).strip())
    except (ValueError, SyntaxError):
        return found.group(1).strip()


def _window(prefix):
    """(first, last) year of the calibration window of the observations whose sheet starts with prefix, or None."""
    windows = _calibration_setting("observation_sheetname_date") or {}
    for sheet, dates in windows.items():
        if sheet.startswith(prefix):
            years = [int(y) for y in re.findall(r"\d{4}", " ".join(str(d) for d in dates))]
            return (min(years), max(years)) if years else None
    return None


def calibration_years():
    """(first, last) year of the runoff observations used by the calibration, or None."""
    return _window("TR")


def forcing_years():
    """(first, last) year of the meteorological forcing in the package."""
    return int(_forcing()["daily"].index.year.min()), int(_forcing()["daily"].index.year.max())


def _model_years():
    """(first year, last year, spin-up years) of model_settings.cfg."""
    return tuple(int(_number(_setting(k, 0))) for k in ("startyear", "endyear", "spinupyears"))


FORCING = [  # (option in model_settings.cfg, variable, unit)
    ("precnetcdf", "precipitation", "mm d⁻¹"), ("tempnetcdf", "mean air temperature", "°C"),
    ("TminNetcdf", "minimum air temperature", "°C"), ("TmaxNetcdf", "maximum air temperature", "°C")]


def package_contents():
    """The folders and files of the package that the simulation reads or writes, and their role."""
    p = _p()
    first, last = forcing_years()
    forcing = [(Path(_setting(option)).name, variable) for option, variable, _ in FORCING if _setting(option)]
    static = "topography, drainage network, soils, land cover" + (", glaciers" if _glaciers() is not None else "")
    lines = [(f"{p.name}/", ""),
             ("├── model_settings.cfg", "configuration file: modules, simulation period, input files, parameters"),
             ("├── model/Runmodel/input/", f"catchment properties (maps and tables): {static}"),
             ("│   └── forcing/", f"meteorological forcing, daily grids {first}–{last}:")]
    for k, (name, variable) in enumerate(forcing):
        lines.append(("│       " + ("└── " if k == len(forcing) - 1 else "├── ") + name, variable))
    lines += [("├── model/observations/observation.xlsx", "observations: discharge, MODIS snow cover fraction, glacier mass balance"),
              ("└── results/model_output/", "output of the latest simulation (CSV tables)")]
    width = max(len(left) for left, _ in lines) + 3
    for left, what in lines:
        print(f"{left:<{width}}{what}".rstrip())


def catchment_summary():
    """The catchment and the model set-up in a few numbers."""
    p = _p()
    start, end, spinup = _model_years()
    grid = _grid()
    print(f"Catchment          {p.name}: {grid['area']:,.0f} km², elevation of the model cells "
          f"{grid['elevation'].min():,.0f}–{grid['elevation'].max():,.0f} m a.s.l.")
    print(f"Model grid         {int(grid['inside'].sum())} cells of {grid['res']:g} km × {grid['res']:g} km"
          + (f"; outlet at {grid['outlet_lonlat'][1]:.2f}° N, {grid['outlet_lonlat'][0]:.2f}° E" if grid.get("outlet_lonlat") else ""))
    glaciers = _glaciers()
    if glaciers is not None:
        print(f"Glaciers           {glaciers['area']:,.0f} km² ({100 * glaciers['area'] / grid['area']:.1f} % of the catchment), "
              f"{glaciers['count']:,} glaciers")
    print(f"Simulation period  {start}–{end}, daily time step; spin-up {start}–{start + spinup - 1}, "
          f"evaluation from {start + spinup}")
    try:
        first, last = forcing_years()
        print(f"Forcing            {first}–{last}, daily precipitation and air temperature (mean, min, max)")
    except CourseError:
        pass
    obs = _observed_discharge()
    if obs is None:
        print("Observations       none in this package")
    else:
        valid = obs.dropna()
        step = "monthly" if _monthly_obs() else "daily"
        snow = _observed_snow()
        print(f"Observations       {step} discharge {valid.index.year.min()}–{valid.index.year.max()}"
              + (f"; MODIS snow cover fraction {snow.dropna().index.year.min()}–{snow.dropna().index.year.max()}" if snow is not None else "")
              + "".join(f"; glacier mass balance {period.replace('-', '–')}" for *_, period in _gmb_bands()))
    years = calibration_years()
    if years:
        validated = (years[1] + 1, min(int(obs.dropna().index.year.max()), end)) if obs is not None else None
        print(f"Calibration period {years[0]}–{years[1]} (discharge)"
              + (f"; validation period {validated[0]}–{validated[1]}" if validated and validated[1] > years[1] else ""))


# ===================================== 2. catchment, forcing and observations

def _raster(name, band=1):
    """One map of model/Runmodel/input as an array (NaN where the map has no value)."""
    import rasterio
    file = _p().input / name
    if not file.is_file():
        raise CourseError(f"The package has no map {file}.")
    with rasterio.open(file) as src:
        data = src.read(band, masked=True).astype(float).filled(np.nan)
        return data, src.transform


def _grid():
    """The model grid: which cells belong to the catchment, their fraction inside it, elevation, outlet."""
    p = _p()
    if "grid" in p.cache:
        return p.cache["grid"]
    text = _read(p.settings)
    clone, transform = _raster(get_setting(text, "mask"))
    inside = clone == 1
    res = transform.a / 1000.0
    ny, nx = inside.shape
    x0, y0 = transform.c, transform.f - ny * transform.a  # lower left corner (m)
    fraction_map = _setting("basin_fraction")
    fraction = _raster(fraction_map)[0] if fraction_map and (p.input / fraction_map).is_file() else inside.astype(float)
    fraction = np.where(inside, np.nan_to_num(fraction, nan=0.0), 0.0)
    dem = _raster(get_setting(text, "dem"))[0]
    grid = {"inside": inside, "fraction": fraction, "dem": dem, "res": res,
            "area": float(fraction.sum() * res * res), "elevation": dem[inside]}
    info = p.input / "basin_fraction.json"
    if info.is_file():
        grid["area"] = float(json.loads(_read(info)).get("polygon_area_km2", grid["area"]))
    try:  # outlet = the cell of the station map
        station = _raster(get_setting(text, "locations"))[0]
        rows, cols = np.where(station > 0)
        grid["outlet"] = [(int(r), int(c)) for r, c in zip(rows, cols)]
    except CourseError:
        grid["outlet"] = []
    if grid["outlet"]:
        try:
            from pyproj import Transformer
            import rasterio
            with rasterio.open(p.input / get_setting(text, "mask")) as src:
                crs = src.crs
            row, col = grid["outlet"][0]
            x, y = x0 + (col + 0.5) * res * 1000, y0 + (ny - row - 0.5) * res * 1000
            grid["outlet_lonlat"] = Transformer.from_crs(crs, 4326, always_xy=True).transform(x, y)
        except Exception:
            pass
    p.cache["grid"] = grid
    return grid


def _glaciers():
    """Glacier area (km²) inside the catchment and number of glaciers, from the glacier table of the model."""
    p = _p()
    if "glaciers" in p.cache:
        return p.cache["glaciers"]
    file = p.input / (_setting("glactable") or "glacier.csv")
    if not file.is_file() or _number(_setting("GlacFLAG", 0)) != 1:
        p.cache["glaciers"] = None
        return None
    table = pd.read_csv(file)
    cell = _grid()["res"] ** 2
    inside = table["BASIN_FRAC"] if "BASIN_FRAC" in table else 1.0
    table["area_km2"] = table["FRAC_GLAC"] * inside * cell  # glacier area inside the catchment
    p.cache["glaciers"] = {"area": float(table["area_km2"].sum()), "count": int(table["GLAC_ID"].nunique())}
    return p.cache["glaciers"]


def _forcing():
    """The meteorological forcing: daily catchment means, and the mean annual cycle in three elevation zones."""
    p = _p()
    if "forcing" in p.cache:
        return p.cache["forcing"]
    try:
        import xarray as xr
    except ImportError:
        raise CourseError("The forcing files need the package xarray (it is part of the Hydro2Go runtime).") from None
    grid, text = _grid(), _read(p.settings)
    weight = grid["fraction"] / grid["fraction"].sum()

    def cube(option):
        file = p.runmodel / get_setting(text, option)
        if not file.is_file():
            raise CourseError(f"Forcing file not found: {file}")
        with xr.open_dataset(file) as data:
            name = [v for v in data.data_vars if data[v].ndim == 3][0]
            values = data[name].transpose("time", ...).values.astype(float)
            if data[name].dims[1] in data.coords and data[data[name].dims[1]].values[0] < data[data[name].dims[1]].values[-1]:
                values = values[:, ::-1, :]  # rows from north to south, as the maps of the model
            return values, pd.DatetimeIndex(data["time"].values)

    prec, time = cube("precnetcdf")
    shift = 0.0  # temperature at the elevation of the model cells
    if _number(_setting("temperature_downscale_flag", 0)) == 1:
        name = _setting("t_model_minus_nc_dem")
        if name and (p.input / name).is_file():
            shift = np.nan_to_num(_raster(name)[0]) * _number(_setting("tlapse", 0))
    temperature = {key: cube(option)[0] + shift for key, option in
                   (("T", "tempnetcdf"), ("Tmin", "TminNetcdf"), ("Tmax", "TmaxNetcdf"))}
    daily = pd.DataFrame({"P": (prec * weight).sum(axis=(1, 2))}, index=time)
    for key, values in temperature.items():
        daily[key] = (values * weight).sum(axis=(1, 2))
    elevation = np.where(grid["inside"], grid["dem"], np.nan)
    limits = np.nanquantile(elevation, [0, 1 / 3, 2 / 3, 1])
    zones = {}
    for low, high in zip(limits[:-1], limits[1:]):
        mask = (elevation >= low) & (elevation <= high)
        series = pd.Series(temperature["T"][:, mask].mean(axis=1), index=time)
        zones[f"{low:,.0f}–{high:,.0f} m a.s.l."] = series.groupby(series.index.month).mean()
    p.cache["forcing"] = {"daily": daily, "zones": zones}
    return p.cache["forcing"]


def _twin(ax, label):
    """A second y-axis on the right for the air temperature."""
    warm = ax.twinx()
    warm.set_ylabel(label, color="#c0392b")
    warm.tick_params(axis="y", colors="#c0392b")
    warm.spines["right"].set_visible(True)
    warm.spines["right"].set_color("#c0392b")
    warm.grid(False)
    return warm


def plot_forcing(save=None):
    """The forcing over time: annual totals and means, the mean annual cycle, and air temperature by elevation zone."""
    forcing = _forcing()
    daily = forcing["daily"]
    fig = plt.figure(figsize=(13, 7.6))
    axes = fig.subplot_mosaic([["top", "top"], ["left", "right"]])
    top, left, right = axes["top"], axes["left"], axes["right"]
    annual_p, annual_t = daily["P"].groupby(daily.index.year).sum(), daily["T"].groupby(daily.index.year).mean()
    top.bar(annual_p.index, annual_p, color="#6baed6", width=0.75)
    top.set(ylabel="Precipitation (mm yr⁻¹)", title="Annual precipitation and mean annual air temperature (catchment mean)")
    top.set_xticks(annual_p.index[::2])
    warm = _twin(top, "Air temperature (°C)")
    warm.plot(annual_t.index, annual_t, color="#c0392b", marker="o", ms=4, lw=1.8)
    spread = max(np.ptp(annual_t), 1.0)
    warm.set_ylim(annual_t.min() - 1.6 * spread, annual_t.max() + 0.25 * spread)
    top.set_ylim(0, annual_p.max() * 1.45)
    top.legend(handles=[Patch(fc="#6baed6", label="precipitation"),
                        plt.Line2D([], [], color="#c0392b", marker="o", ms=4, label="air temperature")], loc="upper left", ncol=2)
    monthly_p = daily["P"].resample("MS").sum()
    cycle_p = monthly_p.groupby(monthly_p.index.month).mean()
    cycle = daily[["T", "Tmin", "Tmax"]].groupby(daily.index.month).mean()
    left.bar(range(1, 13), cycle_p, color="#6baed6", width=0.75)
    left.set(ylabel="Precipitation (mm month⁻¹)", title="Mean annual cycle (catchment mean)", ylim=(0, cycle_p.max() * 1.25))
    left.set_xticks(range(1, 13), MONTHS)
    warm = _twin(left, "Air temperature (°C)")
    warm.fill_between(range(1, 13), cycle["Tmin"], cycle["Tmax"], color="#c0392b", alpha=0.15, lw=0)
    warm.plot(range(1, 13), cycle["T"], color="#c0392b", marker="o", ms=4, lw=1.8)
    warm.axhline(0, color="#c0392b", lw=0.8, ls=":")
    left.legend(handles=[Patch(fc="#6baed6", label="precipitation"),
                         plt.Line2D([], [], color="#c0392b", marker="o", ms=4, label="mean air temperature"),
                         Patch(fc="#c0392b", alpha=0.15, label="daily minimum to maximum")], loc="upper left", fontsize=9)
    for (label, series), color in zip(forcing["zones"].items(), ["#d6604d", "#756bb1", "#2171b5"]):
        right.plot(range(1, 13), series, color=color, marker="o", ms=4, lw=1.8, label=label)
    right.axhline(0, color="black", lw=1)
    low, high = right.get_ylim()
    right.axhspan(0, max(high, 1), color="#fde0dd", alpha=0.45, lw=0)
    right.text(0.02, 0.97, "T > 0 °C: snow and ice melt possible", transform=right.transAxes, va="top", fontsize=9, color="#a63603")
    right.set(ylim=(low, max(high, 1)), ylabel="Air temperature (°C)", title="Mean air temperature by elevation zone")
    right.set_xticks(range(1, 13), MONTHS)
    right.legend(loc="lower center", fontsize=9, title="cells at", title_fontsize=9)
    _finish(fig, save)
    print(f"Catchment mean {daily.index.year.min()}–{daily.index.year.max()}: precipitation {annual_p.mean():.0f} mm yr⁻¹, "
          f"air temperature {annual_t.mean():.1f} °C (forcing before the correction factors of the model).".replace(" -", " −"))


def _named_sheets(prefix):
    """{sheet name: table} of the observation workbook for the sheets whose names start with prefix (TR, scf, gmb)."""
    p = _p()
    if "workbook" not in p.cache:
        file = p.root / "model" / "observations" / "observation.xlsx"
        p.cache["workbook"] = pd.read_excel(file, sheet_name=None) if file.is_file() else {}
    return {sheet: table for sheet, table in p.cache["workbook"].items() if re.fullmatch(prefix + r"(\d+|_mean)", sheet)}


def _sheets(prefix):
    return list(_named_sheets(prefix).values())


def _dated(table):
    """A table with year, month (and day) columns, indexed by date."""
    parts = {"year": table["year"], "month": table["month"], "day": table["day"] if "day" in table else 1}
    return table.set_index(pd.to_datetime(pd.DataFrame(parts)))


def _observed_discharge():
    """Observed discharge at the outlet (m³ s⁻¹): daily, or one value per month."""
    tables = _sheets("TR")
    return _dated(tables[0])["value"] if tables else None


def _monthly_obs():
    """True when the gauge gives one value per month."""
    obs = _observed_discharge()
    return obs is not None and "day" not in _sheets("TR")[0].columns


def _step():
    return "monthly" if _monthly_obs() else "daily"


def _observed_snow():
    """MODIS snow cover fraction (%), the mean of the elevation bands, one value per month."""
    tables = _sheets("scf")
    return pd.concat([_dated(t)["value"] for t in tables], axis=1).mean(axis=1, skipna=False) if tables else None


def _gmb_limits():
    """{sheet: GMB_SIGMA_FACTOR x sigma} of the glacier mass balance observations (sigma = column "err" of the sheet)."""
    limits = {}
    for sheet, table in _named_sheets("gmb").items():
        if "err" not in table or table["err"].isna().all():
            raise CourseError(f"The glacier mass balance sheet '{sheet}' of observation.xlsx has no uncertainty (column err).")
        limits[sheet] = GMB_SIGMA_FACTOR * float(table["err"].mean())
    return limits


def _gmb_bands():
    """[(first year, last year, observed mean, half width GMB_SIGMA_FACTOR x sigma, period)] of the first glacier
    mass balance sheet: the simulated mean meets the criterion when |simulated - observed| <= half width."""
    tables = _named_sheets("gmb")
    if not tables:
        return []
    sheet, obs = next(iter(tables.items()))
    rows = []
    for _, row in obs.iterrows():
        start, end = (int(y) for y in str(row["period"]).split("-"))
        rows.append((start, end, float(row["value"]), GMB_SIGMA_FACTOR * float(row["err"]), str(row["period"])))
    return rows


def _shade(ax, years, color, label=None):
    if years:
        ax.axvspan(pd.Timestamp(years[0], 1, 1), pd.Timestamp(years[1], 12, 31), color=color, lw=0, label=label, zorder=0)


def _validation_window():
    """(first, last) year of the discharge after the calibration period and inside the simulation, or None."""
    calibrated, obs = calibration_years(), _observed_discharge()
    if not calibrated or obs is None or not len(obs.dropna()):
        return None
    last = min(int(obs.dropna().index.year.max()), _model_years()[1])
    return (calibrated[1] + 1, last) if last > calibrated[1] else None


def plot_observations(save=None):
    """The observations of the simulation period: discharge, MODIS snow cover fraction, glacier mass balance."""
    discharge, snow, gmb = _observed_discharge(), _observed_snow(), _gmb_bands()
    if discharge is None and snow is None and not gmb:
        print("This package has no observations.")
        return
    start, end, spinup = _model_years()
    first, last = start + spinup, end  # the years with model results
    fig = plt.figure(figsize=(13, 7.6))
    axes = fig.subplot_mosaic([["top", "top", "top"], ["left", "left", "right"]])
    top, left, right = axes["top"], axes["left"], axes["right"]
    if discharge is not None:
        shown = discharge[(discharge.index.year >= first) & (discharge.index.year <= last)]
        _shade(top, calibration_years(), CAL_SHADE, "calibration period")
        _shade(top, _validation_window(), VAL_SHADE, "validation period")
        top.plot(shown, color=OBS_COLOR, lw=1.1, **({"marker": "o", "ms": 2} if _monthly_obs() else {}))
        step = "monthly" if _monthly_obs() else "daily"
        record = discharge.dropna()
        top.set(ylabel=f"Discharge ({Q_UNIT})", ylim=(0, None), xlim=(pd.Timestamp(first, 1, 1), pd.Timestamp(last, 12, 31)),
                title=f"Observed {step} discharge at the outlet (record {record.index.year.min()}–{record.index.year.max()}; "
                      f"shown: simulation period {first}–{last})")
        top.legend(loc="upper right", ncol=2, frameon=True, facecolor="white", edgecolor="none", framealpha=0.95)
    else:
        top.axis("off")
    if snow is not None:
        _shade(left, _window("scf"), CAL_SHADE, "calibration period")
        left.plot(snow, color=OBS_COLOR, marker="o", ms=2.5, lw=0.8)
        left.set(ylabel="Snow cover fraction (%)", ylim=(0, 100),
                 title="MODIS snow cover fraction, glacier-free area (gaps: too few cloud-free days)")
        left.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="none", framealpha=0.95)
    else:
        left.axis("off")
    if gmb:
        for k, (begin, finish, value, half, period) in enumerate(gmb):
            right.bar(k, 2 * half, bottom=value - half, width=0.5, color="black", alpha=0.18, label=GMB_BAND if k == 0 else None)
            right.plot([k - 0.25, k + 0.25], [value, value], color="black", lw=2.6, label="observed mean" if k == 0 else None)
            right.text(k + 0.3, value, f"{value:+.2f} ± {half:.2f}", va="center", fontsize=10)
        right.text(0.02, 0.03, "σ: observational uncertainty", transform=right.transAxes, fontsize=9, color="#4d4d4d")
        right.axhline(0, color="black", lw=0.8)
        right.set_xticks(range(len(gmb)), [period.replace("-", "–") for *_, period in gmb])
        right.set(xlim=(-0.6, len(gmb) + 0.4), ylabel=f"Glacier mass balance ({GMB_UNIT})",
                  title="Geodetic glacier mass balance")
        low = min(v - h for _, _, v, h, _ in gmb)
        right.set_ylim(min(low * 1.6, -0.1), max(0.1, -low * 0.3))
        right.grid(axis="x", visible=False)
        right.legend(loc="lower right", fontsize=9)
    else:
        right.axis("off")
    _finish(fig, save)


# ========================================================= 3. the settings

def _parse(text):
    """[(section, option, value, line number)] of a settings text, in the order of the file."""
    section, rows = "", []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
        elif "=" in stripped and not stripped.startswith(("#", ";")):
            option, value = (part.strip() for part in stripped.split("=", 1))
            rows.append((section, option, value, number))
    return rows


def show_settings(section, *options, comments=True):
    """Print the lines of one section of model_settings.cfg exactly as they are in the file.

    show_settings("TIMING")              the whole section
    show_settings("SNOW", "DDFS")        only the lines of some options
    show_settings("SNOW", comments=False) without the comment lines
    """
    lines = _read(_p().settings).splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip().lower() == f"[{section.lower()}]"]
    if not starts:
        names = ", ".join(dict.fromkeys(s for s, _, _, _ in _parse("\n".join(lines))))
        raise CourseError(f"model_settings.cfg has no section [{section}]. Its sections are: {names}")
    end = next((i for i in range(starts[0] + 1, len(lines)) if lines[i].strip().startswith("[") and lines[i].strip().endswith("]")),
               len(lines))
    wanted = [o.lower() for o in options]
    print(f"model_settings.cfg, lines {starts[0] + 1}-{end}:\n")
    for number in range(starts[0], end):
        line = lines[number]
        stripped = line.strip()
        if not stripped or stripped.startswith("#*"):
            continue
        is_comment = stripped.startswith(("#", ";"))
        if is_comment and (not comments or wanted):
            continue
        if wanted and number != starts[0] and stripped.split("=")[0].strip().lower() not in wanted:
            continue
        print(f"{number + 1:>4} | {line.expandtabs(4).rstrip()}")


PARAMETERS = [  # (name in the calibration, option in model_settings.cfg, meaning, unit, default, range, process) (Table S1 of the paper)
    ("pcf1", "precnetcdfinput", "precipitation correction factor of the glacier-free part of the cells", "–", 1, "0.1 to 3", "forcing"),
    ("gpcf1", "glacier_precnetcdfinput", "precipitation correction factor on glaciers", "–", 1, "0.1 to 5", "forcing"),
    ("pg1", "gradients", "precipitation gradient: relative increase of precipitation with elevation", "m⁻¹", 0, "0 to 0.003", "forcing"),
    ("tem1", "tempnetcdfinput", "air temperature correction: added to all air temperatures", "°C", 0, "−7 to 7", "forcing"),
    ("tlapse", "tlapse", "air temperature lapse rate", "°C m⁻¹", -0.0065, "−0.009 to −0.003", "forcing"),
    ("ts_snow", "TCrit", "threshold air temperature for snowfall", "°C", 0, "0 to 1.5", "snow"),
    ("ddf_snow", "DDFS", "degree-day factor of snow", "mm °C⁻¹ d⁻¹", 4, "2 to 7", "snow"),
    ("snow_cp", "SnowSC", "water retention capacity of the snowpack (fraction of snow water equivalent)", "–", 0.1, "0.05 to 0.5", "snow"),
    ("cfr", "CFR", "refreezing coefficient of liquid water in the snowpack", "–", 0.05, "0.001 to 0.1", "snow"),
    ("ice_ratio", "ddfg", "degree-day factor of clean ice (1.5 × DDFS by default)", "mm °C⁻¹ d⁻¹", 6, "1.1–2 × DDFS", "glacier"),
    ("deb_ratio", "ddfdg", "degree-day factor of debris-covered ice (0.5 × ddfg by default)", "mm °C⁻¹ d⁻¹", 3, "0.2–1 × ddfg", "glacier"),
    ("glar_f", "glacf", "glacier runoff fraction: share of glacier melt that runs off directly (the rest recharges groundwater)", "–", 0.65, "0.2 to 1", "glacier"),
    ("root_heit", "RootDepthFlat", "thickness of the root zone", "mm", 180, "50 to 2000", "soil"),
    ("sub_heit", "SubDepthFlat", "thickness of the subzone", "mm", 600, "300 to 1000", "soil"),
    ("cap_max", "CapRiseMax", "maximum capillary rise from the subzone to the root zone", "mm d⁻¹", 1.01, "1 to 5", "soil"),
    ("delta_gw", "deltaGw", "groundwater recharge delay time", "d", 1, "1 to 500", "groundwater"),
    ("split_gw", "SplitGW", "fraction of the recharge to the slow groundwater layer", "–", 0.65, "0.001 to 1", "groundwater"),
    ("alpha1_gw", "alphaGw1", "baseflow recession coefficient of the fast groundwater layer", "d⁻¹", 0.05, "0.017 to 1", "groundwater"),
    ("alpha2_gw", "alphaGw2", "baseflow recession coefficient of the slow groundwater layer", "d⁻¹", 0.005, "0.0005 to 0.017", "groundwater"),
    ("base_th1", "BaseThresh1", "threshold storage of the fast groundwater layer for baseflow", "mm", 0.1, "0.01 to 20", "groundwater"),
    ("kx_route", "kx", "routing (flow recession) coefficient: close to 1 = slow, attenuated flow", "–", 0.94, "0.01 to 0.99", "routing"),
]


def _bounds():
    """Run_calibration/parameter.csv indexed by the calibration name, with the range in the units of the settings file."""
    p = _p()
    if "bounds" not in p.cache:
        file = p.calibration / "parameter.csv"
        table = pd.read_csv(file).set_index("NAME") if file.is_file() else pd.DataFrame()
        if len(table):
            both = pd.concat([table["low"] * table["scale"] + table["offset"], table["up"] * table["scale"] + table["offset"]], axis=1)
            table["cfg_low"], table["cfg_up"] = both.min(axis=1), both.max(axis=1)
            table["calibrated"] = ~table["PARTRANS"].isin(["fixed", "tied"])
        p.cache["bounds"] = table
    return p.cache["bounds"]


def parameters(*names, run=None):
    """The parameters of the model as a table: where they are in model_settings.cfg, their value, meaning,
    range, and whether the automatic calibration changes them.

    parameters()                       all of them
    parameters("DDFS", "kx")           only some
    parameters(run="calibrated")       with the values of a saved run instead of the file
    """
    text = _settings_of(run) if run else _read(_p().settings)
    where = {option.lower(): section for section, option, _, _ in _parse(text)}
    bounds = _bounds()
    wanted = [n.lower() for n in names]
    rows = []
    for pest, option, meaning, unit, default, default_range, process in PARAMETERS:
        if option.lower() not in where or (wanted and option.lower() not in wanted):
            continue
        value = _number(get_setting(text, option))
        span, calibrated = default_range, ""
        if pest in bounds.index:
            row = bounds.loc[pest]
            calibrated = "yes" if row["calibrated"] else "no"
            if pest == "ice_ratio":
                span = f"{row['low']:g}–{row['up']:g} × DDFS"
            elif pest == "deb_ratio":
                span = f"{row['low']:g}–{row['up']:g} × ddfg"
            else:
                span = f"{_short(row.cfg_low)} to {_short(row.cfg_up)}"
        rows.append({"process": process, "parameter": option, "section": f"[{where[option.lower()]}]", "value": f"{value:g}",
                     "unit": unit, "calibration range": span, "calibrated": calibrated, "meaning": meaning})
    missing = [n for n in wanted if n not in [r["parameter"].lower() for r in rows]]
    if missing:
        raise CourseError(f"No parameter called {', '.join(missing)}. Run h2g.parameters() to see all names.")
    table = pd.DataFrame(rows)
    if not len(bounds):
        table = table.drop(columns="calibrated")
    return _table(table, wide=("meaning",))


def _short(value):
    """A number with three significant digits, with a proper minus sign."""
    return f"{float(f'{value:.3g}'):g}".replace("-", "−")


def _config_file(name):
    """The configuration file of a name: <package>/<name>.cfg ('model_settings' is the file of the package)."""
    name = Path(str(name)).stem if str(name).endswith(".cfg") else str(name)
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", name):
        raise CourseError(f"'{name}': use letters, digits, '_' or '-' for the name of a configuration file.")
    return name, _p().root / f"{name}.cfg"


def open_settings(name="model_settings"):
    """Open a configuration file of the package (model_settings.cfg or one of your copies) in a text editor."""
    name, file = _config_file(name)
    if not file.is_file():
        raise CourseError(f"There is no {name}.cfg in the package. Make it first: h2g.copy_settings(\"{name}\").")
    print(f"Configuration file: {Path(_p().given) / file.name}")
    if os.environ.get("HYDRO2GO_COURSE_BATCH") or os.environ.get("HYDRO2GO_NO_OPEN"):  # batch runs: no editor
        return
    try:
        if os.name == "nt":
            subprocess.Popen(["notepad.exe", str(file)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-t", str(file)])
        else:
            subprocess.Popen(["xdg-open", str(file)])
        print("It opens in a text editor. Change a value, SAVE the file, and come back here.")
    except OSError:
        print("Open it with a text editor (Notepad, TextEdit, gedit ...), change a value and save the file.")


def copy_settings(name, base="default"):
    """Make your own configuration file <name>.cfg in the package: a copy of the settings of a run (default:
    the default simulation; base="calibrated" copies the calibrated one), and open it in a text editor.
    An existing file is never overwritten. model_settings.cfg itself is not changed."""
    name, file = _config_file(name)
    if name in ("model_settings", "default", "calibrated"):
        raise CourseError(f"The name '{name}' is taken. Choose another name, for example h2g.copy_settings(\"my_test\").")
    if file.is_file():
        print(f"{file.name} already exists; it is kept as it is.")
    else:
        _write(file, _settings_of(base))
        print(f"Made {file.name}: a copy of the settings of the '{base}' simulation.")
    open_settings(name)


def _differences(old, new):
    """[(section, option, old value, new value)] where two settings texts differ."""
    before = {(s.lower(), o.lower()): v for s, o, v, _ in _parse(old)}
    rows = []
    for section, option, value, _ in _parse(new):
        earlier = before.get((section.lower(), option.lower()))
        if earlier is not None and earlier != value:
            rows.append((section, option, earlier, value))
    return rows


def run_file(name, base="default"):
    """Run the model with your configuration file <name>.cfg, keep the results under the same name, and compare
    them with a run (default: the default simulation). model_settings.cfg is not changed."""
    name, file = _config_file(name)
    if name in ("model_settings", "default", "calibrated"):
        raise CourseError(f"The name '{name}' is taken. Use your own file, for example h2g.copy_settings(\"my_test\").")
    if not file.is_file():
        raise CourseError(f"There is no {name}.cfg in the package. Make it first: h2g.copy_settings(\"{name}\").")
    text = _read(file)
    edited = _differences(_settings_of(base), text)
    if edited:
        print(f"{file.name} differs from '{base}': " + ", ".join(f"[{section}] {option} = {old} → {new}"
                                                        for section, option, old, new in edited))
    else:
        print(f"{file.name} has the same settings as '{base}'. Change a value in the file and save it to see an effect.")
    _run_with(name, text)
    return compare(base, name)


# ======================================================== 4. run the model

def _runtime_env():
    """The environment of a model run: as for this Jupyter, without what only the notebook uses."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "MPLBACKEND")}
    env.update(HYDRO2GO_NO_OPEN="1", PYTHONUNBUFFERED="1")
    return env


def _runtime_python():
    """The Python of the Hydro2Go runtime: the one these notebooks run in (launcher, type 3)."""
    if importlib.util.find_spec("pcraster") is None:
        raise CourseError("This Jupyter does not run in the Hydro2Go runtime, so it cannot run the model.\n"
                          "    Close it and open the notebooks from the launcher of the package: start Run-Windows.bat,\n"
                          "    Run-macOS.command or run-linux.sh, type 3 and press Enter.")
    return sys.executable


def _launch(name):
    """Run the model with the launcher of the package: python model/hydro2go.py run."""
    p = _p()
    first, last, _ = _model_years()
    total = max(last - first + 1, 1)
    process = subprocess.Popen([_runtime_python(), str(p.launcher), "run"], cwd=str(p.root), text=True,
                               env=_runtime_env(), start_new_session=os.name != "nt",
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    last_lines, year = [], None
    try:
        for line in process.stdout:
            day = re.match(r"\.?\d+-\d+-(\d{4})\s+t =", line)
            if day and day.group(1) != year:
                year = day.group(1)
                done = min(max(int(year) - first + 1, 0), total)
                bar = "█" * round(20 * done / total) + "░" * (20 - round(20 * done / total))
                print(f"\rSimulation '{name}': {bar} {year}", end="", flush=True)
            elif not day and line.strip():
                last_lines = (last_lines + [line.rstrip()])[-15:]
    finally:  # the stop button of the notebook also stops the model
        if process.poll() is None and sys.exc_info()[0] is not None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
            else:
                os.killpg(process.pid, signal.SIGTERM)
    if process.wait() != 0:
        raise CourseError("The simulation failed. The last lines of the model were:\n    " + "\n    ".join(last_lines))
    print(f"\rSimulation '{name}': finished ({first}–{last}).{' ' * 20}")


def _settings_of(name):
    """The settings a saved run was made with."""
    used = _p().runs / name / "settings_used.cfg"
    if not used.is_file() and name == "default":
        print("The default simulation is missing: it is run first.")
        run()
    if not used.is_file():
        hint = "h2g.run()" if name == "default" else "h2g.run_calibrated()" if name == "calibrated" else f"h2g.run('{name}', ...)"
        raise CourseError(f"There is no model run called '{name}' yet. Run the model first: the cell with {hint}.")
    return _read(used)


def _run_with(name, text, rerun=False):
    p = _p()
    folder = p.runs / name
    used = folder / "settings_used.cfg"
    if not rerun and used.is_file() and _read(used) == text and (folder / "QAllDTS.csv").is_file():
        print(f"Simulation '{name}': the saved results are used (same configuration as before).")
        return
    backup = p.settings.with_name("model_settings.course_backup.cfg")
    shutil.copy2(p.settings, backup)
    try:
        _write(p.settings, text)
        _launch(name)
    finally:  # model_settings.cfg is always put back
        shutil.copy2(backup, p.settings)
        backup.unlink()
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(p.root / "results" / "model_output", folder)
    _write(used, text)
    print(f"Results saved in results/course_runs/{name}/")


# The ice melt factors follow by fixed ratios (as in the calibration): ddfg = 1.5 x DDFS, ddfdg = 0.5 x ddfg.
TIED = {"ddfs": ("ddfg", "ddfdg"), "ddfg": ("ddfdg",)}


def run(name="default", base="default", rerun=False, **changes):
    """Run the model and keep the results under a name.

    run()                                  the settings of model_settings.cfg: the run "default"
    run("warm", DDFS=5)                    the default run with one setting changed
    run("x", base="calibrated", SplitGW=1) the calibrated run with one setting changed
    run("w", base="calibrated", tempnetcdfinput="+2")   a change of the base value ("+2", "-1", "*0.8", "/2")
    """
    p = _p()
    if name == "default":
        saved = p.runs / "default" / "settings_used.cfg"
        text = _read(saved) if saved.is_file() and not rerun else _read(p.settings)
    else:
        text = _settings_of(base)
    for option, value in changes.items():
        if isinstance(value, str) and value[:1] in "+-*/":  # a change of the base value: "+2", "-1", "*0.8", "/2"
            try:
                step = float(value[1:])
            except ValueError:
                raise CourseError(f"{option}={value!r}: write a change as \"+2\", \"-1\", \"*0.8\" or \"/2\".") from None
            old = _number(get_setting(text, option))
            new = {"+": old + step, "-": old - step, "*": old * step, "/": old / step}[value[0]]
            print(f"{option}: {_short(old)} in '{base}' → {_short(new)}")
            value = f"{new:.6g}"
        for tied in TIED.get(option.lower(), ()):  # e.g. the ice melt factors follow the snow melt factor
            ratio = float(value) / float(get_setting(text, option))
            text = set_setting(text, tied, f"{float(get_setting(text, tied)) * ratio:.6g}")
        text = set_setting(text, option, value)
    _run_with(name, text, rerun)


def experiment(option, low, high):
    """Day 2: two runs that differ from the default run in ONE setting; one clean seasonal figure and a small table."""
    default = re.search(NUMBER, get_setting(_settings_of("default"), option)).group()
    print(f"{option} = {default} in the default simulation; tested: {low} and {high}.")
    names = [f"{option}={value}" for value in (low, high)]
    for run_name, value in zip(names, (low, high)):
        run(run_name, **{option: value})
    _p().cache.setdefault("experiments", {})[option] = names
    plot_monthly("default", *names, difference=False, colors={names[0]: LOW_COLOR, names[1]: HIGH_COLOR})
    return scores("default", *names)


def compare(*names):
    """The mean annual cycle of two or more runs in one clean figure, and their scores (with winter NSE) as a table."""
    plot_monthly(*names, difference=False)
    table = scores(*names)
    for name in names:
        table.loc[name, "Winter NSE"] = _winter_nse(name)
    return table


def _experiments():
    """{option: [low_run, high_run]} of the Day 2 experiments, ordered by PARAMETERS."""
    p = _p()
    recorded = dict(p.cache.get("experiments", {}))
    found = {}
    if p.runs.is_dir():
        for folder in p.runs.iterdir():
            if "=" in folder.name and (folder / "QAllDTS.csv").is_file():
                found.setdefault(folder.name.split("=")[0], []).append(folder.name)
    for opt, runs in list(found.items()):
        if opt in recorded and all(r in runs for r in recorded[opt]):
            found[opt] = recorded[opt]
        else:
            ordered = sorted(runs, key=lambda n: _number(n.split("=")[1]))
            found[opt] = [ordered[0], ordered[-1]] if len(ordered) >= 2 else ordered
    order = [option.lower() for _, option, *_ in PARAMETERS]
    place = lambda option: (order.index(option.lower()) if option.lower() in order else len(order), option.lower())
    return {option: found[option] for option in sorted(found, key=place)}


def plot_sensitivity(save=None):
    """Day 2: paired horizontal bar chart (one row per parameter) comparing Bias (%) and NSE."""
    found = _experiments()
    if not found:
        print("No experiments yet: run the cells with h2g.experiment(...) first.")
        return
    base = _score_row("default")
    params = list(found.items())
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 0.72 * len(params) + 1.8), sharey=True)
    all_biases = [base["Bias (%)"]] + [_score_row(n)["Bias (%)"] for _, ns in params for n in ns]
    b_min, b_max = min(all_biases + [0]), max(all_biases + [0])
    b_span = max(b_max - b_min, 20.0)
    floor = -0.4
    all_nses = [base["NSE"]] + [_score_row(n)["NSE"] for _, ns in params for n in ns]
    n_min = min([max(v, floor) for v in all_nses] + [0])
    n_span = max(1.0 - n_min, 0.5)
    for y, (option, names) in enumerate(params):
        offsets = [-0.18, 0.18] if len(names) == 2 else [0.0]
        colors = [LOW_COLOR, HIGH_COLOR] if len(names) == 2 else [LOW_COLOR]
        for name, dy, color in zip(names, offsets, colors):
            val_label = name.split("=", 1)[1]
            row = _score_row(name)
            b, n = row["Bias (%)"], row["NSE"]
            c_n = max(n, floor)
            left.barh(y + dy, b, height=0.32, color=color, alpha=0.9, zorder=3)
            b_off = 0.018 * b_span if b >= 0 else -0.018 * b_span
            left.text(b + b_off, y + dy, f"{val_label}: {b:+.0f}%".replace("-", "−"),
                      va="center", ha="left" if b >= 0 else "right", fontsize=9)
            right.barh(y + dy, c_n, height=0.32, color=color, alpha=0.9, zorder=3)
            n_off = 0.018 * n_span if c_n >= 0 else -0.018 * n_span
            right.text(c_n + n_off, y + dy, f"{val_label}: {n:.2f}".replace("-", "−"),
                       va="center", ha="left" if c_n >= 0 else "right", fontsize=9)
    left.axvline(0, color="black", lw=0.9, zorder=2)
    left.axvline(base["Bias (%)"], color=DEFAULT_COLOR, lw=1.6, ls="--", zorder=2)
    left.set(title=f"Volume error: Bias (%)   [default: {base['Bias (%)']:+.0f}%]".replace("-", "−"),
             xlabel="Bias (%)", xlim=(b_min - 0.28 * b_span, b_max + 0.28 * b_span))
    left.grid(axis="y", visible=False)
    right.axvline(0, color="black", lw=0.9, zorder=2)
    right.axvline(1, color="black", lw=0.9, ls=":", zorder=2)
    right.axvline(max(base["NSE"], floor), color=DEFAULT_COLOR, lw=1.6, ls="--", zorder=2)
    right.set(title=f"Hydrograph fit: NSE   [default: {base['NSE']:.2f}]".replace("-", "−"),
              xlabel="NSE", xlim=(n_min - 0.28 * n_span, 1.0 + 0.24 * n_span))
    right.grid(axis="y", visible=False)
    left.set_yticks(range(len(params)), [opt for opt, _ in params])
    left.invert_yaxis()
    handles = [Patch(fc=LOW_COLOR, alpha=0.9, label="lower parameter value"),
               Patch(fc=HIGH_COLOR, alpha=0.9, label="higher parameter value"),
               plt.Line2D([], [], color=DEFAULT_COLOR, lw=1.6, ls="--", label="default simulation")]
    fig.legend(handles=handles, loc="outside lower center", ncol=3)
    fig.suptitle("Sensitivity of volume (Bias) and timing/fit (NSE) to each parameter", fontsize=13, fontweight="bold")
    _finish(fig, save)


# ======================================================= 5. read and score

def _run_file(name, file):
    _settings_of(name)
    target = _p().runs / name / file
    if not target.is_file():
        raise CourseError(f"The run '{name}' has no output file {file}.")
    return target


def simulated(name="default", file="QAllDTS.csv", column="value1"):
    """A daily series of one run; the default is the discharge at the outlet (m³ s⁻¹)."""
    return _dated(pd.read_csv(_run_file(name, file)))[column].rename(name)


def water_balance(name="default", step="annual"):
    """Catchment means in mm per year (or per month) of one run: precipitation, evapotranspiration, runoff, storage change, ..."""
    table = pd.read_csv(_run_file(name, f"water_balance/water_balance_{step}.csv")).drop(columns="period")
    return table.set_index("year").drop(columns="month") if step == "annual" else _dated(table)


def _pair(name, years=None):
    """Simulated and observed discharge on the same days (or months), as two columns."""
    obs = _observed_discharge()
    if obs is None:
        raise CourseError("This package has no observed discharge, so the model cannot be scored.")
    sim = simulated(name)
    if _monthly_obs():  # monthly observations: compare monthly means
        sim = sim.resample("MS").mean()
    both = pd.concat({"sim": sim, "obs": obs}, axis=1).dropna()
    if years:
        both = both[(both.index.year >= years[0]) & (both.index.year <= years[1])]
    return both


def nse(sim, obs):
    """Nash-Sutcliffe efficiency: 1 = perfect; 0 = no better than the mean of the observations."""
    return 1 - ((sim - obs) ** 2).sum() / ((obs - obs.mean()) ** 2).sum()


def bias(sim, obs):
    """Volume bias in %: (sum of simulated - sum of observed) / sum of observed; positive = overestimation."""
    return 100 * (sim.sum() - obs.sum()) / obs.sum()


def _winter_months(name=None):
    """The months of the winter discharge ([STATISTIC] wintermonth) of a saved run, or of model_settings.cfg."""
    used = _p().runs / name / "settings_used.cfg" if name else None
    text = _read(used) if used is not None and used.is_file() else _read(_p().settings)
    try:
        return list(ast.literal_eval(get_setting(text, "wintermonth")))
    except (CourseError, ValueError, SyntaxError):
        return [11, 12, 1, 2]


def _winter_nse(name, years=None):
    both = _pair(name, years)
    both = both[both.index.month.isin(_winter_months(name))]
    return round(nse(both.sim, both.obs), 2) if len(both) > 2 else np.nan


def rating(nse_value, bias_value):
    """The class of the rating table (Moriasi et al., 2007); the worse of NSE and bias counts."""
    for label, least_nse, most_bias in (("very good", 0.75, 10), ("good", 0.65, 15), ("satisfactory", 0.50, 25)):
        if nse_value > least_nse and abs(bias_value) < most_bias:
            return label
    return "unsatisfactory"


def _score_row(name, years=None):
    both = _pair(name, years)
    if both.empty:
        return {"NSE": np.nan, "Bias (%)": np.nan, "Rating": "no observations"}
    n, b = nse(both.sim, both.obs), bias(both.sim, both.obs)
    return {"NSE": round(n, 2), "Bias (%)": round(b, 1), "Rating": rating(n, b)}  # bias = (Qsim - Qobs) / Qobs


def scores(*names):
    """NSE, bias and rating of one or more runs, over all days (or months) with observed discharge in the evaluation period."""
    table = pd.DataFrame({name: _score_row(name) for name in names or ("default",)}).T
    table.index.name = "simulation"
    return table


def validation_years(name):
    """(first, last) year after the calibration years that has model results and observations, or None."""
    calibrated = calibration_years()
    years = _pair(name).index.year
    after = years[years > calibrated[1]] if calibrated else years[:0]
    return (int(after.min()), int(after.max())) if len(after) else None


def scores_by_period(*names):
    """NSE, bias, rating and winter NSE in the calibration years and in the validation years (the years after them)."""
    rows = {}
    for name in names:
        calibrated, validated = calibration_years(), validation_years(name)
        for label, years in (("calibration", calibrated), ("validation", validated)):
            if years:
                rows[(name, f"{label} {years[0]}–{years[1]}")] = {**_score_row(name, years), "Winter NSE": _winter_nse(name, years)}
    if names and not validation_years(names[-1]):
        print("This package has no observed discharge after the calibration period, so there is no validation period.")
    table = pd.DataFrame(rows).T
    table.index.names = ["simulation", "period"]
    return table


def _snow_pair(name, years=None):
    """Simulated and MODIS snow cover fraction (%) of the months that have both."""
    obs = _observed_snow()
    table = _dated(pd.read_csv(_run_file(name, "SCF_TSS_Monthly_without_glacier.csv")))
    sim = table[[c for c in table.columns if c.isdigit()]].mean(axis=1)
    both = pd.concat({"sim": sim, "obs": obs}, axis=1).dropna()
    if years:
        both = both[(both.index.year >= years[0]) & (both.index.year <= years[1])]
    return both, sim


def _gmb_simulated(name):
    """{period: simulated mean glacier mass balance} of one run."""
    return pd.read_csv(_run_file(name, "simu_GMB_period.csv")).set_index("period")["value"]


def check_criteria(*names, runoff_nse=0.75, winter_nse=0.5, snow_error=25):
    """The four criteria of an acceptable model (Huang et al., 2026), for one or more runs, over the calibration windows."""
    rows = []
    for name in names or ("calibrated",):
        years = calibration_years()
        value = _score_row(name, years)["NSE"]
        rows.append({"simulation": name, "criterion": "total runoff", "required": f"NSE ≥ {runoff_nse:g}",
                     "achieved": f"NSE = {value:.2f}", "passed": "yes" if value >= runoff_nse else "NO"})
        value = _winter_nse(name, _window("WR") or years)
        rows.append({"simulation": name, "criterion": "winter runoff", "required": f"NSE > {winter_nse:g}",
                     "achieved": f"NSE = {value:.2f}", "passed": "yes" if value > winter_nse else "NO"})
        if _observed_snow() is not None:
            both, _ = _snow_pair(name, _window("scf"))
            value = (both.sim - both.obs).abs().mean()
            rows.append({"simulation": name, "criterion": "snow cover fraction (MODIS)", "required": f"MAE < {snow_error:g} %",
                         "achieved": f"MAE = {value:.0f} %", "passed": "yes" if value < snow_error else "NO"})
        simulated_gmb = _gmb_simulated(name)
        for start, end, value, half, period in _gmb_bands():
            if period in simulated_gmb:
                rows.append({"simulation": name, "criterion": f"glacier mass balance {period.replace('-', '–')}",
                             "required": f"{value:+.2f} ± {half:.2f} ({GMB_SIGMA_FACTOR:g} σ) m w.e. yr⁻¹",
                             "achieved": f"{simulated_gmb[period]:+.2f} m w.e. yr⁻¹",
                             "passed": "yes" if abs(simulated_gmb[period] - value) <= half else "NO"})
    years = calibration_years()
    print("Evaluated in the calibration periods" + (f" (discharge {years[0]}–{years[1]})" if years else "") + ".")
    return _table(pd.DataFrame(rows))


# ================================================================ 6. figures

def _colors(names, colors=None):
    """Simulations are red; when runs are compared, the default run is grey and the others get more colours."""
    if colors:
        return {name: DEFAULT_COLOR if name == "default" and name not in colors else colors.get(name, SIM_COLOR) for name in names}
    if len(names) == 1:
        return {names[0]: SIM_COLOR}
    tests = [n for n in names if n != "default"]
    if len(tests) > 1 and all("=" in n for n in tests) and len({n.split("=")[0] for n in tests}) == 1:
        # experiments with one parameter (Day 2): the lowest value is blue, the highest red
        ordered = sorted(tests, key=lambda n: _number(n.split("=")[1]))
        middle = iter(["#009e73", "#e69f00", "#7b61a8"] * 3)
        palette = {n: LOW_COLOR if n == ordered[0] else HIGH_COLOR if n == ordered[-1] else next(middle) for n in ordered}
        return {name: DEFAULT_COLOR if name == "default" else palette[name] for name in names}
    other = iter(RUN_COLORS * 3)
    return {name: DEFAULT_COLOR if name == "default" else next(other) for name in names}


SUPERSCRIPTS = {"⁻¹": "$^{-1}$", "⁻³": "$^{-3}$"}


def _finish(fig, save=None):
    for text in fig.findobj(plt.matplotlib.text.Text):  # m³ s⁻¹ as mathtext: the superscript minus is missing in many fonts
        value = text.get_text()
        if any(key in value for key in SUPERSCRIPTS):
            for key, tex in SUPERSCRIPTS.items():
                value = value.replace(key, tex)
            text.set_text(value)
    if save:
        target = _p().figures / save
        target.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(target)
        print(f"Saved in the package: {target.relative_to(_p().root).as_posix()}")
    plt.show()


def _periods(ax, years):
    """Shade the calibration and the validation period of the discharge on a time axis."""
    calibrated = calibration_years()
    if not calibrated:
        return
    validated = _validation_window()
    top = ax.get_ylim()[1]
    for period, color, label in ((calibrated, CAL_SHADE, "calibration"), (validated, VAL_SHADE, "validation")):
        if period and period[1] >= years[0] and period[0] <= years[1]:
            first, last = max(period[0], years[0]), min(period[1], years[1])
            ax.axvspan(pd.Timestamp(first, 1, 1), pd.Timestamp(last, 12, 31), color=color, lw=0, zorder=0)
            ax.text(pd.Timestamp(first, 2, 1), top, f" {label} {period[0]}–{period[1]}", va="top", fontsize=10, color="#4d4d4d")


def _sim_label(name):
    return f"simulated ({name})"


def plot_discharge(*names, years=None, save=None):
    """Discharge at the outlet of one or more simulations and the observations (monthly means if the gauge gives months)."""
    names = names or ("default",)
    fig, ax = plt.subplots(figsize=(13, 4.4))
    obs = _observed_discharge()
    monthly = _monthly_obs()
    step = (lambda s: s.resample("MS").mean()) if monthly else (lambda s: s)
    every = pd.concat([simulated(name) for name in names], axis=1)
    years = years or (every.index.year.min(), every.index.year.max())
    inside = lambda s: s[(s.index.year >= years[0]) & (s.index.year <= years[1])]
    if obs is not None:
        ax.plot(inside(obs), color=OBS_COLOR, lw=1.4, label="observed", zorder=3, **({"marker": "o", "ms": 2.5} if monthly else {}))
    for name, color in _colors(names).items():
        label = _sim_label(name)
        if obs is not None and not _pair(name, years).empty:
            row = _score_row(name, years)
            label += f": NSE {row['NSE']:.2f}, bias {row['Bias (%)']:+.0f} %"
        ax.plot(inside(step(simulated(name))), color=color, lw=1.5 if monthly else 1.1, label=label, zorder=2 if name != "default" else 1)
    ax.set(ylabel=f"Discharge ({Q_UNIT})", ylim=(0, ax.get_ylim()[1] * 1.15),
           xlim=(pd.Timestamp(years[0], 1, 1), pd.Timestamp(years[1], 12, 31)),
           title=f"{'Monthly' if monthly else 'Daily'} discharge at the outlet, {years[0]}–{years[1]}")
    if obs is not None and len(obs.dropna()):
        _periods(ax, years)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=min(len(names) + 1, 3))
    _finish(fig, save)


def plot_monthly(*names, difference=False, colors=None, save=None):
    """Mean monthly discharge (seasonal regime) of the simulations and the observations, over the months with observations.
    difference=True adds a second panel: each simulation minus the first one, month by month."""
    names = names or ("default",)
    obs = _observed_discharge()
    palette = _colors(names, colors)
    difference = difference and len(names) > 1
    fig, axes = plt.subplots(1, 2 if difference else 1, figsize=(13 if difference else 8, 4.3), squeeze=False)
    ax = axes[0, 0]
    cycles = {}
    if obs is not None:
        both = _pair(names[0])
        ax.plot(range(1, 13), both.obs.groupby(both.index.month).mean().reindex(range(1, 13)), color=OBS_COLOR,
                lw=2.6, marker="o", label="observed", zorder=5)
    for name, color in palette.items():
        sim = _pair(name).sim if obs is not None else simulated(name)
        cycles[name] = sim.groupby(sim.index.month).mean().reindex(range(1, 13))
        label = _sim_label(name)
        if obs is not None and not _pair(name).empty:
            row = _score_row(name)
            label += f": NSE {row['NSE']:.2f}, bias {row['Bias (%)']:+.0f} %".replace("-", "−")
        ax.plot(range(1, 13), cycles[name], color=color, lw=2.2, marker="o", ms=5, label=label)
    period = _pair(names[0]).index.year if obs is not None else simulated(names[0]).index.year
    ax.set(ylabel=f"Discharge ({Q_UNIT})", title=f"Mean monthly discharge, {period.min()}–{period.max()}", ylim=(0, None))
    ax.set_xticks(range(1, 13), MONTHS)
    ax.legend()
    if difference:
        right = axes[0, 1]
        others = [n for n in names if n != names[0]]
        width = 0.8 / len(others)
        for k, name in enumerate(others):
            right.bar(np.arange(1, 13) - 0.4 + width * (k + 0.5), cycles[name] - cycles[names[0]], width=width * 0.92,
                      color=palette[name], label=f"{name} minus {names[0]}")
        right.axhline(0, color="black", lw=0.9)
        limit = max(abs(v) for v in right.get_ylim())
        right.set(ylabel=f"Difference ({Q_UNIT})", title=f"Difference to '{names[0]}'", ylim=(-limit, limit))
        right.set_xticks(range(1, 13), MONTHS)
        right.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    _finish(fig, save)


def plot_snow_cover(*names, save=None):
    """Snow cover fraction of the glacier-free area: simulated and MODIS, monthly and as mean annual cycle."""
    names = names or ("default",)
    obs = _observed_snow()
    if obs is None:
        print("This package has no snow cover observations.")
        return
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 4.4), width_ratios=[2.2, 1])
    left.plot(obs, color=OBS_COLOR, marker="o", ms=3, lw=1, label="MODIS", zorder=5)
    # MODIS months with too few cloud-free images are blank (as in the calibration). Calendar months with fewer
    # than MIN_YEARS such months are left out of the mean annual cycle: one cloud-free January is not a mean.
    count = obs.dropna().groupby(obs.dropna().index.month).size().reindex(range(1, 13), fill_value=0)
    keep = lambda cycle: cycle.where(count >= MIN_YEARS)
    right.plot(range(1, 13), keep(obs.groupby(obs.index.month).mean().reindex(range(1, 13))), color=OBS_COLOR, marker="o", lw=2.6,
               zorder=5, label="MODIS")
    for name, color in _colors(names).items():
        both, sim = _snow_pair(name)
        error = (both.sim - both.obs).abs().mean()
        left.plot(sim[sim.index >= obs.index.min()], color=color, lw=1.5, label=f"{_sim_label(name)}: MAE {error:.0f} %")
        right.plot(range(1, 13), keep(both.sim.groupby(both.index.month).mean().reindex(range(1, 13))), color=color, marker="o",
                   ms=5, lw=2.2)
    left.set(ylabel="Snow cover fraction (%)", ylim=(0, 100), title="Monthly snow cover fraction, glacier-free area",
             xlim=(obs.index.min(), obs.index.max() + pd.offsets.MonthEnd(1)))
    left.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=min(len(names) + 1, 3))
    right.set(ylim=(0, 100), title="Mean annual cycle (months with MODIS data)")
    if (count < MIN_YEARS).any():
        right.text(0.5, -0.13, f"Calendar months with fewer than {MIN_YEARS} cloud-free MODIS months are not shown",
                   transform=right.transAxes, ha="center", va="top", fontsize=9)
    right.set_xticks(range(1, 13), MONTHS)
    _finish(fig, save)


def plot_glacier_mass_balance(*names, save=None):
    """Annual simulated glacier mass balance and its period mean, compared with the observed (geodetic) mean and its uncertainty."""
    names = names or ("default",)
    bands = _gmb_bands()
    if not bands:
        print("This package has no glacier mass balance observations.")
        return
    fig, ax = plt.subplots(figsize=(10, 4.4))
    palette = _colors(names)
    for k, (start, end, value, half, period) in enumerate(bands):
        ax.fill_between([start, end], value - half, value + half, color="black", alpha=0.15, lw=0,
                        label=f"{GMB_BAND} (σ: observational uncertainty)" if k == 0 else None)
        ax.plot([start, end], [value, value], color="black", lw=2.4,
                label=f"observed: mean {period.replace('-', '–')} = {value:+.2f}" if k == 0 else None)
    for name in names:
        sim = pd.read_csv(_run_file(name, "simu_GMB.csv")).set_index("year")["value"]
        periods = _gmb_simulated(name)
        if len(names) == 1:
            ax.bar(sim.index + 0.5, sim, width=0.75, color=palette[name], alpha=0.45, label=f"{_sim_label(name)}: annual")
        else:
            ax.plot(sim.index + 0.5, sim, color=palette[name], lw=1.1, marker="o", ms=3.5, alpha=0.8)
        for start, end, value, half, period in bands:
            if period in periods:
                ax.plot([start, end], [periods[period]] * 2, color=palette[name], lw=2.6, ls="--",
                        label=f"{_sim_label(name)}: mean {period.replace('-', '–')} = {periods[period]:+.2f}")
    ax.axhline(0, color="black", lw=0.8)
    ax.set(ylabel=f"Glacier mass balance ({GMB_UNIT})", title="Glacier mass balance: simulated and observed (geodetic)")
    ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True, steps=[1, 2, 5, 10]))
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    if len(names) > 1:
        ax.text(1.0, 1.01, "thin lines: annual values", transform=ax.transAxes, ha="right", va="bottom", fontsize=9, color="#4d4d4d")
    _finish(fig, save)


def _component_table(name, step):
    table = water_balance(name, step)
    return pd.DataFrame({part: table[f"runoff_{part}_mm"] for part in COMPONENTS})


def plot_components(name="calibrated", save=None):
    """Runoff components (rainfall runoff, snowmelt runoff, glacier melt runoff, baseflow): mean annual cycle and shares."""
    monthly = _component_table(name, "monthly")
    cycle = monthly.groupby(monthly.index.month).mean()
    share = 100 * monthly.sum() / monthly.sum().sum()
    fig, (left, right) = plt.subplots(1, 2, figsize=(13, 4.4), width_ratios=[2, 1])
    bottom = np.zeros(12)
    for part, color in COMPONENTS.items():
        left.bar(range(1, 13), cycle[part], bottom=bottom, color=color, label=COMPONENT_LABELS[part], width=0.8, ec="white", lw=0.5)
        bottom += cycle[part].to_numpy()
    years = monthly.index.year
    left.set(ylabel="Runoff (mm month⁻¹)", title=f"Runoff components, mean annual cycle {years.min()}–{years.max()} ('{name}')")
    left.set_xticks(range(1, 13), MONTHS)
    left.legend(loc="upper left")
    bars = right.barh([COMPONENT_LABELS[p] for p in COMPONENTS], share[list(COMPONENTS)], color=list(COMPONENTS.values()))
    right.bar_label(bars, fmt="%.0f %%", padding=4, fontsize=11)
    right.set(xlim=(0, max(share) * 1.25), title="Contribution to annual runoff", xlabel="Share of total runoff (%)")
    right.invert_yaxis()
    right.grid(False)
    _finish(fig, save)


def plot_water_balance(name="calibrated", save=None):
    """Annual catchment water balance: precipitation = evapotranspiration + runoff + storage change."""
    table = water_balance(name)
    parts = {"actual evapotranspiration": ("et_actual_mm", "#8fbf6b"), "total runoff": ("runoff_total_mm", "#2c7fb8"),
             "storage change (snow, soil, groundwater, glacier ice)": ("tws_land_change_mm", "#b3b3b3")}
    mean = table.mean()
    fig, (ax, right) = plt.subplots(1, 2, figsize=(13, 4.6), width_ratios=[3.2, 1])
    up, down = np.zeros(len(table)), np.zeros(len(table))
    for label, (column, color) in parts.items():
        values = table[column].to_numpy()
        ax.bar(table.index, values, bottom=np.where(values >= 0, up, down), color=color, label=label, width=0.75, ec="white", lw=0.4)
        up, down = up + np.clip(values, 0, None), down + np.clip(values, None, 0)
    ax.plot(table.index, table["precip_mm"], color="black", marker="o", ms=4, lw=1.5, label="precipitation")
    ax.axhline(0, color="black", lw=0.8)
    ax.set(ylabel="mm yr⁻¹", title=f"Annual water balance, P = ET + Q + ΔS ('{name}')")
    ax.set_xticks(table.index[:: max(1, len(table) // 12)])
    ax.legend(ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.1))
    # the mean year as two columns: inputs and outputs
    loss = max(-mean["tws_land_change_mm"], 0)
    gain = max(mean["tws_land_change_mm"], 0)
    right.bar(0, mean["precip_mm"], color="#4d4d4d", width=0.6)
    right.bar(0, loss, bottom=mean["precip_mm"], color="#b3b3b3", width=0.6, hatch="//", ec="white")
    right.bar(1, mean["et_actual_mm"], color="#8fbf6b", width=0.6)
    right.bar(1, mean["runoff_total_mm"], bottom=mean["et_actual_mm"], color="#2c7fb8", width=0.6)
    right.bar(1, gain, bottom=mean["et_actual_mm"] + mean["runoff_total_mm"], color="#b3b3b3", width=0.6)
    label = lambda x, y, text, color="white": right.text(x, y, text, ha="center", va="center", fontsize=9, color=color, fontweight="bold")
    label(0, mean["precip_mm"] / 2, f"P\n{mean['precip_mm']:.0f}")
    if loss > 0.04 * mean["precip_mm"]:
        label(0, mean["precip_mm"] + loss / 2, f"storage\nloss\n{loss:.0f}", "black")
    label(1, mean["et_actual_mm"] / 2, f"ET\n{mean['et_actual_mm']:.0f}", "black")
    label(1, mean["et_actual_mm"] + mean["runoff_total_mm"] / 2, f"Q\n{mean['runoff_total_mm']:.0f}")
    if gain > 0.04 * mean["precip_mm"]:
        label(1, mean["et_actual_mm"] + mean["runoff_total_mm"] + gain / 2, f"storage\ngain\n{gain:.0f}", "black")
    right.set_xticks([0, 1], ["inputs", "outputs"])
    right.set(title=f"Mean {table.index.min()}–{table.index.max()} (mm yr⁻¹)", xlim=(-0.5, 1.5),
              ylim=(0, 1.08 * max(mean["precip_mm"] + loss, mean["et_actual_mm"] + mean["runoff_total_mm"] + gain)))
    right.grid(axis="x", visible=False)
    _finish(fig, save)


# ============================================================ 7. calibration

def _launcher_module():
    """model/hydro2go.py of the package as a module: the notebooks reuse its calibration functions."""
    p = _p()
    if "launcher" not in p.cache:
        spec = importlib.util.spec_from_file_location("hydro2go_launcher", p.launcher)
        p.cache["launcher"] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(p.cache["launcher"])
    return p.cache["launcher"]


NO_CALIBRATION = ("This package has no finished calibration yet.\n"
                  "    Start the launcher, type 2 and let the calibration finish (it takes hours),\n"
                  "    or open these notebooks in the pre-calibrated package of the course.")


def _calibrated_settings(text):
    """(settings text with the calibrated parameter values, [(option, old, new)], where they come from).
    The same code as menu 4 of the launcher ("Use the calibrated parameters")."""
    launcher = _launcher_module()
    try:
        source, origin = launcher.calibrated_source()
        new, changed = launcher.settings_with_calibrated(text, source, _p().calibration / "standard_global.tpl")
    except (launcher.LauncherError, OSError):
        raise CourseError(NO_CALIBRATION) from None
    return new, changed, origin


def _selected_row():
    """The number (RunRecordRow) of the calibration run whose parameters are used, or None."""
    try:
        _, _, origin = _calibrated_settings(_settings_of("default"))
    except CourseError:
        return None
    found = re.search(r"PEST run (\d+)", origin)
    return int(found.group(1)) if found else None


def calibration_setup():
    """What the automatic calibration will do: its targets (observations and years) and the parameters it may change."""
    if not _p().calibration.is_dir():
        raise CourseError("This package was made without automatic calibration (no folder model/Runmodel/Run_calibration).")
    bounds = _bounds()
    free = bounds[bounds["calibrated"]]
    by_pest = {pest: option for pest, option, *_ in PARAMETERS}
    names = [by_pest.get(name, name) for name in free.index]
    print(f"Calibrated parameters ({len(free)}): {', '.join(names)}.")
    print("Observations in the objective function, and the criteria for an acceptable parameter set:")
    months = ", ".join(pd.Timestamp(2000, m, 1).strftime("%b") for m in _winter_months())
    targets = [("TR", f"total runoff ({_step()} discharge)", "NSE ≥ 0.75"), ("WR", f"winter runoff ({months})", "NSE > 0.5"),
               ("scf", "snow cover fraction (MODIS, monthly)", "MAE < 25 %"),
               ("gmb", "glacier mass balance (geodetic, period mean)", f"|simulated − observed| ≤ {GMB_SIGMA_FACTOR:g} σ")]
    rows = [{"observation": label, "calibration period": f"{_window(prefix)[0]}–{_window(prefix)[1]}", "criterion": goal}
            for prefix, label, goal in targets if _window(prefix)]
    return _table(pd.DataFrame(rows))


def calibration_runs():
    """The calibration report: one row per model run of the calibration (parameters and scores)."""
    p = _p()
    for file in (p.root / "results" / "calibration" / "calibration_run_report.csv", p.runmodel / "calibration_run_report.csv"):
        if file.is_file():
            return pd.read_csv(file)
    raise CourseError("This package has no calibration report yet (results/calibration/calibration_run_report.csv).\n"
                      "    Let the automatic calibration finish first, or use the pre-calibrated package of the course.")


def _report_columns(report, pattern):
    return [c for c in report.columns if re.fullmatch(pattern, c)]


def calibration_summary():
    """The automatic calibration in a few numbers."""
    report = calibration_runs()
    selected = _selected_row()
    _, _, origin = _calibrated_settings(_settings_of("default"))
    print(f"Model runs of the calibration: {len(report)}")
    print(f"Selected parameter set: {origin}")
    nse_column = _report_columns(report, r"TR\d+_NSE")
    if nse_column:
        values = report[nse_column[0]]
        print(f"NSE of {_step()} discharge in the calibration period: first run {values.iloc[0]:.2f}, highest {values.max():.2f}"
              + (f", selected run {values[report['RunRecordRow'] == selected].iloc[0]:.2f}" if selected in set(report["RunRecordRow"]) else ""))


def plot_parameter_change(save=None):
    """Each calibrated parameter inside the range the calibration may use: default value and calibrated value."""
    default_text = _settings_of("default")
    new_text, changed, _ = _calibrated_settings(default_text)
    bounds = _bounds()
    rows = []
    for pest, option, *_ in PARAMETERS:
        if pest not in bounds.index or not bounds.loc[pest, "calibrated"]:
            continue
        low, up = bounds.loc[pest, ["cfg_low", "cfg_up"]]
        rows.append((option, low, up, _number(get_setting(default_text, option)), _number(get_setting(new_text, option)),
                     bounds.loc[pest, "PARTRANS"] == "log"))
    if not rows:
        print("The calibration of this package changes no parameter.")
        return
    fig, ax = plt.subplots(figsize=(10, 0.5 * len(rows) + 1.6))
    place = lambda v, low, up, log: (np.log(v / low) / np.log(up / low)) if log and low > 0 else (v - low) / (up - low)
    for y, (option, low, up, old, new, log) in enumerate(rows):
        ax.plot([0, 1], [y, y], color="#d9d9d9", lw=9, solid_capstyle="round", zorder=1)
        a, b = np.clip(place(old, low, up, log), 0, 1), np.clip(place(new, low, up, log), 0, 1)
        ax.annotate("", xy=(b, y), xytext=(a, y), arrowprops={"arrowstyle": "-", "color": SIM_COLOR, "lw": 1.5}, zorder=2)
        ax.plot(a, y, "o", ms=10, color=DEFAULT_COLOR, mec="white", zorder=3)
        ax.plot(b, y, "o", ms=12, color=SIM_COLOR, mec="white", zorder=4)
        ax.text(-0.02, y, f"{float(f'{low:.2g}'):g}", ha="right", va="center", fontsize=9, color="#4d4d4d")
        ax.text(1.02, y, f"{float(f'{up:.2g}'):g}", ha="left", va="center", fontsize=9, color="#4d4d4d")
        ax.text(1.2, y, f"{old:.3g}  →  {new:.3g}", ha="left", va="center", fontsize=10)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.set(xlim=(-0.12, 1.52), ylim=(len(rows) - 0.4, -0.9), xticks=[])
    ax.text(-0.02, -0.65, "lower bound", ha="right", fontsize=9, color="#4d4d4d")
    ax.text(1.02, -0.65, "upper bound", ha="left", fontsize=9, color="#4d4d4d")
    ax.text(1.2, -0.65, "default → calibrated", ha="left", fontsize=9, color="#4d4d4d")
    ax.grid(False)
    for side in ("bottom", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(length=0)
    handles = [plt.Line2D([], [], marker="o", ms=9, ls="none", color=DEFAULT_COLOR, label="default value"),
               plt.Line2D([], [], marker="o", ms=10, ls="none", color=SIM_COLOR, label="calibrated value")]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.45, -0.02), ncol=2)
    ax.set_title("Calibrated parameter values within their calibration ranges")
    _finish(fig, save)


def run_calibrated(name="calibrated", rerun=False):
    """Run the model with the calibrated parameters, to the last year of the forcing."""
    text, _, _ = _calibrated_settings(_settings_of("default"))
    text = set_setting(text, "endyear", forcing_years()[1])
    _run_with(name, text, rerun)


def criteria(report=None, runoff_nse=0.75, winter_nse=0.5, snow_error=25):
    """True/False for every calibration run and criterion, with the columns the report has.

    runoff          NSE of the discharge >= 0.75
    winter runoff   NSE of the winter discharge > 0.5
    snow cover      mean error of the monthly snow cover < 25 %
    glacier         |simulated - observed glacier mass balance| <= GMB_SIGMA_FACTOR x sigma of the observation
    """
    report = calibration_runs() if report is None else report
    glacier = _report_columns(report, r"gmb\w*_raw_bias")  # simulated minus observed, one column per observation sheet
    limits = pd.Series({column: _gmb_limits()[column[:-len("_raw_bias")]] for column in glacier}, dtype=float)
    checks = {"runoff": (_report_columns(report, r"TR\d+_NSE"), lambda v: v >= runoff_nse),
              "winter runoff": (_report_columns(report, r"WR\d+_NSE"), lambda v: v > winter_nse),
              "snow cover": (_report_columns(report, r"scf\d+_raw_mae"), lambda v: v < snow_error),
              "glacier": (glacier, lambda v: v.abs().le(limits))}
    passed = pd.DataFrame({label: test(report[cols]).all(axis=1) for label, (cols, test) in checks.items() if cols})
    passed["all criteria"] = passed.all(axis=1)
    return passed


GROUPS = {"runoff criterion only": "#0072b2", "all criteria": SIM_COLOR}


def _groups(passed):
    """The two groups of Day 4: runs with a good discharge, and the runs among them that pass all criteria."""
    return {"total runoff criterion met": (passed["runoff"], GROUPS["runoff criterion only"]),
            "all four criteria met": (passed["all criteria"], GROUPS["all criteria"])}


def plot_criteria(save=None, **limits):
    """One single horizontal progress-bar chart: how many calibration runs pass each criterion and all together."""
    passed = criteria(**limits)
    total = len(passed)
    specs = [("runoff", f"Total runoff (NSE ≥ {limits.get('runoff_nse', 0.75):g})"),
             ("winter runoff", f"Winter runoff (NSE > {limits.get('winter_nse', 0.5):g})"),
             ("snow cover", f"Snow cover (MAE < {limits.get('snow_error', 25):g} %)"),
             ("glacier", f"Glacier mass balance (±{GMB_SIGMA_FACTOR:g} σ)")]
    rows = [(label, int(passed[col].sum()), GROUPS["runoff criterion only"])
            for col, label in specs if col in passed.columns]
    n_single = len(rows)
    all_count = int(passed["all criteria"].sum())
    rows.append((f"All {n_single} criteria met", all_count, GROUPS["all criteria"]))
    ys = list(range(n_single)) + [n_single + 0.35]
    fig, ax = plt.subplots(figsize=(9.0, 0.55 * len(rows) + 1.4))
    for y, (label, count, color) in zip(ys, rows):
        ax.barh(y, total, height=0.58, color="#e6e6e6", zorder=1)
        ax.barh(y, count, height=0.58, color=color, alpha=0.92, zorder=2)
        ax.text(total * 1.02, y, f"{count} / {total}   ({100 * count / total:.0f} %)", va="center", fontsize=10,
                fontweight="bold" if y > n_single else "normal")
    ax.axhline(n_single - 0.32, color="#999999", lw=0.9, ls="--")
    ax.set_yticks(ys, [r[0] for r in rows])
    ax.get_yticklabels()[-1].set_fontweight("bold")
    ax.invert_yaxis()
    ax.set(xlim=(0, total * 1.30), xlabel="Number of calibration runs",
           title=f"How many of the {total} calibration runs pass the acceptance criteria?")
    ax.set_xticks([int(t) for t in ax.get_xticks() if 0 <= t <= total])
    ax.spines["bottom"].set_bounds(0, total)
    ax.grid(axis="y", visible=False)
    handles = [Patch(fc=GROUPS["runoff criterion only"], alpha=0.92, label="passes single criterion"),
               Patch(fc=GROUPS["all criteria"], alpha=0.92, label=f"passes all {n_single} criteria"),
               Patch(fc="#e6e6e6", label="does not pass")]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.45, -0.18), ncol=3)
    _finish(fig, save)


def plot_parameter_ranges(save=None, **limits):
    """One single horizontal range chart: parameter spread of runoff-only runs (blue) vs all-criteria runs (red)."""
    report, passed = calibration_runs(), criteria(**limits)
    p = _p()
    described = {d["pest_name"]: d for d in json.loads(_read(p.runmodel / "calibration_run_report_columns.json"))["parameter_columns"]}
    bounds = _bounds()
    if passed["all criteria"].sum() < 5:
        print(f"Only {passed['all criteria'].sum()} runs meet all criteria. To see more, relax a criterion, for example:\n"
              "    h2g.plot_parameter_ranges(runoff_nse=0.6, winter_nse=0.3, snow_error=30)")
    rows = []
    for pest, option, *_ in PARAMETERS:
        d = described.get(pest)
        if not d or d["column"] not in report or pest not in bounds.index or not bounds.loc[pest, "calibrated"]:
            continue
        low, up = float(bounds.loc[pest, "cfg_low"]), float(bounds.loc[pest, "cfg_up"])
        if pest in ("ice_ratio", "deb_ratio"):
            vals = report[d["column"]].dropna()
            low, up = float(vals.min() * 0.9), float(max(vals.max() * 1.1, up))
        rows.append((option, d["column"], low, up, bounds.loc[pest, "PARTRANS"] == "log"))
    if not rows:
        print("No calibrated parameters found in the calibration report.")
        return
    place = lambda v, low, up, log: (np.log(np.maximum(v, 1e-12) / low) / np.log(up / low)) if log and low > 0 else (v - low) / (up - low)
    groups = _groups(passed)
    fig, ax = plt.subplots(figsize=(10.2, 0.56 * len(rows) + 1.6))
    for y, (option, col, low, up, log) in enumerate(rows):
        ax.plot([0, 1], [y, y], color="#e6e6e6", lw=14, solid_capstyle="round", zorder=1)
        ax.text(-0.02, y, f"{float(f'{low:.2g}'):g}".replace("-", "−"), ha="right", va="center", fontsize=9, color="#4d4d4d")
        ax.text(1.02, y, f"{float(f'{up:.2g}'):g}".replace("-", "−"), ha="left", va="center", fontsize=9, color="#4d4d4d")
        for dy, (_, (mask, color)) in zip((-0.14, 0.14), groups.items()):
            vals = report.loc[mask, col].dropna()
            if len(vals):
                scaled = np.clip(place(vals.to_numpy(), low, up, log), 0, 1)
                q05, q25, q50, q75, q95 = np.quantile(scaled, [0.05, 0.25, 0.50, 0.75, 0.95])
                ax.plot([q05, q95], [y + dy, y + dy], color=color, lw=1.6, alpha=0.85, zorder=2)
                ax.plot([q25, q75], [y + dy, y + dy], color=color, lw=5.5, solid_capstyle="butt", alpha=0.85, zorder=3)
                ax.plot(q50, y + dy, "o", ms=5.5, color="white", mec=color, mew=1.6, zorder=4)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.set(xlim=(-0.12, 1.12), ylim=(len(rows) - 0.4, -0.9), xticks=[])
    ax.text(-0.02, -0.65, "lower bound", ha="right", fontsize=9, color="#4d4d4d")
    ax.text(1.02, -0.65, "upper bound", ha="left", fontsize=9, color="#4d4d4d")
    ax.grid(False)
    for side in ("bottom", "left"):
        ax.spines[side].set_visible(False)
    ax.tick_params(length=0)
    handles = [Patch(fc=color, alpha=0.85, label=f"{label} ({int(mask.sum())} runs; bar = middle 50%, line = 5–95%)")
               for label, (mask, color) in groups.items()]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=1)
    ax.set_title("How well do the observations narrow each parameter's range?")
    _finish(fig, save)


def plot_component_ranges(save=None, **limits):
    """One single chart comparing the four runoff-component shares for runoff-only (blue) vs all-criteria (red) runs."""
    report, passed = calibration_runs(), criteria(**limits)
    parts = {"rain": r"rainc\d+", "snow": r"snowc\d+", "glacier": r"glac\d+", "baseflow": r"basec\d+"}
    parts = {part: _report_columns(report, pattern) for part, pattern in parts.items()}
    parts = {part: columns[0] for part, columns in parts.items() if columns}
    if not parts:
        print("The calibration report of this package has no runoff components.")
        return
    groups = _groups(passed)
    fig, ax = plt.subplots(figsize=(9.2, 4.3))
    rng = np.random.default_rng(1)
    for k, column in enumerate(parts.values()):
        for dx, (_, (mask, color)) in zip((-0.18, 0.18), groups.items()):
            values = (report.loc[mask, column].dropna() * 100)
            if len(values):
                pos = k + dx
                ax.boxplot(values, positions=[pos], widths=0.28, patch_artist=True, showfliers=False,
                           boxprops={"facecolor": color, "alpha": 0.45, "edgecolor": color},
                           medianprops={"color": "black", "lw": 1.6},
                           whiskerprops={"color": color}, capprops={"color": color})
                ax.plot(pos + rng.uniform(-0.08, 0.08, len(values)), values, ".", ms=3, color=color, alpha=0.45)
    ax.set_xticks(range(len(parts)), [COMPONENT_LABELS[p] for p in parts])
    ax.set(ylabel="Share of total runoff (%)", ylim=(0, None), xlim=(-0.6, len(parts) - 0.4))
    ax.grid(axis="x", visible=False)
    handles = [Patch(fc=color, alpha=0.6, label=f"{label} ({int(mask.sum())} runs)") for label, (mask, color) in groups.items()]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    period = _calibration_setting("calculate_components_period")
    ax.set_title("Uncertainty in runoff components"
                 + (f" ({period[0]}–{period[1]})" if isinstance(period, (list, tuple)) and len(period) == 2 else ""))
    _finish(fig, save)

