"""Saxton and Rawls (2006) pedotransfer functions (Soil Sci. Soc. Am. J. 70, 1569-1578, Table 1 equations).

Inputs of the fine earth: sand and clay mass fractions, organic matter [% by weight], fine-earth bulk
density [g/cm3] (None: density factor 1) and gravel volume fraction (None: no gravel). Outputs: water
contents [m3/m3] of the whole soil at 1500 kPa (root_dry), pF 3 (root_wilt), 33 kPa (field capacity) and
saturation, and Ksat [mm/day]. Gravel scales the water contents by 1 - Rv (Eq. 21) and lowers Ksat
(Eq. 22). Inputs are clipped to the range of the regression data: clay <= 60 %, OM <= 8 %, DF 0.9-1.3.
"""
from __future__ import annotations

import numpy as np

PARTICLE_DENSITY = 2.65  # g/cm3
CLAY_MAX = 0.60
OM_MAX = 8.0  # % by weight
DF_RANGE = (0.9, 1.3)
GRAVEL_MAX = 0.9
PF3_KPA = 98.0665  # 10^3 cm of water
VERSION = 1


def theta_1500_normal(sand, clay, om):
    """Eq. 1: 1500 kPa moisture (wilting point), normal density."""
    first = (-0.024 * sand + 0.487 * clay + 0.006 * om + 0.005 * sand * om - 0.013 * clay * om
             + 0.068 * sand * clay + 0.031)
    return first + (0.14 * first - 0.02)


def theta_33_normal(sand, clay, om):
    """Eq. 2: 33 kPa moisture (field capacity), normal density."""
    first = (-0.251 * sand + 0.195 * clay + 0.011 * om + 0.006 * sand * om - 0.027 * clay * om
             + 0.452 * sand * clay + 0.299)
    return first + (1.283 * first ** 2 - 0.374 * first - 0.015)


def theta_s_normal(sand, clay, om):
    """Eq. 3 (SAT-33 kPa moisture) + Eq. 5: saturated moisture, normal density."""
    first = (0.278 * sand + 0.034 * clay + 0.022 * om - 0.018 * sand * om - 0.027 * clay * om
             - 0.584 * sand * clay + 0.078)
    theta_s_33 = first + (0.636 * first - 0.107)
    return theta_s_33 + theta_33_normal(sand, clay, om) - 0.097 * sand + 0.043


def clip_inputs(sand, clay, om):
    sand = np.clip(np.asarray(sand, dtype='float64'), 0.0, 1.0)
    clay = np.clip(np.asarray(clay, dtype='float64'), 0.0, CLAY_MAX)
    sand = np.minimum(sand, 1.0 - clay)
    om = np.clip(np.asarray(om, dtype='float64'), 0.0, OM_MAX)
    return sand, clay, om


def properties(sand, clay, om, bulk_density=None, gravel=None):
    """Soil hydraulic properties of Saxton and Rawls (2006)."""
    sand, clay, om = clip_inputs(sand, clay, om)
    theta_1500 = theta_1500_normal(sand, clay, om)      # Eq. 1
    theta_33 = theta_33_normal(sand, clay, om)          # Eq. 2
    theta_s = theta_s_normal(sand, clay, om)            # Eq. 3 + 5
    theta_1500 = np.maximum(theta_1500, 0.005)
    rho_n = (1.0 - theta_s) * PARTICLE_DENSITY         # Eq. 6
    if bulk_density is None:
        df = np.ones_like(rho_n)
    else:
        df = np.clip(np.asarray(bulk_density, dtype='float64') / rho_n, *DF_RANGE)
    rho_df = rho_n * df                                 # Eq. 7
    theta_s_df = 1.0 - rho_df / PARTICLE_DENSITY        # Eq. 8
    theta_33_df = theta_33 - 0.2 * (theta_s - theta_s_df)  # Eq. 9
    # Keep 1500 kPa < 33 kPa < saturation (dense clays at DF 1.3 come close).
    theta_33_df = np.clip(theta_33_df, theta_1500 + 0.01, theta_s_df - 0.01)
    b = (np.log(1500.0) - np.log(33.0)) / (np.log(theta_33_df) - np.log(theta_1500))  # Eq. 15
    a = np.exp(np.log(33.0) + b * np.log(theta_33_df))  # Eq. 14
    theta_pf3 = (PF3_KPA / a) ** (-1.0 / b)            # Eq. 11 solved for theta
    lam = 1.0 / b                                       # Eq. 18
    ksat = 1930.0 * (theta_s_df - theta_33_df) ** (3.0 - lam) * 24.0  # Eq. 16, mm/h -> mm/day
    if gravel is not None:
        rv = np.clip(np.asarray(gravel, dtype='float64'), 0.0, GRAVEL_MAX)
        alpha = rho_df / PARTICLE_DENSITY
        rw = rv / (alpha + rv * (1.0 - alpha))          # Eq. 19 solved for Rw
        ksat = ksat * (1.0 - rw) / (1.0 - rw * (1.0 - 1.5 * alpha))  # Eq. 22
        matric = 1.0 - rv                               # Eq. 21
    else:
        matric = 1.0
    return {
        'theta_1500': theta_1500 * matric,
        'theta_pf3': theta_pf3 * matric,
        'theta_33': theta_33_df * matric,
        'theta_s': theta_s_df * matric,
        'ksat': ksat,
        'density_factor': df,
        'lambda': lam,
    }


def depth_weights(intervals_cm, top_cm, bottom_cm):
    """Thickness of each (top, bottom) interval inside [top_cm, bottom_cm], as weights summing to 1."""
    weights = np.array([max(0.0, min(b, bottom_cm) - max(t, top_cm)) for t, b in intervals_cm], dtype='float64')
    if weights.sum() <= 0:
        raise ValueError(f'No depth interval inside {top_cm}-{bottom_cm} cm.')
    return weights / weights.sum()


def weighted_mean(layers, weights):
    """Thickness-weighted arithmetic mean of a list of arrays (water contents)."""
    return sum(w * np.asarray(layer, dtype='float64') for w, layer in zip(weights, layers) if w > 0)


def weighted_harmonic_mean(layers, weights):
    """Thickness-weighted harmonic mean (Ksat of layers in series)."""
    return 1.0 / sum(w / np.asarray(layer, dtype='float64') for w, layer in zip(weights, layers) if w > 0)
