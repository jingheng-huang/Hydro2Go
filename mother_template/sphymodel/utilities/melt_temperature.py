# Melt temperature of the degree-day snow and glacier melt ([SNOW] MeltTemperature).
import numpy as np

MELT_TEMPERATURE_METHODS = ('mean', 'diurnal')


def positive_degrees(temp, half_range, method):
    """Daily mean of max(T, 0) [degC]: mean = max(temp, 0); diurnal = sinusoid of amplitude A around M.

    diurnal: (M theta + A sin theta) / pi with M = temp (daily mean), A = (Tmax - Tmin) / 2, theta = arccos(-M / A).
    """
    t = np.asarray(temp, dtype=float)
    if method == 'mean':
        return np.maximum(t, 0.0)
    a = np.asarray(half_range, dtype=float)
    a_pos = np.maximum(np.nan_to_num(a, nan=0.0), 1e-6)
    theta = np.arccos(np.clip(-t / a_pos, -1.0, 1.0))
    pdd = (t * theta + a_pos * np.sin(theta)) / np.pi
    return np.where(np.isfinite(a), np.maximum(pdd, 0.0), np.maximum(t, 0.0))


def negative_degrees(temp, half_range, method):
    """Daily mean of max(-T, 0) [degC] for refreezing; positive - negative degrees = temp."""
    return positive_degrees(-np.asarray(temp, dtype=float), half_range, method)
