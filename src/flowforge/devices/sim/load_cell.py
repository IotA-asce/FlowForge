"""Deterministic load-cell counts for the simulator."""

import math

from .noise import _counter_white_noise


def load_cell_counts(
    force_n: float,
    *,
    slope_counts_per_n: float,
    zero_counts: float,
    noise_std_counts: float = 0.0,
    seed: int = 0,
    sample_index: int = 0,
) -> int:
    """Return the modeled reading in integer counts.

    The slope can be negative for a reversed sensor polarity. Quantization
    rounds to the nearest count, with ties going to the even integer. Optional
    bounded uniform white noise is indexed by seed and sample number, so samples
    can be replayed independently and identically across supported Python versions.
    ``noise_std_counts`` is the noise's RMS standard deviation in counts.
    """
    if not all(math.isfinite(value) for value in (force_n, slope_counts_per_n, zero_counts)):
        raise ValueError("load-cell model inputs must be finite")
    if slope_counts_per_n == 0:
        raise ValueError("load-cell slope must be nonzero")
    if not math.isfinite(noise_std_counts) or noise_std_counts < 0:
        raise ValueError("load-cell noise standard deviation must be finite and nonnegative")
    if type(seed) is not int:
        raise TypeError("load-cell seed must be an integer")
    if type(sample_index) is not int:
        raise TypeError("load-cell sample index must be an integer")
    if sample_index < 0:
        raise ValueError("load-cell sample index must be nonnegative")

    modeled_counts = zero_counts + slope_counts_per_n * force_n
    if noise_std_counts:
        modeled_counts += _white_noise_counts(seed, sample_index, noise_std_counts)
    if not math.isfinite(modeled_counts):
        raise ValueError("modeled load-cell counts must be finite")
    return round(modeled_counts)


def _white_noise_counts(seed: int, sample_index: int, standard_deviation: float) -> float:
    """Return the load-cell unit's counter-based bounded white-noise sample."""
    return _counter_white_noise(seed, sample_index, standard_deviation)
