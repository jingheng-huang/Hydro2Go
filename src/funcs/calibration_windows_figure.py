"""Timeline of the calibration and validation windows of the models of a HydroModel root.

build_hydromodel.py writes calibration_windows.html and .jpg from the <model>preprocess.cfg files, the GMB source
of the observation manifest and the Barandun et al. (2021) validation years.
Usage: python src/funcs/calibration_windows_figure.py <HydroModel root>
"""
from __future__ import annotations

import configparser
import ast
import csv
import json
import re
import sys
from pathlib import Path

CAL_COLOR = "#2a78d6"
VAL_COLOR = "#eb6834"
OFF_COLOR = "#898781"
GMB_LABEL_RE = re.compile(r"^\s*(\d{4})\s*-\s*(\d{4})\s*$")


def _cfg_value(cfg: configparser.RawConfigParser, option: str, default: str = "") -> str:
    for section in cfg.sections():
        if cfg.has_option(section, option):
            return cfg.get(section, option)
    return default


def _span(name: str, selector) -> tuple[int, int] | None:
    """Calendar years of one observation entry: gmb labels Y0-Y1 cover Y0..Y1-1, date ranges are inclusive."""
    labels = list(selector) if isinstance(selector, (list, tuple)) else [selector]
    if str(name).lower().startswith("gmb"):
        years = [(int(m.group(1)), int(m.group(2)) - 1) for m in (GMB_LABEL_RE.match(str(x)) for x in labels) if m]
        return (min(a for a, _ in years), max(b for _, b in years)) if years else None
    found = [int(y) for x in labels for y in re.findall(r"(\d{4})", str(x))]
    return (min(found), max(found)) if found else None


def _lane_label(name: str) -> str:
    return "GMB" if name.lower() == "gmb_mean" else name.upper()


def _is_gmb_lane(label: str) -> bool:
    """GMB (gmb_mean) and the own-table groups GMB1, GMB2, ... (not the Barandun lane GMB-B)."""
    return re.fullmatch(r"GMB\d*", label) is not None


