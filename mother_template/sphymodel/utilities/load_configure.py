"""Readers of cfg values that are numbers, expressions of numbers or maps, and of the basin-fraction map."""
import ast
import os


def safe_numeric_expression(value):
    """Evaluate an arithmetic expression of numbers (e.g. 6 * 1.2) without eval."""
    operators = {
        ast.Add: lambda a, b: a + b,
        ast.Sub: lambda a, b: a - b,
        ast.Mult: lambda a, b: a * b,
        ast.Div: lambda a, b: a / b,
        ast.Pow: lambda a, b: a ** b,
        ast.USub: lambda a: -a,
        ast.UAdd: lambda a: a,
    }

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in operators:
            return operators[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in operators:
            return operators[type(node.op)](evaluate(node.operand))
        raise ValueError("Unsupported numeric expression: {}".format(value))

    return evaluate(ast.parse(str(value), mode="eval"))


def read_map_or_float(model, pcr, config, section, option):
    """A cfg value as float, or as a PCRaster map when it names a map file (relative to the input folder)."""
    raw = str(config.get(section, option)).strip()
    if raw == '':
        raise ValueError("[{}] {} is empty: give a number or a map file name.".format(section, option))
    try:
        return float(raw)
    except ValueError:
        pass
    path = raw if os.path.isabs(raw) else os.path.join(model.inpath, raw)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            "[{}] {} = {!r} is neither a number nor an existing map file (looked for {}).".format(
                section, option, raw, path))
    return pcr.readmap(path)


def read_basin_fraction(model, pcr, config):
    """[GENERAL] basin_fraction f = area(cell and basin) / area(cell); blank = no weighting (F = 1).

    Returns (BasinFrac, active, BasinFrac_np); BasinFrac_np is 0 outside the clone.
    """
    import numpy as np

    raw = ''
    if config.has_section('GENERAL') and config.has_option('GENERAL', 'basin_fraction'):
        raw = str(config.get('GENERAL', 'basin_fraction')).strip()
    clone = pcr.scalar(model.clone)
    if raw == '':
        frac = pcr.ifthen(model.clone, pcr.scalar(1.0))
        frac_np = np.where(np.isfinite(pcr.pcr2numpy(clone, np.nan)), 1.0, 0.0)
        return frac, False, frac_np
    path = raw if os.path.isabs(raw) else os.path.join(model.inpath, raw)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            "[GENERAL] basin_fraction = {!r}: map not found (looked for {}). "
            "Rerun preprocessing or leave the key blank to disable basin-fraction weighting.".format(raw, path))
    frac = pcr.ifthen(model.clone, pcr.scalar(pcr.readmap(path)))
    clone_np = np.isfinite(pcr.pcr2numpy(clone, np.nan))
    frac_np = pcr.pcr2numpy(frac, np.nan).astype(float)
    missing = clone_np & ~np.isfinite(frac_np)
    if missing.any():
        raise ValueError(
            "[GENERAL] basin_fraction = {!r}: {} clone cell(s) have no value; the map must cover the whole clone."
            .format(raw, int(missing.sum())))
    inside = frac_np[clone_np]
    if inside.size and (inside.min() < 0.0 or inside.max() > 1.0 + 1e-6):
        raise ValueError(
            "[GENERAL] basin_fraction = {!r}: values must lie in [0, 1] (found {:.6g} .. {:.6g})."
            .format(raw, float(inside.min()), float(inside.max())))
    zero = clone_np & (frac_np <= 0.0)
    if zero.any():
        raise ValueError(
            "[GENERAL] basin_fraction = {!r}: {} clone cell(s) have an in-basin fraction of 0. A clone cell "
            "must overlap the basin polygon (f > 0): with f = 0 its states are mm over no area, it receives "
            "no routed water and redistributed snow from upstream stays in place without limit. Rerun the "
            "preprocessing (the clone and basin_fraction.map must come from the same build), or remove "
            "those cells from the clone.".format(raw, int(zero.sum())))
    frac_np = np.where(clone_np, frac_np, 0.0)
    return frac, True, frac_np