def _gmb_source(model_dir: Path) -> str:
    """Readable GMB source from the observation manifest (gmb_source holds the data file name)."""
    try:
        manifest = json.loads((model_dir / "observations" / "observation_boundary_manifest.json")
                              .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    raw = str(manifest.get("gmb_source", "") or "")
    if raw.startswith("user table"):
        return "own table"
    if "barandun" in raw.lower():
        return "Barandun et al. 2021"
    return "Hugonnet et al. 2021" if raw else ""


def _barandun_validation_years(model_dir: Path, first: int, last: int) -> list[list[int]]:
    """Contiguous runs [a, b] of the output years [first, last] with a Barandun et al. (2021) value in
    Runmodel/input/gmb_annual_barandun.csv (period Y-(Y+1) = year Y): the years of the val_barandun_gmb_*
    columns (with the GMB source Barandun only those outside gmb_yrs, possibly on both sides)."""
    path = model_dir / "Runmodel" / "input" / "gmb_annual_barandun.csv"
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            years = [int(str(row["period"])[:4]) for row in csv.DictReader(handle)
                     if str(row.get("value", "")).strip() and GMB_LABEL_RE.match(str(row.get("period", "")))]
    except (OSError, KeyError, ValueError):
        return []
    runs: list[list[int]] = []
    for year in sorted({year for year in years if first <= year <= last}):
        if runs and year == runs[-1][1] + 1:
            runs[-1][1] = year
        else:
            runs.append([year, year])
    return runs


def read_model(cfg_path: Path) -> dict | None:
    cfg = configparser.RawConfigParser(strict=False, interpolation=None)
    cfg.read(cfg_path, encoding="utf-8")
    try:
        windows = ast.literal_eval(_cfg_value(cfg, "observation_sheetname_date", "{}") or "{}")
        validation = ast.literal_eval(_cfg_value(cfg, "validation_sheetname_date", "{}") or "{}")
        excluded = {str(x).lower() for x in ast.literal_eval(_cfg_value(cfg, "excluded_observation_groups", "[]") or "[]")}
        ys, ye = int(_cfg_value(cfg, "ys")), int(_cfg_value(cfg, "ye"))
        spinup = int(_cfg_value(cfg, "spinupyears", "0") or 0)
    except (ValueError, SyntaxError):
        return None
    lanes = []
    for name, selector in windows.items():
        if re.match(r"^rec\d+$", str(name), re.IGNORECASE):
            continue  # winter recession: derived from WR<i>
        span = _span(name, selector)
        if span is None:
            continue
        val = _span(name, validation[name]) if name in validation else None
        lanes.append({"label": _lane_label(name), "cal": list(span), "val": list(val) if val else None,
                      "off": str(name).lower() in excluded})
    # calibrate_scf / calibrate_gmb = no: the build writes no sheet and no window for these groups
    # (only excluded_observation_groups names them), so their placeholder spans the output years.
    # A plain model (no observation window at all) gets none.
    windowed = {str(name).lower() for name in windows}
    for name in sorted(excluded - windowed if lanes else (), key=lambda x: (not x.startswith("scf"), x)):
        if re.fullmatch(r"scf\d+|gmb_mean|gmb\d+", name) and ys + spinup <= ye:
            lanes.append({"label": _lane_label(name), "cal": [ys + spinup, ye], "val": None, "off": True})
    source = _gmb_source(cfg_path.parent)
    for lane in lanes:
        if _is_gmb_lane(lane["label"]) and source:
            lane["source"] = source
    for barandun in _barandun_validation_years(cfg_path.parent, ys + spinup, ye):
        lanes.append({"label": "GMB-B", "cal": None, "val": barandun, "off": False,
                      "source": "Barandun et al. 2021, annual, reported only"})
    return {"name": cfg_path.name[:-len("preprocess.cfg")], "ys": ys, "ye": ye, "spinup": spinup, "lanes": lanes}


def collect_models(root: Path, cfgs=None) -> list[dict]:
    """Models of the <model>/<model>preprocess.cfg files of ``root``, or only of ``cfgs``."""
    paths = sorted(Path(path) for path in cfgs) if cfgs is not None else sorted(Path(root).glob("*/*preprocess.cfg"))
    models = [read_model(path) for path in paths]
    return [m for m in models if m and m["lanes"]]


HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calibration windows</title>
<style>
:root{--bg:#ffffff;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--grid:rgba(136,135,129,.18)}
@media (prefers-color-scheme: dark){:root{--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--muted:#898781;--grid:rgba(136,135,129,.25)}}
body{background:var(--bg);color:var(--ink);font:13px/1.5 -apple-system,system-ui,"Segoe UI",sans-serif;margin:16px;max-width:980px}
.key{display:flex;flex-wrap:wrap;gap:16px;font-size:12px;color:var(--ink2);margin:0 0 10px}
.key span{display:flex;align-items:center;gap:4px}.sw{width:10px;height:10px;border-radius:2px;display:inline-block}
#tip{font-size:12px;color:var(--ink2);min-height:18px;margin-top:8px}
</style></head><body>
<div class="key">
<span><i class="sw" style="background:__CAL__"></i>Calibration</span>
<span><i class="sw" style="background:__VAL__;background-image:repeating-linear-gradient(45deg,transparent 0 3px,rgba(255,255,255,.45) 3px 5px)"></i>Validation</span>
<span><i class="sw" style="border:1px dashed __OFF__"></i>Not calibrated (weight 0)</span>
<span><i class="sw" style="width:2px;height:12px;background:var(--ink)"></i>Model run ends</span>
<span style="color:var(--muted)">GMB bars show the simulated years (period start to end - 1); GMB-B: Barandun et al. (2021) annual validation</span>
</div>
<div id="tl"></div><div id="tip">Hover a bar for its years</div>
<script>
const M=__DATA__,Y0=__Y0__,Y1=__Y1__,pct=y=>((y-Y0)/(Y1-Y0)*100),step=100/(Y1-Y0);
let h='<div style="display:grid;grid-template-columns:110px 44px minmax(0,1fr) 64px;row-gap:2px;align-items:center">';
h+='<div></div><div></div><div style="position:relative;height:16px;color:var(--muted)">';
for(let y=Y0;y<Y1;y+=2)h+=`<span style="position:absolute;left:${pct(y)}%;font-size:11px">${String(y).slice(2)}</span>`;
h+='</div><div style="color:var(--muted);font-size:11px">run</div>';
M.forEach(m=>m.lanes.forEach((l,i)=>{const t=i?'':'padding-top:7px;';
 h+=`<div style="${t}">${i?'':m.name}</div><div style="color:var(--muted);font-size:11px;${t}">${l.label}</div>`;
 h+=`<div style="position:relative;height:9px;${i?'':'margin-top:7px;'}background:repeating-linear-gradient(90deg,transparent 0 calc(${step}% - 1px),var(--grid) calc(${step}% - 1px) ${step}%)">`;
 const seg=(s,k)=>{if(!s)return'';const st=l.off&&k=='c'?'border:1px dashed __OFF__':k=='c'?'background:__CAL__':'background:__VAL__;background-image:repeating-linear-gradient(45deg,transparent 0 3px,rgba(255,255,255,.45) 3px 5px)';
  const n=l.off&&k=='c'?'not calibrated':k=='c'?'calibration':'validation';
  const g=/^GMB\\d*$/.test(l.label)?` (period ${s[0]}-${s[1]+1}, ${s[1]-s[0]+1} years${l.source?', '+l.source:''})`:l.source?` (${l.source})`:'';
  return `<div data-t="${m.name} ${l.label} ${n}: ${s[0]}-${s[1]}${g}; model ${m.ys}-${m.ye}, outputs from ${m.ys+m.spinup}" style="position:absolute;left:calc(${pct(s[0])}% + 1px);width:calc(${pct(s[1]+1)-pct(s[0])}% - 2px);top:0;bottom:0;border-radius:2px;${st}"></div>`;};
 h+=seg(l.cal,'c')+seg(l.val,'v')+`<div style="position:absolute;left:${pct(m.ye+1)}%;top:-2px;bottom:-2px;width:2px;background:var(--ink)"></div></div>`;
 h+=`<div style="color:var(--ink2);font-size:11px;${t}">${i?'':m.ys+'-'+m.ye}</div>`;}));
document.getElementById('tl').innerHTML=h+'</div>';
document.getElementById('tl').addEventListener('mouseover',e=>{const t=e.target.dataset.t;if(t)document.getElementById('tip').textContent=t;});
</script></body></html>
"""


def _year_range(models: list[dict]) -> tuple[int, int]:
    spans = [s for m in models for l in m["lanes"] for s in (l["cal"], l["val"]) if s]
    starts = [s[0] for s in spans]
    ends = [s[1] for s in spans] + [m["ye"] for m in models]
    return min(2000, min(starts)), max(ends) + 2  # one spare year: the run-end mark stays inside


def write_html(models: list[dict], path: Path) -> Path:
    y0, y1 = _year_range(models)
    text = (HTML.replace("__DATA__", json.dumps(models)).replace("__Y0__", str(y0)).replace("__Y1__", str(y1))
            .replace("__CAL__", CAL_COLOR).replace("__VAL__", VAL_COLOR).replace("__OFF__", OFF_COLOR))
    path.write_text(text, encoding="utf-8")
    return path


def write_jpg(models: list[dict], path: Path) -> Path:
    """Static version of the HTML timeline (same layout: model and group labels, thin rounded bars,
    yearly grid, run-end mark and year), English labels, no title."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Patch
    from matplotlib.lines import Line2D

    y0, y1 = _year_range(models)
    lane_h, gap = 1.0, 0.9          # row pitch and extra space between models (row units)
    bar = 0.42                      # bar height (row units)
    rows, y = [], 0.0
    for m in models:
        for i, lane in enumerate(m["lanes"]):
            rows.append((y, m, lane, i == 0))
            y += lane_h
        y += gap
    total = y - gap
    height = 0.62 + 0.118 * total  # inches; legend and year labels take a fixed 0.36 in on top
    fig = plt.figure(figsize=(7.2, height))
    ax = fig.add_axes([0.2, 0.06 / height, 0.715, 1 - 0.42 / height])
    ax.set_xlim(y0, y1)
    ax.set_ylim(total - 0.4, -1.4)
    for year in range(y0, y1 + 1):
        ax.axvline(year, color="#e1e0d9", linewidth=0.4, zorder=0)
    rounding = dict(boxstyle="round,pad=0,rounding_size=0.12", mutation_aspect=1 / 6)
    for yy, m, lane, first in rows:
        if lane["cal"]:
            a, b = lane["cal"]
            style = dict(facecolor="none", edgecolor=OFF_COLOR, linestyle=(0, (2, 1.5)), linewidth=0.6) \
                if lane["off"] else dict(facecolor=CAL_COLOR, edgecolor="none")
            ax.add_patch(FancyBboxPatch((a + 0.04, yy - bar / 2), b - a + 1 - 0.08, bar, **rounding, **style,
                                        zorder=2))
        if lane["val"]:
            a, b = lane["val"]
            ax.add_patch(FancyBboxPatch((a + 0.04, yy - bar / 2), b - a + 1 - 0.08, bar, **rounding,
                                        facecolor=VAL_COLOR, edgecolor="white", hatch="////", linewidth=0, zorder=2))
        ax.plot([m["ye"] + 1] * 2, [yy - 0.5, yy + 0.5], color="#0b0b0b", linewidth=1.1, zorder=3,
                solid_capstyle="butt")
        ax.text(y0 - 0.25, yy, lane["label"], ha="right", va="center", fontsize=6, color=OFF_COLOR)
        if first:
            ax.text(y0 - 2.6, yy, m["name"], ha="right", va="center", fontsize=6.5, color="#0b0b0b")
            ax.text(y1 + 0.3, yy, str(m["ye"]), ha="left", va="center", fontsize=6, color="#52514e")
    ax.text(y1 + 0.3, -0.95, "run to", ha="left", va="center", fontsize=6, color=OFF_COLOR)
    ax.set_yticks([])
    ax.set_xticks(range(y0, y1 + 1, 2))
    ax.set_xticklabels([f"{year % 100:02d}" for year in range(y0, y1 + 1, 2)], fontsize=6, color=OFF_COLOR)
    ax.tick_params(axis="x", length=0, pad=2, top=True, labeltop=True, bottom=False, labelbottom=False)
    for side in ax.spines.values():
        side.set_visible(False)
    handles = [Patch(facecolor=CAL_COLOR, label="Calibration"),
               Patch(facecolor=VAL_COLOR, hatch="////", edgecolor="white", label="Validation"),
               Patch(facecolor="none", edgecolor=OFF_COLOR, linestyle="--", label="Not calibrated (weight 0)"),
               Line2D([0], [0], color="#0b0b0b", linewidth=1.1, label="Model run ends")]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.02, 0.998), ncol=4, fontsize=6,
               frameon=False, handlelength=1.2, columnspacing=1.4)
    fig.savefig(path, dpi=250, pil_kwargs={"quality": 95})
    plt.close(fig)
    return path


def write_calibration_windows_figure(root: str | Path, cfgs=None) -> list[Path]:
    """calibration_windows.html and .jpg in ``root`` from its <model>/<model>preprocess.cfg files
    (or only from the preprocess cfgs ``cfgs``)."""
    root = Path(root)
    models = collect_models(root, cfgs)
    if not models:
        return []
    written = [write_html(models, root / "calibration_windows.html")]
    try:
        written.append(write_jpg(models, root / "calibration_windows.jpg"))
    except Exception as exc:  # e.g. no matplotlib: the HTML timeline is still written
        print(f"Warning: calibration_windows.jpg of {root} not written: {exc}")
    return written


if __name__ == "__main__":
    for written in write_calibration_windows_figure(sys.argv[1] if len(sys.argv) > 1 else "."):
        print(f"Wrote {written}")
